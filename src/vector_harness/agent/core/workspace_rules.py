"""发现工作目录里的项目规则文件。

根目录的规则整份注入。子目录里的子工程各有自己的约定（monorepo 里前端用
pnpm、后端用 uv），根规则一般写不到那么细。子工程的规则只注入摘要，
并明确要求模型"动手前先完整读一遍"，这样既不放弃规则，也不让 token 翻倍。
"""

from __future__ import annotations

from pathlib import Path

# 优先顺序：越靠前越是这套框架自己的约定。
RULES_FILENAMES = (".clackyrules", "AGENTS.md", ".cursorrules", "CLAUDE.md")

MAX_ROOT_CHARS = 8000
SUB_PROJECT_SUMMARY_LINES = 5
MAX_SUB_PROJECTS = 12

# 子工程扫描到这个深度就停。再深下去开销和噪音都不值得。
_MAX_DEPTH = 3
_SKIP_DIRS = frozenset({
    ".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", "venv",
    ".mypy_cache", ".pytest_cache", ".ruff_cache", "dist", "build", "target",
    ".idea", ".vscode", "vendor", ".next", ".turbo", ".vector",
})


def _read(path: Path) -> str | None:
    try:
        text = path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None
    return text or None


def _rule_file_in(directory: Path) -> Path | None:
    """目录里第一个存在的规则文件。"""
    for name in RULES_FILENAMES:
        candidate = directory / name
        if candidate.is_file():
            return candidate
    return None


def find_sub_projects(workspace: Path) -> list[tuple[Path, Path]]:
    """找出带自己规则文件的子目录，返回 (目录, 规则文件)。不含根目录。"""
    found: list[tuple[Path, Path]] = []
    try:
        root = workspace.resolve()
    except OSError:
        return found

    def walk(directory: Path, depth: int) -> None:
        if len(found) >= MAX_SUB_PROJECTS or depth > _MAX_DEPTH:
            return
        try:
            entries = sorted(directory.iterdir())
        except OSError:
            return
        for entry in entries:
            if len(found) >= MAX_SUB_PROJECTS:
                return
            if not entry.is_dir() or entry.name in _SKIP_DIRS or entry.name.startswith("."):
                # 隐藏目录整体跳过；.clackyrules 本身是文件，不受影响。
                continue
            rule = _rule_file_in(entry)
            if rule is not None:
                found.append((entry.relative_to(root), rule))
                # 子工程内部不再往下找：已经有一份规则了就够。
                continue
            walk(entry, depth + 1)

    walk(root, 0)
    return found


def _summarise(text: str, lines: int = SUB_PROJECT_SUMMARY_LINES) -> str:
    kept = [line.rstrip() for line in text.splitlines() if line.strip()][:lines]
    return "\n".join(kept)


def root_rules(workspace: Path) -> str | None:
    """根目录规则，整份返回（超长截断）。"""
    path = _rule_file_in(workspace)
    if path is None:
        return None
    text = _read(path)
    if text is None:
        return None
    if len(text) > MAX_ROOT_CHARS:
        text = text[:MAX_ROOT_CHARS] + "\n… [truncated]"
    return f"({path.name})\n{text}"


def sub_project_rules(workspace: Path) -> str | None:
    """子工程规则摘要块。没有子工程时返回 None。"""
    projects = find_sub_projects(workspace)
    if not projects:
        return None
    blocks: list[str] = []
    for relative, rule in projects:
        text = _read(rule)
        if text is None:
            continue
        summary = _summarise(text)
        if not summary:
            continue
        blocks.append(f"### {relative.as_posix()}/{rule.name}\n{summary}")
    if not blocks:
        return None
    header = (
        "以下子工程各自有规则文件，这里只列了前几行。"
        "在某个子工程里读写文件之前，先完整读它的规则文件再动手。"
    )
    return header + "\n\n" + "\n\n".join(blocks)
