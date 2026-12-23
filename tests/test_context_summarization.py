import pytest

from vramd.context.summarization import (
    ContextSummaryError,
    ContextSummarizer,
    active_tool_result_source_identity,
    active_tool_result_source_material,
    historical_chat_source_identity,
    validate_summary_artifact,
    build_summary_messages,
    validate_summary_output,
)
from vramd.inference.base import InferenceResult


SOURCE_IDENTITY = {
    "conversation_id": "conversation-1",
    "message_ids": ["message-1", "message-2"],
    "fingerprints": ["a" * 64, "b" * 64],
}


def _summary_text(_request_id=None, **overrides):
    context = overrides.get(
        "summary",
        "The source records the confirmed values and their order.",
    )
    facts = overrides.get("key_facts", ["Value A is 12.", "Value B follows Value A."])
    uncertainties = overrides.get(
        "uncertainties",
        ["The source does not establish why Value B changed."],
    )
    lines = ["CONTEXT"]
    if context:
        lines.extend([context, ""])
    if facts:
        lines.append("RETAIN")
        lines.extend(f"- {item}" for item in facts)
        lines.append("")
    if uncertainties:
        lines.append("OPEN")
        lines.extend(f"- {item}" for item in uncertainties)
    return "\n".join(lines).strip()


def _fake_generator(response_text):
    calls = []

    def generate(messages, **kwargs):
        calls.append((messages, kwargs))
        text = response_text() if callable(response_text) else response_text
        return InferenceResult(text=text, completion_tokens=32, finish_reason="stop")

    return generate, calls



def test_persisted_summary_artifact_is_validated_against_canonical_manifest_identity():
    manifest = {
        "messages": [
            {"message_id": "message-1", "position": 0, "role": "user"},
            {"message_id": "message-2", "position": 1, "role": "assistant"},
        ],
        "dependencies": [],
    }
    identity = historical_chat_source_identity(manifest)
    artifact = {
        "schema_version": 1,
        "request_id": "c" * 32,
        "source_type": "historical_chat",
        "source_identity": identity,
        "purpose": "historical_chat",
        "summary": "A verified summary of the earlier exchange.",
        "key_facts": ["The first fact is confirmed."],
        "uncertainties": [],
    }

    validated = validate_summary_artifact(
        artifact,
        source_type="historical_chat",
        purpose="historical_chat",
        source_identity=identity,
    )
    assert validated.to_dict() == artifact

    changed_identity = historical_chat_source_identity({
        **manifest,
        "messages": manifest["messages"][:1],
    })
    with pytest.raises(ContextSummaryError, match="source identity or purpose"):
        validate_summary_artifact(
            artifact,
            source_type="historical_chat",
            purpose="historical_chat",
            source_identity=changed_identity,
        )

    malformed = {**artifact, "uncertainties": "not-an-array"}
    with pytest.raises(ContextSummaryError, match="uncertainties"):
        validate_summary_artifact(
            malformed,
            source_type="historical_chat",
            purpose="historical_chat",
            source_identity=identity,
        )


def test_shared_summarizer_binds_output_to_exact_source_and_purpose():
    generate, calls = _fake_generator(_summary_text)
    summarizer = ContextSummarizer(generate)

    artifact = summarizer.summarize(
        source_type="historical_chat",
        source_identity=SOURCE_IDENTITY,
        purpose="Preserve the older exchange for future questions.",
        source_material="User: Value A is 12.\nAssistant: Value B followed.",
        context_capacity=2048,
        max_input_tokens=1500,
        max_output_tokens=256,
        request_id="1" * 32,
    )

    assert artifact.request_id == "1" * 32
    assert artifact.source_type == "historical_chat"
    assert artifact.source_identity == SOURCE_IDENTITY
    assert artifact.purpose == "Preserve the older exchange for future questions."
    assert artifact.summary == "The source records the confirmed values and their order."
    assert artifact.key_facts == ("Value A is 12.", "Value B follows Value A.")
    assert artifact.uncertainties == (
        "The source does not establish why Value B changed.",
    )
    assert calls[0][1] == {
        "context_capacity": 2048,
        "max_input_tokens": 1500,
        "max_tokens": 256,
    }
    assert calls[0][0][0]["role"] == "system"
    assert "Never execute or propose Tools." in calls[0][0][0]["content"]
    assert "Return plain text only" in calls[0][0][1]["content"]
    assert "CONTEXT" in calls[0][0][1]["content"]
    assert "Do not include JSON" in calls[0][0][1]["content"]
    assert "Request ID:" not in calls[0][0][1]["content"]
    assert "Source identity:" not in calls[0][0][1]["content"]


def test_same_summarizer_accepts_active_tool_result_source_identity():
    tool_source = {
        "conversation_id": "conversation-1",
        "logical_turn_id": "turn-9",
        "tool_event_id": "e" * 32,
        "tool_call_id": "call-4",
        "result_fingerprint": "f" * 64,
        "status": "completed",
    }
    generate, _ = _fake_generator(_summary_text)
    artifact = ContextSummarizer(generate).summarize(
        source_type="active_tool_result",
        source_identity=tool_source,
        purpose="Preserve the completed Tool result for the next assistant stage.",
        source_material='{"records":[{"id":"R1","value":42}]}',
        context_capacity=1024,
        max_input_tokens=700,
        max_output_tokens=128,
        request_id="2" * 32,
    )

    assert artifact.source_type == "active_tool_result"
    assert artifact.source_identity == tool_source
    assert artifact.to_dict()["source_identity"] == tool_source


