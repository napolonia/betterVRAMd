"""Concrete Runtime Owner bootstrap for the canonical Toolbox application.

This module joins the generic authenticated owner lifecycle to the
API-independent Toolbox composition root. It deliberately does not import the
HTTP API or start package child processes during application construction.
"""
from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Callable, Mapping

from vramd.core.config import VRAMdConfig, load_config
from vramd.db import ConversationDatabase

from .installation_manager_state import default_installation_manager_state_path
from .runtime_owner import RuntimeOwner
from .toolbox_application import ToolboxApplication, create_toolbox_application


class _ConversationDatabaseProvider:
    """Lazily open one durable conversation database for the owner lifetime."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path).expanduser()
        self._lock = threading.Lock()
        self._database: ConversationDatabase | None = None

    def __call__(self) -> ConversationDatabase:
        with self._lock:
            if self._database is None:
                self._database = ConversationDatabase(self.path)
            return self._database


def create_toolbox_runtime_owner(
    config: VRAMdConfig | None = None,
    *,
    state_path: str | Path | None = None,
    conversation_database_provider: Callable[[], Any] | None = None,
    discover_plugins: Callable[[Any, Path], Any] | None = None,
    dispatcher: Callable[[Any, str, dict[str, Any]], Mapping[str, Any]] | None = None,
) -> RuntimeOwner:
    """Create a Runtime Owner configured to construct and own Toolbox itself.

    The state path defaults to the exact Installation Manager metadata path
    used by ToolboxApplicationContext. The application is constructed only
    after RuntimeOwner acquires its singleton kernel lock.
    """
    resolved_config = config if config is not None else load_config()
    resolved_state_path = (
        Path(state_path).expanduser()
        if state_path is not None
        else default_installation_manager_state_path()
    )
    database_provider = (
        conversation_database_provider
        if conversation_database_provider is not None
        else _ConversationDatabaseProvider(resolved_config.conversation_database_file)
    )

    def application_factory() -> ToolboxApplication:
        return create_toolbox_application(
            resolved_config,
            conversation_database_provider=database_provider,
            discover_plugins=discover_plugins,
        )

    return RuntimeOwner(
        resolved_state_path,
        application_factory=application_factory,
        dispatcher=dispatcher or (
            lambda application, operation, payload: application.dispatch(operation, payload)
        ),
        shutdown_callback=lambda application: application.shutdown(),
    )


__all__ = ["create_toolbox_runtime_owner"]
