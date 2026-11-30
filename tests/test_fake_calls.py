from __future__ import annotations

from vector_harness.agent.core.fake_calls import CORRECTION_MESSAGE, looks_fake

NAMES = {"read_file", "shell", "edit_file"}


def test_plain_text_is_not_fake():
    assert not looks_fake("我把文件读了一遍，内容如下：", NAMES)


def test_invoke_tag_is_fake():
    text = '<invoke name="shell">{"command": "ls"}</invoke>'
    assert looks_fake(text, NAMES)


def test_function_calls_block_is_fake():
    assert looks_fake("<function_calls>\n<invoke name=\"read_file\"></invoke>\n</function_calls>", NAMES)


def test_tool_use_tag_is_fake():
    assert looks_fake('<tool_use id="t1" name="shell">', NAMES)


def test_fenced_code_example_is_not_fake():
    text = "工具调用格式长这样：\n```\n<invoke name=\"shell\"></invoke>\n```\n看懂了吗？"
    assert not looks_fake(text, NAMES)


def test_real_tool_call_suppresses_detection():
    text = '<invoke name="shell"></invoke>'
    assert not looks_fake(text, NAMES, tool_call_count=1)


def test_closing_tag_alone_needs_a_tool_name():
    assert not looks_fake("这句话里的 </invoke> 是标签示例", NAMES)
    assert looks_fake("我要调用 shell 然后 </invoke>", NAMES)


def test_empty_text():
    assert not looks_fake("", NAMES)
    assert not looks_fake("   \n  ", NAMES)


def test_correction_message_mentions_channel():
    assert "工具调用通道" in CORRECTION_MESSAGE
    assert "<invoke>" in CORRECTION_MESSAGE
