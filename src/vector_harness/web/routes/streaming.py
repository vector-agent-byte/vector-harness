"""Legacy SSE responses and handler-free asynchronous run admission."""

import logging
import threading

from vector_harness.web.http import begin_event_stream, event_payload, send_json, write_event

_logger = logging.getLogger("vector_harness.web")


def _discard(_payload):
    pass


def _start_async(execute, starter=None):
    settled = threading.Event()
    started = False
    failure = None

    def ready():
        nonlocal started
        started = True
        settled.set()

    def run():
        nonlocal failure
        try:
            execute(_discard, ready, _discard)
            if not started:
                raise RuntimeError("Async run completed without signaling ready")
        except BaseException as error:
            if not started:
                failure = error
            else:
                _logger.exception("Async run failed after admission")
        finally:
            settled.set()

    if starter is None:
        threading.Thread(target=run, name="vector-async-run", daemon=True).start()
    else:
        starter(run)
    settled.wait()
    if failure is not None:
        raise failure


def stream_run(handler, execute):
    preferences = handler.headers.get("Prefer", "").split(",")
    if any(preference.split(";", 1)[0].strip().lower() == "respond-async" for preference in preferences):
        starter = getattr(getattr(handler, "server", None), "start_background_run", None)
        _start_async(execute, starter)
        send_json(handler, 202, {"accepted": True})
        return

    started = False

    def ready():
        nonlocal started
        started = True
        try:
            begin_event_stream(handler)
        except OSError:
            pass

    def emit(event):
        write_event(handler, event_payload(event))

    try:
        status, content = execute(emit, ready, lambda payload: write_event(handler, payload))
    except Exception as error:
        if not started:
            raise
        status, content = "error", str(error)
    write_event(handler, {"kind": "run_result", "status": status, "text": content,
                          "name": "", "tool_call_id": "", "arguments": None, "origin": ""})
