import gc
import json
import time
from types import SimpleNamespace

import pytest

from tests.scripted import ScriptedProvider, ScriptedTurn
from vector_harness.agent.bootstrap import build_agent
from vector_harness.agent.application.errors import ServiceError
from vector_harness.agent.infrastructure.runs import RunManager, RunSettings
from vector_harness.agent.application.sessions import SessionService
from vector_harness.agent.infrastructure import sessions as repository
from vector_harness.agent.infrastructure.metadata import MetadataStore
from vector_harness.deepresearch.application.service import ResearchService
from vector_harness.autoresearch.application.service import ModelingService
from vector_harness.agent.types import ProviderEvent
from vector_harness.agent.infrastructure.children import ChildTrace, read_children
import vector_harness.agent.application.tasks as task_module


def services(workspace, provider=None):
    metadata = MetadataStore(workspace, kinds={"agent", "deepresearch", "autoresearch"})
    runs = RunManager(RunSettings(workspace=workspace, workdir=lambda: workspace), provider or object(),
                      agent_factory=build_agent)
    sessions = SessionService(workspace, runs, metadata, repository=repository)
    return sessions, ResearchService(sessions, metadata=metadata, repository=repository)


def test_runtime_bypasses_task_cache_without_changing_revision(tmp_path):
    sessions, research = services(tmp_path)
    task_id = research.create({"topic": "runtime"})["id"]
    sessions.runs.activity.start(task_id)
    before = research.detail(task_id)
    sessions.runs.activity.record(task_id, ProviderEvent(kind="model_request_start"))
    after = research.detail(task_id)
    assert after["task"]["revision"] == before["task"]["revision"]
    assert after["runtime"]["sequence"] > before["runtime"]["sequence"]
    assert after["runtime"]["phase"] == "waiting_model"


def test_research_emits_runtime_updates_and_terminal_snapshot(tmp_path):
    sessions, research = services(tmp_path, ScriptedProvider([ScriptedTurn(content="done")]))
    task_id = research.create({"topic": "runtime"})["id"]
    snapshots = []
    research.execute(task_id, emit=lambda event: None, snapshot=snapshots.append)
    updates = [event for event in snapshots if event["kind"] == "runtime_update"]
    assert updates
    assert updates[-1]["runtime"]["worker_active"] is False
    assert snapshots[-1]["kind"] == "task_snapshot"


def test_recovery_interrupts_abandoned_child_tools_without_inventing_end_time(tmp_path):
    sessions, research = services(tmp_path)
    task_id = research.create({"topic": "interrupted"})["id"]
    path = repository.session_path(tmp_path, task_id)
    trace = ChildTrace(path)
    trace.record(ProviderEvent(kind="tool_execution_start", name="delegate", tool_call_id="child"))
    trace.record(ProviderEvent(kind="tool_call_end", name="shell", tool_call_id="shell", origin="child", parent_tool_call_id="child"))
    trace.record(ProviderEvent(kind="tool_execution_start", name="shell", tool_call_id="shell", origin="child", parent_tool_call_id="child"))
    sessions.metadata.update(task_id, status="running")
    sessions.metadata.recover()
    child = read_children(path)["child"]
    assert child["status"] == "interrupted"
    assert child["tools"][0]["status"] == "interrupted"
    assert child["tools"][0].get("finished_at") is None


def test_runtime_token_updates_are_throttled_without_losing_terminal_state(tmp_path, monkeypatch):
    class TokenProvider:
        async def stream(self, **kwargs):
            for index in range(100):
                yield ProviderEvent(kind="text_delta", text=str(index))

    monkeypatch.setattr(task_module, "time", SimpleNamespace(monotonic=lambda: 100.0, time=time.time))
    _, research = services(tmp_path, TokenProvider())
    task_id = research.create({"topic": "stream"})["id"]
    snapshots = []
    research.execute(task_id, emit=lambda event: None, snapshot=snapshots.append)
    updates = [event for event in snapshots if event["kind"] == "runtime_update"]
    assert len(updates) == 3
    assert updates[0]["runtime"]["phase"] == "waiting_model"
    assert updates[-1]["runtime"]["worker_active"] is False
    assert len([event for event in snapshots if event["kind"] == "task_snapshot"]) == 3


