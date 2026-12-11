"""Optional construction dependencies for the real manager components."""

from dataclasses import dataclass
from typing import Any, Callable


@dataclass(frozen=True)
class ManagerDependencies:
    """Supply alternate implementations at hardware/process boundaries.

    The manager, scheduler, lifecycle orchestration, registry and resource
    budget calculator remain the normal production implementations.
    """

    worker_factory: Callable[[], Any] | None = None
    metadata_inspector: Any | None = None
    llama_cpp_estimator: Any | None = None
    system_monitor: Any | None = None
    gpu_monitor: Any | None = None
