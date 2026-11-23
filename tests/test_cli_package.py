import os
from pathlib import Path
import subprocess
import sys
import tomllib


ROOT = Path(__file__).resolve().parents[1]


def test_cli_package_module_entrypoint():
    result = subprocess.run(
        [sys.executable, "-m", "vector_harness.cli", "--help"],
        cwd=ROOT,
        env=dict(os.environ, PYTHONPATH=str(ROOT / "src")),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert "vector-harness" in result.stdout
    assert "--workspace" in result.stdout
    assert result.stderr == ""


def test_console_script_targets_cli_package():
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert config["project"]["scripts"]["vector-harness"] == "vector_harness.cli:main"
    assert config["project"]["scripts"]["vector-harness-web"] == "vector_harness.web:main"
