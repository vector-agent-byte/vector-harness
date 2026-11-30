import asyncio
import gc
import io
import json
import threading
import time
import weakref
from email.message import Message

import pytest

from tests.scripted import ScriptedProvider, ScriptedTurn
from tests.test_task_http import api
from vector_harness.agent.application.errors import ServiceError
from vector_harness.agent.types import ProviderEvent
from vector_harness.web.routes.streaming import stream_run


class RecordingHandler:
    def __init__(self, preference: str | None = "respond-async"):
        self.headers = Message()
        if preference is not None:
            self.headers["Prefer"] = preference
        self.wfile = io.BytesIO()
        self.statuses = []
        self.response_headers = {}
        self.writers = []

    def send_response(self, status):
        self.statuses.append(status)
        self.writers.append(threading.current_thread())

    def send_header(self, name, value):
        self.response_headers[name] = value

    def end_headers(self):
        pass


def wait_until(predicate):
    deadline = time.monotonic() + 5
    while not predicate():
        assert time.monotonic() < deadline, "worker did not reach the expected state"
        time.sleep(0.01)


def assert_accepted(handler):
    assert handler.statuses == [202]
    body = handler.wfile.getvalue()
    assert json.loads(body) == {"accepted": True}
    assert handler.response_headers["Content-Type"] == "application/json; charset=utf-8"
    assert int(handler.response_headers["Content-Length"]) == len(body)


@pytest.mark.parametrize("preference", [
    "respond-async", "wait=10, RESPOND-ASYNC", " respond-async ; reason=busy ",
])
def test_fast_async_completion_returns_bounded_json(preference):
    handler = RecordingHandler(preference)
    workers = []

    def execute(emit, ready, snapshot):
        workers.append(threading.current_thread())
        ready()
        emit(ProviderEvent(kind="text_delta", text="not streamed"))
        snapshot({"kind": "task_snapshot"})
        return "complete", "done"

    stream_run(handler, execute)
    assert_accepted(handler)
    assert workers[0] is not threading.current_thread()
    assert workers[0].daemon
    workers[0].join(5)
    assert not workers[0].is_alive()
    assert handler.writers == [threading.current_thread()]


@pytest.mark.parametrize("preference", [None, "wait=10", "x-respond-async", "respond-async=false"])
def test_default_and_unrelated_preferences_keep_legacy_stream(preference):
    handler = RecordingHandler(preference)
    workers = []

    def execute(emit, ready, snapshot):
        workers.append(threading.current_thread())
        ready()
        emit(ProviderEvent(kind="text_delta", text="streamed"))
        snapshot({"kind": "task_snapshot"})
        return "complete", "done"

    stream_run(handler, execute)
    assert handler.statuses == [200]
    assert handler.response_headers["Content-Type"] == "text/event-stream"
    events = [json.loads(line[6:]) for line in handler.wfile.getvalue().decode().splitlines() if line]
    assert [event["kind"] for event in events] == ["text_delta", "task_snapshot", "run_result"]
    assert events[-1]["status"] == "complete"
    assert workers == [threading.current_thread()]


def test_async_waits_for_admission_then_releases_handler_without_waiting_for_completion():
    handler = RecordingHandler()
    handler_ref = weakref.ref(handler)
    entering = threading.Event()
    admit = threading.Event()
    finish = threading.Event()
    workers = []

    def execute(emit, ready, snapshot):
        workers.append(threading.current_thread())
        entering.set()
        assert admit.wait(5)
        ready()
        assert finish.wait(5)
        emit(ProviderEvent(kind="text_delta", text="discarded after response"))
        snapshot({"kind": "task_snapshot"})
        return "complete", "done"

    request = threading.Thread(target=stream_run, args=(handler, execute), daemon=True)
    request.start()
    try:
        assert entering.wait(5)
        assert request.is_alive()
        assert handler.statuses == []
        admit.set()
        request.join(1)
        assert not request.is_alive(), "HTTP handler must return while execution continues"
        assert_accepted(handler)
        assert handler.writers == [request]
        assert workers[0].is_alive()
        del handler
        gc.collect()
        assert handler_ref() is None, "async execution must not retain the HTTP handler"
    finally:
        admit.set()
        finish.set()
        request.join(5)
        for worker in workers:
            worker.join(5)


