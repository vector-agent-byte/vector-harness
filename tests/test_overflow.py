from __future__ import annotations

import asyncio

import pytest

from vector_harness.agent.core.overflow import is_context_overflow
from vector_harness.agent.core.session import Session
from vector_harness.agent.patterns.compact import Compaction
from vector_harness.agent.patterns.compact_state import load_checkpoint
from vector_harness.agent.types import Message
from tests.scripted import summary_json


# ── 识别 ────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "message",
    [
        "HTTP 400: This model's maximum context length is 8192 tokens",
        "Error code: 400 - context_length_exceeded",
        "prompt is too long: 250000 tokens > 200000 maximum",
        "The input is too long for the model",
        "input exceeds the available context size, try increasing it",
        "reduce the length of the messages",
        "parameter=input_tokens is out of range",
    ],
)
def test_recognizes_overflow_variants(message):
    assert is_context_overflow(RuntimeError(message))


@pytest.mark.parametrize(
    "message",
    [
        "HTTP 429",
        "HTTP 500",
        "insufficient_quota",
        "connection reset by peer",
        "",
    ],
)
def test_ignores_unrelated_errors(message):
    assert not is_context_overflow(RuntimeError(message))


# ── 强制压缩 ────────────────────────────────────────────────────────


def _scripted(summary: str = None):
    from tests.scripted import ScriptedProvider, ScriptedTurn

    return ScriptedProvider([ScriptedTurn(content=summary if summary is not None else summary_json())])


def _seed(session: Session, count: int, size: int = 40) -> None:
    for index in range(count):
        session.append(Message(role="user", content=f"m{index} " + "x" * size))


def test_compress_now_writes_checkpoint_without_touching_session():
    session = Session.in_memory()
    _seed(session, 10)
    before = session.load()
    compaction = Compaction(_scripted(), max_chars=100_000, keep_last=2, session=session)

    assert asyncio.run(compaction.compress_now("standard")) is True

    checkpoint = load_checkpoint(session)
    assert checkpoint is not None
    assert checkpoint.covered_count == 9          # 只留最后一条在尾部
    assert len(session.load()) == len(before)      # 会话本身没变
    assert [m.content for m in session.load()] == [m.content for m in before]


def test_aggressive_folds_the_whole_history():
    """第二层要解决"某条消息本身就太大"，留尾巴就压不动，只能整段折掉。"""
    session = Session.in_memory()
    _seed(session, 10)
    compaction = Compaction(_scripted(), max_chars=100_000, keep_last=8, session=session)

    assert asyncio.run(compaction.compress_now("aggressive")) is True

    checkpoint = load_checkpoint(session)
    assert checkpoint is not None
    assert checkpoint.covered_count == 10          # 尾部不留


def test_compress_now_reports_failure_and_keeps_checkpoint():
    session = Session.in_memory()
    _seed(session, 10)
    compaction = Compaction(_scripted(summary="not json"), max_chars=100_000, keep_last=2, session=session)

    assert asyncio.run(compaction.compress_now("standard")) is False
    assert load_checkpoint(session) is None
    assert compaction.last_failure is not None


def test_compress_now_with_nothing_to_compress():
    session = Session.in_memory()
    _seed(session, 1)
    compaction = Compaction(_scripted(), max_chars=100_000, keep_last=2, session=session)

    assert asyncio.run(compaction.compress_now("standard")) is False


def test_compress_now_needs_a_session():
    compaction = Compaction(_scripted(), max_chars=100, keep_last=2)
    assert asyncio.run(compaction.compress_now("standard")) is False
