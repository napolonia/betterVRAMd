"""Mock-only tests for LlamaCppBackend's private worker IPC integration."""
import base64
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest

from vramd.inference.base import (
    BackendUnavailableError,
    InferenceCancelledError,
    InferenceContextBudgetError,
    InferenceMinimumContextSizeError,
    InferenceRequestError,
    InferenceResult,
    InferenceSummaryOutputLimitError,
    InferenceTimeoutError,
)
from vramd.inference.llama_cpp import LlamaCppBackend
from vramd.inference.media import load_image
from vramd.worker.ipc import WorkerIPCRemoteError, WorkerIPCTimeout


def make_backend(*, context_size=2048):
    config = SimpleNamespace(
        worker_request_timeout_seconds=17,
        worker_startup_timeout_seconds=31,
        worker_max_parallel_requests=1,
        context_size=context_size,
        threads=2,
        llama_server="/custom/llama-server",
    )
    client = Mock()
    client.is_ready = True
    return LlamaCppBackend(config, ipc_client=client), client


def test_backend_waits_for_private_ready_event():
    backend, client = make_backend()
    client.wait_ready.return_value = {
        "version": 1,
        "type": "ready",
        "status": "awake",
    }

    backend.wait_until_ready(timeout=9)

    client.wait_ready.assert_called_once_with(timeout=9)
    assert backend.is_ready() is True


def test_backend_formats_tokenizes_and_completes_over_ipc():
    backend, client = make_backend(context_size=128)
    client.request.side_effect = [
        {"prompt": "formatted prompt"},
        {"tokens": [1, 2, 3]},
        {
            "content": "answer",
            "tokens_evaluated": 3,
            "tokens_predicted": 2,
            "stop_type": "limit",
            "timings": {"prompt_ms": 4, "predicted_ms": 6, "predicted_per_second": 333.3},
        },
    ]

    result = backend.generate_messages(
        [{"role": "user", "content": "hello"}],
        max_tokens=8,
        timeout=12,
        request_tag=99,
    )

    assert isinstance(result, InferenceResult)
    assert result.text == "answer"
    assert result.prompt_tokens == 3
    assert result.completion_tokens == 2
    assert result.total_duration_seconds == 0.01
    assert result.generation_tokens_per_second == 333.3
    assert result.finish_reason == "limit"
    assert [entry.args[0] for entry in client.request.call_args_list] == [
        "apply_template",
        "tokenize",
        "completion",
    ]
    assert client.request.call_args_list[0] == call(
        "apply_template", {"messages": [{"role": "user", "content": "hello"}]},
        timeout=12,
        request_tag=99,
    )
    assert client.request.call_args_list[1] == call(
        "tokenize",
        {"content": "formatted prompt", "add_special": True, "parse_special": True},
        timeout=12,
        request_tag=99,
    )
    completion_payload = client.request.call_args_list[2].args[1]
    assert client.request.call_args_list[2].kwargs["request_tag"] == 99
    assert completion_payload["prompt"] == "formatted prompt"
    assert completion_payload["stream"] is False


def test_backend_routes_opt_in_diagnostics_to_private_ipc():
    backend, client = make_backend()
    client.request.return_value = {"content": "answer"}
    diagnostics = []

    result = backend._request(
        "completion",
        {"prompt": "hello"},
        on_diagnostic=diagnostics.append,
    )

    assert result == {"content": "answer"}
    command, payload = client.request.call_args.args
    assert command == "completion"
    assert payload == {"prompt": "hello", "diagnostics": True}
    assert client.request.call_args.kwargs["on_diagnostic"] == diagnostics.append


def test_backend_rejects_diagnostics_for_non_completion_commands():
    backend, client = make_backend()

    with pytest.raises(ValueError, match="only supported for completion"):
        backend._request("props", {}, on_diagnostic=lambda event: None)

    client.request.assert_not_called()


