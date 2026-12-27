"""Lazy adapter for ConversationDatabase-backed derived Context summaries.

The Manager remains the owner of the canonical ConversationDatabase. Workers
receive only a callable that resolves that shared instance on first use.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from typing import Any

logger = logging.getLogger(__name__)


class ContextSummaryPersistenceAdapter:
    """Expose the narrow summary read/publish contract to Worker-owned Context."""

    def __init__(self, database_provider: Callable[[], Any]) -> None:
        if not callable(database_provider):
            raise TypeError("Conversation database provider must be callable.")
        self._database_provider = database_provider

    def load(
        self,
        conversation_id: str,
        *,
        expected_timeline_generation: int | None = None,
    ) -> dict[str, Any] | None:
        """Load a summary only when its persisted source manifest still verifies."""
        try:
            database = self._database_provider()
            return database.get_context_summary(
                conversation_id,
                expected_timeline_generation=expected_timeline_generation,
            )
        except Exception:
            # Summary state is optional. Storage failure must behave like a miss.
            logger.warning("Context summary lookup is unavailable; treating it as a cache miss.")
            return None

    def load_message_summary(
        self,
        message_id: str,
        source_fingerprint: str,
    ) -> str | None:
        """Load a summary only when its canonical message fingerprint matches."""
        try:
            database = self._database_provider()
            return database.get_message_summary(message_id, source_fingerprint)
        except Exception:
            logger.warning("Per-message summary lookup failed; treating it as unavailable.")
            return None

    def publish_message_summary(
        self,
        message_id: str,
        summary: str,
        *,
        expected_source_fingerprint: str | None = None,
    ) -> bool:
        """Publish a per-message summary without changing the source message."""
        try:
            database = self._database_provider()
            return database.publish_message_summary(
                message_id,
                summary,
                expected_source_fingerprint=expected_source_fingerprint,
            )
        except Exception:
            logger.warning("Per-message summary publication failed.", exc_info=True)
            return False

    def list_tool_call_summaries(self, conversation_id: str) -> list[dict[str, Any]]:
        """Load source-verified Tool-call JSON and any saved result summaries."""
        try:
            database = self._database_provider()
            return database.list_tool_call_summaries(conversation_id)
        except Exception:
            logger.warning("Tool-call summary lookup failed; treating it as unavailable.")
            return []

    def load_active_tool_result_summary(
        self,
        tool_event_id: str,
        source_identity: Mapping[str, Any],
    ) -> dict[str, Any] | None:
        """Load a persisted Tool-exchange artifact for the exact active result."""
        try:
            database = self._database_provider()
            return database.get_tool_result_summary(
                tool_event_id,
                dict(source_identity),
            )
        except Exception:
            logger.warning("Tool-exchange summary lookup failed; treating it as unavailable.")
            return None

    def publish_active_tool_result_summary(
        self,
        *,
        tool_event_id: str,
        conversation_id: str,
        tool_call_id: str,
        tool_name: str,
        result_content: str,
        call_arguments: Any,
        source_identity: Mapping[str, Any],
        artifact: Mapping[str, Any],
    ) -> bool:
        """Persist a Tool-exchange artifact separately from its canonical Tool event."""
        try:
            database = self._database_provider()
            return database.publish_tool_result_summary(
                tool_event_id,
                conversation_id,
                tool_call_id,
                tool_name,
                result_content,
                dict(source_identity),
                dict(artifact),
                call_arguments=call_arguments,
            )
        except Exception:
            logger.warning("Tool-exchange summary publication failed.", exc_info=True)
            return False

    def build_canonical_history_summary_manifest(
        self,
        conversation_id: str,
        canonical_manifest: Mapping[str, Any],
        *,
        current_client_message_id: str,
        expected_timeline_generation: int,
        protected_recent_turns: int,
        user_group_count: int | None,
    ) -> dict[str, Any] | None:
        """Build and revalidate the next oldest-first source prefix via the DB."""
        try:
            database = self._database_provider()
            return database.build_canonical_history_summary_manifest(
                conversation_id,
                dict(canonical_manifest),
                current_client_message_id=current_client_message_id,
                expected_timeline_generation=expected_timeline_generation,
                protected_recent_turns=protected_recent_turns,
                user_group_count=user_group_count,
            )
        except Exception:
            logger.warning(
                "Canonical historical summary coverage could not be extended.",
                exc_info=True,
            )
            return None

    def publish(
        self,
        conversation_id: str,
        artifact: Mapping[str, Any],
        source_manifest: Mapping[str, Any],
        *,
        expected_timeline_generation: int,
    ) -> bool:
        """Publish against the captured generation; reject stale source writers."""
        if not isinstance(artifact, Mapping) or not isinstance(source_manifest, Mapping):
            raise TypeError("Summary artifact and source manifest must be mappings.")
        try:
            database = self._database_provider()
            return database.publish_context_summary(
                conversation_id,
                dict(artifact),
                dict(source_manifest),
                expected_timeline_generation=expected_timeline_generation,
            )
        except Exception:
            # A derived-cache write failure must not block canonical inference.
            logger.warning("Context summary publication is unavailable; retaining the uncached path.")
            return False
