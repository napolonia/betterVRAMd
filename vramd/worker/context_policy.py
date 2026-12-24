"""Deterministic request-only Context budgeting and oldest-first compaction."""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any


class ContextPolicyInputError(ValueError):
    """Raised when a managed Context candidate or native measurement is invalid."""


def _nonnegative_integer(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, int) and value >= 0


def validate_measurements(event: Mapping[str, Any]) -> dict[str, Any]:
    """Validate native accounting without substituting estimated values."""
    for name in ("server_token_count", "model_position_count"):
        if not _nonnegative_integer(event.get(name)):
            raise ContextPolicyInputError(f"Native Context measurement {name} is invalid.")
    capacity = event.get("slot_context_capacity")
    if not _nonnegative_integer(capacity) or capacity == 0:
        raise ContextPolicyInputError("Native Context measurement slot_context_capacity is invalid.")
    output_limit = event.get("output_token_limit")
    if (
        isinstance(output_limit, bool)
        or not isinstance(output_limit, int)
        or output_limit <= 0
    ):
        raise ContextPolicyInputError("Native Context measurement output_token_limit must be positive.")
    if event.get("modality") not in {"text", "multimodal"}:
        raise ContextPolicyInputError("Native Context measurement modality is invalid.")
    if not isinstance(event.get("mtmd_used"), bool):
        raise ContextPolicyInputError("Native Context measurement mtmd_used is invalid.")
    media_positions = event.get("media_position_count")
    if media_positions is not None and not _nonnegative_integer(media_positions):
        raise ContextPolicyInputError("Native Context measurement media_position_count is invalid.")
    return {
        "server_token_count": event["server_token_count"],
        "model_position_count": event["model_position_count"],
        "slot_context_capacity": capacity,
        "output_token_limit": output_limit,
        "modality": event["modality"],
        "mtmd_used": event["mtmd_used"],
        "media_position_count": media_positions,
    }


def usable_input_budget(
    *,
    slot_context_capacity: int,
    output_token_limit: int,
    safety_margin_percent: float,
) -> tuple[int, int]:
    """Return (usable input budget, rounded-up safety margin positions)."""
    if (
        isinstance(safety_margin_percent, bool)
        or not isinstance(safety_margin_percent, (int, float))
        or not math.isfinite(safety_margin_percent)
        or not 0 <= safety_margin_percent <= 100
    ):
        raise ContextPolicyInputError("Configured Context safety margin is invalid.")
    margin = math.ceil(slot_context_capacity * float(safety_margin_percent) / 100.0)
    return slot_context_capacity - output_token_limit - margin, margin


def _eligible_historical_messages(source_manifest: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Return eligible canonical history messages in oldest-first order."""
    rows = source_manifest.get("messages")
    if not isinstance(rows, list):
        raise ContextPolicyInputError("Pinned Context source manifest has no message list.")
    eligible: list[dict[str, Any]] = []
    previous_position = -1
    for row in rows:
        if not isinstance(row, Mapping):
            raise ContextPolicyInputError("Pinned Context source manifest contains an invalid message.")
        message_id = row.get("message_id")
        position = row.get("position")
        if (
            not isinstance(message_id, str)
            or not message_id
            or isinstance(position, bool)
            or not isinstance(position, int)
            or position < 0
            or position <= previous_position
        ):
            raise ContextPolicyInputError("Pinned Context source manifest message identity is invalid.")
        previous_position = position
        if row.get("selection_kind") == "eligible_historical_turn_member":
            eligible.append(dict(row))
    return eligible


def choose_oldest_removable_message(
    *,
    messages: list[dict[str, Any]],
    provenance: list[dict[str, Any]],
    source_manifest: Mapping[str, Any],
    history_retention: str,
    protected_recent_turns: int,
) -> str | None:
    """Choose exactly one oldest eligible canonical history message or summary."""
    if len(messages) != len(provenance):
        raise ContextPolicyInputError("Managed Context candidate messages and provenance are misaligned.")
    if history_retention not in {"maximum", "protect_recent"}:
        raise ContextPolicyInputError("Configured Context history retention mode is invalid.")
    if (
        isinstance(protected_recent_turns, bool)
        or not isinstance(protected_recent_turns, int)
        or not 0 <= protected_recent_turns <= 1000
    ):
        raise ContextPolicyInputError("Configured protected recent turn count is invalid.")

    candidate_ids = {
        item.get("message_id")
        for item in provenance
        if isinstance(item, Mapping)
        and (
            item.get("kind") == "canonical_history"
            or (
                item.get("kind") == "message_summary"
                and item.get("original_kind") == "canonical_history"
            )
        )
        and isinstance(item.get("message_id"), str)
    }
    all_eligible = _eligible_historical_messages(source_manifest)
    eligible = [
        row for row in all_eligible
        if row["message_id"] in candidate_ids
    ]

    # Determine protected recent turns from the original pinned manifest, not
    # the shrinking candidate, so removing one user message cannot regroup its
    # assistant successor into the next turn. Removal itself remains one ID.
    protected_ids: set[str] = set()
    if history_retention == "protect_recent" and protected_recent_turns:
        groups: list[list[str]] = []
        current: list[str] = []
        current_has_user = False
        for row in all_eligible:
            if row.get("role") == "user" and current_has_user:
                if current:
                    groups.append(current)
                current = []
                current_has_user = False
            if row.get("role") == "user":
                current_has_user = True
            current.append(row["message_id"])
        if current:
            groups.append(current)
        for group in groups[-protected_recent_turns:]:
            protected_ids.update(group)

    for row in eligible:
        if row["message_id"] not in protected_ids:
            return row["message_id"]
    return None


def revised_candidate_without_message(
    messages: list[dict[str, Any]],
    provenance: list[dict[str, Any]],
    message_id: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Remove one canonical history message or summary and attached protocol components."""
    kept_messages: list[dict[str, Any]] = []
    kept_provenance: list[dict[str, Any]] = []
    for message, descriptor in zip(messages, provenance, strict=True):
        remove = (
            isinstance(descriptor, Mapping)
            and descriptor.get("message_id") == message_id
            and (
                descriptor.get("kind") == "canonical_history"
                or (
                    descriptor.get("kind") == "message_summary"
                    and descriptor.get("original_kind") == "canonical_history"
                )
            )
        ) or (
            isinstance(descriptor, Mapping)
            and descriptor.get("component") == "persisted_tool_protocol"
            and descriptor.get("message_id") == message_id
        )
        if remove:
            continue

        kept_messages.append(message)
        if (
            isinstance(descriptor, Mapping)
            and descriptor.get("kind") == "active_turn_addition"
        ):
            updated_descriptor = dict(descriptor)
            updated_descriptor["message_index"] = len(kept_messages) - 1
            kept_provenance.append(updated_descriptor)
        else:
            kept_provenance.append(descriptor)
    return kept_messages, kept_provenance
