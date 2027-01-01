"""Unit tests for current VRAMDManager lifecycle orchestration.

All worker, backend, registry and scheduler interactions are mocked.
"""

from threading import Condition, RLock
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest

from vramd.core.config import VRAMdConfig
from vramd.core.manager import ManagerState, VRAMdManager
from vramd.inference.base import InferenceCancelledError, InferenceResult
from vramd.core.scheduler import InferenceRequest, RequestStatus


@pytest.fixture
def manager():
    """Create a manager shell without initializing hardware components."""
    instance = VRAMdManager.__new__(VRAMdManager)
    instance._operation_lock = RLock()
    instance._submission_lock = RLock()
    instance._inference_condition = Condition(RLock())
    instance._active_inference_model = None
    instance._active_inference_count = 0
    instance._inference_transition = False
    instance._synchronous_execution = False
    instance._synchronous_request_id = None
    instance._active_model_abort_reason = None
    instance._model_turn_leases = {}
    instance._active_cancel_lock = RLock()
    instance._active_cancel_callbacks = {}
    instance._request_progress_callbacks = {}
    instance._active_cancel_request_id = None
    instance._active_cancel_callback = None
    instance.state = ManagerState.RUNNING
    instance.config = SimpleNamespace(
        gpu_offload="auto",
        context_size=2048,
        threads=4,
        worker_max_parallel_requests=1,
        kv_cache_placement="gpu",
    )
    instance.lifecycle = Mock()
    instance.lifecycle.active_model = "example"
    instance.lifecycle.get_model_state.return_value = "awake"
    # Model lifecycle cleanup is Worker-owned. Use an explicit awake Worker
    # rather than Mock's truthy, auto-created is_asleep attribute.
    worker = SimpleNamespace(
        is_asleep=False,
        is_running=False,
        is_quarantined=False,
        sleep_model=Mock(
            side_effect=lambda: instance.lifecycle.sleep_model("example")
        ),
    )
    instance.lifecycle.get_worker_for_model.return_value = worker
    instance.lifecycle.backend.get_tool_capabilities.return_value = None
    instance.lifecycle.get_parallel_capacity.side_effect = (
        lambda _name: instance.config.worker_max_parallel_requests
    )
    instance.lifecycle.backend.is_ready.return_value = True
    instance.model_registry = Mock()
    instance.model_registry.models = {"example": object()}
    instance.scheduler = Mock()
    instance.scheduler.complete.return_value = SimpleNamespace(
        post_completion_action="sleep"
    )
    instance.scheduler.is_cancel_requested.return_value = False
    instance.scheduler.has_queued_for_model.return_value = False
    instance.scheduler.has_queued_for_other_models.return_value = False
    instance.get_resource_budget = Mock(return_value=object())
    instance.scheduler.next_request.return_value = InferenceRequest(
        request_id=7,
        model_name="example",
        prompt="hello",
    )
    return instance


def test_manager_status_exposes_retained_worker_diagnostics(manager):
    manager.config.app_name = "betterVRAMd"
    manager.config.version = "test"
    manager.components = {}
    manager._started_components = []
    manager.last_error = None
    manager.model_registry.models = {"alpha": object(), "beta": object()}
    manager.lifecycle.get_status.return_value = {
        "cached_models": 2,
        "active_model": "alpha",
        "worker_running": True,
        "worker_tracked": True,
        "model_state": "running",
        "retained_models": 2,
        "workers": {
            "alpha": {"state": "awake", "running": True, "sleeping": False},
            "beta": {"state": "sleeping", "running": True, "sleeping": True},
        },
    }
    manager.scheduler.get_status.return_value = {"queued": 0, "running": 1}

    status = manager.get_status()

    assert status["retained_models"] == 2
    assert status["workers"]["alpha"]["state"] == "awake"
    assert status["workers"]["beta"]["state"] == "sleeping"


def test_register_model_delegates_to_lifecycle(manager):
    registered = object()
    manager.lifecycle.register_model.return_value = registered

    result = manager.register_model("/models/example.gguf")

    manager.lifecycle.register_model.assert_called_once_with(
        "/models/example.gguf"
    )
    assert result is registered


def test_unload_model_delegates_to_lifecycle(manager):
    manager.unload_model("example")

    manager.lifecycle.unload_model.assert_called_once_with("example")


def test_unload_all_models_uses_explicit_lifecycle_all_resources_path(manager):
    manager.unload_all_models()

    manager.lifecycle.unload_model.assert_called_once_with(all_models=True)


def test_unregister_model_delegates_to_lifecycle(manager):
    manager.unregister_model("example")

    manager.lifecycle.unregister_model.assert_called_once_with("example")





def test_retained_drain_model_is_slept_after_its_queued_work_is_cancelled(manager):
    manager._active_inference_model = "example"
    manager.scheduler.next_request.return_value = None
    manager.scheduler.has_queued_for_model.return_value = False

    result = manager.execute_next()

    assert result is None
    manager.scheduler.should_sleep_model.assert_called_once_with(
        "example", model_turn_leased=False
    )
    manager.lifecycle.sleep_model.assert_called_once_with("example")
    with manager._inference_condition:
        assert manager._active_inference_count == 0
        assert manager._active_inference_model is None
        assert manager._inference_transition is False


def test_fair_policy_releases_retained_model_when_competing_queue_arrives(manager):
    manager.config.scheduler_model_selection_policy = "fair"
    manager._active_inference_model = "example"
    manager.scheduler.next_request.return_value = None
    manager.scheduler.has_queued_for_model.return_value = True
    manager.scheduler.has_queued_for_other_models.return_value = True

    result = manager.execute_next()

    assert result is None
    manager.lifecycle.sleep_model.assert_called_once_with("example")
    with manager._inference_condition:
        assert manager._active_inference_model is None
        assert manager._inference_transition is False


def test_last_request_keeps_model_awake_when_drain_policy_has_queued_work(manager):
    manager.scheduler.next_request.return_value = InferenceRequest(
        request_id=131,
        model_name="example",
        prompt="first capacity wave",
    )
    manager.scheduler.has_queued_for_model.return_value = True
    manager.scheduler.has_queued_for_other_models.return_value = True
    manager.scheduler.complete.side_effect = lambda request_id, result, **kwargs: SimpleNamespace(
        request_id=request_id, status=RequestStatus.COMPLETED, result=result,
        post_completion_action="dispatch_next",
    )
    manager.lifecycle.backend.generate.return_value = InferenceResult(
        text="completed"
    )

    completed = manager.execute_next()

    assert completed.status == RequestStatus.COMPLETED
    manager.scheduler.complete.assert_called_once()
    manager.lifecycle.sleep_model.assert_not_called()
    with manager._inference_condition:
        assert manager._active_inference_count == 0
        assert manager._active_inference_model == "example"
        assert manager._inference_transition is False


def test_last_request_releases_model_for_fair_rotation_when_other_models_wait(manager):
    manager.config.scheduler_model_selection_policy = "fair"
    manager.scheduler.next_request.return_value = InferenceRequest(
        request_id=132,
        model_name="example",
        prompt="first fair batch",
    )
    manager.scheduler.has_queued_for_model.return_value = True
    manager.scheduler.has_queued_for_other_models.return_value = True
    manager.scheduler.complete.side_effect = lambda request_id, result, **kwargs: SimpleNamespace(
        request_id=request_id, status=RequestStatus.COMPLETED, result=result,
        post_completion_action="sleep_then_dispatch",
    )
    manager.lifecycle.backend.generate.return_value = InferenceResult(
        text="completed"
    )

    completed = manager.execute_next()

    assert completed.status == RequestStatus.COMPLETED
    manager.scheduler.complete.assert_called_once()
    manager.lifecycle.sleep_model.assert_called_once_with("example")
    with manager._inference_condition:
        assert manager._active_inference_count == 0
        assert manager._active_inference_model is None
        assert manager._inference_transition is False


def test_fair_policy_keeps_model_when_no_other_model_is_waiting(manager):
    manager.config.scheduler_model_selection_policy = "fair"
    manager.scheduler.next_request.return_value = InferenceRequest(
        request_id=133,
        model_name="example",
        prompt="first fair batch",
    )
    manager.scheduler.has_queued_for_model.return_value = True
    manager.scheduler.has_queued_for_other_models.return_value = False
    manager.scheduler.complete.side_effect = lambda request_id, result, **kwargs: SimpleNamespace(
        request_id=request_id, status=RequestStatus.COMPLETED, result=result,
        post_completion_action="keep_awake",
    )
    manager.lifecycle.backend.generate.return_value = InferenceResult(
        text="completed"
    )

    completed = manager.execute_next()

    assert completed.status == RequestStatus.COMPLETED
    manager.lifecycle.sleep_model.assert_not_called()
    with manager._inference_condition:
        assert manager._active_inference_model == "example"
        assert manager._inference_transition is False


