"""按需注入长期记忆：每次请求前挑最多三个文件，追加在历史末尾。

老做法是把整份记忆塞进 system prompt。文件一多就爆上下文，而且改一行
记忆就等于改系统提示，prompt cache 整个失效。

这里改成：先给一个小模型看一份清单（最多 200 条，只有文件名和标题），
让它挑出与本次请求真正相关的几条，正文再作为一条 **user 消息追加到历史
末尾**。追加不动前缀，缓存照用；挑不中就不注入，成本从 O(全部) 降到
O(3 个文件)。

几条保守设定：

- 挑选失败（超时、返回非 JSON、模型崩了）一律当作"没有相关记忆"，
  这一轮照常跑完，绝不让召回拖垮真正的工作。
- 只认记忆目录里真实存在的文件名，模型编出来的名字一律丢掉。
- 超过 30 天的记忆附一句"请对照当前状态核实"。
- 同一条记忆在一个进程里只注入一次，避免每轮重复占上下文。
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from vector_harness.agent.core.loop import Loop
from vector_harness.agent.core.turn import collect_turn
from vector_harness.agent.types import Message, Role

_logger = logging.getLogger("vector_harness.memory")

MEMORY_INJECT_MAX_FILES = 3
MEMORY_INJECT_FILE_BYTES = 4096
MEMORY_INJECT_STALE_DAYS = 30
MEMORY_PICKER_LISTING_LIMIT = 200
MEMORY_PICKER_USER_CHARS = 2000
MEMORY_PICKER_PREV_REPLY_CHARS = 600
MEMORY_PICKER_TIMEOUT = 20.0

# 注入块的开头。既是给模型看的提示，也是"这条消息不是用户说的"的标记。
REMINDER_SENTINEL = "<!-- vector-memory-recall -->"

SELECTOR_SYSTEM = (
    "你负责从长期记忆清单里挑出与用户最新消息相关的文件。\n"
    "只有当这条记忆会改变助手的处理方式时才算相关（偏好、约定、项目事实、既往决定）。\n"
    "只是沾边的不要选。\n"
    '只回 JSON：{"files": ["<文件名>.md"]}，最多 3 个，名字必须来自清单。\n'
    '没有相关记忆时回 {"files": []}（打招呼、确认、闲聊都属于这种）。'
)

_FRONTMATTER = re.compile(r"\A---\n.*?\n---\n*", re.S)


def _strip_frontmatter(text: str) -> str:
    return _FRONTMATTER.sub("", text.replace("\r\n", "\n")).strip()


def _first_line(text: str) -> str:
    for line in text.splitlines():
        stripped = line.strip().lstrip("-*# ").strip()
        if stripped:
            return stripped[:120]
    return ""


@dataclass(frozen=True)
class MemoryEntry:
    """记忆目录里的一个文件。``summary`` 只给挑选器看，不进正文。"""

    name: str
    path: Path
    summary: str
    updated_at: float

    @property
    def age_days(self) -> int:
        return int((datetime.now().timestamp() - self.updated_at) // 86_400)


def list_memories(directory: Path, limit: int = MEMORY_PICKER_LISTING_LIMIT) -> list[MemoryEntry]:
    """按修改时间从新到旧列出记忆文件。目录不存在时返回空列表。"""
    entries: list[MemoryEntry] = []
    try:
        paths = sorted(directory.glob("*.md"))
    except OSError:
        return entries
    for path in paths:
        try:
            stat = path.stat()
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        entries.append(
            MemoryEntry(
                name=path.name,
                path=path,
                summary=_first_line(_strip_frontmatter(text)),
                updated_at=stat.st_mtime,
            )
        )
    entries.sort(key=lambda entry: (-entry.updated_at, entry.name))
    return entries[:limit]


def parse_selection(reply: str, known: set[str], limit: int = MEMORY_INJECT_MAX_FILES) -> list[str]:
    """从挑选器的回复里取出文件名。只留真实存在、且形状是裸文件名的那些。"""
    match = re.search(r"\{.*\}", reply or "", re.S)
    if match is None:
        return []
    try:
        data = json.loads(match.group(0))
    except ValueError:
        return []
    files = data.get("files") if isinstance(data, dict) else None
    if not isinstance(files, list):
        return []
    picked: list[str] = []
    for item in files:
        if not isinstance(item, str):
            continue
        name = item.strip()
        # 裸文件名：挡住模型编出的相对路径和目录穿越。
        if not name.endswith(".md") or Path(name).name != name:
            continue
        if name not in known or name in picked:
            continue
        picked.append(name)
        if len(picked) >= limit:
            break
    return picked


def render_reminder(entries: list[MemoryEntry]) -> str:
    """把选中的记忆拼成一条注入块。正文超长时按字节截断。"""
    parts = [
        REMINDER_SENTINEL,
        "<system-reminder>",
        "以下是自动召回的相关长期记忆。用得上的地方照做；用户当前的指令优先。",
        "",
    ]
    for entry in entries:
        try:
            body = _strip_frontmatter(entry.path.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        stamp = datetime.fromtimestamp(entry.updated_at).strftime("%Y-%m-%d")
        parts.append(f"## {entry.name}（更新于 {stamp}）")
        raw = body.encode("utf-8")
        if len(raw) > MEMORY_INJECT_FILE_BYTES:
            clipped = raw[:MEMORY_INJECT_FILE_BYTES].decode("utf-8", errors="ignore")
            parts.append(clipped + f"\n…（已截断，完整内容见 {entry.path}）")
        else:
            parts.append(body)
        if entry.age_days > MEMORY_INJECT_STALE_DAYS:
            parts.append(
                f"（这条记忆已有 {entry.age_days} 天，用之前先对照当前状态核实。）"
            )
        parts.append("")
    parts.append("</system-reminder>")
    return "\n".join(parts)


def _insert(messages: list[Message], index: int, text: str) -> list[Message]:
    """把召回块插在用户消息之后。

    插在固定位置而不是追加到末尾：多步之后末尾是工具结果，那个位置每步
    都不同，追加会让同一条记忆在历史里出现好几遍。插在用户消息后面，
    位置只由那条消息决定，重放多少次都是同一处。
    """
    if not text:
        return messages
    copy = list(messages)
    copy.insert(index + 1, Message(role=Role.USER, content=text))
    return copy


def _latest_user_index(messages: list[Message]) -> int | None:
    """最后一条真正出自用户的消息。注入块和工具结果都不算。"""
    for index in range(len(messages) - 1, -1, -1):
        message = messages[index]
        if message.role != Role.USER:
            continue
        if message.content.startswith(REMINDER_SENTINEL):
            continue
        return index
    return None


class MemoryInjector:
    """每次模型请求前召回相关记忆，追加在历史末尾。

    三个状态：``_seen`` 是这个实例注入过的文件（不重复注入），``_cache_key``
    / ``_cache_text`` 让同一条用户消息的多步之间复用同一次挑选结果 ——
    一步挑一次既浪费钱，也让每步看到不同的上下文。
    """

    def __init__(
        self,
        directory: Path,
        provider,
        *,
        max_files: int = MEMORY_INJECT_MAX_FILES,
        timeout: float = MEMORY_PICKER_TIMEOUT,
        exclude: frozenset[str] = frozenset(),
    ) -> None:
        self.directory = Path(directory)
        self.provider = provider
        self.max_files = max_files
        self.timeout = timeout
        self.exclude = exclude
        self._seen: set[str] = set()
        self._cache_key: tuple[int, str] | None = None
        self._cache_text = ""
        self.last_error: str | None = None

    def for_session(self, session) -> MemoryInjector:
        """子循环各用一份。父循环已经注入过的文件带过去，不重复注入。"""
        child = MemoryInjector(
            self.directory,
            self.provider,
            max_files=self.max_files,
            timeout=self.timeout,
            exclude=self.exclude,
        )
        child._seen = set(self._seen)
        return child

    async def apply(self, messages: list[Message]) -> list[Message]:
        index = _latest_user_index(messages)
        if index is None:
            return messages
        text = messages[index].content
        key = (index, text)
        if self._cache_key == key:
            return _insert(messages, index, self._cache_text)

        self._cache_key = key
        self._cache_text = ""
        if not text.strip():
            return messages

        available = [
            entry
            for entry in list_memories(self.directory)
            if entry.name not in self._seen and entry.name not in self.exclude
        ]
        if not available:
            return messages

        try:
            picked = await asyncio.wait_for(
                self._pick(text, messages, index, available), timeout=self.timeout
            )
        except asyncio.TimeoutError:
            self.last_error = "picker timed out"
            _logger.warning("memory picker timed out after %.1fs", self.timeout)
            return messages
        except Exception:
            self.last_error = "picker failed"
            _logger.warning("memory picker failed (ignored)", exc_info=True)
            return messages

        if not picked:
            return messages
        chosen = [entry for entry in available if entry.name in picked]
        self._seen.update(entry.name for entry in chosen)
        self._cache_text = render_reminder(chosen)
        return _insert(messages, index, self._cache_text)

    async def _pick(
        self, text: str, messages: list[Message], index: int, available: list[MemoryEntry]
    ) -> list[str]:
        listing = "\n".join(f"- {entry.name}: {entry.summary}" for entry in available)
        prompt = (
            f"记忆清单：\n{listing}\n\n"
            f"助手上一条回复（节选）：\n{_previous_reply(messages, index)}\n\n"
            f"用户消息：\n{text[:MEMORY_PICKER_USER_CHARS]}"
        )
        turn = await collect_turn(
            self.provider,
            system=SELECTOR_SYSTEM,
            messages=[Message(role=Role.USER, content=prompt)],
            tools=[],
            on_event=None,
        )
        return parse_selection(turn.text, {entry.name for entry in available}, self.max_files)


def _previous_reply(messages: list[Message], index: int) -> str:
    for position in range(index - 1, -1, -1):
        message = messages[position]
        if message.role != Role.ASSISTANT or not message.content.strip():
            continue
        text = message.content.strip()
        if len(text) <= MEMORY_PICKER_PREV_REPLY_CHARS:
            return text
        # 长回复开头是结论、结尾是用户正在回答的问题，两头都留。
        half = MEMORY_PICKER_PREV_REPLY_CHARS // 2
        return f"{text[:half]}\n...\n{text[-half:]}"
    return "(无)"


def attach_memory_injection(
    loop: Loop, directory: Path, provider=None, *, exclude: frozenset[str] = frozenset()
) -> MemoryInjector:
    """把召回接到上下文变换上。目录不存在时仍然挂上，只是永远召回不到东西。

    重复装配不叠加：已经有召回器时，就地换掉目录和 provider 返回它。
    ``exclude`` 里的文件名永不注入 —— 单文件记忆已经全文进了系统提示，
    再从目录里召回一份就是重复。
    """
    for transform in loop.context_transforms or []:
        if isinstance(transform, MemoryInjector):
            transform.directory = Path(directory)
            transform.exclude = exclude
            if provider is not None:
                transform.provider = provider
            return transform
    injector = MemoryInjector(
        directory, provider if provider is not None else loop.provider, exclude=exclude
    )
    loop.context_transforms.append(injector)
    return injector