@pytest.mark.parametrize("error", [ServiceError("busy"), ServiceError("bad_request"),
                                   ServiceError("not_found"), OSError("storage failed"),
                                   SystemExit("worker exited")])
def test_pre_ready_errors_propagate_without_writing_http(error):
    handler = RecordingHandler()

    def execute(emit, ready, snapshot):
        raise error

    with pytest.raises(type(error)) as caught:
        stream_run(handler, execute)
    assert caught.value is error
    assert handler.statuses == []
    assert handler.wfile.getvalue() == b""


def test_return_without_ready_fails_promptly_instead_of_hanging():
    handler = RecordingHandler()
    errors = []

    def request_run():
        try:
            stream_run(handler, lambda emit, ready, snapshot: ("error", "not admitted"))
        except Exception as error:
            errors.append(error)

    request = threading.Thread(target=request_run, daemon=True)
    request.start()
    request.join(1)
    assert not request.is_alive()
    assert len(errors) == 1
    assert isinstance(errors[0], RuntimeError)
    assert handler.statuses == []


def test_post_ready_error_is_logged_without_changing_accepted_response(caplog):
    handler = RecordingHandler()
    workers = []

    def execute(emit, ready, snapshot):
        workers.append(threading.current_thread())
        ready()
        raise ValueError("failure after admission")

    with caplog.at_level("ERROR", logger="vector_harness.web"):
        stream_run(handler, execute)
        if workers[0] is not threading.current_thread():
            workers[0].join(5)
    assert_accepted(handler)
    assert "failure after admission" in caplog.text
    assert handler.writers == [threading.current_thread()]


class WaitingProvider:
    async def stream(self, *, system, messages, tools):
        yield ProviderEvent(kind="text_delta", text="independent partial output")
        await asyncio.Event().wait()


def async_post(client, endpoint, body):
    with client.stream("POST", endpoint, json=body, headers={"Prefer": "respond-async"}) as response:
        assert response.status_code == 202
        response.read()
        assert response.json() == {"accepted": True}
        assert int(response.headers["content-length"]) == len(response.content)
        assert response.headers["content-type"] == "application/json; charset=utf-8"


def test_more_than_six_async_runs_overlap_and_stop_independently(tmp_path):
    with api(tmp_path, WaitingProvider()) as (server, client):
        agent_ids = [client.post("/api/sessions").json()["id"] for _ in range(6)]
        research = client.post("/api/deepresearch/tasks", json={"topic": "async"}).json()["id"]
        config = client.get("/api/autoresearch/options").json()["defaults"]
        config.update(dataPath="train.csv", target="label", description="async")
        modeling = client.post("/api/autoresearch/tasks", json={"config": config}).json()["id"]
        requests = [(session_id, f"/api/sessions/{session_id}/messages", {"text": "run"})
                    for session_id in agent_ids]
        requests.extend([(research, f"/api/deepresearch/tasks/{research}/run", {}),
                         (modeling, f"/api/autoresearch/tasks/{modeling}/run", {})])
        session_ids = {session_id for session_id, _, _ in requests}
        try:
            for session_id, endpoint, body in requests:
                async_post(client, endpoint, body)
                assert session_id in server.runs.running_ids
                assert server.metadata.read(session_id)["status"] == "running"
                assert server.runs.runtime_snapshot(session_id)["worker_active"]
            assert server.runs.running_ids == session_ids
            for session_id, endpoint, body in requests:
                response = client.post(endpoint, json=body, headers={"Prefer": "respond-async"})
                assert response.status_code == 409
                assert response.json() == {"error": "busy"}
            stopped = agent_ids[0]
            wait_until(lambda: server.runs.runtime_snapshot(stopped)["phase"] == "waiting_model")
            assert server.runs.runtime_snapshot(stopped)["sequence"] > 0
            assert client.post(f"/api/sessions/{stopped}/stop").json() == {"stopped": True}
            wait_until(lambda: stopped not in server.runs.running_ids)
            assert server.runs.running_ids == session_ids - {stopped}
            assert server.metadata.read(stopped)["status"] == "stopped"
            assert not server.runs.runtime_snapshot(stopped)["worker_active"]
            messages = client.get(f"/api/sessions/{stopped}").json()["messages"]
            assert any(message.get("content") == "run" for message in messages)
        finally:
            for session_id in session_ids:
                server.runs.stop(session_id)
            wait_until(lambda: not server.runs.running_ids)