def test_parallel_requests_share_preparation_and_defer_sleep_until_last_finishes(manager):
    from threading import Event, Thread

    manager.config.worker_max_parallel_requests = 2
    requests = [
        InferenceRequest(request_id=101, model_name="example", prompt="first"),
        InferenceRequest(request_id=102, model_name="example", prompt="second"),
    ]
    manager.scheduler.next_request.side_effect = requests
    manager.scheduler.complete.side_effect = lambda request_id, result, **kwargs: SimpleNamespace(
        request_id=request_id, status=RequestStatus.COMPLETED, result=result,
        post_completion_action=("keep_awake" if request_id == 101 else "sleep"),
    )

    first_generating = Event()
    second_generating = Event()
    release_first = Event()
    release_second = Event()
    preparation_entered = Event()
    release_preparation = Event()
    generation_releases = {"first": release_first, "second": release_second}
    generation_started = {"first": first_generating, "second": second_generating}

    def prepare(*, name, budget, force, **kwargs):
        preparation_entered.set()
        assert release_preparation.wait(timeout=3)
        manager.lifecycle.active_model = name
        manager.lifecycle.get_model_state.return_value = "running"

    def generate(prompt, **kwargs):
        generation_started[prompt].set()
        assert generation_releases[prompt].wait(timeout=3)
        return InferenceResult(text=prompt)

    manager.lifecycle.prepare_model_for_inference.side_effect = prepare
    manager.lifecycle.backend.generate.side_effect = generate

    results = {}
    first = Thread(target=lambda: results.setdefault("first", manager.execute_next()))
    second = Thread(target=lambda: results.setdefault("second", manager.execute_next()))

    first.start()
    assert preparation_entered.wait(timeout=2)
    second.start()
    try:
        # The second request can reserve capacity while the first prepares,
        # but model preparation itself remains serialized.
        with manager._inference_condition:
            assert manager._inference_condition.wait_for(
                lambda: manager._active_inference_count == 2,
                timeout=2,
            )
        release_preparation.set()
        assert first_generating.wait(timeout=2)
        assert second_generating.wait(timeout=2)
        manager.lifecycle.prepare_model_for_inference.assert_called_once()

        release_first.set()
        first.join(timeout=2)
        assert not first.is_alive()
        manager.lifecycle.sleep_model.assert_not_called()

        release_second.set()
        second.join(timeout=2)
        assert not second.is_alive()
    finally:
        release_preparation.set()
        release_first.set()
        release_second.set()
        first.join(timeout=2)
        second.join(timeout=2)

    assert results["first"].status == RequestStatus.COMPLETED
    assert results["second"].status == RequestStatus.COMPLETED
    manager.lifecycle.sleep_model.assert_called_once_with("example")
    with manager._inference_condition:
        assert manager._active_inference_count == 0
        assert manager._active_inference_model is None
        assert manager._inference_transition is False



def test_parallel_generation_failure_aborts_only_after_sibling_drains(manager):
    from threading import Event, Thread

    manager.config.worker_max_parallel_requests = 2
    requests = [
        InferenceRequest(request_id=111, model_name="example", prompt="failing"),
        InferenceRequest(request_id=112, model_name="example", prompt="sibling"),
    ]
    manager.scheduler.next_request.side_effect = requests
    manager.scheduler.fail.side_effect = lambda request_id, error, **kwargs: SimpleNamespace(
        request_id=request_id, status=RequestStatus.FAILED, error=error
    )
    manager.scheduler.complete.side_effect = lambda request_id, result, **kwargs: SimpleNamespace(
        request_id=request_id, status=RequestStatus.COMPLETED, result=result,
        post_completion_action="sleep",
    )
    manager.lifecycle.abort_model.side_effect = (
        lambda name, reason: setattr(manager.lifecycle, "active_model", None)
    )

    preparation_entered = Event()
    release_preparation = Event()
    failing_generation_entered = Event()
    sibling_generation_entered = Event()
    release_failure = Event()
    release_sibling = Event()

    def prepare(*, name, budget, force, **kwargs):
        preparation_entered.set()
        assert release_preparation.wait(timeout=3)
        manager.lifecycle.active_model = name
        manager.lifecycle.get_model_state.return_value = "running"

    def generate(prompt, **kwargs):
        if prompt == "failing":
            failing_generation_entered.set()
            assert release_failure.wait(timeout=3)
            raise RuntimeError("generation failed in parallel request")
        sibling_generation_entered.set()
        assert release_sibling.wait(timeout=3)
        return InferenceResult(text="sibling completed")

    manager.lifecycle.prepare_model_for_inference.side_effect = prepare
    manager.lifecycle.backend.generate.side_effect = generate

    results = {}
    first = Thread(target=lambda: results.setdefault("failed", manager.execute_next()))
    second = Thread(target=lambda: results.setdefault("sibling", manager.execute_next()))

    first.start()
    assert preparation_entered.wait(timeout=2)
    second.start()
    try:
        with manager._inference_condition:
            assert manager._inference_condition.wait_for(
                lambda: manager._active_inference_count == 2,
                timeout=2,
            )
        release_preparation.set()
        assert failing_generation_entered.wait(timeout=2)
        assert sibling_generation_entered.wait(timeout=2)

        release_failure.set()
        first.join(timeout=2)
        assert not first.is_alive()
        assert results["failed"].status == RequestStatus.FAILED
        manager.lifecycle.abort_model.assert_not_called()
        manager.lifecycle.sleep_model.assert_not_called()

        release_sibling.set()
        second.join(timeout=2)
        assert not second.is_alive()
    finally:
        release_preparation.set()
        release_failure.set()
        release_sibling.set()
        first.join(timeout=2)
        second.join(timeout=2)

    assert results["sibling"].status == RequestStatus.COMPLETED
    manager.lifecycle.abort_model.assert_called_once_with(
        "example", "generation failed in parallel request"
    )
    manager.lifecycle.sleep_model.assert_not_called()
    with manager._inference_condition:
        assert manager._active_inference_count == 0
        assert manager._active_inference_model is None
        assert manager._active_model_abort_reason is None
        assert manager._inference_transition is False



def test_parallel_cancellation_waits_for_sibling_before_sleep(manager):
    from threading import Event, Thread

    manager.config.worker_max_parallel_requests = 2
    requests = [
        InferenceRequest(request_id=121, model_name="example", prompt="cancelled"),
        InferenceRequest(request_id=122, model_name="example", prompt="sibling"),
    ]
    manager.scheduler.next_request.side_effect = requests
    cancellation_requested = Event()
    manager.scheduler.is_cancel_requested.side_effect = (
        lambda request_id: request_id == 121 and cancellation_requested.is_set()
    )
    manager.scheduler.should_sleep_model.return_value = False
    manager.scheduler.mark_cancelled.side_effect = (
        lambda request_id, **kwargs: SimpleNamespace(
            request_id=request_id, status=RequestStatus.CANCELLED
        )
    )
    manager.scheduler.complete.side_effect = lambda request_id, result, **kwargs: SimpleNamespace(
        request_id=request_id, status=RequestStatus.COMPLETED, result=result,
        post_completion_action="sleep",
    )

    preparation_entered = Event()
    release_preparation = Event()
    cancelled_generation_entered = Event()
    sibling_generation_entered = Event()
    release_cancelled_generation = Event()
    release_sibling = Event()

    def prepare(*, name, budget, force, **kwargs):
        preparation_entered.set()
        assert release_preparation.wait(timeout=3)
        manager.lifecycle.active_model = name
        manager.lifecycle.get_model_state.return_value = "running"

    def generate(prompt, **kwargs):
        if prompt == "cancelled":
            cancelled_generation_entered.set()
            assert release_cancelled_generation.wait(timeout=3)
            raise InferenceCancelledError("cancelled by test")
        sibling_generation_entered.set()
        assert release_sibling.wait(timeout=3)
        return InferenceResult(text="sibling completed")

    manager.lifecycle.prepare_model_for_inference.side_effect = prepare
    manager.lifecycle.backend.generate.side_effect = generate

    results = {}
    cancelled = Thread(
        target=lambda: results.setdefault("cancelled", manager.execute_next())
    )
    sibling = Thread(
        target=lambda: results.setdefault("sibling", manager.execute_next())
    )

    cancelled.start()
    assert preparation_entered.wait(timeout=2)
    sibling.start()
    try:
        with manager._inference_condition:
            assert manager._inference_condition.wait_for(
                lambda: manager._active_inference_count == 2,
                timeout=2,
            )
        release_preparation.set()
        assert cancelled_generation_entered.wait(timeout=2)
        assert sibling_generation_entered.wait(timeout=2)

        cancellation_requested.set()
        release_cancelled_generation.set()
        cancelled.join(timeout=2)
        assert not cancelled.is_alive()
        assert results["cancelled"].status == RequestStatus.CANCELLED
        manager.lifecycle.sleep_model.assert_not_called()
        manager.lifecycle.abort_model.assert_not_called()

        release_sibling.set()
        sibling.join(timeout=2)
        assert not sibling.is_alive()
    finally:
        release_preparation.set()
        release_cancelled_generation.set()
        release_sibling.set()
        cancelled.join(timeout=2)
        sibling.join(timeout=2)

    assert results["sibling"].status == RequestStatus.COMPLETED
    manager.lifecycle.sleep_model.assert_called_once_with("example")
    manager.lifecycle.abort_model.assert_not_called()
    with manager._inference_condition:
        assert manager._active_inference_count == 0
        assert manager._active_inference_model is None
        assert manager._active_model_abort_reason is None
        assert manager._inference_transition is False


