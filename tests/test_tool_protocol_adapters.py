from dataclasses import dataclass

import pytest

from vramd.inference.base import InferenceRequestError, InferenceToolCall
from vramd.inference.tool_adapters import (
    OpenAIChatCompletionsAdapter,
    OpenAIChatToolCallStreamAssembler,
    ToolProtocolAdapterRegistry,
    ToolProtocolCapability,
    create_default_tool_protocol_registry,
)


@dataclass
class FixtureAdapter:
    protocol_id: str
    backend_ids: tuple[str, ...]

    def supports_backend(self, backend_id):
        return backend_id in self.backend_ids

    def normalize_calls(self, response):
        if self.protocol_id == "openai_chat_completions_v1":
            raw_calls = response.get("tool_calls", [])
            return tuple(
                InferenceToolCall(
                    id=item["id"],
                    name=item["function"]["name"],
                    arguments=item["function"]["arguments"],
                )
                for item in raw_calls
            )
        blocks = response.get("content", [])
        return tuple(
            InferenceToolCall(
                id=item["id"],
                name=item["name"],
                arguments=item["input"],
            )
            for item in blocks
            if item.get("type") == "tool_use"
        )

    def encode_continuation(self, assistant_calls, tool_results):
        return [
            {
                "assistant_calls": [
                    {"id": call.id, "name": call.name, "arguments": dict(call.arguments)}
                    for call in assistant_calls
                ],
                "tool_results": [dict(result) for result in tool_results],
            }
        ]


def test_registry_selects_by_protocol_and_backend_not_model_family():
    registry = ToolProtocolAdapterRegistry()
    adapter = FixtureAdapter("openai_chat_completions_v1", ("llama.cpp",))
    registry.register(adapter)

    first = registry.select(ToolProtocolCapability(
        backend_id="llama.cpp",
        protocol_id="openai_chat_completions_v1",
        template_id="template-a",
    ))
    second = registry.select(ToolProtocolCapability(
        backend_id="llama.cpp",
        protocol_id="openai_chat_completions_v1",
        template_id="template-b",
    ))

    assert first is adapter
    assert second is adapter


def test_registry_selects_distinct_adapter_for_distinct_protocol_format():
    registry = ToolProtocolAdapterRegistry()
    openai_adapter = FixtureAdapter("openai_chat_completions_v1", ("llama.cpp",))
    block_adapter = FixtureAdapter("anthropic_tool_use_v1", ("fixture-backend",))
    registry.register(openai_adapter)
    registry.register(block_adapter)

    assert registry.select(ToolProtocolCapability(
        "llama.cpp", "openai_chat_completions_v1", "template-a"
    )) is openai_adapter
    assert registry.select(ToolProtocolCapability(
        "fixture-backend", "anthropic_tool_use_v1", "template-b"
    )) is block_adapter


def test_distinct_protocol_fixtures_normalize_to_same_common_call():
    registry = ToolProtocolAdapterRegistry()
    registry.register(FixtureAdapter("openai_chat_completions_v1", ("llama.cpp",)))
    registry.register(FixtureAdapter("anthropic_tool_use_v1", ("fixture-backend",)))

    openai_call = registry.select(ToolProtocolCapability(
        "llama.cpp", "openai_chat_completions_v1", "template-a"
    )).normalize_calls({
        "tool_calls": [{
            "id": "call-1",
            "function": {"name": "lookup_weather", "arguments": {"city": "Lisbon"}},
        }]
    })
    block_call = registry.select(ToolProtocolCapability(
        "fixture-backend", "anthropic_tool_use_v1", "template-b"
    )).normalize_calls({
        "content": [{
            "type": "tool_use",
            "id": "call-1",
            "name": "lookup_weather",
            "input": {"city": "Lisbon"},
        }]
    })

    expected = (InferenceToolCall(
        id="call-1", name="lookup_weather", arguments={"city": "Lisbon"}
    ),)
    assert openai_call == expected
    assert block_call == expected


