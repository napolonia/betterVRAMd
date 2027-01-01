"""Manager-owned lifecycle for the Toolbox Runtime Owner process."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from .installation_manager_state import default_installation_manager_state_path
from .runtime_owner import RuntimeOwnerClient
from .runtime_owner_process import ensure_runtime_owner


class ToolboxRuntimeOwnerProcess:
    """Start the Runtime Owner with the application and stop it when its owner exits.

    If another live application already owns the installation Runtime Owner, this
    manager attaches without taking shutdown ownership. A process launched here is
    retained and shut down during manager teardown.
    """

    def __init__(self, state_path: str | Path | None = None) -> None:
        self.state_path = (
            Path(state_path).expanduser()
            if state_path is not None
            else default_installation_manager_state_path()
        )
        self.client = RuntimeOwnerClient(self.state_path, timeout=60.0)
        self.process: Any | None = None
        self._ready = False

    def start(self) -> None:
        if self._ready:
            return

        def remember_process(process: Any) -> None:
            self.process = process

        self.client = ensure_runtime_owner(
            self.state_path,
            on_spawn=remember_process,
            client_factory=lambda path: RuntimeOwnerClient(path, timeout=60.0),
        )
        if self.process is not None:
            child_pid = getattr(self.process, "pid", None)
            owner_identity = self.client.call("owner.ping")
            owner_pid = (
                owner_identity.get("pid")
                if isinstance(owner_identity, dict)
                else None
            )
            if child_pid is not None and owner_pid != child_pid:
                # A concurrent manager won the singleton lock. Do not claim
                # shutdown ownership of the process that won the race.
                self.process = None
        self._ready = True

    def stop(self) -> None:
        process, self.process = self.process, None
        was_ready = self._ready
        self._ready = False
        if process is None:
            return

        if process.poll() is None:
            try:
                self.client.call("owner.shutdown")
            except Exception:
                # A child that never reached authenticated readiness has not
                # started the Toolbox graph. It is safe to reap that failed
                # bootstrap. Once ready, preserve the owner and its singleton
                # lock if orderly child cleanup reports failure.
                if was_ready:
                    self.process = process
                    self._ready = True
                    raise
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired as exc:
                    process.kill()
                    process.wait()
                    raise RuntimeError(
                        "The failed Runtime Owner bootstrap could not be stopped cleanly."
                    ) from exc
                return

        try:
            process.wait(timeout=60)
        except subprocess.TimeoutExpired as exc:
            self.process = process
            raise RuntimeError(
                "Runtime Owner did not exit after manager shutdown was requested."
            ) from exc


def register_runtime_owner_component(
    manager: Any,
    state_path: str | Path | None = None,
) -> ToolboxRuntimeOwnerProcess:
    """Register one Runtime Owner lifecycle component before manager startup."""
    existing = vars(manager).get("_toolbox_runtime_owner_process_component")
    if existing is not None:
        return existing

    component = ToolboxRuntimeOwnerProcess(state_path)
    register = getattr(manager, "register_component", None)
    if not callable(register):
        raise TypeError("Application manager cannot register managed components.")
    register("toolbox_runtime_owner", component)
    setattr(manager, "_toolbox_runtime_owner_process_component", component)
    return component


__all__ = ["ToolboxRuntimeOwnerProcess", "register_runtime_owner_component"]
