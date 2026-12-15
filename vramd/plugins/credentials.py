"""Plugin-scoped credentials backed only by approved native OS stores.

Secret values are never persisted by this module. The backend is selected
explicitly for the current platform; there is no generic keyring fallback.
"""
from __future__ import annotations

from dataclasses import dataclass
import os
import re
import secrets
from typing import Protocol

from .registry import PluginRegistry, PluginRegistryError

_PLUGIN_ID = re.compile(r"^[a-z][a-z0-9._-]{1,63}$")
_REFERENCE = re.compile(r"^bvr1_[A-Za-z0-9_-]{32}$")
_LABEL_MAX_CHARS = 80
_MAX_SECRET_BYTES = 2500


class PluginCredentialError(RuntimeError):
    """Sanitized credential-service error; never contains secret material."""

    __slots__ = ("code",)

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


@dataclass(frozen=True, slots=True)
class CredentialStatus:
    available: bool
    provider: str | None
    state: str
    message: str


@dataclass(frozen=True, slots=True)
class CredentialReference:
    """Non-secret handle; repr is safe to show in ordinary configuration."""

    reference: str
    label: str


class CredentialBackend(Protocol):
    provider: str

    def status(self) -> CredentialStatus: ...
    def store(self, plugin_id: str, reference: str, label: str, secret: bytes) -> None: ...
    def retrieve(self, plugin_id: str, reference: str) -> bytes: ...
    def delete(self, plugin_id: str, reference: str) -> bool: ...
    def delete_plugin(self, plugin_id: str) -> int: ...


