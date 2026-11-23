"""Dispatch session messages without allowing domain-mode overrides."""

from collections.abc import Callable, Mapping

from vector_harness.agent.application.errors import ServiceError
from vector_harness.agent.application.modes import MODES
from vector_harness.agent.application.ports import TaskMetadataRepository
from vector_harness.agent.application.sessions import SessionService
from vector_harness.agent.application.tasks import TaskApplication


class MessageService:
    def __init__(self, sessions: SessionService, metadata: TaskMetadataRepository,
                 tasks: Mapping[str, TaskApplication]):
        self.sessions = sessions
        self.metadata = metadata
        self.tasks = tasks

    def execute(self, session_id: str, text: str, mode: str | None, *, emit: Callable,
                ready: Callable, snapshot: Callable) -> tuple[str, str]:
        self.sessions.require(session_id)
        if not isinstance(text, str) or (mode is not None and (not isinstance(mode, str) or mode not in MODES)):
            raise ServiceError("bad_request")
        metadata = self.metadata.read(session_id)
        service = self.tasks.get(metadata["kind"]) if metadata else None
        if service is None:
            return self.sessions.execute(session_id, text, mode, emit, ready)
        if mode is not None and mode != metadata.get("mode"):
            raise ServiceError("domain_mode")
        return service.execute(session_id, text=text, emit=emit, ready=ready, snapshot=snapshot)
