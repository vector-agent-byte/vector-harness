"""目标驱动的多轮执行循环。

Reflect 判"这次回复质量够不够"；Goal 判"用户的目标是否已经达到"。
适合多轮长任务 —— "把测试跑到全绿"、"把这个 bug 修完" 这类要求多轮才能完成的目标。

每轮结束 judge 判定 ``{"verdict": "done"|"continue"}`。
解析失败按 fail-open：视为"continue"并记一次失败，连续 3 次失败自动暂停以防止
无限消耗预算。continue 时注入续跑提示，要求模型给出下一个具体动作。
"""

from __future__ import annotations

import logging

from vector_harness.agent.core.turn import collect_turn
from vector_harness.agent.types import Message, ProviderError, Role, RunResult

_logger = logging.getLogger("vector_harness.goal")

DEFAULT_MAX_TURNS = 20
JUDGE_MAX_FAILURES = 3

_JUDGE_SYSTEM = (
    "你是任务完成度评估官，只判断、不执行。请用中文。\n"
    "对照用户的初始目标和当前进展，调用 submit_verdict 交回结论。\n"
    "done：用户明确的目标已全部达成，或助手明确表示完成 / 阻塞无法继续。\n"
    "continue：目标尚未达成，仍有可推进的具体步骤。\n"
    "疑惑时偏向 done —— 避免无意义的重复。"
)

_CONTINUE_PROMPT = (
    "[系统] 目标尚未达成。请给出下一个**具体动作**，"
    "或明确声明完成 / 阻塞原因后停下。不要重复上一轮的步骤。"
)

_JUDGE_PREVIEW_CHARS = 2000


class _SubmitVerdictTool:
    """judge 用来交回目标达成判定的工具。"""

    name = "submit_verdict"
    description = "交回目标达成判定。"
    parameters = {
        "type": "object",
        "properties": {
            "verdict": {
                "type": "string",
                "enum": ["done", "continue"],
                "description": "done 表示目标已达成或确认无法推进；continue 表示仍需继续",
            },
            "reason": {
                "type": "string",
                "description": "判定理由，一两句话",
            },
        },
        "required": ["verdict", "reason"],
    }

    async def execute(self, arguments: dict) -> str:
        return "已记录判定"


def _extract_verdict(turn) -> str | None:
    """从 turn.tool_calls 里取 submit_verdict 的 verdict，失败返回 None。"""
    for call in turn.tool_calls:
        if call.name != "submit_verdict":
            continue
        v = call.arguments.get("verdict")
        if v in ("done", "continue"):
            return v
    return None


def _judge_context(messages: list[Message]) -> Message:
    """给 judge 的精简上下文：初始目标 + 最新助手回复。"""
    goal = next(
        (
            m.content
            for m in messages
            if m.role == Role.USER and not m.content.startswith("[系统]")
        ),
        "",
    )
    progress = next(
        (
            m.content
            for m in reversed(messages)
            if m.role == Role.ASSISTANT and m.content and not m.tool_calls
        ),
        "",
    )
    if len(progress) > _JUDGE_PREVIEW_CHARS:
        half = _JUDGE_PREVIEW_CHARS // 2
        progress = f"{progress[:half]}\n...\n{progress[-half:]}"
    content = (
        f"【初始目标】\n{goal}\n\n"
        f"【当前进展（最新回复节选）】\n{progress or '(无文本回复)'}"
    )
    return Message(role=Role.USER, content=content)


class GoalLoop:
    """每轮结束用 judge 判定目标是否达成，未达成时注入续跑提示继续执行。

    ``loop`` 属性指向工具循环，让 ``apply_patterns`` 的 ``_rewrap`` 识别。
    """

    def __init__(self, inner, *, max_turns: int = DEFAULT_MAX_TURNS) -> None:
        self.inner = inner
        self.max_turns = max_turns
        self.loop = getattr(inner, "loop", inner)

    async def run(self, user_text: str) -> RunResult:
        total_steps = 0
        consecutive_failures = 0

        result = await self.inner.run(user_text)
        total_steps += result.steps

        for _ in range(self.max_turns - 1):
            if result.status != "complete":
                break

            verdict = await self._judge()

            if verdict is None:
                consecutive_failures += 1
                _logger.warning(
                    "goal judge parse failure (%d/%d)",
                    consecutive_failures,
                    JUDGE_MAX_FAILURES,
                )
                if consecutive_failures >= JUDGE_MAX_FAILURES:
                    _logger.warning(
                        "goal judge failed %d times in a row; stopping to prevent runaway",
                        consecutive_failures,
                    )
                    break
            else:
                consecutive_failures = 0
                if verdict == "done":
                    break

            result = await self.inner.run(_CONTINUE_PROMPT)
            total_steps += result.steps

        return RunResult(
            status=result.status,
            text=result.text,
            steps=total_steps,
            session_path=self.loop.session.path,
        )

    async def _judge(self) -> str | None:
        """Ask the judge. Returns ``"done"`` | ``"continue"`` | ``None`` on failure."""
        messages = list(self.loop.session.load())
        try:
            turn = await collect_turn(
                self.loop.provider,
                system=_JUDGE_SYSTEM,
                messages=[_judge_context(messages)],
                tools=[_SubmitVerdictTool()],
                on_event=self.loop.on_event,
            )
        except ProviderError as exc:
            _logger.warning("goal judge provider error: %s", exc)
            return None

        verdict = _extract_verdict(turn)
        if verdict is None:
            _logger.warning(
                "goal judge did not call submit_verdict (text=%r…)", turn.text[:80]
            )
        return verdict
