"""工具循环。

一步就是一次模型请求。模型若给出工具调用，循环执行它们，把结果写回会话，
再进入下一步。模型给出不含工具调用的文本时，这一轮结束。

模式不进这个文件。调用方把压缩之类的变换放进 ``context_transforms``，
用 ``install_prompt`` 和 ``replace_tool`` 挂上提示和工具。

 层次结构

  用户输入
      │
      ▼
  ToolReflect (Reflection)          ← 最外层包装（可选）
      │  先跑 inner，完成后调审查官
      │  不通过则把 critique 注入再跑一次
      │
      ▼
  TodoPlan (PlanAndSolve)           ← 中间层包装（可选）
      │  install_prompt → 让模型先用 update_todos 拆任务
      │  while 未完成任务：继续推进
      │
      ▼
  Loop (ReAct)                      ← 核心工具循环（始终存在）
      │  用户消息 → 请求模型
      │  有工具调用 → 执行 → 写回会话 → 下一步
      │  无工具调用 → 返回 complete
      │
      ├─ 普通工具（Shell, ReadFile…）
      │
      └─ delegate 工具 (SubAgents)   ← 挂在 Loop 的工具列表里（可选）
             │  模型调用 delegate(task=…)
             │
             └─ 创建一个子 Loop（内存会话，无 delegate 工具）
                    └─ 子 Loop 独立跑完，返回 text 给父 Loop

形成结果后，发送 RUN_END 事件并返回
"""

from __future__ import annotations

from pathlib import Path

from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass

from vector_harness.agent.core.context import confirm_workdir, repair_tool_pairs, workdir_context
from vector_harness.agent.core.dispatch import ToolDispatcher
from vector_harness.agent.core.fake_calls import CORRECTION_MESSAGE, looks_fake
from vector_harness.agent.core.hooks import DENY, HANDLED, HookBus, HookOutcome, deny, rewrite
from vector_harness.agent.core.overflow import is_context_overflow
from vector_harness.agent.core.session import Session
from vector_harness.agent.core.session_io import SessionCorruptionError
from vector_harness.agent.core.turn import ModelTurn, collect_turn
from vector_harness.agent.types import (
    ContextTransform,
    EventKind,
    Message,
    Model,
    ProviderError,
    ProviderEvent,
    Role,
    RunResult,
    RunStatus,
    Tool,
    ToolHook,
)


def _result(session: Session, status: str, text: str, steps: int) -> RunResult:
    """用这份会话的路径组装一轮结果。"""
    return RunResult(
        status=status,
        text=text,
        steps=steps,
        session_path=session.path,
    )


class _LegacyToolHook:
    """把 ``ToolHook.before_execute`` 接成 ``before_tool_use`` 钩子。

    旧接口返回 ``ToolHookResult(arguments=…, deny=…)``，这里翻成总线结果。
    两套语义一一对应：参数改写和拒绝可以同时出现（先落盘改写，再拒绝），
    钩子抛出的异常按旧规矩变成失败结果并短路后续钩子。
    """

    def __init__(self, hook: ToolHook) -> None:
        self.hook = hook

    async def __call__(self, call: ToolCall, messages: list[Message]) -> HookOutcome | None:
        try:
            result = await self.hook.before_execute(call, messages)
        except Exception as exc:
            return deny(str(exc))
        if result is None:
            return None
        if result.deny:
            return HookOutcome(action=DENY, reason=result.deny, arguments=result.arguments)
        if result.arguments is not None:
            return rewrite(result.arguments)
        return None


