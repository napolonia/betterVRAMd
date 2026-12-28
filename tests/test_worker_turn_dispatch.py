from __future__ import annotations

from threading import RLock

from vramd.core.config import VRAMdConfig
from vramd.inference.base import InferenceCancelledError
from vramd.worker.context_executor import pass_through_context_event_handler
from vramd.worker.context_session import ManagedContextSessionStore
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
    worker._active_tool_summary_preferences = {}
    worker._active_tool_event_ids = {}
    worker._active_tool_summary_preferences_lock = RLock()
    worker._message_summary_strategy_enabled = False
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


def test_worker_summarizes_only_a_completed_final_assistant_response(monkeypatch):
    worker = _worker()
    worker._message_summary_strategy_enabled = True
    worker.backend.run_model_turn = lambda *_args, **_kwargs: {
        "status": "completed",
        "finish_reason": "stop",
        "message": {"role": "assistant", "content": "The actual final answer."},
    }
    generated = []

    def summarize(**kwargs):
        generated.append(kwargs)
        return "Summary of the final answer."

    monkeypatch.setattr(worker, "_summarize_conversation_message", summarize)

    result = worker.run_model_turn({"turn_id": "turn-summary"}, request_tag=81)

    assert result["assistant_message_summary"] == "Summary of the final answer."
    assert len(generated) == 1
    assert generated[0]["role"] == "assistant"
    assert generated[0]["content"] == "The actual final answer."
    assert generated[0]["message_id"] == "pending-assistant-81"


def test_worker_does_not_summarize_an_incomplete_assistant_response(monkeypatch):
    worker = _worker()
    worker._message_summary_strategy_enabled = True
    worker.backend.run_model_turn = lambda *_args, **_kwargs: {
        "status": "completed",
        "finish_reason": "length",
        "message": {"role": "assistant", "content": "A truncated answer."},
    }
    generated = []
    monkeypatch.setattr(
        worker,
        "_summarize_conversation_message",
        lambda **kwargs: generated.append(kwargs) or "Must not be generated.",
    )

    result = worker.run_model_turn({"turn_id": "turn-incomplete"}, request_tag=82)

    assert "assistant_message_summary" not in result
    assert generated == []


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

    
def test_worker_selects_managed_context_session_only_for_managed_mode():
    managed_worker = WorkerProcess(VRAMdConfig(
        context_management_mode="managed",
        context_safety_margin_percent=8.5,
        context_history_retention="protect_recent",
        context_protected_recent_turns=4,
    ))
    assert isinstance(managed_worker._context_session_store, ManagedContextSessionStore)
    assert managed_worker._context_event_handler == managed_worker._handle_managed_context_event
    assert managed_worker._context_session_store._policy == {
        "safety_margin_percent": 8.5,
        "history_retention": "protect_recent",
        "protected_recent_turns": 4,
    }

    explicit_override = WorkerProcess(
        VRAMdConfig(context_management_mode="managed"),
        context_event_handler=None,
    )
    assert explicit_override._context_session_store is None
    assert explicit_override._context_event_handler is None


def test_worker_discards_managed_context_session_after_logical_turn_returns():
    worker = _worker()
    worker._context_session_store = ManagedContextSessionStore()
    worker._context_session_store.handle_event(1, {
        "type": "context_prepare",
        "turn_id": "turn-cleanup",
        "stage_id": "stage-1",
        "stage_sequence": 1,
        "candidate_revision": 0,
        "conversation_id": "conversation-cleanup",
        "source_manifest": {"messages": [], "dependencies": []},
        "messages": [],
        "provenance": [],
    })

    result = worker.run_model_turn({"turn_id": "turn-cleanup"})

    assert result["status"] == "completed"
    assert result["context_diagnostics"] == {
        "mode": "managed",
        "outcome": "accepted",
        "history_retention": "maximum",
        "safety_margin_percent": 5.0,
        "protected_recent_turns": 0,
        "stage_count": 1,
        "revision_count": 0,
        "candidate_revision": 0,
        "summary": {
            "attempted": 0,
            "accepted": 0,
            "rejected": 0,
            "covered_sources": 0,
            "by_source": {
                "active_tool_result": {
                    "attempted": 0,
                    "accepted": 0,
                    "rejected": 0,
                    "covered_sources": 0,
                },
                "historical_chat": {
                    "attempted": 0,
                    "accepted": 0,
                    "rejected": 0,
                    "covered_sources": 0,
                },
            },
            "last_failure_code": None,
        },
        "compacted_turn_count": 0,
        "compacted_message_count": 0,
        "last_stage": None,
    }
    assert worker._context_session_store.get_session("turn-cleanup") is None


