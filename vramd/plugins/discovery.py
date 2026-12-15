"""Read-only discovery of registered and orphaned plugin installations.

Discovery validates installed manifests but never adopts, deletes, imports, or
executes plugin payloads.
"""
from __future__ import annotations

from dataclasses import dataclass
import os
import stat
from pathlib import Path
from typing import Any

from .installation import _is_reparse_point, _STAGE_PREFIX, _INSTALL_LOCK
from .uninstallation import _UNINSTALL_PREFIX
from .manifest import parse_manifest
from .registry import PluginRegistry, PluginRegistryEntry, PluginRegistryError
from .validation import MAX_MANIFEST_BYTES, ManifestValidationError


@dataclass(frozen=True, slots=True)
class DiscoveredPlugin:
    """One registry record and the result of validating its installation."""

    entry: PluginRegistryEntry
    status: str
    manifest: dict[str, Any] | None = None
    error_code: str | None = None
    error: str | None = None

    @property
    def plugin_id(self) -> str:
        return self.entry.plugin_id


@dataclass(frozen=True, slots=True)
class OrphanPluginDirectory:
    """A managed-root directory not represented by a registry record."""

    name: str
    path: Path
    status: str


@dataclass(frozen=True, slots=True)
class PluginDiscoveryResult:
    """Deterministic, read-only snapshot of registry and managed-root state."""

    plugins: tuple[DiscoveredPlugin, ...]
    orphans: tuple[OrphanPluginDirectory, ...]


class PluginDiscoveryError(ValueError):
    """The managed plugin root cannot be inspected safely."""

    __slots__ = ("code",)

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


def _read_manifest(path: Path) -> dict[str, Any]:
    try:
        info = path.lstat()
    except FileNotFoundError as exc:
        raise PluginDiscoveryError("manifest_missing", "Installed manifest is missing.") from exc
    except OSError as exc:
        raise PluginDiscoveryError("manifest_unavailable", f"Installed manifest cannot be inspected: {exc}") from exc
    if _is_reparse_point(info) or not stat.S_ISREG(info.st_mode):
        raise PluginDiscoveryError("unsafe_manifest", "Installed manifest must be a regular, non-linked file.")

    descriptor = -1
    try:
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(path, flags)
        opened = os.fstat(descriptor)
        if _is_reparse_point(opened) or not stat.S_ISREG(opened.st_mode):
            raise PluginDiscoveryError("unsafe_manifest", "Installed manifest must be a regular, non-linked file.")
        with os.fdopen(descriptor, "rb") as handle:
            descriptor = -1
            encoded = handle.read(MAX_MANIFEST_BYTES + 1)
        if len(encoded) > MAX_MANIFEST_BYTES:
            raise PluginDiscoveryError("manifest_too_large", "Installed manifest exceeds the size limit.")
        return parse_manifest(encoded)
    except PluginDiscoveryError:
        raise
    except ManifestValidationError as exc:
        raise PluginDiscoveryError("manifest_invalid", str(exc)) from exc
    except (OSError, ValueError) as exc:
        raise PluginDiscoveryError("manifest_unavailable", f"Installed manifest cannot be read: {exc}") from exc
    finally:
        if descriptor >= 0:
            os.close(descriptor)


def _inspect_entry(root: Path, entry: PluginRegistryEntry) -> DiscoveredPlugin:
    directory = root / entry.install_dir
    try:
        info = directory.lstat()
    except FileNotFoundError:
        return DiscoveredPlugin(entry, "broken", error_code="installation_missing",
                                error="Registered installation directory is missing.")
    except OSError as exc:
        return DiscoveredPlugin(entry, "broken", error_code="installation_unavailable", error=str(exc))

    if _is_reparse_point(info) or not stat.S_ISDIR(info.st_mode):
        return DiscoveredPlugin(entry, "broken", error_code="unsafe_installation",
                                error="Registered installation must be a real, non-linked directory.")

    try:
        manifest = _read_manifest(directory / "manifest.json")
    except PluginDiscoveryError as exc:
        return DiscoveredPlugin(entry, "broken", error_code=exc.code, error=str(exc))

    plugin = manifest["plugin"]
    if plugin["id"] != entry.plugin_id:
        return DiscoveredPlugin(entry, "broken", error_code="plugin_id_mismatch",
                                error="Installed manifest plugin id does not match the registry record.")
    if plugin["version"] != entry.plugin_version:
        return DiscoveredPlugin(entry, "broken", error_code="plugin_version_mismatch",
                                error="Installed manifest version does not match the registry record.")
    return DiscoveredPlugin(entry, "installed", manifest=manifest)


def discover_installed_plugins(
    registry: PluginRegistry,
    managed_root: str | os.PathLike[str],
) -> PluginDiscoveryResult:
    """Validate registered installations and report unregistered directories."""
    entries = registry.list_entries()
    root = Path(managed_root).expanduser().absolute()
    try:
        info = root.lstat()
    except FileNotFoundError:
        return PluginDiscoveryResult(
            plugins=tuple(
                DiscoveredPlugin(entry, "broken", error_code="installation_missing",
                                 error="Managed plugin directory is missing.")
                for entry in entries
            ),
            orphans=(),
        )
    except OSError as exc:
        raise PluginDiscoveryError("managed_root_unavailable", f"Managed plugin directory cannot be inspected: {exc}") from exc

    if _is_reparse_point(info) or not stat.S_ISDIR(info.st_mode):
        raise PluginDiscoveryError("unsafe_managed_root", "Managed plugin root must be a real, non-linked directory.")

    discovered = tuple(_inspect_entry(root, entry) for entry in entries)
    registered = {entry.install_dir for entry in entries}
    orphans: list[OrphanPluginDirectory] = []
    try:
        children = sorted(root.iterdir(), key=lambda item: item.name)
    except OSError as exc:
        raise PluginDiscoveryError("managed_root_unavailable", f"Managed plugin directory cannot be listed: {exc}") from exc

    for child in children:
        if child.name in registered or child.name == _INSTALL_LOCK or child.name.startswith(_STAGE_PREFIX):
            continue
        try:
            child_info = child.lstat()
        except OSError:
            continue
        if child.name.startswith(_UNINSTALL_PREFIX):
            status = (
                "pending_uninstall"
                if stat.S_ISDIR(child_info.st_mode) and not _is_reparse_point(child_info)
                else "unsafe_quarantine"
            )
            orphans.append(OrphanPluginDirectory(child.name, child, status))
        elif stat.S_ISDIR(child_info.st_mode) or _is_reparse_point(child_info):
            status = "unsafe_orphan" if _is_reparse_point(child_info) else "orphan"
            orphans.append(OrphanPluginDirectory(child.name, child, status))

    return PluginDiscoveryResult(discovered, tuple(orphans))


__all__ = [
    "DiscoveredPlugin",
    "OrphanPluginDirectory",
    "PluginDiscoveryError",
    "PluginDiscoveryResult",
    "discover_installed_plugins",
]
