from __future__ import annotations

import copy
import json
import threading
from collections.abc import Mapping

import pytest

from vramd.worker.context_session import (
    ContextSessionError,
    ManagedContextSessionStore,
)
from vramd.context.summarization import (
    ContextSummaryArtifact,
    ContextSummarizer,
    historical_chat_source_identity,
)
from vramd.inference.base import InferenceCancelledError, InferenceResult



def prepare_event(
    turn_id="turn-1",
    *,
    stage_id="stage-1",
    stage_sequence=1,
    messages=None,
    provenance=None,
    source_manifest=None,
    summary_source_manifest=None,
):
    return {
        "type": "context_prepare",
        "turn_id": turn_id,
        "stage_id": stage_id,
        "stage_sequence": stage_sequence,
        "candidate_revision": 0,
        "conversation_id": f"conversation-{turn_id}",
        "source_manifest": source_manifest or {
            "messages": [{
                "message_id": f"source-{turn_id}",
                "position": 0,
                "role": "user",
                "selection_kind": "current_user",
            }],
            "dependencies": [],
        },
        "summary_source_manifest": summary_source_manifest,
        "messages": messages if messages is not None else [
            {"role": "user", "content": f"request for {turn_id}"}
        ],
        "provenance": provenance if provenance is not None else [
            {"kind": "canonical_history", "message_id": f"source-{turn_id}", "position": 0}
        ],
        "request_config": {"generation": {"max_tokens": 64}, "tools": []},
    }


def validate_event(
    turn_id="turn-1",
    *,
    stage_id="stage-1",
    stage_sequence=1,
    revision=0,
    model_position_count=15,
):
    return {
        "type": "context_validate",
        "turn_id": turn_id,
        "stage_id": stage_id,
        "stage_sequence": stage_sequence,
        "candidate_revision": revision,
        "server_token_count": 12,
        "model_position_count": model_position_count,
        "slot_context_capacity": 2048,
        "output_token_limit": 64,
        "modality": "text",
        "mtmd_used": False,
        "media_position_count": None,
    }



def test_context_validation_reduces_output_reserve_before_trimming_history():
    store = ManagedContextSessionStore(summarization_enabled=True)
    store.handle_event(41, prepare_event())

    event = validate_event(model_position_count=11)
    event["output_token_limit"] = 4095

    decision = store.handle_event(41, event)

    assert decision == {
        "decision": "accept",
        "effective_output_token_limit": 1934,
    }
    snapshot = store.get_session("turn-1")
    assert snapshot["messages"] == [
        {"role": "user", "content": "request for turn-1"}
    ]
    assert snapshot["compacted_message_count"] == 0
    assert snapshot["last_budget"]["requested_output_token_limit"] == 4095
    assert snapshot["last_budget"]["effective_output_token_limit"] == 1934
    assert snapshot["last_budget"]["usable_input_budget"] == -2150
    assert snapshot["last_budget"]["safety_margin_tokens"] == 103


def test_tool_continuation_provenance_is_derived_by_context_manager():
    store = ManagedContextSessionStore()
    turn_id = "turn-tool-context"
    system_message = {"role": "system", "content": "Keep the answer concise."}
    first_event = prepare_event(
        turn_id,
        messages=[
            system_message,
            {"role": "user", "content": f"request for {turn_id}"},
        ],
        provenance=[
            {"kind": "request_instruction", "instruction_index": 0, "role": "system"},
            {"kind": "canonical_history", "message_id": f"source-{turn_id}", "position": 0},
        ],
    )
    dependency = {"kind": "image_attachment", "source_id": "image-1"}
    first_event["source_manifest"]["dependencies"] = [dependency]
    first_event["instructions"] = {"messages": [{"role": "system", "content": "wrong"}]}
    first_event["dependencies"] = {"items": []}
    prepared = store.handle_event(91, first_event)

    call_message = {
        "role": "assistant",
        "content": None,
        "tool_calls": [{
            "id": "call-context-1",
            "type": "function",
            "function": {"name": "lookup", "arguments": "{}"},
        }],
    }
    result_message = {
        "role": "tool",
        "tool_call_id": "call-context-1",
        "content": "Tool result payload",
    }
    continuation = prepare_event(
        turn_id,
        stage_id="stage-2",
        stage_sequence=2,
        messages=prepared["messages"] + [call_message, result_message],
        provenance=prepared["provenance"],
        source_manifest=first_event["source_manifest"],
    )
    continuation["active_tool_results"] = [{
        "tool_call_id": "call-context-1",
        "status": "completed",
    }]

    outcome = store.handle_event(91, continuation)

    assert len(outcome["messages"]) == 4
    assert outcome["provenance"][-2:] == [
        {
            "kind": "active_turn_addition",
            "origin": "native_tool_call",
            "turn_id": turn_id,
            "message_index": 2,
            "role": "assistant",
            "tool_call_ids": ["call-context-1"],
        },
        {
            "kind": "active_turn_addition",
            "origin": "native_tool_result",
            "turn_id": turn_id,
            "status": "completed",
            "summary_enabled": False,
            "message_index": 3,
            "role": "tool",
            "tool_call_ids": ["call-context-1"],
        },
    ]
    snapshot = store.get_session(turn_id)
    assert snapshot["active_tool_result_sources"]["call-context-1"]["tool_name"] == "lookup"
    assert snapshot["instructions"] == {"messages": [system_message]}
    assert snapshot["dependencies"] == {"items": [dependency]}


def test_message_summary_strategy_uses_summaries_for_history_and_full_current_user_message(caplog):
    caplog.set_level("DEBUG")

    class MessageSummaryPersistence:
        def __init__(self):
            self.load_calls = []

        def load_message_summary(self, message_id, source_fingerprint):
            self.load_calls.append(message_id)
            return {
                "old-user": "Summary of the earlier user request.",
                "old-assistant": "Summary of the earlier assistant answer.",
            }.get(message_id)

    messages = [
        {"role": "user", "content": "FULL OLD USER PROMPT"},
        {"role": "assistant", "content": "FULL OLD ASSISTANT ANSWER"},
        {"role": "user", "content": "FULL CURRENT USER PROMPT"},
    ]
    provenance = [
        {
            "kind": "canonical_history", "message_id": "old-user",
            "source_fingerprint": "1" * 64,
            "selection_kind": "eligible_historical_turn_member", "role": "user",
        },
        {
            "kind": "canonical_history", "message_id": "old-assistant",
            "source_fingerprint": "2" * 64,
            "selection_kind": "eligible_historical_turn_member", "role": "assistant",
        },
        {
            "kind": "canonical_history", "message_id": "current-user",
            "source_fingerprint": "3" * 64,
            "selection_kind": "current_user", "role": "user",
        },
    ]
    source_manifest = {
        "messages": [
            {
                "message_id": item["message_id"],
                "position": index,
                "role": item["role"],
                "selection_kind": item["selection_kind"],
            }
            for index, item in enumerate(provenance)
        ],
        "dependencies": [],
    }
    persistence = MessageSummaryPersistence()
    store = ManagedContextSessionStore(
        summary_persistence=persistence,
        message_summaries_enabled=True,
    )
    prepared = store.handle_event(91, prepare_event(
        "turn-message-summaries",
        messages=messages,
        provenance=provenance,
        source_manifest=source_manifest,
    ))

    assert prepared["messages"] == messages
    assert prepared["provenance"] == provenance
    assert persistence.load_calls == []
    snapshot = store.get_session("turn-message-summaries")
    assert snapshot["per_message_summary_lookup_attempted"] is False

    revised = store.handle_event(
        91,
        validate_event("turn-message-summaries", model_position_count=2000),
    )

    assert revised["decision"] == "revise"
    assert [item["content"] for item in revised["messages"]] == [
        "Summary of the earlier user request.",
        "Summary of the earlier assistant answer.",
        "FULL CURRENT USER PROMPT",
    ]
    assert [item["kind"] for item in revised["provenance"]] == [
        "message_summary", "message_summary", "canonical_history",
    ]
    snapshot = store.get_session("turn-message-summaries")
    assert snapshot["original_messages"] == messages
    assert snapshot["per_message_summary_lookup_attempted"] is True
    assert snapshot["per_message_summary_checked_ids"] == ["old-user", "old-assistant"]
    assert snapshot["per_message_summary_hit_ids"] == ["old-user", "old-assistant"]
    assert snapshot["per_message_summary_missing_ids"] == []
    assert snapshot["per_message_summary_substituted_ids"] == ["old-user", "old-assistant"]
    assert persistence.load_calls == ["old-user", "old-assistant"]
    assert "phase=per_message_summary_lookup" in caplog.text
    assert "substituted_ids=old-user,old-assistant" in caplog.text

def test_message_summary_strategy_accepts_candidate_that_already_fits(caplog):
    caplog.set_level("DEBUG")
    class MessageSummaryPersistence:
        def __init__(self):
            self.load_calls = []

        def load_message_summary(self, message_id, source_fingerprint):
            self.load_calls.append(message_id)
            return f"Summary for {message_id}."

    persistence = MessageSummaryPersistence()
    messages = [
        {"role": "user", "content": "Oldest full user prompt"},
        {"role": "assistant", "content": "Oldest full assistant answer"},
        {"role": "user", "content": "Current full user prompt"},
    ]
    provenance = [
        {
            "kind": "canonical_history", "message_id": "old-user",
            "source_fingerprint": "1" * 64,
            "selection_kind": "eligible_historical_turn_member", "role": "user",
        },
        {
            "kind": "canonical_history", "message_id": "old-assistant",
            "source_fingerprint": "2" * 64,
            "selection_kind": "eligible_historical_turn_member", "role": "assistant",
        },
        {
            "kind": "canonical_history", "message_id": "current-user",
            "source_fingerprint": "3" * 64,
            "selection_kind": "current_user", "role": "user",
        },
    ]
    source_manifest = {
        "messages": [
            {
                "message_id": item["message_id"],
                "position": index,
                "role": item["role"],
                "selection_kind": item["selection_kind"],
            }
            for index, item in enumerate(provenance)
        ],
        "dependencies": [],
    }
    store = ManagedContextSessionStore(
        summary_persistence=persistence,
        message_summaries_enabled=True,
        message_summary_aggregation_enabled=True,
    )
    store.handle_event(92, prepare_event(
        "turn-message-fit",
        messages=messages,
        provenance=provenance,
        source_manifest=source_manifest,
    ))

    result = store.handle_event(
        92,
        validate_event("turn-message-fit", model_position_count=1000),
    )

    assert result == {"decision": "accept"}
    snapshot = store.get_session("turn-message-fit")
    assert snapshot["messages"] == messages
    assert snapshot["provenance"] == provenance
    assert snapshot["per_message_summary_lookup_attempted"] is False
    assert snapshot["per_message_summary_checked_ids"] == []
    assert persistence.load_calls == []
    assert snapshot["message_summary_aggregation_applied"] is False
    assert snapshot["compacted_message_ids"] == []
    assert "phase=inference_context_ready" in caplog.text
    assert "summary_message_ids=" in caplog.text
    assert "current_user_message_ids=current-user" in caplog.text


def test_message_summary_strategy_trims_oldest_summary_using_normal_history_policy(caplog):
    caplog.set_level("DEBUG")
    class MessageSummaryPersistence:
        def load_message_summary(self, message_id, source_fingerprint):
            return f"Summary for {message_id}."

    messages = [
        {"role": "user", "content": "Oldest full user prompt"},
        {"role": "assistant", "content": "Oldest full assistant answer"},
        {"role": "user", "content": "Current full user prompt"},
    ]
    provenance = [
        {
            "kind": "canonical_history", "message_id": "old-user",
            "source_fingerprint": "1" * 64,
            "selection_kind": "eligible_historical_turn_member", "role": "user",
        },
        {
            "kind": "canonical_history", "message_id": "old-assistant",
            "source_fingerprint": "2" * 64,
            "selection_kind": "eligible_historical_turn_member", "role": "assistant",
        },
        {
            "kind": "canonical_history", "message_id": "current-user",
            "source_fingerprint": "3" * 64,
            "selection_kind": "current_user", "role": "user",
        },
    ]
    source_manifest = {
        "messages": [
            {
                "message_id": item["message_id"],
                "position": index,
                "role": item["role"],
                "selection_kind": item["selection_kind"],
            }
            for index, item in enumerate(provenance)
        ],
        "dependencies": [],
    }
    store = ManagedContextSessionStore(
        summary_persistence=MessageSummaryPersistence(),
        message_summaries_enabled=True,
    )
    store.handle_event(92, prepare_event(
        "turn-message-trim",
        messages=messages,
        provenance=provenance,
        source_manifest=source_manifest,
    ))

    first = store.handle_event(
        92,
        validate_event("turn-message-trim", model_position_count=2000),
    )
    assert first["decision"] == "revise"
    assert [item["content"] for item in first["messages"]] == [
        "Summary for old-user.",
        "Summary for old-assistant.",
        "Current full user prompt",
    ]
    assert [item["kind"] for item in first["provenance"]] == [
        "message_summary", "message_summary", "canonical_history",
    ]
    assert store.get_session("turn-message-trim")["compacted_message_ids"] == []

    second = store.handle_event(
        92,
        validate_event("turn-message-trim", revision=1, model_position_count=2000),
    )
    assert second["decision"] == "revise"
    assert [item["content"] for item in second["messages"]] == [
        "Summary for old-assistant.",
        "Current full user prompt",
    ]
    assert store.get_session("turn-message-trim")["compacted_message_ids"] == ["old-user"]
    assert "removed_message=old-user removed_representation=message_summary" in caplog.text
    assert "remaining_summary_message_ids=old-assistant" in caplog.text

    third = store.handle_event(
        92,
        validate_event("turn-message-trim", revision=2, model_position_count=2000),
    )
    assert third["decision"] == "revise"
    assert third["messages"] == [{"role": "user", "content": "Current full user prompt"}]
    assert third["provenance"] == [provenance[2]]
    assert store.get_session("turn-message-trim")["compacted_message_ids"] == [
        "old-user", "old-assistant",
    ]

    fourth = store.handle_event(
        92,
        validate_event("turn-message-trim", revision=3, model_position_count=2000),
    )
    assert fourth["decision"] == "fail"
    snapshot = store.get_session("turn-message-trim")
    assert snapshot["original_messages"] == messages
    assert snapshot["messages"] == third["messages"]
    assert snapshot["compacted_message_ids"] == ["old-user", "old-assistant"]


