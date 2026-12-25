"""Unit tests for native llama.cpp structured chat formatting.

These tests mock server communication and never start llama-server or load a model.
"""

import json
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest

from vramd.inference.base import InferenceRequestError, InferenceResult
from vramd.inference.llama_cpp import LlamaCppBackend
from vramd.inference.media import load_image
from vramd.worker.ipc import WorkerIPCRemoteError


@pytest.fixture
def backend():
    instance = LlamaCppBackend.__new__(LlamaCppBackend)
    instance.config = SimpleNamespace(context_size=100)
    instance.is_ready = Mock(return_value=True)
    instance.generate = Mock(return_value=InferenceResult(text="answer"))
    instance._post_json = Mock(
        side_effect=[
            {"prompt": "formatted prompt"},
            {"tokens": [1, 2, 3]},
        ]
    )
    return instance


def test_native_model_turn_preserves_typed_context_failure_details(backend):
    diagnostics = {
        "model_position_count": 4200,
        "usable_input_budget": 4000,
        "slot_context_capacity": 8192,
    }
    backend.ipc_client = SimpleNamespace(
        request_model_turn=Mock(side_effect=WorkerIPCRemoteError(
            "Context budget exceeded.",
            code="context_budget_exceeded",
            details=diagnostics,
        ))
    )

    with pytest.raises(InferenceRequestError, match="Context budget exceeded.") as caught:
        backend.run_model_turn(
            {"turn_id": "turn-context-error"},
            on_event=lambda _event: None,
        )

    assert caught.value.code == "context_budget_exceeded"
    assert caught.value.details == diagnostics


def test_generate_messages_uses_native_template_and_counts_special_tokens(backend):
    messages = [
        {"role": "system", "content": "Be concise."},
        {"role": "user", "content": "Hello"},
    ]
    backend._request = Mock()

    result = backend.generate_messages(messages, max_tokens=20)

    assert result.text == "answer"
    assert backend._post_json.call_args_list == [
        call(
            "/apply-template",
            {"messages": messages},
            None,
            request_tag=None,
        ),
        call(
            "/tokenize",
            {
                "content": "formatted prompt",
                "add_special": True,
                "parse_special": True,
            },
            None,
            request_tag=None,
        ),
    ]
    backend.generate.assert_called_once_with(
        "formatted prompt",
        max_tokens=20,
        temperature=0.7,
        top_p=0.95,
        top_k=40,
        stop=None,
        timeout=None,
        request_tag=None,
    )
    # Ordinary chat must not perform Tool-capability discovery or send a
    # Tool-protocol request when the caller supplied no Tool definitions.
    backend._request.assert_not_called()


def test_generate_messages_trims_oldest_complete_exchange(backend):
    messages = [
        {"role": "system", "content": "System"},
        {"role": "user", "content": "Old question"},
        {"role": "assistant", "content": "Old answer"},
        {"role": "user", "content": "Latest question"},
    ]
    formatted_messages = []

    def post_json(endpoint, payload, timeout=None, *, request_tag=None):
        if endpoint == "/apply-template":
            formatted_messages.append(payload["messages"])
            return {"prompt": "formatted prompt"}
        return {
            "tokens": list(range(90 if len(formatted_messages[-1]) > 2 else 20))
        }

    backend._post_json.side_effect = post_json

    backend.generate_messages(messages, max_tokens=20)

    assert len(formatted_messages) == 2
    assert formatted_messages[0] == messages
    assert formatted_messages[1] == [
        messages[0],
        messages[3],
    ]
    backend.generate.assert_called_once()


def test_generate_messages_fails_when_latest_exchange_cannot_fit(backend):
    backend._post_json.side_effect = [
        {"prompt": "formatted prompt"},
        {"tokens": list(range(90))},
    ]

    with pytest.raises(InferenceRequestError, match="latest user message exceed"):
        backend.generate_messages(
            [{"role": "user", "content": "A very long question"}],
            max_tokens=20,
        )

    backend.generate.assert_not_called()


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"temperature": float("nan")}, "temperature"),
        ({"top_p": 0}, "top_p"),
        ({"timeout": 0}, "timeout"),
        ({"stop": "not-a-sequence"}, "stop"),
    ],
)
def test_invalid_options_fail_before_server_utility_requests(backend, kwargs, message):
    with pytest.raises(ValueError, match=message):
        backend.generate_messages(
            [{"role": "user", "content": "Hello"}],
            **kwargs,
        )

    backend._post_json.assert_not_called()



