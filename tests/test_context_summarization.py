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
    assert "Return plain text;" in calls[0][0][1]["content"]
    assert "CONTEXT" in calls[0][0][1]["content"]
    assert "Do not include an introduction, conclusion, JSON, request metadata, or Markdown fences." in calls[0][0][1]["content"]
    assert "Request ID:" not in calls[0][0][1]["content"]
    assert "Source identity:" not in calls[0][0][1]["content"]



def test_historical_summarizer_uses_message_boundary_map_reduce_after_native_overflow():
    from vramd.inference.base import InferenceContextBudgetError

    calls = []
    progress = []

    def generate(messages, **kwargs):
        prompt = messages[1]["content"]
        source = prompt.split("SOURCE MATERIAL:\n", 1)[1]
        calls.append((source, kwargs))
        if len(source) > 520:
            raise InferenceContextBudgetError("measured overflow")
        if "PARTIAL SUMMARY" in source:
            labels = [f"fact-{index}" for index in range(1, 5) if f"fact-{index}" in source]
            text = "CONTEXT\n- " + ", ".join(labels)
        else:
            label = next((f"fact-{index}" for index in range(1, 5) if f"fact-{index}" in source), "segment")
            text = f"CONTEXT\n- {label} retained."
        return InferenceResult(text=text, finish_reason="stop")

    groups = [
        [{"type": "text", "text": f"\n[CANONICAL USER MESSAGE id={index}]\nfact-{index} " + ("routine detail " * 70)}]
        for index in range(1, 5)
    ]
    artifact = ContextSummarizer(generate).summarize_historical(
        source_identity=SOURCE_IDENTITY,
        source_groups=groups,
        context_capacity=2048,
        max_input_tokens=1500,
        max_output_tokens=256,
        on_progress=lambda stage, message: progress.append((stage, message)),
    )

    assert artifact.source_identity == SOURCE_IDENTITY
    assert "fact-1" in artifact.summary
    assert "fact-2" in artifact.summary
    assert "fact-3" in artifact.summary
    assert "fact-4" in artifact.summary
    assert any("summary_map_start" == stage for stage, _ in progress)
    assert any(stage == "summary_map" for stage, _ in progress)
    assert any(stage == "summary_reduce" for stage, _ in progress)
    mapped_sources = [source for source, _ in calls if "PARTIAL SUMMARY" not in source]
    assert len(mapped_sources) >= 4
    assert all(any(f"fact-{index}" in source for source in mapped_sources) for index in range(1, 5))


def test_historical_summarizer_can_disable_map_reduce_fallback():
    from vramd.inference.base import InferenceContextBudgetError

    calls = []

    def generate(messages, **_kwargs):
        calls.append(messages)
        raise InferenceContextBudgetError("measured overflow")

    groups = [
        [{"type": "text", "text": f"[CANONICAL USER MESSAGE id={index}]\n" + ("detail " * 100)}]
        for index in range(1, 4)
    ]
    with pytest.raises(InferenceContextBudgetError, match="measured overflow"):
        ContextSummarizer(generate).summarize_historical(
            source_identity=SOURCE_IDENTITY,
            source_groups=groups,
            context_capacity=2048,
            max_input_tokens=1500,
            max_output_tokens=256,
            allow_map_reduce=False,
        )

    assert len(calls) == 1


def test_historical_summarizer_maps_when_native_generation_does_not_compress_source():
    calls = []

    def generate(messages, **kwargs):
        source = messages[1]["content"].split("SOURCE MATERIAL:\n", 1)[1]
        calls.append(source)
        if len(calls) == 1:
            return InferenceResult(
                text="CONTEXT\n" + ("same detail " * 30),
                history_tokens=200,
                summary_tokens=200,
                finish_reason="stop",
            )
        return InferenceResult(text="CONTEXT\n- Compact fact.", finish_reason="stop")

    groups = [
        [{"type": "text", "text": "[CANONICAL USER MESSAGE id=1]\n" + ("detail " * 100)}],
        [{"type": "text", "text": "[CANONICAL USER MESSAGE id=2]\n" + ("other " * 100)}],
    ]
    artifact = ContextSummarizer(generate).summarize_historical(
        source_identity=SOURCE_IDENTITY,
        source_groups=groups,
        context_capacity=2048,
        max_input_tokens=1500,
        max_output_tokens=256,
    )
    assert artifact.summary == "Compact fact."
    assert len(calls) == 2
    assert "id=1" in calls[1] and "id=2" in calls[1]




