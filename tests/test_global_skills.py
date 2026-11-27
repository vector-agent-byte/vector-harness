from __future__ import annotations

import asyncio
import io
import json
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from vector_harness.agent.application.errors import ServiceError
from vector_harness.agent.patterns.skills import Skills
from vector_harness.web.global_skills import GlobalSkillsService
from vector_harness.web.routes import skills as skill_routes


def skill_text(name: str = "alpha") -> str:
    return f"---\nname: {name}\ndescription: example\n---\n{name.upper()}_BODY\n"


def archive_bytes(entries: dict[str, str | bytes]) -> bytes:
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for filename, content in entries.items():
            archive.writestr(filename, content)
    return stream.getvalue()


def test_nested_bom_skill_is_visible_and_readable_by_agent(tmp_path: Path):
    directory = tmp_path / "ASR" / "nested"
    directory.mkdir(parents=True)
    (directory / "instructions.md").write_bytes(
        ("\ufeff" + skill_text().replace("\n", "\r\n")).encode("utf-8")
    )
    service = GlobalSkillsService(tmp_path)
    assert service.list_skills() == [{"name": "alpha", "description": "example", "enabled": True}]
    skills = Skills(tmp_path)
    assert "- alpha: example" in skills.index_prompt()
    assert "ALPHA_BODY" in asyncio.run(skills.read_tool().execute({"name": "alpha"}))


def test_invalid_utf8_does_not_break_scanning(tmp_path: Path):
    (tmp_path / "bad.md").write_bytes(b"\xff\xfe")
    (tmp_path / "good.md").write_text(skill_text(), encoding="utf-8")
    assert len(GlobalSkillsService(tmp_path).list_skills()) == 1
    assert len(Skills(tmp_path).catalog()) == 1


def test_disabled_skill_is_not_available_to_runtime(tmp_path: Path):
    service = GlobalSkillsService(tmp_path)
    service.install_from_md(skill_text())
    service.set_enabled("alpha", False)
    skills = Skills(tmp_path, only=["alpha"])
    assert "alpha" not in skills.index_prompt()
    assert asyncio.run(skills.read_tool().execute({"name": "alpha"})) == "Error: Unknown skill: alpha"
    service.set_enabled("alpha", True)
    assert "ALPHA_BODY" in asyncio.run(skills.read_tool().execute({"name": "alpha"}))


def test_nested_delete_removes_empty_ancestors_but_preserves_root(tmp_path: Path):
    directory = tmp_path / "bundle" / "ASR"
    directory.mkdir(parents=True)
    skill_path = directory / "SKILL.md"
    skill_path.write_text(skill_text(), encoding="utf-8")
    service = GlobalSkillsService(tmp_path)
    service.set_enabled("alpha", False)
    service.update_skill("alpha", "updated", "new body")
    assert "new body" in skill_path.read_text(encoding="utf-8")
    service.delete_skill("alpha")
    assert not (tmp_path / "bundle").exists()
    assert tmp_path.is_dir()
    assert service.list_skills() == []
    assert (tmp_path / "_disabled.json").read_text(encoding="utf-8") == "[]"


def test_delete_removes_skill_directory_and_resources(tmp_path: Path):
    directory = tmp_path / "ASR"
    directory.mkdir()
    (directory / "SKILL.md").write_text(skill_text(), encoding="utf-8")
    resource = directory / "resource.txt"
    resource.write_text("skill resource", encoding="utf-8")
    scripts = directory / "scripts"
    scripts.mkdir()
    (scripts / "run.py").write_text("print('ASR')", encoding="utf-8")
    sibling = tmp_path / "docx"
    sibling.mkdir()
    (sibling / "SKILL.md").write_text(skill_text("beta"), encoding="utf-8")
    GlobalSkillsService(tmp_path).delete_skill("alpha")
    assert not directory.exists()
    assert (sibling / "SKILL.md").is_file()
    assert tmp_path.is_dir()


@pytest.mark.parametrize("other_file", ["beta.md", "nested/SKILL.md"])
def test_delete_preserves_directory_shared_with_other_skills(tmp_path: Path, other_file: str):
    directory = tmp_path / "bundle"
    directory.mkdir()
    target = directory / "alpha.md"
    target.write_text(skill_text(), encoding="utf-8")
    other = directory / other_file
    other.parent.mkdir(parents=True, exist_ok=True)
    other.write_text(skill_text("beta"), encoding="utf-8")
    resource = directory / "resource.txt"
    resource.write_text("keep", encoding="utf-8")
    service = GlobalSkillsService(tmp_path)
    service.delete_skill("alpha")
    assert not target.exists()
    assert other.is_file()
    assert service.get_skill("beta")["name"] == "beta"
    assert resource.read_text(encoding="utf-8") == "keep"


