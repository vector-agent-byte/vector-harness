"""交互终端路由：持久 Shell 进程 + SSE 实时输出流。"""

from __future__ import annotations

import queue as _queue

from vector_harness.web import terminal as _terminal
from vector_harness.web.http import (
    begin_event_stream,
    object_body,
    read_body,
    send_error,
    send_json,
    write_event,
)


def info(app, handler, _variables):
    session = _terminal.get_session("default", app.workdir)
    info_data = session.platform_info
    info_data["alive"] = session.is_alive
    send_json(handler, 200, info_data)


def stream(app, handler, _variables):
    """SSE 长连接：实时推送 Shell 输出。"""
    session = _terminal.get_session("default", app.workdir)
    q = session.subscribe()
    session.ensure_alive()
    begin_event_stream(handler)
    try:
        while True:
            try:
                kind, text = q.get(timeout=15)
            except _queue.Empty:
                try:
                    handler.wfile.write(b": ping\n\n")
                    handler.wfile.flush()
                except OSError:
                    break
                continue
            if kind == "exit":
                write_event(handler, {"type": "exit"})
                break
            write_event(handler, {"type": "output", "text": text})
    except OSError:
        pass
    finally:
        session.unsubscribe(q)


def send_input(app, handler, _variables):
    payload = object_body(read_body(handler))
    if payload is None or not isinstance(payload.get("text"), str):
        send_error(handler, 400, "bad_request")
        return
    session = _terminal.get_session("default", app.workdir)
    session.write(payload["text"])
    send_json(handler, 200, {"ok": True})


def resize(app, handler, _variables):
    payload = object_body(read_body(handler))
    cols = payload.get("cols") if payload else None
    rows = payload.get("rows") if payload else None
    if not isinstance(cols, int) or not isinstance(rows, int) or cols < 2 or rows < 1:
        send_error(handler, 400, "bad_request")
        return
    session = _terminal.get_session("default", app.workdir)
    session.resize(min(cols, 1000), min(rows, 500))
    send_json(handler, 200, {"ok": True})


def reset(app, handler, _variables):
    session = _terminal.get_session("default", app.workdir)
    session.kill()
    send_json(handler, 200, {"ok": True})


ROUTES = [
    ("GET", ("api", "terminal"), info),
    ("GET", ("api", "terminal", "stream"), stream),
    ("POST", ("api", "terminal", "input"), send_input),
    ("POST", ("api", "terminal", "resize"), resize),
    ("POST", ("api", "terminal", "reset"), reset),
]
