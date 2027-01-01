"""Regression tests for concurrent inference request admission."""

import threading
from types import SimpleNamespace

import pytest

from vramd.core.config import VRAMdConfig
from vramd.core.manager import ManagerState, VRAMdManager
from vramd.core.scheduler import InferenceScheduler, RequestStatus
from vramd.inference.base import InferenceRequestError, InferenceResult


@pytest.fixture
def manager(tmp_path):
    config = VRAMdConfig(
        gpu_enabled=False,
        model_directory=tmp_path / "models",
        registry_file=tmp_path / "registry.json",
        cache_directory=tmp_path / "cache",
        log_directory=tmp_path / "logs",
    )
    instance = VRAMdManager(config)
    instance.state = ManagerState.RUNNING
    return instance


def test_request_submission_does_not_wait_for_active_operation_lock(manager):
    submitted = threading.Event()
    result = []

    def submit():
        result.append(manager.submit_request("demo", prompt="queued work"))
        submitted.set()

    with manager._operation_lock:
        thread = threading.Thread(target=submit)
        thread.start()
        assert submitted.wait(timeout=1), (
            "request admission must not block behind active inference"
        )

    thread.join(timeout=1)
    assert not thread.is_alive()
    assert result[0].status == RequestStatus.QUEUED
    assert manager.get_queue_status()["queued"] == 1


def test_request_submission_rejects_a_stopped_manager(manager):
    manager.state = ManagerState.STOPPED

    with pytest.raises(RuntimeError, match="must be running"):
        manager.submit_request("demo", prompt="not accepted")


def test_synchronous_run_can_claim_its_request_ahead_of_higher_priority_queue():
    scheduler = InferenceScheduler(SimpleNamespace(
        scheduler_enabled=True,
        queue_enabled=True,
        max_queue_size=8,
        priority_enabled=True,
        scheduler_history_limit=10,
    ))
    direct = scheduler.submit("demo", prompt="direct run", priority=0)
    queued = scheduler.submit("demo", prompt="queued API work", priority=10)

    claimed = scheduler.next_request(request_id=direct.request_id)

    assert claimed.request_id == direct.request_id
    assert claimed.status == RequestStatus.RUNNING
    scheduler.complete(direct.request_id, result="done")

    next_request = scheduler.next_request()
    assert next_request.request_id == queued.request_id
    assert next_request.status == RequestStatus.RUNNING


def test_request_submission_hook_runs_before_request_is_returned(manager):
    observed = []

    request = manager.submit_request(
        "demo",
        prompt="conversation turn",
        on_submitted=lambda submitted: observed.append(
            (submitted.request_id, manager.scheduler.get_request(submitted.request_id).status)
        ),
    )

    assert observed == [(request.request_id, RequestStatus.QUEUED)]
    assert request.status == RequestStatus.QUEUED


def test_request_progress_callback_is_registered_before_submission_hook(manager):
    progress_events = []
    observed = []

    def report_progress(stage, message):
        progress_events.append((stage, message))

    request = manager.submit_request(
        "demo",
        prompt="queued work",
        on_progress=report_progress,
        on_submitted=lambda submitted: observed.append(
            manager._request_progress_callbacks.get(submitted.request_id)
        ),
    )

    assert observed == [report_progress]
    assert manager._request_progress_callbacks[request.request_id] is report_progress


def test_request_progress_callback_is_removed_when_submission_hook_fails(manager):
    def report_progress(_stage, _message):
        pass

    def fail_persistence(_request):
        raise OSError("database unavailable")

    with pytest.raises(OSError, match="database unavailable"):
        manager.submit_request(
            "demo",
            prompt="queued work",
            on_progress=report_progress,
            on_submitted=fail_persistence,
        )

    assert manager._request_progress_callbacks == {}


def test_request_submission_cancels_queued_request_when_persistence_hook_fails(manager):
    def fail_persistence(_request):
        raise OSError("database unavailable")

    with pytest.raises(OSError, match="database unavailable"):
        manager.submit_request(
            "demo",
            prompt="conversation turn",
            on_submitted=fail_persistence,
        )

    assert manager.get_queue_status()["queued"] == 0
    assert manager.get_queue_status()["cancelled"] == 1