def test_delete_root_skill_preserves_root_and_other_files(tmp_path: Path):
    service = GlobalSkillsService(tmp_path)
    service.install_from_md(skill_text())
    resource = tmp_path / "resource.txt"
    resource.write_text("keep", encoding="utf-8")
    service.delete_skill("alpha")
    assert not (tmp_path / "alpha.md").exists()
    assert resource.read_text(encoding="utf-8") == "keep"
    assert tmp_path.is_dir()


def test_delete_rejects_path_outside_skill_root(tmp_path: Path, monkeypatch):
    directory = tmp_path / "skills"
    directory.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    target = outside / "SKILL.md"
    target.write_text(skill_text(), encoding="utf-8")
    service = GlobalSkillsService(directory)
    monkeypatch.setattr(service, "_load_all", lambda: {"alpha": {"file": "../outside/SKILL.md"}})
    with pytest.raises(ServiceError):
        service.delete_skill("alpha")
    assert target.is_file()


def test_zip_installs_nested_skills_and_skips_non_skills(tmp_path: Path):
    service = GlobalSkillsService(tmp_path)
    result = service.install_from_zip(archive_bytes({
        "bundle/ASR/SKILL.md": "\ufeff" + skill_text().replace("\n", "\r\n"),
        "bundle/docx/SKILL.md": skill_text("beta"),
        "README.md": "not a skill",
    }))
    assert {skill["name"] for skill in result} == {"alpha", "beta"}
    assert {skill["name"] for skill in service.list_skills()} == {"alpha", "beta"}


def test_zip_preserves_skill_folder_scripts_license_and_empty_directories(tmp_path: Path):
    source = ("\ufeff" + skill_text("ASR").replace("\n", "\r\n")).encode("utf-8")
    entries = {
        "ASR/SKILL.md": source,
        "ASR/scripts/transcribe.py": b"print('transcribe')\r\n",
        "ASR/LICENSE.txt": b"license\n",
        "ASR/assets/model.bin": b"\x00\xff\x80",
        "ASR/cache/": b"",
    }
    service = GlobalSkillsService(tmp_path)
    assert service.install_from_zip(archive_bytes(entries)) == [{"name": "ASR", "description": "example"}]
    for filename, content in entries.items():
        if filename.endswith("/"):
            assert (tmp_path / filename).is_dir()
        else:
            assert (tmp_path / filename).read_bytes() == content
    assert not (tmp_path / "asr.md").exists()
    service.set_enabled("ASR", False)
    service.delete_skill("ASR")
    assert not (tmp_path / "ASR").exists()
    assert service.list_skills() == []


def test_zip_without_outer_directory_gets_a_skill_directory(tmp_path: Path):
    service = GlobalSkillsService(tmp_path)
    service.install_from_zip(archive_bytes({
        "SKILL.md": skill_text("ASR"),
        "scripts/transcribe.py": "transcribe",
        "LICENSE.txt": "license",
    }))
    assert (tmp_path / "asr" / "SKILL.md").read_text(encoding="utf-8") == skill_text("ASR")
    assert (tmp_path / "asr" / "scripts" / "transcribe.py").read_text() == "transcribe"
    assert (tmp_path / "asr" / "LICENSE.txt").read_text() == "license"


def test_zip_with_multiple_root_skills_keeps_each_skill_and_shared_resources(tmp_path: Path):
    service = GlobalSkillsService(tmp_path)
    result = service.install_from_zip(archive_bytes({
        "alpha.md": skill_text(), "beta.md": skill_text("beta"),
        "scripts/run.py": "shared script", "README.md": "shared docs",
    }))
    assert {skill["name"] for skill in result} == {"alpha", "beta"}
    for name in ("alpha", "beta"):
        assert (tmp_path / name / f"{name}.md").is_file()
        assert (tmp_path / name / "scripts" / "run.py").read_text() == "shared script"
        assert (tmp_path / name / "README.md").read_text() == "shared docs"
    assert not (tmp_path / "alpha" / "beta.md").exists()
    assert not (tmp_path / "beta" / "alpha.md").exists()


@pytest.mark.parametrize("entries", [
    {"ASR/scripts/run.py": "one", "ASR/scripts/RUN.py": "two"},
    {"ASR/scripts": "file", "ASR/scripts/run.py": "script"},
    {"ASR/scripts/run.py": "one", "asr/LICENSE.txt": "two"},
])
def test_zip_rejects_conflicting_resource_paths(tmp_path: Path, entries):
    with pytest.raises(ServiceError):
        GlobalSkillsService(tmp_path).install_from_zip(archive_bytes({"ASR/SKILL.md": skill_text(), **entries}))
    assert not (tmp_path / "ASR").exists()


