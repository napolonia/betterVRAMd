"""Strict validation for provider-isolated Python wheel lock files.

Lock files are declarative package data. Parsing never accesses the network,
installs artifacts, imports dependency code, or executes package-authored logic.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import math
import re
from typing import Any

from .wheel_validation import WheelFilenameError, parse_wheel_filename


MAX_PYTHON_LOCKFILE_BYTES = 256 * 1024
MAX_PYTHON_LOCKFILE_DEPTH = 16
MAX_PYTHON_LOCKFILE_ARTIFACTS = 256
MAX_PYTHON_LOCKFILE_TAGS = 64
PYTHON_LOCKFILE_VERSION = 1
PYPI_INDEX_URL = "https://pypi.org"
TARGET_PYTHON_VERSION = (3, 14, 4)

_NAME = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._-]{0,212}[A-Za-z0-9])?$")
_SHA256 = re.compile(r"^[a-f0-9]{64}$")
_REQUIRES_PYTHON_CLAUSE = re.compile(
    r"^(===|==|!=|~=|>=|<=|>|<)\s*([0-9]+(?:\.[0-9]+){0,2})(\.\*)?$"
)


class PythonLockfileError(ValueError):
    """A provider Python wheel lock file is malformed or incompatible."""

    __slots__ = ("code", "path")

    def __init__(self, code: str, message: str, *, path: str | None = None) -> None:
        self.code = code
        self.path = path
        super().__init__(message)


@dataclass(frozen=True, slots=True)
class PythonWheelArtifact:
    """One exact, hash-pinned wheel from the canonical PyPI source."""

    name: str
    version: str
    filename: str
    sha256: str
    requires_python: str | None
    tags: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ValidatedPythonLockfile:
    """Normalized lock metadata; it contains no resolved download URLs."""

    lock_version: int
    source: str
    artifacts: tuple[PythonWheelArtifact, ...]


def _fail(code: str, message: str, path: str | None = None) -> None:
    raise PythonLockfileError(code, message, path=path)


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate object key {key!r}")
        result[key] = value
    return result


def _reject_non_finite(value: str) -> None:
    raise ValueError(f"non-standard JSON constant {value!r} is not allowed")


def _check_json_depth(value: Any, depth: int = 0) -> None:
    if depth > MAX_PYTHON_LOCKFILE_DEPTH:
        _fail("lockfile_too_deep", "lock file exceeds the maximum JSON nesting depth")
    if isinstance(value, dict):
        for key, child in value.items():
            if not isinstance(key, str):
                _fail("lockfile_invalid_json", "lock file object keys must be strings")
            _check_json_depth(child, depth + 1)
    elif isinstance(value, list):
        for child in value:
            _check_json_depth(child, depth + 1)
    elif isinstance(value, float):
        if not math.isfinite(value):
            _fail("lockfile_invalid_json", "lock file must not contain non-finite numbers")
    elif value is None or isinstance(value, (str, bool, int)):
        return
    else:
        _fail("lockfile_invalid_json", "lock file contains a non-JSON value")


def _canonical_name(value: str) -> str:
    return re.sub(r"[-_.]+", "-", value).lower()


def _version_tuple(value: str) -> tuple[int, int, int]:
    parts = [int(item) for item in value.split(".")]
    return tuple((parts + [0, 0, 0])[:3])


def _requires_python_matches(specifier: str | None) -> bool:
    """Evaluate the supported PEP 440 comparison subset for CPython 3.14.4."""
    if specifier is None:
        return True
    if not isinstance(specifier, str) or not specifier or len(specifier) > 256:
        return False
    clauses = [item.strip() for item in specifier.split(",")]
    if any(not clause for clause in clauses):
        return False
    for clause in clauses:
        match = _REQUIRES_PYTHON_CLAUSE.fullmatch(clause)
        if match is None:
            return False
        operator, raw_version, wildcard = match.groups()
        if operator == "===":
            # Arbitrary equality is not useful for a fixed supported runtime.
            return False
        if wildcard and operator not in {"==", "!="}:
            return False
        if operator == "~=" and len(raw_version.split(".")) < 2:
            return False
        expected = _version_tuple(raw_version)
        actual = TARGET_PYTHON_VERSION
        if wildcard:
            prefix = tuple(int(item) for item in raw_version.split("."))
            matched = actual[:len(prefix)] == prefix
            satisfied = matched if operator == "==" else not matched
        elif operator == "~=":
            lower = expected
            parts = list(expected)
            upper_index = len(raw_version.split(".")) - 2
            upper = tuple((parts[:upper_index] + [parts[upper_index] + 1] + [0] * (2 - upper_index))[:3])
            satisfied = actual >= lower and actual < upper
        elif operator == "==":
            satisfied = actual == expected
        elif operator == "!=":
            satisfied = actual != expected
        elif operator == ">=":
            satisfied = actual >= expected
        elif operator == "<=":
            satisfied = actual <= expected
        elif operator == ">":
            satisfied = actual > expected
        else:
            satisfied = actual < expected
        if not satisfied:
            return False
    return True


def validate_python_lockfile(payload: bytes | str | dict[str, Any]) -> ValidatedPythonLockfile:
    """Parse and validate a lock v1 document without performing external work."""
    if isinstance(payload, bytes):
        if len(payload) > MAX_PYTHON_LOCKFILE_BYTES:
            _fail("lockfile_too_large", f"lock file exceeds {MAX_PYTHON_LOCKFILE_BYTES} bytes")
        try:
            text = payload.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise PythonLockfileError("lockfile_invalid_json", "lock file must be UTF-8 JSON") from exc
        try:
            raw = json.loads(
                text,
                object_pairs_hook=_reject_duplicate_keys,
                parse_constant=_reject_non_finite,
            )
        except (json.JSONDecodeError, ValueError, RecursionError) as exc:
            raise PythonLockfileError("lockfile_invalid_json", f"lock file JSON is invalid: {exc}") from exc
    elif isinstance(payload, str):
        try:
            encoded = payload.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise PythonLockfileError("lockfile_invalid_json", "lock file must be valid UTF-8") from exc
        if len(encoded) > MAX_PYTHON_LOCKFILE_BYTES:
            _fail("lockfile_too_large", f"lock file exceeds {MAX_PYTHON_LOCKFILE_BYTES} bytes")
        try:
            raw = json.loads(
                payload,
                object_pairs_hook=_reject_duplicate_keys,
                parse_constant=_reject_non_finite,
            )
        except (json.JSONDecodeError, ValueError, RecursionError) as exc:
            raise PythonLockfileError("lockfile_invalid_json", f"lock file JSON is invalid: {exc}") from exc
    elif isinstance(payload, dict):
        raw = payload
    else:
        _fail("lockfile_invalid_input", "lock file input must be UTF-8 JSON bytes, text, or an object")

    _check_json_depth(raw)
    try:
        encoded = json.dumps(
            raw, ensure_ascii=False, allow_nan=False, separators=(",", ":")
        ).encode("utf-8")
    except (TypeError, ValueError, UnicodeEncodeError, RecursionError) as exc:
        raise PythonLockfileError("lockfile_invalid_json", "lock file contains invalid JSON data") from exc
    if len(encoded) > MAX_PYTHON_LOCKFILE_BYTES:
        _fail("lockfile_too_large", f"lock file exceeds {MAX_PYTHON_LOCKFILE_BYTES} bytes")
    if not isinstance(raw, dict) or set(raw) != {"lock_version", "source", "artifacts"}:
        _fail("lockfile_schema_invalid", "lock file must contain exactly lock_version, source, and artifacts")
    if type(raw["lock_version"]) is not int or raw["lock_version"] != PYTHON_LOCKFILE_VERSION:
        _fail("lockfile_version_unsupported", "lock file version is not supported")
    if raw["source"] != PYPI_INDEX_URL:
        _fail("lockfile_source_unsupported", f"lock file source must be the canonical {PYPI_INDEX_URL} index")
    raw_artifacts = raw["artifacts"]
    if not isinstance(raw_artifacts, list) or len(raw_artifacts) > MAX_PYTHON_LOCKFILE_ARTIFACTS:
        _fail(
            "lockfile_artifact_count",
            f"lock file artifacts must be an array of at most {MAX_PYTHON_LOCKFILE_ARTIFACTS} entries",
        )

    artifacts: list[PythonWheelArtifact] = []
    identities: set[tuple[str, str]] = set()
    filenames: set[str] = set()
    for index, item in enumerate(raw_artifacts):
        path = f"artifacts[{index}]"
        expected_fields = {
            "kind", "name", "version", "filename", "sha256", "requires_python", "tags"
        }
        if not isinstance(item, dict) or set(item) != expected_fields:
            _fail("lockfile_artifact_schema", "artifact has missing or unknown fields", path)
        if item["kind"] != "python-wheel":
            _fail("lockfile_artifact_kind", "artifact kind must be 'python-wheel'", f"{path}.kind")
        name = item["name"]
        if not isinstance(name, str) or not _NAME.fullmatch(name):
            _fail("lockfile_artifact_name", "artifact name is invalid", f"{path}.name")
        canonical_name = _canonical_name(name)
        version = item["version"]
        if not isinstance(version, str) or not version or len(version) > 128:
            _fail("lockfile_artifact_version", "artifact version must be a non-empty bounded string", f"{path}.version")
        filename = item["filename"]
        if not isinstance(filename, str) or len(filename) > 255 or "/" in filename or "\\" in filename:
            _fail("lockfile_artifact_filename", "artifact filename must be a basename", f"{path}.filename")
        try:
            wheel = parse_wheel_filename(filename)
        except WheelFilenameError as exc:
            raise PythonLockfileError(
                "lockfile_artifact_filename", f"wheel filename is invalid or incompatible: {exc}", path=f"{path}.filename"
            ) from exc
        if wheel.distribution != canonical_name or wheel.version != version:
            _fail("lockfile_artifact_identity", "wheel filename does not match declared name and version", path)
        digest = item["sha256"]
        if not isinstance(digest, str) or not _SHA256.fullmatch(digest):
            _fail("lockfile_artifact_sha256", "artifact SHA-256 must be 64 lowercase hexadecimal characters", f"{path}.sha256")
        requires_python = item["requires_python"]
        if requires_python is not None:
            if not isinstance(requires_python, str) or not _requires_python_matches(requires_python):
                _fail(
                    "lockfile_python_incompatible",
                    f"artifact {name}=={version} Requires-Python {requires_python!r} is invalid or excludes CPython {TARGET_PYTHON_VERSION[0]}.{TARGET_PYTHON_VERSION[1]}.{TARGET_PYTHON_VERSION[2]}",
                    f"{path}.requires_python",
                )
        raw_tags = item["tags"]
        if not isinstance(raw_tags, list) or not raw_tags or len(raw_tags) > MAX_PYTHON_LOCKFILE_TAGS:
            _fail("lockfile_artifact_tags", "artifact tags must be a non-empty bounded array", f"{path}.tags")
        if any(not isinstance(tag, str) for tag in raw_tags):
            _fail("lockfile_artifact_tags", "artifact tags must contain only strings", f"{path}.tags")
        if len(set(raw_tags)) != len(raw_tags):
            _fail("lockfile_artifact_tags", "artifact tags must not contain duplicates", f"{path}.tags")
        if set(raw_tags) != set(wheel.tags):
            _fail("lockfile_artifact_tags", "artifact tags must exactly match the wheel filename tags", f"{path}.tags")
        identity = (canonical_name, version)
        if identity in identities:
            _fail("lockfile_artifact_duplicate", "lock file contains more than one wheel for the same package version", path)
        identities.add(identity)
        folded_filename = filename.casefold()
        if folded_filename in filenames:
            _fail("lockfile_artifact_duplicate", "lock file contains a duplicate wheel filename", f"{path}.filename")
        filenames.add(folded_filename)
        artifacts.append(PythonWheelArtifact(
            name=canonical_name,
            version=version,
            filename=filename,
            sha256=digest,
            requires_python=requires_python,
            tags=tuple(sorted(raw_tags)),
        ))

    artifacts.sort(key=lambda artifact: (artifact.name, artifact.version, artifact.filename))
    return ValidatedPythonLockfile(
        lock_version=PYTHON_LOCKFILE_VERSION,
        source=PYPI_INDEX_URL,
        artifacts=tuple(artifacts),
    )


__all__ = [
    "MAX_PYTHON_LOCKFILE_BYTES",
    "MAX_PYTHON_LOCKFILE_DEPTH",
    "MAX_PYTHON_LOCKFILE_ARTIFACTS",
    "MAX_PYTHON_LOCKFILE_TAGS",
    "PYTHON_LOCKFILE_VERSION",
    "PYPI_INDEX_URL",
    "TARGET_PYTHON_VERSION",
    "PythonLockfileError",
    "PythonWheelArtifact",
    "ValidatedPythonLockfile",
    "validate_python_lockfile",
]
