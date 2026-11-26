"""Autonomous modeling application entrypoint."""

from copy import deepcopy
from pathlib import Path

from vector_harness.agent.application.errors import ServiceError
from vector_harness.agent.application.ports import SessionRepository, TaskMetadataRepository
from vector_harness.agent.application.sessions import SessionService
from vector_harness.agent.application.tasks import TaskApplication, TaskService
from vector_harness.autoresearch.domain.models import options
from vector_harness.autoresearch.domain.validation import normalize_config
from vector_harness.autoresearch.domain.prompts import build_prompt
from vector_harness.autoresearch.domain.reports import project


class ModelingPolicy:
    kind = "autoresearch"
    mode = "plan"
    continuable = False
    normalize_config = staticmethod(normalize_config)
    project = staticmethod(project)

    @staticmethod
    def initial_prompt(metadata: dict) -> str:
        return build_prompt(metadata["config"], metadata.get("parent"), artifact_dir=metadata.get("artifact_dir"))

    @staticmethod
    def summary(config: dict, session_id: str) -> dict:
        return {"topic": "", "title": config.get("name") or config.get("description") or session_id}


class ModelingService(TaskApplication):
    _kind_dir = "auto-research"

    def __init__(self, sessions: SessionService, *, metadata: TaskMetadataRepository,
                 repository: SessionRepository, artifacts=None, workdir=None):
        super().__init__(TaskService(sessions, ModelingPolicy(), metadata=metadata, repository=repository))
        self._artifacts = artifacts
        self._workdir = workdir

    @staticmethod
    def options() -> dict:
        return options()

    def create(self, value: object, *, parent_session_id: str | None = None,
               parent_experiment_id: int | None = None) -> dict:
        config = self.tasks.normalize(value)
        attributes = {"parentSessionId": parent_session_id, "parentExperimentId": parent_experiment_id,
                      "parent": None}
        if parent_session_id is None and parent_experiment_id is None:
            result = self.tasks.create(config, attributes=attributes)
        else:
            if not isinstance(parent_session_id, str) or type(parent_experiment_id) is not int:
                raise ServiceError("bad_request", "Invalid parent experiment reference")
            with self.tasks.sessions.exclusive(parent_session_id):
                source = self.detail(parent_session_id)["task"]
                parent = next((item for item in source["experiments"] if item["id"] == parent_experiment_id), None)
                if parent is None:
                    raise ServiceError("not_found", "Parent experiment not found")
                attributes["parent"] = deepcopy(parent)
                result = self.tasks.create(config, attributes=attributes)
        self._prepare_artifact_dir(result["id"])
        return result

    def delete(self, session_id: str) -> dict:
        artifact_dir = self._read_artifact_dir(session_id)
        result = super().delete(session_id)
        if artifact_dir is not None:
            try:
                self._artifacts.remove(artifact_dir)
            except Exception:
                pass
        return result

    def _prepare_artifact_dir(self, session_id: str) -> None:
        if self._artifacts is None or self._workdir is None:
            return
        artifact_dir = self._workdir() / self._kind_dir / session_id
        try:
            self._artifacts.prepare(artifact_dir)
            self.tasks.metadata.update(session_id, artifact_dir=str(artifact_dir))
        except Exception:
            pass

    def _read_artifact_dir(self, session_id: str) -> Path | None:
        if self._artifacts is None:
            return None
        try:
            metadata = self.tasks.metadata.read(session_id)
            raw = metadata.get("artifact_dir") if metadata else None
            return Path(raw) if raw else None
        except Exception:
            return None
