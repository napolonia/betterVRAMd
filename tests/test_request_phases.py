"""Request execution phase and terminal-state diagnostics."""

from threading import RLock
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from vramd.core.manager import VRAMdManager
from vramd.inference.base import InferenceResult
from vramd.core.scheduler import InferenceScheduler, RequestStatus


@pytest.fixture
def scheduler():
    return InferenceScheduler(
        SimpleNamespace(
            scheduler_enabled=True,
            queue_enabled=True,
            max_queue_size=8,
            priority_enabled=False,
            scheduler_history_limit=10,
        )
    )


def test_request_phase_moves_from_queued_to_preparing_to_generating(scheduler):
    submitted = scheduler.submit("demo", prompt="hello")
    assert submitted.phase == "queued"

    running = scheduler.next_request()
    assert running.request_id == submitted.request_id
    assert running.status == RequestStatus.RUNNING
    assert running.phase == "preparing"

    generating = scheduler.set_phase(running.request_id, "generating")
    assert generating.phase == "generating"
    assert generating.phase_updated_at >= running.phase_updated_at

    cleaning = scheduler.set_phase(running.request_id, "cleaning_up")
    assert cleaning.phase == "cleaning_up"


def test_failed_request_retains_failure_phase_and_cleanup_error(scheduler):
    submitted = scheduler.submit("demo", prompt="hello")
    running = scheduler.next_request()
    scheduler.set_phase(running.request_id, "generating")

    failed = scheduler.fail(
        submitted.request_id,
        "generation failed; cleanup also failed",
        cleanup_error="worker shutdown incomplete",
    )

    assert failed.status == RequestStatus.FAILED
    assert failed.phase == "finished"
    assert failed.failure_phase == "generating"
    assert failed.cleanup_error == "worker shutdown incomplete"
    assert failed.error == "generation failed; cleanup also failed"


def test_completed_request_has_finished_phase(scheduler):
    submitted = scheduler.submit("demo", prompt="hello")
    running = scheduler.next_request()

    completed = scheduler.complete(running.request_id, {"text": "ok"})

    assert completed.request_id == submitted.request_id
    assert completed.status == RequestStatus.COMPLETED
    assert completed.phase == "finished"
    assert completed.failure_phase is None


def test_cancelled_request_has_finished_phase(scheduler):
    submitted = scheduler.submit("demo", prompt="hello")
    scheduler.cancel(submitted.request_id)

    cancelled = scheduler.get_request(submitted.request_id)
    assert cancelled.status == RequestStatus.CANCELLED
    assert cancelled.phase == "finished"


def test_scheduler_rejects_phase_updates_for_unknown_or_terminal_phase(scheduler):
    with pytest.raises(ValueError, match="Unsupported request phase"):
        scheduler.set_phase(1, "loading")

    submitted = scheduler.submit("demo", prompt="hello")
    scheduler.next_request()
    scheduler.complete(submitted.request_id)

    with pytest.raises(RuntimeError, match="not running"):
        scheduler.set_phase(submitted.request_id, "generating")


def test_manager_retry_reuses_original_chat_input_and_generation_options(scheduler):
    scheduler.priority_enabled = True
    submitted = scheduler.submit(
        "demo",
        messages=[
            {"role": "system", "content": "Be concise"},
            {"role": "user", "content": "hello"},
        ],
        priority=3,
        max_tokens=96,
        temperature=0.25,
        top_p=0.8,
        stop=["END"],
        timeout=45,
        force=True,
    )
    running = scheduler.next_request()
    scheduler.complete(running.request_id, {"text": "first answer"})

    manager = object.__new__(VRAMdManager)
    manager.scheduler = scheduler
    manager.submit_request = Mock(return_value=SimpleNamespace(request_id=99))

    retried = manager.retry_request(submitted.request_id)

    assert retried.request_id == 99
    manager.submit_request.assert_called_once_with(
        model_name="demo",
        prompt=None,
        messages=[
            {"role": "system", "content": "Be concise"},
            {"role": "user", "content": "hello"},
        ],
        priority=3,
        max_tokens=96,
        temperature=0.25,
        top_p=0.8,
        stop=("END",),
        timeout=45,
        thinking=None,
        reasoning_budget_tokens=None,
        force=True,
        native_model_turn=False,
    )


def test_manager_retry_rejects_nonterminal_requests(scheduler):
    submitted = scheduler.submit("demo", prompt="hello")
    manager = object.__new__(VRAMdManager)
    manager.scheduler = scheduler
    manager.submit_request = Mock()

    with pytest.raises(RuntimeError, match="Only completed, failed, or cancelled"):
        manager.retry_request(submitted.request_id)

    manager.submit_request.assert_not_called()


