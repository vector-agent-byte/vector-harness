from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

import pytest

from vector_harness.agent.patterns.skills import (
    MAX_CONTEXT_SKILLS,
    PROCEED_MESSAGE,
    Skills,
    parse_skill_command,
)


@pytest.fixture(scope="module", autouse=True)
def _unload_patterns_after_module():
    yield
    for name in list(sys.modules):
        if name == "vector_harness.agent.patterns" or name.startswith(
            "vector_harness.agent.patterns."
        ):
            del sys.modules[name]


def run(coro):
    return asyncio.run(coro)


def _write_skill_tree(root: Path) -> Path:
    alpha_dir = root / "alpha"
    alpha_dir.mkdir()
    (alpha_dir / "SKILL.md").write_text(
        "---\nname: alpha\ndescription: first skill\n---\nALPHA_BODY\n",
        encoding="utf-8",
    )
    (root / "beta.md").write_text(
        "---\nname: beta\ndescription: second skill\n---\nBETA_BODY\n",
        encoding="utf-8",
    )
    return root


def test_index_lists_every_installed_skill(tmp_path: Path) -> None:
    index = Skills(_write_skill_tree(tmp_path)).index_prompt()
    assert index.startswith("可用技能：")
    assert "- alpha: first skill" in index
    assert "- beta: second skill" in index


def test_read_skill_returns_body_without_frontmatter(tmp_path: Path) -> None:
    tool = Skills(_write_skill_tree(tmp_path)).read_tool()
    result = run(tool.execute({"name": "alpha"}))
    assert "ALPHA_BODY" in result
    assert "first skill" not in result
    assert tool.name == "read_skill"


def test_unknown_skill_returns_error(tmp_path: Path) -> None:
    tool = Skills(_write_skill_tree(tmp_path)).read_tool()
    result = run(tool.execute({"name": "missing"}))
    assert result.startswith("Error: Unknown skill: missing")
    # 完全不像的名字就不要乱推荐，否则模型会去调用一个不存在的近似名。
    assert "你是不是想用" not in result


def test_unknown_skill_suggests_a_near_miss(tmp_path: Path) -> None:
    tool = Skills(_write_skill_tree(tmp_path)).read_tool()
    result = run(tool.execute({"name": "alph"}))
    assert "你是不是想用：alpha" in result


def test_multiple_selected_skills_filter_both_index_and_read_tool(tmp_path: Path) -> None:
    root = _write_skill_tree(tmp_path)
    (root / "gamma.md").write_text("---\nname: gamma\ndescription: third skill\n---\nGAMMA_BODY\n", encoding="utf-8")
    skills = Skills(root, only=["alpha", "beta"])
    assert "alpha" in skills.index_prompt()
    assert "beta" in skills.index_prompt()
    assert "gamma" not in skills.index_prompt()
    assert "ALPHA_BODY" in run(skills.read_tool().execute({"name": "alpha"}))
    assert "BETA_BODY" in run(skills.read_tool().execute({"name": "beta"}))
    assert run(skills.read_tool().execute({"name": "gamma"})).startswith("Error: Unknown skill: gamma")
    assert len(skills.catalog()) == 3
    assert Skills(root, only=[]).index_prompt() == ""


def test_missing_directory_index_is_empty(tmp_path: Path) -> None:
    skills = Skills(tmp_path / "does-not-exist")
    assert skills.index_prompt() == ""


def test_recently_used_skill_ranks_first(tmp_path: Path) -> None:
    root = _write_skill_tree(tmp_path)
    _touch(root, 1000)
    _touch(root / "alpha", 5000)

    index = Skills(root).index_prompt()

    assert index.splitlines()[1] == "- alpha: first skill"


def test_reading_a_skill_bumps_it_to_the_front(tmp_path: Path) -> None:
    root = _write_skill_tree(tmp_path)
    _touch(root / "alpha", 1000)
    _touch(root, 5000)                       # beta 所在的根目录更新，原本排第一

    skills = Skills(root)
    assert skills.index_prompt().splitlines()[1].startswith("- beta")

    run(skills.read_tool().execute({"name": "alpha"}))

    assert skills.index_prompt().splitlines()[1].startswith("- alpha")


def test_index_is_capped_and_says_how_many_were_hidden(tmp_path: Path) -> None:
    for index in range(MAX_CONTEXT_SKILLS + 5):
        (tmp_path / f"s{index:02d}.md").write_text(
            f"---\nname: s{index:02d}\ndescription: d\n---\nbody\n", encoding="utf-8"
        )

    prompt = Skills(tmp_path).index_prompt()

    listed = [line for line in prompt.splitlines() if line.startswith("- ")]
    assert len(listed) == MAX_CONTEXT_SKILLS
    assert "另有 5 个技能未列出" in prompt


def test_injection_returns_an_assistant_then_user_pair(tmp_path: Path) -> None:
    messages = Skills(_write_skill_tree(tmp_path)).injection("alpha")

    assert [message.role for message in messages] == ["assistant", "user"]
    assert "ALPHA_BODY" in messages[0].content
    assert messages[1].content == PROCEED_MESSAGE


def test_injection_carries_the_arguments(tmp_path: Path) -> None:
    messages = Skills(_write_skill_tree(tmp_path)).injection("alpha", "把报告写到 out.md")

    assert messages[1].content == f"{PROCEED_MESSAGE}\n\n任务：把报告写到 out.md"


def test_injection_of_unknown_skill_is_none(tmp_path: Path) -> None:
    assert Skills(_write_skill_tree(tmp_path)).injection("nope") is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("/alpha", ("alpha", "")),
        ("/alpha 做点什么", ("alpha", "做点什么")),
        ("/alpha\n多行参数", ("alpha", "多行参数")),
        ("/guizang-ppt:create x", ("guizang-ppt:create", "x")),
        ("/", None),
        ("//x", None),
        ("/*.py", None),
        ("/ leading", None),
        ("/Users/alice/foo.md", None),
        ("/tmp/bar/", None),
        ("不是命令", None),
    ],
)
def test_parse_skill_command(text: str, expected) -> None:
    assert parse_skill_command(text) == expected


def test_path_like_input_is_not_a_skill_command() -> None:
    """绝对路径不能被当成技能名 —— 否则每次粘贴路径都多一次无效查找。"""
    assert parse_skill_command("/etc/passwd 的内容") is None
    assert parse_skill_command("/commit") == ("commit", "")


def _touch(directory: Path, stamp: float) -> None:
    os.utime(directory, (stamp, stamp))
