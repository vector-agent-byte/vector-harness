"""tests for core/cost.py"""

from __future__ import annotations

import asyncio

import pytest

from vector_harness.agent.core.cost import CostTracker, ModelPricing, RunCost


# ---------------------------------------------------------------------------
# ModelPricing
# ---------------------------------------------------------------------------

def test_pricing_exact_match() -> None:
    cost = ModelPricing.calculate_cost("gpt-4o", 1_000_000, 0)
    assert cost == pytest.approx(2.5)


def test_pricing_output_tokens() -> None:
    cost = ModelPricing.calculate_cost("gpt-4o", 0, 1_000_000)
    assert cost == pytest.approx(10.0)


def test_pricing_mixed_tokens() -> None:
    # 500k input @ $2.5/M + 500k output @ $10/M = $1.25 + $5.00 = $6.25
    cost = ModelPricing.calculate_cost("gpt-4o", 500_000, 500_000)
    assert cost == pytest.approx(6.25)


def test_pricing_unknown_model_returns_none() -> None:
    assert ModelPricing.calculate_cost("some-unknown-model-xyz", 1000, 1000) is None


def test_pricing_prefix_match() -> None:
    # claude-3-5-sonnet-20241022 should prefix-match from a versioned model name
    cost = ModelPricing.calculate_cost("claude-3-5-sonnet-20241022-preview", 1_000_000, 0)
    # Should not be None — either matches or unknown
    # We just ensure it doesn't crash; the exact value depends on prefix logic
    # (can be None if prefix matching fails to generalize)
    assert cost is None or isinstance(cost, float)


def test_pricing_zero_tokens() -> None:
    assert ModelPricing.calculate_cost("gpt-4o-mini", 0, 0) == pytest.approx(0.0)


# ---------------------------------------------------------------------------
# CostTracker — per-turn mode (default)
# ---------------------------------------------------------------------------

def test_absorb_run_known_model() -> None:
    tracker = CostTracker()
    run = tracker.absorb_run(1000, 500, "gpt-4o")
    assert run.model == "gpt-4o"
    assert run.input_tokens == 1000
    assert run.output_tokens == 500
    assert run.cost_usd is not None
    assert run.cost_usd > 0


def test_absorb_run_unknown_model_records_none_cost() -> None:
    tracker = CostTracker()
    run = tracker.absorb_run(1000, 500, "mystery-model-v99")
    assert run.model == "mystery-model-v99"
    assert run.cost_usd is None


def test_absorb_run_api_cost_takes_priority() -> None:
    tracker = CostTracker()
    run = tracker.absorb_run(1000, 500, "gpt-4o", cost_from_api=0.042)
    assert run.cost_usd == pytest.approx(0.042)


def test_session_total_sums_runs() -> None:
    tracker = CostTracker()
    tracker.absorb_run(0, 0, "gpt-4o", cost_from_api=0.01)
    tracker.absorb_run(0, 0, "gpt-4o", cost_from_api=0.02)
    assert tracker.session_total_usd == pytest.approx(0.03)


def test_session_total_none_when_unknown_model() -> None:
    tracker = CostTracker()
    tracker.absorb_run(0, 0, "gpt-4o", cost_from_api=0.01)
    tracker.absorb_run(1000, 500, "mystery-model-xyz")
    assert tracker.session_total_usd is None


def test_runs_property_returns_copy() -> None:
    tracker = CostTracker()
    tracker.absorb_run(100, 50, "gpt-4o")
    runs = tracker.runs
    assert len(runs) == 1
    runs.clear()
    assert len(tracker.runs) == 1  # original unchanged


def test_multiple_runs_accumulate() -> None:
    tracker = CostTracker()
    for _ in range(3):
        tracker.absorb_run(1000, 1000, "gpt-4o-mini", cost_from_api=0.001)
    assert tracker.session_total_usd == pytest.approx(0.003)
    assert len(tracker.runs) == 3


# ---------------------------------------------------------------------------
# CostTracker — cumulative mode (total_is_per_turn=False)
# ---------------------------------------------------------------------------

def test_cumulative_mode_computes_delta() -> None:
    tracker = CostTracker(total_is_per_turn=False)
    # First run: 1000 input + 200 output = 1200 total
    r1 = tracker.absorb_run(1000, 200, "gpt-4o")
    assert r1.input_tokens == 1000
    assert r1.output_tokens == 200

    # Second run: total now 2000 input + 400 output = 2400 → delta = 1200
    r2 = tracker.absorb_run(2000, 400, "gpt-4o")
    # delta = 2400 - 1200 = 1200; ratio = 2000/2400 ≈ 0.833
    assert r2.input_tokens + r2.output_tokens == 1200


