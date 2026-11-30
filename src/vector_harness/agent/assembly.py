"""把模式装到工具循环上。

终端的 ``build_agent`` 和嵌入用的 ``attach`` 都调用 ``apply_patterns``。
每种模式怎么挂上，写在该模式自己的 ``attach_*`` 里。这里只决定顺序和重复装配：

同名工具就地替换；同一段提示已经在系统提示里就不再追加；
压缩只保留一份并更新阈值；计划和反思按「循环、计划、反思」重新包一层，不叠加。
传入 ``False`` 的开关不拆掉已经装上的模式。

这个模块可以导入模式。核心和包的顶部导入不会加载它。
"""

from __future__ import annotations

from pathlib import Path

from vector_harness.agent.core.agent import VectorHarness
from vector_harness.agent.core.loop import Loop
from vector_harness.agent.types import Model, Runnable


def _load_patterns() -> None:
    """导入本模块时加载模式包。``attach`` 的延迟导出依赖这一点。"""
    import vector_harness.agent.patterns.compact
    import vector_harness.agent.patterns.idle_compression
    import vector_harness.agent.patterns.memory
    import vector_harness.agent.patterns.plan
    import vector_harness.agent.patterns.reflect
    import vector_harness.agent.patterns.skills
    import vector_harness.agent.patterns.subagent


_load_patterns()

DEFAULT_MAX_CHARS = 80000
DEFAULT_KEEP_LAST = 8
DEFAULT_CHILD_MAX_STEPS = 50


def runner_chain(runner: object) -> str:
    """从外到内列出运行对象的类型名，直到工具循环。"""
    names: list[str] = []
    current = runner
    while current is not None:
        names.append(type(current).__name__)
        inner = getattr(current, "inner", None)
        if inner is not None:
            current = inner
            continue
        loop = getattr(current, "loop", None)
        if loop is not None and loop is not current:
            current = loop
            continue
        break
    return " -> ".join(names)


def apply_patterns(
    loop: Loop,
    runner: Runnable,
    *,
    provider: Model,
    skills_dir: Path | None = None,
    skill_name: str | None = None,
    skill_names: list[str] | None = None,
    memory_path: Path | None = None,
    memory_dir: Path | None = None,
    memory_update: bool = False,
    compact: bool = False,
    idle_compress: bool = False,
    plan: bool = False,
    reflect: bool = False,
    goal: bool = False,
    goal_max_turns: int = 20,
    subagents: bool = False,
    time_machine: bool = False,
    max_chars: int = DEFAULT_MAX_CHARS,
    keep_last: int = DEFAULT_KEEP_LAST,
    child_max_steps: int = DEFAULT_CHILD_MAX_STEPS,
) -> Runnable:
    """把打开的模式装到 ``loop`` 上，返回最外层运行对象。

    ``memory_path`` 是一直在用的单文件记忆，全文进系统提示。
    ``memory_dir`` 是按需召回的目录，两者互不影响，可以同时开。
    """
    if skills_dir is not None:
        from vector_harness.agent.patterns.skills import attach_skills

        attach_skills(loop, skills_dir, only=skill_names if skill_names is not None else skill_name)
    if memory_path is not None:
        from vector_harness.agent.patterns.memory import attach_memory

        attach_memory(loop, memory_path)
    if memory_dir is not None:
        from vector_harness.agent.patterns.memory_inject import attach_memory_injection

        # 单文件记忆已经整份在系统提示里了，目录里同名文件不再召回一次。
        exclude = frozenset()
        if memory_path is not None and memory_path.parent.resolve() == memory_dir.resolve():
            exclude = frozenset({memory_path.name})
        attach_memory_injection(loop, memory_dir, provider, exclude=exclude)
    if time_machine:
        from vector_harness.agent.patterns.time_machine import attach_time_machine

        attach_time_machine(loop)
    if compact:
        from vector_harness.agent.patterns.compact import attach_compaction

        attach_compaction(
            loop, provider, max_chars=max_chars, keep_last=keep_last
        )
    if subagents:
        from vector_harness.agent.patterns.subagent import attach_delegate

        attach_delegate(loop, provider=provider, max_steps=child_max_steps)
    wrapped = _rewrap(loop, runner, plan=plan, reflect=reflect)
    if goal:
        from vector_harness.agent.patterns.goal import GoalLoop

        if not isinstance(wrapped, GoalLoop):
            wrapped = GoalLoop(wrapped, max_turns=goal_max_turns)
        else:
            wrapped.max_turns = goal_max_turns
    if memory_update and memory_dir is not None:
        from vector_harness.agent.patterns.memory_update import attach_memory_update

        wrapped = attach_memory_update(loop, wrapped, memory_dir, provider)
    from vector_harness.agent.patterns.compact import Compaction
    from vector_harness.agent.patterns.task_state import TaskContext, task_context_chars

    has_task_context = any(isinstance(item, TaskContext) for item in loop.context_transforms)
    loop.context_transforms.sort(key=lambda item: 0 if isinstance(item, Compaction) else 1)
    for transform in loop.context_transforms:
        if isinstance(transform, Compaction):
            transform.extra_context_chars = task_context_chars if has_task_context else None
    if idle_compress:
        from vector_harness.agent.patterns.idle_compression import attach_idle_compression

        wrapped = attach_idle_compression(loop, wrapped, max_chars=max_chars, keep_last=keep_last)
    return wrapped


def attach(
    agent: VectorHarness,
    *,
    skills_dir: Path | None = None,
    skill_name: str | None = None,
    skill_names: list[str] | None = None,
    memory_path: Path | None = None,
    memory_dir: Path | None = None,
    memory_update: bool = False,
    compact: bool = False,
    idle_compress: bool = False,
    plan: bool = False,
    reflect: bool = False,
    goal: bool = False,
    goal_max_turns: int = 20,
    subagents: bool = False,
    time_machine: bool = False,
    max_chars: int = DEFAULT_MAX_CHARS,
    keep_last: int = DEFAULT_KEEP_LAST,
    child_max_steps: int = DEFAULT_CHILD_MAX_STEPS,
) -> None:
    """按显式参数装配。未打开的模式不挂上，已经打开的模式不会被拆掉。"""
    agent.runner = apply_patterns(
        agent.loop,
        agent.runner,
        provider=agent.llm,
        skills_dir=skills_dir,
        skill_name=skill_name,
        skill_names=skill_names,
        memory_path=memory_path,
        memory_dir=memory_dir,
        memory_update=memory_update,
        compact=compact,
        idle_compress=idle_compress,
        plan=plan,
        reflect=reflect,
        goal=goal,
        goal_max_turns=goal_max_turns,
        subagents=subagents,
        time_machine=time_machine,
        max_chars=max_chars,
        keep_last=keep_last,
        child_max_steps=child_max_steps,
    )
    agent.system_prompt = agent.loop.system


def _rewrap(loop: Loop, runner: Runnable, *, plan: bool, reflect: bool) -> Runnable:
    """需要计划或反思时，从工具循环重新包一层。两个都不要时保持原运行对象。"""
    from vector_harness.agent.patterns.plan import TodoPlan
    from vector_harness.agent.patterns.reflect import ToolReflect

    if not plan and not reflect:
        return runner
    has_reflect = isinstance(runner, ToolReflect)
    inner = runner.inner if has_reflect else runner
    has_plan = isinstance(inner, TodoPlan)
    wrapped: Runnable = TodoPlan(loop) if plan or has_plan else loop
    if reflect or has_reflect:
        return ToolReflect(wrapped)
    return wrapped
