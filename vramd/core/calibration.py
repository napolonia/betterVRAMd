"""Explicit calibration evidence capture and verification.

This module is intentionally outside the inference hot path. Hashing large
artifacts and querying build provenance happen only when a user explicitly
captures or verifies calibration evidence.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Callable, Mapping

EVIDENCE_SCHEMA_VERSION = 1
BUILD_MANIFEST_SCHEMA_VERSION = 1
_BUILD_MANIFEST_REQUIRED = {
    "cuda_toolkit_version",
    "cuda_runtime",
    "linked_cuda_libraries",
    "cuda_architectures",
    "compiler",
    "compiler_version",
    "compile_definitions",
}


class CalibrationEvidenceError(ValueError):
    """Raised when calibration evidence is incomplete or no longer matches."""


def _canonical_json(value: object) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def _sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def capture_file_identity(path: str | Path) -> dict:
    """Capture a stable stat signature and SHA-256 for an explicit operation."""
    resolved = Path(path).expanduser().resolve(strict=True)
    if not resolved.is_file():
        raise CalibrationEvidenceError(f"Expected a regular file: {resolved}")
    before = resolved.stat()
    digest = _sha256_file(resolved)
    after = resolved.stat()
    signature_before = (before.st_size, before.st_mtime_ns, before.st_ino)
    signature_after = (after.st_size, after.st_mtime_ns, after.st_ino)
    if signature_before != signature_after:
        raise CalibrationEvidenceError(
            f"File changed while its calibration identity was being captured: {resolved}"
        )
    return {
        "path": str(resolved),
        "size_bytes": after.st_size,
        "mtime_ns": after.st_mtime_ns,
        "sha256": digest,
    }


def _run(command: list[str], *, timeout: float = 15.0) -> str:
    try:
        result = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise CalibrationEvidenceError(
            f"Could not collect calibration command output ({command[0]}): {exc}"
        ) from exc
    output = (result.stdout or "") + (result.stderr or "")
    if result.returncode != 0:
        raise CalibrationEvidenceError(
            f"Calibration command failed ({result.returncode}): "
            f"{' '.join(command)}\n{output.strip()}"
        )
    if not output.strip():
        raise CalibrationEvidenceError(
            f"Calibration command returned no output: {' '.join(command)}"
        )
    return output.strip()


def capture_llama_server(executable_path: str | Path) -> dict:
    """Hash the exact executable and capture its own version/build output."""
    identity = capture_file_identity(executable_path)
    executable = Path(identity["path"])
    if not os.access(executable, os.X_OK):
        raise CalibrationEvidenceError(
            f"llama-server is not executable: {executable}"
        )
    version_output = _run([str(executable), "--version"])
    after = capture_file_identity(executable)
    if identity != after:
        raise CalibrationEvidenceError(
            "llama-server changed while its version output was being captured."
        )
    return {**identity, "version_output": version_output}


def capture_source_provenance(source_path: str | Path) -> dict:
    """Capture the local llama.cpp Git revision and dirty-tree indicators."""
    source = Path(source_path).expanduser().resolve(strict=True)
    if not source.is_dir():
        raise CalibrationEvidenceError(
            f"llama.cpp source path is not a directory: {source}"
        )
    root = _run(["git", "-C", str(source), "rev-parse", "--show-toplevel"])
    root_path = Path(root).resolve(strict=True)
    commit = _run(["git", "-C", str(root_path), "rev-parse", "HEAD"])
    status = _run(
        ["git", "-C", str(root_path), "status", "--porcelain=v1", "--untracked-files=all"]
    ) if _git_status_has_output(root_path) else ""
    diff = _run(
        ["git", "-C", str(root_path), "diff", "--binary", "HEAD"]
    ) if _git_diff_has_output(root_path) else ""
    untracked = _run(
        ["git", "-C", str(root_path), "ls-files", "--others", "--exclude-standard"]
    ) if _git_untracked_has_output(root_path) else ""
    return {
        "source_path": str(root_path),
        "commit": commit,
        "working_tree_dirty": bool(status or diff or untracked),
        "status_sha256": hashlib.sha256(status.encode("utf-8")).hexdigest(),
        "tracked_diff_sha256": hashlib.sha256(diff.encode("utf-8")).hexdigest(),
        "untracked_paths_sha256": hashlib.sha256(untracked.encode("utf-8")).hexdigest(),
    }


def _git_status_has_output(root: Path) -> bool:
    return bool(subprocess.run(
        ["git", "-C", str(root), "status", "--porcelain=v1", "--untracked-files=all"],
        check=False, capture_output=True, text=True, encoding="utf-8", errors="replace"
    ).stdout)


def _git_diff_has_output(root: Path) -> bool:
    return bool(subprocess.run(
        ["git", "-C", str(root), "diff", "--binary", "HEAD"],
        check=False, capture_output=True
    ).stdout)


def _git_untracked_has_output(root: Path) -> bool:
    return bool(subprocess.run(
        ["git", "-C", str(root), "ls-files", "--others", "--exclude-standard"],
        check=False, capture_output=True
    ).stdout)


def capture_build_manifest(path: str | Path) -> dict:
    """Load a user/build-produced manifest; never infer missing compiler flags."""
    identity = capture_file_identity(path)
    try:
        manifest = json.loads(Path(identity["path"]).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise CalibrationEvidenceError(
            f"Could not read CUDA build manifest: {exc}"
        ) from exc
    if not isinstance(manifest, dict):
        raise CalibrationEvidenceError("CUDA build manifest must be a JSON object.")
    if manifest.get("schema_version") != BUILD_MANIFEST_SCHEMA_VERSION:
        raise CalibrationEvidenceError("Unsupported CUDA build manifest schema_version.")
    missing = _BUILD_MANIFEST_REQUIRED - manifest.keys()
    if missing:
        raise CalibrationEvidenceError(
            "CUDA build manifest is missing required fields: "
            + ", ".join(sorted(missing))
        )
    if not isinstance(manifest["linked_cuda_libraries"], list):
        raise CalibrationEvidenceError("linked_cuda_libraries must be a list.")
    if not isinstance(manifest["cuda_architectures"], list) or not manifest["cuda_architectures"]:
        raise CalibrationEvidenceError("cuda_architectures must be a non-empty list.")
    if not isinstance(manifest["compile_definitions"], dict):
        raise CalibrationEvidenceError("compile_definitions must be an object.")
    for key in ("cuda_toolkit_version", "cuda_runtime", "compiler", "compiler_version"):
        if not isinstance(manifest[key], str) or not manifest[key].strip():
            raise CalibrationEvidenceError(f"{key} must be a non-empty string.")
    return {"file": identity, "manifest": manifest}


def _validate_artifact_record(record: Mapping | None, label: str, *, required: bool) -> dict | None:
    if record is None:
        if required:
            raise CalibrationEvidenceError(f"Missing {label} artifact inspection record.")
        return None
    if not isinstance(record, Mapping):
        raise CalibrationEvidenceError(f"{label} artifact record must be an object.")
    required_fields = {"path", "size_bytes", "mtime_ns", "sha256"}
    if not required_fields.issubset(record):
        raise CalibrationEvidenceError(f"{label} artifact record is incomplete.")
    digest = record["sha256"]
    if (
        not isinstance(digest, str)
        or len(digest) != 64
        or any(char not in "0123456789abcdef" for char in digest.lower())
    ):
        raise CalibrationEvidenceError(f"{label} artifact SHA-256 is invalid.")
    return {key: record[key] for key in ("path", "size_bytes", "mtime_ns", "sha256")}


def _validate_gpu_identity(identity: Mapping) -> dict:
    fields = ("uuid", "pci_bus_id", "device_name", "driver_version", "total_vram_bytes")
    if not isinstance(identity, Mapping):
        raise CalibrationEvidenceError("Physical GPU identity is unavailable.")
    if any(not identity.get(key) for key in fields[:4]):
        raise CalibrationEvidenceError("Physical GPU identity is incomplete.")
    total = identity.get("total_vram_bytes")
    if isinstance(total, bool) or not isinstance(total, int) or total <= 0:
        raise CalibrationEvidenceError("Physical GPU VRAM capacity is invalid.")
    return {key: identity[key] for key in fields}


def _seal(evidence: dict) -> dict:
    sealed = dict(evidence)
    sealed.pop("evidence_sha256", None)
    sealed["evidence_sha256"] = hashlib.sha256(_canonical_json(sealed)).hexdigest()
    return sealed


def create_calibration_evidence(
    *,
    executable_path: str | Path,
    source_path: str | Path,
    build_manifest_path: str | Path,
    model_record: Mapping,
    projector_record: Mapping | None,
    gpu_identity: Mapping,
    runtime: Mapping,
    gpu_layers: int,
    model_name: str,
    version_runner: Callable[[str | Path], dict] = capture_llama_server,
) -> dict:
    """Create a sealed evidence record for one exact model/runtime envelope."""
    if not isinstance(gpu_layers, int) or isinstance(gpu_layers, bool) or gpu_layers < 0:
        raise CalibrationEvidenceError("gpu_layers must be a non-negative integer.")
    if not isinstance(model_name, str) or not model_name.strip():
        raise CalibrationEvidenceError("model_name must be a non-empty string.")
    model = _validate_artifact_record(model_record, "model", required=True)
    projector = _validate_artifact_record(projector_record, "projector", required=False)
    if projector is None:
        raise CalibrationEvidenceError(
            "Multimodal calibration evidence requires a registered projector."
        )
    if not isinstance(runtime, Mapping) or not runtime:
        raise CalibrationEvidenceError("Effective runtime settings are required.")
    return _seal({
        "schema_version": EVIDENCE_SCHEMA_VERSION,
        "model_name": model_name,
        "artifacts": {
            "llama_server": version_runner(executable_path),
            "model": model,
            "projector": projector,
        },
        "source": capture_source_provenance(source_path),
        "build": capture_build_manifest(build_manifest_path),
        "gpu": _validate_gpu_identity(gpu_identity),
        "runtime": {**dict(runtime), "gpu_layers": gpu_layers},
    })


def verify_calibration_evidence(
    evidence: Mapping,
    *,
    executable_path: str | Path,
    source_path: str | Path,
    build_manifest_path: str | Path,
    model_record: Mapping,
    projector_record: Mapping | None,
    gpu_identity: Mapping,
    runtime: Mapping,
    gpu_layers: int,
    version_runner: Callable[[str | Path], dict] = capture_llama_server,
) -> dict:
    """Re-hash and compare every calibration identity at explicit approval time."""
    if not isinstance(evidence, Mapping):
        raise CalibrationEvidenceError("Calibration evidence must be an object.")
    supplied = dict(evidence)
    expected_digest = supplied.pop("evidence_sha256", None)
    actual_digest = hashlib.sha256(_canonical_json(supplied)).hexdigest()
    if expected_digest != actual_digest:
        raise CalibrationEvidenceError("Calibration evidence record digest is invalid.")
    if supplied.get("schema_version") != EVIDENCE_SCHEMA_VERSION:
        raise CalibrationEvidenceError("Unsupported calibration evidence schema.")
    current_server = version_runner(executable_path)
    current_model = _validate_artifact_record(model_record, "model", required=True)
    current_projector = _validate_artifact_record(projector_record, "projector", required=True)
    current = {
        "schema_version": EVIDENCE_SCHEMA_VERSION,
        "model_name": supplied.get("model_name"),
        "artifacts": {
            "llama_server": current_server,
            "model": current_model,
            "projector": current_projector,
        },
        "source": capture_source_provenance(source_path),
        "build": capture_build_manifest(build_manifest_path),
        "gpu": _validate_gpu_identity(gpu_identity),
        "runtime": {**dict(runtime), "gpu_layers": gpu_layers},
    }
    mismatches = [
        key for key in current if supplied.get(key) != current[key]
    ]
    if mismatches:
        raise CalibrationEvidenceError(
            "Calibration evidence no longer matches current inputs: "
            + ", ".join(mismatches)
        )
    return {
        "verified": True,
        "evidence_sha256": expected_digest,
        "model_name": supplied["model_name"],
        "llama_server_sha256": current_server["sha256"],
        "gpu_uuid": current["gpu"]["uuid"],
        "gpu_layers": gpu_layers,
    }


def write_evidence(path: str | Path, evidence: Mapping) -> Path:
    """Atomically persist a sealed evidence record."""
    target = Path(path).expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(evidence, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    temporary = None
    try:
        descriptor, name = tempfile.mkstemp(
            prefix=f".{target.name}.", suffix=".tmp", dir=target.parent, text=True
        )
        temporary = Path(name)
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return target


def read_evidence(path: str | Path) -> dict:
    try:
        value = json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise CalibrationEvidenceError(f"Could not read calibration evidence: {exc}") from exc
    if not isinstance(value, dict):
        raise CalibrationEvidenceError("Calibration evidence file must contain a JSON object.")
    return value
