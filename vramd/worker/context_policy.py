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


def _eligible_historical_turns(source_manifest: Mapping[str, Any]) -> list[tuple[str, str]]:
    rows = source_manifest.get("messages")
    if not isinstance(rows, list):
        raise ContextPolicyInputError("Pinned Context source manifest has no message list.")
    turns: list[tuple[str, str]] = []
    previous_position = -1
    index = 0
    while index < len(rows):
        row = rows[index]
        if not isinstance(row, Mapping):
            raise ContextPolicyInputError("Pinned Context source manifest contains an invalid message.")
        message_id = row.get("message_id")
        position = row.get("position")
        role = row.get("role")
        if (
            not isinstance(message_id, str)
            or not message_id
            or isinstance(position, bool)
            or not isinstance(position, int)
            or position < 0
            or position <= previous_position
            or role not in {"user", "assistant"}
        ):
            raise ContextPolicyInputError("Pinned Context source manifest message identity is invalid.")
        previous_position = position
        if (
            role == "user"
            and row.get("selection_kind") == "eligible_historical_turn_member"
            and index + 1 < len(rows)
        ):
            assistant = rows[index + 1]
            if not isinstance(assistant, Mapping):
                raise ContextPolicyInputError("Pinned Context source manifest contains an invalid assistant row.")
            assistant_id = assistant.get("message_id")
            assistant_position = assistant.get("position")
            if (
                assistant.get("role") == "assistant"
                and assistant.get("selection_kind") == "eligible_historical_turn_member"
                and isinstance(assistant_id, str)
                and assistant_id
                and not isinstance(assistant_position, bool)
                and isinstance(assistant_position, int)
                and assistant_position > position
                and assistant.get("turn_outcome") == "completed"
            ):
                turns.append((message_id, assistant_id))
                previous_position = assistant_position
                index += 2
                continue
        index += 1
    return turns


def choose_oldest_removable_turn(
    *,
    messages: list[dict[str, Any]],
    provenance: list[dict[str, Any]],
    source_manifest: Mapping[str, Any],
    history_retention: str,
    protected_recent_turns: int,
) -> tuple[str, str] | None:
    """Choose one complete eligible canonical exchange still in the candidate."""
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
        and item.get("kind") == "canonical_history"
        and isinstance(item.get("message_id"), str)
    }
    turns = [
        turn for turn in _eligible_historical_turns(source_manifest)
        if turn[0] in candidate_ids and turn[1] in candidate_ids
    ]
    protected = (
        set(turns[-protected_recent_turns:])
        if history_retention == "protect_recent" and protected_recent_turns
        else set()
    )
    for turn in turns:
        if turn not in protected:
            return turn
    return None


def revised_candidate_without_turn(
    messages: list[dict[str, Any]],
    provenance: list[dict[str, Any]],
    turn: tuple[str, str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Remove one canonical pair and reindex retained active-turn provenance."""
    removed_ids = set(turn)
    kept_messages: list[dict[str, Any]] = []
    kept_provenance: list[dict[str, Any]] = []
    for message, descriptor in zip(messages, provenance, strict=True):
        remove = (
            isinstance(descriptor, Mapping)
            and descriptor.get("kind") == "canonical_history"
            and descriptor.get("message_id") in removed_ids
        )
        if remove:
            continue

        kept_messages.append(message)
        if (
            isinstance(descriptor, Mapping)
            and descriptor.get("kind") == "active_turn_addition"
        ):
            # Native validates message_index against the revised candidate
            # array. Removing older canonical history shifts these entries.
            updated_descriptor = dict(descriptor)
            updated_descriptor["message_index"] = len(kept_messages) - 1
            kept_provenance.append(updated_descriptor)
        else:
            kept_provenance.append(descriptor)
    return kept_messages, kept_provenance
