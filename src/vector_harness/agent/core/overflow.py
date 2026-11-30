"""识别"上下文太长"这一类上游错误。

``Compaction`` 是预测式的：按字符阈值提前折叠历史。估算一旦失准，
真的发出去的请求就会被上游拒掉，整轮报废。这一层负责认出那种拒绝，
让循环去强制压缩再重试一次。

各家厂商的措辞都不一样，但都绕着同一件事说。下面按"够强、单独出现就能定性"
分成短语表和两条正则，避免 ``"context"`` 这种单词噪音。
"""

from __future__ import annotations

import re

# 单个出现就足以定性的短语。都至少两个实词，不会是巧合。
_STRONG_PHRASES = (
    "context length",                      # OpenAI / Qwen / 大量兼容网关
    "context_length_exceeded",             # OpenAI 的 error.code
    "maximum context",                     # OpenAI 变体
    "maximum input length",                # Qwen
    "prompt is too long",                  # Anthropic
    "input is too long",                   # Anthropic 兼容中转
    "exceeds the maximum context",         # Portkey 与通用网关
    "exceeds the model's context",         # 通用
    "exceeds the model's maximum",         # 通用
    "exceeds the available context",       # llama.cpp / llama-server
    "available context size",              # llama.cpp 变体
    "try increasing it",                   # llama.cpp 的处置建议
    "reduce the length of the input",      # Qwen 的处置建议
    "reduce the length of the messages",   # OpenAI 的处置建议
    "reduce the length of your",           # 通用处置建议
    "reduce the length of the prompt",     # 通用处置建议
    "range of input length",               # Qwen DashScope 的简写格式
    "too many tokens",                     # 少数网关
)

# Anthropic 风格 "<N> tokens > <N> maximum"
_TOKENS_OVER = re.compile(r"\d+\s*tokens?\s*>\s*\d+")

# Qwen 风格的结构化字段
_STRUCTURED_FIELD = "parameter=input_tokens"


def is_context_overflow(exc: BaseException) -> bool:
    """这次失败是不是"上下文超了"。

    只看异常文本。看错了代价很小：强制压缩一次再重试，失败也无非是
    多一次摘要调用；漏看的代价是整轮报废，所以宁可宽一点。
    """
    text = str(exc).lower()
    if not text:
        return False
    if _STRUCTURED_FIELD in text or _TOKENS_OVER.search(text):
        return True
    return any(phrase in text for phrase in _STRONG_PHRASES)
