"""Mock-only concurrency tests for manager request/lifecycle coordination."""

import threading

import pytest
from types import SimpleNamespace

from vramd.core.config import VRAMdConfig
from vramd.core.manager import ManagerState, VRAMdManager
from vramd.core.scheduler import InferenceScheduler, RequestStatus
from vramd.inference.base import InferenceCancelledError, InferenceResult


class _ParallelBackend:
    def __init__(self):
        self.barrier = threading.Barrier(2)
        self.release_generation = threading.Event()
        self.entered_parallel = threading.Event()
        self.hold_call_number = None
        self.hold_entered = threading.Event()
        self.release_hold = threading.Event()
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
            if self.hold_call_number == call_number:
                self.hold_entered.set()
                assert self.release_hold.wait(timeout=3)
            elif call_number <= 2:
                self.barrier.wait(timeout=3)
                assert self.release_generation.wait(timeout=3)
            return InferenceResult(text=prompt)
        finally:
            with self.lock:
                self.active -= 1

    def generate_messages(self, messages, **options):
        self.chat_options = options
        return InferenceResult(text="chat answer")



class _ParallelLifecycle:
    def __init__(self, backend):
        self._backend = backend
        self.active_model = None
        self.sleeping = False
        self.prepare_calls = 0
        self.sleep_calls = 0
        self.sleep_wrapper_calls = 0
        self.abort_calls = []
        self.retained_limit_enforcement_calls = 0
        self.model_gpu_policies = {}
        self.model_context_sizes = {}
        self.worker = SimpleNamespace(
            is_asleep=False,
            is_running=True,
            is_quarantined=False,
            sleep_model=self._sleep_worker,
            run_model_turn=lambda payload, **options: self._backend.run_model_turn(
                payload, **options
            ),
            submit_tool_result=lambda payload: self._backend.submit_tool_result(
                payload
            ),
        )

    def _sleep_worker(self):
        self.sleep_calls += 1
        self.sleeping = True
        self.worker.is_asleep = True

    def get_worker_for_model(self, name, *, create=True):
        if name != self.active_model:
            return None
        return self.worker

    def sleep_model(self, name):
        assert name == self.active_model
        self.sleep_wrapper_calls += 1
        self.worker.sleep_model()
        return True

    @property
    def backend(self):
        return self._backend if self.active_model is not None else None

    def get_model_state(self, name):
        if name != self.active_model:
            return "registered"
        return "sleeping" if self.sleeping else "running"

    def get_model_gpu_policy(self, name):
        return self.model_gpu_policies.get(name)

    def get_model_context_size(self, name):
        return self.model_context_sizes.get(name)

    def sleep_active_model_for_switch(self, _name):
        return None

    def prepare_model_for_inference(self, *, name, **_options):
        self.prepare_calls += 1
        self.active_model = name
        self.sleeping = False
        self.worker.is_asleep = False
        return self._backend

    def _enforce_retained_worker_limit(self):
        self.retained_limit_enforcement_calls += 1
        return []

    def abort_model(self, name, reason):
        assert name == self.active_model
        self.abort_calls.append((name, reason))
        self.active_model = None
        self.sleeping = False


def _manager_for_parallel_test():
    config = VRAMdConfig(worker_max_parallel_requests=2)
    backend = _ParallelBackend()
    lifecycle = _ParallelLifecycle(backend)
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
    manager._tool_call_observed_models = set()
    manager.scheduler = InferenceScheduler(config)
    manager.lifecycle = lifecycle
    manager.model_registry = SimpleNamespace(
        get=lambda _name: SimpleNamespace(chat_capabilities=None)
    )
    manager.get_resource_budget = lambda: object()
    manager._refresh_chat_capabilities = lambda *_args: None
    return manager, lifecycle, backend


def test_native_turn_dispatch_uses_worker_replaced_during_model_preparation():
    manager, lifecycle, backend = _manager_for_parallel_test()
    manager.model_registry = SimpleNamespace(
        get=lambda _name: SimpleNamespace(chat_capabilities={
            "supports_reasoning_budget": True,
        })
    )
    dispatches = []
    prepared = {"value": False}

    def make_worker(label):
        worker = SimpleNamespace(
            is_asleep=False,
            is_running=True,
            is_quarantined=False,
            run_model_turn=lambda payload, **_options: (
                dispatches.append((label, payload))
                or {
                    "turn_id": payload["turn_id"],
                    "status": "completed",
                    "message": {
                        "role": "assistant",
                        "content": label,
                    }
                }
            ),
            submit_tool_result=lambda _payload: {"accepted": True},
        )

        def sleep():
            worker.is_asleep = True

        worker.sleep_model = sleep
        return worker

    stale_worker = make_worker("stale")
    replacement_worker = make_worker("replacement")
    lifecycle.worker = stale_worker

    def resolve_worker(name, *, create=True):
        assert name == "alpha"
        return replacement_worker if prepared["value"] else stale_worker

    def prepare_model(*, name, **_options):
        lifecycle.prepare_calls += 1
        lifecycle.active_model = name
        lifecycle.sleeping = False
        lifecycle.worker = replacement_worker
        prepared["value"] = True
        return backend

    lifecycle.get_worker_for_model = resolve_worker
    lifecycle.prepare_model_for_inference = prepare_model
    manager._refresh_tool_capabilities = lambda *_args: None

    request = manager.submit_request(
        model_name="alpha",
        messages=[{"role": "user", "content": "Use the available Tool."}],
        native_model_turn=True,
    )

    completed = manager.dispatch_next()

    assert completed.request_id == request.request_id
    assert completed.status == RequestStatus.COMPLETED
    assert dispatches == [(
        "replacement",
        {
            "turn_id": request.turn_id,
            "messages": [{"role": "user", "content": "Use the available Tool."}],
            "tools": [],
            "generation": {
                "max_tokens": request.max_tokens,
                "temperature": request.temperature,
                "top_p": request.top_p,
                "top_k": request.top_k,
                "reasoning_budget_tokens": request.reasoning_budget_tokens,
            },
        },
    )]
    assert stale_worker.is_asleep is False
    assert replacement_worker.is_asleep is True


