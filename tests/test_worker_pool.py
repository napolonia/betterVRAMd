"""Mock-only tests for per-model worker ownership and execution policy."""

from contextlib import nullcontext
from unittest.mock import Mock

import pytest

from vramd.worker.pool import WorkerPool


def make_pool():
    created = []
    def factory():
        worker = Mock()
        worker.process = None
        worker.is_running = False
        worker.model_state = "unloaded"
        worker.is_asleep = False
        worker.is_quarantined = False
        worker.stop = Mock()
        created.append(worker)
        return worker
    return WorkerPool(factory), created


def test_pool_creates_one_worker_per_model_and_reuses_it():
    pool, created = make_pool()
    first = pool.get_or_create("alpha")
    assert pool.get_or_create("alpha") is first
    second = pool.get_or_create("beta")
    assert second is not first
    assert len(created) == 2
    assert pool.models() == ("alpha", "beta")


def test_pool_rejects_duplicate_registration():
    pool, _ = make_pool()
    worker = pool.get_or_create("alpha")
    with pytest.raises(ValueError, match="already registered"):
        pool.add("alpha", worker)


def test_pool_does_not_remove_worker_with_tracked_process():
    pool, _ = make_pool()
    worker = pool.get_or_create("alpha")
    worker.process = object()
    with pytest.raises(RuntimeError, match="process is tracked"):
        pool.remove("alpha")
    assert pool.get("alpha") is worker


def test_pool_removes_stopped_worker():
    pool, _ = make_pool()
    worker = pool.get_or_create("alpha")
    assert pool.remove("alpha") is worker
    assert pool.get("alpha") is None


def test_pool_shutdown_all_stops_every_tracked_worker():
    pool, _ = make_pool()
    first = pool.get_or_create("alpha")
    second = pool.get_or_create("beta")
    first.process = object()
    second.process = object()
    pool.shutdown_all()
    first.stop.assert_called_once_with()
    second.stop.assert_called_once_with()


def test_pool_shutdown_preserves_failed_worker_for_recovery():
    pool, _ = make_pool()
    worker = pool.get_or_create("alpha")
    worker.process = object()
    worker.stop.side_effect = RuntimeError("stop failed")
    with pytest.raises(RuntimeError, match="alpha: stop failed"):
        pool.shutdown_all()
    assert pool.get("alpha") is worker


def test_pool_shutdown_attempts_remaining_workers_after_one_failure():
    pool, _ = make_pool()
    failed = pool.get_or_create("alpha")
    stopped = pool.get_or_create("beta")
    failed.process = object()
    stopped.process = object()
    failed.stop.side_effect = RuntimeError("alpha remains tracked")
    stopped.stop.side_effect = lambda: setattr(stopped, "process", None)

    with pytest.raises(RuntimeError, match="alpha: alpha remains tracked"):
        pool.shutdown_all()

    failed.stop.assert_called_once_with()
    stopped.stop.assert_called_once_with()
    assert pool.get("alpha") is failed
    assert pool.get("beta") is stopped
    assert failed.process is not None
    assert stopped.process is None


def test_pool_status_reports_each_model():
    pool, _ = make_pool()
    worker = pool.get_or_create("alpha")
    worker.is_running = True
    worker.is_asleep = True
    worker.model_state = "sleeping"
    worker.config.context_size = 8192
    status = pool.status()
    assert status["alpha"]["running"] is True
    assert status["alpha"]["sleeping"] is True
    assert status["alpha"]["state"] == "sleeping"
    assert status["alpha"]["context_size"] == 8192


def test_execution_context_is_a_context_manager():
    pool, _ = make_pool()
    with pool.execution():
        pass
