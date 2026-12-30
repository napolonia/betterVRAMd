"""Toolbox CLI commands.

Read-only inventory commands use the same persistent stores and validated
installation discovery as the WebUI. They deliberately do not create or start
Plugin, Integration, or Managed Service runtimes.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict, is_dataclass
import json
from pathlib import Path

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
from vramd.plugins.package_builder import build_package


class ToolboxReadOnlyService:
    """Read Toolbox inventory and preferences without owning runtime processes."""

    def __init__(self) -> None:
        config = load_config()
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
        help="Build a validated .bvrplugin from a package source directory.",
        description=(
            "Package a directory containing manifest.json and its declared payload files. "
            "The command validates the finished archive using the same inspection contract "
            "used by Toolbox installation; it never executes package code or setup hooks."
        ),
        epilog=(
            "Example:\n"
            "  vramd toolbox package ./packages/web-search --output ./dist/web-search.bvrplugin\n"
            "  vramd toolbox package ./packages/web-search --output ./dist/web-search.bvrplugin --force\n"
            "Integration wheel SHA-256 digests may be omitted from source manifest wheel records; "
            "the builder calculates them from the included wheel files."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    package.add_argument(
        "source",
        type=Path,
        metavar="SOURCE_DIR",
        help="Package source directory containing a root manifest.json.",
    )
    package.add_argument(
        "--output", "-o", type=Path, required=True, metavar="FILE",
        help="Destination .bvrplugin file; its parent directory must already exist.",
    )
    package.add_argument("--force", action="store_true", help="Replace an existing output package.")
    package.set_defaults(handler=handle_package, requires_manager=False)

    manage = commands.add_parser("manage", help="Inspect installed packages and components.")
    manage_commands = manage.add_subparsers(dest="toolbox_manage_command")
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
    result = build_package(
        args.source,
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
    print("Live runtime state: not queried by the standalone read-only CLI.")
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
    print("Live runtime state: not queried by the standalone read-only CLI.")
    return 0


def handle_manage_components(args: argparse.Namespace) -> int:
    service = _service()
    if args.plugin_id is not None and service.plugin(args.plugin_id) is None:
        raise ValueError(f"Toolbox package '{args.plugin_id}' was not found.")
    components = service.components(args.plugin_id)
    if not components:
        print("No installed components found.")
        return 0
    for component in components:
        dependencies = ", ".join(
            f"{item.plugin_id}/{item.component_id}" for item in component.dependencies
        ) or "none"
        print(
            f"{component.component_name} ({component.ref.plugin_id}/{component.ref.component_id}) "
            f"[{component.component_type}]"
        )
        print(f"  Depends on: {dependencies}")
    print("Live dependency readiness: not queried; Service health belongs to the active application runtime.")
    return 0


def handle_integrations_list(args: argparse.Namespace) -> int:
    service = _service()
    records = service.integration_records(args.plugin, args.component)
    if not records:
        print("No configured Integration instances found.")
        return 0
    for component, record in records:
        instance = record.instance
        print(
            f"{component.component_name} "
            f"({component.ref.plugin_id}/{component.ref.component_id}/{instance.ref.instance_id}) "
            f"[{'enabled' if instance.enabled else 'disabled'}]"
        )
        if not record.config_valid:
            print("  Configuration: invalid or migration required")
    print("Live Integration/Service readiness: not queried by the standalone read-only CLI.")
    return 0


def handle_integrations_show(args: argparse.Namespace) -> int:
    component, record = _service().integration_record(args.reference)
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