def test_manager_dispatch_next_uses_scheduler_dispatch_handoff():
    manager, _lifecycle, backend = _manager_for_parallel_test()
    backend.barrier = threading.Barrier(1)
    backend.release_generation.set()
    request = manager.submit_request(model_name="alpha", prompt="scheduler dispatch")

    original_dispatch = manager.scheduler.dispatch_next
    dispatched = []

    def observe_dispatch(dispatcher, request_id=None, **options):
        def capture(claimed, selected_worker=None):
            dispatched.append((claimed.request_id, claimed.status))
            return dispatcher(claimed, selected_worker)
        return original_dispatch(capture, request_id=request_id, **options)

    manager.scheduler.dispatch_next = observe_dispatch
    completed = manager.dispatch_next()

    assert completed.request_id == request.request_id
    assert completed.status == RequestStatus.COMPLETED
    assert dispatched == [(request.request_id, RequestStatus.RUNNING)]


def test_non_native_inference_uses_scheduler_sleep_directive_and_worker_operation():
    manager, lifecycle, backend = _manager_for_parallel_test()
    backend.barrier = threading.Barrier(1)
    backend.release_generation.set()
    request = manager.submit_request(model_name="alpha", prompt="ordinary inference")

    completed = manager.execute_next(request_id=request.request_id)

    assert completed.status == RequestStatus.COMPLETED
    assert completed.post_completion_action == "sleep"
    assert lifecycle.sleep_calls == 1
    assert lifecycle.sleep_wrapper_calls == 0
    assert lifecycle.worker.is_asleep is True
    assert manager._active_inference_count == 0
    assert manager._active_inference_model is None


def test_non_native_worker_stays_awake_for_queued_same_model_request():
    manager, lifecycle, backend = _manager_for_parallel_test()
    backend.barrier = threading.Barrier(1)
    backend.release_generation.set()
    first = manager.submit_request(model_name="alpha", prompt="first ordinary turn")
    second = manager.submit_request(model_name="alpha", prompt="second ordinary turn")

    first_result = manager.execute_next(request_id=first.request_id)

    assert first_result.status == RequestStatus.COMPLETED
    assert first_result.post_completion_action == "dispatch_next"
    assert lifecycle.sleep_calls == 0
    assert manager._active_inference_model == "alpha"

    second_result = manager.execute_next(request_id=second.request_id)

    assert second_result.status == RequestStatus.COMPLETED
    assert second_result.post_completion_action == "sleep"
    assert lifecycle.sleep_calls == 1
    assert lifecycle.worker.is_asleep is True
    assert manager._active_inference_model is None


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



def test_manager_forwards_scheduler_owned_tool_definitions_to_chat_backend():
    manager, _lifecycle, backend = _manager_for_parallel_test()
    tools = [{
        "type": "function",
        "function": {
            "name": "tool_opaque123",
            "description": "A request-scoped test Tool.",
            "parameters": {
                "type": "object",
                "properties": {"value": {"type": "string"}},
                "required": ["value"],
                "additionalProperties": False,
            },
        },
    }]
    request = manager.submit_request(
        model_name="alpha",
        messages=[{"role": "user", "content": "Use the available Tool."}],
        tools=tools,
    )

    completed = manager.execute_next()

    assert completed.request_id == request.request_id
    assert list(backend.chat_options["tools"]) == tools
    # The backend receives a detached request snapshot, not mutable scheduler state.
    backend.chat_options["tools"][0]["function"]["description"] = "backend mutation"
    assert manager.scheduler.get_request(request.request_id).tools[0]["function"]["description"] == (
        "A request-scoped test Tool."
    )


def test_manager_does_not_add_tool_options_to_ordinary_chat():
    manager, _lifecycle, backend = _manager_for_parallel_test()
    request = manager.submit_request(
        model_name="alpha",
        messages=[{"role": "user", "content": "Ordinary chat."}],
    )

    completed = manager.execute_next()

    assert completed.request_id == request.request_id
    assert "tools" not in backend.chat_options


@pytest.mark.parametrize("budget_supported", [True, False])
def test_manager_only_forwards_reasoning_budget_when_template_supports_it(budget_supported):
    manager, _lifecycle, backend = _manager_for_parallel_test()
    manager.model_registry = SimpleNamespace(
        get=lambda _name: SimpleNamespace(chat_capabilities={
            "supports_reasoning_channel": True,
            "supports_thinking_toggle": True,
            "supports_reasoning_budget": budget_supported,
        })
    )
    request = manager.submit_request(
        model_name="alpha",
        messages=[{"role": "user", "content": "Question"}],
        max_tokens=512,
        thinking=True,
    )

    result = manager.execute_next()

    assert result.request_id == request.request_id
    assert result.result.text == "chat answer"
    assert backend.chat_options["reasoning_channel"] is True
    if budget_supported:
        assert backend.chat_options["reasoning_budget_tokens"] == 256
    else:
        assert "reasoning_budget_tokens" not in backend.chat_options


