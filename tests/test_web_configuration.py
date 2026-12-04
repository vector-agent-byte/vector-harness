import asyncio
import json
import threading
import tomllib
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from vector_harness.agent.core.session import Session
from vector_harness.agent.infrastructure.sessions import (
    create_session,
    _sessions_dir as SESSIONS,
)
from vector_harness.agent.infrastructure.runs import _RunHandle
from vector_harness.agent.types import ProviderEvent
from vector_harness.web.server import WebServer, WebSettings


@pytest.fixture
def configuration_server(tmp_path):
    config = tmp_path / "settings" / "config.toml"
    config.parent.mkdir()
    config.write_text(
        '# Keep this comment\napi_key = "file-key" # credential\n'
        'base_url = "https://file.example/v1"\nmodel = "file-model"\n'
        'log_llm_messages = false\n\n[custom]\nvalue = 42\n', encoding="utf-8",
    )
    provider = SimpleNamespace(api_key="active-key", base_url="https://active.example/v1",
                               model="active-model", log_messages=False)
    server = WebServer(WebSettings(workspace=tmp_path, config_file=config), provider)
    server.start()
    with httpx.Client(base_url=f"http://127.0.0.1:{server.port}", trust_env=False) as client:
        yield server, client, config
    server.shutdown()


def settings_payload(server, **changes):
    return {
        "api_key": "new-key", "base_url": "https://new.example/v1", "model": "new-model",
        "fallback_api_key": "", "fallback_base_url": "", "fallback_model": "",
        "workdir": str(server.settings.workspace), "log_llm_messages": True,
        "visibility_agent": True, "visibility_deepresearch": True,
        "visibility_modeling": True, "visibility_configuration": True,
        "brand_name": "Vector Harness", "home_title": "从一个想法，\n开始下一步。",
        "home_intro": "对话协作、深入研究、自动建模。\n选择适合的工作方式，让任务在这里向前推进。",
        **changes,
    }


def test_reads_effective_settings_without_cache(configuration_server):
    server, client, config = configuration_server
    response = client.get("/api/configuration")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {
        "config_path": str(config), "api_key": "active-key", "base_url": "https://active.example/v1",
        "model": "active-model", "fallback_api_key": "", "fallback_base_url": "", "fallback_model": "",
        "workdir": str(server.workdir), "log_llm_messages": False,
        "visibility_agent": True, "visibility_deepresearch": True,
        "visibility_modeling": True, "visibility_configuration": True,
        "brand_name": "Vector Harness", "home_title": "从一个想法，\n开始下一步。",
        "home_intro": "对话协作、深入研究、自动建模。\n选择适合的工作方式，让任务在这里向前推进。",
    }


def test_save_preserves_toml_and_updates_only_future_agents(configuration_server):
    server, client, config = configuration_server
    target = server.settings.workspace / "new-workdir"
    target.mkdir()
    old_provider = server.provider
    session_id = create_session(server.settings.workspace)
    server.runs.agent_factory = lambda **kwargs: SimpleNamespace(**kwargs, loop=SimpleNamespace(tools=[]))
    session = Session(SESSIONS(server.settings.workspace) / f"{session_id}.jsonl")
    _handle = _RunHandle(cancel=threading.Event(), processes=[], process_lock=threading.Lock())
    old_agent = server.runs._build(session=session, handle=_handle, plan=False, reflect=False)
    server.runs.acquire(session_id)
    try:
        response = client.post("/api/configuration", json=settings_payload(server, workdir=str(target)))
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        assert server.runs.running_id == session_id
    finally:
        server.runs.release(session_id)
    new_agent = server.runs._build(session=session, handle=_handle, plan=False, reflect=False)
    assert old_agent.provider is old_provider
    assert old_agent.workspace == server.settings.workspace
    assert old_provider.model == "active-model"
    assert new_agent.provider is server.provider is server.runs.provider
    assert new_agent.provider is not old_provider
    assert new_agent.provider.model == "new-model"
    assert new_agent.provider.api_key == "new-key"
    assert new_agent.provider.log_messages is True
    assert new_agent.workspace == server.workdir == target
    text = config.read_text(encoding="utf-8")
    assert "# Keep this comment" in text and "# credential" in text
    parsed = tomllib.loads(text)
    assert parsed["custom"] == {"value": 42}
    assert parsed["model"] == "new-model"
    assert parsed["visibility"] == {"agent": True, "deepresearch": True,
                                    "modeling": True, "configuration": True}
    assert Path(parsed["workdir"]) == target
    assert client.get("/api/sessions").json()["model"] == "new-model"
    assert client.get("/api/workdir").json()["path"] == str(target)
    assert client.get("/api/configuration").json() == response.json()