def test_small_historical_chat_uses_message_map_before_final_reduce():
    calls = []
    progress = []

    def generate(messages, **_kwargs):
        source = messages[1]["content"].split("SOURCE MATERIAL:\n", 1)[1]
        calls.append(source)
        facts = [f"fact-{index}" for index in range(1, 5) if f"fact-{index}" in source]
        if "PARTIAL SUMMARY" in source:
            return InferenceResult(text="CONTEXT\n- " + "; ".join(facts), finish_reason="stop")
        return InferenceResult(text="CONTEXT\n- " + "; ".join(facts), finish_reason="stop")

    groups = [
        [{"type": "text", "text": f"[CANONICAL USER MESSAGE id={index}]\nfact-{index} important detail."}]
        for index in range(1, 5)
    ]
    artifact = ContextSummarizer(generate).summarize_historical(
        source_identity=SOURCE_IDENTITY,
        source_groups=groups,
        context_capacity=2048,
        max_input_tokens=1500,
        max_output_tokens=256,
        map_first=True,
        on_progress=lambda stage, message: progress.append((stage, message)),
    )

    assert len(calls) == 3
    assert "fact-1" in calls[0] and "fact-2" in calls[0]
    assert "fact-3" not in calls[0]
    assert "fact-3" in calls[1] and "fact-4" in calls[1]
    assert "PARTIAL SUMMARY" in calls[2]
    assert all(f"fact-{index}" in artifact.summary for index in range(1, 5))
    assert any(stage == "summary_map_start" for stage, _ in progress)
    assert any(stage == "summary_reduce" for stage, _ in progress)



def test_historical_map_reduce_recursively_reduces_when_final_output_limit_is_hit():
    reduce_attempts = 0
    progress = []

    def generate(messages, **_kwargs):
        nonlocal reduce_attempts
        source = messages[1]["content"].split("SOURCE MATERIAL:\n", 1)[1]
        facts = [f"fact-{index}" for index in range(1, 9) if f"fact-{index}" in source]
        if "PARTIAL SUMMARY" in source:
            reduce_attempts += 1
            if source.count("PARTIAL SUMMARY") >= 4 and reduce_attempts == 1:
                return InferenceResult(
                    text="CONTEXT\n- truncated reduction",
                    finish_reason="length",
                )
        return InferenceResult(
            text="CONTEXT\n- " + ", ".join(facts),
            finish_reason="stop",
        )

    groups = [
        [{"type": "text", "text": f"[CANONICAL USER MESSAGE position={index}]\nfact-{index} detail."}]
        for index in range(1, 9)
    ]
    artifact = ContextSummarizer(generate).summarize_historical(
        source_identity=SOURCE_IDENTITY,
        source_groups=groups,
        context_capacity=2048,
        max_input_tokens=1500,
        max_output_tokens=256,
        map_first=True,
        on_progress=lambda stage, message: progress.append((stage, message)),
    )

    assert reduce_attempts >= 4
    assert all(f"fact-{index}" in artifact.summary for index in range(1, 9))
    assert any(stage == "summary_reduce" for stage, _ in progress)



def test_summary_parser_treats_unsectioned_plain_text_as_context():
    artifact = validate_summary_output(
        "The Scheduler owns automatic sleep and wake decisions. "
        "Only one model may be awake at a time.",
        request_id="4" * 32,
        source_type="historical_chat",
        source_identity=SOURCE_IDENTITY,
        purpose="historical_chat",
    )

    assert artifact.summary == (
        "The Scheduler owns automatic sleep and wake decisions. "
        "Only one model may be awake at a time."
    )
    assert artifact.key_facts == ()
    assert artifact.uncertainties == ()