def test_retry_submission_preserves_native_model_turn_ownership(manager):
    original = manager.submit_request(
        "demo",
        messages=[{"role": "user", "content": "Retry this native turn"}],
        native_model_turn=True,
    )
    manager.scheduler.cancel_if_queued(original.request_id)

    retried = manager.retry_request(original.request_id)

    assert retried.native_model_turn is True
    assert retried.turn_id
    assert retried.turn_id != original.turn_id


def test_retry_submission_hook_runs_before_request_can_be_claimed(manager):
    original = manager.submit_request(
        "demo",
        messages=[
            {"role": "user", "content": "Retry this"},
        ],
        max_tokens=123,
        temperature=0.4,
        top_p=0.8,
        priority=1,
        thinking=False,
    )
    manager.scheduler.cancel_if_queued(original.request_id)
    observed = []

    retried = manager.retry_request(
        original.request_id,
        on_submitted=lambda submitted: observed.append(
            (submitted.request_id, submitted.status)
        ),
    )

    assert observed == [(retried.request_id, RequestStatus.QUEUED)]
    assert retried.request_id != original.request_id
    assert retried.model_name == original.model_name
    assert retried.messages == original.messages
    assert retried.max_tokens == 123
    assert retried.temperature == 0.4
    assert retried.top_p == 0.8
    assert retried.priority == original.priority
    assert retried.thinking is False


def test_retry_submission_forwards_progress_callback(manager):
    original = manager.submit_request("demo", prompt="Retry with progress")
    manager.scheduler.cancel_if_queued(original.request_id)
    progress = []

    retried = manager.retry_request(
        original.request_id,
        on_progress=lambda stage, message: progress.append((stage, message)),
    )
    manager._request_progress_callbacks[retried.request_id](
        "loading_model", "Loading the original model"
    )

    assert progress == [("loading_model", "Loading the original model")]


def test_retry_submission_cancels_new_request_when_persistence_hook_fails(manager):
    original = manager.submit_request("demo", prompt="Retry this")
    manager.scheduler.cancel_if_queued(original.request_id)

    def fail_persistence(_request):
        raise OSError("database unavailable")

    with pytest.raises(OSError, match="database unavailable"):
        manager.retry_request(original.request_id, on_submitted=fail_persistence)

    assert manager.get_queue_status()["queued"] == 0
    assert manager.get_queue_status()["cancelled"] == 2



def test_chat_request_submission_calculates_bounded_reasoning_budget(manager):
    request = manager.submit_request(
        "demo",
        messages=[{"role": "user", "content": "Question"}],
        max_tokens=512,
        thinking=True,
    )

    assert request.reasoning_budget_tokens == 256


def test_chat_request_submission_reserves_answer_capacity(manager):
    request = manager.submit_request(
        "demo",
        messages=[{"role": "user", "content": "Question"}],
        max_tokens=128,
        thinking=True,
    )

    assert request.reasoning_budget_tokens == 0


def test_chat_request_with_thinking_disabled_has_no_reasoning_budget(manager):
    request = manager.submit_request(
        "demo",
        messages=[{"role": "user", "content": "Question"}],
        max_tokens=512,
        thinking=False,
    )

    assert request.reasoning_budget_tokens is None



def test_chat_request_submission_preserves_explicit_retry_budget(manager):
    request = manager.submit_request(
        "demo",
        messages=[{"role": "user", "content": "Question"}],
        max_tokens=512,
        thinking=True,
        reasoning_budget_tokens=42,
    )

    assert request.reasoning_budget_tokens == 42


def test_chat_request_budget_accounts_for_transition_reserve(manager):
    manager.config.reasoning_budget_tokens = 1024
    manager.config.reasoning_transition_reserve_tokens = 32
    request = manager.submit_request(
        "demo",
        messages=[{"role": "user", "content": "Question"}],
        max_tokens=512,
        thinking=True,
    )

    assert request.reasoning_budget_tokens == 352


