"""检测模型把工具调用"写在正文里"而不是走 tool_calls 通道。

弱模型或错误的 chat template 会把 ``<invoke name="shell">`` 这种文本直接输出，
然后停在 ``max_steps`` 前空转，或者干脆给一句"我要去看一下文件"就结束。
这种失败以前是静默的，不好诊断。这里把正文扫一遍，命中就返回一段纠正提示，
由循环追加一条 user 消息重试。

判定分两类：
- **强特征**：完整的工具调用块结构，几乎不可能是正常叙述
- **弱特征**：只有孤立的尖括号标签，需要同时出现工具名才算

纯文本里提到 ``<function_calls>`` 这样的词（比如在讨论工具协议）会被误判，
所以弱特征必须配合真实工具名才触发。
"""

from __future__ import annotations

import re

# 完整的调用块开头。一旦出现就基本可以确定模型在伪造工具调用。
_STRONG_PATTERNS = re.compile(
    r"<\s*invoke\s+name\s*="          # <invoke name="x">
    r"|<\s*function_calls\s*>"         # <function_calls>
    r"|<\s*tool_use\s"                 # <tool_use id=...>
    r"|<\s*antml:invoke\s+name\s*="    # Anthropic 模板残留
    r"|<\s*tool_call\s*>",             # <tool_call>
    re.IGNORECASE,
)

# 收尾标签。单独出现不算，必须和强特征同时出现才算一次完整伪造。
_CLOSING_PATTERNS = re.compile(
    r"</\s*invoke\s*>"
    r"|</\s*function_calls\s*>"
    r"|</\s*tool_use\s*>"
    r"|</\s*tool_call\s*>",
    re.IGNORECASE,
)

# 代码块里的内容不算。模型在解释协议时会贴出示例。
_FENCED_BLOCK = re.compile(r"```.*?```", re.DOTALL)

CORRECTION_MESSAGE = (
    "你刚才把工具调用写在了回复正文里，而不是通过工具调用通道提交。"
    "那段文本不会被执行，什么都读不到。\n"
    "请重新发起一次真正的工具调用：用工具的 parameters 传递参数，"
    "不要在正文里写 <invoke>、<function_calls> 或类似的标签。"
)


def _outside_fences(text: str) -> str:
    """去掉 ``` 代码块，避免把解释性示例当成真实伪造。"""
    return _FENCED_BLOCK.sub("", text)


def looks_fake(
    text: str,
    tool_names: set[str] | frozenset[str],
    tool_call_count: int = 0,
) -> bool:
    """正文看起来是一次伪造的工具调用时返回 True。

    ``tool_call_count`` 大于 0 时不判定：模型已经走了正规通道，
    正文里再出现标签多半是在解释或输出示例。

    强特征（``<invoke name=``）单独命中即可判定。只有收尾标签时，
    必须正文里同时出现了真实工具名，避免把普通叙述误判。
    """
    if tool_call_count > 0 or not text:
        return False
    body = _outside_fences(text)
    if not body.strip():
        return False
    if _STRONG_PATTERNS.search(body):
        return True
    if not _CLOSING_PATTERNS.search(body):
        return False
    lowered = body.lower()
    return any(name.lower() in lowered for name in tool_names)
