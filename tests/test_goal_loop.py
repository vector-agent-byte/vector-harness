"""tests for patterns/goal.py"""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from vector_harness.agent.patterns.goal import (
    DEFAULT_MAX_TURNS,
    JUDGE_MAX_FAILURES,
    GoalLoop,
    _extract_verdict,
    _judge_context,
)
from vector_harness.agent.types import Message, Role, RunResult, ToolCall

# Keep stable module reference (test_compact.py purges patterns from sys.modules)
import vector_harness.agent.patterns.goal as _goal_module


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def run(coro):
    return asyncio.run(coro)


def _result(status: str = "complete", steps: int = 1, text: str = "done") -> RunResult:
    return RunResult(status=status, text=text, steps=steps, session_path=None)


def _make_session(messages: list[Message] | None = None):
    session = MagicMock()
    session.path = None
    session.load.return_value = messages or []
    return session


def _make_loop(messages: list[Message] | None = None, provider=None):
    loop = MagicMock()
    loop.session = _make_session(messages)
    loop.provider = provider or object()
    loop.on_event = None
    return loop


def _make_inner(loop=None, results: list[RunResult] | None = None):
    inner = MagicMock()
    inner.loop = loop or _make_loop()
    if results:
        inner.run = AsyncMock(side_effect=results)
    else:
        inner.run = AsyncMock(return_value=_result())
    return inner


def _verdict_turn(verdict: str) -> MagicMock:
    """A mock turn where the judge called submit_verdict with the given verdict."""
    call = ToolCall(id="v1", name="submit_verdict", arguments={"verdict": verdict, "reason": "ok"})
    turn = MagicMock()
    turn.tool_calls = [call]
    turn.text = ""
    return turn


def _empty_turn() -> MagicMock:
    """A turn with no submit_verdict call."""
    turn = MagicMock()
    turn.tool_calls = []
    turn.text = "some text"
    return turn


# ---------------------------------------------------------------------------
# _extract_verdict
# ---------------------------------------------------------------------------

def test_extract_verdict_done() -> None:
    turn = _verdict_turn("done")
    assert _extract_verdict(turn) == "done"


def test_extract_verdict_continue() -> None:
    turn = _verdict_turn("continue")
    assert _extract_verdict(turn) == "continue"


def test_extract_verdict_no_call() -> None:
    assert _extract_verdict(_empty_turn()) is None


def test_extract_verdict_wrong_name() -> None:
    call = ToolCall(id="x", name="other_tool", arguments={"verdict": "done"})
    turn = MagicMock()
    turn.tool_calls = [call]
    assert _extract_verdict(turn) is None


def test_extract_verdict_invalid_value() -> None:
    call = ToolCall(id="x", name="submit_verdict", arguments={"verdict": "maybe", "reason": ""})
    turn = MagicMock()
    turn.tool_calls = [call]
    assert _extract_verdict(turn) is None


# ---------------------------------------------------------------------------
# _judge_context
# ---------------------------------------------------------------------------

def test_judge_context_uses_first_user_message() -> None:
    msgs = [
        Message(role=Role.USER, content="fix the bug"),
        Message(role=Role.ASSISTANT, content="done"),
    ]
    ctx = _judge_context(msgs)
    assert "fix the bug" in ctx.content


def test_judge_context_skips_system_continuation() -> None:
    msgs = [
        Message(role=Role.USER, content="[系统] 目标尚未达成。"),
        Message(role=Role.USER, content="fix the bug"),
        Message(role=Role.ASSISTANT, content="done"),
    ]
    ctx = _judge_context(msgs)
    assert "fix the bug" in ctx.content


def test_judge_context_uses_last_assistant_reply() -> None:
    msgs = [
        Message(role=Role.USER, content="task"),
        Message(role=Role.ASSISTANT, content="first reply"),
        Message(role=Role.ASSISTANT, content="final reply"),
    ]
    ctx = _judge_context(msgs)
    assert "final reply" in ctx.content


# ---------------------------------------------------------------------------
# GoalLoop.run — stop conditions
# ---------------------------------------------------------------------------

def test_stops_immediately_when_inner_not_complete() -> None:
    inner = _make_inner(results=[_result(status="error", steps=5)])
    gl = GoalLoop(inner, max_turns=10)
    result = run(gl.run("task"))
    assert result.status == "error"
    assert inner.run.call_count == 1


def test_stops_when_judge_says_done_on_first_turn() -> None:
    inner = _make_inner(results=[_result(status="complete", steps=3)])
    gl = GoalLoop(inner, max_turns=5)
    with patch.object(_goal_module, "collect_turn", new=AsyncMock(return_value=_verdict_turn("done"))):
        result = run(gl.run("task"))
    assert result.status == "complete"
    assert inner.run.call_count == 1  # only one inner run, judge said done


def test_continues_until_done() -> None:
    inner = _make_inner(results=[
        _result(status="complete", steps=2, text="partial"),
        _result(status="complete", steps=2, text="done"),
    ])
    gl = GoalLoop(inner, max_turns=5)
    judge_turns = [_verdict_turn("continue"), _verdict_turn("done")]
    with patch.object(_goal_module, "collect_turn", new=AsyncMock(side_effect=judge_turns)):
        result = run(gl.run("task"))
    assert inner.run.call_count == 2
    assert result.steps == 4  # 2 + 2


def test_respects_max_turns() -> None:
    # Judge always says continue; max_turns=3 means 3 inner runs (initial + 2 more)
    inner = _make_inner(results=[_result(status="complete", steps=1)] * 3)
    gl = GoalLoop(inner, max_turns=3)
    with patch.object(_goal_module, "collect_turn", new=AsyncMock(return_value=_verdict_turn("continue"))):
        result = run(gl.run("task"))
    assert inner.run.call_count == 3
    assert result.steps == 3


