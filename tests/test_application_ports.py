from pathlib import Path
from threading import Lock
from types import SimpleNamespace

import pytest

from vector_harness.agent.application.errors import ServiceError
from vector_harness.agent.application.sessions import SessionService
from vector_harness.agent.application.messages import MessageService
from vector_harness.agent.application.tasks import TaskApplication, TaskService


def test_require_uses_repository_without_touching_filesystem(monkeypatch):
    path = Path("virtual-session.jsonl")
    repository = SimpleNamespace(
        is_session_id=lambda value: value == "virtual",
        session_path=lambda workspace, session_id: path,
        session_exists=lambda workspace, session_id: True,
    )

    def unexpected_disk_read(*args):
        raise AssertionError("Application must use the repository existence contract")

    monkeypatch.setattr(Path, "is_file", unexpected_disk_read)
    sessions = SessionService(Path("virtual"), object(), object(), repository=repository)
    assert sessions.require("virtual") == path


def test_require_rejects_missing_virtual_session():
    repository = SimpleNamespace(
        is_session_id=lambda value: True,
        session_path=lambda workspace, session_id: Path("missing.jsonl"),
        session_exists=lambda workspace, session_id: False,
    )
    sessions = SessionService(Path("virtual"), object(), object(), repository=repository)
    with pytest.raises(ServiceError, match="not_found"):
        sessions.require("missing")


@pytest.mark.parametrize("mode", [[], {}, True, 12, "invalid"])
def test_message_application_rejects_invalid_mode_without_http(mode):
    sessions = SimpleNamespace(require=lambda session_id: Path("virtual.jsonl"))
    messages = MessageService(sessions, object(), {})
    with pytest.raises(ServiceError, match="bad_request"):
        messages.execute("virtual", "hello", mode, emit=lambda event: None,
                         ready=lambda: None, snapshot=lambda value: None)


@pytest.mark.parametrize("fails", [False, True])
def test_task_lifecycle_runs_with_memory_ports_and_no_filesystem(monkeypatch, fails):
    records = {}
    messages = []
    lock = Lock()

    def create_record(session_id, kind, config, **extra):
        records[session_id] = {"id": session_id, "kind": kind, "config": config,
                               "status": "idle", "revision": 0, "updated_at": 1, **extra}
        return records[session_id]

    def update_record(session_id, **changes):
        record = records[session_id]
        record.update(changes)
        record["revision"] += 1
        return record

    metadata = SimpleNamespace(read=records.get, create=create_record, update=update_record,
                               remove=lambda session_id: records.pop(session_id))
    repository = SimpleNamespace(
        is_session_id=lambda session_id: session_id == "virtual",
        session_exists=lambda workspace, session_id: session_id in records,
        session_path=lambda workspace, session_id: Path("virtual.jsonl"),
        create_session=lambda workspace: "virtual",
        set_session_mode=lambda workspace, session_id, mode: None,
        session_version=lambda workspace, session_id: (len(messages),),
        session_run=lambda workspace, session_id: (None, None),
        read_session_view=lambda workspace, session_id: {"messages": list(messages), "warnings": []},
        delete_session=lambda workspace, session_id: messages.clear(),
    )

    def run(session_id, session_path, text, **callbacks):
        assert lock.locked()
        assert text == "server-owned prompt"
        callbacks["ready"]()
        if fails:
            raise RuntimeError("simulated execution failure")
        messages.extend([{"role": "user", "content": text}, {"role": "assistant", "content": "answer"}])
        callbacks["emit"](SimpleNamespace(kind="run_end"))
        return "complete", "answer"

    runtime = SimpleNamespace(settings=SimpleNamespace(plan=False, reflect=False, subagents=False),
                              running_id=None, running_ids=frozenset(),
                              acquire=lambda session_id: lock.acquire(blocking=False),
                              release=lambda session_id: lock.release(),
                              run=run, runtime_snapshot=lambda session_id: None)
    policy = SimpleNamespace(kind="custom", mode="react", continuable=True,
                             normalize_config=lambda value: dict(value),
                             initial_prompt=lambda record: record["config"]["question"],
                             summary=lambda config, session_id: {"title": config["question"]},
                             project=lambda history, config: {"answer": history[-1]["content"] if history else ""})
    sessions = SessionService(Path("virtual"), runtime, metadata, repository=repository)
    application = TaskApplication(TaskService(sessions, policy, metadata=metadata, repository=repository))

    def unexpected_io(*args, **kwargs):
        raise AssertionError("Application lifecycle must not perform filesystem IO")

    monkeypatch.setattr(Path, "is_file", unexpected_io)
    monkeypatch.setattr(Path, "open", unexpected_io)
    task = application.create({"question": "server-owned prompt"})
    snapshots = []
    if fails:
        with pytest.raises(RuntimeError, match="simulated"):
            application.execute(task["id"], emit=lambda event: None, snapshot=snapshots.append)
    else:
        assert application.execute(task["id"], emit=lambda event: None, snapshot=snapshots.append) == ("complete", "answer")
    assert snapshots[-1]["task"]["status"] == ("error" if fails else "completed")
    assert application.detail(task["id"])["task"]["answer"] == ("" if fails else "answer")
    assert not lock.locked()
    assert application.delete(task["id"]) == {"deleted": True}
    assert records == {}
