from __future__ import annotations

import asyncio

import pytest

from vector_harness.agent.core.retry import (
    FALLBACK_ACTIVE,
    PRIMARY_OK,
    PROBING,
    RetryPolicy,
    RetryingProvider,
    RetryState,
    wrap_with_retry,
)
from vector_harness.agent.types import ProviderError, ProviderEvent


def _text(text: str) -> ProviderEvent:
    return ProviderEvent(kind="text_delta", text=text)


def _tool(name: str = "read_file", args: dict | None = None) -> ProviderEvent:
    return ProviderEvent(kind="tool_call_end", name=name, tool_call_id="t1", arguments=args if args is not None else {})


class FlakyProvider:
    """前 N 次调用抛异常或返回坏内容，之后正常。"""

    def __init__(self, outcomes: list, *, model: str = "primary-model") -> None:
        self.outcomes = list(outcomes)
        self.model = model
        self.calls = 0

    async def stream(self, *, system, messages, tools):
        self.calls += 1
        if not self.outcomes:
            yield _text("ok")
            return
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        for event in outcome:
            yield event


def _run(provider, sleep=None) -> list:
    sleeps: list[float] = []

    async def fake_sleep(seconds):
        sleeps.append(seconds)

    async def collect():
        out = []
        async for event in provider.stream(system="s", messages=[], tools=[]):
            out.append(event)
        return out

    events = asyncio.run(collect())
    if sleep is not None:
        sleep.extend(sleeps)
    return events


def test_success_passes_through():
    provider = RetryingProvider(FlakyProvider([[_text("hello")]]))
    events = _run(provider)
    assert [e.text for e in events] == ["hello"]
    assert provider.state.status == PRIMARY_OK


def test_retries_after_provider_error_then_succeeds():
    sleeps: list[float] = []
    provider = RetryingProvider(
        FlakyProvider([ProviderError("boom"), [_text("ok")]]),
        sleep=_make_sleep(sleeps),
    )
    events = _run(provider)
    assert [e.text for e in events] == ["ok"]
    assert len(sleeps) == 1


def _make_sleep(bucket):
    async def fake_sleep(seconds):
        bucket.append(seconds)
    return fake_sleep


def _run_with_tools(provider, tools) -> list:
    async def collect():
        return [e async for e in provider.stream(system="s", messages=[], tools=tools)]

    return asyncio.run(collect())


def test_empty_response_is_treated_as_failure_and_retried():
    sleeps: list[float] = []
    provider = RetryingProvider(
        FlakyProvider([[], [_text("recovered")]]),
        sleep=_make_sleep(sleeps),
    )
    events = _run(provider)
    assert [e.text for e in events] == ["recovered"]
    assert len(sleeps) == 1


def test_thinking_only_is_failure():
    sleeps: list[float] = []
    provider = RetryingProvider(
        FlakyProvider([
            [ProviderEvent(kind="thinking_delta", text="hmm")],
            [_text("answer")],
        ]),
        sleep=_make_sleep(sleeps),
    )
    events = _run(provider)
    assert [e.text for e in events] == ["answer"]


def test_truncated_arguments_is_failure():
    sleeps: list[float] = []
    provider = RetryingProvider(
        FlakyProvider([
            [_tool("read_file", {})],   # read_file 声明了必填 path，空参数算截断
            [_tool("read_file", {"path": "x"})],
        ]),
        sleep=_make_sleep(sleeps),
    )
    schema_tool = type("T", (), {"name": "read_file", "parameters": {"required": ["path"]}})()
    events = _run_with_tools(provider, [schema_tool])
    assert events[-1].arguments == {"path": "x"}
    assert len(sleeps) == 1


def test_gives_up_after_max_retries():
    sleeps: list[float] = []
    provider = RetryingProvider(
        FlakyProvider([ProviderError("down")] * 20),
        policy=RetryPolicy(max_retries=2, retry_delay=0.01),
        sleep=_make_sleep(sleeps),
    )
    with pytest.raises(ProviderError):
        _run(provider)


def test_switches_to_fallback_after_threshold():
    sleeps: list[float] = []
    primary = FlakyProvider([ProviderError("a"), ProviderError("b"), ProviderError("c")])
    fallback = FlakyProvider([[_text("from-fallback")]], model="fallback-model")
    provider = RetryingProvider(
        primary, fallback,
        policy=RetryPolicy(switch_threshold=3, retry_delay=0.01),
        sleep=_make_sleep(sleeps),
    )
    events = _run(provider)
    assert [e.text for e in events] == ["from-fallback"]
    assert provider.state.status == FALLBACK_ACTIVE
    assert primary.calls == 3
    assert fallback.calls == 1


def test_fallback_model_name_reported():
    primary = FlakyProvider([[_text("a")]], model="main")
    provider = RetryingProvider(primary, FlakyProvider([], model="backup"))
    assert provider.model == "main"


def test_probation_after_cooldown_returns_to_primary():
    now = [0.0]
    sleeps: list[float] = []
    primary = FlakyProvider([[_text("main-ok")]], model="main")
    fallback = FlakyProvider([[_text("fb")]], model="backup")
    state = RetryState(status=FALLBACK_ACTIVE, last_switch_at=0.0, fallback_failures=2)
    provider = RetryingProvider(
        primary, fallback,
        policy=RetryPolicy(cooldown=100.0, retry_delay=0.01),
        state=state,
        sleep=_make_sleep(sleeps),
        clock=lambda: now[0],
    )
    now[0] = 200.0  # 冷却已过

    async def collect():
        return [e async for e in provider.stream(system="s", messages=[], tools=[])]

    events = asyncio.run(collect())
    assert [e.text for e in events] == ["main-ok"]
    assert provider.state.status == PRIMARY_OK


def test_fallback_success_keeps_fallback_active():
    """备用模型成功了就继续用它，不要因为一次成功就切回主模型。"""
    primary = FlakyProvider([ProviderError("a"), ProviderError("b"), ProviderError("c")])
    fallback = FlakyProvider([[_text("fb")]], model="backup")
    provider = RetryingProvider(
        primary, fallback,
        policy=RetryPolicy(switch_threshold=3, retry_delay=0.01),
        sleep=_make_sleep([]),
        clock=lambda: 0.0,
    )
    _run(provider)
    assert provider.state.status == FALLBACK_ACTIVE


def test_wrap_with_retry_is_idempotent():
    inner = FlakyProvider([[_text("x")]])
    once = wrap_with_retry(inner)
    twice = wrap_with_retry(once)
    assert once is twice


def test_non_provider_exception_propagates():
    class Boom:
        model = "m"

        async def stream(self, **kwargs):
            raise ValueError("unexpected")
            yield

    provider = RetryingProvider(Boom())
    with pytest.raises(ValueError):
        _run(provider)
