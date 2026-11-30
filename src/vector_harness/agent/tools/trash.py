"""文件软删除工具。

模型调用 ``rm`` 时，shell 层把文件移进 ``.trash/`` 而非真正删除，
防止不可逆丢失。TrashManager 工具提供 list / restore / status / empty 动作。

每个被删对象在 ``.trash/{uuid}/`` 目录下：原文件/目录 + ``.metadata.json``。
metadata 记录 original_path / deleted_at / file_size / file_type / file_mode。
``cleanup_files_trash`` 在会话保存时清理超过指定天数的旧条目。
"""

from __future__ import annotations

import json
import shutil
import stat
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

TRASH_DIR_NAME = ".trash"


def _trash_root(workspace: Path) -> Path:
    return workspace / TRASH_DIR_NAME


def _metadata_path(slot: Path) -> Path:
    return slot / ".metadata.json"


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _file_size(path: Path) -> int:
    """目录返回 0，文件返回字节数，访问失败返回 0。"""
    try:
        return path.stat().st_size if path.is_file() else 0
    except OSError:
        return 0


def _file_mode(path: Path) -> str:
    try:
        return oct(stat.S_IMODE(path.stat().st_mode))
    except OSError:
        return "0o644"


def move_to_trash(path: Path, workspace: Path) -> Path:
    """把 ``path`` 移进 ``.trash/``，记录 metadata，返回 slot 路径。

    如果 ``path`` 不存在则抛出 ``FileNotFoundError``。
    """
    if not path.exists():
        raise FileNotFoundError(f"{path} does not exist")
    slot = _trash_root(workspace) / str(uuid.uuid4())
    slot.mkdir(parents=True, exist_ok=True)
    dest = slot / path.name
    shutil.move(str(path), str(dest))
    meta = {
        "original_path": str(path),
        "deleted_at": _now_iso(),
        "file_size": _file_size(dest),
        "file_type": "directory" if dest.is_dir() else "file",
        "file_mode": _file_mode(dest),
    }
    _metadata_path(slot).write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return slot


def _load_meta(slot: Path) -> dict | None:
    mp = _metadata_path(slot)
    if not mp.exists():
        return None
    try:
        return json.loads(mp.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def cleanup_files_trash(workspace: Path, days: int = 8) -> int:
    """删除超过 ``days`` 天的 trash 条目。返回清理的条目数。"""
    trash = _trash_root(workspace)
    if not trash.is_dir():
        return 0
    cutoff = datetime.now(timezone.utc).timestamp() - days * 86400
    removed = 0
    for slot in trash.iterdir():
        if not slot.is_dir():
            continue
        meta = _load_meta(slot)
        if meta is None:
            continue
        try:
            ts = datetime.fromisoformat(meta["deleted_at"].replace("Z", "+00:00")).timestamp()
        except (KeyError, ValueError):
            continue
        if ts < cutoff:
            shutil.rmtree(slot, ignore_errors=True)
            removed += 1
    return removed


@dataclass
class TrashManager:
    """管理软删除垃圾桶的工具。"""

    workspace: Path
    name: str = "trash_manager"
    description: str = (
        "管理软删除垃圾桶。action: list（列出已删条目）/ restore（恢复指定条目）"
        "/ status（统计垃圾桶大小）/ empty（清空全部）。"
    )
    parameters: dict = field(default_factory=lambda: {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["list", "restore", "status", "empty"],
                "description": "要执行的动作",
            },
            "id": {
                "type": "string",
                "description": "restore 时需要：要恢复条目的 UUID（来自 list 输出）",
            },
        },
        "required": ["action"],
    })

    async def execute(self, arguments: dict) -> str:
        action = arguments.get("action", "")
        if action == "list":
            return self._list()
        if action == "restore":
            return self._restore(arguments.get("id", ""))
        if action == "status":
            return self._status()
        if action == "empty":
            return self._empty()
        return f"unknown action: {action}"

    def _list(self) -> str:
        trash = _trash_root(self.workspace)
        if not trash.is_dir():
            return "垃圾桶为空"
        rows: list[str] = []
        for slot in sorted(trash.iterdir()):
            if not slot.is_dir():
                continue
            meta = _load_meta(slot)
            if meta is None:
                continue
            original = meta.get("original_path", "?")
            deleted_at = meta.get("deleted_at", "?")
            file_type = meta.get("file_type", "file")
            rows.append(f"  {slot.name}  {file_type}  {deleted_at}  {original}")
        return "垃圾桶条目：\n" + "\n".join(rows) if rows else "垃圾桶为空"

    def _restore(self, entry_id: str) -> str:
        if not entry_id:
            return "restore 需要提供 id 参数"
        slot = _trash_root(self.workspace) / entry_id
        if not slot.is_dir():
            return f"找不到条目：{entry_id}"
        meta = _load_meta(slot)
        if meta is None:
            return f"条目 metadata 损坏：{entry_id}"
        original = Path(meta["original_path"])
        # Find the actual file/dir in the slot (not the metadata)
        contents = [p for p in slot.iterdir() if p.name != ".metadata.json"]
        if not contents:
            return f"条目为空：{entry_id}"
        source = contents[0]
        try:
            original.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(source), str(original))
            shutil.rmtree(slot, ignore_errors=True)
            return f"已恢复：{original}"
        except Exception as exc:
            return f"恢复失败：{exc}"

    def _status(self) -> str:
        trash = _trash_root(self.workspace)
        if not trash.is_dir():
            return "垃圾桶为空，占用 0 字节"
        count = 0
        total_size = 0
        for slot in trash.iterdir():
            if not slot.is_dir():
                continue
            meta = _load_meta(slot)
            if meta is None:
                continue
            count += 1
            total_size += meta.get("file_size", 0)
        return f"垃圾桶：{count} 个条目，共 {total_size:,} 字节"

    def _empty(self) -> str:
        trash = _trash_root(self.workspace)
        if not trash.is_dir():
            return "垃圾桶已经是空的"
        removed = 0
        for slot in list(trash.iterdir()):
            if slot.is_dir():
                shutil.rmtree(slot, ignore_errors=True)
                removed += 1
        return f"已清空垃圾桶，删除 {removed} 个条目"
