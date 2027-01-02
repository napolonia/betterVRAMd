"""Toolbox CLI commands.

Package management and persistent Toolbox mutations use shared local services
and the persistent Runtime Owner. The CLI does not depend on the WebUI API.
Runtime state is not fabricated for offline inventory views.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict, is_dataclass
import json
import sys
from pathlib import Path
from types import SimpleNamespace

from vramd.core.config import load_config
from vramd.cli.output import LifecycleReporter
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
from vramd.plugins.package_management import PackageManagementService
from vramd.plugins.toolbox_runtime_owner_facade import ToolboxRuntimeOwnerFacade


class ToolboxRuntimeStatusUnavailable(RuntimeError):
    """The Runtime Owner cannot provide authoritative Toolbox state."""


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
        # CLI process, so live readiness is left explicitly unqueried.
        self.component_catalog = resolve_components(
            self.discovery,
            enabled_components=enabled,
        )

    def live_data(self, _path: str):
        return None, "standalone CLI inventory does not attach to a runtime owner"

    def live_component_statuses(self):
        return {}, "component readiness is owned by the active runtime service"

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
        "install", help="Install a .bvrplugin package using the local Toolbox service."
    )
    manage_install.add_argument("package_file", type=Path, metavar="PACKAGE_FILE")
    manage_install.set_defaults(handler=handle_manage_install, requires_manager=False)
    manage_update = manage_commands.add_parser(
        "update", help="Update an installed package through the persistent Runtime Owner."
    )
    manage_update.add_argument("plugin_id", metavar="PLUGIN")
    manage_update.add_argument("package_file", type=Path, metavar="PACKAGE_FILE")
    manage_update.add_argument("--yes", action="store_true", help="Confirm the update without an interactive prompt.")
    manage_update.set_defaults(handler=handle_manage_update, requires_manager=False)
    manage_uninstall = manage_commands.add_parser(
        "uninstall", help="Uninstall an installed package through the persistent Runtime Owner."
    )
    manage_uninstall.add_argument("plugin_id", nargs="?", metavar="PLUGIN")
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
    integration_list.add_argument(
        "--plugin", metavar="PLUGIN", help="Filter by Integration package ID."
    )
    integration_list.add_argument(
        "--component", metavar="COMPONENT",
        help="Filter by Integration component ID; requires --plugin.",
    )
    integration_list.set_defaults(handler=handle_integrations_list, requires_manager=False)
    integration_show = integration_commands.add_parser("show", help="Show one Integration instance's non-secret configuration.")
    integration_show.add_argument(
        "reference", metavar="PLUGIN/COMPONENT/INSTANCE",
        help="Exact connection reference shown by 'integrations list'.",
    )
    integration_show.set_defaults(handler=handle_integrations_show, requires_manager=False)
    integration_add = integration_commands.add_parser("add", help="Create a named Integration connection.")
    integration_add.add_argument(
        "component", metavar="PLUGIN/COMPONENT",
        help="Installed Integration component to configure.",
    )
    integration_add.add_argument(
        "--instance", required=True, metavar="INSTANCE",
        help="Unique connection name within this component.",
    )
    integration_add.add_argument(
        "--config-file", type=Path, metavar="FILE",
        help="JSON object containing the connection configuration.",
    )
    integration_add.add_argument("--disabled", action="store_true", help="Create the connection disabled; enabled by default.")
    integration_add.set_defaults(handler=handle_integrations_add, requires_manager=False)
    integration_update = integration_commands.add_parser("update", help="Replace connection configuration and optionally change enabled state.")
    integration_update.add_argument(
        "reference", metavar="PLUGIN/COMPONENT/INSTANCE",
        help="Exact connection reference shown by 'integrations list'.",
    )
    integration_update.add_argument(
        "--config-file", type=Path, metavar="FILE",
        help="Replace the connection configuration using a JSON object.",
    )
    integration_state = integration_update.add_mutually_exclusive_group()
    integration_state.add_argument("--enable", action="store_true", help="Enable the connection after updating it.")
    integration_state.add_argument("--disable", action="store_true", help="Disable the connection after updating it.")
    integration_update.set_defaults(handler=handle_integrations_update, requires_manager=False)
    for action, help_text in (
        ("enable", "Enable a named Integration connection."),
        ("disable", "Disable a named Integration connection."),
        ("remove", "Remove a named Integration connection."),
    ):
        command_parser = integration_commands.add_parser(action, help=help_text)
        command_parser.add_argument(
            "reference", metavar="PLUGIN/COMPONENT/INSTANCE",
            help="Exact connection reference shown by 'integrations list'.",
        )
        command_parser.set_defaults(
            handler={
                "enable": handle_integrations_enable,
                "disable": handle_integrations_disable,
                "remove": handle_integrations_remove,
            }[action],
            requires_manager=False,
        )

    defaults = integration_commands.add_parser(
        "defaults", help="Inspect and manage global Tool-to-Integration defaults."
    )
    defaults_commands = defaults.add_subparsers(dest="toolbox_integration_defaults_command")
    defaults_list = defaults_commands.add_parser(
        "list", help="List declared Tool dependencies and their global defaults."
    )
    defaults_list.set_defaults(
        handler=handle_integrations_defaults_list, requires_manager=False
    )
    defaults_set = defaults_commands.add_parser(
        "set", help="Set the global Integration instance for a Tool dependency."
    )
    defaults_set.add_argument(
        "tool", metavar="TOOL_PLUGIN/TOOL_COMPONENT",
        help="Tool dependency that needs an Integration.",
    )
    defaults_set.add_argument(
        "integration", metavar="INTEGRATION_PLUGIN/INTEGRATION_COMPONENT",
        help="Integration component selected for this Tool.",
    )
    defaults_set.add_argument(
        "instance", metavar="INSTANCE",
        help="Named connection belonging to the selected Integration component.",
    )
    defaults_set.set_defaults(
        handler=handle_integrations_defaults_set, requires_manager=False
    )
    defaults_clear = defaults_commands.add_parser(
        "clear", help="Clear one explicit global Tool-to-Integration default."
    )
    defaults_clear.add_argument(
        "tool", metavar="TOOL_PLUGIN/TOOL_COMPONENT",
        help="Tool dependency whose explicit global default will be cleared.",
    )
    defaults_clear.add_argument(
        "integration", metavar="INTEGRATION_PLUGIN/INTEGRATION_COMPONENT",
        help="Integration component in the Tool dependency.",
    )
    defaults_clear.set_defaults(
        handler=handle_integrations_defaults_clear, requires_manager=False
    )

    settings = commands.add_parser("settings", help="Inspect global Toolbox settings.")
    settings_commands = settings.add_subparsers(dest="toolbox_settings_command")
    settings_show = settings_commands.add_parser("show", help="Show global settings and per-Tool preferences.")
    settings_show.set_defaults(handler=handle_settings_show, requires_manager=False)

    auto_start = settings_commands.add_parser(
        "auto-start", help="Enable or disable the global Tool Auto-start master."
    )
    auto_start_commands = auto_start.add_subparsers(dest="toolbox_settings_auto_start_command")
    for action, enabled in (("enable", True), ("disable", False)):
        command_help = (
            "Enable automatic Tool startup globally."
            if enabled else "Disable automatic Tool startup globally."
        )
        command_parser = auto_start_commands.add_parser(action, help=command_help)
        command_parser.set_defaults(
            handler=handle_settings_auto_start,
            enabled=enabled,
            requires_manager=False,
        )

    tool_settings = settings_commands.add_parser(
        "tool", help="Manage one installed Tool's global preferences."
    )
    tool_settings_commands = tool_settings.add_subparsers(dest="toolbox_settings_tool_command")

    for group, actions, help_text in (
        ("availability", (("enable", True), ("disable", False)), "global availability"),
        ("auto-start", (("enable", True), ("disable", False)), "Auto-start preference"),
        ("summary", (("enable", True), ("disable", False), ("default", None)), "Tool-result summary preference"),
    ):
        group_parser = tool_settings_commands.add_parser(group, help=f"Set {help_text}.")
        group_commands = group_parser.add_subparsers(dest="toolbox_settings_tool_action")
        for action, value in actions:
            action_help = {
                ("availability", True): "Allow this Tool to be used in chats.",
                ("availability", False): "Prevent this Tool from being used in chats.",
                ("auto-start", True): "Include this Tool in global Auto-start.",
                ("auto-start", False): "Exclude this Tool from global Auto-start.",
                ("summary", True): "Enable Tool-result summaries for this Tool.",
                ("summary", False): "Disable Tool-result summaries for this Tool.",
                ("summary", None): "Use the Tool's manifest summary default.",
            }[(group, value)]
            command_parser = group_commands.add_parser(action, help=action_help)
            command_parser.add_argument(
                "tool", metavar="PLUGIN/COMPONENT",
                help="Installed Tool component, identified by package/component ID.",
            )
            command_parser.set_defaults(
                handler=handle_settings_tool_preference,
                preference=group,
                value=value,
                requires_manager=False,
            )

    tool_config = tool_settings_commands.add_parser(
        "config", help="Inspect or update manifest-declared Tool settings."
    )
    tool_config_commands = tool_config.add_subparsers(dest="toolbox_settings_tool_config_command")
    tool_config_show = tool_config_commands.add_parser(
        "show", help="Show the package configuration for one installed Tool."
    )
    tool_config_show.add_argument(
        "tool", metavar="PLUGIN/COMPONENT",
        help="Installed Tool whose package configuration will be shown.",
    )
    tool_config_show.set_defaults(
        handler=handle_settings_tool_config_show,
        requires_manager=False,
    )
    tool_config_set = tool_config_commands.add_parser(
        "set", help="Merge settings from a JSON object into one Tool's package configuration."
    )
    tool_config_set.add_argument(
        "tool", metavar="PLUGIN/COMPONENT",
        help="Installed Tool whose package configuration will be updated.",
    )
    tool_config_set.add_argument(
        "config_file", type=Path, metavar="JSON_FILE",
        help="JSON object of settings to merge into the existing configuration.",
    )
    tool_config_set.set_defaults(
        handler=handle_settings_tool_config_set,
        requires_manager=False,
    )

    any_chat = tool_settings_commands.add_parser(
        "any-chat", help="Manage authorization for this Tool in every chat."
    )
    any_chat_commands = any_chat.add_subparsers(dest="toolbox_settings_any_chat_action")
    authorize = any_chat_commands.add_parser(
        "authorize", help="Authorize this Tool to run in any chat."
    )
    authorize.add_argument(
        "tool", metavar="PLUGIN/COMPONENT",
        help="Tool to authorize across all conversations.",
    )
    authorize.add_argument(
        "--confirm",
        action="store_true",
        required=True,
        help="Confirm that this broad authorization removes per-chat action approval prompts.",
    )
    authorize.set_defaults(
        handler=handle_settings_tool_preference,
        preference="any-chat",
        value=True,
        requires_manager=False,
    )
    revoke = any_chat_commands.add_parser(
        "revoke", help="Require normal per-chat action approval again."
    )
    revoke.add_argument(
        "tool", metavar="PLUGIN/COMPONENT",
        help="Tool whose broad authorization will be revoked.",
    )
    revoke.set_defaults(
        handler=handle_settings_tool_preference,
        preference="any-chat",
        value=False,
        requires_manager=False,
    )


def _runtime_owner() -> ToolboxRuntimeOwnerFacade:
    """Attach the CLI to the Runtime Owner started by its application manager."""
    state_path = PackageManagementService().state_store.path
    return ToolboxRuntimeOwnerFacade.connect(state_path)


def _parse_integration_reference(reference: str, *, instance_required: bool = True):
    parts = reference.split("/")
    expected = 3 if instance_required else 2
    if len(parts) != expected or not all(part.strip() for part in parts):
        suffix = "/INSTANCE" if instance_required else ""
        raise ValueError(f"Integration reference must be PLUGIN/COMPONENT{suffix}.")
    return tuple(part.strip() for part in parts)


def _read_integration_config(path: Path | None, *, current=None) -> dict:
    if path is None:
        return dict(current or {})
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Unable to read Integration config file '{path}': {exc}") from exc
    if not isinstance(value, dict):
        raise ValueError("Integration config file must contain a JSON object.")
    return value


def _integration_owner_record(owner, reference: str) -> tuple[dict, dict | None]:
    plugin_id, component_id, instance_id = _parse_integration_reference(reference)
    inventory = owner.list_integration_instances(plugin_id, component_id)
    records = inventory.get("data") if isinstance(inventory, dict) else None
    if not isinstance(records, list):
        raise ToolboxRuntimeStatusUnavailable("Runtime Owner returned an invalid Integration inventory.")
    record = next(
        (item for item in records if isinstance(item, dict) and item.get("instance_id") == instance_id),
        None,
    )
    if record is None:
        raise ValueError(f"Integration instance '{reference}' was not found.")
    return record, inventory.get("readiness") if isinstance(inventory, dict) else None


def _service() -> ToolboxReadOnlyService:
    return ToolboxReadOnlyService()


def _recover_manage_package_state(
    service: PackageManagementService | None = None,
) -> PackageManagementService:
    """Run local Installation Manager recovery before any Manage operation."""
    package_service = service or PackageManagementService()
    pending = package_service.recover()
    for item in pending:
        print(
            "Package cleanup remains pending: "
            f"operation {item['operation_id']} for Plugin {item['plugin_id']} "
            f"({item['phase']}). Conflicting package changes will be blocked.",
            file=sys.stderr,
        )
    return package_service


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
    package_service = _recover_manage_package_state()
    progress = LifecycleReporter(
        color=False if getattr(args, "no_color", False) else None,
    )

    def report_progress(message: str) -> None:
        progress.update("install", message)

    try:
        progress.update("install", "Preparing package installation.")
        result = package_service.install_package(
            args.package_file,
            progress_callback=report_progress,
        )
        progress.update("ready", "Package installation completed.")
    finally:
        progress.finish()
    print(f"Plugin {result['id']} v{result['version']}: {result['status']}.")
    return 0


def _confirm_package_operation(prompt: str, *, expected: str | None = None) -> bool:
    try:
        if not sys.stdin.isatty():
            raise ValueError("This operation requires confirmation; use --yes from a deliberate non-interactive invocation.")
        answer = input(prompt).strip()
    except EOFError:
        return False
    return answer == expected if expected is not None else answer.lower() in {"y", "yes"}


def _is_retryable_manage_update_blocker(error: Exception) -> bool:
    code = getattr(error, "code", None)
    if code == "integration_in_use":
        return True
    # Only retry dependency blockers that explicitly identify active use.
    # Package-owned provider consumers are committed graph dependencies; stopping
    # the target package cannot release them.
    return code == "dependency_removal_blocked" and "active_use" in str(error)


def _retry_manage_update_after_blocker(
    owner, plugin_id: str, package_path: str, args: argparse.Namespace,
    error: Exception,
):
    code = getattr(error, "code", None)
    if not _is_retryable_manage_update_blocker(error):
        if code == "dependency_removal_blocked":
            print(f"Update blocked: {error}", file=sys.stderr)
            print(
                "This is a committed dependency, not an active runtime use. "
                "Stopping the target package cannot release it. Resolve the "
                "consumer dependency through normal package management, then retry.",
                file=sys.stderr,
            )
            return None
        if code in {
            "invalid_package_source", "package_source_unavailable", "empty_package",
            "package_too_large", "package_source_changed", "plugin_id_mismatch",
            "version_not_newer", "installation_plan_blocked",
        }:
            print(f"Update failed: {error}", file=sys.stderr)
            return None
        raise error

    print(f"Update blocked: {error}", file=sys.stderr)
    print(
        "The update workflow already has confirmation to orderly-stop this "
        "package's own runtime. Retrying once automatically after that stop "
        "attempt; dependent packages will not be stopped.",
        file=sys.stderr,
    )
    try:
        return owner.update_package(plugin_id, package_path)
    except Exception as retry_error:
        if not _is_retryable_manage_update_blocker(retry_error):
            retry_code = getattr(retry_error, "code", None)
            if retry_code == "dependency_removal_blocked":
                print(f"Update remains blocked: {retry_error}", file=sys.stderr)
                print(
                    "A committed consumer dependency still prevents replacement. "
                    "No dependent package or process was force-stopped.",
                    file=sys.stderr,
                )
                return None
            if retry_code in {
                "invalid_package_source", "package_source_unavailable", "empty_package",
                "package_too_large", "package_source_changed", "plugin_id_mismatch",
                "version_not_newer", "installation_plan_blocked",
            }:
                print(f"Update failed: {retry_error}", file=sys.stderr)
                return None
            raise
        print(f"Update remains blocked after retry: {retry_error}", file=sys.stderr)
        print(
            "The blocker is still present. Resolve it through the normal lifecycle "
            "controls, then run the update command again. No dependent package or "
            "process was force-stopped.",
            file=sys.stderr,
        )
        return None


def handle_manage_update(args: argparse.Namespace, manager=None) -> int:
    package_path = args.package_file.expanduser().absolute()
    try:
        package_path.lstat()
    except OSError as exc:
        print(
            f"Error: Unable to read plugin package file '{package_path}': {exc}",
            file=sys.stderr,
        )
        return 1
    if not package_path.is_file() or package_path.is_symlink():
        print(
            f"Error: Plugin package source '{package_path}' must be a regular, non-linked file.",
            file=sys.stderr,
        )
        return 1

    if not getattr(args, "yes", False):
        if not _confirm_package_operation(
            f"Update {args.plugin_id} from package {args.package_file}? [y/N] "
        ):
            print("Update cancelled.")
            return 1
        if not _confirm_package_operation(
            "The Runtime Owner may orderly-stop the package runtime during replacement. "
            "Continue? [y/N] "
        ):
            print("Update cancelled.")
            return 1
    package_service = _recover_manage_package_state()
    package_service.ensure_package_cleanup_ready(args.plugin_id)
    package_path = str(package_path)
    owner = _runtime_owner()
    progress = LifecycleReporter(
        color=False if getattr(args, "no_color", False) else None,
    )
    try:
        progress.update("update", f"Updating package {args.plugin_id}.")
        try:
            result = owner.update_package(args.plugin_id, package_path)
        except Exception as exc:
            progress.update("update", "Checking whether the package update can be retried safely.")
            progress.finish()
            result = _retry_manage_update_after_blocker(
                owner, args.plugin_id, package_path, args, exc
            )
            if result is None:
                return 1
        progress.update("ready", "Package update completed.")
    finally:
        progress.finish()
    print(
        f"Plugin {result.get('plugin_id', args.plugin_id)} "
        f"v{result.get('version', 'unknown')}: {result.get('status', 'updated')}."
    )
    return 0


def _uninstall_inventory_service():
    """Build the minimal local package inventory without loading app configuration."""
    registry = PluginRegistry()
    discovery = discover_installed_plugins(registry, default_plugin_root())
    return SimpleNamespace(
        discovery=discovery,
        plugin=lambda plugin_id: next(
            (
                item for item in discovery.plugins
                if item.entry.plugin_id == plugin_id
            ),
            None,
        ),
    )


def _select_uninstall_plugin(plugin_id: str | None, service) -> str | None:
    """Resolve a Plugin ID or interactively filter and choose an installed package."""
    if plugin_id and service.plugin(plugin_id) is not None:
        return plugin_id

    discovery = getattr(service, "discovery", None)
    plugins = sorted(
        (
            item for item in getattr(discovery, "plugins", ())
            if isinstance(
                getattr(getattr(item, "entry", None), "plugin_id", None), str
            )
        ),
        key=lambda item: item.entry.plugin_id.casefold(),
    )
    if not plugins:
        if plugin_id:
            raise ValueError(f"Toolbox package '{plugin_id}' was not found.")
        raise ValueError("No installed Toolbox packages are available to uninstall.")

    if not getattr(sys.stdin, "isatty", lambda: False)():
        if plugin_id:
            raise ValueError(
                f"Toolbox package '{plugin_id}' was not found. "
                "In non-interactive mode, provide the exact Plugin ID."
            )
        available = ", ".join(item.entry.plugin_id for item in plugins)
        print(
            "PLUGIN is required in non-interactive mode. "
            f"Installed packages: {available}",
            file=sys.stderr,
        )
        raise ValueError(
            "PLUGIN is required in non-interactive mode. "
            f"Installed packages: {available}"
        )

    query = (plugin_id or "").strip()
    while True:
        filtered = [
            item for item in plugins
            if not query or query.casefold() in (
                _plugin_name(item) + " " + item.entry.plugin_id
            ).casefold()
        ]
        if not filtered:
            print(
                f"No installed Toolbox packages match '{query}'. "
                "Enter another filter, or press Enter to clear it.",
                file=sys.stderr,
            )
            try:
                next_query = input(
                    "Filter text (Enter to clear, 0 to cancel): "
                ).strip()
            except (EOFError, KeyboardInterrupt):
                print("Uninstall selection cancelled.")
                return None
            if next_query == "0":
                return None
            query = next_query
            continue

        heading = "Matching Toolbox packages" if query else "Installed Toolbox packages"
        print(f"{heading}:", file=sys.stderr)
        for index, item in enumerate(filtered, start=1):
            print(
                f"  {index}. {_plugin_name(item)} ({item.entry.plugin_id})",
                file=sys.stderr,
            )
        print("  0. Cancel", file=sys.stderr)
        print("  Tip: type part of a package name or ID to filter the list.", file=sys.stderr)

        try:
            choice = input(
                f"Select package [1-{len(filtered)}, filter text, 0 to cancel]: "
            ).strip()
        except (EOFError, KeyboardInterrupt):
            print("Uninstall selection cancelled.")
            return None

        if choice == "0":
            return None
        if choice.isdigit():
            if 1 <= int(choice) <= len(filtered):
                return filtered[int(choice) - 1].entry.plugin_id
            print(
                f"Enter a number from 1 to {len(filtered)}, filter text, or 0 to cancel.",
                file=sys.stderr,
            )
            continue
        if not choice:
            query = ""
            continue
        query = choice


def handle_manage_uninstall(args: argparse.Namespace, manager=None) -> int:
    # Resolve the target from local package discovery without loading app/API
    # configuration. A typo must never trigger a confirmation prompt.
    service = _uninstall_inventory_service()
    plugin_id = _select_uninstall_plugin(
        getattr(args, "plugin_id", None), service
    )
    if plugin_id is None:
        print("Uninstall cancelled.")
        return 0

    data_policy = "delete" if args.delete_data else "retain"
    if not getattr(args, "yes", False):
        if data_policy == "delete":
            prompt = (
                f"DELETE configuration and credentials while uninstalling {plugin_id}. "
                f"Type the exact Plugin ID to confirm: "
            )
            confirmed = _confirm_package_operation(prompt, expected=plugin_id)
        else:
            confirmed = _confirm_package_operation(
                f"Uninstall {plugin_id} and keep its configuration and credentials? [y/N] "
            )
        if not confirmed:
            print("Uninstall cancelled.")
            return 1

    package_service = _recover_manage_package_state()
    package_service.ensure_package_cleanup_ready(plugin_id)

    progress = LifecycleReporter(
        color=False if getattr(args, "no_color", False) else None,
    )
    try:
        progress.update("uninstall", f"Uninstalling package {plugin_id}.")
        result = _runtime_owner().uninstall_package(
            plugin_id, data_policy=data_policy
        )
        progress.update("ready", "Package uninstall completed.")
    finally:
        progress.finish()
    print(
        f"Plugin {result.get('plugin_id', args.plugin_id)}: "
        f"{result.get('status', 'removed')}."
    )
    print(f"Data policy: {result.get('data_policy', data_policy)}.")
    if result.get("cleanup_pending"):
        print(
            "Package removal committed, but cleanup is pending"
            + (f" ({result['cleanup_name']})" if result.get("cleanup_name") else "")
            + ". Check the Runtime Owner logs/operation state before reinstalling."
        )
    return 0


def handle_manage_list(_args: argparse.Namespace) -> int:
    _recover_manage_package_state()
    service = _service()
    print("Installed packages:")
    if not service.discovery.plugins:
        print("  None.")
    for plugin in service.discovery.plugins:
        print(
            f"  {_plugin_name(plugin)} ({plugin.entry.plugin_id}) "
            f"v{plugin.entry.plugin_version} [{plugin.status}]"
        )
        if plugin.error:
            print(f"    Problem: {plugin.error}")
    if service.discovery.orphans:
        print("Unregistered directories:")
        for orphan in service.discovery.orphans:
            print(f"  {orphan.name} [{orphan.status}]")
    runtime, error = service.live_data("/v1/plugins/runtime")
    if isinstance(runtime, dict):
        print("Live runtime:")
        plugins = runtime.get("plugins", {})
        if isinstance(plugins, dict) and plugins:
            for plugin_id, state in sorted(plugins.items()):
                label = state.get("state", "unknown") if isinstance(state, dict) else "unknown"
                print(f"  {plugin_id}: {label}")
        else:
            print("  No active Plugin runtimes reported.")
    else:
        print(f"Live runtime: not queried ({error}).")
    return 0


def handle_manage_show(args: argparse.Namespace) -> int:
    _recover_manage_package_state()
    service = _service()
    plugin = service.plugin(args.plugin_id)
    if plugin is None:
        raise ValueError(f"Toolbox package '{args.plugin_id}' was not found.")
    print(f"Package: {_plugin_name(plugin)} ({plugin.entry.plugin_id})")
    print(f"  Version: {plugin.entry.plugin_version}")
    print(f"  Installed: {plugin.entry.installed_at}")
    print(f"  Status: {plugin.status}")
    if plugin.error:
        print(f"  Problem: {plugin.error}")
    if isinstance(plugin.manifest, dict):
        components = [
            item for item in plugin.manifest.get("components", [])
            if isinstance(item, dict)
        ]
        if components:
            print("Declared components:")
        for component in components:
            component_id = component.get("id", "component")
            print(
                f"  {component.get('name', component_id)} "
                f"[{component.get('type', 'unknown')}]"
            )
            for dependency in component.get("dependencies", []):
                if isinstance(dependency, dict):
                    print(
                        "    Depends on: "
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
    _recover_manage_package_state()
    service = _service()
    if args.plugin_id is not None and service.plugin(args.plugin_id) is None:
        raise ValueError(f"Toolbox package '{args.plugin_id}' was not found.")
    components = service.components(args.plugin_id)
    if not components:
        print("No installed components found.")
        return 0
    live, error = service.live_component_statuses()
    if error:
        print(f"Live readiness: not queried ({error}).")
    print("Declared components:")
    for component in components:
        dependencies = ", ".join(
            f"{item.plugin_id}/{item.component_id}" for item in component.dependencies
        ) or "none"
        print(
            f"  {component.component_name} "
            f"({component.ref.plugin_id}/{component.ref.component_id}) "
            f"[{component.component_type}]"
        )
        print(f"    Depends on: {dependencies}")
        state = live.get((component.ref.plugin_id, component.ref.component_id))
        if state is not None:
            readiness = state.get("status", "unknown")
            detail = state.get("error")
            print(
                f"    Live readiness: {readiness}"
                + (f" ({detail})" if detail else "")
            )
        elif not error:
            print("    Live readiness: not reported by Runtime Owner")
    return 0


def _format_component_readiness(readiness: dict[str, Any] | None) -> str:
    if not isinstance(readiness, dict):
        return "unknown (not reported by the Runtime Owner)"
    status = str(readiness.get("status", "unknown"))
    details = []
    error = readiness.get("error")
    blockers = readiness.get("blockers")
    if error:
        details.append(str(error))
    if isinstance(blockers, list) and blockers:
        details.append("blocked by " + ", ".join(str(item) for item in blockers))
    return status + (f" ({'; '.join(details)})" if details else "")


def handle_integrations_list(args: argparse.Namespace, manager=None) -> int:
    if (args.plugin is None) != (args.component is None):
        raise ValueError("Specify both --plugin and --component, or neither.")
    inventory = _runtime_owner().list_integration_instances(args.plugin, args.component)
    records = inventory.get("data") if isinstance(inventory, dict) else None
    if not isinstance(records, list):
        raise ToolboxRuntimeStatusUnavailable("Runtime Owner returned an invalid Integration inventory.")
    if not records:
        print("No configured Integration instances found.")
        return 0
    readiness = inventory.get("readiness")
    readiness_by_component = inventory.get("readiness_by_component")
    for record in records:
        reference = f"{record['plugin_id']}/{record['component_id']}/{record['instance_id']}"
        component_ref = f"{record['plugin_id']}/{record['component_id']}"
        component_readiness = (
            readiness
            if isinstance(readiness, dict) and "status" in readiness
            else readiness_by_component.get(component_ref)
            if isinstance(readiness_by_component, dict)
            else None
        )
        print(
            f"{component_ref} ({reference}) "
            f"[{'enabled' if record.get('enabled') else 'disabled'}]"
        )
        print(
            "  Configuration: "
            + ("valid" if record.get("config_valid") else "invalid or migration required")
        )
        print(
            "  Component readiness: "
            + _format_component_readiness(component_readiness)
        )
    return 0


def handle_integrations_show(args: argparse.Namespace, manager=None) -> int:
    owner = _runtime_owner()
    record, readiness = _integration_owner_record(owner, args.reference)
    print(
        f"{record['plugin_id']}/{record['component_id']} "
        f"({record['plugin_id']}/{record['component_id']}/{record['instance_id']})"
    )
    print(f"Integration type: {record.get('integration_type', 'unknown')}")
    print(f"Adapter: {record.get('adapter_type', 'mcp.stdio')}")
    print(f"Enabled: {'yes' if record.get('enabled') else 'no'}")
    print(f"Configuration valid: {'yes' if record.get('config_valid') else 'no'}")
    print(f"Migration required: {'yes' if record.get('config_needs_migration') else 'no'}")
    if readiness is not None:
        print(f"Component readiness: {_format_component_readiness(readiness)}")
    for issue in record.get("config_issues", []):
        print(f"  Configuration issue: {issue}")
    print("Non-secret configuration:")
    print(json.dumps(record.get("config", {}), ensure_ascii=False, indent=2, sort_keys=True))
    print("Credential values and bindings are not displayed.")
    return 0


def handle_integrations_add(args: argparse.Namespace, manager=None) -> int:
    plugin_id, component_id = _parse_integration_reference(
        args.component, instance_required=False
    )
    config = _read_integration_config(args.config_file)
    result = _runtime_owner().create_integration_instance(
        plugin_id, component_id, args.instance, config, not args.disabled
    )
    print(
        f"Created Integration connection "
        f"{plugin_id}/{component_id}/{args.instance} "
        f"[{'enabled' if result.get('enabled') else 'disabled'}]."
    )
    return 0


def handle_integrations_update(args: argparse.Namespace, manager=None) -> int:
    owner = _runtime_owner()
    current, _readiness = _integration_owner_record(owner, args.reference)
    config = _read_integration_config(args.config_file, current=current.get("config", {}))
    enabled = current.get("enabled") is True
    if args.enable:
        enabled = True
    elif args.disable:
        enabled = False
    plugin_id, component_id, instance_id = _parse_integration_reference(args.reference)
    result = owner.update_integration_instance(
        plugin_id, component_id, instance_id, config, enabled
    )
    print(
        f"Updated Integration connection {args.reference} "
        f"[{'enabled' if result.get('enabled') else 'disabled'}]."
    )
    return 0


def _set_integration_enabled(args: argparse.Namespace, enabled: bool) -> int:
    owner = _runtime_owner()
    current, _readiness = _integration_owner_record(owner, args.reference)
    plugin_id, component_id, instance_id = _parse_integration_reference(args.reference)
    result = owner.update_integration_instance(
        plugin_id, component_id, instance_id, current.get("config", {}), enabled
    )
    print(
        f"{'Enabled' if enabled else 'Disabled'} Integration connection {args.reference}."
    )
    return 0


def handle_integrations_enable(args: argparse.Namespace, manager=None) -> int:
    return _set_integration_enabled(args, True)


def handle_integrations_disable(args: argparse.Namespace, manager=None) -> int:
    return _set_integration_enabled(args, False)


def handle_integrations_remove(args: argparse.Namespace, manager=None) -> int:
    plugin_id, component_id, instance_id = _parse_integration_reference(args.reference)
    _runtime_owner().remove_integration_instance(plugin_id, component_id, instance_id)
    print(f"Removed Integration connection {args.reference}.")
    return 0


def handle_integrations_defaults_list(_args: argparse.Namespace, manager=None) -> int:
    result = _runtime_owner().list_global_integration_selections()
    records = result.get("data") if isinstance(result, dict) else None
    if not isinstance(records, list):
        raise ToolboxRuntimeStatusUnavailable(
            "Runtime Owner returned invalid global Integration defaults."
        )
    if not records:
        print("No declared Tool-to-Integration dependencies found.")
        return 0
    for record in records:
        if not isinstance(record, dict):
            raise ToolboxRuntimeStatusUnavailable(
                "Runtime Owner returned an invalid Integration default record."
            )
        tool = record.get("tool") if isinstance(record.get("tool"), dict) else {}
        integration = (
            record.get("integration")
            if isinstance(record.get("integration"), dict) else {}
        )
        selection = (
            record.get("global_selection")
            if isinstance(record.get("global_selection"), dict) else {}
        )
        tool_ref = f"{tool.get('plugin_id', '?')}/{tool.get('component_id', '?')}"
        integration_ref = (
            f"{integration.get('plugin_id', '?')}/{integration.get('component_id', '?')}"
        )
        instance_id = selection.get("instance_id")
        status = selection.get("status", "unknown")
        source = selection.get("source")
        detail = selection.get("error")
        selected = f"/{instance_id}" if isinstance(instance_id, str) and instance_id else ""
        suffix = f" ({detail})" if isinstance(detail, str) and detail else ""
        print(f"{tool_ref} -> {integration_ref}")
        print(f"  Global default: {status}{selected}" + (f" [source: {source}]" if source else "") + suffix)
        print(
            f"  Tool: {tool.get('status', 'unknown')}; "
            f"Integration: {integration.get('status', 'unknown')}"
        )
    return 0


def handle_integrations_defaults_set(args: argparse.Namespace, manager=None) -> int:
    tool_plugin, tool_component = _parse_integration_reference(
        args.tool, instance_required=False
    )
    integration_plugin, integration_component = _parse_integration_reference(
        args.integration, instance_required=False
    )
    result = _runtime_owner().set_global_integration_selection(
        tool_plugin, tool_component, integration_plugin, integration_component,
        args.instance,
    )
    print(
        f"Set global default for {tool_plugin}/{tool_component} -> "
        f"{integration_plugin}/{integration_component}/{args.instance}."
    )
    return 0


def handle_integrations_defaults_clear(args: argparse.Namespace, manager=None) -> int:
    tool_plugin, tool_component = _parse_integration_reference(
        args.tool, instance_required=False
    )
    integration_plugin, integration_component = _parse_integration_reference(
        args.integration, instance_required=False
    )
    result = _runtime_owner().clear_global_integration_selection(
        tool_plugin, tool_component, integration_plugin, integration_component
    )
    print(
        f"{'Cleared' if result.get('cleared') else 'No explicit default to clear'} "
        f"for {tool_plugin}/{tool_component} -> {integration_plugin}/{integration_component}."
    )
    return 0


def _parse_tool_reference(reference: str) -> tuple[str, str]:
    parts = reference.split("/")
    if len(parts) != 2 or not all(part.strip() for part in parts):
        raise ValueError("Tool reference must be PLUGIN/COMPONENT.")
    return parts[0].strip(), parts[1].strip()


def _read_tool_config_patch(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Unable to read Tool settings JSON file '{path}': {exc}") from exc
    if not isinstance(value, dict):
        raise ValueError("Tool settings JSON file must contain a JSON object.")
    return value


def handle_settings_tool_config_show(args: argparse.Namespace, manager=None) -> int:
    plugin_id, component_id = _parse_tool_reference(args.tool)
    config = _runtime_owner().get_plugin_config(plugin_id)
    if not isinstance(config, dict):
        raise ToolboxRuntimeStatusUnavailable(
            "Runtime Owner returned invalid plugin configuration."
        )
    print(json.dumps(config, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


def handle_settings_tool_config_set(args: argparse.Namespace, manager=None) -> int:
    plugin_id, component_id = _parse_tool_reference(args.tool)
    # Validate the local file before starting or contacting the Runtime Owner.
    patch = _read_tool_config_patch(args.config_file)
    owner = _runtime_owner()
    current = owner.get_plugin_config(plugin_id)
    if not isinstance(current, dict):
        raise ToolboxRuntimeStatusUnavailable(
            "Runtime Owner returned invalid existing plugin configuration."
        )
    # Merge only explicitly supplied top-level settings. This preserves
    # unrelated plugin settings and reserved betterVRAMd host-managed fields.
    updated = dict(current)
    updated.update(patch)
    result = owner.set_plugin_config(plugin_id, updated)
    if not isinstance(result, dict):
        raise ToolboxRuntimeStatusUnavailable(
            "Runtime Owner returned invalid saved plugin configuration."
        )
    print(
        f"Updated settings for Tool {plugin_id}/{component_id} "
        f"({len(patch)} top-level key(s)); unrelated and host-managed settings were preserved."
    )
    return 0


def handle_settings_auto_start(args: argparse.Namespace, manager=None) -> int:
    result = _runtime_owner().set_auto_start_enabled(args.enabled)
    state = "enabled" if result["auto_start_enabled"] else "disabled"
    print(f"Global Tool Auto-start is now {state}.")
    return 0


def handle_settings_tool_preference(args: argparse.Namespace, manager=None) -> int:
    plugin_id, component_id = _parse_tool_reference(args.tool)
    owner = _runtime_owner()
    if args.preference == "availability":
        result = owner.set_tool_global_availability(
            plugin_id, component_id, args.value
        )
        label = "global availability"
        enabled = result.get("global_enabled", args.value)
    elif args.preference == "auto-start":
        result = owner.set_tool_auto_start_preference(
            plugin_id, component_id, args.value
        )
        label = "Auto-start"
        enabled = result.get("auto_start", args.value)
    elif args.preference == "summary":
        result = owner.set_tool_summary_preference(
            plugin_id, component_id, args.value
        )
        effective = result.get("summary_enabled")
        state = "manifest default" if args.value is None else (
            "enabled" if effective else "disabled"
        )
        print(f"Tool-result summary for {plugin_id}/{component_id}: {state}.")
        return 0
    elif args.preference == "any-chat":
        if args.value:
            print(
                "WARNING: any-chat authorization allows this Tool's declared actions "
                "in every chat without per-chat action approval prompts."
            )
        result = owner.set_tool_any_chat_authorization(
            plugin_id, component_id, args.value
        )
        label = "any-chat authorization"
        enabled = result.get("any_chat_authorized", args.value)
    else:
        raise ValueError("Unsupported Tool preference.")
    print(
        f"{label.capitalize()} for {plugin_id}/{component_id} is now "
        f"{'enabled' if enabled else 'disabled'}."
    )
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
