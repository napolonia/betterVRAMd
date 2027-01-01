"""POSIX process bootstrap used by the application manager for Toolbox Runtime Owner.

The manager retains the subprocess handle and shuts the owner down with the
application. Authenticated ping remains the only readiness signal; PID records,
socket existence and the subprocess handle are never proof of readiness.
"""
from __future__ import annotations

import argparse
import math
import os
from pathlib import Path
import subprocess
import sys
import time
from typing import Any, Callable

from .installation_manager_state import default_installation_manager_state_path
from .runtime_owner import RuntimeOwnerClient
from .toolbox_runtime_owner import create_toolbox_runtime_owner


class RuntimeOwnerBootstrapError(RuntimeError):
    """The detached Runtime Owner could not be confirmed ready."""


def _resolved_state_path(state_path: str | os.PathLike[str] | None) -> Path:
    return (
        Path(state_path).expanduser()
        if state_path is not None
        else default_installation_manager_state_path()
    )


def connect_runtime_owner(
    state_path: str | os.PathLike[str] | None = None,
    *,
    timeout: float = 15.0,
    client_factory: Callable[[Path], Any] = RuntimeOwnerClient,
) -> RuntimeOwnerClient:
    """Attach to a manager-started Runtime Owner without launching a process.

    ``timeout`` is accepted for compatibility with the facade's readiness hook;
    the authenticated client applies its own bounded request timeout.
    """
    client = client_factory(_resolved_state_path(state_path))
    try:
        client.call("owner.ping")
    except Exception as exc:
        raise RuntimeOwnerBootstrapError(
            "The application manager has not started the Toolbox Runtime Owner."
        ) from exc
    return client


def ensure_runtime_owner(
    state_path: str | os.PathLike[str] | None = None,
    *,
    timeout: float = 10.0,
    poll_interval: float = 0.1,
    popen_factory: Callable[..., Any] = subprocess.Popen,
    client_factory: Callable[[Path], Any] = RuntimeOwnerClient,
    on_spawn: Callable[[Any], None] | None = None,
) -> RuntimeOwnerClient:
    """Attach to the current owner or launch one and wait for authenticated readiness.

    Concurrent launch attempts are safe: the owner's kernel singleton lock
    selects one winner. A losing child may exit because another owner won; the
    parent always retries the authenticated ping before reporting failure.
    """
    if os.name != "posix":
        raise RuntimeOwnerBootstrapError(
            "Detached Runtime Owner startup is currently supported only on POSIX."
        )
    if (
        isinstance(timeout, bool)
        or not isinstance(timeout, (int, float))
        or not math.isfinite(timeout)
        or timeout <= 0
    ):
        raise ValueError("Runtime Owner startup timeout must be a positive finite number.")
    if (
        isinstance(poll_interval, bool)
        or not isinstance(poll_interval, (int, float))
        or not math.isfinite(poll_interval)
        or poll_interval <= 0
    ):
        raise ValueError("Runtime Owner poll interval must be a positive finite number.")

    resolved_path = _resolved_state_path(state_path)
    client = client_factory(resolved_path)

    def ping() -> bool:
        try:
            client.call("owner.ping")
            return True
        except Exception:
            return False

    if ping():
        return client

    command = [
        sys.executable,
        "-m",
        "vramd.plugins.runtime_owner_process",
        "--state-path",
        str(resolved_path),
    ]
    try:
        process = popen_factory(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            start_new_session=True,
        )
        if on_spawn is not None:
            on_spawn(process)
    except Exception as exc:
        # Another process may have won between our initial ping and spawn.
        if ping():
            return client
        raise RuntimeOwnerBootstrapError(
            "Could not launch the detached Toolbox Runtime Owner."
        ) from exc

    deadline = time.monotonic() + float(timeout)
    last_exit_code: int | None = None
    while True:
        if ping():
            return client

        remaining = deadline - time.monotonic()
        if remaining <= 0:
            # Do not terminate or otherwise inspect an unconfirmed process after
            # the readiness deadline. It may still be completing startup or may
            # have won a race whose endpoint is not yet reachable.
            raise RuntimeOwnerBootstrapError(
                "Timed out waiting for an authenticated Runtime Owner readiness response; "
                "the launched process was left untouched."
            )

        try:
            last_exit_code = process.poll()
        except Exception:
            last_exit_code = None

        if last_exit_code is not None:
            # A competing launcher may have won the singleton lock and already
            # published its endpoint. Never interpret this child's exit alone.
            if ping():
                return client
            raise RuntimeOwnerBootstrapError(
                "The detached Runtime Owner exited before authenticated readiness "
                f"(exit code {last_exit_code})."
            )

        time.sleep(min(float(poll_interval), remaining))


def run_owner_process(
    state_path: str | os.PathLike[str] | None = None,
) -> int:
    """Run the canonical Toolbox owner in the foreground of its detached child."""
    owner = create_toolbox_runtime_owner(state_path=state_path)
    owner.serve_forever()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m vramd.plugins.runtime_owner_process",
        description="Internal persistent Toolbox Runtime Owner process.",
    )
    parser.add_argument("--state-path", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        return run_owner_process(args.state_path)
    except Exception as exc:
        print(f"Toolbox Runtime Owner failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = [
    "RuntimeOwnerBootstrapError",
    "connect_runtime_owner",
    "ensure_runtime_owner",
    "run_owner_process",
    "main",
]