def test_synchronous_run_reserves_its_request_from_api_queue_consumers():
    manager, _lifecycle, backend = _manager_for_parallel_test()
    backend.hold_call_number = 1
    results = []
    errors = []

    def run_sync():
        try:
            results.append(manager._execute_inference("alpha", "synchronous"))
        except Exception as exc:
            errors.append(exc)

    thread = threading.Thread(target=run_sync)
    thread.start()
    assert backend.hold_entered.wait(timeout=3)

    queued = manager.submit_request(model_name="alpha", prompt="queued behind run")
    # A queue consumer must not steal the synchronous request or run beside it.
    assert manager.execute_next() is None

    backend.release_hold.set()
    thread.join(timeout=5)
    assert not thread.is_alive()
    assert not errors
    assert len(results) == 1
    assert results[0].text == "synchronous"
    assert manager._synchronous_execution is False
    assert manager.scheduler.cancel_if_queued(queued.request_id) is True



def test_manager_runs_image_inference_without_a_p4_profile():
    manager, lifecycle, backend = _manager_for_parallel_test()
    request = manager.submit_request(
        model_name="alpha",
        messages=[{
            "role": "user",
            "content": [{
                "type": "image_file",
                "path": "/tmp/unread-image.jpg",
                "mime_type": "image/jpeg",
                "size_bytes": 128,
                "sha256": "a" * 64,
                "width": 1,
                "height": 1,
            }],
        }],
    )

    completed = manager.execute_next()

    assert completed.request_id == request.request_id
    assert completed.status == RequestStatus.COMPLETED
    assert completed.result.text == "chat answer"
    assert lifecycle.prepare_calls == 1
    assert lifecycle.active_model == "alpha"
    assert backend.chat_options
    assert manager._active_inference_count == 0
    assert manager._active_inference_model is None
    assert manager._active_model_abort_reason is None


def test_failed_inference_sleeps_healthy_worker_after_scheduler_terminalizes_failure():
    manager, lifecycle, backend = _manager_for_parallel_test()
    backend.generate = lambda _prompt, **_options: (_ for _ in ()).throw(
        RuntimeError("inference failed")
    )
    request = manager.submit_request(model_name="alpha", prompt="fail")

    failed = manager.execute_next(request_id=request.request_id)

    assert failed.status == RequestStatus.FAILED
    assert lifecycle.sleep_calls == 1
    assert lifecycle.abort_calls == []
    assert lifecycle.active_model == "alpha"
    assert lifecycle.worker.is_asleep is True
    assert manager._active_inference_count == 0
    assert manager._active_inference_model is None


def test_failed_inference_tears_down_unhealthy_worker_after_drain():
    manager, lifecycle, backend = _manager_for_parallel_test()

    def fail_and_mark_worker_unhealthy(_prompt, **_options):
        lifecycle.worker.is_running = False
        raise RuntimeError("worker stopped unexpectedly")

    backend.generate = fail_and_mark_worker_unhealthy
    request = manager.submit_request(model_name="alpha", prompt="fail")

    failed = manager.execute_next(request_id=request.request_id)

    assert failed.status == RequestStatus.FAILED
    assert lifecycle.sleep_calls == 0
    assert len(lifecycle.abort_calls) == 1
    assert lifecycle.abort_calls[0][0] == "alpha"
    assert lifecycle.active_model is None


def test_failed_inference_uses_existing_teardown_when_worker_sleep_fails():
    manager, lifecycle, backend = _manager_for_parallel_test()

    def fail_sleep():
        raise RuntimeError("Worker rejected Sleep")

    lifecycle.worker.sleep_model = fail_sleep
    backend.generate = lambda _prompt, **_options: (_ for _ in ()).throw(
        RuntimeError("inference failed")
    )
    request = manager.submit_request(model_name="alpha", prompt="fail")

    failed = manager.execute_next(request_id=request.request_id)

    assert failed.status == RequestStatus.FAILED
    assert len(lifecycle.abort_calls) == 1
    assert lifecycle.abort_calls[0][0] == "alpha"
    assert lifecycle.active_model is None


def test_failed_parallel_request_waits_for_sibling_before_sleeping_healthy_worker():
    manager, lifecycle, backend = _manager_for_parallel_test()
    first = manager.submit_request(model_name="alpha", prompt="fail")
    second = manager.submit_request(model_name="alpha", prompt="sibling")
    results = []
    errors = []

    def generate(prompt, **_options):
        with backend.lock:
            backend.active += 1
            backend.total_calls += 1
            backend.max_active = max(backend.max_active, backend.active)
            if backend.active == 2:
                backend.entered_parallel.set()
        try:
            backend.barrier.wait(timeout=3)
            assert backend.release_generation.wait(timeout=3)
            if prompt == "fail":
                raise RuntimeError("one parallel request failed")
            return InferenceResult(text=prompt)
        finally:
            with backend.lock:
                backend.active -= 1

    backend.generate = generate

    def execute():
        try:
            results.append(manager.execute_next())
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=execute) for _ in range(2)]
    for thread in threads:
        thread.start()
    assert backend.entered_parallel.wait(timeout=3)
    assert lifecycle.sleep_calls == 0
    assert lifecycle.abort_calls == []

    backend.release_generation.set()
    for thread in threads:
        thread.join(timeout=5)

    assert all(not thread.is_alive() for thread in threads)
    assert not errors
    assert {item.request_id for item in results} == {first.request_id, second.request_id}
    assert {item.status for item in results} == {
        RequestStatus.FAILED,
        RequestStatus.COMPLETED,
    }
    assert lifecycle.sleep_calls == 1
    assert lifecycle.abort_calls == []
    assert lifecycle.worker.is_asleep is True
    assert manager._active_inference_count == 0
    assert manager._active_inference_model is None


