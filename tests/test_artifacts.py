import io
import zipfile
from contextlib import contextmanager
from pathlib import Path

import httpx

from vector_harness.agent.bootstrap import build_agent
from vector_harness.agent.infrastructure import sessions as repository
from vector_harness.agent.infrastructure.artifacts import ArtifactStore
from vector_harness.agent.infrastructure.metadata import MetadataStore
from vector_harness.agent.infrastructure.runs import RunManager, RunSettings
from vector_harness.agent.application.sessions import SessionService
from vector_harness.autoresearch.application.service import ModelingService
from vector_harness.autoresearch.domain.models import DEFAULTS
from vector_harness.autoresearch.domain.prompts import build_prompt as build_modeling_prompt
from vector_harness.deepresearch.application.service import ResearchService
from vector_harness.deepresearch.domain.prompts import build_prompt as build_research_prompt
from vector_harness.web.server import WebServer, WebSettings


def services(workspace, workdir, provider=None):
    metadata = MetadataStore(workspace, kinds={"agent", "deepresearch", "autoresearch"})
    runs = RunManager(RunSettings(workspace=workspace, workdir=lambda: workdir), provider or object(),
                      agent_factory=build_agent)
    sessions = SessionService(workspace, runs, metadata, repository=repository)
    artifacts = ArtifactStore()
    research = ResearchService(sessions, metadata=metadata, repository=repository,
                               artifacts=artifacts, workdir=lambda: workdir)
    modeling = ModelingService(sessions, metadata=metadata, repository=repository,
                               artifacts=artifacts, workdir=lambda: workdir)
    return sessions, research, modeling, artifacts


def test_tree_lists_nested_files_and_hides_dot_entries(tmp_path):
    root = tmp_path / "task"
    (root / "rounds" / "01" / "code").mkdir(parents=True)
    (root / "rounds" / "01" / "code" / "train.py").write_text("print(1)", encoding="utf-8")
    (root / "metrics.json").write_text("{}", encoding="utf-8")
    (root / ".cache").write_text("x", encoding="utf-8")
    store = ArtifactStore()
    entries = store.tree(root)
    assert [entry["name"] for entry in entries] == ["rounds", "metrics.json"]
    rounds = next(entry for entry in entries if entry["name"] == "rounds")
    assert rounds["type"] == "dir"
    leaf = rounds["children"][0]["children"][0]["children"][0]
    assert leaf["name"] == "train.py"
    assert leaf["size"] == 8
    assert store.tree(root / "missing") == []


def test_zip_contains_the_directory_contents(tmp_path):
    root = tmp_path / "task"
    (root / "rounds" / "01").mkdir(parents=True)
    (root / "rounds" / "01" / "metrics.json").write_text("{\"score\": 1}", encoding="utf-8")
    body = ArtifactStore().zip_bytes(root)
    assert body[:2] == b"PK"
    with zipfile.ZipFile(io.BytesIO(body)) as archive:
        names = archive.namelist()
    assert any(name.endswith("metrics.json") for name in names)
    assert not any(name.startswith(".") for name in names)


def test_tasks_create_directories_under_the_workdir_and_delete_them(tmp_path):
    workdir = tmp_path / "work"
    workdir.mkdir()
    _, research, modeling, _ = services(tmp_path / "store", workdir)
    research_id = research.create({"topic": "artifact"})["id"]
    modeling_id = modeling.create(dict(DEFAULTS, name="artifact", description="d",
                                       dataPath="d.csv", target="y"))["id"]
    research_dir = workdir / "deep-research" / research_id
    modeling_dir = workdir / "auto-research" / modeling_id
    assert research_dir.is_dir()
    assert modeling_dir.is_dir()
    assert research.tasks.require(research_id)["artifact_dir"] == str(research_dir)
    assert modeling.tasks.require(modeling_id)["artifact_dir"] == str(modeling_dir)
    # created once and idempotent
    (research_dir / "notes").mkdir()
    (research_dir / "notes" / "a.md").write_text("note", encoding="utf-8")
    research.create({"topic": "other"})
    assert (research_dir / "notes" / "a.md").is_file()
    research.delete(research_id)
    modeling.delete(modeling_id)
    assert not research_dir.exists()
    assert not modeling_dir.exists()


def test_prompts_point_at_the_per_task_directory():
    research_prompt = build_research_prompt({"topic": "t", "engine": "advanced"},
                                            artifact_dir="/w/deep-research/abc")
    assert "/w/deep-research/abc" in research_prompt
    assert "notes/" in research_prompt
    assert "reports/report.md" in research_prompt
    modeling_prompt = build_modeling_prompt(dict(DEFAULTS, name="m", description="d",
                                                  dataPath="d.csv", target="y"),
                                            artifact_dir="/w/auto-research/abc")
    assert "/w/auto-research/abc" in modeling_prompt
    assert "rounds/NN-<实验slug>/code/" in modeling_prompt
    assert "rounds/NN-<实验slug>/models/" in modeling_prompt
    assert "rounds/NN-<实验slug>/metrics.json" in modeling_prompt
    assert "final/model/" in modeling_prompt
    assert build_research_prompt({"topic": "t", "engine": "advanced"}).count("产物目录") == 0


@contextmanager
def api(workspace, provider=None):
    server = WebServer(WebSettings(workspace=workspace), provider or object())
    server.start()
    try:
        with httpx.Client(base_url=f"http://127.0.0.1:{server.port}", trust_env=False, timeout=10) as client:
            yield server, client
    finally:
        server.shutdown()


def test_artifact_endpoints_serve_the_tree_and_a_zip(tmp_path):
    with api(tmp_path) as (server, client):
        created = client.post("/api/deepresearch/tasks", json={"topic": "artifacts"}).json()
        session_id = created["id"]
        root = server.tasks["deepresearch"].tasks.require(session_id)["artifact_dir"]
        (tmp_path / "deep-research" / session_id / "reports").mkdir(parents=True)
        (tmp_path / "deep-research" / session_id / "reports" / "report.md").write_text("# done", encoding="utf-8")
        tree = client.get(f"/api/deepresearch/tasks/{session_id}/artifacts")
        assert tree.status_code == 200
        report = tree.json()["entries"][0]["children"][0]
        assert report["name"] == "report.md"
        assert report["path"] == str(tmp_path / "deep-research" / session_id / "reports" / "report.md")
        archive = client.get(f"/api/deepresearch/tasks/{session_id}/artifacts/zip")
        assert archive.status_code == 200
        assert archive.headers["content-type"] == "application/zip"
        assert archive.content[:2] == b"PK"
        missing = "0" * 32
        assert client.get(f"/api/deepresearch/tasks/{missing}/artifacts").status_code == 404
        assert client.get(f"/api/deepresearch/tasks/{missing}/artifacts/zip").status_code == 404
        assert Path(root).is_dir()
