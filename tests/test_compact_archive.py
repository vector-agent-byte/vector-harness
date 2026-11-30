"""tests for compact_archive.py"""

from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import MagicMock

import pytest

import vector_harness.agent.patterns.compact_archive as _arch_module  # stable ref after test_compact purge
from vector_harness.agent.patterns.compact_archive import (
    _existing_chunks,
    _render_body,
    _topics,
    archive_chunk,
)
from vector_harness.agent.patterns.compact_state import Summary


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _summary(
    goal: list[str] | None = None,
    decisions: list[str] | None = None,
    completed: list[str] | None = None,
    **kwargs,
) -> Summary:
    return Summary(
        goal=goal or ["fix the failing tests"],
        constraints=kwargs.get("constraints", []),
        decisions=decisions or ["use pytest, not unittest"],
        completed=completed or ["installed deps"],
        remaining=kwargs.get("remaining", []),
        verification=kwargs.get("verification", []),
        references=kwargs.get("references", []),
    )


def _make_session(tmp_path: Path, name: str = "abc123") -> object:
    path = tmp_path / f"{name}.jsonl"
    path.write_text("", encoding="utf-8")
    session = MagicMock()
    session.path = path
    return session


# ---------------------------------------------------------------------------
# _topics
# ---------------------------------------------------------------------------

def test_topics_uses_goal_and_decisions() -> None:
    s = _summary(goal=["fix tests"], decisions=["use pytest"])
    result = _topics(s)
    assert "fix tests" in result
    assert "use pytest" in result


def test_topics_deduplicates() -> None:
    s = _summary(goal=["same thing"], decisions=["same thing"])
    result = _topics(s)
    assert result.count("same thing") == 1


def test_topics_respects_max_items() -> None:
    items = [f"item{i}" for i in range(10)]
    s = Summary(goal=items[:5], constraints=[], decisions=items[5:], completed=[], remaining=[], verification=[], references=[])
    result = _topics(s, max_items=3)
    assert len(result.split("; ")) == 3


def test_topics_empty_summary() -> None:
    s = Summary(goal=[], constraints=[], decisions=[], completed=[], remaining=[], verification=[], references=[])
    result = _topics(s)
    assert result == "(无)"


# ---------------------------------------------------------------------------
# _render_body
# ---------------------------------------------------------------------------

def test_render_body_includes_non_empty_sections() -> None:
    s = _summary(goal=["fix tests"], decisions=["use pytest"])
    body = _render_body(s)
    assert "目标" in body
    assert "决策" in body
    assert "fix tests" in body
    assert "use pytest" in body


def test_render_body_omits_empty_sections() -> None:
    s = Summary(goal=["a goal"], constraints=[], decisions=[], completed=[], remaining=[], verification=[], references=[])
    body = _render_body(s)
    assert "约束" not in body
    assert "决策" not in body


# ---------------------------------------------------------------------------
# archive_chunk — new file (level 1)
# ---------------------------------------------------------------------------

def test_archive_creates_chunk_file(tmp_path: Path) -> None:
    session = _make_session(tmp_path)
    path = archive_chunk(session, message_count=10, summary=_summary(), compression_level=1)
    assert path is not None
    assert path.name == "chunk-001.md"
    assert path.exists()


def test_archive_chunk_has_valid_frontmatter(tmp_path: Path) -> None:
    session = _make_session(tmp_path, name="sess1")
    archive_chunk(session, message_count=7, summary=_summary(), compression_level=1)
    text = (tmp_path / "chunk-001.md").read_text(encoding="utf-8")
    assert "session_id: sess1" in text
    assert "chunk: 1" in text
    assert "compression_level: 1" in text
    assert "message_count: 7" in text
    assert "archived_at:" in text
    assert "topics:" in text


def test_archive_chunk_body_contains_summary(tmp_path: Path) -> None:
    session = _make_session(tmp_path)
    s = _summary(goal=["my special goal"])
    archive_chunk(session, message_count=5, summary=s, compression_level=1)
    text = (tmp_path / "chunk-001.md").read_text(encoding="utf-8")
    assert "my special goal" in text


def test_archive_increments_chunk_number(tmp_path: Path) -> None:
    session = _make_session(tmp_path)
    p1 = archive_chunk(session, message_count=5, summary=_summary(), compression_level=1)
    p2 = archive_chunk(session, message_count=3, summary=_summary(), compression_level=1)
    assert p1.name == "chunk-001.md"
    assert p2.name == "chunk-002.md"


# ---------------------------------------------------------------------------
# archive_chunk — append (level > 1)
# ---------------------------------------------------------------------------

