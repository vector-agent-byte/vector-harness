"""在工作目录里用正则表达式搜索文件内容。

返回匹配行及行号，可附带上下文行。超出限制时截断并告知模型。
无效的 UTF-8 字节替换为 U+FFFD，不终止搜索。
"""

from __future__ import annotations

import re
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
_MAX_FILE_SIZE = 1 * 1024 * 1024  # 1 MB
_MAX_LINE_LEN = 500


def _is_binary(path: Path) -> bool:
    return path.suffix.lower() in _BINARY_EXTS


def _resolve_in_workspace(root: Path, rel_path: str) -> Path | None:
    root_r = root.resolve()
    target = (root_r / rel_path).resolve()
    try:
        target.relative_to(root_r)
    except ValueError:
        return None
    return target


@dataclass
class Grep:
    """在工作空间内用正则表达式搜索文件内容。"""

    root: Path
    name: str = "grep"
    description: str = (
        "在工作空间的文件里用正则表达式搜索内容，返回匹配行及行号。"
        "支持上下文行、大小写不敏感和文件类型过滤。"
    )
    parameters: dict = field(
        default_factory=lambda: {
            "type": "object",
            "properties": {
                "pattern": {
                    "type": "string",
                    "description": "要搜索的正则表达式",
                },
                "path": {
                    "type": "string",
                    "description": "要搜索的文件或目录（相对于工作空间，默认 '.'）",
                },
                "file_pattern": {
                    "type": "string",
                    "description": "文件名过滤 glob（如 '*.py'、'**/*.ts'，默认 '**/*'）",
                },
                "case_insensitive": {
                    "type": "boolean",
                    "description": "大小写不敏感搜索（默认 false）",
                },
                "context_lines": {
                    "type": "integer",
                    "description": "每个匹配前后各显示的上下文行数（最大 10，默认 0）",
                },
                "max_matches": {
                    "type": "integer",
                    "description": "最多返回的匹配总数（默认 200）",
                },
            },
            "required": ["pattern"],
        }
    )

    async def execute(self, arguments: dict) -> str:
        pattern = arguments.get("pattern", "")
        if not isinstance(pattern, str) or not pattern.strip():
            return "Error: pattern is required"

        path_arg = str(arguments.get("path", ".") or ".").strip() or "."
        file_pattern = str(arguments.get("file_pattern", "**/*") or "**/*").strip() or "**/*"
        case_insensitive = bool(arguments.get("case_insensitive", False))
        context_lines = min(int(arguments.get("context_lines", 0) or 0), 10)
        max_matches = int(arguments.get("max_matches", 200) or 200)
        if max_matches < 1:
            max_matches = 200

        try:
            flags = re.IGNORECASE if case_insensitive else 0
            regex = re.compile(pattern, flags)
        except re.error as exc:
            return f"Error: invalid regex pattern: {exc}"

        target = _resolve_in_workspace(self.root, path_arg)
        if target is None:
            return "Error: path is outside the workspace"
        if not target.exists():
            return f"Error: path does not exist: {path_arg}"

        # 收集候选文件，使用 pathlib.glob 支持 ** 语法
        files: list[Path] = []
        if target.is_file():
            files = [target]
        else:
            # 裸扩展名自动加 **/ 前缀
            effective_fp = file_pattern
            if "**" not in file_pattern and "/" not in file_pattern:
                effective_fp = f"**/{file_pattern}"
            files = [p for p in target.glob(effective_fp) if p.is_file()]

        results: list[str] = []
        total_matches = 0
        truncated = False

        for fpath in files:
            if _is_binary(fpath):
                continue
            try:
                size = fpath.stat().st_size
            except OSError:
                continue
            if size > _MAX_FILE_SIZE:
                continue

            try:
                with fpath.open("rb") as f:
                    raw = f.read()
                content = raw.decode("utf-8", errors="replace")
                all_lines = content.splitlines()
            except OSError:
                continue

            file_hits: list[str] = []
            for i, line in enumerate(all_lines):
                if not regex.search(line):
                    continue
                if total_matches >= max_matches:
                    truncated = True
                    break

                display_line = (line[:_MAX_LINE_LEN] + "...") if len(line) > _MAX_LINE_LEN else line
                lineno = i + 1

                if context_lines > 0:
                    start = max(0, i - context_lines)
                    end = min(len(all_lines), i + context_lines + 1)
                    ctx_parts: list[str] = []
                    for j in range(start, end):
                        prefix = ">" if j == i else " "
                        ctx_line = all_lines[j]
                        if len(ctx_line) > _MAX_LINE_LEN:
                            ctx_line = ctx_line[:_MAX_LINE_LEN] + "..."
                        ctx_parts.append(f"  {prefix} {j + 1}: {ctx_line}")
                    file_hits.append("\n".join(ctx_parts))
                else:
                    file_hits.append(f"  {lineno}: {display_line}")

                total_matches += 1

            if file_hits:
                rel_path = str(fpath.relative_to(self.root)).replace("\\", "/")
                results.append(f"{rel_path}:\n" + "\n".join(file_hits))

            if truncated:
                break

        if not results:
            return f"No matches found for pattern: {pattern!r}"

        header = (
            f"{total_matches} match{'es' if total_matches != 1 else ''} "
            f"in {len(results)} file{'s' if len(results) != 1 else ''}"
        )
        if truncated:
            header += f" (truncated at {max_matches} matches)"
        return header + "\n\n" + "\n\n".join(results)
