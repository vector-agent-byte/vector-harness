import asyncio
import os
import socket
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx
import pytest

from tests.scripted import ScriptedProvider, ScriptedTurn
from vector_harness.agent.bootstrap import DEFAULT_SYSTEM
from vector_harness.agent.types import ProviderEvent, ToolCall
from vector_harness.web.server import WebServer, WebSettings
from vector_harness.agent.infrastructure.sessions import (
    create_session,
    is_session_id,
    _sessions_dir as SESSIONS,
)


@pytest.fixture(autouse=True)
def _drop_web_modules():
    yield
    for name in list(sys.modules):
        if name in {
            "vector_harness.web",
            "vector_harness.agent.bootstrap",
            "vector_harness.cli",
            "vector_harness.agent.assembly",
        } or name.startswith(("vector_harness.web.", "vector_harness.cli.")) or name == "vector_harness.agent.patterns" or name.startswith(
            "vector_harness.agent.patterns."
        ):
            del sys.modules[name]


def test_lists_creates_and_reads_a_session(tmp_path: Path):
    server = WebServer(WebSettings(workspace=tmp_path), provider=object())
    server.start()
    try:
        base = f"http://127.0.0.1:{server.port}"
        with httpx.Client(trust_env=False) as client:
            empty = client.get(f"{base}/api/sessions")
            assert empty.status_code == 200
            assert empty.json() == {"sessions": [], "running_id": None, "running_ids": [], "model": ""}
            assert "access-control-allow-origin" not in {k.lower() for k in empty.headers}
            created = client.post(f"{base}/api/sessions")
            assert created.status_code == 201
            session_id = created.json()["id"]
            assert is_session_id(session_id)
            escaped = client.get(f"{base}/api/sessions/%2e%2e%2fsecret")
            assert escaped.status_code == 400
            assert escaped.json() == {"error": "bad_session"}
            assert not (tmp_path / "secret").exists()
            missing = client.get(f"{base}/api/sessions/{'d' * 32}")
            assert missing.status_code == 404
            assert missing.json() == {"error": "not_found"}
            body = client.get(f"{base}/api/sessions/{session_id}")
            assert body.json() == {
                "id": session_id,
                "messages": [],
                "warnings": [],
                "skill": None,
                "skills": None,
                "mode": "react",
                "runner_chain": "Loop",
                "subagents": False,
                "started_at": None,
                "duration_ms": None,
            }
            assert client.get(f"{base}/api/unknown").status_code == 404
    finally:
        server.shutdown()


def test_child_history_survives_completion_multiple_turns_and_server_restart(tmp_path: Path):
    session_id = create_session(tmp_path)
    provider = ScriptedProvider([
        ScriptedTurn(tool_calls=[
            ToolCall(id="rejected", name="delegate", arguments={"_invalid_json": "bad"}),
            ToolCall(id="first", name="delegate", arguments={"task": "first task"}),
            ToolCall(id="second", name="delegate", arguments={"task": "second task"}),
        ]),
        ScriptedTurn(thinking="first thought", tool_calls=[
            ToolCall(id="child-tool", name="missing", arguments={"value": 1}),
        ]),
        ScriptedTurn(content="first result"),
        ScriptedTurn(thinking="second thought", content="second result"),
        ScriptedTurn(content="parent result"),
        ScriptedTurn(tool_calls=[ToolCall(id="third", name="delegate", arguments={"task": "third task"})]),
        ScriptedTurn(thinking="third thought", content="third result"),
        ScriptedTurn(content="parent final"),
    ])
    server = WebServer(WebSettings(workspace=tmp_path), provider)
    server.start()
    try:
        with httpx.Client(trust_env=False, timeout=10) as client:
            base = f"http://127.0.0.1:{server.port}"
            for prompt in ["first round", "second round"]:
                response = client.post(f"{base}/api/sessions/{session_id}/messages", json={"text": prompt, "mode": "subagents"})
                assert response.status_code == 200
                assert '"status": "complete"' in response.text
            messages = client.get(f"{base}/api/sessions/{session_id}").json()["messages"]
        calls = {call["id"]: call for message in messages for call in message.get("tool_calls") or []}
        assert calls["rejected"]["child"]["status"] == "error"
        for name in ["first", "second", "third"]:
            assert calls[name]["child"]["thinking"] == f"{name} thought"
            assert calls[name]["child"]["text"] == f"{name} result"
        child_tools = calls["first"]["child"]["tools"]
        assert len(child_tools) == 1
        assert child_tools[0]["name"] == "missing"
        assert child_tools[0]["args"] == {"value": 1}
        assert child_tools[0]["status"] == "error"
        assert child_tools[0]["result"] == "Error: Unknown tool: missing"
    finally:
        server.shutdown()
    restarted = WebServer(WebSettings(workspace=tmp_path), provider=object())
    restarted.start()
    try:
        with httpx.Client(trust_env=False) as client:
            restored = client.get(f"http://127.0.0.1:{restarted.port}/api/sessions/{session_id}").json()["messages"]
        assert restored == messages
    finally:
        restarted.shutdown()


def test_refresh_and_stop_preserve_partial_child_history(tmp_path: Path):
    session_id = create_session(tmp_path)
    wrote = threading.Event()

    class PausedChild:
        async def stream(self, *, system: str, messages: list, tools: list):
            if any(tool.name == "delegate" for tool in tools):
                yield ProviderEvent(kind="tool_call_end", name="delegate", tool_call_id="active-child", arguments={"task": "work"})
            else:
                yield ProviderEvent(kind="thinking_delta", text="child is thinking")
                yield ProviderEvent(kind="text_delta", text="partial child reply")
                wrote.set()
                await asyncio.Event().wait()

    server = WebServer(WebSettings(workspace=tmp_path), PausedChild())
    server.start()
    holder = {}

    def post():
        with httpx.Client(trust_env=False, timeout=None) as client:
            holder["response"] = client.post(
                f"http://127.0.0.1:{server.port}/api/sessions/{session_id}/messages",
                json={"text": "start", "mode": "subagents"},
            )

    worker = threading.Thread(target=post)
    worker.start()
    try:
        assert wrote.wait(5)
        with httpx.Client(trust_env=False, timeout=5) as client:
            base = f"http://127.0.0.1:{server.port}"
            during = client.get(f"{base}/api/sessions/{session_id}").json()["messages"]
            child = during[-1]["tool_calls"][0]["child"]
            assert child == {"thinking": "child is thinking", "text": "partial child reply", "tools": [], "status": "running"}
            assert client.post(f"{base}/api/sessions/{session_id}/stop").json() == {"stopped": True}
            worker.join(5)
            assert not worker.is_alive()
            assert '"status": "stopped"' in holder["response"].text
            after = client.get(f"{base}/api/sessions/{session_id}").json()["messages"]
            child["status"] = "stopped"
            assert after == during
    finally:
        if worker.is_alive():
            server.request_stop(session_id)
            worker.join(5)
        server.shutdown()