def test_backend_reads_chat_capabilities_from_sleep_safe_props():
    backend = LlamaCppBackend.__new__(LlamaCppBackend)
    backend._request = Mock(return_value={
        "chat_template_caps": {
            "supports_reasoning_channel": True,
            "supports_thinking_toggle": True,
            "supports_reasoning_budget": True,
        }
    })

    assert backend.get_chat_capabilities() == {
        "supports_reasoning_channel": True,
        "supports_thinking_toggle": True,
        "supports_reasoning_budget": True,
    }
    backend._request.assert_called_once_with("props", {})


@pytest.mark.parametrize(
    "capabilities",
    [
        {},
        {"supports_reasoning_channel": True},
        {"supports_reasoning_channel": 1, "supports_thinking_toggle": False},
        {
            "supports_reasoning_channel": True,
            "supports_thinking_toggle": False,
            "supports_reasoning_budget": 1,
        },
        None,
    ],
)
def test_backend_hides_incomplete_or_invalid_chat_capabilities(capabilities):
    backend = LlamaCppBackend.__new__(LlamaCppBackend)
    backend._request = Mock(return_value={"chat_template_caps": capabilities})

    assert backend.get_chat_capabilities() is None



@pytest.mark.parametrize(
    ("supports_tools", "supports_tool_calls", "expected_protocol"),
    [
        (True, True, "openai_chat_completions_v1"),
        (True, False, None),
        (True, None, None),
        (False, True, None),
        (None, True, None),
    ],
)
def test_tool_protocol_requires_both_explicit_template_capabilities(
    supports_tools, supports_tool_calls, expected_protocol
):
    backend = LlamaCppBackend.__new__(LlamaCppBackend)
    backend._request = Mock(return_value={
        "chat_template": "{{ messages }}",
        "chat_template_caps": {
            "supports_tools": supports_tools,
            "supports_tool_calls": supports_tool_calls,
        },
    })

    capabilities = backend.get_tool_capabilities()

    assert capabilities["tool_call_protocol"] == expected_protocol


def test_explicit_thinking_stream_preserves_reasoning_and_answer_channels(backend):
    events = []

    def request(command, payload, timeout=None, *, on_event=None, request_tag=None):
        assert command == "chat_completion"
        assert payload["stream"] is True
        assert payload["stream_options"] == {"include_usage": True}
        assert payload["chat_template_kwargs"] == {"enable_thinking": True}
        assert "reasoning_effort" not in payload
        on_event('data: {"choices":[{"delta":{"reasoning_content":"think "},"finish_reason":null}]}\n\n')
        on_event('data: {"choices":[{"delta":{"reasoning_content":"through"}}]}\n\n')
        on_event('data: {"choices":[{"delta":{"content":"answer"}}]}\n\n')
        on_event('data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n')
        on_event('data: {"choices":[],"usage":{"prompt_tokens":12,"completion_tokens":3},"timings":{"predicted_per_second":31.5}}\n\n')
        return {"streamed": True}

    backend._request = request
    backend._post_json.side_effect = [
        {"prompt": "formatted prompt"},
        {"tokens": [1, 2, 3]},
        {"tokens": [4, 5]},
    ]

    result = backend.generate_messages(
        [{"role": "user", "content": "Question"}],
        max_tokens=20,
        thinking=True,
        reasoning_channel=True,
        on_event=lambda channel, text: events.append((channel, text)),
    )

    assert result.text == "answer"
    assert result.reasoning_text == "think through"
    assert result.finish_reason == "stop"
    assert result.prompt_tokens == 12
    assert result.completion_tokens == 3
    assert result.reasoning_tokens == 2
    assert result.generation_tokens_per_second == 31.5
    assert events == [
        ("thinking", "think "),
        ("thinking", "through"),
        ("content", "answer"),
    ]
    assert backend._post_json.call_args_list[0] == call(
        "/apply-template",
        {
            "messages": [{"role": "user", "content": "Question"}],
            "chat_template_kwargs": {"enable_thinking": True},
        },
        None,
        request_tag=None,
    )


