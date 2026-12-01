"""给模型调用加一层容错：退避重试、切备用模型、冷却后探测。

``OpenAICompatibleProvider`` 自己已经处理了 429 和 5xx 的三次重试，
但那一层只认 HTTP 状态码。它看不到：

- 上游把工具调用参数截断（HTTP 200，但 arguments 是空的）
- 模型的空响应
- thinking 模式下只吐思考、正文全空
- 主模型整体挂了，需要切到备用模型继续

这一层包在 provider 外面，是一个组合而不是继承，provider 接口不变。
循环拿到的还是 ``stream(system, messages, tools)``。

状态机：:

    primary_ok ──(连续 3 次失败)──> fallback_active
         ^                                │
         │                          (累计 5 次再次失败)
         │                                ▼
         └────(探测成功)──── probing <────┘
                              (冷却 30 分钟后)

``probing`` 状态下先试主模型，成功就切回 ``primary_ok``，失败就退回
``fallback_active`` 再等一个冷却周期。

被动检测器也在这里：
- ``_has_content``：整轮既没文本也没工具调用，算一次失败
- ``truncation.arguments_are_truncated``：参数被截断
- thinking 模式下只有思考没有正文

检测器只在**该轮已经产出事件之后**才判，避免把正常的空工具列表误判。
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field

from vector_harness.agent.core.overflow import is_context_overflow
from vector_harness.agent.core.truncation import arguments_are_truncated
from vector_harness.agent.types import (
    EventKind,
    Message,
    ProviderError,
    ProviderEvent,
    ToolCall,
)

_logger = logging.getLogger("vector_harness.retry")

PRIMARY_OK = "primary_ok"
FALLBACK_ACTIVE = "fallback_active"
PROBING = "probing"


@dataclass
class RetryPolicy:
    """重试和切换策略。默认值对齐 OpenClacky 的 ``llm_caller``。"""

    max_retries: int = 10          # 主模型上的重试上限
    retry_delay: float = 5.0       # 每次重试之间的基础等待秒数
    fallback_retries: int = 5      # 切到备用模型后的重试上限
    switch_threshold: int = 3      # 连续失败多少次切备用模型
    cooldown: float = 1800.0       # 切回主模型前的冷却秒数（30 分钟）
    max_backoff: float = 60.0      # 退避等待的上限


@dataclass
class RetryState:
    """状态机当前的位置和计数。可变，供调用方观察或断言。"""

    status: str = PRIMARY_OK
    primary_failures: int = 0
    fallback_failures: int = 0
    total_failures: int = 0
    last_switch_at: float = 0.0
    timeout_hinted: bool = False


def _has_content(events: list[ProviderEvent]) -> bool:
    """这一轮到底有没有产出可用的东西。只有思考不算。"""
    for event in events:
        if event.kind == EventKind.TOOL_CALL_END:
            return True
        if event.kind == EventKind.TEXT_DELTA and event.text.strip():
            return True
    return False


def _thinking_only(events: list[ProviderEvent]) -> bool:
    """只吐了思考，没有正文也没有工具调用。"""
    saw_thinking = False
    for event in events:
        if event.kind == EventKind.THINKING_DELTA and event.text.strip():
            saw_thinking = True
        elif event.kind == EventKind.TOOL_CALL_END:
            return False
        elif event.kind == EventKind.TEXT_DELTA and event.text.strip():
            return False
    return saw_thinking


def _truncated_call(
    events: list[ProviderEvent], schemas: dict[str, dict] | None = None
) -> ToolCall | None:
    """找出第一个参数被截断的工具调用。``schemas`` 是工具名到 parameters 的映射。"""
    for event in events:
        if event.kind != EventKind.TOOL_CALL_END:
            continue
        call = ToolCall(
            id=event.tool_call_id,
            name=event.name,
            arguments=event.arguments if isinstance(event.arguments, dict) else {},
        )
        schema = (schemas or {}).get(event.name)
        if arguments_are_truncated(call, schema):
            return call
    return None


class RetryingProvider:
    """给任意满足 ``Model`` 协议的 provider 加容错。

    ``primary`` 是主模型，``fallback`` 是可选备用模型。没有备用模型时
    状态机退化成单纯的退避重试，不切换。

    事件的观察回调沿用调用方原来的路径：这个类只产出事件，
    不替循环调用 ``on_event``。收集和判定都在内部缓冲里做，
    一次尝试成功后原样把缓冲的事件转发出去。
    """

    def __init__(
        self,
        primary,
        fallback=None,
        *,
        policy: RetryPolicy | None = None,
        state: RetryState | None = None,
        sleep: Callable = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.primary = primary
        self.fallback = fallback
        self.policy = policy or RetryPolicy()
        self.state = state or RetryState()
        self.sleep = sleep
        self.clock = clock

    @property
    def model(self) -> str:
        """当前生效的模型名。观察方和成本统计读这个。不触发状态转移。"""
        source = self.fallback if (
            self.state.status == FALLBACK_ACTIVE and self.fallback is not None
        ) else self.primary
        return str(getattr(source, "model", ""))

    # 网页层会直接读写的 provider 字段。其余属性不透传，避免把内部结构露出去。
    _PASSTHROUGH = frozenset(
        {"api_key", "base_url", "log_messages", "max_attempts", "transport"}
    )

    def __getattr__(self, name: str):
        """把配置字段透传给主模型。

        网页层的配置读写会直接摸 ``api_key``、``base_url``、``log_messages``。
        白名单之外的属性抛 ``AttributeError``，包装层不假装自己是 provider。
        """
        if name not in RetryingProvider._PASSTHROUGH:
            raise AttributeError(name)
        primary = self.__dict__.get("primary")
        if primary is None:
            raise AttributeError(name)
        return getattr(primary, name)

    def _active(self):
        """这一轮该问哪个模型。

        处于 ``fallback_active`` 但冷却期已过时，切到 ``probing`` 并试主模型。
        探测是状态转移，不是等失败才触发的补偿。
        """
        if self.state.status == FALLBACK_ACTIVE and self.fallback is not None:
            elapsed = self.clock() - self.state.last_switch_at
            if elapsed >= self.policy.cooldown:
                _logger.info("cooldown elapsed, probing primary")
                self.state.status = PROBING
                self.state.primary_failures = 0
                return self.primary
            return self.fallback
        return self.primary

    async def stream(
        self, *, system: str, messages: list[Message], tools: list
    ) -> AsyncIterator[ProviderEvent]:
        """按状态机尝试，成功就转发事件，失败按策略重试或切换。"""
        schemas = {
            getattr(tool, "name", ""): getattr(tool, "parameters", {})
            for tool in tools
        }
        empty_attempts = 0
        while True:
            provider = self._active()
            buffered: list[ProviderEvent] = []
            failure: str | None = None
            try:
                async for event in provider.stream(
                    system=system, messages=messages, tools=tools
                ):
                    buffered.append(event)
                failure = self._classify(buffered, schemas)
            except ProviderError as exc:
                if is_context_overflow(exc):
                    # 上下文超了跟模型健康无关，退避重试只会白等十几秒。
                    # 交给循环去强制压缩，它知道该怎么腾空间。
                    raise
                failure = str(exc) or "provider error"
            except Exception as exc:
                # 连接层的意外异常不当成模型失败，原样抛给循环。
                _logger.debug("non-provider failure in retrying provider", exc_info=True)
                for event in buffered:
                    yield event
                raise

            if failure is None:
                self._on_success()
                for event in buffered:
                    yield event
                return

            empty_attempts += 1
            _logger.warning(
                "model attempt failed (%s, attempt %d, status %s): %s",
                type(provider).__name__, empty_attempts, self.state.status, failure,
            )
            delay = await self._register_failure(failure)
            if delay is None:
                for event in buffered:
                    yield event
                raise ProviderError(failure)
            await self.sleep(delay)

    def _classify(
        self, events: list[ProviderEvent], schemas: dict[str, dict] | None = None
    ) -> str | None:
        """这一轮要不要算失败。返回失败原因，算成功时返回 None。"""
        truncated = _truncated_call(events, schemas)
        if truncated is not None:
            return f"upstream truncated arguments for {truncated.name!r}"
        if _thinking_only(events):
            return "model returned thinking without content"
        if not _has_content(events):
            return "model returned empty response"
        return None

    def _on_success(self) -> None:
        """重试计数清零。只有探测成功才回到主模型，备用上成功就继续用备用。"""
        if self.state.status == PROBING:
            _logger.info("primary recovered, back to primary_ok")
            self.state.status = PRIMARY_OK
            self.state.primary_failures = 0
        self.state.total_failures = 0
        if self.state.status == PRIMARY_OK:
            self.state.fallback_failures = 0

    async def _register_failure(self, reason: str) -> float | None:
        """记一次失败，返回下次重试前要等的秒数。不重试时返回 None。"""
        state = self.state
        state.total_failures += 1

        if state.status == PRIMARY_OK:
            state.primary_failures += 1
            if (
                self.fallback is not None
                and state.primary_failures >= self.policy.switch_threshold
            ):
                state.status = FALLBACK_ACTIVE
                state.fallback_failures = 0
                state.last_switch_at = self.clock()
                _logger.warning("switching to fallback model after %d failures", state.primary_failures)
                return self._backoff(1)
            if state.primary_failures > self.policy.max_retries:
                return None
            return self._backoff(state.primary_failures)

        if state.status == FALLBACK_ACTIVE:
            state.fallback_failures += 1
            if state.fallback_failures > self.policy.fallback_retries:
                return None
            return self._backoff(state.fallback_failures)

        # PROBING：主模型又失败了，退回备用再等一个冷却周期。
        state.status = FALLBACK_ACTIVE
        state.fallback_failures = 1
        state.last_switch_at = self.clock()
        if self.fallback is None:
            return None
        return self._backoff(1)

    def _backoff(self, attempt: int) -> float:
        """指数退避，封顶 ``max_backoff``。"""
        delay = self.policy.retry_delay * (2 ** max(attempt - 1, 0))
        return min(delay, self.policy.max_backoff)


def suggested_fallback(primary, *, config_file: "Path | None" = None):
    """从环境变量或 config.toml 读备用模型配置。两者都没配时返回 None。

    优先级：环境变量 > ``[fallback]`` 表。三项（api_key / base_url / model）
    必须同时齐全才构造，缺任意一项时状态机退化成纯重试。

    ``config_file`` 不传时用 ``~/.vector/config.toml``。
    """
    import os
    from pathlib import Path as _Path

    from vector_harness.agent.core.config import (
        default_config_path,
        fallback_settings_from_config,
    )

    # 环境变量优先
    settings: dict[str, str] = {
        "VECTOR_FALLBACK_API_KEY": os.environ.get("VECTOR_FALLBACK_API_KEY") or "",
        "VECTOR_FALLBACK_BASE_URL": os.environ.get("VECTOR_FALLBACK_BASE_URL") or "",
        "VECTOR_FALLBACK_MODEL": os.environ.get("VECTOR_FALLBACK_MODEL") or "",
    }

    # 有缺项时从配置文件补
    if not all(settings.values()):
        cfg_path = config_file if config_file is not None else default_config_path()
        for env_name, value in fallback_settings_from_config(cfg_path).items():
            if not settings.get(env_name):
                settings[env_name] = value

    api_key = settings["VECTOR_FALLBACK_API_KEY"]
    base_url = settings["VECTOR_FALLBACK_BASE_URL"]
    model = settings["VECTOR_FALLBACK_MODEL"]

    if not (model and base_url and api_key):
        return None
    try:
        from vector_harness.agent.core.provider import OpenAICompatibleProvider

        return OpenAICompatibleProvider(api_key=api_key, base_url=base_url, model=model)
    except Exception:
        _logger.warning("fallback model configured but could not be built", exc_info=True)
        return None


def wrap_with_retry(
    provider,
    *,
    policy: RetryPolicy | None = None,
    config_file: "Path | None" = None,
) -> RetryingProvider:
    """把 provider 包成带容错的一层。

    已经在最外层包过的不重复包，直接返回原对象，
    这样 ``attach(agent, ...)`` 反复调用不会叠出多层重试。
    ``config_file`` 透传给 ``suggested_fallback``，不传时用默认路径。
    """
    if isinstance(provider, RetryingProvider):
        return provider
    return RetryingProvider(
        provider,
        suggested_fallback(provider, config_file=config_file),
        policy=policy,
    )
