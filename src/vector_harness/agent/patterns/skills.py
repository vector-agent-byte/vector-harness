from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

from vector_harness.agent.core.loop import Loop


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
            for _path, meta, body in read_skill_files(directory):
                name = meta["name"]
                found[name] = _Skill(name=name, description=meta["description"], body=body)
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
        """生成放进系统提示的技能索引。目录不存在时返回空字符串。"""
        skills = self._load()
        if not skills:
            return ""
        lines = ["可用技能："]
        for name in sorted(skills):
            lines.append(f"- {name}: {skills[name].description}")
        return "\n".join(lines)

    def read_tool(self) -> _ReadSkill:
        """返回按名字读取技能正文的工具。"""
        return _ReadSkill(self)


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
        """按名字返回技能正文。找不到时返回固定的未知技能错误。"""
        skill_name = arguments.get("name", "")
        if not isinstance(skill_name, str):
            skill_name = str(skill_name)
        loaded = self.skills._load()
        skill = loaded.get(skill_name)
        if skill is None:
            return f"Error: Unknown skill: {skill_name}"
        return skill.body


def attach_skills(loop: Loop, directory: Path | list[Path], *, only: str | list[str] | None = None) -> None:
    """把技能索引进系统提示，并装上 ``read_skill``。同名工具就地替换。

    ``only`` 有值时，索引和读取都只包含选中的技能。
    """
    skills = Skills(directory, only=only)
    loop.install_prompt(skills.index_prompt())
    loop.replace_tool(skills.read_tool())