def test_parallel_children_stream_and_reload_independently_then_stop_together(tmp_path: Path):
    session_id = create_session(tmp_path)
    ready = threading.Event()
    started = []
    cancelled = []

    class ParallelChildren:
        async def stream(self, *, system, messages, tools):
            if any(tool.name == "delegate" for tool in tools):
                for index in range(5):
                    yield ProviderEvent(kind="tool_call_end", name="delegate", tool_call_id=f"child-{index}", arguments={"task": f"task-{index}"})
                return
            task = messages[-1].content
            started.append(task)
            yield ProviderEvent(kind="thinking_delta", text=f"thinking {task}")
            yield ProviderEvent(kind="text_delta", text=f"partial {task}")
            if len(started) == 4:
                ready.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.append(task)

    server = WebServer(WebSettings(workspace=tmp_path), ParallelChildren())
    server.start()
    base = f"http://127.0.0.1:{server.port}"
    holder = {}

    def post():
        with httpx.Client(trust_env=False, timeout=10) as client:
            holder["response"] = client.post(f"{base}/api/sessions/{session_id}/messages", json={"text": "parallel tasks", "mode": "subagents"})

    worker = threading.Thread(target=post)
    worker.start()
    try:
        assert ready.wait(5)
        with httpx.Client(trust_env=False, timeout=5) as client:
            during = client.get(f"{base}/api/sessions/{session_id}").json()["messages"]
            calls = during[-1]["tool_calls"]
            assert [call["child"]["status"] for call in calls] == ["running"] * 4 + ["queued"]
            for index, call in enumerate(calls[:4]):
                assert call["child"]["text"] == f"partial task-{index}"
                assert call["child"]["thinking"] == f"thinking task-{index}"
            assert client.post(f"{base}/api/sessions/{session_id}/stop").json() == {"stopped": True}
            worker.join(5)
            assert not worker.is_alive()
            assert len(cancelled) == 4
            assert len(started) == 4
            assert '"status": "stopped"' in holder["response"].text
            for index in range(4):
                assert f'"parent_tool_call_id": "child-{index}"' in holder["response"].text
            after = client.get(f"{base}/api/sessions/{session_id}").json()["messages"]
            for call in calls:
                call["child"]["status"] = "stopped"
            assert after == during
    finally:
        if worker.is_alive():
            server.request_stop(session_id)
            worker.join(5)
        server.shutdown()


def test_modes_belong_to_sessions_and_survive_restart(tmp_path: Path):
    provider = ScriptedProvider([ScriptedTurn(content="child mode answer"), ScriptedTurn(content="react answer")])
    server = WebServer(WebSettings(workspace=tmp_path), provider)
    server.start()
    try:
        with httpx.Client(trust_env=False, timeout=10) as client:
            base = f"http://127.0.0.1:{server.port}"
            first = client.post(f"{base}/api/sessions").json()["id"]
            second = client.post(f"{base}/api/sessions").json()["id"]
            assert client.get(f"{base}/api/sessions/{first}").json()["mode"] == "react"
            for mode in ["react", "plan", "reflect", "subagents"]:
                response = client.post(f"{base}/api/sessions/{first}/mode", json={"mode": mode})
                assert response.status_code == 200
                assert response.json() == {"id": first, "mode": mode}
                assert client.get(f"{base}/api/sessions/{first}").json()["mode"] == mode
                assert client.get(f"{base}/api/sessions/{second}").json()["mode"] == "react"
            assert client.post(f"{base}/api/sessions/{second}/mode", json={"mode": "reflect"}).status_code == 200
            listed = client.get(f"{base}/api/sessions").json()["sessions"]
            assert {item["id"]: item["mode"] for item in listed} == {first: "subagents", second: "reflect"}
            response = client.post(f"{base}/api/sessions/{first}/messages", json={"text": "use saved mode"})
            assert response.status_code == 200
            assert "delegate" in provider.calls[0]["tools"]
            response = client.post(f"{base}/api/sessions/{first}/messages", json={"text": "override", "mode": "react"})
            assert response.status_code == 200
            assert "delegate" not in provider.calls[1]["tools"]
            assert client.get(f"{base}/api/sessions/{first}").json()["mode"] == "react"
    finally:
        server.shutdown()
    restarted = WebServer(WebSettings(workspace=tmp_path), provider=object())
    restarted.start()
    try:
        with httpx.Client(trust_env=False) as client:
            base = f"http://127.0.0.1:{restarted.port}"
            assert client.get(f"{base}/api/sessions/{first}").json()["mode"] == "react"
            assert client.get(f"{base}/api/sessions/{second}").json()["mode"] == "reflect"
            assert client.delete(f"{base}/api/sessions/{second}").status_code == 200
            assert not (SESSIONS(tmp_path) / f"{second}.mode").exists()
    finally:
        restarted.shutdown()


def test_mode_updates_reject_invalid_missing_and_busy_sessions(tmp_path: Path):
    session_id = create_session(tmp_path)
    server = WebServer(WebSettings(workspace=tmp_path), provider=object())
    server.start()
    try:
        with httpx.Client(trust_env=False) as client:
            base = f"http://127.0.0.1:{server.port}"
            for payload in [{}, {"mode": None}, {"mode": []}, {"mode": "unknown"}]:
                assert client.post(f"{base}/api/sessions/{session_id}/mode", json=payload).status_code == 400
            assert client.post(f"{base}/api/sessions/not-an-id/mode", json={"mode": "plan"}).status_code == 400
            assert client.post(f"{base}/api/sessions/{'f' * 32}/mode", json={"mode": "plan"}).status_code == 404
            assert server.runs.acquire(session_id)
            try:
                assert client.post(f"{base}/api/sessions/{session_id}/mode", json={"mode": "subagents"}).status_code == 409
            finally:
                server.runs.release(session_id)
            assert client.get(f"{base}/api/sessions/{session_id}").json()["mode"] == "react"
    finally:
        server.shutdown()


def test_session_list_reports_the_provider_model(tmp_path: Path):
    class Named:
        model = "demo-model"

    server = WebServer(WebSettings(workspace=tmp_path), provider=Named())
    server.start()
    try:
        with httpx.Client(trust_env=False) as client:
            listed = client.get(f"http://127.0.0.1:{server.port}/api/sessions")
            assert listed.status_code == 200
            assert listed.json()["model"] == "demo-model"
    finally:
        server.shutdown()


def test_root_without_dist_is_503_and_api_still_works(tmp_path: Path):
    server = WebServer(
        WebSettings(workspace=tmp_path, dist_dir=tmp_path / "no-dist"),
        provider=object(),
    )
    server.start()
    try:
        base = f"http://127.0.0.1:{server.port}"
        with httpx.Client(trust_env=False) as client:
            page = client.get(f"{base}/")
            assert page.status_code == 503
            assert "npm run build" in page.text
            assert client.get(f"{base}/api/sessions").status_code == 200
    finally:
        server.shutdown()


