"""tests for memory_update.py"""

from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# Keep a reference to the module object so patch.object targets the same globals
# that MemoryUpdater._run() uses, even when test_compact.py's module-scoped fixture
# purges vector_harness.agent.patterns.* from sys.modules after its own module runs.
import vector_harness.agent.patterns.memory_update as _mu_module

from vector_harness.agent.patterns.memory_update import (
    EVIDENCE_CHARS,
    MIN_ITERATIONS,
    MemoryUpdater,
    _evidence,
    _system_prompt,
    attach_memory_update,
)
from vector_harness.agent.types import Message, Role, RunResult


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def run(coro):
    return asyncio.run(coro)


def _user(text: str) -> Message:
    return Message(role=Role.USER, content=text)


def _assistant(text: str) -> Message:
    return Message(role=Role.ASSISTANT, content=text)


def _make_result(status: str = "complete", steps: int = 1, text: str = "done") -> RunResult:
    return RunResult(status=status, text=text, steps=steps, session_path=None)


def _make_loop_with_messages(messages: list[Message]) -> object:
    """Minimal stand-in for Loop with a session that returns the given messages."""
    session = MagicMock()
    session.load.return_value = messages
    loop = MagicMock()
    loop.session = session
    return loop


def _make_updater(tmp_path: Path, min_iter: int = MIN_ITERATIONS) -> MemoryUpdater:
    mem = tmp_path / "mem"
    mem.mkdir(exist_ok=True)
    inner = AsyncMock()
    loop = _make_loop_with_messages([_user("task"), _assistant("done")])
    return MemoryUpdater(
        inner=inner,
        loop=loop,
        directory=mem,
        provider=object(),
        min_iterations=min_iter,
    )


# ---------------------------------------------------------------------------
# MemoryUpdater.run — trigger conditions
# ---------------------------------------------------------------------------

def test_no_update_when_inner_not_complete(tmp_path: Path) -> None:
    updater = _make_updater(tmp_path)
    updater.inner.run = AsyncMock(return_value=_make_result(status="error", steps=20))
    updater.update = AsyncMock()
    result = run(updater.run("do task"))
    updater.update.assert_not_called()
    assert result.status == "error"


def test_no_update_when_steps_below_min(tmp_path: Path) -> None:
    updater = _make_updater(tmp_path, min_iter=10)
    updater.inner.run = AsyncMock(return_value=_make_result(status="complete", steps=5))
    updater.update = AsyncMock()
    run(updater.run("short task"))
    updater.update.assert_not_called()


def test_no_update_when_max_steps_hit(tmp_path: Path) -> None:
    updater = _make_updater(tmp_path)
    updater.inner.run = AsyncMock(return_value=_make_result(status="max_steps", steps=25))
    updater.update = AsyncMock()
    run(updater.run("long task"))
    updater.update.assert_not_called()


def test_update_runs_when_complete_and_enough_steps(tmp_path: Path) -> None:
    updater = _make_updater(tmp_path, min_iter=5)
    updater.inner.run = AsyncMock(return_value=_make_result(status="complete", steps=10))
    updater.update = AsyncMock(return_value="wrote foo.md")
    run(updater.run("big task"))
    updater.update.assert_called_once()


def test_update_exception_does_not_affect_result(tmp_path: Path) -> None:
    updater = _make_updater(tmp_path, min_iter=1)
    expected = _make_result(status="complete", steps=5, text="main result")
    updater.inner.run = AsyncMock(return_value=expected)
    updater.update = AsyncMock(side_effect=RuntimeError("boom"))
    # update() re-raises here, so wrap in try to test that run() catches it
    # Actually MemoryUpdater.run() calls update() directly — but update() calls _run()
    # which wraps exceptions. If update itself raises, run() propagates. Let's test _run exception instead.
    # Reset: make update() swallow via actual update() path
    async def bad_run_inner(*args, **kwargs):
        raise RuntimeError("disk full")
    updater.update = updater.update  # keep mock
    # test update() swallowing via _run
    updater2 = _make_updater(tmp_path, min_iter=1)
    updater2.inner.run = AsyncMock(return_value=expected)
    updater2._run = AsyncMock(side_effect=RuntimeError("disk full"))
    result = run(updater2.run("task"))
    assert result is expected
    assert updater2.last_summary is None


def test_inner_result_always_returned(tmp_path: Path) -> None:
    updater = _make_updater(tmp_path, min_iter=1)
    expected = _make_result(status="complete", steps=15, text="the answer")
    updater.inner.run = AsyncMock(return_value=expected)
    updater.update = AsyncMock(return_value="wrote notes.md")
    result = run(updater.run("x"))
    assert result is expected


# ---------------------------------------------------------------------------
# _system_prompt
# ---------------------------------------------------------------------------

def test_system_prompt_empty_dir(tmp_path: Path) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    prompt = _system_prompt(empty)
    assert "空" in prompt