def test_zip_batch_keeps_resources_and_skips_existing_skill_packages(tmp_path: Path):
    service = GlobalSkillsService(tmp_path)
    service.install_from_md(skill_text())
    result = service.install_from_zip(archive_bytes({
        "bundle/alpha/SKILL.md": skill_text(),
        "bundle/alpha/scripts/run.py": "alpha script",
        "bundle/beta/SKILL.md": skill_text("beta"),
        "bundle/beta/scripts/run.py": "beta script",
    }))
    assert result == [{"name": "beta", "description": "example"}]
    assert not (tmp_path / "bundle" / "alpha").exists()
    assert (tmp_path / "bundle" / "beta" / "scripts" / "run.py").read_text() == "beta script"
    assert "ALPHA_BODY" in service.get_skill("alpha")["body"]


def test_zip_does_not_overwrite_existing_directory_resources(tmp_path: Path):
    directory = tmp_path / "ASR"
    directory.mkdir()
    license_file = directory / "LICENSE.txt"
    license_file.write_text("keep", encoding="utf-8")
    with pytest.raises(ServiceError):
        GlobalSkillsService(tmp_path).install_from_zip(archive_bytes({
            "ASR/SKILL.md": skill_text(), "ASR/LICENSE.txt": "replace",
        }))
    assert license_file.read_text() == "keep"
    assert not (directory / "SKILL.md").exists()


@pytest.mark.parametrize("filename", [
    "../escape.py", "/absolute.py", "C:/absolute.py", "ASR/../../escape.py",
    "ASR\\..\\..\\escape.py", "ASR/script.py:payload", "ASR/NUL", "ASR/scripts./run.py",
])
def test_zip_rejects_unsafe_resource_paths_before_installing(tmp_path: Path, filename: str):
    directory = tmp_path / "skills"
    service = GlobalSkillsService(directory)
    with pytest.raises(ServiceError):
        service.install_from_zip(archive_bytes({"ASR/SKILL.md": skill_text(), filename: "bad"}))
    assert not directory.exists()
    assert not (tmp_path / "escape.py").exists()


def test_zip_rejects_symbolic_link_resources(tmp_path: Path):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr("ASR/SKILL.md", skill_text())
        link = zipfile.ZipInfo("ASR/scripts")
        link.create_system = 3
        link.external_attr = 0o120777 << 16
        archive.writestr(link, "../../outside")
    with pytest.raises(ServiceError):
        GlobalSkillsService(tmp_path).install_from_zip(stream.getvalue())
    assert not (tmp_path / "ASR").exists()


def test_zip_resource_size_counts_toward_uncompressed_limit(tmp_path: Path, monkeypatch):
    import vector_harness.web.global_skills as module

    monkeypatch.setattr(module, "MAX_SKILL_IMPORT_BYTES", 512)
    with pytest.raises(ServiceError):
        module.GlobalSkillsService(tmp_path).install_from_zip(archive_bytes({
            "ASR/SKILL.md": skill_text(), "ASR/assets/model.bin": b"x" * 4096,
        }))
    assert not (tmp_path / "ASR").exists()


def test_zip_corrupt_resource_prevents_partial_install(tmp_path: Path):
    data = bytearray(archive_bytes({"ASR/SKILL.md": skill_text(), "ASR/scripts/run.py": "run"}))
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        info = archive.getinfo("ASR/scripts/run.py")
        data[info.header_offset + 30 + len(info.filename)] = 0xFF
    service = GlobalSkillsService(tmp_path)
    with pytest.raises(ServiceError):
        service.install_from_zip(bytes(data))
    assert service.list_skills() == []
    assert not (tmp_path / "ASR").exists()


@pytest.mark.parametrize("entries", [{"README.md": "not a skill"}, {"bad.md": b"\xff\xfe"}])
def test_zip_without_valid_skills_is_an_error(tmp_path: Path, entries):
    with pytest.raises(ServiceError):
        GlobalSkillsService(tmp_path).install_from_zip(archive_bytes(entries))


def test_zip_with_only_duplicates_is_an_error(tmp_path: Path):
    service = GlobalSkillsService(tmp_path)
    service.install_from_md(skill_text())
    with pytest.raises(ServiceError):
        service.install_from_zip(archive_bytes({"SKILL.md": skill_text()}))


