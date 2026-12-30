"""Toolbox CLI commands.

Read-only inventory commands use the same persistent stores and validated
installation discovery as the WebUI. Mutating commands delegate to the active
application API; the CLI never creates a second runtime owner.
"""
from __future__ import annotations

import argparse
import base64
import http.client
from dataclasses import asdict, is_dataclass
import json
import sys
from pathlib import Path
import urllib.error
import urllib.request
from urllib.parse import quote

from vramd.core.config import load_config
from vramd.plugins.components import ComponentRef, resolve_components
from vramd.plugins.configuration import PluginConfigStore
from vramd.plugins.discovery import discover_installed_plugins
from vramd.plugins.installation import default_plugin_root
from vramd.plugins.integration_config import IntegrationConfigStore
from vramd.plugins.registry import PluginRegistry
from vramd.plugins.sandbox_policy_store import SandboxPolicyStore
from vramd.plugins.tool_availability import ToolAvailabilityStore
from vramd.plugins.tool_summary_preferences import ToolSummaryPreferenceStore
from vramd.plugins.package import inspect_package
from vramd.plugins.package_builder import build_package


class ToolboxRuntimeStatusUnavailable(RuntimeError):
    """The active application API cannot provide authoritative runtime state."""


class ToolboxAPIClient:
    """Invoke application-owned Toolbox operations through the active API."""

    MAX_PACKAGE_BYTES = 16 * 1024 * 1024

    def __init__(self, config) -> None:
        self.config = config

    def _request_headers(self, accept: str) -> dict[str, str]:
        headers = {
            "Accept": accept,
            "Content-Type": "application/json",
        }
        if bool(getattr(self.config, "api_authentication", False)):
            token_path = getattr(self.config, "api_api_key_file", None)
            if token_path is None:
                raise ToolboxRuntimeStatusUnavailable(
                    "API authentication is enabled but no API key file is configured"
                )
            try:
                token = Path(token_path).expanduser().read_text(encoding="utf-8").strip()
            except OSError as exc:
                raise ToolboxRuntimeStatusUnavailable(
                    "the configured API key file could not be read"
                ) from exc
            if not token:
                raise ToolboxRuntimeStatusUnavailable(
                    "the configured API key file is empty"
                )
            headers["Authorization"] = f"Bearer {token}"
        return headers

    def install_package(
        self,
        package_path: Path,
        *,
        progress_callback=None,
    ) -> dict:
        if not bool(getattr(self.config, "api_enabled", False)):
            raise ToolboxRuntimeStatusUnavailable(
                "the HTTP API is disabled in application configuration"
            )
        payload = json.dumps(
            self._package_payload(package_path), separators=(",", ":")
        ).encode("utf-8")

        url = self._api_url("/v1/plugins/install/stream")
        request = urllib.request.Request(
            url,
            data=payload,
            headers=self._request_headers("text/event-stream"),
            method="POST",
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            response = opener.open(request, timeout=120.0)
        except urllib.error.HTTPError as exc:
            detail = self._read_api_error(exc)
            raise ToolboxRuntimeStatusUnavailable(detail) from exc
        except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError) as exc:
            raise ToolboxRuntimeStatusUnavailable(
                "the configured API endpoint could not complete the installation request"
            ) from exc

        try:
            content_type = response.headers.get("Content-Type", "")
            if not content_type.lower().startswith("text/event-stream"):
                raise ToolboxRuntimeStatusUnavailable(
                    "the API did not return an installation progress stream"
                )
            event_name = None
            data_lines: list[str] = []
            while True:
                raw_line = response.readline()
                if not raw_line:
                    break
                try:
                    line = raw_line.decode("utf-8").rstrip("\r\n")
                except UnicodeDecodeError as exc:
                    raise ToolboxRuntimeStatusUnavailable(
                        "the installation stream contained invalid UTF-8"
                    ) from exc
                if not line:
                    if event_name is not None:
                        event_data = self._decode_install_event(event_name, data_lines)
                        if event_name == "progress":
                            message = event_data.get("message")
                            if isinstance(message, str) and progress_callback is not None:
                                progress_callback(message)
                        elif event_name == "error":
                            message = event_data.get("message")
                            raise ToolboxRuntimeStatusUnavailable(
                                message if isinstance(message, str) and message
                                else "Plugin installation failed."
                            )
                        elif event_name == "complete":
                            result = event_data.get("data")
                            if not isinstance(result, dict):
                                raise ToolboxRuntimeStatusUnavailable(
                                    "The installation stream completed without a valid result."
                                )
                            return result
                    event_name = None
                    data_lines = []
                    continue
                if line.startswith(":"):
                    continue
                field, separator, value = line.partition(":")
                if not separator:
                    value = ""
                elif value.startswith(" "):
                    value = value[1:]
                if field == "event":
                    event_name = value
                elif field == "data":
                    data_lines.append(value)

            raise ToolboxRuntimeStatusUnavailable(
                "The installation stream ended before completion was confirmed."
            )
        finally:
            response.close()

    def update_package(self, plugin_id: str, package_path: Path) -> dict:
        payload = self._package_payload(package_path)
        return self._request_json(
            "PUT",
            f"/v1/plugins/{quote(plugin_id, safe='')}/package",
            payload,
        )

    def uninstall_package(self, plugin_id: str, *, data_policy: str = "retain") -> dict:
        if data_policy not in {"retain", "delete"}:
            raise ValueError("Uninstall data policy must be 'retain' or 'delete'.")
        return self._request_json(
            "DELETE",
            f"/v1/plugins/{quote(plugin_id, safe='')}",
            {"data_policy": data_policy},
        )

    def _package_payload(self, package_path: Path) -> dict:
        try:
            package_size = package_path.stat().st_size
        except OSError as exc:
            raise ValueError(f"Unable to read package file '{package_path}': {exc}") from exc
        if package_size < 1:
            raise ValueError("Plugin package file is empty.")
        if package_size > self.MAX_PACKAGE_BYTES:
            raise ValueError("Plugin package exceeds the API's 16 MiB upload limit.")
        try:
            package_bytes = package_path.read_bytes()
        except OSError as exc:
            raise ValueError(f"Unable to read package file '{package_path}': {exc}") from exc
        if len(package_bytes) != package_size:
            raise ValueError("Plugin package changed while it was being read.")
        payload = {
            "package_base64": base64.b64encode(package_bytes).decode("ascii")
        }
        encoded = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        if len(encoded) > 24 * 1024 * 1024:
            raise ValueError("Encoded plugin package exceeds the API request-body limit.")
        return payload

    def _request_json(self, method: str, path: str, payload: dict) -> dict:
        if not bool(getattr(self.config, "api_enabled", False)):
            raise ToolboxRuntimeStatusUnavailable(
                "the HTTP API is disabled in application configuration"
            )
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        request = urllib.request.Request(
            self._api_url(path),
            data=body,
            headers=self._request_headers("application/json"),
            method=method,
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            response = opener.open(request, timeout=120.0)
        except urllib.error.HTTPError as exc:
            detail = self._read_api_error(exc)
            raise ToolboxRuntimeStatusUnavailable(detail) from exc
        except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError) as exc:
            raise ToolboxRuntimeStatusUnavailable(
                "the configured API endpoint could not complete the Toolbox operation"
            ) from exc
        try:
            try:
                result = json.loads(response.read().decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ToolboxRuntimeStatusUnavailable(
                    "The API returned an invalid JSON response."
                ) from exc
            data = result.get("data") if isinstance(result, dict) else None
            if not isinstance(data, dict):
                raise ToolboxRuntimeStatusUnavailable(
                    "The API response did not contain a valid operation result."
                )
            return data
        finally:
            response.close()

    def _api_url(self, path: str) -> str:
        host = str(getattr(self.config, "api_host", "127.0.0.1") or "127.0.0.1")
        if host in {"0.0.0.0", ""}:
            host = "127.0.0.1"
        elif host == "::":
            host = "::1"
        authority = f"[{host}]" if ":" in host and not host.startswith("[") else host
        port = int(getattr(self.config, "api_port", 8765))
        return f"http://{authority}:{port}{path}"

    @staticmethod
    def _decode_install_event(event_name: str, data_lines: list[str]) -> dict:
        if not data_lines:
            raise ToolboxRuntimeStatusUnavailable(
                f"The installation stream's {event_name} event had no data."
            )
        try:
            data = json.loads("\n".join(data_lines))
        except json.JSONDecodeError as exc:
            raise ToolboxRuntimeStatusUnavailable(
                "The installation stream contained invalid event data."
            ) from exc
        if not isinstance(data, dict):
            raise ToolboxRuntimeStatusUnavailable(
                "The installation stream contained an invalid event."
            )
        return data

    @staticmethod
    def _read_api_error(response) -> str:
        try:
            payload = json.loads(response.read().decode("utf-8"))
            error = payload.get("error", {}) if isinstance(payload, dict) else {}
            message = error.get("message") if isinstance(error, dict) else None
            if isinstance(message, str) and message:
                return message
        except (UnicodeDecodeError, json.JSONDecodeError, OSError):
            pass
        return f"The API rejected the Toolbox operation (HTTP {response.code})."


class ToolboxRuntimeStatusClient:
    """Read live state from the already-running application API.

    This client never creates an API, Manager, or runtime service. The API
    process remains the sole owner of Plugin, Integration, and Service hosts.
    """

    def __init__(self, config) -> None:
        self.config = config

    def get(self, path: str):
        if not bool(getattr(self.config, "api_enabled", False)):
            raise ToolboxRuntimeStatusUnavailable(
                "the HTTP API is disabled in application configuration"
            )

        host = str(getattr(self.config, "api_host", "127.0.0.1") or "127.0.0.1")
        if host in {"0.0.0.0", ""}:
            host = "127.0.0.1"
        elif host == "::":
            host = "::1"
        authority = f"[{host}]" if ":" in host and not host.startswith("[") else host
        port = int(getattr(self.config, "api_port", 8765))
        url = f"http://{authority}:{port}{path}"

        headers = {"Accept": "application/json"}
        if bool(getattr(self.config, "api_authentication", False)):
            token_path = getattr(self.config, "api_api_key_file", None)
            if token_path is None:
                raise ToolboxRuntimeStatusUnavailable(
                    "API authentication is enabled but no API key file is configured"
                )
            try:
                token = Path(token_path).expanduser().read_text(encoding="utf-8").strip()
            except OSError as exc:
                raise ToolboxRuntimeStatusUnavailable(
                    "the configured API key file could not be read"
                ) from exc
            if not token:
                raise ToolboxRuntimeStatusUnavailable(
                    "the configured API key file is empty"
                )
            headers["Authorization"] = f"Bearer {token}"

        request = urllib.request.Request(url, headers=headers, method="GET")
        try:
            # This is a local application control-plane query. Do not route the
            # configured API token through environment-configured HTTP proxies.
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(request, timeout=1.5) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code == 401:
                reason = "API authentication failed"
            elif exc.code == 503:
                reason = "the API is shutting down"
            else:
                reason = f"the API returned HTTP {exc.code}"
            raise ToolboxRuntimeStatusUnavailable(reason) from exc
        except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError) as exc:
            raise ToolboxRuntimeStatusUnavailable(
                "the configured API endpoint is not reachable"
            ) from exc
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ToolboxRuntimeStatusUnavailable(
                "the API returned an invalid response"
            ) from exc

        if not isinstance(payload, dict) or "data" not in payload:
            raise ToolboxRuntimeStatusUnavailable(
                "the API response did not contain a data payload"
            )
        return payload["data"]


