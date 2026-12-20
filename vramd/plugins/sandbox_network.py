"""Minimal host resolver configuration exposed to network-enabled sandboxes.

Only the resolver files needed for name lookup are made visible. The host's
/etc tree is never mounted wholesale.
"""
from __future__ import annotations

from pathlib import Path


class SandboxNetworkConfigError(RuntimeError):
    """The host DNS resolver configuration cannot be exposed safely."""


_NETWORK_CONFIG_DESTINATIONS = (
    Path("/etc/resolv.conf"),
    Path("/etc/hosts"),
    Path("/etc/nsswitch.conf"),
)


def network_configuration_files() -> tuple[tuple[Path, Path], ...]:
    """Return (host source, sandbox destination) pairs for resolver metadata.

    resolv.conf is required whenever network access is granted. hosts and
    nsswitch.conf are optional, but are exposed when present. Symlinked host
    paths are resolved before Bubblewrap binds them into the sandbox.
    """
    result: list[tuple[Path, Path]] = []
    for destination in _NETWORK_CONFIG_DESTINATIONS:
        try:
            source = destination.resolve(strict=True)
            if not source.is_file():
                raise OSError("not a regular file")
        except OSError as exc:
            if destination.name == "resolv.conf":
                raise SandboxNetworkConfigError(
                    "Network-enabled sandbox requires a readable host /etc/resolv.conf."
                ) from exc
            continue
        result.append((source, destination))
    return tuple(result)


__all__ = ["SandboxNetworkConfigError", "network_configuration_files"]
