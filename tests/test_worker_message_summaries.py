from pathlib import Path
from types import SimpleNamespace

import pytest

from vramd.inference.base import (
    InferenceContextBudgetError,
    InferenceResult,
    InferenceSummaryOutputLimitError,
)
from vramd.worker.process import WorkerProcess


class MessageSummaryDatabase:
    def __init__(self):
        self.summaries = {}
        self.published = []
        self.lookup_calls = []

    def get_message_summary(self, message_id, source_fingerprint):
        self.lookup_calls.append((message_id, source_fingerprint))
        item = self.summaries.get(message_id)
        if item is None or item[0] != source_fingerprint:
            return None
        return item[1]

    def publish_message_summary(
        self, message_id, summary, *, expected_source_fingerprint=None
    ):
        self.published.append((message_id, expected_source_fingerprint, summary))
        self.summaries[message_id] = (expected_source_fingerprint, summary)
        return True


def test_worker_prepares_only_the_current_user_message_summary(monkeypatch):
    database = MessageSummaryDatabase()
    config = SimpleNamespace(
        context_message_summaries_enabled=True,
        context_management_mode="managed",
        context_safety_margin_percent=5.0,
        context_history_retention="maximum",
        context_protected_recent_turns=0,
        context_size=2048,
    )
    worker = WorkerProcess(config, context_database_provider=lambda: database)
    generation_calls = []

    def generate(messages, **kwargs):
        generation_calls.append((messages, kwargs))
        return InferenceResult(text="CONTEXT\n- A compact per-message summary.")

    monkeypatch.setattr(worker, "_generate_context_summary", generate)

    canonical_source = {
        "manifest": {
            "messages": [
                {"message_id": "user-1", "fingerprint": "a" * 64},
                {"message_id": "assistant-1", "fingerprint": "b" * 64},
                {"message_id": "current-user", "fingerprint": "d" * 64},
                {"message_id": "not-selected", "fingerprint": "c" * 64},
            ],
            "dependencies": [],
        },
        "messages": [
            {"id": "user-1", "role": "user", "content": "Original prompt."},
            {"id": "assistant-1", "role": "assistant", "content": "Original answer."},
            {"id": "current-user", "role": "user", "content": "Incoming prompt."},
            {"id": "not-selected", "role": "user", "content": "Not selected."},
        ],
    }
    selected_source = {
        "messages": [
            {
                "message_id": "user-1", "role": "user",
                "selection_kind": "eligible_historical_turn_member",
            },
            {
                "message_id": "assistant-1", "role": "assistant",
                "selection_kind": "eligible_historical_turn_member",
            },
            {
                "message_id": "current-user", "role": "user",
                "selection_kind": "current_user",
            },
        ],
        "dependencies": [],
    }

    worker._prepare_message_summaries(
        canonical_source,
        selected_source_manifest=selected_source,
        max_tokens=300,
        request_tag=73,
    )

    assert [item[0] for item in database.published] == ["current-user"]
    assert len(generation_calls) == 1
    assert generation_calls[0][1]["max_tokens"] == 300
    assert generation_calls[0][1]["max_input_tokens"] == 1645
    # A newly received message is summarized directly without a persistence lookup.
    assert database.lookup_calls == []
    assert database.summaries.get("user-1") is None
    assert database.summaries.get("assistant-1") is None
    # The generated summary is longer than the incoming message, so retain the source.
    assert database.summaries.get("current-user") == (
        "d" * 64, "Incoming prompt."
    )
    assert database.summaries.get("not-selected") is None



