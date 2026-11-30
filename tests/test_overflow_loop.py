from __future__ import annotations

import asyncio

from vector_harness.agent.core.loop import Loop
from vector_harness.agent.core.session import Session
from vector_harness.agent.patterns.compact import Compaction
from vector_harness.agent.types import Message, ProviderError, ProviderEvent, RunStatus
from tests.scripted import ScriptedProvider, ScriptedTurn, summary_json


class OverflowThenOk:
    """第一次请求按厂商的说法拒掉，之后正常。压缩调用单独走一条成功路径。"""

    def __init__(self, *, overflow: str, after: ScriptedTurn, summary: str | None = None) -> None:
        self.overflow = overflow
        self.after = after
        self.summary = summary if summary is not None else summary_json()
        self.main_calls = 0
        self.compress_calls = 0
        self.model = "test-model"

    async def stream(self, *, system, messages, tools):
        if not tools:
            self.compress_calls += 1
            yield ProviderEvent(kind="text_delta", text=self.summary)
            return
        self.main_calls += 1
        if self.main_calls == 1:
            raise ProviderError(self.overflow)
        if self.after.content:
            yield ProviderEvent(kind="text_delta", text=self.after.content)
        for call in self.after.tool_calls or []:
            yield ProviderEvent(kind="tool_call_end", name=call.name,
                                tool_call_id=call.id, arguments=call.arguments)


class _Noop:
    """占位工具。循环带工具时，压缩调用（无工具）才和主请求分得开。"""

    name = "noop"
    description = ""
    parameters = {"type": "object", "properties": {}}

    async def run(self, **kwargs):
        return ""


def _loop(provider, *, compact: bool = True, max_chars: int = 100_000) -> Loop:
    session = Session.in_memory()
    loop = Loop(provider=provider, tools=[_Noop()], session=session, system="s", max_steps=5)
    if compact:
        loop.context_transforms.append(
            Compaction(provider, max_chars=max_chars, keep_last=2, session=session)
        )
    return loop


def _seed(loop: Loop, count: int) -> None:
    for index in range(count):
        loop.session.append(Message(role="user", content=f"m{index} " + "x" * 60))


def test_overflow_triggers_compression_and_retries_same_step():
    provider = OverflowThenOk(
        overflow="HTTP 400: This model's maximum context length is 8192 tokens",
        after=ScriptedTurn(content="done"),
    )
    loop = _loop(provider)
    _seed(loop, 8)

    result = asyncio.run(loop.run("继续"))

    assert result.status == RunStatus.COMPLETE
    assert result.text == "done"
    assert result.steps == 1              # 重试不算新的一步
    assert provider.compress_calls == 1


def test_unrelated_error_does_not_compress():
    provider = OverflowThenOk(overflow="HTTP 429", after=ScriptedTurn(content="x"))
    loop = _loop(provider)
    _seed(loop, 8)

    result = asyncio.run(loop.run("继续"))

    assert result.status == RunStatus.ERROR
    assert provider.compress_calls == 0


def test_without_compaction_overflow_fails_immediately():
    provider = OverflowThenOk(
        overflow="prompt is too long: 250000 tokens > 200000 maximum",
        after=ScriptedTurn(content="x"),
    )
    loop = _loop(provider, compact=False)
    _seed(loop, 8)

    result = asyncio.run(loop.run("继续"))

    assert result.status == RunStatus.ERROR
    assert provider.compress_calls == 0
    assert provider.main_calls == 1


def test_second_overflow_escalates_to_aggressive():
    """standard 压完还不够时再压一层 aggressive，两次之后就放弃。"""

    class AlwaysOverflow:
        model = "test-model"

        def __init__(self) -> None:
            self.compress_modes: list[str] = []
            self.main_calls = 0

        async def stream(self, *, system, messages, tools):
            if not tools:
                self.compress_modes.append("x")
                yield ProviderEvent(kind="text_delta", text=summary_json())
                return
            self.main_calls += 1
            raise ProviderError("context length exceeded")
            yield

    provider = AlwaysOverflow()
    loop = _loop(provider)
    _seed(loop, 12)

    result = asyncio.run(loop.run("继续"))

    assert result.status == RunStatus.ERROR
    assert provider.main_calls == 3        # 原请求 + standard 后 + aggressive 后
    assert len(provider.compress_modes) == 2
