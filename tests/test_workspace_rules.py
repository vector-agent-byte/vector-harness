from __future__ import annotations

from pathlib import Path

from vector_harness.agent.core.workspace_rules import (
    SUB_PROJECT_SUMMARY_LINES,
    find_sub_projects,
    root_rules,
    sub_project_rules,
)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_root_rules_prefers_clackyrules(tmp_path: Path):
    _write(tmp_path / "CLAUDE.md", "claude rules")
    assert root_rules(tmp_path) == "(CLAUDE.md)\nclaude rules"
    _write(tmp_path / ".clackyrules", "clacky rules")
    assert root_rules(tmp_path) == "(.clackyrules)\nclacky rules"


def test_root_rules_truncates_long_files(tmp_path: Path):
    _write(tmp_path / ".clackyrules", "x" * 20_000)
    text = root_rules(tmp_path)
    assert text is not None
    assert len(text) < 8200
    assert "[truncated]" in text


def test_no_rules_anywhere(tmp_path: Path):
    assert root_rules(tmp_path) is None
    assert sub_project_rules(tmp_path) is None


def test_finds_sub_projects_by_rule_file(tmp_path: Path):
    _write(tmp_path / "frontend" / ".clackyrules", "use pnpm")
    _write(tmp_path / "backend" / "CLAUDE.md", "use uv")

    found = {relative.as_posix(): rule.name for relative, rule in find_sub_projects(tmp_path)}

    assert found == {"frontend": ".clackyrules", "backend": "CLAUDE.md"}


def test_sub_project_summary_keeps_only_leading_lines(tmp_path: Path):
    body = "\n".join(f"line{index}" for index in range(20))
    _write(tmp_path / "svc" / ".clackyrules", body)

    block = sub_project_rules(tmp_path)

    assert block is not None
    assert f"line{SUB_PROJECT_SUMMARY_LINES - 1}" in block
    assert f"line{SUB_PROJECT_SUMMARY_LINES}" not in block
    assert "先完整读它的规则文件" in block


def test_skips_vendor_directories(tmp_path: Path):
    _write(tmp_path / "node_modules" / "pkg" / ".clackyrules", "vendored")
    _write(tmp_path / ".git" / ".clackyrules", "vcs")
    _write(tmp_path / "app" / ".clackyrules", "real")

    found = [relative.as_posix() for relative, _ in find_sub_projects(tmp_path)]

    assert found == ["app"]


def test_deeper_nesting_is_found(tmp_path: Path):
    _write(tmp_path / "packages" / "ui" / ".clackyrules", "ui rules")

    found = [relative.as_posix() for relative, _ in find_sub_projects(tmp_path)]

    assert found == ["packages/ui"]


def test_stops_descending_once_a_sub_project_has_rules(tmp_path: Path):
    _write(tmp_path / "outer" / ".clackyrules", "outer rules")
    _write(tmp_path / "outer" / "inner" / ".clackyrules", "inner rules")

    found = [relative.as_posix() for relative, _ in find_sub_projects(tmp_path)]

    assert found == ["outer"]


def test_sub_project_cap(tmp_path: Path):
    for index in range(20):
        _write(tmp_path / f"p{index:02d}" / ".clackyrules", f"rules {index}")

    assert len(find_sub_projects(tmp_path)) <= 12