def test_research_runs_without_http_and_queries_persisted_projection(tmp_path):
    provider = ScriptedProvider([ScriptedTurn(content="independent service")])
    sessions, research = services(tmp_path, provider)
    task = research.create({"topic": "research"})
    snapshots = []
    status, content = research.execute(task["id"], emit=lambda _event: None, snapshot=snapshots.append)
    assert (status, content) == ("complete", "independent service")
    assert research.detail(task["id"])["task"]["report"] == content
    assert snapshots[-1]["task"]["status"] == "completed"
    assert snapshots[-1]["revision"] > snapshots[0]["revision"]
    assert sessions.runs.running_id is None


def test_derived_creation_holds_admission_through_snapshot_and_persistence(tmp_path, monkeypatch):
    report = '```modeling-report\n' + json.dumps({"experiments": [
        {"id": 1, "title": "parent", "score": 0.8},
    ]}) + '\n```'
    sessions, _ = services(tmp_path, ScriptedProvider([ScriptedTurn(content=report)]))
    modeling = ModelingService(sessions, metadata=sessions.metadata, repository=repository)
    config = {"dataPath": "train.csv", "target": "label", "description": "risk"}
    parent_id = modeling.create(config)["id"]
    modeling.execute(parent_id, emit=lambda _event: None)
    create = sessions.metadata.create

    def guarded_create(*args, **kwargs):
        acquired = sessions.runs.acquire(parent_id)
        if acquired:
            sessions.runs.release(parent_id)
        assert not acquired, "Parent lookup and derived creation must share admission"
        return create(*args, **kwargs)

    monkeypatch.setattr(sessions.metadata, "create", guarded_create)
    child = modeling.create(config, parent_session_id=parent_id, parent_experiment_id=1)
    assert sessions.metadata.read(child["id"])["parent"]["score"] == 0.8
    modeling.delete(parent_id)
    assert sessions.metadata.read(child["id"])["parent"]["score"] == 0.8


@pytest.mark.parametrize("reference", ["research", "missing-experiment", "missing-session", "invalid-id"])
def test_invalid_parent_does_not_create_orphan_session(tmp_path, reference):
    sessions, research = services(tmp_path)
    modeling = ModelingService(sessions, metadata=sessions.metadata, repository=repository)
    config = {"dataPath": "train.csv", "target": "label", "description": "risk"}
    if reference == "research":
        parent_id = research.create({"topic": "other domain"})["id"]
    elif reference == "missing-experiment":
        parent_id = modeling.create(config)["id"]
    else:
        parent_id = "0" * 32 if reference == "missing-session" else "../outside"
    before = sessions.list()
    with pytest.raises(ServiceError):
        modeling.create(config, parent_session_id=parent_id, parent_experiment_id=1)
    assert sessions.list() == before
    assert sessions.runs.acquire("_test_")
    sessions.runs.release("_test_")


@pytest.mark.parametrize("field", ["id", "kind", "status", "config", "revision", "mode"])
def test_domain_attributes_cannot_override_lifecycle_fields(tmp_path, field):
    sessions, research = services(tmp_path)
    with pytest.raises(ServiceError, match="lifecycle"):
        research.tasks.create({"topic": "safe"}, attributes={field: "unsafe"})
    assert sessions.list() == []


