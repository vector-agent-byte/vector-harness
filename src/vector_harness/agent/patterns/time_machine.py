"""任务级文件快照：按任务回退、前进、预览。

模型改坏文件是最高频的挫败场景。线性撤销（"退一步"）不够用 —— 用户常常
想撤掉第 3 轮任务、保留第 4 轮，或者撤销之后在原来的位置开一条新分支。
所以历史是一棵树：

    task-1 → task-2 → task-3
                  ↘ task-4

每个任务带两棵快照树：

``task-N/before/``
    任务 N **第一次**改某个文件之前，这个文件的样子。文件当时不存在，
    就写一个 ``<路径>.clacky-absent`` 标记 —— 回退时删掉它，而不是拷回内容。
    同一个文件在一个任务里只记第一次，后面的改动不覆盖这份"真实起点"。

``task-N/after/``
    任务 N 结束时，它碰过的那些文件的样子。任务离开"最新"位置时冻结写入。

回退到任务 T 的算法：沿 T 的祖先链（T → 根）找，每个文件取**最近的**那个
AFTER；祖先链上从没碰过的文件，退回会话开始前的 BEFORE；连 BEFORE 都没有
（会话开始前就不存在），就删掉。这样兄弟分支的文件不会漏进来，也不会被
误删 —— 这正是线性重放做不到的。

快照全部落在 ``$VECTOR_DATA_HOME/snapshots/<会话>/``，不碰工作目录。
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from vector_harness.agent.core.config import _vector_home
from vector_harness.agent.core.loop import Loop
from vector_harness.agent.types import ToolCall

_logger = logging.getLogger("vector_harness.time_machine")

# 文件在任务开始前不存在时，快照旁放这个后缀的标记文件。
ABSENT_MARKER = ".clacky-absent"

# 会改文件内容的工具。只有这两类需要在执行前存 BEFORE。
SNAPSHOT_TOOLS = frozenset({"write_file", "edit_file"})

TITLE_LIMIT = 60
DEFAULT_HISTORY = 10


def _truncate_title(text: str | None) -> str | None:
    """把标题压成单行。多行输入在时间线上会撑破一行。"""
    if text is None:
        return None
    collapsed = " ".join(str(text).split())
    if not collapsed:
        return None
    return collapsed if len(collapsed) <= TITLE_LIMIT else collapsed[: TITLE_LIMIT - 3] + "..."


@dataclass
class _Task:
    task_id: int
    parent: int
    title: str | None
    started_at: float
    ended_at: float | None = None

    def to_dict(self) -> dict:
        return {
            "task_id": self.task_id,
            "parent": self.parent,
            "title": self.title,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
        }

    @classmethod
    def from_dict(cls, data: dict) -> _Task:
        return cls(
            task_id=int(data["task_id"]),
            parent=int(data.get("parent", 0)),
            title=data.get("title"),
            started_at=float(data.get("started_at", 0.0)),
            ended_at=data.get("ended_at"),
        )


@dataclass(frozen=True)
class Travel:
    """一次回退/前进的结果。``ok`` 为假时 ``message`` 说明为什么没做。"""

    ok: bool
    message: str
    task_id: int | None = None


class TimeMachine:
    """一个会话的整棵任务树。

    状态（任务编号、父子关系、标题）落在 ``<会话目录>/state.json``，因为
    agent 每次运行都是新对象，任务编号必须跨进程延续 —— 否则每轮都会从
    task-1 重新开始，快照目录互相覆盖。
    """

    def __init__(self, root: Path, *, session_id: str, snapshots_root: Path | None = None) -> None:
        self.root = Path(root)
        self.session_id = str(session_id)
        base = _vector_home() / "snapshots" if snapshots_root is None else Path(snapshots_root)
        self.snapshots_root = base
        self._lock = threading.RLock()
        self._tasks: dict[int, _Task] = {}
        self._current = 0
        self._active = 0
        self._dirty = False
        self._load()

    # ------------------------------------------------------------------ 落盘

    @property
    def session_dir(self) -> Path:
        return self.snapshots_root / self.session_id

    @property
    def state_path(self) -> Path:
        return self.session_dir / "state.json"

    @property
    def current_id(self) -> int:
        return self._current

    @property
    def active_id(self) -> int:
        return self._active

    def _task_dir(self, task_id: int) -> Path:
        return self.session_dir / f"task-{task_id}"

    def _load(self) -> None:
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        try:
            self._current = int(data.get("current", 0))
            self._active = int(data.get("active", 0))
            for item in data.get("tasks", []):
                task = _Task.from_dict(item)
                self._tasks[task.task_id] = task
        except (KeyError, TypeError, ValueError):
            # 状态文件坏掉时从空树开始。旧快照还在，只是这一轮连不上。
            _logger.warning("unreadable time machine state: %s", self.state_path, exc_info=True)
            self._tasks.clear()
            self._current = 0
            self._active = 0

    def _save(self) -> None:
        payload = {
            "session_id": self.session_id,
            "current": self._current,
            "active": self._active,
            "tasks": [self._tasks[tid].to_dict() for tid in sorted(self._tasks)],
        }
        try:
            self.session_dir.mkdir(parents=True, exist_ok=True)
            tmp = self.state_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, self.state_path)
        except OSError:
            _logger.warning("could not persist time machine state", exc_info=True)

    # ------------------------------------------------------------------ 任务

    def begin_task(self, title: str | None = None) -> int:
        """开一个新任务，父节点是当前活跃任务。返回新任务编号。

        离开当前任务之前先把它的结束状态冻进 AFTER —— 否则它一旦被兄弟
        分支取代，就再也没有记录能让人切回来。
        """
        with self._lock:
            self._checkpoint_after(self._active)
            now = time.time()
            leaving = self._tasks.get(self._active)
            if leaving is not None and leaving.ended_at is None:
                leaving.ended_at = now
            parent = self._active
            self._current += 1
            self._active = self._current
            self._tasks[self._active] = _Task(
                task_id=self._active,
                parent=parent,
                title=_truncate_title(title),
                started_at=now,
            )
            self._dirty = False
            self._save()
            return self._active

    def set_title(self, title: str | None) -> None:
        """补上标题。调用方常常先开任务、后才知道用户说了什么。"""
        with self._lock:
            task = self._tasks.get(self._active)
            if task is None:
                return
            task.title = _truncate_title(title)
            self._save()

    def end_task(self) -> None:
        """关闭当前任务并冻结它的 AFTER。一轮结束时调用。"""
        with self._lock:
            task = self._tasks.get(self._active)
            if task is not None and task.ended_at is None:
                task.ended_at = time.time()
            self._checkpoint_after(self._active)
            self._save()

    # ------------------------------------------------------------------ 快照

    def record_before(self, path: str | Path) -> bool:
        """记下这个文件在当前任务开始前的样子。返回是否新记了一条。

        同一任务同一文件只记第一次；后续调用是空操作，最早那份才是真正的
        "改动前"。工作目录外的路径直接忽略 —— 那些文件不归这里管。
        """
        with self._lock:
            if self._current <= 0:
                self.begin_task()
            rel = self._relative(path)
            if rel is None:
                return False
            before_dir = self._task_dir(self._current) / "before"
            snapshot = before_dir / rel
            marker = _marker_for(snapshot)
            if snapshot.exists() or marker.exists():
                return False
            self._dirty = True
            try:
                if (self.root / rel).is_file():
                    snapshot.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(self.root / rel, snapshot)
                else:
                    marker.parent.mkdir(parents=True, exist_ok=True)
                    marker.touch()
            except OSError:
                # 存快照不能把真正的文件操作搞挂。
                _logger.warning("could not snapshot %s", rel, exc_info=True)
                return False
            return True

    def _checkpoint_after(self, task_id: int) -> None:
        """把任务碰过的文件当前的样子冻进 AFTER。

        只拷 BEFORE 里出现过的文件 —— 任务是"碰过哪些就记哪些"，不是整棵树。
        """
        if task_id <= 0:
            return
        if task_id == self._current and not self._dirty:
            return
        before_dir = self._task_dir(task_id) / "before"
        if not before_dir.is_dir():
            if task_id == self._current:
                self._dirty = False
            return
        after_dir = self._task_dir(task_id) / "after"
        try:
            shutil.rmtree(after_dir, ignore_errors=True)
            for rel in _entries(before_dir):
                target = self.root / rel
                dest = after_dir / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                if target.is_file():
                    shutil.copyfile(target, dest)
                else:
                    _marker_for(dest).touch()
        except OSError:
            _logger.warning("could not checkpoint task %s", task_id, exc_info=True)
            return
        if task_id == self._current:
            self._dirty = False

    # ------------------------------------------------------------------ 恢复

    def restore_plan(self, task_id: int) -> dict[str, dict[str, str | None]]:
        """算出"回退到任务 T 结束时"每个文件该怎么办，不碰磁盘。

        返回 ``{相对路径: {"action": "restore"|"delete", "source": 快照路径|None}}``。
        """
        with self._lock:
            self._checkpoint_after(self._active)
            return self._plan(task_id)

    def _plan(self, task_id: int) -> dict[str, dict[str, str | None]]:
        ancestors: list[int] = []
        tid = task_id
        while tid and tid not in ancestors:
            ancestors.append(tid)
            task = self._tasks.get(tid)
            tid = task.parent if task is not None else 0

        touched: set[str] = set()
        for known in self._tasks:
            touched.update(_entries(self._task_dir(known) / "before"))

        plan: dict[str, dict[str, str | None]] = {}
        for rel in sorted(touched):
            decision: dict[str, str | None] = {"action": "delete", "source": None}
            matched = False
            for aid in ancestors:
                content, absent = _snapshot_paths(self._task_dir(aid) / "after", rel)
                if content is not None:
                    decision = {"action": "restore", "source": str(content)}
                    matched = True
                    break
                if absent:
                    matched = True
                    break
            if not matched:
                initial = self._earliest_before(rel)
                if initial is not None:
                    decision = {"action": "restore", "source": str(initial)}
            plan[rel] = decision
        return plan

    def _earliest_before(self, rel: str) -> Path | None:
        """会话开始前这个文件的内容。最早记下的 BEFORE 是内容就拷它，是
        标记就返回 None（会话开始前不存在，回退时删掉）。"""
        for tid in sorted(self._tasks):
            content, absent = _snapshot_paths(self._task_dir(tid) / "before", rel)
            if content is not None:
                return content
            if absent:
                return None
        return None

    def restore_to(self, task_id: int) -> Travel:
        """把工作目录改回任务 T 结束时的状态，并把活跃任务设为 T。"""
        with self._lock:
            if task_id < 0 or task_id > self._current:
                return Travel(False, f"Invalid task id: {task_id}")
            plan = self._plan_after_checkpoint(task_id)
            try:
                for rel, decision in plan.items():
                    target = self.root / rel
                    if decision["action"] == "delete":
                        target.unlink(missing_ok=True)
                    else:
                        target.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(decision["source"], target)
            except OSError as exc:
                return Travel(False, f"Restore failed: {exc}")
            self._active = task_id
            # 磁盘被我们改过了，活跃任务的 AFTER 不再可信。
            self._dirty = True
            self._save()
            return Travel(True, f"Restored to the end of task {task_id}", task_id)

    def _plan_after_checkpoint(self, task_id: int) -> dict[str, dict[str, str | None]]:
        self._checkpoint_after(self._active)
        return self._plan(task_id)

    def preview(self, task_id: int) -> list[dict[str, str]]:
        """预览回退会改动哪些文件。只列真的会变的，按路径排序。"""
        with self._lock:
            if task_id < 0 or task_id > self._current:
                return []
            plan = self._plan_after_checkpoint(task_id)
            changes: list[dict[str, str]] = []
            for rel, decision in plan.items():
                target = self.root / rel
                exists = target.is_file()
                if decision["action"] == "delete":
                    if exists:
                        changes.append({"path": rel, "action": "delete"})
                    continue
                source = decision["source"]
                if source is None or not Path(source).is_file():
                    continue
                if not exists:
                    changes.append({"path": rel, "action": "create"})
                elif not _same_file(Path(source), target):
                    changes.append({"path": rel, "action": "modify"})
            changes.sort(key=lambda item: item["path"])
            return changes

    # ------------------------------------------------------------------ 导航

    def undo(self) -> Travel:
        """退回父任务。根任务（0）代表会话开始前的状态。"""
        with self._lock:
            if self._active == 0:
                return Travel(False, "Already at the root")
            task = self._tasks.get(self._active)
            if task is None:
                return Travel(False, "Already at the root")
            parent = task.parent
            result = self.restore_to(parent)
            if not result.ok:
                return result
            return Travel(True, f"Undid task {task.task_id}, now at task {parent}", parent)

    def switch_to(self, task_id: int) -> Travel:
        """跳到某个已有任务。0 是会话开始前的状态，和 ``undo`` 的终点同一个。

        允许直接跳回 0，否则从 task 5 想回到起点就得连按五次撤销。
        """
        with self._lock:
            if task_id < 0 or task_id > self._current:
                return Travel(False, f"Invalid task id: {task_id}")
            return self.restore_to(task_id)

    def children(self, task_id: int) -> list[int]:
        return [tid for tid, task in self._tasks.items() if task.parent == task_id]

    def _ancestors(self) -> set[int]:
        chain: set[int] = set()
        tid = self._active
        while True:
            chain.add(tid)
            task = self._tasks.get(tid)
            if task is None or tid <= 0 or task.parent == tid:
                break
            tid = task.parent
        return chain

    def history(self, limit: int = DEFAULT_HISTORY) -> list[dict]:
        """最近的任务，越新越靠后。状态是相对**活跃链**算的，不是编号大小。"""
        with self._lock:
            if self._current <= 0:
                return []
            chain = self._ancestors()
            picked = sorted(self._tasks)[-limit:] if limit > 0 else sorted(self._tasks)
            rows: list[dict] = []
            for tid in picked:
                task = self._tasks[tid]
                if tid == self._active:
                    status = "current"
                elif tid in chain:
                    status = "past"
                else:
                    status = "undone"
                rows.append({
                    "task_id": tid,
                    "parent_task_id": task.parent,
                    "title": task.title,
                    "started_at": task.started_at,
                    "ended_at": task.ended_at,
                    "status": status,
                    "has_branches": len(self.children(tid)) > 1,
                    "change_count": self.change_count(tid),
                })
            return rows

    def change_count(self, task_id: int) -> int:
        """这个任务碰过多少个文件。"""
        base = self._task_dir(task_id)
        return len(_entries(base / "before") | _entries(base / "after"))

    def diff_files(self, task_id: int) -> list[dict[str, str]]:
        """任务自己的改动：before 对 after。最新任务没有 AFTER 时全算 modified。"""
        base = self._task_dir(task_id)
        before_dir, after_dir = base / "before", base / "after"
        rels = sorted(_entries(before_dir) | _entries(after_dir))
        rows: list[dict[str, str]] = []
        for rel in rels:
            before_content, before_absent = _snapshot_paths(before_dir, rel)
            after_content, after_absent = _snapshot_paths(after_dir, rel)
            if before_absent and after_content is not None:
                status = "added"
            elif before_content is not None and after_absent:
                status = "deleted"
            else:
                status = "modified"
            rows.append({"path": rel, "status": status})
        return rows

    def delete_snapshots(self) -> None:
        """清掉这个会话的全部快照。会话被删时调用。"""
        with self._lock:
            shutil.rmtree(self.session_dir, ignore_errors=True)
            self._tasks.clear()
            self._current = 0
            self._active = 0
            self._dirty = False

    # ------------------------------------------------------------------ 工具

    def travel_tool(self) -> _TravelTool:
        return _TravelTool(self)

    def _relative(self, path: str | Path) -> str | None:
        """工作目录内的相对路径。出界的返回 None。"""
        raw = Path(str(path))
        full = raw if raw.is_absolute() else self.root / raw
        try:
            rel = full.resolve().relative_to(self.root.resolve())
        except (OSError, ValueError):
            return None
        if not rel.parts:
            return None
        return rel.as_posix()


def _marker_for(snapshot: Path) -> Path:
    return snapshot.with_name(snapshot.name + ABSENT_MARKER)


def _snapshot_paths(directory: Path, rel: str) -> tuple[Path | None, bool]:
    """``(内容快照, 是否有缺失标记)``。两个都没有时是 ``(None, False)``。"""
    content = directory / rel
    try:
        if content.is_file():
            return content, False
        if _marker_for(content).exists():
            return None, True
    except OSError:
        pass
    return None, False


def _entries(directory: Path) -> set[str]:
    """一个快照目录里的相对路径集合，缺失标记的后缀已经剥掉。"""
    found: set[str] = set()
    try:
        if not directory.is_dir():
            return found
        for path in directory.rglob("*"):
            if not path.is_file():
                continue
            rel = path.relative_to(directory).as_posix()
            if rel.endswith(ABSENT_MARKER):
                rel = rel[: -len(ABSENT_MARKER)]
            found.add(rel)
    except OSError:
        return found
    return found


def _same_file(left: Path, right: Path) -> bool:
    try:
        if left.stat().st_size != right.stat().st_size:
            return False
        return left.read_bytes() == right.read_bytes()
    except OSError:
        return False


# ---------------------------------------------------------------------- 钩子


@dataclass
class _SnapshotHook:
    """``before_tool_use``：改文件的工具执行前，先记下目标文件的原样。"""

    machine: TimeMachine

    def __call__(self, call: ToolCall, messages=None):
        if call.name not in SNAPSHOT_TOOLS:
            return None
        arguments = call.arguments if isinstance(call.arguments, dict) else {}
        path = arguments.get("path")
        if isinstance(path, str) and path.strip():
            self.machine.record_before(path)
        return None


@dataclass
class _StartHook:
    """``on_start``：每条用户消息开一个新任务，用消息开头当标题。"""

    machine: TimeMachine

    def __call__(self, user_text: str):
        self.machine.begin_task(user_text)
        return None


@dataclass
class _CompleteHook:
    """``on_complete``：冻结这一轮的结束状态。"""

    machine: TimeMachine

    def __call__(self, result=None, messages=None):
        self.machine.end_task()
        return None


@dataclass
class _TravelTool:
    """让模型自己回退、前进、看时间线。"""

    machine: TimeMachine
    name: str = "time_travel"
    description: str = (
        "查看任务时间线，预览或执行文件状态回退。"
        "action=list 列出任务；preview 预览回退到某个任务会改动哪些文件（需要 task_id）；"
        "undo 退回上一轮；switch 跳到指定任务（需要 task_id）。"
        "只在用户明确要求撤销/回退/切回某个任务时使用。"
    )
    parameters: dict = field(
        default_factory=lambda: {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["list", "preview", "undo", "switch"]},
                "task_id": {"type": "integer"},
            },
            "required": ["action"],
        }
    )

    async def execute(self, arguments: dict) -> str:
        action = str(arguments.get("action", "list"))
        task_id = _as_int(arguments.get("task_id"))
        if action == "list":
            return self._render_history()
        if action == "undo":
            return self._render_travel(self.machine.undo())
        if action in ("preview", "switch"):
            if task_id is None:
                return "Error: task_id is required for this action"
            if action == "preview":
                return self._render_preview(task_id)
            return self._render_travel(self.machine.switch_to(task_id))
        return f"Error: unknown action: {action}"

    def _render_history(self) -> str:
        rows = self.machine.history()
        if not rows:
            return "No tasks recorded yet."
        lines = ["任务时间线（← 父任务）："]
        for row in rows:
            mark = {"current": "*", "past": " ", "undone": "x"}[row["status"]]
            title = row["title"] or f"Task {row['task_id']}"
            branch = " 有分支" if row["has_branches"] else ""
            lines.append(
                f"{mark} {row['task_id']} ← {row['parent_task_id']}  "
                f"{row['change_count']} 个文件  {title}{branch}"
            )
        return "\n".join(lines)

    def _render_preview(self, task_id: int) -> str:
        changes = self.machine.preview(task_id)
        if not changes:
            return f"回退到任务 {task_id} 不会改动任何文件。"
        lines = [f"回退到任务 {task_id} 会改动 {len(changes)} 个文件："]
        for change in changes:
            lines.append(f"- {change['action']}: {change['path']}")
        return "\n".join(lines)

    @staticmethod
    def _render_travel(result: Travel) -> str:
        return result.message


def _as_int(value) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def session_id_for(loop: Loop) -> str:
    """快照目录名。有会话文件就用文件名，没有就落到 ``default``。"""
    path = getattr(loop.session, "path", None)
    if path is None:
        return "default"
    return Path(path).stem or "default"


def attach_time_machine(
    loop: Loop,
    root: Path | None = None,
    *,
    session_id: str | None = None,
    snapshots_root: Path | None = None,
    with_tool: bool = True,
) -> TimeMachine:
    """接上三个钩子，可选装 ``time_travel`` 工具。

    ``on_start`` 开任务、``before_tool_use`` 存 BEFORE、``on_complete`` 冻结
    AFTER。不碰 ``Loop`` 本身，也不需要工具改签名。
    """
    machine = TimeMachine(
        root if root is not None else (loop.workdir or Path.cwd()),
        session_id=session_id if session_id is not None else session_id_for(loop),
        snapshots_root=snapshots_root,
    )
    loop.hooks.add("on_start", _StartHook(machine))
    loop.hooks.add("before_tool_use", _SnapshotHook(machine))
    loop.hooks.add("on_complete", _CompleteHook(machine))
    if with_tool:
        loop.replace_tool(machine.travel_tool())
    return machine