def test_backend_passes_scheduler_request_tag_to_ipc_and_cancellation():
    backend, client = make_backend()
    client.request.return_value = {
        "content": "answer",
        "tokens_evaluated": 1,
        "tokens_predicted": 1,
        "stop_type": "eos",
        "timings": {},
    }

    result = backend.generate("hello", request_tag=99)

    assert result.text == "answer"
    assert client.request.call_args.kwargs["request_tag"] == 99
    client.cancel_request_tag.return_value = True
    assert backend.cancel_active(99) is True
    client.cancel_request_tag.assert_called_once_with(99)



def test_summary_raises_typed_error_for_measured_native_context_overflow():
    backend, client = make_backend(context_size=128)
    backend._post_json = Mock(return_value={
        "input_tokens": 110,
        "model_position_count": 110,
    })

    with pytest.raises(InferenceContextBudgetError, match="complete Context summary input") as caught:
        backend.generate_summary(
            [{"role": "user", "content": "oversized source"}],
            context_capacity=128,
            max_input_tokens=96,
            max_tokens=16,
        )

    backend._post_json.assert_called_once_with(
        "/v1/chat/completions/input_tokens",
        {"messages": [{"role": "user", "content": "oversized source"}]},
        request_tag=None,
    )
    client.request.assert_not_called()



def test_backend_sends_one_original_message_to_dedicated_summary_ipc():
    backend, client = make_backend()
    client.request.return_value = {
        "summary": {
            "content": "A concise summary.",
            "metrics": {
                "source_tokens": 10,
                "prompt_tokens": 25,
                "target_tokens": 12,
                "generated_tokens": 4,
                "compression_ratio_percent": 40.0,
                "prompt_processing_duration_ms": 10.0,
                "generation_duration_ms": 100.0,
                "timings": {"predicted_per_second": 40.0},
                "completion_status": "complete",
                "stop_reason": "eos",
                "truncated": False,
                "within_token_budget": True,
            },
        },
    }

    result = backend.generate_summary_message(
        "The exact original message.",
        request_tag=73,
    )

    assert result.text == "A concise summary."
    assert result.prompt_tokens == 25
    assert result.completion_tokens == 4
    assert result.total_duration_seconds == 0.11
    assert result.finish_reason == "eos"
    assert result.generation_tokens_per_second == 40.0
    assert result.history_tokens == 10
    assert result.summary_tokens == 4
    assert result.context_diagnostics["compression_ratio_percent"] == 40.0
    client.request.assert_called_once_with(
        "summary",
        {"message": "The exact original message.", "role": "user"},
        timeout=17,
        request_tag=73,
    )


def test_backend_accepts_summary_equal_to_source_token_count():
    backend, client = make_backend()
    client.request.return_value = {
        "summary": {
            "content": "An equal-length result.",
            "metrics": {
                "source_tokens": 10,
                "prompt_tokens": 25,
                "target_tokens": 12,
                "generated_tokens": 10,
                "compression_ratio_percent": 100.0,
                "prompt_processing_duration_ms": 10.0,
                "generation_duration_ms": 100.0,
                "timings": {"predicted_per_second": 40.0},
                "completion_status": "complete",
                "stop_reason": "eos",
                "truncated": False,
                "within_token_budget": True,
            },
        },
    }

    result = backend.generate_summary_message("The exact original message.")

    assert result.text == "An equal-length result."
    assert result.history_tokens == 10
    assert result.summary_tokens == 10
    assert result.context_diagnostics["compression_ratio_percent"] == 100.0


def test_backend_reports_summary_longer_than_source_for_context_management():
    backend, client = make_backend()
    client.request.return_value = {
        "summary": {
            "content": "An overlong result.",
            "metrics": {
                "source_tokens": 10,
                "prompt_tokens": 25,
                "target_tokens": 12,
                "generated_tokens": 11,
                "compression_ratio_percent": 110.0,
                "prompt_processing_duration_ms": 10.0,
                "generation_duration_ms": 100.0,
                "timings": {"predicted_per_second": 40.0},
                "completion_status": "complete",
                "stop_reason": "eos",
                "truncated": False,
                "within_token_budget": False,
            },
        },
    }

    result = backend.generate_summary_message("The exact original message.")

    assert result.text == "An overlong result."
    assert result.history_tokens == 10
    assert result.summary_tokens == 11
    assert result.context_diagnostics["compression_ratio_percent"] == 110.0


