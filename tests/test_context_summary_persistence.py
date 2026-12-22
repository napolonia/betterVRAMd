"""Tests for the lazy Manager-to-Worker summary persistence boundary."""

from unittest.mock import Mock

from vramd.context.persistence import ContextSummaryPersistenceAdapter
from vramd.core.config import VRAMdConfig
from vramd.core.manager import VRAMdManager
from vramd.worker.context_session import ManagedContextSessionStore


def test_summary_persistence_adapter_resolves_database_only_on_operation():
    database = Mock()
    database.get_context_summary.return_value = {"artifact": {"summary": "saved"}}
    database.publish_context_summary.return_value = True
    provider = Mock(return_value=database)
    adapter = ContextSummaryPersistenceAdapter(provider)

    provider.assert_not_called()

    loaded = adapter.load(
        "conversation-1",
        expected_timeline_generation=7,
    )
    assert loaded == {"artifact": {"summary": "saved"}}
    database.get_context_summary.assert_called_once_with(
        "conversation-1",
        expected_timeline_generation=7,
    )

    artifact = {"summary": "new"}
    manifest = {"messages": []}
    published = adapter.publish(
        "conversation-1",
        artifact,
        manifest,
        expected_timeline_generation=7,
    )
    assert published is True
    database.publish_context_summary.assert_called_once_with(
        "conversation-1",
        artifact,
        manifest,
        expected_timeline_generation=7,
    )
    assert provider.call_count == 2




def test_unavailable_summary_storage_is_a_cache_miss_and_failed_publish():
    def unavailable_database():
        raise RuntimeError("database unavailable")

    adapter = ContextSummaryPersistenceAdapter(unavailable_database)

    assert adapter.load("conversation-3") is None
    assert adapter.publish(
        "conversation-3",
        {"summary": "derived"},
        {"messages": []},
        expected_timeline_generation=0,
    ) is False


def test_managed_context_session_forwards_summary_load_and_publish():
    persistence = Mock()
    persistence.load.return_value = {"artifact": {"summary": "cached"}}
    persistence.publish.return_value = True
    session = ManagedContextSessionStore(summary_persistence=persistence)
    artifact = {"summary": "fresh"}
    manifest = {"messages": [{"message_id": "m1"}]}

    loaded = session.load_persisted_summary(
        "conversation-2",
        expected_timeline_generation=3,
    )
    assert loaded == {"artifact": {"summary": "cached"}}
    persistence.load.assert_called_once_with(
        "conversation-2",
        expected_timeline_generation=3,
    )

    assert session.publish_persisted_summary(
        "conversation-2",
        artifact,
        manifest,
        expected_timeline_generation=3,
    ) is True
    persistence.publish.assert_called_once_with(
        "conversation-2",
        artifact,
        manifest,
        expected_timeline_generation=3,
    )


def test_manager_database_is_lazy_until_worker_context_requests_summary(tmp_path, monkeypatch):
    import vramd.core.manager as manager_module

    monkeypatch.setattr(manager_module, "configure_logging", lambda _config: None)
    config = VRAMdConfig(
        model_directory=tmp_path / "models",
        cache_directory=tmp_path / "cache",
        log_directory=tmp_path / "logs",
        registry_file=tmp_path / "registry.json",
        conversation_database_file=tmp_path / "conversations.sqlite3",
        attachment_directory=tmp_path / "attachments",
        library_directory=tmp_path / "library",
        runtime_directory=tmp_path / "runtime",
        gpu_enabled=False,
        context_management_mode="managed",
        logging_enabled=False,
        file_logging=False,
        console_logging=False,
    )
    manager = VRAMdManager(config)

    assert manager._conversation_database is None
    worker = manager.lifecycle.worker
    assert worker is not None
    session = worker._context_session_store
    assert session is not None
    assert manager._conversation_database is None

    conversation = manager.conversation_database.create_conversation()
    assert session.load_persisted_summary(conversation["id"]) is None
    assert manager._conversation_database is not None