def test_disabled_thinking_discards_unexpected_reasoning_channel(backend):
    events = []

    def request(command, payload, timeout=None, *, on_event=None, request_tag=None):
        assert "reasoning_effort" not in payload
        assert payload["chat_template_kwargs"] == {"enable_thinking": False}
        on_event('data: {"choices":[{"delta":{"reasoning_content":"must not display"}}]}\n\n')
        on_event('data: {"choices":[{"delta":{"content":"answer"},"finish_reason":"stop"}]}\n\n')
        return {"streamed": True}

    backend._request = request
    backend._post_json.side_effect = [
        {"prompt": "formatted prompt"},
        {"tokens": [1, 2, 3]},
        {"tokens": [1, 2, 3, 4]},
    ]

    result = backend.generate_messages(
        [{"role": "user", "content": "Question"}],
        max_tokens=20,
        thinking=False,
        reasoning_channel=True,
        on_event=lambda channel, text: events.append((channel, text)),
    )

    assert result.text == "answer"
    assert result.reasoning_text == ""
    assert result.reasoning_tokens == 4
    assert events == [("content", "answer")]
    assert backend._post_json.call_args_list[0] == call(
        "/apply-template",
        {
            "messages": [{"role": "user", "content": "Question"}],
            "chat_template_kwargs": {"enable_thinking": False},
        },
        None,
        request_tag=None,
    )


def test_non_streaming_thinking_response_preserves_explicit_reasoning(backend):
    backend._request = Mock(return_value={
        "choices": [{
            "message": {
                "content": "final",
                "reasoning_content": "model-emitted reasoning",
            },
            "finish_reason": "stop",
        }],
        "usage": {"prompt_tokens": 4, "completion_tokens": 3},
        "timings": {"predicted_per_second": 22.75},
    })
    backend._post_json.side_effect = [
        {"prompt": "formatted prompt"},
        {"tokens": [1, 2, 3]},
        {"tokens": [4, 5, 6]},
    ]

    result = backend.generate_messages(
        [{"role": "user", "content": "Question"}],
        max_tokens=20,
        thinking=True,
        reasoning_channel=True,
    )

    assert result.text == "final"
    assert result.reasoning_text == "model-emitted reasoning"
    assert result.reasoning_tokens == 3
    assert result.prompt_tokens == 4
    assert result.completion_tokens == 3
    assert result.generation_tokens_per_second == 22.75
    assert backend._request.call_args.args[0] == "chat_completion"
    assert backend._request.call_args.args[1]["stream"] is False



def test_reasoning_channel_without_toggle_uses_native_chat_parser(backend):
    events = []

    def request(command, payload, timeout=None, *, on_event=None, request_tag=None):
        assert command == "chat_completion"
        assert "chat_template_kwargs" not in payload
        on_event('data: {"choices":[{"delta":{"reasoning_content":"channel"}}]}\n\n')
        on_event('data: {"choices":[{"delta":{"content":"answer"},"finish_reason":"stop"}]}\n\n')
        return {"streamed": True}

    backend._request = request
    backend._post_json.side_effect = [
        {"prompt": "formatted prompt"},
        {"tokens": [1, 2, 3]},
    ]

    result = backend.generate_messages(
        [{"role": "user", "content": "Question"}],
        max_tokens=20,
        reasoning_channel=True,
        on_event=lambda channel, text: events.append((channel, text)),
    )

    assert result.reasoning_text == "channel"
    assert result.text == "answer"
    assert events == [("thinking", "channel"), ("content", "answer")]



def test_reasoning_and_answer_channel_boundary_can_split_across_ipc_chunks(backend):
    events = []

    def request(command, payload, timeout=None, *, on_event=None, request_tag=None):
        chunks = [
            'data: {"choices":[{"delta":{"reasoning_',
            'content":"thought"}}]}\n\n',
            'data: {"choices":[{"delta":{"content":"answer"},"finish_reason":"stop"}]}\n\n',
        ]
        for chunk in chunks:
            on_event(chunk)
        return {"streamed": True}

    backend._request = request
    backend._post_json.side_effect = [
        {"prompt": "formatted prompt"},
        {"tokens": [1, 2, 3]},
    ]
    result = backend.generate_messages(
        [{"role": "user", "content": "Question"}],
        max_tokens=20,
        reasoning_channel=True,
        on_event=lambda channel, text: events.append((channel, text)),
    )

    assert result.reasoning_text == "thought"
    assert result.text == "answer"
    assert events == [("thinking", "thought"), ("content", "answer")]


def test_answer_only_stream_does_not_create_thinking_output(backend):
    def request(command, payload, timeout=None, *, on_event=None, request_tag=None):
        on_event('data: {"choices":[{"delta":{"content":"answer"},"finish_reason":"stop"}]}\n\n')
        return {"streamed": True}

    backend._request = request
    backend._post_json.side_effect = [
        {"prompt": "formatted prompt"},
        {"tokens": [1, 2, 3]},
    ]
    result = backend.generate_messages(
        [{"role": "user", "content": "Question"}],
        max_tokens=20,
        thinking=True,
        reasoning_channel=True,
        on_event=lambda channel, text: None,
    )

    assert result.text == "answer"
    assert result.reasoning_text == ""


