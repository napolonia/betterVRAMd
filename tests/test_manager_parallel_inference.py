"""Mock-only concurrency tests for manager request/lifecycle coordination."""

import threading
from types import SimpleNamespace

from vramd.core.config import VRAMdConfig
from vramd.core.manager import ManagerState, VRAMDManager
from vramd.core.scheduler import InferenceScheduler
from vramd.inference.base import InferenceResult


class _ParallelBackend:
    def __init__(self):
        self.barrier = threading.Barrier(2)
        self.release_generation = threading.Event()
        self.entered_parallel = threading.Event()
        self.lock = threading.Lock()
        self.active = 0
        self.total_calls = 0
        self.max_active = 0

    def is_ready(self):
        return True

    def generate(self, prompt, **_options):
        with self.lock:
            self.active += 1
            self.total_calls += 1
            call_number = self.total_calls
            self.max_active = max(self.max_active, self.active)
            if self.active == 2:
                self.entered_parallel.set()
        try:
            if call_number <= 2:
                self.barrier.wait(timeout=3)
                assert self.release_generation.wait(timeout=3)
            return InferenceResult(text=prompt)
        finally:
            with self.lock:
                self.active -= 1


class _ParallelLifecycle:
    def __init__(self, backend):
        self._backend = backend
        self.active_model = None
        self.sleeping = False
        self.prepare_calls = 0
        self.sleep_calls = 0

    @property
    def backend(self):
        return self._backend if self.active_model is not None else None

    def get_model_state(self, name):
        if name != self.active_model:
            return "registered"
        return "sleeping" if self.sleeping else "running"

    def sleep_active_model_for_switch(self, _name):
        return None

    def prepare_model_for_inference(self, *, name, **_options):
        self.prepare_calls += 1
        self.active_model = name
        self.sleeping = False
        return self._backend

    def sleep_model(self, name):
        assert name == self.active_model
        self.sleep_calls += 1
        self.sleeping = True
        return True

    def abort_model(self, name, _reason):
        assert name == self.active_model
        self.active_model = None
        self.sleeping = False


def _manager_for_parallel_test():
    config = VRAMdConfig(worker_max_parallel_requests=2)
    backend = _ParallelBackend()
    lifecycle = _ParallelLifecycle(backend)
    manager = VRAMDManager.__new__(VRAMDManager)
    manager.config = config
    manager.state = ManagerState.RUNNING
    manager._operation_lock = threading.RLock()
    manager._submission_lock = threading.RLock()
    manager._active_cancel_lock = threading.Lock()
    manager._active_cancel_request_id = None
    manager._active_cancel_callback = None
    manager._active_cancel_callbacks = {}
    manager._inference_condition = threading.Condition(threading.RLock())
    manager._active_inference_model = None
    manager._active_inference_count = 0
    manager._inference_transition = False
    manager._synchronous_execution = False
    manager._synchronous_request_id = None
    manager._active_model_abort_reason = None
    manager.scheduler = InferenceScheduler(config)
    manager.lifecycle = lifecycle
    manager.model_registry = SimpleNamespace(
        get=lambda _name: SimpleNamespace(chat_capabilities=None)
    )
    manager.get_resource_budget = lambda: object()
    manager._refresh_chat_capabilities = lambda *_args: None
    return manager, lifecycle, backend


def test_manager_runs_same_model_requests_concurrently_and_sleeps_after_last():
    manager, lifecycle, backend = _manager_for_parallel_test()
    first = manager.submit_request(model_name="alpha", prompt="first")
    second = manager.submit_request(model_name="alpha", prompt="second")
    beta = manager.submit_request(model_name="beta", prompt="other model")
    results = []
    errors = []

    def execute():
        try:
            results.append(manager.execute_next())
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=execute) for _ in range(2)]
    for thread in threads:
        thread.start()
    assert backend.entered_parallel.wait(timeout=3)

    # A different model stays queued while alpha owns the active worker.
    assert manager.execute_next() is None
    assert lifecycle.prepare_calls == 1
    assert lifecycle.active_model == "alpha"

    backend.release_generation.set()
    for thread in threads:
        thread.join(timeout=5)

    assert all(not thread.is_alive() for thread in threads)
    assert not errors
    assert {item.request_id for item in results} == {
        first.request_id,
        second.request_id,
    }
    assert backend.max_active == 2
    assert lifecycle.prepare_calls == 1
    assert lifecycle.sleep_calls == 1

    # Only after alpha drains may beta be prepared and executed.
    beta_result = manager.execute_next()
    assert beta_result.request_id == beta.request_id
    assert lifecycle.prepare_calls == 2
    assert lifecycle.sleep_calls == 2
    assert manager.get_queue_status()["completed"] == 3
    assert manager._active_inference_count == 0
    assert manager._active_inference_model is None
