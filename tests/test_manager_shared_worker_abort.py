"""End-to-end mock regression for shared-worker abort admission."""

import threading

from types import SimpleNamespace

from vramd.core.config import VRAMdConfig
from vramd.core.manager import ManagerState, VRAMdManager
from vramd.core.scheduler import InferenceScheduler, RequestStatus


class _FailingBackend:
    def __init__(self):
        self.generation_started = threading.Event()
        self.release_failure = threading.Event()
        self.generation_calls = 0

    def is_ready(self):
        return True

    def generate(self, _prompt, **_options):
        self.generation_calls += 1
        self.generation_started.set()
        assert self.release_failure.wait(timeout=3)
        raise RuntimeError("simulated sibling generation failure")


class _Lifecycle:
    def __init__(self, backend):
        self.backend = backend
        self.active_model = None
        self.prepare_calls = 0
        self.abort_calls = []

    def get_model_state(self, name):
        return "running" if self.active_model == name else "registered"

    def prepare_model_for_inference(self, *, name, **_options):
        self.prepare_calls += 1
        self.active_model = name
        return self.backend

    def sleep_active_model_for_switch(self, _name):
        return None

    def abort_model(self, name, reason):
        self.abort_calls.append((name, reason))
        self.active_model = None


def _manager():
    config = VRAMdConfig(worker_max_parallel_requests=2)
    backend = _FailingBackend()
    lifecycle = _Lifecycle(backend)
    manager = VRAMdManager.__new__(VRAMdManager)
    manager.config = config
    manager.state = ManagerState.RUNNING
    manager._operation_lock = threading.RLock()
    manager._submission_lock = threading.RLock()
    manager._active_cancel_lock = threading.Lock()
    manager._active_cancel_request_id = None
    manager._active_cancel_callback = None
    manager._active_cancel_callbacks = {}
    manager._request_progress_callbacks = {}
    manager._inference_condition = threading.Condition(threading.RLock())
    manager._active_inference_model = None
    manager._active_inference_count = 0
    manager._inference_transition = False
    manager._synchronous_execution = False
    manager._synchronous_request_id = None
    manager._active_model_abort_reason = None
    manager._model_turn_leases = {}
    manager.scheduler = InferenceScheduler(config)
    manager.lifecycle = lifecycle
    manager.model_registry = SimpleNamespace(
        get=lambda _name: SimpleNamespace(chat_capabilities=None)
    )
    manager.get_resource_budget = lambda: object()
    manager._refresh_chat_capabilities = lambda *_args: None
    return manager, lifecycle, backend


def test_preparing_sibling_is_rejected_after_other_generation_fails():
    manager, lifecycle, backend = _manager()
    first = manager.submit_request(model_name="alpha", prompt="first")
    sibling = manager.submit_request(model_name="alpha", prompt="sibling")
    sibling_preparing = threading.Event()
    release_sibling = threading.Event()
    first_result = []
    sibling_result = []

    def run_first():
        first_result.append(manager.execute_next(request_id=first.request_id))

    def pause_sibling(_request):
        sibling_preparing.set()
        assert release_sibling.wait(timeout=3)

    def run_sibling():
        sibling_result.append(
            manager.execute_next(
                request_id=sibling.request_id,
                prepare_request=pause_sibling,
            )
        )

    first_thread = threading.Thread(target=run_first)
    first_thread.start()
    assert backend.generation_started.wait(timeout=3)

    sibling_thread = threading.Thread(target=run_sibling)
    sibling_thread.start()
    assert sibling_preparing.wait(timeout=3)

    backend.release_failure.set()
    first_thread.join(timeout=3)
    assert not first_thread.is_alive()
    assert first_result[0].status == RequestStatus.FAILED
    assert manager._active_model_abort_reason == "simulated sibling generation failure"

    release_sibling.set()
    sibling_thread.join(timeout=5)
    assert not sibling_thread.is_alive()

    assert sibling_result[0].status == RequestStatus.FAILED
    assert "marked the active worker for abort" in sibling_result[0].error
    assert backend.generation_calls == 1
    assert lifecycle.abort_calls == [
        ("alpha", "simulated sibling generation failure")
    ]
    assert lifecycle.active_model is None
    assert manager._active_inference_count == 0
    assert manager._active_inference_model is None
    assert manager._active_model_abort_reason is None
