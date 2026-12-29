"""Strict, side-effect-free validation for declarative plugin manifests.

Manifest declarations are untrusted metadata. They never grant permissions,
authorize actions, import plugin code, or establish runtime connections.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from typing import Any

from .config_schema import ConfigSchemaError, validate_config_schema

MANIFEST_VERSION = 2
SUPPORTED_MANIFEST_VERSIONS = frozenset({1, 2})
MAX_MANIFEST_BYTES = 256 * 1024
MAX_JSON_DEPTH = 32
MAX_COMPONENTS = 128
MAX_ACTIONS_PER_TOOL = 128
MAX_DEPENDENCIES = 64
MAX_PERMISSIONS_PER_ACTION = 32

_IDENTIFIER = re.compile(r"^[a-z][a-z0-9._-]{1,63}$")
_PERMISSION = re.compile(r"^[a-z][a-z0-9_-]*(?:\.[a-z][a-z0-9_-]*)+$")
_RUNTIME_ENTRYPOINT = re.compile(r"^[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*\.py$")
_WHEEL_PATH = re.compile(r"^[A-Za-z0-9_-][A-Za-z0-9_.-]*(?:/[A-Za-z0-9_-][A-Za-z0-9_.-]*)*\.whl$")
_SHA256 = re.compile(r"^[a-f0-9]{64}$")
_VERSION = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-((?:0|[1-9]\d*|[0-9A-Za-z-]*[A-Za-z-][0-9A-Za-z-]*)(?:\.(?:0|[1-9]\d*|[0-9A-Za-z-]*[A-Za-z-][0-9A-Za-z-]*))*))?(?:\+([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$")
_PROVIDER_ID = re.compile(r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*(?:\.[a-z][a-z0-9]*(?:-[a-z0-9]+)*)+$")
_LOCKFILE_PATH = re.compile(r"^[A-Za-z0-9_-][A-Za-z0-9_.-]*(?:/[A-Za-z0-9_-][A-Za-z0-9_.-]*)*\.json$")
_RANGE_CLAUSE = re.compile(r"^(>=|<=|>|<|=)(.+)$")
_PROVIDER_KINDS = frozenset({"integration", "service", "python-runtime"})
_PROVIDER_SCOPES = frozenset({"package", "service-instance", "provider-isolated"})
_REQUIREMENT_KINDS = _PROVIDER_KINDS | {"application-capability"}
_REQUIREMENT_SCOPES = _PROVIDER_SCOPES | {"application"}
_SELECTION_POLICIES = frozenset({"reuse-compatible", "dedicated", "user-selected"})
_INTEGRATION_ADAPTER_TYPES = frozenset({"builtin", "http.api", "mcp.stdio"})


class ManifestIssue:
    """One actionable manifest validation issue."""

    __slots__ = ("path", "message")

    def __init__(self, path: str, message: str):
        self.path = path
        self.message = message

    def __repr__(self) -> str:
        return f"ManifestIssue(path={self.path!r}, message={self.message!r})"

    def __eq__(self, other: object) -> bool:
        return (
            isinstance(other, ManifestIssue)
            and self.path == other.path
            and self.message == other.message
        )


class ManifestValidationError(ValueError):
    """Raised when a manifest is malformed or violates the contract."""

    def __init__(self, issues: list[ManifestIssue]):
        self.issues = tuple(issues)
        super().__init__("; ".join(f"{item.path}: {item.message}" for item in issues))


def _check_depth(value: Any, depth: int = 0) -> bool:
    if depth > MAX_JSON_DEPTH:
        return False
    if isinstance(value, Mapping):
        return all(isinstance(key, str) and _check_depth(item, depth + 1)
                   for key, item in value.items())
    if isinstance(value, list):
        return all(_check_depth(item, depth + 1) for item in value)
    if isinstance(value, tuple):
        return False
    return True


def _is_text(value: Any, *, minimum: int = 1, maximum: int = 200) -> bool:
    return isinstance(value, str) and minimum <= len(value.strip()) <= maximum


def _is_choice(value: Any, choices: set[str] | frozenset[str]) -> bool:
    return isinstance(value, str) and value in choices


def _unknown_fields(value: dict[str, Any], allowed: set[str], path: str,
                    issues: list[ManifestIssue]) -> None:
    for key in sorted(set(value) - allowed):
        issues.append(ManifestIssue(f"{path}.{key}", "unknown field"))


def _required_text(value: dict[str, Any], key: str, path: str,
                   issues: list[ManifestIssue], *, maximum: int = 200) -> str | None:
    item = value.get(key)
    if not _is_text(item, maximum=maximum):
        issues.append(ManifestIssue(f"{path}.{key}", f"must be a non-empty string of at most {maximum} characters"))
        return None
    return item.strip()



def _valid_version_range(value: Any) -> bool:
    if not isinstance(value, str) or not value or len(value) > 256:
        return False
    clauses = value.split()
    if not clauses or len(clauses) > 4 or " ".join(clauses) != value:
        return False
    operators: set[str] = set()
    for clause in clauses:
        match = _RANGE_CLAUSE.fullmatch(clause)
        if match is None or not _VERSION.fullmatch(match.group(2)) or match.group(1) in operators:
            return False
        operators.add(match.group(1))
    return True


def _validate_provider_metadata(
    raw: dict[str, Any], component_type: str, path: str,
    issues: list[ManifestIssue], declared_provider_ids: set[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    provides: list[dict[str, Any]] = []
    requires: list[dict[str, Any]] = []
    raw_provides = raw.get("provides", [])
    if not isinstance(raw_provides, list) or len(raw_provides) > 16:
        issues.append(ManifestIssue(f"{path}.provides", "must be an array of at most 16 provider declarations"))
        raw_provides = []
    for index, provider in enumerate(raw_provides):
        p = f"{path}.provides[{index}]"
        if not isinstance(provider, dict):
            issues.append(ManifestIssue(p, "must be an object"))
            continue
        _unknown_fields(provider, {"id", "version", "kind", "coexistence", "scope", "instances", "provisioning"}, p, issues)
        pid = _required_text(provider, "id", p, issues, maximum=160)
        if pid is not None:
            if not _PROVIDER_ID.fullmatch(pid):
                issues.append(ManifestIssue(f"{p}.id", "must be a lowercase reverse-domain provider identifier"))
            if pid in declared_provider_ids:
                issues.append(ManifestIssue(f"{p}.id", "duplicate provider identifier in this manifest"))
            declared_provider_ids.add(pid)
        ver = _required_text(provider, "version", p, issues, maximum=64)
        if ver is not None and not _VERSION.fullmatch(ver):
            issues.append(ManifestIssue(f"{p}.version", "must be a semantic version such as 1.2.3"))
        kind = provider.get("kind")
        if not _is_choice(kind, _PROVIDER_KINDS):
            issues.append(ManifestIssue(f"{p}.kind", "must be 'integration', 'service', or 'python-runtime'"))
        coexist = provider.get("coexistence")
        if not _is_choice(coexist, {"singleton", "side-by-side"}):
            issues.append(ManifestIssue(f"{p}.coexistence", "must be 'singleton' or 'side-by-side'"))
        scope = provider.get("scope")
        if not _is_choice(scope, _PROVIDER_SCOPES):
            issues.append(ManifestIssue(f"{p}.scope", "must be 'package', 'service-instance', or 'provider-isolated'"))

        instances = provider.get("instances")
        norm_instances = None
        if _is_choice(kind, {"integration", "service"}):
            if not isinstance(instances, dict):
                issues.append(ManifestIssue(f"{p}.instances", "must declare instance cardinality and sharing"))
            else:
                _unknown_fields(instances, {"cardinality", "sharing"}, f"{p}.instances", issues)
                cardinality, sharing = instances.get("cardinality"), instances.get("sharing")
                if not _is_choice(cardinality, {"single", "multiple"}):
                    issues.append(ManifestIssue(f"{p}.instances.cardinality", "must be 'single' or 'multiple'"))
                if not _is_choice(sharing, {"shared", "dedicated"}):
                    issues.append(ManifestIssue(f"{p}.instances.sharing", "must be 'shared' or 'dedicated'"))
                if _is_choice(cardinality, {"single", "multiple"}) and _is_choice(sharing, {"shared", "dedicated"}):
                    norm_instances = {"cardinality": cardinality, "sharing": sharing}
        elif "instances" in provider:
            issues.append(ManifestIssue(f"{p}.instances", "is only valid for integration and service providers"))

        provisioning = provider.get("provisioning")
        norm_provisioning = None
        if not isinstance(provisioning, dict):
            issues.append(ManifestIssue(f"{p}.provisioning", "must declare a supported provisioning strategy"))
        else:
            _unknown_fields(provisioning, {"strategy", "lockfile", "requirements", "archive"}, f"{p}.provisioning", issues)
            strategy = provisioning.get("strategy")
            expected = {
                "integration": ("package-payload", "package"),
                "service": ("managed-service", "service-instance"),
                "python-runtime": ("python-wheel-set", "provider-isolated"),
            }.get(kind if isinstance(kind, str) else None)
            strategy_ok = (
                expected is not None and strategy == expected[0]
            ) or (kind == "service" and strategy == "managed-service-archive")
            if not strategy_ok:
                allowed = {"integration": "'package-payload'", "service": "'managed-service' or 'managed-service-archive'", "python-runtime": "'python-wheel-set'"}.get(kind if isinstance(kind, str) else None, "a strategy compatible with the provider kind")
                issues.append(ManifestIssue(f"{p}.provisioning.strategy", f"must be {allowed}"))
            lockfile = provisioning.get("lockfile")
            requirements = provisioning.get("requirements")
            if strategy == "python-wheel-set":
                valid_lockfile = (
                    isinstance(lockfile, str)
                    and _LOCKFILE_PATH.fullmatch(lockfile) is not None
                    and not any(x in {".", ".."} for x in lockfile.split("/"))
                )
                valid_requirements = (
                    isinstance(requirements, str)
                    and re.fullmatch(
                        r"[A-Za-z0-9_-][A-Za-z0-9_.-]*(?:/[A-Za-z0-9_-][A-Za-z0-9_.-]*)*\.txt",
                        requirements,
                    ) is not None
                    and not any(x in {".", ".."} for x in requirements.split("/"))
                )
                if not valid_lockfile:
                    issues.append(ManifestIssue(f"{p}.provisioning.lockfile", "must be a safe package-relative JSON lock-file path"))
                if requirements is not None and not valid_requirements:
                    issues.append(ManifestIssue(f"{p}.provisioning.requirements", "must be a safe package-relative requirements file path"))
                if "archive" in provisioning:
                    issues.append(ManifestIssue(f"{p}.provisioning.archive", "is not valid with python-wheel-set"))
                if valid_lockfile and (requirements is None or valid_requirements):
                    norm_provisioning = {"strategy": strategy, "lockfile": lockfile}
                    if valid_requirements:
                        norm_provisioning["requirements"] = requirements
            elif strategy == "managed-service-archive":
                archive = provisioning.get("archive")
                if "lockfile" in provisioning:
                    issues.append(ManifestIssue(f"{p}.provisioning.lockfile", "is only valid with python-wheel-set"))
                if not isinstance(archive, dict):
                    issues.append(ManifestIssue(f"{p}.provisioning.archive", "must declare a pinned source archive"))
                else:
                    _unknown_fields(archive, {"url", "sha256", "revision", "strip_prefix", "generated_files"}, f"{p}.provisioning.archive", issues)
                    url = archive.get("url")
                    digest = archive.get("sha256")
                    revision = archive.get("revision")
                    strip_prefix = archive.get("strip_prefix")
                    valid_url = isinstance(url, str) and url.startswith("https://") and len(url) <= 2048
                    valid_digest = isinstance(digest, str) and _SHA256.fullmatch(digest) is not None
                    valid_revision = isinstance(revision, str) and 7 <= len(revision) <= 64 and re.fullmatch(r"[a-f0-9]+", revision) is not None
                    valid_prefix = (
                        isinstance(strip_prefix, str) and 1 <= len(strip_prefix) <= 512
                        and not strip_prefix.startswith("/") and "\\" not in strip_prefix
                        and all(part not in {"", ".", ".."} for part in strip_prefix.split("/"))
                    )
                    if not valid_url:
                        issues.append(ManifestIssue(f"{p}.provisioning.archive.url", "must be a bounded HTTPS URL"))
                    if not valid_digest:
                        issues.append(ManifestIssue(f"{p}.provisioning.archive.sha256", "must be a lowercase SHA-256 digest"))
                    if not valid_revision:
                        issues.append(ManifestIssue(f"{p}.provisioning.archive.revision", "must be a hexadecimal source revision"))
                    if not valid_prefix:
                        issues.append(ManifestIssue(f"{p}.provisioning.archive.strip_prefix", "must be a safe relative archive directory prefix"))
                    generated_files = archive.get("generated_files")
                    normalized_generated_files = []
                    generated_paths: set[str] = set()
                    generated_files_valid = generated_files is None
                    if generated_files is not None:
                        generated_files_valid = isinstance(generated_files, list) and len(generated_files) <= 32
                        total_generated_bytes = 0
                        if not generated_files_valid:
                            issues.append(ManifestIssue(f"{p}.provisioning.archive.generated_files", "must be an array of at most 32 files"))
                        else:
                            for file_index, generated in enumerate(generated_files):
                                file_path = f"{p}.provisioning.archive.generated_files[{file_index}]"
                                if not isinstance(generated, dict) or set(generated) != {"path", "content", "sha256"}:
                                    issues.append(ManifestIssue(file_path, "must contain only path, content, and sha256"))
                                    generated_files_valid = False
                                    continue
                                target_path = generated.get("path")
                                content = generated.get("content")
                                file_digest = generated.get("sha256")
                                valid_path = (
                                    isinstance(target_path, str) and 1 <= len(target_path) <= 1024
                                    and not target_path.startswith("/") and "\\" not in target_path
                                    and all(
                                        part not in {"", ".", ".."}
                                        and re.fullmatch(r"[A-Za-z0-9_.-]+", part) is not None
                                        for part in target_path.split("/")
                                    )
                                    and target_path != ".bettervramd-service-provider.json"
                                )
                                valid_content = isinstance(content, str) and len(content) <= 65536
                                valid_file_digest = isinstance(file_digest, str) and _SHA256.fullmatch(file_digest) is not None
                                if valid_content:
                                    encoded_content = content.encode("utf-8")
                                    total_generated_bytes += len(encoded_content)
                                    if valid_file_digest and hashlib.sha256(encoded_content).hexdigest() != file_digest:
                                        issues.append(ManifestIssue(f"{file_path}.sha256", "does not match the generated file content"))
                                        generated_files_valid = False
                                else:
                                    encoded_content = b""
                                if valid_path and target_path in generated_paths:
                                    issues.append(ManifestIssue(f"{file_path}.path", "duplicates another generated file path"))
                                    valid_path = False
                                if valid_path:
                                    generated_paths.add(target_path)
                                if not valid_path:
                                    issues.append(ManifestIssue(f"{file_path}.path", "must be a safe, unique relative source path"))
                                if not valid_content:
                                    issues.append(ManifestIssue(f"{file_path}.content", "must be UTF-8 text no longer than 65536 characters"))
                                if not valid_file_digest:
                                    issues.append(ManifestIssue(f"{file_path}.sha256", "must be a lowercase SHA-256 digest"))
                                if not (valid_path and valid_content and valid_file_digest):
                                    generated_files_valid = False
                                normalized_generated_files.append({
                                    "path": target_path, "content": content, "sha256": file_digest,
                                })
                            if total_generated_bytes > 262144:
                                issues.append(ManifestIssue(f"{p}.provisioning.archive.generated_files", "combined generated file content exceeds 262144 bytes"))
                                generated_files_valid = False
                    if valid_url and valid_digest and valid_revision and valid_prefix and generated_files_valid:
                        normalized_archive = {
                            "url": url, "sha256": digest,
                            "revision": revision, "strip_prefix": strip_prefix,
                        }
                        if generated_files is not None:
                            normalized_archive["generated_files"] = normalized_generated_files
                        norm_provisioning = {"strategy": strategy, "archive": normalized_archive}
            else:
                if "lockfile" in provisioning:
                    issues.append(ManifestIssue(f"{p}.provisioning.lockfile", "is only valid with python-wheel-set"))
                if "archive" in provisioning:
                    issues.append(ManifestIssue(f"{p}.provisioning.archive", "is only valid with managed-service-archive"))
                if isinstance(strategy, str):
                    norm_provisioning = {"strategy": strategy}

        expected_scope = {"integration": "package", "service": "service-instance", "python-runtime": "provider-isolated", "application-capability": "application"}.get(kind if isinstance(kind, str) else None)
        if expected_scope is not None and scope != expected_scope:
            issues.append(ManifestIssue(f"{p}.scope", f"must be '{expected_scope}' for a {kind} provider"))
        if _is_choice(kind, {"integration", "service"}) and component_type != kind:
            issues.append(ManifestIssue(f"{p}.kind", f"a {kind} provider must be declared by a {kind} component"))
        if kind == "python-runtime" and not _is_choice(component_type, {"integration", "service"}):
            issues.append(ManifestIssue(f"{p}.kind", "a python-runtime provider must be declared by an integration or service component"))
        if (
            pid is not None and _PROVIDER_ID.fullmatch(pid)
            and ver is not None and _VERSION.fullmatch(ver)
            and _is_choice(kind, _PROVIDER_KINDS) and _is_choice(coexist, {"singleton", "side-by-side"})
            and _is_choice(scope, _PROVIDER_SCOPES) and norm_provisioning is not None
            and (kind == "python-runtime" or norm_instances is not None)
        ):
            item: dict[str, Any] = {"id": pid, "version": ver, "kind": kind, "coexistence": coexist, "scope": scope, "provisioning": norm_provisioning}
            if norm_instances is not None:
                item["instances"] = norm_instances
            provides.append(item)

    raw_requires = raw.get("requires", [])
    if not isinstance(raw_requires, list) or len(raw_requires) > MAX_DEPENDENCIES:
        issues.append(ManifestIssue(f"{path}.requires", f"must be an array of at most {MAX_DEPENDENCIES} provider requirements"))
        raw_requires = []
    seen_ids: set[str] = set()
    seen_providers: set[str] = set()
    for index, req in enumerate(raw_requires):
        p = f"{path}.requires[{index}]"
        if not isinstance(req, dict):
            issues.append(ManifestIssue(p, "must be an object"))
            continue
        _unknown_fields(req, {"id", "provider", "version", "kind", "scopes", "selection", "optional"}, p, issues)
        rid = _required_text(req, "id", p, issues, maximum=64)
        if rid is not None:
            if not _IDENTIFIER.fullmatch(rid):
                issues.append(ManifestIssue(f"{p}.id", "must be a lowercase stable identifier"))
            if rid in seen_ids:
                issues.append(ManifestIssue(f"{p}.id", "duplicate requirement identifier"))
            seen_ids.add(rid)
        pid = _required_text(req, "provider", p, issues, maximum=160)
        if pid is not None:
            if not _PROVIDER_ID.fullmatch(pid):
                issues.append(ManifestIssue(f"{p}.provider", "must be a lowercase reverse-domain provider identifier"))
            if pid in seen_providers:
                issues.append(ManifestIssue(f"{p}.provider", "duplicate provider requirement in this component"))
            seen_providers.add(pid)
        version_range = req.get("version")
        if not _valid_version_range(version_range):
            issues.append(ManifestIssue(f"{p}.version", "must be one to four space-separated SemVer comparator clauses using =, >, >=, <, or <="))
        kind = req.get("kind")
        if not _is_choice(kind, _REQUIREMENT_KINDS):
            issues.append(ManifestIssue(f"{p}.kind", "must be 'integration', 'service', 'python-runtime', or 'application-capability'"))
        scopes = req.get("scopes")
        norm_scopes: list[str] = []
        if not isinstance(scopes, list) or not scopes or len(scopes) > len(_REQUIREMENT_SCOPES):
            issues.append(ManifestIssue(f"{p}.scopes", "must be a non-empty array of supported provider scopes"))
            scopes = []
        for scope_index, item_scope in enumerate(scopes):
            if not _is_choice(item_scope, _REQUIREMENT_SCOPES):
                issues.append(ManifestIssue(f"{p}.scopes[{scope_index}]", "unsupported provider scope"))
            elif item_scope in norm_scopes:
                issues.append(ManifestIssue(f"{p}.scopes[{scope_index}]", "duplicate provider scope"))
            else:
                norm_scopes.append(item_scope)
        expected_scope = {"integration": "package", "service": "service-instance", "python-runtime": "provider-isolated", "application-capability": "application"}.get(kind if isinstance(kind, str) else None)
        if expected_scope is not None and expected_scope not in norm_scopes:
            issues.append(ManifestIssue(f"{p}.scopes", f"must include '{expected_scope}' for a {kind} requirement"))
        selection = req.get("selection")
        if not _is_choice(selection, _SELECTION_POLICIES):
            issues.append(ManifestIssue(f"{p}.selection", "must be 'reuse-compatible', 'dedicated', or 'user-selected'"))
        if kind == "application-capability" and selection != "reuse-compatible":
            issues.append(ManifestIssue(f"{p}.selection", "application capabilities must use 'reuse-compatible' selection"))
        optional = req.get("optional", False)
        if type(optional) is not bool:
            issues.append(ManifestIssue(f"{p}.optional", "must be a boolean when present"))
        if (
            rid is not None and _IDENTIFIER.fullmatch(rid)
            and pid is not None and _PROVIDER_ID.fullmatch(pid)
            and _valid_version_range(version_range) and _is_choice(kind, _REQUIREMENT_KINDS)
            and norm_scopes and _is_choice(selection, _SELECTION_POLICIES) and type(optional) is bool
            and (kind != "application-capability" or selection == "reuse-compatible")
        ):
            requires.append({"id": rid, "provider": pid, "version": version_range, "kind": kind, "scopes": norm_scopes, "selection": selection, "optional": optional})
    return provides, requires


def validate_manifest(payload: Any) -> dict[str, Any]:
    """Validate and return a normalized copy of a parsed manifest mapping."""
    issues: list[ManifestIssue] = []
    if not isinstance(payload, Mapping):
        raise ManifestValidationError([ManifestIssue("$", "manifest must be a JSON object")])
    try:
        encoded = json.dumps(
            payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")
        ).encode("utf-8")
    except (TypeError, ValueError, UnicodeEncodeError, RecursionError) as exc:
        raise ManifestValidationError([ManifestIssue("$", "manifest must contain only JSON-compatible values and string object keys")]) from exc
    if len(encoded) > MAX_MANIFEST_BYTES:
        raise ManifestValidationError([ManifestIssue("$", f"manifest exceeds the {MAX_MANIFEST_BYTES}-byte size limit")])
    if not _check_depth(payload):
        raise ManifestValidationError([ManifestIssue("$", f"maximum JSON nesting depth is {MAX_JSON_DEPTH}, or input contains a non-JSON object type or a non-string object key")])
    if not all(isinstance(key, str) for key in payload):
        raise ManifestValidationError([ManifestIssue("$", "object keys must be strings")])

    root = dict(payload)
    _unknown_fields(root, {"manifest_version", "plugin", "components", "runtime"}, "$", issues)
    version = root.get("manifest_version")
    if type(version) is not int or version not in SUPPORTED_MANIFEST_VERSIONS:
        issues.append(ManifestIssue("$.manifest_version", "unsupported manifest version; expected 1 or 2"))

    plugin = root.get("plugin")
    plugin_id: str | None = None
    if not isinstance(plugin, dict):
        issues.append(ManifestIssue("$.plugin", "must be an object"))
        plugin = {}
    _unknown_fields(plugin, {"id", "name", "version", "description", "publisher"}, "$.plugin", issues)
    plugin_id = _required_text(plugin, "id", "$.plugin", issues, maximum=64)
    if plugin_id is not None and not _IDENTIFIER.fullmatch(plugin_id):
        issues.append(ManifestIssue("$.plugin.id", "must be a lowercase stable identifier (2-64 characters)"))
    name = _required_text(plugin, "name", "$.plugin", issues, maximum=80)
    package_version = _required_text(plugin, "version", "$.plugin", issues, maximum=64)
    if package_version is not None and not _VERSION.fullmatch(package_version):
        issues.append(ManifestIssue("$.plugin.version", "must be a semantic version such as 1.2.3"))
    for optional in ("description", "publisher"):
        if optional in plugin and not _is_text(plugin[optional], minimum=0, maximum=500 if optional == "description" else 120):
            issues.append(ManifestIssue(f"$.plugin.{optional}", "must be a string within the allowed length"))

    runtime = root.get("runtime")
    normalized_runtime: dict[str, str] | None = None
    if "runtime" in root:
        if not isinstance(runtime, dict):
            issues.append(ManifestIssue("$.runtime", "must be an object"))
        else:
            _unknown_fields(runtime, {"kind", "entrypoint"}, "$.runtime", issues)
            kind = runtime.get("kind")
            entrypoint = runtime.get("entrypoint")
            if kind != "python":
                issues.append(ManifestIssue("$.runtime.kind", "must be 'python'"))
            if not isinstance(entrypoint, str) or not _RUNTIME_ENTRYPOINT.fullmatch(entrypoint):
                issues.append(ManifestIssue(
                    "$.runtime.entrypoint",
                    "must be a package-relative Python file path using forward slashes and safe path segments",
                ))
            else:
                normalized_runtime = {"kind": "python", "entrypoint": entrypoint}

    components = root.get("components")
    if not isinstance(components, list):
        issues.append(ManifestIssue("$.components", "must be an array"))
        components = []
    elif not components:
        issues.append(ManifestIssue("$.components", "must contain at least one Tool, Integration, or Service component"))
    elif len(components) > MAX_COMPONENTS:
        issues.append(ManifestIssue("$.components", f"must contain no more than {MAX_COMPONENTS} components"))

    component_ids: set[str] = set()
    declared_provider_ids: set[str] = set()
    normalized_components: list[dict[str, Any]] = []
    for index, raw in enumerate(components[:MAX_COMPONENTS]):
        path = f"$.components[{index}]"
        if not isinstance(raw, dict):
            issues.append(ManifestIssue(path, "must be an object"))
            continue
        component_type = raw.get("type")
        common = {"id", "type", "name", "description", "dependencies"}
        if version == 2:
            common |= {"provides", "requires"}
        if component_type == "tool":
            allowed = common | {"actions", "config_schema", "summary_enabled"}
        elif component_type == "integration":
            allowed = common | {"integration_type", "adapter_type", "config_schema", "runtime"}
        elif component_type == "service":
            allowed = common | {"runtime"}
        else:
            allowed = common
            issues.append(ManifestIssue(f"{path}.type", "must be 'tool', 'integration', or 'service'"))
        _unknown_fields(raw, allowed, path, issues)
        component_id = _required_text(raw, "id", path, issues, maximum=64)
        if component_id is not None:
            if not _IDENTIFIER.fullmatch(component_id):
                issues.append(ManifestIssue(f"{path}.id", "must be a lowercase stable identifier (2-64 characters)"))
            if component_id in component_ids:
                issues.append(ManifestIssue(f"{path}.id", "duplicate component identifier"))
            component_ids.add(component_id)
        component_name = _required_text(raw, "name", path, issues, maximum=80)
        description = raw.get("description")
        if not _is_text(description, maximum=500):
            issues.append(ManifestIssue(f"{path}.description", "must be a non-empty string of at most 500 characters"))
            description = ""
        dependencies = raw.get("dependencies")
        normalized_dependencies: list[dict[str, str]] = []
        if "dependencies" not in raw:
            issues.append(ManifestIssue(f"{path}.dependencies", "field is required; use an empty array when there are no dependencies"))
            dependencies = []
        if not isinstance(dependencies, list) or len(dependencies) > MAX_DEPENDENCIES:
            issues.append(ManifestIssue(f"{path}.dependencies", f"must be an array of at most {MAX_DEPENDENCIES} references"))
            dependencies = []
        seen_dependencies: set[tuple[str, str]] = set()
        for dep_index, dependency in enumerate(dependencies):
            dep_path = f"{path}.dependencies[{dep_index}]"
            if not isinstance(dependency, dict) or set(dependency) != {"plugin_id", "component_id"}:
                issues.append(ManifestIssue(dep_path, "must contain exactly plugin_id and component_id"))
                continue
            dep_plugin, dep_component = dependency["plugin_id"], dependency["component_id"]
            if not isinstance(dep_plugin, str) or not _IDENTIFIER.fullmatch(dep_plugin):
                issues.append(ManifestIssue(f"{dep_path}.plugin_id", "invalid plugin identifier"))
                continue
            if not isinstance(dep_component, str) or not _IDENTIFIER.fullmatch(dep_component):
                issues.append(ManifestIssue(f"{dep_path}.component_id", "invalid component identifier"))
                continue
            pair = (dep_plugin, dep_component)
            if pair in seen_dependencies:
                issues.append(ManifestIssue(dep_path, "duplicate dependency reference"))
            seen_dependencies.add(pair)
            normalized_dependencies.append({"plugin_id": dep_plugin, "component_id": dep_component})

        normalized: dict[str, Any] = {
            "id": component_id,
            "type": component_type,
            "name": component_name,
            "description": description.strip() if isinstance(description, str) else "",
            "dependencies": normalized_dependencies,
        }
        if component_type == "tool":
            summary_enabled = raw.get("summary_enabled", False)
            if type(summary_enabled) is not bool:
                issues.append(ManifestIssue(
                    f"{path}.summary_enabled",
                    "must be a boolean when declared",
                ))
                summary_enabled = False
            normalized["summary_enabled"] = summary_enabled
        if version == 2:
            normalized_provides, normalized_requires = _validate_provider_metadata(
                raw, component_type, path, issues, declared_provider_ids
            )
            normalized["provides"] = normalized_provides
            normalized["requires"] = normalized_requires
        if component_type == "tool":
            actions = raw.get("actions")
            if not isinstance(actions, list) or not actions or len(actions) > MAX_ACTIONS_PER_TOOL:
                issues.append(ManifestIssue(f"{path}.actions", f"must be a non-empty array of at most {MAX_ACTIONS_PER_TOOL} actions"))
                actions = []
            action_ids: set[str] = set()
            normalized_actions: list[dict[str, Any]] = []
            for action_index, action in enumerate(actions):
                action_path = f"{path}.actions[{action_index}]"
                if not isinstance(action, dict):
                    issues.append(ManifestIssue(action_path, "must be an object"))
                    continue
                _unknown_fields(action, {"id", "name", "description", "permissions", "input_schema", "integration"}, action_path, issues)
                action_id = _required_text(action, "id", action_path, issues, maximum=64)
                if action_id is not None:
                    if not _IDENTIFIER.fullmatch(action_id):
                        issues.append(ManifestIssue(f"{action_path}.id", "invalid action identifier"))
                    if action_id in action_ids:
                        issues.append(ManifestIssue(f"{action_path}.id", "duplicate action identifier"))
                    action_ids.add(action_id)
                action_name = _required_text(action, "name", action_path, issues, maximum=80)
                action_description = _required_text(
                    action, "description", action_path, issues, maximum=500
                )
                permissions = action.get("permissions")
                if not isinstance(permissions, list) or len(permissions) > MAX_PERMISSIONS_PER_ACTION:
                    issues.append(ManifestIssue(f"{action_path}.permissions", f"must be an array of at most {MAX_PERMISSIONS_PER_ACTION} permission identifiers"))
                    permissions = []
                normalized_permissions: list[str] = []
                for permission_index, permission in enumerate(permissions):
                    if not isinstance(permission, str) or not _PERMISSION.fullmatch(permission):
                        issues.append(ManifestIssue(f"{action_path}.permissions[{permission_index}]", "invalid permission identifier"))
                    elif permission in normalized_permissions:
                        issues.append(ManifestIssue(f"{action_path}.permissions[{permission_index}]", "duplicate permission identifier"))
                    else:
                        normalized_permissions.append(permission)
                input_schema = {"type": "object", "properties": {}, "additionalProperties": False}
                if "input_schema" in action:
                    try:
                        input_schema = validate_config_schema(action["input_schema"])
                    except ConfigSchemaError as exc:
                        for schema_issue in exc.issues:
                            suffix = schema_issue.path[1:] if schema_issue.path.startswith("$") else "." + schema_issue.path
                            issues.append(ManifestIssue(f"{action_path}.input_schema{suffix}", schema_issue.message))
                normalized_action = {
                    "id": action_id,
                    "name": action_name,
                    "description": action_description or "",
                    "permissions": normalized_permissions,
                    "input_schema": input_schema,
                }
                integration_target = action.get("integration")
                if integration_target is not None:
                    integration_path = f"{action_path}.integration"
                    if not isinstance(integration_target, dict) or set(integration_target) != {"plugin_id", "component_id", "tool"}:
                        issues.append(ManifestIssue(integration_path, "must contain exactly plugin_id, component_id, and tool"))
                    else:
                        target_plugin = integration_target.get("plugin_id")
                        target_component = integration_target.get("component_id")
                        target_tool = integration_target.get("tool")
                        if not isinstance(target_plugin, str) or not _IDENTIFIER.fullmatch(target_plugin):
                            issues.append(ManifestIssue(f"{integration_path}.plugin_id", "invalid plugin identifier"))
                        if not isinstance(target_component, str) or not _IDENTIFIER.fullmatch(target_component):
                            issues.append(ManifestIssue(f"{integration_path}.component_id", "invalid component identifier"))
                        if not isinstance(target_tool, str) or not target_tool.strip() or len(target_tool) > 128:
                            issues.append(ManifestIssue(f"{integration_path}.tool", "must be a non-empty MCP tool name of at most 128 characters"))
                        if (
                            isinstance(target_plugin, str) and isinstance(target_component, str)
                            and (target_plugin, target_component) not in seen_dependencies
                        ):
                            issues.append(ManifestIssue(integration_path, "must target an Integration declared as a component dependency"))
                        if (
                            isinstance(target_plugin, str) and _IDENTIFIER.fullmatch(target_plugin)
                            and isinstance(target_component, str) and _IDENTIFIER.fullmatch(target_component)
                            and isinstance(target_tool, str) and target_tool.strip() and len(target_tool) <= 128
                            and (target_plugin, target_component) in seen_dependencies
                        ):
                            normalized_action["integration"] = {
                                "plugin_id": target_plugin,
                                "component_id": target_component,
                                "tool": target_tool,
                            }
                normalized_actions.append(normalized_action)
            normalized["actions"] = normalized_actions
            if "config_schema" in raw:
                try:
                    normalized["config_schema"] = validate_config_schema(raw["config_schema"])
                except ConfigSchemaError as exc:
                    for schema_issue in exc.issues:
                        suffix = schema_issue.path[1:] if schema_issue.path.startswith("$") else "." + schema_issue.path
                        issues.append(ManifestIssue(f"{path}.config_schema{suffix}", schema_issue.message))
        elif component_type in ("integration", "service"):
            if component_type == "integration":
                integration_type = _required_text(raw, "integration_type", path, issues, maximum=80)
                if integration_type is not None and not _IDENTIFIER.fullmatch(integration_type):
                    issues.append(ManifestIssue(f"{path}.integration_type", "must be a lowercase stable identifier"))
                normalized["integration_type"] = integration_type
                # Manifests predating adapter_type used the only implemented
                # Integration transport. Preserve that behavior explicitly;
                # new non-MCP Integrations must declare their adapter.
                adapter_type = raw.get("adapter_type", "mcp.stdio")
                if not _is_choice(adapter_type, _INTEGRATION_ADAPTER_TYPES):
                    issues.append(ManifestIssue(
                        f"{path}.adapter_type",
                        "must be 'builtin', 'http.api', or 'mcp.stdio'",
                    ))
                    adapter_type = "mcp.stdio"
                normalized["adapter_type"] = adapter_type
                if adapter_type in {"builtin", "http.api"} and "runtime" in raw:
                    issues.append(ManifestIssue(
                        f"{path}.runtime",
                        "is not valid for application-hosted Integration adapters",
                    ))
            elif "runtime" not in raw:
                issues.append(ManifestIssue(f"{path}.runtime", "service components must declare a package-owned Python runtime"))

            if "runtime" in raw:
                component_runtime = raw["runtime"]
                runtime_path = f"{path}.runtime"
                normalized_component_runtime: dict[str, Any] | None = None
                if not isinstance(component_runtime, dict):
                    issues.append(ManifestIssue(runtime_path, "must be an object"))
                else:
                    _unknown_fields(
                        component_runtime,
                        {"kind", "entrypoint", "wheels"},
                        runtime_path,
                        issues,
                    )
                    if component_runtime.get("kind") != "python":
                        issues.append(ManifestIssue(f"{runtime_path}.kind", "must be 'python'"))
                    entrypoint = component_runtime.get("entrypoint")
                    if not isinstance(entrypoint, str) or not _RUNTIME_ENTRYPOINT.fullmatch(entrypoint):
                        issues.append(ManifestIssue(
                            f"{runtime_path}.entrypoint",
                            "must be a package-relative Python file path using forward slashes and safe path segments",
                        ))

                    # Integration runtimes may use Toolbox-provided dependencies.
                    # Service runtimes retain the package-carried offline wheel
                    # contract unless the Service explicitly requires a Python
                    # runtime provider in a v2 manifest.
                    has_python_runtime_provider = (
                        version == 2
                        and isinstance(raw.get("requires", []), list)
                        and any(
                            isinstance(requirement, dict)
                            and requirement.get("kind") == "python-runtime"
                            for requirement in raw.get("requires", [])
                        )
                    )
                    wheels_optional = (
                        component_type == "integration"
                        or has_python_runtime_provider
                    )
                    wheels = component_runtime.get("wheels")
                    normalized_wheels: list[dict[str, str]] = []
                    if wheels is None and "wheels" not in component_runtime:
                        if not wheels_optional:
                            issues.append(ManifestIssue(
                                f"{runtime_path}.wheels",
                                "must be an array unless a Toolbox Python runtime provider is required",
                            ))
                        wheels = []
                    elif not isinstance(wheels, list):
                        issues.append(ManifestIssue(
                            f"{runtime_path}.wheels",
                            "must be an array",
                        ))
                        wheels = []
                    seen_wheels: set[str] = set()
                    for wheel_index, wheel in enumerate(wheels):
                        wheel_path = f"{runtime_path}.wheels[{wheel_index}]"
                        if not isinstance(wheel, dict) or set(wheel) != {"path", "sha256"}:
                            issues.append(ManifestIssue(
                                wheel_path,
                                "must contain exactly path and sha256",
                            ))
                            continue
                        artifact_path = wheel["path"]
                        digest = wheel["sha256"]
                        valid_path = (
                            isinstance(artifact_path, str)
                            and bool(_WHEEL_PATH.fullmatch(artifact_path))
                            and all(part not in {".", ".."} for part in artifact_path.split("/"))
                        )
                        if not valid_path:
                            issues.append(ManifestIssue(
                                f"{wheel_path}.path",
                                "must be a package-relative .whl path using safe path segments",
                            ))
                            continue
                        if artifact_path in seen_wheels:
                            issues.append(ManifestIssue(
                                f"{wheel_path}.path",
                                "duplicate wheel artifact path",
                            ))
                        seen_wheels.add(artifact_path)
                        if not isinstance(digest, str) or not _SHA256.fullmatch(digest):
                            issues.append(ManifestIssue(
                                f"{wheel_path}.sha256",
                                "must be a lowercase 64-character SHA-256 hex digest",
                            ))
                            continue
                        normalized_wheels.append({
                            "path": artifact_path,
                            "sha256": digest,
                        })

                    if (
                        component_runtime.get("kind") == "python"
                        and isinstance(entrypoint, str)
                        and _RUNTIME_ENTRYPOINT.fullmatch(entrypoint)
                        and isinstance(wheels, list)
                    ):
                        normalized_component_runtime = {
                            "kind": "python",
                            "entrypoint": entrypoint,
                            "wheels": normalized_wheels,
                        }
                if normalized_component_runtime is not None:
                    normalized["runtime"] = normalized_component_runtime

            if component_type == "integration" and "config_schema" in raw:
                try:
                    normalized["config_schema"] = validate_config_schema(raw["config_schema"])
                except ConfigSchemaError as exc:
                    for schema_issue in exc.issues:
                        suffix = schema_issue.path[1:] if schema_issue.path.startswith("$") else "." + schema_issue.path
                        issues.append(ManifestIssue(f"{path}.config_schema{suffix}", schema_issue.message))

        normalized_components.append(normalized)

    if plugin_id is not None:
        for index, component in enumerate(normalized_components):
            for dep_index, dependency in enumerate(component["dependencies"]):
                if dependency["plugin_id"] == plugin_id and dependency["component_id"] not in component_ids:
                    issues.append(ManifestIssue(
                        f"$.components[{index}].dependencies[{dep_index}]",
                        "references a component not declared by this plugin",
                    ))

    local_component_types = {
        component["id"]: component["type"] for component in normalized_components
    }
    for index, component in enumerate(normalized_components):
        if component["type"] != "tool":
            continue
        for action_index, action in enumerate(component.get("actions", [])):
            target = action.get("integration")
            if (
                isinstance(target, dict)
                and target.get("plugin_id") == plugin_id
                and local_component_types.get(target.get("component_id")) != "integration"
            ):
                issues.append(ManifestIssue(
                    f"$.components[{index}].actions[{action_index}].integration",
                    "must target a component declared with type 'integration'",
                ))

    if issues:
        raise ManifestValidationError(issues)

    return {
        "manifest_version": version,
        "plugin": {
            "id": plugin_id,
            "name": name,
            "version": package_version,
            **({"description": plugin["description"].strip()} if "description" in plugin else {}),
            **({"publisher": plugin["publisher"].strip()} if "publisher" in plugin else {}),
        },
        "components": normalized_components,
        **({"runtime": normalized_runtime} if normalized_runtime is not None else {}),
    }
