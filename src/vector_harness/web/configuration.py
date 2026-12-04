from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from urllib.parse import urlsplit

from tomlkit.exceptions import ParseError

from vector_harness.agent.application.errors import ServiceError
from vector_harness.agent.core.provider import OpenAICompatibleProvider
from vector_harness.web.config import _read_config, save_document

_VISIBILITY_FIELDS = (
    "visibility_agent", "visibility_deepresearch", "visibility_modeling", "visibility_configuration",
)
_VISIBILITY_KEYS = {
    "agent": "visibility_agent",
    "deepresearch": "visibility_deepresearch",
    "modeling": "visibility_modeling",
    "configuration": "visibility_configuration",
}
_BRAND_FIELDS = ("brand_name", "home_title", "home_intro")
_BRAND_LIMITS = {"brand_name": 40, "home_title": 80, "home_intro": 200}
_BRAND_DEFAULTS = {
    "brand_name": "Vector Harness",
    "home_title": "从一个想法，\n开始下一步。",
    "home_intro": "对话协作、深入研究、自动建模。\n选择适合的工作方式，让任务在这里向前推进。",
}
_MAIN_FIELDS = ("api_key", "base_url", "model", "workdir", "log_llm_messages", *_VISIBILITY_FIELDS, *_BRAND_FIELDS)
_FALLBACK_FIELDS = ("fallback_api_key", "fallback_base_url", "fallback_model")
_FIELDS = frozenset(_MAIN_FIELDS) | frozenset(_FALLBACK_FIELDS)
_LABELS = {
    "api_key": "API Key", "base_url": "接口地址", "model": "模型名称", "workdir": "工作目录",
    "brand_name": "应用名称", "home_title": "首页标题", "home_intro": "首页简介",
}
_FALLBACK_LABELS = {
    "fallback_api_key": "备用 API Key",
    "fallback_base_url": "备用接口地址",
    "fallback_model": "备用模型名称",
}
_FALLBACK_KEYS = {
    "api_key": "fallback_api_key",
    "base_url": "fallback_base_url",
    "model": "fallback_model",
}
_FALLBACK_PARTIAL = "备用模型需要 API Key、接口地址和模型名称三项同时填写，或全部留空以关闭。"


class ConfigurationService:
    def __init__(self, app) -> None:
        self.app = app

    def _path(self) -> Path:
        path = self.app.settings.config_file
        if path is None:
            raise ServiceError("config_unavailable", "此服务未指定配置文件，无法编辑配置。")
        return path

    def _document(self):
        try:
            return _read_config(self._path())
        except (ParseError, UnicodeError):
            raise ServiceError("invalid_config", "现有配置文件格式无效，请先修复文件后重试。") from None

    def read(self) -> dict:
        with self.app.runs.config_lock:
            document = self._document()
            values = {}
            for field in ("api_key", "base_url", "model"):
                value = getattr(self.app.provider, field, document.get(field, ""))
                values[field] = value if isinstance(value, str) else ""
            table = document.get("fallback")
            if not isinstance(table, Mapping):
                table = {}
            for key, field in _FALLBACK_KEYS.items():
                value = table.get(key, "")
                values[field] = value if isinstance(value, str) else ""
            visibility = document.get("visibility")
            if not isinstance(visibility, Mapping):
                visibility = {}
            for key, field in _VISIBILITY_KEYS.items():
                value = visibility.get(key, True)
                values[field] = value if isinstance(value, bool) else True
            for field in _BRAND_FIELDS:
                value = document.get(field)
                values[field] = value.strip() if isinstance(value, str) and value.strip() else _BRAND_DEFAULTS[field]
            return {
                "config_path": str(self._path()), **values,
                "workdir": str(self.app.workdir),
                "log_llm_messages": bool(getattr(self.app.provider, "log_messages",
                                                  document.get("log_llm_messages", False))),
            }

    def save(self, payload: dict) -> dict:
        with self.app.runs.config_lock:
            path = self._path()
            values = _validated(payload, path)
            fallback = values.pop("fallback")
            brand = {field: values.pop(field) for field in _BRAND_FIELDS}
            visibility = {key: values.pop(field) for key, field in _VISIBILITY_KEYS.items()}
            document = self._document()
            provider = OpenAICompatibleProvider(
                api_key=values["api_key"], base_url=values["base_url"], model=values["model"],
                log_messages=values["log_llm_messages"],
            )
            values["base_url"] = provider.base_url
            for field, value in values.items():
                document[field] = value
            for field, value in brand.items():
                document[field] = value
            table = document.get("fallback")
            if fallback is None:
                if "fallback" in document:
                    del document["fallback"]
            elif isinstance(table, Mapping):
                for key, field in _FALLBACK_KEYS.items():
                    table[key] = fallback[field]
            else:
                document["fallback"] = {key: fallback[field] for key, field in _FALLBACK_KEYS.items()}
            table = document.get("visibility")
            if isinstance(table, Mapping):
                for key, value in visibility.items():
                    table[key] = value
            else:
                document["visibility"] = visibility
            save_document(path, document)
            self.app.provider = provider
            self.app.runs.provider = provider
            self.app.workdir = Path(values["workdir"])
            return {
                "config_path": str(path), **values, **brand,
                **{field: (fallback[field] if fallback else "") for field in _FALLBACK_FIELDS},
                **{field: visibility[key] for key, field in _VISIBILITY_KEYS.items()},
            }


