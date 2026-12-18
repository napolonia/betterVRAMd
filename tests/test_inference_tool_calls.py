import json

import pytest

from vramd.inference.base import InferenceRequestError, InferenceToolCall
from vramd.inference.llama_cpp import LlamaCppBackend
from vramd.core.config import VRAMdConfig
from vramd.core.scheduler import InferenceScheduler


TOOL_DEFINITIONS = [
    {
        "type": "function",
        "function": {
            "name": "lookup_weather",
            "description": "Look up current weather.",
            "parameters": {
                "type": "object",
                "properties": {"city": {"type": "string"}},
                "required": ["city"],
                "additionalProperties": False,
            },
        },
    }
]


def _backend_with_request(response):
    backend = object.__new__(LlamaCppBackend)
    captured = {}

    def request(method, payload, timeout, **kwargs):
        captured["method"] = method
        captured["payload"] = payload
        if callable(kwargs.get("on_event")):
            for event in response:
                kwargs["on_event"]("data: " + json.dumps(event) + "\n\n")
            return None
        return response

    backend._request = request
    return backend, captured


def _call_arguments():
    return {
        "thinking": None,
        "reasoning_channel": False,
        "reasoning_budget_tokens": None,
        "max_tokens": 64,
        "temperature": 0.2,
        "top_p": 0.9,
        "stop": None,
        "timeout": 10,
        "on_token": None,
        "on_event": None,
        "tools": TOOL_DEFINITIONS,
    }


def test_non_streaming_tool_call_is_parsed_and_tool_definitions_are_sent():
    response = {
        "choices": [{
            "message": {
                "content": None,
                "tool_calls": [{
                    "id": "call_weather_1",
                    "type": "function",
                    "function": {
                        "name": "lookup_weather",
                        "arguments": '{"city":"Lisbon"}',
                    },
                }],
            },
            "finish_reason": "tool_calls",
        }],
        "usage": {"prompt_tokens": 12, "completion_tokens": 7},
    }
    backend, captured = _backend_with_request(response)

    result = backend._generate_chat_completion(
        [{"role": "user", "content": "Weather in Lisbon?"}],
        **_call_arguments(),
    )

    assert captured["method"] == "chat_completion"
    assert captured["payload"]["tools"] == TOOL_DEFINITIONS
    assert captured["payload"]["tool_choice"] == "auto"
    assert result.text == ""
    assert result.finish_reason == "tool_calls"
    assert result.tool_calls == (
        InferenceToolCall(
            id="call_weather_1",
            name="lookup_weather",
            arguments={"city": "Lisbon"},
        ),
    )


def test_streaming_tool_call_fragments_are_assembled():
    events = [
        {
            "choices": [{
                "delta": {
                    "tool_calls": [{
                        "index": 0,
                        "id": "call_weather_2",
                        "type": "function",
                        "function": {
                            "name": "lookup_",
                            "arguments": '{"city":',
                        },
                    }],
                },
                "finish_reason": None,
            }],
        },
        {
            "choices": [{
                "delta": {
                    "tool_calls": [{
                        "index": 0,
                        "function": {
                            "name": "weather",
                            "arguments": '"Porto"}',
                        },
                    }],
                },
                "finish_reason": "tool_calls",
            }],
        },
    ]
    backend, captured = _backend_with_request(events)
    arguments = _call_arguments()
    arguments["on_event"] = lambda _channel, _value: None

    result = backend._generate_chat_completion(
        [{"role": "user", "content": "Weather in Porto?"}],
        **arguments,
    )

    assert captured["payload"]["stream"] is True
    assert result.tool_calls[0].name == "lookup_weather"
    assert result.tool_calls[0].arguments == {"city": "Porto"}


def test_malformed_tool_call_arguments_are_rejected():
    with pytest.raises(InferenceRequestError, match="invalid Tool-call arguments"):
        LlamaCppBackend._parse_tool_calls([{
            "id": "call_bad",
            "type": "function",
            "function": {"name": "lookup_weather", "arguments": "{not-json"},
        }])


def test_tool_calls_without_supplied_definitions_are_rejected():
    backend, _captured = _backend_with_request({
        "choices": [{
            "message": {
                "content": None,
                "tool_calls": [{
                    "id": "call_unavailable",
                    "type": "function",
                    "function": {"name": "not_available", "arguments": "{}"},
                }],
            },
            "finish_reason": "tool_calls",
        }],
        "usage": {},
    })
    arguments = _call_arguments()
    arguments.pop("tools")

    with pytest.raises(InferenceRequestError, match="when no Tools were supplied"):
        backend._generate_chat_completion(
            [{"role": "user", "content": "Do something"}],
            **arguments,
        )


def test_inference_tool_call_rejects_non_object_arguments():
    with pytest.raises(TypeError, match="JSON object"):
        InferenceToolCall(id="call_bad", name="lookup_weather", arguments=["Lisbon"])