def test_keyboard_interrupt_terminalizes_request_after_worker_cleanup():
    manager, lifecycle, backend = _manager_for_parallel_test()
    request = manager.submit_request(model_name="alpha", prompt="interrupt me")
    cancel_calls = []
    backend.cancel_active = lambda: cancel_calls.append(True) or True

    def interrupt(_prompt, **_options):
        raise KeyboardInterrupt

    backend.generate = interrupt

    with pytest.raises(KeyboardInterrupt):
        manager.execute_next(request_id=request.request_id)

    completed = manager.get_request(request.request_id)
    assert completed.status == RequestStatus.CANCELLED
    assert cancel_calls == [True]
    assert lifecycle.sleep_calls == 1
    assert lifecycle.active_model == "alpha"
    assert manager._active_inference_count == 0
    assert manager._active_inference_model is None
    assert manager._inference_transition is False



def test_releasing_tool_turn_lease_cannot_sleep_worker_while_request_is_running():
    manager, lifecycle, backend = _manager_for_parallel_test()
    backend.hold_call_number = 1
    manager.acquire_model_turn_lease("alpha")
    request = manager.submit_request(model_name="alpha", prompt="approval continuation")

    results = []
    errors = []

    def execute():
        try:
            results.append(manager.execute_next(request_id=request.request_id))
        except Exception as exc:
            errors.append(exc)

    thread = threading.Thread(target=execute)
    thread.start()
    assert backend.hold_entered.wait(timeout=3)

    # Lease release is not permission to Sleep while the Scheduler still
    # considers the logical inference request active.
    manager.release_model_turn_lease("alpha")
    assert lifecycle.sleep_calls == 0
    assert manager.scheduler.get_request(request.request_id).status == RequestStatus.RUNNING

    backend.release_hold.set()
    thread.join(timeout=5)

    assert not thread.is_alive()
    assert not errors
    assert len(results) == 1
    assert results[0].status == RequestStatus.COMPLETED
    assert lifecycle.sleep_calls == 1
    assert lifecycle.worker.is_asleep is True


def test_model_turn_lease_keeps_worker_awake_between_tool_rounds(caplog):
    manager, lifecycle, backend = _manager_for_parallel_test()
    # This is a single-request lifecycle test, not the parallel barrier test.
    backend.barrier = threading.Barrier(1)
    backend.release_generation.set()
    manager.acquire_model_turn_lease("alpha")
    request = manager.submit_request(model_name="alpha", prompt="initial Tool call")

    completed = manager.execute_next()

    assert completed.request_id == request.request_id
    assert lifecycle.active_model == "alpha"
    assert lifecycle.sleep_calls == 0
    assert manager.execute_next() is None
    assert lifecycle.sleep_calls == 0
    assert manager._model_turn_leases == {"alpha": 1}

    manager.release_model_turn_lease("alpha")

    assert lifecycle.sleep_calls == 1
    assert lifecycle.sleep_wrapper_calls == 0
    assert lifecycle.sleeping is True
    assert lifecycle.retained_limit_enforcement_calls == 1
    assert manager._active_inference_model is None
    assert "Could not sleep model alpha after its Tool turn lease ended" not in caplog.text



def test_failed_inference_keeps_model_identity_until_tool_lease_release():
    manager, lifecycle, backend = _manager_for_parallel_test()
    backend.barrier = threading.Barrier(1)
    backend.release_generation.set()

    def fail_generation(*_args, **_kwargs):
        raise RuntimeError("request exceeds the available context size")

    backend.generate = fail_generation
    manager.acquire_model_turn_lease("alpha")
    request = manager.submit_request(model_name="alpha", prompt="second Tool round")

    failed = manager.execute_next(request_id=request.request_id)

    assert failed.status == RequestStatus.FAILED
    assert lifecycle.sleep_calls == 0
    assert manager._active_inference_model == "alpha"
    assert manager._model_turn_leases == {"alpha": 1}

    manager.release_model_turn_lease("alpha")

    assert lifecycle.sleep_calls == 1
    assert lifecycle.worker.is_asleep is True
    assert manager._active_inference_model is None
    assert manager._model_turn_leases == {}



