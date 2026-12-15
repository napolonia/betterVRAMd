"""JSON Schema validation for Integration configuration contracts.

Schemas are declarative data only. Remote references are rejected so validating
an installed manifest or configuration never performs network access.
"""
from __future__ import annotations

import json
from urllib.parse import unquote
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

MAX_INTEGRATION_SCHEMA_BYTES = 64 * 1024
MAX_INTEGRATION_SCHEMA_NODES = 10_000
MAX_INTEGRATION_SCHEMA_DEPTH = 32


@dataclass(frozen=True)
class ConfigSchemaIssue:
    path: str
    message: str


class ConfigSchemaError(ValueError):
    """An invalid Integration configuration schema or configuration value."""

    def __init__(self, issues: list[ConfigSchemaIssue] | tuple[ConfigSchemaIssue, ...]):
        self.issues = tuple(issues)
        super().__init__("; ".join(f"{issue.path}: {issue.message}" for issue in self.issues))


def _json_copy(value: Any) -> Any:
    try:
        return json.loads(json.dumps(value, ensure_ascii=False, allow_nan=False))
    except (TypeError, ValueError, UnicodeEncodeError, RecursionError) as exc:
        raise ConfigSchemaError([ConfigSchemaIssue("$", "value must contain only JSON-compatible data")]) from exc


def _local_reference_exists(root: Any, reference: str) -> bool:
    if reference == "#":
        return True
    fragment = unquote(reference[1:])
    if fragment.startswith("/"):
        current = root
        for raw_part in fragment[1:].split("/"):
            part = raw_part.replace("~1", "/").replace("~0", "~")
            if isinstance(current, dict) and part in current:
                current = current[part]
            elif isinstance(current, list) and part.isdigit() and int(part) < len(current):
                current = current[int(part)]
            else:
                return False
        return True
    anchor = fragment
    pending = [root]
    while pending:
        current = pending.pop()
        if isinstance(current, dict):
            if current.get("$anchor") == anchor or current.get("$dynamicAnchor") == anchor:
                return True
            pending.extend(child for child in current.values() if isinstance(child, (dict, list)))
        elif isinstance(current, list):
            pending.extend(child for child in current if isinstance(child, (dict, list)))
    return False


def _inspect_schema(value: Any, *, depth: int = 0, counter: list[int] | None = None,
                    path: str = "$") -> list[ConfigSchemaIssue]:
    if counter is None:
        counter = [0]
    counter[0] += 1
    issues: list[ConfigSchemaIssue] = []
    if depth > MAX_INTEGRATION_SCHEMA_DEPTH:
        return [ConfigSchemaIssue(path, f"schema nesting exceeds {MAX_INTEGRATION_SCHEMA_DEPTH}")]
    if counter[0] > MAX_INTEGRATION_SCHEMA_NODES:
        return [ConfigSchemaIssue(path, f"schema exceeds {MAX_INTEGRATION_SCHEMA_NODES} nodes")]
    if isinstance(value, dict):
        for key, child in value.items():
            if not isinstance(key, str):
                issues.append(ConfigSchemaIssue(path, "schema object keys must be strings"))
                continue
            child_path = f"{path}.{key}"
            if key == "$schema" and child != "https://json-schema.org/draft/2020-12/schema":
                issues.append(ConfigSchemaIssue(child_path, "only JSON Schema Draft 2020-12 is supported"))
            if key in {"$ref", "$dynamicRef"}:
                if not isinstance(child, str) or not child.startswith("#"):
                    issues.append(ConfigSchemaIssue(child_path, "only local JSON Schema references beginning with '#' are allowed"))
                elif not _local_reference_exists(_SCHEMA_ROOT[0], child):
                    issues.append(ConfigSchemaIssue(child_path, f"unresolved local JSON Schema reference: {child}"))
            if isinstance(child, (dict, list)):
                issues.extend(_inspect_schema(child, depth=depth + 1, counter=counter, path=child_path))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            if isinstance(child, (dict, list)):
                issues.extend(_inspect_schema(child, depth=depth + 1, counter=counter, path=f"{path}[{index}]"))
    return issues


def validate_config_schema(schema: Any) -> dict[str, Any]:
    """Validate a Draft 2020-12 schema and return an independent JSON copy."""
    if not isinstance(schema, Mapping):
        raise ConfigSchemaError([ConfigSchemaIssue("$", "config_schema must be a JSON Schema object")])
    copied = _json_copy(schema)
    encoded = json.dumps(copied, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
    if len(encoded) > MAX_INTEGRATION_SCHEMA_BYTES:
        raise ConfigSchemaError([ConfigSchemaIssue("$", f"schema exceeds {MAX_INTEGRATION_SCHEMA_BYTES} bytes")])
    global _SCHEMA_ROOT
    _SCHEMA_ROOT = [copied]
    issues = _inspect_schema(copied)
    _SCHEMA_ROOT = [None]
    if issues:
        raise ConfigSchemaError(issues)
    try:
        from jsonschema import Draft202012Validator
        from jsonschema.exceptions import SchemaError
    except ImportError as exc:
        raise ConfigSchemaError([ConfigSchemaIssue("$", "JSON Schema support requires the 'jsonschema' package; install requirements-plugins.txt")]) from exc
    try:
        Draft202012Validator.check_schema(copied)
    except SchemaError as exc:
        location = "$" + "".join(f"[{part!r}]" for part in exc.absolute_path)
        raise ConfigSchemaError([ConfigSchemaIssue(location, exc.message)]) from exc
    return copied


def _instance_json_check(value: Any) -> None:
    try:
        encoded = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError, UnicodeEncodeError, RecursionError) as exc:
        raise ConfigSchemaError([ConfigSchemaIssue("$", "configuration must contain only JSON-compatible values")]) from exc
    if len(encoded) > MAX_INTEGRATION_SCHEMA_BYTES * 16:
        raise ConfigSchemaError([ConfigSchemaIssue("$", "configuration exceeds the 1 MiB validation limit")])


def _pointer(parts: Any) -> str:
    result = ""
    for part in parts:
        token = str(part).replace("~", "~0").replace("/", "~1")
        result += "/" + token
    return result or "$"


def validate_integration_config(schema: Any, config: Any) -> None:
    """Raise ConfigSchemaError when config does not satisfy its Integration schema.

    JSON Schema defaults are annotations and are deliberately not applied or
    written back. Callers remain responsible for choosing default values.
    """
    checked_schema = validate_config_schema(schema)
    _instance_json_check(config)
    try:
        from jsonschema import Draft202012Validator
    except ImportError as exc:
        raise ConfigSchemaError([ConfigSchemaIssue("$", "JSON Schema support requires the 'jsonschema' package; install requirements-plugins.txt")]) from exc
    validator = Draft202012Validator(checked_schema)
    errors = sorted(validator.iter_errors(config), key=lambda error: (list(map(str, error.absolute_path)), error.message))
    if errors:
        raise ConfigSchemaError([
            ConfigSchemaIssue(_pointer(error.absolute_path), error.message)
            for error in errors
        ])
