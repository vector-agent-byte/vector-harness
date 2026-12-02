from __future__ import annotations

import os
import threading
import time
from pathlib import Path

import httpx
import pytest

from vector_harness.web import terminal
from vector_harness.web.routes import files as files_routes
from vector_harness.web.server import WebServer, WebSettings


@pytest.fixture(autouse=True)
def _reset_sessions():
    terminal._SESSIONS.clear()
    yield
    for s in list(terminal._SESSIONS.values()):
        try:
            s.kill()
        except Exception:
            pass
    terminal._SESSIONS.clear()


@pytest.fixture
def server(tmp_path: Path):
    instance = WebServer(WebSettings(workspace=tmp_path), provider=object())
    instance.start()
    try:
        yield instance, f"http://127.0.0.1:{instance.port}"
    finally:
        instance.shutdown()


@pytest.fixture
def client():
    with httpx.Client(trust_env=False) as instance:
        yield instance


# ── File upload tests ────────────────────────────────────────────────────────

def test_upload_writes_into_workdir(server, client, tmp_path: Path):
    _, base = server
    response = client.post(
        f"{base}/api/file/upload",
        params={"dir": str(tmp_path), "name": "note.txt"},
        content="上传的内容".encode("utf-8"),
    )
    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "note.txt"
    assert body["size"] == len("上传的内容".encode("utf-8"))
    assert (tmp_path / "note.txt").read_text(encoding="utf-8") == "上传的内容"
    listing = client.get(f"{base}/api/dirs").json()
    assert [entry["name"] for entry in listing["files"]] == ["note.txt"]
    downloaded = client.get(f"{base}/api/file/bytes", params={"path": str(tmp_path / "note.txt")})
    assert downloaded.status_code == 200
    assert downloaded.content == "上传的内容".encode("utf-8")


@pytest.mark.parametrize("name", ["../escape.txt", "sub/inner.txt", "..", ".", "", "c:evil.txt"])
def test_upload_rejects_multi_segment_names(server, client, tmp_path: Path, name: str):
    _, base = server
    before = {entry.name for entry in tmp_path.iterdir()}
    response = client.post(
        f"{base}/api/file/upload",
        params={"dir": str(tmp_path), "name": name},
        content=b"data",
    )
    assert response.status_code == 400
    assert response.json() == {"error": "bad_name"}
    assert {entry.name for entry in tmp_path.iterdir()} == before


def test_upload_rejects_directory_outside_workdir(server, client, tmp_path: Path):
    _, base = server
    outside = tmp_path.parent / f"{tmp_path.name}-outside"
    outside.mkdir()
    try:
        response = client.post(
            f"{base}/api/file/upload",
            params={"dir": str(outside), "name": "x.txt"},
            content=b"data",
        )
        assert response.status_code == 403
        assert response.json() == {"error": "outside_workdir"}
        assert list(outside.iterdir()) == []
    finally:
        outside.rmdir()


def test_upload_refuses_to_overwrite(server, client, tmp_path: Path):
    _, base = server
    existing = tmp_path / "same.txt"
    existing.write_text("old", encoding="utf-8")
    response = client.post(
        f"{base}/api/file/upload",
        params={"dir": str(tmp_path), "name": "same.txt"},
        content=b"new",
    )
    assert response.status_code == 409
    assert response.json() == {"error": "exists"}
    assert existing.read_text(encoding="utf-8") == "old"


def test_upload_rejects_too_large_body(server, client, tmp_path: Path, monkeypatch):
    _, base = server
    monkeypatch.setattr(files_routes, "MAX_UPLOAD_BYTES", 4)
    before = {entry.name for entry in tmp_path.iterdir()}
    response = client.post(
        f"{base}/api/file/upload",
        params={"dir": str(tmp_path), "name": "big.bin"},
        content=b"0123456789",
    )
    assert response.status_code == 413
    assert response.json() == {"error": "too_large"}
    assert {entry.name for entry in tmp_path.iterdir()} == before


# ── Terminal info ────────────────────────────────────────────────────────────

def test_terminal_info_returns_platform_and_shell(server, client):
    _, base = server
    response = client.get(f"{base}/api/terminal")
    assert response.status_code == 200
    body = response.json()
    assert isinstance(body["platform"], str) and body["platform"] != ""
    assert isinstance(body["shell"], str) and body["shell"] != ""
    assert isinstance(body["alive"], bool)


# ── Terminal SSE stream ───────────────────────────────────────────────────────

def _collect_sse(url: str, timeout: float = 5.0) -> list[str]:
    """Open the SSE stream, collect raw data lines until timeout, return them."""
    lines: list[str] = []
    deadline = time.monotonic() + timeout
    try:
        with httpx.stream("GET", url, timeout=timeout) as resp:
            assert resp.status_code == 200
            for line in resp.iter_lines():
                if line.startswith("data: "):
                    lines.append(line[6:])
                if time.monotonic() > deadline:
                    break
    except Exception:
        pass
    return lines


