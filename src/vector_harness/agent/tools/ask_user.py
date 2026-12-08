"""向用户提出问题，可附带选项。

工具本身不阻塞——它只是把问题格式化成文本返回给模型，模型再把它呈现给用户。
真正的中断在 ``Loop`` 里：一步里出现 ``ask_user`` 调用时，这一轮以
``awaiting_user`` 结束，用户的下一条消息才作为新一轮开始。
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class AskUser:
    """向用户提问。调用后模型应停止工具调用，把问题展示给用户并等待回复。"""

    name: str = "ask_user"
    description: str = (
        "向用户提问以获取澄清或反馈。"
        "每条问题应简洁（不超过 80 字符）。"
        "提供 options 时，用户可从中选择；设置 allow_free_text 允许用户自由输入。"
        "调用后停止，等待用户回复。"
    )
    parameters: dict = field(
        default_factory=lambda: {
            "type": "object",
            "properties": {
                "question": {
                    "type": "string",
                    "description": "要向用户提出的问题（一句话，不超过 80 字符）",
                },
                "options": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "可选的选项列表，用户从中选择",
                },
                "allow_free_text": {
                    "type": "boolean",
                    "description": "是否允许用户自由输入（默认 false）",
                },
                "context": {
                    "type": "string",
                    "description": "问题的背景说明（可选）",
                },
            },
            "required": ["question"],
        }
    )

    async def execute(self, arguments: dict) -> str:
        """把问题格式化成文本。模型收到后应把它展示给用户，不再调用工具。"""
        question = arguments.get("question", "")
        if not isinstance(question, str) or not question.strip():
            return "Error: question is required"

        options = arguments.get("options") or []
        if not isinstance(options, list):
            options = []
        options = [str(o).strip() for o in options if str(o).strip()]

        allow_free = bool(arguments.get("allow_free_text", False))
        context = str(arguments.get("context", "") or "").strip()

        parts: list[str] = []
        if context:
            parts.append(f"**Context:** {context}")
            parts.append("")

        parts.append(f"**Question:** {question}")

        if options:
            parts.append("")
            parts.append("**Options:**")
            for i, opt in enumerate(options, 1):
                parts.append(f"  {i}. {opt}")
            if allow_free:
                parts.append(f"  {len(options) + 1}. Other (type your own answer)")
        elif allow_free:
            parts.append("(Please type your answer)")

        return "\n".join(parts)