def test_worker_continues_when_optional_message_summary_persistence_fails(monkeypatch, caplog):
    database = MessageSummaryDatabase()
    database.publish_message_summary = lambda *_args, **_kwargs: False
    config = SimpleNamespace(
        context_message_summaries_enabled=True,
        context_management_mode="managed",
        context_safety_margin_percent=5.0,
        context_history_retention="maximum",
        context_protected_recent_turns=0,
        context_size=2048,
    )
    worker = WorkerProcess(config, context_database_provider=lambda: database)
    monkeypatch.setattr(
        worker,
        "_summarize_conversation_message",
        lambda **_kwargs: "A compact summary.",
    )
    canonical_source = {
        "manifest": {
            "messages": [{"message_id": "user-1", "fingerprint": "b" * 64}],
            "dependencies": [],
        },
        "messages": [{"id": "user-1", "role": "user", "content": "A valid prompt."}],
    }
    selected_source = {
        "messages": [{
            "message_id": "user-1",
            "role": "user",
            "selection_kind": "current_user",
        }],
        "dependencies": [],
    }

    worker._prepare_message_summaries(
        canonical_source,
        selected_source_manifest=selected_source,
        max_tokens=512,
        request_tag=76,
    )

    assert "Could not save per-message summary" in caplog.text


def test_worker_does_not_split_or_retry_actual_h5_message_after_input_budget_error(monkeypatch):
    database = MessageSummaryDatabase()
    config = SimpleNamespace(
        context_message_summaries_enabled=True,
        context_management_mode="managed",
        context_safety_margin_percent=5.0,
        context_history_retention="maximum",
        context_protected_recent_turns=0,
        context_size=4096,
    )
    worker = WorkerProcess(config, context_database_provider=lambda: database)
    generation_calls = []
    content = (
        Path(__file__).parent / "fixtures" / "h5_cache_reuse_message.txt"
    ).read_text(encoding="utf-8")

    def generate(messages, **kwargs):
        prompt = messages[1]["content"]
        source = prompt.split("SOURCE MATERIAL:\n", 1)[1]
        generation_calls.append((prompt, source, kwargs))
        # This is the failure recorded for the live H5 request: the full
        # rendered summary prompt, including its instructions, exceeds the
        # bounded input allowance even though the canonical chat prompt fits.
        raise InferenceContextBudgetError(
            "The complete Context summary input exceeds its bounded slot budget."
        )

    monkeypatch.setattr(worker, "_generate_context_summary", generate)
    canonical_source = {
        "manifest": {
            "messages": [{"message_id": "user-h5", "fingerprint": "a" * 64}],
            "dependencies": [],
        },
        "messages": [{"id": "user-h5", "role": "user", "content": content}],
    }
    selected_source = {
        "messages": [{
            "message_id": "user-h5", "role": "user",
            "selection_kind": "current_user",
        }],
        "dependencies": [],
    }

    worker._prepare_message_summaries(
        canonical_source,
        selected_source_manifest=selected_source,
        max_tokens=512,
        request_tag=75,
    )

    assert len(generation_calls) == 1
    assert generation_calls[0][2]["max_tokens"] == 512
    assert generation_calls[0][2]["max_input_tokens"] == 3379
    assert generation_calls[0][1].split("MESSAGE ROLE: user\n\n", 1)[1] == content
    assert content.count("Register ") == 52
    assert "Register 001:" in content
    assert "Register 052:" in content
    assert database.published == [("user-h5", "a" * 64, content)]
    assert database.get_message_summary("user-h5", "a" * 64) == content


@pytest.mark.parametrize(
    ("assistant_text", "required_prompt_text", "summary_text"),
    [
        (
            "H5-CACHE-REUSE-COMPLETE",
            "Keep exact titles, names, quotations, identifiers, and values.",
            "CONTEXT\n- H5-CACHE-REUSE-COMPLETE",
        ),
        (
            "The story is titled The Whispering Willow.",
            "Keep exact titles, names, quotations, identifiers, and values.",
            "CONTEXT\n- The story is titled The Whispering Willow.",
        ),
    ],
)
def test_worker_assistant_summary_uses_shared_message_prompt_and_preserves_source_details(
    monkeypatch, assistant_text, required_prompt_text, summary_text
):
    config = SimpleNamespace(
        context_message_summaries_enabled=True,
        context_management_mode="managed",
        context_safety_margin_percent=5.0,
        context_history_retention="maximum",
        context_protected_recent_turns=0,
        context_size=4096,
    )
    worker = WorkerProcess(
        config,
        context_database_provider=lambda: MessageSummaryDatabase(),
    )
    captured = {}

    def generate(messages, **kwargs):
        captured["prompt"] = messages[1]["content"]
        captured["kwargs"] = kwargs
        return InferenceResult(text=summary_text)

    monkeypatch.setattr(worker, "_generate_context_summary", generate)
    result = worker._summarize_conversation_message(
        message_id="assistant-message",
        role="assistant",
        source_fingerprint="a" * 64,
        content=assistant_text,
        max_tokens=512,
        request_tag=78,
    )

    prompt = captured["prompt"]
    assert "Summarize this single message" in prompt
    assert "MESSAGE ROLE: assistant" in prompt
    assert "Summarize only the source message, regardless of who authored it;" in prompt
    assert required_prompt_text in prompt
    assert assistant_text in prompt
    assert result == summary_text.split("\n", 1)[1].removeprefix("- ")



