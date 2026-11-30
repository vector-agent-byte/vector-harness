"""Shared task lifecycle, parameterized by a domain policy."""

from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy
from typing import Protocol
import time

from vector_harness.agent.application.errors import ServiceError
from vector_harness.agent.application.ports import SessionRepository, TaskMetadataRepository
from vector_harness.agent.application.sessions import SessionService


class TaskPolicy(Protocol):
    kind: str
    mode: str
    continuable: bool

    def normalize_config(self, value: object) -> dict: ...

    def initial_prompt(self, metadata: dict) -> str: ...

    def summary(self, config: dict, session_id: str) -> dict: ...

    def project(self, messages: list[dict], config: dict) -> dict: ...


class TaskService:
    def __init__(self, sessions: SessionService, policy: TaskPolicy, *,
                 metadata: TaskMetadataRepository, repository: SessionRepository):
        self.sessions = sessions
        self.policy = policy
        self.metadata = metadata
        self.repository = repository
        self._cache: dict[str, tuple[tuple, dict]] = {}

    def normalize(self, value: object) -> dict:
        try:
            return self.policy.normalize_config(value)
        except ValueError as error:
            raise ServiceError("bad_request", str(error)) from error

    def require(self, session_id: str) -> dict:
        self.sessions.require(session_id)
        try:
            metadata = self.metadata.read(session_id)
        except ValueError as error:
            raise ServiceError("invalid_metadata") from error
        if not metadata or metadata["kind"] != self.policy.kind:
            raise ServiceError("not_found")
        return metadata

    def create(self, config: dict, *, attributes: dict | None = None) -> dict:
        extra = deepcopy(attributes or {})
        reserved = {"id", "kind", "config", "mode", "status", "schema_version", "revision",
                    "created_at", "updated_at", "outcome"}
        if reserved.intersection(extra):
            raise ServiceError("bad_request", "Task attributes cannot override lifecycle fields")
        session_id = self.repository.create_session(self.sessions.workspace)
        try:
            self.repository.set_session_mode(self.sessions.workspace, session_id, self.policy.mode)
            value = self.metadata.create(session_id, self.policy.kind, config, mode=self.policy.mode, **extra)
        except Exception:
            self.repository.delete_session(self.sessions.workspace, session_id)
            raise
        return self._summary(value)

    def _summary(self, metadata: dict) -> dict:
        config = metadata["config"]
        return {
            "id": metadata["id"], "kind": metadata["kind"], "config": config,
            "status": metadata["status"], "updated_at": metadata["updated_at"],
            "revision": metadata["revision"], **self.policy.summary(config, metadata["id"]),
        }

    def list(self) -> dict:
        tasks = []
        for session in self.sessions.list(self.policy.kind):
            try:
                tasks.append(self._summary(self.require(session["id"])))
            except ServiceError:
                continue
        tasks.sort(key=lambda task: (-task["updated_at"], task["id"]))
        active = self.sessions.runs.running_ids
        running_ids = [task["id"] for task in tasks if task["id"] in active]
        return {"tasks": tasks, "running_id": next(iter(running_ids), None),
                "running_ids": running_ids}

    def detail(self, session_id: str) -> dict:
        metadata = self.require(session_id)
        version = (metadata["revision"], self.repository.session_version(self.sessions.workspace, session_id))
        cached = self._cache.get(session_id)
        if cached is not None and cached[0] == version:
            return {**deepcopy(cached[1]), "runtime": self._runtime(session_id)}
        view = self.repository.read_session_view(self.sessions.workspace, session_id)
        task = {**self._summary(metadata), **self.policy.project(view["messages"], metadata["config"])}
        task["outcome"] = metadata.get("outcome")
        result = {"task": task, **view}
        if len(self._cache) >= 128:
            self._cache.clear()
        self._cache[session_id] = (version, deepcopy(result))
        return {**result, "runtime": self._runtime(session_id)}

    def _runtime(self, session_id: str) -> dict | None:
        read_runtime = getattr(self.sessions.runs, "runtime_snapshot", None)
        runtime = read_runtime(session_id) if read_runtime else None
        if runtime is not None:
            return runtime
        started, duration = self.repository.session_run(self.sessions.workspace, session_id)
        if started is None:
            return None
        return {"run_id": None, "sequence": 0, "started_at": started,
                "finished_at": started + duration / 1000 if duration is not None else None,
                "observed_at": time.time(), "last_activity_at": None,
                "worker_active": False, "stop_requested": False,
                "phase": "finished" if duration is not None else "unknown", "units": []}

    def execute(self, session_id: str, *, text: str | None = None, emit: Callable,
                snapshot: Callable[[dict], None] = lambda _value: None,
                ready: Callable[[], None] = lambda: None) -> tuple[str, str]:
        if text is not None and (not isinstance(text, str) or not text.strip()):
            raise ServiceError("bad_request")
        with self.sessions.exclusive(session_id):
            metadata = self.require(session_id)
            if text is None and metadata["status"] != "idle":
                raise ServiceError("already_run")
            if text is not None and not self.policy.continuable:
                raise ServiceError("already_run", "This task does not support continuation")
            history = self.repository.read_session_view(self.sessions.workspace, session_id)["messages"]
            initialized = any(message.get("role") == "user" for message in history)
            prompt = self.policy.initial_prompt(metadata) if not initialized else ""
            if text is not None:
                prompt = f"{prompt}\n\n{text}".strip()

            last_runtime_publish = 0.0

            def publish_runtime(force: bool = False) -> None:
                nonlocal last_runtime_publish
                now = time.monotonic()
                if not force and now - last_runtime_publish < 1:
                    return
                last_runtime_publish = now
                snapshot({"kind": "runtime_update", "session_id": session_id,
                          "runtime": self._runtime(session_id)})

            def publish() -> None:
                self.metadata.update(session_id)
                task = self.detail(session_id)["task"]
                snapshot({"kind": "task_snapshot", "task": task, "revision": task["revision"]})

            def on_event(event) -> None:
                emit(event)
                publish_runtime(event.kind in {"tool_execution_start", "tool_result", "run_end", "model_request_start"})
                if event.kind in {"tool_result", "run_end"}:
                    publish()

            def on_ready() -> None:
                ready()
                publish()

            try:
                return self.sessions.execute_reserved(session_id, prompt, self.policy.mode, on_event, on_ready)
            finally:
                publish_runtime(True)
                publish()

    def delete(self, session_id: str) -> dict:
        with self.sessions.exclusive(session_id):
            self.require(session_id)
            self.repository.delete_session(self.sessions.workspace, session_id)
            self.metadata.remove(session_id)
            self._cache.pop(session_id, None)
        return {"deleted": True}

    def stop(self, session_id: str) -> dict:
        self.require(session_id)
        return self.sessions.stop(session_id)

    def import_legacy(self, session_id: str, value: object) -> dict:
        config = self.normalize(value)
        with self.sessions.exclusive(session_id):
            self.sessions.require(session_id)
            current = self.metadata.read(session_id)
            if current is not None:
                matches = current["kind"] == self.policy.kind and current["config"] == config
                return {"id": session_id, "status": "already_imported" if matches else "conflict"}
            view = self.repository.read_session_view(self.sessions.workspace, session_id)
            started_at, duration_ms = self.repository.session_run(self.sessions.workspace, session_id)
            status = "interrupted" if started_at is not None and duration_ms is None else "completed" if view[
                "messages"] else "idle"
            self.metadata.create(session_id, self.policy.kind, config, mode=self.policy.mode, status=status)
        return {"id": session_id, "status": "imported"}


class TaskApplication:
    """Public use-case facade composed over a policy-driven lifecycle."""

    def __init__(self, tasks: TaskService):
        self.tasks = tasks

    def create(self, value: object) -> dict:
        return self.tasks.create(self.tasks.normalize(value))

    def list(self) -> dict:
        return self.tasks.list()

    def detail(self, session_id: str) -> dict:
        return self.tasks.detail(session_id)

    def execute(self, session_id: str, *, text: str | None = None, emit: Callable,
                snapshot: Callable[[dict], None] = lambda _value: None,
                ready: Callable[[], None] = lambda: None) -> tuple[str, str]:
        return self.tasks.execute(session_id, text=text, emit=emit, snapshot=snapshot, ready=ready)

    def delete(self, session_id: str) -> dict:
        return self.tasks.delete(session_id)

    def stop(self, session_id: str) -> dict:
        return self.tasks.stop(session_id)

    def import_legacy(self, session_id: str, value: object) -> dict:
        return self.tasks.import_legacy(session_id, value)
