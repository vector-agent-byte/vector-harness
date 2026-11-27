# 向后兼容的再导出。实现已移至 core/task_state。
from vector_harness.agent.core.task_state import (  # noqa: F401
    TaskContext,
    TaskState,
    normalize_todos,
    render_todos,
    task_context_chars,
)