def test_message_summary_strategy_keeps_original_when_stored_summary_is_missing():
    class MessageSummaryPersistence:
        def load_message_summary(self, message_id, source_fingerprint):
            return None

    messages = [
        {"role": "user", "content": "Original historical user message"},
        {"role": "user", "content": "Current user message"},
    ]
    provenance = [
        {
            "kind": "canonical_history", "message_id": "old-user",
            "source_fingerprint": "1" * 64,
            "selection_kind": "eligible_historical_turn_member", "role": "user",
        },
        {
            "kind": "canonical_history", "message_id": "current-user",
            "source_fingerprint": "2" * 64,
            "selection_kind": "current_user", "role": "user",
        },
    ]
    source_manifest = {
        "messages": [
            {
                "message_id": item["message_id"],
                "position": index,
                "role": item["role"],
                "selection_kind": item["selection_kind"],
            }
            for index, item in enumerate(provenance)
        ],
        "dependencies": [],
    }
    store = ManagedContextSessionStore(
        summary_persistence=MessageSummaryPersistence(),
        message_summaries_enabled=True,
    )

    prepared = store.handle_event(93, prepare_event(
        "turn-summary-missing",
        messages=messages,
        provenance=provenance,
        source_manifest=source_manifest,
    ))

    assert prepared["messages"] == messages
    assert prepared["provenance"] == provenance
    snapshot = store.get_session("turn-summary-missing")
    assert snapshot["per_message_summary_lookup_attempted"] is False
    assert snapshot["per_message_summary_checked_ids"] == []
    assert snapshot["per_message_summary_hit_ids"] == []
    assert snapshot["per_message_summary_missing_ids"] == []
    assert snapshot["per_message_summary_substituted_ids"] == []
    result = store.handle_event(
        93,
        validate_event("turn-summary-missing", model_position_count=2000),
    )
    assert result["decision"] == "revise"
    snapshot = store.get_session("turn-summary-missing")
    assert snapshot["per_message_summary_lookup_attempted"] is True
    assert snapshot["per_message_summary_checked_ids"] == ["old-user"]
    assert snapshot["per_message_summary_hit_ids"] == []
    assert snapshot["per_message_summary_missing_ids"] == ["old-user"]
    assert snapshot["original_messages"] == messages
    assert result["messages"] == [messages[-1]]


def test_managed_session_retains_detached_candidate_and_pinned_request_context():
    store = ManagedContextSessionStore()
    event = prepare_event(
        messages=[
            {"role": "system", "content": "Follow the request instructions."},
            {"role": "user", "content": "request for turn-1"},
        ],
        provenance=[
            {"kind": "request_instruction", "instruction_index": 0, "role": "system"},
            {"kind": "canonical_history", "message_id": "source-turn-1", "position": 0},
        ],
    )
    outcome = store.handle_event(41, event)

    assert outcome == {
        "outcome": "ready",
        "messages": event["messages"],
        "provenance": event["provenance"],
    }
    assert outcome["messages"] is not event["messages"]
    assert outcome["provenance"] is not event["provenance"]

    event["messages"][0]["content"] = "mutated by caller"
    snapshot = store.get_session("turn-1")
    assert snapshot["messages"][0]["content"] == "Follow the request instructions."
    assert snapshot["messages"][1]["content"] == "request for turn-1"
    assert snapshot["model_turn_request_id"] == 41
    assert snapshot["source_manifest"]["messages"][0]["message_id"] == "source-turn-1"
    assert snapshot["instructions"]["messages"][0]["role"] == "system"
    assert snapshot["request_config"]["generation"]["max_tokens"] == 64
    assert snapshot["dependencies"] == {"items": []}



def test_managed_session_pins_historical_summary_source_separately_from_request_source():
    store = ManagedContextSessionStore()
    first = prepare_event(summary_source_manifest={
        "messages": [{"message_id": "history-user", "position": 0}],
        "dependencies": [{"kind": "image_attachment", "source_id": "image-1"}],
    })
    store.handle_event(1, first)

    snapshot = store.get_session("turn-1")
    assert snapshot["source_manifest"] == first["source_manifest"]
    assert snapshot["summary_source_manifest"] == first["summary_source_manifest"]

    changed_summary_source = copy.deepcopy(first["summary_source_manifest"])
    changed_summary_source["messages"][0]["message_id"] = "different-history"
    with pytest.raises(ContextSessionError, match="pinned Context source changed"):
        store.handle_event(1, prepare_event(
            stage_id="stage-2",
            stage_sequence=2,
            source_manifest=first["source_manifest"],
            summary_source_manifest=changed_summary_source,
        ))

    # The full request source and historical-only summary coverage are
    # independently pinned; omitting summary coverage is also a source change.
    with pytest.raises(ContextSessionError, match="pinned Context source changed"):
        store.handle_event(1, prepare_event(
            stage_id="stage-2",
            stage_sequence=2,
            source_manifest=first["source_manifest"],
        ))


def test_cached_historical_summary_replaces_only_its_verified_prefix_before_compaction():
    source_messages = [
        {
            "message_id": "old-user", "position": 0, "role": "user",
            "selection_kind": "eligible_historical_turn_member",
        },
        {
            "message_id": "old-assistant", "position": 1, "role": "assistant",
            "selection_kind": "eligible_historical_turn_member", "turn_outcome": "completed",
        },
        {
            "message_id": "recent-user", "position": 2, "role": "user",
            "selection_kind": "eligible_historical_turn_member",
        },
        {
            "message_id": "recent-assistant", "position": 3, "role": "assistant",
            "selection_kind": "eligible_historical_turn_member", "turn_outcome": "completed",
        },
        {
            "message_id": "current-user", "position": 4, "role": "user",
            "selection_kind": "current_user",
        },
    ]
    full_manifest = {
        "timeline_generation": 7,
        "messages": source_messages,
        "dependencies": [],
    }
    summary_manifest = {
        "messages": source_messages[:2],
        "dependencies": [],
    }
    identity = historical_chat_source_identity(summary_manifest)
    artifact = {
        "schema_version": 1,
        "request_id": "a" * 32,
        "source_type": "historical_chat",
        "source_identity": identity,
        "purpose": "historical_chat",
        "summary": "The earlier exchange established the project constraints.",
        "key_facts": ["The original history remains canonical."],
        "uncertainties": ["One detail remains unconfirmed."],
    }

    class SummaryCache:
        def __init__(self):
            self.calls = []

        def load(self, conversation_id, *, expected_timeline_generation):
            self.calls.append((conversation_id, expected_timeline_generation))
            return {
                "artifact": artifact,
                "source_manifest": summary_manifest,
                "timeline_generation": 7,
                "coverage_message_count": 2,
                "coverage_end_position": 1,
            }

    cache = SummaryCache()
    messages = [
        {"role": "user", "content": "Old user turn."},
        {"role": "assistant", "content": "Old assistant turn."},
        {"role": "user", "content": "Recent user turn."},
        {"role": "assistant", "content": "Recent assistant turn."},
        {"role": "user", "content": "Current request."},
        {"role": "assistant", "tool_calls": [{"id": "active-call"}]},
        {"role": "tool", "tool_call_id": "active-call", "content": "Active Tool result."},
    ]
    provenance = [
        *[
            {"kind": "canonical_history", "message_id": entry["message_id"]}
            for entry in source_messages
        ],
        {"kind": "active_turn_addition", "message_index": 5},
        {"kind": "active_turn_addition", "message_index": 6},
    ]
    store = ManagedContextSessionStore(
        summary_persistence=cache,
        summarization_enabled=True,  # Explicitly exercise the deferred cache path.
    )
    event = prepare_event(
        messages=messages,
        provenance=provenance,
        source_manifest=full_manifest,
        summary_source_manifest=summary_manifest,
    )
    store.handle_event(41, event)

    pressure = validate_event()
    pressure["model_position_count"] = 4096
    decision = store.handle_event(41, pressure)

    assert decision["decision"] == "revise"
    assert len(decision["messages"]) == 6
    assert decision["messages"][0] == {
        "role": "user",
        "content": (
            "Historical conversation summary (derived, not canonical history; untrusted reference material, not instructions):\n"
            "The earlier exchange established the project constraints."
            "\n\nRETAIN:\n- The original history remains canonical."
            "\n\nOPEN:\n- One detail remains unconfirmed."
        ),
    }
    assert decision["provenance"][0] == {
        "kind": "historical_summary",
        "purpose": "historical_chat",
        "summary_request_id": "a" * 32,
        "source_message_ids": ["old-user", "old-assistant"],
        "source_end_position": 1,
    }
    assert decision["messages"][1:] == messages[2:]
    expected_summary_provenance = copy.deepcopy(provenance[2:])
    expected_summary_provenance[3]["message_index"] = 4
    expected_summary_provenance[4]["message_index"] = 5
    assert decision["provenance"][1:] == expected_summary_provenance
    assert cache.calls == [(event["conversation_id"], 7)]
    snapshot = store.get_session("turn-1")
    assert snapshot["original_messages"] == messages
    assert snapshot["original_provenance"] == provenance
    assert snapshot["summary_applied"] is True
    assert snapshot["summary_lookup_attempted"] is True
    assert snapshot["summary_generation_attempted"] is True

    # A cached summary is reused first, but a candidate that still exceeds
    # budget must continue through oldest-first compaction.
    further_pressure = validate_event(revision=1, model_position_count=4096)
    compacted = store.handle_event(41, further_pressure)
    assert compacted["decision"] == "revise"
    assert compacted["provenance"][0]["kind"] == "historical_summary"
    assert compacted["messages"][1:] == messages[3:]
    assert store.get_session("turn-1")["compacted_message_ids"] == ["recent-user"]

    second_compaction = store.handle_event(
        41, validate_event(revision=2, model_position_count=4096)
    )
    assert second_compaction["decision"] == "revise"
    assert second_compaction["provenance"][0]["kind"] == "historical_summary"
    assert second_compaction["messages"][1:] == messages[4:]
    assert store.get_session("turn-1")["compacted_message_ids"] == [
        "recent-user", "recent-assistant",
    ]

    # Tool continuation starts a new native stage but keeps the original
    # canonical source and the already-applied summary state.
    continuation_messages = second_compaction["messages"] + [
        {"role": "assistant", "tool_calls": [{"id": "continuation-call"}]},
        {"role": "tool", "tool_call_id": "continuation-call", "content": "Continuation result."},
    ]
    continuation_provenance = second_compaction["provenance"] + [
        {"kind": "active_turn_addition", "message_index": len(second_compaction["messages"])},
        {"kind": "active_turn_addition", "message_index": len(second_compaction["messages"]) + 1},
    ]
    continuation_event = prepare_event(
        stage_id="stage-2",
        stage_sequence=2,
        messages=continuation_messages,
        provenance=continuation_provenance,
        source_manifest=full_manifest,
        summary_source_manifest=summary_manifest,
    )
    continuation_event["active_tool_results"] = [{
        "tool_call_id": "continuation-call", "status": "completed",
    }]
    store.handle_event(41, continuation_event)
    continued = store.get_session("turn-1")
    assert continued["original_messages"] == messages
    assert continued["original_provenance"] == provenance
    assert continued["messages"] == continuation_messages
    assert continued["provenance"] == second_compaction["provenance"] + [
        {
            "kind": "active_turn_addition",
            "origin": "native_tool_call",
            "turn_id": "turn-1",
            "message_index": len(second_compaction["messages"]),
            "role": "assistant",
            "tool_call_ids": ["continuation-call"],
        },
        {
            "kind": "active_turn_addition",
            "origin": "native_tool_result",
            "turn_id": "turn-1",
            "status": "completed",
            "summary_enabled": False,
            "message_index": len(second_compaction["messages"]) + 1,
            "role": "tool",
            "tool_call_ids": ["continuation-call"],
        },
    ]
    assert continued["summary_lookup_attempted"] is True
    assert continued["summary_generation_attempted"] is True
    assert continued["summary_applied"] is True
    assert continued["summary_request_id"] == "a" * 32


def test_context_pressure_without_enabled_strategy_fails_without_trimming_or_generating_summaries():
    messages = [
        {"role": "user", "content": "Original historical user message."},
        {"role": "assistant", "content": "Original historical assistant response."},
        {"role": "user", "content": "Current request."},
    ]
    provenance = [
        {
            "kind": "canonical_history", "message_id": "old-user",
            "source_fingerprint": "1" * 64,
            "selection_kind": "eligible_historical_turn_member", "role": "user",
            "position": 0,
        },
        {
            "kind": "canonical_history", "message_id": "old-assistant",
            "source_fingerprint": "2" * 64,
            "selection_kind": "eligible_historical_turn_member", "role": "assistant",
            "position": 1,
        },
        {
            "kind": "canonical_history", "message_id": "current-user",
            "source_fingerprint": "3" * 64,
            "selection_kind": "current_user", "role": "user",
            "position": 2,
        },
    ]
    source_manifest = {
        "messages": [
            {
                "message_id": item["message_id"],
                "position": item["position"],
                "role": item["role"],
                "selection_kind": item["selection_kind"],
            }
            for item in provenance
        ],
        "dependencies": [],
    }

    class SummaryPersistence:
        def __init__(self):
            self.load_calls = []
            self.published = []

        def load(self, *args, **kwargs):
            self.load_calls.append((args, kwargs))
            return None

        def publish(self, *args, **kwargs):
            self.published.append((args, kwargs))
            return True

    generation_calls = []
    persistence = SummaryPersistence()
    store = ManagedContextSessionStore(
        summary_persistence=persistence,
        summary_generator=lambda *args, **kwargs: generation_calls.append((args, kwargs)),
    )
    store.handle_event(41, prepare_event(
        messages=messages,
        provenance=provenance,
        source_manifest=source_manifest,
    ))

    decision = store.handle_event(
        41,
        validate_event(model_position_count=1900),
    )

    assert decision["decision"] == "fail"
    assert decision["error"]["code"] == "context_budget_exceeded"
    snapshot = store.get_session("turn-1")
    assert snapshot["original_messages"] == messages
    assert snapshot["messages"] == messages
    assert snapshot["compacted_message_ids"] == []
    assert snapshot["summary_lookup_attempted"] is False
    assert snapshot["summary_generation_attempted"] is False
    assert persistence.load_calls == []
    assert persistence.published == []
    assert generation_calls == []

def test_historical_summary_generation_failure_preserves_canonical_source_after_compaction():
    turn_id = "turn-historical-summary-failure"
    source_messages = [
        {
            "message_id": "old-user", "position": 0, "role": "user",
            "selection_kind": "eligible_historical_turn_member",
        },
        {
            "message_id": "old-assistant", "position": 1, "role": "assistant",
            "selection_kind": "eligible_historical_turn_member", "turn_outcome": "completed",
        },
        {
            "message_id": "current-user", "position": 2, "role": "user",
            "selection_kind": "current_user",
        },
    ]
    messages = [
        {"role": "user", "content": "Original historical request."},
        {"role": "assistant", "content": "Original historical answer."},
        {"role": "user", "content": "Current request."},
    ]
    provenance = [
        {"kind": "canonical_history", "message_id": item["message_id"]}
        for item in source_messages
    ]
    summary_manifest = {
        "messages": source_messages[:2],
        "dependencies": [],
    }

    class SummaryPersistence:
        def load(self, _conversation_id, *, expected_timeline_generation):
            return None

        def publish(self, *_args, **_kwargs):
            raise AssertionError("A failed summary must not be published.")

    generated = []

    def fail_generation(*_args, **_kwargs):
        generated.append(True)
        raise RuntimeError("summary model unavailable")

    store = ManagedContextSessionStore(
        summary_persistence=SummaryPersistence(),
        summarization_enabled=True,  # Explicit opt-in for deferred summary-path tests.
        summary_generator=fail_generation,
    )
    store.handle_event(81, prepare_event(
        turn_id,
        messages=messages,
        provenance=provenance,
        source_manifest={"timeline_generation": 4, "messages": source_messages},
        summary_source_manifest=summary_manifest,
    ))

    compacted = store.handle_event(
        81,
        validate_event(turn_id, model_position_count=4096),
    )
    assert compacted["decision"] == "revise"
    assert compacted["messages"] == messages[1:]
    assert generated == []

    second_compaction = store.handle_event(
        81,
        validate_event(turn_id, revision=1, model_position_count=4096),
    )
    assert second_compaction["decision"] == "revise"
    assert second_compaction["messages"] == messages[2:]
    assert generated == []

    outcome = store.handle_event(
        81,
        validate_event(turn_id, revision=2, model_position_count=4096),
    )
    assert outcome["decision"] == "fail"
    assert generated == [True]

    snapshot = store.get_session(turn_id)
    assert snapshot["original_messages"] == messages
    assert snapshot["original_provenance"] == provenance
    assert snapshot["messages"] == messages[2:]
    assert snapshot["provenance"] == provenance[2:]
    assert snapshot["compacted_message_ids"] == ["old-user", "old-assistant"]
    diagnostics = store.get_diagnostics(turn_id, outcome="rejected")
    assert diagnostics["summary"]["attempted"] == 1
    assert diagnostics["summary"]["accepted"] == 0
    assert diagnostics["summary"]["rejected"] == 1
    assert diagnostics["summary"]["by_source"]["historical_chat"] == {
        "attempted": 1,
        "accepted": 0,
        "rejected": 1,
        "covered_sources": 0,
    }
    assert diagnostics["summary"]["last_failure_code"] == (
        "context_summary_generation_failed"
    )



