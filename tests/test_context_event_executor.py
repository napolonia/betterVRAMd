"""Focused tests for the Worker-owned Context event executor."""

from __future__ import annotations

import threading

from vramd.inference.base import InferenceCancelledError
from vramd.worker.context_executor import (
    ContextEventExecutor,
    pass_through_context_event_handler,
)


def prepare_event(stage_id="stage-1", sequence=1):
    return {
        "type": "context_prepare",
        "turn_id": "turn-1",
        "sequence": sequence,
        "stage_id": stage_id,
        "stage_sequence": sequence,
        "candidate_revision": 0,
    }


def validate_event(stage_id="stage-1", sequence=1):
    return {
        "type": "context_validate",
        "turn_id": "turn-1",
        "sequence": sequence,
        "stage_id": stage_id,
        "stage_sequence": sequence,
        "candidate_revision": 0,
    }


def test_executor_processes_context_events_off_reader_thread_and_correlates_reply():
    replies = []
    replied = threading.Event()
    handler_thread_ids = []
    caller_thread_id = threading.get_ident()

    def handler(request_id, event):
        handler_thread_ids.append(threading.get_ident())
        return {"outcome": "ready", "messages": [], "provenance": []}

    def submit(payload):
        replies.append(dict(payload))
        replied.set()

    executor = ContextEventExecutor(
        submit_prepared=submit,
        submit_decision=submit,
        handler=handler,
    )
    executor.start()
    try:
        executor.enqueue(41, prepare_event())
        assert replied.wait(2)
        assert handler_thread_ids
        assert handler_thread_ids[0] != caller_thread_id
        assert replies == [{
            "outcome": "ready",
            "messages": [],
            "provenance": [],
            "model_turn_request_id": 41,
            "turn_id": "turn-1",
            "stage_id": "stage-1",
            "stage_sequence": 1,
            "candidate_revision": 0,
        }]
    finally:
        executor.stop_accepting_and_fail_pending()
        executor.join()


def test_executor_queue_saturation_becomes_typed_failure_without_blocking_enqueue():
    handler_started = threading.Event()
    release_handler = threading.Event()
    replies = []
    reply_condition = threading.Condition()

    def handler(request_id, event):
        handler_started.set()
        assert release_handler.wait(2)
        return {"outcome": "ready", "messages": [], "provenance": []}

    def submit(payload):
        with reply_condition:
            replies.append(dict(payload))
            reply_condition.notify_all()

    executor = ContextEventExecutor(
        submit_prepared=submit,
        submit_decision=submit,
        handler=handler,
        max_queue_size=1,
    )
    executor.start()
    try:
        executor.enqueue(41, prepare_event("stage-1", 1))
        assert handler_started.wait(2)
        executor.enqueue(41, prepare_event("stage-2", 2))
        executor.enqueue(41, prepare_event("stage-3", 3))
        release_handler.set()

        with reply_condition:
            assert reply_condition.wait_for(lambda: len(replies) == 3, timeout=2)

        overflow_reply = next(
            reply for reply in replies if reply["stage_id"] == "stage-3"
        )
        assert overflow_reply["outcome"] == "fail"
        assert overflow_reply["error"]["code"] == "context_internal_error"
        assert overflow_reply["error"]["message"] == "Context event queue is full."
    finally:
        release_handler.set()
        executor.stop_accepting_and_fail_pending()
        executor.join()


def test_shutdown_claims_pending_event_and_prevents_late_handler_reply():
    handler_started = threading.Event()
    release_handler = threading.Event()
    replies = []

    def handler(request_id, event):
        handler_started.set()
        assert release_handler.wait(2)
        return {"outcome": "ready", "messages": [], "provenance": []}

    executor = ContextEventExecutor(
        submit_prepared=lambda payload: replies.append(dict(payload)),
        submit_decision=lambda payload: replies.append(dict(payload)),
        handler=handler,
    )
    executor.start()
    executor.enqueue(52, prepare_event())
    assert handler_started.wait(2)

    try:
        executor.stop_accepting_and_fail_pending()
        assert len(replies) == 1
        assert replies[0]["outcome"] == "fail"
        assert replies[0]["error"]["code"] == "worker_stopping"
    finally:
        release_handler.set()
        executor.join()

    assert len(replies) == 1


def test_handler_exception_is_returned_as_context_internal_error():
    replies = []
    replied = threading.Event()

    def handler(_request_id, _event):
        raise RuntimeError("context handler exploded")

    def submit(payload):
        replies.append(dict(payload))
        replied.set()

    executor = ContextEventExecutor(
        submit_prepared=submit,
        submit_decision=submit,
        handler=handler,
    )
    executor.start()
    try:
        executor.enqueue(63, validate_event())
        assert replied.wait(2)
        assert replies[0]["decision"] == "fail"
        assert replies[0]["error"]["code"] == "context_internal_error"
        assert replies[0]["error"]["message"] == "context handler exploded"
    finally:
        executor.stop_accepting_and_fail_pending()
        executor.join()



