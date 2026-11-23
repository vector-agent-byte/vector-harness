from __future__ import annotations

import asyncio
import threading
import time
import sys
import subprocess
import pytest
from pathlib import Path

from vector_harness import Shell


def run(coro):
    return asyncio.run(coro)


def test_shell_wait_does_not_block_event_loop(tmp_path):
    async def scenario():
        tool = Shell(tmp_path)
        task = asyncio.create_task(tool.execute({"command": f'"{sys.executable}" -c "import time; time.sleep(1)"'}))
        await asyncio.sleep(0.1)
        assert not task.done()
        assert "exit_code=0" in await task
    run(scenario())


def test_shell_task_cancellation_reaps_process(tmp_path):
    async def scenario():
        processes = []
        tool = Shell(tmp_path, processes=processes, process_lock=threading.Lock())
        task = asyncio.create_task(tool.execute({"command": f'"{sys.executable}" -c "import time; time.sleep(5)"'}))
        await asyncio.sleep(0.1)
        assert not task.done()
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        assert processes == []
    run(scenario())


def test_shell_cancel_during_start_reaps_process(tmp_path, monkeypatch):
    entered = threading.Event()
    release = threading.Event()
    original = subprocess.Popen
    spawned = []

    def delayed_start(*args, **kwargs):
        entered.set()
        assert release.wait(5)
        process = original(*args, **kwargs)
        spawned.append(process)
        return process

    monkeypatch.setattr(subprocess, "Popen", delayed_start)

    async def scenario():
        processes = []
        tool = Shell(tmp_path, processes=processes, process_lock=threading.Lock())
        task = asyncio.create_task(tool.execute({"command": f'"{sys.executable}" -c "import time; time.sleep(5)"'}))
        assert await asyncio.to_thread(entered.wait, 3)
        task.cancel()
        await asyncio.sleep(0)
        assert not task.done()
        release.set()
        try:
            await task
        except asyncio.CancelledError:
            pass
        assert processes == []
        assert spawned and all(process.poll() is not None for process in spawned)
    run(scenario())


def test_shell_default_timeout(tmp_path: Path):
    tool = Shell(tmp_path)
    assert tool.timeout == 120
    assert tool.name == "shell"


def test_shell_nonzero_exit_returns_without_waiting_for_timeout(tmp_path):
    tool = Shell(tmp_path, timeout=3)
    result = run(tool.execute({"command": f'"{sys.executable}" -c "import sys; sys.exit(1)"'}))
    assert result.startswith("exit_code=1")


def test_shell_is_noninteractive_and_never_inherits_server_stdin(tmp_path, monkeypatch):
    original = subprocess.Popen
    inputs = []

    def capture(*args, **kwargs):
        inputs.append(kwargs.get("stdin"))
        return original(*args, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", capture)
    result = run(Shell(tmp_path).execute({"command": f'"{sys.executable}" -c "import sys; print(repr(sys.stdin.read()))"'}))
    assert inputs == [subprocess.DEVNULL]
    assert "exit_code=0" in result


@pytest.mark.skipif(sys.platform != "win32", reason="Windows process-tree regression")
def test_shell_cancellation_terminates_grandchild_before_returning(tmp_path):
    marker = tmp_path / "grandchild.pid"
    child = tmp_path / "child.py"
    parent = tmp_path / "parent.py"
    child.write_text(f"import os, time\nfrom pathlib import Path\nPath({str(marker)!r}).write_text(str(os.getpid()))\ntime.sleep(60)\n", encoding="utf-8")
    parent.write_text(f"import subprocess, sys, time\nsubprocess.Popen([sys.executable, {str(child)!r}])\ntime.sleep(60)\n", encoding="utf-8")

    async def scenario():
        task = asyncio.create_task(Shell(tmp_path).execute({"command": f'"{sys.executable}" "{parent}"'}))
        try:
            deadline = time.monotonic() + 5
            while not marker.exists() and time.monotonic() < deadline:
                await asyncio.sleep(0.02)
            assert marker.exists()
        finally:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(task, 5)
        process_id = int(marker.read_text())
        listing = subprocess.run(["tasklist", "/FI", f"PID eq {process_id}", "/FO", "CSV", "/NH"], capture_output=True, text=True, errors="replace")
        assert f'"{process_id}"' not in listing.stdout
    run(scenario())


def test_shell_runs_in_workspace_root(tmp_path: Path):
    root = tmp_path / "root"
    root.mkdir()
    tool = Shell(root)
    result = run(
        tool.execute(
            {"command": 'python -c "import pathlib; print(pathlib.Path.cwd())"'}
        )
    )
    assert "exit_code=0" in result
    assert str(root.resolve()) in result


def test_shell_stop_ends_a_long_command(tmp_path: Path):
    tool = Shell(tmp_path)
    tool.cancel = threading.Event()

    def trip() -> None:
        time.sleep(0.3)
        tool.cancel.set()

    threading.Thread(target=trip, daemon=True).start()
    started = time.monotonic()
    result = run(tool.execute({"command": 'python -c "import time; time.sleep(30)"'}))
    assert time.monotonic() - started < 5
    assert result == "Error: stopped"


def test_shell_times_out_within_five_seconds(tmp_path: Path):
    tool = Shell(tmp_path, timeout=1)
    started = time.monotonic()
    result = run(
        tool.execute({"command": 'python -c "import time; time.sleep(30)"'})
    )
    elapsed = time.monotonic() - started
    assert elapsed < 5
    assert result == "Error: command timed out after 1s"


def test_shell_replaces_bytes_the_console_encoding_rejects(tmp_path: Path):
    tool = Shell(tmp_path)
    result = run(
        tool.execute(
            {
                "command": (
                    "python -c \"import sys; "
                    "sys.stdout.buffer.write(bytes([255, 128, 129]))\""
                )
            }
        )
    )
    assert "exit_code=0" in result
    assert "\ufffd" in result
    assert "UnicodeDecodeError" not in result


def test_shell_truncates_output_over_max(tmp_path: Path):
    tool = Shell(tmp_path, max_output=100)
    result = run(tool.execute({"command": 'python -c "print(\'x\' * 9000)"'}))
    marker = "\n...[truncated]"
    assert marker in result
    prefix = result.split(marker, 1)[0]
    assert len(prefix) <= 100