def test_registry_rejects_unknown_protocol_or_backend():
    registry = ToolProtocolAdapterRegistry()
    registry.register(FixtureAdapter("openai_chat_completions_v1", ("llama.cpp",)))

    with pytest.raises(LookupError, match="No Tool protocol adapter"):
        registry.select(ToolProtocolCapability(
            "other-backend", "openai_chat_completions_v1", "template-a"
        ))
    with pytest.raises(LookupError, match="No Tool protocol adapter"):
        registry.select(ToolProtocolCapability(
            "llama.cpp", "unknown_protocol", "template-a"
        ))


def test_registry_rejects_duplicate_protocol_registration():
    registry = ToolProtocolAdapterRegistry()
    registry.register(FixtureAdapter("openai_chat_completions_v1", ("llama.cpp",)))

    with pytest.raises(ValueError, match="already registered"):
        registry.register(FixtureAdapter("openai_chat_completions_v1", ("other",)))


def test_capability_requires_backend_protocol_and_template_identity():
    with pytest.raises(ValueError, match="protocol_id"):
        ToolProtocolCapability("llama.cpp", "", "template-a")



def test_openai_adapter_normalizes_native_structured_calls():
    adapter = OpenAIChatCompletionsAdapter()
    calls = adapter.normalize_calls({
        "tool_calls": [{
            "id": "call-1",
            "type": "function",
            "function": {
                "name": "lookup_weather",
                "arguments": '{"city":"Lisbon"}',
            },
        }]
    })
    assert calls == (
        InferenceToolCall(
            id="call-1",
            name="lookup_weather",
            arguments={"city": "Lisbon"},
        ),
    )
    assert adapter.supports_backend("llama.cpp")
    assert not adapter.supports_backend("other-backend")


def test_openai_adapter_rejects_duplicate_and_malformed_structured_calls():
    adapter = OpenAIChatCompletionsAdapter()
    call = {
        "id": "call-1",
        "type": "function",
        "function": {"name": "lookup_weather", "arguments": "{}"},
    }
    with pytest.raises(InferenceRequestError, match="duplicate"):
        adapter.normalize_calls({"tool_calls": [call, call]})
    with pytest.raises(InferenceRequestError, match="invalid Tool-call arguments"):
        adapter.normalize_calls({
            "tool_calls": [{
                **call,
                "function": {"name": "lookup_weather", "arguments": "not-json"},
            }]
        })
    # Prose and JSON-looking content are ignored, never promoted to calls.
    assert adapter.normalize_calls({
        "content": "ordinary prose with JSON-looking text"
    }) == ()


def test_openai_stream_fragments_normalize_identically_to_non_streaming_calls():
    adapter = OpenAIChatCompletionsAdapter()
    streamed = OpenAIChatToolCallStreamAssembler()
    streamed.add_delta({
        "index": 0,
        "id": "call-1",
        "type": "function",
        "function": {"name": "lookup_", "arguments": '{"city":'},
    })
    streamed.add_delta({
        "index": 0,
        "function": {"name": "weather", "arguments": '"Lisbon"}'},
    })
    streamed_calls = adapter.normalize_calls({"tool_calls": streamed.to_payload()})
    complete_calls = adapter.normalize_calls({
        "tool_calls": [{
            "id": "call-1",
            "type": "function",
            "function": {
                "name": "lookup_weather",
                "arguments": '{"city":"Lisbon"}',
            },
        }]
    })
    assert streamed_calls == complete_calls


def test_openai_stream_assembler_rejects_changed_ids_and_oversized_fragments():
    assembler = OpenAIChatToolCallStreamAssembler()
    assembler.add_delta({
        "index": 0,
        "id": "call-1",
        "function": {"name": "lookup", "arguments": ""},
    })
    with pytest.raises(InferenceRequestError, match="changed"):
        assembler.add_delta({"index": 0, "id": "call-2"})
    with pytest.raises(InferenceRequestError, match="index"):
        assembler.add_delta({"index": 16, "function": {"arguments": "{}"}})


