"""Plugin catalog, manifest, package inspection, and installation contracts."""

from .catalog import PluginCatalog, PluginCatalogError
from .discovery import (
    DiscoveredPlugin,
    OrphanPluginDirectory,
    PluginDiscoveryError,
    PluginDiscoveryResult,
    discover_installed_plugins,
)
from .installation import (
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
from .transaction import (
    PluginInstallResult,
    PluginInstallTransactionError,
    install_and_register,
)
from .validation import (
    MANIFEST_VERSION,
    ManifestIssue,
    ManifestValidationError,
    validate_manifest,
)

__all__ = [
    "DiscoveredPlugin",
    "OrphanPluginDirectory",
    "PluginDiscoveryError",
    "PluginDiscoveryResult",
    "discover_installed_plugins",
    "PluginInstallResult",
    "PluginInstallTransactionError",
    "install_and_register",
    "MANIFEST_VERSION",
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
