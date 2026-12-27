from __future__ import annotations

import copy

import pytest

from vramd.worker.context_policy import (
    ContextPolicyInputError,
    choose_oldest_removable_message,
    revised_candidate_without_message,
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
    "margin_percent",
    [True, -0.01, 100.01, float("nan"), float("inf"), float("-inf")],
)
def test_invalid_safety_margin_settings_are_rejected(margin_percent):
    with pytest.raises(ContextPolicyInputError, match="safety margin"):
        usable_input_budget(
            slot_context_capacity=200,
            output_token_limit=20,
            safety_margin_percent=margin_percent,
        )


def test_output_reservation_and_rounded_safety_margin_define_input_budget():
    budget, margin = usable_input_budget(
        slot_context_capacity=200,
        output_token_limit=64,
        safety_margin_percent=5.1,
    )
    assert margin == 11
    assert budget == 125


def test_reasoning_budget_is_not_added_to_the_native_output_reservation():
    store = ManagedContextSessionStore(safety_margin_percent=5.0)
    event = prepare_event()
    event["request_config"]["generation"] = {
        "max_tokens": 20,
        "reasoning_budget_tokens": 12,
    }
    store.handle_event(41, event)

    decision = store.handle_event(
        41,
        validation(model_positions=170, server_tokens=5000),
    )

    assert decision == {"decision": "accept"}
    snapshot = store.get_session("turn-policy")
    assert snapshot["request_config"]["generation"] == {
        "max_tokens": 20,
        "reasoning_budget_tokens": 12,
    }
    assert snapshot["last_budget"] == {
        "usable_input_budget": 170,
        "safety_margin_tokens": 10,
        "requested_output_token_limit": 20,
        "effective_output_token_limit": 20,
    }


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


def test_oldest_first_removal_trims_exactly_one_history_message_and_its_protocol():
    messages, provenance = candidate()
    message_id = choose_oldest_removable_message(
        messages=messages,
        provenance=provenance,
        source_manifest=manifest(),
        history_retention="maximum",
        protected_recent_turns=0,
    )
    assert message_id == "user-1"

    revised_messages, revised_provenance = revised_candidate_without_message(
        messages, provenance, message_id
    )
    assert len(revised_messages) == len(revised_provenance)
    assert [item.get("message_id") for item in revised_provenance
            if item.get("kind") == "canonical_history"] == [
        "assistant-1", "assistant-1", "assistant-1",
        "user-2", "assistant-2", "current-user",
    ]
    assert revised_messages[0] == messages[0]
    assert revised_messages[1:] == messages[2:]
    assert all(
        item["message_index"] == index
        for index, item in enumerate(revised_provenance)
        if item["kind"] == "active_turn_addition"
    )

    # The next retry removes the next oldest message, even though it is an
    # assistant message with persisted Tool protocol components.
    next_id = choose_oldest_removable_message(
        messages=revised_messages,
        provenance=revised_provenance,
        source_manifest=manifest(),
        history_retention="maximum",
        protected_recent_turns=0,
    )
    assert next_id == "assistant-1"
    next_messages, next_provenance = revised_candidate_without_message(
        revised_messages, revised_provenance, next_id
    )
    assert [item.get("message_id") for item in next_provenance
            if item.get("kind") == "canonical_history"] == [
        "user-2", "assistant-2", "current-user",
    ]
    assert next_messages[1:3] == messages[5:7]


def test_protect_recent_still_removes_one_oldest_message_not_a_whole_turn():
    messages, provenance = candidate()
    assert choose_oldest_removable_message(
        messages=messages,
        provenance=provenance,
        source_manifest=manifest(),
        history_retention="protect_recent",
        protected_recent_turns=1,
    ) == "user-1"