def test_save_writes_replaces_and_clears_fallback_model(configuration_server):
    server, client, config = configuration_server
    fallback = {"fallback_api_key": "fallback-key", "fallback_base_url": "https://fallback.example/v1",
                "fallback_model": "fallback-model"}
    response = client.post("/api/configuration", json=settings_payload(server, **fallback))
    assert response.status_code == 200
    assert response.json()["fallback_model"] == "fallback-model"
    text = config.read_text(encoding="utf-8")
    assert "# Keep this comment" in text
    parsed = tomllib.loads(text)
    assert parsed["fallback"] == {"api_key": "fallback-key", "base_url": "https://fallback.example/v1",
                                  "model": "fallback-model"}
    assert parsed["custom"] == {"value": 42}
    assert client.get("/api/configuration").json() == response.json()
    replaced = client.post("/api/configuration", json=settings_payload(
        server, **{**fallback, "fallback_model": "other-model"}))
    assert replaced.status_code == 200
    assert tomllib.loads(config.read_text(encoding="utf-8"))["fallback"]["model"] == "other-model"
    cleared = client.post("/api/configuration", json=settings_payload(server))
    assert cleared.status_code == 200
    assert [cleared.json()[field] for field in
            ("fallback_api_key", "fallback_base_url", "fallback_model")] == ["", "", ""]
    assert "fallback" not in tomllib.loads(config.read_text(encoding="utf-8"))
    assert server.provider.model == "new-model"
    omitted = {key: value for key, value in settings_payload(server).items()
               if not key.startswith("fallback_")}
    assert client.post("/api/configuration", json=omitted).status_code == 200


@pytest.mark.parametrize("changes,field", [
    ({"api_key": "  "}, "api_key"),
    ({"api_key": 12}, "api_key"),
    ({"model": ""}, "model"),
    ({"base_url": "file:///tmp/key"}, "base_url"),
    ({"base_url": "https://"}, "base_url"),
    ({"base_url": "https://host:bad/v1"}, "base_url"),
    ({"workdir": "missing-directory"}, "workdir"),
    ({"log_llm_messages": "false"}, "log_llm_messages"),
    ({"visibility_agent": "false"}, "visibility_agent"),
    ({"visibility_configuration": 0}, "visibility_configuration"),
    ({"fallback_api_key": "key"}, "fallback_base_url"),
    ({"fallback_model": "fallback-model"}, "fallback_api_key"),
    ({"fallback_api_key": "key", "fallback_base_url": "https://host:bad/v1", "fallback_model": "m"},
     "fallback_base_url"),
    ({"fallback_api_key": 1, "fallback_base_url": "https://fb.example/v1", "fallback_model": "m"},
     "fallback_api_key"),
])
def test_invalid_values_leave_file_and_runtime_unchanged(configuration_server, changes, field):
    server, client, config = configuration_server
    before = config.read_bytes()
    provider = server.provider
    response = client.post("/api/configuration", json=settings_payload(server, **changes))
    assert response.status_code == 400
    assert field in response.json()["fields"]
    assert config.read_bytes() == before
    assert server.provider is provider
    assert server.runs.provider is provider
    assert server.workdir == server.settings.workspace


def test_visibility_toggles_persist_to_toml_and_survive_updates(configuration_server):
    server, client, config = configuration_server
    hidden = {"visibility_agent": False, "visibility_deepresearch": False,
              "visibility_modeling": True, "visibility_configuration": False}
    response = client.post("/api/configuration", json=settings_payload(server, **hidden))
    assert response.status_code == 200
    assert [response.json()[field] for field in
            ("visibility_agent", "visibility_deepresearch", "visibility_modeling",
             "visibility_configuration")] == [False, False, True, False]
    text = config.read_text(encoding="utf-8")
    assert "# Keep this comment" in text
    parsed = tomllib.loads(text)
    assert parsed["visibility"] == {"agent": False, "deepresearch": False,
                                    "modeling": True, "configuration": False}
    assert parsed["custom"] == {"value": 42}
    assert client.get("/api/configuration").json()["visibility_configuration"] is False
    assert client.get("/api/workdir").status_code == 200
    assert tomllib.loads(config.read_text(encoding="utf-8"))["visibility"]["agent"] is False
    restored = client.post("/api/configuration", json=settings_payload(server))
    assert restored.status_code == 200
    assert all(restored.json()[field] for field in
               ("visibility_agent", "visibility_deepresearch", "visibility_modeling",
                "visibility_configuration"))
    assert tomllib.loads(config.read_text(encoding="utf-8"))["visibility"] == {
        "agent": True, "deepresearch": True, "modeling": True, "configuration": True}


