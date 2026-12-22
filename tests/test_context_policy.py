from __future__ import annotations

import copy

import pytest

from vramd.worker.context_policy import (
    ContextPolicyInputError,
    choose_oldest_removable_turn,
    revised_candidate_without_turn,
    usable_input_budget,
    validate_measurements,
)
from vramd.worker.context_session import ManagedContextSessionStore


def manifest():
    return {
        "messages": [
            {
                "message_id": "user-1", "position": 0, "role": "user",
                "selection_kind": "eligible_historical_turn_member",
            },
            {
                "message_id": "assistant-1", "position": 1, "role": "assistant",
                "selection_kind": "eligible_historical_turn_member",
                "turn_outcome": "completed",
            },
            {
                "message_id": "user-2", "position": 2, "role": "user",
                "selection_kind": "eligible_historical_turn_member",
            },
            {
                "message_id": "assistant-2", "position": 3, "role": "assistant",
                "selection_kind": "eligible_historical_turn_member",
                "turn_outcome": "completed",
            },
            {
                "message_id": "current-user", "position": 4, "role": "user",
                "selection_kind": "current_user",
            },
        ],
        "dependencies": [],
    }


def candidate():
    messages = [
        {"role": "system", "content": "request instruction"},
        {"role": "user", "content": "old question 1"},
        {"role": "assistant", "tool_calls": [{"id": "old-call"}]},
        {"role": "tool", "tool_call_id": "old-call", "content": "old result"},
        {"role": "assistant", "content": "old answer 1"},
        {"role": "user", "content": "old question 2"},
        {"role": "assistant", "content": "old answer 2"},
        {"role": "user", "content": "current question"},
        {"role": "assistant", "tool_calls": [{"id": "active-call"}]},
        {"role": "tool", "tool_call_id": "active-call", "content": "active result"},
    ]
    provenance = [
        {"kind": "request_instruction", "instruction_index": 0, "role": "system"},
        {"kind": "canonical_history", "message_id": "user-1", "role": "user", "position": 0},
        {
            "kind": "canonical_history", "message_id": "assistant-1",
            "component": "persisted_tool_protocol", "protocol_index": 0, "role": "assistant",
            "position": 1,
        },
        {
            "kind": "canonical_history", "message_id": "assistant-1",
            "component": "persisted_tool_protocol", "protocol_index": 1, "role": "tool",
            "position": 1,
        },
        {"kind": "canonical_history", "message_id": "assistant-1", "role": "assistant", "position": 1},
        {"kind": "canonical_history", "message_id": "user-2", "role": "user", "position": 2},
        {"kind": "canonical_history", "message_id": "assistant-2", "role": "assistant", "position": 3},
        {
            "kind": "canonical_history", "message_id": "current-user", "role": "user",
            "position": 4, "selection_kind": "current_user",
        },
        {"kind": "active_turn_addition", "message_index": 8, "role": "assistant"},
        {"kind": "active_turn_addition", "message_index": 9, "role": "tool"},
    ]
    return messages, provenance


def prepare_event():
    messages, provenance = candidate()
    return {
        "type": "context_prepare",
        "turn_id": "turn-policy",
        "stage_id": "stage-1",
        "stage_sequence": 1,
        "candidate_revision": 0,
        "conversation_id": "conversation-policy",
        "source_manifest": manifest(),
        "messages": messages,
        "provenance": provenance,
        "instructions": {"messages": [{"role": "system", "content": "request instruction"}]},
        "request_config": {"generation": {"max_tokens": 20}, "tools": []},
        "dependencies": {"items": []},
    }


def validation(*, model_positions=170, server_tokens=999, stage="stage-1", sequence=1, revision=0):
    return {
        "type": "context_validate",
        "turn_id": "turn-policy",
        "stage_id": stage,
        "stage_sequence": sequence,
        "candidate_revision": revision,
        "server_token_count": server_tokens,
        "model_position_count": model_positions,
        "slot_context_capacity": 200,
        "output_token_limit": 20,
        "modality": "multimodal",
        "mtmd_used": True,
        "media_position_count": None,
    }


