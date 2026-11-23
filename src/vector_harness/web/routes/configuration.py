import json
from urllib.parse import urlsplit

from vector_harness.agent.application.errors import ServiceError
from vector_harness.web.http import JSON, object_body, read_body, send_bytes


def _send(handler, status, payload):
    send_bytes(handler, status, json.dumps(payload, ensure_ascii=False).encode("utf-8"), JSON,
               (("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff")))


def _allowed(handler) -> bool:
    host = handler.headers.get("Host", "")
    try:
        target = urlsplit(f"http://{host}")
        if (target.hostname not in {"127.0.0.1", "localhost", "::1"} or target.port == 0
                or target.username or target.password or target.path or target.query or target.fragment):
            return False
    except ValueError:
        return False
    origin = handler.headers.get("Origin")
    return (origin is None or origin == f"http://{host}") and handler.headers.get("Sec-Fetch-Site") != "cross-site"


def _handle(app, handler, *, save=False):
    if not _allowed(handler):
        _send(handler, 403, {"error": "forbidden", "message": "配置仅允许本机同源访问。"})
        return
    try:
        if save:
            if handler.headers.get_content_type() != "application/json":
                _send(handler, 415, {"error": "bad_request", "message": "请使用 JSON 提交配置。"})
                return
            try:
                length = int(handler.headers.get("Content-Length", "0"))
            except ValueError:
                length = 0
            if length <= 0 or length > 65536:
                raise ServiceError("bad_request", "配置请求为空或过大。")
            payload = object_body(read_body(handler))
            if payload is None:
                raise ServiceError("bad_request", "配置必须为 JSON 对象。")
            result = app.configuration.save(payload)
        else:
            result = app.configuration.read()
        _send(handler, 200, result)
    except ServiceError as error:
        payload: dict[str, object] = {"error": error.code, "message": str(error)}
        if error.fields:
            payload["fields"] = error.fields
        _send(handler, 503 if error.code == "config_unavailable" else 400, payload)
    except OSError:
        _send(handler, 500, {"error": "config_save_failed" if save else "config_read_failed",
                            "message": "无法保存配置，请检查文件权限后重试。" if save else "无法读取配置，请检查文件权限后重试。"})


def read(app, handler, _variables):
    _handle(app, handler)


def save(app, handler, _variables):
    _handle(app, handler, save=True)


ROUTES = [
    ("GET", ("api", "configuration"), read),
    ("POST", ("api", "configuration"), save),
]
