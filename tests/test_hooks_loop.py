from __future__ import annotations

import asyncio

from vector_harness.agent.core.hooks import HookBus, deny, handled, rewrite
from vector_harness.agent.core.loop import Loop
from vector_harness.agent.core.session import Session
from vector_harness.agent.types import Message, RunStatus, ToolCall
from tests.scripted import ScriptedProvider, ScriptedTurn


class _Echo:
    """把收到的参数原样回显，方便断言钩子改写的参数真的传到了工具里。"""

    name = "echo"
    description = ""
    parameters = {"type": "object", "properties": {}}

    def __init__(self) -> None:
        self.seen: list[dict] = []

    async def execute(self, arguments: dict) -> str:
        self.seen.append(dict(arguments))
        return "echoed"


class _Boom:
    name = "boom"
    description = ""
    parameters = {"type": "object", "properties": {}}

    async def execute(self, arguments: dict) -> str:
        raise RuntimeError("tool exploded")


def _loop(turns, tools, hooks: HookBus | None = None) -> Loop:
    session = Session.in_memory()
    return Loop(
        provider=ScriptedProvider(turns=list(turns)),
        tools=tools,
        session=session,
        system="s",
        hooks=hooks,
        max_steps=5,
    )


def _call(name: str, **arguments) -> ScriptedTurn:
    return ScriptedTurn(tool_calls=[ToolCall(id="c1", name=name, arguments=arguments)])


def test_run_fires_start_and_complete():
    seen: list[str] = []
    hooks = HookBus()
    hooks.add("on_start", lambda text: seen.append(f"start:{text}"))
    hooks.add("on_complete", lambda result: seen.append(f"end:{result.status}"))

    loop = _loop([ScriptedTurn(content="hi")], [], hooks)
    result = asyncio.run(loop.run("hello"))

    assert result.status == RunStatus.COMPLETE
    assert seen == ["start:hello", f"end:{RunStatus.COMPLETE}"]


def test_iteration_and_think_fire_per_step():
    steps: list[int] = []
    thinks: list[str] = []
    hooks = HookBus()
    hooks.add("on_iteration", lambda step: steps.append(step))
    hooks.add("before_think", lambda system: thinks.append(system))

    loop = _loop([_call("echo"), ScriptedTurn(content="done")], [_Echo()], hooks)
    asyncio.run(loop.run("go"))

    assert steps == [1, 2]
    assert thinks == ["s", "s"]


def test_on_start_can_short_circuit_the_run():
    hooks = HookBus()
    hooks.add("on_start", lambda text: handled("拒绝执行"))

    loop = _loop([ScriptedTurn(content="never")], [], hooks)
    result = asyncio.run(loop.run("go"))

    assert result.status == RunStatus.COMPLETE
    assert result.text == "拒绝执行"
    assert result.steps == 0
    assert loop.provider.calls == []       # 一次模型请求都没发


def test_deny_writes_error_and_skips_the_tool():
    tool = _Echo()
    hooks = HookBus()
    hooks.add("before_tool_use", lambda call: deny("not allowed"))

    loop = _loop([_call("echo"), ScriptedTurn(content="done")], [tool], hooks)
    asyncio.run(loop.run("go"))

    assert tool.seen == []
    tool_messages = [m for m in loop.session.load() if m.role == "tool"]
    assert tool_messages[0].content == "not allowed"
    assert tool_messages[0].is_error is True


def test_handled_writes_hook_result_instead_of_running():
    tool = _Echo()
    hooks = HookBus()
    hooks.add("before_tool_use", lambda call: handled("from cache"))

    loop = _loop([_call("echo"), ScriptedTurn(content="done")], [tool], hooks)
    asyncio.run(loop.run("go"))

    assert tool.seen == []
    body = [m.content for m in loop.session.load() if m.role == "tool"]
    assert body == ["from cache"]


def test_rewrite_reaches_the_tool_and_the_session():
    tool = _Echo()
    hooks = HookBus()
    hooks.add("before_tool_use", lambda call: rewrite({"text": "rewritten"}))

    loop = _loop([_call("echo", text="original"), ScriptedTurn(content="done")], [tool], hooks)
    asyncio.run(loop.run("go"))

    assert tool.seen == [{"text": "rewritten"}]
    assistant = [m for m in loop.session.load() if m.role == "assistant" and m.tool_calls]
    assert assistant[0].tool_calls[0].arguments == {"text": "rewritten"}


def test_tool_error_event_fires_on_exception():
    errors: list[str] = []
    hooks = HookBus()
    hooks.add("on_tool_error", lambda call, exc: errors.append(str(exc)))

    loop = _loop([_call("boom"), ScriptedTurn(content="done")], [_Boom()], hooks)
    asyncio.run(loop.run("go"))

    assert errors == ["tool exploded"]


def test_after_tool_use_and_prepare_feedback_fire_on_success():
    seen: list[str] = []
    hooks = HookBus()
    hooks.add("after_tool_use", lambda call, result: seen.append(f"after:{result.content}"))
    hooks.add("prepare_feedback", lambda result: seen.append(f"feedback:{result.content}"))

    loop = _loop([_call("echo"), ScriptedTurn(content="done")], [_Echo()], hooks)
    asyncio.run(loop.run("go"))

    assert seen == ["after:echoed", "feedback:echoed"]


def test_legacy_tool_hooks_still_run_through_the_bus():
    from vector_harness.agent.types import ToolHookResult

    class _Deny:
        async def before_execute(self, call, messages):
            return ToolHookResult(deny="legacy block")

    tool = _Echo()
    session = Session.in_memory()
    loop = Loop(
        provider=ScriptedProvider(turns=[_call("echo"), ScriptedTurn(content="done")]),
        tools=[tool],
        session=session,
        system="s",
        tool_hooks=[_Deny()],
        max_steps=5,
    )
    asyncio.run(loop.run("go"))

    assert tool.seen == []
    assert [m.content for m in session.load() if m.role == "tool"] == ["legacy block"]


def test_hooks_registered_after_construction_are_seen():
    """总线挂在 loop 上，构造之后再 add 也要生效。"""
    tool = _Echo()
    loop = _loop([_call("echo"), ScriptedTurn(content="done")], [tool])
    loop.hooks.add("before_tool_use", lambda call: deny("late deny"))

    asyncio.run(loop.run("go"))

    assert tool.seen == []
    assert [m.content for m in loop.session.load() if m.role == "tool"] == ["late deny"]