def test_thinking_only_stream_retains_reasoning_without_answer(backend):
    def request(command, payload, timeout=None, *, on_event=None, request_tag=None):
        on_event('data: {"choices":[{"delta":{"reasoning_content":"thought"}}]}\n\n')
        on_event('data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n')
        return {"streamed": True}

    backend._request = request
    backend._post_json.side_effect = [
        {"prompt": "formatted prompt"},
        {"tokens": [1, 2, 3]},
    ]
    result = backend.generate_messages(
        [{"role": "user", "content": "Question"}],
        max_tokens=20,
        thinking=True,
        reasoning_channel=True,
        on_event=lambda channel, text: None,
    )

    assert result.text == ""
    assert result.reasoning_text == "thought"


def test_literal_or_unclosed_think_markers_in_answer_are_not_reclassified(backend):
    answer = "<think>literal answer text without a closing marker"
    def request(command, payload, timeout=None, *, on_event=None, request_tag=None):
        on_event('data: {"choices":[{"delta":{"content":' + json.dumps(answer) + '}}]}\n\n')
        return {"streamed": True}

    backend._request = request
    backend._post_json.side_effect = [
        {"prompt": "formatted prompt"},
        {"tokens": [1, 2, 3]},
    ]
    result = backend.generate_messages(
        [{"role": "user", "content": "Question"}],
        max_tokens=20,
        thinking=True,
        reasoning_channel=True,
        on_event=lambda channel, text: None,
    )

    assert result.text == answer
    assert result.reasoning_text == ""


def test_malformed_chat_sse_event_fails_without_fabricating_reasoning(backend):
    def request(command, payload, timeout=None, *, on_event=None, request_tag=None):
        on_event("data: {not-json}\n\n")
        return {"streamed": True}

    backend._request = request
    backend._post_json.side_effect = [
        {"prompt": "formatted prompt"},
        {"tokens": [1, 2, 3]},
    ]

    with pytest.raises(InferenceRequestError, match="invalid chat streaming event"):
        backend.generate_messages(
            [{"role": "user", "content": "Question"}],
            max_tokens=20,
            reasoning_channel=True,
            on_event=lambda channel, text: None,
        )



def test_backend_rejects_thinking_toggle_without_reasoning_channel(backend):
    with pytest.raises(InferenceRequestError, match="requires explicit reasoning-channel support"):
        backend.generate_messages(
            [{"role": "user", "content": "Question"}],
            thinking=True,
            reasoning_channel=False,
        )

    backend._post_json.assert_not_called()



def test_backend_reads_reasoning_capabilities_from_sleep_safe_props(backend):
    backend._request = Mock(return_value={
        "is_sleeping": True,
        "chat_template_caps": {
            "supports_reasoning_channel": True,
            "supports_thinking_toggle": False,
            "supports_reasoning_budget": True,
        },
    })

    assert backend.get_chat_capabilities() == {
        "supports_reasoning_channel": True,
        "supports_thinking_toggle": False,
        "supports_reasoning_budget": True,
    }
    backend._request.assert_called_once_with("props", {})


def test_backend_ignores_incomplete_chat_capability_metadata(backend):
    backend._request = Mock(return_value={
        "chat_template_caps": {
            "supports_reasoning_channel": True,
        },
    })

    assert backend.get_chat_capabilities() is None



def test_multimodal_chat_applies_thinking_mode_and_separates_reasoning(backend, tmp_path):
    image_path = tmp_path / "image.png"
    image_path.write_bytes(bytes.fromhex(
        "89504e470d0a1a0a0000000d4948445200000001000000010804000000b51c0c02"
        "0000000b4944415478da6360f80f0003030200efa3459b0000000049454e44ae426082"
    ))
    image = load_image(image_path)
    backend._request = Mock(return_value={
        "choices": [{
            "message": {
                "content": "image answer",
                "reasoning_content": "image reasoning",
            },
            "finish_reason": "stop",
        }],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5},
        "timings": {"predicted_per_second": 18.0},
    })

    result = backend.generate_messages(
        [{
            "role": "user",
            "content": [
                {"type": "text", "text": "Describe this"},
                image.to_message_part(),
            ],
        }],
        max_tokens=20,
        thinking=True,
        reasoning_channel=True,
    )

    payload = backend._request.call_args.args[1]
    assert payload["stream"] is False
    assert payload["chat_template_kwargs"] == {"enable_thinking": True}
    assert payload["messages"][0]["content"][0]["type"] == "text"
    assert payload["messages"][0]["content"][1]["type"] == "image_url"
    assert result.text == "image answer"
    assert result.reasoning_text == "image reasoning"
    assert result.prompt_tokens == 10
    assert result.completion_tokens == 5
    assert result.generation_tokens_per_second == 18.0