@dataclass(kw_only=True)
class Loop:
    """带着工具跑一轮任务。

    ``provider`` 只要有 ``stream(system, messages, tools)``。
    ``on_event`` 在模型事件产生时立刻调用，工具要等这一步的流结束才执行。
    ``loop`` 指向自己，外层包装也暴露同名属性，调用方不用区分包了几层。
    """

    provider: Model
    tools: list[Tool]
    session: Session  # 保存对话历史，支持内存或 JSONL 文件
    system: str  # 系统提示词，与历史消息分开传给模型
    context_transforms: list[ContextTransform] | None = None  # 每次模型请求前，对历史消息做变换
    tool_hooks: list[ToolHook] | None = None  # 工具执行前，改写参数或拒绝调用
    hooks: HookBus | None = None  # 生命周期事件总线；``tool_hooks`` 会作为监听器挂上去
    on_event: Callable[[ProviderEvent], None] | None = None  # 接收流式事件，供终端等观察方展示
    max_steps: int = 50
    max_fake_calls: int = 2  # 正文里伪造工具调用时，纠正重试的次数上限
    workdir: Path | None = None

    def __post_init__(self) -> None:
        """没传入变换或钩子时用空列表，后面就可以直接遍历。

        ``tool_hooks`` 是旧接口，整体桥接成 ``before_tool_use`` 监听器，
        这样两套写法可以并存，不用调用方改。
        """
        if self.context_transforms is None:
            self.context_transforms = []
        if self.tool_hooks is None:
            self.tool_hooks = []
        if self.hooks is None:
            self.hooks = HookBus()
        for hook in self.tool_hooks:
            self.hooks.add("before_tool_use", _LegacyToolHook(hook))

    @property
    def loop(self) -> Loop:
        """最内层工具循环。这里就是自己。"""
        return self

    def install_prompt(self, text: str) -> None:
        """非空且尚未出现的提示，用一个换行接在系统提示后面。"""
        if text and text not in self.system:
            self.system = self.system + "\n" + text

    def replace_tool(self, tool: Tool) -> None:
        """同名工具留在原位置，换成新的。没有同名工具时追加到末尾。

        名字比较走 ``tool_names.resolve``，模型常用别名也能命中。
        """
        from vector_harness.agent.core.tool_names import resolve

        target = resolve(tool.name, {existing.name for existing in self.tools})
        for index, existing in enumerate(self.tools):
            if existing.name == (target or tool.name):
                self.tools[index] = tool
                return
        self.tools.append(tool)

    def _emit(self, event: ProviderEvent) -> None:
        """有观察回调时立刻送出事件。没有回调就什么也不做。"""
        if self.on_event is not None:
            self.on_event(event)

    async def _messages_for_model(self) -> list[Message]:
        """在副本上变换模型上下文，原始会话不变。"""
        transformed = deepcopy(self.session.load())
        for transform in self.context_transforms or []:
            transformed = await transform.apply(transformed)
        if self.session.runtime_context:
            transformed.insert(0, Message(role=Role.USER, content=self.session.runtime_context))
        return repair_tool_pairs(transformed)

    async def _recover_overflow(self, exc: ProviderError, stage: int) -> int | None:
        """上下文溢出时强制压缩一次，返回新的恢复阶段。救不回来返回 None。

        两层：先 ``standard``（只让尾部的最后一条留在外面，尽量贴住前缀缓存），
        还不行再 ``aggressive``（砍掉一半历史，牺牲缓存换空间）。每层只走一次。

        压缩器从 ``context_transforms`` 里按方法名找，核心不导入模式。
        没装压缩（``--compact`` 没开）就无从恢复，原样让错误冒出去。
        """
        if stage >= 2 or not is_context_overflow(exc):
            return None
        mode = "standard" if stage == 0 else "aggressive"
        for transform in self.context_transforms or []:
            compress_now = getattr(transform, "compress_now", None)
            if compress_now is None:
                continue
            if await compress_now(mode):
                return stage + 1
        return None

    async def run(self, user_text: str) -> RunResult:
        """把用户文本追加进会话，然后一步一步问模型。

        到达 ``max_steps`` 的那一步仍然会执行工具，然后以 ``max_steps`` 返回，
        文本留空。只有 ``ProviderError`` 变成 ``status="error"``。
        ``max_steps < 1`` 时一次模型请求都不发，同样按到达上限返回。
        """
        try:
            self.session.prepare_for_run()
            repair_tool_pairs(self.session.load())
            self.session.append(Message(role=Role.USER, content=user_text))
            self.session.runtime_context = workdir_context(self.session, self.workdir)
        except (OSError, SessionCorruptionError) as exc:
            self._emit(ProviderEvent(kind=EventKind.RUN_END, status=RunStatus.ERROR))
            return _result(self.session, RunStatus.ERROR, str(exc), 0)
        started = await self.hooks.trigger("on_start", user_text, self.session.load())
        if started.stops:
            text = started.reason or (started.result if isinstance(started.result, str) else "")
            result = _result(self.session, RunStatus.COMPLETE, text or "", 0)
            await self.hooks.trigger("on_complete", result, self.session.load())
            self._emit(ProviderEvent(kind=EventKind.RUN_END, status=result.status))
            return result
        for transform in self.context_transforms or []:
            notify = getattr(transform, "on_run_start", None)
            if notify is not None:
                notify(len(self.session.load()))
        result: RunResult | None = None
        fake_strikes = 0
        overflow_stage = 0
        known_names = {tool.name for tool in self.tools}

        for step in range(1, self.max_steps + 1):
            await self.hooks.trigger("on_iteration", step, self.session.load())
            turn: ModelTurn | None = None
            while turn is None:
                try:
                    messages = await self._messages_for_model()
                    await self.hooks.trigger("before_think", self.system, messages)
                    self._emit(ProviderEvent(kind=EventKind.MODEL_REQUEST_START))
                    turn = await collect_turn(
                        self.provider,
                        system=self.system,
                        messages=messages,
                        tools=self.tools,
                        on_event=self.on_event,
                    )
                except ProviderError as exc:
                    stage = await self._recover_overflow(exc, overflow_stage)
                    if stage is None:
                        result = _result(self.session, RunStatus.ERROR, str(exc), step)
                        break
                    overflow_stage = stage
                except (SessionCorruptionError, OSError) as exc:
                    result = _result(self.session, RunStatus.ERROR, str(exc), step)
                    break
            if turn is None:
                break

            if not turn.tool_calls:
                if looks_fake(turn.text, known_names):
                    fake_strikes += 1
                    if fake_strikes > self.max_fake_calls:
                        self.session.append(Message(role=Role.ASSISTANT, content=turn.text))
                        confirm_workdir(self.session, self.workdir)
                        result = _result(
                            self.session,
                            RunStatus.ERROR,
                            "模型把工具调用写在了正文里，纠正后仍然复现。",
                            step,
                        )
                        break
                    self.session.append(Message(role=Role.ASSISTANT, content=turn.text))
                    self.session.append(Message(role=Role.USER, content=CORRECTION_MESSAGE))
                    if step == self.max_steps:
                        result = _result(self.session, RunStatus.MAX_STEPS, "", step)
                        break
                    continue
                self.session.append(Message(role=Role.ASSISTANT, content=turn.text))
                confirm_workdir(self.session, self.workdir)
                result = _result(self.session, RunStatus.COMPLETE, turn.text, step)
                break

            fake_strikes = 0
            self.session.append(
                Message(
                    role=Role.ASSISTANT,
                    content=turn.text,
                    tool_calls=turn.tool_calls,
                )
            )
            confirm_workdir(self.session, self.workdir)
            await ToolDispatcher(
                self.session, self.tools, self.hooks, self.on_event
            ).dispatch(turn.tool_calls)

            if any(call.name == "ask_user" for call in turn.tool_calls):
                # 这一轮必须先结束，用户回答才能作为下一条消息立即进来；
                # 否则模型会继续往下跑，答案只能排在正在运行的那一轮后面。
                result = _result(self.session, RunStatus.AWAITING_USER, "", step)
                break

            if step == self.max_steps:
                result = _result(self.session, RunStatus.MAX_STEPS, "", step)
                break

        if result is None:
            result = _result(self.session, RunStatus.MAX_STEPS, "", self.max_steps)

        await self.hooks.trigger("on_complete", result, self.session.load())
        self._emit(ProviderEvent(kind=EventKind.RUN_END, status=result.status))
        return result