def test_execute_request_prepares_then_generates_then_sleeps(manager):
    result = object()
    manager.lifecycle.backend.generate.return_value = result
    completed = SimpleNamespace(post_completion_action="sleep")
    manager.scheduler.complete.return_value = completed
    order = Mock()
    order.attach_mock(manager.lifecycle.sleep_active_model_for_switch, "switch_sleep")
    order.attach_mock(manager.get_resource_budget, "budget")
    order.attach_mock(manager.lifecycle.prepare_model_for_inference, "prepare")
    order.attach_mock(manager.lifecycle.backend.generate, "generate")
    order.attach_mock(manager.lifecycle.sleep_model, "sleep")

    returned = manager.execute_next()

    assert returned is completed
    assert order.mock_calls == [
        call.switch_sleep("example"),
        call.budget(),
        call.prepare(
            name="example",
            budget=manager.get_resource_budget.return_value,
            gpu="auto",
            context_size=2048,
            parallel_requests=1,
            threads=4,
            kv_cache_placement=manager.config.kv_cache_placement,
            force=False,
        ),
        call.generate("hello", max_tokens=512, temperature=0.7, top_p=0.95, top_k=40, stop=None, timeout=None),
        call.sleep("example"),
    ]
    manager.scheduler.complete.assert_called_once_with(
        7, result, model_turn_leased=False
    )
    manager.scheduler.set_phase.assert_has_calls([
        call(7, "generating"),
        call(7, "cleaning_up"),
    ])



def test_phase_diagnostics_failure_does_not_interrupt_inference_or_cleanup(manager):
    result = object()
    completed = SimpleNamespace(post_completion_action="sleep")
    manager.lifecycle.backend.generate.return_value = result
    manager.scheduler.complete.return_value = completed
    manager.scheduler.set_phase.side_effect = RuntimeError("diagnostics unavailable")

    returned = manager.execute_next()

    assert returned is completed
    manager.lifecycle.backend.generate.assert_called_once()
    manager.lifecycle.sleep_model.assert_called_once_with("example")
    manager.scheduler.complete.assert_called_once_with(
        7, result, model_turn_leased=False
    )



def test_execute_request_unloads_instead_of_sleeping_when_generation_fails(manager):
    manager.lifecycle.backend.generate.side_effect = RuntimeError("generation failed")
    failed = object()
    manager.scheduler.fail.return_value = failed

    returned = manager.execute_next()

    assert returned is failed
    manager.lifecycle.abort_model.assert_called_once_with(
        "example",
        "generation failed",
    )
    manager.lifecycle.sleep_model.assert_not_called()
    manager.scheduler.fail.assert_called_once_with(
        7, "generation failed", error_code=None, error_details=None, failure_phase="generating"
    )
    manager.scheduler.complete.assert_not_called()


def test_execute_request_reports_cleanup_failure_after_generation_failure(manager, caplog):
    manager.lifecycle.backend.generate.side_effect = TimeoutError("request timed out")
    manager.lifecycle.abort_model.side_effect = RuntimeError(
        "worker quarantined; shutdown incomplete"
    )
    failed = object()
    manager.scheduler.fail.return_value = failed
    manager.scheduler.record_cleanup_error.return_value = failed

    returned = manager.execute_next()

    assert returned is failed
    manager.lifecycle.abort_model.assert_called_once_with(
        "example",
        "request timed out",
    )
    manager.lifecycle.sleep_model.assert_not_called()
    manager.scheduler.fail.assert_called_once_with(
        7, "request timed out", error_code=None, error_details=None, failure_phase="generating"
    )
    manager.scheduler.record_cleanup_error.assert_called_once_with(
        7, "worker quarantined; shutdown incomplete"
    )
    assert "Worker teardown remains incomplete after inference failure" in caplog.text


def test_execute_request_does_not_sleep_if_preparation_fails(manager):
    manager.lifecycle.prepare_model_for_inference.side_effect = RuntimeError(
        "preparation failed"
    )
    failed = object()
    manager.scheduler.fail.return_value = failed

    returned = manager.execute_next()

    assert returned is failed
    manager.lifecycle.backend.generate.assert_not_called()
    manager.lifecycle.sleep_model.assert_not_called()
    manager.scheduler.fail.assert_called_once_with(
        7, "preparation failed", error_code=None, error_details=None, failure_phase="preparing"
    )


def test_recovered_sleep_failure_preserves_completed_inference(manager):
    manager.lifecycle.backend.generate.return_value = object()
    manager.lifecycle.sleep_model.return_value = False
    completed = SimpleNamespace(post_completion_action="sleep")
    manager.scheduler.complete.return_value = completed

    returned = manager.execute_next()

    assert returned is completed
    manager.scheduler.complete.assert_called_once_with(
        7,
        manager.lifecycle.backend.generate.return_value,
        model_turn_leased=False,
    )
    manager.scheduler.fail.assert_not_called()


def test_worker_sleep_exception_unloads_worker_without_rewriting_completed_inference(manager):
    manager.lifecycle.backend.generate.return_value = object()
    manager.lifecycle.sleep_model.side_effect = RuntimeError(
        "sleep failed and worker cleanup failed"
    )
    completed = SimpleNamespace(post_completion_action="sleep")
    manager.scheduler.complete.return_value = completed

    returned = manager.execute_next()

    assert returned is completed
    manager.scheduler.complete.assert_called_once_with(
        7,
        manager.lifecycle.backend.generate.return_value,
        model_turn_leased=False,
    )
    manager.scheduler.fail.assert_not_called()
    manager.lifecycle.unload_model.assert_called_once_with("example")



def test_consecutive_manager_requests_sleep_then_wake_retained_worker(manager):
    """Exercise the manager -> lifecycle -> worker transition across requests."""
    from vramd.core.lifecycle import LifecycleController
    from vramd.worker.process import WorkerProcess

    backend = Mock()
    backend.is_ready.return_value = True
    backend.generate.side_effect = [object(), object()]

    worker = WorkerProcess.__new__(WorkerProcess)
    # Cleanup exercises WorkerProcess.stop(), which requires these settings.
    worker.config = SimpleNamespace(
        shutdown_timeout_seconds=0.1,
        force_termination=False,
        gpu_offload="auto",
        context_size=2048,
        threads=4,
        worker_max_parallel_requests=1,
    )
    worker._process = Mock()
    worker._process.poll.return_value = None
    worker._backend = backend
    worker._gpu_layers = 4
    worker._model_state = "awake"
    worker._quarantined = False

    lifecycle = LifecycleController.__new__(LifecycleController)
    lifecycle._lock = RLock()
    lifecycle.registry = manager.model_registry
    lifecycle.cache = Mock()
    lifecycle.metadata_inspector = Mock()
    lifecycle.layer_selector = Mock()
    lifecycle.layer_selector.estimator.estimate.return_value = SimpleNamespace(
        estimated_vram_mb=100,
        feasible=True,
    )
    lifecycle.select_model_configuration = Mock(
        return_value=SimpleNamespace(feasible=True, gpu_layers=4)
    )
    lifecycle._model_gpu_layers = {"example": 4}
    lifecycle._model_gpu_policy = {"example": "auto"}
    lifecycle.config = SimpleNamespace(
        gpu_offload="auto",
        context_size=2048,
        threads=4,
        worker_max_parallel_requests=1,
    )
    lifecycle.worker = worker
    lifecycle._active_model = "example"
    lifecycle._active_gpu_layers = 4
    lifecycle._active_gpu_policy = "auto"
    lifecycle.inspect_model = Mock(return_value={})
    manager.lifecycle = lifecycle

    budget = SimpleNamespace(
        gpu_allowed=True,
        allocatable_vram_mb=200,
    )
    manager.get_resource_budget.return_value = budget
    manager.scheduler.next_request.side_effect = [
        InferenceRequest(request_id=1, model_name="example", prompt="first"),
        InferenceRequest(request_id=2, model_name="example", prompt="second"),
    ]
    manager.scheduler.complete.side_effect = [
        SimpleNamespace(post_completion_action="sleep"),
        SimpleNamespace(post_completion_action="sleep"),
    ]

    first = manager.execute_next()
    assert first is not None
    assert worker.model_state == "sleeping"
    backend.sleep_model.assert_called_once_with()
    backend.wake_model.assert_not_called()

    second = manager.execute_next()
    assert second is not None
    assert worker.model_state == "sleeping"
    assert backend.wake_model.call_count == 1
    assert backend.sleep_model.call_count == 2
    assert backend.generate.call_count == 2
    assert worker.is_running