def test_static_request_cannot_read_outside_dist(tmp_path: Path):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("APP", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("SECRET", encoding="utf-8")
    server = WebServer(WebSettings(workspace=tmp_path, dist_dir=dist), provider=object())
    server.start()
    try:
        base = f"http://127.0.0.1:{server.port}"
        with httpx.Client(trust_env=False) as client:
            assert client.get(f"{base}/").text == "APP"
            escaped = client.get(f"{base}/%2e%2e/secret.txt")
            assert "SECRET" not in escaped.text
            assert escaped.text == "APP"
    finally:
        server.shutdown()


def test_streams_the_first_delta_before_the_turn_finishes(tmp_path: Path):
    session_id = create_session(tmp_path)
    gate = threading.Event()

    class HoldAfterDelta:
        def __init__(self) -> None:
            self.calls: list[dict] = []

        async def stream(self, *, system: str, messages: list, tools: list):
            self.calls.append({"system": system, "tools": [tool.name for tool in tools]})
            yield ProviderEvent(kind="text_delta", text="好")
            yield ProviderEvent(kind="thinking_delta", text="不落盘")
            await asyncio.to_thread(gate.wait)

    provider = HoldAfterDelta()
    server = WebServer(WebSettings(workspace=tmp_path), provider)
    server.start()
    seen = threading.Event()

    def read() -> None:
        with httpx.stream(
            "POST",
            f"http://127.0.0.1:{server.port}/api/sessions/{session_id}/messages",
            json={"text": "你好"},
            timeout=None,
            trust_env=False,
        ) as response:
            assert response.status_code == 200
            assert response.headers["content-type"].startswith("text/event-stream")
            for line in response.iter_lines():
                if "好" in line and "\\u" not in line:
                    seen.set()
                if '"kind": "run_result"' in line:
                    assert '"status": "complete"' in line
                    break

    thread = threading.Thread(target=read, daemon=True)
    thread.start()
    try:
        assert seen.wait(2)
        gate.set()
        thread.join(2)
        assert not thread.is_alive()
        assert server.running_id is None
        stored = (SESSIONS(tmp_path) / f"{session_id}.jsonl").read_text(encoding="utf-8")
        assert "你好" in stored
        assert "好" in stored
        assert "不落盘" not in stored
        assert provider.calls[0]["tools"] == [
            "read_file", "edit_file", "write_file", "shell",
            "glob", "grep", "ask_user", "todo_manager",
        ]
        assert provider.calls[0]["system"] == DEFAULT_SYSTEM
    finally:
        gate.set()
        server.shutdown()


def test_blank_text_does_not_append_a_user_message(tmp_path: Path):
    session_id = create_session(tmp_path)
    server = WebServer(WebSettings(workspace=tmp_path), provider=object())
    server.start()
    try:
        with httpx.Client(trust_env=False) as client:
            base = f"http://127.0.0.1:{server.port}/api/sessions/{session_id}/messages"
            blank = client.post(base, json={"text": " \n "})
            assert blank.status_code == 400
            assert blank.json() == {"error": "empty"}
            missing = client.post(base, json={})
            assert missing.status_code == 400
            assert missing.json() == {"error": "bad_request"}
            garbage = client.post(base, content=b"nope")
            assert garbage.status_code == 400
            assert garbage.json() == {"error": "bad_request"}
        assert (SESSIONS(tmp_path) / f"{session_id}.jsonl").read_text(encoding="utf-8") == ""
    finally:
        server.shutdown()


def test_plan_flag_uses_the_plan_system_before_the_answer(tmp_path: Path):
    session_id = create_session(tmp_path)
    provider = ScriptedProvider(
        turns=[
            ScriptedTurn(content="做完了"),
        ]
    )
    server = WebServer(WebSettings(workspace=tmp_path, plan=True), provider)
    server.start()
    try:
        with httpx.Client(trust_env=False, timeout=None) as client:
            response = client.post(
                f"http://127.0.0.1:{server.port}/api/sessions/{session_id}/messages",
                json={"text": "去做"},
            )
        assert response.status_code == 200
        assert '"status": "complete"' in response.text
        assert "update_todos" in provider.calls[0]["tools"]
        stored = (SESSIONS(tmp_path) / f"{session_id}.jsonl").read_text(encoding="utf-8")
        assert "做完了" in stored
    finally:
        server.shutdown()


def test_page_mode_overrides_the_startup_flags(tmp_path: Path):
    session_id = create_session(tmp_path)
    provider = ScriptedProvider(
        turns=[
            ScriptedTurn(content="做完了"),
        ]
    )
    server = WebServer(WebSettings(workspace=tmp_path, reflect=True), provider)
    server.start()
    try:
        with httpx.Client(trust_env=False, timeout=None) as client:
            response = client.post(
                f"http://127.0.0.1:{server.port}/api/sessions/{session_id}/messages",
                json={"text": "去做", "mode": "plan"},
            )
        assert response.status_code == 200
        assert "update_todos" in provider.calls[0]["tools"]
    finally:
        server.shutdown()


def test_react_mode_skips_plan_even_when_the_server_started_with_it(tmp_path: Path):
    session_id = create_session(tmp_path)
    provider = ScriptedProvider(turns=[ScriptedTurn(content="直接答")])
    server = WebServer(WebSettings(workspace=tmp_path, plan=True), provider)
    server.start()
    try:
        with httpx.Client(trust_env=False, timeout=None) as client:
            response = client.post(
                f"http://127.0.0.1:{server.port}/api/sessions/{session_id}/messages",
                json={"text": "你好", "mode": "react"},
            )
        assert response.status_code == 200
        assert provider.calls[0]["system"] == DEFAULT_SYSTEM
    finally:
        server.shutdown()


def test_reflect_mode_asks_for_a_critique_after_the_answer(tmp_path: Path):
    from vector_harness import ToolCall

    session_id = create_session(tmp_path)
    provider = ScriptedProvider(
        turns=[
            ScriptedTurn(content="初稿"),
            ScriptedTurn(
                tool_calls=[
                    ToolCall(
                        id="v1",
                        name="submit_verdict",
                        arguments={"pass": True, "critique": "通过"},
                    )
                ]
            ),
        ]
    )
    server = WebServer(WebSettings(workspace=tmp_path), provider)
    server.start()
    try:
        with httpx.Client(trust_env=False, timeout=None) as client:
            response = client.post(
                f"http://127.0.0.1:{server.port}/api/sessions/{session_id}/messages",
                json={"text": "写一下", "mode": "reflect"},
            )
        assert response.status_code == 200
        assert provider.calls[0]["system"] == DEFAULT_SYSTEM
        assert "submit_verdict" in provider.calls[1]["tools"]
    finally:
        server.shutdown()


def test_stop_ends_the_turn_and_keeps_the_partial_reply(tmp_path: Path):
    session_id = create_session(tmp_path)
    wrote = threading.Event()

    class HangAfterADelta:
        async def stream(self, *, system: str, messages: list, tools: list):
            yield ProviderEvent(kind="text_delta", text="写到一半")
            wrote.set()
            await asyncio.Event().wait()

    server = WebServer(WebSettings(workspace=tmp_path), HangAfterADelta())
    server.start()
    holder: dict = {}

    def post() -> None:
        with httpx.Client(trust_env=False, timeout=None) as client:
            holder["response"] = client.post(
                f"http://127.0.0.1:{server.port}/api/sessions/{session_id}/messages",
                json={"text": "开始", "mode": "react"},
            )

    worker = threading.Thread(target=post)
    worker.start()
    try:
        with httpx.Client(trust_env=False, timeout=5) as client:
            base = f"http://127.0.0.1:{server.port}"
            assert wrote.wait(5)
            stopped = client.post(f"{base}/api/sessions/{session_id}/stop")
            assert stopped.json() == {"stopped": True}
        worker.join(5)
        assert not worker.is_alive()
        assert '"status": "stopped"' in holder["response"].text
        stored = (SESSIONS(tmp_path) / f"{session_id}.jsonl").read_text(
            encoding="utf-8"
        )
        assert "写到一半" in stored
        with httpx.Client(trust_env=False, timeout=5) as client:
            listed = client.get(f"http://127.0.0.1:{server.port}/api/sessions")
        assert listed.json()["running_id"] is None
    finally:
        if worker.is_alive():
            server.request_stop(session_id)
            worker.join(2)
        server.shutdown()


def test_stop_when_idle_reports_false(tmp_path: Path):
    session_id = create_session(tmp_path)
    server = WebServer(WebSettings(workspace=tmp_path), provider=object())
    server.start()
    try:
        with httpx.Client(trust_env=False) as client:
            response = client.post(
                f"http://127.0.0.1:{server.port}/api/sessions/{session_id}/stop"
            )
        assert response.status_code == 200
        assert response.json() == {"stopped": False}
    finally:
        server.shutdown()


def test_unknown_mode_is_a_bad_request(tmp_path: Path):
    session_id = create_session(tmp_path)
    server = WebServer(WebSettings(workspace=tmp_path), provider=object())
    server.start()
    try:
        with httpx.Client(trust_env=False) as client:
            response = client.post(
                f"http://127.0.0.1:{server.port}/api/sessions/{session_id}/messages",
                json={"text": "你好", "mode": "other"},
            )
        assert response.status_code == 400
        assert response.json() == {"error": "bad_request"}
        stored = SESSIONS(tmp_path) / f"{session_id}.jsonl"
        assert stored.read_text(encoding="utf-8") == ""
    finally:
        server.shutdown()


def test_disconnect_finishes_the_turn_and_blocks_a_second_send(tmp_path: Path):
    session_id = create_session(tmp_path)
    gate = threading.Event()

    class WaitInStream:
        async def stream(self, *, system: str, messages: list, tools: list):
            await asyncio.to_thread(gate.wait)
            yield ProviderEvent(kind="text_delta", text="仍会写完")

    server = WebServer(WebSettings(workspace=tmp_path), WaitInStream())
    server.start()
    base = f"http://127.0.0.1:{server.port}"

    def post_and_close() -> None:
        sock = socket.create_connection(("127.0.0.1", server.port))
        payload = b'{"text":"\xe7\xbb\xa7\xe7\xbb\xad"}'
        head = (
            f"POST /api/sessions/{session_id}/messages HTTP/1.1\r\n"
            "Host: 127.0.0.1\r\n"
            "Content-Type: application/json\r\n"
            f"Content-Length: {len(payload)}\r\n"
            "Connection: close\r\n\r\n"
        ).encode("ascii")
        sock.sendall(head + payload)
        data = b""
        while b"\r\n\r\n" not in data:
            chunk = sock.recv(4096)
            if not chunk:
                break
            data += chunk
        # 状态行是 “HTTP/1.0 200 OK”。linger 0 让 close 发 RST，后续写入才会失败。
        assert data.split(b"\r\n", 1)[0].endswith(b"200 OK")
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
        sock.close()

    thread = threading.Thread(target=post_and_close, daemon=True)
    thread.start()
    try:
        thread.join(2)
        assert server.running_id == session_id
        with httpx.Client(trust_env=False) as client:
            busy = client.post(
                f"{base}/api/sessions/{session_id}/messages",
                json={"text": "再来"},
            )
            assert busy.status_code == 409
            assert busy.json() == {"error": "busy"}
            listed = client.get(f"{base}/api/sessions")
            assert listed.json()["running_id"] == session_id
            current = client.get(f"{base}/api/sessions/{session_id}")
            assert current.json()["messages"][0]["content"] == "继续"
        gate.set()
        deadline = time.time() + 2
        while server.running_id is not None and time.time() < deadline:
            time.sleep(0.01)
        assert server.running_id is None
        stored = (SESSIONS(tmp_path) / f"{session_id}.jsonl").read_text(encoding="utf-8")
        assert "仍会写完" in stored
    finally:
        gate.set()
        server.shutdown()


def _skill_file(directory: Path, name: str, description: str) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{name}.md").write_text(
        f"---\nname: {name}\ndescription: {description}\n---\n{name.upper()}_BODY\n",
        encoding="utf-8",
    )