def test_backend_treats_native_too_short_summary_as_original_text():
    backend, client = make_backend()
    client.request.side_effect = WorkerIPCRemoteError(
        "The message is too short to produce a shorter summary.",
        code="invalid_request_error",
    )

    result = backend.generate_summary_message("Hello")

    assert isinstance(result, InferenceResult)
    assert result.text == "Hello"
    assert result.context_diagnostics == {
        "summary_outcome": "source_too_short_passthrough",
    }
    client.request.assert_called_once_with(
        "summary",
        {"message": "Hello", "role": "user"},
        timeout=17,
    )


def test_backend_does_not_treat_other_invalid_summary_requests_as_passthrough():
    backend, client = make_backend()
    client.request.side_effect = WorkerIPCRemoteError(
        "Summary requires a non-empty string field 'message' and an optional string field 'role'.",
        code="invalid_request_error",
    )

    with pytest.raises(InferenceRequestError, match="optional string field 'role'"):
        backend.generate_summary_message("Hello")

    client.request.assert_called_once()


def test_backend_returns_dedicated_summary_incomplete_result_for_context_management():
    backend, client = make_backend()
    client.request.side_effect = WorkerIPCRemoteError(
        "Summary generation did not finish normally.",
        code="summary_incomplete",
        details={
            "metrics": {
                "source_tokens": 10,
                "prompt_tokens": 25,
                "target_tokens": 12,
                "generated_tokens": 8,
                "compression_ratio_percent": 80.0,
                "completion_status": "incomplete",
                "stop_reason": "limit",
                "truncated": True,
                "within_token_budget": False,
            },
            "generated_content": "CONTEXT: The generated partial summary.",
        },
    )

    result = backend.generate_summary_message("A message to summarize.")

    assert isinstance(result, InferenceResult)
    assert result.text == "CONTEXT: The generated partial summary."
    assert result.history_tokens == 10
    assert result.summary_tokens == 8
    assert result.finish_reason == "limit"
    assert result.context_diagnostics["completion_status"] == "incomplete"
    client.request.assert_called_once_with(
        "summary",
        {"message": "A message to summarize.", "role": "user"},
        timeout=17,
    )


def test_backend_maps_dedicated_summary_context_overflow():
    backend, client = make_backend()
    client.request.side_effect = WorkerIPCRemoteError(
        "The summary prompt exceeds available context.",
        code="exceed_context_size_error",
    )

    with pytest.raises(InferenceContextBudgetError, match="exceeds available context") as caught:
        backend.generate_summary_message("A message to summarize.")

    assert caught.value.generation_status == "failed"
    assert caught.value.acceptance_status == "not_evaluated"


def test_backend_maps_dedicated_summary_minimum_context_error():
    backend, client = make_backend()
    client.request.side_effect = WorkerIPCRemoteError(
        "The summary prompt and its output budget exceed the loaded model's available context capacity.",
        code="min_context_size_error",
    )

    with pytest.raises(InferenceMinimumContextSizeError, match="available context capacity") as caught:
        backend.generate_summary_message("A message to summarize.")

    assert isinstance(caught.value, InferenceContextBudgetError)
    assert caught.value.code == "minimum_context_size"
    assert caught.value.generation_status == "failed"
    assert caught.value.acceptance_status == "not_evaluated"
    client.request.assert_called_once_with(
        "summary",
        {"message": "A message to summarize.", "role": "user"},
        timeout=17,
    )