def test_max_turns_one_runs_inner_once_and_returns() -> None:
    inner = _make_inner(results=[_result(status="complete", steps=7)])
    gl = GoalLoop(inner, max_turns=1)
    with patch.object(_goal_module, "collect_turn", new=AsyncMock(return_value=_verdict_turn("continue"))):
        result = run(gl.run("task"))
    assert inner.run.call_count == 1  # no room for more turns
    assert result.steps == 7


# ---------------------------------------------------------------------------
# fail-open: judge parse failure
# ---------------------------------------------------------------------------

def test_fail_open_counts_failure_and_continues() -> None:
    inner = _make_inner(results=[
        _result(status="complete", steps=1),
        _result(status="complete", steps=1, text="final"),
    ])
    gl = GoalLoop(inner, max_turns=5)
    judge_turns = [_empty_turn(), _verdict_turn("done")]
    with patch.object(_goal_module, "collect_turn", new=AsyncMock(side_effect=judge_turns)):
        result = run(gl.run("task"))
    assert inner.run.call_count == 2  # one failure didn't stop us


def test_three_consecutive_failures_stop_the_loop() -> None:
    inner = _make_inner(results=[_result(status="complete", steps=1)] * 10)
    gl = GoalLoop(inner, max_turns=20)
    with patch.object(_goal_module, "collect_turn", new=AsyncMock(return_value=_empty_turn())):
        result = run(gl.run("task"))
    # Flow: run(1) → fail → run(2) → fail → run(3) → fail(3rd) → break
    # = JUDGE_MAX_FAILURES total inner runs
    assert inner.run.call_count == JUDGE_MAX_FAILURES
    assert result.status == "complete"


def test_failure_counter_resets_after_success() -> None:
    # 2 failures, then done → should not stop early
    inner = _make_inner(results=[_result(status="complete", steps=1)] * 10)
    gl = GoalLoop(inner, max_turns=20)
    judge_turns = [
        _empty_turn(),   # failure 1
        _empty_turn(),   # failure 2
        _verdict_turn("done"),  # success → stop
    ]
    with patch.object(_goal_module, "collect_turn", new=AsyncMock(side_effect=judge_turns)):
        result = run(gl.run("task"))
    # 1 (initial) + 2 (after each failure) = 3 total inner runs
    assert inner.run.call_count == 3


# ---------------------------------------------------------------------------
# continue prompt injection
# ---------------------------------------------------------------------------

def test_continue_prompt_sent_to_inner() -> None:
    from vector_harness.agent.patterns.goal import _CONTINUE_PROMPT

    inner = _make_inner(results=[
        _result(status="complete", steps=1),
        _result(status="complete", steps=1, text="done now"),
    ])
    gl = GoalLoop(inner, max_turns=5)
    judge_turns = [_verdict_turn("continue"), _verdict_turn("done")]
    with patch.object(_goal_module, "collect_turn", new=AsyncMock(side_effect=judge_turns)):
        run(gl.run("original task"))
    # Second call must use the continue prompt
    second_call_text = inner.run.call_args_list[1][0][0]
    assert second_call_text == _CONTINUE_PROMPT


# ---------------------------------------------------------------------------
# steps accumulate
# ---------------------------------------------------------------------------

def test_steps_accumulate_across_turns() -> None:
    inner = _make_inner(results=[
        _result(status="complete", steps=4),
        _result(status="complete", steps=3),
        _result(status="complete", steps=5),
    ])
    gl = GoalLoop(inner, max_turns=5)
    judge_turns = [
        _verdict_turn("continue"),
        _verdict_turn("continue"),
        _verdict_turn("done"),
    ]
    with patch.object(_goal_module, "collect_turn", new=AsyncMock(side_effect=judge_turns)):
        result = run(gl.run("task"))
    assert result.steps == 12


# ---------------------------------------------------------------------------
# assembly wiring smoke test
# ---------------------------------------------------------------------------

def test_assembly_goal_flag_wraps_runner() -> None:
    from vector_harness.agent.assembly import apply_patterns
    from vector_harness.agent.core.loop import Loop
    from vector_harness.agent.core.session import Session

    loop = Loop(
        provider=object(),
        tools=[],
        session=Session.in_memory(),
        system="",
        context_transforms=[],
    )
    wrapped = apply_patterns(loop, loop, provider=object(), goal=True, goal_max_turns=7)
    # Use class name to survive test_compact.py's sys.modules purge of patterns
    assert type(wrapped).__name__ == "GoalLoop"
    assert wrapped.max_turns == 7


def test_assembly_goal_false_does_not_wrap() -> None:
    from vector_harness.agent.assembly import apply_patterns
    from vector_harness.agent.core.loop import Loop
    from vector_harness.agent.core.session import Session

    loop = Loop(
        provider=object(),
        tools=[],
        session=Session.in_memory(),
        system="",
        context_transforms=[],
    )
    wrapped = apply_patterns(loop, loop, provider=object(), goal=False)
    assert type(wrapped).__name__ != "GoalLoop"


def test_assembly_goal_idempotent() -> None:
    from vector_harness.agent.assembly import apply_patterns
    from vector_harness.agent.core.loop import Loop
    from vector_harness.agent.core.session import Session

    loop = Loop(
        provider=object(),
        tools=[],
        session=Session.in_memory(),
        system="",
        context_transforms=[],
    )
    wrapped1 = apply_patterns(loop, loop, provider=object(), goal=True, goal_max_turns=5)
    wrapped2 = apply_patterns(loop, wrapped1, provider=object(), goal=True, goal_max_turns=10)
    assert wrapped1 is wrapped2
    assert wrapped2.max_turns == 10