def test_scheduler_copies_bounded_tool_definitions_for_chat_requests():
    scheduler = InferenceScheduler(VRAMdConfig())
    request = scheduler.submit(
        model_name="test-model",
        messages=[{"role": "user", "content": "Weather in Lisbon?"}],
        tools=TOOL_DEFINITIONS,
    )

    assert request.tools == tuple(TOOL_DEFINITIONS)
    request.tools[0]["function"]["name"] = "mutated"
    stored = scheduler.get_request(request.request_id)
    assert stored.tools[0]["function"]["name"] == "lookup_weather"


def test_scheduler_rejects_tool_definitions_for_plain_completion():
    scheduler = InferenceScheduler(VRAMdConfig())
    with pytest.raises(ValueError, match="only for chat messages"):
        scheduler.submit(
            model_name="test-model",
            prompt="Hello",
            tools=TOOL_DEFINITIONS,
        )



def test_tool_capability_requires_explicit_template_tool_support():
    backend = LlamaCppBackend.__new__(LlamaCppBackend)
    backend._request = lambda *_args, **_kwargs: {
        "chat_template": "{% for message in messages %}...{% endfor %}",
        "chat_template_caps": {
            "supports_tools": True,
            "supports_tool_calls": True,
        },
    }

    capabilities = backend.get_tool_capabilities()

    assert capabilities["supports_tools"] is True
    assert capabilities["chat_template_available"] is True
    assert capabilities["tool_call_protocol"] == "openai_chat_completions_v1"


@pytest.mark.parametrize(
    "props",
    [
        {
            "chat_template": "{% for message in messages %}...{% endfor %}",
            "chat_template_caps": {"supports_tools": False, "supports_tool_calls": True},
        },
        {
            "chat_template": "{% for message in messages %}...{% endfor %}",
            "chat_template_caps": {"supports_tools": None, "supports_tool_calls": True},
        },
        {
            "chat_template": "{% for message in messages %}...{% endfor %}",
            "chat_template_caps": {"supports_tools": True, "supports_tool_calls": False},
        },
        {
            "chat_template_caps": {"supports_tools": True, "supports_tool_calls": True},
        },
        {
            "chat_template": "{% for message in messages %}...{% endfor %}",
        },
    ],
)
def test_tool_capability_fails_closed_without_verified_template_support(props):
    backend = LlamaCppBackend.__new__(LlamaCppBackend)
    backend._request = lambda *_args, **_kwargs: props

    capabilities = backend.get_tool_capabilities()

    assert capabilities["tool_call_protocol"] is None



def test_generate_messages_refuses_tools_without_verified_template_capability():
    from types import SimpleNamespace
    from unittest.mock import Mock

    backend = LlamaCppBackend.__new__(LlamaCppBackend)
    backend.config = SimpleNamespace(context_size=128)
    backend.is_ready = Mock(return_value=True)
    backend._request = Mock(return_value={
        "chat_template": "{% for message in messages %}...{% endfor %}",
        "chat_template_caps": {},
    })
    backend._post_json = Mock()

    with pytest.raises(InferenceRequestError, match="no verified structured Tool-call protocol"):
        backend.generate_messages(
            [{"role": "user", "content": "Use a tool"}],
            tools=TOOL_DEFINITIONS,
            max_tokens=32,
        )

    backend._post_json.assert_not_called()


def test_generate_messages_passes_tools_only_after_template_capability_is_verified():
    from types import SimpleNamespace
    from unittest.mock import Mock

    backend = LlamaCppBackend.__new__(LlamaCppBackend)
    backend.config = SimpleNamespace(context_size=128)
    backend.is_ready = Mock(return_value=True)
    props = {
        "chat_template": "{% for message in messages %}...{% endfor %}",
        "chat_template_caps": {
            "supports_tools": True,
            "supports_tool_calls": True,
        },
    }
    chat_payloads = []

    def request(command, payload, timeout=None, **kwargs):
        if command == "props":
            return props
        if command == "chat_completion":
            chat_payloads.append(payload)
            return {
                "choices": [{
                    "message": {"content": "Done", "tool_calls": []},
                    "finish_reason": "stop",
                }],
                "usage": {},
            }
        raise AssertionError(f"Unexpected worker command: {command}")

    backend._request = request
    backend._post_json = Mock(side_effect=[
        {"prompt": "formatted prompt"},
        {"tokens": [1, 2, 3]},
    ])

    result = backend.generate_messages(
        [{"role": "user", "content": "Use a tool"}],
        tools=TOOL_DEFINITIONS,
        max_tokens=32,
    )

    assert result.text == "Done"
    assert chat_payloads[0]["tools"] == TOOL_DEFINITIONS
    assert chat_payloads[0]["tool_choice"] == "auto"
