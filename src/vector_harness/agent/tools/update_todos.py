"""模型维护待办列表的工具——全量快照语义。

模型每次传入完整的 todos 列表（全量覆盖），harness 侧用 TaskState 持久化到会话。
plan 模式（TodoPlan）在此基础上增加"自动续跑未完成任务"能力。
"""

from __future__ import annotations

import json

from vector_harness.agent.core.task_state import TaskState, normalize_todos, render_todos
from vector_harness.agent.core.session import Session
from vector_harness.agent.types import Message, ToolCall


class UpdateTodosTool:
    """模型用来创建和更新 todolist 的工具。harness 侧维护状态，强制执行约束。"""

    name = "update_todos"
    description = (
        "创建或更新当前任务的待办列表（全量覆盖，非增量）。"
        "同一时间至多一个任务为 in_progress。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "todos": {
                "type": "array",
                "description": "完整的待办列表，按执行顺序排列",
                "items": {
                    "type": "object",
                    "properties": {
                        "id":      {"type": "integer", "description": "序号，从 1 开始"},
                        "content": {"type": "string",  "description": "这一步要做什么"},
                        "status":  {
                            "type": "string",
                            "enum": ["pending", "in_progress", "completed"],
                        },
                    },
                    "required": ["id", "content", "status"],
                },
            }
        },
        "required": ["todos"],
    }

    def __init__(self, session: Session | None = None) -> None:
        self.session = session if session is not None else Session.in_memory()
        self.state = TaskState(self.session)
        self.updated_this_run = False

    @property
    def todos(self) -> list[dict]:
        return self.state.restore()

    async def execute(self, arguments: dict) -> str:
        todos = normalize_todos(arguments)
        return json.dumps({"kind": "todo_snapshot", "version": 1, "todos": todos}, ensure_ascii=False)

    def after_result_persisted(self, call: ToolCall, result: Message) -> None:
        if self.state.record(call, result):
            self.updated_this_run = True

    def for_session(self, session: Session) -> UpdateTodosTool:
        return UpdateTodosTool(session)

    def unfinished(self) -> list[dict]:
        return [t for t in self.todos if t["status"] != "completed"]

    def reset(self) -> None:
        self.updated_this_run = False
