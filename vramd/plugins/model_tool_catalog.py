"""Trusted per-chat model-facing Tool catalog assembly.

Model-visible function names are ephemeral lookup keys. They are never parsed as
plugin, component, or action identities and grant no authority by themselves.
"""
from __future__ import annotations

from dataclasses import dataclass
import secrets
from copy import deepcopy
from typing import Any, Iterable, Mapping

from .action_authorization import ActionAuthorizationError

MAX_MODEL_TOOL_DEFINITIONS = 128


class ModelToolCatalogError(ValueError):
    """The trusted model Tool catalog could not be built safely."""


@dataclass(frozen=True, slots=True)
class ModelToolBinding:
    """Exact installed action identity behind one ephemeral model-facing name."""

    plugin_id: str
    component_id: str
    action_id: str


@dataclass(frozen=True, slots=True)
class ModelToolCatalog:
    """Definitions and private name bindings for one inference turn."""

    definitions: tuple[dict[str, Any], ...]
    _bindings: Mapping[str, ModelToolBinding]

    def resolve(self, function_name: str) -> ModelToolBinding | None:
        """Resolve only an exact name generated for this catalog snapshot."""
        if not isinstance(function_name, str):
            return None
        return self._bindings.get(function_name)

    def bindings(self) -> dict[str, ModelToolBinding]:
        """Return a detached copy for trusted orchestration and tests."""
        return dict(self._bindings)


def build_model_tool_catalog(
    discovered_plugins: Iterable[Any],
    availability_service: Any,
    conversation_id: str,
) -> ModelToolCatalog:
    """Build bounded function definitions from installed, available Tool actions.

    Discovery entries are expected to be the read-only
    `DiscoveredPlugin` records returned by `discover_installed_plugins`.
    Uninstalled/broken entries and Tools that are not available in this chat
    are omitted. An unexpected availability error also fails closed by
    omitting that Tool component.
    """
    if not isinstance(conversation_id, str) or not conversation_id.strip():
        raise ModelToolCatalogError("A conversation identity is required.")
    require_available = getattr(availability_service, "require_available", None)
    if not callable(require_available):
        raise TypeError("An application-owned Tool availability service is required.")

    definitions: list[dict[str, Any]] = []
    bindings: dict[str, ModelToolBinding] = {}
    seen_identities: set[tuple[str, str, str]] = set()

    try:
        plugins = sorted(
            tuple(discovered_plugins),
            key=lambda item: getattr(getattr(item, "entry", None), "plugin_id", ""),
        )
    except Exception as exc:
        raise ModelToolCatalogError("Installed plugin discovery results are invalid.") from exc

    for discovered in plugins:
        entry = getattr(discovered, "entry", None)
        plugin_id = getattr(entry, "plugin_id", None)
        manifest = getattr(discovered, "manifest", None)
        if (
            getattr(discovered, "status", None) != "installed"
            or not isinstance(plugin_id, str)
            or not isinstance(manifest, Mapping)
        ):
            continue
        plugin = manifest.get("plugin")
        components = manifest.get("components")
        if (
            not isinstance(plugin, Mapping)
            or plugin.get("id") != plugin_id
            or not isinstance(components, list)
        ):
            continue

        for component in components:
            if not isinstance(component, Mapping) or component.get("type") != "tool":
                continue
            component_id = component.get("id")
            actions = component.get("actions")
            if (
                not isinstance(component_id, str)
                or not isinstance(actions, list)
                or not actions
            ):
                continue
            try:
                require_available(plugin_id, component_id, conversation_id)
            except ActionAuthorizationError:
                continue
            except Exception:
                # A readiness/store/manifest error must never make a Tool
                # visible to the model.
                continue

            for action in actions:
                if not isinstance(action, Mapping):
                    continue
                action_id = action.get("id")
                action_name = action.get("name")
                description = action.get("description")
                schema = action.get("input_schema")
                identity = (plugin_id, component_id, action_id)
                if (
                    not isinstance(action_id, str)
                    or not isinstance(action_name, str)
                    or not isinstance(description, str)
                    or not isinstance(schema, Mapping)
                    or identity in seen_identities
                ):
                    continue
                seen_identities.add(identity)
                if len(definitions) >= MAX_MODEL_TOOL_DEFINITIONS:
                    raise ModelToolCatalogError(
                        f"Available actions exceed the {MAX_MODEL_TOOL_DEFINITIONS}-definition limit."
                    )

                function_name = "tool_" + secrets.token_hex(12)
                while function_name in bindings:
                    function_name = "tool_" + secrets.token_hex(12)
                definitions.append({
                    "type": "function",
                    "function": {
                        "name": function_name,
                        "description": f"{action_name}: {description}",
                        "parameters": deepcopy(dict(schema)),
                    },
                })
                bindings[function_name] = ModelToolBinding(
                    plugin_id=plugin_id,
                    component_id=component_id,
                    action_id=action_id,
                )

    return ModelToolCatalog(
        definitions=tuple(definitions),
        _bindings=bindings,
    )


__all__ = [
    "MAX_MODEL_TOOL_DEFINITIONS",
    "ModelToolBinding",
    "ModelToolCatalog",
    "ModelToolCatalogError",
    "build_model_tool_catalog",
]
