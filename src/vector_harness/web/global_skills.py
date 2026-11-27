"""全局技能管理：~/.vector/skills/

技能文件是 Markdown，以 YAML frontmatter 开头（需含 name、description）。
禁用列表存在 _disabled.json 里（字符串数组）。
单文件导入使用 slugify(name) + ".md"，ZIP 导入保留技能目录及资源。
"""

from __future__ import annotations

import io
import json
import re
import shutil
import stat
import tempfile
import zipfile
import zlib
from pathlib import Path, PurePosixPath, PureWindowsPath

from vector_harness.agent.application.errors import ServiceError
from vector_harness.agent.patterns.skills import _parse_frontmatter, disabled_skill_names, read_skill_files

MAX_SKILL_IMPORT_BYTES = 50 * 1024 * 1024
MAX_SKILL_IMPORT_FILES = 1000


def _slugify(name: str) -> str:
    slug = re.sub(r"[^\w\-]", "-", name.lower()).strip("-")
    if not slug:
        raise ServiceError("invalid_name", "技能名不能为空。")
    return slug


def _archive_path(filename: str) -> PurePosixPath:
    path = PurePosixPath(filename.replace("\\", "/"))
    if (
        path.is_absolute() or PureWindowsPath(str(path)).drive
        or any(
            part == ".." or part.endswith((" ", ".")) or PureWindowsPath(part).is_reserved()
            or any(ord(char) < 32 or char in '<>:"|?*' for char in part)
            for part in path.parts
        )
    ):
        raise ServiceError("invalid_format", "ZIP 包含不安全或不支持的文件路径。")
    return path


def _read_skill_archive(zip_bytes: bytes) -> dict[PurePosixPath, bytes | None]:
    if len(zip_bytes) > MAX_SKILL_IMPORT_BYTES:
        raise ServiceError("too_large", "ZIP 文件不能超过 50MB。")
    contents: dict[PurePosixPath, bytes | None] = {}
    spellings: dict[str, PurePosixPath] = {}
    try:
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as archive:
            entries = archive.infolist()
            if len(entries) > MAX_SKILL_IMPORT_FILES:
                raise ServiceError("too_large", "ZIP 中的文件数量不能超过 1000。")
            if sum(info.file_size for info in entries) > MAX_SKILL_IMPORT_BYTES:
                raise ServiceError("too_large", "ZIP 中所有文件解压后总大小不能超过 50MB。")
            for info in entries:
                path = _archive_path(info.orig_filename)
                file_type = stat.S_IFMT(info.external_attr >> 16)
                if file_type not in (0, stat.S_IFREG, stat.S_IFDIR):
                    raise ServiceError("invalid_format", "ZIP 不支持符号链接或特殊文件。")
                is_directory = info.is_dir() or info.filename.endswith("\\") or file_type == stat.S_IFDIR
                if path == PurePosixPath(".") and is_directory:
                    continue
                if path == PurePosixPath(".") or path in contents:
                    raise ServiceError("invalid_format", "ZIP 包含空文件名或重复路径。")
                for prefix in (path, *path.parents):
                    key = str(prefix).casefold()
                    if key in spellings and spellings[key] != prefix:
                        raise ServiceError("invalid_format", "ZIP 包含大小写冲突的路径。")
                    spellings[key] = prefix
                contents[path] = None if is_directory else archive.read(info)
    except (zipfile.BadZipFile, zlib.error, RuntimeError, NotImplementedError, OSError, EOFError) as error:
        raise ServiceError("invalid_format", "ZIP 文件损坏、加密或使用了不支持的压缩格式。") from error
    if any(parent in contents and contents[parent] is not None for path in contents for parent in path.parents):
        raise ServiceError("invalid_format", "ZIP 中的文件与目录路径冲突。")
    return contents