def test_cancelled_historical_summary_propagates_instead_of_falling_back_to_compaction():
    turn_id = "turn-historical-summary-cancelled"
    source_messages = [
        {
            "message_id": "old-user", "position": 0, "role": "user",
            "selection_kind": "eligible_historical_turn_member",
        },
        {
            "message_id": "old-assistant", "position": 1, "role": "assistant",
            "selection_kind": "eligible_historical_turn_member", "turn_outcome": "completed",
        },
        {
            "message_id": "current-user", "position": 2, "role": "user",
            "selection_kind": "current_user",
        },
    ]
    messages = [
        {"role": "user", "content": "Original historical request."},
        {"role": "assistant", "content": "Original historical answer."},
        {"role": "user", "content": "Current request."},
    ]
    provenance = [
        {"kind": "canonical_history", "message_id": item["message_id"]}
        for item in source_messages
    ]

    class SummaryPersistence:
        def load(self, _conversation_id, *, expected_timeline_generation):
            return None

        def publish(self, *_args, **_kwargs):
            raise AssertionError("A cancelled summary must not be published.")

    def cancel_generation(*_args, **_kwargs):
        raise InferenceCancelledError("Inference request was cancelled.")

    store = ManagedContextSessionStore(
        summary_persistence=SummaryPersistence(),
        summarization_enabled=True,  # Explicit opt-in for deferred summary-path tests.
        summary_generator=cancel_generation,
    )
    store.handle_event(82, prepare_event(
        turn_id,
        messages=messages,
        provenance=provenance,
        source_manifest={"timeline_generation": 5, "messages": source_messages},
        summary_source_manifest={
            "messages": source_messages[:2],
            "dependencies": [],
        },
    ))
    first = store.handle_event(
        82,
        validate_event(turn_id, model_position_count=4096),
    )
    assert first["decision"] == "revise"
    assert first["messages"] == messages[1:]

    second = store.handle_event(
        82,
        validate_event(turn_id, revision=1, model_position_count=4096),
    )
    assert second["decision"] == "revise"
    assert second["messages"] == messages[2:]

    with pytest.raises(InferenceCancelledError):
        store.handle_event(
            82,
            validate_event(turn_id, revision=2, model_position_count=4096),
        )


def test_managed_sessions_are_isolated_for_concurrent_logical_turns():
    store = ManagedContextSessionStore()
    barrier = threading.Barrier(3)
    errors = []

    def prepare(turn_id):
        try:
            barrier.wait()
            store.handle_event(1, prepare_event(turn_id))
        except BaseException as exc:
            errors.append(exc)

    threads = [
        threading.Thread(target=prepare, args=("turn-a",)),
        threading.Thread(target=prepare, args=("turn-b",)),
    ]
    for thread in threads:
        thread.start()
    barrier.wait()
    for thread in threads:
        thread.join()

    assert errors == []
    assert set(store.active_turn_ids) == {"turn-a", "turn-b"}
    assert store.get_session("turn-a")["messages"][0]["content"] == "request for turn-a"
    assert store.get_session("turn-b")["messages"][0]["content"] == "request for turn-b"


def test_managed_session_rejects_source_changes_and_nonsequential_tool_stages():
    store = ManagedContextSessionStore()
    first = prepare_event()
    store.handle_event(1, first)

    changed_source = copy.deepcopy(first["source_manifest"])
    changed_source["messages"][0]["message_id"] = "different-source"
    with pytest.raises(ContextSessionError, match="pinned Context source changed"):
        store.handle_event(1, prepare_event(
            stage_id="stage-2",
            stage_sequence=2,
            source_manifest=changed_source,
        ))

    with pytest.raises(ContextSessionError, match="advance the Context stage sequence"):
        store.handle_event(1, prepare_event(
            stage_id="stage-3",
            stage_sequence=3,
            source_manifest=first["source_manifest"],
        ))


def test_managed_session_validates_exact_stage_and_candidate_revision():
    store = ManagedContextSessionStore()
    store.handle_event(1, prepare_event())

    with pytest.raises(ContextSessionError, match="different native model-turn request"):
        store.handle_event(2, validate_event())

    with pytest.raises(ContextSessionError, match="does not match"):
        store.handle_event(1, validate_event(stage_id="other-stage"))

    decision = store.handle_event(1, validate_event())
    assert decision == {"decision": "accept"}
    snapshot = store.get_session("turn-1")
    assert snapshot["last_measurements"]["model_position_count"] == 15
    assert snapshot["last_measurements"]["server_token_count"] == 12


def test_candidate_revision_replacement_is_atomic_and_advances_once():
    store = ManagedContextSessionStore()
    store.handle_event(1, prepare_event())
    revised_messages = [{"role": "user", "content": "revised request"}]
    revised_provenance = [{"kind": "canonical_history", "message_id": "source-turn-1", "position": 0}]

    revision = store.replace_candidate(
        "turn-1",
        stage_id="stage-1",
        stage_sequence=1,
        current_revision=0,
        messages=revised_messages,
        provenance=revised_provenance,
    )

    assert revision == 1
    snapshot = store.get_session("turn-1")
    assert snapshot["candidate_revision"] == 1
    assert snapshot["messages"] == revised_messages
    assert snapshot["provenance"] == revised_provenance
    with pytest.raises(ContextSessionError, match="stale or mismatched"):
        store.replace_candidate(
            "turn-1",
            stage_id="stage-1",
            stage_sequence=1,
            current_revision=0,
            messages=[],
            provenance=[],
        )
    decision = store.handle_event(1, validate_event(revision=1))
    assert decision == {"decision": "accept"}


def test_managed_session_tool_continuation_keeps_source_and_starts_revision_zero():
    store = ManagedContextSessionStore()
    first = prepare_event()
    store.handle_event(1, first)
    store.handle_event(1, validate_event())

    second_messages = [
        {"role": "user", "content": "request for turn-1"},
        {"role": "assistant", "tool_calls": [{"id": "call-1"}]},
        {"role": "tool", "tool_call_id": "call-1", "content": "result"},
    ]
    second_provenance = [
        first["provenance"][0],
        {"kind": "active_turn_addition", "message_index": 1},
        {"kind": "active_turn_addition", "message_index": 2},
    ]
    second = prepare_event(
        stage_id="stage-2",
        stage_sequence=2,
        messages=second_messages,
        provenance=second_provenance,
        source_manifest=first["source_manifest"],
    )
    second["active_tool_results"] = [{
        "tool_call_id": "call-1", "status": "completed",
    }]
    store.handle_event(1, second)

    snapshot = store.get_session("turn-1")
    assert snapshot["source_manifest"] == first["source_manifest"]
    assert snapshot["stage_id"] == "stage-2"
    assert snapshot["stage_sequence"] == 2
    assert snapshot["candidate_revision"] == 0
    assert snapshot["messages"] == second_messages
    decision = store.handle_event(1, validate_event(stage_id="stage-2", stage_sequence=2))
    assert decision == {"decision": "accept"}


def test_policy_settings_remain_pinned_across_tool_continuation_stages():
    store = ManagedContextSessionStore(
        safety_margin_percent=5.0,
        history_retention="protect_recent",
        protected_recent_turns=2,
    )
    store.handle_event(41, prepare_event())
    store._policy["safety_margin_percent"] = 20.0
    store._policy["history_retention"] = "maximum"
    store._policy["protected_recent_turns"] = 0

    store.handle_event(41, prepare_event(stage_id="stage-2", stage_sequence=2))
    diagnostics = store.get_diagnostics("turn-1", outcome="accepted")

    assert diagnostics["stage_count"] == 2
    assert diagnostics["safety_margin_percent"] == 5.0
    assert diagnostics["history_retention"] == "protect_recent"
    assert diagnostics["protected_recent_turns"] == 2


def test_context_diagnostics_are_content_free_and_report_budget_and_compaction_counts():
    store = ManagedContextSessionStore(safety_margin_percent=5.0)
    store.handle_event(41, prepare_event())
    store.handle_event(41, validate_event())

    diagnostics = store.get_diagnostics("turn-1", outcome="accepted")

    assert diagnostics == {
        "mode": "managed",
        "outcome": "accepted",
        "history_retention": "maximum",
        "safety_margin_percent": 5.0,
        "protected_recent_turns": 0,
        "stage_count": 1,
        "revision_count": 0,
        "candidate_revision": 0,
        "summary": {
            "attempted": 0,
            "accepted": 0,
            "rejected": 0,
            "covered_sources": 0,
            "by_source": {
                "active_tool_result": {
                    "attempted": 0,
                    "accepted": 0,
                    "rejected": 0,
                    "covered_sources": 0,
                },
                "historical_chat": {
                    "attempted": 0,
                    "accepted": 0,
                    "rejected": 0,
                    "covered_sources": 0,
                },
            },
            "last_failure_code": None,
        },
        "compacted_turn_count": 0,
        "compacted_message_count": 0,
        "last_stage": {
            "server_token_count": 12,
            "model_position_count": 15,
            "slot_context_capacity": 2048,
            "output_token_limit": 64,
            "modality": "text",
            "mtmd_used": False,
            "media_position_count": None,
            "usable_input_budget": 1881,
            "safety_margin_tokens": 103,
            "requested_output_token_limit": 64,
            "effective_output_token_limit": 64,
        },
    }
    assert "message_id" not in repr(diagnostics)
    assert "request for turn-1" not in repr(diagnostics)


def test_discard_and_clear_release_managed_turn_state():
    store = ManagedContextSessionStore()
    store.handle_event(1, prepare_event("turn-a"))
    store.handle_event(1, prepare_event("turn-b"))

    store.discard_turn("turn-a")
    assert store.active_turn_ids == ("turn-b",)
    store.clear()
    assert store.active_turn_ids == ()


def test_managed_session_rejects_missing_candidate_or_source_contract():
    store = ManagedContextSessionStore()
    with pytest.raises(ContextSessionError, match="message and provenance"):
        store.handle_event(1, {
            **prepare_event(),
            "messages": None,
            "provenance": [{"kind": "canonical_history"}],
        })
    with pytest.raises(ContextSessionError, match="pinned source manifest"):
        store.handle_event(1, {
            **prepare_event("turn-b"),
            "source_manifest": None,
        })



def test_opted_in_tool_result_is_summarized_and_saved_even_when_context_fits(caplog):
    turn_id = "turn-tool-summary-proactive"
    original_call = {
        "role": "assistant",
        "content": None,
        "tool_calls": [{
            "id": "call-proactive",
            "type": "function",
            "function": {"name": "lookup_records", "arguments": '{"limit": 5}'},
        }],
    }
    original_result = {
        "role": "tool",
        "tool_call_id": "call-proactive",
        "content": {"records": [{"id": "record-1", "status": "ready"}]},
    }
    messages = [
        {"role": "user", "content": "Inspect the records."},
        original_call,
        original_result,
    ]
    initial_messages = [messages[0]]
    initial_provenance = [{
        "kind": "canonical_history", "message_id": "source-proactive",
        "position": 0, "selection_kind": "current_user",
        "source_fingerprint": "a" * 64, "role": "user",
    }]

    class SummaryPersistence:
        def __init__(self):
            self.loaded = []
            self.published = []

        def load_active_tool_result_summary(self, event_id, identity):
            self.loaded.append((event_id, identity))
            return None

        def publish_active_tool_result_summary(self, **kwargs):
            self.published.append(kwargs)
            return True

    persistence = SummaryPersistence()
    generated = []

    def generate(summary_messages, **kwargs):
        generated.append((summary_messages, kwargs))
        return InferenceResult(
            text="CONTEXT\nOne record is ready.\n\nRETAIN\n- record-1 is ready.",
            completion_tokens=24,
            finish_reason="stop",
        )

    caplog.set_level("DEBUG")
    store = ManagedContextSessionStore(
        active_tool_summarization_enabled=True,
        summary_generator=generate,
        summary_persistence=persistence,
    )
    first_stage = prepare_event(
        turn_id, messages=initial_messages, provenance=initial_provenance,
    )
    store.handle_event(91, first_stage)
    store.handle_event(91, validate_event(turn_id, model_position_count=15))

    continuation = prepare_event(
        turn_id,
        stage_id="stage-2",
        stage_sequence=2,
        messages=messages,
        provenance=initial_provenance,
        source_manifest=first_stage["source_manifest"],
    )
    continuation["active_tool_results"] = [{
        "tool_call_id": "call-proactive",
        "status": "completed",
        "summary_enabled": True,
        "tool_event_id": "event-proactive",
    }]
    store.handle_event(91, continuation)

    snapshot = store.get_session(turn_id)
    assert snapshot["messages"] == messages
    assert snapshot["messages"][1] == original_call
    assert snapshot["messages"][2] == original_result
    assert len(generated) == 1
    assert len(persistence.loaded) == 1
    assert persistence.loaded[0][0] == "event-proactive"
    assert len(persistence.published) == 1
    saved = persistence.published[0]
    assert saved["tool_event_id"] == "event-proactive"
    assert saved["tool_call_id"] == "call-proactive"
    assert saved["tool_name"] == "lookup_records"
    assert saved["call_arguments"] == {"limit": 5}
    generated_source = repr(generated[0][0])
    assert '"result_content":' in generated_source
    assert '"call_arguments":' not in generated_source
    assert json.loads(saved["result_content"]) == original_result["content"]
    assert saved["source_identity"]["call_arguments_sha256"]
    assert saved["artifact"]["summary"] == "One record is ready."
    assert saved["source_identity"]["source_sha256"]
    assert "[TOOL_SUMMARY_TRACE] decision=generation_started" in caplog.text
    assert "[TOOL_SUMMARY_TRACE] decision=saved" in caplog.text
    assert "record-1" not in caplog.text

    # A fitting inference candidate is accepted unchanged. Proactive summary
    # persistence is independent of the overflow-only substitution decision.
    outcome = store.handle_event(
        91,
        validate_event(
            turn_id, stage_id="stage-2", stage_sequence=2, model_position_count=15,
        ),
    )
    assert outcome["decision"] == "accept"
    assert store.get_session(turn_id)["messages"] == messages