def test_unload_inactive_registered_model_is_noop(manager):
    from vramd.core.lifecycle import LifecycleController

    lifecycle = LifecycleController.__new__(LifecycleController)
    lifecycle._lock = RLock()
    lifecycle.registry = Mock()
    lifecycle.cache = Mock()
    lifecycle.cache.list_cached.return_value = []
    lifecycle._active_model = "another-model"
    lifecycle._has_tracked_worker = Mock(return_value=False)
    lifecycle._unload_model = Mock()

    result = lifecycle.unload_model("example")

    assert result is None
    lifecycle._unload_model.assert_not_called()
    lifecycle.registry.get.assert_called_once_with("example")



def test_unload_without_active_model_cleans_orphaned_worker():
    from vramd.core.lifecycle import LifecycleController

    lifecycle = LifecycleController.__new__(LifecycleController)
    lifecycle._lock = RLock()
    lifecycle._active_model = None
    lifecycle._has_tracked_worker = Mock(return_value=True)
    lifecycle.shutdown = Mock()

    assert lifecycle.unload_model() is None
    lifecycle.shutdown.assert_called_once_with()


def test_load_model_delegates_to_lifecycle_without_inference(manager):
    manager._resolve_model = Mock(return_value="example")
    manager.lifecycle.load_model = Mock()
    budget = object()
    manager.get_resource_budget.return_value = budget
    order = Mock()
    order.attach_mock(manager.lifecycle.sleep_active_model_for_switch, "switch_sleep")
    order.attach_mock(manager.get_resource_budget, "budget")
    order.attach_mock(manager.lifecycle.load_model, "load")

    result = manager.load_model("example")

    assert result == "example"
    assert order.mock_calls == [
        call.switch_sleep("example"),
        call.budget(),
        call.load(
            name="example",
            budget=budget,
            gpu=None,
            force=False,
        ),
        call.load().get_chat_capabilities(),
        call.load().get_tool_capabilities(),
    ]
    manager.lifecycle.backend.generate.assert_not_called()


def test_load_model_uses_default_when_name_is_omitted(manager):
    manager.model_registry.default_model = "example"
    manager.lifecycle.load_model = Mock()
    budget = object()
    manager.get_resource_budget.return_value = budget

    result = manager.load_model()

    assert result == "example"
    manager.lifecycle.load_model.assert_called_once_with(
        name="example",
        budget=budget,
        gpu=None,
        force=False,
    )


def test_run_uses_persisted_default_when_model_is_omitted(manager):
    manager.model_registry.default_model = "example"
    manager._execute_inference = Mock(return_value="result")

    result = manager.run(prompt="hello")

    assert result == "result"
    manager._execute_inference.assert_called_once_with(
        model_name="example",
        prompt="hello",
        messages=None,
        max_tokens=512,
        temperature=0.7,
        top_p=0.95,
        top_k=40,
        stop=None,
        timeout=None,
        force=False,
        thinking=None,
        tools=None,
        native_model_turn=False,
    )


def test_run_passes_force_to_inference_execution(manager):
    manager.model_registry.default_model = "example"
    manager._execute_inference = Mock(return_value="result")

    result = manager.run(prompt="hello", force=True)

    assert result == "result"
    assert manager._execute_inference.call_args.kwargs["force"] is True


def test_run_without_model_or_default_fails_clearly(manager):
    manager.model_registry.default_model = None
    manager.lifecycle.active_model = None

    with pytest.raises(RuntimeError, match="No active or default model is available"):
        manager.run(prompt="hello")


def test_list_models_marks_the_selected_default(manager):
    manager.model_registry.default_model = "example"
    manager.lifecycle.list_models.return_value = [
        {"name": "example", "state": "registered"},
        {"name": "other", "state": "registered"},
    ]
    manager.lifecycle.inspect_model.return_value = {
        "mmproj_compatibility": "none",
        "mmproj_compatibility_reasons": [],
    }

    models = manager.list_models()

    assert models == [
        {
            "name": "example", "state": "registered", "is_default": True,
            "startup_initialize": False, "startup_initialization_options": {},
            "startup_initialization_status": {},
            "mmproj_compatibility": "none",
            "mmproj_compatibility_reasons": [],
        },
        {
            "name": "other", "state": "registered", "is_default": False,
            "startup_initialize": False, "startup_initialization_options": {},
            "startup_initialization_status": {},
            "mmproj_compatibility": "none",
            "mmproj_compatibility_reasons": [],
        },
    ]


def test_set_default_model_delegates_to_registry(manager):
    manager.model_registry.set_default.return_value = "example"

    result = manager.set_default_model("example")

    assert result == "example"
    manager.model_registry.set_default.assert_called_once_with("example")



def test_worker_quarantine_marks_failed_and_unusable():
    from vramd.worker.process import WorkerProcess

    worker = WorkerProcess.__new__(WorkerProcess)
    worker._model_state = "awake"
    worker._quarantined = False

    worker.quarantine("request timed out")

    assert worker.model_state == "failed"
    assert worker.is_quarantined


def test_abort_model_quarantines_worker_before_shutdown():
    from vramd.core.lifecycle import LifecycleController

    lifecycle = LifecycleController.__new__(LifecycleController)
    lifecycle._lock = RLock()
    lifecycle._active_model = "example"
    lifecycle.worker = Mock()
    lifecycle.shutdown = Mock()

    lifecycle.abort_model("example", "request timed out")

    lifecycle.worker.quarantine.assert_called_once_with("request timed out")
    lifecycle.shutdown.assert_called_once_with()


def test_abort_model_keeps_worker_quarantined_when_shutdown_fails():
    from vramd.core.lifecycle import LifecycleController

    lifecycle = LifecycleController.__new__(LifecycleController)
    lifecycle._lock = RLock()
    lifecycle._active_model = "example"
    lifecycle.worker = Mock()
    lifecycle.shutdown = Mock(
        side_effect=RuntimeError("process group remains tracked")
    )

    with pytest.raises(RuntimeError, match="cleanup remains required"):
        lifecycle.abort_model("example", "request timed out")

    lifecycle.worker.quarantine.assert_called_once_with("request timed out")
    lifecycle.shutdown.assert_called_once_with()


def test_request_after_inference_failure_starts_a_fresh_worker(manager):
    manager.scheduler.next_request.side_effect = [
        InferenceRequest(request_id=1, model_name="example", prompt="first"),
        InferenceRequest(request_id=2, model_name="example", prompt="second"),
    ]
    manager.lifecycle.backend.generate.side_effect = [
        RuntimeError("generation failed"),
        "recovered response",
    ]
    failed = object()
    completed = SimpleNamespace(post_completion_action="sleep")
    manager.scheduler.fail.return_value = failed
    manager.scheduler.complete.return_value = completed

    def abort_and_clear_active_model(name, reason):
        assert name == "example"
        assert reason == "generation failed"
        manager.lifecycle.active_model = None

    manager.lifecycle.abort_model.side_effect = abort_and_clear_active_model

    def prepare_recovered_model(*, name, budget, force, **kwargs):
        manager.lifecycle.active_model = name

    manager.lifecycle.prepare_model_for_inference.side_effect = (
        prepare_recovered_model
    )

    first = manager.execute_next()
    assert first is failed
    manager.lifecycle.abort_model.assert_called_once_with(
        "example",
        "generation failed",
    )
    manager.lifecycle.sleep_model.assert_not_called()

    second = manager.execute_next()

    assert second is completed
    # Recovery is scoped to the failed model worker; other retained workers
    # must not be torn down by a model-local inference failure.
    manager.lifecycle.shutdown.assert_not_called()
    assert manager.lifecycle.prepare_model_for_inference.call_count == 2
    assert manager.lifecycle.prepare_model_for_inference.call_args == call(
        name="example",
        budget=manager.get_resource_budget.return_value,
        gpu="auto",
        context_size=2048,
        parallel_requests=1,
        threads=4,
        kv_cache_placement="gpu",
        force=False,
    )
    assert manager.lifecycle.backend.generate.call_count == 2
    manager.lifecycle.sleep_model.assert_called_once_with("example")
    manager.scheduler.complete.assert_called_once_with(
        2, "recovered response", model_turn_leased=False
    )


def test_register_model_passes_explicit_projector_to_lifecycle(manager):
    projector = "/models/mmproj-example.gguf"

    manager.register_model("/models/example.gguf", mmproj_path=projector)

    manager.lifecycle.register_model.assert_called_once_with(
        "/models/example.gguf", mmproj_path=projector
    )


def test_manager_shutdown_can_be_retried_after_lifecycle_cleanup_failure(
    manager,
):
    """A failed shutdown remains retryable instead of claiming STOPPED."""
    manager._started_components = []
    manager.components = {}
    manager.last_error = None
    manager.lifecycle.shutdown.side_effect = [
        RuntimeError("worker process group remains tracked"),
        None,
    ]

    with pytest.raises(RuntimeError, match="Shutdown encountered errors"):
        manager.stop()

    assert manager.state == ManagerState.FAILED
    assert "worker process group remains tracked" in manager.last_error

    manager.stop()

    assert manager.state == ManagerState.STOPPED
    assert manager.last_error is None
    assert manager.lifecycle.shutdown.call_count == 2


