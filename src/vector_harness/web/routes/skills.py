"""全局技能 CRUD API。"""

from __future__ import annotations

import json
import urllib.request
from urllib.parse import unquote, urlsplit

from vector_harness.agent.application.errors import ServiceError
from vector_harness.web.global_skills import MAX_SKILL_IMPORT_BYTES
from vector_harness.web.http import JSON, read_body, object_body, send_bytes

_ZIP_MAGIC = b"PK\x03\x04"
_MAX_ZIP = MAX_SKILL_IMPORT_BYTES


def _send(handler, status: int, payload: object) -> None:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    send_bytes(handler, status, body, JSON,
               (("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff")))


def _require_body(handler) -> dict | None:
    raw = read_body(handler)
    if not raw:
        _send(handler, 400, {"error": "bad_request", "message": "请求体不能为空。"})
        return None
    payload = object_body(raw)
    if payload is None:
        _send(handler, 400, {"error": "bad_request", "message": "请求必须为 JSON 对象。"})
        return None
    return payload


def _err(handler, error: ServiceError) -> None:
    status = {"not_found": 404, "too_large": 413}.get(error.code, 400)
    _send(handler, status, {"error": error.code, "message": str(error)})


def list_skills(app, handler, _vars):
    _send(handler, 200, {
        "skills": app.global_skills.list_skills(),
        "dir": str(app.global_skills.directory),
    })


def create_skill(app, handler, _vars):
    payload = _require_body(handler)
    if payload is None:
        return
    try:
        result = app.global_skills.create_skill(
            str(payload.get("name", "")),
            str(payload.get("description", "")),
            str(payload.get("body", "")),
        )
        _send(handler, 201, result)
    except ServiceError as error:
        _err(handler, error)


def get_skill(app, handler, variables):
    try:
        _send(handler, 200, app.global_skills.get_skill(unquote(variables[0])))
    except ServiceError as error:
        _err(handler, error)


def update_skill(app, handler, variables):
    name = unquote(variables[0])
    payload = _require_body(handler)
    if payload is None:
        return
    try:
        desc = payload.get("description")
        body = payload.get("body")
        result = app.global_skills.update_skill(
            name,
            str(desc) if desc is not None else None,
            str(body) if body is not None else None,
        )
        _send(handler, 200, result)
    except ServiceError as error:
        _err(handler, error)


def toggle_skill(app, handler, variables):
    name = unquote(variables[0])
    payload = _require_body(handler)
    if payload is None:
        return
    enabled = payload.get("enabled")
    if not isinstance(enabled, bool):
        _send(handler, 400, {"error": "bad_request", "message": "enabled 必须为布尔值。"})
        return
    try:
        _send(handler, 200, app.global_skills.set_enabled(name, enabled))
    except ServiceError as error:
        _err(handler, error)


def delete_skill(app, handler, variables):
    try:
        app.global_skills.delete_skill(unquote(variables[0]))
        _send(handler, 200, {"ok": True})
    except ServiceError as error:
        _err(handler, error)


def import_from_url(app, handler, _vars):
    payload = _require_body(handler)
    if payload is None:
        return
    url = str(payload.get("url", "")).strip()
    if not url.startswith(("http://", "https://")):
        _send(handler, 400, {"error": "bad_request", "message": "URL 必须以 http:// 或 https:// 开头。"})
        return
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "vector-harness/1.0"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = resp.read(_MAX_ZIP + 1)
    except Exception as exc:
        _send(handler, 400, {"error": "download_failed", "message": f"下载失败：{exc}"})
        return
    if len(data) > _MAX_ZIP:
        _send(handler, 413, {"error": "too_large", "message": "下载文件不能超过 50MB。"})
        return
    lower = urlsplit(url).path.lower()
    try:
        if lower.endswith(".zip") or data[:4] == _ZIP_MAGIC:
            installed = app.global_skills.install_from_zip(data)
        else:
            try:
                text = data.decode("utf-8")
            except UnicodeError as error:
                raise ServiceError("invalid_format", "技能文件必须使用 UTF-8 编码。") from error
            installed = [app.global_skills.install_from_md(text)]
    except ServiceError as error:
        _err(handler, error)
        return
    _send(handler, 200, {"skills": installed, "count": len(installed)})


def import_from_zip(app, handler, _vars):
    content_length = handler.headers.get("Content-Length", "0")
    try:
        size = int(content_length)
    except ValueError:
        size = 0
    if size > _MAX_ZIP:
        _send(handler, 413, {"error": "too_large", "message": "ZIP 文件不能超过 50MB。"})
        return
    raw = read_body(handler)
    if len(raw) < 4:
        _send(handler, 400, {"error": "bad_request", "message": "未收到 ZIP 文件数据。"})
        return
    try:
        installed = app.global_skills.install_from_zip(raw)
    except ServiceError as error:
        _err(handler, error)
        return
    _send(handler, 200, {"skills": installed, "count": len(installed)})


ROUTES = [
    ("GET",    ("api", "configuration", "skills"),         list_skills),
    ("POST",   ("api", "skills"),                          create_skill),
    ("POST",   ("api", "skills", "import", "url"),         import_from_url),
    ("POST",   ("api", "skills", "import", "zip"),         import_from_zip),
    ("GET",    ("api", "skills", None),                    get_skill),
    ("POST",   ("api", "skills", None),                    update_skill),
    ("POST",   ("api", "skills", None, "toggle"),          toggle_skill),
    ("DELETE", ("api", "skills", None),                    delete_skill),
]
