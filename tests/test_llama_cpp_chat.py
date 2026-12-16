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
from vramd.inference.tool_protocols import (
    detect_tool_call_protocol,
    parse_qwen25_coder_tool_calls,
    prepare_qwen25_coder_messages,
)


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


def test_generate_messages_uses_native_template_and_counts_special_tokens(backend):
    messages = [
        {"role": "system", "content": "Be concise."},
        {"role": "user", "content": "Hello"},
    ]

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
        stop=None,
        timeout=None,
        request_tag=None,
    )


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



def test_explicit_thinking_stream_preserves_reasoning_and_answer_channels(backend):
    events = []

    def request(command, payload, timeout=None, *, on_event=None, request_tag=None):
        assert command == "chat_completion"
        assert payload["stream"] is True
        assert payload["stream_options"] == {"include_usage": True}
        assert payload["chat_template_kwargs"] == {"enable_thinking": True}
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
        assert payload["chat_template_kwargs"] == {"enable_thinking": False}
        on_event('data: {"choices":[{"delta":{"reasoning_content":"must not display"}}]}\n\n')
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
        thinking=False,
        reasoning_channel=True,
        on_event=lambda channel, text: events.append((channel, text)),
    )

    assert result.text == "answer"
    assert result.reasoning_text == ""
    assert events == [("content", "answer")]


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
    ]

    result = backend.generate_messages(
        [{"role": "user", "content": "Question"}],
        max_tokens=20,
        thinking=True,
        reasoning_channel=True,
    )

    assert result.text == "final"
    assert result.reasoning_text == "model-emitted reasoning"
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


def test_backend_reads_model_agnostic_tool_capabilities_from_props(backend):
    backend._request = Mock(return_value={
        "is_sleeping": True,
        "chat_template": "{% for message in messages %}...{% endfor %}",
        "chat_template_tool_use": "{% if tools %}...{% endif %}",
        "chat_template_caps": {
            "supports_tools": True,
            "supports_tool_calls": True,
            "supports_parallel_tool_calls": False,
        },
    })

    assert backend.get_tool_capabilities() == {
        "supports_tools": True,
        "supports_tool_calls": True,
        "supports_parallel_tool_calls": False,
        "chat_template_available": True,
        "chat_template_tool_use_available": True,
        "tool_call_protocol": None,
    }
    backend._request.assert_called_once_with("props", {})


def test_backend_reports_unknown_tool_capabilities_without_guessing(backend):
    backend._request = Mock(return_value={
        "chat_template_caps": {
            "supports_tools": True,
            "supports_tool_calls": "yes",
        },
    })

    assert backend.get_tool_capabilities() == {
        "supports_tools": True,
        "supports_tool_calls": None,
        "supports_parallel_tool_calls": None,
        "chat_template_available": None,
        "chat_template_tool_use_available": None,
        "tool_call_protocol": None,
    }


def test_backend_reports_template_presence_when_capability_map_is_missing(backend):
    backend._request = Mock(return_value={
        "chat_template": "{% for message in messages %}...{% endfor %}",
        "chat_template_tool_use": None,
    })

    assert backend.get_tool_capabilities() == {
        "supports_tools": None,
        "supports_tool_calls": None,
        "supports_parallel_tool_calls": None,
        "chat_template_available": True,
        "chat_template_tool_use_available": None,
        "tool_call_protocol": None,
    }


def test_backend_preserves_explicit_null_tool_metadata_as_unknown(backend):
    backend._request = Mock(return_value={
        "chat_template": None,
        "chat_template_tool_use": None,
        "chat_template_caps": None,
    })

    assert backend.get_tool_capabilities() == {
        "supports_tools": None,
        "supports_tool_calls": None,
        "supports_parallel_tool_calls": None,
        "chat_template_available": None,
        "chat_template_tool_use_available": None,
        "tool_call_protocol": None,
    }


def test_backend_detects_qwen25_coder_protocol_from_worker_model_path():
    backend = LlamaCppBackend.__new__(LlamaCppBackend)
    backend._request = Mock(return_value={
        "model_path": "/models/Qwen2.5-Coder-3B-Instruct-Q4_K_M.gguf",
        "chat_template_caps": {"supports_tools": True, "supports_tool_calls": True},
    })

    capabilities = backend.get_tool_capabilities()

    assert capabilities["tool_call_protocol"] == "qwen2_5_coder"


