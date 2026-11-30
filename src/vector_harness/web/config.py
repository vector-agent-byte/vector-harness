from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

import tomlkit
from tomlkit.exceptions import ParseError


@dataclass(frozen=True, kw_only=True)
class WebSettings:
    workspace: Path
    config_file: Path | None = None
    skills_dir: Path | None = None
    memory_path: Path | None = None
    memory_dir: Path | None = None
    memory_update: bool = False
    compact: bool = False
    plan: bool = False
    reflect: bool = False
    goal: bool = False
    goal_max_turns: int = 20
    subagents: bool = False
    time_machine: bool = False
    max_steps: int = 50
    dist_dir: Path | None = None


def _read_config(path: Path):
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        text = ""
    return tomlkit.parse(text)


def configured_workdir(path: Path, fallback: Path) -> Path:
    document = _read_config(path)
    value = document.get("workdir")
    if value is None:
        return fallback.resolve()
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"invalid config {path}: workdir must be a non-empty string")
    workdir = Path(value).expanduser()
    if not workdir.is_absolute():
        workdir = path.resolve().parent / workdir
    workdir = workdir.resolve()
    if not workdir.is_dir():
        raise ValueError(f"invalid config {path}: workdir is not a directory: {workdir}")
    return workdir


def save_workdir(path: Path, workdir: Path) -> None:
    document = _read_config(path)
    document["workdir"] = str(workdir.resolve())
    save_document(path, document)


def save_document(path: Path, document) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as stream:
            stream.write(tomlkit.dumps(document))
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


CONFIG_ERRORS = (OSError, ValueError, ParseError)
