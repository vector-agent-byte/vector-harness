"""支持多个会话并发运行。

每个会话有独立的 _RunHandle，包含取消信号、子进程表和事件循环引用。
HTTP 处理器调用 acquire(session_id) 占住那个会话，结束时 release(session_id)。
"""

from __future__ import annotations

import asyncio
import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from vector_harness.agent.core.session import Session
from vector_harness.agent.tools.shell import Shell, signal_kill
from vector_harness.agent.types import Message, ProviderEvent, Role
from vector_harness.agent.infrastructure.children import ChildTrace
from vector_harness.agent.infrastructure.activity import RunActivity
from vector_harness.agent.infrastructure.sessions import begin_run, finish_run, session_skills

_logger = logging.getLogger("vector_harness.web")

# 技能命令注入之后，交给循环的那条用户消息。真实内容在上一步已经落盘。
SKILL_COMMAND_INPUT = "[SYSTEM] 按上面的技能说明执行。"


@dataclass(frozen=True, kw_only=True)
class RunSettings:
    """启动服务时定下来、每一轮都要用到的装配参数。

    ``workspace`` 同时是会话目录的根，页面不能改。工具的工作目录由
    ``workdir`` 提供，可以随页面切换。
    """

    workspace: Path
    workdir: Callable[[], Path]
    skills_dir: Path | None = None
    # 网页端把全局技能目录和项目技能目录都放进来；``skills_dir`` 只放一个，
    # slash 命令要在这两处都找得到技能。
    skill_dirs: tuple[Path, ...] = ()
    memory_path: Path | None = None
    memory_dir: Path | None = None
    memory_update: bool = False
    compact: bool = False
    plan: bool = False
    reflect: bool = False
    goal: bool = False
    goal_max_turns: int = 20
    subagents: bool = False
    time_machine: bool = False
    max_steps: int = 25


@dataclass
class _RunHandle:
    """单次会话运行的所有可变状态。"""

    cancel: threading.Event
    processes: list
    process_lock: threading.Lock
    run_loop: asyncio.AbstractEventLoop | None = None
    run_task: asyncio.Task | None = None