class GlobalSkillsService:
    def __init__(self, skills_dir: Path) -> None:
        self._dir = skills_dir.resolve()
        self._disabled_path = self._dir / "_disabled.json"

    @property
    def directory(self) -> Path:
        return self._dir

    def _ensure_dir(self) -> None:
        self._dir.mkdir(parents=True, exist_ok=True)

    def _disabled_set(self) -> set[str]:
        return disabled_skill_names(self._dir)

    def _write_disabled(self, disabled: set[str]) -> None:
        self._ensure_dir()
        tmp = self._disabled_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(sorted(disabled), ensure_ascii=False), encoding="utf-8")
        tmp.replace(self._disabled_path)

    def _load_all(self) -> dict[str, dict]:
        """加载所有技能，返回 {name: {name, description, body, file}}。

        递归扫描子目录，支持把每个技能放在独立文件夹里。
        file 字段存相对于 _dir 的路径，供 update/delete 定位文件。
        """
        found: dict[str, dict] = {}
        for path, meta, body in read_skill_files(self._dir):
            name = meta["name"]
            rel = str(path.relative_to(self._dir))
            found[name] = {
                "name": name,
                "description": meta["description"],
                "body": body,
                "file": rel,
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
        parent = path.parent
        if parent.resolve() != parent or not path.resolve().is_relative_to(self._dir):
            raise ServiceError("invalid_path", "技能路径不在技能目录内或经过了目录链接，无法删除。")
        if path.is_file():
            remove_directory = (
                parent != self._dir
                and not path.is_symlink()
                and not any(other_path != path for other_path, _meta, _body in read_skill_files(parent))
            )
            if remove_directory:
                resolved_parent = parent.resolve()
                if resolved_parent != parent or resolved_parent == self._dir or not resolved_parent.is_relative_to(self._dir):
                    raise ServiceError("invalid_path", "技能目录路径已改变，无法删除。")
                shutil.rmtree(resolved_parent)
                parent = parent.parent
            else:
                path.unlink()
            while parent != self._dir and parent.is_relative_to(self._dir):
                try:
                    parent.rmdir()
                except OSError:
                    break
                parent = parent.parent
        disabled = self._disabled_set()
        if name in disabled:
            disabled.discard(name)
            self._write_disabled(disabled)

    def install_from_md(self, md_text: str) -> dict:
        """从单个 Markdown 文本安装技能。"""
        parsed = _parse_frontmatter(md_text)
        if parsed is None:
            raise ServiceError("invalid_format", "文件格式不正确，必须包含 name 和 description frontmatter。")
        meta, body = parsed
        result = self.create_skill(meta["name"], meta["description"], body)
        return {"name": result["name"], "description": result["description"]}

    def install_from_zip(self, zip_bytes: bytes) -> list[dict]:
        """安装完整技能目录；根目录下的技能文件各自放入以技能名命名的目录。"""
        contents = _read_skill_archive(zip_bytes)
        skills: dict[PurePosixPath, dict[str, str]] = {}
        for path, content in contents.items():
            if content is None or path.suffix.lower() != ".md" or path.name.startswith((".", "_")):
                continue
            try:
                parsed = _parse_frontmatter(content.decode("utf-8"))
            except UnicodeError:
                continue
            if parsed is not None:
                skills[path] = parsed[0]
        if not skills:
            raise ServiceError("no_skills", "ZIP 中没有找到有效的技能文件（需包含 name 和 description）。")

        roots: list[PurePosixPath] = []
        for parent in sorted({path.parent for path in skills if path.parent != PurePosixPath(".")},
                             key=lambda path: (len(path.parts), str(path))):
            if not any(parent.is_relative_to(root) for root in roots):
                roots.append(parent)
        groups = [(root, root, {path for path in skills if path.is_relative_to(root)}) for root in roots]
        groups.extend((PurePosixPath("."), _archive_path(_slugify(meta["name"])), {path})
                      for path, meta in skills.items() if path.parent == PurePosixPath("."))

        names = set(self._load_all())
        pending: list[tuple[Path, list[dict[str, str]], dict[PurePosixPath, bytes | None]]] = []
        destinations: list[PurePosixPath] = []
        last_error: ServiceError | None = None
        for source, relative_destination, selected in groups:
            metadata = [skills[path] for path in sorted(selected)]
            group_names = [meta["name"] for meta in metadata]
            destination = self._dir.joinpath(*relative_destination.parts)
            self._check_import_destination(destination)
            if names.intersection(group_names) or len(set(group_names)) != len(group_names) or destination.exists():
                last_error = ServiceError("skill_exists", "技能名或技能目录已存在，请先删除旧技能或改名后重试。")
                continue
            folded = PurePosixPath(str(relative_destination).casefold())
            if any(folded.is_relative_to(other) or other.is_relative_to(folded) for other in destinations):
                raise ServiceError("invalid_format", "ZIP 中技能的目标目录相互冲突。")
            files = {
                path.relative_to(source): content for path, content in contents.items()
                if path.is_relative_to(source) and (
                    source != PurePosixPath(".") or (
                        not any(path.is_relative_to(root) for root in roots)
                        and (path not in skills or path in selected)
                    )
                )
            }
            pending.append((destination, metadata, files))
            destinations.append(folded)
            names.update(group_names)
        if not pending:
            raise last_error or ServiceError("no_skills", "ZIP 中没有可安装的技能。")
        if (sum(len(content) for _destination, _metadata, files in pending for content in files.values()
                if content is not None) > MAX_SKILL_IMPORT_BYTES
                or sum(len(files) for _destination, _metadata, files in pending) > MAX_SKILL_IMPORT_FILES):
            raise ServiceError("too_large", "安装后的文件总量超过 50MB 或 1000 个条目。")

        self._ensure_dir()
        installed: list[dict] = []
        with tempfile.TemporaryDirectory(prefix=".skill-import-", dir=self._dir.parent) as temporary:
            staging_root = Path(temporary)
            for index, (_destination, _metadata, files) in enumerate(pending):
                staged = staging_root / str(index)
                staged.mkdir()
                for relative_path, content in files.items():
                    target = staged.joinpath(*relative_path.parts)
                    if content is None:
                        target.mkdir(parents=True, exist_ok=True)
                    else:
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_bytes(content)
            for index, (destination, metadata, _files) in enumerate(pending):
                self._check_import_destination(destination)
                if destination.exists():
                    raise ServiceError("skill_exists", "技能目录已存在，请刷新后重试。")
                destination.parent.mkdir(parents=True, exist_ok=True)
                (staging_root / str(index)).rename(destination)
                installed.extend({"name": meta["name"], "description": meta["description"]} for meta in metadata)
        return installed

    def _check_import_destination(self, destination: Path) -> None:
        resolved = destination.resolve()
        if resolved != destination or resolved == self._dir or not resolved.is_relative_to(self._dir):
            raise ServiceError("invalid_path", "技能安装路径越界或经过了目录链接。")
