from __future__ import annotations

import pytest

from vramd.plugins.credentials import (
    CredentialReference,
    CredentialStatus,
    PluginCredentialError,
    PluginCredentialStore,
)
from vramd.plugins.registry import PluginRegistry


class FakeCredentialBackend:
    provider = "test-secure-store"

    def __init__(self):
        self.items = {}
        self.available = True
        self.state = "available"
        self.fail_message = None

    def status(self):
        return CredentialStatus(
            self.available,
            self.provider if self.available else None,
            self.state,
            "Secure store available." if self.available else "Secure store unavailable.",
        )

    def store(self, plugin_id, reference, label, secret):
        if self.fail_message:
            raise RuntimeError(self.fail_message)
        self.items[(plugin_id, reference)] = (label, bytes(secret))

    def retrieve(self, plugin_id, reference):
        try:
            return self.items[(plugin_id, reference)][1]
        except KeyError as exc:
            raise PluginCredentialError("credential_not_found", "Credential reference was not found.") from exc

    def delete(self, plugin_id, reference):
        return self.items.pop((plugin_id, reference), None) is not None

    def delete_plugin(self, plugin_id):
        owned = [key for key in self.items if key[0] == plugin_id]
        for key in owned:
            del self.items[key]
        return len(owned)


def make_store(tmp_path):
    registry = PluginRegistry(tmp_path / "registry" / "installed_plugins.json")
    registry.register_installation("sample", "1.0.0")
    registry.register_installation("other", "1.0.0")
    backend = FakeCredentialBackend()
    return PluginCredentialStore(registry, backend), registry, backend


def test_store_returns_opaque_reference_and_secret_is_not_in_result(tmp_path):
    store, _, backend = make_store(tmp_path)
    result = store.store_secret("sample", "API token", "top-secret-value")
    assert isinstance(result, CredentialReference)
    assert result.reference.startswith("bvr1_")
    assert "top-secret-value" not in repr(result)
    assert backend.items[("sample", result.reference)] == ("API token", b"top-secret-value")


def test_retrieve_and_replace_keep_same_reference(tmp_path):
    store, _, backend = make_store(tmp_path)
    reference = store.store_secret("sample", "API token", "first")
    assert store.retrieve_secret("sample", reference.reference) == b"first"
    replaced = store.replace_secret("sample", reference.reference, "API token", "second")
    assert replaced.reference == reference.reference
    assert store.retrieve_secret("sample", reference.reference) == b"second"
    with pytest.raises(PluginCredentialError) as missing:
        store.replace_secret("sample", "bvr1_" + "A" * 32, "missing", "value")
    assert missing.value.code == "credential_not_found"


def test_references_are_plugin_scoped(tmp_path):
    store, _, backend = make_store(tmp_path)
    reference = store.store_secret("sample", "Token", "private")
    with pytest.raises(PluginCredentialError) as error:
        store.retrieve_secret("other", reference.reference)
    assert error.value.code == "credential_not_found"
    assert ("sample", reference.reference) in backend.items


def test_delete_removes_only_owned_reference(tmp_path):
    store, _, backend = make_store(tmp_path)
    reference = store.store_secret("sample", "Token", "private")
    assert store.delete_secret("sample", reference.reference) is True
    assert store.delete_secret("sample", reference.reference) is False
    assert not backend.items


def test_unregistered_plugin_cannot_access_credentials(tmp_path):
    store, registry, backend = make_store(tmp_path)
    reference = store.store_secret("sample", "Token", "private")
    registry.unregister_installation("sample")
    with pytest.raises(PluginCredentialError) as error:
        store.retrieve_secret("sample", reference.reference)
    assert error.value.code == "not_registered"
    assert backend.items


def test_locked_or_unavailable_store_fails_closed(tmp_path):
    store, _, backend = make_store(tmp_path)
    backend.available = False
    backend.state = "locked"
    with pytest.raises(PluginCredentialError) as error:
        store.store_secret("sample", "Token", "private")
    assert error.value.code == "secure_store_locked"
    assert not backend.items


def test_backend_exception_is_sanitized(tmp_path):
    store, _, backend = make_store(tmp_path)
    backend.fail_message = "private-secret-should-not-leak"
    with pytest.raises(PluginCredentialError) as error:
        store.store_secret("sample", "Token", "private-secret-should-not-leak")
    assert error.value.code == "secure_store_operation_failed"
    assert "private-secret-should-not-leak" not in str(error.value)
    assert "private-secret-should-not-leak" not in repr(error.value)
    assert error.value.__cause__ is None


@pytest.mark.parametrize("secret", ["", b"", "x" * 2501, object()])
def test_invalid_secret_values_are_rejected(tmp_path, secret):
    store, _, backend = make_store(tmp_path)
    with pytest.raises(PluginCredentialError) as error:
        store.store_secret("sample", "Token", secret)
    assert error.value.code == "invalid_secret"
    assert not backend.items


@pytest.mark.parametrize("reference", ["", "../outside", "bvr1_short", "bvr1_" + "A" * 33])
def test_invalid_references_are_rejected(tmp_path, reference):
    store, _, _ = make_store(tmp_path)
    with pytest.raises(PluginCredentialError) as error:
        store.retrieve_secret("sample", reference)
    assert error.value.code == "invalid_reference"


def test_invalid_labels_are_rejected(tmp_path):
    store, _, backend = make_store(tmp_path)
    with pytest.raises(PluginCredentialError) as error:
        store.store_secret("sample", "bad\nlabel", "value")
    assert error.value.code == "invalid_label"
    assert not backend.items


def test_secret_store_status_is_exposed_without_secret_data(tmp_path):
    store, _, _ = make_store(tmp_path)
    status = store.status()
    assert status.available is True
    assert status.provider == "test-secure-store"
    assert "secret" not in repr(status).lower()


def test_delete_plugin_credentials_removes_only_target_plugin_items_after_unregistration(tmp_path):
    store, registry, backend = make_store(tmp_path)
    sample_a = store.store_secret("sample", "A", "secret-a")
    sample_b = store.store_secret("sample", "B", "secret-b")
    other = store.store_secret("other", "Other", "other-secret")
    registry.unregister_installation("sample")

    assert store._delete_plugin_credentials_after_uninstall("sample") == 2
    assert backend.items == {("other", other.reference): ("Other", b"other-secret")}
    assert store._delete_plugin_credentials_after_uninstall("sample") == 0
