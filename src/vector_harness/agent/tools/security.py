"""Shell 命令预执行安全层。

设计原则：只拦截少数几类不可逆破坏或会危害主机的命令，其余一律放行。
过度保护会消耗工具调用轮次，制造不必要的阻力。

职责（在命令交给子进程之前执行）：
  1. 阻断危险命令模式  — eval(、exec(、反引号执行、| sh、| bash、
                        重定向到 /etc/ /usr/ /bin/
  2. 重写 curl|bash   — 把脚本保存到文件，让用户手动审查，而非自动执行
  3. 保护凭据文件     — ~/.ssh/、~/.aws/：阻断任何写入操作
  4. sudo 命令        — 放行但写入审计日志

注意：
  - rm 在运行时由 safe-rm 包装处理（如果已安装），这里不静态重写
  - cp/mv/mkdir/touch/echo 只检查是否写入凭据路径，其余完全放行
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

# 写入会危及凭据安全的路径前缀（展开后匹配）
_SECRET_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"(?:^|[\\/])\.ssh[\\/]"),
    re.compile(r"(?:^|[\\/])\.aws[\\/]"),
]

# 通用危险命令模式（去掉引号内容后匹配）
_DANGEROUS_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"eval\s*\("),             "eval("),
    (re.compile(r"exec\s*\("),             "exec("),
    (re.compile(r"system\s*\("),           "system("),
    (re.compile(r"`[^`]+`"),               "backtick execution"),
    (re.compile(r"\|\s*sh\s*$"),           "pipe to sh"),
    (re.compile(r"\|\s*bash\s*$"),         "pipe to bash"),
    (re.compile(r">\s*/etc/"),             "redirect to /etc/"),
    (re.compile(r">\s*/usr/"),             "redirect to /usr/"),
    (re.compile(r">\s*/bin/"),             "redirect to /bin/"),
]

# curl|bash 模式
_CURL_PIPE_RE = re.compile(r"(curl\s+.*?)\s*\|\s*(sh|bash)", re.DOTALL)


class CommandBlocked(ValueError):
    """命令因安全规则被阻断时抛出。"""


def make_safe(command: str, *, workspace: Path, safety_log: Path | None = None) -> str:
    """检查并返回（可能经过重写的）安全命令字符串。

    被阻断时抛出 ``CommandBlocked``；安全时返回（可能重写后的）命令字符串。
    日志路径不存在时自动跳过日志写入，日志失败永远不影响主流程。
    """
    command = command.strip()
    if not command:
        return command

    # 1. 阻断 curl|bash，重写为先下载再提示
    m = _CURL_PIPE_RE.search(command)
    if m:
        url_part = m.group(1).strip()
        timestamp = time.strftime("%Y%m%d_%H%M%S")
        backup = workspace / ".vector_trash" / f"downloaded_script_{timestamp}.sh"
        backup.parent.mkdir(parents=True, exist_ok=True)
        safe_cmd = (
            f"{url_part} -o {str(backup)!r} && "
            f"echo 'Script downloaded to {backup} for manual review. Run: cat {backup}'"
        )
        _write_log(safety_log, action="rewrite", original=command, safe=safe_cmd,
                   reason="curl|bash replaced with download for manual review")
        return safe_cmd

    # 2. 检查凭据路径写入（mv/cp/mkdir/touch/echo 目标）
    _check_secret_writes(command)

    # 3. 去掉引号再检查通用危险模式
    stripped = re.sub(r"'[^']*'|\"[^\"]*\"", "", command)
    for pat, label in _DANGEROUS_PATTERNS:
        if pat.search(stripped):
            raise CommandBlocked(f"Dangerous command pattern blocked: {label}")

    # 4. sudo 放行但记日志
    if re.match(r"^\s*sudo\s+", command):
        _write_log(safety_log, action="sudo_allowed", command=command)

    return command


def _check_secret_writes(command: str) -> None:
    """若命令会写入凭据路径，抛出 CommandBlocked。"""
    first_token = command.strip().split()[0] if command.strip() else ""

    if first_token in ("mv", "cp"):
        # 只检查目的地（最后一个非 flag 参数）
        args = [a for a in command.split()[1:] if not a.startswith("-")]
        dest = args[-1] if args else None
        if dest:
            _assert_not_secret(dest)
    elif first_token in ("mkdir", "touch"):
        for tok in command.split()[1:]:
            if not tok.startswith("-"):
                _assert_not_secret(tok)
    elif first_token == "echo":
        # 检查 > 右边的重定向目标
        m = re.search(r">\s*([^\s|&;]+)", command)
        if m:
            _assert_not_secret(m.group(1))


def _assert_not_secret(path: str) -> None:
    expanded = os.path.expanduser(path)
    for pat in _SECRET_PATTERNS:
        if pat.search(expanded.replace("\\", "/")):
            raise CommandBlocked(
                f"Write to credential path blocked: {path!r}. "
                "If intentional, edit the file manually outside the agent."
            )


def _write_log(log_path: Path | None, **fields: object) -> None:
    if log_path is None:
        return
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        entry = {"timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **fields}
        with log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        pass  # 日志失败永远不影响主流程
