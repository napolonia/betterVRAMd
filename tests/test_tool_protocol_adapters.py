from dataclasses import dataclass

import pytest

from vramd.inference.base import InferenceToolCall
from vramd.inference.tool_adapters import (
    ToolProtocolAdapterRegistry,
    ToolProtocolCapability,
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
