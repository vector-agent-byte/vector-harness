"""空闲压缩定时器——在 agent run 结束后 266 秒触发后台压缩。

266 秒刻意低于 5 分钟 prompt cache TTL：
压缩调用本身能命中现有 prefix cache，省去重建 cache 的费用。

用法（由 assembly.py 的 attach_idle_compression 管理）：
  timer = IdleCompressionTimer(on_compress=async_compress_fn)
  timer.start()   # 每次 run 结束后调用
  timer.cancel()  # 新用户输入到来时调用
"""
from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable, Coroutine
from dataclasses import dataclass, field
from typing import Any

from vector_harness.agent.core.loop import Loop
from vector_harness.agent.types import Runnable, RunResult

IDLE_DELAY = 266  # seconds


@dataclass
class IdleCompressionTimer:
    """在 IDLE_DELAY 秒空闲后异步触发 on_compress()。"""

    on_compress: Callable[[], Coroutine[Any, Any, bool]]
    _timer: threading.Timer | None = field(default=None, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def start(self) -> None:
        """每次 run 结束后调用：重置计时。"""
        self.cancel()
        with self._lock:
            t = threading.Timer(IDLE_DELAY, self._fire)
            t.daemon = True
            t.start()
            self._timer = t

    def cancel(self) -> None:
        """新用户输入到来时调用：取消计时。"""
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None

    def _fire(self) -> None:
        try:
            asyncio.run(self.on_compress())
        except Exception:
            pass


class IdleCompressRunner:
    """包一层 runner，在 run() 前 cancel 计时、run() 后 start 计时。

    外观上等同于 Runnable：有 loop 属性，有 run()。
    """

    def __init__(self, inner: Runnable, timer: IdleCompressionTimer) -> None:
        self.inner = inner
        self.timer = timer

    @property
    def loop(self) -> Loop:
        return self.inner.loop  # type: ignore[return-value]

    async def run(self, user_text: str) -> RunResult:
        self.timer.cancel()
        try:
            return await self.inner.run(user_text)
        finally:
            self.timer.start()


def attach_idle_compression(
    loop: Loop,
    runner: Runnable,
    *,
    max_chars: int,
    keep_last: int,
) -> IdleCompressRunner:
    """把 InsertThenCompress + IdleCompressionTimer 装到 runner 上。

    返回包裹后的 runner（调用方应替换原 runner）。
    """
    from vector_harness.agent.patterns.compact import InsertThenCompress

    compressor = InsertThenCompress(max_chars=max_chars, keep_last=keep_last)

    async def _compress() -> bool:
        return await compressor.apply(loop)

    timer = IdleCompressionTimer(on_compress=_compress)
    return IdleCompressRunner(inner=runner, timer=timer)
