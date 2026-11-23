import ast
from pathlib import Path

from tests.test_import_boundary import imports_of


ROOT = Path(__file__).resolve().parents[1] / "src" / "vector_harness"
MODULES = {"agent", "deepresearch", "autoresearch", "cli", "web"}


def test_package_root_has_only_five_modules():
    directories = {path.name for path in ROOT.iterdir() if path.is_dir() and path.name != "__pycache__"}
    assert directories == MODULES
    assert {path.name for path in ROOT.glob("*.py")} == {"__init__.py"}


def test_terminal_adapters_live_in_cli_package():
    assert (ROOT / "cli" / "__init__.py").is_file()
    assert (ROOT / "cli" / "__main__.py").is_file()
    assert (ROOT / "cli" / "render.py").is_file()
    assert not (ROOT / "agent" / "cli.py").exists()
    assert not (ROOT / "agent" / "cli_render.py").exists()


def test_non_cli_modules_do_not_depend_on_cli():
    for name in MODULES - {"cli"}:
        assert imports_of(list((ROOT / name).rglob("*.py")), ("vector_harness.cli",)) == []


def test_application_depends_on_ports_not_concrete_adapters():
    assert imports_of(list((ROOT / "agent" / "application").rglob("*.py")), (
        "vector_harness.agent.infrastructure",
        "vector_harness.agent.bootstrap",
        "vector_harness.bootstrap",
        "vector_harness.agent.assembly",
        "vector_harness.cli",
    )) == []


def test_web_adapters_do_not_import_concrete_agent_infrastructure():
    adapters = [path for path in (ROOT / "web").rglob("*.py") if path.name != "composition.py"]
    assert imports_of(adapters, ("vector_harness.agent.infrastructure",)) == []


def test_research_domains_are_pure_and_independent():
    for name in ("deepresearch", "autoresearch"):
        domain = ROOT / name / "domain"
        assert domain.is_dir()
        assert imports_of(list(domain.rglob("*.py")), (
            "vector_harness.web", "vector_harness.agent.application",
            "vector_harness.agent.infrastructure", f"vector_harness.{name}.application",
        )) == []
        other = "autoresearch" if name == "deepresearch" else "deepresearch"
        assert imports_of(list((ROOT / name).rglob("*.py")), (f"vector_harness.{other}",)) == []


def test_agent_contains_no_research_business_discriminators():
    forbidden = {"autoresearch", "deepresearch", "experiments", "parentExperimentId", "parentSessionId"}
    offenders = []
    for path in (ROOT / "agent").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in forbidden:
                offenders.append(f"{path.relative_to(ROOT)}:{node.lineno}: {node.value}")
    assert offenders == []


def test_package_has_no_dynamic_compatibility_aliases():
    for path in ROOT.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                assert not any(isinstance(target, ast.Subscript) and
                               ast.unparse(target.value) == "sys.modules" for target in node.targets), path
