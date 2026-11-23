from __future__ import annotations

import threading
import time
from collections import OrderedDict
from copy import deepcopy
from uuid import uuid4

from vector_harness.agent.types import ProviderEvent


class RunActivity:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._runs: OrderedDict[str, dict] = OrderedDict()

    def start(self, session_id: str) -> None:
        now = time.time()
        with self._lock:
            self._runs[session_id] = {
                "run_id": uuid4().hex, "sequence": 0, "started_at": now,
                "last_activity_at": now, "finished_at": None,
                "worker_active": True, "stop_requested": False,
                "phase": "starting", "units": [self._unit("main", "", now)],
            }
            self._runs.move_to_end(session_id)
            while len(self._runs) > 128:
                self._runs.popitem(last=False)

    @staticmethod
    def _unit(unit_id: str, origin: str, now: float) -> dict:
        return {"id": unit_id, "origin": origin,
                "parent_tool_call_id": unit_id if origin == "child" else "",
                "phase": "starting", "last_activity_at": now, "active_tools": []}

    def record(self, session_id: str, event: ProviderEvent) -> None:
        with self._lock:
            run = self._runs.get(session_id)
            if run is None or not run["worker_active"]:
                return
            now = time.time()
            unit_id = event.parent_tool_call_id if event.origin == "child" else "main"
            if not unit_id:
                return
            unit = next((unit for unit in run["units"] if unit["id"] == unit_id), None)
            if unit is None:
                unit = self._unit(unit_id, event.origin, now)
                run["units"].append(unit)
            unit["last_activity_at"] = run["last_activity_at"] = now
            run["sequence"] += 1
            if event.kind == "model_request_start":
                unit["phase"] = "waiting_model"
            elif event.kind in {"text_delta", "thinking_delta", "tool_call_start", "tool_call_end"}:
                unit["phase"] = "generating"
            elif event.kind == "tool_execution_start":
                unit["active_tools"].append({"tool_call_id": event.tool_call_id,
                                             "name": event.name, "started_at": now})
                unit["phase"] = "waiting_children" if event.name == "delegate" else "running_tools"
            elif event.kind == "tool_result":
                unit["active_tools"] = [tool for tool in unit["active_tools"]
                                        if tool["tool_call_id"] != event.tool_call_id]
                unit["phase"] = "running_tools" if unit["active_tools"] else "starting"
            elif event.kind == "run_end":
                unit["phase"] = "finished"
                unit["active_tools"] = []
            run["phase"] = run["units"][0]["phase"]

    def request_stop(self, session_id: str) -> None:
        with self._lock:
            if session_id in self._runs:
                self._runs[session_id]["stop_requested"] = True
                self._runs[session_id]["sequence"] += 1

    def finish(self, session_id: str, status: str) -> None:
        with self._lock:
            run = self._runs.get(session_id)
            if run is None:
                return
            run.update(worker_active=False, phase="finished", finished_at=time.time(), status=status)
            run["sequence"] += 1
            for unit in run["units"]:
                unit.update(phase="finished", active_tools=[])

    def snapshot(self, session_id: str) -> dict | None:
        with self._lock:
            value = deepcopy(self._runs.get(session_id))
        if value is not None:
            value["observed_at"] = time.time()
        return value