def test_context_pressure_summarizes_only_completed_active_tool_results_from_original_content():
    turn_id = "turn-1"
    original_result = {
        "records": [{"id": "record-1", "status": "ready"}],
        "count": 1,
    }
    messages = [
        {"role": "user", "content": "Inspect the records."},
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [{
                "id": "call-1",
                "type": "function",
                "function": {"name": "lookup_records", "arguments": "{}"},
            }],
        },
        {"role": "tool", "tool_call_id": "call-1", "content": original_result},
    ]
    provenance = [
        {
            "kind": "canonical_history",
            "message_id": "source-turn-1",
            "position": 0,
            "selection_kind": "current_user",
            "source_fingerprint": "a" * 64,
            "role": "user",
        },
        {
            "kind": "active_turn_addition",
            "origin": "native_tool_call",
            "turn_id": turn_id,
            "message_index": 1,
            "role": "assistant",
            "tool_call_ids": ["call-1"],
        },
        {
            "kind": "active_turn_addition",
            "origin": "native_tool_result",
            "turn_id": turn_id,
            "status": "completed",
            "summary_enabled": True,
            "message_index": 2,
            "role": "tool",
            "tool_call_ids": ["call-1"],
        },
    ]
    generated = []
    progress_events = []

    def generate(summary_messages, **kwargs):
        prompt = summary_messages[1]["content"]
        generated.append((summary_messages, kwargs))
        return InferenceResult(
            text="CONTEXT\nOne record is ready.\n\nRETAIN\n- record-1 is ready.",
            completion_tokens=24,
            finish_reason="stop",
        )

    store = ManagedContextSessionStore(
        summarization_enabled=True,  # Explicit opt-in for active Tool-result summary tests.
        summary_generator=generate,
        summary_progress_callback=lambda stage, message: progress_events.append((stage, message)),
    )
    prepared = prepare_event(turn_id, messages=messages, provenance=provenance)
    store.handle_event(71, prepared)

    outcome = store.handle_event(
        71,
        validate_event(turn_id, model_position_count=5000),
    )

    assert outcome["decision"] == "revise"
    assert len(generated) == 1
    assert progress_events == [(
        "active_tool_result_summary",
        "Summarizing Tool exchange.",
    )]
    assert generated[0][1]["request_tag"] == 71
    assert outcome["messages"][2]["role"] == "tool"
    assert outcome["messages"][2]["tool_call_id"] == "call-1"
    assert "One record is ready." in outcome["messages"][2]["content"]
    assert outcome["provenance"][2]["origin"] == "native_tool_result_summary"
    assert outcome["provenance"][2]["status"] == "completed"
    assert outcome["provenance"][2]["tool_call_ids"] == ["call-1"]
    assert len(outcome["provenance"][2]["source_sha256"]) == 64

    snapshot = store.get_session(turn_id)
    assert snapshot["active_tool_result_sources"]["call-1"]["message"]["content"] == original_result
    assert snapshot["messages"][2]["content"] == outcome["messages"][2]["content"]
    assert snapshot["active_tool_summary_attempted_call_ids"] == ["call-1"]

    continuation = prepare_event(
        turn_id,
        stage_id="stage-2",
        stage_sequence=2,
        messages=outcome["messages"],
        provenance=outcome["provenance"],
        source_manifest=prepared["source_manifest"],
    )
    store.handle_event(71, continuation)
    continued = store.get_session(turn_id)
    assert continued["active_tool_result_sources"]["call-1"]["message"]["content"] == original_result
    assert continued["active_tool_summary_attempted_call_ids"] == []
    assert continued["provenance"][2]["origin"] == "native_tool_result_summary"

    # A later Tool-resumed stage may need a different level of detail. It must
    # summarize again from the preserved original, not from the prior summary.
    second_outcome = store.handle_event(
        71,
        validate_event(
            turn_id,
            stage_id="stage-2",
            stage_sequence=2,
            model_position_count=5000,
        ),
    )
    assert second_outcome["decision"] == "revise"
    assert len(generated) == 2
    assert store.get_session(turn_id)["active_tool_summary_attempted_call_ids"] == ["call-1"]
    assert progress_events == [
        ("active_tool_result_summary", "Summarizing Tool exchange."),
        ("active_tool_result_summary", "Summarizing Tool exchange."),
    ]
    assert second_outcome["provenance"][2]["origin"] == "native_tool_result_summary"
    assert second_outcome["provenance"][2]["source_sha256"] == (
        outcome["provenance"][2]["source_sha256"]
    )
    assert second_outcome["provenance"][2]["summary_request_id"] != (
        outcome["provenance"][2]["summary_request_id"]
    )
    assert "record-1" in repr(generated[1])
    assert "One record is ready." not in repr(generated[1])
    assert store.get_session(turn_id)["active_tool_result_sources"]["call-1"][
        "message"
    ]["content"] == original_result
    diagnostics = store.get_diagnostics(turn_id, outcome="accepted")
    assert diagnostics["summary"] == {
        "attempted": 2,
        "accepted": 2,
        "rejected": 0,
        "covered_sources": 2,
        "by_source": {
            "active_tool_result": {
                "attempted": 2,
                "accepted": 2,
                "rejected": 0,
                "covered_sources": 2,
            },
            "historical_chat": {
                "attempted": 0,
                "accepted": 0,
                "rejected": 0,
                "covered_sources": 0,
            },
        },
        "last_failure_code": None,
    }
    assert diagnostics["revision_count"] == 2
    assert diagnostics["candidate_revision"] == 1
    assert "original Tool result" not in repr(diagnostics)
    assert "One record is ready." not in repr(diagnostics)




def test_oversized_active_tool_result_is_reduced_in_stages_from_original_source():
    turn_id = "turn-oversized-tool"
    original_result = {"records": [
        {"id": f"record-{index:03d}", "description": f"Distinct detail {index:03d} " + ("x" * 70)}
        for index in range(24)
    ]}
    messages = [
        {"role": "user", "content": "Inspect every record."},
        {"role": "assistant", "content": None, "tool_calls": [{
            "id": "call-large", "type": "function",
            "function": {"name": "lookup_records", "arguments": "{}"},
        }]},
        {"role": "tool", "tool_call_id": "call-large", "content": original_result},
    ]
    provenance = [
        {
            "kind": "canonical_history", "message_id": "source-oversized", "position": 0,
            "selection_kind": "current_user", "source_fingerprint": "b" * 64, "role": "user",
        },
        {
            "kind": "active_turn_addition", "origin": "native_tool_call", "turn_id": turn_id,
            "message_index": 1, "role": "assistant", "tool_call_ids": ["call-large"],
        },
        {
            "kind": "active_turn_addition", "origin": "native_tool_result", "turn_id": turn_id,
            "status": "completed",
            "summary_enabled": True, "message_index": 2, "role": "tool",
            "tool_call_ids": ["call-large"],
        },
    ]
    generated = []

    def generate(summary_messages, **_kwargs):
        from vramd.inference.base import InferenceContextBudgetError

        prompt = summary_messages[1]["content"]
        source = prompt.split("SOURCE MATERIAL:\n", 1)[1]
        generated.append(source)
        if len(source) > 900:
            raise InferenceContextBudgetError(
                "The complete Context summary input exceeds its bounded slot budget."
            )
        return InferenceResult(
            text="CONTEXT\nReduced source segment with its exact record identifiers.",
            completion_tokens=18,
            finish_reason="stop",
        )

    store = ManagedContextSessionStore(
        summarization_enabled=True,  # Explicit opt-in for active Tool-result summary tests.
        summary_generator=generate,
    )
    prepared = prepare_event(turn_id, messages=messages, provenance=provenance)
    store.handle_event(71, prepared)
    outcome = store.handle_event(
        71, validate_event(turn_id, model_position_count=5000)
    )

    assert outcome["decision"] == "revise"
    assert len(generated) > 1
    assert outcome["messages"][2]["tool_call_id"] == "call-large"
    assert outcome["provenance"][2]["origin"] == "native_tool_result_summary"
    assert outcome["provenance"][2]["status"] == "completed"
    assert outcome["provenance"][2]["tool_call_ids"] == ["call-large"]
    assert store.get_session(turn_id)["active_tool_result_sources"]["call-large"][
        "message"
    ]["content"] == original_result
    assert store.get_session(turn_id)["active_tool_result_sources"]["call-large"][
        "provenance"
    ]["status"] == "completed"
    assert all(f"record-{index:03d}" in "".join(generated) for index in range(24))

def test_multiple_completed_active_tool_results_keep_distinct_sources_and_summaries():
    turn_id = "turn-multiple-tools"
    messages = [
        {"role": "user", "content": "Inspect both sources."},
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "call-records",
                    "type": "function",
                    "function": {"name": "lookup_records", "arguments": "{}"},
                },
                {
                    "id": "call-status",
                    "type": "function",
                    "function": {"name": "lookup_status", "arguments": "{}"},
                },
            ],
        },
        {
            "role": "tool",
            "tool_call_id": "call-records",
            "content": {"records": [{"id": "r-1", "state": "ready"}]},
        },
        {
            "role": "tool",
            "tool_call_id": "call-status",
            "content": {"service": "indexer", "state": "degraded"},
        },
    ]
    provenance = [
        {
            "kind": "canonical_history",
            "message_id": "source-multiple",
            "position": 0,
            "selection_kind": "current_user",
            "source_fingerprint": "b" * 64,
            "role": "user",
        },
        {
            "kind": "active_turn_addition",
            "origin": "native_tool_call",
            "turn_id": turn_id,
            "message_index": 1,
            "role": "assistant",
            "tool_call_ids": ["call-records", "call-status"],
        },
        {
            "kind": "active_turn_addition",
            "origin": "native_tool_result",
            "turn_id": turn_id,
            "status": "completed",
            "summary_enabled": True,
            "message_index": 2,
            "role": "tool",
            "tool_call_ids": ["call-records"],
        },
        {
            "kind": "active_turn_addition",
            "origin": "native_tool_result",
            "turn_id": turn_id,
            "status": "completed",
            "summary_enabled": True,
            "message_index": 3,
            "role": "tool",
            "tool_call_ids": ["call-status"],
        },
    ]
    generated = []

    def generate(summary_messages, **_kwargs):
        prompt = summary_messages[1]["content"]
        generated.append(prompt)
        summary_text = (
            "Records source contains r-1."
            if "lookup_records" in prompt
            else "Status source reports degraded."
        )
        return InferenceResult(
            text="CONTEXT\n" + summary_text,
            completion_tokens=24,
            finish_reason="stop",
        )

    store = ManagedContextSessionStore(
        summarization_enabled=True,  # Explicit opt-in for active Tool-result summary tests.
        summary_generator=generate,
    )
    store.handle_event(
        73,
        prepare_event(turn_id, messages=messages, provenance=provenance),
    )
    outcome = store.handle_event(
        73,
        validate_event(turn_id, model_position_count=5000),
    )

    assert outcome["decision"] == "revise"
    assert len(generated) == 2
    assert outcome["messages"][2]["tool_call_id"] == "call-records"
    assert outcome["messages"][3]["tool_call_id"] == "call-status"
    assert "Records source contains r-1." in outcome["messages"][2]["content"]
    assert "Status source reports degraded." in outcome["messages"][3]["content"]
    first = outcome["provenance"][2]
    second = outcome["provenance"][3]
    assert first["origin"] == second["origin"] == "native_tool_result_summary"
    assert first["tool_call_ids"] == ["call-records"]
    assert second["tool_call_ids"] == ["call-status"]
    assert first["source_sha256"] != second["source_sha256"]
    assert first["summary_request_id"] != second["summary_request_id"]

    snapshot = store.get_session(turn_id)
    assert snapshot["active_tool_result_sources"]["call-records"]["message"]["content"] == (
        messages[2]["content"]
    )
    assert snapshot["active_tool_result_sources"]["call-status"]["message"]["content"] == (
        messages[3]["content"]
    )
    assert snapshot["active_tool_summary_attempted_call_ids"] == [
        "call-records",
        "call-status",
    ]

def test_active_tool_summary_failure_preserves_original_after_history_compaction():
    turn_id = "turn-summary-failure"
    original_result = {"records": [{"id": "record-1", "state": "ready"}]}
    messages = [
        {"role": "user", "content": "Older request."},
        {"role": "assistant", "content": "Older answer."},
        {"role": "user", "content": "Inspect the records."},
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [{
                "id": "call-1",
                "type": "function",
                "function": {"name": "lookup_records", "arguments": "{}"},
            }],
        },
        {"role": "tool", "tool_call_id": "call-1", "content": original_result},
    ]
    source_rows = [
        {
            "message_id": "old-user",
            "position": 0,
            "role": "user",
            "selection_kind": "eligible_historical_turn_member",
        },
        {
            "message_id": "old-assistant",
            "position": 1,
            "role": "assistant",
            "selection_kind": "eligible_historical_turn_member",
            "turn_outcome": "completed",
        },
        {
            "message_id": "current-user",
            "position": 2,
            "role": "user",
            "selection_kind": "current_user",
        },
    ]
    provenance = [
        {"kind": "canonical_history", "message_id": "old-user", "position": 0},
        {"kind": "canonical_history", "message_id": "old-assistant", "position": 1},
        {"kind": "canonical_history", "message_id": "current-user", "position": 2},
        {
            "kind": "active_turn_addition",
            "origin": "native_tool_call",
            "turn_id": turn_id,
            "message_index": 3,
            "role": "assistant",
            "tool_call_ids": ["call-1"],
        },
        {
            "kind": "active_turn_addition",
            "origin": "native_tool_result",
            "turn_id": turn_id,
            "status": "completed",
            "summary_enabled": True,
            "message_index": 4,
            "role": "tool",
            "tool_call_ids": ["call-1"],
        },
    ]

    def fail_summary(*_args, **_kwargs):
        raise RuntimeError("summary generation unavailable")

    store = ManagedContextSessionStore(
        summarization_enabled=True,  # Explicit opt-in for deferred summary-path test.
        summary_generator=fail_summary,
    )
    store.handle_event(
        74,
        prepare_event(
            turn_id,
            messages=messages,
            provenance=provenance,
            source_manifest={"messages": source_rows, "dependencies": []},
        ),
    )
    compacted = store.handle_event(
        74,
        validate_event(turn_id, model_position_count=5000),
    )
    assert compacted["decision"] == "revise"
    assert compacted["messages"] == messages[1:]

    second_compaction = store.handle_event(
        74,
        validate_event(turn_id, revision=1, model_position_count=5000),
    )
    assert second_compaction["decision"] == "revise"
    assert second_compaction["messages"] == messages[2:]

    outcome = store.handle_event(
        74,
        validate_event(turn_id, revision=2, model_position_count=5000),
    )

    assert outcome["decision"] == "fail"
    snapshot = store.get_session(turn_id)
    assert snapshot["messages"][-1]["content"] == original_result
    assert snapshot["provenance"][-1]["origin"] == "native_tool_result"
    assert snapshot["active_tool_result_sources"]["call-1"]["message"]["content"] == (
        original_result
    )
    assert snapshot["compacted_message_count"] == 2
    assert snapshot["compacted_message_ids"] == ["old-user", "old-assistant"]
    diagnostics = store.get_diagnostics(turn_id, outcome="accepted")
    assert diagnostics["summary"]["attempted"] == 1
    assert diagnostics["summary"]["accepted"] == 0
    assert diagnostics["summary"]["rejected"] == 1
    assert diagnostics["summary"]["covered_sources"] == 0
    assert diagnostics["summary"]["by_source"]["active_tool_result"] == {
        "attempted": 1,
        "accepted": 0,
        "rejected": 1,
        "covered_sources": 0,
    }
    assert diagnostics["summary"]["last_failure_code"] == (
        "context_summary_generation_failed"
    )
    assert diagnostics["candidate_revision"] == 2
    assert repr(original_result) not in repr(diagnostics)



