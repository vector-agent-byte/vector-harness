"""Retryable, per-record import without transport or domain knowledge."""

from collections.abc import Mapping

from vector_harness.agent.application.errors import ServiceError
from vector_harness.agent.application.tasks import TaskApplication


class TaskImporter:
    def __init__(self, tasks: Mapping[str, TaskApplication]):
        self.tasks = tasks

    def import_records(self, records: list) -> dict:
        results = []
        for record in records:
            session_id = record.get("id") if isinstance(record, dict) else None
            try:
                if not isinstance(record, dict) or not isinstance(record.get("kind"), str):
                    raise ServiceError("bad_request")
                service = self.tasks.get(record["kind"])
                if service is None:
                    raise ServiceError("bad_request")
                results.append(service.import_legacy(session_id, record.get("config")))
            except (ServiceError, ValueError, OSError) as error:
                code = error.code if isinstance(error, ServiceError) else "invalid_metadata"
                results.append({"id": session_id, "status": "not_found" if code == "not_found" else "invalid",
                                "error": str(error)})
        return {"results": results}
