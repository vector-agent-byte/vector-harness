"""TodoList 计划模式（工具方式）。

模型通过 update_todos 工具维护待办列表，不再通过独立的计划请求生成 JSON。
执行完成后若有未完成任务，自动推进直到全部办完。
"""
from __future__ import annotations

from vector_harness.agent.core.loop import Loop
from vector_harness.agent.core.task_state import TaskContext, render_todos
from vector_harness.agent.tools.update_todos import UpdateTodosTool
from vector_harness.agent.types import RunResult

_PLAN_PROMPT = (
    "当请求需要多个步骤时，先调用 update_todos 把任务拆成待办列表，再按顺序执行。\n"
    "每步开始前把状态改为 in_progress，完成后改为 completed，同一时间只许一项 in_progress。\n"
    "简单的一句话问答不必生成待办列表。"
)

_CONTINUE_PROMPT = (
    "计划尚未完成，以下任务仍未完成，请继续执行，"
    "并用 update_todos 更新状态：\n{todos}"
)


class TodoPlan:
    """工具化计划：模型调用 update_todos 维护 todolist，harness 自动推进未完成任务。"""

    def __init__(self, loop: Loop) -> None:
        self._tool = UpdateTodosTool(loop.session)
        loop.replace_tool(self._tool)
        loop.install_prompt(_PLAN_PROMPT)
        if not any(isinstance(transform, TaskContext) for transform in loop.context_transforms):
            loop.context_transforms.append(TaskContext(loop.session))
        self.loop = loop

    async def run(self, user_text: str) -> RunResult:
        self._tool.reset()
        result = await self.loop.run(user_text)
        total_steps = result.steps

        while result.status == "complete" and self._tool.updated_this_run and self._tool.unfinished():
            reminder = _CONTINUE_PROMPT.format(todos=render_todos(self._tool.unfinished()))
            result = await self.loop.run(reminder)
            total_steps += result.steps

        self._tool.reset()
        return RunResult(
            status=result.status,
            text=result.text,
            steps=total_steps,
            session_path=result.session_path,
        )