def test_worker_discards_managed_context_session_when_logical_turn_raises():
    worker = _worker()
    worker._context_session_store = ManagedContextSessionStore()
    worker._context_session_store.handle_event(1, {
        "type": "context_prepare",
        "turn_id": "turn-error",
        "stage_id": "stage-1",
        "stage_sequence": 1,
        "candidate_revision": 0,
        "conversation_id": "conversation-error",
        "source_manifest": {"messages": [], "dependencies": []},
        "messages": [],
        "provenance": [],
    })

    def fail_dispatch(*_args, **_kwargs):
        exc = RuntimeError("native turn failed")
        exc.code = "context_budget_exceeded"
        exc.details = {"model_position_count": 4200, "usable_input_budget": 4000}
        raise exc

    worker.backend.run_model_turn = fail_dispatch
    try:
        worker.run_model_turn({"turn_id": "turn-error"})
    except RuntimeError as exc:
        assert str(exc) == "native turn failed"
        assert exc.context_diagnostics["outcome"] == "rejected"
        assert exc.context_diagnostics["error_code"] == "context_budget_exceeded"
        assert exc.context_diagnostics["error_details"] == {
            "model_position_count": 4200,
            "usable_input_budget": 4000,
        }
    else:
        raise AssertionError("Expected native turn failure")

    assert worker._context_session_store.get_session("turn-error") is None


def test_worker_discards_managed_context_session_when_logical_turn_is_cancelled():
    worker = _worker()
    worker._context_session_store = ManagedContextSessionStore()
    worker._context_session_store.handle_event(1, {
        "type": "context_prepare",
        "turn_id": "turn-cancelled",
        "stage_id": "stage-1",
        "stage_sequence": 1,
        "candidate_revision": 0,
        "conversation_id": "conversation-cancelled",
        "source_manifest": {"messages": [], "dependencies": []},
        "messages": [],
        "provenance": [],
    })

    def cancel_dispatch(*_args, **_kwargs):
        raise InferenceCancelledError("Inference request was cancelled.")

    worker.backend.run_model_turn = cancel_dispatch
    try:
        worker.run_model_turn({"turn_id": "turn-cancelled"})
    except InferenceCancelledError as exc:
        assert exc.context_diagnostics["outcome"] == "not_completed"
    else:
        raise AssertionError("Expected native turn cancellation")

    assert worker._context_session_store.get_session("turn-cancelled") is None


def test_worker_marks_context_not_completed_when_native_turn_fails_before_validation():
    worker = _worker()
    worker._context_session_store = ManagedContextSessionStore()
    worker._context_session_store.handle_event(1, {
        "type": "context_prepare",
        "turn_id": "turn-before-validation",
        "stage_id": "stage-1",
        "stage_sequence": 1,
        "candidate_revision": 0,
        "conversation_id": "conversation-before-validation",
        "source_manifest": {"messages": [], "dependencies": []},
        "messages": [],
        "provenance": [],
    })

    def fail_dispatch(*_args, **_kwargs):
        raise RuntimeError("native route failed before Context validation")

    worker.backend.run_model_turn = fail_dispatch
    try:
        worker.run_model_turn({"turn_id": "turn-before-validation"})
    except RuntimeError as exc:
        assert exc.context_diagnostics["outcome"] == "not_completed"
        assert "error_code" not in exc.context_diagnostics
    else:
        raise AssertionError("Expected native turn failure")