def test_manager_retries_only_components_whose_stop_failed(manager):
    """Successful components stay stopped while failed ones remain retryable."""
    first = Mock()
    second = Mock()
    second.stop.side_effect = [
        RuntimeError("component shutdown is still pending"),
        None,
    ]
    manager.components = {
        "first": first,
        "second": second,
    }
    manager._started_components = ["first", "second"]
    manager.last_error = None
    manager.lifecycle.shutdown.return_value = None

    with pytest.raises(RuntimeError, match="Shutdown encountered errors"):
        manager.stop()

    assert first.stop.call_count == 1
    assert second.stop.call_count == 1
    assert manager._started_components == ["second"]
    assert manager.state == ManagerState.FAILED
    assert "second: component shutdown is still pending" in manager.last_error

    manager.stop()

    assert first.stop.call_count == 1
    assert second.stop.call_count == 2
    assert manager._started_components == []
    assert manager.state == ManagerState.STOPPED
    assert manager.last_error is None
    assert manager.lifecycle.shutdown.call_count == 2


def test_manager_startup_rollback_retains_partially_started_component(manager):
    """A component that fails during start still gets retryable cleanup."""
    component = Mock()
    component.start.side_effect = RuntimeError("partial initialization failed")
    component.stop.side_effect = [
        RuntimeError("partial component cleanup failed"),
        None,
    ]
    manager.state = ManagerState.STOPPED
    manager.components = {"partial": component}
    manager._started_components = []
    manager.last_error = None
    manager.lifecycle.shutdown.return_value = None

    with pytest.raises(RuntimeError, match="betterVRAMd startup failed"):
        manager.start()

    assert manager.state == ManagerState.FAILED
    assert manager._started_components == ["partial"]
    assert component.start.call_count == 1
    assert component.stop.call_count == 1
    assert "partial component cleanup failed" in manager.last_error
    manager.lifecycle.shutdown.assert_called_once_with()

    manager.stop()

    assert manager.state == ManagerState.STOPPED
    assert manager._started_components == []
    assert component.start.call_count == 1
    assert component.stop.call_count == 2
    assert manager.lifecycle.shutdown.call_count == 2

def test_manager_status_propagates_tracked_worker_state(manager):
    manager.last_error = None
    manager.config.app_name = "betterVRAMd"
    manager.config.version = "test"
    manager.components = {}
    manager._started_components = []
    manager.model_registry.models = {}
    manager.model_registry.default_model = None
    manager.lifecycle.get_status.return_value = {
        "cached_models": 0,
        "active_model": None,
        "worker_running": False,
        "worker_tracked": True,
        "model_state": "cleanup_required",
    }
    manager.scheduler.get_status.return_value = {}

    status = manager.get_status()

    assert status["worker_running"] is False
    assert status["worker_tracked"] is True
    assert status["model_state"] == "cleanup_required"




def test_component_registration_is_serialized_with_manager_startup():
    from threading import Event, Thread

    manager = VRAMdManager.__new__(VRAMdManager)
    manager._operation_lock = RLock()
    manager._submission_lock = RLock()
    manager._inference_condition = Condition(RLock())
    manager._active_inference_model = None
    manager._active_inference_count = 0
    manager._inference_transition = False
    manager._synchronous_execution = False
    manager._synchronous_request_id = None
    manager.state = ManagerState.STOPPED
    manager.components = {}
    manager._started_components = []
    manager.last_error = None
    manager.lifecycle = Mock()

    inspected_start = Event()
    allow_registration = Event()
    start_finished = Event()
    component_started = Event()

    class BlockingComponent:
        def __init__(self):
            self._start_reads = 0

        @property
        def start(self):
            self._start_reads += 1
            if self._start_reads == 1:
                inspected_start.set()
                assert allow_registration.wait(timeout=3)
            return component_started.set

        def stop(self):
            return None

    component = BlockingComponent()
    registration_thread = Thread(
        target=manager.register_component,
        args=("blocking", component),
    )
    registration_thread.start()
    assert inspected_start.wait(timeout=2)

    def start_manager():
        try:
            manager.start()
        finally:
            start_finished.set()

    startup_thread = Thread(target=start_manager)
    startup_thread.start()
    try:
        # Startup must wait for the in-progress registration transaction.
        assert not start_finished.wait(timeout=0.1)
    finally:
        allow_registration.set()

    registration_thread.join(timeout=2)
    startup_thread.join(timeout=2)

    assert not registration_thread.is_alive()
    assert not startup_thread.is_alive()
    assert manager.state == ManagerState.RUNNING
    assert manager.components == {"blocking": component}
    assert manager._started_components == ["blocking"]
    assert component_started.is_set()


def test_resource_snapshot_is_serialized_with_manager_shutdown():
    from threading import Event, Thread

    manager = VRAMdManager.__new__(VRAMdManager)
    manager._operation_lock = RLock()
    manager._submission_lock = RLock()
    manager._inference_condition = Condition(RLock())
    manager._active_inference_model = None
    manager._active_inference_count = 0
    manager._inference_transition = False
    manager._synchronous_execution = False
    manager._synchronous_request_id = None
    manager.state = ManagerState.RUNNING
    manager.system_monitor = Mock()
    manager.gpu_monitor = None
    manager.components = {}
    manager._started_components = []
    manager.lifecycle = Mock()
    manager.last_error = None

    monitor_entered = Event()
    release_monitor = Event()
    stop_started = Event()
    stop_finished = Event()
    result = {}

    def read_system_status():
        monitor_entered.set()
        assert release_monitor.wait(timeout=3)
        return {"available_ram_mb": 1024}

    manager.system_monitor.get_status.side_effect = read_system_status

    def read_resources():
        result["status"] = manager.get_resource_status()

    def stop_manager():
        stop_started.set()
        manager.stop()
        stop_finished.set()

    reader = Thread(target=read_resources)
    reader.start()
    assert monitor_entered.wait(timeout=2)

    stopper = Thread(target=stop_manager)
    stopper.start()
    assert stop_started.wait(timeout=2)
    try:
        # stop() cannot tear down manager-owned components while the resource
        # snapshot is using them under the same operation lock.
        assert not stop_finished.wait(timeout=0.1)
    finally:
        release_monitor.set()

    reader.join(timeout=2)
    stopper.join(timeout=2)

    assert not reader.is_alive()
    assert not stopper.is_alive()
    assert result["status"] == {
        "system": {"available_ram_mb": 1024},
        "gpu": None,
    }
    assert manager.state == ManagerState.STOPPED


def test_resource_budget_calculation_is_serialized_with_manager_shutdown():
    from threading import Event, Thread

    manager = VRAMdManager.__new__(VRAMdManager)
    manager._operation_lock = RLock()
    manager._submission_lock = RLock()
    manager._inference_condition = Condition(RLock())
    manager._active_inference_model = None
    manager._active_inference_count = 0
    manager._inference_transition = False
    manager._synchronous_execution = False
    manager._synchronous_request_id = None
    manager.state = ManagerState.RUNNING
    manager.system_monitor = Mock()
    manager.system_monitor.get_status.return_value = {"available_ram_mb": 1024}
    manager.gpu_monitor = None
    manager.budget_calculator = Mock()
    manager.components = {}
    manager._started_components = []
    manager.lifecycle = Mock()
    manager.last_error = None

    budget_entered = Event()
    release_budget = Event()
    stop_started = Event()
    stop_finished = Event()
    expected_budget = {"max_ram_mb": 2048}
    manager.budget_calculator.calculate.side_effect = lambda **kwargs: (
        budget_entered.set(),
        release_budget.wait(timeout=3),
        expected_budget,
    )[-1]

    result = {}

    reader = Thread(
        target=lambda: result.setdefault("budget", manager.get_resource_budget())
    )

    def stop_manager():
        stop_started.set()
        manager.stop()
        stop_finished.set()

    reader.start()
    assert budget_entered.wait(timeout=2)
    stopper = Thread(target=stop_manager)
    stopper.start()
    assert stop_started.wait(timeout=2)
    try:
        assert not stop_finished.wait(timeout=0.1)
    finally:
        release_budget.set()

    reader.join(timeout=2)
    stopper.join(timeout=2)

    assert not reader.is_alive()
    assert not stopper.is_alive()
    assert result["budget"] == expected_budget
    assert manager.state == ManagerState.STOPPED