def test_pass_through_handler_preserves_candidate_and_accepts_validation():
    messages = [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "inspect this"},
                {"type": "image_url", "image_url": {"url": "data:image/png;base64,abc"}},
            ],
        },
        {
            "role": "assistant",
            "tool_calls": [
                {"id": "call-1", "type": "function", "function": {
                    "name": "lookup", "arguments": "{}"
                }},
            ],
        },
        {"role": "tool", "tool_call_id": "call-1", "content": "{\"ok\":true}"},
    ]
    provenance = [
        {"kind": "canonical", "message_id": "message-1", "position": 0},
        {"kind": "active_turn", "message_index": 1},
        {"kind": "active_turn", "message_index": 2},
    ]
    prepared = pass_through_context_event_handler(41, {
        "type": "context_prepare",
        "messages": messages,
        "provenance": provenance,
    })

    assert prepared == {
        "outcome": "ready",
        "messages": messages,
        "provenance": provenance,
    }
    assert prepared["messages"] is not messages
    assert prepared["messages"][0] is not messages[0]
    assert prepared["provenance"] is not provenance

    assert pass_through_context_event_handler(41, {
        "type": "context_validate",
        "server_token_count": 12,
        "model_position_count": 12,
        "slot_context_capacity": 2048,
    }) == {"decision": "accept"}



def test_executor_without_handler_preserves_fail_closed_behavior():
    replies = []
    replied = threading.Event()

    def submit(payload):
        replies.append(dict(payload))
        replied.set()

    executor = ContextEventExecutor(
        submit_prepared=submit,
        submit_decision=submit,
    )
    executor.start()
    try:
        executor.enqueue(71, prepare_event())
        assert replied.wait(2)
        assert replies[0]["outcome"] == "fail"
        assert replies[0]["error"]["code"] == "context_internal_error"
        assert replies[0]["error"]["message"] == (
            "Context Management event handler is not configured."
        )
    finally:
        executor.stop_accepting_and_fail_pending()
        executor.join()


def test_cancelled_native_context_operation_does_not_trigger_transport_failure():
    class NativeContextCancelled(RuntimeError):
        code = "cancelled"

    submit_attempted = threading.Event()
    failures = []

    def submit(_payload):
        submit_attempted.set()
        raise NativeContextCancelled("native Context operation was cancelled")

    executor = ContextEventExecutor(
        submit_prepared=submit,
        submit_decision=submit,
        handler=pass_through_context_event_handler,
        on_transport_failure=failures.append,
    )
    executor.start()
    try:
        executor.enqueue(73, {
            **prepare_event(),
            "messages": [{"role": "user", "content": "cancel this turn"}],
            "provenance": [{"kind": "canonical", "message_id": "m1", "position": 0}],
        })
        assert submit_attempted.wait(2)
    finally:
        executor.stop_accepting_and_fail_pending()
        executor.join()

    assert failures == []



def test_late_context_reply_for_inactive_model_turn_does_not_break_ipc():
    class NativeInactiveTurn(RuntimeError):
        code = "unknown_model_turn"

    submit_attempted = threading.Event()
    failures = []

    def submit(_payload):
        submit_attempted.set()
        raise NativeInactiveTurn(
            "The originating model-turn request is not active."
        )

    executor = ContextEventExecutor(
        submit_prepared=submit,
        submit_decision=submit,
        handler=pass_through_context_event_handler,
        on_transport_failure=failures.append,
    )
    executor.start()
    try:
        executor.enqueue(74, {
            **validate_event(),
            "server_token_count": 12,
            "model_position_count": 12,
            "slot_context_capacity": 2048,
        })
        assert submit_attempted.wait(2)
    finally:
        executor.stop_accepting_and_fail_pending()
        executor.join()

    assert failures == []



def test_cancelled_context_handler_finishes_without_sending_a_failure_reply():
    handler_started = threading.Event()
    replies = []
    failures = []

    def handler(_request_id, _event):
        handler_started.set()
        raise InferenceCancelledError("summary inference cancelled")

    executor = ContextEventExecutor(
        submit_prepared=lambda payload: replies.append(dict(payload)),
        submit_decision=lambda payload: replies.append(dict(payload)),
        handler=handler,
        on_transport_failure=failures.append,
    )
    executor.start()
    try:
        executor.enqueue(75, validate_event())
        assert handler_started.wait(2)
        with executor._condition:
            assert executor._condition.wait_for(
                lambda: not executor._pending,
                timeout=2,
            )
    finally:
        executor.stop_accepting_and_fail_pending()
        executor.join()

    assert replies == []
    assert failures == []


def test_executor_notifies_transport_failure_when_correlated_reply_cannot_be_submitted():
    failed = threading.Event()
    failures = []

    def submit(_payload):
        raise RuntimeError("reply transport unavailable")

    def on_transport_failure(error):
        failures.append(error)
        failed.set()

    executor = ContextEventExecutor(
        submit_prepared=submit,
        submit_decision=submit,
        handler=pass_through_context_event_handler,
        on_transport_failure=on_transport_failure,
    )
    executor.start()
    try:
        executor.enqueue(72, {
            **prepare_event(),
            "messages": [{"role": "user", "content": "keep this"}],
            "provenance": [{"kind": "canonical", "message_id": "m1", "position": 0}],
        })
        assert failed.wait(2)
        assert len(failures) == 1
        assert str(failures[0]) == "reply transport unavailable"
    finally:
        executor.stop_accepting_and_fail_pending()
        executor.join()
