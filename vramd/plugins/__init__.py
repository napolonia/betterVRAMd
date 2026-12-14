"""Plugin catalog and declarative manifest contracts."""

from .catalog import PluginCatalog, PluginCatalogError
from .manifest import parse_manifest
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
    "PluginCatalog",
    "PluginCatalogError",
    "parse_manifest",
    "validate_manifest",
]