def test_global_skill_management_and_execution_honor_disabled_state(tmp_path: Path):
    workspace_skills = tmp_path / "workspace-skills"
    _skill_file(workspace_skills, "beta", "workspace skill")
    provider = ScriptedProvider(turns=[
        ScriptedTurn(tool_calls=[ToolCall(id="read-global", name="read_skill", arguments={"name": "alpha"})]),
        ScriptedTurn(content="read"),
        ScriptedTurn(content="disabled"),
    ])
    server = WebServer(WebSettings(workspace=tmp_path, skills_dir=workspace_skills), provider)
    server.global_skills.create_skill("alpha", "global skill", "GLOBAL_BODY")
    server.start()
    try:
        with httpx.Client(base_url=f"http://127.0.0.1:{server.port}", trust_env=False) as client:
            management = client.get("/api/configuration/skills")
            assert management.status_code == 200
            assert management.json() == {
                "dir": str(tmp_path / "skills"),
                "skills": [{"name": "alpha", "description": "global skill", "enabled": True}],
            }
            session_id = client.post("/api/sessions").json()["id"]
            endpoint = f"/api/sessions/{session_id}"
            assert client.post(f"{endpoint}/skills", json={"names": ["alpha", "beta"]}).status_code == 200
            assert client.post(f"{endpoint}/messages", json={"text": "read"}).status_code == 200
            assert "- alpha: global skill" in provider.calls[0]["system"]
            assert "- beta: workspace skill" in provider.calls[0]["system"]
            messages = client.get(endpoint).json()["messages"]
            assert any(message.get("tool_call_id") == "read-global" and "GLOBAL_BODY" in message["content"] for message in messages)
            assert client.post("/api/skills/alpha/toggle", json={"enabled": False}).status_code == 200
            assert client.get("/api/configuration/skills").json()["skills"][0]["enabled"] is False
            assert client.get("/api/skills").json() == {"skills": [{"name": "beta", "description": "workspace skill"}]}
            assert client.post(f"{endpoint}/messages", json={"text": "again"}).status_code == 200
            assert "- alpha:" not in provider.calls[2]["system"]
            assert "- beta:" in provider.calls[2]["system"]
    finally:
        server.shutdown()


def test_global_skill_runs_without_workspace_skills(tmp_path: Path):
    provider = ScriptedProvider(turns=[ScriptedTurn(content="ok")])
    server = WebServer(WebSettings(workspace=tmp_path), provider)
    server.global_skills.create_skill("alpha", "global skill", "GLOBAL_BODY")
    server.start()
    try:
        with httpx.Client(base_url=f"http://127.0.0.1:{server.port}", trust_env=False) as client:
            session_id = client.post("/api/sessions").json()["id"]
            assert client.post(f"/api/sessions/{session_id}/messages", json={"text": "read"}).status_code == 200
            assert "- alpha: global skill" in provider.calls[0]["system"]
            assert "read_skill" in provider.calls[0]["tools"]
    finally:
        server.shutdown()


def test_catalog_matches_runtime_when_disabled_global_file_was_removed(tmp_path: Path):
    workspace_skills = tmp_path / "workspace-skills"
    _skill_file(workspace_skills, "alpha", "workspace skill")
    server = WebServer(WebSettings(workspace=tmp_path, skills_dir=workspace_skills), provider=object())
    try:
        server.global_skills.create_skill("alpha", "global skill", "GLOBAL_BODY")
        server.global_skills.set_enabled("alpha", False)
        (tmp_path / "skills" / "alpha.md").unlink()
        assert server.skill_catalog() == []
    finally:
        server.shutdown()


