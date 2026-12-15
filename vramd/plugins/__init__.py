"""Plugin catalog, manifest, package inspection, and installation contracts."""

from .catalog import PluginCatalog, PluginCatalogError
from .discovery import (\n    DiscoveredPlugin,\n    OrphanPluginDirectory,\n    PluginDiscoveryError,\n    PluginDiscoveryResult,\n    discover_installed_plugins,\n)\nfrom .installation import (
    PackageInstallationError,
    PackageInstallationResult,
    default_plugin_root,
    install_package,
)
from .manifest import parse_manifest
from .registry import (
    PluginRegistry,
    PluginRegistryEntry,
    PluginRegistryError,
    default_plugin_registry_path,
)
from .package import PackageFile, PackageInspectionError, PackageInspectionResult, inspect_package
from .validation import (
    MANIFEST_VERSION,
    ManifestIssue,
    ManifestValidationError,
    validate_manifest,
)

__all__ = [
    "DiscoveredPlugin",\n    "OrphanPluginDirectory",\n    "PluginDiscoveryError",\n    "PluginDiscoveryResult",\n    "discover_installed_plugins",\n    "MANIFEST_VERSION",
    "ManifestIssue",
    "ManifestValidationError",
    "PackageFile",
    "PackageInstallationError",
    "PackageInstallationResult",
    "PackageInspectionError",
    "PackageInspectionResult",
    "PluginCatalog",
    "PluginCatalogError",
    "PluginRegistry",
    "PluginRegistryEntry",
    "PluginRegistryError",
    "default_plugin_registry_path",
    "default_plugin_root",
    "install_package",
    "inspect_package",
    "parse_manifest",
    "validate_manifest",
]