@pytest.mark.parametrize("role", ["user", "assistant"])
def test_worker_keeps_original_message_when_summary_is_longer(monkeypatch, role):
    config = SimpleNamespace(
        context_message_summaries_enabled=True,
        context_management_mode="managed",
        context_safety_margin_percent=5.0,
        context_history_retention="maximum",
        context_protected_recent_turns=0,
        context_size=4096,
    )
    worker = WorkerProcess(
        config,
        context_database_provider=lambda: MessageSummaryDatabase(),
    )
    source = "Short."
    verbose_summary = (
        "CONTEXT\n- This generated summary is substantially longer than the original."
    )

    monkeypatch.setattr(
        worker,
        "_generate_context_summary",
        lambda messages, **kwargs: InferenceResult(text=verbose_summary),
    )

    result = worker._summarize_conversation_message(
        message_id=f"{role}-message",
        role=role,
        source_fingerprint="a" * 64,
        content=source,
        max_tokens=512,
        request_tag=79,
    )

    assert result == source


def test_worker_rejects_dedicated_ipc_without_per_message_summaries():
    config = SimpleNamespace(
        context_message_summaries_enabled=False,
        context_dedicated_ipc_enabled=True,
        context_management_mode="managed",
        context_safety_margin_percent=5.0,
        context_history_retention="maximum",
        context_protected_recent_turns=0,
        context_size=2048,
    )

    with pytest.raises(ValueError, match="requires per-message Context summaries"):
        WorkerProcess(config)

def test_worker_dedicated_ipc_sends_only_original_text_and_adapts_existing_artifact(monkeypatch):
    config = SimpleNamespace(
        context_message_summaries_enabled=True,
        context_dedicated_ipc_enabled=True,
        context_management_mode="managed",
        context_safety_margin_percent=5.0,
        context_history_retention="maximum",
        context_protected_recent_turns=0,
        context_size=4096,
    )
    worker = WorkerProcess(
        config,
        context_database_provider=lambda: MessageSummaryDatabase(),
    )
    captured = {}

    class Backend:
        def generate_summary_message(self, message, **kwargs):
            captured["message"] = message
            captured["kwargs"] = kwargs
            kwargs["on_progress"]("summary_model_generation", "Backend detail")
            return InferenceResult(
                text="A concise summary of the original message.",
                prompt_tokens=128,
                completion_tokens=12,
                total_duration_seconds=1.5,
                finish_reason="eos",
                generation_tokens_per_second=8.0,
                history_tokens=80,
                summary_tokens=12,
                context_diagnostics={
                    "source_tokens": 80,
                    "generated_tokens": 12,
                    "completion_status": "complete",
                },
            )

    worker._backend = Backend()
    monkeypatch.setattr(
        worker,
        "_generate_context_summary",
        lambda *_args, **_kwargs: pytest.fail(
            "Dedicated IPC must not use the normal chat-completion summary path."
        ),
    )
    events = []
    summary = worker._summarize_conversation_message(
        message_id="current-user",
        role="user",
        source_fingerprint="a" * 64,
        content="Exact original message, without app-generated prompt text.",
        max_tokens=256,
        request_tag=91,
        on_progress=lambda stage, message: events.append((stage, message)),
    )

    assert captured["message"] == "Exact original message, without app-generated prompt text."
    assert set(captured["kwargs"]) == {"request_tag", "role", "on_progress"}
    assert captured["kwargs"]["role"] == "user"
    assert captured["kwargs"]["request_tag"] == 91
    assert summary == "A concise summary of the original message."
    assert events
    assert all(stage == "user_message_summary" for stage, _message in events)
    assert all(
        message == "Summarizing user message with Dedicated IPC (llama.cpp)."
        for _stage, message in events
    )