def test_budget_uses_ceiling_safety_margin_and_exact_boundary():
    budget, margin = usable_input_budget(
        slot_context_capacity=200,
        output_token_limit=20,
        safety_margin_percent=5.1,
    )
    assert margin == 11
    assert budget == 169
    assert validate_measurements(validation(model_positions=169))["model_position_count"] == 169


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("model_position_count", True),
        ("server_token_count", -1),
        ("slot_context_capacity", 0),
        ("output_token_limit", -1),
        ("output_token_limit", True),
        ("modality", "unknown"),
        ("mtmd_used", 1),
        ("media_position_count", -1),
    ],
)
def test_invalid_native_measurements_are_rejected(field, value):
    event = validation()
    event[field] = value
    with pytest.raises(ContextPolicyInputError):
        validate_measurements(event)


def test_oldest_first_removal_groups_persisted_tool_protocol_with_assistant_turn():
    messages, provenance = candidate()
    turn = choose_oldest_removable_turn(
        messages=messages,
        provenance=provenance,
        source_manifest=manifest(),
        history_retention="maximum",
        protected_recent_turns=0,
    )
    assert turn == ("user-1", "assistant-1")

    revised_messages, revised_provenance = revised_candidate_without_turn(
        messages, provenance, turn
    )
    assert len(revised_messages) == len(revised_provenance)
    assert [item.get("message_id") for item in revised_provenance if item["kind"] == "canonical_history"] == [
        "user-2", "assistant-2", "current-user"
    ]
    assert revised_messages[0] == messages[0]
    assert revised_messages[-3:] == messages[-3:]


def test_protect_recent_keeps_latest_completed_exchange_ineligible_for_removal():
    messages, provenance = candidate()
    assert choose_oldest_removable_turn(
        messages=messages,
        provenance=provenance,
        source_manifest=manifest(),
        history_retention="protect_recent",
        protected_recent_turns=1,
    ) == ("user-1", "assistant-1")


def test_managed_session_revises_oldest_turn_then_accepts_fresh_measurement():
    store = ManagedContextSessionStore(safety_margin_percent=5.0)
    event = prepare_event()
    store.handle_event(41, event)

    revised = store.handle_event(41, validation(model_positions=171))
    assert revised["decision"] == "revise"
    assert len(revised["messages"]) == len(revised["provenance"])
    assert [item.get("message_id") for item in revised["provenance"] if item["kind"] == "canonical_history"] == [
        "user-2", "assistant-2", "current-user"
    ]
    assert revised["messages"][0] == {"role": "system", "content": "request instruction"}
    assert revised["messages"][-3:] == event["messages"][-3:]

    snapshot = store.get_session("turn-policy")
    assert snapshot["candidate_revision"] == 1
    assert snapshot["compacted_turn_count"] == 1
    assert snapshot["source_manifest"] == event["source_manifest"]

    accepted = store.handle_event(41, validation(model_positions=170, revision=1))
    assert accepted == {"decision": "accept"}


def test_compaction_repeats_one_complete_turn_per_native_validation_until_exhausted():
    store = ManagedContextSessionStore(safety_margin_percent=5.0)
    store.handle_event(41, prepare_event())

    first = store.handle_event(41, validation(model_positions=171))
    assert first["decision"] == "revise"
    second = store.handle_event(41, validation(model_positions=171, revision=1))
    assert second["decision"] == "revise"
    assert [item.get("message_id") for item in second["provenance"] if item["kind"] == "canonical_history"] == [
        "current-user"
    ]

    third = store.handle_event(41, validation(model_positions=171, revision=2))
    assert third["decision"] == "fail"
    assert third["error"]["code"] == "context_budget_exceeded"
    snapshot = store.get_session("turn-policy")
    assert snapshot["candidate_revision"] == 2
    assert snapshot["compacted_turn_count"] == 2
    assert snapshot["source_manifest"] == manifest()


