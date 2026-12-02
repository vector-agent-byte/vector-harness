"""HTTP lifecycle and composition root for agent and research services."""

from __future__ import annotations

import datetime
import logging
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from vector_harness.agent.application.errors import ServiceError
from vector_harness.agent.core.config import _vector_home
from vector_harness.agent.patterns.skills import Skills
from vector_harness.web.config import WebSettings, configured_workdir, save_workdir
from vector_harness.web.composition import create_services
from vector_harness.web.configuration import ConfigurationService
from vector_harness.web.global_skills import GlobalSkillsService
from vector_harness.web.http import segments, send_error, send_json
from vector_harness.web import terminal as terminal_session
from vector_harness.web.routes import agent, configuration, files, tasks, terminal
from vector_harness.web.routes import skills as skills_routes

_logger = logging.getLogger("vector_harness.web")
_ROUTES = [*agent.ROUTES, *tasks.ROUTES, *files.ROUTES, *terminal.ROUTES, *configuration.ROUTES,
           *skills_routes.ROUTES]
_ERROR_STATUS = {
    "not_found": 404,
    "busy": 409,
    "already_run": 409,
    "domain_mode": 409,
    "domain_task": 409,
    "skills_save_failed": 500,
    "invalid_metadata": 500,
}


def _log_path() -> Path:
    today = datetime.date.today().isoformat()
    return _vector_home() / "logs" / f"{today}.log"


def _setup_log(log_path: Path) -> logging.Handler:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(log_path, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-5s %(message)s", datefmt="%Y-%m-%d %H:%M:%S"))
    _logger.addHandler(handler)
    _logger.setLevel(logging.DEBUG)
    provider_logger = logging.getLogger("vector_harness.provider")
    provider_logger.addHandler(handler)
    provider_logger.setLevel(logging.DEBUG)
    return handler


class WebServer:
    def __init__(self, settings: WebSettings, provider: object) -> None:
        self.settings = settings
        self.provider = provider
        self.workdir = configured_workdir(settings.config_file,
                                          settings.workspace) if settings.config_file else settings.workspace.resolve()
        self.global_skills = GlobalSkillsService(_vector_home() / "skills")
        self._log_handler = _setup_log(_log_path())
        self.port = 0
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        services = create_services(settings, provider, self.skill_catalog, workdir=lambda: self.workdir,
                                   global_skills_dir=self.global_skills.directory)
        self.runs = services.runs
        self.metadata = services.metadata
        self.sessions = services.sessions
        self.tasks = services.tasks
        self.importer = services.importer
        self.messages = services.messages
        self.artifacts = services.artifacts
        self.configuration = ConfigurationService(self)

    def skill_catalog(self) -> list[dict]:
        directories = [self.global_skills.directory]
        if self.settings.skills_dir is not None and self.settings.skills_dir.resolve() != self.global_skills.directory:
            directories.append(self.settings.skills_dir)
        return Skills(directories).catalog()

    def save_workdir(self, path: Path) -> None:
        if self.settings.config_file is not None:
            save_workdir(self.settings.config_file, path)

    @property
    def running_id(self) -> str | None:
        return self.runs.running_id

    def request_stop(self, session_id: str) -> bool:
        return self.runs.stop(session_id)

    def start(self, host: str = "127.0.0.1", port: int = 0) -> None:
        self._bind(host, port)
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def listen(self, host: str, port: int) -> int:
        self._bind(host, port)
        return self.port

    def serve_forever(self, host: str, port: int) -> None:
        if self._httpd is None:
            self._bind(host, port)
        self._serve()

    def shutdown(self) -> None:
        for session_id in self.runs.running_ids:
            self.request_stop(session_id)
        terminal_session.kill_all()
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        if self._thread is not None:
            self._thread.join()
            self._thread = None
        _logger.removeHandler(self._log_handler)
        logging.getLogger("vector_harness.provider").removeHandler(self._log_handler)
        self._log_handler.close()

    def _bind(self, host: str, port: int) -> None:
        self._httpd = _BoundServer((host, port), self)
        self.port = int(self._httpd.server_address[1])

    def _serve(self) -> None:
        assert self._httpd is not None
        self._httpd.serve_forever()


class _BoundServer(ThreadingHTTPServer):
    daemon_threads = False

    def __init__(self, address, app: WebServer):
        self.app = app
        self._background_runs: set[threading.Thread] = set()
        self._background_lock = threading.Lock()
        super().__init__(address, _Handler)

    def start_background_run(self, target: Callable[[], None]) -> None:
        def run():
            try:
                target()
            finally:
                with self._background_lock:
                    self._background_runs.discard(threading.current_thread())

        worker = threading.Thread(target=run, name="vector-async-run", daemon=True)
        with self._background_lock:
            self._background_runs.add(worker)
            try:
                worker.start()
            except BaseException:
                self._background_runs.discard(worker)
                raise

    def server_close(self) -> None:
        super().server_close()
        with self._background_lock:
            workers = tuple(self._background_runs)
        for worker in workers:
            worker.join()


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        _route(self, "GET")

    def do_POST(self) -> None:
        _route(self, "POST")

    def do_DELETE(self) -> None:
        _route(self, "DELETE")

    def log_message(self, format: str, *args: object) -> None:
        _logger.info(format, *args)


def _match(method: str, parts: list[str]):
    for route_method, shape, endpoint in _ROUTES:
        if route_method == method and len(shape) == len(parts):
            if all(expected is None or expected == actual for expected, actual in zip(shape, parts)):
                return endpoint, [actual for expected, actual in zip(shape, parts) if expected is None]
    return None, []


def _route(handler: BaseHTTPRequestHandler, method: str) -> None:
    app = handler.server.app
    parts = segments(handler.path)
    try:
        if parts[:1] != ["api"] and method == "GET":
            files.serve_static(app, handler)
            return
        endpoint, variables = _match(method, parts)
        if endpoint is None:
            send_error(handler, 404, "not_found")
            return
        endpoint(app, handler, variables)
    except ServiceError as error:
        payload = {"error": error.code}
        if str(error) != error.code:
            payload["message"] = str(error)
        if error.fields:
            payload["fields"] = error.fields
        send_json(handler, _ERROR_STATUS.get(error.code, 400), payload)
    except (ValueError, OSError):
        _logger.exception("Request failed: %s %s", method, handler.path)
        send_error(handler, 500, "storage_error")