def test_archive_level2_appends_to_last_chunk(tmp_path: Path) -> None:
    session = _make_session(tmp_path)
    # First create a level-1 chunk
    archive_chunk(session, message_count=5, summary=_summary(), compression_level=1)
    # Then a level-2 (overflow) compression — should append to chunk-001
    p = archive_chunk(session, message_count=3, summary=_summary(goal=["overflow task"]), compression_level=2)
    assert p.name == "chunk-001.md"
    text = p.read_text(encoding="utf-8")
    assert "overflow task" in text
    assert "追加" in text
    # Only one chunk file
    chunks = _existing_chunks(tmp_path)
    assert len(chunks) == 1


def test_archive_level3_appends_to_last_chunk(tmp_path: Path) -> None:
    session = _make_session(tmp_path)
    archive_chunk(session, message_count=10, summary=_summary(), compression_level=1)
    archive_chunk(session, message_count=5, summary=_summary(goal=["aggressive"]), compression_level=3)
    chunks = _existing_chunks(tmp_path)
    assert len(chunks) == 1
    text = chunks[0].read_text(encoding="utf-8")
    assert "aggressive" in text


def test_archive_level2_creates_new_file_when_no_existing(tmp_path: Path) -> None:
    # No existing chunks: level 2 should create a new file (can't append to nothing)
    session = _make_session(tmp_path)
    p = archive_chunk(session, message_count=3, summary=_summary(), compression_level=2)
    assert p is not None
    assert p.name == "chunk-001.md"


# ---------------------------------------------------------------------------
# archive_chunk — error handling
# ---------------------------------------------------------------------------

def test_archive_returns_none_on_missing_session() -> None:
    result = archive_chunk(None, message_count=5, summary=_summary(), compression_level=1)
    assert result is None


def test_archive_returns_none_on_session_with_none_path() -> None:
    session = MagicMock()
    session.path = None
    result = archive_chunk(session, message_count=5, summary=_summary(), compression_level=1)
    assert result is None


def test_archive_does_not_raise_on_write_error(tmp_path: Path) -> None:
    from unittest.mock import patch

    session = _make_session(tmp_path)
    # Patch on the stable module reference imported at module level
    with patch.object(_arch_module, "_write", side_effect=OSError("disk full")):
        result = archive_chunk(session, message_count=5, summary=_summary(), compression_level=1)
    assert result is None  # Swallowed, no exception


# ---------------------------------------------------------------------------
# Integration: Compaction._compress archives on success
# ---------------------------------------------------------------------------

def test_compaction_compress_archives_on_success(tmp_path: Path) -> None:
    from tests.scripted import ScriptedProvider, ScriptedTurn, summary_json
    from vector_harness.agent.core.session import Session
    from vector_harness.agent.patterns.compact import Compaction
    from vector_harness.agent.types import Message

    session_path = tmp_path / "sess.jsonl"
    session = Session(session_path)
    messages = [
        Message(role="user", content="a" * 1000),
        Message(role="user", content="b" * 1000),
        Message(role="user", content="keep"),
    ]
    session.replace_all(messages)

    provider = ScriptedProvider(turns=[ScriptedTurn(content=summary_json())])
    compaction = Compaction(provider, max_chars=5, keep_last=1, session=session)
    asyncio.run(compaction.apply(session.load()))

    chunks = _existing_chunks(tmp_path)
    assert len(chunks) == 1
    assert "chunk-001.md" == chunks[0].name


def test_compaction_compress_now_level2_appends(tmp_path: Path) -> None:
    from tests.scripted import ScriptedProvider, ScriptedTurn, summary_json
    from vector_harness.agent.core.session import Session
    from vector_harness.agent.patterns.compact import Compaction
    from vector_harness.agent.types import Message

    session_path = tmp_path / "sess.jsonl"
    session = Session(session_path)
    messages = [
        Message(role="user", content="a" * 1000),
        Message(role="user", content="b" * 1000),
        Message(role="user", content="keep"),
    ]
    session.replace_all(messages)

    # Two scripted turns: one for the apply() call, one for compress_now("standard")
    provider = ScriptedProvider(turns=[
        ScriptedTurn(content=summary_json()),
        ScriptedTurn(content=summary_json()),
    ])
    compaction = Compaction(provider, max_chars=5, keep_last=1, session=session)
    asyncio.run(compaction.apply(session.load()))
    asyncio.run(compaction.compress_now("standard"))

    # Second call appends to existing chunk, doesn't create a new one
    chunks = _existing_chunks(tmp_path)
    assert len(chunks) == 1
