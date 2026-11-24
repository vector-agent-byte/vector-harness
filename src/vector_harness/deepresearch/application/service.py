"""Research application entrypoint."""

from pathlib import Path

from vector_harness.agent.application.ports import SessionRepository, TaskMetadataRepository
from vector_harness.agent.application.sessions import SessionService
from vector_harness.agent.application.tasks import TaskApplication, TaskService
from vector_harness.deepresearch.domain.models import normalize_config
from vector_harness.deepresearch.domain.prompts import build_prompt
from vector_harness.deepresearch.domain.projection import project


class ResearchPolicy:
    kind = "deepresearch"
    mode = "subagents"
    continuable = True
    normalize_config = staticmethod(normalize_config)
    project = staticmethod(project)

    @staticmethod
    def initial_prompt(metadata: dict) -> str:
        return build_prompt(metadata["config"], artifact_dir=metadata.get("artifact_dir"))

    @staticmethod
    def summary(config: dict, session_id: str) -> dict:
        return {"topic": config["topic"], "title": config["topic"] or session_id}


class ResearchService(TaskApplication):
    _kind_dir = "deep-research"

    def __init__(self, sessions: SessionService, *, metadata: TaskMetadataRepository,
                 repository: SessionRepository, artifacts=None, workdir=None):
        super().__init__(TaskService(sessions, ResearchPolicy(), metadata=metadata, repository=repository))
        self._artifacts = artifacts
        self._workdir = workdir

    def create(self, value: object) -> dict:
        result = super().create(value)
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