def test_qwen25_coder_adapter_prompts_and_parses_explicit_tool_envelopes(backend):
    tools = [{
        "type": "function",
        "function": {
            "name": "tool_echo",
            "description": "Echo a message.",
            "parameters": {
                "type": "object",
                "properties": {"message": {"type": "string"}},
                "required": ["message"],
            },
        },
    }]
    backend._request = Mock(return_value={
        "choices": [{
            "message": {
                "content": 'I will use the Echo tool.\n<tools>\n{"name":"tool_echo","arguments":{"message":"hello"}}\n</tools>',
            },
            "finish_reason": "stop",
        }],
        "usage": {"prompt_tokens": 10, "completion_tokens": 8},
    })

    result = backend.generate_messages(
        [{"role": "user", "content": "Echo hello."}],
        tools=tools,
        tool_call_protocol="qwen2_5_coder",
        max_tokens=20,
    )

    assert result.text == "I will use the Echo tool."
    assert len(result.tool_calls) == 1
    assert result.tool_calls[0].name == "tool_echo"
    assert result.tool_calls[0].arguments == {"message": "hello"}
    chat_payload = backend._request.call_args.args[1]
    assert "tools" not in chat_payload
    prompt_messages = backend._post_json.call_args_list[0].args[1]["messages"]
    assert "<tools>" in prompt_messages[0]["content"]
    assert "tool_echo" in prompt_messages[0]["content"]
    assert "When you need to call a tool, use <tools> tags" in prompt_messages[0]["content"]
    assert "User: What's the weather in Tokyo?" in prompt_messages[0]["content"]


def test_qwen25_coder_adapter_does_not_execute_fenced_or_unmarked_json(backend):
    tools = [{
        "type": "function",
        "function": {"name": "tool_echo", "parameters": {"type": "object"}},
    }]
    fence = chr(96) * 3
    fenced = fence + 'json\n{"name":"tool_echo","arguments":{"message":"hello"}}\n' + fence
    backend._request = Mock(return_value={
        "choices": [{"message": {"content": fenced}, "finish_reason": "stop"}],
    })

    result = backend.generate_messages(
        [{"role": "user", "content": "Show the JSON."}],
        tools=tools,
        tool_call_protocol="qwen2_5_coder",
        max_tokens=20,
    )

    assert result.text == fenced
    assert result.tool_calls == ()


def test_qwen25_coder_adapter_reconstructs_prior_tool_protocol_messages():
    tools = [{
        "type": "function",
        "function": {"name": "tool_echo", "parameters": {"type": "object"}},
    }]
    prepared = prepare_qwen25_coder_messages([
        {"role": "user", "content": "Echo hello."},
        {"role": "assistant", "content": None, "tool_calls": [{
            "id": "call-1",
            "type": "function",
            "function": {"name": "tool_echo", "arguments": '{"message":"hello"}'},
        }]},
        {"role": "tool", "tool_call_id": "call-1", "content": '{"message":"hello"}'},
    ], tools)

    assert "<tools>" in prepared[2]["content"]
    assert "<tool_response>" in prepared[3]["content"]


def test_qwen25_coder_parser_rejects_unknown_tool_names_and_invalid_envelopes():
    tools = [{
        "type": "function",
        "function": {"name": "tool_echo", "parameters": {"type": "object"}},
    }]
    text = '<tools>{"name":"other_tool","arguments":{}}</tools>'
    content, calls = parse_qwen25_coder_tool_calls(text, tools)
    assert content == text
    assert calls == ()


def test_qwen25_coder_parser_does_not_execute_markers_inside_code_fences():
    tools = [{
        "type": "function",
        "function": {"name": "tool_echo", "parameters": {"type": "object"}},
    }]
    fence = chr(96) * 3
    text = fence + 'json\n<tools>{"name":"tool_echo","arguments":{}}</tools>\n' + fence

    content, calls = parse_qwen25_coder_tool_calls(text, tools)

    assert content == text
    assert calls == ()


def test_qwen25_coder_stream_holds_protocol_text_until_it_can_filter_it(backend):
    tools = [{
        "type": "function",
        "function": {"name": "tool_echo", "parameters": {"type": "object"}},
    }]
    events = []

    def request(command, payload, timeout=None, *, on_event=None, request_tag=None):
        first = {"choices": [{"delta": {"content": '<tools>\n{"name":"tool_echo","arguments":{}}\n</tools>'}}]}
        final = {"choices": [{"delta": {"content": "Done."}, "finish_reason": "stop"}]}
        on_event("data: " + json.dumps(first) + "\n\n")
        on_event("data: " + json.dumps(final) + "\n\n")
        return {"streamed": True}

    backend._request = request
    backend._post_json.side_effect = [
        {"prompt": "formatted prompt"},
        {"tokens": [1, 2, 3]},
    ]

    result = backend.generate_messages(
        [{"role": "user", "content": "Call Echo."}],
        tools=tools,
        tool_call_protocol="qwen2_5_coder",
        max_tokens=20,
        on_event=lambda channel, text: events.append((channel, text)),
    )

    assert result.text == "Done."
    assert len(result.tool_calls) == 1
    assert events == [("content", "Done.")]


