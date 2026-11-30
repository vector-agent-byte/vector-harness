"""执行一步里的工具调用。

未知工具、非对象参数，以及解析失败留下的特殊键，都不调用 ``execute``。
钩子可以改参数或拒绝。工具自己抛出的异常写成失败结果，不中断循环。
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from contextvars import ContextVar
from itertools import groupby

from vector_harness.agent.core.hooks import DENY, HANDLED, HookBus
from vector_harness.agent.core.session import Session
from vector_harness.agent.core.tool_names import resolve
from vector_harness.agent.types import (
    INVALID_TOOL_ARGUMENTS,
    EventKind,
    Message,
    ProviderEvent,
    Role,
    Tool,
    ToolCall,
    ToolHook,
)

current_tool_call_id: ContextVar[str] = ContextVar("current_tool_call_id", default="")
_logger = logging.getLogger(__name__)


def rejection_reason(call: ToolCall, known_names: set[str]) -> str | None:
    """这次调用不能执行时，返回要写入会话的失败文本。可以执行则返回 None。

    ``call.name`` 应当是已经解析过的真实工具名。
    """
    if call.name not in known_names:
        return f"Error: Unknown tool: {call.name}"
    arguments = call.arguments
    if not isinstance(arguments, dict) or INVALID_TOOL_ARGUMENTS in arguments:
        return f"Error: invalid arguments for {call.name}"
    return None


class ToolDispatcher:
    """按当前工具表和钩子执行一组调用，并把每条结果追加进会话。

    ``hooks`` 可以是 ``HookBus``，也可以是旧的 ``ToolHook`` 列表。列表会临时
    包成总线，老调用方不用改。工具相关的四个生命周期事件都在这里触发：
    ``before_tool_use`` / ``after_tool_use`` / ``on_tool_error`` / ``prepare_feedback``。
    """

    def __init__(
        self,
        session: Session,
        tools: list[Tool],
        hooks,
        on_event: Callable[[ProviderEvent], None] | None = None,
    ) -> None:
        self.session = session
        self.tools = tools
        self.bus = _as_bus(hooks)
        self.on_event = on_event

    async def dispatch(self, tool_calls: list[ToolCall]) -> None:
        """仅并发执行显式允许并发的连续同名调用，普通工具作为顺序屏障。

        分组前先把模型写错的工具名解析回真实名字，并把结果写回会话。
        不这么做的话，模型会在历史里看到自己的错名，下一步继续错。
        """
        tool_map = {tool.name: tool for tool in self.tools}
        known = set(tool_map)
        tool_calls = [self._canonical(call, known) for call in tool_calls]
        for name, group in groupby(tool_calls, key=lambda call: call.name):
            calls = list(group)
            limit = getattr(tool_map.get(name), "max_concurrency", 1)
            if not isinstance(limit, int) or limit < 2 or len(calls) == 1:
                for call in calls:
                    current = await self._prepare_call(call, known)
                    if current is not None:
                        await self._execute(current, tool_map[current.name])
                continue
            prepared = []
            for call in calls:
                current = await self._prepare_call(call, known)
                if current is not None:
                    prepared.append(current)
            semaphore = asyncio.Semaphore(limit)

            async def execute_limited(call: ToolCall) -> None:
                async with semaphore:
                    await self._execute(call, tool_map[call.name])

            async with asyncio.TaskGroup() as tasks:
                for call in prepared:
                    tasks.create_task(execute_limited(call))

    async def _prepare_call(self, call: ToolCall, known: set[str]) -> ToolCall | None:
        reason = rejection_reason(call, known)
        handled: str | None = None
        if reason is None:
            call, reason, handled = await self._prepare(call)
        if handled is not None:
            self.session.append(Message(role=Role.TOOL, content=handled, tool_call_id=call.id))
            self._emit_result(call, handled)
            return None
        if reason is not None:
            self._append_error(call, reason)
            self._emit_result(call, reason, is_error=True)
            return None
        return call

    async def _execute(self, call: ToolCall, tool: Tool) -> None:
        if self.on_event is not None:
            self.on_event(ProviderEvent(
                kind=EventKind.TOOL_EXECUTION_START,
                name=call.name,
                tool_call_id=call.id,
            ))
        token = current_tool_call_id.set(call.id)
        try:
            output = await tool.execute(call.arguments)
        except Exception as exc:
            self._append_error(call, str(exc))
            self._emit_result(call, str(exc), is_error=True)
            await self.bus.trigger("on_tool_error", call, exc, self.session.load())
        else:
            result = Message(
                role=Role.TOOL,
                content=output + self._todo_reminder(call),
                tool_call_id=call.id,
            )
            self.session.append(result)
            callback = getattr(tool, "after_result_persisted", None)
            if callback is not None:
                try:
                    callback(call, result)
                except Exception:
                    _logger.warning("Tool result persisted, but derived-state notification failed for %s", call.name)
            await self.bus.trigger("after_tool_use", call, result, self.session.load())
            await self.bus.trigger("prepare_feedback", result, self.session.load())
            self._emit_result(call, output)
        finally:
            current_tool_call_id.reset(token)

    def _todo_reminder(self, call: ToolCall) -> str:
        """待办没做完时，在普通工具结果末尾提醒一句。

        模型跑起来容易忘记自己排过队，而 ``update_todos`` 只在自己被调用时
        才出现在眼前。每步都提一句比让模型自己想起来的成本低得多，也不需要
        新增工具。``update_todos`` 自己的返回值已经带清单，不再重复。
        """
        if call.name == "update_todos":
            return ""
        for tool in self.tools:
            unfinished = getattr(tool, "unfinished", None)
            if not callable(unfinished):
                continue
            try:
                items = unfinished()
            except Exception:
                return ""
            if not items:
                return ""
            active = next((item for item in items if item["status"] == "in_progress"), items[0])
            return (
                f"\n\n[待办提醒] 还有 {len(items)} 项未完成，"
                f"下一项：{active['id']}. {active['content']}。"
                "做完请调 update_todos 更新状态。"
            )
        return ""

    def _emit_result(self, call: ToolCall, text: str, *, is_error: bool = False) -> None:
        if self.on_event is not None:
            self.on_event(ProviderEvent(
                kind=EventKind.TOOL_RESULT,
                text=text,
                tool_call_id=call.id,
                name="error" if is_error else "",
            ))

    def _append_error(self, call: ToolCall, content: str) -> None:
        self.session.append(
            Message(
                role=Role.TOOL,
                content=content,
                tool_call_id=call.id,
                is_error=True,
            )
        )

    def _canonical(self, call: ToolCall, known: set[str]) -> ToolCall:
        """解析工具名并写回含这次调用的助手消息。解析不出来时原样返回。"""
        resolved = resolve(call.name, known)
        if resolved is None or resolved == call.name:
            return call
        renamed = ToolCall(id=call.id, name=resolved, arguments=call.arguments)
        messages = self.session.load()
        for message in reversed(messages):
            if message.role != Role.ASSISTANT or not message.tool_calls:
                continue
            for stored in message.tool_calls:
                if stored.id != call.id:
                    continue
                stored.name = resolved
                self.session.replace_all(messages)
                return renamed
        return renamed

    def _persist_arguments(self, call: ToolCall) -> None:
        """把改写后的参数写回含有这次调用的助手消息。"""
        messages = self.session.load()
        for message in reversed(messages):
            if message.role != Role.ASSISTANT or not message.tool_calls:
                continue
            for stored in message.tool_calls:
                if stored.id != call.id:
                    continue
                stored.arguments = dict(call.arguments)
                self.session.replace_all(messages)
                return

    async def _prepare(self, call: ToolCall) -> tuple[ToolCall, str | None, str | None]:
        """跑一次 ``before_tool_use``。

        返回 ``(call, reason, handled)``：
        - ``reason`` 不是 None：不执行，这段文字写成失败结果
        - ``handled`` 不是 None：钩子自己产出了结果，不执行，直接写回会话
        - 都是 None：照常执行

        参数改写先落盘再判拒绝：钩子既改参数又拒绝时，历史里留下的是改后的
        参数，模型的下一步据此纠正。总线保证第一个 deny / handled 短路后面的
        钩子，总线自己的异常只记日志。
        """
        outcome = await self.bus.trigger("before_tool_use", call, self.session.load())
        current = call
        if outcome.arguments is not None:
            if not isinstance(outcome.arguments, dict):
                return current, f"Error: invalid arguments for {current.name}", None
            current = ToolCall(
                id=current.id,
                name=current.name,
                arguments=outcome.arguments,
            )
            self._persist_arguments(current)
        if outcome.action == HANDLED:
            text = outcome.result if isinstance(outcome.result, str) else str(outcome.result)
            return current, None, text
        if outcome.action == DENY and outcome.reason:
            return current, outcome.reason, None
        return current, None, None


class _LegacyToolHooks:
    """把旧的 ``ToolHook`` 列表包成总线。

    ``Loop`` 里已有同样的桥接；这里留一份是因为测试和嵌入方会直接构造
    ``ToolDispatcher``，不该逼它们先建总线。
    """

    def __init__(self, hooks: list[ToolHook]) -> None:
        from vector_harness.agent.core.loop import _LegacyToolHook

        self.bus = HookBus()
        for hook in hooks:
            self.bus.add("before_tool_use", _LegacyToolHook(hook))

    async def trigger(self, event: str, *args):
        return await self.bus.trigger(event, *args)


def _as_bus(hooks):
    """``HookBus`` 原样用；``ToolHook`` 列表包一层；None 变成空总线。"""
    if isinstance(hooks, HookBus):
        return hooks
    if not hooks:
        return HookBus()
    return _LegacyToolHooks(list(hooks))