def _require_package_runtime_preflight(config, plugin_id: str, operation: str) -> dict:
    """Match the WebUI's runtime-state gates before package mutation.

    The API remains authoritative and performs its own mutation guards. This
    read-only check prevents the CLI from offering operations the WebUI would
    currently disable, and fails closed if the live state cannot be established.
    """
    client = ToolboxRuntimeStatusClient(config)
    installed_payload = client.get("/v1/plugins")
    installed_rows = installed_payload.get("data") if isinstance(installed_payload, dict) else None
    if not isinstance(installed_rows, list):
        raise ToolboxRuntimeStatusUnavailable(
            "the API did not return a valid installed-package inventory"
        )
    installed = next(
        (row for row in installed_rows
         if isinstance(row, dict) and row.get("id") == plugin_id),
        None,
    )
    if installed is None or installed.get("status") != "installed":
        raise ToolboxRuntimeStatusUnavailable(
            f"Plugin {plugin_id} is not currently available as an installed package"
        )

    runtime_payload = client.get("/v1/plugins/runtime")
    runtime_plugins = (
        runtime_payload.get("plugins") if isinstance(runtime_payload, dict) else None
    )
    if not isinstance(runtime_plugins, dict):
        raise ToolboxRuntimeStatusUnavailable(
            "the API did not return a valid package runtime snapshot"
        )
    runtime = runtime_plugins.get(plugin_id)
    if runtime is None:
        manifest = installed.get("manifest")
        # The WebUI defaults packages with their own package-level runtime to
        # stopped when no host has been created yet. Component-only packages
        # must have an entry in the combined snapshot because their state is
        # derived from their Integration/Service processes.
        if isinstance(manifest, dict) and isinstance(manifest.get("runtime"), dict):
            runtime = {"state": "stopped", "cleanup_pending": False}
        else:
            raise ToolboxRuntimeStatusUnavailable(
                f"the API could not determine the live runtime state for Plugin {plugin_id}"
            )
    if not isinstance(runtime, dict):
        raise ToolboxRuntimeStatusUnavailable(
            f"the API returned an invalid runtime state for Plugin {plugin_id}"
        )
    state = runtime.get("state")
    if state not in {"stopped", "running", "starting", "stopping", "failed"}:
        raise ToolboxRuntimeStatusUnavailable(
            f"the API returned an unknown runtime state for Plugin {plugin_id}"
        )
    if runtime.get("cleanup_pending"):
        raise ToolboxRuntimeStatusUnavailable(
            f"Cannot {operation} {plugin_id}: runtime cleanup is pending. Resolve the pending cleanup first."
        )
    if operation == "update" and state in {"starting", "stopping"}:
        raise ToolboxRuntimeStatusUnavailable(
            f"Cannot update {plugin_id}: its runtime is {state}. Wait until the transition finishes."
        )
    if operation == "uninstall" and state != "stopped":
        raise ToolboxRuntimeStatusUnavailable(
            f"Cannot uninstall {plugin_id}: its runtime is {state}. Stop it first."
        )
    return runtime