def test_backend_rejects_dedicated_summary_without_complete_metrics():
    backend, client = make_backend()
    client.request.return_value = {
        "summary": {
            "content": "Possibly incomplete.",
            "metrics": {
                "source_tokens": 10,
                "prompt_tokens": 25,
                "target_tokens": 12,
                "generated_tokens": 4,
                "compression_ratio_percent": 40.0,
                "prompt_processing_duration_ms": 10.0,
                "generation_duration_ms": 100.0,
                "timings": {"predicted_per_second": 40.0},
                "completion_status": "incomplete",
                "stop_reason": "limit",
                "truncated": False,
                "within_token_budget": True,
            },
        },
    }

    with pytest.raises(InferenceRequestError, match="did not confirm complete generation"):
        backend.generate_summary_message("A message to summarize.")

def test_context_reply_preserves_native_inactive_turn_error_code():
    backend, client = make_backend()
    diagnostics = {"model_turn_request_id": 41}
    client.send_context_decision.side_effect = WorkerIPCRemoteError(
        "The originating model-turn request is not active.",
        code="unknown_model_turn",
        details=diagnostics,
    )

    with pytest.raises(InferenceRequestError, match="originating model-turn request") as caught:
        backend.submit_context_decision({
            "model_turn_request_id": 41,
            "turn_id": "turn-1",
            "stage_id": "stage-1",
            "stage_sequence": 1,
            "candidate_revision": 0,
            "decision": "accept",
        })

    assert caught.value.code == "unknown_model_turn"
    assert caught.value.details == diagnostics
    client.send_context_decision.assert_called_once()


def test_backend_maps_remote_worker_errors_to_request_errors():
    backend, client = make_backend()
    client.request.side_effect = WorkerIPCRemoteError(
        "worker rejected completion", code="invalid_prompt"
    )

    with pytest.raises(InferenceRequestError, match="worker rejected completion"):
        backend.generate("hello")


def test_backend_maps_ipc_timeouts_to_inference_timeouts():
    backend, client = make_backend()
    client.request.side_effect = WorkerIPCTimeout("deadline exceeded")

    with pytest.raises(InferenceTimeoutError, match="command timed out"):
        backend.generate("hello")


def test_backend_rejects_missing_ipc_channel():
    backend, _ = make_backend()
    backend.ipc_client = None

    with pytest.raises(BackendUnavailableError, match="not ready"):
        backend.generate("hello")


def test_backend_shutdown_uses_nonblocking_channel_acquisition():
    backend, client = make_backend()
    client.request.return_value = {"status": "stopping"}

    backend.shutdown()

    client.request.assert_called_once_with(
        "shutdown", {}, timeout=17, wait_for_channel=False
    )


def test_backend_maps_cancelled_worker_response_to_distinct_exception():
    backend, client = make_backend()
    client.request.side_effect = WorkerIPCRemoteError(
        "Inference request was cancelled.", code="cancelled"
    )

    with pytest.raises(InferenceCancelledError, match="cancelled by the user"):
        backend.generate("hello")


def test_backend_sends_active_cancel_through_control_channel():
    backend, client = make_backend()
    client.cancel_active.return_value = True

    assert backend.cancel_active() is True
    client.cancel_active.assert_called_once_with()



def test_backend_streams_text_deltas_and_returns_final_completion_metadata():
    backend, client = make_backend(context_size=128)
    client.request.side_effect = [
        {"prompt": "formatted prompt"},
        {"tokens": [1, 2, 3]},
    ]

    def stream_response(command, payload, *, timeout, on_chunk):
        assert command == "completion"
        assert payload["stream"] is True
        on_chunk('data: {"content":"Hello","stop":false}\n')
        on_chunk('\ndata: {"content":"Hello!","stop":true,"tokens_evaluated":3,'
                 '"tokens_predicted":2,"stop_type":"eos",'
                 '"timings":{"prompt_ms":4,"predicted_ms":6,"predicted_per_second":333.3}}\n\n')
        return {"streamed": True}

    client.request_stream.side_effect = stream_response
    tokens = []
    result = backend.generate_messages(
        [{"role": "user", "content": "hello"}],
        max_tokens=8,
        on_token=tokens.append,
    )

    assert tokens == ["Hello"]
    assert result.text == "Hello!"
    assert result.prompt_tokens == 3
    assert result.completion_tokens == 2
    assert result.total_duration_seconds == 0.01
    assert result.generation_tokens_per_second == 333.3
    assert result.finish_reason == "eos"