def test_system_prompt_lists_existing_files(tmp_path: Path) -> None:
    mem = tmp_path / "mem"
    mem.mkdir()
    (mem / "foo.md").write_text("x", encoding="utf-8")
    (mem / "bar.md").write_text("y", encoding="utf-8")
    prompt = _system_prompt(mem)
    assert "foo.md" in prompt
    assert "bar.md" in prompt


def test_system_prompt_contains_directory_path(tmp_path: Path) -> None:
    mem = tmp_path / "mem"
    mem.mkdir()
    prompt = _system_prompt(mem)
    assert str(mem) in prompt


# ---------------------------------------------------------------------------
# _evidence
# ---------------------------------------------------------------------------

def test_evidence_takes_from_last_user_message() -> None:
    msgs = [_user("old"), _assistant("old reply"), _user("new"), _assistant("new reply")]
    result = _evidence(msgs)
    # starts at index 2 (last user message)
    assert result[0].content == "new"


def test_evidence_respects_budget() -> None:
    # _evidence trims from the front until budget or len==1; a single giant last message
    # is kept as-is (soft limit). Use two messages that together exceed budget but
    # individually are below: trimming the first should bring total under budget.
    msgs = [_user("start"), _assistant("x" * 100), _user("q"), _assistant("y" * 100)]
    result = _evidence(msgs, budget=150)
    # starts at last user message ("q"), so tail = ["q", "y"*100]; total=101 <= 150
    assert sum(len(m.content) for m in result) <= 150


def test_evidence_always_keeps_at_least_one_message() -> None:
    # Even if a single message exceeds budget, it is still kept (len > 1 guard).
    giant = "z" * 100_000
    msgs = [_user(giant)]
    result = _evidence(msgs, budget=100)
    assert len(result) >= 1


# ---------------------------------------------------------------------------
# MemoryUpdater._run — writes land in memory dir, not workdir
# ---------------------------------------------------------------------------

def test_run_creates_memory_dir_if_missing(tmp_path: Path) -> None:
    mem = tmp_path / "deeply" / "nested" / "mem"
    assert not mem.exists()
    inner = AsyncMock()
    loop = _make_loop_with_messages([_user("task"), _assistant("done")])

    fake_result = _make_result(status="complete", steps=1, text="无需更新记忆。")
    fake_loop = MagicMock()
    fake_loop.run = AsyncMock(return_value=fake_result)

    # Use patch.object on the module reference held at import time so the patch
    # targets the same __globals__ dict that MemoryUpdater._run() looks up Loop from,
    # even if test_compact.py's module fixture later evicts the module from sys.modules.
    with patch.object(_mu_module, "Loop", return_value=fake_loop):
        updater = MemoryUpdater(
            inner=inner,
            loop=loop,
            directory=mem,
            provider=object(),
        )
        run(updater._run())
    assert mem.is_dir()


def test_run_uses_memory_dir_scoped_tools(tmp_path: Path) -> None:
    mem = tmp_path / "mem"
    mem.mkdir()
    inner = AsyncMock()
    loop = _make_loop_with_messages([_user("task"), _assistant("done")])
    captured_tools: list = []

    fake_result = _make_result(status="complete", steps=1, text="无需更新记忆。")
    fake_loop_instance = MagicMock()
    fake_loop_instance.run = AsyncMock(return_value=fake_result)

    def fake_loop_cls(**kwargs):
        captured_tools.extend(kwargs.get("tools", []))
        return fake_loop_instance

    with patch.object(_mu_module, "Loop", side_effect=fake_loop_cls):
        updater = MemoryUpdater(
            inner=inner,
            loop=loop,
            directory=mem,
            provider=object(),
        )
        run(updater._run())

    from vector_harness.agent.tools.read import ReadFile
    from vector_harness.agent.tools.write import WriteFile
    assert any(isinstance(t, ReadFile) for t in captured_tools)
    assert any(isinstance(t, WriteFile) for t in captured_tools)
    for tool in captured_tools:
        if hasattr(tool, "root"):
            assert str(tool.root).startswith(str(mem))


# ---------------------------------------------------------------------------
# attach_memory_update idempotency
# ---------------------------------------------------------------------------

def test_attach_memory_update_no_double_wrap(tmp_path: Path) -> None:
    mem = tmp_path / "mem"
    inner = AsyncMock()
    loop = _make_loop_with_messages([])
    wrapped1 = attach_memory_update(loop, inner, mem)
    wrapped2 = attach_memory_update(loop, wrapped1, mem)
    assert wrapped1 is wrapped2
    assert isinstance(wrapped1, MemoryUpdater)


def test_attach_memory_update_updates_directory(tmp_path: Path) -> None:
    mem1 = tmp_path / "mem1"
    mem2 = tmp_path / "mem2"
    inner = AsyncMock()
    loop = _make_loop_with_messages([])
    wrapped = attach_memory_update(loop, inner, mem1)
    wrapped2 = attach_memory_update(loop, wrapped, mem2)
    assert wrapped2.directory == mem2
