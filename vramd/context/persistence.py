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