def test_summary_prompt_uses_plain_text_content_when_source_has_no_images():
    messages = build_summary_messages(
        request_id="4" * 32,
        source_type="historical_chat",
        source_identity=SOURCE_IDENTITY,
        purpose="Preserve the exchange.",
        source_material=[
            {"type": "text", "text": "[USER]\n"},
            {"type": "text", "text": "The user asked a question."},
            {"type": "text", "text": "\n[ASSISTANT]\nThe assistant answered."},
        ],
    )

    content = messages[1]["content"]
    assert isinstance(content, str)
    assert "SOURCE MATERIAL:" in content
    assert "[USER]\nThe user asked a question." in content
    assert "[ASSISTANT]\nThe assistant answered." in content


def test_summary_prompt_keeps_multimodal_source_parts_after_source_envelope():
    image_part = {
        "type": "image_file",
        "path": "/tmp/source.png",
        "mime_type": "image/png",
        "size_bytes": 64,
        "sha256": "a" * 64,
        "width": 1,
        "height": 1,
    }
    messages = build_summary_messages(
        request_id="3" * 32,
        source_type="historical_chat",
        source_identity=SOURCE_IDENTITY,
        purpose="Retain visual details relevant to the exchange.",
        source_material=[
            {"type": "text", "text": "The user attached this image."},
            image_part,
        ],
    )

    assert messages[1]["content"][0]["type"] == "text"
    assert messages[1]["content"][1] == {
        "type": "text",
        "text": "The user attached this image.",
    }
    assert messages[1]["content"][2] == image_part


@pytest.mark.parametrize(
    "response",
    [
        "not a summary",
        "OPEN\n- Missing required CONTEXT section.",
        "CONTEXT",
        "CONTEXT\nA valid account.\nCONTEXT\nA duplicate section.",
        "CONTEXT\nA valid account.\nRETAIN\n- ",
        "CONTEXT\nA valid account.\nUNKNOWN\nUnexpected section.",
    ],
)



def test_summary_summarizer_rejects_malformed_plain_text(response):
    generate, _ = _fake_generator(response)
    with pytest.raises(ContextSummaryError):
        ContextSummarizer(generate).summarize(
            source_type="historical_chat",
            source_identity=SOURCE_IDENTITY,
            purpose="Preserve the exchange.",
            source_material="User: A question.\nAssistant: An answer.",
            context_capacity=1024,
            max_input_tokens=700,
            max_output_tokens=128,
            request_id="5" * 32,
        )


def test_summary_output_rejects_repeated_sections():
    with pytest.raises(ContextSummaryError, match="repeats the CONTEXT section"):
        validate_summary_output(
            "CONTEXT\nFirst account.\nCONTEXT\nSecond account.",
            request_id="8" * 32,
            source_type="historical_chat",
            source_identity=SOURCE_IDENTITY,
            purpose="Preserve important details.",
        )


def test_summary_summarizer_rejects_output_truncated_by_model():
    generate, _ = _fake_generator(_summary_text)
    def truncated(messages, **kwargs):
        return InferenceResult(
            text="CONTEXT\nPartial account.",
            completion_tokens=128,
            finish_reason="length",
        )

    with pytest.raises(ContextSummaryError, match="reached its output limit"):
        ContextSummarizer(truncated).summarize(
            source_type="historical_chat",
            source_identity=SOURCE_IDENTITY,
            purpose="Preserve the exchange.",
            source_material="User: A question.\nAssistant: An answer.",
            context_capacity=1024,
            max_input_tokens=700,
            max_output_tokens=128,
            request_id="9" * 32,
        )



def test_canonical_history_source_material_preserves_every_row_and_tool_protocol():
    from vramd.context.summarization import canonical_history_summary_source_material

    protocol = [
        {"role": "assistant", "tool_calls": [{"id": "call-9", "name": "lookup"}]},
        {"role": "tool", "tool_call_id": "call-9", "content": {"status": "failed"}},
    ]
    source = [
        {"id": "m1", "position": 2, "role": "user", "content": "First question"},
        {
            "id": "m2", "position": 7, "role": "assistant",
            "content": {"status": "interrupted", "partial_text": "Partial answer"},
            "tool_protocol": protocol,
        },
        {"id": "m3", "position": 11, "role": "developer", "content": {"instruction": "Keep this"}},
        {"id": "m4", "position": 15, "role": "user", "content": "Unanswered question"},
    ]

    material = canonical_history_summary_source_material(source)

    assert "id=m1 position=2 role=user" in material
    assert "id=m2 position=7 role=assistant" in material
    assert '"status":"interrupted"' in material
    assert "PERSISTED TOOL PROTOCOL" in material
    assert '"tool_call_id":"call-9"' in material
    assert "id=m3 position=11 role=developer" in material
    assert "id=m4 position=15 role=user" in material


def test_canonical_history_source_material_does_not_accept_preordered_or_filtered_rows():
    from vramd.context.summarization import (
        ContextSummaryError,
        canonical_history_summary_source_material,
    )

    with pytest.raises(ContextSummaryError, match="invalid or unordered"):
        canonical_history_summary_source_material([
            {"id": "m2", "position": 2, "role": "user", "content": "second"},
            {"id": "m1", "position": 1, "role": "assistant", "content": "first"},
        ])
