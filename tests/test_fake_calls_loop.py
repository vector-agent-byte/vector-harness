from __future__ import annotations

import asyncio

from vector_harness.agent.core.loop import Loop
from vector_harness.agent.core.session import Session
from vector_harness.agent.types import Role, RunStatus, ToolCall
from tests.scripted import ScriptedProvider, ScriptedTurn


class EchoTool:
    name = "read_file"
    description = "read"
    parameters = {}

    async def execute(self, arguments: dict) -> str:
        return "contents"


def _loop(provider: ScriptedProvider, **kwargs) -> Loop:
    return Loop(
        provider=provider,
        tools=[EchoTool()],
        session=Session.in_memory(),
        system="sys",
        **kwargs,
    )


def test_fake_call_triggers_correction_then_succeeds():
    provider = ScriptedProvider(turns=[
        ScriptedTurn(content='<invoke name="read_file">{"path": "x"}</invoke>'),
        ScriptedTurn(content="好的，我不该那样写。"),
    ])
    loop = _loop(provider)

    result = asyncio.run(loop.run("读文件"))

    assert result.status == RunStatus.COMPLETE
    assert result.text == "好的，我不该那样写。"
    assert len(provider.calls) == 2
    roles = [m.role for m in loop.session.load()]
    assert roles == ["user", "assistant", "user", "assistant"]
    correction = loop.session.load()[2].content
    assert "工具调用通道" in correction


def test_fake_call_gives_up_after_max_strikes():
    fake = ScriptedTurn(content='<invoke name="read_file"></invoke>')
    provider = ScriptedProvider(turns=[fake, fake, fake])
    loop = _loop(provider, max_fake_calls=2)

    result = asyncio.run(loop.run("读文件"))

    assert result.status == RunStatus.ERROR
    assert "正文里" in result.text
    assert len(provider.calls) == 3


def test_real_tool_call_is_unaffected():
    provider = ScriptedProvider(turns=[
        ScriptedTurn(tool_calls=[ToolCall(id="1", name="read_file", arguments={})]),
        ScriptedTurn(content="done"),
    ])
    loop = _loop(provider)

    result = asyncio.run(loop.run("读文件"))

    assert result.status == RunStatus.COMPLETE
    assert result.text == "done"


def test_fake_counter_resets_after_real_tool_call():
    provider = ScriptedProvider(turns=[
        ScriptedTurn(content='<invoke name="read_file"></invoke>'),
        ScriptedTurn(tool_calls=[ToolCall(id="1", name="read_file", arguments={})]),
        ScriptedTurn(content='<invoke name="read_file"></invoke>'),
        ScriptedTurn(content="ok"),
    ])
    loop = _loop(provider, max_fake_calls=1)

    result = asyncio.run(loop.run("读文件"))

    assert result.status == RunStatus.COMPLETE
    assert result.text == "ok"


def test_fenced_example_does_not_trigger_correction():
    text = '格式如下：\n```\n<invoke name="read_file"></invoke>\n```\n就这样。'
    provider = ScriptedProvider(turns=[ScriptedTurn(content=text)])
    loop = _loop(provider)

    result = asyncio.run(loop.run("讲解用法"))

    assert result.status == RunStatus.COMPLETE
    assert result.text == text
