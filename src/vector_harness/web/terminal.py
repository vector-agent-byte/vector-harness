"""持久化伪终端（PTY）会话。

与管道方案的区别：PTY 让子进程以为自己连着真终端，于是有了行编辑、
方向键历史、Tab 补全、Ctrl+C 信号、以及彩色输出。前端用 xterm.js 渲染，
所以这里**不能**剥掉 ANSI 序列，必须原样转发字节。

Windows 走 ConPTY（pywinpty），POSIX 走 pty.openpty。
"""

from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
from pathlib import Path

_SESSIONS: dict[str, "ShellTerminal"] = {}
_LOCK = threading.Lock()

READ_SIZE = 4096
DEFAULT_COLS = 80
DEFAULT_ROWS = 24


def _shell_cmd() -> list[str]:
    if os.name == "nt":
        for candidate in ("powershell.exe", "pwsh.exe", "cmd.exe"):
            if _on_path(candidate):
                return [candidate]
        return ["cmd.exe"]
    shell = os.environ.get("SHELL", "")
    if shell and Path(shell).is_file():
        return [shell, "-i"]
    for candidate in ("/bin/bash", "/bin/zsh", "/bin/sh"):
        if Path(candidate).is_file():
            return [candidate, "-i"]
    return ["sh", "-i"]


def _on_path(name: str) -> bool:
    from shutil import which

    return which(name) is not None


class _PipeBackend:
    """POSIX：直接用 pty.openpty 起一个交互 Shell。"""

    def __init__(self, workdir: Path, cols: int, rows: int) -> None:
        import codecs
        import fcntl
        import pty
        import struct
        import termios

        self._fcntl = fcntl
        self._termios = termios
        self._pack = struct.pack
        self._decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self._master, slave = pty.openpty()
        self._set_size(slave, cols, rows)
        env = os.environ.copy()
        env["TERM"] = "xterm-256color"
        env.setdefault("COLORTERM", "truecolor")
        self._process = subprocess.Popen(
            _shell_cmd(),
            stdin=slave,
            stdout=slave,
            stderr=slave,
            cwd=str(workdir),
            env=env,
            preexec_fn=os.setsid,
            close_fds=True,
        )
        os.close(slave)

    def _set_size(self, fd: int, cols: int, rows: int) -> None:
        self._fcntl.ioctl(fd, self._termios.TIOCSWINSZ, self._pack("HHHH", rows, cols, 0, 0))

    def read(self) -> str:
        raw = os.read(self._master, READ_SIZE)
        if not raw:
            raise EOFError("pty closed")
        return self._decoder.decode(raw)

    def write(self, data: str) -> None:
        os.write(self._master, data.encode("utf-8"))

    def resize(self, cols: int, rows: int) -> None:
        self._set_size(self._master, cols, rows)

    @property
    def alive(self) -> bool:
        return self._process.poll() is None

    def close(self) -> None:
        try:
            self._process.kill()
        except OSError:
            pass
        try:
            os.close(self._master)
        except OSError:
            pass


class _ConptyBackend:
    """Windows：ConPTY，让 PowerShell / cmd 认为自己在真终端里运行。"""

    def __init__(self, workdir: Path, cols: int, rows: int) -> None:
        from winpty import PtyProcess

        env = os.environ.copy()
        env["TERM"] = "xterm-256color"
        self._process = PtyProcess.spawn(
            _shell_cmd(), cwd=str(workdir), env=env, dimensions=(rows, cols)
        )

    def read(self) -> str:
        return self._process.read(READ_SIZE)

    def write(self, data: str) -> None:
        self._process.write(data)

    def resize(self, cols: int, rows: int) -> None:
        self._process.setwinsize(rows, cols)

    @property
    def alive(self) -> bool:
        return self._process.isalive()

    def close(self) -> None:
        try:
            self._process.terminate(force=True)
        except Exception:
            pass


def _backend(workdir: Path, cols: int, rows: int):
    if os.name == "nt":
        return _ConptyBackend(workdir, cols, rows)
    return _PipeBackend(workdir, cols, rows)


class ShellTerminal:
    def __init__(self, workdir: Path) -> None:
        self._workdir = workdir
        self._backend = None
        self._cols = DEFAULT_COLS
        self._rows = DEFAULT_ROWS
        self._subscribers: list[queue.Queue] = []
        self._lock = threading.Lock()

    def _start(self) -> None:
        self._backend = _backend(self._workdir, self._cols, self._rows)
        threading.Thread(target=self._read_loop, args=(self._backend,), daemon=True).start()

    def _read_loop(self, backend) -> None:
        try:
            while True:
                text = backend.read()
                if text:
                    with self._lock:
                        for q in list(self._subscribers):
                            q.put(("output", text))
        except (EOFError, OSError, ValueError):
            pass
        with self._lock:
            for q in list(self._subscribers):
                q.put(("exit", ""))
            self._subscribers = []

    def ensure_alive(self) -> None:
        with self._lock:
            if self._backend is None or not self._backend.alive:
                self._start()

    def subscribe(self) -> queue.Queue:
        q: queue.Queue = queue.Queue()
        with self._lock:
            self._subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue) -> None:
        with self._lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def write(self, data: str) -> None:
        with self._lock:
            if self._backend is None or not self._backend.alive:
                self._start()
            backend = self._backend
        try:
            backend.write(data)  # type: ignore[union-attr]
        except (OSError, EOFError):
            pass

    def resize(self, cols: int, rows: int) -> None:
        with self._lock:
            self._cols, self._rows = cols, rows
            backend = self._backend if (self._backend is not None and self._backend.alive) else None
        if backend is not None:
            try:
                backend.resize(cols, rows)
            except (OSError, ValueError):
                pass

    def kill(self) -> None:
        with self._lock:
            backend = self._backend
            self._backend = None
            subscribers = list(self._subscribers)
            self._subscribers = []
        if backend is not None:
            backend.close()
        for q in subscribers:
            q.put(("exit", ""))

    @property
    def is_alive(self) -> bool:
        return self._backend is not None and self._backend.alive

    @property
    def platform_info(self) -> dict:
        shell = Path(_shell_cmd()[0]).name
        return {"platform": sys.platform, "shell": shell}


def get_session(terminal_id: str, workdir: Path) -> ShellTerminal:
    with _LOCK:
        session = _SESSIONS.get(terminal_id)
        if session is None:
            session = ShellTerminal(workdir)
            _SESSIONS[terminal_id] = session
        return session


def kill_all() -> None:
    """结束所有 PTY 会话，让挂着的 SSE 流收到退出事件后释放线程。"""
    with _LOCK:
        sessions = list(_SESSIONS.values())
        _SESSIONS.clear()
    for session in sessions:
        session.kill()
