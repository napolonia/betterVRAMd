from __future__ import annotations

from vramd.core.config import VRAMdConfig
from vramd.worker.context_executor import pass_through_context_event_handler
from vramd.worker.process import WorkerProcess


class _Process:
    def poll(self):
        return None


class _Backend:
    def __init__(self):
        self.calls = []

    def wake_model(self):
        self.calls.append(("wake",))

    def is_ready(self):
        return True

    def run_model_turn(self, payload, *, on_event=None, on_context_event=None, request_tag=None):
        self.calls.append(("turn", payload, on_event, on_context_event, request_tag))
        return {"status": "completed"}

    def submit_tool_result(self, payload):
        self.calls.append(("tool_result", payload))
        return {"accepted": True}

    def submit_context_prepared(self, payload):
        self.calls.append(("context_prepared", payload))
        return {"accepted": True}

    def submit_context_decision(self, payload):
        self.calls.append(("context_decision", payload))
        return {"accepted": True}


class _ContextExecutor:
    is_running = True

    def __init__(self):
        self.events = []

    def enqueue(self, request_id, event):
        self.events.append((request_id, event))


def _worker():
    worker = WorkerProcess.__new__(WorkerProcess)
    worker._context_event_executor = _ContextExecutor()
    worker._process = _Process()
    worker._backend = _Backend()
    worker._model_state = "awake"
    worker._quarantined = False
    worker._gpu_layers = 1
    return worker


def test_worker_process_dispatches_complete_model_turn_to_its_backend():
    worker = _worker()
    events = []
    payload = {"turn_id": "turn-1", "messages": [], "tools": []}

    result = worker.run_model_turn(
        payload,
        on_event=events.append,
        request_tag=42,
    )

    assert result == {"status": "completed"}
    assert worker.backend.calls == [(
        "turn", payload, events.append, worker._context_event_executor.enqueue, 42
    )]


def test_worker_process_delivers_tool_outcome_to_same_owned_backend():
    worker = _worker()
    payload = {"turn_id": "turn-1", "tool_call_id": "call-1", "status": "completed"}

    result = worker.submit_tool_result(payload)

    assert result == {"accepted": True}
    assert worker.backend.calls == [("tool_result", payload)]


def test_worker_process_rejects_turn_dispatch_when_worker_is_not_running():
    worker = _worker()
    worker._process = None

    try:
        worker.run_model_turn({"turn_id": "turn-1"})
    except RuntimeError as exc:
        assert "inactive or unready Worker" in str(exc)
    else:
        raise AssertionError("Expected inactive Worker dispatch to fail")


def test_worker_process_wakes_its_sleeping_model_before_dispatch():
    worker = _worker()
    worker._model_state = "sleeping"
    payload = {"turn_id": "turn-2", "messages": [], "tools": []}

    result = worker.run_model_turn(payload)

    assert result == {"status": "completed"}
    assert worker.model_state == "awake"
    assert worker.backend.calls[0] == ("wake",)
    assert worker.backend.calls[1][0] == "turn"


def test_worker_process_does_not_wake_an_already_awake_model():
    worker = _worker()

    worker.run_model_turn({"turn_id": "turn-3"})

    assert worker.backend.calls[0][0] == "turn"
    assert worker.backend.calls[0][3] == worker._context_event_executor.enqueue
    assert all(call[0] != "wake" for call in worker.backend.calls)


def test_worker_process_delivers_context_replies_to_its_owned_backend():
    worker = _worker()
    prepared = {"model_turn_request_id": 41, "outcome": "ready"}
    decision = {"model_turn_request_id": 41, "decision": "accept"}

    assert worker.submit_context_prepared(prepared) == {"accepted": True}
    assert worker.submit_context_decision(decision) == {"accepted": True}
    assert worker.backend.calls == [
        ("context_prepared", prepared),
        ("context_decision", decision),
    ]



def test_worker_selects_context_pass_through_only_when_configured():
    pass_through_worker = WorkerProcess(
        VRAMdConfig(context_management_mode="pass_through")
    )
    assert pass_through_worker._context_event_handler is pass_through_context_event_handler

    fail_closed_worker = WorkerProcess(VRAMdConfig(context_management_mode="fail_closed"))
    assert fail_closed_worker._context_event_handler is None

    explicit_override = WorkerProcess(
        VRAMdConfig(context_management_mode="pass_through"),
        context_event_handler=None,
    )
    assert explicit_override._context_event_handler is None