def test_summary_parser_accepts_compact_bullets_when_small_model_omits_context_heading():
    artifact = validate_summary_output(
        "- Atlas migration remains active.\n- OCR-77 is unresolved.",
        request_id="3" * 32,
        source_type="historical_chat",
        source_identity=SOURCE_IDENTITY,
        purpose="historical_chat",
    )
    assert artifact.summary == "Atlas migration remains active.\nOCR-77 is unresolved."

def test_summary_artifact_omits_empty_optional_sections_from_persistence():
    identity = {"conversation_id": "conversation-1", "message_id": "message-1"}
    artifact = validate_summary_output(
        "CONTEXT\nA useful summary.\nRETAIN\n- None\nOPEN\n- None.",
        request_id="b" * 32,
        source_type="conversation_message",
        source_identity=identity,
        purpose="conversation_message",
    )

    persisted = artifact.to_dict()
    assert persisted["summary"] == "A useful summary."
    assert "key_facts" not in persisted
    assert "uncertainties" not in persisted

    restored = validate_summary_artifact(
        persisted,
        source_type="conversation_message",
        purpose="conversation_message",
        source_identity=identity,
    )
    assert restored.key_facts == ()
    assert restored.uncertainties == ()


def test_summary_parser_discards_model_none_filler_in_optional_sections():
    artifact = validate_summary_output(
        "CONTEXT\n- A useful fact.\nRETAIN\n- None\nOPEN\n- None.",
        request_id="a" * 32,
        source_type="historical_chat",
        source_identity=SOURCE_IDENTITY,
        purpose="historical_chat",
    )
    assert artifact.summary == "A useful fact."
    assert artifact.key_facts == ()
    assert artifact.uncertainties == ()

def test_summarizer_restores_typed_budget_error_from_scheduler_failure():
    from vramd.inference.base import InferenceContextBudgetError, InferenceRequestError

    def generate(_messages, **_kwargs):
        error = InferenceRequestError("measured context overflow")
        error.code = "context_budget_exceeded"
        raise error

    with pytest.raises(InferenceContextBudgetError, match="measured context overflow"):
        ContextSummarizer(generate).summarize(
            source_type="historical_chat",
            source_identity=SOURCE_IDENTITY,
            purpose="historical_chat",
            source_material="A sufficiently long historical source.",
            context_capacity=1024,
            max_input_tokens=700,
            max_output_tokens=128,
        )



def test_summarizer_restores_typed_output_limit_from_scheduler_failure():
    from vramd.context.summarization import ContextSummaryOutputLimitError
    from vramd.inference.base import InferenceRequestError

    def generate(_messages, **_kwargs):
        error = InferenceRequestError("Context summary generation reached its output limit.")
        error.code = "context_summary_output_limit"
        raise error

    with pytest.raises(ContextSummaryOutputLimitError, match="output limit"):
        ContextSummarizer(generate).summarize(
            source_type="historical_chat",
            source_identity=SOURCE_IDENTITY,
            purpose="historical_chat",
            source_material="A historical source.",
            context_capacity=1024,
            max_input_tokens=700,
            max_output_tokens=128,
        )

def test_summarizer_rejects_non_compressing_historical_output_when_measurements_exist():
    def generate(_messages, **_kwargs):
        return InferenceResult(
            text="CONTEXT\n- Same source detail.",
            history_tokens=160,
            summary_tokens=160,
            finish_reason="stop",
        )

    with pytest.raises(ContextSummaryError, match="did not compress"):
        ContextSummarizer(generate).summarize(
            source_type="historical_chat",
            source_identity=SOURCE_IDENTITY,
            purpose="historical_chat",
            source_material="A sufficiently long historical source.",
            context_capacity=1024,
            max_input_tokens=700,
            max_output_tokens=128,
            require_compression=True,
        )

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