def test_execute_next_prepares_claimed_request_before_model_setup(manager):
    request = manager.submit_request("demo", prompt="queued work")
    prepared = []

    def prepare(claimed):
        prepared.append(claimed.request_id)
        raise ValueError("conversation context unavailable")

    result = manager.execute_next(prepare_request=prepare)

    assert prepared == [request.request_id]
    assert result.request_id == request.request_id
    assert result.status == RequestStatus.FAILED
    assert result.failure_phase == "preparing"
    assert result.error == "conversation context unavailable"


def test_failed_request_retains_typed_context_error_details(manager):
    request = manager.submit_request("demo", prompt="too much context")
    claimed = manager.scheduler.next_request(request_id=request.request_id)
    details = {"required_tokens": 1400, "available_tokens": 1024}

    failed = manager.scheduler.fail(
        request.request_id,
        "context budget exceeded",
        error_code="context_budget_exceeded",
        error_details=details,
    )
    snapshot = manager.get_request(request.request_id)

    assert claimed.status == RequestStatus.RUNNING
    assert failed.error_code == "context_budget_exceeded"
    assert failed.error_details == details
    assert snapshot.error_code == "context_budget_exceeded"
    assert snapshot.error_details == details
    assert snapshot.error_details is not details
    snapshot.error_details["required_tokens"] = 1
    assert manager.get_request(request.request_id).error_details == details


def test_synchronous_run_reconstructs_typed_context_failure(manager):
    manager._resolve_model = lambda model: model
    details = {"required_tokens": 1400, "available_tokens": 1024}
    diagnostics = {"mode": "managed", "outcome": "rejected"}

    def fail_execute(*, request_id, **_kwargs):
        claimed = manager.scheduler.next_request(request_id=request_id)
        assert claimed.status == RequestStatus.RUNNING
        return manager.scheduler.fail(
            request_id,
            "context budget exceeded",
            error_code="context_budget_exceeded",
            error_details=details,
            result=InferenceResult(text="", context_diagnostics=diagnostics),
        )

    manager.execute_next = fail_execute

    with pytest.raises(InferenceRequestError) as captured:
        manager.run(
            model="demo",
            messages=[{"role": "user", "content": "too much context"}],
        )

    assert captured.value.code == "context_budget_exceeded"
    assert captured.value.details == details
    assert captured.value.context_diagnostics == diagnostics





def test_synchronous_run_forwards_native_tool_catalog_and_turn_callbacks(manager):
    manager._resolve_model = lambda model: model
    tools = [{
        "type": "function",
        "function": {
            "name": "tool_test",
            "description": "Test Tool",
            "parameters": {"type": "object", "properties": {}},
        },
    }]
    received_events = []
    registered_turns = []
    submitted_tool_results = []

    def execute_next(
        *,
        request_id,
        on_turn_event,
        on_turn_started,
        **_kwargs,
    ):
        request = manager.scheduler.next_request(request_id=request_id)
        assert request.native_model_turn is True
        assert request.tools == tuple(tools)
        on_turn_event({"type": "tool_call", "tool_call_id": "call-1"})
        on_turn_started(
            request.turn_id,
            lambda payload: submitted_tool_results.append(payload) or {"accepted": True},
        )
        manager.scheduler.report_worker_turn_completed(
            request_id,
            request.turn_id,
            {
                "status": "completed",
                "turn_id": request.turn_id,
                "message": {"role": "assistant", "content": "completed"},
            },
        )
        return manager.scheduler.complete(
            request_id,
            result=InferenceResult(text="completed"),
        )

    manager.execute_next = execute_next

    result = manager.run(
        model="demo",
        messages=[{"role": "user", "content": "use the Tool"}],
        tools=tools,
        native_model_turn=True,
        on_turn_event=received_events.append,
        on_turn_started=lambda turn_id, submit: registered_turns.append(
            (turn_id, submit)
        ),
    )

    assert result.text == "completed"
    assert received_events == [{"type": "tool_call", "tool_call_id": "call-1"}]
    assert len(registered_turns) == 1
    assert registered_turns[0][0]
    assert registered_turns[0][1]({"result": "ok"}) == {"accepted": True}
    assert submitted_tool_results == [{"result": "ok"}]