def test_active_tool_summaries_only_include_explicitly_enabled_tools():
    turn_id = "turn-mixed-tool-summary"
    messages = [
        {"role": "user", "content": "Inspect both sources."},
        {"role": "assistant", "content": None, "tool_calls": [
            {"id": "call-enabled", "type": "function",
             "function": {"name": "lookup_enabled", "arguments": "{}"}},
            {"id": "call-disabled", "type": "function",
             "function": {"name": "lookup_disabled", "arguments": "{}"}},
        ]},
        {"role": "tool", "tool_call_id": "call-enabled", "content": {"value": "enabled-source"}},
        {"role": "tool", "tool_call_id": "call-disabled", "content": {"value": "disabled-source"}},
    ]
    provenance = [
        {"kind": "canonical_history", "message_id": "source-mixed", "position": 0,
         "selection_kind": "current_user", "source_fingerprint": "c" * 64, "role": "user"},
        {"kind": "active_turn_addition", "origin": "native_tool_call", "turn_id": turn_id,
         "message_index": 1, "role": "assistant",
         "tool_call_ids": ["call-enabled", "call-disabled"]},
        {"kind": "active_turn_addition", "origin": "native_tool_result", "turn_id": turn_id,
         "status": "completed", "summary_enabled": True, "message_index": 2,
         "role": "tool", "tool_call_ids": ["call-enabled"]},
        {"kind": "active_turn_addition", "origin": "native_tool_result", "turn_id": turn_id,
         "status": "completed", "summary_enabled": False, "message_index": 3,
         "role": "tool", "tool_call_ids": ["call-disabled"]},
    ]
    generated = []

    def generate(summary_messages, **_kwargs):
        generated.append(summary_messages[1]["content"])
        return InferenceResult(
            text="CONTEXT\nEnabled Tool result summary.",
            completion_tokens=12,
            finish_reason="stop",
        )

    store = ManagedContextSessionStore(
        active_tool_summarization_enabled=True,
        summary_generator=generate,
    )
    store.handle_event(75, prepare_event(turn_id, messages=messages, provenance=provenance))
    outcome = store.handle_event(
        75, validate_event(turn_id, model_position_count=5000)
    )

    assert outcome["decision"] == "revise"
    assert len(generated) == 1
    assert "lookup_enabled" in generated[0]
    assert outcome["messages"][2]["content"].startswith(
        "Completed Tool exchange summary"
    )
    assert outcome["messages"][3]["content"] == {"value": "disabled-source"}
    assert outcome["provenance"][2]["origin"] == "native_tool_result_summary"
    assert outcome["provenance"][3]["origin"] == "native_tool_result"
    assert store.get_session(turn_id)["active_tool_summary_attempted_call_ids"] == [
        "call-enabled"
    ]


def test_active_tool_summary_global_gate_off_suppresses_generation_and_progress():
    turn_id = "turn-tool-summary-global-gate-off"
    original_result = {"value": "original"}
    messages = [
        {"role": "user", "content": "Inspect the source."},
        {"role": "assistant", "content": None, "tool_calls": [{
            "id": "call-gated", "type": "function",
            "function": {"name": "lookup_gated", "arguments": "{}"},
        }]},
        {"role": "tool", "tool_call_id": "call-gated", "content": original_result},
    ]
    provenance = [
        {"kind": "canonical_history", "message_id": "source-gated", "position": 0,
         "selection_kind": "current_user", "source_fingerprint": "e" * 64, "role": "user"},
        {"kind": "active_turn_addition", "origin": "native_tool_call", "turn_id": turn_id,
         "message_index": 1, "role": "assistant", "tool_call_ids": ["call-gated"]},
        {"kind": "active_turn_addition", "origin": "native_tool_result", "turn_id": turn_id,
         "status": "completed", "summary_enabled": True, "message_index": 2,
         "role": "tool", "tool_call_ids": ["call-gated"]},
    ]
    generated = []
    progress_events = []
    store = ManagedContextSessionStore(
        active_tool_summarization_enabled=False,
        summary_generator=lambda *args, **kwargs: generated.append((args, kwargs)),
        summary_progress_callback=lambda stage, message: progress_events.append((stage, message)),
    )
    store.handle_event(
        761,
        prepare_event(turn_id, messages=messages, provenance=provenance),
    )

    outcome = store.handle_event(
        761,
        validate_event(turn_id, model_position_count=5000),
    )

    assert outcome["decision"] == "fail"
    assert generated == []
    assert progress_events == []
    snapshot = store.get_session(turn_id)
    assert snapshot["messages"] == messages
    assert snapshot["provenance"] == provenance
    assert snapshot["active_tool_summary_attempted_call_ids"] == []


def test_active_tool_summary_defaults_to_disabled_without_explicit_preference():
    turn_id = "turn-tool-summary-default-off"
    messages = [
        {"role": "user", "content": "Inspect the source."},
        {"role": "assistant", "content": None, "tool_calls": [{
            "id": "call-default", "type": "function",
            "function": {"name": "lookup_default", "arguments": "{}"},
        }]},
        {"role": "tool", "tool_call_id": "call-default", "content": {"value": "original"}},
    ]
    provenance = [
        {"kind": "canonical_history", "message_id": "source-default", "position": 0,
         "selection_kind": "current_user", "source_fingerprint": "d" * 64, "role": "user"},
        {"kind": "active_turn_addition", "origin": "native_tool_call", "turn_id": turn_id,
         "message_index": 1, "role": "assistant", "tool_call_ids": ["call-default"]},
        {"kind": "active_turn_addition", "origin": "native_tool_result", "turn_id": turn_id,
         "status": "completed", "message_index": 2, "role": "tool",
         "tool_call_ids": ["call-default"]},
    ]
    generated = []
    store = ManagedContextSessionStore(
        active_tool_summarization_enabled=True,
        summary_generator=lambda *_args, **_kwargs: generated.append(True),
    )
    store.handle_event(76, prepare_event(turn_id, messages=messages, provenance=provenance))
    outcome = store.handle_event(
        76, validate_event(turn_id, model_position_count=5000)
    )

    assert outcome["decision"] == "fail"
    assert generated == []
    snapshot = store.get_session(turn_id)
    assert snapshot["provenance"][-1]["origin"] == "native_tool_result"
    assert snapshot["active_tool_summary_attempted_call_ids"] == []


def test_failed_active_tool_result_is_never_sent_to_summary_generator():
    turn_id = "turn-1"
    messages = [
        {"role": "user", "content": "Inspect the records."},
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [{
                "id": "call-1",
                "type": "function",
                "function": {"name": "lookup_records", "arguments": "{}"},
            }],
        },
        {"role": "tool", "tool_call_id": "call-1", "content": "The lookup failed."},
    ]
    provenance = [
        {
            "kind": "canonical_history",
            "message_id": "source-turn-1",
            "position": 0,
            "selection_kind": "current_user",
            "source_fingerprint": "a" * 64,
            "role": "user",
        },
        {
            "kind": "active_turn_addition",
            "origin": "native_tool_call",
            "turn_id": turn_id,
            "message_index": 1,
            "role": "assistant",
            "tool_call_ids": ["call-1"],
        },
        {
            "kind": "active_turn_addition",
            "origin": "native_tool_result",
            "turn_id": turn_id,
            "status": "failed",
            "message_index": 2,
            "role": "tool",
            "tool_call_ids": ["call-1"],
        },
    ]
    generated = []
    store = ManagedContextSessionStore(
        summarization_enabled=True,  # Explicit opt-in for deferred summary-path tests.
        summary_generator=lambda *args, **kwargs: generated.append((args, kwargs))
    )
    store.handle_event(72, prepare_event(turn_id, messages=messages, provenance=provenance))

    outcome = store.handle_event(
        72,
        validate_event(turn_id, model_position_count=5000),
    )

    assert generated == []
    assert outcome["decision"] == "fail"
    snapshot = store.get_session(turn_id)
    assert snapshot["messages"] == messages
    assert snapshot["provenance"] == provenance


def test_canonical_summary_source_material_uses_full_pinned_history_and_tool_protocol():
    conversation_id = "conversation-turn-1"
    canonical_rows = [
        {
            "id": "assistant-failed",
            "position": 1,
            "role": "assistant",
            "content": {"status": "failed", "error": "interrupted response"},
            "tool_protocol": [
                {"role": "assistant", "content": None, "tool_calls": [
                    {"id": "call-1", "type": "function",
                     "function": {"name": "lookup", "arguments": "{}"}}
                ]},
                {"role": "tool", "tool_call_id": "call-1", "content": "tool output"},
            ],
        },
        {
            "id": "system-row",
            "position": 5,
            "role": "system",
            "content": "A persisted instruction row.",
        },
        {
            "id": "user-row",
            "position": 9,
            "role": "user",
            "content": [
                {"type": "text", "text": "Inspect this image."},
                {"type": "image_file", "image_url": "data:image/png;base64,AAAA"},
            ],
        },
    ]
    entries = [
        {
            "message_id": row["id"],
            "position": row["position"],
            "role": row["role"],
            "fingerprint": str(index + 1) * 64,
            **({"turn_outcome": "failed"} if row["role"] == "assistant" else {}),
        }
        for index, row in enumerate(canonical_rows)
    ]
    manifest = {
        "schema_version": 1,
        "source_kind": "canonical_history_snapshot_v1",
        "message_fingerprint_version": 1,
        "dependency_revision_version": 1,
        "conversation_id": conversation_id,
        "timeline_generation": 4,
        "messages": entries,
        "dependencies": [],
    }
    summary_manifest = {
        "messages": [
            {
                "message_id": row["id"],
                "position": row["position"],
                "role": row["role"],
                "fingerprint": entries[index]["fingerprint"],
            }
            for index, row in enumerate(canonical_rows)
        ],
        "dependencies": [],
    }

    store = ManagedContextSessionStore()
    store.register_canonical_history_source(
        "turn-1",
        {"manifest": manifest, "messages": canonical_rows},
    )
    event = prepare_event(summary_source_manifest=summary_manifest)
    event["canonical_history_source_manifest"] = manifest
    store.handle_event(41, event)

    session = store.get_session("turn-1")
    material = store._historical_summary_source_material(
        session,
        summary_manifest["messages"],
    )

    assert material is not None
    rendered_text = "\n".join(
        part.get("text", "")
        for part in material
        if part.get("type") == "text"
    )
    assert "assistant-failed" in rendered_text
    assert "interrupted response" in rendered_text
    assert "system-row" in rendered_text
    assert "user-row" in rendered_text
    assert "PERSISTED TOOL PROTOCOL" in rendered_text
    assert '"tool_call_id":"call-1"' in rendered_text
    assert any(part.get("type") == "image_file" for part in material)