def test_manager_relays_typed_native_turn_events_to_separate_consumer():
    manager, _lifecycle, backend = _manager_for_parallel_test()
    received_events = []

    def run_model_turn(payload, *, on_event, request_tag=None):
        on_event({
            "type": "tool_call",
            "turn_id": payload["turn_id"],
            "sequence": 1,
            "tool_call_id": "call-1",
            "name": "lookup",
            "arguments": {"query": "weather"},
        })
        return {
            "turn_id": payload["turn_id"],
            "status": "completed",
            "message": {"role": "assistant", "content": "Done."},
        }

    backend.run_model_turn = run_model_turn
    request = manager.submit_request(
        model_name="alpha",
        messages=[{"role": "user", "content": "Check weather."}],
        native_model_turn=True,
    )

    delivered_results = []
    backend.submit_tool_result = lambda payload: delivered_results.append(payload) or {"accepted": True}
    registered_turns = []

    completed = manager.execute_next(
        request_id=request.request_id,
        on_turn_event=lambda event: received_events.append(event),
        on_turn_started=lambda turn_id, submit: registered_turns.append((turn_id, submit)),
    )

    assert completed.status == RequestStatus.COMPLETED
    assert len(registered_turns) == 1
    assert registered_turns[0][0] == request.turn_id
    registered_turns[0][1]({"turn_id": request.turn_id, "tool_call_id": "call-1", "status": "completed", "content": "{}"})
    assert delivered_results == [{"turn_id": request.turn_id, "tool_call_id": "call-1", "status": "completed", "content": "{}"}]
    assert len(received_events) == 1
    assert received_events[0]["type"] == "tool_call"
    assert received_events[0]["turn_id"] == request.turn_id
    assert received_events[0]["tool_call_id"] == "call-1"


def test_manager_dispatches_native_model_turn_through_queued_worker_path():
    manager, lifecycle, backend = _manager_for_parallel_test()
    manager.model_registry = SimpleNamespace(
        get=lambda _name: SimpleNamespace(chat_capabilities={
            "supports_reasoning_channel": True,
            "supports_reasoning_budget": True,
        })
    )
    received = {}

    def run_model_turn(payload, *, on_event, request_tag=None):
        received["payload"] = payload
        received["request_tag"] = request_tag
        payload["context_source"]["messages"][0]["fingerprint"] = "b" * 64
        on_event({"type": "status", "turn_id": payload["turn_id"], "status": "inference"})
        on_event({"type": "reasoning_delta", "turn_id": payload["turn_id"], "text": "thinking "})
        on_event({"type": "text_delta", "turn_id": payload["turn_id"], "text": "answer"})
        return {
            "turn_id": payload["turn_id"],
            "status": "completed",
            "message": {"role": "assistant", "content": "answer"},
            "finish_reason": "stop",
            "context_diagnostics": {
                "mode": "managed",
                "outcome": "accepted",
                "stage_count": 2,
                "revision_count": 1,
                "compacted_turn_count": 1,
                "compacted_message_count": 2,
                "last_stage": {"model_position_count": 120, "usable_input_budget": 128},
            },
        }

    backend.run_model_turn = run_model_turn
    events = []
    request = manager.submit_request(
        model_name="alpha",
        messages=[{"role": "user", "content": "Use native turn."}],
        tools=[{
            "type": "function",
            "function": {
                "name": "lookup",
                "description": "Look something up.",
                "parameters": {"type": "object", "properties": {}},
            },
        }],
        max_tokens=96,
        temperature=0.25,
        top_p=0.8,
        native_model_turn=True,
        on_progress=lambda stage, message: events.append((stage, message)),
    )

    source_snapshot = {
        "schema_version": 1,
        "messages": [{
            "message_id": "db-message-1",
            "fingerprint": "a" * 64,
        }],
        "dependencies": [],
    }
    prepared_requests = []

    def prepare_request(claimed):
        claimed.conversation_id = "conversation-1"
        claimed.context_source = source_snapshot
        claimed.context_provenance = ({
            "kind": "canonical_history",
            "message_id": "db-message-1",
            "position": 0,
            "selection_kind": "current_user",
            "source_fingerprint": "a" * 64,
            "role": "user",
        },)
        prepared_requests.append(claimed)

    completed = manager.execute_next(
        request_id=request.request_id,
        prepare_request=prepare_request,
    )

    assert completed.request_id == request.request_id
    assert completed.status == RequestStatus.COMPLETED
    assert completed.result.text == "answer"
    assert completed.result.finish_reason == "stop"
    assert completed.result.reasoning_text == "thinking "
    assert completed.result.context_diagnostics == {
        "mode": "managed",
        "outcome": "accepted",
        "stage_count": 2,
        "revision_count": 1,
        "compacted_turn_count": 1,
        "compacted_message_count": 2,
        "last_stage": {"model_position_count": 120, "usable_input_budget": 128},
    }
    assert completed.worker_turn_completed is True
    assert completed.post_completion_action == "sleep"
    assert lifecycle.sleep_wrapper_calls == 0
    assert received["payload"]["turn_id"] == request.turn_id
    assert received["payload"]["messages"] == list(request.structured_messages)
    assert received["payload"]["tools"] == list(request.tools)
    assert received["payload"]["conversation_id"] == "conversation-1"
    assert received["payload"]["context_source"]["messages"][0]["fingerprint"] == "b" * 64
    assert received["payload"]["context_provenance"] == list(
        prepared_requests[0].context_provenance
    )
    assert prepared_requests[0].context_source == source_snapshot
    assert received["payload"]["generation"] == {
        "max_tokens": 96,
        "temperature": 0.25,
        "top_p": 0.8,
        "top_k": 40,
        "reasoning_budget_tokens": request.reasoning_budget_tokens,
    }
    assert received["request_tag"] == request.request_id
    assert any(stage == "inference" for stage, _message in events)
    assert manager._active_inference_count == 0