def test_zip_corrupt_compression_returns_service_error_without_partial_install(tmp_path: Path):
    data = bytearray(archive_bytes({"alpha.md": skill_text(), "beta.md": skill_text("beta")}))
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        info = archive.getinfo("beta.md")
        data[info.header_offset + 30 + len(info.filename)] = 0xFF
    service = GlobalSkillsService(tmp_path)
    with pytest.raises(ServiceError):
        service.install_from_zip(bytes(data))
    assert service.list_skills() == []


def test_zip_rejects_excessive_uncompressed_size_before_installing(tmp_path: Path, monkeypatch):
    import vector_harness.web.global_skills as module

    monkeypatch.setattr(module, "MAX_SKILL_IMPORT_BYTES", 128, raising=False)
    with pytest.raises(ServiceError):
        module.GlobalSkillsService(tmp_path).install_from_zip(archive_bytes({
            "alpha.md": skill_text(), "large.md": skill_text("large") + "x" * 1024,
        }))
    assert not list(tmp_path.glob("*.md"))


class ImportHandler:
    def __init__(self, body: bytes):
        self.headers = {"Content-Length": str(len(body))}
        self.rfile = io.BytesIO(body)
        self.wfile = io.BytesIO()
        self.status = None

    def send_response(self, status):
        self.status = status

    def send_header(self, _name, _value):
        pass

    def end_headers(self):
        pass

    def payload(self):
        return json.loads(self.wfile.getvalue())


def test_url_import_rejects_oversize_instead_of_installing_truncated_markdown(tmp_path: Path, monkeypatch):
    data = (skill_text() + "x" * 1024).encode("utf-8")
    monkeypatch.setattr(skill_routes, "_MAX_ZIP", 128)
    monkeypatch.setattr(skill_routes.urllib.request, "urlopen", lambda *_args, **_kwargs: io.BytesIO(data))
    service = GlobalSkillsService(tmp_path)
    handler = ImportHandler(json.dumps({"url": "https://example.com/skill.md"}).encode())
    skill_routes.import_from_url(SimpleNamespace(global_skills=service), handler, [])
    assert handler.status == 413
    assert handler.payload()["error"] == "too_large"
    assert service.list_skills() == []


@pytest.mark.parametrize("data", [skill_text().encode() + b"\xff", b"PK\x03\x04broken"])
def test_url_import_rejects_corrupt_content(tmp_path: Path, monkeypatch, data):
    monkeypatch.setattr(skill_routes.urllib.request, "urlopen", lambda *_args, **_kwargs: io.BytesIO(data))
    service = GlobalSkillsService(tmp_path)
    handler = ImportHandler(json.dumps({"url": "https://example.com/download"}).encode())
    skill_routes.import_from_url(SimpleNamespace(global_skills=service), handler, [])
    assert handler.status == 400
    assert handler.payload()["error"] == "invalid_format"
    assert service.list_skills() == []


@pytest.mark.parametrize("archive", [False, True])
def test_url_import_detects_markdown_and_zip_without_extension(tmp_path: Path, monkeypatch, archive):
    data = archive_bytes({"nested/SKILL.md": skill_text(), "nested/scripts/run.py": "run"}) if archive else ("\ufeff" + skill_text()).encode()
    monkeypatch.setattr(skill_routes.urllib.request, "urlopen", lambda *_args, **_kwargs: io.BytesIO(data))
    handler = ImportHandler(json.dumps({"url": "https://example.com/download?raw=true"}).encode())
    service = GlobalSkillsService(tmp_path)
    skill_routes.import_from_url(SimpleNamespace(global_skills=service), handler, [])
    assert handler.status == 200
    assert handler.payload()["count"] == 1
    assert service.get_skill("alpha")["enabled"] is True
    if archive:
        assert (tmp_path / "nested" / "scripts" / "run.py").read_text() == "run"


def test_zip_upload_installs_all_skills(tmp_path: Path):
    handler = ImportHandler(archive_bytes({
        "ASR/SKILL.md": skill_text(), "ASR/scripts/run.py": "ASR script",
        "docx/SKILL.md": skill_text("beta"), "docx/LICENSE.txt": "license",
    }))
    skill_routes.import_from_zip(SimpleNamespace(global_skills=GlobalSkillsService(tmp_path)), handler, [])
    assert handler.status == 200
    assert handler.payload()["count"] == 2
    assert (tmp_path / "ASR" / "scripts" / "run.py").read_text() == "ASR script"
    assert (tmp_path / "docx" / "LICENSE.txt").read_text() == "license"


def test_zip_upload_rejects_oversize_before_reading_body(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(skill_routes, "_MAX_ZIP", 10)
    handler = ImportHandler(b"x" * 11)
    skill_routes.import_from_zip(SimpleNamespace(global_skills=GlobalSkillsService(tmp_path)), handler, [])
    assert handler.status == 413
    assert handler.rfile.tell() == 0
