"""Tests for approval handoff to an existing native Worker turn."""
from __future__ import annotations

import threading

import pytest

from vramd.worker.turn_registry import LiveWorkerTurnRegistry


def test_approval_result_is_delivered_to_original_turn_and_tool_call():
    registry = LiveWorkerTurnRegistry()
    received = []
    registry.register_turn(
        request_id="request-7",
        turn_id="turn-7",
        submit_tool_result=received.append,
    )
    registry.register_approval(
        request_id="request-7",
        tool_event_id="event-7",
        turn_id="turn-7",
        tool_call_id="call-7",
        approval_request_id="request-7",
        summary_enabled=True,
    )

    assert registry.deliver_approval_result(
        request_id="request-7",
        tool_event_id="event-7",
        status="completed",
        content='{"forecast":"sunny"}',
    )
    assert received == [{
        "turn_id": "turn-7",
        "tool_call_id": "call-7",
        "status": "completed",
        "content": '{"forecast":"sunny"}',
        "summary_enabled": True,
        "tool_event_id": "event-7",
    }]
    assert not registry.deliver_approval_result(
        request_id="request-7",
        tool_event_id="event-7",
        status="completed",
        content="duplicate",
    )


def test_approval_identity_cannot_cross_request_or_turn():
    registry = LiveWorkerTurnRegistry()
    registry.register_turn(
        request_id="request-1",
        turn_id="turn-1",
        submit_tool_result=lambda _payload: None,
    )
    with pytest.raises(ValueError):
        registry.register_approval(
            request_id="request-2",
            tool_event_id="event-1",
            turn_id="turn-1",
            tool_call_id="call-1",
        approval_request_id="request-2",
        )
    with pytest.raises(ValueError):
        registry.register_approval(
            request_id="request-1",
            tool_event_id="event-1",
            turn_id="missing",
            tool_call_id="call-1",
        approval_request_id="request-1",
        )


@pytest.mark.parametrize("status", ["denied", "failed"])
def test_denial_and_failure_are_forwarded_as_worker_results(status):
    registry = LiveWorkerTurnRegistry()
    received = []
    registry.register_turn(
        request_id="request-1",
        turn_id="turn-1",
        submit_tool_result=received.append,
    )
    registry.register_approval(
        request_id="request-1",
        tool_event_id="event-1",
        turn_id="turn-1",
        tool_call_id="call-1",
        approval_request_id="request-1",
    )

    assert registry.deliver_approval_result(
        request_id="request-1",
        tool_event_id="event-1",
        status=status,
        content='{"error":"action not completed"}',
    )
    assert received[0]["status"] == status


def test_unregister_turn_removes_its_pending_approvals():
    registry = LiveWorkerTurnRegistry()
    registry.register_turn(
        request_id="request-1",
        turn_id="turn-1",
        submit_tool_result=lambda _payload: None,
    )
    registry.register_approval(
        request_id="request-1",
        tool_event_id="event-1",
        turn_id="turn-1",
        tool_call_id="call-1",
        approval_request_id="request-1",
    )

    assert registry.pending_approval_count("turn-1") == 1
    assert registry.unregister_turn("turn-1")
    assert registry.pending_approval_count() == 0
    assert not registry.deliver_approval_result(
        request_id="request-1",
        tool_event_id="event-1",
        status="denied",
        content="denied",
    )


def test_concurrent_resolution_submits_only_one_result():
    registry = LiveWorkerTurnRegistry()
    received = []
    entered = threading.Event()
    release = threading.Event()

    def submit(payload):
        entered.set()
        assert release.wait(2)
        received.append(payload)

    registry.register_turn(
        request_id="request-1",
        turn_id="turn-1",
        submit_tool_result=submit,
    )
    registry.register_approval(
        request_id="request-1",
        tool_event_id="event-1",
        turn_id="turn-1",
        tool_call_id="call-1",
        approval_request_id="request-1",
    )
    outcomes = []

    def resolve():
        outcomes.append(registry.deliver_approval_result(
            request_id="request-1",
            tool_event_id="event-1",
            status="completed",
            content="ok",
        ))

    first = threading.Thread(target=resolve)
    first.start()
    assert entered.wait(1)
    assert not registry.deliver_approval_result(
        request_id="request-1",
        tool_event_id="event-1",
        status="completed",
        content="duplicate",
    )
    release.set()
    first.join(2)
    assert not first.is_alive()
    assert outcomes == [True]
    assert len(received) == 1


def test_failed_ipc_submission_restores_approval_for_retry():
    registry = LiveWorkerTurnRegistry()
    attempts = []

    def submit(payload):
        attempts.append(payload)
        if len(attempts) == 1:
            raise RuntimeError("IPC unavailable")

    registry.register_turn(
        request_id="request-1",
        turn_id="turn-1",
        submit_tool_result=submit,
    )
    registry.register_approval(
        request_id="request-1",
        tool_event_id="event-1",
        turn_id="turn-1",
        tool_call_id="call-1",
        approval_request_id="request-1",
    )
    with pytest.raises(RuntimeError, match="IPC unavailable"):
        registry.deliver_approval_result(
            request_id="request-1",
            tool_event_id="event-1",
            status="failed",
            content="failed",
        )
    assert registry.pending_approval_count("turn-1") == 1
    assert registry.deliver_approval_result(
        request_id="request-1",
        tool_event_id="event-1",
        status="failed",
        content="failed",
    )
    assert len(attempts) == 2


def test_invalid_result_status_is_rejected():
    registry = LiveWorkerTurnRegistry()
    with pytest.raises(ValueError):
        registry.deliver_approval_result(
            request_id="request-1",
            tool_event_id="event-1",
            status="awaiting_approval",
            content="pending",
        )


@pytest.mark.parametrize("status", ["completed", "failed"])
def test_immediate_tool_result_is_delivered_to_its_live_turn(status):
    registry = LiveWorkerTurnRegistry()
    received = []
    registry.register_turn(
        request_id="request-3",
        turn_id="turn-3",
        submit_tool_result=received.append,
    )

    assert registry.deliver_tool_result(
        request_id="request-3",
        turn_id="turn-3",
        tool_call_id="call-3",
        status=status,
        content='{"value":"result"}',
    )
    assert received == [{
        "turn_id": "turn-3",
        "tool_call_id": "call-3",
        "status": status,
        "content": '{"value":"result"}',
        "summary_enabled": False,
    }]



def test_immediate_tool_result_preserves_explicit_summary_opt_in():
    registry = LiveWorkerTurnRegistry()
    received = []
    registry.register_turn(
        request_id="request-opt-in",
        turn_id="turn-opt-in",
        submit_tool_result=received.append,
    )

    assert registry.deliver_tool_result(
        request_id="request-opt-in",
        turn_id="turn-opt-in",
        tool_call_id="call-opt-in",
        status="completed",
        content="result",
        summary_enabled=True,
        tool_event_id="event-opt-in",
    )
    assert received[0]["summary_enabled"] is True
    assert received[0]["tool_event_id"] == "event-opt-in"


def test_immediate_tool_result_cannot_cross_request_or_target_missing_turn():
    registry = LiveWorkerTurnRegistry()
    received = []
    registry.register_turn(
        request_id="request-3",
        turn_id="turn-3",
        submit_tool_result=received.append,
    )

    assert not registry.deliver_tool_result(
        request_id="other-request",
        turn_id="turn-3",
        tool_call_id="call-3",
        status="completed",
        content="result",
    )
    assert not registry.deliver_tool_result(
        request_id="request-3",
        turn_id="missing-turn",
        tool_call_id="call-3",
        status="completed",
        content="result",
    )
    assert received == []
