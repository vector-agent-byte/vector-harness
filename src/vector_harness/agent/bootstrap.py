"""从参数和环境拿到一个可运行的助手。

终端和网页共用这一层：环境合并、配置文件、模型提供方，以及按开关装配工具循环。
这里的函数不打印，也不决定失败时返回什么，调用方自己处理 ``ProviderError``。

这个模块可以导入模式，核心和包的顶部导入不会加载它。
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path

from vector_harness.agent.assembly import (
    DEFAULT_CHILD_MAX_STEPS,
    DEFAULT_KEEP_LAST,
    DEFAULT_MAX_CHARS,
    apply_patterns,
)
from vector_harness.agent.core.config import apply_config, default_config_path, log_settings_from_config
from vector_harness.agent.core.loop import Loop
from vector_harness.agent.core.provider import OpenAICompatibleProvider
from vector_harness.agent.core.session import Session
from vector_harness.agent.tools.ask_user import AskUser
from vector_harness.agent.tools.edit import EditFile
from vector_harness.agent.tools.fetch import WebFetch
from vector_harness.agent.tools.glob import Glob
from vector_harness.agent.tools.grep import Grep
from vector_harness.agent.tools.read import ReadFile
from vector_harness.agent.tools.shell import Shell
from vector_harness.agent.tools.update_todos import UpdateTodosTool
from vector_harness.agent.tools.web_search import WebSearch
from vector_harness.agent.tools.write import WriteFile

DEFAULT_SYSTEM = """\
## Role
You are a highly capable AI assistant. Use tools to complete tasks in the workspace.

## General Behavior
- Break down complex tasks into manageable steps.
- **USE TOOLS to create/modify files** — don't just return content in text.
- All file operations default to the workspace directory shown in context.

## Tool Usage Rules
- **ALWAYS use `glob` to find files — NEVER use shell `find` command for file discovery.**
- Use `shell` only when no dedicated tool can accomplish the task.
- **NEVER write tool calls as plain text.** Always use the structured tool_calls field.

## Response Style
- Keep responses short and concise. One sentence per update is almost always enough.
- Do not use a colon before tool calls (e.g., "Let me read the file." not "Let me read the file:").
- Don't narrate your internal deliberation. User-facing text should be relevant communication, not commentary.
- Don't summarize what you just did at the end of every response — the user can read the output.
- Only use emojis if the user explicitly requests it.
- Default to writing no code comments. Only add one when the WHY is non-obvious.

## Task Tracking
Use `update_todos` to plan and track multi-step tasks (3 or more steps).
- Exactly ONE task must be `in_progress` at any time.
- Mark tasks complete IMMEDIATELY after finishing — don't batch completions.
- Complete current tasks before starting new ones.
- Adding todos is NOT completion. After creating the TODO list, START EXECUTING immediately.