@pytest.mark.parametrize("role", ["user", "assistant"])
def test_conversation_message_prompt_uses_one_shared_instruction_with_author_metadata(role):
    source = "The story is titled The Whispering Willow."
    messages = build_summary_messages(
        request_id="5" * 32,
        source_type="conversation_message",
        source_identity={"message_id": "message-1", "role": role},
        purpose="conversation_message",
        source_material=f"MESSAGE ROLE: {role}\n\n{source}",
    )

    prompt = messages[1]["content"]
    assert "Summarize this single message" in prompt
    assert f"MESSAGE ROLE: {role}" in prompt
    assert "Summarize only the source message, regardless of who authored it;" in prompt
    assert "central subject or intent" in prompt
    assert "Do not infer the other participant's intent" in prompt
    assert source in prompt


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
    ("optional_sections", "expected_facts", "expected_open"),
    [
        ("", (), ()),
        ("RETAIN\n- A critical fact.\n", ("A critical fact.",), ()),
        ("OPEN\n- A decision remains unresolved.\n", (), ("A decision remains unresolved.",)),
        (
            "RETAIN\n- A critical fact.\nOPEN\n- A decision remains unresolved.\n",
            ("A critical fact.",),
            ("A decision remains unresolved.",),
        ),
    ],
)
def test_summary_parser_accepts_context_with_any_optional_section_combination(
    optional_sections, expected_facts, expected_open
):
    artifact = validate_summary_output(
        "CONTEXT\nThe central subject is preserved.\n" + optional_sections,
        request_id="d" * 32,
        source_type="conversation_message",
        source_identity={"message_id": "assistant-optional", "role": "assistant"},
        purpose="Preserve the assistant message.",
    )

    assert artifact.summary == "The central subject is preserved."
    assert artifact.key_facts == expected_facts
    assert artifact.uncertainties == expected_open


def test_summary_parser_discards_unsupported_trailing_sections_and_none_open_filler():
    artifact = validate_summary_output(
        "CONTEXT: The Clocktower's secret is revealed to Lila.\n"
        "RETAIN\n- The clock controls time.\n"
        "OPEN: None. The Clockkeeper has already spoken; no further action is required.\n"
        "LENGTH: 376 tokens",
        request_id="e" * 32,
        source_type="conversation_message",
        source_identity={"message_id": "assistant-1", "role": "assistant"},
        purpose="Preserve the assistant message.",
    )

    assert artifact.summary == "The Clocktower's secret is revealed to Lila."
    assert artifact.key_facts == ("The clock controls time.",)
    assert artifact.uncertainties == ()


@pytest.mark.parametrize(
    ("response", "expected_summary", "expected_uncertainties"),
    [
        (
            "OPEN\n- Missing required CONTEXT section.",
            "",
            ("Missing required CONTEXT section.",),
        ),
        ("CONTEXT", "", ()),
    ],
)
def test_summary_summarizer_accepts_optional_empty_context_section(
    response, expected_summary, expected_uncertainties
):
    generate, _ = _fake_generator(response)
    artifact = ContextSummarizer(generate).summarize(
        source_type="historical_chat",
        source_identity=SOURCE_IDENTITY,
        purpose="Preserve the exchange.",
        source_material="User: A question.\nAssistant: An answer.",
        context_capacity=1024,
        max_input_tokens=700,
        max_output_tokens=128,
        request_id="5" * 32,
    )
    assert artifact.summary == expected_summary
    assert artifact.uncertainties == expected_uncertainties


def test_summary_summarizer_rejects_empty_optional_detail_entry():
    generate, _ = _fake_generator("CONTEXT\nA valid account.\nRETAIN\n- ")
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



def test_summary_prompt_has_distinct_map_and_reduce_instructions():
    map_prompt = build_summary_messages(
        request_id="1" * 32,
        source_type="historical_chat",
        source_identity=SOURCE_IDENTITY,
        purpose="historical_chat",
        source_material="A message segment.",
        mode="map",
    )[1]["content"]
    reduce_prompt = build_summary_messages(
        request_id="2" * 32,
        source_type="historical_chat",
        source_identity=SOURCE_IDENTITY,
        purpose="historical_chat",
        source_material=[{"type": "text", "text": "[PARTIAL SUMMARY 1 OF 2]\nCONTEXT\nFact A."}],
        mode="reduce",
    )[1]["content"]
    assert "one ordered segment of a larger chat" in map_prompt
    assert "merging partial summaries" in reduce_prompt
    assert "do not copy the partial summaries verbatim" in reduce_prompt
    assert "Merge overlapping facts" in reduce_prompt
    assert "remove duplicates" in reduce_prompt

