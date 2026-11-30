from __future__ import annotations

import asyncio
import json

from vector_harness.agent.core.loop import Loop
from vector_harness.agent.core.session import Session
from vector_harness.agent.patterns.time_machine import (
    ABSENT_MARKER,
    TimeMachine,
    attach_time_machine,
)
from vector_harness.agent.tools.edit import EditFile
from vector_harness.agent.tools.write import WriteFile
from vector_harness.agent.types import ToolCall
from tests.scripted import ScriptedProvider, ScriptedTurn


def _machine(tmp_path, snapshots=None, **kwargs) -> TimeMachine:
    work = tmp_path / "work"
    work.mkdir(exist_ok=True)
    return TimeMachine(
        work,
        session_id=kwargs.pop("session_id", "s1"),
        snapshots_root=snapshots or (tmp_path / "snaps"),
        **kwargs,
    )


def test_new_task_points_back_at_the_previous_one(tmp_path):
    machine = _machine(tmp_path)

    first = machine.begin_task("第一步")
    second = machine.begin_task("第二步")

    assert (first, second) == (1, 2)
    rows = machine.history()
    assert [row["task_id"] for row in rows] == [1, 2]
    assert rows[1]["parent_task_id"] == 1
    assert rows[1]["status"] == "current"
    assert rows[0]["status"] == "past"
    assert rows[0]["title"] == "第一步"


def test_long_titles_are_collapsed_and_truncated(tmp_path):
    machine = _machine(tmp_path)
    machine.begin_task("  多行\n标题   带空白  ")

    assert machine.history()[0]["title"] == "多行 标题 带空白"

    machine.begin_task("x" * 100)
    title = machine.history()[-1]["title"]
    assert len(title) == 60
    assert title.endswith("...")


def test_state_survives_a_new_object(tmp_path):
    """每轮都是新的 agent 对象，任务编号必须接着往下数。"""
    work = tmp_path / "work"
    work.mkdir()
    snaps = tmp_path / "snaps"
    first = TimeMachine(work, session_id="s1", snapshots_root=snaps)
    first.begin_task("a")
    first.begin_task("b")

    revived = TimeMachine(work, session_id="s1", snapshots_root=snaps)

    assert revived.current_id == 2
    assert revived.active_id == 2
    assert [row["title"] for row in revived.history()] == ["a", "b"]

    third = revived.begin_task("c")
    assert third == 3


def test_snapshot_is_taken_once_per_task(tmp_path):
    machine = _machine(tmp_path)
    (machine.root / "a.txt").write_text("original", encoding="utf-8")
    machine.begin_task()

    assert machine.record_before("a.txt") is True
    (machine.root / "a.txt").write_text("changed", encoding="utf-8")
    assert machine.record_before("a.txt") is False

    snapshot = machine.session_dir / "task-1" / "before" / "a.txt"
    assert snapshot.read_text(encoding="utf-8") == "original"


def test_missing_file_is_marked_absent(tmp_path):
    machine = _machine(tmp_path)
    machine.begin_task()

    machine.record_before("new.txt")

    marker = machine.session_dir / "task-1" / "before" / f"new.txt{ABSENT_MARKER}"
    assert marker.exists()


def test_paths_outside_the_workspace_are_ignored(tmp_path):
    machine = _machine(tmp_path)
    machine.begin_task()

    assert machine.record_before("../escape.txt") is False
    assert machine.record_before(tmp_path / "elsewhere.txt") is False


def test_undo_restores_the_previous_content(tmp_path):
    machine = _machine(tmp_path)
    (machine.root / "a.txt").write_text("v1", encoding="utf-8")
    machine.begin_task()
    machine.record_before("a.txt")
    (machine.root / "a.txt").write_text("v2", encoding="utf-8")
    machine.end_task()

    result = machine.undo()

    assert result.ok
    assert result.task_id == 0
    assert (machine.root / "a.txt").read_text(encoding="utf-8") == "v1"
    assert machine.active_id == 0


def test_undo_deletes_files_the_task_created(tmp_path):
    machine = _machine(tmp_path)
    machine.begin_task()
    machine.record_before("created.txt")
    (machine.root / "created.txt").write_text("hello", encoding="utf-8")
    machine.end_task()

    machine.undo()

    assert not (machine.root / "created.txt").exists()


def test_undo_at_the_root_is_refused(tmp_path):
    machine = _machine(tmp_path)
    machine.begin_task()
    machine.undo()

    result = machine.undo()

    assert not result.ok
    assert "root" in result.message


