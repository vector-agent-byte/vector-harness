"""Autonomous modeling application entrypoint."""

from copy import deepcopy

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
        return build_prompt(metadata["config"], metadata.get("parent"))

    @staticmethod
    def summary(config: dict, session_id: str) -> dict:
        return {"topic": "", "title": config.get("name") or config.get("description") or session_id}


class ModelingService(TaskApplication):
    def __init__(self, sessions: SessionService, *, metadata: TaskMetadataRepository,
                 repository: SessionRepository):
        super().__init__(TaskService(sessions, ModelingPolicy(), metadata=metadata, repository=repository))

    @staticmethod
    def options() -> dict:
        return options()

    def create(self, value: object, *, parent_session_id: str | None = None,
               parent_experiment_id: int | None = None) -> dict:
        config = self.tasks.normalize(value)
        attributes = {"parentSessionId": parent_session_id, "parentExperimentId": parent_experiment_id,
                      "parent": None}
        if parent_session_id is None and parent_experiment_id is None:
            return self.tasks.create(config, attributes=attributes)
        if not isinstance(parent_session_id, str) or type(parent_experiment_id) is not int:
            raise ServiceError("bad_request", "Invalid parent experiment reference")
        with self.tasks.sessions.exclusive():
            source = self.detail(parent_session_id)["task"]
            parent = next((item for item in source["experiments"] if item["id"] == parent_experiment_id), None)
            if parent is None:
                raise ServiceError("not_found", "Parent experiment not found")
            attributes["parent"] = deepcopy(parent)
            return self.tasks.create(config, attributes=attributes)