class PluginCredentialStore:
    """Trusted application-side access to plugin-owned OS credentials."""

    def __init__(
        self,
        registry: PluginRegistry | None = None,
        backend: CredentialBackend | None = None,
    ) -> None:
        self.registry = registry or PluginRegistry()
        self.backend = backend if backend is not None else _native_backend()

    @staticmethod
    def _validate_plugin_id(plugin_id: str) -> str:
        if not isinstance(plugin_id, str) or not _PLUGIN_ID.fullmatch(plugin_id):
            raise PluginCredentialError("invalid_plugin_id", "Invalid plugin id.")
        return plugin_id

    def _require_registered(self, plugin_id: str) -> str:
        plugin_id = self._validate_plugin_id(plugin_id)
        try:
            entry = self.registry.get_entry(plugin_id)
        except PluginRegistryError as exc:
            raise PluginCredentialError(exc.code, "Installed-plugin registry is unavailable or invalid.") from None
        if entry is None:
            raise PluginCredentialError("not_registered", "Plugin is not registered as installed.")
        return plugin_id

    @staticmethod
    def _validate_reference(reference: str) -> str:
        if not isinstance(reference, str) or not _REFERENCE.fullmatch(reference):
            raise PluginCredentialError("invalid_reference", "Invalid credential reference.")
        return reference

    @staticmethod
    def _encode_secret(secret: str | bytes) -> bytes:
        if isinstance(secret, str):
            try:
                encoded = secret.encode("utf-8")
            except UnicodeEncodeError:
                raise PluginCredentialError("invalid_secret", "Credential value is not valid UTF-8 text.") from None
        elif isinstance(secret, bytes):
            encoded = secret
        else:
            raise PluginCredentialError("invalid_secret", "Credential value must be text or bytes.")
        if not encoded or len(encoded) > _MAX_SECRET_BYTES:
            raise PluginCredentialError("invalid_secret", f"Credential value must contain 1 to {_MAX_SECRET_BYTES} bytes.")
        return encoded

    @staticmethod
    def _validate_label(label: str) -> str:
        if not isinstance(label, str):
            raise PluginCredentialError("invalid_label", "Credential label must be text.")
        label = label.strip()
        if not label or len(label) > _LABEL_MAX_CHARS or any(ord(char) < 32 for char in label):
            raise PluginCredentialError("invalid_label", "Credential label is empty or invalid.")
        return label

    def status(self) -> CredentialStatus:
        try:
            return self.backend.status()
        except PluginCredentialError:
            raise
        except Exception:
            raise PluginCredentialError("secure_store_unavailable", "The native secure credential store is unavailable.") from None

    def store_secret(self, plugin_id: str, label: str, secret: str | bytes) -> CredentialReference:
        plugin_id = self._require_registered(plugin_id)
        label = self._validate_label(label)
        encoded = self._encode_secret(secret)
        reference = "bvr1_" + secrets.token_urlsafe(24)
        self._perform(lambda: self.backend.store(plugin_id, reference, label, encoded))
        return CredentialReference(reference, label)

    def replace_secret(
        self, plugin_id: str, reference: str, label: str, secret: str | bytes
    ) -> CredentialReference:
        plugin_id = self._require_registered(plugin_id)
        reference = self._validate_reference(reference)
        label = self._validate_label(label)
        encoded = self._encode_secret(secret)
        try:
            self.backend.retrieve(plugin_id, reference)
        except PluginCredentialError:
            raise
        except Exception:
            raise PluginCredentialError("secure_store_operation_failed", "Credential replacement could not be verified.") from None
        self._perform(lambda: self.backend.store(plugin_id, reference, label, encoded))
        return CredentialReference(reference, label)

    def retrieve_secret(self, plugin_id: str, reference: str) -> bytes:
        plugin_id = self._require_registered(plugin_id)
        reference = self._validate_reference(reference)
        self._ensure_available()
        try:
            value = self.backend.retrieve(plugin_id, reference)
        except PluginCredentialError:
            raise
        except Exception:
            raise PluginCredentialError("secure_store_operation_failed", "Credential retrieval failed.") from None
        if not isinstance(value, bytes) or not value or len(value) > _MAX_SECRET_BYTES:
            raise PluginCredentialError("invalid_secure_store_data", "The secure store returned an invalid credential value.")
        return value

    def delete_secret(self, plugin_id: str, reference: str) -> bool:
        plugin_id = self._require_registered(plugin_id)
        reference = self._validate_reference(reference)
        self._ensure_available()
        try:
            return bool(self.backend.delete(plugin_id, reference))
        except PluginCredentialError:
            raise
        except Exception:
            raise PluginCredentialError("secure_store_operation_failed", "Credential deletion failed.") from None

    def _delete_plugin_credentials_after_uninstall(self, plugin_id: str) -> int:
        """Delete all credentials for a plugin after uninstall commits."""
        plugin_id = self._validate_plugin_id(plugin_id)
        self._ensure_available()
        try:
            return int(self.backend.delete_plugin(plugin_id))
        except PluginCredentialError:
            raise
        except Exception:
            raise PluginCredentialError("secure_store_operation_failed", "Plugin credential cleanup failed.") from None

    def _ensure_available(self) -> None:
        try:
            status = self.backend.status()
        except PluginCredentialError:
            raise
        except Exception:
            raise PluginCredentialError("secure_store_unavailable", "The native secure credential store is unavailable.") from None
        if not status.available:
            code = "secure_store_locked" if status.state == "locked" else "secure_store_unavailable"
            raise PluginCredentialError(code, "The native secure credential store is locked." if code == "secure_store_locked" else "The native secure credential store is unavailable.")

    def _perform(self, operation) -> None:
        try:
            self._ensure_available()
            operation()
        except PluginCredentialError:
            raise
        except Exception:
            raise PluginCredentialError("secure_store_operation_failed", "Credential storage operation failed.") from None


def _native_backend() -> CredentialBackend:
    if os.name == "nt":
        from .credential_windows import WindowsCredentialBackend
        return WindowsCredentialBackend()
    if os.name == "posix" and __import__("sys").platform.startswith("linux"):
        from .credential_linux import LinuxSecretServiceBackend
        return LinuxSecretServiceBackend()
    raise PluginCredentialError("secure_store_unsupported", "No approved native credential store is supported on this platform.")