def _valid_url(value: str) -> bool:
    try:
        url = urlsplit(value)
        if (url.scheme not in {"http", "https"} or not url.hostname or url.username or url.password
                or url.query or url.fragment or any(char.isspace() for char in value)):
            return False
        return url.port is None or url.port != 0
    except ValueError:
        return False


def _fallback_values(payload: dict, fields: dict) -> dict | None:
    cleaned: dict[str, str] = {}
    for field in _FALLBACK_FIELDS:
        raw = payload.get(field, "")
        if not isinstance(raw, str):
            fields[field] = f"请输入有效的{_FALLBACK_LABELS[field]}，或全部留空以关闭备用模型。"
            return None
        value = raw.strip()
        if any(ord(char) < 32 for char in value):
            fields[field] = f"请输入有效的{_FALLBACK_LABELS[field]}。"
            return None
        cleaned[field] = value
    if not any(cleaned.values()):
        return None
    missing = [field for field, value in cleaned.items() if not value]
    if missing:
        for field in missing:
            fields[field] = _FALLBACK_PARTIAL
        return None
    if not _valid_url(cleaned["fallback_base_url"]):
        fields["fallback_base_url"] = "请输入有效的 HTTP 或 HTTPS 接口地址（不含凭据、查询参数或片段）。"
    return cleaned


def _brand_values(payload: dict, fields: dict) -> dict:
    cleaned = {}
    for field in _BRAND_FIELDS:
        raw = payload[field]
        label = _LABELS[field]
        if not isinstance(raw, str):
            fields[field] = f"请输入有效的{label}。"
            continue
        value = raw.replace("\r\n", "\n").replace("\r", "\n").strip()
        if not value or any(ord(char) < 32 and not (field != "brand_name" and char == "\n") for char in value):
            fields[field] = f"请输入有效的{label}。"
        elif len(value) > _BRAND_LIMITS[field]:
            fields[field] = f"{label}不能超过 {_BRAND_LIMITS[field]} 个字符。"
        else:
            cleaned[field] = value
    return cleaned


def _validated(payload: dict, path: Path) -> dict:
    missing = set(_MAIN_FIELDS) - set(payload)
    unknown = set(payload) - _FIELDS
    if missing or unknown:
        raise ServiceError("invalid_config", "请提交完整配置，且不要包含未知字段。")
    fields = {}
    values = {}
    for field, label in _LABELS.items():
        if field in _BRAND_FIELDS:
            continue
        raw = payload[field]
        if not isinstance(raw, str) or not raw.strip() or any(ord(char) < 32 for char in raw):
            fields[field] = f"请输入有效的{label}。"
        else:
            values[field] = raw.strip()
    if "base_url" in values and not _valid_url(values["base_url"]):
        fields["base_url"] = "请输入有效的 HTTP 或 HTTPS 接口地址（不含凭据、查询参数或片段）。"
    if "workdir" in values:
        try:
            workdir = Path(values["workdir"]).expanduser()
            if not workdir.is_absolute():
                workdir = path.resolve().parent / workdir
            workdir = workdir.resolve()
            if not workdir.is_dir():
                raise ValueError
            values["workdir"] = str(workdir)
        except (OSError, ValueError, RuntimeError):
            fields["workdir"] = "工作目录不存在、无法访问或不是文件夹。"
    if not isinstance(payload["log_llm_messages"], bool):
        fields["log_llm_messages"] = "日志开关必须为布尔值。"
    else:
        values["log_llm_messages"] = payload["log_llm_messages"]
    for field in _VISIBILITY_FIELDS:
        if not isinstance(payload[field], bool):
            fields[field] = "页面展示开关必须为布尔值。"
        else:
            values[field] = payload[field]
    values.update(_brand_values(payload, fields))
    fallback = _fallback_values(payload, fields)
    if fields:
        raise ServiceError("invalid_config", "请检查标记的配置项。", fields)
    values["fallback"] = fallback
    return values