def test_shutdown_cancels_async_workers(tmp_path):
    with api(tmp_path, WaitingProvider()) as (server, client):
        session_ids = [client.post("/api/sessions").json()["id"] for _ in range(2)]
        for session_id in session_ids:
            async_post(client, f"/api/sessions/{session_id}/messages", {"text": "run"})
        server.shutdown()
        assert not server.runs.running_ids
        assert all(server.metadata.read(session_id)["status"] == "stopped" for session_id in session_ids)


def test_shutdown_waits_for_async_finalization(tmp_path):
    started = threading.Event()
    finalizing = threading.Event()
    finish = threading.Event()

    class DelayedFinalizationProvider:
        async def stream(self, *, system, messages, tools):
            started.set()
            try:
                yield ProviderEvent(kind="text_delta", text="pending finalization")
                await asyncio.Event().wait()
            finally:
                finalizing.set()
                await asyncio.to_thread(finish.wait)

    with api(tmp_path, DelayedFinalizationProvider()) as (server, client):
        session_id = client.post("/api/sessions").json()["id"]
        async_post(client, f"/api/sessions/{session_id}/messages", {"text": "run"})
        assert started.wait(5)
        shutdown = threading.Thread(target=server.shutdown, daemon=True)
        shutdown.start()
        try:
            assert finalizing.wait(5)
            shutdown.join(1)
            assert shutdown.is_alive(), "shutdown returned before async finalization completed"
            assert server.metadata.read(session_id)["status"] == "running"
            finish.set()
            shutdown.join(5)
            assert not shutdown.is_alive()
            assert not server.runs.running_ids
            assert server.metadata.read(session_id)["status"] == "stopped"
            assert not server.runs.runtime_snapshot(session_id)["worker_active"]
        finally:
            finish.set()
            shutdown.join(5)
            wait_until(lambda: not server.runs.running_ids)


def test_async_http_pre_ready_failures_keep_status_and_release_admission(tmp_path):
    with api(tmp_path) as (server, client):
        research = client.post("/api/deepresearch/tasks", json={"topic": "async"}).json()["id"]
        missing = "0" * 32
        cases = [
            (f"/api/deepresearch/tasks/{research}/messages", {"text": " "}, 400, "bad_request"),
            (f"/api/deepresearch/tasks/{missing}/run", {}, 404, "not_found"),
            (f"/api/sessions/{missing}/messages", {"text": "run"}, 404, "not_found"),
            (f"/api/sessions/{research}/messages", {"text": 1}, 400, "bad_request"),
        ]
        for endpoint, body, status, code in cases:
            response = client.post(endpoint, json=body, headers={"Prefer": "respond-async"})
            assert response.status_code == status
            assert response.json() == {"error": code}
            assert not server.runs.running_ids
        assert server.metadata.read(research)["status"] == "idle"


def test_fast_async_http_completion_persists_results(tmp_path):
    with api(tmp_path, ScriptedProvider([ScriptedTurn(content="async result")])) as (server, client):
        session_id = client.post("/api/deepresearch/tasks", json={"topic": "async"}).json()["id"]
        async_post(client, f"/api/deepresearch/tasks/{session_id}/run", {})
        wait_until(lambda: not server.runs.running_ids)
        detail = client.get(f"/api/deepresearch/tasks/{session_id}").json()
        assert detail["task"]["status"] == "completed"
        assert "async result" in detail["task"]["report"]
        assert detail["runtime"]["worker_active"] is False
