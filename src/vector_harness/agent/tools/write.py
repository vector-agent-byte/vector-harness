"""把内容写入工作目录里的文件。

路径解析规则与 ``read.py`` 相同：resolve 后必须落在工作目录内。
父目录不存在时自动创建。写入时保持 ``newline=""``，不让 Python
在 Windows 上把 LF 整体变成 CRLF。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from vector_harness.agent.tools.read import _resolve_in_workspace

_PATH_ERROR = "Error: path is outside the workspace"


@dataclass
class WriteFile:
    """把文本内容写入（或覆盖）工作空间里的一个文件。"""

    root: Path
    name: str = "write_file"
    description: str = (
        "把内容写入工作空间里的文件，不存在则创建，存在则覆盖。"
        "父目录不存在时自动创建。"
    )
    parameters: dict = field(
        default_factory=lambda: {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "相对于工作空间的文件路径"},
                "content": {"type": "string", "description": "要写入的文本内容"},
            },
            "required": ["path", "content"],
        }
    )

    async def execute(self, arguments: dict) -> str:
        """写入文件。成功返回确认文本，失败返回 ``Error:`` 开头的说明。"""
        rel_path = arguments.get("path", "")
        if not isinstance(rel_path, str) or not rel_path.strip():
            return "Error: path is required"

        content = arguments.get("content", "")
        if not isinstance(content, str):
            content = str(content)

        target = _resolve_in_workspace(self.root, rel_path)
        if target is None:
            return _PATH_ERROR

        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("w", encoding="utf-8", newline="") as f:
                f.write(content)
        except PermissionError as exc:
            return f"Error: permission denied: {exc}"
        except OSError as exc:
            return f"Error: {exc}"

        size = len(content.encode("utf-8"))
        return f"Written {size} bytes to {rel_path}"