def test_native_context_preflight_failure_keeps_diagnostics_on_failed_request():
    manager, _lifecycle, backend = _manager_for_parallel_test()
    manager.model_registry = SimpleNamespace(
        get=lambda _name: SimpleNamespace(chat_capabilities={
            "supports_reasoning_channel": True,
            "supports_reasoning_budget": True,
        })
    )

    def fail_model_turn(_payload, **_options):
        exc = RuntimeError("The current request exceeds the usable context budget.")
        exc.context_diagnostics = {
            "mode": "managed",
            "outcome": "rejected",
            "error_code": "context_budget_exceeded",
            "error_details": {
                "model_position_count": 4200,
                "usable_input_budget": 4000,
                "compacted_turn_count": 3,
            },
        }
        raise exc

    backend.run_model_turn = fail_model_turn
    request = manager.submit_request(
        model_name="alpha",
        messages=[{"role": "user", "content": "Fit this request."}],
        max_tokens=96,
        native_model_turn=True,
    )

    def prepare_request(claimed):
        claimed.conversation_id = "conversation-context-failure"
        claimed.context_source = {
            "schema_version": 1,
            "messages": [],
            "dependencies": [],
        }
        claimed.context_provenance = ({
            "kind": "request_instruction",
            "message_index": 0,
            "role": "user",
        },)

    failed = manager.execute_next(
        request_id=request.request_id,
        prepare_request=prepare_request,
    )

    assert failed.status == RequestStatus.FAILED
    assert failed.result.context_diagnostics == {
        "mode": "managed",
        "outcome": "rejected",
        "error_code": "context_budget_exceeded",
        "error_details": {
            "model_position_count": 4200,
            "usable_input_budget": 4000,
            "compacted_turn_count": 3,
        },
    }


def test_native_context_diagnostics_survive_request_cancellation():
    manager, _lifecycle, backend = _manager_for_parallel_test()
    manager.model_registry = SimpleNamespace(
        get=lambda _name: SimpleNamespace(chat_capabilities={
            "supports_reasoning_channel": True,
            "supports_reasoning_budget": True,
        })
    )
    diagnostics = {
        "mode": "managed",
        "outcome": "not_completed",
        "history_retention": "maximum",
        "safety_margin_percent": 5.0,
        "protected_recent_turns": 0,
        "stage_count": 1,
        "revision_count": 2,
        "compacted_turn_count": 2,
        "compacted_message_count": 4,
        "last_stage": None,
    }

    backend.cancel_active = lambda: True

    def cancel_model_turn(_payload, **_options):
        assert manager.cancel_request(request.request_id) == "requested"
        exc = InferenceCancelledError("Inference request was cancelled by the user.")
        exc.context_diagnostics = diagnostics
        raise exc

    backend.run_model_turn = cancel_model_turn
    request = manager.submit_request(
        model_name="alpha",
        messages=[{"role": "user", "content": "Fit this request."}],
        max_tokens=96,
        native_model_turn=True,
    )

    def prepare_request(claimed):
        claimed.conversation_id = "conversation-context-cancelled"
        claimed.context_source = {
            "schema_version": 1,
            "messages": [],
            "dependencies": [],
        }
        claimed.context_provenance = ({
            "kind": "request_instruction",
            "message_index": 0,
            "role": "user",
        },)

    cancelled = manager.execute_next(
        request_id=request.request_id,
        prepare_request=prepare_request,
    )

    assert cancelled.status == RequestStatus.CANCELLED
    assert cancelled.result.context_diagnostics == diagnostics


def test_native_context_diagnostics_survive_keyboard_interrupt():
    manager, _lifecycle, backend = _manager_for_parallel_test()
    manager.model_registry = SimpleNamespace(
        get=lambda _name: SimpleNamespace(chat_capabilities={
            "supports_reasoning_channel": True,
            "supports_reasoning_budget": True,
        })
    )
    diagnostics = {
        "mode": "managed",
        "outcome": "not_completed",
        "stage_count": 1,
        "revision_count": 1,
        "compacted_turn_count": 1,
        "compacted_message_count": 2,
        "last_stage": None,
    }

    def interrupt_model_turn(_payload, **_options):
        exc = KeyboardInterrupt()
        exc.context_diagnostics = diagnostics
        raise exc

    backend.run_model_turn = interrupt_model_turn
    backend.cancel_active = lambda: True
    request = manager.submit_request(
        model_name="alpha",
        messages=[{"role": "user", "content": "Fit this request."}],
        max_tokens=96,
        native_model_turn=True,
    )

    def prepare_request(claimed):
        claimed.conversation_id = "conversation-context-interrupted"
        claimed.context_source = {
            "schema_version": 1,
            "messages": [],
            "dependencies": [],
        }
        claimed.context_provenance = ({
            "kind": "request_instruction",
            "message_index": 0,
            "role": "user",
        },)

    with pytest.raises(KeyboardInterrupt):
        manager.execute_next(
            request_id=request.request_id,
            prepare_request=prepare_request,
        )

    interrupted = manager.get_request(request.request_id)
    assert interrupted.status == RequestStatus.CANCELLED
    assert interrupted.result.context_diagnostics == diagnostics


