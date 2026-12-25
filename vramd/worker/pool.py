"""Own a registry of per-model inference workers.

The pool deliberately does not start processes itself: lifecycle code supplies
fully configured worker implementations and remains responsible for model
loading, cache ownership, and recovery. A pool-wide execution gate provides a
safe serialized default while multiple workers may be retained.
"""

from __future__ import annotations

import threading
from contextlib import contextmanager
from typing import Any, Callable, Iterator


class WorkerPool:
    """Track one worker per stable model name and serialize GPU execution."""

    def __init__(self, factory: Callable[[], Any]):
        if not callable(factory):
            raise TypeError("Worker factory must be callable.")
        self._factory = factory
        self._lock = threading.RLock()
        self._execution_lock = threading.Lock()
        self._workers: dict[str, Any] = {}

    def get(self, model_name: str) -> Any | None:
        """Return a model's worker, if one has been created."""
        with self._lock:
            return self._workers.get(model_name)

    def get_or_create(self, model_name: str) -> Any:
        """Return the existing worker or create an unstarted worker."""
        if not isinstance(model_name, str) or not model_name.strip():
            raise ValueError("Model name cannot be empty.")
        with self._lock:
            worker = self._workers.get(model_name)
            if worker is None:
                worker = self._factory()
                self._workers[model_name] = worker
            return worker

    def add(self, model_name: str, worker: Any) -> None:
        """Register a preconstructed worker without replacing an existing one."""
        if not isinstance(model_name, str) or not model_name.strip():
            raise ValueError("Model name cannot be empty.")
        if worker is None:
            raise TypeError("Worker cannot be None.")
        with self._lock:
            if model_name in self._workers:
                raise ValueError(f"Worker already registered for model: {model_name}")
            self._workers[model_name] = worker

    def remove(self, model_name: str, *, require_stopped: bool = True) -> Any:
        """Forget a worker only after its process has safely stopped."""
        with self._lock:
            worker = self._workers[model_name]
            if require_stopped and (
                worker.process is not None or worker.is_running
            ):
                raise RuntimeError(
                    f"Cannot remove worker for '{model_name}' while its process is tracked."
                )
            del self._workers[model_name]
            return worker

    def items(self) -> tuple[tuple[str, Any], ...]:
        """Return a stable snapshot of model/worker ownership."""
        with self._lock:
            return tuple(self._workers.items())

    def models(self) -> tuple[str, ...]:
        """Return model names with retained worker objects."""
        with self._lock:
            return tuple(self._workers)

    @contextmanager
    def execution(self) -> Iterator[None]:
        """Serialize inference across workers by default."""
        with self._execution_lock:
            yield

    def shutdown_all(self) -> None:
        """Stop every retained worker; preserve failed workers for recovery."""
        errors: list[str] = []
        for model_name, worker in self.items():
            if worker.process is None and not worker.is_running:
                continue
            try:
                worker.stop()
            except Exception as exc:
                errors.append(f"{model_name}: {exc}")
        if errors:
            raise RuntimeError("Worker pool shutdown failed: " + "; ".join(errors))

    def status(self) -> dict[str, dict[str, object]]:
        """Return process/lifecycle diagnostics for each retained worker."""
        with self._lock:
            result = {}
            for name, worker in self._workers.items():
                context_size = getattr(
                    getattr(worker, "config", None), "context_size", None
                )
                if (
                    isinstance(context_size, bool)
                    or not isinstance(context_size, int)
                    or context_size < 512
                ):
                    context_size = None
                result[name] = {
                    "running": worker.is_running,
                    "tracked": worker.process is not None,
                    "state": worker.model_state,
                    "sleeping": worker.is_asleep,
                    "quarantined": worker.is_quarantined,
                    "context_size": context_size,
                }
            return result