def test_multimodal_chat_streams_reasoning_and_answer_deltas(backend, tmp_path):
    image_path = tmp_path / "stream-image.png"
    image_path.write_bytes(bytes.fromhex(
        "89504e470d0a1a0a0000000d4948445200000001000000010804000000b51c0c02"
        "0000000b4944415478da6360f80f0003030200efa3459b0000000049454e44ae426082"
    ))
    image = load_image(image_path)
    events = []
    diagnostics = [{"phase": "decode", "tokens": 1}]

    def request(command, payload, timeout=None, *, on_event=None, request_tag=None, on_diagnostic=None):
        assert command == "chat_completion"
        assert payload["stream"] is True
        assert payload["stream_options"] == {"include_usage": True}
        assert payload["messages"][0]["content"][1]["type"] == "image_url"
        assert request_tag == 73
        assert callable(on_event)
        assert callable(on_diagnostic)
        on_diagnostic(diagnostics[0])
        on_event('data: {"choices":[{"delta":{"reasoning_content":"thinking "},"finish_reason":null}]}\n\n')
        on_event('data: {"choices":[{"delta":{"reasoning_content":"through"}}, {"delta":{}}]}\n\n')
        on_event('data: {"choices":[{"delta":{"content":"image "},"finish_reason":null}]}\n\n')
        on_event('data: {"choices":[{"delta":{"content":"answer"},"finish_reason":"stop"}]}\n\n')
        on_event('data: {"choices":[],"usage":{"prompt_tokens":12,"completion_tokens":4},"timings":{"predicted_per_second":22.5}}\n\n')
        return {"streamed": True}

    backend._request = request
    result = backend.generate_messages(
        [{
            "role": "user",
            "content": [
                {"type": "text", "text": "Describe this"},
                image.to_message_part(),
            ],
        }],
        max_tokens=20,
        thinking=True,
        reasoning_channel=True,
        on_event=lambda channel, value: events.append((channel, value)),
        request_tag=73,
        on_diagnostic=lambda item: events.append(("diagnostic", item)),
    )

    assert events == [
        ("diagnostic", diagnostics[0]),
        ("thinking", "thinking "),
        ("thinking", "through"),
        ("content", "image "),
        ("content", "answer"),
    ]
    assert result.text == "image answer"
    assert result.reasoning_text == "thinking through"
    assert result.prompt_tokens == 12
    assert result.completion_tokens == 4
    assert result.generation_tokens_per_second == 22.5



def test_reasoning_budget_is_forwarded_to_native_chat_completion(backend):
    backend._request = Mock(return_value={
        "choices": [{
            "message": {"content": "answer", "reasoning_content": "thought"},
            "finish_reason": "stop",
        }],
        "usage": {"prompt_tokens": 4, "completion_tokens": 5},
    })

    backend.generate_messages(
        [{"role": "user", "content": "Question"}],
        max_tokens=20,
        thinking=True,
        reasoning_channel=True,
        reasoning_budget_tokens=7,
        top_k=23,
    )

    payload = backend._request.call_args.args[1]
    assert payload["reasoning_budget_tokens"] == 7
    assert payload["top_k"] == 23


@pytest.mark.parametrize("value", [True, -1, 1.5, "12"])
def test_backend_rejects_invalid_reasoning_budgets(backend, value):
    with pytest.raises(ValueError, match="reasoning_budget_tokens"):
        backend.generate_messages(
            [{"role": "user", "content": "Question"}],
            reasoning_channel=True,
            reasoning_budget_tokens=value,
        )


@pytest.mark.parametrize("value", [True, -1, 1.5, "20"])
def test_backend_rejects_invalid_top_k_before_server_requests(backend, value):
    with pytest.raises(ValueError, match="top_k must be a non-negative integer"):
        backend.generate_messages(
            [{"role": "user", "content": "Question"}],
            top_k=value,
        )

    backend._post_json.assert_not_called()