def test_backend_rejects_stream_without_final_completion_event():
    backend, client = make_backend()

    def stream_response(command, payload, *, timeout, on_chunk):
        on_chunk('data: {"content":"partial","stop":false}\n\n')
        return {"streamed": True}

    client.request_stream.side_effect = stream_response
    with pytest.raises(InferenceRequestError, match="without a final completion"):
        backend.generate("hello", on_token=lambda token: None)


def test_backend_routes_image_messages_through_native_chat_completion(tmp_path):
    image_path = tmp_path / "image.png"
    image_path.write_bytes(base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/lS8AAAAASUVORK5CYII="
    ))
    image = load_image(image_path)
    backend, client = make_backend(context_size=128)
    client.request.return_value = {
        "choices": [{
            "message": {"content": "A small image."},
            "finish_reason": "stop",
        }],
        "usage": {"prompt_tokens": 23, "completion_tokens": 4},
    }
    tokens = []
    diagnostics = []

    result = backend.generate_messages(
        [{
            "role": "user",
            "content": [
                {"type": "text", "text": "Describe this."},
                image.to_message_part(),
            ],
        }],
        max_tokens=8,
        on_token=tokens.append,
        on_diagnostic=diagnostics.append,
    )

    assert result.text == "A small image."
    assert result.prompt_tokens == 23
    assert result.completion_tokens == 4
    assert result.finish_reason == "stop"
    assert tokens == ["A small image."]
    client.request.assert_called_once()
    command, payload = client.request.call_args.args[:2]
    assert command == "chat_completion"
    assert payload["stream"] is False
    assert payload["diagnostics"] is True
    assert client.request.call_args.kwargs["on_diagnostic"] == diagnostics.append
    assert payload["messages"][0]["content"][0] == {
        "type": "text",
        "text": "Describe this.",
    }
    image_part = payload["messages"][0]["content"][1]
    assert image_part["type"] == "image_url"
    assert image_part["image_url"]["url"].startswith("data:image/png;base64,")


def test_backend_rejects_image_file_changed_after_validation(tmp_path):
    image_path = tmp_path / "image.png"
    original = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/lS8AAAAASUVORK5CYII="
    )
    image_path.write_bytes(original)
    image = load_image(image_path)
    changed = bytearray(original)
    changed[35] ^= 1
    image_path.write_bytes(changed)
    backend, client = make_backend(context_size=128)

    with pytest.raises(InferenceRequestError, match="changed after it was validated"):
        backend.generate_messages([{
            "role": "user",
            "content": [image.to_message_part()],
        }], max_tokens=8)

    client.request.assert_not_called()


def test_backend_rejects_more_than_four_images_before_ipc(tmp_path):
    image_path = tmp_path / "image.png"
    image_path.write_bytes(base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/lS8AAAAASUVORK5CYII="
    ))
    image = load_image(image_path)
    backend, client = make_backend(context_size=128)
    content = [image.to_message_part() for _ in range(5)]

    with pytest.raises(InferenceRequestError, match="At most 4 images"):
        backend.generate_messages(
            [{"role": "user", "content": content}],
            max_tokens=8,
        )

    client.request.assert_not_called()


def test_backend_propagates_native_image_capability_rejection_without_fallback(tmp_path):
    image_path = tmp_path / "image.png"
    image_path.write_bytes(base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/lS8AAAAASUVORK5CYII="
    ))
    image = load_image(image_path)
    backend, client = make_backend(context_size=128)
    client.request.side_effect = WorkerIPCRemoteError(
        "image input is not supported; provide the mmproj",
        code="unsupported_media",
    )

    with pytest.raises(InferenceRequestError, match="image input is not supported"):
        backend.generate_messages([{
            "role": "user",
            "content": [image.to_message_part()],
        }], max_tokens=8)

    assert client.request.call_count == 1
    assert client.request.call_args.args[0] == "chat_completion"
