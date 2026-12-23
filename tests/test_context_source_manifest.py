import hashlib
import json

import pytest

from vramd.context.source_manifest import (
    ContextSourceError,
    build_context_source_snapshot,
)


def _message(message_id, position, role, content, *, client_id=None, tool_protocol=None):
    return {
        "id": message_id,
        "position": position,
        "role": role,
        "content": content,
        "client_message_id": client_id,
        "tool_protocol": tool_protocol,
    }


def test_source_manifest_uses_canonical_database_ids_and_stable_fingerprints():
    protocol = [
        {"role": "assistant", "content": None, "tool_calls": [{"id": "call-1"}]},
        {"role": "tool", "tool_call_id": "call-1", "content": "result"},
    ]
    messages = [
        _message("db-user-1", 2, "user", {"text": "Earlier"}, client_id="client-1"),
        _message(
            "db-assistant-1", 3, "assistant", "Answer",
            client_id="assistant-client-1", tool_protocol=protocol,
        ),
        _message("db-user-2", 4, "user", "Current", client_id="client-current"),
    ]

    snapshot = build_context_source_snapshot(
        messages, [], current_client_message_id="client-current"
    )

    assert [item["message_id"] for item in snapshot["messages"]] == [
        "db-user-1", "db-assistant-1", "db-user-2"
    ]
    assert snapshot["messages"][0]["client_message_id"] == "client-1"
    assert snapshot["messages"][-1]["selection_kind"] == "current_user"
    assert snapshot["messages"][0]["selection_kind"] == "eligible_historical_turn_member"
    assert snapshot["messages"][1]["turn_outcome"] == "completed"
    expected_payload = {
        "fingerprint_version": 1,
        "role": "assistant",
        "content": "Answer",
        "tool_protocol": protocol,
    }
    expected = hashlib.sha256(
        json.dumps(
            expected_payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    ).hexdigest()
    assert snapshot["messages"][1]["fingerprint"] == expected
    assert snapshot["schema_version"] == 1
    assert snapshot["selection_rules_version"] == "conversation_turn_selection_v1"


def test_persisted_tool_protocol_changes_the_assistant_fingerprint():
    base = _message(
        "db-assistant", 1, "assistant", "Answer",
        client_id="assistant-client",
        tool_protocol=[{"role": "tool", "tool_call_id": "call-1", "content": "first"}],
    )
    changed = {
        **base,
        "tool_protocol": [
            {"role": "tool", "tool_call_id": "call-1", "content": "changed"}
        ],
    }
    current = _message("db-current", 2, "user", "Next", client_id="client-current")

    first = build_context_source_snapshot(
        [base, current], [], current_client_message_id="client-current"
    )
    second = build_context_source_snapshot(
        [changed, current], [], current_client_message_id="client-current"
    )

    assert first["messages"][0]["fingerprint"] != second["messages"][0]["fingerprint"]


def test_source_manifest_deduplicates_identical_dependencies_in_first_seen_order():
    image = {
        "kind": "image_attachment",
        "source_id": "a" * 32,
        "sha256": "b" * 64,
        "size_bytes": 45,
        "mime_type": "image/png",
    }
    document = {
        "kind": "library_document",
        "source_id": "c" * 32,
        "sha256": "d" * 64,
        "size_bytes": 120,
        "mime_type": "text/markdown",
        "materialized_text_sha256": "e" * 64,
        "materialized_text_size_bytes": 120,
    }
    current = _message("db-current", 0, "user", "Prompt", client_id="client-current")

    snapshot = build_context_source_snapshot(
        [current], [image, document, image], current_client_message_id="client-current"
    )

    assert snapshot["dependencies"] == [image, document]


def test_source_manifest_rejects_conflicting_revisions_for_same_dependency():
    first = {
        "kind": "image_attachment",
        "source_id": "a" * 32,
        "sha256": "b" * 64,
        "size_bytes": 45,
        "mime_type": "image/png",
    }
    changed = {**first, "sha256": "c" * 64}
    current = _message("db-current", 0, "user", "Prompt", client_id="client-current")

    with pytest.raises(ContextSourceError, match="conflicting content revisions"):
        build_context_source_snapshot(
            [current], [first, changed], current_client_message_id="client-current"
        )


def test_pdf_dependency_tracks_source_and_materialized_text_revisions_separately():
    pdf = {
        "kind": "library_document",
        "source_id": "a" * 32,
        "sha256": "b" * 64,
        "size_bytes": 2048,
        "mime_type": "application/pdf",
        "materialized_text_sha256": "c" * 64,
        "materialized_text_size_bytes": 321,
        "extraction_method": "pypdf",
    }
    current = _message("db-current", 0, "user", "Prompt", client_id="client-current")

    snapshot = build_context_source_snapshot(
        [current], [pdf], current_client_message_id="client-current"
    )

    dependency = snapshot["dependencies"][0]
    assert dependency["sha256"] == "b" * 64
    assert dependency["materialized_text_sha256"] == "c" * 64
    assert dependency["extraction_method"] == "pypdf"


@pytest.mark.parametrize(
    "messages",
    [
        [],
        [_message("db-user", 0, "user", "Prompt", client_id="other")],
        [
            _message("db-user-1", 0, "user", "Prompt", client_id="client-current"),
            _message("db-user-2", 0, "user", "Duplicate position", client_id="client-current"),
        ],
    ],
)
def test_source_manifest_rejects_missing_or_inconsistent_current_source(messages):
    with pytest.raises(ContextSourceError):
        build_context_source_snapshot(
            messages, [], current_client_message_id="client-current"
        )



def test_canonical_history_manifest_keeps_irregular_rows_without_turn_selection():
    from vramd.context.source_manifest import build_canonical_history_source_manifest

    protocol = [
        {"role": "assistant", "content": None, "tool_calls": [{"id": "call-1"}]},
        {"role": "tool", "tool_call_id": "call-1", "content": {"ok": True}},
    ]
    messages = [
        _message("db-system", 1, "system", "Persisted system note"),
        _message("db-user", 4, "user", "Question without adjacent answer"),
        _message(
            "db-assistant-failed", 8, "assistant",
            {"status": "failed", "partial_text": "Partial response"},
            tool_protocol=protocol,
        ),
        _message("db-developer", 12, "developer", {"note": "later instruction"}),
        _message("db-user-last", 19, "user", "Latest message"),
    ]

    manifest = build_canonical_history_source_manifest(
        messages,
        [],
        conversation_id="conversation-1",
        timeline_generation=7,
    )

    assert manifest["source_kind"] == "canonical_history_snapshot_v1"
    assert manifest["conversation_id"] == "conversation-1"
    assert manifest["timeline_generation"] == 7
    assert [entry["message_id"] for entry in manifest["messages"]] == [
        "db-system", "db-user", "db-assistant-failed", "db-developer", "db-user-last"
    ]
    assert [entry["position"] for entry in manifest["messages"]] == [1, 4, 8, 12, 19]
    assert all("selection_kind" not in entry for entry in manifest["messages"])
    assert manifest["messages"][2]["turn_outcome"] == "failed"


def test_canonical_history_manifest_tracks_persisted_tool_protocol_revision():
    from vramd.context.source_manifest import build_canonical_history_source_manifest

    first = _message(
        "db-assistant", 3, "assistant", {"status": "interrupted"},
        tool_protocol=[{"role": "tool", "tool_call_id": "call-1", "content": "first"}],
    )
    changed = {
        **first,
        "tool_protocol": [
            {"role": "tool", "tool_call_id": "call-1", "content": "changed"}
        ],
    }

    first_manifest = build_canonical_history_source_manifest(
        [first], [], conversation_id="conversation-1", timeline_generation=1
    )
    changed_manifest = build_canonical_history_source_manifest(
        [changed], [], conversation_id="conversation-1", timeline_generation=1
    )

    assert first_manifest["messages"][0]["fingerprint"] != changed_manifest["messages"][0]["fingerprint"]


def test_canonical_history_manifest_allows_empty_history_and_rejects_duplicate_ids():
    from vramd.context.source_manifest import build_canonical_history_source_manifest

    empty = build_canonical_history_source_manifest(
        [], [], conversation_id="conversation-1", timeline_generation=0
    )
    assert empty["messages"] == []

    duplicate = [
        _message("same-id", 1, "user", "first"),
        _message("same-id", 2, "assistant", "second"),
    ]
    with pytest.raises(ContextSourceError, match="duplicate database IDs"):
        build_canonical_history_source_manifest(
            duplicate, [], conversation_id="conversation-1", timeline_generation=0
        )