def test_backend_rejects_reasoning_budget_without_reasoning_channel(backend):
    with pytest.raises(InferenceRequestError, match="requires explicit reasoning-channel support"):
        backend.generate_messages(
            [{"role": "user", "content": "Question"}],
            reasoning_budget_tokens=10,
        )

    backend._post_json.assert_not_called()


def test_multimodal_chat_forwards_reasoning_budget(backend, tmp_path):
    image_path = tmp_path / "image.png"
    image_path.write_bytes(bytes.fromhex(
        "89504e470d0a1a0a0000000d4948445200000001000000010804000000b51c0c02"
        "0000000b4944415478da6360f80f0003030200efa3459b0000000049454e44ae426082"
    ))
    image = load_image(image_path)
    backend._request = Mock(return_value={
        "choices": [{
            "message": {"content": "image answer", "reasoning_content": "image reasoning"},
            "finish_reason": "stop",
        }],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5},
    })

    backend.generate_messages(
        [{
            "role": "user",
            "content": [
                {"type": "text", "text": "Describe this"},
                image.to_message_part(),
            ],
        }],
        max_tokens=20,
        thinking=True,
        reasoning_channel=True,
        reasoning_budget_tokens=6,
    )

    payload = backend._request.call_args.args[1]
    assert payload["reasoning_budget_tokens"] == 6



def test_backend_fails_closed_when_older_server_omits_reasoning_budget_capability():
    backend = LlamaCppBackend.__new__(LlamaCppBackend)
    backend._request = Mock(return_value={
        "chat_template_caps": {
            "supports_reasoning_channel": True,
            "supports_thinking_toggle": True,
        }
    })

    assert backend.get_chat_capabilities() == {
        "supports_reasoning_channel": True,
        "supports_thinking_toggle": True,
        "supports_reasoning_budget": False,
    }



@pytest.mark.parametrize("rate", [True, float("nan"), float("inf"), -0.1, "fast"])
def test_inference_result_rejects_invalid_generation_rate(rate):
    with pytest.raises((TypeError, ValueError)):
        InferenceResult(text="answer", generation_tokens_per_second=rate)



def test_generate_messages_preserves_assistant_tool_calls_and_tool_results(backend):
    messages = [
        {"role": "user", "content": "Read notes.txt."},
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [{
                "id": "call-read-1",
                "type": "function",
                "function": {
                    "name": "tool_files_read",
                    "arguments": "{\"path\":\"notes.txt\"}",
                },
            }],
        },
        {
            "role": "tool",
            "tool_call_id": "call-read-1",
            "content": "{\"status\":\"completed\",\"result\":\"hello\"}",
        },
    ]
    tool_definitions = [{
        "type": "function",
        "function": {"name": "tool_files_read", "parameters": {"type": "object"}},
    }]
    backend._request = Mock(return_value={
        "chat_template": "{{ messages }}",
        "chat_template_caps": {"supports_tools": True, "supports_tool_calls": True},
    })
    backend._generate_chat_completion = Mock(
        return_value=InferenceResult(text="The file says hello.")
    )

    result = backend.generate_messages(
        messages, max_tokens=20, tools=tool_definitions
    )

    assert result.text == "The file says hello."
    assert backend._generate_chat_completion.call_args.args[0] == messages
    assert backend._generate_chat_completion.call_args.kwargs["tools"] == tool_definitions



def test_generate_messages_rejects_orphan_tool_result_history(backend):
    from unittest.mock import Mock
    from vramd.inference.base import InferenceRequestError

    backend._request = Mock(return_value={
        "chat_template": "{{ messages }}",
        "chat_template_caps": {"supports_tools": True, "supports_tool_calls": True},
    })
    backend._generate_chat_completion = Mock()

    with pytest.raises(InferenceRequestError, match="not attached"):
        backend.generate_messages(
            [
                {"role": "user", "content": "Continue."},
                {
                    "role": "tool",
                    "tool_call_id": "call-orphan",
                    "content": "untrusted result",
                },
            ],
            max_tokens=20,
        )

    backend._generate_chat_completion.assert_not_called()


def test_generate_messages_rejects_missing_tool_result_in_history(backend):
    from unittest.mock import Mock
    from vramd.inference.base import InferenceRequestError

    backend._request = Mock(return_value={
        "chat_template": "{{ messages }}",
        "chat_template_caps": {"supports_tools": True, "supports_tool_calls": True},
    })
    backend._generate_chat_completion = Mock()

    with pytest.raises(InferenceRequestError, match="missing correlated"):
        backend.generate_messages(
            [
                {"role": "user", "content": "Read notes."},
                {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [{
                        "id": "call-read-1",
                        "type": "function",
                        "function": {
                            "name": "tool_files_read",
                            "arguments": '{"path":"notes.txt"}',
                        },
                    }],
                },
            ],
            max_tokens=20,
        )

    backend._generate_chat_completion.assert_not_called()

