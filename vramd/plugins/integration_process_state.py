"""Shared state for application-owned Integration child processes.

The registry is deliberately independent of the HTTP API so a persistent
runtime owner can own the same process table and mutation barrier.
"""
from __future__ import annotations

import threading
from contextlib import contextmanager
from typing import Any, Iterator


class IntegrationProcessState:
    """Process registry and package-mutation barrier shared by runtime adapters."""

    def __init__(self) -> None:
        self.processes: dict[str, Any] = {}
        self.lock = threading.RLock()
        self.mutating_plugins: set[str] = set()

    def begin_mutation(self, plugin_id: str) -> None:
        """Acquire the registry barrier and mark a package before children stop."""
        if not isinstance(plugin_id, str) or not plugin_id:
            raise ValueError("Plugin identity is invalid.")
        self.lock.acquire()
        entered = False
        try:
            if plugin_id in self.mutating_plugins:
                raise RuntimeError("Integration package mutation is already active.")
            self.mutating_plugins.add(plugin_id)
            entered = True
        except Exception:
            if entered:
                self.mutating_plugins.discard(plugin_id)
            self.lock.release()
            raise

    def end_mutation(self, plugin_id: str) -> None:
        """Release a previously acquired package-mutation barrier."""
        if plugin_id not in self.mutating_plugins:
            raise RuntimeError("Integration package mutation is not active.")
        self.mutating_plugins.remove(plugin_id)
        self.lock.release()

    @contextmanager
    def mutation_guard(self, plugin_id: str) -> Iterator[None]:
        self.begin_mutation(plugin_id)
        try:
            yield
        finally:
            self.end_mutation(plugin_id)