def test_model_inspection_is_serialized_with_manager_shutdown():
    from threading import Event, Thread

    manager = VRAMdManager.__new__(VRAMdManager)
    manager._operation_lock = RLock()
    manager._submission_lock = RLock()
    manager._inference_condition = Condition(RLock())
    manager._active_inference_model = None
    manager._active_inference_count = 0
    manager._inference_transition = False
    manager._synchronous_execution = False
    manager._synchronous_request_id = None
    manager.state = ManagerState.RUNNING
    manager.lifecycle = Mock()
    manager.components = {}
    manager._started_components = []
    manager.last_error = None

    inspection_entered = Event()
    release_inspection = Event()
    stop_started = Event()
    stop_finished = Event()
    expected = {"name": "example"}
    result = {}

    def inspect(_name):
        inspection_entered.set()
        assert release_inspection.wait(timeout=3)
        return expected

    manager.lifecycle.inspect_model.side_effect = inspect

    reader = Thread(
        target=lambda: result.setdefault("inspection", manager.inspect_model("example"))
    )

    def stop_manager():
        stop_started.set()
        manager.stop()
        stop_finished.set()

    reader.start()
    assert inspection_entered.wait(timeout=2)
    stopper = Thread(target=stop_manager)
    stopper.start()
    assert stop_started.wait(timeout=2)
    try:
        assert not stop_finished.wait(timeout=0.1)
    finally:
        release_inspection.set()

    reader.join(timeout=2)
    stopper.join(timeout=2)
    assert not reader.is_alive()
    assert not stopper.is_alive()
    assert result["inspection"] == expected
    assert manager.state == ManagerState.STOPPED


def test_cache_snapshot_is_serialized_with_manager_shutdown():
    from threading import Event, Thread

    manager = VRAMdManager.__new__(VRAMdManager)
    manager._operation_lock = RLock()
    manager._submission_lock = RLock()
    manager._inference_condition = Condition(RLock())
    manager._active_inference_model = None
    manager._active_inference_count = 0
    manager._inference_transition = False
    manager._synchronous_execution = False
    manager._synchronous_request_id = None
    manager.state = ManagerState.RUNNING
    manager.lifecycle = Mock()
    manager.components = {}
    manager._started_components = []
    manager.last_error = None

    snapshot_entered = Event()
    release_snapshot = Event()
    stop_started = Event()
    stop_finished = Event()
    expected = {"cached_models": ["example"], "count": 1}
    result = {}

    def snapshot():
        snapshot_entered.set()
        assert release_snapshot.wait(timeout=3)
        return expected

    manager.lifecycle.get_cache_status.side_effect = snapshot
    reader = Thread(
        target=lambda: result.setdefault("snapshot", manager.get_cache_status())
    )

    def stop_manager():
        stop_started.set()
        manager.stop()
        stop_finished.set()

    reader.start()
    assert snapshot_entered.wait(timeout=2)
    stopper = Thread(target=stop_manager)
    stopper.start()
    assert stop_started.wait(timeout=2)
    try:
        assert not stop_finished.wait(timeout=0.1)
    finally:
        release_snapshot.set()

    reader.join(timeout=2)
    stopper.join(timeout=2)
    assert not reader.is_alive()
    assert not stopper.is_alive()
    assert result["snapshot"] == expected
    assert manager.state == ManagerState.STOPPED


def test_cancelled_generation_runs_sleep_cleanup_without_aborting_worker(manager):
    manager.lifecycle.backend.generate.side_effect = InferenceCancelledError(
        "Inference request was cancelled by the user."
    )
    cancelled = object()
    manager.scheduler.is_cancel_requested.return_value = True
    manager.scheduler.mark_cancelled.return_value = cancelled

    returned = manager.execute_next()

    assert returned is cancelled
    manager.lifecycle.sleep_model.assert_called_once_with("example")
    manager.lifecycle.abort_model.assert_not_called()
    manager.scheduler.mark_cancelled.assert_called_once_with(7)


def test_run_raises_typed_cancellation_for_cancelled_request(manager):
    manager.get_queue_status = Mock(return_value={"queued": 0, "running": 0})
    manager.submit_request = Mock(return_value=SimpleNamespace(request_id=7))
    manager.execute_next = Mock(return_value=SimpleNamespace(
        request_id=7,
        status=RequestStatus.CANCELLED,
    ))

    with pytest.raises(InferenceCancelledError, match="cancelled"):
        manager._execute_inference("example", prompt="hello")


def test_cancel_active_request_delegates_to_current_request(manager):
    manager._active_cancel_request_id = 42
    manager.cancel_request = Mock(return_value="requested")

    assert manager.cancel_active_request() is True
    manager.cancel_request.assert_called_once_with(42)


def test_cancel_active_request_returns_false_when_no_request_is_active(manager):
    manager._active_cancel_request_id = None
    manager.cancel_request = Mock()

    assert manager.cancel_active_request() is False
    manager.cancel_request.assert_not_called()


def test_cancel_active_request_ignores_request_that_entered_cleanup(manager):
    manager._active_cancel_request_id = 42
    manager.cancel_request = Mock(side_effect=RuntimeError("already cleaning up"))

    assert manager.cancel_active_request() is False
    manager.cancel_request.assert_called_once_with(42)



def test_execute_inference_notifies_caller_of_its_request_id(manager):
    result = InferenceResult(
        text="mock answer",
        prompt_tokens=2,
        completion_tokens=2,
        finish_reason="stop",
    )
    request = SimpleNamespace(request_id=91)
    completed = SimpleNamespace(
        request_id=91,
        status=RequestStatus.COMPLETED,
        result=result,
    )
    manager.get_queue_status = Mock(return_value={"queued": 0, "running": 0})
    manager.submit_request = Mock(return_value=request)
    manager.execute_next = Mock(return_value=completed)
    on_request_started = Mock()

    returned = manager._execute_inference(
        "example",
        prompt="hello",
        on_request_started=on_request_started,
    )

    assert returned is result
    on_request_started.assert_called_once_with(91)
    manager.execute_next.assert_called_once_with(
        request_id=91,
        on_token=None,
        on_event=None,
        on_turn_event=None,
        on_turn_started=None,
    )


def test_request_started_callback_failure_does_not_interrupt_inference(manager):
    result = InferenceResult(
        text="mock answer",
        prompt_tokens=2,
        completion_tokens=2,
        finish_reason="stop",
    )
    request = SimpleNamespace(request_id=92)
    completed = SimpleNamespace(
        request_id=92,
        status=RequestStatus.COMPLETED,
        result=result,
    )
    manager.get_queue_status = Mock(return_value={"queued": 0, "running": 0})
    manager.submit_request = Mock(return_value=request)
    manager.execute_next = Mock(return_value=completed)

    def fail_callback(_request_id):
        raise RuntimeError("callback failed")

    returned = manager._execute_inference(
        "example",
        prompt="hello",
        on_request_started=fail_callback,
    )

    assert returned is result
    manager.execute_next.assert_called_once_with(
        request_id=92,
        on_token=None,
        on_event=None,
        on_turn_event=None,
        on_turn_started=None,
    )



def test_manager_refreshes_and_persists_worker_chat_capabilities(manager):
    backend = Mock()
    backend.get_chat_capabilities.return_value = {
        "supports_reasoning_channel": True,
        "supports_thinking_toggle": True,
        "supports_reasoning_budget": True,
    }

    manager._refresh_chat_capabilities("example", backend)

    manager.model_registry.set_chat_capabilities.assert_called_once_with(
        "example",
        {
            "supports_reasoning_channel": True,
            "supports_thinking_toggle": True,
            "supports_reasoning_budget": True,
        },
    )


def test_manager_ignores_unavailable_worker_chat_capabilities(manager):
    backend = Mock()
    backend.get_chat_capabilities.return_value = None

    manager._refresh_chat_capabilities("example", backend)

    manager.model_registry.set_chat_capabilities.assert_not_called()



def test_execute_next_passes_supported_thinking_mode_to_chat_backend(manager):
    request = InferenceRequest(
        request_id=41,
        model_name="example",
        prompt=None,
        messages=(("user", "Question"),),
        thinking=True,
    )
    manager.scheduler.next_request.return_value = request
    manager.scheduler.complete.return_value = SimpleNamespace(post_completion_action="sleep")
    manager.model_registry.get.return_value.chat_capabilities = {
        "supports_reasoning_channel": True,
        "supports_thinking_toggle": True,
        "supports_reasoning_budget": False,
    }

    manager.execute_next()

    call_kwargs = manager.lifecycle.backend.generate_messages.call_args.kwargs
    assert manager.lifecycle.backend.generate_messages.call_args.args == (
        [{"role": "user", "content": "Question"}],
    )
    assert {
        key: call_kwargs[key]
        for key in (
            "max_tokens", "temperature", "top_p", "stop", "timeout",
            "thinking", "reasoning_channel",
        )
    } == {
        "max_tokens": 512,
        "temperature": 0.7,
        "top_p": 0.95,
        "stop": None,
        "timeout": None,
        "thinking": True,
        "reasoning_channel": True,
    }
    assert callable(call_kwargs["on_event"])