def test_generate_summary_uses_bounded_tool_free_chat_completion_without_trimming(backend):
    backend._post_json.side_effect = None
    backend._post_json.return_value = {
        "input_tokens": 3,
        "model_position_count": 3,
    }
    backend._generate_chat_completion = Mock(return_value=InferenceResult(
        text="CONTEXT\npreserved facts\n\nRETAIN\n- exact identifier",
        prompt_tokens=3,
        completion_tokens=8,
        finish_reason="stop",
    ))
    messages = [
        {"role": "system", "content": "Summarize faithfully."},
        {"role": "user", "content": "Source material"},
    ]

    result = backend.generate_summary(
        messages,
        context_capacity=100,
        max_input_tokens=60,
        max_tokens=20,
        request_tag=81,
    )

    assert result.text == (
        "CONTEXT\npreserved facts\n\nRETAIN\n- exact identifier"
    )
    assert backend._post_json.call_args_list == [
        call(
            "/v1/chat/completions/input_tokens",
            {"messages": messages},
            request_tag=81,
        ),
    ]
    backend._generate_chat_completion.assert_called_once_with(
        messages,
        thinking=False,
        reasoning_channel=True,
        reasoning_budget_tokens=0,
        max_tokens=20,
        temperature=0.1,
        top_p=0.9,
        stop=None,
        timeout=None,
        on_token=None,
        on_event=None,
        request_tag=81,
        tools=None,
        tool_call_protocol=None,
        tool_protocol_adapter=None,
    )
    backend.generate.assert_not_called()


def test_generate_summary_reports_real_preflight_and_generation_stages(backend):
    backend._post_json.side_effect = None
    backend._post_json.return_value = {
        "input_tokens": 3,
        "model_position_count": 3,
    }
    backend._generate_chat_completion = Mock(return_value=InferenceResult(
        text="CONTEXT\npreserved facts\n\nRETAIN\n- exact identifier",
        completion_tokens=8,
        finish_reason="stop",
    ))
    progress = []

    backend.generate_summary(
        [
            {"role": "system", "content": "Summarize faithfully."},
            {"role": "user", "content": "Source material"},
        ],
        context_capacity=100,
        max_input_tokens=60,
        max_tokens=20,
        on_progress=lambda stage, message: progress.append((stage, message)),
    )

    assert [stage for stage, _message in progress] == [
        "summary_preparing",
        "summary_measuring",
        "summary_measured",
        "summary_model_generation",
        "summary_model_response",
    ]
    assert "3 model positions" in progress[2][1]


def test_generate_summary_measures_original_history_and_summary_with_model_tokenizer(backend):
    backend._post_json.side_effect = [
        {"input_tokens": 3, "model_position_count": 3},
        {"tokens": [21, 22, 23]},
        {"tokens": [11, 12]},
    ]
    backend._generate_chat_completion = Mock(return_value=InferenceResult(
        text="CONTEXT\npreserved facts\n\nRETAIN\n- exact identifier",
        completion_tokens=8,
        finish_reason="stop",
    ))

    result = backend.generate_summary(
        [
            {"role": "system", "content": "Summarize faithfully."},
            {"role": "user", "content": "Source material"},
        ],
        context_capacity=100,
        max_input_tokens=60,
        max_tokens=20,
        history_text="Original user and assistant history",
        request_tag=81,
    )

    assert result.history_tokens == 2
    assert result.summary_tokens == 3
    assert backend._post_json.call_args_list[1].args[1]["content"] == (
        "CONTEXT\npreserved facts\n\nRETAIN\n- exact identifier"
    )
    assert [call.args[0] for call in backend._post_json.call_args_list] == [
        "/v1/chat/completions/input_tokens",
        "/tokenize",
        "/tokenize",
    ]


def test_generate_summary_rejects_oversized_complete_source_without_trimming(backend):
    backend._post_json.side_effect = None
    backend._post_json.return_value = {
        "input_tokens": 61,
        "model_position_count": 61,
    }
    backend._generate_chat_completion = Mock()

    with pytest.raises(InferenceRequestError, match="complete Context summary input"):
        backend.generate_summary(
            [{"role": "user", "content": "Complete source"}],
            context_capacity=100,
            max_input_tokens=60,
            max_tokens=20,
        )

    backend._generate_chat_completion.assert_not_called()
    backend.generate.assert_not_called()


