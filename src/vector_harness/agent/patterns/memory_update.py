"""任务结束后整理长期记忆：fork 一个子代理去读写记忆目录。

为什么不直接在主循环里写记忆：那样用户会看到一段莫名其妙的"记忆整理"
回合，主历史要多出一堆读写记录，成本也和任务本身混在一起。

这里用普通的独立循环，继承这一轮的历史（子代理要看得到发生了什么），
换成只作用于记忆目录的文件工具，跑完就丢。失败一律吞掉 —— 记忆整理
挂了不能影响用户真正做完的事。

触发条件故意设得高：整轮至少 10 次模型请求。跑测试、改 lint、提交代码
这类短任务根本不值得记。
"""

from __future__ import annotations

import copy
import logging
from dataclasses import dataclass, field
from pathlib import Path

from vector_harness.agent.core.loop import Loop
from vector_harness.agent.core.session import Session
from vector_harness.agent.tools.edit import EditFile
from vector_harness.agent.tools.glob import Glob
from vector_harness.agent.tools.grep import Grep
from vector_harness.agent.tools.read import ReadFile
from vector_harness.agent.tools.write import WriteFile
from vector_harness.agent.types import Message, Runnable, RunResult

_logger = logging.getLogger("vector_harness.memory")

MIN_ITERATIONS = 10
MAX_UPDATE_STEPS = 8
EVIDENCE_CHARS = 40_000

_UPDATE_SYSTEM = """\
## 记忆维护模式

上面的对话已经结束。现在只有一个任务：判断要不要往长期记忆里写东西。

**默认什么都不写。**

写入是有代价的：每写一条都会进入以后的上下文，写错了还会误导后续判断。
只有下面四类信号出现时才值得写：

1. **明确决策** —— 用户对技术、产品或流程做了会影响后续工作的决定
   （例如"以后都用 X，不用 Y"）。
2. **新的长期上下文** —— 用户交代了从代码里看不出来的项目背景、约束或目标
   （新的方向、部署目标、团队约定）。
3. **纠正旧认知** —— 用户指出了此前的误解，或你发现已有记忆是错的、过期的。
4. **明确偏好** —— 用户表达了希望助手怎样沟通、怎样写代码的个人或团队偏好。

四类都不占，就只回一句"无需更新记忆。"然后停下，不要调用任何工具。

## 不值得写的东西

- 跑测试、修 lint、格式化代码
- 提交、部署、发版
- 一次性问答、概念解释
- 任何没有留下决定或偏好的任务
- 已存在于记忆里、只是换个说法

## 能从代码里重新推导出来的一律不存

代码和 git 才是事实来源。复制它们写进记忆，过一阵就会悄悄过期，
到时候反而误导人。以下都不写：

- 代码结构、架构、文件路径、类名方法名、行号
- 刚写完或刚改完的某个功能的实现细节
- git 历史、变更日志、PR 内容、"改了什么"
- 调试过程、根因叙述、某个 bug 怎么修的
- 项目规则或文档里已有的内容
- 当前对话的临时进度和 TODO

如果这一轮的全部收获都落在上面，就什么都别写。四类信号确实命中但涉及代码时，
只记决定和理由，不记实现。

## 怎么写

记忆目录：{directory}

已有文件：
{listing}

规则：

- 一个主题一个文件，文件名用小写短横线英文（``testing-preferences.md``），
  第一个非空行是一句话摘要。
- 先读再写。已有文件用 ``read_file`` 看完再决定追加还是改写，不要把整份覆盖成新内容。
- 每条记录用 ``- YYYY-MM-DD: 内容`` 一行，只写结论和理由。
- 单个文件超过 8000 字节时，删掉最不重要的旧条目再写，不要无限增长。
- 没有任何可写内容时不要创建空文件。

改动完成后，用一句话说明写了哪些文件；没改动就说"无需更新记忆。"。
"""

_LISTING_LIMIT = 40


@dataclass
class MemoryUpdater:
    """内层跑完、且步数够多时，额外跑一次记忆整理。"""

    inner: Runnable
    loop: Loop
    directory: Path
    provider: object
    min_iterations: int = MIN_ITERATIONS
    max_steps: int = MAX_UPDATE_STEPS
    last_summary: str | None = field(default=None, init=False)

    async def run(self, user_text: str) -> RunResult:
        result = await self.inner.run(user_text)
        if result.status != "complete" or result.steps < self.min_iterations:
            return result
        self.last_summary = await self.update()
        return result

    async def update(self) -> str | None:
        """跑一次整理。任何异常都只记日志，返回 None。"""
        try:
            return await self._run()
        except Exception:
            _logger.warning("memory update failed (ignored)", exc_info=True)
            return None

    async def _run(self) -> str:
        directory = self.directory
        directory.mkdir(parents=True, exist_ok=True)
        tools = [
            ReadFile(directory),
            WriteFile(directory),
            EditFile(directory),
            Glob(directory),
            Grep(directory),
        ]
        session = Session.in_memory()
        for message in _evidence(self.loop.session.load()):
            session.append(copy.deepcopy(message))
        child = Loop(
            provider=self.provider,
            tools=tools,
            session=session,
            system=_system_prompt(directory),
            max_steps=self.max_steps,
            workdir=directory,
        )
        result = await child.run("按上面的说明处理，然后结束。")
        if result.status != "complete":
            _logger.info("memory update ended with %s", result.status)
            return ""
        return result.text.strip()


def _system_prompt(directory: Path) -> str:
    try:
        names = sorted(path.name for path in directory.glob("*.md"))
    except OSError:
        names = []
    if not names:
        listing = "(空，还没有记忆文件)"
    else:
        shown = names[:_LISTING_LIMIT]
        listing = "\n".join(f"- {name}" for name in shown)
        if len(names) > len(shown):
            listing += f"\n- …还有 {len(names) - len(shown)} 个"
    return _UPDATE_SYSTEM.format(directory=directory, listing=listing)


def _evidence(messages: list[Message], budget: int = EVIDENCE_CHARS) -> list[Message]:
    """取这一轮的证据：最后一条用户消息之后的全部历史，按字符预算从头部裁。

    整理记忆只需要这一轮发生了什么，更早的历史既贵又容易把旧话题翻出来。
    """
    start = 0
    for index in range(len(messages) - 1, -1, -1):
        if messages[index].role == "user":
            start = index
            break
    tail = messages[start:]
    total = sum(len(message.content) for message in tail)
    while len(tail) > 1 and total > budget:
        total -= len(tail[0].content)
        tail = tail[1:]
    return list(tail)


def attach_memory_update(
    loop: Loop,
    runner: Runnable,
    directory: Path,
    provider=None,
    *,
    min_iterations: int = MIN_ITERATIONS,
    max_steps: int = MAX_UPDATE_STEPS,
) -> MemoryUpdater:
    """在最外层套一次整理。已经装过时换掉旧的那层，不叠加。"""
    if isinstance(runner, MemoryUpdater):
        runner.directory = directory
        runner.min_iterations = min_iterations
        runner.max_steps = max_steps
        return runner
    return MemoryUpdater(
        inner=runner,
        loop=loop,
        directory=directory,
        provider=provider if provider is not None else loop.provider,
        min_iterations=min_iterations,
        max_steps=max_steps,
    )
