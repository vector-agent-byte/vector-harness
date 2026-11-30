"""tests for tools/trash.py and shell.py rm interception"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from vector_harness.agent.tools.trash import (
    TRASH_DIR_NAME,
    TrashManager,
    cleanup_files_trash,
    move_to_trash,
)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _workspace(tmp_path: Path) -> Path:
    return tmp_path


def _make_file(workspace: Path, name: str, content: str = "data") -> Path:
    p = workspace / name
    p.write_text(content, encoding="utf-8")
    return p


def _make_dir(workspace: Path, name: str) -> Path:
    d = workspace / name
    d.mkdir()
    (d / "child.txt").write_text("child", encoding="utf-8")
    return d


# ---------------------------------------------------------------------------
# move_to_trash
# ---------------------------------------------------------------------------

def test_move_to_trash_removes_original(tmp_path: Path) -> None:
    f = _make_file(tmp_path, "hello.txt")
    move_to_trash(f, tmp_path)
    assert not f.exists()


def test_move_to_trash_creates_slot_in_trash_dir(tmp_path: Path) -> None:
    f = _make_file(tmp_path, "hello.txt")
    slot = move_to_trash(f, tmp_path)
    assert slot.is_dir()
    assert slot.parent == tmp_path / TRASH_DIR_NAME


def test_move_to_trash_writes_metadata(tmp_path: Path) -> None:
    f = _make_file(tmp_path, "data.txt", "content")
    slot = move_to_trash(f, tmp_path)
    meta_path = slot / ".metadata.json"
    assert meta_path.exists()
    meta = json.loads(meta_path.read_text())
    assert meta["original_path"] == str(f)
    assert "deleted_at" in meta
    assert meta["file_type"] == "file"
    assert meta["file_size"] == len("content")


def test_move_to_trash_records_directory_type(tmp_path: Path) -> None:
    d = _make_dir(tmp_path, "mydir")
    slot = move_to_trash(d, tmp_path)
    meta = json.loads((slot / ".metadata.json").read_text())
    assert meta["file_type"] == "directory"


def test_move_to_trash_raises_for_missing_file(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        move_to_trash(tmp_path / "nonexistent.txt", tmp_path)


def test_move_to_trash_uses_unique_slots(tmp_path: Path) -> None:
    f1 = _make_file(tmp_path, "a.txt")
    f2 = _make_file(tmp_path, "b.txt")
    s1 = move_to_trash(f1, tmp_path)
    s2 = move_to_trash(f2, tmp_path)
    assert s1 != s2


def test_move_to_trash_same_name_twice(tmp_path: Path) -> None:
    f1 = _make_file(tmp_path, "dup.txt", "first")
    slot1 = move_to_trash(f1, tmp_path)
    # Recreate the file
    f2 = _make_file(tmp_path, "dup.txt", "second")
    slot2 = move_to_trash(f2, tmp_path)
    assert slot1 != slot2  # Different UUID slots
    trash = tmp_path / TRASH_DIR_NAME
    assert len(list(trash.iterdir())) == 2


# ---------------------------------------------------------------------------
# cleanup_files_trash
# ---------------------------------------------------------------------------

def test_cleanup_removes_old_entries(tmp_path: Path) -> None:
    f = _make_file(tmp_path, "old.txt")
    slot = move_to_trash(f, tmp_path)
    # Fake a very old deleted_at
    meta_path = slot / ".metadata.json"
    meta = json.loads(meta_path.read_text())
    meta["deleted_at"] = "2000-01-01T00:00:00Z"
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    removed = cleanup_files_trash(tmp_path, days=1)
    assert removed == 1
    assert not slot.exists()


def test_cleanup_keeps_recent_entries(tmp_path: Path) -> None:
    f = _make_file(tmp_path, "new.txt")
    move_to_trash(f, tmp_path)
    removed = cleanup_files_trash(tmp_path, days=8)
    assert removed == 0
    trash = tmp_path / TRASH_DIR_NAME
    assert len(list(trash.iterdir())) == 1


def test_cleanup_no_trash_dir_returns_zero(tmp_path: Path) -> None:
    assert cleanup_files_trash(tmp_path, days=8) == 0


# ---------------------------------------------------------------------------
# TrashManager.list
# ---------------------------------------------------------------------------

def test_trash_manager_list_empty(tmp_path: Path) -> None:
    tm = TrashManager(workspace=tmp_path)
    result = asyncio.run(tm.execute({"action": "list"}))
    assert "空" in result


def test_trash_manager_list_shows_entries(tmp_path: Path) -> None:
    f = _make_file(tmp_path, "report.txt")
    move_to_trash(f, tmp_path)
    tm = TrashManager(workspace=tmp_path)
    result = asyncio.run(tm.execute({"action": "list"}))
    assert "report.txt" in result


# ---------------------------------------------------------------------------
# TrashManager.restore
# ---------------------------------------------------------------------------

def test_trash_manager_restore_brings_back_file(tmp_path: Path) -> None:
    f = _make_file(tmp_path, "restore_me.txt", "precious")
    slot = move_to_trash(f, tmp_path)
    tm = TrashManager(workspace=tmp_path)
    result = asyncio.run(tm.execute({"action": "restore", "id": slot.name}))
    assert "恢复" in result
    assert f.exists()
    assert f.read_text() == "precious"


def test_trash_manager_restore_removes_slot(tmp_path: Path) -> None:
    f = _make_file(tmp_path, "gone.txt")
    slot = move_to_trash(f, tmp_path)
    tm = TrashManager(workspace=tmp_path)
    asyncio.run(tm.execute({"action": "restore", "id": slot.name}))
    assert not slot.exists()


def test_trash_manager_restore_missing_id(tmp_path: Path) -> None:
    tm = TrashManager(workspace=tmp_path)
    result = asyncio.run(tm.execute({"action": "restore", "id": "nonexistent-uuid"}))
    assert "找不到" in result


def test_trash_manager_restore_no_id(tmp_path: Path) -> None:
    tm = TrashManager(workspace=tmp_path)
    result = asyncio.run(tm.execute({"action": "restore"}))
    assert "id" in result


# ---------------------------------------------------------------------------
# TrashManager.status
# ---------------------------------------------------------------------------

def test_trash_manager_status_counts_entries(tmp_path: Path) -> None:
    _make_file(tmp_path, "a.txt")
    _make_file(tmp_path, "b.txt")
    move_to_trash(tmp_path / "a.txt", tmp_path)
    move_to_trash(tmp_path / "b.txt", tmp_path)
    tm = TrashManager(workspace=tmp_path)
    result = asyncio.run(tm.execute({"action": "status"}))
    assert "2" in result


def test_trash_manager_status_empty(tmp_path: Path) -> None:
    tm = TrashManager(workspace=tmp_path)
    result = asyncio.run(tm.execute({"action": "status"}))
    assert "空" in result


# ---------------------------------------------------------------------------
# TrashManager.empty
# ---------------------------------------------------------------------------

def test_trash_manager_empty_clears_all(tmp_path: Path) -> None:
    f1 = _make_file(tmp_path, "x.txt")
    f2 = _make_file(tmp_path, "y.txt")
    move_to_trash(f1, tmp_path)
    move_to_trash(f2, tmp_path)
    tm = TrashManager(workspace=tmp_path)
    result = asyncio.run(tm.execute({"action": "empty"}))
    assert "2" in result
    trash = tmp_path / TRASH_DIR_NAME
    assert not any(trash.iterdir())


def test_trash_manager_empty_already_empty(tmp_path: Path) -> None:
    tm = TrashManager(workspace=tmp_path)
    result = asyncio.run(tm.execute({"action": "empty"}))
    assert "空" in result


# ---------------------------------------------------------------------------
# shell.py rm interception
# ---------------------------------------------------------------------------

def test_shell_rm_moves_to_trash(tmp_path: Path) -> None:
    from vector_harness.agent.tools.shell import Shell

    f = _make_file(tmp_path, "delete_me.txt")
    shell = Shell(root=tmp_path)
    result = asyncio.run(shell.execute({"command": f"rm {f.name}"}))
    assert "trash" in result
    assert not f.exists()
    trash = tmp_path / TRASH_DIR_NAME
    assert trash.is_dir()


def test_shell_rm_rf_moves_dir_to_trash(tmp_path: Path) -> None:
    from vector_harness.agent.tools.shell import Shell

    d = _make_dir(tmp_path, "mydir")
    shell = Shell(root=tmp_path)
    result = asyncio.run(shell.execute({"command": "rm -rf mydir"}))
    assert "trash" in result
    assert not d.exists()


def test_shell_rm_nonexistent_reports_not_found(tmp_path: Path) -> None:
    from vector_harness.agent.tools.shell import Shell

    shell = Shell(root=tmp_path)
    result = asyncio.run(shell.execute({"command": "rm ghost.txt"}))
    assert "not found" in result


def test_shell_other_commands_not_intercepted(tmp_path: Path) -> None:
    from vector_harness.agent.tools.shell import Shell

    shell = Shell(root=tmp_path)
    # echo should run normally, not be intercepted
    result = asyncio.run(shell.execute({"command": "echo hello"}))
    assert "hello" in result
