from types import SimpleNamespace

from vramd.inference.base import InferenceResult
from vramd.worker.process import WorkerProcess


class MessageSummaryDatabase:
    def __init__(self):
        self.summaries = {}
        self.published = []

    def get_message_summary(self, message_id, source_fingerprint):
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


def test_worker_prepares_summaries_for_selected_user_and_assistant_messages(monkeypatch):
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
                {"message_id": "not-selected", "fingerprint": "c" * 64},
            ],
            "dependencies": [],
        },
        "messages": [
            {"id": "user-1", "role": "user", "content": "Original prompt."},
            {"id": "assistant-1", "role": "assistant", "content": "Original answer."},
            {"id": "not-selected", "role": "user", "content": "Not selected."},
        ],
    }
    selected_source = {
        "messages": [
            {"message_id": "user-1"},
            {"message_id": "assistant-1"},
        ],
        "dependencies": [],
    }

    worker._prepare_message_summaries(
        canonical_source,
        selected_source_manifest=selected_source,
        request_tag=73,
    )

    assert [item[0] for item in database.published] == [
        "user-1", "assistant-1",
    ]
    assert len(generation_calls) == 2
    assert database.get_message_summary("user-1", "a" * 64) == (
        "A compact per-message summary."
    )
    assert database.get_message_summary("assistant-1", "b" * 64) == (
        "A compact per-message summary."
    )
    assert database.get_message_summary("not-selected", "c" * 64) is None

    # A second pass reuses the source-bound records without another inference.
    worker._prepare_message_summaries(
        canonical_source,
        selected_source_manifest=selected_source,
        request_tag=74,
    )
    assert len(generation_calls) == 2