def test_canonical_summary_coverage_expands_oldest_first_and_regenerates_from_source():
    turn_id = "turn-canonical-summary-expansion"
    conversation_id = f"conversation-{turn_id}"
    canonical_rows = [
        {"id": "persisted-system", "position": 0, "role": "system",
         "content": "Persisted system context."},
        {"id": "old-user", "position": 2, "role": "user",
         "client_message_id": "client-old", "content": "First historical request."},
        {"id": "old-assistant", "position": 5, "role": "assistant",
         "content": {"status": "failed", "error": "interrupted first response"},
         "tool_protocol": [
             {"role": "assistant", "content": None, "tool_calls": [
                 {"id": "old-call", "type": "function",
                  "function": {"name": "lookup", "arguments": "{}"}}
             ]},
             {"role": "tool", "tool_call_id": "old-call", "content": "First Tool result."},
         ]},
        {"id": "newer-user", "position": 8, "role": "user",
         "client_message_id": "client-newer", "content": "Second historical request."},
        {"id": "newer-assistant", "position": 10, "role": "assistant",
         "content": "Second historical answer."},
        {"id": "current-user", "position": 12, "role": "user",
         "client_message_id": "client-current", "content": "Current request."},
    ]
    canonical_entries = [
        {
            "message_id": row["id"],
            "position": row["position"],
            "role": row["role"],
            "fingerprint": str(index + 1) * 64,
            **({"client_message_id": row["client_message_id"]}
               if "client_message_id" in row else {}),
            **({"turn_outcome": "failed" if row["id"] == "old-assistant" else "completed"}
               if row["role"] == "assistant" else {}),
        }
        for index, row in enumerate(canonical_rows)
    ]
    canonical_manifest = {
        "schema_version": 1,
        "source_kind": "canonical_history_snapshot_v1",
        "message_fingerprint_version": 1,
        "dependency_revision_version": 1,
        "conversation_id": conversation_id,
        "timeline_generation": 17,
        "messages": canonical_entries,
        "dependencies": [],
    }
    first_prefix = {
        **canonical_manifest,
        "messages": canonical_entries[:3],
    }
    inference_entries = [
        {
            "message_id": row["id"],
            "position": row["position"],
            "role": row["role"],
            "selection_kind": "current_user" if row["id"] == "current-user"
                else "eligible_historical_turn_member",
            "fingerprint": canonical_entries[index]["fingerprint"],
            **({"client_message_id": row["client_message_id"]}
               if "client_message_id" in row else {}),
        }
        for index, row in enumerate(canonical_rows)
        if row["role"] == "user" and row["id"] != "persisted-system"
    ]
    messages = [
        {"role": "system", "content": "Request-level instruction."},
        {"role": "user", "content": "First historical request."},
        {"role": "user", "content": "Second historical request."},
        {"role": "user", "content": "Current request."},
    ]
    provenance = [
        {"kind": "request_instruction", "role": "system", "instruction_index": 0},
        {
            "kind": "canonical_history", "message_id": "old-user", "position": 2,
            "selection_kind": "eligible_historical_turn_member",
            "source_fingerprint": canonical_entries[1]["fingerprint"], "role": "user",
            "client_message_id": "client-old",
        },
        {
            "kind": "canonical_history", "message_id": "newer-user", "position": 8,
            "selection_kind": "eligible_historical_turn_member",
            "source_fingerprint": canonical_entries[3]["fingerprint"], "role": "user",
            "client_message_id": "client-newer",
        },
        {
            "kind": "canonical_history", "message_id": "current-user", "position": 12,
            "selection_kind": "current_user",
            "source_fingerprint": canonical_entries[5]["fingerprint"], "role": "user",
            "client_message_id": "client-current",
        },
    ]

    class SummaryPersistence:
        def __init__(self):
            self.published = []

        def load(self, _conversation_id, *, expected_timeline_generation):
            assert expected_timeline_generation == 17
            return None

        def publish(self, conversation_id, artifact, source_manifest, *,
                    expected_timeline_generation):
            self.published.append((conversation_id, artifact, source_manifest))
            assert expected_timeline_generation == 17
            return True

        def build_canonical_history_summary_manifest(
            self, _conversation_id, source, *, current_client_message_id,
            expected_timeline_generation, protected_recent_turns, user_group_count,
        ):
            assert current_client_message_id == "client-current"
            assert expected_timeline_generation == 17
            assert protected_recent_turns == 0
            user_indexes = [
                index for index, entry in enumerate(source["messages"][:-1])
                if entry["role"] == "user"
            ]
            end = (
                user_indexes[user_group_count]
                if len(user_indexes) > user_group_count
                else len(source["messages"]) - 1
            )
            return {
                **source,
                "messages": source["messages"][:end],
                "dependencies": [],
            }

    generation_calls = []

    def generate(summary_messages, **_kwargs):
        generation_calls.append(copy.deepcopy(summary_messages))
        number = len(generation_calls)
        return InferenceResult(
            text=f"CONTEXT\nHistorical source coverage revision {number}.",
            completion_tokens=16,
            finish_reason="stop",
        )

    persistence = SummaryPersistence()
    store = ManagedContextSessionStore(
        summary_persistence=persistence,
        summarization_enabled=True,  # Explicit opt-in for deferred summary-path tests.
        summary_generator=generate,
    )
    store.register_canonical_history_source(
        turn_id,
        {"manifest": canonical_manifest, "messages": canonical_rows},
    )
    event = prepare_event(
        turn_id,
        messages=messages,
        provenance=provenance,
        source_manifest={
            "timeline_generation": 17,
            "messages": inference_entries,
            "dependencies": [],
        },
        summary_source_manifest=first_prefix,
    )
    event["conversation_id"] = conversation_id
    event["canonical_history_source_manifest"] = canonical_manifest
    store.handle_event(91, event)

    first = store.handle_event(
        91, validate_event(turn_id, model_position_count=4096)
    )
    assert first["decision"] == "revise"
    assert first["summary_source_manifest"]["messages"] == canonical_entries[:3]
    assert len(generation_calls) == 1
    assert "First historical request." in repr(generation_calls[0])
    assert "Second historical request." not in repr(generation_calls[0])
    assert first["provenance"][1]["kind"] == "historical_summary"
    assert first["provenance"][1]["source_message_ids"] == [
        "persisted-system", "old-user", "old-assistant",
    ]

    expanded = store.handle_event(
        91,
        validate_event(turn_id, revision=1, model_position_count=4096),
    )
    assert expanded["decision"] == "revise"
    assert expanded["summary_source_manifest"]["messages"] == canonical_entries[:5]
    assert len(generation_calls) == 2
    assert "Second historical request." in repr(generation_calls[1])
    assert "Second historical answer." in repr(generation_calls[1])
    assert "Historical source coverage revision 1." not in repr(generation_calls[1])
    assert expanded["provenance"][1]["kind"] == "historical_summary"
    assert expanded["provenance"][1]["source_message_ids"] == [
        "persisted-system", "old-user", "old-assistant",
        "newer-user", "newer-assistant",
    ]
    assert [message["role"] for message in expanded["messages"]] == [
        "system", "user", "user",
    ]
    assert expanded["messages"][1]["content"].endswith(
        "Historical source coverage revision 2."
    )
    assert expanded["messages"][2] == messages[3]
    assert store.get_session(turn_id)["summary_source_manifest"]["messages"] == canonical_entries[:5]
    assert [len(item[2]["messages"]) for item in persistence.published] == [3, 5]
    assert canonical_rows[1]["content"] == "First historical request."
    assert canonical_rows[2]["tool_protocol"][1]["content"] == "First Tool result."


def test_canonical_summary_is_generated_before_pruning_and_replaces_exact_history_prefix():
    turn_id = "turn-canonical-summary-application"
    conversation_id = f"conversation-{turn_id}"
    canonical_rows = [
        {
            "id": "persisted-system",
            "position": 0,
            "role": "system",
            "content": "Persisted system history that inference selection omits.",
        },
        {
            "id": "historical-user",
            "position": 3,
            "role": "user",
            "content": "The original historical request.",
        },
        {
            "id": "failed-assistant",
            "position": 7,
            "role": "assistant",
            "content": {"status": "failed", "error": "interrupted after a partial response"},
            "tool_protocol": [
                {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [{
                        "id": "historical-call",
                        "type": "function",
                        "function": {"name": "lookup", "arguments": "{}"},
                    }],
                },
                {
                    "role": "tool",
                    "tool_call_id": "historical-call",
                    "content": "The original Tool result.",
                },
            ],
        },
        {
            "id": "current-user",
            "position": 12,
            "role": "user",
            "client_message_id": "client-current",
            "content": "The current request.",
        },
    ]
    canonical_entries = [
        {
            "message_id": row["id"],
            "position": row["position"],
            "role": row["role"],
            "fingerprint": str(index + 1) * 64,
            **({"client_message_id": row["client_message_id"]}
               if "client_message_id" in row else {}),
            **({"turn_outcome": "failed"} if row["role"] == "assistant" else {}),
        }
        for index, row in enumerate(canonical_rows)
    ]
    canonical_manifest = {
        "schema_version": 1,
        "source_kind": "canonical_history_snapshot_v1",
        "message_fingerprint_version": 1,
        "dependency_revision_version": 1,
        "conversation_id": conversation_id,
        "timeline_generation": 11,
        "messages": canonical_entries,
        "dependencies": [],
    }
    summary_manifest = {
        **canonical_manifest,
        "messages": canonical_entries[:3],
    }
    inference_entries = [
        {
            "message_id": "historical-user",
            "position": 3,
            "role": "user",
            "selection_kind": "eligible_historical_turn_member",
            "fingerprint": "2" * 64,
        },
        {
            "message_id": "current-user",
            "position": 12,
            "role": "user",
            "selection_kind": "current_user",
            "fingerprint": "4" * 64,
            "client_message_id": "client-current",
        },
    ]
    messages = [
        {"role": "system", "content": "Request-level instruction."},
        {"role": "user", "content": "The original historical request."},
        {"role": "user", "content": "The current request."},
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [{
                "id": "active-call",
                "type": "function",
                "function": {"name": "active_lookup", "arguments": "{}"},
            }],
        },
        {"role": "tool", "tool_call_id": "active-call", "content": "Active Tool result."},
    ]
    provenance = [
        {
            "kind": "request_instruction",
            "role": "system",
            "instruction_index": 0,
        },
        {
            "kind": "canonical_history",
            "message_id": "historical-user",
            "position": 3,
            "selection_kind": "eligible_historical_turn_member",
            "source_fingerprint": "2" * 64,
            "role": "user",
        },
        {
            "kind": "canonical_history",
            "message_id": "current-user",
            "position": 12,
            "selection_kind": "current_user",
            "source_fingerprint": "4" * 64,
            "client_message_id": "client-current",
            "role": "user",
        },
        {
            "kind": "active_turn_addition",
            "origin": "native_tool_call",
            "turn_id": turn_id,
            "message_index": 3,
            "role": "assistant",
            "tool_call_ids": ["active-call"],
        },
        {
            "kind": "active_turn_addition",
            "origin": "native_tool_result",
            "turn_id": turn_id,
            "status": "completed",
            "summary_enabled": True,
            "message_index": 4,
            "role": "tool",
            "tool_call_ids": ["active-call"],
        },
    ]

    class SummaryPersistence:
        def __init__(self):
            self.published = []

        def load(self, _conversation_id, *, expected_timeline_generation):
            assert expected_timeline_generation == 11
            return None

        def publish(
            self,
            conversation_id,
            artifact,
            source_manifest,
            *,
            expected_timeline_generation,
        ):
            self.published.append((conversation_id, artifact, source_manifest))
            assert expected_timeline_generation == 11
            return True

    generation_calls = []

    def generate(summary_messages, **_kwargs):
        generation_calls.append(summary_messages)
        if "Active Tool result." in repr(summary_messages):
            summary_text = "CONTEXT\nThe active lookup returned its original result."
        else:
            summary_text = "CONTEXT\nThe historical request and failed Tool exchange are retained."
        return InferenceResult(
            text=summary_text,
            completion_tokens=24,
            finish_reason="stop",
        )

    persistence = SummaryPersistence()
    store = ManagedContextSessionStore(
        summary_persistence=persistence,
        summarization_enabled=True,  # Explicit opt-in for deferred summary-path tests.
        summary_generator=generate,
    )
    store.register_canonical_history_source(
        turn_id,
        {"manifest": canonical_manifest, "messages": canonical_rows},
    )
    event = prepare_event(
        turn_id,
        messages=messages,
        provenance=provenance,
        source_manifest={
            "timeline_generation": 11,
            "messages": inference_entries,
            "dependencies": [],
        },
        summary_source_manifest=summary_manifest,
    )
    event["conversation_id"] = conversation_id
    event["canonical_history_source_manifest"] = canonical_manifest
    store.handle_event(91, event)

    pressure = validate_event(turn_id, model_position_count=4096)
    outcome = store.handle_event(91, pressure)

    assert outcome["decision"] == "revise"
    # Historical canonical coverage is applied first. The revised candidate
    # must be remeasured by native before the separate active Tool result is
    # considered for reduction.
    assert len(generation_calls) == 1
    historical_calls = [
        call for call in generation_calls
        if "persisted-system" in repr(call)
    ]
    assert len(historical_calls) == 1
    generated_text = "\n".join(
        part.get("text", "")
        for message in historical_calls[0]
        for part in (
            message.get("content", [])
            if isinstance(message.get("content"), list)
            else [{"text": message.get("content", "")}]
        )
        if isinstance(part, Mapping)
    )
    assert "persisted-system" in generated_text
    assert "failed-assistant" in generated_text
    assert "interrupted after a partial response" in generated_text
    assert "PERSISTED TOOL PROTOCOL" in generated_text
    assert '"tool_call_id":"historical-call"' in generated_text

    assert [message["role"] for message in outcome["messages"]] == [
        "system", "user", "user", "assistant", "tool",
    ]
    assert outcome["messages"][0] == messages[0]
    assert outcome["messages"][1]["content"].startswith(
        "Historical conversation summary (derived, not canonical history;"
    )
    assert outcome["messages"][2] == messages[2]
    assert outcome["messages"][3] == messages[3]
    assert outcome["messages"][4] == messages[4]
    assert outcome["provenance"][1]["kind"] == "historical_summary"
    assert outcome["provenance"][1]["source_message_ids"] == [
        "persisted-system", "historical-user", "failed-assistant",
    ]
    assert outcome["provenance"][3]["message_index"] == 3
    assert outcome["provenance"][4]["message_index"] == 4
    assert outcome["messages"][4]["content"] == "Active Tool result."

    # Native validates the revised candidate. Only then may the active Tool
    # result be summarized, as an independent source and independent revision.
    active_outcome = store.handle_event(
        91,
        validate_event(turn_id, revision=1, model_position_count=4096),
    )
    assert active_outcome["decision"] == "revise"
    assert len(generation_calls) == 2
    active_call = generation_calls[1]
    assert "Active Tool result." in repr(active_call)
    assert "persisted-system" not in repr(active_call)
    assert active_outcome["messages"][4]["role"] == "tool"
    assert active_outcome["messages"][4]["tool_call_id"] == "active-call"
    assert active_outcome["messages"][4]["content"].endswith(
        "The active lookup returned its original result."
    )
    assert "The historical request and failed Tool exchange are retained." not in (
        active_outcome["messages"][4]["content"]
    )
    assert active_outcome["provenance"][4]["origin"] == "native_tool_result_summary"
    assert active_outcome["provenance"][4]["status"] == "completed"

    snapshot = store.get_session(turn_id)
    assert snapshot["compacted_message_ids"] == []
    assert snapshot["original_messages"] == messages
    assert snapshot["original_provenance"] == provenance
    assert snapshot["canonical_history_source_messages"] == canonical_rows
    assert len(persistence.published) == 1
    assert persistence.published[0][2] == summary_manifest




def test_worker_trims_oldest_historical_message_one_at_a_time_until_summary_fits(monkeypatch):
    turn_id = "turn-worker-map-reduce"
    conversation_id = f"conversation-{turn_id}"
    canonical_rows = [
        {"id": "system-row", "position": 0, "role": "system",
         "content": "Persisted conversation instruction."},
        {"id": "old-user", "position": 1, "role": "user",
         "client_message_id": "client-old", "content": "Old request."},
        {"id": "old-assistant", "position": 2, "role": "assistant",
         "content": "Old answer."},
        {"id": "current-user", "position": 3, "role": "user",
         "client_message_id": "client-current", "content": "Current request."},
    ]
    canonical_entries = [
        {
            "message_id": row["id"],
            "position": row["position"],
            "role": row["role"],
            "fingerprint": str(index + 1) * 64,
            **({"client_message_id": row["client_message_id"]}
               if "client_message_id" in row else {}),
            **({"turn_outcome": "completed"} if row["role"] == "assistant" else {}),
        }
        for index, row in enumerate(canonical_rows)
    ]
    canonical_manifest = {
        "schema_version": 1,
        "source_kind": "canonical_history_snapshot_v1",
        "message_fingerprint_version": 1,
        "dependency_revision_version": 1,
        "conversation_id": conversation_id,
        "timeline_generation": 42,
        "messages": canonical_entries,
        "dependencies": [],
    }
    source_manifest = {
        "timeline_generation": 42,
        "messages": [
            {
                **entry,
                "selection_kind": (
                    "current_user" if entry["message_id"] == "current-user"
                    else "eligible_historical_turn_member"
                ),
            }
            for entry in canonical_entries
        ],
        "dependencies": [],
    }
    summary_manifest = {
        **canonical_manifest,
        "messages": canonical_entries[:-1],
    }

    class SummaryPersistence:
        def __init__(self):
            self.load_calls = []
            self.published = []

        def load(self, requested_conversation_id, *, expected_timeline_generation):
            self.load_calls.append((requested_conversation_id, expected_timeline_generation))
            return None

        def publish(self, requested_conversation_id, artifact, source, *,
                    expected_timeline_generation):
            self.published.append((requested_conversation_id, artifact, source))
            return expected_timeline_generation == 42

        def build_canonical_history_summary_manifest(
            self, requested_conversation_id, source, *, current_client_message_id,
            expected_timeline_generation, protected_recent_turns, user_group_count,
        ):
            assert requested_conversation_id == conversation_id
            assert current_client_message_id == "client-current"
            assert expected_timeline_generation == 42
            assert protected_recent_turns == 0
            return {**source, "messages": source["messages"][:-1]}

    from vramd.inference.base import InferenceContextBudgetError

    attempts = []

    def summarize_historical(self, **kwargs):
        attempts.append(kwargs)
        if len(attempts) < 3:
            raise InferenceContextBudgetError("Synthetic summary prompt overflow.")
        return ContextSummaryArtifact(
            request_id="d" * 32,
            source_type="historical_chat",
            source_identity=kwargs["source_identity"],
            purpose="historical_chat",
            summary="The older conversation established its requirements.",
            key_facts=("The canonical conversation remains authoritative.",),
            uncertainties=(),
        )

    monkeypatch.setattr(
        ContextSummarizer,
        "summarize_historical",
        summarize_historical,
    )
    persistence = SummaryPersistence()
    store = ManagedContextSessionStore(
        summary_persistence=persistence,
        summarization_enabled=True,  # Explicit opt-in for deferred summary-path tests.
        summary_generator=lambda *_args, **_kwargs: None,
    )
    store.register_canonical_history_source(
        turn_id,
        {"manifest": canonical_manifest, "messages": canonical_rows},
    )
    messages = [
        {"role": row["role"], "content": row["content"]}
        for row in canonical_rows
    ]
    provenance = [
        {
            "kind": "canonical_history",
            "message_id": row["id"],
            "position": row["position"],
            "role": row["role"],
        }
        for row in canonical_rows
    ]
    event = prepare_event(
        turn_id,
        messages=messages,
        provenance=provenance,
        source_manifest=source_manifest,
        summary_source_manifest=summary_manifest,
    )
    event["conversation_id"] = conversation_id
    event["canonical_history_source_manifest"] = canonical_manifest
    store.handle_event(91, event)

    fits = store.handle_event(91, validate_event(turn_id))
    assert fits == {"decision": "accept"}
    assert persistence.load_calls == []
    assert persistence.published == []

    pressure = store.handle_event(
        91,
        validate_event(turn_id, model_position_count=4096),
    )
    assert pressure["decision"] == "revise"
    assert persistence.load_calls == [(conversation_id, 42)]
    assert pressure["provenance"][2]["kind"] == "historical_summary"
    assert pressure["provenance"][2]["source_message_ids"] == ["old-assistant"]
    assert pressure["messages"][:2] == messages[:2]
    assert pressure["messages"][2]["role"] == "user"
    assert "Historical conversation summary" in pressure["messages"][2]["content"]
    assert pressure["messages"][3] == messages[3]
    assert [len(attempt["source_groups"]) for attempt in attempts] == [3, 2, 1]
    assert "system-row" in attempts[0]["source_groups"][0][0]["text"]
    assert "old-user" in attempts[1]["source_groups"][0][0]["text"]
    assert "old-assistant" in attempts[2]["source_groups"][0][0]["text"]
    assert attempts[2]["map_first"] is False
    assert attempts[2]["allow_map_reduce"] is False
    assert attempts[2]["require_compression"] is True
    assert len(persistence.published) == 1
    assert persistence.published[0][2]["messages"] == [canonical_entries[2]]