def test_worker_accepts_dedicated_summary_short_source_passthrough():
    config = SimpleNamespace(
        context_message_summaries_enabled=True,
        context_dedicated_ipc_enabled=True,
        context_management_mode="managed",
        context_safety_margin_percent=5.0,
        context_history_retention="maximum",
        context_protected_recent_turns=0,
        context_size=4096,
    )
    worker = WorkerProcess(
        config,
        context_database_provider=lambda: MessageSummaryDatabase(),
    )

    class Backend:
        def generate_summary_message(self, message, **_kwargs):
            return InferenceResult(
                text=message,
                context_diagnostics={
                    "summary_outcome": "source_too_short_passthrough",
                },
            )

    worker._backend = Backend()
    summary = worker._summarize_conversation_message(
        message_id="short-user-message",
        role="user",
        source_fingerprint="a" * 64,
        content="Hello",
        max_tokens=128,
        request_tag=93,
    )

    assert summary == "Hello"


def test_worker_dedicated_ipc_keeps_multimodal_message_on_existing_chat_summary_path(monkeypatch):
    config = SimpleNamespace(
        context_message_summaries_enabled=True,
        context_dedicated_ipc_enabled=True,
        context_management_mode="managed",
        context_safety_margin_percent=5.0,
        context_history_retention="maximum",
        context_protected_recent_turns=0,
        context_size=4096,
    )
    worker = WorkerProcess(
        config,
        context_database_provider=lambda: MessageSummaryDatabase(),
    )

    class Backend:
        def generate_summary_message(self, *_args, **_kwargs):
            pytest.fail("The text-only summary IPC must not receive multimodal content.")

    worker._backend = Backend()
    captured = {}

    def legacy_generate(messages, **kwargs):
        captured["messages"] = messages
        return InferenceResult(text="CONTEXT\n- A multimodal summary.")

    monkeypatch.setattr(worker, "_generate_context_summary", legacy_generate)
    summary = worker._summarize_conversation_message(
        message_id="image-user",
        role="user",
        source_fingerprint="b" * 64,
        content=[
            {"type": "text", "text": "Describe this image."},
            {
                "type": "image_file",
                "path": "/tmp/source.png",
                "mime_type": "image/png",
                "size_bytes": 68,
                "sha256": "c" * 64,
                "width": 1,
                "height": 1,
            },
        ],
        max_tokens=256,
        request_tag=92,
    )

    assert summary == "A multimodal summary."
    assert any(
        "Describe this image." in part.get("text", "")
        for part in captured["messages"][1]["content"]
    )

@pytest.mark.parametrize(
    ("role", "expected_stage", "expected_message"),
    [
        ("user", "user_message_summary", "Summarizing user message."),
        ("assistant", "assistant_output_summary", "Summarizing assistant response."),
    ],
)
def test_worker_reports_role_specific_summary_progress(
    monkeypatch, role, expected_stage, expected_message
):
    config = SimpleNamespace(
        context_message_summaries_enabled=True,
        context_management_mode="managed",
        context_safety_margin_percent=5.0,
        context_history_retention="maximum",
        context_protected_recent_turns=0,
        context_size=2048,
    )
    worker = WorkerProcess(
        config,
        context_database_provider=lambda: MessageSummaryDatabase(),
    )
    events = []

    def generate(_messages, **kwargs):
        kwargs["on_progress"]("summary_model_generation", "Backend detail")
        return InferenceResult(text="CONTEXT\n- A concise summary.")

    monkeypatch.setattr(worker, "_generate_context_summary", generate)
    worker._summarize_conversation_message(
        message_id=f"{role}-message",
        role=role,
        source_fingerprint="a" * 64,
        content="A message to summarize.",
        max_tokens=128,
        request_tag=81,
        on_progress=lambda stage, message: events.append((stage, message)),
    )

    assert events
    assert all(stage == expected_stage for stage, _message in events)
    assert all(message == expected_message for _stage, message in events)


