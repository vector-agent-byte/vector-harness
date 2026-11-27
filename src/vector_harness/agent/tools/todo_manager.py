"""多步任务的计划与追踪。

TodoManager 是有状态的：同一个实例跨工具调用持久保存待办列表。
Agent 在创建工具时传入同一个实例即可保持状态。

操作：
  add      - 添加一条或多条待办（task 可以是字符串或字符串数组）
  list     - 列出所有待办
  complete - 把一条或多条待办标记为完成（id 可以是整数或整数数组）
  remove   - 删除一条或多条待办
  clear    - 清空所有待办
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


@dataclass
class TodoManager:
    """在内存里管理多步任务的待办列表。"""

    name: str = "todo_manager"
    description: str = (
        "计划并追踪多步任务。trivial 的单步请求不需要调用。\n\n"
        "action 取值：add | list | complete | remove | clear\n"
        "task 和 id 均可传单值或数组，支持批量操作。\n"
        "只在任务真正完成后才调用 complete，不要按子步骤调用。"
    )
    parameters: dict = field(
        default_factory=lambda: {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["add", "list", "complete", "remove", "clear"],
                    "description": "要执行的操作",
                },
                "task": {
                    "description": "add 时：任务描述，字符串或字符串数组",
                    "oneOf": [
                        {"type": "string"},
                        {"type": "array", "items": {"type": "string"}},
                    ],
                },
                "id": {
                    "description": "complete/remove 时：任务 ID，整数或整数数组",
                    "oneOf": [
                        {"type": "integer"},
                        {"type": "array", "items": {"type": "integer"}},
                    ],
                },
            },
            "required": ["action"],
        }
    )

    # 内部待办列表，跨调用持久
    _todos: list[dict[str, Any]] = field(default_factory=list, repr=False)

    async def execute(self, arguments: dict) -> str:
        action = arguments.get("action", "")
        if not isinstance(action, str):
            action = str(action)

        task_arg = arguments.get("task")
        id_arg = arguments.get("id")

        tasks = self._normalize_list(task_arg, str)
        ids = self._normalize_list(id_arg, int)

        if action == "add":
            return self._add(tasks)
        elif action == "list":
            return self._list()
        elif action == "complete":
            return self._complete(ids)
        elif action == "remove":
            return self._remove(ids)
        elif action == "clear":
            return self._clear()
        else:
            return f"Error: unknown action '{action}'"

    # ── actions ──────────────────────────────────────────────────────────────

    def _add(self, tasks: list[str]) -> str:
        clean = [t.strip() for t in tasks if isinstance(t, str) and t.strip()]
        if not clean:
            return "Error: at least one non-empty task description is required"

        # 自动清除已完成的旧任务
        self._todos = [t for t in self._todos if t["status"] != "completed"]

        next_id = (max((t["id"] for t in self._todos), default=0) + 1) if self._todos else 1
        added: list[dict[str, Any]] = []
        for i, desc in enumerate(clean):
            todo = {"id": next_id + i, "task": desc, "status": "pending", "created_at": _now_iso()}
            self._todos.append(todo)
            added.append(todo)

        lines = [f"  #{t['id']}: {t['task']}" for t in added]
        return f"Added {len(added)} task(s):\n" + "\n".join(lines) + "\n\nIMPORTANT: start working on these tasks now using other tools."

    def _list(self) -> str:
        if not self._todos:
            return "Todo list is empty."
        pending = [t for t in self._todos if t["status"] == "pending"]
        done = [t for t in self._todos if t["status"] == "completed"]
        lines: list[str] = []
        for t in pending:
            lines.append(f"  [ ] #{t['id']}: {t['task']}")
        for t in done:
            lines.append(f"  [x] #{t['id']}: {t['task']}")
        summary = f"Total: {len(self._todos)} (pending: {len(pending)}, done: {len(done)})"
        return summary + "\n" + "\n".join(lines)

    def _complete(self, ids: list[int]) -> str:
        if not ids:
            return "Error: id is required"
        now = _now_iso()
        done: list[int] = []
        not_found: list[int] = []
        for tid in ids:
            todo = next((t for t in self._todos if t["id"] == tid), None)
            if todo is None:
                not_found.append(tid)
            elif todo["status"] != "completed":
                todo["status"] = "completed"
                todo["completed_at"] = now
                done.append(tid)

        # 全部完成后自动清空
        if self._todos and all(t["status"] == "completed" for t in self._todos):
            total = len(self._todos)
            self._todos.clear()
            return f"Completed #{', #'.join(map(str, done))}. All {total} tasks done - list cleared."

        pending_left = [t for t in self._todos if t["status"] == "pending"]
        parts: list[str] = []
        if done:
            parts.append(f"Completed: #{', #'.join(map(str, done))}")
        if not_found:
            parts.append(f"Not found: #{', #'.join(map(str, not_found))}")
        if pending_left:
            nxt = pending_left[0]
            parts.append(f"Next: #{nxt['id']} {nxt['task']}")
        return "; ".join(parts) if parts else "No change."

    def _remove(self, ids: list[int]) -> str:
        if not ids:
            return "Error: id is required"
        removed: list[int] = []
        not_found: list[int] = []
        for tid in ids:
            before = len(self._todos)
            self._todos = [t for t in self._todos if t["id"] != tid]
            if len(self._todos) < before:
                removed.append(tid)
            else:
                not_found.append(tid)
        parts: list[str] = []
        if removed:
            parts.append(f"Removed: #{', #'.join(map(str, removed))}")
        if not_found:
            parts.append(f"Not found: #{', #'.join(map(str, not_found))}")
        return "; ".join(parts) if parts else "No change."

    def _clear(self) -> str:
        count = len(self._todos)
        self._todos.clear()
        return f"Cleared {count} task(s)."

    # ── helpers ───────────────────────────────────────────────────────────────

    @staticmethod
    def _normalize_list(value: Any, cast: type) -> list:
        if value is None:
            return []
        if isinstance(value, list):
            result: list = []
            for item in value:
                try:
                    result.append(cast(item))
                except (TypeError, ValueError):
                    pass
            return result
        try:
            return [cast(value)]
        except (TypeError, ValueError):
            return []
