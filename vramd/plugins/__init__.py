"""Plugin catalog and declarative manifest contracts."""

from .catalog import PluginCatalog, PluginCatalogError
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
    "PackageInspectionError",
    "PackageInspectionResult",
    "PluginCatalog",
    "PluginCatalogError",
    "inspect_package",
    "parse_manifest",
    "validate_manifest",
]