def test_worker_builds_compact_summary_prompt_for_actual_h5_sized_message(monkeypatch):
    config = SimpleNamespace(
        context_message_summaries_enabled=True,
        context_management_mode="managed",
        context_safety_margin_percent=5.0,
        context_history_retention="maximum",
        context_protected_recent_turns=0,
        context_size=4096,
    )
    worker = WorkerProcess(
        config,
        context_database_provider=lambda: MessageSummaryDatabase(),
    )
    content = (
        Path(__file__).parent / "fixtures" / "h5_cache_reuse_message.txt"
    ).read_text(encoding="utf-8")
    captured = {}

    def generate(messages, **kwargs):
        prompt = messages[1]["content"]
        source = prompt.split("SOURCE MATERIAL:\n", 1)[1]
        captured["prompt"] = prompt
        captured["source"] = source
        captured["kwargs"] = kwargs
        return InferenceResult(
            text="CONTEXT\n- H5-CACHE-REUSE-COMPLETE"
        )

    monkeypatch.setattr(worker, "_generate_context_summary", generate)
    summary = worker._summarize_conversation_message(
        message_id="user-h5",
        role="user",
        source_fingerprint="a" * 64,
        content=content,
        max_tokens=512,
        request_tag=79,
    )

    assert captured["source"].split("MESSAGE ROLE: user\n\n", 1)[1] == content
    assert len(captured["prompt"]) - len(captured["source"]) < 1200
    assert captured["kwargs"]["max_input_tokens"] == 3379
    assert captured["kwargs"]["max_tokens"] == 512
    assert summary == "H5-CACHE-REUSE-COMPLETE"


def test_worker_continues_when_optional_message_summary_cannot_be_generated(monkeypatch):
    database = MessageSummaryDatabase()
    config = SimpleNamespace(
        context_message_summaries_enabled=True,
        context_management_mode="managed",
        context_safety_margin_percent=5.0,
        context_history_retention="maximum",
        context_protected_recent_turns=0,
        context_size=2048,
    )
    worker = WorkerProcess(config, context_database_provider=lambda: database)

    def fail_summary(**_kwargs):
        raise RuntimeError("summary generation failed")

    monkeypatch.setattr(worker, "_summarize_conversation_message", fail_summary)
    canonical_source = {
        "manifest": {
            "messages": [{"message_id": "user-1", "fingerprint": "b" * 64}],
            "dependencies": [],
        },
        "messages": [{"id": "user-1", "role": "user", "content": "A valid prompt."}],
    }
    selected_source = {
        "messages": [{
            "message_id": "user-1", "role": "user",
            "selection_kind": "current_user",
        }],
        "dependencies": [],
    }

    worker._prepare_message_summaries(
        canonical_source,
        selected_source_manifest=selected_source,
        max_tokens=512,
        request_tag=76,
    )

    assert database.published == [("user-1", "b" * 64, "A valid prompt.")]
    assert database.get_message_summary("user-1", "b" * 64) == "A valid prompt."

def test_worker_initializes_message_summary_strategy_from_master_switch():
    disabled_config = SimpleNamespace(
        context_message_summaries_enabled=False,
        context_management_mode="managed",
        context_safety_margin_percent=5.0,
        context_history_retention="maximum",
        context_protected_recent_turns=0,
        context_size=2048,
    )
    database_provider_calls = []

    def database_provider():
        database_provider_calls.append(True)
        pytest.fail("Disabled message summaries must not access summary persistence.")

    disabled_worker = WorkerProcess(
        disabled_config,
        context_database_provider=database_provider,
    )
    assert disabled_worker._message_summary_strategy_enabled is False
    assert disabled_worker._context_session_store._message_summaries_enabled is False
    # Managed Context keeps the lazy adapter available, but construction must
    # not open the database when per-message summaries are disabled.
    assert disabled_worker._context_summary_persistence is not None
    assert database_provider_calls == []

    enabled_config = SimpleNamespace(
        context_message_summaries_enabled=True,
        context_management_mode="managed",
        context_safety_margin_percent=5.0,
        context_history_retention="maximum",
        context_protected_recent_turns=0,
        context_size=2048,
    )
    with pytest.raises(ValueError, match="conversation database provider"):
        WorkerProcess(enabled_config)

