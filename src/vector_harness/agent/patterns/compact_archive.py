"""把被压缩掉的历史归档为 chunk MD 文件。

每次压缩成功后调用 ``archive_chunk``。正常阈值压缩建新文件；idle / overflow
压缩并入上一个 chunk，不再新建 —— 这两种情况发生在同一个任务之内，本质上
是同一块历史被再次折叠，新建一个新文件只会让浏览更割裂。

归档不阻塞主流程：失败只记警告，不影响会话。
"""

from __future__ import annotations

import logging
import textwrap
from datetime import datetime, timezone
from pathlib import Path

from vector_harness.agent.core.session import Session
from vector_harness.agent.patterns.compact_state import Summary

_logger = logging.getLogger("vector_harness.compact")

_FRONTMATTER_FIELD_ORDER = (
    "session_id",
    "chunk",
    "compression_level",
    "archived_at",
    "message_count",
    "topics",
)


def _topics(summary: Summary, max_items: int = 5) -> str:
    """Goal 和 decisions 拼出一行话题标签。"""
    items = [item.strip() for item in (summary.goal + summary.decisions) if item.strip()]
    # Keep first max_items and trim each to 60 chars
    seen: list[str] = []
    for item in items:
        short = item[:60].rstrip()
        if short not in seen:
            seen.append(short)
        if len(seen) >= max_items:
            break
    return "; ".join(seen) if seen else "(无)"


def _render_body(summary: Summary) -> str:
    """把 Summary 渲染成可读的 Markdown 段落。"""
    sections = [
        ("目标", summary.goal),
        ("约束", summary.constraints),
        ("决策", summary.decisions),
        ("已完成", summary.completed),
        ("未完成", summary.remaining),
        ("验证", summary.verification),
        ("引用", summary.references),
    ]
    parts: list[str] = []
    for title, items in sections:
        lines = [item for item in items if item.strip()]
        if not lines:
            continue
        parts.append(f"### {title}")
        for line in lines:
            parts.append(textwrap.fill(f"- {line}", width=100, subsequent_indent="  "))
        parts.append("")
    return "\n".join(parts).strip()


def _existing_chunks(session_dir: Path) -> list[Path]:
    """已有的 chunk 文件，按编号从小到大排序。"""
    try:
        return sorted(session_dir.glob("chunk-*.md"))
    except OSError:
        return []


def archive_chunk(
    session: Session,
    message_count: int,
    summary: Summary,
    *,
    compression_level: int = 1,
) -> Path | None:
    """归档压缩内容到 chunk MD。失败只记日志，返回 None。

    ``compression_level``
      1 — 正常阈值压缩，建新文件。
      2 — idle / overflow 标准压缩，并入上一个 chunk。
      3 — 溢出激进压缩，并入上一个 chunk。
    """
    if session is None or session.path is None:
        return None
    try:
        return _write(session, message_count, summary, compression_level=compression_level)
    except Exception:
        _logger.warning("chunk archive failed (ignored)", exc_info=True)
        return None


def _write(
    session: Session,
    message_count: int,
    summary: Summary,
    *,
    compression_level: int,
) -> Path:
    session_dir = session.path.parent
    session_dir.mkdir(parents=True, exist_ok=True)
    existing = _existing_chunks(session_dir)

    # idle / overflow: append to last chunk instead of creating a new one
    if compression_level > 1 and existing:
        chunk_path = existing[-1]
        body = _render_body(summary)
        with chunk_path.open("a", encoding="utf-8") as fh:
            fh.write(f"\n\n---\n\n*(追加 — compression_level={compression_level}，{message_count} 条消息)*\n\n{body}")
        return chunk_path

    # New chunk file
    chunk_num = len(existing) + 1
    chunk_path = session_dir / f"chunk-{chunk_num:03d}.md"
    session_id = session.path.stem
    archived_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    topics = _topics(summary)

    lines = [
        "---",
        f"session_id: {session_id}",
        f"chunk: {chunk_num}",
        f"compression_level: {compression_level}",
        f"archived_at: {archived_at}",
        f"message_count: {message_count}",
        f"topics: {topics}",
        "---",
        "",
        _render_body(summary),
    ]
    chunk_path.write_text("\n".join(lines), encoding="utf-8")
    return chunk_path
