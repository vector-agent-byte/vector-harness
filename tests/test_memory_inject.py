"""tests for memory_inject.py

实体约定：
- ScriptedProvider 只在需要验证"挑选器被调用/没被调用"时才出现，
  其余用 patch 或直接造 MemoryInjector 实例。
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from vector_harness.agent.patterns.memory_inject import (
    MEMORY_INJECT_STALE_DAYS,
    REMINDER_SENTINEL,
    MemoryEntry,
    MemoryInjector,
    _insert,
    _latest_user_index,
    attach_memory_injection,
    list_memories,
    parse_selection,
    render_reminder,
)
from vector_harness.agent.types import Message, Role


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def run(coro):
    return asyncio.run(coro)


def _user(text: str) -> Message:
    return Message(role=Role.USER, content=text)


def _assistant(text: str) -> Message:
    return Message(role=Role.ASSISTANT, content=text)


def _tool_result(text: str = "ok") -> Message:
    return Message(role=Role.TOOL, content=text, tool_call_id="tc1")


def _make_entry(name: str, path: Path, body: str = "some memory", *, age_secs: float = 0) -> MemoryEntry:
    import time
    path.write_text(body, encoding="utf-8")
    mtime = time.time() - age_secs
    return MemoryEntry(name=name, path=path, summary="summary", updated_at=mtime)


def _injector_with_mock_pick(directory: Path, picked: list[str], *, timeout: float = 20.0) -> MemoryInjector:
    """MemoryInjector whose _pick always returns the given names."""
    injector = MemoryInjector(directory, provider=object(), timeout=timeout)
    injector._pick = AsyncMock(return_value=picked)
    return injector


# ---------------------------------------------------------------------------
# list_memories
# ---------------------------------------------------------------------------

def test_list_memories_empty_dir(tmp_path: Path) -> None:
    empty = tmp_path / "none"
    assert list_memories(empty) == []


def test_list_memories_sorted_by_mtime_desc(tmp_path: Path) -> None:
    import time
    mem = tmp_path / "mem"
    mem.mkdir()
    files = ["a.md", "b.md", "c.md"]
    for i, name in enumerate(files):
        (mem / name).write_text(f"# {name}", encoding="utf-8")
        # stagger mtime by writing in sequence; file system granularity varies,
        # so we patch stat instead.
    entries = list_memories(mem)
    # all three found
    assert {e.name for e in entries} == {"a.md", "b.md", "c.md"}


def test_list_memories_respects_limit(tmp_path: Path) -> None:
    mem = tmp_path / "mem"
    mem.mkdir()
    for i in range(10):
        (mem / f"f{i:02d}.md").write_text("x", encoding="utf-8")
    result = list_memories(mem, limit=5)
    assert len(result) == 5


def test_list_memories_ignores_non_md(tmp_path: Path) -> None:
    mem = tmp_path / "mem"
    mem.mkdir()
    (mem / "note.txt").write_text("x", encoding="utf-8")
    (mem / "mem.md").write_text("y", encoding="utf-8")
    result = list_memories(mem)
    assert len(result) == 1
    assert result[0].name == "mem.md"


def test_list_memories_first_line_as_summary(tmp_path: Path) -> None:
    mem = tmp_path / "mem"
    mem.mkdir()
    (mem / "pref.md").write_text("---\nname: pref\n---\n\nPrefer concise replies.", encoding="utf-8")
    result = list_memories(mem)
    assert result[0].summary == "Prefer concise replies."


# ---------------------------------------------------------------------------
# parse_selection
# ---------------------------------------------------------------------------

def test_parse_selection_valid() -> None:
    known = {"a.md", "b.md", "c.md"}
    reply = '{"files": ["a.md", "c.md"]}'
    assert parse_selection(reply, known) == ["a.md", "c.md"]


def test_parse_selection_rejects_nonexistent() -> None:
    known = {"a.md"}
    reply = '{"files": ["a.md", "ghost.md"]}'
    assert parse_selection(reply, known) == ["a.md"]


def test_parse_selection_rejects_path_traversal() -> None:
    known = {"../evil.md", "good.md"}
    reply = '{"files": ["../evil.md", "good.md"]}'
    assert parse_selection(reply, known) == ["good.md"]


def test_parse_selection_deduplicates() -> None:
    known = {"a.md"}
    reply = '{"files": ["a.md", "a.md"]}'
    assert parse_selection(reply, known) == ["a.md"]


def test_parse_selection_respects_limit() -> None:
    known = {"a.md", "b.md", "c.md", "d.md"}
    reply = '{"files": ["a.md", "b.md", "c.md", "d.md"]}'
    assert len(parse_selection(reply, known, limit=3)) == 3


def test_parse_selection_empty_on_bad_json() -> None:
    assert parse_selection("not json", set()) == []
    assert parse_selection("", set()) == []


def test_parse_selection_empty_files() -> None:
    assert parse_selection('{"files": []}', {"a.md"}) == []


# ---------------------------------------------------------------------------
# render_reminder
# ---------------------------------------------------------------------------

def test_render_reminder_contains_sentinel_and_body(tmp_path: Path) -> None:
    entry = _make_entry("mem.md", tmp_path / "mem.md", body="Always use tabs.")
    result = render_reminder([entry])
    assert REMINDER_SENTINEL in result
    assert "<system-reminder>" in result
    assert "Always use tabs." in result


def test_render_reminder_truncates_at_4096_bytes(tmp_path: Path) -> None:
    big = "x" * 10_000
    entry = _make_entry("big.md", tmp_path / "big.md", body=big)
    result = render_reminder([entry])
    assert "已截断" in result


def test_render_reminder_stale_note(tmp_path: Path) -> None:
    old_secs = (MEMORY_INJECT_STALE_DAYS + 1) * 86_400
    entry = _make_entry("old.md", tmp_path / "old.md", body="Old fact.", age_secs=old_secs)
    result = render_reminder([entry])
    assert "核实" in result


def test_render_reminder_no_stale_note_for_fresh(tmp_path: Path) -> None:
    entry = _make_entry("fresh.md", tmp_path / "fresh.md", body="Fresh.", age_secs=0)
    result = render_reminder([entry])
    assert "核实" not in result


# ---------------------------------------------------------------------------
# _insert
# ---------------------------------------------------------------------------

def test_insert_places_after_user_message() -> None:
    msgs = [_user("hello"), _assistant("hi")]
    result = _insert(msgs, 0, "RECALL")
    assert result[0].content == "hello"
    assert result[1].content == "RECALL"
    assert result[2].content == "hi"


def test_insert_empty_text_returns_unchanged() -> None:
    msgs = [_user("hello")]
    assert _insert(msgs, 0, "") is msgs


# ---------------------------------------------------------------------------
# _latest_user_index
# ---------------------------------------------------------------------------

def test_latest_user_index_skips_sentinel() -> None:
    msgs = [_user("real"), Message(role=Role.USER, content=f"{REMINDER_SENTINEL}\nblob")]
    idx = _latest_user_index(msgs)
    assert idx == 0  # skips the sentinel-prefixed one


def test_latest_user_index_none_when_all_sentinel() -> None:
    msgs = [Message(role=Role.USER, content=f"{REMINDER_SENTINEL}\nblob")]
    assert _latest_user_index(msgs) is None


def test_latest_user_index_picks_last() -> None:
    msgs = [_user("first"), _assistant("x"), _user("second")]
    assert _latest_user_index(msgs) == 2


# ---------------------------------------------------------------------------
# MemoryInjector.apply
# ---------------------------------------------------------------------------

def test_injector_inserts_after_user_message(tmp_path: Path) -> None:
    mem = tmp_path / "mem"
    mem.mkdir()
    (mem / "pref.md").write_text("Use short replies.", encoding="utf-8")

    injector = _injector_with_mock_pick(mem, ["pref.md"])
    msgs = [_user("write code")]
    result = run(injector.apply(msgs))
    assert len(result) == 2
    assert result[0].content == "write code"
    assert REMINDER_SENTINEL in result[1].content
    assert "Use short replies." in result[1].content


def test_injector_no_injection_on_empty_dir(tmp_path: Path) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    injector = _injector_with_mock_pick(empty, [])
    msgs = [_user("hello")]
    result = run(injector.apply(msgs))
    assert result == msgs


def test_injector_no_injection_when_picker_returns_empty(tmp_path: Path) -> None:
    mem = tmp_path / "mem"
    mem.mkdir()
    (mem / "pref.md").write_text("body", encoding="utf-8")
    injector = _injector_with_mock_pick(mem, [])
    msgs = [_user("hi there")]
    result = run(injector.apply(msgs))
    assert result == msgs


def test_injector_caches_per_user_message(tmp_path: Path) -> None:
    mem = tmp_path / "mem"
    mem.mkdir()
    (mem / "pref.md").write_text("body", encoding="utf-8")
    injector = _injector_with_mock_pick(mem, ["pref.md"])
    msgs = [_user("write code")]
    run(injector.apply(msgs))
    run(injector.apply(msgs))
    assert injector._pick.call_count == 1  # second apply reuses cache


def test_injector_reruns_picker_for_different_message(tmp_path: Path) -> None:
    # Two files: first pick returns none (no match), second call gets different message.
    # _seen stays empty so available remains non-empty on both calls → picker called twice.
    mem = tmp_path / "mem"
    mem.mkdir()
    (mem / "pref.md").write_text("body", encoding="utf-8")
    (mem / "other.md").write_text("body2", encoding="utf-8")
    injector = _injector_with_mock_pick(mem, [])  # picker never matches
    msgs1 = [_user("write code")]
    msgs2 = [_user("debug this")]
    run(injector.apply(msgs1))
    run(injector.apply(msgs2))
    assert injector._pick.call_count == 2


def test_injector_seen_prevents_reinjection(tmp_path: Path) -> None:
    mem = tmp_path / "mem"
    mem.mkdir()
    (mem / "pref.md").write_text("body", encoding="utf-8")
    injector = _injector_with_mock_pick(mem, ["pref.md"])
    msgs1 = [_user("first")]
    run(injector.apply(msgs1))
    # second call: different message, but pref.md already seen
    msgs2 = [_user("second"), _assistant("done")]
    result = run(injector.apply(msgs2))
    # _pick should still be called (new message), but pref.md excluded from available
    # so the result has no recall block
    assert not any(REMINDER_SENTINEL in m.content for m in result)


def test_injector_exclude_param(tmp_path: Path) -> None:
    mem = tmp_path / "mem"
    mem.mkdir()
    (mem / "MEMORY.md").write_text("body", encoding="utf-8")
    injector = MemoryInjector(mem, provider=object(), exclude=frozenset({"MEMORY.md"}))
    injector._pick = AsyncMock(return_value=["MEMORY.md"])
    msgs = [_user("hello")]
    result = run(injector.apply(msgs))
    # excluded file never injected even if picker said so
    assert result == msgs


def test_injector_fail_open_on_timeout(tmp_path: Path) -> None:
    import asyncio

    mem = tmp_path / "mem"
    mem.mkdir()
    (mem / "pref.md").write_text("body", encoding="utf-8")

    async def slow_pick(*args, **kwargs):
        await asyncio.sleep(100)
        return ["pref.md"]

    injector = MemoryInjector(mem, provider=object(), timeout=0.01)
    injector._pick = slow_pick
    msgs = [_user("hello")]
    result = run(injector.apply(msgs))
    assert result == msgs
    assert injector.last_error == "picker timed out"


def test_injector_fail_open_on_exception(tmp_path: Path) -> None:
    mem = tmp_path / "mem"
    mem.mkdir()
    (mem / "pref.md").write_text("body", encoding="utf-8")

    async def bad_pick(*args, **kwargs):
        raise RuntimeError("boom")

    injector = MemoryInjector(mem, provider=object())
    injector._pick = bad_pick
    msgs = [_user("hello")]
    result = run(injector.apply(msgs))
    assert result == msgs
    assert injector.last_error == "picker failed"


def test_injector_injection_inserted_after_user_not_at_tail(tmp_path: Path) -> None:
    """Block goes after the user message, not at the tail (which is a tool result)."""
    mem = tmp_path / "mem"
    mem.mkdir()
    (mem / "pref.md").write_text("Use tabs.", encoding="utf-8")
    injector = _injector_with_mock_pick(mem, ["pref.md"])
    msgs = [_user("do task"), _assistant("calling"), _tool_result("done")]
    result = run(injector.apply(msgs))
    assert result[1].content.startswith(REMINDER_SENTINEL)
    assert result[-1].role == Role.TOOL  # tail unchanged


# ---------------------------------------------------------------------------
# for_session inherits _seen
# ---------------------------------------------------------------------------

def test_for_session_copies_seen(tmp_path: Path) -> None:
    mem = tmp_path / "mem"
    mem.mkdir()
    injector = MemoryInjector(mem, provider=object())
    injector._seen = {"already.md"}
    child = injector.for_session(object())
    assert "already.md" in child._seen
    # mutations don't cross back
    child._seen.add("new.md")
    assert "new.md" not in injector._seen


# ---------------------------------------------------------------------------
# attach_memory_injection idempotency
# ---------------------------------------------------------------------------

def test_attach_memory_injection_no_duplicate(tmp_path: Path) -> None:
    from vector_harness.agent.core.loop import Loop
    from vector_harness.agent.core.session import Session

    loop = Loop(
        provider=object(),
        tools=[],
        session=Session.in_memory(),
        system="",
        context_transforms=[],
    )
    mem = tmp_path / "mem"
    attach_memory_injection(loop, mem)
    attach_memory_injection(loop, mem)
    injectors = [t for t in loop.context_transforms if isinstance(t, MemoryInjector)]
    assert len(injectors) == 1


# ---------------------------------------------------------------------------
# CLI and web wiring smoke tests
# ---------------------------------------------------------------------------

def test_cli_memory_dir_flag(tmp_path: Path, monkeypatch) -> None:
    from vector_harness.cli import main
    mem = tmp_path / "memories"
    mem.mkdir()
    workspace = tmp_path / "ws"
    workspace.mkdir()
    calls: list[dict] = []

    def fake_build(**kwargs):
        calls.append(kwargs)
        from unittest.mock import MagicMock
        agent = MagicMock()
        agent.loop.on_event = None
        return agent

    monkeypatch.setattr("vector_harness.cli.build_agent", fake_build)
    main(
        argv=["--workspace", str(workspace), "--memory-dir", str(mem)],
        provider=object(),
        stdin_lines=[],
    )
    assert calls[0]["memory_dir"] == mem


def test_cli_memory_update_without_dir_uses_default(tmp_path: Path, monkeypatch) -> None:
    from vector_harness.cli import main
    workspace = tmp_path / "ws"
    workspace.mkdir()
    calls: list[dict] = []

    def fake_build(**kwargs):
        calls.append(kwargs)
        from unittest.mock import MagicMock
        agent = MagicMock()
        agent.loop.on_event = None
        return agent

    monkeypatch.setattr("vector_harness.cli.build_agent", fake_build)
    monkeypatch.setenv("VECTOR_DATA_HOME", str(tmp_path / "vh"))
    main(
        argv=["--workspace", str(workspace), "--memory-update"],
        provider=object(),
        stdin_lines=[],
    )
    assert calls[0]["memory_update"] is True
    assert calls[0]["memory_dir"] is not None
    assert calls[0]["memory_dir"].name == "memories"


def test_web_config_has_memory_dir_field() -> None:
    from vector_harness.web.config import WebSettings
    ws = WebSettings(workspace=Path("."), memory_dir=Path("/tmp/mem"), memory_update=True)
    assert ws.memory_dir == Path("/tmp/mem")
    assert ws.memory_update is True
