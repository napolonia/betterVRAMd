"""Request execution phase and terminal-state diagnostics."""

from types import SimpleNamespace

import pytest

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
