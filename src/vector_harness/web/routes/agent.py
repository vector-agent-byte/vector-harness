"""Compatibility HTTP endpoints for agent session use cases."""

from vector_harness.agent.application.errors import ServiceError
from vector_harness.agent.application.modes import MODES
from vector_harness.web.http import object_body, query_first, read_body, send_json
from vector_harness.web.routes.streaming import stream_run


def skills(app, handler, _variables):
    send_json(handler, 200, {"skills": app.sessions.catalog()})


def create(app, handler, _variables):
    send_json(handler, 201, app.sessions.create())


def list_sessions(app, handler, _variables):
    model = getattr(app.provider, "model", "")
    sessions = app.sessions.list(query_first(handler.path, "kind"))
    active = app.runs.running_ids
    running_ids = [session["id"] for session in sessions if session["id"] in active]
    send_json(handler, 200, {"sessions": sessions,
                             "running_id": next(iter(running_ids), None),
                             "running_ids": running_ids,
                             "model": model if isinstance(model, str) else ""})


def detail(app, handler, variables):
    send_json(handler, 200, app.sessions.detail(variables[0]))


def delete(app, handler, variables):
    send_json(handler, 200, app.sessions.delete(variables[0]))


def stop(app, handler, variables):
    send_json(handler, 200, app.sessions.stop(variables[0]))


def mode(app, handler, variables):
    payload = object_body(read_body(handler))
    send_json(handler, 200, app.sessions.set_mode(variables[0], payload.get("mode") if payload else None))


def session_skills(app, handler, variables):
    payload = object_body(read_body(handler))
    if payload is None or "names" not in payload:
        raise ServiceError("bad_request")
    send_json(handler, 200, app.sessions.set_skills(variables[0], payload["names"]))


def skill(app, handler, variables):
    payload = object_body(read_body(handler))
    if payload is None or "name" not in payload:
        raise ServiceError("bad_request")
    name = payload["name"]
    if name is not None and not isinstance(name, str):
        raise ServiceError("bad_request")
    chosen = name.strip() if isinstance(name, str) else ""
    send_json(handler, 200, app.sessions.set_skills(variables[0], [chosen] if chosen else [], single=True))


def messages(app, handler, variables):
    session_id = variables[0]
    payload = object_body(read_body(handler))
    app.sessions.require(session_id)
    if payload is None or not isinstance(payload.get("text"), str):
        raise ServiceError("bad_request")
    if "mode" in payload and (
            not isinstance(payload["mode"], str) or payload["mode"] not in MODES):
        raise ServiceError("bad_request")
    stream_run(handler, lambda emit, ready, snapshot: app.messages.execute(
        session_id, payload["text"], payload.get("mode"), emit=emit, ready=ready, snapshot=snapshot))


ROUTES = [
    ("GET", ("api", "skills"), skills),
    ("GET", ("api", "sessions"), list_sessions),
    ("POST", ("api", "sessions"), create),
    ("GET", ("api", "sessions", None), detail),
    ("DELETE", ("api", "sessions", None), delete),
    ("POST", ("api", "sessions", None, "messages"), messages),
    ("POST", ("api", "sessions", None, "stop"), stop),
    ("POST", ("api", "sessions", None, "mode"), mode),
    ("POST", ("api", "sessions", None, "skill"), skill),
    ("POST", ("api", "sessions", None, "skills"), session_skills),
]