def test_each_session_keeps_its_own_skill(tmp_path: Path):
    skills = tmp_path / "skills"
    _skill_file(skills, "alpha", "first skill")
    _skill_file(skills, "beta", "second skill")
    (skills / "skip.txt").write_text("nope", encoding="utf-8")
    server = WebServer(
        WebSettings(workspace=tmp_path, skills_dir=skills), provider=object()
    )
    server.start()
    try:
        base = f"http://127.0.0.1:{server.port}"
        with httpx.Client(trust_env=False) as client:
            listed = client.get(f"{base}/api/skills")
            assert listed.status_code == 200
            assert listed.json() == {
                "skills": [
                    {"name": "alpha", "description": "first skill"},
                    {"name": "beta", "description": "second skill"},
                ]
            }
            first = client.post(f"{base}/api/sessions").json()["id"]
            second = client.post(f"{base}/api/sessions").json()["id"]
            chosen = client.post(
                f"{base}/api/sessions/{first}/skill",
                json={"name": "beta"},
            )
            assert chosen.status_code == 200
            assert chosen.json() == {"id": first, "skill": "beta"}
            unknown = client.post(
                f"{base}/api/sessions/{first}/skill",
                json={"name": "missing"},
            )
            assert unknown.status_code == 400
            assert unknown.json() == {"error": "unknown_skill"}
            assert client.get(f"{base}/api/sessions/{first}").json()["skill"] == "beta"
            assert client.get(f"{base}/api/sessions/{second}").json()["skill"] is None
            cleared = client.post(
                f"{base}/api/sessions/{first}/skill",
                json={"name": None},
            )
            assert cleared.status_code == 200
            assert cleared.json()["skill"] is None
    finally:
        server.shutdown()


def test_multi_skill_execution_defaults_to_all_and_honors_subset_and_none(tmp_path: Path):
    skills = tmp_path / "skills"
    for name in ["alpha", "beta", "gamma"]:
        _skill_file(skills, name, f"{name} description")
    session_id = create_session(tmp_path)
    provider = ScriptedProvider([
        ScriptedTurn(content="all"),
        ScriptedTurn(tool_calls=[ToolCall(id="read-unselected", name="read_skill", arguments={"name": "gamma"})]),
        ScriptedTurn(content="subset"),
        ScriptedTurn(content="none"),
        ScriptedTurn(content="all again"),
    ])
    server = WebServer(WebSettings(workspace=tmp_path, skills_dir=skills), provider)
    server.start()
    try:
        with httpx.Client(trust_env=False) as client:
            base = f"http://127.0.0.1:{server.port}/api/sessions/{session_id}"
            assert client.post(f"{base}/messages", json={"text": "default"}).status_code == 200
            for name in ["alpha", "beta", "gamma"]:
                assert f"- {name}:" in provider.calls[0]["system"]
            chosen = client.post(f"{base}/skills", json={"names": ["alpha", "beta", "alpha"]})
            assert chosen.json() == {"id": session_id, "skills": ["alpha", "beta"]}
            assert client.post(f"{base}/messages", json={"text": "subset"}).status_code == 200
            assert "- alpha:" in provider.calls[1]["system"]
            assert "- beta:" in provider.calls[1]["system"]
            assert "- gamma:" not in provider.calls[1]["system"]
            messages = client.get(base).json()["messages"]
            assert any(message.get("tool_call_id") == "read-unselected" and "Unknown skill: gamma" in message["content"] for message in messages)
            assert client.post(f"{base}/skills", json={"names": []}).status_code == 200
            assert client.post(f"{base}/messages", json={"text": "none"}).status_code == 200
            assert "read_skill" not in provider.calls[3]["tools"]
            assert "- alpha:" not in provider.calls[3]["system"]
            assert client.post(f"{base}/skills", json={"names": None}).status_code == 200
            _skill_file(skills, "delta", "new skill")
            assert client.post(f"{base}/messages", json={"text": "all again"}).status_code == 200
            assert "- delta: new skill" in provider.calls[4]["system"]
    finally:
        server.shutdown()


def test_multi_skill_selection_survives_restart_and_rejects_invalid_updates(tmp_path: Path):
    skills = tmp_path / "skills"
    for name in ["alpha", "beta"]:
        _skill_file(skills, name, name)
    server = WebServer(WebSettings(workspace=tmp_path, skills_dir=skills), provider=object())
    server.start()
    try:
        with httpx.Client(trust_env=False) as client:
            base = f"http://127.0.0.1:{server.port}"
            first = client.post(f"{base}/api/sessions").json()["id"]
            second = client.post(f"{base}/api/sessions").json()["id"]
            assert client.get(f"{base}/api/sessions/{first}").json()["skills"] is None
            endpoint = f"{base}/api/sessions/{first}/skills"
            assert client.post(endpoint, json={"names": ["alpha", "beta"]}).status_code == 200
            for payload in [{}, {"names": "alpha"}, {"names": [None]}, {"names": [""]}]:
                assert client.post(endpoint, json=payload).status_code == 400
            assert client.post(endpoint, json={"names": ["missing"]}).json() == {"error": "unknown_skill"}
            assert client.post(f"{base}/api/sessions/bad/skills", json={"names": []}).status_code == 400
            assert client.post(f"{base}/api/sessions/{'f' * 32}/skills", json={"names": []}).status_code == 404
            assert server.runs.acquire(first)
            try:
                assert client.post(endpoint, json={"names": []}).status_code == 409
            finally:
                server.runs.release(first)
            listed = client.get(f"{base}/api/sessions").json()["sessions"]
            assert {item["id"]: item["skills"] for item in listed} == {first: ["alpha", "beta"], second: None}
    finally:
        server.shutdown()
    restarted = WebServer(WebSettings(workspace=tmp_path, skills_dir=skills), provider=object())
    restarted.start()
    try:
        with httpx.Client(trust_env=False) as client:
            base = f"http://127.0.0.1:{restarted.port}"
            assert client.get(f"{base}/api/sessions/{first}").json()["skills"] == ["alpha", "beta"]
            assert client.get(f"{base}/api/sessions/{second}").json()["skills"] is None
    finally:
        restarted.shutdown()


def test_turn_prompt_contains_only_the_selected_skill(tmp_path: Path):
    skills = tmp_path / "skills"
    _skill_file(skills, "alpha", "first skill")
    _skill_file(skills, "beta", "second skill")
    session_id = create_session(tmp_path)
    provider = ScriptedProvider(turns=[ScriptedTurn(content="好"), ScriptedTurn(content="好")])
    server = WebServer(
        WebSettings(workspace=tmp_path, skills_dir=skills), provider=provider
    )
    server.start()
    try:
        base = f"http://127.0.0.1:{server.port}"
        with httpx.Client(trust_env=False) as client:
            assert client.post(f"{base}/api/sessions/{session_id}/skills", json={"names": []}).status_code == 200
            bare = client.post(
                f"{base}/api/sessions/{session_id}/messages",
                json={"text": "先不选"},
            )
            assert bare.status_code == 200
            chosen = client.post(
                f"{base}/api/sessions/{session_id}/skill",
                json={"name": "alpha"},
            )
            assert chosen.status_code == 200
            used = client.post(
                f"{base}/api/sessions/{session_id}/messages",
                json={"text": "用 alpha"},
            )
            assert used.status_code == 200
        bare_call, used_call = provider.calls
        assert "alpha" not in bare_call["system"]
        assert "read_skill" not in bare_call["tools"]
        assert "- alpha: first skill" in used_call["system"]
        assert "beta" not in used_call["system"]
        assert "ALPHA_BODY" not in used_call["system"]
        assert "read_skill" in used_call["tools"]
    finally:
        server.shutdown()


