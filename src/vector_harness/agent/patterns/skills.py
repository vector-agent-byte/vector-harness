from __future__ import annotations

import json
import os
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

from vector_harness.agent.core.loop import Loop
from vector_harness.agent.types import Message

# 系统提示里最多列多少个技能。装了几百个技能时不截断会把上下文挤满，
# 而被挤掉的技能照样能用 ``read_skill`` 读到 —— 只是模型发现不了。
MAX_CONTEXT_SKILLS = 30

# 技能正文注进历史后补的白话。Anthropic 要求 user/assistant 交替，
# 单条 assistant 结尾的历史下一次请求会被判 400。
PROCEED_MESSAGE = "[SYSTEM] 技能说明已加载，请开始执行任务。"


def _parse_frontmatter(text: str) -> tuple[dict[str, str], str] | None:
    """解析 ``SKILL.md`` 开头的 YAML 风格前言。缺名字或说明时返回 None。"""
    text = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    if not text.startswith("---\n"):
        return None
    rest = text[4:]
    marker = rest.find("\n---\n")
    if marker < 0:
        return None
    raw = rest[:marker]
    body = rest[marker + 5 :]
    meta: dict[str, str] = {}
    for line in raw.split("\n"):
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        key = key.strip()
        if key:
            meta[key] = value.strip()
    if not meta.get("name") or not meta.get("description"):
        return None
    return meta, body


def read_skill_files(directory: Path) -> Iterator[tuple[Path, dict[str, str], str]]:
    if not directory.is_dir():
        return
    root = directory.resolve()
    for path in sorted(directory.rglob("*.md")):
        if path.name.startswith(("_", ".")) or not path.is_file():
            continue
        if not path.resolve().is_relative_to(root):
            continue
        try:
            parsed = _parse_frontmatter(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError):
            continue
        if parsed is not None:
            meta, body = parsed
            yield path, meta, body