def test_managed_session_revises_one_oldest_message_then_accepts_fresh_measurement():
    store = ManagedContextSessionStore(
        safety_margin_percent=5.0,
        summarization_enabled=True,
    )
    event = prepare_event()
    store.handle_event(41, event)

    revised = store.handle_event(41, validation(model_positions=191))
    assert revised["decision"] == "revise"
    assert len(revised["messages"]) == len(revised["provenance"])
    assert [item.get("message_id") for item in revised["provenance"]
            if item["kind"] == "canonical_history"] == [
        "assistant-1", "assistant-1", "assistant-1",
        "user-2", "assistant-2", "current-user",
    ]
    assert revised["messages"][0] == {"role": "system", "content": "request instruction"}
    assert revised["messages"][1:] == event["messages"][2:]

    snapshot = store.get_session("turn-policy")
    assert snapshot["candidate_revision"] == 1
    assert snapshot["compacted_message_ids"] == ["user-1"]
    assert snapshot["source_manifest"] == event["source_manifest"]

    accepted = store.handle_event(41, validation(model_positions=170, revision=1))
    assert accepted == {"decision": "accept"}


def test_compaction_repeats_one_history_message_per_native_validation_until_exhausted():
    store = ManagedContextSessionStore(
        safety_margin_percent=5.0,
        summarization_enabled=True,
    )
    store.handle_event(41, prepare_event())

    first = store.handle_event(41, validation(model_positions=191))
    assert first["decision"] == "revise"
    assert first["provenance"][1]["message_id"] == "assistant-1"
    second = store.handle_event(41, validation(model_positions=191, revision=1))
    assert second["decision"] == "revise"
    assert [item.get("message_id") for item in second["provenance"]
            if item["kind"] == "canonical_history"] == [
        "user-2", "assistant-2", "current-user",
    ]

    third = store.handle_event(41, validation(model_positions=191, revision=2))
    assert third["decision"] == "revise"
    assert [item.get("message_id") for item in third["provenance"]
            if item["kind"] == "canonical_history"] == [
        "assistant-2", "current-user",
    ]

    snapshot = store.get_session("turn-policy")
    assert snapshot["candidate_revision"] == 3
    assert snapshot["compacted_message_ids"] == [
        "user-1", "assistant-1", "user-2",
    ]
    assert snapshot["source_manifest"] == manifest()


def test_unanswered_historical_user_message_is_trimmed_as_one_message():
    source = {
        "messages": [
            {
                "message_id": "unanswered-user", "position": 0, "role": "user",
                "selection_kind": "eligible_historical_turn_member",
            },
            {
                "message_id": "current-user", "position": 1, "role": "user",
                "selection_kind": "current_user",
            },
        ],
        "dependencies": [],
    }
    messages = [
        {"role": "user", "content": "An unanswered historical question."},
        {"role": "user", "content": "The current question."},
    ]
    provenance = [
        {"kind": "canonical_history", "message_id": "unanswered-user", "role": "user", "position": 0},
        {"kind": "canonical_history", "message_id": "current-user", "role": "user", "position": 1, "selection_kind": "current_user"},
    ]
    message_id = choose_oldest_removable_message(
        messages=messages,
        provenance=provenance,
        source_manifest=source,
        history_retention="maximum",
        protected_recent_turns=0,
    )
    assert message_id == "unanswered-user"
    revised_messages, revised_provenance = revised_candidate_without_message(
        messages, provenance, message_id
    )
    assert revised_messages == [messages[1]]
    assert revised_provenance == [provenance[1]]



