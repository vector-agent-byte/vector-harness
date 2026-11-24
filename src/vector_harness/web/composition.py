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
                    catalog: Callable[[], list[dict]], *, workdir: Callable[[], Path]) -> ApplicationServices:
    runtime_settings = RunSettings(
        workspace=settings.workspace, workdir=workdir,
        skills_dir=settings.skills_dir, memory_path=settings.memory_path,
        compact=settings.compact, plan=settings.plan, reflect=settings.reflect,
        subagents=settings.subagents, max_steps=settings.max_steps,
    )
    runs = RunManager(runtime_settings, provider, agent_factory=build_agent)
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