def test_chat_stream_uses_one_content_callback_when_both_are_available(manager):
    request = InferenceRequest(
        request_id=53,
        model_name="example",
        prompt=None,
        messages=(("user", "Question"),),
    )
    manager.scheduler.next_request.return_value = request
    manager.scheduler.complete.return_value = SimpleNamespace(post_completion_action="sleep")
    manager.model_registry.get.return_value.chat_capabilities = {
        "supports_reasoning_channel": False,
        "supports_thinking_toggle": False,
        "supports_reasoning_budget": False,
    }
    manager.lifecycle.backend.get_chat_capabilities.return_value = None
    token_callback = Mock()
    event_callback = Mock()

    def generate_messages(messages, **kwargs):
        assert "on_token" not in kwargs
        kwargs["on_event"]("content", "answer")
        return InferenceResult(text="answer")

    manager.lifecycle.backend.generate_messages.side_effect = generate_messages

    manager.execute_next(on_token=token_callback, on_event=event_callback)

    token_callback.assert_not_called()
    event_callback.assert_called_once_with("content", "answer")
    result = manager.scheduler.complete.call_args.args[1]
    assert result.text == "answer"


def test_chat_stream_falls_back_to_token_callback_when_no_event_callback(manager):
    request = InferenceRequest(
        request_id=58,
        model_name="example",
        prompt=None,
        messages=(("user", "Question"),),
    )
    manager.scheduler.next_request.return_value = request
    manager.scheduler.complete.return_value = SimpleNamespace(post_completion_action="sleep")
    manager.model_registry.get.return_value.chat_capabilities = {
        "supports_reasoning_channel": False,
        "supports_thinking_toggle": False,
        "supports_reasoning_budget": False,
    }
    manager.lifecycle.backend.get_chat_capabilities.return_value = None
    token_callback = Mock()

    def generate_messages(messages, **kwargs):
        assert "on_token" not in kwargs
        kwargs["on_event"]("content", "answer")
        return InferenceResult(text="answer")

    manager.lifecycle.backend.generate_messages.side_effect = generate_messages

    manager.execute_next(on_token=token_callback)

    token_callback.assert_called_once_with("answer")


def test_cancelled_chat_request_retains_partial_reasoning_and_answer(manager):
    request = InferenceRequest(
        request_id=52,
        model_name="example",
        prompt=None,
        messages=(("user", "Question"),),
        thinking=True,
    )
    manager.scheduler.next_request.return_value = request
    manager.scheduler.complete.return_value = SimpleNamespace(post_completion_action="sleep")
    manager.scheduler.mark_cancelled.return_value = object()
    manager.model_registry.get.return_value.chat_capabilities = {
        "supports_reasoning_channel": True,
        "supports_thinking_toggle": True,
        "supports_reasoning_budget": False,
    }
    manager.scheduler.is_cancel_requested.side_effect = [False, False, True]

    def generate_messages(messages, **kwargs):
        kwargs["on_event"]("thinking", "partial thought")
        kwargs["on_event"]("content", "partial answer")
        return InferenceResult(text="partial answer", reasoning_text="partial thought")

    manager.lifecycle.backend.generate_messages.side_effect = generate_messages

    manager.execute_next(on_event=lambda channel, text: None)

    args, kwargs = manager.scheduler.mark_cancelled.call_args
    assert args == (52,)
    assert kwargs["result"].text == "partial answer"
    assert kwargs["result"].reasoning_text == "partial thought"



def test_non_streaming_cancelled_chat_retains_partial_reasoning(manager):
    request = InferenceRequest(
        request_id=56,
        model_name="example",
        prompt=None,
        messages=(("user", "Question"),),
        thinking=True,
    )
    manager.scheduler.next_request.return_value = request
    manager.scheduler.mark_cancelled.return_value = object()
    manager.model_registry.get.return_value.chat_capabilities = {
        "supports_reasoning_channel": True,
        "supports_thinking_toggle": True,
        "supports_reasoning_budget": False,
    }
    manager.scheduler.is_cancel_requested.side_effect = [False, False]

    def cancel_after_partial_reasoning(messages, **kwargs):
        # The API caller supplied no streaming callback. The manager still
        # captures the worker's internal reasoning events for cancellation.
        kwargs["on_event"]("thinking", "partial non-streaming thought")
        raise InferenceCancelledError("Inference request was cancelled.")

    manager.lifecycle.backend.generate_messages.side_effect = (
        cancel_after_partial_reasoning
    )

    manager.execute_next()

    call_kwargs = manager.lifecycle.backend.generate_messages.call_args.kwargs
    assert callable(call_kwargs["on_event"])
    manager.scheduler.mark_cancelled.assert_called_once()
    partial = manager.scheduler.mark_cancelled.call_args.kwargs["result"]
    assert partial.text == ""
    assert partial.reasoning_text == "partial non-streaming thought"


def test_streamed_chat_request_persists_emitted_text_when_final_result_is_empty(manager):
    request = InferenceRequest(
        request_id=54,
        model_name="example",
        prompt=None,
        messages=(("user", "Question"),),
    )
    manager.scheduler.next_request.return_value = request
    manager.scheduler.complete.return_value = SimpleNamespace(post_completion_action="sleep")
    manager.model_registry.get.return_value.chat_capabilities = {
        "supports_reasoning_channel": False,
        "supports_thinking_toggle": False,
        "supports_reasoning_budget": False,
    }
    manager.lifecycle.backend.get_chat_capabilities.return_value = None

    def generate_messages(messages, **kwargs):
        kwargs["on_event"]("content", "streamed answer")
        return InferenceResult(text="")

    manager.lifecycle.backend.generate_messages.side_effect = generate_messages

    manager.execute_next(on_event=lambda channel, text: None)

    result = manager.scheduler.complete.call_args.args[1]
    assert result.text == "streamed answer"
    assert result.reasoning_text == ""


def test_streamed_completion_persists_emitted_text_when_final_result_is_empty(manager):
    request = InferenceRequest(
        request_id=55,
        model_name="example",
        prompt="Question",
    )
    manager.scheduler.next_request.return_value = request
    manager.scheduler.complete.return_value = SimpleNamespace(post_completion_action="sleep")
    manager.lifecycle.backend.get_chat_capabilities.return_value = None

    def generate(prompt, **kwargs):
        kwargs["on_token"]("streamed ")
        kwargs["on_token"]("answer")
        return InferenceResult(text="")

    manager.lifecycle.backend.generate.side_effect = generate

    manager.execute_next(on_token=lambda text: None)

    result = manager.scheduler.complete.call_args.args[1]
    assert result.text == "streamed answer"


def test_known_unsupported_thinking_mode_is_rejected_before_model_load(manager):
    request = InferenceRequest(
        request_id=61,
        model_name="example",
        prompt=None,
        messages=(("user", "Question"),),
        thinking=True,
    )
    manager.scheduler.next_request.return_value = request
    manager.scheduler.fail.return_value = object()
    manager.model_registry.get.return_value.chat_capabilities = {
        "supports_reasoning_channel": True,
        "supports_thinking_toggle": False,
        "supports_reasoning_budget": False,
    }

    manager.execute_next()

    manager.lifecycle.prepare_model_for_inference.assert_not_called()
    manager.lifecycle.abort_model.assert_not_called()
    assert manager.scheduler.fail.call_args.kwargs["failure_phase"] == "preparing"


def test_newly_discovered_unsupported_toggle_sleeps_healthy_worker(manager):
    request = InferenceRequest(
        request_id=62,
        model_name="example",
        prompt=None,
        messages=(("user", "Question"),),
        thinking=True,
    )
    manager.scheduler.next_request.return_value = request
    manager.scheduler.fail.return_value = object()
    manager.model_registry.get.side_effect = [
        SimpleNamespace(chat_capabilities=None),
        SimpleNamespace(chat_capabilities={
            "supports_reasoning_channel": True,
            "supports_thinking_toggle": False,
            "supports_reasoning_budget": False,
        }),
    ]
    manager.lifecycle.backend.get_tool_capabilities.return_value = None
    manager.lifecycle.backend.get_chat_capabilities.return_value = {
        "supports_reasoning_channel": True,
        "supports_thinking_toggle": False,
        "supports_reasoning_budget": False,
    }

    manager.execute_next()

    manager.lifecycle.prepare_model_for_inference.assert_called_once()
    manager.lifecycle.sleep_model.assert_called_once_with("example")
    manager.lifecycle.abort_model.assert_not_called()
    manager.lifecycle.backend.generate_messages.assert_not_called()
    assert manager.scheduler.fail.call_args.kwargs["failure_phase"] == "preparing"



def test_retry_request_preserves_thinking_mode(manager):
    request = InferenceRequest(
        request_id=71,
        model_name="example",
        prompt=None,
        messages=(("user", "Question"),),
        thinking=True,
        status=RequestStatus.CANCELLED,
    )
    manager.scheduler.get_request.return_value = request
    retried = InferenceRequest(
        request_id=72,
        model_name="example",
        prompt=None,
        messages=(("user", "Question"),),
        thinking=True,
    )
    manager.submit_request = Mock(return_value=retried)

    result = manager.retry_request(71)

    assert result is retried
    assert manager.submit_request.call_args.kwargs["thinking"] is True