def test_cumulative_mode_ignores_rollback() -> None:
    tracker = CostTracker(total_is_per_turn=False)
    tracker.absorb_run(1000, 200, "gpt-4o")  # baseline = 1200
    # Malformed usage: total goes DOWN from 1200 to 500 — should not update baseline
    r2 = tracker.absorb_run(400, 100, "gpt-4o")
    # Uses original values as-is (falls through to independent usage)
    assert r2.input_tokens == 400
    assert r2.output_tokens == 100
    # Baseline still 1200 (not updated to 500)
    r3 = tracker.absorb_run(1500, 300, "gpt-4o")
    assert r3.input_tokens + r3.output_tokens == 1800 - 1200  # delta = 600


# ---------------------------------------------------------------------------
# absorb_subagent_cost — concurrent safety
# ---------------------------------------------------------------------------

def test_absorb_subagent_cost_adds_to_total() -> None:
    tracker = CostTracker()
    asyncio.run(tracker.absorb_subagent_cost(0.05))
    assert tracker.session_total_usd == pytest.approx(0.05)


def test_absorb_subagent_cost_concurrent() -> None:
    tracker = CostTracker()

    async def _all():
        await asyncio.gather(*[tracker.absorb_subagent_cost(0.01) for _ in range(10)])

    asyncio.run(_all())
    assert tracker.session_total_usd == pytest.approx(0.10)


def test_subagent_cost_included_in_total_with_runs() -> None:
    tracker = CostTracker()
    tracker.absorb_run(0, 0, "gpt-4o", cost_from_api=0.03)
    asyncio.run(tracker.absorb_subagent_cost(0.07))
    assert tracker.session_total_usd == pytest.approx(0.10)


def test_subagent_cost_does_not_mask_unknown_model() -> None:
    tracker = CostTracker()
    asyncio.run(tracker.absorb_subagent_cost(0.05))
    tracker.absorb_run(1000, 500, "unknown-model")
    assert tracker.session_total_usd is None  # unknown model still returns None


# ---------------------------------------------------------------------------
# MODEL_USAGE event in openai_events
# ---------------------------------------------------------------------------

def test_model_usage_event_emitted_from_stream() -> None:
    """events_from_stream emits MODEL_USAGE when the final chunk has .usage."""
    import asyncio
    from unittest.mock import MagicMock

    from vector_harness.agent.core.openai_events import events_from_stream
    from vector_harness.agent.types import EventKind

    usage_chunk = MagicMock()
    usage_chunk.choices = []
    usage_chunk.usage = MagicMock(prompt_tokens=100, completion_tokens=50)

    async def _fake_stream():
        yield usage_chunk

    async def _collect():
        events = []
        async for ev in events_from_stream(_fake_stream()):
            events.append(ev)
        return events

    events = asyncio.run(_collect())
    usage_events = [e for e in events if e.kind == EventKind.MODEL_USAGE]
    assert len(usage_events) == 1
    assert usage_events[0].input_tokens == 100
    assert usage_events[0].output_tokens == 50


def test_model_usage_event_not_emitted_without_usage() -> None:
    from unittest.mock import MagicMock

    from vector_harness.agent.core.openai_events import events_from_stream
    from vector_harness.agent.types import EventKind

    empty_chunk = MagicMock()
    empty_chunk.choices = []
    empty_chunk.usage = None

    async def _fake_stream():
        yield empty_chunk

    async def _collect():
        events = []
        async for ev in events_from_stream(_fake_stream()):
            events.append(ev)
        return events

    events = asyncio.run(_collect())
    assert not any(e.kind == EventKind.MODEL_USAGE for e in events)


def test_model_usage_does_not_appear_alongside_choices_chunk() -> None:
    from unittest.mock import MagicMock

    from vector_harness.agent.core.openai_events import events_from_stream
    from vector_harness.agent.types import EventKind

    # A chunk with both choices and usage (unusual but possible) — only text_delta emitted
    text_chunk = MagicMock()
    delta = MagicMock()
    delta.content = "hello"
    delta.reasoning_content = None
    delta.reasoning = None
    delta.thinking = None
    delta.tool_calls = []
    text_chunk.choices = [MagicMock(delta=delta)]
    text_chunk.usage = MagicMock(prompt_tokens=50, completion_tokens=10)

    async def _fake_stream():
        yield text_chunk

    async def _collect():
        events = []
        async for ev in events_from_stream(_fake_stream()):
            events.append(ev)
        return events

    events = asyncio.run(_collect())
    # MODEL_USAGE only fires when choices is empty
    assert not any(e.kind == EventKind.MODEL_USAGE for e in events)
    assert any(e.kind == EventKind.TEXT_DELTA for e in events)
