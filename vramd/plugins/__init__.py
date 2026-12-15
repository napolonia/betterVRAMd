"""Plugin catalog, manifest, package inspection, and installation contracts."""

from .catalog import PluginCatalog, PluginCatalogError
from .installation import (
    PackageInstallationError,
    PackageInstallationResult,
    default_plugin_root,
    install_package,
)
from .manifest import parse_manifest
from .package import PackageFile, PackageInspectionError, PackageInspectionResult, inspect_package
from .validation import (
    MANIFEST_VERSION,
    ManifestIssue,
    ManifestValidationError,
    validate_manifest,
)

__all__ = [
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
    "default_plugin_root",
    "install_package",
    "inspect_package",
    "parse_manifest",
    "validate_manifest",
]
