from __future__ import annotations

from pathlib import Path
from urllib.parse import urlsplit

from tomlkit.exceptions import ParseError

from vector_harness.agent.application.errors import ServiceError
from vector_harness.agent.core.provider import OpenAICompatibleProvider
from vector_harness.web.config import _read_config, save_document

_FIELDS = {"api_key", "base_url", "model", "workdir", "log_llm_messages"}
_LABELS = {"api_key": "API Key", "base_url": "接口地址", "model": "模型名称", "workdir": "工作目录"}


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
            document = self._document()
            provider = OpenAICompatibleProvider(
                api_key=values["api_key"], base_url=values["base_url"], model=values["model"],
                log_messages=values["log_llm_messages"],
            )
            values["base_url"] = provider.base_url
            for field, value in values.items():
                document[field] = value
            save_document(path, document)
            self.app.provider = provider
            self.app.runs.provider = provider
            self.app.workdir = Path(values["workdir"])
            return {"config_path": str(path), **values}


def _validated(payload: dict, path: Path) -> dict:
    if set(payload) != _FIELDS:
        raise ServiceError("invalid_config", "请提交完整配置，且不要包含未知字段。")
    fields = {}
    values = {}
    for field, label in _LABELS.items():
        raw = payload[field]
        if not isinstance(raw, str) or not raw.strip() or any(ord(char) < 32 for char in raw):
            fields[field] = f"请输入有效的{label}。"
        else:
            values[field] = raw.strip()
    if "base_url" in values:
        try:
            url = urlsplit(values["base_url"])
            if (url.scheme not in {"http", "https"} or not url.hostname or url.username or url.password
                    or url.query or url.fragment or any(char.isspace() for char in values["base_url"])):
                raise ValueError
            if url.port is not None and url.port == 0:
                raise ValueError
        except ValueError:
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
    if fields:
        raise ServiceError("invalid_config", "请检查标记的配置项。", fields)
    return values
