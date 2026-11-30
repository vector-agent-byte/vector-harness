from __future__ import annotations

import pytest

from vector_harness.agent.core.tool_names import (
    TOOL_ALIASES,
    canonical_or_self,
    resolve,
    sanitize_name,
)

KNOWN = {
    "read_file",
    "edit_file",
    "write_file",
    "shell",
    "glob",
    "grep",
    "ask_user",
    "update_todos",
    "web_fetch",
    "web_search",
    "delegate",
}


def test_exact_match_wins():
    assert resolve("read_file", KNOWN) == "read_file"


def test_case_insensitive():
    assert resolve("Read_File", KNOWN) == "read_file"
    assert resolve("SHELL", KNOWN) == "shell"


def test_alias_resolves():
    assert resolve("bash", KNOWN) == "shell"
    assert resolve("read", KNOWN) == "read_file"
    assert resolve("str_replace", KNOWN) == "edit_file"
    assert resolve("spawn_agent", KNOWN) == "delegate"


def test_hyphen_and_space_normalized():
    assert resolve("read-file", KNOWN) == "read_file"
    assert resolve("read file", KNOWN) == "read_file"
    assert resolve("edit-file", KNOWN) == "edit_file"


def test_unknown_returns_none():
    assert resolve("totally_made_up", KNOWN) is None
    assert resolve("", KNOWN) is None
    assert resolve("x", set()) is None


def test_sanitize_strips_template_residue():
    assert sanitize_name("<|im_end|>shell") == "shell"
    assert sanitize_name("  read_file  ") == "read_file"
    assert sanitize_name("shell;rm") == "shell"
    assert sanitize_name("") == ""


def test_sanitize_then_resolve():
    assert resolve("<|im_end|>bash", KNOWN) == "shell"


def test_real_tool_beats_alias():
    """别名 ``plan`` 指向 update_todos，但真有叫 plan 的工具时应命真工具。"""
    known = {"plan", "update_todos"}
    assert resolve("plan", known) == "plan"


def test_canonical_or_self_keeps_unknown():
    assert canonical_or_self("bash", KNOWN) == "shell"
    assert canonical_or_self("nope", KNOWN) == "nope"


def test_alias_targets_exist_or_are_documented():
    """别名表的值必须是一个合理的工具名，防止拼写错误静默失效。"""
    plausible = KNOWN | {"remember", "read_skill", "submit_verdict", "read_session_history", "trash"}
    missing = {target for target in TOOL_ALIASES.values() if target not in plausible}
    assert not missing, f"aliases point at unexpected tools: {sorted(missing)}"


@pytest.mark.parametrize("model_name,expected", [
    ("Read", "read_file"),
    ("write", "write_file"),
    ("run_command", "shell"),
    ("ls", "glob"),
    ("google", "web_search"),
    ("todo_write", "update_todos"),
])
def test_common_model_hallucinations(model_name, expected):
    assert resolve(model_name, KNOWN) == expected