def test_native_worker_turn_disables_thinking_and_counts_hidden_reasoning_tokens():
    manager, _lifecycle, backend = _manager_for_parallel_test()
    manager.model_registry = SimpleNamespace(
        get=lambda _name: SimpleNamespace(chat_capabilities={
            "supports_reasoning_channel": True,
            "supports_thinking_toggle": True,
            "supports_reasoning_budget": True,
        })
    )
    backend.count_text_tokens = lambda text, timeout=None, request_tag=None: len(text.split())
    received = {}
    events = []

    def run_model_turn(payload, *, on_event, request_tag=None):
        received["payload"] = payload
        on_event({
            "type": "reasoning_delta",
            "turn_id": payload["turn_id"],
            "text": "private reasoning words",
        })
        on_event({
            "type": "text_delta",
            "turn_id": payload["turn_id"],
            "text": "visible answer",
        })
        return {
            "turn_id": payload["turn_id"],
            "status": "completed",
            "message": {
                "role": "assistant",
                "content": "visible answer",
                "reasoning_content": "private reasoning words",
            },
        }

    backend.run_model_turn = run_model_turn
    request = manager.submit_request(
        model_name="alpha",
        messages=[{"role": "user", "content": "Question"}],
        thinking=False,
        native_model_turn=True,
    )

    completed = manager.execute_next(
        request_id=request.request_id,
        on_event=lambda channel, text: events.append((channel, text)),
    )

    assert completed.status == RequestStatus.COMPLETED
    assert received["payload"]["generation"]["chat_template_kwargs"] == {
        "enable_thinking": False,
    }
    assert completed.result.reasoning_text == ""
    assert completed.result.reasoning_tokens == 3
    assert completed.result.completion_tokens == 5
    assert events == [("content", "visible answer")]


def test_native_worker_turn_forwards_explicit_thinking_enabled():
    manager, _lifecycle, backend = _manager_for_parallel_test()
    manager.model_registry = SimpleNamespace(
        get=lambda _name: SimpleNamespace(chat_capabilities={
            "supports_reasoning_channel": True,
            "supports_thinking_toggle": True,
            "supports_reasoning_budget": True,
        })
    )
    backend.count_text_tokens = lambda text, timeout=None, request_tag=None: len(text.split())
    received = {}

    def run_model_turn(payload, *, on_event, request_tag=None):
        received["payload"] = payload
        return {
            "turn_id": payload["turn_id"],
            "status": "completed",
            "message": {"role": "assistant", "content": "answer"},
        }

    backend.run_model_turn = run_model_turn
    request = manager.submit_request(
        model_name="alpha",
        messages=[{"role": "user", "content": "Question"}],
        thinking=True,
        native_model_turn=True,
    )

    completed = manager.execute_next(request_id=request.request_id)

    assert completed.status == RequestStatus.COMPLETED
    assert received["payload"]["generation"]["chat_template_kwargs"] == {
        "enable_thinking": True,
    }
    assert completed.result.reasoning_tokens == 0


def test_native_logical_turn_sleeps_only_after_scheduler_completion_decision():
    manager, lifecycle, backend = _manager_for_parallel_test()

    def run_model_turn(payload, *, on_event, request_tag=None):
        return {
            "turn_id": payload["turn_id"],
            "status": "completed",
            "message": {"role": "assistant", "content": "answer"},
        }

    backend.run_model_turn = run_model_turn
    first = manager.submit_request(
        model_name="alpha",
        messages=[{"role": "user", "content": "first"}],
        native_model_turn=True,
    )
    second = manager.submit_request(
        model_name="alpha",
        messages=[{"role": "user", "content": "second"}],
        native_model_turn=True,
    )

    first_result = manager.execute_next(request_id=first.request_id)
    assert first_result.status == RequestStatus.COMPLETED
    assert first_result.post_completion_action == "dispatch_next"
    assert lifecycle.sleep_calls == 0
    assert manager._active_inference_model == "alpha"

    second_result = manager.execute_next(request_id=second.request_id)
    assert second_result.status == RequestStatus.COMPLETED
    assert second_result.post_completion_action == "sleep"
    assert lifecycle.sleep_calls == 1
    assert lifecycle.sleeping is True
    assert manager._active_inference_model is None


def test_inference_preparation_uses_retained_model_launch_settings():
    manager, lifecycle, _backend = _manager_for_parallel_test()
    model_config = VRAMdConfig(
        # The Worker config carries the global setting. Advanced-load policy
        # is tracked separately by LifecycleController.
        gpu_offload=manager.config.gpu_offload,
        context_size=4096,
        worker_max_parallel_requests=1,
        threads=3,
    )
    lifecycle.active_model = "alpha"
    lifecycle.sleeping = True
    lifecycle.worker.config = model_config
    lifecycle.model_gpu_policies["alpha"] = "off"
    captured = {}
    original_prepare = lifecycle.prepare_model_for_inference

    def capture_prepare(**options):
        captured.update(options)
        return original_prepare(**options)

    lifecycle.prepare_model_for_inference = capture_prepare
    request = manager.submit_request(
        model_name="alpha",
        messages=[{"role": "user", "content": "Use model-specific settings."}],
    )

    completed = manager.dispatch_next()

    assert completed.request_id == request.request_id
    assert captured["gpu"] == "off"
    assert captured["gpu"] != manager.config.gpu_offload
    assert captured["context_size"] == 4096
    assert captured["context_size"] != manager.config.context_size
    assert captured["parallel_requests"] == 1
    assert captured["threads"] == 3


