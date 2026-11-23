from vector_harness.agent.infrastructure.activity import RunActivity
from vector_harness.agent.types import ProviderEvent


def test_activity_tracks_parallel_children_and_freezes_terminal_state():
    tracker = RunActivity()
    tracker.start("session")
    tracker.record("session", ProviderEvent(kind="model_request_start"))
    assert tracker.snapshot("session")["phase"] == "waiting_model"
    for parent in ("one", "two"):
        tracker.record("session", ProviderEvent(kind="tool_execution_start", name="shell", tool_call_id=parent + "-tool", origin="child", parent_tool_call_id=parent))
    value = tracker.snapshot("session")
    assert len([unit for unit in value["units"] if unit["active_tools"]]) == 2
    tracker.request_stop("session")
    assert tracker.snapshot("session")["worker_active"] is True
    tracker.finish("session", "stopped")
    value = tracker.snapshot("session")
    assert value["finished_at"] >= value["started_at"]
    assert not value["worker_active"]
    assert not any(unit["active_tools"] for unit in value["units"])


def test_activity_snapshot_isolated_and_bounded():
    tracker = RunActivity()
    tracker.start("session")
    old = tracker.snapshot("session")
    tracker.start("session")
    assert old["run_id"] != tracker.snapshot("session")["run_id"]
    value = tracker.snapshot("session")
    value["units"].clear()
    assert tracker.snapshot("session")["units"]
    previous = tracker.snapshot("session")["last_activity_at"]
    assert tracker.snapshot("session")["last_activity_at"] == previous
    for index in range(129):
        tracker.start(str(index))
        tracker.finish(str(index), "complete")
    assert tracker.snapshot("session") is None
