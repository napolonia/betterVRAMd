"""JSON loading entry point for plugin manifests."""
from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from .validation import MAX_MANIFEST_BYTES, ManifestIssue, ManifestValidationError, validate_manifest


def parse_manifest(source: str | bytes | bytearray | Mapping[str, Any]) -> dict[str, Any]:
    """Parse and validate JSON text/bytes or an already-parsed mapping.

    The returned dictionary is a normalized copy. No plugin code is imported
    or executed and no catalog or filesystem state is changed.
    """
    if isinstance(source, Mapping):
        return validate_manifest(source)
    if isinstance(source, str):
        try:
            encoded = source.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise ManifestValidationError([ManifestIssue("$", "manifest is not valid UTF-8")]) from exc
    elif isinstance(source, (bytes, bytearray)):
        encoded = bytes(source)
    else:
        raise ManifestValidationError([ManifestIssue("$", "manifest input must be JSON text, bytes, or an object")])

    if len(encoded) > MAX_MANIFEST_BYTES:
        raise ManifestValidationError([ManifestIssue("$", f"manifest exceeds the {MAX_MANIFEST_BYTES}-byte size limit")])
    try:
        text = encoded.decode("utf-8")
        payload = json.loads(
            text,
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_non_finite,
        )
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError, RecursionError) as exc:
        raise ManifestValidationError([ManifestIssue("$", f"invalid JSON: {exc}")]) from exc
    return validate_manifest(payload)


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate object key {key!r}")
        result[key] = value
    return result


def _reject_non_finite(value: str) -> None:
    raise ValueError(f"non-standard JSON constant {value!r} is not allowed")
