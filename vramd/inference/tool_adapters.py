"""Model-family-independent contract for structured Tool-call adapters.

Adapters translate between backend-native structured protocol payloads and the
common inference Tool-call representation. They never authorize or execute calls.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

from vramd.inference.base import InferenceRequestError, InferenceToolCall


@dataclass(frozen=True, slots=True)
class ToolProtocolCapability:
    """Verified capability for one active backend/model/template combination.

    Model-family identity is deliberately absent: it is not evidence of protocol
    support and must not influence adapter selection.
    """

    backend_id: str
    protocol_id: str
    template_id: str

    def __post_init__(self) -> None:
        for field_name in ("backend_id", "protocol_id", "template_id"):
            value = getattr(self, field_name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field_name} must be a non-empty string.")


@runtime_checkable
class ToolProtocolAdapter(Protocol):
    """Bidirectional protocol translation boundary."""

    protocol_id: str

    def supports_backend(self, backend_id: str) -> bool:
        """Return whether this adapter supports the named backend."""

    def normalize_calls(self, response: Mapping[str, Any]) -> tuple[InferenceToolCall, ...]:
        """Extract structured calls from a native response."""

    def encode_continuation(
        self,
        assistant_calls: Sequence[InferenceToolCall],
        tool_results: Sequence[Mapping[str, Any]],
    ) -> list[dict[str, Any]]:
        """Encode assistant calls and correlated results for the next request."""


class ToolProtocolAdapterRegistry:
    """Deterministic registry keyed by protocol format, never model family."""

    def __init__(self) -> None:
        self._adapters: dict[str, ToolProtocolAdapter] = {}

    def register(self, adapter: ToolProtocolAdapter) -> None:
        protocol_id = getattr(adapter, "protocol_id", None)
        if not isinstance(protocol_id, str) or not protocol_id.strip():
            raise ValueError("Tool protocol adapters require a protocol_id.")
        if not callable(getattr(adapter, "supports_backend", None)):
            raise TypeError("Tool protocol adapters must implement supports_backend().")
        if not callable(getattr(adapter, "normalize_calls", None)):
            raise TypeError("Tool protocol adapters must implement normalize_calls().")
        if not callable(getattr(adapter, "encode_continuation", None)):
            raise TypeError("Tool protocol adapters must implement encode_continuation().")
        if protocol_id in self._adapters:
            raise ValueError(f"Tool protocol adapter already registered: {protocol_id}")
        self._adapters[protocol_id] = adapter

    def select(self, capability: ToolProtocolCapability) -> ToolProtocolAdapter:
        """Select only from an explicit verified capability record."""
        if not isinstance(capability, ToolProtocolCapability):
            raise TypeError("Adapter selection requires verified ToolProtocolCapability.")
        adapter = self._adapters.get(capability.protocol_id)
        if adapter is None or not adapter.supports_backend(capability.backend_id):
            raise LookupError(
                "No Tool protocol adapter supports the verified backend/protocol combination."
            )
        return adapter

    def protocol_ids(self) -> tuple[str, ...]:
        """Return registered protocol identifiers in deterministic order."""
        return tuple(sorted(self._adapters))



class OpenAIChatCompletionsAdapter:
    """Strict adapter for OpenAI Chat Completions structured Tool calls.

    This adapter handles protocol translation only. It has no access to plugin
    discovery, authorization, approval, execution, or conversation state.
    """

    protocol_id = "openai_chat_completions_v1"
    backend_ids = frozenset({"llama.cpp"})

    def supports_backend(self, backend_id: str) -> bool:
        return backend_id in self.backend_ids

    def normalize_calls(
        self, response: Mapping[str, Any]
    ) -> tuple[InferenceToolCall, ...]:
        if not isinstance(response, Mapping):
            raise InferenceRequestError("Tool protocol response must be an object.")
        raw_calls = response.get("tool_calls", [])
        if raw_calls is None:
            raw_calls = []
        if not isinstance(raw_calls, list) or len(raw_calls) > 16:
            raise InferenceRequestError("Tool protocol returned an invalid Tool-call list.")
        parsed: list[InferenceToolCall] = []
        seen_ids: set[str] = set()
        for raw in raw_calls:
            if not isinstance(raw, Mapping) or raw.get("type", "function") != "function":
                raise InferenceRequestError("Tool protocol returned an unsupported Tool-call entry.")
            function = raw.get("function")
            if not isinstance(function, Mapping):
                raise InferenceRequestError("Tool protocol returned an invalid Tool-call function.")
            call_id = raw.get("id")
            name = function.get("name")
            arguments_text = function.get("arguments")
            if isinstance(arguments_text, str):
                try:
                    argument_size = len(arguments_text.encode("utf-8"))
                except UnicodeEncodeError as exc:
                    raise InferenceRequestError(
                        "Tool protocol returned invalid Tool-call argument encoding."
                    ) from exc
                if argument_size > 256 * 1024:
                    raise InferenceRequestError(
                        "Tool protocol returned oversized Tool-call arguments."
                    )
            if (
                not isinstance(call_id, str)
                or not call_id
                or len(call_id) > 128
                or call_id in seen_ids
                or not isinstance(name, str)
                or not isinstance(arguments_text, str)
            ):
                raise InferenceRequestError(
                    "Tool protocol returned incomplete, duplicate, or oversized Tool-call data."
                )
            try:
                arguments = json.loads(
                    arguments_text,
                    parse_constant=lambda value: (_ for _ in ()).throw(ValueError(value)),
                )
                parsed.append(
                    InferenceToolCall(id=call_id, name=name, arguments=arguments)
                )
            except (
                json.JSONDecodeError, TypeError, ValueError,
                UnicodeEncodeError, RecursionError,
            ) as exc:
                raise InferenceRequestError(
                    "Tool protocol returned invalid Tool-call arguments."
                ) from exc
            seen_ids.add(call_id)
        return tuple(parsed)

    def encode_continuation(
        self,
        assistant_calls: Sequence[InferenceToolCall],
        tool_results: Sequence[Mapping[str, Any]],
    ) -> list[dict[str, Any]]:
        if (
            isinstance(assistant_calls, (str, bytes))
            or not isinstance(assistant_calls, Sequence)
            or not 1 <= len(assistant_calls) <= 16
            or any(not isinstance(call, InferenceToolCall) for call in assistant_calls)
        ):
            raise InferenceRequestError("Continuation requires 1 to 16 validated Tool calls.")
        call_ids = [call.id for call in assistant_calls]
        if len(set(call_ids)) != len(call_ids):
            raise InferenceRequestError("Continuation contains duplicate Tool-call IDs.")
        if (
            isinstance(tool_results, (str, bytes))
            or not isinstance(tool_results, Sequence)
            or len(tool_results) > 16
        ):
            raise InferenceRequestError("Continuation contains an invalid Tool-result batch.")

        results_by_id: dict[str, str] = {}
        for result in tool_results:
            if not isinstance(result, Mapping):
                raise InferenceRequestError("Continuation contains an invalid Tool result.")
            call_id = result.get("tool_call_id")
            content = result.get("content")
            if (
                not isinstance(call_id, str)
                or call_id not in call_ids
                or not isinstance(content, str)
            ):
                raise InferenceRequestError("Continuation contains an uncorrelated Tool result.")
            if call_id in results_by_id:
                raise InferenceRequestError("Continuation contains a duplicate Tool result.")
            results_by_id[call_id] = content
        if set(results_by_id) != set(call_ids):
            raise InferenceRequestError("Continuation is missing a correlated Tool result.")

        assistant_message = {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": call.id,
                    "type": "function",
                    "function": {
                        "name": call.name,
                        "arguments": json.dumps(
                            dict(call.arguments),
                            ensure_ascii=False,
                            allow_nan=False,
                            separators=(",", ":"),
                        ),
                    },
                }
                for call in assistant_calls
            ],
        }
        tool_messages = [
            {
                "role": "tool",
                "tool_call_id": call.id,
                "content": results_by_id[call.id],
            }
            for call in assistant_calls
        ]
        return [assistant_message, *tool_messages]


class OpenAIChatToolCallStreamAssembler:
    """Assemble native OpenAI-compatible streaming Tool-call fragments."""

    def __init__(self) -> None:
        self._calls: dict[int, dict[str, str]] = {}

    def add_delta(self, delta: Mapping[str, Any]) -> None:
        if not isinstance(delta, Mapping):
            raise InferenceRequestError("Tool protocol emitted an invalid Tool-call delta.")
        index = delta.get("index")
        if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < 16:
            raise InferenceRequestError("Tool protocol emitted an invalid Tool-call index.")
        accumulated = self._calls.setdefault(
            index, {"id": "", "type": "function", "name": "", "arguments": ""}
        )
        call_id = delta.get("id")
        if call_id is not None:
            if not isinstance(call_id, str) or not call_id:
                raise InferenceRequestError("Tool protocol emitted an invalid Tool-call ID.")
            if accumulated["id"] and accumulated["id"] != call_id:
                raise InferenceRequestError("Tool protocol changed a Tool-call ID mid-stream.")
            accumulated["id"] = call_id
        call_type = delta.get("type")
        if call_type is not None and call_type != "function":
            raise InferenceRequestError("Tool protocol emitted an unsupported Tool-call type.")
        function_delta = delta.get("function")
        if function_delta is not None:
            if not isinstance(function_delta, Mapping):
                raise InferenceRequestError("Tool protocol emitted an invalid function delta.")
            for key in ("name", "arguments"):
                fragment = function_delta.get(key)
                if fragment is not None:
                    if not isinstance(fragment, str):
                        raise InferenceRequestError("Tool protocol emitted a non-text Tool-call fragment.")
                    accumulated[key] += fragment
            if len(accumulated["arguments"].encode("utf-8")) > 256 * 1024:
                raise InferenceRequestError("Tool-call arguments exceed the 256 KiB limit.")

    def to_payload(self) -> list[dict[str, Any]]:
        return [
            {
                "id": self._calls[index]["id"],
                "type": self._calls[index]["type"],
                "function": {
                    "name": self._calls[index]["name"],
                    "arguments": self._calls[index]["arguments"],
                },
            }
            for index in sorted(self._calls)
        ]

    def normalize(self, adapter: OpenAIChatCompletionsAdapter) -> tuple[InferenceToolCall, ...]:
        return adapter.normalize_calls({"tool_calls": self.to_payload()})



def create_default_tool_protocol_registry() -> ToolProtocolAdapterRegistry:
    """Build the production registry of implemented protocol adapters."""
    registry = ToolProtocolAdapterRegistry()
    registry.register(OpenAIChatCompletionsAdapter())
    return registry