def test_running_request_cancellation_is_acknowledged_after_cleanup(scheduler):
    submitted = scheduler.submit("demo", prompt="hello")
    running = scheduler.next_request()
    requested = scheduler.request_cancel_running(running.request_id)

    assert requested.status == RequestStatus.RUNNING
    assert requested.cancellation_requested is True
    assert scheduler.is_cancel_requested(running.request_id) is True

    scheduler.set_phase(running.request_id, "cleaning_up")
    with pytest.raises(RuntimeError, match="cleanup"):
        scheduler.request_cancel_running(running.request_id)

    cancelled = scheduler.mark_cancelled(running.request_id)
    assert cancelled.status == RequestStatus.CANCELLED
    assert cancelled.phase == "finished"


def test_manager_active_cancel_uses_backend_control_callback(scheduler):
    scheduler.submit("demo", prompt="hello")
    running = scheduler.next_request()
    scheduler.set_phase(running.request_id, "generating")

    manager = object.__new__(VRAMdManager)
    manager.scheduler = scheduler
    manager._active_cancel_lock = RLock()
    manager._active_cancel_request_id = running.request_id
    callback = Mock(return_value=True)
    manager._active_cancel_callback = callback

    manager.cancel_request(running.request_id)

    callback.assert_called_once_with()
    assert scheduler.is_cancel_requested(running.request_id) is True


def test_manager_preparing_cancel_defers_worker_signal_until_generation(scheduler):
    submitted = scheduler.submit("demo", prompt="hello")
    scheduler.next_request()

    manager = object.__new__(VRAMdManager)
    manager.scheduler = scheduler
    manager._active_cancel_lock = RLock()
    manager._active_cancel_request_id = None
    manager._active_cancel_callback = None

    manager.cancel_request(submitted.request_id)

    assert scheduler.is_cancel_requested(submitted.request_id) is True


def test_manager_rejects_active_cancel_when_worker_has_no_active_completion(scheduler):
    submitted = scheduler.submit("demo", prompt="hello")
    scheduler.next_request()
    scheduler.set_phase(submitted.request_id, "generating")

    manager = object.__new__(VRAMdManager)
    manager.scheduler = scheduler
    manager._active_cancel_lock = RLock()
    manager._active_cancel_request_id = submitted.request_id
    manager._active_cancel_callback = Mock(return_value=False)

    with pytest.raises(RuntimeError, match="interruptible completion"):
        manager.cancel_request(submitted.request_id)

    assert scheduler.is_cancel_requested(submitted.request_id) is False


def test_scheduler_preserves_path_only_multimodal_parts_in_isolated_snapshots(scheduler):
    content = [
        {"type": "text", "text": "Describe this."},
        {
            "type": "image_file",
            "path": "/tmp/image.png",
            "mime_type": "image/png",
            "size_bytes": 68,
            "sha256": "0" * 64,
            "width": 1,
            "height": 1,
        },
    ]
    submitted = scheduler.submit(
        "demo",
        messages=[{"role": "user", "content": content}],
    )

    submitted.messages[0][1][0]["text"] = "mutated external snapshot"
    running = scheduler.next_request()
    assert running.messages[0][1][0]["text"] == "Describe this."
    assert "data" not in running.messages[0][1][1]
    completed = scheduler.complete(running.request_id, {"text": "ok"})
    assert completed.messages[0][1][1]["path"] == "/tmp/image.png"



def test_cancelled_request_snapshot_retains_partial_result(scheduler):
    request = scheduler.submit(
        model_name="example",
        messages=[{"role": "user", "content": "Question"}],
    )
    scheduler.next_request()
    scheduler.request_cancel_running(request.request_id)
    partial = InferenceResult(text="partial answer", reasoning_text="partial thought")
    cancelled = scheduler.mark_cancelled(request.request_id, result=partial)

    assert cancelled.status == RequestStatus.CANCELLED
    assert cancelled.result.text == "partial answer"
    assert cancelled.result.reasoning_text == "partial thought"



def test_failed_request_snapshot_retains_partial_result(scheduler):
    request = scheduler.submit(
        model_name="example",
        messages=[{"role": "user", "content": "Question"}],
    )
    scheduler.next_request()
    partial = InferenceResult(text="partial answer", reasoning_text="partial thought")

    failed = scheduler.fail(
        request.request_id,
        "generation failed",
        result=partial,
    )

    assert failed.status == RequestStatus.FAILED
    assert failed.result.text == "partial answer"
    assert failed.result.reasoning_text == "partial thought"
