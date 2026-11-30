"""把模型吐出来的工具名对回真实工具名。

模型经常把工具名写错：换模型后叫法变了（``Read`` / ``read`` / ``file_reader``），
或者往名字里塞进控制符。这里的解析分四级降级，命中一个就用：

1. 精确匹配
2. 大小写不敏感
3. 别名表
4. 归一化后模糊匹配（连字符、空格、下划线视为同一个）

真正的工具名总是优先。别名表里跟真实工具重名的条目在解析时被忽略，
所以新增工具不会因为撞上别名而失效。

只依赖标准库，``dispatch`` 和 ``loop`` 都可以导入。
"""

from __future__ import annotations

import re

# 模型常见的错误叫法 → 真实工具名。真实工具重名时这张表里的条目自动失效。
TOOL_ALIASES: dict[str, str] = {
    # 读文件
    "read": "read_file",
    "readfile": "read_file",
    "file_read": "read_file",
    "file_reader": "read_file",
    "cat": "read_file",
    "view": "read_file",
    "view_file": "read_file",
    "open_file": "read_file",
    "show_file": "read_file",
    "load_file": "read_file",
    # 改文件
    "edit": "edit_file",
    "file_edit": "edit_file",
    "replace": "edit_file",
    "str_replace": "edit_file",
    "str_replace_editor": "edit_file",
    "patch": "edit_file",
    "apply_patch": "edit_file",
    "modify_file": "edit_file",
    "update_file": "edit_file",
    # 写文件
    "write": "write_file",
    "file_write": "write_file",
    "create_file": "write_file",
    "save_file": "write_file",
    "new_file": "write_file",
    # 命令
    "bash": "shell",
    "sh": "shell",
    "exec": "shell",
    "run": "shell",
    "run_command": "shell",
    "execute": "shell",
    "execute_command": "shell",
    "terminal": "shell",
    "cmd": "shell",
    "powershell": "shell",
    "console": "shell",
    # 找文件
    "find": "glob",
    "find_files": "glob",
    "list_files": "glob",
    "ls": "glob",
    "list_dir": "glob",
    "search_files": "glob",
    "file_search": "glob",
    "find_file": "glob",
    # 找内容
    "search": "grep",
    "rg": "grep",
    "ripgrep": "grep",
    "search_content": "grep",
    "search_in_files": "grep",
    "find_in_files": "grep",
    "grep_search": "grep",
    # 问用户
    "ask": "ask_user",
    "question": "ask_user",
    "clarify": "ask_user",
    "ask_question": "ask_user",
    "prompt_user": "ask_user",
    "ask_human": "ask_user",
    # 任务清单
    "todo": "update_todos",
    "todos": "update_todos",
    "todo_write": "update_todos",
    "write_todos": "update_todos",
    "todowrite": "update_todos",
    "task_list": "update_todos",
    "plan": "update_todos",
    # 取网页
    "fetch": "web_fetch",
    "http_get": "web_fetch",
    "get_url": "web_fetch",
    "browse": "web_fetch",
    "read_url": "web_fetch",
    # 搜网页
    "search_web": "web_search",
    "websearch": "web_search",
    "google": "web_search",
    "internet_search": "web_search",
    # 技能
    "skill": "read_skill",
    "load_skill": "read_skill",
    "use_skill": "read_skill",
    # 记忆
    "memory_save": "remember",
    "save_memory": "remember",
    "memorize": "remember",
    # 子代理
    "spawn": "delegate",
    "spawn_agent": "delegate",
    "subagent": "delegate",
    "dispatch_agent": "delegate",
    "task": "delegate",
    # 审查
    "verdict": "submit_verdict",
    # 历史
    "session_history": "read_session_history",
    "history": "read_session_history",
    # 删除
    "delete": "trash",
    "remove": "trash",
    "rm": "trash",
    "trash_manager": "trash",
}

_TEMPLATE_RESIDUE = re.compile(r"<\|[^|]*\|>")
_SEPARATORS = re.compile(r"[,;|]")


def sanitize_name(name: str) -> str:
    """去掉模型塞进工具名里的控制符和分隔符。

    模板残留（``<|im_end|>read_file``）整段删掉，真实名字在它后面；
    逗号、分号、管道视为分隔符，只取第一段。
    空格保留，交给 ``resolve`` 的归一化匹配处理。
    """
    if not isinstance(name, str):
        return ""
    cleaned = _TEMPLATE_RESIDUE.sub("", name).strip()
    cleaned = _SEPARATORS.split(cleaned, maxsplit=1)[0]
    return cleaned.strip()


def _normalize(name: str) -> str:
    """压成只含小写字母和数字的形式，用来做模糊比较。"""
    return re.sub(r"[^a-z0-9]", "", name.lower())


def resolve(name: str, known: set[str] | frozenset[str]) -> str | None:
    """把 ``name`` 对回 ``known`` 里的真实工具名。对不上返回 ``None``。

    先精确，再大小写不敏感，再别名，最后归一化模糊匹配。
    真实工具名始终优先于别名。
    """
    if not known:
        return None
    if name in known:
        return name

    cleaned = sanitize_name(name)
    if cleaned and cleaned in known:
        return cleaned

    lowered = {tool.lower(): tool for tool in known}
    probe = cleaned or name
    if probe.lower() in lowered:
        return lowered[probe.lower()]

    alias = TOOL_ALIASES.get(probe.lower())
    if alias is not None and alias in known:
        return alias

    normalized = {_normalize(tool): tool for tool in known}
    target = _normalize(probe)
    if target in normalized:
        return normalized[target]
    return None


def canonical_or_self(name: str, known: set[str] | frozenset[str]) -> str:
    """解析成功返回真实工具名，失败原样返回，方便写进失败消息。"""
    resolved = resolve(name, known)
    return resolved if resolved is not None else name