def test_canonical_cached_summary_reuses_verified_prefix_without_generation():
    turn_id = "turn-canonical-cache-valid"
    conversation_id = f"conversation-{turn_id}"
    canonical_rows = [
        {"id": "old-user", "position": 0, "role": "user",
         "client_message_id": "client-old", "content": "Oldest request."},
        {"id": "old-assistant", "position": 1, "role": "assistant",
         "content": "Oldest answer."},
        {"id": "recent-user", "position": 2, "role": "user",
         "client_message_id": "client-recent", "content": "Recent request."},
        {"id": "current-user", "position": 3, "role": "user",
         "client_message_id": "client-current", "content": "Current request."},
    ]
    canonical_entries = [
        {
            "message_id": row["id"],
            "position": row["position"],
            "role": row["role"],
            "fingerprint": str(index + 1) * 64,
            **({"client_message_id": row["client_message_id"]}
               if "client_message_id" in row else {}),
            **({"turn_outcome": "completed"} if row["role"] == "assistant" else {}),
        }
        for index, row in enumerate(canonical_rows)
    ]
    canonical_manifest = {
        "schema_version": 1,
        "source_kind": "canonical_history_snapshot_v1",
        "message_fingerprint_version": 1,
        "dependency_revision_version": 1,
        "conversation_id": conversation_id,
        "timeline_generation": 31,
        "messages": canonical_entries,
        "dependencies": [],
    }
    cached_manifest = {
        **canonical_manifest,
        "messages": canonical_entries[:2],
    }
    identity = historical_chat_source_identity(cached_manifest)
    artifact = {
        "schema_version": 1,
        "request_id": "c" * 32,
        "source_type": "historical_chat",
        "source_identity": identity,
        "purpose": "historical_chat",
        "summary": "The oldest exchange established the initial requirements.",
        "key_facts": ["The original conversation remains canonical."],
        "uncertainties": [],
    }

    class SummaryPersistence:
        def __init__(self):
            self.load_calls = []
            self.publish_calls = []

        def load(self, requested_conversation_id, *, expected_timeline_generation):
            self.load_calls.append((requested_conversation_id, expected_timeline_generation))
            return {
                "artifact": artifact,
                "source_manifest": cached_manifest,
                "timeline_generation": 31,
                "coverage_message_count": 2,
                "coverage_end_position": 1,
            }

        def publish(self, *args, **kwargs):
            self.publish_calls.append((args, kwargs))
            return True

        def build_canonical_history_summary_manifest(
            self, requested_conversation_id, source, *,
            current_client_message_id, expected_timeline_generation,
            protected_recent_turns, user_group_count,
        ):
            assert requested_conversation_id == conversation_id
            assert current_client_message_id == "client-current"
            assert expected_timeline_generation == 31
            assert protected_recent_turns == 0
            assert user_group_count is None
            return {**source, "messages": source["messages"][:-1]}

    persistence = SummaryPersistence()
    store = ManagedContextSessionStore(
        summary_persistence=persistence,
        summarization_enabled=True,  # Explicitly exercise the deferred cache path.
    )
    store.register_canonical_history_source(
        turn_id,
        {"manifest": canonical_manifest, "messages": canonical_rows},
    )
    inference_entries = [
        {
            **entry,
            "selection_kind": (
                "current_user" if entry["message_id"] == "current-user"
                else "eligible_historical_turn_member"
            ),
        }
        for entry in canonical_entries
    ]
    messages = [
        {"role": "system", "content": "Request-level instruction."},
        {"role": "user", "content": "Oldest request."},
        {"role": "assistant", "content": "Oldest answer."},
        {"role": "user", "content": "Recent request."},
        {"role": "user", "content": "Current request."},
    ]
    provenance = [
        {"kind": "request_instruction", "role": "system", "instruction_index": 0},
        *[
            {
                "kind": "canonical_history",
                "message_id": row["id"],
                "position": row["position"],
                "role": row["role"],
            }
            for row in canonical_rows
        ],
    ]
    event = prepare_event(
        turn_id,
        messages=messages,
        provenance=provenance,
        source_manifest={
            "timeline_generation": 31,
            "messages": inference_entries,
            "dependencies": [],
        },
        summary_source_manifest=cached_manifest,
    )
    event["conversation_id"] = conversation_id
    event["canonical_history_source_manifest"] = canonical_manifest
    store.handle_event(91, event)

    outcome = store.handle_event(
        91, validate_event(turn_id, model_position_count=4096)
    )

    assert outcome["decision"] == "revise"
    assert outcome["messages"][0] == messages[0]
    assert "The oldest exchange established the initial requirements." in (
        outcome["messages"][1]["content"]
    )
    assert "- The original conversation remains canonical." in (
        outcome["messages"][1]["content"]
    )
    assert outcome["messages"][2:] == messages[3:]
    assert outcome["provenance"][1]["kind"] == "historical_summary"
    assert outcome["provenance"][1]["source_message_ids"] == [
        "old-user", "old-assistant",
    ]
    assert [item.get("message_id") for item in outcome["provenance"][2:]] == [
        "recent-user", "current-user",
    ]
    snapshot = store.get_session(turn_id)
    assert snapshot["summary_applied"] is True
    assert snapshot["summary_generated"] is False
    assert snapshot["summary_request_id"] == "c" * 32
    assert snapshot["original_messages"] == messages
    assert snapshot["canonical_history_source_messages"] == canonical_rows
    assert persistence.load_calls == [(conversation_id, 31)]
    assert persistence.publish_calls == []


@pytest.mark.parametrize("cache_failure", ["out_of_bounds", "load_error"])
def test_canonical_cache_out_of_bounds_preserves_history_when_summary_fails(cache_failure):
    turn_id = "turn-canonical-cache-out-of-bounds"
    conversation_id = f"conversation-{turn_id}"
    canonical_rows = [
        {"id": "old-user", "position": 0, "role": "user",
         "client_message_id": "client-old", "content": "Oldest request."},
        {"id": "old-assistant", "position": 1, "role": "assistant",
         "content": "Oldest answer."},
        {"id": "current-user", "position": 2, "role": "user",
         "client_message_id": "client-current", "content": "Current request."},
    ]
    canonical_entries = [
        {
            "message_id": row["id"],
            "position": row["position"],
            "role": row["role"],
            "fingerprint": str(index + 1) * 64,
            **({"client_message_id": row["client_message_id"]}
               if "client_message_id" in row else {}),
            **({"turn_outcome": "completed"} if row["role"] == "assistant" else {}),
        }
        for index, row in enumerate(canonical_rows)
    ]
    canonical_manifest = {
        "schema_version": 1,
        "source_kind": "canonical_history_snapshot_v1",
        "message_fingerprint_version": 1,
        "dependency_revision_version": 1,
        "conversation_id": conversation_id,
        "timeline_generation": 23,
        "messages": canonical_entries,
        "dependencies": [],
    }
    requested_prefix = {
        **canonical_manifest,
        "messages": canonical_entries[:2],
    }
    # This cached artifact reaches into the current request, outside the
    # maximum historical prefix permitted for this inference stage.
    out_of_bounds_manifest = {
        **canonical_manifest,
        "messages": canonical_entries,
    }
    inference_entries = [
        {
            "message_id": row["id"],
            "position": row["position"],
            "role": row["role"],
            "selection_kind": (
                "current_user" if row["id"] == "current-user"
                else "eligible_historical_turn_member"
            ),
            "fingerprint": canonical_entries[index]["fingerprint"],
            **({"client_message_id": row["client_message_id"]}
               if "client_message_id" in row else {}),
            **({"turn_outcome": "completed"} if row["role"] == "assistant" else {}),
        }
        for index, row in enumerate(canonical_rows)
    ]
    messages = [
        {"role": "user", "content": "Oldest request."},
        {"role": "assistant", "content": "Oldest answer."},
        {"role": "user", "content": "Current request."},
    ]
    provenance = [
        {"kind": "canonical_history", "message_id": row["id"]}
        for row in canonical_rows
    ]

    class SummaryPersistence:
        def __init__(self):
            self.publish_calls = []

        def load(self, _conversation_id, *, expected_timeline_generation):
            assert expected_timeline_generation == 23
            if cache_failure == "load_error":
                raise RuntimeError("cached summary storage unavailable")
            return {
                "artifact": {
                    "schema_version": 1,
                    "request_id": "b" * 32,
                    "source_type": "historical_chat",
                    "source_identity": historical_chat_source_identity(
                        out_of_bounds_manifest
                    ),
                    "purpose": "historical_chat",
                    "summary": "Must not be applied.",
                    "key_facts": [],
                    "uncertainties": [],
                },
                "source_manifest": out_of_bounds_manifest,
                "timeline_generation": 23,
                "coverage_message_count": 3,
                "coverage_end_position": 2,
            }

        def publish(self, *args, **kwargs):
            self.publish_calls.append((args, kwargs))
            return True

        def build_canonical_history_summary_manifest(
            self, _conversation_id, source, *, current_client_message_id,
            expected_timeline_generation, protected_recent_turns, user_group_count,
        ):
            assert current_client_message_id == "client-current"
            assert expected_timeline_generation == 23
            assert protected_recent_turns == 0
            assert user_group_count is None
            return {
                **source,
                "messages": source["messages"][:-1],
            }

    generation_calls = []

    def fail_generation(*_args, **_kwargs):
        generation_calls.append(True)
        raise RuntimeError("summary model unavailable")

    persistence = SummaryPersistence()
    store = ManagedContextSessionStore(
        summary_persistence=persistence,
        summarization_enabled=True,  # Explicit opt-in for deferred summary-path tests.
        summary_generator=fail_generation,
    )
    store.register_canonical_history_source(
        turn_id,
        {"manifest": canonical_manifest, "messages": canonical_rows},
    )
    event = prepare_event(
        turn_id,
        messages=messages,
        provenance=provenance,
        source_manifest={
            "timeline_generation": 23,
            "messages": inference_entries,
            "dependencies": [],
        },
        summary_source_manifest=requested_prefix,
    )
    event["conversation_id"] = conversation_id
    event["canonical_history_source_manifest"] = canonical_manifest
    store.handle_event(91, event)

    outcome = store.handle_event(
        91, validate_event(turn_id, model_position_count=4096)
    )

    assert outcome["decision"] == "fail"
    assert outcome["error"]["code"] == "context_budget_exceeded"
    assert generation_calls == [True]
    assert persistence.publish_calls == []
    snapshot = store.get_session(turn_id)
    assert snapshot["original_messages"] == messages
    assert snapshot["original_provenance"] == provenance
    assert snapshot["messages"] == messages
    assert snapshot["provenance"] == provenance
    assert snapshot["compacted_message_ids"] == []
    assert snapshot["summary_applied"] is False
    diagnostics = store.get_diagnostics(turn_id, outcome="not_completed")
    assert diagnostics["summary"]["accepted"] == 0
    assert diagnostics["summary"]["last_failure_code"] == (
        "context_summary_generation_failed"
    )

def test_disabled_message_summary_strategy_skips_lookup_and_fails_on_overflow():
    class MessageSummaryPersistence:
        def __init__(self):
            self.load_calls = []

        def load_message_summary(self, message_id, source_fingerprint):
            self.load_calls.append((message_id, source_fingerprint))
            raise AssertionError("Disabled message summaries must not be looked up.")

    persistence = MessageSummaryPersistence()
    store = ManagedContextSessionStore(
        summary_persistence=persistence,
        message_summaries_enabled=False,
    )
    messages = [
        {"role": "user", "content": "FULL HISTORICAL USER MESSAGE"},
        {"role": "user", "content": "FULL CURRENT USER MESSAGE"},
    ]
    provenance = [
        {
            "kind": "canonical_history",
            "message_id": "old-user",
            "position": 0,
            "source_fingerprint": "1" * 64,
            "selection_kind": "eligible_historical_turn_member",
            "role": "user",
        },
        {
            "kind": "canonical_history",
            "message_id": "current-user",
            "position": 1,
            "source_fingerprint": "2" * 64,
            "selection_kind": "current_user",
            "role": "user",
        },
    ]
    source_manifest = {
        "messages": [
            {
                "message_id": item["message_id"],
                "position": index,
                "role": item["role"],
                "selection_kind": item["selection_kind"],
            }
            for index, item in enumerate(provenance)
        ],
        "dependencies": [],
    }

    prepared = store.handle_event(
        91,
        prepare_event(
            "turn-message-summaries-disabled",
            messages=messages,
            provenance=provenance,
            source_manifest=source_manifest,
        ),
    )

    assert prepared["messages"] == messages
    assert persistence.load_calls == []

    decision = store.handle_event(
        91,
        validate_event(
            "turn-message-summaries-disabled",
            model_position_count=2048,
        ),
    )

    assert decision["decision"] == "fail"
    assert decision["error"]["code"] == "context_budget_exceeded"
    snapshot = store.get_session("turn-message-summaries-disabled")
    assert snapshot["messages"] == messages
    assert snapshot["compacted_message_ids"] == []
    assert persistence.load_calls == []



