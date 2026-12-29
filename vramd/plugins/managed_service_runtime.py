"""Shared lifecycle ownership for Installation Manager Service providers.

The host factory resolves a committed Service provider into its package,
runtime, sandbox policy, and ManagedServiceHost. This module owns only the
runtime reference counting: one running process per provider installation,
shared by every active plugin consumer.
"""
from __future__ import annotations

from contextlib import contextmanager
import re
import threading
from typing import Any, Callable, Mapping

from .managed_service import ManagedServiceState


class ManagedServiceRuntimeError(RuntimeError):
    """A managed Service provider could not be activated or released."""


_PROVIDER_INSTALLATION_ID = re.compile(r"^[a-z][a-z0-9_-]{2,127}$")
_PLUGIN_ID = re.compile(r"^[a-z][a-z0-9._-]{1,63}$")
_CONSUMER_ID = re.compile(r"^[a-z][a-z0-9._-]{1,63}/[a-z][a-z0-9._-]{1,63}(?:/[A-Za-z0-9._-]{1,128}/[a-f0-9]{64})?$")


class ManagedServiceRuntime:
    """Start shared Service providers for plugins and stop them after last use."""

    def __init__(
        self,
        *,
        host_factory: Callable[[Mapping[str, Any]], Any],
    ) -> None:
        if not callable(host_factory):
            raise TypeError("host_factory must be callable")
        self._host_factory = host_factory
        self._hosts: dict[str, ManagedServiceHost] = {}
        self._consumer_providers: dict[str, set[str]] = {}
        self._leases: dict[tuple[str, str], int] = {}
        self._lock = threading.RLock()
        self._closed = False

    def start_for_plugin(self, plugin_id: str, providers: list[Mapping[str, Any]]) -> dict[str, str]:
        """Compatibility wrapper for whole-plugin consumers."""
        if not isinstance(plugin_id, str) or not _PLUGIN_ID.fullmatch(plugin_id):
            raise ManagedServiceRuntimeError("Plugin identity is invalid.")
        return self._start_for_consumer(plugin_id, providers)

    def start_for_consumer(self, consumer_id: str, providers: list[Mapping[str, Any]]) -> dict[str, str]:
        """Start providers for one Integration component, independently of its Tool host."""
        if not isinstance(consumer_id, str) or not _CONSUMER_ID.fullmatch(consumer_id):
            raise ManagedServiceRuntimeError("Integration consumer identity is invalid.")
        return self._start_for_consumer(consumer_id, providers)

    def _start_for_consumer(self, consumer_id: str, providers: list[Mapping[str, Any]]) -> dict[str, str]:
        """Start all required providers, retaining shared instances by reference."""
        if not isinstance(providers, list):
            raise ManagedServiceRuntimeError("Service provider list is invalid.")
        normalized: dict[str, Mapping[str, Any]] = {}
        for provider in providers:
            if not isinstance(provider, Mapping):
                raise ManagedServiceRuntimeError("Service provider record is invalid.")
            installation_id = provider.get("installation_id")
            if (
                not isinstance(installation_id, str)
                or not _PROVIDER_INSTALLATION_ID.fullmatch(installation_id)
                or provider.get("kind") != "service"
                or provider.get("lifecycle_state") != "installed"
                or provider.get("verification_status") != "verified"
            ):
                raise ManagedServiceRuntimeError("Only verified, installed Service providers can be started.")
            if installation_id in normalized:
                raise ManagedServiceRuntimeError("Service provider list contains duplicate installations.")
            normalized[installation_id] = provider

        with self._lock:
            if self._closed:
                raise ManagedServiceRuntimeError("Managed Service runtime is closed.")
            previous = set(self._consumer_providers.get(consumer_id, set()))
            requested = set(normalized)
            started_now: list[str] = []
            endpoints: dict[str, str] = {}
            try:
                for installation_id in sorted(requested):
                    host = self._hosts.get(installation_id)
                    if host is None:
                        host = self._host_factory(normalized[installation_id])
                        if any(not callable(getattr(host, name, None)) for name in ("start", "stop")) or not hasattr(host, "state") or not hasattr(host, "endpoint"):
                            raise ManagedServiceRuntimeError("Service host factory returned an invalid host.")
                        self._hosts[installation_id] = host
                    state = host.state
                    if state != ManagedServiceState.RUNNING:
                        endpoint = host.start()
                        started_now.append(installation_id)
                    else:
                        endpoint = host.endpoint
                    if not isinstance(endpoint, str) or not endpoint:
                        raise ManagedServiceRuntimeError("Running Service did not publish an endpoint.")
                    endpoints[installation_id] = endpoint
            except Exception as exc:
                for installation_id in reversed(started_now):
                    try:
                        self._hosts[installation_id].stop()
                    except Exception:
                        pass
                if isinstance(exc, ManagedServiceRuntimeError):
                    raise
                raise ManagedServiceRuntimeError(f"Required Service provider could not start: {exc}") from exc

            self._consumer_providers[consumer_id] = requested
            for installation_id in sorted(previous - requested):
                self._stop_if_unused(installation_id)
            return endpoints

    def stop_for_plugin(self, plugin_id: str) -> None:
        """Compatibility wrapper for whole-plugin consumers."""
        if not isinstance(plugin_id, str) or not _PLUGIN_ID.fullmatch(plugin_id):
            raise ManagedServiceRuntimeError("Plugin identity is invalid.")
        self._stop_for_consumer(plugin_id)

    def stop_for_consumer(self, consumer_id: str) -> None:
        """Release one Integration component's Service references."""
        if not isinstance(consumer_id, str) or not _CONSUMER_ID.fullmatch(consumer_id):
            raise ManagedServiceRuntimeError("Integration consumer identity is invalid.")
        self._stop_for_consumer(consumer_id)

    def _stop_for_consumer(self, consumer_id: str) -> None:
        with self._lock:
            released = self._consumer_providers.pop(consumer_id, set())
            errors: list[str] = []
            for installation_id in sorted(released):
                try:
                    self._stop_if_unused(installation_id)
                except Exception as exc:
                    errors.append(f"{installation_id}: {exc}")
            if errors:
                raise ManagedServiceRuntimeError("; ".join(errors))

    @contextmanager
    def lease(self, plugin_id: str, installation_id: str):
        """Compatibility wrapper for whole-plugin consumer leases."""
        with self.lease_for_consumer(plugin_id, installation_id) as endpoint:
            yield endpoint

    @contextmanager
    def lease_for_consumer(self, consumer_id: str, installation_id: str):
        """Hold a running shared Service during one Integration operation."""
        if not isinstance(consumer_id, str) or not (
            _PLUGIN_ID.fullmatch(consumer_id) or _CONSUMER_ID.fullmatch(consumer_id)
        ):
            raise ManagedServiceRuntimeError("Service consumer identity is invalid.")
        if not isinstance(installation_id, str) or not _PROVIDER_INSTALLATION_ID.fullmatch(installation_id):
            raise ManagedServiceRuntimeError("Service provider installation identity is invalid.")
        with self._lock:
            if installation_id not in self._consumer_providers.get(consumer_id, set()):
                raise ManagedServiceRuntimeError("Consumer has no committed runtime reference to this Service.")
            host = self._hosts.get(installation_id)
            if host is None or host.state != ManagedServiceState.RUNNING or not host.endpoint:
                raise ManagedServiceRuntimeError("Required Service provider is not running.")
            lease_key = (installation_id, consumer_id)
            self._leases[lease_key] = self._leases.get(lease_key, 0) + 1
            endpoint = host.endpoint
        try:
            yield endpoint
        finally:
            with self._lock:
                remaining = self._leases.get(lease_key, 0) - 1
                if remaining > 0:
                    self._leases[lease_key] = remaining
                else:
                    self._leases.pop(lease_key, None)
                    self._stop_if_unused(installation_id)

    def active_references(self) -> list[dict[str, str | None]]:
        """Return active-use leases in the shape consumed by removal previews."""
        with self._lock:
            references: list[dict[str, str | None]] = []
            for (installation_id, consumer_id), count in sorted(self._leases.items()):
                for index in range(count):
                    references.append({
                        "reference_id": f"integration:{consumer_id}:lease:{index}",
                        "provider_installation_id": installation_id,
                        "resource_id": None,
                    })
            return references

    def endpoint(self, installation_id: str) -> str | None:
        """Return a live provider endpoint, if its shared host is running."""
        with self._lock:
            host = self._hosts.get(installation_id)
            if host is None or host.state != ManagedServiceState.RUNNING:
                return None
            return host.endpoint

    def stop_all(self) -> None:
        """Stop all owned Service processes during application shutdown."""
        with self._lock:
            errors: list[str] = []
            for installation_id, host in list(self._hosts.items()):
                try:
                    host.stop()
                except Exception as exc:
                    errors.append(f"{installation_id}: {exc}")
            self._consumer_providers.clear()
            self._leases.clear()
            if errors:
                raise ManagedServiceRuntimeError("; ".join(errors))

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self.stop_all()

    def _stop_if_unused(self, installation_id: str) -> None:
        if any(
            provider_id == installation_id and count > 0
            for (provider_id, _consumer_id), count in self._leases.items()
        ):
            return
        if any(installation_id in providers for providers in self._consumer_providers.values()):
            return
        host = self._hosts.get(installation_id)
        if host is not None:
            host.stop()
            self._hosts.pop(installation_id, None)


__all__ = ["ManagedServiceRuntime", "ManagedServiceRuntimeError"]