def test_canonical_production_session_trims_one_oldest_message_before_summary_fallbacks():
    turn_id = "turn-canonical-message-trim"
    conversation_id = "conversation-canonical-message-trim"
    source = manifest()
    canonical_manifest = {
        "conversation_id": conversation_id,
        "timeline_generation": 1,
        "messages": [
            {
                "message_id": row["message_id"],
                "position": row["position"],
                "role": row["role"],
            }
            for row in source["messages"]
        ],
        "dependencies": [],
    }
    canonical_rows = [
        {"id": row["message_id"], "role": row["role"], "content": row["message_id"]}
        for row in source["messages"]
    ]
    event = prepare_event()
    event["turn_id"] = turn_id
    event["conversation_id"] = conversation_id
    event["canonical_history_source_manifest"] = canonical_manifest
    event["source_manifest"] = source

    store = ManagedContextSessionStore(safety_margin_percent=5.0, summarization_enabled=True)
    store.register_canonical_history_source(
        turn_id,
        {"manifest": canonical_manifest, "messages": canonical_rows},
    )
    store.handle_event(41, event)

    first = store.handle_event(41, {
        **validation(model_positions=191),
        "turn_id": turn_id,
    })
    assert first["decision"] == "revise"
    assert first["provenance"][1]["message_id"] == "assistant-1"
    assert first["messages"][1:] == event["messages"][2:]

    second = store.handle_event(41, {
        **validation(model_positions=191, revision=1),
        "turn_id": turn_id,
    })
    assert second["decision"] == "revise"
    assert second["provenance"][1]["message_id"] == "user-2"
    assert second["messages"][1:] == event["messages"][5:]

    snapshot = store.get_session(turn_id)
    assert snapshot["compacted_message_ids"] == ["user-1", "assistant-1"]
    assert snapshot["canonical_history_source_messages"] == canonical_rows
    assert snapshot["source_manifest"] == source


def test_exact_budget_boundary_accepts_without_revising_the_candidate():
    store = ManagedContextSessionStore(safety_margin_percent=5.0)
    event = prepare_event()
    store.handle_event(41, event)

    assert store.handle_event(
        41, validation(model_positions=170, server_tokens=5000)
    ) == {"decision": "accept"}

    snapshot = store.get_session("turn-policy")
    assert snapshot["candidate_revision"] == 0
    assert snapshot["messages"] == event["messages"]
    assert snapshot["provenance"] == event["provenance"]


def test_mandatory_content_with_no_safe_output_budget_returns_typed_failure_with_numeric_diagnostics():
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

    result = store.handle_event(41, validation(model_positions=191))
    assert result["decision"] == "fail"
    assert result["error"]["code"] == "context_budget_exceeded"
    assert result["error"]["details"] == {
        "model_position_count": 191,
        "usable_input_budget": 170,
        "slot_context_capacity": 200,
        "output_token_limit": 20,
        "safety_margin_tokens": 10,
        "protected_recent_turns": 0,
        "compacted_message_count": 0,
    }


def test_output_reservation_is_reduced_before_history_is_trimmed():
    store = ManagedContextSessionStore(
        safety_margin_percent=5.0,
        summarization_enabled=True,
    )
    store.handle_event(41, prepare_event())

    accepted = store.handle_event(41, validation(model_positions=171))

    assert accepted == {
        "decision": "accept",
        "effective_output_token_limit": 19,
    }
    snapshot = store.get_session("turn-policy")
    assert snapshot["candidate_revision"] == 0
    assert snapshot["compacted_message_ids"] == []
    assert snapshot["last_budget"]["requested_output_token_limit"] == 20
    assert snapshot["last_budget"]["effective_output_token_limit"] == 19


def test_protected_recent_turns_still_trim_old_messages_one_at_a_time():
    store = ManagedContextSessionStore(
        safety_margin_percent=5.0,
        history_retention="protect_recent",
        protected_recent_turns=1,
        summarization_enabled=True,
    )
    store.handle_event(41, prepare_event())
    first = store.handle_event(41, validation(model_positions=191))
    assert first["decision"] == "revise"
    assert first["provenance"][1]["message_id"] == "assistant-1"
    second = store.handle_event(41, validation(model_positions=191, revision=1))
    assert second["decision"] == "revise"
    third = store.handle_event(41, validation(model_positions=191, revision=2))
    assert third["decision"] == "fail"
    assert third["error"]["code"] == "context_budget_exceeded"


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
    second["active_tool_results"] = [{
        "tool_call_id": "call", "status": "completed",
    }]
    store.handle_event(41, second)
    snapshot = store.get_session("turn-policy")
    assert snapshot["policy"]["safety_margin_percent"] == 5.0
