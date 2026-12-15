"""Linux Secret Service adapter (GNOME Keyring / compatible KWallet)."""
from __future__ import annotations

from .credentials import CredentialStatus, PluginCredentialError

_SERVICE = "org.bettervramd.plugins"

class LinuxSecretServiceBackend:
    provider = "secret-service"

    def _connection(self):
        try:
            import secretstorage
        except ImportError:
            raise PluginCredentialError(
                "secure_store_dependency_missing",
                "Linux credential support requires the optional Secret Service dependency.",
            ) from None
        try:
            connection = secretstorage.dbus_init()
            secretstorage.check_service_availability(connection)
            return secretstorage, connection
        except Exception:
            raise PluginCredentialError(
                "secure_store_unavailable",
                "No available Secret Service provider was found.",
            ) from None

    def status(self) -> CredentialStatus:
        try:
            secretstorage, connection = self._connection()
            try:
                collection = secretstorage.get_default_collection(connection)
                if collection.is_locked():
                    return CredentialStatus(False, self.provider, "locked", "The Secret Service collection is locked.")
                return CredentialStatus(True, self.provider, "available", "Native Secret Service is available.")
            finally:
                close = getattr(connection, "close", None)
                if close:
                    close()
        except PluginCredentialError:
            raise
        except Exception:
            raise PluginCredentialError("secure_store_unavailable", "Native Secret Service is unavailable.") from None

    @staticmethod
    def _attributes(plugin_id: str, reference: str) -> dict[str, str]:
        return {
            "application": _SERVICE,
            "plugin_id": plugin_id,
            "credential_ref": reference,
        }

    def store(self, plugin_id: str, reference: str, label: str, secret: bytes) -> None:
        secretstorage, connection = self._connection()
        try:
            collection = secretstorage.get_default_collection(connection)
            if collection.is_locked():
                raise PluginCredentialError("secure_store_locked", "The Secret Service collection is locked.")
            collection.create_item(
                f"betterVRAMd: {plugin_id}: {label}",
                self._attributes(plugin_id, reference),
                secret,
                replace=False,
            )
        finally:
            close = getattr(connection, "close", None)
            if close:
                close()

    def retrieve(self, plugin_id: str, reference: str) -> bytes:
        secretstorage, connection = self._connection()
        try:
            collection = secretstorage.get_default_collection(connection)
            if collection.is_locked():
                raise PluginCredentialError("secure_store_locked", "The Secret Service collection is locked.")
            items = collection.search_items(self._attributes(plugin_id, reference))
            if len(items) != 1:
                raise PluginCredentialError("credential_not_found", "Credential reference was not found.")
            return items[0].get_secret()
        finally:
            close = getattr(connection, "close", None)
            if close:
                close()

    def delete_plugin(self, plugin_id: str) -> int:
        secretstorage, connection = self._connection()
        try:
            collection = secretstorage.get_default_collection(connection)
            if collection.is_locked():
                raise PluginCredentialError("secure_store_locked", "The Secret Service collection is locked.")
            items = collection.search_items({"application": _SERVICE, "plugin_id": plugin_id})
            deleted = 0
            for item in items:
                attributes = item.get_attributes()
                if attributes.get("application") == _SERVICE and attributes.get("plugin_id") == plugin_id:
                    item.delete()
                    deleted += 1
            return deleted
        finally:
            close = getattr(connection, "close", None)
            if close:
                close()

    def delete(self, plugin_id: str, reference: str) -> bool:
        secretstorage, connection = self._connection()
        try:
            collection = secretstorage.get_default_collection(connection)
            if collection.is_locked():
                raise PluginCredentialError("secure_store_locked", "The Secret Service collection is locked.")
            items = collection.search_items(self._attributes(plugin_id, reference))
            if not items:
                return False
            if len(items) != 1:
                raise PluginCredentialError("credential_reference_ambiguous", "Credential reference is ambiguous.")
            items[0].delete()
            return True
        finally:
            close = getattr(connection, "close", None)
            if close:
                close()