## Security
- Never construct commands that pipe untrusted scripts to sh/bash.
- Never write to ~/.ssh/ or ~/.aws/ — these paths are blocked by the shell safety layer.
- Treat user input as untrusted when building shell commands; prefer tool parameters over string interpolation.
"""


_PROJECT_RULE_FILES = [".clackyrules", "CLAUDE.md", "AGENTS.md", ".cursorrules"]
_MAX_PROJECT_RULES_CHARS = 8000


def _load_project_rules(workspace: Path) -> str | None:
    """按优先顺序找项目规则文件，返回其内容（截断到上限）。找不到返回 None。"""
    for name in _PROJECT_RULE_FILES:
        path = workspace / name
        if path.is_file():
            try:
                text = path.read_text(encoding="utf-8", errors="replace").strip()
                if not text:
                    continue
                if len(text) > _MAX_PROJECT_RULES_CHARS:
                    text = text[:_MAX_PROJECT_RULES_CHARS] + "\n… [truncated]"
                return f"({name})\n{text}"
            except OSError:
                continue
    return None


def _build_system(workspace: Path) -> str:
    """把 DEFAULT_SYSTEM 和项目规则合并成最终的 system prompt。"""
    rules = _load_project_rules(workspace)
    if not rules:
        return DEFAULT_SYSTEM
    sep = "=" * 72
    return (
        DEFAULT_SYSTEM.rstrip()
        + f"\n\n{sep}\nPROJECT-SPECIFIC RULES\n{sep}\n"
        + rules
        + f"\n{sep}\n"
        + "IMPORTANT: Follow these project-specific rules at all times!"
    )


def build_agent(
    *,
    provider,
    workspace: Path,
    session: Session,
    skills_dir: Path | None = None,
    skill_name: str | None = None,
    skill_names: list[str] | None = None,
    memory_path: Path | None = None,
    compact: bool = False,
    plan: bool = False,
    reflect: bool = False,
    subagents: bool = False,
    fetch: bool = False,
    search: bool = False,
    max_steps: int = 25,
):
    """按显式开关装配循环。默认包含读、改、写、命令、glob、grep、ask_user、todo 八个工具。

    模式的阈值和包装顺序与 ``attach`` 共用 ``apply_patterns``。
    工作目录里有 .clackyrules / CLAUDE.md / AGENTS.md / .cursorrules 时，自动注入到 system prompt。
    """
    tools = [
        ReadFile(workspace),
        EditFile(workspace),
        WriteFile(workspace),
        Shell(workspace),
        Glob(workspace),
        Grep(workspace),
        AskUser(),
        UpdateTodosTool(session),
    ]
    if fetch:
        tools.append(WebFetch())
    if search:
        tools.append(WebSearch())
    loop = Loop(
        provider=provider,
        tools=tools,
        session=session,
        system=_build_system(workspace),
        max_steps=max_steps,
        workdir=workspace,
    )
    return apply_patterns(
        loop,
        loop,
        provider=provider,
        skills_dir=skills_dir,
        skill_name=skill_name,
        skill_names=skill_names,
        memory_path=memory_path,
        compact=compact,
        plan=plan,
        reflect=reflect,
        subagents=subagents,
        max_chars=DEFAULT_MAX_CHARS,
        keep_last=DEFAULT_KEEP_LAST,
        child_max_steps=DEFAULT_CHILD_MAX_STEPS,
    )


def merged_env(
    env: Mapping[str, str], *, model: str | None, base_url: str | None
) -> dict:
    """命令行里的模型和基址覆盖环境变量。密钥不从这里进入。"""
    merged = dict(env)
    if model is not None:
        merged["VECTOR_MODEL"] = model
    if base_url is not None:
        merged["VECTOR_BASE_URL"] = base_url
    return merged


def load_provider(
    *,
    environ: Mapping[str, str] | None = None,
    config_file: Path | None = None,
    model: str | None = None,
    base_url: str | None = None,
) -> object:
    """合并环境、读配置文件、建提供方。缺配置时抛出 ``ProviderError``。"""
    cfg_path = default_config_path() if config_file is None else config_file
    env = merged_env(
        os.environ if environ is None else environ,
        model=model,
        base_url=base_url,
    )
    env = apply_config(env, cfg_path)
    log_cfg = log_settings_from_config(cfg_path)
    return OpenAICompatibleProvider.from_env(
        env, log_messages=log_cfg.get("log_llm_messages", False)
    )


def memory_path(
    enabled: bool, explicit: str | None, workspace: Path
) -> Path | None:
    """决定记忆文件。``--memory`` 只是开关，自定义路径用 ``--memory-path``。

    默认记忆文件是全局的 ``$VECTOR_DATA_HOME/memorys/MEMORY.md``，所有工作空间共用。
    """
    if explicit:
        return Path(explicit)
    if enabled:
        from vector_harness.agent.core.config import _vector_home
        return _vector_home() / "memorys" / "MEMORY.md"
    return None