def test_workdir_change_keeps_the_session_and_moves_tools(tmp_path: Path):
    home = tmp_path / "home"
    other = tmp_path / "other"
    home.mkdir()
    other.mkdir()
    (other / "nested").mkdir()
    (other / "notes.txt").write_text("x", encoding="utf-8")
    (home / ".vector").mkdir()
    (home / ".vector" / "MEMORY.md").write_text("HOME_MEMORY\n", encoding="utf-8")
    session_id = create_session(home)

    class Capture:
        def __init__(self) -> None:
            self.system = ""
            self.roots: list[Path] = []

        async def stream(self, *, system: str, messages: list, tools: list):
            self.system = system
            self.roots = [tool.root.resolve() for tool in tools if hasattr(tool, "root")]
            yield ProviderEvent(kind="text_delta", text="好")

    provider = Capture()
    server = WebServer(
        WebSettings(workspace=home, config_file=home / "config.toml", memory_path=home / ".vector" / "MEMORY.md"),
        provider=provider,
    )
    server.start()
    try:
        base = f"http://127.0.0.1:{server.port}"
        with httpx.Client(trust_env=False) as client:
            current = client.get(f"{base}/api/workdir")
            assert current.json()["path"] == str(home.resolve())
            listing = client.get(f"{base}/api/dirs", params={"path": str(other)})
            assert listing.status_code == 200
            body = listing.json()
            assert body["path"] == str(other.resolve())
            assert body["parent"] == str(tmp_path.resolve())
            assert body["dirs"] == [{"name": "nested", "path": str((other / "nested").resolve())}]
            assert body["files"] == [{"name": "notes.txt", "path": str((other / "notes.txt").resolve())}]
            missing = client.post(f"{base}/api/workdir", json={"path": str(other / "notes.txt")})
            assert missing.status_code == 400
            assert missing.json() == {"error": "not_a_directory"}
            changed = client.post(f"{base}/api/workdir", json={"path": str(other)})
            assert changed.status_code == 200
            assert changed.json() == {"path": str(other.resolve())}
            assert client.get(f"{base}/api/workdir").json() == changed.json()
            assert client.get(f"{base}/api/dirs").json()["path"] == str(other.resolve())
            listed = client.get(f"{base}/api/sessions").json()["sessions"]
            assert any(item["id"] == session_id for item in listed)
            sent = client.post(
                f"{base}/api/sessions/{session_id}/messages",
                json={"text": "在新目录里干活"},
            )
            assert sent.status_code == 200
        assert "HOME_MEMORY" in provider.system
        assert provider.roots
        assert all(root == other.resolve() for root in provider.roots)
    finally:
        server.shutdown()
    restarted = WebServer(WebSettings(workspace=home, config_file=home / "config.toml"), provider=provider)
    restarted.start()
    try:
        with httpx.Client(trust_env=False) as client:
            base = f"http://127.0.0.1:{restarted.port}"
            assert client.get(f"{base}/api/workdir").json() == {"path": str(other.resolve())}
            assert client.get(f"{base}/api/dirs").json()["path"] == str(other.resolve())
            assert any(item["id"] == session_id for item in client.get(f"{base}/api/sessions").json()["sessions"])
            assert client.post(f"{base}/api/sessions/{session_id}/messages", json={"text": "after restart"}).status_code == 200
            assert all(root == other.resolve() for root in provider.roots)
    finally:
        restarted.shutdown()


def test_workdir_save_failure_keeps_current_directory_and_config(tmp_path: Path, monkeypatch):
    from vector_harness.web import server as web_server

    config = tmp_path / "config.toml"
    config.write_text('model = "demo"\n', encoding="utf-8")
    original = config.read_bytes()
    target = tmp_path / "other"
    target.mkdir()
    server = web_server.WebServer(web_server.WebSettings(workspace=tmp_path, config_file=config), provider=object())

    def fail_save(path, workdir):
        raise PermissionError("read only")

    monkeypatch.setattr(web_server, "save_workdir", fail_save)
    server.start()
    try:
        with httpx.Client(trust_env=False) as client:
            base = f"http://127.0.0.1:{server.port}"
            response = client.post(f"{base}/api/workdir", json={"path": str(target)})
            assert response.status_code == 500
            assert response.json() == {"error": "config_save_failed"}
            assert client.get(f"{base}/api/workdir").json()["path"] == str(tmp_path.resolve())
            assert config.read_bytes() == original
    finally:
        server.shutdown()


def test_workdir_change_is_refused_while_a_turn_is_running(tmp_path: Path):
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()
    session_id = create_session(first)
    gate = threading.Event()

    class HoldAfterDelta:
        async def stream(self, *, system: str, messages: list, tools: list):
            yield ProviderEvent(kind="text_delta", text="好")
            await asyncio.to_thread(gate.wait)

    server = WebServer(WebSettings(workspace=first), provider=HoldAfterDelta())
    server.start()
    seen = threading.Event()

    def read() -> None:
        with httpx.stream(
            "POST",
            f"http://127.0.0.1:{server.port}/api/sessions/{session_id}/messages",
            json={"text": "卡住"},
            timeout=None,
            trust_env=False,
        ) as response:
            assert response.status_code == 200
            for chunk in response.iter_text():
                if "好" in chunk:
                    seen.set()
                    break

    thread = threading.Thread(target=read, daemon=True)
    thread.start()
    assert seen.wait(2)
    try:
        with httpx.Client(trust_env=False) as client:
            refused = client.post(
                f"http://127.0.0.1:{server.port}/api/workdir",
                json={"path": str(second)},
            )
            assert refused.status_code == 409
            assert refused.json() == {"error": "busy"}
            assert client.get(f"http://127.0.0.1:{server.port}/api/workdir").json()["path"] == str(
                first.resolve()
            )
    finally:
        gate.set()
        thread.join(2)
        server.shutdown()


def test_delete_removes_the_session_and_its_skill(tmp_path: Path):
    skills = tmp_path / "skills"
    _skill_file(skills, "alpha", "first skill")
    server = WebServer(
        WebSettings(workspace=tmp_path, skills_dir=skills), provider=object()
    )
    server.start()
    try:
        base = f"http://127.0.0.1:{server.port}"
        with httpx.Client(trust_env=False) as client:
            session_id = client.post(f"{base}/api/sessions").json()["id"]
            other = client.post(f"{base}/api/sessions").json()["id"]
            assert client.post(
                f"{base}/api/sessions/{session_id}/skill", json={"name": "alpha"}
            ).status_code == 200
            escaped = client.delete(f"{base}/api/sessions/%2e%2e%2fsecret")
            assert escaped.status_code == 400
            assert not (tmp_path / "secret").exists()
            missing = client.delete(f"{base}/api/sessions/{'a' * 32}")
            assert missing.status_code == 404
            deleted = client.delete(f"{base}/api/sessions/{session_id}")
            assert deleted.status_code == 200
            assert deleted.json() == {"deleted": True}
            assert client.get(f"{base}/api/sessions/{session_id}").status_code == 404
            directory = SESSIONS(tmp_path)
            assert not (directory / f"{session_id}.jsonl").exists()
            assert not (directory / f"{session_id}.skill").exists()
            assert not (directory / f"{session_id}.skills.json").exists()
            listed = client.get(f"{base}/api/sessions").json()["sessions"]
            assert [item["id"] for item in listed] == [other]
    finally:
        server.shutdown()


