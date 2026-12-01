"""tests for [fallback] section in config.toml"""

from __future__ import annotations

import pytest

from vector_harness.agent.core.config import fallback_settings_from_config
from vector_harness.agent.types import ProviderError


def _write(tmp_path, text: str):
    path = tmp_path / "config.toml"
    path.write_text(text, encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# fallback_settings_from_config
# ---------------------------------------------------------------------------

def test_fallback_reads_all_three_keys(tmp_path) -> None:
    path = _write(tmp_path, """
[fallback]
api_key = "sk-fb"
base_url = "https://fb.example.com/v1"
model = "gpt-3.5-turbo"
""")
    settings = fallback_settings_from_config(path)
    assert settings == {
        "VECTOR_FALLBACK_API_KEY": "sk-fb",
        "VECTOR_FALLBACK_BASE_URL": "https://fb.example.com/v1",
        "VECTOR_FALLBACK_MODEL": "gpt-3.5-turbo",
    }


def test_fallback_partial_table_returns_only_present_keys(tmp_path) -> None:
    path = _write(tmp_path, """
[fallback]
model = "gpt-3.5-turbo"
""")
    settings = fallback_settings_from_config(path)
    assert settings == {"VECTOR_FALLBACK_MODEL": "gpt-3.5-turbo"}


def test_fallback_no_table_returns_empty(tmp_path) -> None:
    path = _write(tmp_path, 'model = "gpt-4o"\n')
    assert fallback_settings_from_config(path) == {}


def test_fallback_missing_file_returns_empty(tmp_path) -> None:
    assert fallback_settings_from_config(tmp_path / "nope.toml") == {}


def test_fallback_non_string_value_raises(tmp_path) -> None:
    path = _write(tmp_path, """
[fallback]
model = 123
""")
    with pytest.raises(ProviderError):
        fallback_settings_from_config(path)


def test_fallback_empty_string_raises(tmp_path) -> None:
    path = _write(tmp_path, """
[fallback]
api_key = ""
""")
    with pytest.raises(ProviderError):
        fallback_settings_from_config(path)


def test_fallback_table_not_dict_ignored(tmp_path) -> None:
    path = _write(tmp_path, 'fallback = "nope"\n')
    assert fallback_settings_from_config(path) == {}


def test_fallback_coexists_with_top_level_config(tmp_path) -> None:
    path = _write(tmp_path, """
api_key = "sk-main"
base_url = "https://api.example.com/v1"
model = "gpt-4o"

[fallback]
api_key = "sk-fb"
base_url = "https://fb.example.com/v1"
model = "gpt-3.5-turbo"
""")
    settings = fallback_settings_from_config(path)
    assert settings["VECTOR_FALLBACK_API_KEY"] == "sk-fb"
    assert settings["VECTOR_FALLBACK_MODEL"] == "gpt-3.5-turbo"


# ---------------------------------------------------------------------------
# suggested_fallback — config file + env priority
# ---------------------------------------------------------------------------

def _clear_env(monkeypatch) -> None:
    for name in ("VECTOR_FALLBACK_API_KEY", "VECTOR_FALLBACK_BASE_URL", "VECTOR_FALLBACK_MODEL"):
        monkeypatch.delenv(name, raising=False)


def test_suggested_fallback_reads_config_file(tmp_path, monkeypatch) -> None:
    from vector_harness.agent.core.retry import suggested_fallback

    _clear_env(monkeypatch)
    path = _write(tmp_path, """
[fallback]
api_key = "sk-fb"
base_url = "https://fb.example.com/v1"
model = "gpt-3.5-turbo"
""")
    fallback = suggested_fallback(object(), config_file=path)
    assert fallback is not None
    assert fallback.model == "gpt-3.5-turbo"
    assert fallback.base_url == "https://fb.example.com/v1"


def test_suggested_fallback_env_wins_over_config(tmp_path, monkeypatch) -> None:
    from vector_harness.agent.core.retry import suggested_fallback

    _clear_env(monkeypatch)
    monkeypatch.setenv("VECTOR_FALLBACK_MODEL", "env-model")
    path = _write(tmp_path, """
[fallback]
api_key = "sk-fb"
base_url = "https://fb.example.com/v1"
model = "config-model"
""")
    fallback = suggested_fallback(object(), config_file=path)
    assert fallback is not None
    assert fallback.model == "env-model"


def test_suggested_fallback_incomplete_returns_none(tmp_path, monkeypatch) -> None:
    from vector_harness.agent.core.retry import suggested_fallback

    _clear_env(monkeypatch)
    path = _write(tmp_path, """
[fallback]
model = "gpt-3.5-turbo"
""")
    assert suggested_fallback(object(), config_file=path) is None


def test_suggested_fallback_no_config_no_env_returns_none(tmp_path, monkeypatch) -> None:
    from vector_harness.agent.core.retry import suggested_fallback

    _clear_env(monkeypatch)
    assert suggested_fallback(object(), config_file=tmp_path / "nope.toml") is None


# ---------------------------------------------------------------------------
# wrap_with_retry threading config_file
# ---------------------------------------------------------------------------

def test_wrap_with_retry_builds_fallback_from_config(tmp_path, monkeypatch) -> None:
    from vector_harness.agent.core.retry import wrap_with_retry

    _clear_env(monkeypatch)
    path = _write(tmp_path, """
[fallback]
api_key = "sk-fb"
base_url = "https://fb.example.com/v1"
model = "gpt-3.5-turbo"
""")

    class _P:
        model = "primary"

    wrapped = wrap_with_retry(_P(), config_file=path)
    assert wrapped.fallback is not None
    assert wrapped.fallback.model == "gpt-3.5-turbo"


def test_wrap_with_retry_no_fallback_without_config(tmp_path, monkeypatch) -> None:
    from vector_harness.agent.core.retry import wrap_with_retry

    _clear_env(monkeypatch)

    class _P:
        model = "primary"

    wrapped = wrap_with_retry(_P(), config_file=tmp_path / "nope.toml")
    assert wrapped.fallback is None