def test_summary_output_merges_repeated_sections_and_deduplicates_entries():
    artifact = validate_summary_output(
        "CONTEXT\nFirst account.\nCONTEXT\nFirst account.\nSecond account.\n"
        "RETAIN\n- Exact value.\nRETAIN\n- Exact value.\nOPEN\n- None.",
        request_id="8" * 32,
        source_type="historical_chat",
        source_identity=SOURCE_IDENTITY,
        purpose="Preserve important details.",
    )
    assert artifact.summary == "First account.\nSecond account."
    assert artifact.key_facts == ("Exact value.",)
    assert artifact.uncertainties == ()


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


def test_summary_parser_normalizes_known_heading_aliases_without_losing_sections():
    artifact = validate_summary_output(
        "RETURN\n- The migration is active.\n"
        "KEY FACTS\n- Ticket ID is AA-104.\n"
        "UNCERTAINTIES\n- The completion date is not confirmed.",
        request_id="d" * 32,
        source_type="historical_chat",
        source_identity=SOURCE_IDENTITY,
        purpose="Preserve the exchange.",
    )

    assert artifact.summary == "The migration is active."
    assert artifact.key_facts == ("Ticket ID is AA-104.",)
    assert artifact.uncertainties == ("The completion date is not confirmed.",)


def test_historical_map_reduce_uses_progressive_output_budgets():
    calls = []

    def generate(messages, **kwargs):
        source = messages[1]["content"].split("SOURCE MATERIAL:\n", 1)[1]
        budget = kwargs["max_tokens"]
        calls.append((source, budget))
        facts = [
            f"fact-{index}"
            for index in range(1, 9)
            if f"fact-{index}" in source
        ]
        if source.count("PARTIAL SUMMARY") >= 4:
            return InferenceResult(
                text="CONTEXT\n- truncated merge.",
                finish_reason="length",
            )
        return InferenceResult(
            text="CONTEXT\n- " + ", ".join(facts),
            finish_reason="stop",
        )

    groups = [
        [{"type": "text", "text": f"[CANONICAL MESSAGE {index}] fact-{index} detail."}]
        for index in range(1, 9)
    ]
    artifact = ContextSummarizer(generate).summarize_historical(
        source_identity=SOURCE_IDENTITY,
        source_groups=groups,
        context_capacity=2048,
        max_input_tokens=1500,
        max_output_tokens=256,
        map_first=True,
    )

    map_budgets = [
        budget for source, budget in calls
        if "PARTIAL SUMMARY" not in source
    ]
    intermediate_budgets = [
        budget for source, budget in calls
        if "PARTIAL SUMMARY" in source and source.count("PARTIAL SUMMARY") == 2
        and budget == 128
    ]
    assert map_budgets == [64, 64, 64, 64]
    assert intermediate_budgets == [128, 128]
    assert any(
        "PARTIAL SUMMARY" in source and budget == 256
        for source, budget in calls
    )
    assert all(f"fact-{index}" in artifact.summary for index in range(1, 9))