def test_malformed_visibility_values_fall_back_to_visible(configuration_server):
    server, client, config = configuration_server
    config.write_text(config.read_text(encoding="utf-8")
                      + '\n[visibility]\nagent = "no"\ndeepresearch = false\n', encoding="utf-8")
    body = client.get("/api/configuration").json()
    assert body["visibility_agent"] is True
    assert body["visibility_deepresearch"] is False
    assert body["visibility_modeling"] is True
    assert body["visibility_configuration"] is True


def test_branding_persists_to_toml_and_defaults_are_used_when_absent(configuration_server):
    server, client, config = configuration_server
    assert client.get("/api/configuration").json()["brand_name"] == "Vector Harness"
    branding = {"brand_name": "North Star", "home_title": "今天，\n先把一件事做完。",
                "home_intro": "把想法交给工作区。\n让任务自己往前走。"}
    response = client.post("/api/configuration", json=settings_payload(server, **branding))
    assert response.status_code == 200
    assert [response.json()[field] for field in ("brand_name", "home_title", "home_intro")] == [
        branding["brand_name"], branding["home_title"], branding["home_intro"]]
    parsed = tomllib.loads(config.read_text(encoding="utf-8"))
    assert parsed["brand_name"] == "North Star"
    assert parsed["home_title"] == "今天，\n先把一件事做完。"
    assert parsed["custom"] == {"value": 42}
    assert client.get("/api/configuration").json()["home_intro"] == branding["home_intro"]
    trimmed = client.post("/api/configuration", json=settings_payload(
        server, brand_name="  North Star  ", home_title="第一行\n第二行"))
    assert trimmed.status_code == 200
    assert trimmed.json()["brand_name"] == "North Star"
    assert tomllib.loads(config.read_text(encoding="utf-8"))["home_title"] == "第一行\n第二行"


@pytest.mark.parametrize("changes,field", [
    ({"brand_name": "  "}, "brand_name"),
    ({"brand_name": 7}, "brand_name"),
    ({"brand_name": "第一行\n第二行"}, "brand_name"),
    ({"brand_name": "x" * 41}, "brand_name"),
    ({"home_title": ""}, "home_title"),
    ({"home_title": "x" * 81}, "home_title"),
    ({"home_intro": "带\x07控制符"}, "home_intro"),
    ({"home_intro": "x" * 201}, "home_intro"),
])
def test_invalid_branding_is_rejected_without_writing(configuration_server, changes, field):
    server, client, config = configuration_server
    before = config.read_bytes()
    response = client.post("/api/configuration", json=settings_payload(server, **changes))
    assert response.status_code == 400
    assert field in response.json()["fields"]
    assert config.read_bytes() == before


def test_rejects_missing_or_unknown_fields(configuration_server):
    server, client, config = configuration_server
    before = config.read_bytes()
    for payload in [{}, [], {**settings_payload(server), "config_path": "other.toml"}]:
        assert client.post("/api/configuration", json=payload).status_code == 400
    assert config.read_bytes() == before


def test_failed_write_leaves_runtime_and_file_unchanged(configuration_server, monkeypatch):
    server, client, config = configuration_server
    before = config.read_bytes()
    provider = server.provider

    def fail_replace(self, target):
        raise PermissionError("private-path-and-key")

    monkeypatch.setattr(Path, "replace", fail_replace)
    response = client.post("/api/configuration", json=settings_payload(server))
    assert response.status_code == 500
    assert response.json()["error"] == "config_save_failed"
    assert "private-path-and-key" not in response.text
    assert config.read_bytes() == before
    assert server.provider is server.runs.provider is provider
    assert list(config.parent.glob("*.tmp")) == []


def test_malformed_existing_file_is_not_overwritten_or_exposed(configuration_server):
    server, client, config = configuration_server
    text = 'api_key = "secret-never-echo"\ninvalid = [\n'
    config.write_text(text, encoding="utf-8")
    response = client.post("/api/configuration", json=settings_payload(server))
    assert response.status_code == 400
    assert "secret-never-echo" not in response.text
    assert config.read_text(encoding="utf-8") == text
    assert server.provider.model == "active-model"


def test_missing_file_created_and_relative_workdir_resolved(configuration_server):
    server, client, config = configuration_server
    config.unlink()
    response = client.post("/api/configuration", json=settings_payload(server, workdir=".."))
    assert response.status_code == 200
    assert config.is_file()
    assert server.workdir == server.settings.workspace