@pytest.mark.parametrize("finish_reason", ["stop", "length"])
def test_worker_assistant_summary_uses_final_message_only_and_active_chat_max_tokens(
    monkeypatch, finish_reason
):
    database = MessageSummaryDatabase()
    config = SimpleNamespace(
        context_message_summaries_enabled=True,
        context_management_mode="managed",
        context_safety_margin_percent=5.0,
        context_history_retention="maximum",
        context_protected_recent_turns=0,
        context_size=4096,
    )
    worker = WorkerProcess(config, context_database_provider=lambda: database)
    captured = {}

    class Backend:
        def run_model_turn(self, payload, **_kwargs):
            return {
                "status": "completed",
                "finish_reason": finish_reason,
                "message": {
                    "content": "The final assistant response.",
                    "reasoning": "Private reasoning must not be summarised.",
                },
            }

    worker._backend = Backend()
    worker.is_ready_for_inference = lambda: True
    worker._context_event_executor = SimpleNamespace(
        is_running=True,
        enqueue=lambda *_args: None,
    )

    def summarize(**kwargs):
        captured.update(kwargs)
        kwargs["on_progress"]("summary_model_generation", "Generating assistant summary.")
        return "Assistant response summary."

    monkeypatch.setattr(worker, "_summarize_conversation_message", summarize)
    progress_events = []
    result = worker.run_model_turn(
        {"turn_id": "turn-77", "generation": {"max_tokens": 777}},
        on_event=progress_events.append,
        request_tag=77,
    )

    if finish_reason == "length":
        # A length-limited response is incomplete and must not be summarised.
        assert captured == {}
        assert "assistant_message_summary" not in result
        assert progress_events == []
    else:
        assert captured["content"] == "The final assistant response."
        assert "reasoning" not in captured["content"]
        assert captured["max_tokens"] == 777
        assert result["assistant_message_summary"] == "Assistant response summary."
        assert progress_events == [{
            "type": "progress",
            "stage": "summary_model_generation",
            "message": "Generating assistant summary.",
        }]


def test_worker_requires_per_message_summaries_for_aggregation():
    config = SimpleNamespace(
        context_message_summaries_enabled=False,
        context_message_summary_aggregation_enabled=True,
        context_management_mode="managed",
        context_safety_margin_percent=5.0,
        context_history_retention="maximum",
        context_protected_recent_turns=0,
        context_size=2048,
    )

    with pytest.raises(ValueError, match="requires per-message summaries"):
        WorkerProcess(config)


def test_worker_passes_aggregation_switch_to_managed_context_store():
    config = SimpleNamespace(
        context_message_summaries_enabled=True,
        context_message_summary_aggregation_enabled=True,
        context_management_mode="managed",
        context_safety_margin_percent=5.0,
        context_history_retention="maximum",
        context_protected_recent_turns=0,
        context_size=2048,
    )
    worker = WorkerProcess(
        config,
        context_database_provider=lambda: MessageSummaryDatabase(),
    )

    assert worker._message_summary_strategy_enabled is True
    assert worker._message_summary_aggregation_enabled is True
    assert worker._context_session_store._message_summaries_enabled is True
    assert worker._context_session_store._message_summary_aggregation_enabled is True