def test_terminal_stream_produces_output(server, client, tmp_path: Path):
    """Opening the stream starts the shell and we receive at least one output event."""
    _, base = server
    received: list[str] = []
    stop = threading.Event()

    def run():
        try:
            with httpx.stream("GET", f"{base}/api/terminal/stream", timeout=5.0) as resp:
                for line in resp.iter_lines():
                    if stop.is_set():
                        break
                    if line.startswith("data: "):
                        received.append(line[6:])
                        if received:
                            stop.set()
                            break
        except Exception:
            pass

    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(timeout=6.0)

    assert len(received) >= 1


def test_terminal_stream_relays_command_output(server, client, tmp_path: Path):
    """Sending input over the input endpoint shows up on the open SSE stream."""
    _, base = server
    marker = f"harness-mark-{os.getpid()}"
    chunks: list[str] = []
    stop = threading.Event()

    def reader():
        try:
            with httpx.stream("GET", f"{base}/api/terminal/stream", timeout=8.0) as resp:
                for line in resp.iter_lines():
                    if stop.is_set():
                        break
                    if line.startswith("data: "):
                        chunks.append(line[6:])
                        if marker in "".join(chunks):
                            stop.set()
                            break
        except Exception:
            pass

    t = threading.Thread(target=reader, daemon=True)
    t.start()
    time.sleep(0.5)  # let the shell spin up
    client.post(f"{base}/api/terminal/input", json={"text": f"echo {marker}\n"})
    t.join(timeout=8.0)
    stop.set()
    assert marker in "".join(chunks), chunks


def test_terminal_input_accepted(server, client):
    _, base = server
    response = client.post(f"{base}/api/terminal/input", json={"text": "echo hello\n"})
    assert response.status_code == 200
    assert response.json() == {"ok": True}


def test_terminal_input_rejects_missing_text(server, client):
    _, base = server
    response = client.post(f"{base}/api/terminal/input", json={"command": "wrong key"})
    assert response.status_code == 400


def test_terminal_input_rejects_non_string_text(server, client):
    _, base = server
    response = client.post(f"{base}/api/terminal/input", json={"text": 42})
    assert response.status_code == 400


def test_terminal_reset_kills_session(server, client):
    _, base = server
    # Ensure session is alive
    client.post(f"{base}/api/terminal/input", json={"text": "echo alive\n"})
    time.sleep(0.3)
    response = client.post(f"{base}/api/terminal/reset", json={})
    assert response.status_code == 200
    assert response.json() == {"ok": True}
    # After reset the session reports not alive
    info = client.get(f"{base}/api/terminal").json()
    assert info["alive"] is False


def test_terminal_input_restarts_after_reset(server, client):
    _, base = server
    client.post(f"{base}/api/terminal/reset", json={})
    response = client.post(f"{base}/api/terminal/input", json={"text": "echo restarted\n"})
    assert response.status_code == 200
    assert response.json() == {"ok": True}
    time.sleep(0.3)
    info = client.get(f"{base}/api/terminal").json()
    assert info["alive"] is True


# ── Terminal resize ──────────────────────────────────────────────────────────

def test_terminal_resize_accepted(server, client):
    _, base = server
    response = client.post(f"{base}/api/terminal/resize", json={"cols": 120, "rows": 40})
    assert response.status_code == 200
    assert response.json() == {"ok": True}


@pytest.mark.parametrize("payload", [
    {"cols": 0, "rows": 24},
    {"cols": 80, "rows": 0},
    {"cols": -5, "rows": 24},
    {"cols": "80", "rows": 24},
    {"cols": 80},
    {},
])
def test_terminal_resize_rejects_bad_payload(server, client, payload):
    _, base = server
    response = client.post(f"{base}/api/terminal/resize", json=payload)
    assert response.status_code == 400


def test_terminal_pty_keeps_ansi_sequences(server, client):
    """PTY 会把 ANSI 颜色序列原样转发给 xterm.js，不能被剥掉。"""
    _, base = server
    chunks: list[str] = []
    stop = threading.Event()

    def reader():
        try:
            with httpx.stream("GET", f"{base}/api/terminal/stream", timeout=8.0) as resp:
                for line in resp.iter_lines():
                    if stop.is_set():
                        break
                    if line.startswith("data: "):
                        chunks.append(line[6:])
                        if "\\u001b[" in line or "\\x1b[" in line:
                            stop.set()
                            break
        except Exception:
            pass

    t = threading.Thread(target=reader, daemon=True)
    t.start()
    time.sleep(0.5)
    client.post(f"{base}/api/terminal/input", json={"text": "echo \x1b[31mred\x1b[0m\r"})
    t.join(timeout=8.0)
    stop.set()
    assert "\\u001b[" in "".join(chunks) or "\x1b[" in "".join(chunks), chunks