def test_switching_back_to_a_finished_task_redoes_its_changes(tmp_path):
    machine = _machine(tmp_path)
    (machine.root / "a.txt").write_text("v1", encoding="utf-8")

    machine.begin_task("one")
    machine.record_before("a.txt")
    (machine.root / "a.txt").write_text("v2", encoding="utf-8")
    machine.end_task()

    machine.begin_task("two")
    machine.record_before("a.txt")
    (machine.root / "a.txt").write_text("v3", encoding="utf-8")
    machine.end_task()

    machine.undo()                       # 回到 task 1 结束时
    assert (machine.root / "a.txt").read_text(encoding="utf-8") == "v2"

    forward = machine.switch_to(2)       # 再往前切回 task 2

    assert forward.ok
    assert (machine.root / "a.txt").read_text(encoding="utf-8") == "v3"


def test_a_sibling_branch_does_not_leak_into_the_restored_state(tmp_path):
    """撤销后开新分支：旧分支碰过的文件不能出现在新分支的状态里。"""
    machine = _machine(tmp_path)
    (machine.root / "shared.txt").write_text("base", encoding="utf-8")

    machine.begin_task("branch-a")
    machine.record_before("shared.txt")
    (machine.root / "shared.txt").write_text("from-a", encoding="utf-8")
    machine.record_before("only-a.txt")
    (machine.root / "only-a.txt").write_text("a", encoding="utf-8")
    machine.end_task()

    machine.undo()
    machine.begin_task("branch-b")
    machine.record_before("shared.txt")
    (machine.root / "shared.txt").write_text("from-b", encoding="utf-8")
    machine.end_task()

    assert machine.children(0) == [1, 2]
    statuses = {row["task_id"]: row["status"] for row in machine.history()}
    assert statuses[1] == "undone"
    assert statuses[2] == "current"

    # 切回被放弃的兄弟分支：它的文件原样回来。
    machine.switch_to(1)
    assert (machine.root / "shared.txt").read_text(encoding="utf-8") == "from-a"
    assert (machine.root / "only-a.txt").read_text(encoding="utf-8") == "a"

    # 再回到新分支：shared.txt 是 b 的内容，a 分支独有的文件被清掉。
    machine.switch_to(2)
    assert (machine.root / "shared.txt").read_text(encoding="utf-8") == "from-b"
    assert not (machine.root / "only-a.txt").exists()


def test_restoring_to_the_current_task_changes_nothing(tmp_path):
    machine = _machine(tmp_path)
    (machine.root / "a.txt").write_text("keep", encoding="utf-8")
    machine.begin_task()
    machine.record_before("a.txt")
    (machine.root / "a.txt").write_text("still keep", encoding="utf-8")
    machine.end_task()

    assert machine.preview(1) == []
    assert machine.restore_to(1).ok
    assert (machine.root / "a.txt").read_text(encoding="utf-8") == "still keep"


def test_preview_lists_creates_modifies_and_deletes(tmp_path):
    machine = _machine(tmp_path)
    (machine.root / "mod.txt").write_text("v1", encoding="utf-8")
    (machine.root / "gone.txt").write_text("v1", encoding="utf-8")
    machine.begin_task()
    machine.record_before("mod.txt")
    machine.record_before("gone.txt")
    machine.record_before("fresh.txt")
    (machine.root / "mod.txt").write_text("v2", encoding="utf-8")
    (machine.root / "gone.txt").unlink()
    (machine.root / "fresh.txt").write_text("new", encoding="utf-8")
    machine.end_task()

    changes = {item["path"]: item["action"] for item in machine.preview(0)}

    assert changes == {"mod.txt": "modify", "gone.txt": "create", "fresh.txt": "delete"}
    # 预览不能动磁盘。
    assert (machine.root / "mod.txt").read_text(encoding="utf-8") == "v2"
    assert (machine.root / "fresh.txt").exists()


def test_preview_rejects_out_of_range_ids(tmp_path):
    machine = _machine(tmp_path)
    machine.begin_task()

    assert machine.preview(99) == []
    assert not machine.restore_to(99).ok
    assert not machine.switch_to(-1).ok


def test_diff_files_reports_added_modified_deleted(tmp_path):
    machine = _machine(tmp_path)
    (machine.root / "mod.txt").write_text("v1", encoding="utf-8")
    (machine.root / "gone.txt").write_text("v1", encoding="utf-8")
    machine.begin_task()
    for name in ("mod.txt", "gone.txt", "fresh.txt"):
        machine.record_before(name)
    (machine.root / "mod.txt").write_text("v2", encoding="utf-8")
    (machine.root / "gone.txt").unlink()
    (machine.root / "fresh.txt").write_text("new", encoding="utf-8")
    machine.end_task()

    rows = {row["path"]: row["status"] for row in machine.diff_files(1)}

    assert rows == {"mod.txt": "modified", "gone.txt": "deleted", "fresh.txt": "added"}
    assert machine.change_count(1) == 3