def test_historical_reduction_compaction_preserves_context_retain_and_open():
    calls = []
    first_reduce_failed = False

    def generate(messages, **kwargs):
        nonlocal first_reduce_failed
        source = messages[1]["content"].split("SOURCE MATERIAL:\n", 1)[1]
        calls.append((source, kwargs["max_tokens"]))

        if "PARTIAL SUMMARY TO COMPACT" in source:
            assert "RETAIN\n- retained-" in source
            assert "OPEN\n- unresolved-" in source
            index = 1 if "retained-1" in source else 2
            return InferenceResult(
                text=(
                    f"CONTEXT\n- compact-context-{index}.\n"
                    f"RETAIN\n- retained-{index}.\n"
                    f"OPEN\n- unresolved-{index}."
                ),
                finish_reason="stop",
            )

        if source.count("PARTIAL SUMMARY") == 2:
            if not first_reduce_failed:
                first_reduce_failed = True
                return InferenceResult(
                    text="CONTEXT\n- incomplete merge.",
                    finish_reason="length",
                )
            assert "RETAIN\n- retained-1." in source
            assert "RETAIN\n- retained-2." in source
            assert "OPEN\n- unresolved-1." in source
            assert "OPEN\n- unresolved-2." in source
            return InferenceResult(
                text=(
                    "CONTEXT\n- Both historical segments are represented.\n"
                    "RETAIN\n- retained-1.\n- retained-2.\n"
                    "OPEN\n- unresolved-1.\n- unresolved-2."
                ),
                finish_reason="stop",
            )

        index = 1 if "message-1" in source else 2
        return InferenceResult(
            text=(
                f"CONTEXT\n- mapped-context-{index}.\n"
                f"RETAIN\n- retained-{index}.\n"
                f"OPEN\n- unresolved-{index}."
            ),
            finish_reason="stop",
        )

    groups = [
        [{"type": "text", "text": f"[CANONICAL USER MESSAGE message-{index}]\nSource detail {index}."}]
        for index in range(1, 5)
    ]
    artifact = ContextSummarizer(generate).summarize_historical(
        source_identity=SOURCE_IDENTITY,
        source_groups=groups,
        context_capacity=2048,
        max_input_tokens=1500,
        max_output_tokens=256,
        map_first=True,
    )

    assert artifact.summary == "Both historical segments are represented."
    assert artifact.key_facts == ("retained-1.", "retained-2.")
    assert artifact.uncertainties == ("unresolved-1.", "unresolved-2.")
    compact_sources = [
        source for source, _ in calls if "PARTIAL SUMMARY TO COMPACT" in source
    ]
    assert len(compact_sources) == 2
    assert all("RETAIN" in source and "OPEN" in source for source in compact_sources)


def test_historical_compaction_retries_once_with_full_output_allowance():
    calls = []
    first_reduce_failed = False
    first_compaction_failed = False

    def generate(messages, **kwargs):
        nonlocal first_reduce_failed, first_compaction_failed
        source = messages[1]["content"].split("SOURCE MATERIAL:\n", 1)[1]
        calls.append((source, kwargs["max_tokens"]))

        if "PARTIAL SUMMARY TO COMPACT" in source:
            if not first_compaction_failed:
                first_compaction_failed = True
                from vramd.context.summarization import ContextSummaryOutputLimitError
                raise ContextSummaryOutputLimitError("compaction output limit")
            index = 1 if "retained-1" in source else 2
            return InferenceResult(
                text=(
                    f"CONTEXT\n- compact-{index}.\n"
                    f"RETAIN\n- retained-{index}.\n"
                    f"OPEN\n- unresolved-{index}."
                ),
                finish_reason="stop",
            )

        if source.count("PARTIAL SUMMARY") == 2:
            if not first_reduce_failed:
                first_reduce_failed = True
                return InferenceResult(
                    text="CONTEXT\n- incomplete.",
                    finish_reason="length",
                )
            return InferenceResult(
                text=(
                    "CONTEXT\n- merged.\n"
                    "RETAIN\n- retained-1.\n- retained-2.\n"
                    "OPEN\n- unresolved-1.\n- unresolved-2."
                ),
                finish_reason="stop",
            )

        index = 1 if "message-1" in source else 2
        return InferenceResult(
            text=(
                f"CONTEXT\n- mapped-{index}.\n"
                f"RETAIN\n- retained-{index}.\n"
                f"OPEN\n- unresolved-{index}."
            ),
            finish_reason="stop",
        )

    groups = [
        [{"type": "text", "text": f"[CANONICAL USER MESSAGE message-{index}]\nSource detail {index}."}]
        for index in range(1, 5)
    ]
    artifact = ContextSummarizer(generate).summarize_historical(
        source_identity=SOURCE_IDENTITY,
        source_groups=groups,
        context_capacity=2048,
        max_input_tokens=1500,
        max_output_tokens=256,
        map_first=True,
    )

    assert artifact.key_facts == ("retained-1.", "retained-2.")
    compact_budgets = [
        budget for source, budget in calls if "PARTIAL SUMMARY TO COMPACT" in source
    ]
    assert compact_budgets == [128, 256, 128]