class ToolboxReadOnlyService:
    """Read Toolbox inventory and preferences without owning runtime processes."""

    def __init__(self) -> None:
        config = load_config()
        self.runtime_status_client = ToolboxRuntimeStatusClient(config)
        self.registry = PluginRegistry()
        self.plugin_root = default_plugin_root()
        self.discovery = discover_installed_plugins(self.registry, self.plugin_root)
        self.integration_store = IntegrationConfigStore()
        self.plugin_config_store = PluginConfigStore(registry=self.registry)
        plugin_data_root = Path(config.plugin_data_directory).expanduser()
        self.availability_store = ToolAvailabilityStore(
            plugin_data_root / "tool-availability.sqlite3"
        )
        self.summary_store = ToolSummaryPreferenceStore(
            plugin_data_root / "tool-summary-preferences.sqlite3"
        )
        self.sandbox_store = SandboxPolicyStore()
        enabled = [
            ComponentRef(plugin.entry.plugin_id, component["id"])
            for plugin in self.discovery.plugins
            if plugin.status == "installed" and isinstance(plugin.manifest, dict)
            for component in plugin.manifest.get("components", [])
            if isinstance(component, dict) and isinstance(component.get("id"), str)
        ]
        # The catalog is used for static dependency/schema inspection only.
        # Service runtime health is intentionally not fabricated in a separate
        # CLI process, so live readiness is reported as unknown.
        self.component_catalog = resolve_components(
            self.discovery,
            enabled_components=enabled,
        )

    def live_data(self, path: str):
        try:
            return self.runtime_status_client.get(path), None
        except ToolboxRuntimeStatusUnavailable as exc:
            return None, str(exc)

    def live_component_statuses(self):
        data, error = self.live_data("/v1/plugins/components")
        if not isinstance(data, list):
            return {}, error or "the API returned an invalid component inventory"
        return {
            (item.get("plugin_id"), item.get("component_id")): item
            for item in data if isinstance(item, dict)
        }, None

    def plugin(self, plugin_id: str):
        return next(
            (item for item in self.discovery.plugins if item.entry.plugin_id == plugin_id),
            None,
        )

    def components(self, plugin_id: str | None = None):
        return tuple(
            item for item in self.component_catalog.components
            if plugin_id is None or item.ref.plugin_id == plugin_id
        )

    def integration_records(
        self,
        plugin_id: str | None = None,
        component_id: str | None = None,
    ):
        if (plugin_id is None) != (component_id is None):
            raise ValueError("Specify both --plugin and --component, or neither.")
        components = [
            item for item in self.component_catalog.components
            if item.component_type == "integration"
            and (plugin_id is None or (
                item.ref.plugin_id == plugin_id and item.ref.component_id == component_id
            ))
        ]
        records = []
        for component in components:
            for record in self.integration_store.list_instances_for_component(
                self.component_catalog, component.ref, require_ready=False
            ):
                records.append((component, record))
        return records

    def integration_record(self, reference: str):
        parts = reference.split("/")
        if len(parts) != 3 or not all(parts):
            raise ValueError("Integration reference must be PLUGIN/COMPONENT/INSTANCE.")
        plugin_id, component_id, instance_id = parts
        matches = [
            (component, record)
            for component, record in self.integration_records(plugin_id, component_id)
            if record.instance.ref.instance_id == instance_id
        ]
        if not matches:
            raise ValueError(f"Integration instance '{reference}' was not found.")
        return matches[0]

    def tool_settings(self):
        result = []
        for plugin in self.discovery.plugins:
            if plugin.status != "installed" or not isinstance(plugin.manifest, dict):
                continue
            for component in plugin.manifest.get("components", []):
                if not isinstance(component, dict) or component.get("type") != "tool":
                    continue
                component_id = component.get("id")
                if not isinstance(component_id, str):
                    continue
                installation_id = plugin.entry.installed_at
                override = self.summary_store.get_override(plugin.entry.plugin_id, component_id)
                plugin_config = self.plugin_config_store.get_config(plugin.entry.plugin_id)
                auto_start_tools = plugin_config.get("bettervramd_auto_start_tools", {})
                auto_start = (
                    isinstance(auto_start_tools, dict)
                    and auto_start_tools.get(component_id) is True
                )
                result.append({
                    "plugin_id": plugin.entry.plugin_id,
                    "plugin_name": plugin.manifest.get("plugin", {}).get("name", plugin.entry.plugin_id),
                    "component_id": component_id,
                    "name": component.get("name", component_id),
                    "global_enabled": self.availability_store.get_global(
                        plugin.entry.plugin_id, component_id, installation_id
                    ),
                    "auto_start": auto_start,
                    "any_chat_authorized": self.availability_store.get_any_chat_authorized(
                        plugin.entry.plugin_id, component_id, installation_id
                    ),
                    "summary_default": component.get("summary_enabled", False) is True,
                    "summary_override": override,
                    "summary_effective": (
                        component.get("summary_enabled", False) is True
                        if override is None else override
                    ),
                })
        return result

    def settings(self) -> dict[str, Any]:
        snapshot = self.sandbox_store.snapshot()
        global_defaults = snapshot["global_defaults"]
        if is_dataclass(global_defaults):
            global_defaults = asdict(global_defaults)
        return {
            "auto_start_enabled": self.availability_store.get_auto_start_enabled(),
            "tools": self.tool_settings(),
            "sandbox_global_defaults": global_defaults,
            "sandbox_plugin_overrides": {
                plugin_id: asdict(value) if is_dataclass(value) else value
                for plugin_id, value in snapshot["plugins"].items()
            },
        }


