"""The sole composition root for concrete runtime and domain services."""

from dataclasses import dataclass
from collections.abc import Callable
from pathlib import Path

from vector_harness.agent.application.messages import MessageService
from vector_harness.agent.application.sessions import SessionService
from vector_harness.agent.application.task_import import TaskImporter
from vector_harness.agent.application.tasks import TaskApplication
from vector_harness.agent.bootstrap import build_agent
from vector_harness.agent.infrastructure import sessions as repository
from vector_harness.agent.infrastructure.artifacts import ArtifactStore
from vector_harness.agent.infrastructure.metadata import MetadataStore
from vector_harness.agent.infrastructure.runs import RunManager, RunSettings
from vector_harness.agent.patterns.skills import attach_skills
from vector_harness.autoresearch.application.service import ModelingService
from vector_harness.deepresearch.application.service import ResearchService
from vector_harness.web.config import WebSettings


@dataclass(frozen=True)
class ApplicationServices:
    runs: RunManager
    metadata: MetadataStore
    sessions: SessionService
    tasks: dict[str, TaskApplication]
    importer: TaskImporter
    messages: MessageService
    artifacts: ArtifactStore


def create_services(settings: WebSettings, provider: object,
                    catalog: Callable[[], list[dict]], *, workdir: Callable[[], Path],
                    global_skills_dir: Path) -> ApplicationServices:
    def build_session_agent(**kwargs):
        chosen = kwargs.pop("skill_names", None)
        names = [skill["name"] for skill in catalog() if chosen is None or skill["name"] in chosen]
        kwargs["skills_dir"] = None
        agent = build_agent(**kwargs)
        if names:
            directories = [global_skills_dir]
            if settings.skills_dir is not None and settings.skills_dir.resolve() != global_skills_dir.resolve():
                directories.append(settings.skills_dir)
            attach_skills(agent.loop, directories, only=names)
        return agent

    runtime_settings = RunSettings(
        workspace=settings.workspace, workdir=workdir,
        skills_dir=settings.skills_dir, memory_path=settings.memory_path,
        compact=settings.compact, plan=settings.plan, reflect=settings.reflect,
        subagents=settings.subagents, max_steps=settings.max_steps,
    )
    runs = RunManager(runtime_settings, provider, agent_factory=build_session_agent)
    factories = {"deepresearch": ResearchService, "autoresearch": ModelingService}
    metadata = MetadataStore(settings.workspace, kinds={"agent", *factories})
    metadata.recover()
    sessions = SessionService(settings.workspace, runs, metadata, catalog, repository=repository)
    artifacts = ArtifactStore()
    tasks = {kind: factory(sessions, metadata=metadata, repository=repository,
                           artifacts=artifacts, workdir=workdir)
             for kind, factory in factories.items()}
    return ApplicationServices(runs, metadata, sessions, tasks, TaskImporter(tasks),
                               MessageService(sessions, metadata, tasks), artifacts)
