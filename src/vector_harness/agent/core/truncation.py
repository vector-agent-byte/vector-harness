"""识别上游把工具调用截断。

流式响应被上游切断时，最常见的表现是：``tool_call_end`` 照常到达，
但 ``arguments`` 是空对象、只有空白、或者根本解析不出 JSON。
有些网关还会把 ``arguments`` 填成字面量 ``"{}"`` 字符串。
这不是模型的问题，是传输层的。重试一次通常就好了；
但要能识别出来，否则会变成一次"参数为空"的无效工具调用，
模型看到失败结果后往往原地再错一次。

这里只做识别，不负责重试。重试在 ``retry.RetryingProvider``。
"""

from __future__ import annotations

from vector_harness.agent.types import INVALID_TOOL_ARGUMENTS, ToolCall


class UpstreamTruncatedError(Exception):
    """上游把工具调用的参数截断了。表示可以重试，而不是模型真的没给参数。"""

    def __init__(self, call: ToolCall) -> None:
        super().__init__(f"upstream truncated arguments for tool {call.name!r}")
        self.call = call


_EMPTY_LITERALS = {"", "{}", "null", "none", "None", "NULL"}


def arguments_are_truncated(call: ToolCall, tool_schema: dict | None = None) -> bool:
    """这次工具调用的参数看起来被上游截断了。

    判定条件（任一）：
    - 参数解析失败，带 ``INVALID_TOOL_ARGUMENTS`` 标记且原文为空
    - 参数是空 dict，且 ``tool_schema`` 声明了必填字段

    没有 schema 时，空 dict 本身**不算**截断 —— 有些工具就是无参的
    （``read_session_history`` 的最新一页、``update_todos`` 的清空快照）。
    ``RetryingProvider`` 会把事件的 ``schema`` 一起传进来。
    """
    arguments = call.arguments
    if arguments is None:
        return True
    if not isinstance(arguments, dict):
        return True
    if INVALID_TOOL_ARGUMENTS in arguments:
        raw = arguments[INVALID_TOOL_ARGUMENTS]
        if isinstance(raw, str) and raw.strip() in _EMPTY_LITERALS:
            return True
        if not raw:
            return True
    if not arguments and _has_required(tool_schema):
        return True
    return False


def _has_required(tool_schema: dict | None) -> bool:
    """schema 是否声明了至少一个必填字段。"""
    if not isinstance(tool_schema, dict):
        return False
    required = tool_schema.get("required")
    return isinstance(required, list) and len(required) > 0