def test_cancelled_mid_thinking_retains_reasoning_without_final_answer(manager):
    request = InferenceRequest(
        request_id=53,
        model_name="example",
        prompt=None,
        messages=(("user", "Question"),),
        thinking=True,
    )
    manager.scheduler.next_request.return_value = request
    manager.scheduler.mark_cancelled.return_value = object()
    manager.model_registry.get.return_value.chat_capabilities = {
        "supports_reasoning_channel": True,
        "supports_thinking_toggle": True,
        "supports_reasoning_budget": False,
    }
    manager.scheduler.is_cancel_requested.side_effect = [False, False, True]

    def generate_messages(messages, **kwargs):
        kwargs["on_event"]("thinking", "reasoning interrupted before answer")
        return InferenceResult(
            text="",
            reasoning_text="reasoning interrupted before answer",
        )

    manager.lifecycle.backend.generate_messages.side_effect = generate_messages
    manager.execute_next(on_event=lambda channel, text: None)

    partial = manager.scheduler.mark_cancelled.call_args.kwargs["result"]
    assert partial.text == ""
    assert partial.reasoning_text == "reasoning interrupted before answer"



def test_startup_selected_models_are_initialized_then_slept_in_registry_order(manager):
    manager.config.max_retained_sleeping_workers = 2
    manager.model_registry.models = {
        "alpha": SimpleNamespace(startup_initialize=True, startup_initialization_options={}),
        "beta": SimpleNamespace(startup_initialize=True, startup_initialization_options={}),
    }
    events = []
    manager.load_model = Mock(side_effect=lambda name, progress_callback=None: events.append(("load", name)))
    manager.sleep_model = Mock(side_effect=lambda name: events.append(("sleep", name)) or True)
    manager._startup_initialization_status = {}
    manager.lifecycle.active_model = None

    manager._initialize_startup_models()

    manager.lifecycle.restore_active_model_selection.assert_called_once_with(None)
    assert events == [("load", "alpha"), ("sleep", "alpha"), ("load", "beta"), ("sleep", "beta")]
    assert manager._startup_initialization_status["alpha"]["status"] == "ready"
    assert manager._startup_initialization_status["beta"]["status"] == "ready"




def test_startup_initialization_uses_saved_per_model_load_options(manager):
    manager.config.max_retained_sleeping_workers = 1
    manager.model_registry.models = {
        "alpha": SimpleNamespace(
            startup_initialize=True,
            startup_initialization_options={
                "gpu": 0.65,
                "context_size": 4096,
                "parallel_requests": 2,
            },
        ),
    }
    manager.load_model = Mock()
    manager.sleep_model = Mock(return_value=True)
    manager._startup_initialization_status = {}

    manager._initialize_startup_models()

    manager.load_model.assert_called_once()
    assert manager.load_model.call_args.args == ("alpha",)
    assert manager.load_model.call_args.kwargs["gpu"] == 0.65
    assert manager.load_model.call_args.kwargs["context_size"] == 4096
    assert manager.load_model.call_args.kwargs["parallel_requests"] == 2
    assert callable(manager.load_model.call_args.kwargs["progress_callback"])

def test_startup_initialization_failure_is_recorded_and_does_not_block_next_model(manager):
    manager.config.max_retained_sleeping_workers = 2
    manager.model_registry.models = {
        "alpha": SimpleNamespace(startup_initialize=True),
        "beta": SimpleNamespace(startup_initialize=True),
    }
    manager.load_model = Mock(side_effect=[RuntimeError("startup load failed"), None])
    manager.sleep_model = Mock(return_value=True)
    manager._startup_initialization_status = {}

    manager._initialize_startup_models()

    assert manager._startup_initialization_status["alpha"]["status"] == "failed"
    assert "startup load failed" in manager._startup_initialization_status["alpha"]["message"]
    assert manager._startup_initialization_status["beta"]["status"] == "ready"
    manager.sleep_model.assert_called_once_with("beta")


def test_startup_initialization_respects_retained_worker_limit(manager):
    manager.config.max_retained_sleeping_workers = 1
    manager.model_registry.models = {
        "alpha": SimpleNamespace(startup_initialize=True),
        "beta": SimpleNamespace(startup_initialize=True),
    }
    manager.load_model = Mock()
    manager.sleep_model = Mock(return_value=True)
    manager._startup_initialization_status = {}

    manager._initialize_startup_models()

    manager.load_model.assert_called_once()
    assert manager.load_model.call_args.args == ("alpha",)
    assert callable(manager.load_model.call_args.kwargs["progress_callback"])
    assert manager._startup_initialization_status["alpha"]["status"] == "ready"
    assert manager._startup_initialization_status["beta"]["status"] == "skipped"
    assert manager._startup_initialization_status["beta"]["stage"] == "retention_limit"


def test_model_startup_initialization_preference_updates_registry(manager):
    manager.model_registry.set_startup_initialization.return_value = SimpleNamespace(
        startup_initialize=True,
        startup_initialization_options={"gpu": "off", "context_size": 4096},
    )
    manager._startup_initialization_status = {}

    result = manager.set_model_startup_initialization("example", True)

    manager.model_registry.set_startup_initialization.assert_called_once_with(
        "example", True, None
    )
    assert result["startup_initialize"] is True
    assert result["startup_initialization_options"] == {
        "gpu": "off", "context_size": 4096,
    }
    assert result["startup_initialization_status"]["status"] == "scheduled"



def test_model_startup_initialization_persists_advanced_options(manager):
    manager.config = VRAMdConfig()
    options = {
        "gpu": 0.65,
        "context_size": 4096,
        "parallel_requests": 2,
    }
    manager.model_registry.set_startup_initialization.return_value = SimpleNamespace(
        startup_initialize=True,
        startup_initialization_options=options,
    )
    manager._startup_initialization_status = {}

    result = manager.set_model_startup_initialization("example", True, options)

    manager.model_registry.set_startup_initialization.assert_called_once_with(
        "example", True, options
    )
    assert result["startup_initialization_options"] == options



def test_startup_retention_limit_counts_only_successful_models(manager):
    manager.config.max_retained_sleeping_workers = 2
    manager.model_registry.models = {
        "alpha": SimpleNamespace(startup_initialize=True),
        "beta": SimpleNamespace(startup_initialize=True),
        "gamma": SimpleNamespace(startup_initialize=True),
    }
    manager.load_model = Mock(side_effect=[RuntimeError("alpha failed"), None, None])
    manager.sleep_model = Mock(return_value=True)
    manager._startup_initialization_status = {}

    manager._initialize_startup_models()

    assert manager._startup_initialization_status["alpha"]["status"] == "failed"
    assert manager._startup_initialization_status["beta"]["status"] == "ready"
    assert manager._startup_initialization_status["gamma"]["status"] == "ready"
    assert manager.load_model.call_count == 3
    assert manager.sleep_model.call_count == 2



def test_manager_start_runs_startup_initialization_after_manager_is_running(manager):
    manager.state = ManagerState.STOPPED
    manager.components = {}
    manager._started_components = []
    manager.last_error = None
    manager._prepare_startup_model_state = Mock()
    observed_states = []

    def initialize_startup_models():
        observed_states.append(manager.state)

    manager._initialize_startup_models = Mock(side_effect=initialize_startup_models)

    manager.start()

    manager._prepare_startup_model_state.assert_called_once_with()
    manager._initialize_startup_models.assert_called_once_with()
    assert observed_states == [ManagerState.RUNNING]
    assert manager.state == ManagerState.RUNNING


def test_explicit_manager_sleep_coordinates_lifecycle_without_scheduler_policy(manager):
    manager._resolve_model = Mock(return_value="example")
    manager.lifecycle.sleep_model.return_value = True

    result = manager.sleep_model("example")

    assert result is True
    manager._resolve_model.assert_called_once_with("example")
    manager.lifecycle.sleep_model.assert_called_once_with("example")
    manager.scheduler.should_sleep_model.assert_not_called()
    manager.scheduler.dispatch_next.assert_not_called()


def test_explicit_manager_wake_uses_model_admission_without_scheduler_policy(manager):
    backend = object()
    manager._resolve_model = Mock(return_value="example")
    manager._refresh_chat_capabilities = Mock()
    manager._refresh_tool_capabilities = Mock()
    manager.lifecycle.load_model.return_value = backend

    result = manager.load_model("example")

    assert result == "example"
    manager._resolve_model.assert_called_once_with("example")
    manager.lifecycle.sleep_active_model_for_switch.assert_called_once_with("example")
    manager.lifecycle.load_model.assert_called_once_with(
        name="example",
        budget=manager.get_resource_budget.return_value,
        gpu=None,
        force=False,
    )
    manager._refresh_chat_capabilities.assert_called_once_with("example", backend)
    manager._refresh_tool_capabilities.assert_called_once_with("example", backend)
    manager.scheduler.should_sleep_model.assert_not_called()
    manager.scheduler.dispatch_next.assert_not_called()