def test_openai_adapter_encodes_correlated_assistant_calls_and_tool_results():
    adapter = OpenAIChatCompletionsAdapter()
    calls = (
        InferenceToolCall("call-1", "lookup_weather", {"city": "Lisbon"}),
        InferenceToolCall("call-2", "lookup_time", {"city": "Porto"}),
    )
    messages = adapter.encode_continuation(calls, [
        {"tool_call_id": "call-2", "content": '{"time":"12:00"}'},
        {"tool_call_id": "call-1", "content": '{"temperature":18}'},
    ])
    assert messages[0] == {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {
                "id": "call-1",
                "type": "function",
                "function": {
                    "name": "lookup_weather",
                    "arguments": '{"city":"Lisbon"}',
                },
            },
            {
                "id": "call-2",
                "type": "function",
                "function": {
                    "name": "lookup_time",
                    "arguments": '{"city":"Porto"}',
                },
            },
        ],
    }
    assert messages[1:] == [
        {"role": "tool", "tool_call_id": "call-1", "content": '{"temperature":18}'},
        {"role": "tool", "tool_call_id": "call-2", "content": '{"time":"12:00"}'},
    ]


def test_openai_adapter_rejects_missing_duplicate_or_unsolicited_results():
    adapter = OpenAIChatCompletionsAdapter()
    calls = (InferenceToolCall("call-1", "lookup_weather", {}),)
    with pytest.raises(InferenceRequestError, match="missing"):
        adapter.encode_continuation(calls, [])
    with pytest.raises(InferenceRequestError, match="uncorrelated"):
        adapter.encode_continuation(calls, [
            {"tool_call_id": "other", "content": "{}"},
        ])
    with pytest.raises(InferenceRequestError, match="duplicate"):
        adapter.encode_continuation(calls, [
            {"tool_call_id": "call-1", "content": "{}"},
            {"tool_call_id": "call-1", "content": "{}"},
        ])



def test_default_registry_selects_production_adapter_from_verified_template_capability():
    registry = create_default_tool_protocol_registry()
    adapter = registry.select(ToolProtocolCapability(
        backend_id="llama.cpp",
        protocol_id="openai_chat_completions_v1",
        template_id="sha256:active-template",
    ))
    assert isinstance(adapter, OpenAIChatCompletionsAdapter)
    assert registry.protocol_ids() == ("openai_chat_completions_v1",)



@pytest.mark.parametrize(
    "arguments",
    [
        "[]",
        '"not-an-object"',
        "null",
        '{"nested":' + ('[' * 34) + '0' + (']' * 34) + '}',
    ],
)
def test_openai_adapter_rejects_non_object_or_excessively_nested_arguments(arguments):
    adapter = OpenAIChatCompletionsAdapter()
    with pytest.raises(InferenceRequestError):
        adapter.normalize_calls({
            "tool_calls": [{
                "id": "call-invalid",
                "type": "function",
                "function": {"name": "lookup_weather", "arguments": arguments},
            }]
        })


def test_openai_adapter_rejects_oversized_arguments():
    adapter = OpenAIChatCompletionsAdapter()
    with pytest.raises(InferenceRequestError, match="oversized Tool-call arguments"):
        adapter.normalize_calls({
            "tool_calls": [{
                "id": "call-large",
                "type": "function",
                "function": {
                    "name": "lookup_weather",
                    "arguments": '{"payload":"' + ('x' * (256 * 1024)) + '"}',
                },
            }]
        })


def test_openai_adapter_ignores_fenced_json_and_arbitrary_content():
    adapter = OpenAIChatCompletionsAdapter()
    assert adapter.normalize_calls({
        "content": 'Here is a call:\\n```json\\n{"tool":"lookup_weather"}\\n```'
    }) == ()