class RunManager:
    """多个会话可并发运行。``running_ids`` 是正在跑的会话 id 集合。"""

    def __init__(
        self,
        settings: RunSettings,
        provider: object,
        emit: Callable[[ProviderEvent], None] | None = None,
        *,
        agent_factory: Callable,
    ) -> None:
        self.settings = settings
        self.provider = provider
        self.config_lock = threading.RLock()
        self.agent_factory = agent_factory
        self.emit = emit
        self._running: dict[str, _RunHandle] = {}
        self._running_lock = threading.Lock()
        self.activity = RunActivity()

    @property
    def running_id(self) -> str | None:
        """兼容旧接口：返回第一个正在跑的会话 id，没有时返回 None。"""
        with self._running_lock:
            return next(iter(self._running), None)

    @property
    def running_ids(self) -> frozenset[str]:
        with self._running_lock:
            return frozenset(self._running)

    def runtime_snapshot(self, session_id: str) -> dict | None:
        return self.activity.snapshot(session_id)

    def acquire(self, session_id: str) -> bool:
        """占住这个会话的运行位。同一会话已在跑时返回 False，调用方回 409。"""
        with self._running_lock:
            if session_id in self._running:
                return False
            self._running[session_id] = _RunHandle(
                cancel=threading.Event(),
                processes=[],
                process_lock=threading.Lock(),
            )
            return True

    def release(self, session_id: str) -> None:
        with self._running_lock:
            self._running.pop(session_id, None)

    def run(
        self,
        session_id: str,
        session_path: Path,
        text: str,
        *,
        plan: bool,
        reflect: bool,
        subagents: bool = False,
        emit: Callable[[ProviderEvent], None] | None = None,
        ready: Callable[[], None] = lambda: None,
    ) -> tuple[str, str]:
        """跑一轮并把结果写进会话。调用方先 ``acquire``，结束时 ``release``。

        返回 ``(status, text)``。停止时 status 是 ``"stopped"``，text 留空。
        """
        workspace = self.settings.workspace
        handle = self._running[session_id]
        self.activity.start(session_id)
        _logger.info("run start  session=%s text=%.120r", session_id, text)
        fragment: list[str] = []
        child_trace = ChildTrace(session_path)
        event_sink = emit or self.emit

        def on_event(event: ProviderEvent) -> None:
            self.activity.record(session_id, event)
            child_trace.record(event)
            if event.kind == "tool_call_end" and event.origin != "child":
                fragment.clear()
            elif event.kind == "text_delta" and event.origin != "child" and event.text:
                fragment.append(event.text)
            if event_sink is not None:
                event_sink(event)

        status = "error"
        try:
            begin_run(workspace, session_id)
            ready()
            agent = self._build(session=Session(session_path), handle=handle,
                                plan=plan, reflect=reflect, subagents=subagents)
            agent.loop.on_event = on_event
            if self._inject_skill_command(session_path, text):
                # 正文已经作为历史写给模型了，模型看到的是技能说明 + "请继续"，
                # 不再是 "/名字 参数" 这条命令本身。
                text = SKILL_COMMAND_INPUT
            result = asyncio.run(self._drive(lambda: agent.run(text), fragment, session_path, handle))
            status = "stopped" if result is None else result.status
            content = "" if result is None else result.text
            if status == "error":
                _logger.error("run_result error: %s", content or "(no detail)")
            else:
                _logger.info("run_result status=%s", status)
            return status, content
        finally:
            try:
                child_trace.finish(status)
                finish_run(workspace, session_id)
            finally:
                self.activity.finish(session_id, status)
                _logger.info("run finish session=%s", session_id)

    def _inject_skill_command(self, session_path: Path, text: str) -> bool:
        """``/技能名 参数`` 直接把技能正文写进历史。返回是否命中。

        用户输入保持原样留在会话里（页面上看得见自己敲的命令），后面紧跟
        assistant(正文) + user("请继续")。循环再追加一条用户消息，正好把
        交替补齐。技能不存在时什么都不做，让它当普通消息走下去 —— 用户在
        聊天框里说一句以斜杠开头的话，本来就不该报错。
        """
        from vector_harness.agent.patterns.skills import Skills, parse_skill_command

        parsed = parse_skill_command(text)
        if parsed is None:
            return False
        directories = self.settings.skill_dirs or (
            (self.settings.skills_dir,) if self.settings.skills_dir is not None else ()
        )
        if not directories:
            return False
        messages = Skills(list(directories)).injection(*parsed)
        if messages is None:
            return False
        session = Session(session_path)
        session.append(Message(role=Role.USER, content=text))
        for message in messages:
            session.append(message)
        _logger.info("skill command injected: %s", parsed[0])
        return True

    def stop(self, session_id: str) -> bool:
        """停下正在跑的那个会话。不在跑时返回 False。"""
        with self._running_lock:
            handle = self._running.get(session_id)
        if handle is None:
            return False
        handle.cancel.set()
        self.activity.request_stop(session_id)
        with handle.process_lock:
            procs = list(handle.processes)
        for proc in procs:
            signal_kill(proc)
        loop = handle.run_loop
        task = handle.run_task
        if loop is not None and task is not None and not task.done():
            loop.call_soon_threadsafe(task.cancel)
        return True

    def _build(self, *, session: Session, handle: _RunHandle, plan: bool, reflect: bool, subagents: bool = False):
        """按这一份会话选中的技能装配这一轮。"""
        settings = self.settings
        chosen = session_skills(settings.workspace, session.path.stem)
        with self.config_lock:
            provider = self.provider
            workdir = settings.workdir()
        agent = self.agent_factory(
            provider=provider,
            workspace=workdir,
            session=session,
            skills_dir=settings.skills_dir if chosen != [] else None,
            skill_names=chosen,
            memory_path=settings.memory_path,
            memory_dir=settings.memory_dir,
            memory_update=settings.memory_update,
            compact=settings.compact,
            plan=plan,
            reflect=reflect,
            goal=settings.goal,
            goal_max_turns=settings.goal_max_turns,
            subagents=settings.subagents or subagents,
            time_machine=settings.time_machine,
            max_steps=settings.max_steps,
        )
        for tool in agent.loop.tools:
            if isinstance(tool, Shell):
                tool.cancel = handle.cancel
                tool.processes = handle.processes
                tool.process_lock = handle.process_lock
        return agent

    async def _drive(self, turn, fragment: list[str], session_path: Path, handle: _RunHandle):
        """在事件循环里跑这一轮。被取消时补上已流出的正文。"""
        handle.run_loop = asyncio.get_running_loop()
        handle.run_task = asyncio.current_task()
        try:
            if handle.cancel.is_set():
                self._keep_partial(session_path, "".join(fragment))
                return None
            return await turn()
        except asyncio.CancelledError:
            self._keep_partial(session_path, "".join(fragment))
            return None
        finally:
            handle.run_task = None
            handle.run_loop = None

    @staticmethod
    def _keep_partial(session_path: Path, text: str) -> None:
        """停止时把还没写入会话的正文补上。已经落盘的不再写一遍。"""
        if text == "":
            return
        session = Session(session_path)
        messages = session.load()
        if messages and messages[-1].role == Role.ASSISTANT and messages[-1].content == text:
            return
        session.append(Message(role=Role.ASSISTANT, content=text))