def test_tool_protocol_detection_is_explicit_and_defaults_to_native():
    assert detect_tool_call_protocol("/models/Qwen2.5-Coder-3B.gguf") == "qwen2_5_coder"
    assert detect_tool_call_protocol("/models/Qwen2.5-0.5B-Instruct.gguf") == "native"
    assert detect_tool_call_protocol(None) is None


def test_backend_reports_missing_tool_capability_metadata_as_unknown(backend):
    backend._request = Mock(return_value={"is_sleeping": True})

    assert backend.get_tool_capabilities() is None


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
    )

    payload = backend._request.call_args.args[1]
    assert payload["reasoning_budget_tokens"] == 7


@pytest.mark.parametrize("value", [True, -1, 1.5, "12"])
def test_backend_rejects_invalid_reasoning_budgets(backend, value):
    with pytest.raises(ValueError, match="reasoning_budget_tokens"):
        backend.generate_messages(
            [{"role": "user", "content": "Question"}],
            reasoning_channel=True,
            reasoning_budget_tokens=value,
        )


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



def test_tool_chat_debug_logs_rendered_prompt_and_structured_response(backend, caplog):
    import logging

    tool_definitions = [{
        "type": "function",
        "function": {
            "name": "echo",
            "description": "Echo a message",
            "parameters": {"type": "object"},
        },
    }]
    raw_tool_calls = [{
        "id": "call-echo-1",
        "type": "function",
        "function": {
            "name": "echo",
            "arguments": '{"message":"hello"}',
        },
    }]
    backend._post_json.side_effect = [
        {"prompt": "formatted prompt with <tools> and <tool_call>"},
        {"tokens": [1, 2, 3]},
    ]
    backend._request = Mock(return_value={
        "choices": [{
            "message": {"content": "", "tool_calls": raw_tool_calls},
            "finish_reason": "tool_calls",
        }],
        "usage": {"prompt_tokens": 12, "completion_tokens": 4},
    })

    with caplog.at_level(logging.DEBUG, logger="vramd.inference.llama_cpp"):
        result = backend.generate_messages(
            [{"role": "user", "content": "Echo hello"}],
            max_tokens=20,
            tools=tool_definitions,
            request_tag=91,
        )

    assert len(result.tool_calls) == 1
    assert result.tool_calls[0].name == "echo"
    assert result.tool_calls[0].arguments == {"message": "hello"}
    assert "Tool schemas to llama.cpp" in caplog.text
    assert "formatted prompt with <tools> and <tool_call>" in caplog.text
    assert "raw_tool_calls=" in caplog.text
    assert "finish_reason='tool_calls'" in caplog.text
    assert "parsed Tool calls" in caplog.text
    assert "request 91" in caplog.text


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
                    "name": "files.read",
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
        "function": {"name": "files.read", "parameters": {"type": "object"}},
    }]
    backend._generate_chat_completion = Mock(
        return_value=InferenceResult(text="The file says hello.")
    )

    result = backend.generate_messages(
        messages, max_tokens=20, tools=tool_definitions
    )

    assert result.text == "The file says hello."
    assert backend._generate_chat_completion.call_args.args[0] == messages
    assert backend._generate_chat_completion.call_args.kwargs["tools"] == tool_definitions



def test_qwen25_coder_parser_accepts_parameters_alias_from_live_model_output():
    tools = [{
        "type": "function",
        "function": {"name": "tool_echo", "parameters": {"type": "object"}},
    }]
    text = (
        '<tools>{"name":"tool_echo",'
        '"parameters":{"message":"This is a random message","label":"random"}}'
        '</tools>'
    )

    content, calls = parse_qwen25_coder_tool_calls(text, tools)

    assert content == ""
    assert len(calls) == 1
    assert calls[0].name == "tool_echo"
    assert calls[0].arguments == {
        "message": "This is a random message",
        "label": "random",
    }


def test_qwen25_coder_parser_rejects_ambiguous_argument_aliases():
    tools = [{
        "type": "function",
        "function": {"name": "tool_echo", "parameters": {"type": "object"}},
    }]
    text = (
        '<tools>{"name":"tool_echo","arguments":{},'
        '"parameters":{}}</tools>'
    )

    content, calls = parse_qwen25_coder_tool_calls(text, tools)

    assert content == text
    assert calls == ()