def test_delete_is_refused_while_the_session_is_running(tmp_path: Path):
    session_id = create_session(tmp_path)
    gate = threading.Event()

    class HoldAfterDelta:
        async def stream(self, *, system: str, messages: list, tools: list):
            yield ProviderEvent(kind="text_delta", text="好")
            await asyncio.to_thread(gate.wait)

    server = WebServer(WebSettings(workspace=tmp_path), provider=HoldAfterDelta())
    server.start()
    seen = threading.Event()

    def read() -> None:
        with httpx.stream(
            "POST",
            f"http://127.0.0.1:{server.port}/api/sessions/{session_id}/messages",
            json={"text": "卡住"},
            timeout=None,
            trust_env=False,
        ) as response:
            assert response.status_code == 200
            for chunk in response.iter_text():
                if "好" in chunk:
                    seen.set()
                    break

    thread = threading.Thread(target=read, daemon=True)
    thread.start()
    assert seen.wait(2)
    try:
        with httpx.Client(trust_env=False) as client:
            refused = client.delete(
                f"http://127.0.0.1:{server.port}/api/sessions/{session_id}"
            )
            assert refused.status_code == 409
            assert refused.json() == {"error": "busy"}
            assert (
                SESSIONS(tmp_path) / f"{session_id}.jsonl"
            ).is_file()
    finally:
        gate.set()
        thread.join(2)
        server.shutdown()


def test_user_text_and_reply_each_record_when_they_were_written(tmp_path: Path):
    session_id = create_session(tmp_path)
    provider = ScriptedProvider(turns=[ScriptedTurn(content="返回的文字")])
    server = WebServer(WebSettings(workspace=tmp_path), provider=provider)
    server.start()
    try:
        base = f"http://127.0.0.1:{server.port}"
        before = time.time()
        with httpx.Client(trust_env=False) as client:
            sent = client.post(
                f"{base}/api/sessions/{session_id}/messages",
                json={"text": "用户的文字"},
            )
            assert sent.status_code == 200
            after = time.time()
            messages = client.get(f"{base}/api/sessions/{session_id}").json()["messages"]
        user = messages[0]
        reply = messages[-1]
        assert user["role"] == "user" and user["content"] == "用户的文字"
        assert reply["role"] == "assistant" and reply["content"] == "返回的文字"
        assert before <= user["created_at"] <= reply["created_at"] <= after
    finally:
        server.shutdown()


def test_a_turn_records_when_it_started_and_how_long_it_took(tmp_path: Path):
    session_id = create_session(tmp_path)
    provider = ScriptedProvider(turns=[ScriptedTurn(content="好")])
    server = WebServer(WebSettings(workspace=tmp_path), provider=provider)
    server.start()
    try:
        base = f"http://127.0.0.1:{server.port}"
        before = time.time()
        with httpx.Client(trust_env=False) as client:
            sent = client.post(
                f"{base}/api/sessions/{session_id}/messages",
                json={"text": "开始"},
            )
            assert sent.status_code == 200
            after = time.time()
            listed = client.get(f"{base}/api/sessions").json()["sessions"]
            body = client.get(f"{base}/api/sessions/{session_id}").json()
        assert len(listed) == 1
        started = listed[0]["started_at"]
        duration = listed[0]["duration_ms"]
        assert isinstance(started, float)
        assert before <= started <= after
        assert isinstance(duration, int) and duration >= 0
        assert body["started_at"] == started
        assert body["duration_ms"] == duration
    finally:
        server.shutdown()


def test_file_preview_and_image_inline(tmp_path: Path):
    notes = tmp_path / "notes.txt"
    notes.write_text("你好", encoding="utf-8")
    image = tmp_path / "pic.png"
    image.write_bytes(b"\x89PNG\r\n")
    server = WebServer(WebSettings(workspace=tmp_path), provider=object())
    server.start()
    try:
        base = f"http://127.0.0.1:{server.port}"
        with httpx.Client(trust_env=False) as client:
            text = client.get(f"{base}/api/file", params={"path": str(notes)})
            assert text.status_code == 200
            assert text.json()["kind"] == "text"
            assert text.json()["text"] == "你好"
            meta = client.get(f"{base}/api/file", params={"path": str(image)})
            assert meta.json()["kind"] == "image"
            assert meta.json()["media_type"] == "image/png"
            inline = client.get(f"{base}/api/file/bytes", params={"path": str(image), "inline": "1"})
            assert inline.status_code == 200
            assert inline.headers["content-type"].startswith("image/png")
            assert inline.content == b"\x89PNG\r\n"
            assert "attachment" not in inline.headers.get("content-disposition", "")
    finally:
        server.shutdown()


def test_svg_preview_and_download_use_safe_response_headers(tmp_path: Path):
    image = tmp_path / "小猫 #1.SVG"
    content = b'<svg xmlns="http://www.w3.org/2000/svg" width="80" height="60"><script>alert(1)</script><rect width="80" height="60" fill="orange"/></svg>'
    image.write_bytes(content)
    server = WebServer(WebSettings(workspace=tmp_path), provider=object())
    server.start()
    try:
        base = f"http://127.0.0.1:{server.port}"
        with httpx.Client(trust_env=False) as client:
            meta = client.get(f"{base}/api/file", params={"path": str(image)})
            assert meta.json()["kind"] == "image"
            assert meta.json()["media_type"] == "image/svg+xml"
            inline = client.get(f"{base}/api/file/bytes", params={"path": str(image), "inline": "1"})
            assert inline.status_code == 200
            assert inline.headers["content-type"] == "image/svg+xml"
            assert inline.content == content
            assert "sandbox" in inline.headers["content-security-policy"]
            assert "default-src 'none'" in inline.headers["content-security-policy"]
            assert inline.headers["x-content-type-options"] == "nosniff"
            saved = client.get(f"{base}/api/file/bytes", params={"path": str(image)})
            assert saved.status_code == 200
            assert saved.content == content
            assert saved.headers["content-type"] == "application/octet-stream"
            assert "attachment; filename*=UTF-8''" in saved.headers["content-disposition"]
            assert "%23" in saved.headers["content-disposition"]
    finally:
        server.shutdown()


@pytest.mark.parametrize("suffix", [".png", ".svg"])
def test_oversize_image_downloads_but_does_not_inline(tmp_path: Path, suffix: str):
    image = tmp_path / f"big{suffix}"
    image.write_bytes(b"x" * (2 * 1024 * 1024 + 1))
    server = WebServer(WebSettings(workspace=tmp_path), provider=object())
    server.start()
    try:
        base = f"http://127.0.0.1:{server.port}"
        with httpx.Client(trust_env=False) as client:
            meta = client.get(f"{base}/api/file", params={"path": str(image)})
            assert meta.json()["kind"] == "too_large"
            inline = client.get(f"{base}/api/file/bytes", params={"path": str(image), "inline": "1"})
            assert inline.status_code == 413
            assert inline.json() == {"error": "too_large"}
            saved = client.get(f"{base}/api/file/bytes", params={"path": str(image)})
            assert saved.status_code == 200
            assert saved.content == b"x" * (2 * 1024 * 1024 + 1)
            assert "attachment" in saved.headers["content-disposition"].lower()
    finally:
        server.shutdown()


