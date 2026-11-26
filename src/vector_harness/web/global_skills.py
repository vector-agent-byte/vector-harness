"""全局技能管理：~/.vector/skills/

技能文件是 Markdown，以 YAML frontmatter 开头（需含 name、description）。
禁用列表存在 _disabled.json 里（字符串数组）。
文件名 = slugify(name) + ".md"。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from vector_harness.agent.application.errors import ServiceError


def _slugify(name: str) -> str:
    slug = re.sub(r"[^\w\-]", "-", name.lower()).strip("-")
    if not slug:
        raise ServiceError("invalid_name", "技能名不能为空。")
    return slug


def _parse_frontmatter(text: str) -> tuple[dict[str, str], str] | None:
    if not text.startswith("---\n"):
        return None
    rest = text[4:]
    marker = rest.find("\n---\n")
    if marker < 0:
        return None
    raw = rest[:marker]
    body = rest[marker + 5:]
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


class GlobalSkillsService:
    def __init__(self, skills_dir: Path) -> None:
        self._dir = skills_dir
        self._disabled_path = skills_dir / "_disabled.json"

    def _ensure_dir(self) -> None:
        self._dir.mkdir(parents=True, exist_ok=True)

    def _disabled_set(self) -> set[str]:
        if not self._disabled_path.is_file():
            return set()
        try:
            data = json.loads(self._disabled_path.read_text(encoding="utf-8"))
            return set(data) if isinstance(data, list) else set()
        except (json.JSONDecodeError, OSError):
            return set()

    def _write_disabled(self, disabled: set[str]) -> None:
        self._ensure_dir()
        tmp = self._disabled_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(sorted(disabled), ensure_ascii=False), encoding="utf-8")
        tmp.replace(self._disabled_path)

    def _load_all(self) -> dict[str, dict]:
        """加载所有技能，返回 {name: {name, description, body, file}}。"""
        found: dict[str, dict] = {}
        if not self._dir.is_dir():
            return found
        for path in sorted(self._dir.glob("*.md")):
            if not path.is_file():
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except OSError:
                continue
            parsed = _parse_frontmatter(text)
            if parsed is None:
                continue
            meta, body = parsed
            name = meta["name"]
            found[name] = {
                "name": name,
                "description": meta["description"],
                "body": body,
                "file": path.name,
            }
        return found

    def _make_content(self, name: str, description: str, body: str) -> str:
        name = name.replace("\n", " ").replace("\r", "")
        description = description.replace("\n", " ").replace("\r", "")
        body = body.lstrip("\n")
        return f"---\nname: {name}\ndescription: {description}\n---\n\n{body}"

    def list_skills(self) -> list[dict]:
        disabled = self._disabled_set()
        return [
            {
                "name": s["name"],
                "description": s["description"],
                "enabled": s["name"] not in disabled,
            }
            for s in self._load_all().values()
        ]

    def get_skill(self, name: str) -> dict:
        disabled = self._disabled_set()
        skills = self._load_all()
        if name not in skills:
            raise ServiceError("not_found", f"技能 '{name}' 不存在。")
        s = skills[name]
        return {
            "name": s["name"],
            "description": s["description"],
            "body": s["body"],
            "enabled": name not in disabled,
        }

    def create_skill(self, name: str, description: str, body: str) -> dict:
        name = name.strip()
        description = description.strip()
        if not name:
            raise ServiceError("invalid_name", "技能名不能为空。")
        if not description:
            raise ServiceError("invalid_description", "技能说明不能为空。")
        self._ensure_dir()
        if name in self._load_all():
            raise ServiceError("skill_exists", f"技能 '{name}' 已存在，请改名后重试。")
        path = self._dir / f"{_slugify(name)}.md"
        if path.exists():
            raise ServiceError("skill_exists", "技能文件已存在，请改名后重试。")
        path.write_text(self._make_content(name, description, body), encoding="utf-8")
        return {"name": name, "description": description, "body": body, "enabled": True}

    def update_skill(self, name: str, description: str | None, body: str | None) -> dict:
        skills = self._load_all()
        if name not in skills:
            raise ServiceError("not_found", f"技能 '{name}' 不存在。")
        s = skills[name]
        new_desc = description.strip() if description is not None else s["description"]
        new_body = body if body is not None else s["body"]
        if not new_desc:
            raise ServiceError("invalid_description", "技能说明不能为空。")
        path = self._dir / s["file"]
        if not path.is_file():
            raise ServiceError("not_found", "技能文件不存在。")
        path.write_text(self._make_content(name, new_desc, new_body), encoding="utf-8")
        disabled = self._disabled_set()
        return {"name": name, "description": new_desc, "body": new_body, "enabled": name not in disabled}

    def set_enabled(self, name: str, enabled: bool) -> dict:
        skills = self._load_all()
        if name not in skills:
            raise ServiceError("not_found", f"技能 '{name}' 不存在。")
        disabled = self._disabled_set()
        if enabled:
            disabled.discard(name)
        else:
            disabled.add(name)
        self._write_disabled(disabled)
        s = skills[name]
        return {"name": s["name"], "description": s["description"], "enabled": enabled}

    def delete_skill(self, name: str) -> None:
        skills = self._load_all()
        if name not in skills:
            raise ServiceError("not_found", f"技能 '{name}' 不存在。")
        path = self._dir / skills[name]["file"]
        if path.is_file():
            path.unlink()
        disabled = self._disabled_set()
        if name in disabled:
            disabled.discard(name)
            self._write_disabled(disabled)
