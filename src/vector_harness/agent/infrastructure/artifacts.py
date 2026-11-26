"""Per-task artifact directory management."""

from __future__ import annotations

import io
import shutil
import zipfile
from pathlib import Path


class ArtifactStore:
    def prepare(self, path: Path) -> None:
        path.mkdir(parents=True, exist_ok=True)

    def tree(self, path: Path) -> list[dict]:
        try:
            if not path.is_dir():
                return []
        except OSError:
            return []
        return _build_tree(path)

    def zip_bytes(self, path: Path) -> bytes:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
            _add_to_zip(zf, path, path)
        return buffer.getvalue()

    def remove(self, path: Path) -> None:
        shutil.rmtree(path, ignore_errors=True)


def _build_tree(path: Path) -> list[dict]:
    nodes: list[dict] = []
    try:
        children = sorted(path.iterdir(), key=lambda p: (p.is_file(), p.name.lower()))
    except OSError:
        return []
    for child in children:
        if child.name.startswith("."):
            continue
        try:
            if child.is_dir():
                nodes.append({"name": child.name, "path": str(child), "type": "dir",
                              "children": _build_tree(child)})
            elif child.is_file():
                nodes.append({"name": child.name, "path": str(child), "type": "file",
                              "size": child.stat().st_size})
        except OSError:
            continue
    return nodes


def _add_to_zip(zf: zipfile.ZipFile, root: Path, path: Path) -> None:
    try:
        children = list(path.iterdir())
    except OSError:
        return
    for child in children:
        if child.name.startswith("."):
            continue
        try:
            if child.is_file():
                zf.write(child, child.relative_to(root))
            elif child.is_dir():
                _add_to_zip(zf, root, child)
        except OSError:
            continue