def test_cancel_from_ready_prevents_provider_execution_and_leaks_no_coroutine(tmp_path, recwarn):
    provider = ScriptedProvider([])
    sessions, research = services(tmp_path, provider)
    task = research.create({"topic": "cancel immediately"})

    def stop_when_ready():
        assert sessions.stop(task["id"]) == {"stopped": True}

    result = research.execute(task["id"], emit=lambda _event: None, ready=stop_when_ready)
    gc.collect()
    assert result[0] == "stopped"
    assert provider.calls == []
    assert not [item for item in recwarn if "was never awaited" in str(item.message)]
    assert research.detail(task["id"])["task"]["status"] == "stopped"


def test_failed_create_rolls_back_new_session_but_keeps_existing(tmp_path, monkeypatch):
    sessions, research = services(tmp_path)
    existing = sessions.create()["id"]

    def fail_write(*_args, **_kwargs):
        raise OSError("full disk")

    monkeypatch.setattr(sessions.metadata, "create", fail_write)
    with pytest.raises(OSError):
        research.create({"topic": "cannot persist"})
    assert [item["id"] for item in sessions.list()] == [existing]


def test_session_initialization_failure_leaves_no_orphan(tmp_path, monkeypatch):
    def fail_save(*_args):
        raise OSError("full disk")

    monkeypatch.setattr(repository, "set_session_skills", fail_save)
    with pytest.raises(OSError):
        repository.create_session(tmp_path)
    assert repository.list_sessions(tmp_path) == []


def test_unexpected_provider_failure_marks_error_and_releases_admission(tmp_path):
    sessions, research = services(tmp_path, ScriptedProvider([]))
    task = research.create({"topic": "failure"})
    with pytest.raises(AssertionError, match="scripted"):
        research.execute(task["id"], emit=lambda _event: None)
    assert research.detail(task["id"])["task"]["status"] == "error"
    assert sessions.runs.running_id is None
    assert sessions.runs.acquire("_test_")
    sessions.runs.release("_test_")


def test_domain_session_cannot_be_run_as_unrestricted_agent(tmp_path):
    sessions, research = services(tmp_path)
    task = research.create({"topic": "typed task"})
    with pytest.raises(ServiceError, match="domain_task"):
        sessions.execute(task["id"], "bypass", "react", lambda _event: None)


def test_research_continuation_after_early_stop_keeps_authoritative_instructions(tmp_path):
    provider = ScriptedProvider([ScriptedTurn(content="continued")])
    sessions, research = services(tmp_path, provider)
    task = research.create({"topic": "distinctive research topic", "engine": "advanced"})
    research.execute(task["id"], emit=lambda _event: None, ready=lambda: sessions.stop(task["id"]))
    research.execute(task["id"], text="continue", emit=lambda _event: None)
    first_user_request = provider.calls[0]["messages"][-1]["content"]
    assert "distinctive research topic" in first_user_request
    assert "高级搜索" in first_user_request
    assert "continue" in first_user_request


def test_interrupted_legacy_import_commits_final_state_without_changing_old_mode(tmp_path, monkeypatch):
    from vector_harness.agent.core.session import Session
    from vector_harness.agent.types import Message
    session_id = repository.create_session(tmp_path)
    repository.set_session_mode(tmp_path, session_id, "reflect")
    Session(repository.session_path(tmp_path, session_id)).append(Message(role="user", content="old research"))
    sessions, research = services(tmp_path)
    create = sessions.metadata.create

    def interrupt_after_commit(*args, **kwargs):
        create(*args, **kwargs)
        raise RuntimeError("process interrupted after atomic commit")

    monkeypatch.setattr(sessions.metadata, "create", interrupt_after_commit)
    with pytest.raises(RuntimeError, match="interrupted"):
        research.import_legacy(session_id, {"topic": "old"})
    restarted_sessions, restarted = services(tmp_path)
    restarted_sessions.metadata.recover()
    assert restarted.import_legacy(session_id, {"topic": "old"})["status"] == "already_imported"
    assert restarted.detail(session_id)["task"]["status"] == "completed"
    assert repository.session_mode(tmp_path, session_id) == "reflect"
    assert restarted_sessions.detail(session_id)["mode"] == "subagents"
