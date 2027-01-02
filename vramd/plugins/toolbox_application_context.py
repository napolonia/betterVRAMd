"""Canonical application-owned Toolbox stores and policy services.

This context is independent of the HTTP API. The host supplies narrow policy
callbacks; the context creates each durable store/service exactly once.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Mapping
import logging

from .action_authorization import (
    ActionApprovalStore,
    ActionAuthorizationError,
    ActionAuthorizationService,
)
from .configuration import PluginConfigError, PluginConfigStore
from .integration_config import IntegrationConfigError, IntegrationConfigStore
from .config_schema import ConfigSchemaError, validate_integration_config
from .integration_process_runtime import IntegrationCredentialStoreState
from .installation_manager_state import InstallationManagerStateStore
from .registry import PluginRegistry, PluginRegistryError
from .sandbox_policy_store import (
    SandboxPolicyStore,
    SandboxPolicyStoreError,
    parse_sandbox_policy_overrides,
    sandbox_policy_overrides_json,
)
from .tool_availability import ToolAvailabilityService, ToolAvailabilityStore
from .tool_summary_preferences import ToolSummaryPreferenceStore
from .installation import default_plugin_root
from .discovery import PluginDiscoveryError, discover_installed_plugins
from .toolbox_tool_operation_state import ToolboxToolOperationState
from .toolbox_tool_operation_control import ToolboxToolOperationControl
from .toolbox_tool_activity import ToolboxToolActivityService
from .components import ComponentRef
from .integrations import IntegrationInUseError, IntegrationInstanceRef
from .model_tool_catalog import build_model_tool_catalog


logger = logging.getLogger(__name__)


class ToolboxApplicationContext:
    """Own canonical Toolbox stores and policy services for one application."""

    def bind_tool_invocation_service(
        self, *, dispatch: Callable[..., dict[str, Any]] | None = None
    ) -> None:
        """Construct the shared chat/CLI Tool invocation service for this application."""
        if getattr(self, "tool_invocation_service", None) is not None:
            raise RuntimeError("Tool invocation service is already bound.")
        from .toolbox_tool_invocation import ToolboxToolInvocationService

        trusted_dispatch = dispatch
        if trusted_dispatch is None:
            dispatcher = getattr(self, "tool_dispatch_service", None)
            trusted_dispatch = getattr(dispatcher, "dispatch", None)
        if not callable(trusted_dispatch):
            raise RuntimeError("Tool dispatch service is unavailable.")
        self.tool_invocation_service = ToolboxToolInvocationService(
            database_provider=self.conversation_database_provider,
            availability=self.tool_availability,
            authorization=self.action_authorization,
            dispatch=trusted_dispatch,
            consume_cancel_request=self.tool_operation_control.consume_cancel_request,
            consume_force_quit_request=self.tool_operation_control.consume_force_quit_request,
        )
        self.tool_operation_control.event_reader = (
            self.tool_invocation_service.get_tool_event
        )

    def bind_tool_dispatch_service(self, service: Any) -> None:
        """Attach the canonical application-owned declared-action dispatcher."""
        if getattr(self, "tool_dispatch_service", None) is not None:
            raise RuntimeError("Tool dispatch service is already bound.")
        self.tool_dispatch_service = service

    def bind_runtime_graph(self, runtime_graph: Any) -> None:
        """Attach the graph and construct its one application-owned dispatcher."""
        self.runtime_graph = runtime_graph
        if getattr(self, "tool_dispatch_service", None) is None:
            from .toolbox_tool_dispatch import ToolboxToolDispatchService

            self.bind_tool_dispatch_service(
                ToolboxToolDispatchService(
                    context=self,
                    activity_publisher=self.tool_activity.publish_started,
                )
            )

    def any_chat_authorized(self, plugin_id: str, component_id: str) -> bool:
        """Read chat authorization from this context's canonical policy service."""
        service = getattr(self, "tool_availability", None)
        checker = getattr(service, "any_chat_authorized", None)
        return bool(checker(plugin_id, component_id)) if callable(checker) else False

    def set_tool_chat_availability(
        self,
        plugin_id: str,
        component_id: str,
        conversation_id: str,
        active: bool | None,
    ) -> dict[str, Any]:
        """Persist a chat override only for an existing conversation and installed Tool."""
        database = self.conversation_database_provider()
        if database is None:
            raise ActionAuthorizationError(
                "Persistent conversation history is required.",
                code="conversation_database_unavailable",
            )
        try:
            database.get_conversation(conversation_id)
        except Exception as exc:
            from ..db import ConversationNotFoundError
            if isinstance(exc, ConversationNotFoundError):
                raise ActionAuthorizationError(
                    "Conversation not found.", code="conversation_not_found"
                ) from exc
            raise
        return self.tool_availability.set_chat(
            plugin_id, component_id, conversation_id, active
        )

    def runtime_ready(
        self,
        plugin_id: str,
        component_id: str,
        manifest: Mapping[str, Any],
        tool: Mapping[str, Any],
    ) -> bool:
        """Require the declared plugin process to be running before exposing Tools."""
        if not isinstance(manifest.get("runtime"), Mapping):
            return True
        runtime_graph = getattr(self, "runtime_graph", None)
        plugin_runtime = getattr(runtime_graph, "plugin_runtime_service", None)
        if plugin_runtime is None:
            return False
        try:
            return plugin_runtime.status(plugin_id).get("state") == "running"
        except Exception:
            logger.warning(
                "Could not verify runtime readiness for Tool %s/%s",
                plugin_id,
                component_id,
                exc_info=True,
            )
            return False

    def dependency_review(
        self,
        plugin_id: str,
        component_id: str,
        tool: Mapping[str, Any],
        conversation_id: str | None,
    ) -> dict[str, Any]:
        """Review Tool dependency readiness through the canonical application runtime."""
        runtime_graph = getattr(self, "runtime_graph", None)
        application_runtime = getattr(runtime_graph, "toolbox_application_runtime", None)
        if application_runtime is None:
            return {"ready": False, "reason": "runtime_unavailable"}
        return application_runtime.tool_dependency_review(
            plugin_id, component_id, tool, conversation_id
        )

    def component_catalog_snapshot(self) -> list[dict[str, Any]]:
        """Return the bounded, JSON-safe component readiness catalogue."""
        runtime_graph = getattr(self, "runtime_graph", None)
        catalog_builder = getattr(self, "integration_component_catalog_provider", None)
        if not callable(catalog_builder):
            catalog_builder = getattr(
                getattr(runtime_graph, "integration_component_catalog", None),
                "build",
                None,
            )
        if not callable(catalog_builder):
            raise RuntimeError("Component readiness catalogue is unavailable.")
        catalog = catalog_builder()

        def component_data(ref, ancestors=frozenset(), depth=0):
            resolution = catalog.get(ref)
            if resolution is None:
                return {
                    "plugin_id": ref.plugin_id,
                    "component_id": ref.component_id,
                    "name": ref.component_id,
                    "type": "unknown",
                    "status": "missing",
                    "error": "dependency_missing",
                    "dependencies": [],
                }
            record = resolution.component
            if ref in ancestors or depth >= 16:
                return {
                    "plugin_id": ref.plugin_id,
                    "component_id": ref.component_id,
                    "name": record.component_name,
                    "type": record.component_type,
                    "status": "blocked",
                    "error": "dependency_cycle" if ref in ancestors else "dependency_depth_exceeded",
                    "dependencies": [],
                }
            next_ancestors = ancestors | {ref}
            return {
                "plugin_id": ref.plugin_id,
                "component_id": ref.component_id,
                "name": record.component_name,
                "type": record.component_type,
                "status": resolution.status,
                "error": resolution.error,
                "dependencies": [
                    component_data(dependency, next_ancestors, depth + 1)
                    for dependency in record.dependencies
                ],
            }

        return [
            component_data(resolution.component.ref)
            for resolution in catalog.resolutions
        ]

    def discover_installed_plugins(self, registry: Any = None, root: Path | None = None):
        """Discover packages using this context's canonical registry and root."""
        discovery = self.discover_plugins or discover_installed_plugins
        return discovery(
            self.registry if registry is None else registry,
            self.plugin_root if root is None else root,
        )

    def get_auto_start_enabled(self) -> bool:
        return bool(self.tool_availability_store.get_auto_start_enabled())

    def get_plugin_config(self, plugin_id: str) -> Mapping[str, Any]:
        return self.plugin_config_store.get_config(plugin_id)

    def set_plugin_config(self, plugin_id: str, config: Mapping[str, Any]) -> dict[str, Any]:
        """Validate declared Tool settings and replace one package's config."""
        if not isinstance(config, dict):
            raise PluginConfigError(
                "invalid_config", "Plugin configuration must be a JSON object."
            )
        # Match the store's canonical identifier/registration checks before
        # resolving the installed manifest, preserving not_registered errors.
        self.plugin_config_store._plugin_id(plugin_id)
        manifest = self.resolve_installed_plugin_manifest(plugin_id)
        for component in manifest.get("components", []):
            if not isinstance(component, dict) or component.get("type") != "tool":
                continue
            schema = component.get("config_schema")
            if not isinstance(schema, dict):
                continue
            properties = schema.get("properties", {})
            keys = properties.keys() if isinstance(properties, dict) else ()
            component_config = {key: config[key] for key in keys if key in config}
            try:
                validate_integration_config(schema, component_config)
            except ConfigSchemaError as exc:
                raise PluginConfigError(
                    "invalid_config",
                    f"Settings for Tool component {component.get('id', 'unknown')} do not match its declared schema: {exc}",
                ) from exc
        return self.plugin_config_store.set_config(plugin_id, dict(config))

    def review_tool_availability(
        self, plugin_id: str, component_id: str
    ) -> Mapping[str, Any]:
        return self.tool_availability.review(plugin_id, component_id)

    def set_tool_auto_start_preference(
        self, plugin_id: str, component_id: str, enabled: bool
    ) -> dict[str, Any]:
        """Update one installed Tool's reserved Auto-start preference."""
        ToolAvailabilityStore._validate(plugin_id, component_id)
        if type(enabled) is not bool:
            raise ValueError("enabled must be a boolean.")

        manifest = self.resolve_installed_plugin_manifest(plugin_id)
        component = next(
            (
                item for item in manifest.get("components", [])
                if isinstance(item, dict)
                and item.get("id") == component_id
                and item.get("type") == "tool"
            ),
            None,
        )
        if component is None:
            raise ActionAuthorizationError(
                "Installed Tool component was not found.",
                code="unknown_plugin_component",
            )

        def update(config: dict[str, Any]) -> dict[str, Any]:
            key = "bettervramd_auto_start_tools"
            preferences = config.get(key, {})
            if not isinstance(preferences, dict):
                raise PluginConfigError(
                    "invalid_config",
                    "Stored Tool Auto-start preferences must be an object.",
                )
            updated_preferences = dict(preferences)
            updated_preferences[component_id] = enabled
            config[key] = updated_preferences
            return config

        self.plugin_config_store.update_config(plugin_id, update)
        return {
            "plugin_id": plugin_id,
            "component_id": component_id,
            "auto_start": enabled,
        }

    def set_tool_summary_preference(
        self, plugin_id: str, component_id: str, summary_enabled: bool | None
    ) -> dict[str, Any]:
        """Persist a Tool summary override, or restore its manifest default."""
        ToolAvailabilityStore._validate(plugin_id, component_id)
        if summary_enabled is not None and type(summary_enabled) is not bool:
            raise ValueError("summary_enabled must be a boolean or null.")

        manifest = self.resolve_installed_plugin_manifest(plugin_id)
        component = next(
            (
                item for item in manifest.get("components", [])
                if isinstance(item, dict)
                and item.get("id") == component_id
                and item.get("type") == "tool"
            ),
            None,
        )
        if component is None:
            raise ActionAuthorizationError(
                "Installed Tool component was not found.",
                code="unknown_plugin_component",
            )

        override = self.tool_summary_preferences.set_override(
            plugin_id, component_id, summary_enabled
        )
        default = component.get("summary_enabled", False) is True
        effective = default if override is None else override
        return {
            "plugin_id": plugin_id,
            "component_id": component_id,
            "summary_enabled_default": default,
            "summary_enabled_override": override,
            "summary_enabled": effective,
        }

    def start_service_dependencies(self, plugin_id: str, component_id: str):
        graph = getattr(self, "runtime_graph", None)
        runtime = getattr(graph, "managed_component_runtime", None)
        if runtime is None:
            raise RuntimeError("Managed Component Runtime is unavailable.")
        return runtime.start_service_dependencies(plugin_id, component_id)

    def stop_service_dependencies(self, plugin_id: str, component_id: str) -> None:
        graph = getattr(self, "runtime_graph", None)
        runtime = getattr(graph, "managed_component_runtime", None)
        if runtime is None:
            raise RuntimeError("Managed Component Runtime is unavailable.")
        runtime.stop_service_dependencies(plugin_id, component_id)

    def stop_integration_connection(self, plugin_id: str, component_id: str) -> None:
        graph = getattr(self, "runtime_graph", None)
        connections = getattr(graph, "integration_connections", None)
        if connections is None:
            raise RuntimeError("Integration connection runtime is unavailable.")
        connections.stop(plugin_id, component_id)

    def stop_package_components(self, plugin_id: str) -> dict[str, Any]:
        graph = getattr(self, "runtime_graph", None)
        runtime = getattr(graph, "toolbox_application_runtime", None)
        if runtime is None:
            raise RuntimeError("Toolbox application runtime is unavailable.")
        return runtime.stop_plugin_components(plugin_id)

    def plugin_inventory_snapshot(self) -> dict[str, Any]:
        """Return the JSON-safe installed-package and orphan inventory."""
        discovered = self.discover_installed_plugins()
        return {
            "plugins": [
                {
                    "id": item.entry.plugin_id,
                    "version": item.entry.plugin_version,
                    "installed_at": item.entry.installed_at,
                    "status": item.status,
                    "manifest": item.manifest,
                    "error_code": item.error_code,
                    "error": item.error,
                }
                for item in discovered.plugins
            ],
            "orphans": [
                {"name": item.name, "status": item.status}
                for item in discovered.orphans
            ],
        }

    def tool_inventory_snapshot(
        self, conversation_id: str | None = None
    ) -> list[dict[str, Any]]:
        """Return installed Tool declarations with canonical policy/readiness state."""
        if conversation_id is not None and (
            not isinstance(conversation_id, str) or not conversation_id.strip()
        ):
            raise ValueError("conversation_id must be non-empty text or null.")

        discovery = self.discover_installed_plugins()
        tools: list[dict[str, Any]] = []
        for installed in discovery.plugins:
            if installed.status != "installed" or not isinstance(installed.manifest, Mapping):
                continue
            manifest = installed.manifest
            plugin_id = installed.entry.plugin_id
            plugin = manifest.get("plugin", {})
            plugin_name = (
                plugin.get("name", plugin_id)
                if isinstance(plugin, Mapping) else plugin_id
            )
            components = manifest.get("components", [])
            if not isinstance(components, list):
                continue
            for component in components:
                if not isinstance(component, Mapping) or component.get("type") != "tool":
                    continue
                component_id = component.get("id")
                if not isinstance(component_id, str) or not component_id:
                    continue
                availability = self.tool_availability.review(
                    plugin_id, component_id, conversation_id
                )
                summary_default = component.get("summary_enabled", False) is True
                summary_override = self.tool_summary_preferences.get_override(
                    plugin_id, component_id
                )
                tools.append({
                    **availability,
                    "runtime_required": bool(manifest.get("runtime")),
                    "name": component.get("name", component_id),
                    "plugin_name": plugin_name,
                    "summary_enabled_default": summary_default,
                    "summary_enabled_override": summary_override,
                    "summary_enabled": (
                        summary_default if summary_override is None else summary_override
                    ),
                })
        return tools

    def model_tool_catalog_snapshot(self, conversation_id: str) -> dict[str, Any]:
        """Build one fresh model-facing catalog under canonical discovery and policy."""
        discovery = self.discover_installed_plugins()
        catalog = build_model_tool_catalog(
            discovery.plugins, self.tool_availability, conversation_id
        )
        return {
            "definitions": [dict(item) for item in catalog.definitions],
            "bindings": {
                name: {
                    "plugin_id": binding.plugin_id,
                    "component_id": binding.component_id,
                    "action_id": binding.action_id,
                }
                for name, binding in catalog.bindings().items()
            },
        }

    def get_installed_plugin(self, plugin_id: str) -> dict[str, Any] | None:
        """Return one registered package projection, or None when absent."""
        if not isinstance(plugin_id, str) or not plugin_id.strip() or len(plugin_id) > 128:
            raise ValueError("plugin_id must be non-empty text of at most 128 characters.")
        inventory = self.plugin_inventory_snapshot()
        return next(
            (item for item in inventory["plugins"] if item["id"] == plugin_id),
            None,
        )

    def resolve_installed_plugin_manifest(self, plugin_id: str) -> dict[str, Any]:
        """Resolve a manifest only from a validated registered installation."""
        try:
            discovery = self.discover_plugins or discover_installed_plugins
            discovered = discovery(self.registry, self.plugin_root)
        except (PluginRegistryError, PluginDiscoveryError) as exc:
            raise ActionAuthorizationError(
                "Installed plugin manifest is unavailable.",
                code="plugin_manifest_unavailable",
            ) from exc
        installed = next(
            (item for item in discovered.plugins if item.entry.plugin_id == plugin_id),
            None,
        )
        if installed is None or not isinstance(installed.manifest, dict):
            raise ActionAuthorizationError(
                "Installed plugin manifest is unavailable.",
                code="plugin_manifest_unavailable",
            )
        return installed.manifest

    @staticmethod
    def _integration_instance_cardinality(component: Mapping[str, Any]) -> str | None:
        for provided in component.get("provides", []):
            if not isinstance(provided, Mapping) or provided.get("kind") != "integration":
                continue
            instances = provided.get("instances")
            if isinstance(instances, Mapping):
                cardinality = instances.get("cardinality")
                if cardinality in {"single", "multiple"}:
                    return cardinality
        return None

    def resolve_integration_instance_component(
        self, plugin_id: str, component_id: str, *, allow_unready: bool = False
    ):
        """Resolve an installed Integration component for configuration management.

        Execution readiness is enforced by Tool dispatch. Configuration may be
        managed while an enabled component's dependency graph is temporarily
        blocked, but disabled components remain unavailable.
        """
        try:
            manifest = self.resolve_installed_plugin_manifest(plugin_id)
        except ActionAuthorizationError as exc:
            raise IntegrationConfigError(
                "plugin_not_found", "Installed Integration plugin was not found."
            ) from exc
        component = next(
            (
                item for item in manifest.get("components", [])
                if isinstance(item, dict)
                and item.get("id") == component_id
                and item.get("type") == "integration"
            ),
            None,
        )
        if component is None:
            raise IntegrationConfigError(
                "integration_component_not_found",
                "Installed Integration component was not found.",
            )
        integration_type = component.get("integration_type")
        if not isinstance(integration_type, str) or not integration_type.strip():
            raise IntegrationConfigError(
                "integration_type_invalid",
                "Integration component does not declare a valid integration_type.",
            )
        cardinality = self._integration_instance_cardinality(component)
        if cardinality not in {"single", "multiple"}:
            raise IntegrationConfigError(
                "integration_instance_cardinality_invalid",
                "Integration component must declare single or multiple instance cardinality.",
            )
        graph = getattr(self, "runtime_graph", None)
        catalog_builder = getattr(
            getattr(graph, "integration_component_catalog", None), "build", None
        )
        if not callable(catalog_builder):
            raise IntegrationConfigError(
                "integration_unavailable",
                "Integration component catalog is unavailable.",
            )
        component_ref = ComponentRef(plugin_id, component_id)
        catalog = catalog_builder()
        resolution = catalog.get(component_ref)
        if resolution is None or resolution.component.component_type != "integration":
            raise IntegrationConfigError(
                "integration_unavailable",
                "Integration component is not available in the installed component catalog.",
            )
        if not resolution.enabled or (resolution.status != "ready" and not allow_unready):
            raise IntegrationConfigError(
                "integration_unavailable",
                "Integration component must be enabled and dependency-ready before its instances can be managed.",
            )
        if resolution.component.integration_type != integration_type:
            raise IntegrationConfigError(
                "integration_type_mismatch",
                "Installed Integration type does not match the component catalog.",
            )
        return catalog, component, component_ref, integration_type, cardinality

    @staticmethod
    def _integration_instance_data(record: Any, *, adapter_type: str = "mcp.stdio") -> dict[str, Any]:
        return {
            "plugin_id": record.instance.ref.component.plugin_id,
            "component_id": record.instance.ref.component.component_id,
            "instance_id": record.instance.ref.instance_id,
            "integration_type": record.instance.integration_type,
            "adapter_type": adapter_type,
            "enabled": record.instance.enabled,
            "config": dict(record.config),
            "config_valid": record.config_valid,
            "config_needs_migration": record.config_needs_migration,
            "config_issues": [
                str(getattr(issue, "message", issue))
                for issue in record.config_issues
            ],
        }

    def list_integration_instances(
        self, plugin_id: str | None = None, component_id: str | None = None
    ) -> dict[str, Any]:
        """Return the global Integration instance inventory and optional readiness."""
        if (plugin_id is None) != (component_id is None):
            raise IntegrationConfigError(
                "invalid_component_ref",
                "Specify plugin_id and component_id together.",
            )
        catalog_provider = getattr(self, "integration_component_catalog_provider", None)
        graph = getattr(self, "runtime_graph", None)
        catalog_builder = (
            catalog_provider if callable(catalog_provider) else
            getattr(getattr(graph, "integration_component_catalog", None), "build", None)
        )
        if not callable(catalog_builder):
            raise IntegrationConfigError(
                "integration_unavailable", "Integration component catalog is unavailable."
            )
        catalog = catalog_builder()
        readiness = None
        readiness_by_component: dict[str, dict[str, Any]] = {}
        if plugin_id is not None and component_id is not None:
            catalog, component, component_ref, _integration_type, _cardinality = (
                self.resolve_integration_instance_component(
                    plugin_id, component_id, allow_unready=True
                )
            )
            resolution = catalog.get(component_ref)
            readiness = None if resolution is None else {
                "status": resolution.status,
                "enabled": resolution.enabled,
                "error": resolution.error,
                "blockers": [
                    f"{ref.plugin_id}/{ref.component_id}"
                    for ref in resolution.blockers
                ],
            }
            resolutions = [resolution]
        else:
            resolutions = [
                item for item in catalog.resolutions
                if item.component.component_type == "integration"
            ]
            for item in resolutions:
                readiness_by_component[
                    f"{item.component.ref.plugin_id}/{item.component.ref.component_id}"
                ] = {
                    "status": item.status,
                    "enabled": item.enabled,
                    "error": item.error,
                    "blockers": [
                        f"{ref.plugin_id}/{ref.component_id}"
                        for ref in item.blockers
                    ],
                }
        records: list[dict[str, Any]] = []
        for resolution in resolutions:
            if resolution is None:
                continue
            records.extend(
                self._integration_instance_data(
                    record,
                    adapter_type=resolution.component.adapter_type or "mcp.stdio",
                )
                for record in self.integration_config_store.list_instances_for_component(
                    catalog,
                    resolution.component.ref,
                    require_ready=False,
                )
            )
        return {
            "data": records,
            "readiness": readiness,
            "readiness_by_component": readiness_by_component,
        }

    def get_integration_instance(
        self, plugin_id: str, component_id: str, instance_id: str
    ) -> dict[str, Any]:
        inventory = self.list_integration_instances(plugin_id, component_id)
        record = next(
            (item for item in inventory["data"] if item["instance_id"] == instance_id),
            None,
        )
        if record is None:
            raise IntegrationConfigError(
                "instance_not_found", "Integration instance was not found."
            )
        return record

    def create_integration_instance(
        self, plugin_id: str, component_id: str, instance_id: str,
        config: Mapping[str, Any], enabled: bool,
    ) -> dict[str, Any]:
        catalog, component, component_ref, integration_type, cardinality = (
            self.resolve_integration_instance_component(
                plugin_id, component_id, allow_unready=True
            )
        )
        records = self.integration_config_store.list_instances_for_component(
            catalog, component_ref, require_ready=False
        )
        if any(item.instance.ref.instance_id == instance_id for item in records):
            raise IntegrationConfigError(
                "instance_exists", "Integration instance already exists."
            )
        if cardinality == "single" and records:
            raise IntegrationConfigError(
                "integration_instance_cardinality_exceeded",
                "Single-cardinality Integration already has a configured instance.",
            )
        ref = IntegrationInstanceRef(component_ref, instance_id)
        stored = self.integration_config_store.put_instance(
            catalog, ref, integration_type, config=dict(config), enabled=enabled,
            max_instances_for_component=1 if cardinality == "single" else None,
            require_ready=False,
        )
        return self._integration_instance_data(
            stored, adapter_type=component.get("adapter_type", "mcp.stdio")
        )

    def update_integration_instance(
        self, plugin_id: str, component_id: str, instance_id: str,
        config: Mapping[str, Any], enabled: bool,
    ) -> dict[str, Any]:
        catalog, component, component_ref, integration_type, cardinality = (
            self.resolve_integration_instance_component(
                plugin_id, component_id, allow_unready=True
            )
        )
        records = self.integration_config_store.list_instances_for_component(
            catalog, component_ref, require_ready=False
        )
        existing = next(
            (item for item in records if item.instance.ref.instance_id == instance_id),
            None,
        )
        if existing is None:
            raise IntegrationConfigError(
                "instance_not_found", "Integration instance was not found."
            )
        if cardinality == "single" and len(records) > 1:
            raise IntegrationConfigError(
                "integration_instance_cardinality_invalid",
                "Single-cardinality Integration has multiple configured instances.",
            )
        ref = IntegrationInstanceRef(component_ref, instance_id)
        try:
            stored = self.integration_config_store.put_instance(
                catalog, ref, integration_type, config=dict(config), enabled=enabled,
                require_ready=False,
            )
        except IntegrationInUseError as exc:
            raise IntegrationConfigError(
                "integration_instance_in_use",
                "Integration instance is currently in use.",
            ) from exc
        return self._integration_instance_data(
            stored, adapter_type=component.get("adapter_type", "mcp.stdio")
        )

    def list_global_integration_selections(
        self, conversation_id: str | None = None
    ) -> dict[str, Any]:
        """Return global defaults and, when requested, effective chat selections."""
        catalog_provider = getattr(self, "integration_component_catalog_provider", None)
        graph = getattr(self, "runtime_graph", None)
        catalog_builder = (
            catalog_provider if callable(catalog_provider) else
            getattr(getattr(graph, "integration_component_catalog", None), "build", None)
        )
        if not callable(catalog_builder):
            raise IntegrationConfigError(
                "integration_unavailable", "Integration component catalog is unavailable."
            )
        catalog = catalog_builder()
        selections: list[dict[str, Any]] = []
        for tool_resolution in catalog.resolutions:
            tool = tool_resolution.component
            if tool.component_type != "tool":
                continue
            for integration_ref in tool.dependencies:
                integration_resolution = catalog.get(integration_ref)
                if (
                    integration_resolution is None
                    or integration_resolution.component.component_type != "integration"
                ):
                    continue
                records = (
                    self.integration_config_store.list_instances_for_component(
                        catalog, integration_ref, require_ready=False
                    )
                    if integration_resolution.enabled
                    else ()
                )
                instances = [{
                    "instance_id": record.instance.ref.instance_id,
                    "enabled": record.instance.enabled,
                    "config_valid": record.config_valid,
                    "config_needs_migration": record.config_needs_migration,
                } for record in records]
                global_result = self.integration_config_store.resolve_selection(
                    catalog, tool=tool.ref, integration=integration_ref
                )
                effective_result = (
                    self.integration_config_store.resolve_selection(
                        catalog, tool=tool.ref, integration=integration_ref,
                        chat_id=conversation_id,
                    ) if conversation_id is not None else global_result
                )
                def selection_data(result):
                    return {
                        "status": result.status,
                        "instance_id": result.selected.instance_id if result.selected is not None else None,
                        "source": result.source,
                        "error": result.error,
                    }
                selections.append({
                    "tool": {
                        "plugin_id": tool.ref.plugin_id,
                        "component_id": tool.ref.component_id,
                        "name": tool.component_name,
                        "plugin_name": tool.plugin_name,
                        "status": tool_resolution.status,
                        "error": tool_resolution.error,
                    },
                    "integration": {
                        "plugin_id": integration_ref.plugin_id,
                        "component_id": integration_ref.component_id,
                        "name": integration_resolution.component.component_name,
                        "integration_type": integration_resolution.component.integration_type,
                        "adapter_type": integration_resolution.component.adapter_type or "mcp.stdio",
                        "status": integration_resolution.status,
                        "error": integration_resolution.error,
                    },
                    "instances": instances,
                    "global_selection": selection_data(global_result),
                    "effective_selection": selection_data(effective_result),
                    "chat_override_active": (
                        conversation_id is not None and effective_result.source == "chat"
                    ),
                })
        return {"data": selections}

    def set_global_integration_selection(
        self, tool_plugin_id: str, tool_component_id: str,
        integration_plugin_id: str, integration_component_id: str,
        instance_id: str,
    ) -> dict[str, Any]:
        """Persist a global default for one declared Tool dependency."""
        catalog_provider = getattr(self, "integration_component_catalog_provider", None)
        graph = getattr(self, "runtime_graph", None)
        catalog_builder = (
            catalog_provider if callable(catalog_provider) else
            getattr(getattr(graph, "integration_component_catalog", None), "build", None)
        )
        if not callable(catalog_builder):
            raise IntegrationConfigError(
                "integration_unavailable", "Integration component catalog is unavailable."
            )
        catalog = catalog_builder()
        tool_ref = ComponentRef(tool_plugin_id, tool_component_id)
        integration_ref = ComponentRef(integration_plugin_id, integration_component_id)
        instance_ref = IntegrationInstanceRef(integration_ref, instance_id)
        self.integration_config_store.set_selection(
            catalog, tool=tool_ref, integration=integration_ref, instance=instance_ref
        )
        result = self.integration_config_store.resolve_selection(
            catalog, tool=tool_ref, integration=integration_ref
        )
        return {
            "saved": True,
            "instance_id": result.selected.instance_id if result.selected is not None else None,
            "source": result.source,
            "conversation_id": None,
        }

    def clear_global_integration_selection(
        self, tool_plugin_id: str, tool_component_id: str,
        integration_plugin_id: str, integration_component_id: str,
    ) -> dict[str, Any]:
        """Clear one global Tool-to-Integration default."""
        removed = self.integration_config_store.clear_selection(
            tool=ComponentRef(tool_plugin_id, tool_component_id),
            integration=ComponentRef(integration_plugin_id, integration_component_id),
        )
        return {"cleared": removed, "conversation_id": None}

    def set_chat_integration_selection(
        self, tool_plugin_id: str, tool_component_id: str,
        integration_plugin_id: str, integration_component_id: str,
        instance_id: str, conversation_id: str,
    ) -> dict[str, Any]:
        """Persist a chat-scoped Tool-to-Integration selection."""
        catalog_provider = getattr(self, "integration_component_catalog_provider", None)
        graph = getattr(self, "runtime_graph", None)
        catalog_builder = (
            catalog_provider if callable(catalog_provider) else
            getattr(getattr(graph, "integration_component_catalog", None), "build", None)
        )
        if not callable(catalog_builder):
            raise IntegrationConfigError(
                "integration_unavailable", "Integration component catalog is unavailable."
            )
        catalog = catalog_builder()
        tool_ref = ComponentRef(tool_plugin_id, tool_component_id)
        integration_ref = ComponentRef(integration_plugin_id, integration_component_id)
        instance_ref = IntegrationInstanceRef(integration_ref, instance_id)
        self.integration_config_store.set_selection(
            catalog, tool=tool_ref, integration=integration_ref,
            instance=instance_ref, chat_id=conversation_id,
        )
        result = self.integration_config_store.resolve_selection(
            catalog, tool=tool_ref, integration=integration_ref,
            chat_id=conversation_id,
        )
        return {
            "saved": True,
            "instance_id": result.selected.instance_id if result.selected is not None else None,
            "source": result.source,
            "conversation_id": conversation_id,
        }

    def clear_chat_integration_selection(
        self, tool_plugin_id: str, tool_component_id: str,
        integration_plugin_id: str, integration_component_id: str,
        conversation_id: str,
    ) -> dict[str, Any]:
        """Clear one chat-scoped Tool-to-Integration selection."""
        removed = self.integration_config_store.clear_selection(
            tool=ComponentRef(tool_plugin_id, tool_component_id),
            integration=ComponentRef(integration_plugin_id, integration_component_id),
            chat_id=conversation_id,
        )
        return {"cleared": removed, "conversation_id": conversation_id}

    def _chat_integration_overlay_context(
        self, plugin_id: str, component_id: str, instance_id: str
    ):
        catalog, component, component_ref, _integration_type, _cardinality = (
            self.resolve_integration_instance_component(
                plugin_id, component_id, allow_unready=True
            )
        )
        ref = IntegrationInstanceRef(component_ref, instance_id)
        records = self.integration_config_store.list_instances_for_component(
            catalog, component_ref, require_ready=False
        )
        record = next((item for item in records if item.instance.ref == ref), None)
        if record is None:
            raise IntegrationConfigError(
                "instance_not_found", "Integration instance was not found."
            )
        return catalog, component, ref, record

    def get_chat_integration_config_overlay(
        self, plugin_id: str, component_id: str, instance_id: str,
        conversation_id: str,
    ) -> dict[str, Any]:
        catalog, component, ref, record = self._chat_integration_overlay_context(
            plugin_id, component_id, instance_id
        )
        overlay = self.integration_config_store.get_chat_config_overlay(
            ref=ref, chat_id=conversation_id
        )
        effective = self.integration_config_store.resolve_effective_config(
            catalog, ref, chat_id=conversation_id
        )
        return {
            "conversation_id": conversation_id,
            "plugin_id": plugin_id,
            "component_id": component_id,
            "instance_id": instance_id,
            "base_config": dict(record.config),
            "config_schema": dict(component.get("config_schema") or {}),
            "overlay": overlay,
            "effective_config": effective,
            "effective_config_fingerprint": (
                self.integration_config_store.effective_config_fingerprint(effective)
            ),
        }

    def put_chat_integration_config_overlay(
        self, plugin_id: str, component_id: str, instance_id: str,
        conversation_id: str, overlay: Mapping[str, Any],
    ) -> dict[str, Any]:
        catalog, _component, ref, _record = self._chat_integration_overlay_context(
            plugin_id, component_id, instance_id
        )
        effective = self.integration_config_store.put_chat_config_overlay(
            catalog, ref, chat_id=conversation_id, overlay=overlay
        )
        stored_overlay = self.integration_config_store.get_chat_config_overlay(
            ref=ref, chat_id=conversation_id
        )
        return {
            "conversation_id": conversation_id,
            "plugin_id": plugin_id,
            "component_id": component_id,
            "instance_id": instance_id,
            "overlay": stored_overlay,
            "effective_config": effective,
            "effective_config_fingerprint": (
                self.integration_config_store.effective_config_fingerprint(effective)
            ),
        }

    def clear_chat_integration_config_overlays(self, conversation_id: str) -> dict[str, int]:
        """Remove every Integration config overlay owned by a deleted conversation."""
        removed = self.integration_config_store.clear_chat_config_overlays(conversation_id)
        return {"removed": removed}

    def clear_chat_integration_config_overlay(
        self, plugin_id: str, component_id: str, instance_id: str,
        conversation_id: str, path: tuple[str, ...] | None = None,
    ) -> dict[str, Any]:
        catalog, _component, ref, _record = self._chat_integration_overlay_context(
            plugin_id, component_id, instance_id
        )
        if path is None:
            cleared = self.integration_config_store.clear_chat_config_overlay(
                ref=ref, chat_id=conversation_id
            )
        else:
            cleared = self.integration_config_store.clear_chat_config_overlay_path(
                ref=ref, chat_id=conversation_id, path=path
            )
        effective = self.integration_config_store.resolve_effective_config(
            catalog, ref, chat_id=conversation_id
        )
        return {
            "cleared": cleared,
            "conversation_id": conversation_id,
            "plugin_id": plugin_id,
            "component_id": component_id,
            "instance_id": instance_id,
            "effective_config": effective,
            "effective_config_fingerprint": (
                self.integration_config_store.effective_config_fingerprint(effective)
            ),
        }

    def remove_integration_instance(
        self, plugin_id: str, component_id: str, instance_id: str
    ) -> dict[str, Any]:
        # Require the package and Integration declaration to remain registered,
        # but permit removal while the component is disabled or dependency-blocked.
        try:
            manifest = self.resolve_installed_plugin_manifest(plugin_id)
        except ActionAuthorizationError as exc:
            raise IntegrationConfigError(
                "plugin_not_found", "Installed Integration plugin was not found."
            ) from exc
        declared = next(
            (
                item for item in manifest.get("components", [])
                if isinstance(item, Mapping)
                and item.get("id") == component_id
                and item.get("type") == "integration"
            ),
            None,
        )
        if declared is None:
            raise IntegrationConfigError(
                "integration_component_not_found",
                "Installed Integration component was not found.",
            )
        ref = IntegrationInstanceRef(
            ComponentRef(plugin_id, component_id), instance_id
        )
        try:
            removed = self.integration_config_store.remove_instance(ref)
        except Exception as exc:
            from .integrations import IntegrationInUseError
            if isinstance(exc, IntegrationInUseError):
                raise IntegrationConfigError(
                    "integration_instance_in_use",
                    "Integration instance is currently in use.",
                ) from exc
            raise
        if not removed:
            raise IntegrationConfigError(
                "instance_not_found", "Integration instance was not found."
            )
        return {"removed": True, "selections_cleared": True}

    def resolve_tool_integration_instance(
        self,
        *,
        catalog: Any,
        tool_plugin_id: str,
        tool_component_id: str,
        integration_plugin_id: str,
        integration_component_id: str,
        conversation_id: str | None,
        instance_override_id: str | None = None,
    ):
        """Resolve the selected configured instance for a declared Tool dependency."""
        tool_ref = ComponentRef(tool_plugin_id, tool_component_id)
        integration_ref = ComponentRef(integration_plugin_id, integration_component_id)
        integration_resolution = catalog.get(integration_ref)
        if integration_resolution is None:
            raise ActionAuthorizationError(
                "The declared Integration component is not installed.",
                code="integration_unavailable",
            )
        component = next(
            (item for item in catalog.components if item.ref == integration_ref),
            None,
        )
        if component is None:
            raise ActionAuthorizationError(
                "The declared Integration component is unavailable.",
                code="integration_unavailable",
            )

        try:
            target_manifest = self.resolve_installed_plugin_manifest(integration_plugin_id)
            raw_components = target_manifest.get("components", [])
            raw_component = next(
                (
                    item for item in raw_components
                    if isinstance(item, Mapping)
                    and item.get("id") == integration_component_id
                    and item.get("type") == "integration"
                ),
                None,
            )
            if raw_component is None:
                raise ActionAuthorizationError(
                    "The declared Integration component is unavailable.",
                    code="integration_unavailable",
                )
            cardinality = self._integration_instance_cardinality(raw_component)
            records = self.integration_config_store.list_instances_for_component(
                catalog, integration_ref
            )
            if cardinality not in {"single", "multiple"}:
                raise ActionAuthorizationError(
                    "The Integration must declare single or multiple instance cardinality.",
                    code="integration_instance_cardinality_invalid",
                )
            if cardinality == "single":
                if len(records) > 1:
                    raise ActionAuthorizationError(
                        "A single-cardinality Integration has multiple configured instances.",
                        code="integration_instance_cardinality_invalid",
                    )
                if not records:
                    default_ref = IntegrationInstanceRef(integration_ref, "default")
                    self.integration_config_store.put_instance(
                        catalog,
                        default_ref,
                        component.integration_type or "",
                    )
            chat_override = (
                IntegrationInstanceRef(integration_ref, instance_override_id)
                if isinstance(instance_override_id, str) and instance_override_id
                else None
            )
            selection = self.integration_config_store.resolve_selection(
                catalog,
                tool=tool_ref,
                integration=integration_ref,
                chat_id=conversation_id,
                chat_override=chat_override,
            )
        except (IntegrationConfigError, StopIteration, KeyError, TypeError) as exc:
            code = getattr(exc, "code", "integration_selection_failed")
            raise ActionAuthorizationError(
                "The configured Integration instance could not be resolved.",
                code=code,
            ) from exc

        if selection.status != "selected" or selection.selected is None:
            code = {
                "selection_required": "integration_selection_required",
                "invalid_selection": "integration_selection_invalid",
                "unavailable": "integration_instance_unavailable",
                "blocked": "integration_unavailable",
            }.get(selection.status, "integration_selection_failed")
            raise ActionAuthorizationError(
                "The Tool's Integration dependency has no usable selected instance.",
                code=code,
            )
        return catalog, selection.selected

    def __init__(
        self,
        config: Any,
        *,
        any_chat_authorized: Callable[[str, str], bool] | None = None,
        dependency_review: Callable[
            [str, str, Mapping[str, Any], str | None], dict[str, Any]
        ] | None = None,
        runtime_ready: Callable[
            [str, str, Mapping[str, Any], Mapping[str, Any]], bool
        ] | None = None,
        discover_plugins: Callable[[Any, Path], Any] | None = None,
        conversation_database_provider: Callable[[], Any] | None = None,
    ) -> None:
        self.config = config
        self.discover_plugins = discover_plugins
        self.conversation_database_provider = (
            conversation_database_provider
            if callable(conversation_database_provider)
            else lambda: None
        )
        self.runtime_graph = None
        self.registry = PluginRegistry()
        self.plugin_root = default_plugin_root()
        self.installation_state_store = InstallationManagerStateStore()
        self.plugin_config_store = PluginConfigStore(registry=self.registry)
        self.sandbox_policy_store = SandboxPolicyStore()
        self.credential_store_state = IntegrationCredentialStoreState(self.registry)
        self.integration_config_store = IntegrationConfigStore()
        self.tool_operation_state = ToolboxToolOperationState()
        self.tool_operation_control = ToolboxToolOperationControl(
            database_provider=self.conversation_database_provider,
            state=self.tool_operation_state,
        )
        self.tool_activity = ToolboxToolActivityService(state=self.tool_operation_state)

        approval_root = Path(
            getattr(
                config,
                "plugin_data_directory",
                Path.home() / ".local/share/vramd/plugin-data",
            )
        ).expanduser()
        self.action_approval_store = ActionApprovalStore(
            approval_root / "action-approvals.sqlite3"
        )
        self.tool_availability_store = ToolAvailabilityStore(
            approval_root / "tool-availability.sqlite3"
        )
        self.tool_summary_preferences = ToolSummaryPreferenceStore(
            approval_root / "tool-summary-preferences.sqlite3"
        )
        self.action_authorization = ActionAuthorizationService(
            approval_store=self.action_approval_store,
            manifest_resolver=self.resolve_installed_plugin_manifest,
            any_chat_authorized=any_chat_authorized or self.any_chat_authorized,
        )
        self.tool_availability = ToolAvailabilityService(
            self.tool_availability_store,
            self.resolve_installed_plugin_manifest,
            dependency_review=dependency_review or self.dependency_review,
            runtime_ready=runtime_ready or self.runtime_ready,
            installation_identity=lambda plugin_id: (
                self.registry.get_entry(plugin_id).installed_at
                if self.registry.get_entry(plugin_id) is not None
                else "unregistered"
            ),
        )


    def sandbox_policy_snapshot(self) -> dict[str, Any]:
        snapshot = self.sandbox_policy_store.snapshot()
        return {
            "global_defaults": sandbox_policy_overrides_json(snapshot["global_defaults"]),
            "plugin_overrides": {
                plugin_id: sandbox_policy_overrides_json(overrides)
                for plugin_id, overrides in snapshot["plugins"].items()
            },
        }

    def set_global_sandbox_policy_defaults(self, value: Any) -> dict[str, Any]:
        overrides = parse_sandbox_policy_overrides(value)
        stored = self.sandbox_policy_store.set_global_defaults(overrides)
        return {"global_defaults": sandbox_policy_overrides_json(stored)}

    def _require_registered_sandbox_policy_plugin(self, plugin_id: str) -> str:
        if not isinstance(plugin_id, str) or not plugin_id:
            raise SandboxPolicyStoreError("not_registered", "Plugin is not registered.")
        if self.registry.get_entry(plugin_id) is None:
            raise SandboxPolicyStoreError("not_registered", "Plugin is not registered.")
        return self.sandbox_policy_store._plugin_id(plugin_id)

    def set_plugin_sandbox_policy_overrides(
        self, plugin_id: str, value: Any
    ) -> dict[str, Any]:
        plugin_id = self._require_registered_sandbox_policy_plugin(plugin_id)
        overrides = parse_sandbox_policy_overrides(value)
        stored = self.sandbox_policy_store.set_plugin_overrides(plugin_id, overrides)
        return {
            "plugin_id": plugin_id,
            "overrides": sandbox_policy_overrides_json(stored),
        }

    def clear_plugin_sandbox_policy_overrides(self, plugin_id: str) -> dict[str, Any]:
        plugin_id = self._require_registered_sandbox_policy_plugin(plugin_id)
        cleared = self.sandbox_policy_store.clear_plugin_overrides(plugin_id)
        return {"plugin_id": plugin_id, "cleared": cleared}


__all__ = ["ToolboxApplicationContext"]
