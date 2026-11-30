"""全局会话目录。

文件在 ``$VECTOR_DATA_HOME/sessions/{workspace_md5}/{id}.jsonl``。
workspace_md5 是工作空间完整路径经过规范化后的 MD5（32 位小写十六进制）。
session id 必须整段匹配 ``^[0-9a-f]{32}$``。一行一个 JSON 对象。
本模块不进入工具循环。
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
import threading
import time
from functools import wraps
from pathlib import Path
from uuid import uuid4
from weakref import WeakValueDictionary

from vector_harness.agent.core.config import _vector_home
from vector_harness.agent.infrastructure.children import read_children
from vector_harness.agent.core.session_io import scan_session
from vector_harness.agent.application.modes import MODES

SESSION_MODES = frozenset(MODES)
_session_locks = WeakValueDictionary()
_session_locks_guard = threading.Lock()


def _synchronized(operation):
    @wraps(operation)
    def locked(workspace, session_id, *args, **kwargs):
        key = session_path(workspace, session_id)
        with _session_locks_guard:
            lock = _session_locks.get(key)
            if lock is None:
                lock = threading.RLock()
                _session_locks[key] = lock
        with lock:
            return operation(workspace, session_id, *args, **kwargs)
    return locked


def is_session_id(value: str) -> bool:
    """32 位小写十六进制才是会话 id。"""
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{32}", value) is not None


def session_path(workspace: Path, session_id: str) -> Path:
    """一份会话的 JSONL 路径。id 不合法时抛出 ``ValueError``。"""
    if not is_session_id(session_id):
        raise ValueError(session_id)
    return _sessions_dir(workspace) / f"{session_id}.jsonl"


def session_exists(workspace: Path, session_id: str) -> bool:
    return session_path(workspace, session_id).is_file()


def list_sessions(workspace: Path) -> list[dict]:
    """列出会话。修改时间新的在前；时间相同则按 id 升序。

    标题取第一条 ``role == "user"`` 的 ``content`` 再 strip。结果为空就用 id。
    会话目录不存在时返回空列表。
    """
    directory = _sessions_dir(workspace)
    if not directory.is_dir():
        return []
    items: list[dict] = []
    for path in directory.iterdir():
        session_id = _id_of(path)
        if session_id is None:
            continue
        try:
            items.append(_session_item(workspace, session_id))
        except FileNotFoundError:
            continue
    items.sort(key=lambda item: (-item["updated_at"], item["id"]))
    return items


@_synchronized
def _session_item(workspace: Path, session_id: str) -> dict:
    path = session_path(workspace, session_id)
    started_at, duration_ms = session_run(workspace, session_id)
    return {
        "id": session_id,
        "title": _title(path, session_id),
        "updated_at": path.stat().st_mtime,
        "skill": session_skill(workspace, session_id),
        "skills": session_skills(workspace, session_id),
        "mode": session_mode(workspace, session_id) or "react",
        "started_at": started_at,
        "duration_ms": duration_ms,
    }


def create_session(workspace: Path) -> str:
    """创建空会话文件并返回 id。"""
    directory = _sessions_dir(workspace)
    directory.mkdir(parents=True, exist_ok=True)
    session_id = uuid4().hex
    path = directory / f"{session_id}.jsonl"
    path.touch(exist_ok=False)
    try:
        set_session_skills(workspace, session_id, None)
    except Exception:
        delete_session(workspace, session_id)
        raise
    return session_id


def session_skill(workspace: Path, session_id: str) -> str | None:
    """兼容单技能接口；只有明确选择一个技能时返回名字。"""
    names = session_skills(workspace, session_id)
    return names[0] if names is not None and len(names) == 1 else None


def set_session_skill(workspace: Path, session_id: str, name: str | None) -> None:
    """兼容单技能接口，空名字表示不使用技能。"""
    set_session_skills(workspace, session_id, [name] if name else [])


@_synchronized
def session_skills(workspace: Path, session_id: str) -> list[str] | None:
    """None 表示全选，空列表表示不使用；兼容旧的单技能文件。"""
    path = session_path(workspace, session_id).with_suffix(".skills.json")
    if not path.is_file():
        legacy = path.with_name(f"{session_id}.skill")
        if not legacy.is_file():
            return None
        name = _read_skill_file(legacy)
        return [name] if name else []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeError):
        return []
    if not isinstance(data, dict) or "names" not in data:
        return []
    names = data["names"]
    if names is None:
        return None
    if not isinstance(names, list) or not all(isinstance(name, str) and name.strip() for name in names):
        return []
    return list(dict.fromkeys(names))


@_synchronized
def set_session_skills(workspace: Path, session_id: str, names: list[str] | None) -> None:
    path = session_path(workspace, session_id)
    if not path.is_file():
        raise FileNotFoundError(session_id)
    if names is not None:
        if not isinstance(names, list) or not all(isinstance(name, str) and name.strip() for name in names):
            raise ValueError("skills must be a list of non-empty names or null")
        names = list(dict.fromkeys(names))
    target = path.with_suffix(".skills.json")
    temporary = path.with_suffix(".skills.json.tmp")
    try:
        temporary.write_text(json.dumps({"names": names}, ensure_ascii=False), encoding="utf-8")
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
    path.with_suffix(".skill").unlink(missing_ok=True)


@_synchronized
def session_mode(workspace: Path, session_id: str) -> str | None:
    path = session_path(workspace, session_id).with_suffix(".mode")
    if not path.is_file():
        return None
    mode = path.read_text(encoding="utf-8").strip()
    return mode if mode in SESSION_MODES else None


@_synchronized
def set_session_mode(workspace: Path, session_id: str, mode: str) -> None:
    path = session_path(workspace, session_id)
    if mode not in SESSION_MODES:
        raise ValueError(mode)
    if not path.is_file():
        raise FileNotFoundError(session_id)
    target = path.with_suffix(".mode")
    temporary = path.with_suffix(".mode.tmp")
    temporary.write_text(mode + "\n", encoding="utf-8")
    temporary.replace(target)


@_synchronized
def session_run(workspace: Path, session_id: str) -> tuple[float | None, int | None]:
    """最近一轮的触发时间和耗时。没跑过时两项都是 None。耗时在这一轮结束前也是 None。"""
    if not is_session_id(session_id):
        raise ValueError(session_id)
    return _read_run(_sessions_dir(workspace) / f"{session_id}.run.json")


@_synchronized
def begin_run(workspace: Path, session_id: str) -> None:
    """记下这一轮的触发时间，并清掉上一轮的耗时。"""
    if not is_session_id(session_id):
        raise ValueError(session_id)
    _write_run(_sessions_dir(workspace) / f"{session_id}.run.json", time.time(), None)


@_synchronized
def finish_run(workspace: Path, session_id: str) -> None:
    """用触发时间算出耗时。没有触发时间时从现在起算，结果是 0。"""
    if not is_session_id(session_id):
        raise ValueError(session_id)
    path = _sessions_dir(workspace) / f"{session_id}.run.json"
    started_at, _duration = _read_run(path)
    if started_at is None:
        started_at = time.time()
    duration_ms = max(0, int((time.time() - started_at) * 1000))
    _write_run(path, started_at, duration_ms)


@_synchronized
def delete_session(workspace: Path, session_id: str) -> None:
    """删掉会话正文、子代理记录、选中的技能和计时。文件不存在时抛出 FileNotFoundError。"""
    if not is_session_id(session_id):
        raise ValueError(session_id)
    directory = _sessions_dir(workspace)
    path = directory / f"{session_id}.jsonl"
    if not path.is_file():
        raise FileNotFoundError(session_id)
    path.unlink()
    (directory / f"{session_id}.skill").unlink(missing_ok=True)
    (directory / f"{session_id}.skills.json").unlink(missing_ok=True)
    (directory / f"{session_id}.run.json").unlink(missing_ok=True)
    (directory / f"{session_id}.children.jsonl").unlink(missing_ok=True)
    (directory / f"{session_id}.mode").unlink(missing_ok=True)
    (directory / f"{session_id}.metadata.json").unlink(missing_ok=True)
    (directory / f"{session_id}.context.json").unlink(missing_ok=True)
    (directory / f"{session_id}.task.json").unlink(missing_ok=True)
    for backup in directory.iterdir():
        if re.fullmatch(rf"{session_id}\.recovery-[0-9a-f]{{32}}\.bin", backup.name):
            if backup.is_file() or backup.is_symlink():
                backup.unlink()


def read_messages(workspace: Path, session_id: str) -> list[dict]:
    """读出消息对象。非法 id 在拼接路径之前拒绝。文件不存在则抛出 FileNotFoundError。

    空行、无法解析的行，以及不是 JSON 对象的行都跳过。
    """
    return read_session_view(workspace, session_id)["messages"]


def read_session_view(workspace: Path, session_id: str) -> dict:
    if not is_session_id(session_id):
        raise ValueError(session_id)
    path = _sessions_dir(workspace) / f"{session_id}.jsonl"
    if not path.is_file():
        raise FileNotFoundError(path)
    scan = scan_session(path, tolerant=True)
    messages = scan.records
    children = read_children(path)
    for message in messages:
        calls = message.get("tool_calls")
        if not isinstance(calls, list):
            continue
        for call in calls:
            if isinstance(call, dict) and call.get("name") == "delegate" and isinstance(call.get("id"), str):
                child = children.get(call["id"])
                if child is not None:
                    call["child"] = child
    warnings = [f"session_{scan.issue}"] if scan.issue else []
    return {"messages": messages, "warnings": warnings}


def session_version(workspace: Path, session_id: str) -> tuple:
    path = session_path(workspace, session_id)
    versions = []
    for source in (path, path.with_suffix(".children.jsonl")):
        try:
            stat = source.stat()
            versions.append((stat.st_mtime_ns, stat.st_size))
        except FileNotFoundError:
            versions.append(None)
    return tuple(versions)


def workspace_key(workspace: Path) -> str:
    """把工作空间路径规范化成 32 位小写十六进制 MD5。

    Windows 不区分大小写，统一 lower() 再 resolve()；正斜杠保证跨平台一致。
    不带末尾斜杠（resolve() 已保证）。
    """
    resolved = workspace.resolve()
    posix = resolved.as_posix()
    if sys.platform == "win32":
        posix = posix.lower()
    return hashlib.md5(posix.encode()).hexdigest()


def _sessions_dir(workspace: Path) -> Path:
    return _vector_home() / "sessions" / workspace_key(workspace)


def _read_run(path: Path) -> tuple[float | None, int | None]:
    if not path.is_file():
        return None, None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None, None
    if not isinstance(data, dict):
        return None, None
    started = data.get("started_at")
    duration = data.get("duration_ms")
    started_at = float(started) if isinstance(started, (int, float)) and not isinstance(started, bool) else None
    duration_ms = duration if isinstance(duration, int) and not isinstance(duration, bool) else None
    return started_at, duration_ms


def _write_run(path: Path, started_at: float, duration_ms: int | None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"started_at": started_at, "duration_ms": duration_ms}
    path.write_text(json.dumps(payload), encoding="utf-8")


def _read_skill_file(path: Path) -> str | None:
    if not path.is_file():
        return None
    name = path.read_text(encoding="utf-8").strip()
    return name or None


def _id_of(path: Path) -> str | None:
    if not path.is_file() or path.suffix != ".jsonl":
        return None
    session_id = path.stem
    if not is_session_id(session_id):
        return None
    return session_id


def _title(path: Path, session_id: str) -> str:
    for message in _objects(path):
        if message.get("role") != "user":
            continue
        content = message.get("content")
        if not isinstance(content, str):
            return session_id
        return content.strip() or session_id
    return session_id


def _objects(path: Path) -> list[dict]:
    return scan_session(path, tolerant=True).records
