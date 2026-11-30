from __future__ import annotations

import asyncio

import pytest

from vector_harness.agent.core.hooks import (
    HOOK_EVENTS,
    HookBus,
    HookOutcome,
    deny,
    handled,
    rewrite,
)


def _trigger(hooks: HookBus, event: str, *args) -> HookOutcome:
    return asyncio.run(hooks.trigger(event, *args))


def test_all_events_registered_by_default():
    hooks = HookBus()
    assert set(HOOK_EVENTS) == {event for event in hooks._hooks}
    for event in HOOK_EVENTS:
        assert hooks.has_hooks(event) is False


def test_unknown_event_name_is_rejected():
    hooks = HookBus()
    with pytest.raises(ValueError):
        hooks.add("before_tool", lambda: None)
    with pytest.raises(ValueError):
        hooks.remove("nope", lambda: None)
    with pytest.raises(ValueError):
        _trigger(hooks, "nope")


def test_sync_and_async_hooks_both_work():
    hooks = HookBus()
    seen: list[str] = []

    def sync_hook(call):
        seen.append("sync")

    async def async_hook(call):
        seen.append("async")

    hooks.add("before_tool_use", sync_hook)
    hooks.add("before_tool_use", async_hook)

    assert _trigger(hooks, "before_tool_use", object()) == HookOutcome()
    assert seen == ["sync", "async"]


def test_hooks_may_declare_fewer_parameters():
    hooks = HookBus()
    seen: list[str] = []
    # 浏览器里的钩子常写成无参 lambda，多传的位置参数要被丢掉而不是报错。
    hooks.add("on_iteration", lambda: seen.append("no-arg"))
    hooks.add("on_iteration", lambda step: seen.append(f"step={step}"))

    _trigger(hooks, "on_iteration", 3, ["ignored"])

    assert seen == ["no-arg", "step=3"]


def test_first_deny_short_circuits_the_chain():
    hooks = HookBus()
    seen: list[str] = []

    def first(call):
        seen.append("first")
        return deny("blocked by rule")

    def second(call):
        seen.append("second")
        return HookOutcome()

    hooks.add("before_tool_use", first)
    hooks.add("before_tool_use", second)

    outcome = _trigger(hooks, "before_tool_use", object())

    assert outcome.action == "deny"
    assert outcome.reason == "blocked by rule"
    assert seen == ["first"]


def test_handled_stops_later_hooks():
    hooks = HookBus()
    seen: list[str] = []

    hooks.add("before_tool_use", lambda: (seen.append("a"), handled("cached"))[1])
    hooks.add("before_tool_use", lambda: seen.append("b"))

    outcome = _trigger(hooks, "before_tool_use", object())

    assert outcome.action == "handled"
    assert outcome.result == "cached"
    assert seen == ["a"]


def test_rewrite_arguments_accumulate_but_do_not_stop():
    hooks = HookBus()
    seen: list[str] = []

    hooks.add("before_tool_use", lambda call: rewrite({"path": "/safe"}))
    hooks.add("before_tool_use", lambda call: seen.append("still ran"))

    outcome = _trigger(hooks, "before_tool_use", object())

    assert outcome.arguments == {"path": "/safe"}
    assert seen == ["still ran"]


def test_later_rewrite_does_not_override_earlier_one():
    hooks = HookBus()
    hooks.add("before_tool_use", lambda: rewrite({"first": True}))
    hooks.add("before_tool_use", lambda: rewrite({"second": True}))

    assert _trigger(hooks, "before_tool_use").arguments == {"first": True}


def test_observe_only_events_ignore_verdicts():
    for event in ("on_complete", "prepare_feedback", "before_think", "session_rollback"):
        hooks = HookBus()
        hooks.add(event, lambda: deny("should not matter"))
        assert _trigger(hooks, event) == HookOutcome()


def test_hook_exceptions_are_swallowed():
    hooks = HookBus()
    seen: list[str] = []

    def broken():
        raise RuntimeError("hook bug")

    hooks.add("before_tool_use", broken)
    hooks.add("before_tool_use", lambda: seen.append("survived"))

    outcome = _trigger(hooks, "before_tool_use")

    assert outcome == HookOutcome()
    assert seen == ["survived"]


def test_non_outcome_return_values_are_ignored():
    hooks = HookBus()
    hooks.add("before_tool_use", lambda: "just a string")
    assert _trigger(hooks, "before_tool_use") == HookOutcome()


def test_remove_and_clear():
    hooks = HookBus()
    hook = lambda: None
    hooks.add("on_start", hook)
    assert hooks.has_hooks("on_start") is True

    assert hooks.remove("on_start", hook) is True
    assert hooks.remove("on_start", hook) is False
    assert hooks.has_hooks("on_start") is False

    hooks.add("on_start", hook)
    hooks.add("on_complete", hook)
    hooks.clear()
    assert hooks.has_hooks("on_start") is False
    assert hooks.has_hooks("on_complete") is False
