"""在工作目录内按 glob 模式查找文件。

使用 pathlib.Path.rglob / glob，自动跳过二进制文件、隐藏目录，
结果按修改时间降序排列。超出 limit 时截断并告知模型。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

_BINARY_EXTS = frozenset({
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".bmp", ".tiff", ".tif",
    ".mp3", ".mp4", ".avi", ".mov", ".mkv", ".wav", ".flac", ".ogg",
    ".pdf", ".docx", ".xlsx", ".pptx",
    ".zip", ".tar", ".gz", ".bz2", ".xz", ".7z", ".rar",
    ".exe", ".dll", ".so", ".dylib", ".bin", ".obj",
    ".pyc", ".pyo", ".class",
    ".db", ".sqlite", ".sqlite3",
    ".ttf", ".otf", ".woff", ".woff2", ".eot", ".swf",
})


def _is_hidden(path: Path) -> bool:
    return any(part.startswith(".") for part in path.parts)


def _is_binary(path: Path) -> bool:
    return path.suffix.lower() in _BINARY_EXTS


def _resolve_in_workspace(root: Path, rel: str) -> Path | None:
    root_r = root.resolve()
    target = (root_r / rel).resolve()
    try:
        target.relative_to(root_r)
    except ValueError:
        return None
    return target


@dataclass
class Glob:
    """在工作空间里按 glob 模式找文件，结果按修改时间降序排列。"""

    root: Path
    name: str = "glob"
    description: str = (
        "按 glob 模式在工作空间里查找文件（如 '**/*.py'、'src/**/*.ts'）。"
        "结果按修改时间降序排列，最多返回 limit 条。"
    )
    parameters: dict = field(
        default_factory=lambda: {
            "type": "object",
            "properties": {
                "pattern": {
                    "type": "string",
                    "description": "glob 模式，如 '**/*.py'、'*.md'、'src/**/*.ts'",
                },
                "base_path": {
                    "type": "string",
                    "description": "搜索的基础目录（相对于工作空间，默认 '.'）",
                },
                "limit": {
                    "type": "integer",
                    "description": "最多返回的结果数（默认 50）",
                },
            },
            "required": ["pattern"],
        }
    )

    async def execute(self, arguments: dict) -> str:
        pattern = arguments.get("pattern", "")
        if not isinstance(pattern, str) or not pattern.strip():
            return "Error: pattern is required"
        pattern = pattern.strip()

        base_rel = str(arguments.get("base_path", ".") or ".").strip() or "."
        limit = int(arguments.get("limit", 50) or 50)
        if limit < 1:
            limit = 50

        base_path = _resolve_in_workspace(self.root, base_rel)
        if base_path is None:
            return "Error: base_path is outside the workspace"
        if not base_path.is_dir():
            return f"Error: base_path does not exist: {base_rel}"

        try:
            # pathlib.Path.rglob / glob 原生支持 ** 递归
            if "**" in pattern or "/" not in pattern:
                # 裸扩展名（如 *.py）自动加 **/ 前缀，行为与 rg 一致
                effective = f"**/{pattern}" if ("**" not in pattern and "/" not in pattern) else pattern
                candidates = list(base_path.glob(effective))
            else:
                candidates = list(base_path.glob(pattern))
        except Exception as exc:
            return f"Error: {exc}"

        # 过滤：跳过目录、隐藏文件、二进制
        matches: list[tuple[float, Path]] = []
        for p in candidates:
            if not p.is_file():
                continue
            rel = p.relative_to(base_path)
            if _is_hidden(rel):
                continue
            if _is_binary(p):
                continue
            try:
                mtime = p.stat().st_mtime
                matches.append((mtime, p))
            except OSError:
                pass

        matches.sort(key=lambda x: -x[0])
        total = len(matches)
        truncated = total > limit
        shown = matches[:limit]

        root_r = self.root.resolve()
        lines = [str(p.relative_to(root_r)).replace("\\", "/") for _, p in shown]
        result = "\n".join(lines)
        footer = (
            f"\n\n({total} files found"
            + (f", showing first {limit}" if truncated else "")
            + ")"
        )
        return (result + footer) if result else f"No files matching '{pattern}'" + footer
