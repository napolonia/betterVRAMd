"""Shared ephemeral state for active Toolbox Tool operations.

The state is application-owned so the API facade and future Runtime Owner
observe the same operation registry and shutdown barriers.
"""
from __future__ import annotations

import threading
from typing import Any

from .components import ComponentRef


class ToolboxToolOperationState:
    """Canonical locks, registries and barriers for live Tool operations."""

    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.active_operations: dict[str, dict[str, Any]] = {}
        self.cancel_requested: set[str] = set()
        self.force_quit_requested: set[str] = set()
        self.force_shutdown_components: set[ComponentRef] = set()

        self.activity_callbacks_lock = threading.RLock()
        self.activity_callbacks: dict[tuple[str, str], Any] = {}


__all__ = ["ToolboxToolOperationState"]
