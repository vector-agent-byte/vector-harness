"""全局技能 CRUD API。"""

from __future__ import annotations

import json
from urllib.parse import unquote

from vector_harness.agent.application.errors import ServiceError
from vector_harness.web.http import JSON, read_body, object_body, send_bytes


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
    status = 404 if error.code == "not_found" else 400
    _send(handler, status, {"error": error.code, "message": str(error)})


def list_skills(app, handler, _vars):
    _send(handler, 200, {"skills": app.global_skills.list_skills()})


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


ROUTES = [
    ("GET",    ("api", "skills"),                    list_skills),
    ("POST",   ("api", "skills"),                    create_skill),
    ("GET",    ("api", "skills", None),              get_skill),
    ("POST",   ("api", "skills", None),              update_skill),
    ("POST",   ("api", "skills", None, "toggle"),    toggle_skill),
    ("DELETE", ("api", "skills", None),              delete_skill),
]