def test_inference_recreation_keeps_model_gpu_policy_after_worker_is_gone():
    manager, lifecycle, _backend = _manager_for_parallel_test()
    lifecycle.model_gpu_policies["alpha"] = "off"
    lifecycle.model_context_sizes["alpha"] = 4096
    lifecycle.active_model = None
    lifecycle.sleeping = False
    lifecycle.worker.is_running = False
    captured = {}
    original_prepare = lifecycle.prepare_model_for_inference

    def capture_prepare(**options):
        captured.update(options)
        return original_prepare(**options)

    lifecycle.prepare_model_for_inference = capture_prepare
    request = manager.submit_request(
        model_name="alpha",
        messages=[{"role": "user", "content": "Recreate with model-owned settings."}],
    )

    completed = manager.dispatch_next()

    assert completed.request_id == request.request_id
    assert completed.status == RequestStatus.COMPLETED
    assert captured["gpu"] == "off"
    assert captured["gpu"] != manager.config.gpu_offload
    assert captured["context_size"] == 4096
    assert captured["context_size"] != manager.config.context_size


def test_scheduler_selected_worker_receives_native_model_turn():
    manager, lifecycle, backend = _manager_for_parallel_test()
    received = {}
    handoff_order = []
    worker_lookup_create_flags = []

    def run_model_turn(payload, *, on_event, request_tag=None):
        handoff_order.append("worker_start")
        received.update(payload=payload, request_tag=request_tag)
        return {
            "turn_id": payload["turn_id"],
            "status": "completed",
            "message": {"role": "assistant", "content": "worker answer"},
        }

    worker = SimpleNamespace(
        is_asleep=False,
        sleep_model=lambda: received.update(sleep_called=True),
        run_model_turn=run_model_turn,
        submit_tool_result=lambda payload: {"accepted": True},
    )

    def resolve_worker(model_name, create=True):
        handoff_order.append("scheduler_select")
        worker_lookup_create_flags.append(create)
        received["selected_model"] = model_name
        received["create"] = create
        return worker

    lifecycle.get_worker_for_model = resolve_worker
    original_prepare = lifecycle.prepare_model_for_inference

    def prepare_model(**options):
        handoff_order.append("manager_prepare")
        return original_prepare(**options)

    lifecycle.prepare_model_for_inference = prepare_model
    request = manager.submit_request(
        model_name="alpha",
        messages=[{"role": "user", "content": "Use selected Worker."}],
        native_model_turn=True,
    )

    completed = manager.dispatch_next()

    assert completed.request_id == request.request_id
    assert completed.status == RequestStatus.COMPLETED
    assert completed.result.text == "worker answer"
    # Worker resolution happens before preparation, again to inspect any
    # retained launch config, and after preparation to capture a replacement.
    assert handoff_order == [
        "scheduler_select",
        "scheduler_select",
        "manager_prepare",
        "scheduler_select",
        "worker_start",
    ]
    assert received["selected_model"] == "alpha"
    assert worker_lookup_create_flags[0] is True
    assert worker_lookup_create_flags[-1] is False
    assert received["payload"]["turn_id"] == request.turn_id
    assert received["request_tag"] == request.request_id
    assert received["sleep_called"] is True
    assert backend.total_calls == 0


def test_native_turn_omits_reasoning_budget_when_model_does_not_advertise_support(caplog):
    manager, _lifecycle, backend = _manager_for_parallel_test()
    received = {}

    def run_model_turn(payload, *, on_event, request_tag=None):
        received["payload"] = payload
        return {
            "turn_id": payload["turn_id"],
            "status": "completed",
            "message": {"role": "assistant", "content": "answer"},
        }

    backend.run_model_turn = run_model_turn
    request = manager.submit_request(
        model_name="alpha",
        messages=[{"role": "user", "content": "Question"}],
        native_model_turn=True,
        max_tokens=512,
        reasoning_budget_tokens=128,
    )

    completed = manager.execute_next(request_id=request.request_id)

    assert completed.status == RequestStatus.COMPLETED
    assert "reasoning_budget_tokens" not in received["payload"]["generation"]
    assert "does not advertise reasoning-budget support" in caplog.text


def test_scheduled_summary_inference_uses_worker_backend_and_scheduler_sleep():
    manager, lifecycle, backend = _manager_for_parallel_test()
    calls = []
    progress = []

    def generate_summary(messages, **options):
        calls.append((messages, options))
        options["on_progress"](
            "summary_model_generation",
            "The scheduled Worker is generating the summary.",
        )
        return InferenceResult(
            text='{"summary":"scheduled summary"}',
            completion_tokens=12,
            finish_reason="stop",
        )

    backend.generate_summary = generate_summary
    manager._refresh_tool_capabilities = lambda *_args: None
    request = manager.submit_request(
        model_name="alpha",
        messages=[
            {"role": "system", "content": "Summarize faithfully."},
            {"role": "user", "content": "Canonical source."},
        ],
        structured_messages=[
            {"role": "system", "content": "Summarize faithfully."},
            {"role": "user", "content": "Canonical source."},
        ],
        max_tokens=128,
        on_progress=lambda stage, message: progress.append((stage, message)),
        native_model_turn=False,
        summary_generation=True,
        summary_context_capacity=2048,
        summary_max_input_tokens=1920,
    )

    completed = manager.dispatch_next()

    assert completed.request_id == request.request_id
    assert completed.status == RequestStatus.COMPLETED
    assert calls[0][0] == [
        {"role": "system", "content": "Summarize faithfully."},
        {"role": "user", "content": "Canonical source."},
    ]
    assert calls[0][1]["context_capacity"] == 2048
    assert calls[0][1]["max_input_tokens"] == 1920
    assert calls[0][1]["max_tokens"] == 128
    assert any(stage == "summary_model_generation" for stage, _message in progress)
    assert backend.total_calls == 0
    assert lifecycle.sleep_calls == 1
    assert lifecycle.worker.is_asleep is True
