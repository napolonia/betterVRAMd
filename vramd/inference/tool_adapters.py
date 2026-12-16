"""Model-family-independent contract for structured Tool-call adapters.

Adapters translate between backend-native structured protocol payloads and the
common inference Tool-call representation. They never authorize or execute calls.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

from vramd.inference.base import InferenceToolCall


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