def test_incomplete_historical_exchange_is_never_selected_for_compaction():
    source = manifest()
    source["messages"][1]["turn_outcome"] = "partial"
    messages, provenance = candidate()
    assert choose_oldest_removable_turn(
        messages=messages,
        provenance=provenance,
        source_manifest=source,
        history_retention="maximum",
        protected_recent_turns=0,
    ) == ("user-2", "assistant-2")


def test_exact_budget_boundary_accepts_even_when_server_token_count_is_larger():
    store = ManagedContextSessionStore(safety_margin_percent=5.0)
    store.handle_event(41, prepare_event())
    assert store.handle_event(
        41, validation(model_positions=170, server_tokens=5000)
    ) == {"decision": "accept"}


def test_mandatory_content_over_budget_returns_typed_failure_with_numeric_diagnostics():
    store = ManagedContextSessionStore(safety_margin_percent=5.0)
    event = prepare_event()
    event["source_manifest"] = {
        "messages": [{
            "message_id": "current-user", "position": 4, "role": "user",
            "selection_kind": "current_user",
        }],
        "dependencies": [],
    }
    event["messages"] = [
        {"role": "system", "content": "instruction"},
        {"role": "user", "content": "current question"},
        {"role": "assistant", "content": "active turn response"},
    ]
    event["provenance"] = [
        {"kind": "request_instruction", "instruction_index": 0, "role": "system"},
        {"kind": "canonical_history", "message_id": "current-user", "position": 4, "role": "user"},
        {"kind": "active_turn_addition", "message_index": 2, "role": "assistant"},
    ]
    store.handle_event(41, event)

    result = store.handle_event(41, validation(model_positions=171))
    assert result["decision"] == "fail"
    assert result["error"]["code"] == "context_budget_exceeded"
    assert result["error"]["details"] == {
        "model_position_count": 171,
        "usable_input_budget": 170,
        "slot_context_capacity": 200,
        "output_token_limit": 20,
        "safety_margin_tokens": 10,
        "protected_recent_turns": 0,
        "compacted_turn_count": 0,
    }


def test_protected_recent_turns_cause_budget_failure_when_only_protected_history_remains():
    store = ManagedContextSessionStore(
        safety_margin_percent=5.0,
        history_retention="protect_recent",
        protected_recent_turns=2,
    )
    store.handle_event(41, prepare_event())
    first = store.handle_event(41, validation(model_positions=171))
    assert first["decision"] == "revise"
    second = store.handle_event(41, validation(model_positions=171, revision=1))
    assert second["decision"] == "fail"
    assert second["error"]["code"] == "context_budget_exceeded"


def test_invalid_measurement_returns_typed_failure_without_revision():
    store = ManagedContextSessionStore()
    store.handle_event(41, prepare_event())
    result = store.handle_event(41, validation(model_positions=True))
    assert result["decision"] == "fail"
    assert result["error"]["code"] == "context_measurement_invalid"
    assert store.get_session("turn-policy")["candidate_revision"] == 0


def test_policy_settings_are_pinned_across_tool_continuation_stages():
    store = ManagedContextSessionStore(safety_margin_percent=5.0)
    first = prepare_event()
    store.handle_event(41, first)
    store._policy["safety_margin_percent"] = 50.0
    second = copy.deepcopy(first)
    second["stage_id"] = "stage-2"
    second["stage_sequence"] = 2
    second["messages"] = first["messages"] + [
        {"role": "assistant", "tool_calls": [{"id": "call"}]},
        {"role": "tool", "tool_call_id": "call", "content": "result"},
    ]
    second["provenance"] = first["provenance"] + [
        {"kind": "active_turn_addition", "message_index": 10, "role": "assistant"},
        {"kind": "active_turn_addition", "message_index": 11, "role": "tool"},
    ]
    store.handle_event(41, second)
    snapshot = store.get_session("turn-policy")
    assert snapshot["policy"]["safety_margin_percent"] == 5.0