def test_generate_summary_tokenizes_multimodal_prompt_before_chat_completion(backend, tmp_path):
    image_path = tmp_path / "summary-image.png"
    image_path.write_bytes(bytes.fromhex(
        "89504e470d0a1a0a0000000d4948445200000001000000010804000000b51c0c02"
        "0000000b4944415478da6360f80f0003030200efa3459b0000000049454e44ae426082"
    ))
    image = load_image(image_path)
    backend._post_json.side_effect = None
    backend._post_json.return_value = {
        "input_tokens": 14,
        "model_position_count": 14,
    }
    backend._generate_chat_completion = Mock(return_value=InferenceResult(
        text="CONTEXT\nimage facts",
        completion_tokens=7,
        finish_reason="stop",
    ))

    result = backend.generate_summary(
        [{
            "role": "user",
            "content": [
                {"type": "text", "text": "Summarize this source image."},
                image.to_message_part(),
            ],
        }],
        context_capacity=100,
        max_input_tokens=60,
        max_tokens=20,
    )

    assert result.text == "CONTEXT\nimage facts"
    token_payload = backend._post_json.call_args.args[1]
    assert token_payload["messages"][0]["content"][0] == {
        "type": "text",
        "text": "Summarize this source image.",
    }
    assert token_payload["messages"][0]["content"][1]["type"] == "image_url"
    chat_messages = backend._generate_chat_completion.call_args.args[0]
    assert chat_messages[0]["content"][0] == {
        "type": "text",
        "text": "Summarize this source image.",
    }
    assert chat_messages[0]["content"][1]["type"] == "image_url"


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"context_capacity": 0, "max_input_tokens": 1, "max_tokens": 1}, "context_capacity"),
        ({"context_capacity": 10, "max_input_tokens": 8, "max_tokens": 3}, "exceed"),
        ({"context_capacity": 10, "max_input_tokens": 0, "max_tokens": 3}, "max_input_tokens"),
        ({"context_capacity": 10, "max_input_tokens": 2, "max_tokens": 0}, "max_tokens"),
    ],
)
def test_generate_summary_rejects_invalid_budgets_before_native_requests(backend, kwargs, message):
    with pytest.raises(ValueError, match=message):
        backend.generate_summary(
            [{"role": "user", "content": "Source"}],
            **kwargs,
        )

    backend._post_json.assert_not_called()
    backend._generate_chat_completion = Mock()
    backend._generate_chat_completion.assert_not_called()


def test_generate_summary_budgets_multimodal_model_positions_not_server_token_count(backend):
    backend._post_json.side_effect = None
    backend._post_json.return_value = {
        "input_tokens": 20,
        "model_position_count": 61,
    }
    backend._generate_chat_completion = Mock()

    with pytest.raises(InferenceRequestError, match="complete Context summary input"):
        backend.generate_summary(
            [{"role": "user", "content": "Image-bearing prompt"}],
            context_capacity=100,
            max_input_tokens=60,
            max_tokens=20,
        )

    backend._generate_chat_completion.assert_not_called()


def test_generate_summary_fails_closed_when_native_position_count_is_missing(backend):
    backend._post_json.side_effect = None
    backend._post_json.return_value = {"input_tokens": 20}
    backend._generate_chat_completion = Mock()

    with pytest.raises(InferenceRequestError, match="text/MTMD accounting"):
        backend.generate_summary(
            [{"role": "user", "content": "Source"}],
            context_capacity=100,
            max_input_tokens=60,
            max_tokens=20,
        )

    backend._generate_chat_completion.assert_not_called()


def test_backend_maps_chat_input_token_preflight_to_native_ipc_command(backend):
    backend._request = Mock(return_value={
        "input_tokens": 12,
        "model_position_count": 14,
    })

    # The shared fixture stubs _post_json for generate_messages tests. Call the
    # real helper here so this test exercises endpoint-to-IPC command mapping.
    result = LlamaCppBackend._post_json(
        backend,
        "/v1/chat/completions/input_tokens",
        {"messages": [{"role": "user", "content": "Question"}]},
        request_tag=91,
    )

    assert result == {"input_tokens": 12, "model_position_count": 14}
    backend._request.assert_called_once_with(
        "chat_completion_input_tokens",
        {"messages": [{"role": "user", "content": "Question"}]},
        None,
        request_tag=91,
    )