@pytest.mark.parametrize("headers", [
    {"Origin": "https://evil.example"},
    {"Sec-Fetch-Site": "cross-site"},
    {"Host": "evil.example"},
])
def test_configuration_rejects_cross_origin_requests(configuration_server, headers):
    server, client, config = configuration_server
    before = config.read_bytes()
    assert client.get("/api/configuration", headers=headers).status_code == 403
    assert client.post("/api/configuration", headers=headers, json=settings_payload(server)).status_code == 403
    assert config.read_bytes() == before


def test_post_requires_json_and_accepts_same_origin(configuration_server):
    server, client, _config = configuration_server
    assert client.post("/api/configuration", content='{"model":"other"}').status_code == 415
    response = client.post("/api/configuration", headers={"Origin": str(client.base_url).rstrip("/")},
                           json=settings_payload(server))
    assert response.status_code == 200


def test_same_origin_local_development_proxy_is_supported(configuration_server):
    server, client, _config = configuration_server
    headers = {"Host": "localhost:5173", "Origin": "http://localhost:5173", "Sec-Fetch-Site": "same-origin"}
    assert client.get("/api/configuration", headers=headers).status_code == 200
    assert client.post("/api/configuration", headers=headers, json=settings_payload(server)).status_code == 200
    headers["Origin"] = "http://localhost:9000"
    assert client.post("/api/configuration", headers=headers, json=settings_payload(server)).status_code == 403


def test_existing_workdir_endpoint_preserves_saved_settings(configuration_server):
    server, client, config = configuration_server
    assert client.post("/api/configuration", json=settings_payload(server)).status_code == 200
    assert client.post("/api/workdir", json={"path": str(config.parent)}).status_code == 200
    parsed = tomllib.loads(config.read_text(encoding="utf-8"))
    assert parsed["model"] == "new-model"
    assert parsed["custom"] == {"value": 42}
    assert client.get("/api/configuration").json()["workdir"] == str(config.parent)


def test_agent_construction_waits_for_configuration_snapshot(configuration_server):
    server, _client, _config = configuration_server
    session_id = create_session(server.settings.workspace)
    session = Session(SESSIONS(server.settings.workspace) / f"{session_id}.jsonl")
    built = threading.Event()
    started = threading.Event()
    def _factory(**kwargs):
        built.set()
        return SimpleNamespace(loop=SimpleNamespace(tools=[]))
    server.runs.agent_factory = _factory
    _handle = _RunHandle(cancel=threading.Event(), processes=[], process_lock=threading.Lock())

    def build():
        started.set()
        server.runs._build(session=session, handle=_handle, plan=False, reflect=False)

    with server.runs.config_lock:
        worker = threading.Thread(target=build)
        worker.start()
        assert started.wait(2)
        assert not built.wait(0.1)
    worker.join(2)
    assert built.is_set()


def test_running_http_turn_finishes_with_old_provider_and_next_send_uses_new_connection(configuration_server):
    server, client, _config = configuration_server
    entered = threading.Event()
    released = threading.Event()
    responses = []

    class PausedProvider:
        async def stream(self, **kwargs):
            entered.set()
            while not released.is_set():
                await asyncio.sleep(0.01)
            yield ProviderEvent(kind="text_delta", text="old-response")

    old_provider = PausedProvider()
    server.provider = server.runs.provider = old_provider
    session_id = client.post("/api/sessions").json()["id"]
    endpoint = f"/api/sessions/{session_id}/messages"
    worker = threading.Thread(target=lambda: responses.append(client.post(endpoint, json={"text": "first"})))
    worker.start()
    try:
        assert entered.wait(3)
        assert client.post("/api/configuration", json=settings_payload(server)).status_code == 200
        assert server.running_id == session_id
    finally:
        released.set()
        worker.join(5)
    assert not worker.is_alive()
    assert responses[0].status_code == 200
    assert "old-response" in responses[0].text
    requests = []

    def respond(request):
        requests.append(request)
        return httpx.Response(200, headers={"content-type": "text/event-stream"},
                              text='data: {"choices":[{"delta":{"content":"new-response"}}]}\n\ndata: [DONE]\n\n')

    server.provider.transport = httpx.MockTransport(respond)
    response = client.post(endpoint, json={"text": "second"})
    assert response.status_code == 200
    assert "new-response" in response.text
    assert len(requests) == 1
    assert str(requests[0].url) == "https://new.example/v1/chat/completions"
    assert requests[0].headers["authorization"] == "Bearer new-key"
    assert json.loads(requests[0].content)["model"] == "new-model"