def disabled_skill_names(directory: Path) -> set[str]:
    try:
        data = json.loads((directory / "_disabled.json").read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return set()
    return {name for name in data if isinstance(name, str)} if isinstance(data, list) else set()


@dataclass
class _Skill:
    name: str
    description: str
    body: str
    directory: Path | None = None


def _touched_order(directory: Path) -> float:
    """技能目录的修改时间，用作 LRU 排序键。读不到算 0（排最后）。"""
    try:
        return os.stat(directory).st_mtime
    except OSError:
        return 0.0


def touch_skill(directory: Path | None) -> None:
    """把技能目录的 mtime 更新到现在，标记它刚被用过。

    只动目录本身，不碰里面的文件 —— 有编辑器监视子文件时不会被触发。
    """
    if directory is None:
        return
    try:
        os.utime(directory, None)
    except OSError:
        pass


def parse_skill_command(text: str) -> tuple[str, str] | None:
    """把 ``/技能名 参数…`` 拆成 ``(名字, 参数)``。不是 slash 命令时返回 None。

    首 token 里出现第二个 ``/`` 就当成文件路径，不当作命令。这条判断同时
    挡掉了 ``/Users/alice/foo``、``/tmp/bar/`` 这类写法 —— 否则粘一个绝对
    路径进来就会多一次必然失败的技能查找。以 ``*`` 或 ``.`` 开头的首 token
    按通配符/隐藏文件处理，也不是命令。
    """
    if not text.startswith("/"):
        return None
    first, _, rest = text.partition("\n")
    match = re.fullmatch(r"/(\S+)(?:[ \t]+(.*))?", first)
    if match is None:
        return None
    name = match.group(1)
    if "/" in name or name[0] in "*.":
        return None
    arguments = (match.group(2) or "").strip()
    if rest:
        arguments = f"{arguments}\n{rest}".strip() if arguments else rest.strip()
    return name, arguments


def suggest_similar(name: str, candidates: list[str], limit: int = 3) -> list[str]:
    """给出名字相近的技能。先看互相包含，再看字符重合度。"""
    query = name.lower()
    scored: list[tuple[int, str]] = []
    for candidate in candidates:
        lowered = candidate.lower()
        if lowered == query:
            continue
        if query in lowered or lowered in query:
            scored.append((2, candidate))
            continue
        common = len(set(query) & set(lowered))
        if common:
            scored.append((1, candidate))
    scored.sort(key=lambda pair: (-pair[0], pair[1]))
    return [candidate for _score, candidate in scored[:limit]]


class Skills:
    def __init__(self, directory: Path | list[Path], *, only: str | list[str] | None = None) -> None:
        """技能目录。读取时才扫文件，构造时不加载。

        ``only`` 可指定一个或多个名字；None 表示全部，空列表表示不选。
        """
        self.directory = directory
        self.only = only

    def _load(self) -> dict[str, _Skill]:
        """递归收集技能。同名时后面的目录优先，禁用状态应用于所有目录。"""
        found: dict[str, _Skill] = {}
        directories = [self.directory] if isinstance(self.directory, Path) else self.directory
        disabled: set[str] = set()
        for directory in directories:
            disabled.update(disabled_skill_names(directory))
            for path, meta, body in read_skill_files(directory):
                name = meta["name"]
                found[name] = _Skill(
                    name=name,
                    description=meta["description"],
                    body=body,
                    directory=path.parent,
                )
        found = {name: skill for name, skill in found.items() if name not in disabled}
        if self.only is None:
            return found
        names = {self.only} if isinstance(self.only, str) else set(self.only)
        return {name: skill for name, skill in found.items() if name in names}

    def catalog(self) -> list[dict[str, str]]:
        """按名字排序的技能清单。不受 ``only`` 限制，供页面展示。"""
        listed = Skills(self.directory)._load()
        return [
            {"name": name, "description": listed[name].description}
            for name in sorted(listed)
        ]

    def index_prompt(self) -> str:
        """生成放进系统提示的技能索引。目录不存在时返回空字符串。

        用得多的排前面（目录 mtime 越新越靠前），超过 ``MAX_CONTEXT_SKILLS``
        就截断，并在末尾说明还剩多少个 —— 模型至少知道值得去找，而不是
        以为技能只有这些。
        """
        skills = self._load()
        if not skills:
            return ""
        ranked = sorted(
            skills,
            key=lambda name: (-_touched_order(skills[name].directory), name),
        )
        kept = ranked[:MAX_CONTEXT_SKILLS]
        lines = ["可用技能："]
        for name in kept:
            lines.append(f"- {name}: {skills[name].description}")
        hidden = len(ranked) - len(kept)
        if hidden > 0:
            lines.append(f"（另有 {hidden} 个技能未列出，用 /技能名 直接调用。）")
        return "\n".join(lines)

    def read_tool(self) -> _ReadSkill:
        """返回按名字读取技能正文的工具。"""
        return _ReadSkill(self)

    def injection(self, name: str, arguments: str = "") -> list[Message] | None:
        """把技能正文包成一对消息，直接放进历史。找不到技能时返回 None。

        形状是 ``assistant(正文)`` + ``user(请继续)``，不是单条 user。严格的
        提供方要求消息交替，正文以 assistant 身份、用"请继续"把话头交回去，
        下一次请求的序列才是合法的。这也是 Anthropic 系模型最不容易走偏的
        形态：指令在 assistant 位，任务在 user 位，权责清楚。

        ``arguments`` 非空时跟在"请继续"后面，作为这一次的具体任务。
        """
        skill = self._load().get(name)
        if skill is None:
            return None
        touch_skill(skill.directory)
        note = PROCEED_MESSAGE if not arguments else f"{PROCEED_MESSAGE}\n\n任务：{arguments}"
        return [
            Message(role="assistant", content=f"[SYSTEM] 已加载技能 {name}，以下是我的执行说明。\n\n{skill.body}"),
            Message(role="user", content=note),
        ]

    def suggestion_text(self, name: str) -> str:
        """未知的技能名给一次近似推荐，别让模型在错名上反复试。"""
        similar = suggest_similar(name, sorted(self._load()))
        if not similar:
            return f"Error: Unknown skill: {name}"
        return f"Error: Unknown skill: {name}\n你是不是想用：{', '.join(similar)}"


@dataclass
class _ReadSkill:
    skills: Skills
    name: str = "read_skill"
    description: str = "按名称读取技能的详细说明。"
    parameters: dict = field(
        default_factory=lambda: {
            "type": "object",
            "properties": {"name": {"type": "string"}},
            "required": ["name"],
        }
    )

    async def execute(self, arguments: dict) -> str:
        """按名字返回技能正文。找不到时附上近似推荐。"""
        skill_name = arguments.get("name", "")
        if not isinstance(skill_name, str):
            skill_name = str(skill_name)
        skill = self.skills._load().get(skill_name)
        if skill is None:
            return self.skills.suggestion_text(skill_name)
        touch_skill(skill.directory)
        return skill.body


def attach_skills(loop: Loop, directory: Path | list[Path], *, only: str | list[str] | None = None) -> None:
    """把技能索引进系统提示，并装上 ``read_skill``。同名工具就地替换。

    ``only`` 有值时，索引和读取都只包含选中的技能。
    """
    skills = Skills(directory, only=only)
    loop.install_prompt(skills.index_prompt())
    loop.replace_tool(skills.read_tool())
