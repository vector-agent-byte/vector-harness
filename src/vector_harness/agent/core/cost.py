"""会话级成本统计。

API 返回的 cost 优先，缺失时用本地定价表折算；未知模型记 None 但仍落一条账单行。
absorb_subagent_cost 带锁，安全用于并行子代理。total_is_per_turn 区分 Anthropic
每轮独立用量和累计总量模式，确保 delta 计算正确。防止上游畸形 usage 把
_previous_total_tokens 清零。
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

# 每百万 token 的美元单价 (input_per_million, output_per_million)
_PRICING: dict[str, tuple[float, float]] = {
    "gpt-4o": (2.5, 10.0),
    "gpt-4o-mini": (0.15, 0.6),
    "gpt-4o-2024-11-20": (2.5, 10.0),
    "gpt-4-turbo": (10.0, 30.0),
    "gpt-3.5-turbo": (0.5, 1.5),
    "claude-3-5-sonnet-20241022": (3.0, 15.0),
    "claude-3-5-haiku-20241022": (0.8, 4.0),
    "claude-3-opus-20240229": (15.0, 75.0),
    "claude-sonnet-4-5": (3.0, 15.0),
    "claude-opus-4-5": (15.0, 75.0),
    "claude-haiku-4-5": (0.8, 4.0),
}


class ModelPricing:
    """本地定价表查询。精确匹配优先，未知模型返回 None。"""

    @staticmethod
    def calculate_cost(model: str, input_tokens: int, output_tokens: int) -> float | None:
        """已知模型返回 USD 成本，未知模型返回 None。"""
        prices = _PRICING.get(model)
        if prices is None:
            # 前缀匹配：去掉日期后缀后再找
            stem = model.split("-202")[0]
            for key, val in _PRICING.items():
                if key.startswith(stem) or model.startswith(key):
                    prices = val
                    break
        if prices is None:
            return None
        input_price, output_price = prices
        return (input_tokens * input_price + output_tokens * output_price) / 1_000_000


@dataclass
class RunCost:
    """一次模型请求的用量记录。cost_usd 为 None 表示无法估算成本。"""

    model: str
    input_tokens: int
    output_tokens: int
    cost_usd: float | None


class CostTracker:
    """会话级成本累加器。absorb_subagent_cost 用 asyncio.Lock 保证并发安全。"""

    def __init__(self, *, total_is_per_turn: bool = True) -> None:
        """total_is_per_turn=True：每次 API 返回的 usage 是当轮独立用量（Anthropic 风格）。
        False：usage 是累计总量，需 delta 换算（部分 OpenAI 兼容网关）。
        """
        self.total_is_per_turn = total_is_per_turn
        self._runs: list[RunCost] = []
        self._subagent_total: float = 0.0
        self._lock: asyncio.Lock = asyncio.Lock()
        self._previous_total_tokens: int = 0

    def absorb_run(
        self,
        input_tokens: int,
        output_tokens: int,
        model: str,
        *,
        cost_from_api: float | None = None,
    ) -> RunCost:
        """记录一次模型请求。API 给了 cost 就用 API 的，否则本地定价表估算。"""
        if not self.total_is_per_turn:
            current_total = input_tokens + output_tokens
            # 防止畸形 usage 把累计量清零
            if current_total > self._previous_total_tokens:
                delta = current_total - self._previous_total_tokens
                total = input_tokens + output_tokens
                if total > 0:
                    ratio = input_tokens / total
                    input_tokens = round(delta * ratio)
                    output_tokens = delta - input_tokens
                else:
                    input_tokens = output_tokens = 0
                self._previous_total_tokens = current_total
            else:
                # 累计量未增加或倒退：当作独立用量使用原始值，不更新基线
                pass

        cost = cost_from_api if cost_from_api is not None else ModelPricing.calculate_cost(
            model, input_tokens, output_tokens
        )
        run = RunCost(model=model, input_tokens=input_tokens, output_tokens=output_tokens, cost_usd=cost)
        self._runs.append(run)
        return run

    async def absorb_subagent_cost(self, cost_usd: float) -> None:
        """并行子代理归并。lock 保证 fan-out 时计数不漏。"""
        async with self._lock:
            self._subagent_total += cost_usd

    @property
    def session_total_usd(self) -> float | None:
        """本会话累计 USD。含未知模型时返回 None（无法给出精确值）。"""
        total = self._subagent_total
        for run in self._runs:
            if run.cost_usd is None:
                return None
            total += run.cost_usd
        return total

    @property
    def runs(self) -> list[RunCost]:
        return list(self._runs)