def test_worker_bounds_summary_budget_to_parallel_slot_when_chat_limit_exceeds_it(monkeypatch):
    config = SimpleNamespace(
        context_message_summaries_enabled=True,
        context_management_mode="managed",
        context_safety_margin_percent=5.0,
        context_history_retention="maximum",
        context_protected_recent_turns=0,
        context_size=4096,
        worker_max_parallel_requests=2,
    )
    worker = WorkerProcess(
        config,
        context_database_provider=lambda: MessageSummaryDatabase(),
    )
    captured = {}

    def generate(_messages, **kwargs):
        captured.update(kwargs)
        return InferenceResult(text="CONTEXT\n- A compact summary.")

    monkeypatch.setattr(worker, "_generate_context_summary", generate)
    result = worker._summarize_conversation_message(
        message_id="current-user",
        role="user",
        source_fingerprint="a" * 64,
        content="Hello",
        max_tokens=4095,
        request_tag=80,
    )

    assert captured["context_capacity"] == 2048
    assert captured["max_tokens"] == 512
    assert captured["max_input_tokens"] == 1433
    # The formatted summary is longer than "Hello", so retain the original.
    assert result == "Hello"



def test_worker_context_summary_progress_callback_reaches_backend():
    config = SimpleNamespace(
        context_message_summaries_enabled=False,
        context_management_mode="managed",
        context_safety_margin_percent=5.0,
        context_history_retention="maximum",
        context_protected_recent_turns=0,
        context_size=2048,
    )
    worker = WorkerProcess(config)
    events = []

    class Backend:
        def generate_summary(self, messages, **kwargs):
            kwargs["on_progress"]("summary_model_generation", "Generating summary.")
            return InferenceResult(text="CONTEXT\n- A compact summary.")

    worker._backend = Backend()
    result = worker._generate_context_summary(
        [{"role": "user", "content": "Source material."}],
        context_capacity=2048,
        max_input_tokens=1500,
        max_tokens=128,
        request_tag=91,
        on_progress=lambda stage, message: events.append((stage, message)),
    )

    assert result.text == "CONTEXT\n- A compact summary."
    assert events == [("summary_model_generation", "Generating summary.")]


def test_worker_keeps_unevaluable_summary_diagnostic_but_continues_with_canonical_message(caplog):
    database = MessageSummaryDatabase()
    config = SimpleNamespace(
        context_message_summaries_enabled=True,
        context_dedicated_ipc_enabled=True,
        context_management_mode="managed",
        context_safety_margin_percent=5.0,
        context_history_retention="maximum",
        context_protected_recent_turns=0,
        context_size=4096,
    )
    worker = WorkerProcess(config, context_database_provider=lambda: database)

    class Backend:
        def generate_summary_message(self, _message, **_kwargs):
            raise InferenceSummaryOutputLimitError(
                "Summary generation did not finish within its output token budget.",
                generated_text="CONTEXT: A partial generated summary.",
                metrics={
                    "completion_status": "incomplete",
                    "stop_reason": "limit",
                    "generated_tokens": 8,
                },
                details={"generated_content": "CONTEXT: A partial generated summary."},
            )

    worker._backend = Backend()
    canonical_source = {
        "manifest": {
            "messages": [{"message_id": "current-user", "fingerprint": "a" * 64}],
            "dependencies": [],
        },
        "messages": [{
            "id": "current-user",
            "role": "user",
            "content": "The original user message remains authoritative.",
        }],
    }
    selected_source = {
        "messages": [{
            "message_id": "current-user",
            "role": "user",
            "selection_kind": "current_user",
        }],
        "dependencies": [],
    }

    # A summary without evaluation metrics is handled locally. The method returns normally so
    # run_model_turn can dispatch the untouched canonical user message.
    worker._prepare_message_summaries(
        canonical_source,
        selected_source_manifest=selected_source,
        max_tokens=256,
        request_tag=92,
    )

    assert database.published == [(
        "current-user",
        "a" * 64,
        "The original user message remains authoritative.",
    )]
    assert database.get_message_summary("current-user", "a" * 64) == (
        "The original user message remains authoritative."
    )
    assert "Per-message summary could not be evaluated" in caplog.text
    assert "CONTEXT: A partial generated summary." in caplog.text
    assert "saving the canonical message content as its summary fallback" in caplog.text