def test_worker_retains_typed_context_failure_when_prepare_did_not_create_session():
    worker = _worker()
    worker._context_session_store = ManagedContextSessionStore()

    def fail_dispatch(*_args, **_kwargs):
        exc = RuntimeError("Managed Context preparation failed.")
        exc.code = "context_internal_error"
        exc.details = {"stage_sequence": 1}
        raise exc

    worker.backend.run_model_turn = fail_dispatch
    try:
        worker.run_model_turn({"turn_id": "turn-no-session"})
    except RuntimeError as exc:
        assert exc.context_diagnostics == {
            "mode": "managed",
            "outcome": "rejected",
            "error_code": "context_internal_error",
            "error_details": {"stage_sequence": 1},
        }
    else:
        raise AssertionError("Expected managed Context preparation failure")


def test_worker_clear_state_releases_any_remaining_managed_context_sessions():
    worker = _worker()
    worker._context_session_store = ManagedContextSessionStore()
    # This test isolates session cleanup; the worker fixture's executor is a
    # minimal transport stub and does not model executor shutdown behavior.
    worker._context_event_executor = None
    worker._context_session_store.handle_event(1, {
        "type": "context_prepare",
        "turn_id": "turn-shutdown",
        "stage_id": "stage-1",
        "stage_sequence": 1,
        "candidate_revision": 0,
        "conversation_id": "conversation-shutdown",
        "source_manifest": {"messages": [], "dependencies": []},
        "messages": [],
        "provenance": [],
    })

    worker._clear_state()

    assert worker._context_session_store.active_turn_ids == ()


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

def test_disabled_message_summary_strategy_skips_user_and_assistant_summary_work(
    monkeypatch,
):
    worker = _worker()
    worker._message_summary_strategy_enabled = False
    persistence_calls = []

    class SummaryPersistence:
        def load_message_summary(self, *args, **kwargs):
            persistence_calls.append(("load", args, kwargs))
            raise AssertionError("Disabled message summaries must not be loaded.")

        def publish_message_summary(self, *args, **kwargs):
            persistence_calls.append(("publish", args, kwargs))
            raise AssertionError("Disabled message summaries must not be published.")

    worker._context_summary_persistence = SummaryPersistence()
    generated = []
    monkeypatch.setattr(
        worker,
        "_summarize_conversation_message",
        lambda **kwargs: generated.append(kwargs) or "Must not be generated.",
    )

    worker._prepare_message_summaries(
        {
            "manifest": {
                "messages": [{
                    "message_id": "current-user",
                    "fingerprint": "a" * 64,
                }],
            },
            "messages": [{
                "id": "current-user",
                "role": "user",
                "content": "The incoming user message.",
            }],
        },
        selected_source_manifest={
            "messages": [{
                "message_id": "current-user",
                "role": "user",
                "selection_kind": "current_user",
            }],
        },
        max_tokens=512,
        request_tag=83,
    )

    dispatched_payloads = []

    def dispatch(payload, **_kwargs):
        dispatched_payloads.append(payload)
        return {
            "status": "completed",
            "finish_reason": "stop",
            "message": {
                "role": "assistant",
                "content": "The final assistant response.",
            },
        }

    worker.backend.run_model_turn = dispatch
    result = worker.run_model_turn(
        {
            "turn_id": "turn-summaries-disabled",
            "canonical_history_source": {
                "manifest": {"messages": []},
                "messages": [],
            },
        },
        request_tag=84,
    )

    assert len(dispatched_payloads) == 1
    assert "canonical_history_source" not in dispatched_payloads[0]
    assert "assistant_message_summary" not in result
    assert generated == []
    assert persistence_calls == []