def test_directory_and_other_file_are_not_preview_bytes(tmp_path: Path):
    (tmp_path / "data.bin").write_bytes(b"\x00\x01")
    server = WebServer(WebSettings(workspace=tmp_path), provider=object())
    server.start()
    try:
        base = f"http://127.0.0.1:{server.port}"
        with httpx.Client(trust_env=False) as client:
            folder = client.get(f"{base}/api/file", params={"path": str(tmp_path)})
            assert folder.status_code == 400
            assert folder.json() == {"error": "not_a_file"}
            other = client.get(f"{base}/api/file", params={"path": str(tmp_path / "data.bin")})
            assert other.json()["kind"] == "unsupported"
            missing = client.get(f"{base}/api/file", params={"path": str(tmp_path / "nope.txt")})
            assert missing.status_code == 404
    finally:
        server.shutdown()


def test_rename_rejects_unsafe_names_and_moves_a_file(tmp_path: Path):
    source = tmp_path / "old.txt"
    source.write_text("x", encoding="utf-8")
    server = WebServer(WebSettings(workspace=tmp_path), provider=object())
    server.start()
    try:
        base = f"http://127.0.0.1:{server.port}"
        with httpx.Client(trust_env=False) as client:
            for name in ("../x", "a/b", "a\\b", "", ".", ".."):
                rejected = client.post(f"{base}/api/file/rename", json={"path": str(source), "name": name})
                assert rejected.status_code == 400
                assert rejected.json() == {"error": "bad_name"}
            assert source.is_file()
            moved = client.post(f"{base}/api/file/rename", json={"path": str(source), "name": "new.txt"})
            assert moved.status_code == 200
            assert moved.json()["name"] == "new.txt"
            assert (tmp_path / "new.txt").read_text(encoding="utf-8") == "x"
            nested = tmp_path / "nested"
            nested.mkdir()
            renamed_dir = client.post(f"{base}/api/file/rename", json={"path": str(nested), "name": "moved"})
            assert renamed_dir.status_code == 200
            assert (tmp_path / "moved").is_dir()
            again = client.post(
                f"{base}/api/file/rename",
                json={"path": str(tmp_path / "new.txt"), "name": "new.txt"},
            )
            assert again.status_code == 409
            for name in ("C:evil.txt", "foo:bar", "....", ".. "):
                escaped = client.post(
                    f"{base}/api/file/rename",
                    json={"path": str(tmp_path / "new.txt"), "name": name},
                )
                assert escaped.status_code == 400
                assert escaped.json() == {"error": "bad_name"}
            assert (tmp_path / "new.txt").is_file()
    finally:
        server.shutdown()


def test_delete_tree_symlink_and_root(tmp_path: Path):
    folder = tmp_path / "folder"
    folder.mkdir()
    (folder / "inside.txt").write_text("x", encoding="utf-8")
    target = tmp_path / "target"
    target.mkdir()
    (target / "keep.txt").write_text("keep", encoding="utf-8")
    link = tmp_path / "link"
    link_ready = True
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError:
        link_ready = False
    server = WebServer(WebSettings(workspace=tmp_path), provider=object())
    server.start()
    try:
        base = f"http://127.0.0.1:{server.port}"
        with httpx.Client(trust_env=False) as client:
            if link_ready:
                removed_link = client.request("DELETE", f"{base}/api/file", json={"path": str(link)})
                assert removed_link.status_code == 200
                assert not link.exists()
                assert (target / "keep.txt").read_text(encoding="utf-8") == "keep"
            removed = client.request("DELETE", f"{base}/api/file", json={"path": str(folder)})
            assert removed.status_code == 200
            assert not folder.exists()
            root = client.request("DELETE", f"{base}/api/file", json={"path": str(Path(tmp_path.anchor))})
            assert root.status_code == 400
            assert root.json() == {"error": "bad_path"}
            assert Path(tmp_path.anchor).exists()
    finally:
        server.shutdown()


def _make_directory_link(link: Path, target: Path) -> None:
    if os.name == "nt":
        completed = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(target)],
            capture_output=True,
            text=True,
            check=False,
        )
        if completed.returncode != 0:
            pytest.skip(completed.stderr.strip() or completed.stdout.strip() or "mklink failed")
        return
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError as exc:
        pytest.skip(str(exc))


def test_listed_directory_link_does_not_follow_on_delete_or_rename(tmp_path: Path):
    target = tmp_path / "target"
    target.mkdir()
    (target / "keep.txt").write_text("keep", encoding="utf-8")
    link = tmp_path / "link"
    other = tmp_path / "other"
    _make_directory_link(link, target)
    _make_directory_link(other, target)
    server = WebServer(WebSettings(workspace=tmp_path), provider=object())
    server.start()
    try:
        base = f"http://127.0.0.1:{server.port}"
        with httpx.Client(trust_env=False) as client:
            listing = client.get(f"{base}/api/dirs", params={"path": str(tmp_path)})
            assert listing.status_code == 200
            by_name = {item["name"]: item["path"] for item in listing.json()["dirs"]}
            assert Path(by_name["link"]) == link
            assert Path(by_name["other"]) == other
            removed = client.request("DELETE", f"{base}/api/file", json={"path": by_name["link"]})
            assert removed.status_code == 200
            assert not link.exists()
            assert (target / "keep.txt").read_text(encoding="utf-8") == "keep"
            renamed = client.post(
                f"{base}/api/file/rename",
                json={"path": by_name["other"], "name": "renamed-link"},
            )
            assert renamed.status_code == 200
            assert (tmp_path / "renamed-link").exists()
            assert target.is_dir()
            assert (target / "keep.txt").is_file()
    finally:
        server.shutdown()


def test_case_only_rename_keeps_the_file(tmp_path: Path):
    source = tmp_path / "Old.txt"
    source.write_text("x", encoding="utf-8")
    server = WebServer(WebSettings(workspace=tmp_path), provider=object())
    server.start()
    try:
        base = f"http://127.0.0.1:{server.port}"
        with httpx.Client(trust_env=False) as client:
            changed = client.post(f"{base}/api/file/rename", json={"path": str(source), "name": "old.txt"})
            if os.name == "nt":
                assert changed.status_code == 200
                assert (tmp_path / "old.txt").read_text(encoding="utf-8") == "x"
            else:
                assert changed.status_code == 200
                assert (tmp_path / "old.txt").read_text(encoding="utf-8") == "x"
                assert source.is_file()
    finally:
        server.shutdown()


def test_failed_tree_delete_is_not_reported_as_missing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    folder = tmp_path / "folder"
    folder.mkdir()
    (folder / "inside.txt").write_text("x", encoding="utf-8")

    def locked(path: Path) -> None:
        raise OSError("locked")

    monkeypatch.setattr("vector_harness.web.files.shutil.rmtree", locked)
    server = WebServer(WebSettings(workspace=tmp_path), provider=object())
    server.start()
    try:
        base = f"http://127.0.0.1:{server.port}"
        with httpx.Client(trust_env=False) as client:
            removed = client.request("DELETE", f"{base}/api/file", json={"path": str(folder)})
            assert removed.status_code == 500
            assert removed.json() == {"error": "delete_failed"}
            assert (folder / "inside.txt").is_file()
    finally:
        server.shutdown()