@pytest.mark.parametrize(
    ("generated_tokens", "expected"),
    [
        (8, "Generated partial summary."),
        (10, "Generated partial summary."),
        (11, "The original source message."),
    ],
)
def test_worker_uses_token_size_not_completion_status_for_dedicated_ipc_summary(
    generated_tokens, expected
):
    config = SimpleNamespace(
        context_message_summaries_enabled=True,
        context_dedicated_ipc_enabled=True,
        context_management_mode="managed",
        context_safety_margin_percent=5.0,
        context_history_retention="maximum",
        context_protected_recent_turns=0,
        context_size=4096,
    )
    worker = WorkerProcess(
        config,
        context_database_provider=lambda: MessageSummaryDatabase(),
    )

    class Backend:
        def generate_summary_message(self, _message, **_kwargs):
            return InferenceResult(
                text="CONTEXT: Generated partial summary.",
                finish_reason="limit",
                history_tokens=10,
                summary_tokens=generated_tokens,
                context_diagnostics={
                    "source_tokens": 10,
                    "generated_tokens": generated_tokens,
                    "completion_status": "incomplete",
                    "stop_reason": "limit",
                    "within_token_budget": False,
                },
            )

    worker._backend = Backend()
    summary = worker._summarize_conversation_message(
        message_id="current-user",
        role="user",
        source_fingerprint="a" * 64,
        content="The original source message.",
        max_tokens=256,
        request_tag=94,
    )

    assert summary == expected


@pytest.mark.parametrize(
    ("facts", "open_items", "expected"),
    [
        ((), (), "Central context."),
        (("A retained fact.",), (), "Central context. RETAIN: A retained fact"),
        ((), ("An unresolved decision.",), "Central context. OPEN: An unresolved decision."),
        (
            ("A retained fact.",),
            ("An unresolved decision.",),
            "Central context. RETAIN: A retained fact OPEN: An unresolved decision.",
        ),
    ],
)
def test_worker_compact_saved_summary_omits_absent_optional_sections(
    facts, open_items, expected
):
    artifact = SimpleNamespace(
        summary="Central context.",
        key_facts=facts,
        uncertainties=open_items,
    )

    assert WorkerProcess._format_message_summary(artifact) == expected


def test_worker_dedicated_ipc_parses_sections_and_compacts_saved_summary():
    config = SimpleNamespace(
        context_message_summaries_enabled=True,
        context_dedicated_ipc_enabled=True,
        context_management_mode="managed",
        context_safety_margin_percent=5.0,
        context_history_retention="maximum",
        context_protected_recent_turns=0,
        context_size=4096,
    )
    worker = WorkerProcess(
        config,
        context_database_provider=lambda: MessageSummaryDatabase(),
    )

    class Backend:
        def generate_summary_message(self, _message, **_kwargs):
            return InferenceResult(
                text=(
                    "CONTEXT:  Elara finds the glowing crystal.  \n"
                    "\nRETAIN:\n"
                    "- Millbrook has an ancient oak tree.\n"
                    "- The crystal says: \"Share your wonder.\"\n"
                    "- Millbrook has an ancient oak tree.\n"
                    "\nOPEN:\n"
                    "- The mayor's response remains unknown."
                ),
                history_tokens=100,
                summary_tokens=25,
                context_diagnostics={
                    "source_tokens": 100,
                    "generated_tokens": 25,
                    "completion_status": "complete",
                },
            )

    worker._backend = Backend()
    summary = worker._summarize_conversation_message(
        message_id="assistant-story",
        role="assistant",
        source_fingerprint="a" * 64,
        content="The complete original story.",
        max_tokens=256,
        request_tag=95,
    )

    assert summary == (
        'Elara finds the glowing crystal. RETAIN: Millbrook has an ancient oak tree; '
        'The crystal says: "Share your wonder." OPEN: The mayor\'s response remains unknown.'
    )
    assert "\n" not in summary
    assert "  " not in summary
    assert summary.count("Millbrook has an ancient oak tree") == 1

