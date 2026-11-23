"""Research application entrypoint."""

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
        return build_prompt(metadata["config"])

    @staticmethod
    def summary(config: dict, session_id: str) -> dict:
        return {"topic": config["topic"], "title": config["topic"] or session_id}


class ResearchService(TaskApplication):
    def __init__(self, sessions: SessionService, *, metadata: TaskMetadataRepository,
                 repository: SessionRepository):
        super().__init__(TaskService(sessions, ResearchPolicy(), metadata=metadata, repository=repository))