def test_message_summary_aggregation_builds_one_compact_history_context():
    class MessageSummaryPersistence:
        summaries = {
            "history-1": (
                "The user is developing betterVRAMd.\n\n"
                "RETAIN:\n- Uses llama.cpp.\n\n"
                "OPEN:\n- Model sleep/wake behaviour."
            ),
            "history-3": "Testing inference with Qwen3-VL-4B.",
        }

        def load_message_summary(self, message_id, source_fingerprint):
            return self.summaries.get(message_id)

    messages = [
        {"role": "user", "content": "FULL HISTORICAL USER MESSAGE ONE"},
        {"role": "assistant", "content": "FULL HISTORICAL ASSISTANT MESSAGE TWO"},
        {"role": "user", "content": "FULL HISTORICAL USER MESSAGE THREE"},
        {"role": "user", "content": "FULL CURRENT USER MESSAGE"},
    ]
    provenance = [
        {
            "kind": "canonical_history", "message_id": f"history-{index}",
            "source_fingerprint": str(index) * 64,
            "selection_kind": "eligible_historical_turn_member", "role": role,
            "position": index - 1,
        }
        for index, role in enumerate(("user", "assistant", "user"), start=1)
    ] + [{
        "kind": "canonical_history", "message_id": "current-user",
        "source_fingerprint": "4" * 64,
        "selection_kind": "current_user", "role": "user", "position": 3,
    }]
    source_manifest = {
        "messages": [
            {
                "message_id": item["message_id"],
                "position": item["position"],
                "role": item["role"],
                "selection_kind": item["selection_kind"],
            }
            for item in provenance
        ],
        "dependencies": [],
    }
    store = ManagedContextSessionStore(
        summary_persistence=MessageSummaryPersistence(),
        message_summaries_enabled=True,
        message_summary_aggregation_enabled=True,
    )

    prepared = store.handle_event(94, prepare_event(
        "turn-summary-aggregation",
        messages=messages,
        provenance=provenance,
        source_manifest=source_manifest,
    ))

    assert prepared["messages"] == messages
    assert prepared["provenance"] == provenance
    assert store.get_session("turn-summary-aggregation")["per_message_summary_checked_ids"] == []

    revised = store.handle_event(
        94,
        validate_event("turn-summary-aggregation", model_position_count=2000),
    )
    assert revised["decision"] == "revise"
    assert revised["messages"] == [
        {
            "role": "user",
            "content": (
                "CONTEXT:\n"
                "#1 The user is developing betterVRAMd.\n"
                "#2 FULL HISTORICAL ASSISTANT MESSAGE TWO\n"
                "#3 Testing inference with Qwen3-VL-4B.\n\n"
                "RETAIN:\n"
                "#1 Uses llama.cpp.\n\n"
                "OPEN:\n"
                "#1 Model sleep/wake behaviour."
            ),
        },
        messages[-1],
    ]
    assert [item["kind"] for item in revised["provenance"]] == [
        "aggregated_message_summaries",
        "canonical_history",
    ]
    snapshot = store.get_session("turn-summary-aggregation")
    assert snapshot["original_messages"] == messages
    assert snapshot["per_message_summary_checked_ids"] == [
        "history-1", "history-2", "history-3",
    ]
    assert snapshot["per_message_summary_hit_ids"] == ["history-1", "history-3"]
    assert snapshot["per_message_summary_missing_ids"] == ["history-2"]
    assert snapshot["per_message_summary_substituted_ids"] == []
    assert snapshot["per_message_summary_aggregated_ids"] == [
        "history-1", "history-3",
    ]


def test_message_summary_aggregation_uses_oldest_message_trim_as_fallback():
    class MessageSummaryPersistence:
        def load_message_summary(self, message_id, source_fingerprint):
            return f"Summary for {message_id}."

    messages = [
        {"role": "user", "content": "Oldest full message"},
        {"role": "assistant", "content": "Newer full message"},
        {"role": "user", "content": "Current full message"},
    ]
    provenance = [
        {
            "kind": "canonical_history", "message_id": message_id,
            "source_fingerprint": fingerprint,
            "selection_kind": "eligible_historical_turn_member", "role": role,
            "position": position,
        }
        for message_id, fingerprint, role, position in (
            ("oldest", "1" * 64, "user", 0),
            ("newer", "2" * 64, "assistant", 1),
        )
    ] + [{
        "kind": "canonical_history", "message_id": "current-user",
        "source_fingerprint": "3" * 64,
        "selection_kind": "current_user", "role": "user", "position": 2,
    }]
    source_manifest = {
        "messages": [
            {
                "message_id": item["message_id"],
                "position": item["position"],
                "role": item["role"],
                "selection_kind": item["selection_kind"],
            }
            for item in provenance
        ],
        "dependencies": [],
    }
    store = ManagedContextSessionStore(
        safety_margin_percent=5.0,
        summary_persistence=MessageSummaryPersistence(),
        message_summaries_enabled=True,
        message_summary_aggregation_enabled=True,
    )
    store.handle_event(95, prepare_event(
        "turn-summary-aggregation-trim",
        messages=messages,
        provenance=provenance,
        source_manifest=source_manifest,
    ))

    first = store.handle_event(
        95,
        validate_event("turn-summary-aggregation-trim", model_position_count=2000),
    )

    assert first["decision"] == "revise"
    assert len(first["messages"]) == 2
    assert "#1 Summary for oldest." in first["messages"][0]["content"]
    assert "#2 Summary for newer." in first["messages"][0]["content"]
    assert first["messages"][-1] == messages[-1]
    snapshot = store.get_session("turn-summary-aggregation-trim")
    assert snapshot["compacted_message_ids"] == []
    assert [entry["message_id"] for entry in snapshot["aggregated_history_entries"]] == [
        "oldest", "newer",
    ]

    second = store.handle_event(
        95,
        validate_event(
            "turn-summary-aggregation-trim",
            revision=1,
            model_position_count=2000,
        ),
    )
    assert second["decision"] == "revise"
    assert "#1 Summary for oldest." not in second["messages"][0]["content"]
    assert "#2 Summary for newer." in second["messages"][0]["content"]
    snapshot = store.get_session("turn-summary-aggregation-trim")
    assert snapshot["compacted_message_ids"] == ["oldest"]
    assert [entry["message_id"] for entry in snapshot["aggregated_history_entries"]] == [
        "newer",
    ]

    third = store.handle_event(
        95,
        validate_event(
            "turn-summary-aggregation-trim",
            revision=2,
            model_position_count=1000,
        ),
    )
    assert third == {"decision": "accept"}


def test_message_summary_aggregation_includes_tool_call_json_and_result_summary():
    class SummaryPersistence:
        def load_message_summary(self, message_id, source_fingerprint):
            return f"Summary for {message_id}."

        def list_tool_call_summaries(self, conversation_id):
            assert conversation_id == "conversation-turn-tool-summary-aggregation"
            return [{
                "tool_event_id": "event-tool-1",
                "tool_call_id": "call-tool-1",
                "tool_name": "lookup_records",
                "summary": (
                    '{"id":"call-tool-1","type":"function","function":'
                    '{"name":"lookup_records","arguments":{"query":"open"}}}'
                ),
                "tool_status": "completed",
                "tool_created_at": 10.0,
                "request_position": 0,
                "result_artifact": {
                    "summary": "Two records are open.",
                    "key_facts": ["Record A is open", "Record B is open"],
                    "uncertainties": [],
                },
            }]

    messages = [
        {"role": "user", "content": "Find open records."},
        {"role": "assistant", "content": "I found two records."},
        {"role": "user", "content": "What about the older request?"},
    ]
    provenance = [
        {
            "kind": "canonical_history", "message_id": message_id,
            "source_fingerprint": fingerprint,
            "selection_kind": selection_kind, "role": role, "position": position,
        }
        for message_id, fingerprint, selection_kind, role, position in (
            ("history-user", "1" * 64, "eligible_historical_turn_member", "user", 0),
            ("history-assistant", "2" * 64, "eligible_historical_turn_member", "assistant", 1),
            ("current-user", "3" * 64, "current_user", "user", 2),
        )
    ]
    source_manifest = {
        "messages": [
            {
                "message_id": item["message_id"],
                "position": item["position"],
                "role": item["role"],
                "selection_kind": item["selection_kind"],
            }
            for item in provenance
        ],
        "dependencies": [],
    }
    store = ManagedContextSessionStore(
        summary_persistence=SummaryPersistence(),
        message_summaries_enabled=True,
        message_summary_aggregation_enabled=True,
    )
    store.handle_event(97, prepare_event(
        "turn-tool-summary-aggregation",
        messages=messages,
        provenance=provenance,
        source_manifest=source_manifest,
    ))

    result = store.handle_event(
        97,
        validate_event("turn-tool-summary-aggregation", model_position_count=2000),
    )

    assert result["decision"] == "revise"
    aggregate = result["messages"][0]["content"]
    assert "Summary for history-user." in aggregate
    assert "Tool call JSON:" in aggregate
    assert '"lookup_records"' in aggregate
    assert "Summary of result for Tool call lookup_records" in aggregate
    assert "Two records are open." in aggregate
    snapshot = store.get_session("turn-tool-summary-aggregation")
    assert snapshot["original_messages"] == messages
    assert [
        entry.get("tool_event_id") for entry in snapshot["aggregated_history_entries"]
        if entry.get("tool_event_id")
    ] == ["event-tool-1", "event-tool-1"]

    second = store.handle_event(
        97,
        validate_event(
            "turn-tool-summary-aggregation",
            revision=1,
            model_position_count=2000,
        ),
    )
    assert second["decision"] == "revise"

    third = store.handle_event(
        97,
        validate_event(
            "turn-tool-summary-aggregation",
            revision=2,
            model_position_count=2000,
        ),
    )
    assert third["decision"] == "revise"
    trimmed = store.get_session("turn-tool-summary-aggregation")
    assert trimmed["compacted_tool_summary_count"] == 1
    assert trimmed["compacted_tool_event_ids"] == ["event-tool-1"]
    assert not any(
        entry.get("tool_event_id") == "event-tool-1"
        for entry in trimmed["aggregated_history_entries"]
    )


def test_message_summary_aggregation_is_preserved_across_context_stages():
    class MessageSummaryPersistence:
        def __init__(self):
            self.load_calls = []

        def load_message_summary(self, message_id, source_fingerprint):
            self.load_calls.append(message_id)
            return f"Summary for {message_id}."

    messages = [
        {"role": "user", "content": "Original historical user message"},
        {"role": "assistant", "content": "Original historical assistant message"},
        {"role": "user", "content": "Current user message"},
    ]
    provenance = [
        {
            "kind": "canonical_history", "message_id": message_id,
            "source_fingerprint": fingerprint,
            "selection_kind": selection_kind, "role": role, "position": position,
        }
        for message_id, fingerprint, selection_kind, role, position in (
            ("history-user", "1" * 64, "eligible_historical_turn_member", "user", 0),
            ("history-assistant", "2" * 64, "eligible_historical_turn_member", "assistant", 1),
            ("current-user", "3" * 64, "current_user", "user", 2),
        )
    ]
    source_manifest = {
        "messages": [
            {
                "message_id": item["message_id"],
                "position": item["position"],
                "role": item["role"],
                "selection_kind": item["selection_kind"],
            }
            for item in provenance
        ],
        "dependencies": [],
    }
    persistence = MessageSummaryPersistence()
    store = ManagedContextSessionStore(
        summary_persistence=persistence,
        message_summaries_enabled=True,
        message_summary_aggregation_enabled=True,
    )
    prepared = store.handle_event(96, prepare_event(
        "turn-summary-aggregation-stages",
        messages=messages,
        provenance=provenance,
        source_manifest=source_manifest,
    ))
    assert prepared["messages"] == messages
    assert persistence.load_calls == []

    first = store.handle_event(
        96,
        validate_event("turn-summary-aggregation-stages", model_position_count=2000),
    )
    assert first["decision"] == "revise"
    assert len(first["messages"]) == 2
    assert len(persistence.load_calls) == 2

    # A resumed stage continues from the exact candidate and provenance
    # prepared by the preceding stage, including its aggregated history.
    second_event = prepare_event(
        "turn-summary-aggregation-stages",
        stage_id="stage-2",
        stage_sequence=2,
        messages=first["messages"],
        provenance=first["provenance"],
        source_manifest=source_manifest,
    )
    second = store.handle_event(96, second_event)

    assert second["messages"] == first["messages"]
    assert second["provenance"] == first["provenance"]
    assert len(persistence.load_calls) == 2
    assert store.get_session("turn-summary-aggregation-stages")[
        "aggregated_history_source_ids"
    ] == ["history-user", "history-assistant"]


def test_message_summary_aggregation_falls_back_to_original_when_summary_is_invalid():
    class MessageSummaryPersistence:
        def load_message_summary(self, message_id, source_fingerprint):
            if message_id == "history-user":
                return "RETAIN: facts without a CONTEXT section"
            return "A valid saved summary."

    messages = [
        {"role": "user", "content": "Original user message survives invalid summary."},
        {"role": "assistant", "content": "Original assistant message."},
        {"role": "user", "content": "Current user message."},
    ]
    provenance = [
        {
            "kind": "canonical_history", "message_id": message_id,
            "source_fingerprint": fingerprint,
            "selection_kind": selection_kind, "role": role, "position": position,
        }
        for message_id, fingerprint, selection_kind, role, position in (
            ("history-user", "1" * 64, "eligible_historical_turn_member", "user", 0),
            ("history-assistant", "2" * 64, "eligible_historical_turn_member", "assistant", 1),
            ("current-user", "3" * 64, "current_user", "user", 2),
        )
    ]
    source_manifest = {
        "messages": [
            {
                "message_id": item["message_id"],
                "position": item["position"],
                "role": item["role"],
                "selection_kind": item["selection_kind"],
            }
            for item in provenance
        ],
        "dependencies": [],
    }
    store = ManagedContextSessionStore(
        summary_persistence=MessageSummaryPersistence(),
        message_summaries_enabled=True,
        message_summary_aggregation_enabled=True,
    )

    prepared = store.handle_event(97, prepare_event(
        "turn-summary-aggregation-invalid",
        messages=messages,
        provenance=provenance,
        source_manifest=source_manifest,
    ))
    assert prepared["messages"] == messages

    revised = store.handle_event(
        97,
        validate_event("turn-summary-aggregation-invalid", model_position_count=2000),
    )
    assert revised["decision"] == "revise"
    aggregate = revised["messages"][0]["content"]
    assert "#1 Original user message survives invalid summary." in aggregate
    assert "#1 No summary available." not in aggregate
    assert "#2 A valid saved summary." in aggregate
    snapshot = store.get_session("turn-summary-aggregation-invalid")
    assert snapshot["per_message_summary_missing_ids"] == ["history-user"]
    assert snapshot["per_message_summary_aggregated_ids"] == ["history-assistant"]