def register_commands(subparsers) -> None:
    toolbox = subparsers.add_parser(
        "toolbox",
        help="Inspect and administer Toolbox packages, Tools, and Integrations.",
        description=(
            "Inspect installed Toolbox packages, component dependencies, Integration "
            "connections, and global settings. Read-only inventory commands never "
            "start Plugin, Integration, or Managed Service runtimes."
        ),
    )
    commands = toolbox.add_subparsers(dest="toolbox_command")

    package = commands.add_parser(
        "package",
        help="Build or inspect a .bvrplugin package.",
        description=(
            "Build a package from a source directory or inspect an existing archive. "
            "Inspection validates the archive, never executes package code, and never extracts files."
        ),
        epilog=(
            "Examples:\n"
            "  vramd toolbox package ./packages/web-search --output ./dist/web-search.bvrplugin\n"
            "  vramd toolbox package build ./packages/web-search --output ./dist/web-search.bvrplugin\n"
            "  vramd toolbox package inspect ./dist/web-search.bvrplugin\n"
            "Integration wheel SHA-256 digests may be omitted from source manifest wheel records; "
            "the builder calculates them from the included wheel files."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    package.add_argument(
        "source",
        metavar="SOURCE_DIR|build|inspect",
        help="Legacy build source directory, or the explicit 'build'/'inspect' action.",
    )
    package.add_argument(
        "package_path", nargs="?", type=Path, metavar="SOURCE_DIR_OR_PACKAGE_FILE",
        help="Source directory for 'build', or archive path for 'inspect'.",
    )
    package.add_argument(
        "--output", "-o", type=Path, metavar="FILE",
        help="Destination .bvrplugin file for package building; its parent directory must exist.",
    )
    package.add_argument("--force", action="store_true", help="Replace an existing output package.")
    package.set_defaults(handler=handle_package, requires_manager=False)

    manage = commands.add_parser("manage", help="Inspect and administer installed packages.")
    manage_commands = manage.add_subparsers(dest="toolbox_manage_command")
    manage_install = manage_commands.add_parser(
        "install", help="Install a .bvrplugin package through the active application API."
    )
    manage_install.add_argument("package_file", type=Path, metavar="PACKAGE_FILE")
    manage_install.set_defaults(handler=handle_manage_install, requires_manager=False)
    manage_update = manage_commands.add_parser(
        "update", help="Update an installed package through the active application API."
    )
    manage_update.add_argument("plugin_id", metavar="PLUGIN")
    manage_update.add_argument("package_file", type=Path, metavar="PACKAGE_FILE")
    manage_update.add_argument("--yes", action="store_true", help="Confirm the update without an interactive prompt.")
    manage_update.set_defaults(handler=handle_manage_update, requires_manager=False)
    manage_uninstall = manage_commands.add_parser(
        "uninstall", help="Uninstall a package through the active application API."
    )
    manage_uninstall.add_argument("plugin_id", metavar="PLUGIN")
    uninstall_data = manage_uninstall.add_mutually_exclusive_group()
    uninstall_data.add_argument(
        "--keep-data", action="store_true",
        help="Retain plugin configuration and credentials (the default).",
    )
    uninstall_data.add_argument(
        "--delete-data", action="store_true",
        help="Delete plugin configuration and credentials. Requires stronger confirmation.",
    )
    manage_uninstall.add_argument(
        "--yes", action="store_true",
        help="Confirm without an interactive prompt; use deliberately, especially with --delete-data.",
    )
    manage_uninstall.set_defaults(handler=handle_manage_uninstall, requires_manager=False)
    manage_list = manage_commands.add_parser("list", help="List installed packages and orphan directories.")
    manage_list.set_defaults(handler=handle_manage_list, requires_manager=False)
    manage_show = manage_commands.add_parser("show", help="Show one installed package.")
    manage_show.add_argument("plugin_id", metavar="PLUGIN")
    manage_show.set_defaults(handler=handle_manage_show, requires_manager=False)
    manage_components = manage_commands.add_parser("components", help="List declared components and dependencies.")
    manage_components.add_argument("plugin_id", nargs="?", metavar="PLUGIN")
    manage_components.set_defaults(handler=handle_manage_components, requires_manager=False)

    integrations = commands.add_parser("integrations", help="Inspect configured Integration connections.")
    integration_commands = integrations.add_subparsers(dest="toolbox_integrations_command")
    integration_list = integration_commands.add_parser("list", help="List configured Integration instances.")
    integration_list.add_argument("--plugin", metavar="PLUGIN")
    integration_list.add_argument("--component", metavar="COMPONENT")
    integration_list.set_defaults(handler=handle_integrations_list, requires_manager=False)
    integration_show = integration_commands.add_parser("show", help="Show one Integration instance's non-secret configuration.")
    integration_show.add_argument("reference", metavar="PLUGIN/COMPONENT/INSTANCE")
    integration_show.set_defaults(handler=handle_integrations_show, requires_manager=False)

    settings = commands.add_parser("settings", help="Inspect global Toolbox settings.")
    settings_commands = settings.add_subparsers(dest="toolbox_settings_command")
    settings_show = settings_commands.add_parser("show", help="Show global settings and per-Tool preferences.")
    settings_show.set_defaults(handler=handle_settings_show, requires_manager=False)


def _service() -> ToolboxReadOnlyService:
    return ToolboxReadOnlyService()


def _plugin_name(plugin) -> str:
    if isinstance(plugin.manifest, dict):
        metadata = plugin.manifest.get("plugin", {})
        if isinstance(metadata, dict) and isinstance(metadata.get("name"), str):
            return metadata["name"]
    return plugin.entry.plugin_id


def handle_package(args: argparse.Namespace) -> int:
    action = args.source
    if action == "inspect":
        if args.package_path is None:
            raise ValueError("Package inspection requires PACKAGE_FILE.")
        if args.output is not None or getattr(args, "force", False):
            raise ValueError("'--output' and '--force' are valid only when building a package.")
        return handle_package_inspect(args.package_path)

    if action == "build":
        if args.package_path is None:
            raise ValueError("Package building requires SOURCE_DIR after 'build'.")
        source = args.package_path
    else:
        if args.package_path is not None:
            raise ValueError(
                "Unexpected second path. Use 'package inspect PACKAGE_FILE' or "
                "'package build SOURCE_DIR'."
            )
        source = Path(action)

    if args.output is None:
        raise ValueError("Package building requires --output FILE.")
    result = build_package(
        source,
        args.output,
        overwrite=getattr(args, "force", False),
    )
    print(
        f"Built {result.path}\n"
        f"  Plugin: {result.plugin_id}\n"
        f"  Version: {result.version}\n"
        f"  Files: {result.file_count}\n"
        f"  Archive: {result.archive_size} bytes"
    )
    return 0


def handle_package_inspect(package_path: Path) -> int:
    inspection = inspect_package(package_path)
    manifest = inspection.manifest
    plugin = manifest.get("plugin", {})
    plugin_id = plugin.get("id", "unknown") if isinstance(plugin, dict) else "unknown"
    plugin_name = plugin.get("name", plugin_id) if isinstance(plugin, dict) else plugin_id
    version = plugin.get("version", "unknown") if isinstance(plugin, dict) else "unknown"

    print(f"Package: {package_path}")
    print(f"Plugin: {plugin_name} ({plugin_id})")
    print(f"Version: {version}")
    print(f"Manifest version: {manifest.get('manifest_version', 'unknown')}")
    components = manifest.get("components", [])
    print("Components:")
    if not isinstance(components, list) or not components:
        print("  None")
    else:
        for component in components:
            if not isinstance(component, dict):
                continue
            component_id = component.get("id", "unknown")
            print(
                f"  {component.get('name', component_id)} "
                f"({component_id}) [{component.get('type', 'unknown')}]"
            )
            dependencies = component.get("dependencies", [])
            if isinstance(dependencies, list) and dependencies:
                for dependency in dependencies:
                    if isinstance(dependency, dict):
                        print(
                            "    depends on "
                            f"{dependency.get('plugin_id', '?')}/{dependency.get('component_id', '?')}"
                        )
            else:
                print("    Depends on: none")
    print(f"Files ({len(inspection.files)}):")
    for item in inspection.files:
        print(f"  {item.path} ({item.size} bytes)")
    print("Inspection: valid; no files extracted and no package code executed.")
    return 0


def handle_manage_install(args: argparse.Namespace) -> int:
    config = load_config()
    client = ToolboxAPIClient(config)

    def report_progress(message: str) -> None:
        if not getattr(args, "quiet", False):
            print(f"Install: {message}", file=sys.stderr, flush=True)

    result = client.install_package(
        args.package_file,
        progress_callback=report_progress,
    )
    plugin_id = result.get("id", "unknown")
    version = result.get("version", "unknown")
    status = result.get("status", "installed")
    print(f"Plugin {plugin_id} v{version}: {status}.")
    if result.get("cleanup_pending"):
        print("Cleanup is pending; check Toolbox operation status.")
    return 0


def _confirm_package_operation(prompt: str, *, expected: str | None = None) -> bool:
    try:
        if not sys.stdin.isatty():
            raise ValueError("This operation requires confirmation; use --yes from a deliberate non-interactive invocation.")
        answer = input(prompt).strip()
    except EOFError:
        return False
    return answer == expected if expected is not None else answer.lower() in {"y", "yes"}


def handle_manage_update(args: argparse.Namespace) -> int:
    if not getattr(args, "yes", False):
        if not _confirm_package_operation(
            f"Update {args.plugin_id} from package {args.package_file}? "
            "The API may stop its runtime during the update. [y/N] "
        ):
            print("Update cancelled.")
            return 1
    config = load_config()
    _require_package_runtime_preflight(config, args.plugin_id, "update")
    result = ToolboxAPIClient(config).update_package(args.plugin_id, args.package_file)
    print(
        f"Plugin {result.get('id', args.plugin_id)} "
        f"v{result.get('version', 'unknown')}: {result.get('status', 'updated')}."
    )
    return 0


def handle_manage_uninstall(args: argparse.Namespace) -> int:
    data_policy = "delete" if args.delete_data else "retain"
    if not getattr(args, "yes", False):
        if data_policy == "delete":
            prompt = (
                f"DELETE configuration and credentials while uninstalling {args.plugin_id}. "
                f"Type the exact Plugin ID to confirm: "
            )
            confirmed = _confirm_package_operation(prompt, expected=args.plugin_id)
        else:
            confirmed = _confirm_package_operation(
                f"Uninstall {args.plugin_id} and keep its configuration and credentials? [y/N] "
            )
        if not confirmed:
            print("Uninstall cancelled.")
            return 1
    config = load_config()
    _require_package_runtime_preflight(config, args.plugin_id, "uninstall")
    result = ToolboxAPIClient(config).uninstall_package(
        args.plugin_id, data_policy=data_policy
    )
    print(
        f"Plugin {result.get('id', args.plugin_id)}: "
        f"{result.get('status', 'removed')}."
    )
    print(f"Data policy: {result.get('data_policy', data_policy)}.")
    if result.get("cleanup_pending"):
        print(
            "Package removal committed, but cleanup is pending"
            + (f" ({result['cleanup_name']})" if result.get("cleanup_name") else "")
            + ". Check the application logs/operation state before reinstalling."
        )
    return 0


def handle_manage_list(_args: argparse.Namespace) -> int:
    service = _service()
    if not service.discovery.plugins:
        print("No registered Toolbox packages.")
    for plugin in service.discovery.plugins:
        print(
            f"{_plugin_name(plugin)} ({plugin.entry.plugin_id}) "
            f"v{plugin.entry.plugin_version} [{plugin.status}]"
        )
        if plugin.error:
            print(f"  Problem: {plugin.error}")
    if service.discovery.orphans:
        print("Unregistered directories:")
        for orphan in service.discovery.orphans:
            print(f"  {orphan.name} [{orphan.status}]")
    runtime, error = service.live_data("/v1/plugins/runtime")
    if isinstance(runtime, dict):
        print("Live runtime state (active application API):")
        plugins = runtime.get("plugins", {})
        if isinstance(plugins, dict) and plugins:
            for plugin_id, state in sorted(plugins.items()):
                label = state.get("state", "unknown") if isinstance(state, dict) else "unknown"
                print(f"  {plugin_id}: {label}")
        else:
            print("  No active Plugin runtimes reported.")
    else:
        print(f"Live runtime state: not queried ({error}).")
    return 0


def handle_manage_show(args: argparse.Namespace) -> int:
    service = _service()
    plugin = service.plugin(args.plugin_id)
    if plugin is None:
        raise ValueError(f"Toolbox package '{args.plugin_id}' was not found.")
    print(f"{_plugin_name(plugin)} ({plugin.entry.plugin_id})")
    print(f"Version: {plugin.entry.plugin_version}")
    print(f"Installed: {plugin.entry.installed_at}")
    print(f"Status: {plugin.status}")
    if plugin.error:
        print(f"Problem: {plugin.error}")
    if isinstance(plugin.manifest, dict):
        for component in plugin.manifest.get("components", []):
            if not isinstance(component, dict):
                continue
            print(
                f"  {component.get('name', component.get('id', 'component'))} "
                f"[{component.get('type', 'unknown')}]"
            )
            for dependency in component.get("dependencies", []):
                if isinstance(dependency, dict):
                    print(
                        "    depends on "
                        f"{dependency.get('plugin_id', '?')}/{dependency.get('component_id', '?')}"
                    )
    runtime, error = service.live_data("/v1/plugins/runtime")
    plugin_runtime = (
        runtime.get("plugins", {}).get(args.plugin_id)
        if isinstance(runtime, dict) and isinstance(runtime.get("plugins"), dict)
        else None
    )
    if isinstance(plugin_runtime, dict):
        print(f"Live runtime: {plugin_runtime.get('state', 'unknown')}")
    elif isinstance(runtime, dict):
        print("Live runtime: no active runtime reported")
    else:
        print(f"Live runtime: not queried ({error}).")
    return 0


def handle_manage_components(args: argparse.Namespace) -> int:
    service = _service()
    if args.plugin_id is not None and service.plugin(args.plugin_id) is None:
        raise ValueError(f"Toolbox package '{args.plugin_id}' was not found.")
    components = service.components(args.plugin_id)
    if not components:
        print("No installed components found.")
        return 0
    live, error = service.live_component_statuses()
    for component in components:
        dependencies = ", ".join(
            f"{item.plugin_id}/{item.component_id}" for item in component.dependencies
        ) or "none"
        print(
            f"{component.component_name} ({component.ref.plugin_id}/{component.ref.component_id}) "
            f"[{component.component_type}]"
        )
        print(f"  Depends on: {dependencies}")
        state = live.get((component.ref.plugin_id, component.ref.component_id))
        if state is not None:
            readiness = state.get("status", "unknown")
            detail = state.get("error")
            print(f"  Readiness: {readiness}" + (f" ({detail})" if detail else ""))
        else:
            print(f"  Readiness: unknown ({error or 'not reported by the active API'})")
    return 0


def handle_integrations_list(args: argparse.Namespace) -> int:
    service = _service()
    records = service.integration_records(args.plugin, args.component)
    if not records:
        print("No configured Integration instances found.")
        return 0
    live, error = service.live_component_statuses()
    for component, record in records:
        instance = record.instance
        print(
            f"{component.component_name} "
            f"({component.ref.plugin_id}/{component.ref.component_id}/{instance.ref.instance_id}) "
            f"[{'enabled' if instance.enabled else 'disabled'}]"
        )
        if not record.config_valid:
            print("  Configuration: invalid or migration required")
        state = live.get((component.ref.plugin_id, component.ref.component_id))
        if state is not None:
            readiness = state.get("status", "unknown")
            detail = state.get("error")
            print(f"  Component readiness: {readiness}" + (f" ({detail})" if detail else ""))
        else:
            print(f"  Component readiness: unknown ({error or 'not reported by the active API'})")
    return 0


def handle_integrations_show(args: argparse.Namespace) -> int:
    service = _service()
    component, record = service.integration_record(args.reference)
    instance = record.instance
    print(
        f"{component.component_name} "
        f"({component.ref.plugin_id}/{component.ref.component_id}/{instance.ref.instance_id})"
    )
    print(f"Integration type: {instance.integration_type}")
    print(f"Adapter: {component.adapter_type or 'mcp.stdio'}")
    print(f"Enabled: {'yes' if instance.enabled else 'no'}")
    print(f"Configuration valid: {'yes' if record.config_valid else 'no'}")
    print(f"Migration required: {'yes' if record.config_needs_migration else 'no'}")
    live, error = service.live_component_statuses()
    state = live.get((component.ref.plugin_id, component.ref.component_id))
    if state is not None:
        readiness = state.get("status", "unknown")
        detail = state.get("error")
        print(f"Component readiness: {readiness}" + (f" ({detail})" if detail else ""))
    else:
        print(f"Component readiness: unknown ({error or 'not reported by the active API'})")
    if record.config_issues:
        for issue in record.config_issues:
            print(f"  Configuration issue: {getattr(issue, 'message', issue)}")
    print("Non-secret configuration:")
    print(json.dumps(record.config, ensure_ascii=False, indent=2, sort_keys=True))
    print("Credential values and bindings are not displayed.")
    return 0


def handle_settings_show(_args: argparse.Namespace) -> int:
    settings = _service().settings()
    print(f"Global Tool Auto-start: {'enabled' if settings['auto_start_enabled'] else 'disabled'}")
    print("Tools:")
    if not settings["tools"]:
        print("  No installed Tools.")
    for tool in settings["tools"]:
        summary = "default" if tool["summary_override"] is None else (
            "enabled" if tool["summary_override"] else "disabled"
        )
        print(
            f"  {tool['name']} ({tool['plugin_id']}/{tool['component_id']})"
            f"\n    Global availability: {'enabled' if tool['global_enabled'] else 'disabled'}"
            f"\n    Auto-start: {'enabled' if tool['auto_start'] else 'disabled'}"
            f"\n    Any-chat authorization: {'enabled' if tool['any_chat_authorized'] else 'disabled'}"
            f"\n    Tool-result summary: {summary} "
            f"(effective {'enabled' if tool['summary_effective'] else 'disabled'})"
        )
    print("Global package-runtime sandbox defaults:")
    print(json.dumps(settings["sandbox_global_defaults"], ensure_ascii=False, indent=2, sort_keys=True))
    if settings["sandbox_plugin_overrides"]:
        print("Per-package sandbox overrides:")
        print(json.dumps(settings["sandbox_plugin_overrides"], ensure_ascii=False, indent=2, sort_keys=True))
    return 0
