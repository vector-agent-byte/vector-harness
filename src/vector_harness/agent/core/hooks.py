"""生命周期钩子总线。

循环里只有 ``tool_hooks.before_execute`` 一个扩展点，它只能改参数或拒绝，
既看不见"这一轮开始了""这一步结束了"，也没有"我已经处理了，别再往下走"的语义。
Time Machine、成本统计、TODO 提醒各自想挂的地方都不一样，没有总线就只能往
``Loop`` 里加特判。

九个事件，和 OpenClacky 的 ``HOOK_EVENTS`` 对齐：

===========================  ===========================================
``before_tool_use``          工具执行前。可改参数、可拒绝、可代为处理。
``after_tool_use``           工具成功之后。只观察。
``on_tool_error``            工具抛出异常之后。只观察。
``prepare_feedback``         工具结果写回会话之后、渲染给用户之前。
``on_start``                 一轮开始。可短路整轮。
``on_complete``              一轮结束。只观察。
``on_iteration``             每一步模型请求之前。
``before_think``             每一次模型请求之前（比 ``on_iteration`` 更细）。
``session_rollback``         会话被回滚。
===========================  ===========================================

约定：

- 钩子是普通可调用对象，参数按位置给，返回 ``HookOutcome`` 或 ``None``。
  声明更少参数的钩子（没有 ```` 的 lambda）也不会报错 —— 多余的位置参数被丢掉。
- 返回 ``deny`` / ``handled`` 的那一个立刻短路整条链：后面更弱的判定不能
  盖掉前面更强的判定，第一个拒绝的理由才是用户看到的理由。
- 钩子抛异常只记日志。扩展点的故障不能把一轮运行带崩。
"""

from __future__ import annotations

import inspect
import logging
from dataclasses import dataclass, field
from typing import Any, Callable

_logger = logging.getLogger("vector_harness.hooks")

ALLOW = "allow"
DENY = "deny"
HANDLED = "handled"

HOOK_EVENTS = (
    "before_tool_use",
    "after_tool_use",
    "prepare_feedback",
    "on_tool_error",
    "on_start",
    "on_complete",
    "on_iteration",
    "before_think",
    "session_rollback",
)

# 这些事件是纯观察。钩子返回什么都忽略，避免有人误以为能在这里拦截。
# ``session_rollback`` 在回滚发生之后才触发，拦也拦不住了，一并归入观察。
_OBSERVE_ONLY = frozenset({"on_complete", "prepare_feedback", "before_think", "session_rollback"})


@dataclass
class HookOutcome:
    """一个钩子对事件的处理结果。

    ``action`` 是 ``allow`` / ``deny`` / ``handled``。
    ``reason`` 在 ``deny`` 时是给模型看的失败文本。
    ``result`` 在 ``handled`` 时是钩子自己产出的结果，调用方直接用它。
    ``arguments`` 不是 None 时替换工具参数（只对 ``before_tool_use`` 有意义）。
    """

    action: str = ALLOW
    reason: str | None = None
    result: Any = None
    arguments: dict | None = None

    @property
    def stops(self) -> bool:
        """这个结果要不要短路整条链。"""
        return self.action in (DENY, HANDLED)


def deny(reason: str) -> HookOutcome:
    return HookOutcome(action=DENY, reason=reason)


def handled(result: Any) -> HookOutcome:
    return HookOutcome(action=HANDLED, result=result)


def rewrite(arguments: dict) -> HookOutcome:
    return HookOutcome(action=ALLOW, arguments=arguments)


def _accepts(callable_obj: Callable, count: int) -> bool:
    """这个可调用对象能不能接 ``count`` 个位置参数。

    看不出来（内建函数、C 扩展）就当能接，交给调用处兜异常。
    """
    try:
        signature = inspect.signature(callable_obj)
    except (TypeError, ValueError):
        return True
    positional = 0
    for parameter in signature.parameters.values():
        if parameter.kind is inspect.Parameter.VAR_POSITIONAL:
            return True
        if parameter.kind in (
            inspect.Parameter.POSITIONAL_ONLY,
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
        ):
            positional += 1
    return positional >= count


def _bind_and_call(hook: Callable, args: tuple):
    """尽量多传位置参数，钩子声明的参数更少时截断。"""
    for count in range(len(args), -1, -1):
        if _accepts(hook, count):
            return hook(*args[:count])
    return hook()


async def _resolve(value):
    """钩子可以是同步函数也可以是协程函数，统一拿到结果。"""
    if inspect.isawaitable(value):
        return await value
    return value


class HookBus:
    """按事件登记和触发钩子。

    ``tools`` 上的 ``tool_hooks``（``before_execute`` 协议）可以整体作为一个
    监听器挂上来，两边不用同时存在。
    """

    def __init__(self) -> None:
        self._hooks: dict[str, list[Callable]] = {event: [] for event in HOOK_EVENTS}

    def add(self, event: str, hook: Callable) -> None:
        """登记一个钩子。事件名写错时立刻报错，而不是等到跑起来才发现没生效。"""
        if event not in self._hooks:
            raise ValueError(
                f"unknown hook event: {event!r}; expected one of {', '.join(HOOK_EVENTS)}"
            )
        self._hooks[event].append(hook)

    def remove(self, event: str, hook: Callable) -> bool:
        if event not in self._hooks:
            raise ValueError(f"unknown hook event: {event!r}")
        try:
            self._hooks[event].remove(hook)
        except ValueError:
            return False
        return True

    def has_hooks(self, event: str) -> bool:
        return bool(self._hooks.get(event))

    def clear(self, event: str | None = None) -> None:
        if event is None:
            for hooks in self._hooks.values():
                hooks.clear()
            return
        if event not in self._hooks:
            raise ValueError(f"unknown hook event: {event!r}")
        self._hooks[event].clear()

    async def trigger(self, event: str, *args) -> HookOutcome:
        """依次跑这个事件上的钩子，遇到 deny / handled 就停。

        纯观察事件忽略返回值，永远返回 ``allow``。
        """
        if event not in self._hooks:
            raise ValueError(f"unknown hook event: {event!r}")
        if event in _OBSERVE_ONLY:
            for hook in self._hooks[event]:
                try:
                    await _resolve(_bind_and_call(hook, args))
                except Exception:
                    _logger.warning("hook failed for %s (ignored)", event, exc_info=True)
            return HookOutcome()

        outcome = HookOutcome()
        for hook in self._hooks[event]:
            try:
                produced = await _resolve(_bind_and_call(hook, args))
            except Exception:
                _logger.warning("hook failed for %s (ignored)", event, exc_info=True)
                continue
            if not isinstance(produced, HookOutcome):
                continue
            if produced.arguments is not None and outcome.arguments is None:
                outcome.arguments = produced.arguments
            if produced.stops:
                return produced
        return outcome