def test_deleting_snapshots_wipes_the_tree(tmp_path):
    machine = _machine(tmp_path)
    machine.begin_task()
    machine.record_before("a.txt")
    machine.end_task()
    assert machine.session_dir.exists()

    machine.delete_snapshots()

    assert not machine.session_dir.exists()
    assert machine.history() == []


def test_broken_state_file_starts_from_an_empty_tree(tmp_path):
    machine = _machine(tmp_path)
    machine.begin_task()
    machine.state_path.write_text("{not json", encoding="utf-8")

    revived = TimeMachine(machine.root, session_id="s1", snapshots_root=tmp_path / "snaps")

    assert revived.current_id == 0
    assert revived.history() == []


class _Echo:
    name = "echo"
    description = ""
    parameters = {"type": "object", "properties": {}}

    async def execute(self, arguments: dict) -> str:
        return "echoed"


def _loop(tmp_path, turns, tools) -> Loop:
    return Loop(
        provider=ScriptedProvider(turns=list(turns)),
        tools=tools,
        session=Session.in_memory(),
        system="s",
        max_steps=5,
        workdir=tmp_path / "work",
    )


def test_attached_hooks_snapshot_edits_during_a_run(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    target = work / "a.txt"
    target.write_text("before-run", encoding="utf-8")
    loop = _loop(
        tmp_path,
        [
            ScriptedTurn(tool_calls=[ToolCall(
                id="c1", name="edit_file",
                arguments={"path": "a.txt", "old_string": "before-run", "new_string": "after-run"},
            )]),
            ScriptedTurn(content="done"),
        ],
        [EditFile(work)],
    )
    machine = attach_time_machine(loop, snapshots_root=tmp_path / "snaps", session_id="s1")

    asyncio.run(loop.run("改一下 a.txt"))

    assert target.read_text(encoding="utf-8") == "after-run"
    assert [row["title"] for row in machine.history()] == ["改一下 a.txt"]
    assert machine.history()[0]["change_count"] == 1

    machine.undo()
    assert target.read_text(encoding="utf-8") == "before-run"


def test_attached_hooks_snapshot_new_files_and_remove_them_on_undo(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    loop = _loop(
        tmp_path,
        [
            ScriptedTurn(tool_calls=[ToolCall(
                id="c1", name="write_file", arguments={"path": "new.txt", "content": "hi"},
            )]),
            ScriptedTurn(content="done"),
        ],
        [WriteFile(work)],
    )
    machine = attach_time_machine(loop, snapshots_root=tmp_path / "snaps", session_id="s1")

    asyncio.run(loop.run("建个文件"))
    assert (work / "new.txt").exists()

    machine.undo()
    assert not (work / "new.txt").exists()


def test_reading_tools_are_not_snapshotted(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    loop = _loop(
        tmp_path,
        [
            ScriptedTurn(tool_calls=[ToolCall(id="c1", name="echo", arguments={"path": "x.txt"})]),
            ScriptedTurn(content="done"),
        ],
        [_Echo()],
    )
    machine = attach_time_machine(loop, snapshots_root=tmp_path / "snaps", session_id="s1")

    asyncio.run(loop.run("go"))

    assert machine.change_count(1) == 0


def test_travel_tool_lists_previews_and_switches(tmp_path):
    machine = _machine(tmp_path)
    (machine.root / "a.txt").write_text("v1", encoding="utf-8")
    machine.begin_task("第一次改")
    machine.record_before("a.txt")
    (machine.root / "a.txt").write_text("v2", encoding="utf-8")
    machine.end_task()
    tool = machine.travel_tool()

    listed = asyncio.run(tool.execute({"action": "list"}))
    assert "第一次改" in listed
    assert "* 1 ← 0" in listed

    preview = asyncio.run(tool.execute({"action": "preview", "task_id": 0}))
    assert "modify: a.txt" in preview

    switched = asyncio.run(tool.execute({"action": "switch", "task_id": 0}))
    assert "task 0" in switched
    assert (machine.root / "a.txt").read_text(encoding="utf-8") == "v1"


def test_travel_tool_rejects_bad_arguments(tmp_path):
    machine = _machine(tmp_path)

    assert "No tasks" in asyncio.run(machine.travel_tool().execute({"action": "list"}))
    assert "task_id is required" in asyncio.run(
        machine.travel_tool().execute({"action": "preview"})
    )
    assert "unknown action" in asyncio.run(machine.travel_tool().execute({"action": "jump"}))


def test_travel_tool_is_installed_on_the_loop(tmp_path):
    loop = _loop(tmp_path, [ScriptedTurn(content="hi")], [])
    attach_time_machine(loop, snapshots_root=tmp_path / "snaps")

    assert "time_travel" in {tool.name for tool in loop.tools}
