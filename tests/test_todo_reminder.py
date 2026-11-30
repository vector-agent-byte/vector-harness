from __future__ import annotations

import asyncio

from vector_harness.agent.core.loop import Loop
from vector_harness.agent.core.session import Session
from vector_harness.agent.tools.update_todos import UpdateTodosTool
from vector_harness.agent.types import RunStatus, ToolCall
from tests.scripted import ScriptedProvider, ScriptedTurn


class _Echo:
    name = "echo"
    description = ""
    parameters = {"type": "object", "properties": {}}

    async def execute(self, arguments: dict) -> str:
        return "echoed"


def _loop(turns, tools, session: Session | None = None) -> Loop:
    return Loop(
        provider=ScriptedProvider(turns=list(turns)),
        tools=tools,
        session=session if session is not None else Session.in_memory(),
        system="s",
        max_steps=10,
    )


def _todo_turn(todos) -> ScriptedTurn:
    return ScriptedTurn(tool_calls=[ToolCall(id="t", name="update_todos", arguments={"todos": todos})])


def _echo_turn(call_id: str = "e") -> ScriptedTurn:
    return ScriptedTurn(tool_calls=[ToolCall(id=call_id, name="echo", arguments={})])


def _tool_results(loop: Loop) -> list[str]:
    return [m.content for m in loop.session.load() if m.role == "tool"]


def test_reminder_appears_when_todos_remain():
    todos = [{"id": 1, "content": "写测试", "status": "in_progress"}]
    session = Session.in_memory()
    loop = _loop(
        [_todo_turn(todos), _echo_turn(), ScriptedTurn(content="done")],
        [_Echo(), UpdateTodosTool(session)],
        session,
    )

    asyncio.run(loop.run("go"))

    results = _tool_results(loop)
    assert results[0].startswith('{"kind"')          # update_todos 自己不加提醒
    assert "待办提醒" in results[1]
    assert "1. 写测试" in results[1]


def test_no_reminder_when_everything_is_completed():
    todos = [{"id": 1, "content": "写测试", "status": "completed"}]
    session = Session.in_memory()
    loop = _loop(
        [_todo_turn(todos), _echo_turn(), ScriptedTurn(content="done")],
        [_Echo(), UpdateTodosTool(session)],
        session,
    )

    asyncio.run(loop.run("go"))

    assert "待办提醒" not in _tool_results(loop)[1]


def test_no_reminder_without_a_todo_tool():
    loop = _loop([_echo_turn(), ScriptedTurn(content="done")], [_Echo()])

    asyncio.run(loop.run("go"))

    assert _tool_results(loop) == ["echoed"]


def test_reminder_names_the_in_progress_item_over_later_ones():
    todos = [
        {"id": 1, "content": "第一步", "status": "completed"},
        {"id": 2, "content": "正在做", "status": "in_progress"},
        {"id": 3, "content": "还没开始", "status": "pending"},
    ]
    session = Session.in_memory()
    loop = _loop(
        [_todo_turn(todos), _echo_turn(), _echo_turn("e2"), ScriptedTurn(content="done")],
        [_Echo(), UpdateTodosTool(session)],
        session,
    )

    asyncio.run(loop.run("go"))

    reminder = next(r for r in _tool_results(loop) if "待办提醒" in r)
    assert "还有 2 项未完成" in reminder
    assert "2. 正在做" in reminder


def test_broken_unfinished_is_ignored():
    class _Broken:
        name = "echo"
        description = ""
        parameters = {"type": "object", "properties": {}}

        def unfinished(self):
            raise RuntimeError("broken")

        async def execute(self, arguments: dict) -> str:
            return "ok"

    loop = _loop([_echo_turn(), ScriptedTurn(content="done")], [_Broken()])

    result = asyncio.run(loop.run("go"))

    assert result.status == RunStatus.COMPLETE
    assert _tool_results(loop) == ["ok"]
