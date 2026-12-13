"""Explicit calibration evidence capture and verification.

Hashing large artifacts and collecting build provenance happen only during an
explicit calibration operation. Nothing in this module is called by inference
or the multimodal admission hot path.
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
    "build_directory",
    "cmake_generator",
    "cmake_build_type",
    "cmake_cache_path",
    "cmake_cache_sha256",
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
    if (
        before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns,
        before.st_ctime_ns,
    ) != (
        after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns,
        after.st_ctime_ns,
    ):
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


def _git_bytes(root: Path, *arguments: str) -> bytes:
    command = ["git", "-C", str(root), *arguments]
    try:
        result = subprocess.run(
            command, check=False, capture_output=True, timeout=30.0
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise CalibrationEvidenceError(
            f"Could not inspect llama.cpp source provenance: {exc}"
        ) from exc
    if result.returncode != 0:
        message = result.stderr.decode("utf-8", errors="replace").strip()
        raise CalibrationEvidenceError(
            f"Git provenance command failed: {' '.join(command)}: {message}"
        )
    return result.stdout


def capture_llama_server(executable_path: str | Path) -> dict:
    """Hash the exact executable and capture its own version/build output."""
    identity = capture_file_identity(executable_path)
    executable = Path(identity["path"])
    if not os.access(executable, os.X_OK):
        raise CalibrationEvidenceError(
            f"llama-server is not executable: {executable}"
        )
    version_output = _run([str(executable), "--version"])
    if identity != capture_file_identity(executable):
        raise CalibrationEvidenceError(
            "llama-server changed while its version output was being captured."
        )
    return {**identity, "version_output": version_output}


def capture_source_provenance(source_path: str | Path) -> dict:
    """Capture commit, tracked modifications and content hashes of untracked files."""
    source = Path(source_path).expanduser().resolve(strict=True)
    if not source.is_dir():
        raise CalibrationEvidenceError(
            f"llama.cpp source path is not a directory: {source}"
        )
    root_text = _run(["git", "-C", str(source), "rev-parse", "--show-toplevel"])
    root = Path(root_text).resolve(strict=True)

    def read_git_state() -> tuple[str, bytes, bytes, bytes, bytes]:
        current_commit = _run(["git", "-C", str(root), "rev-parse", "HEAD"])
        current_status = _git_bytes(
            root, "status", "--porcelain=v1", "--untracked-files=all"
        )
        current_diff = _git_bytes(root, "diff", "--binary", "HEAD")
        current_untracked = _git_bytes(
            root, "ls-files", "--others", "--exclude-standard", "-z"
        )
        current_submodules = _git_bytes(root, "submodule", "status", "--recursive")
        return (
            current_commit, current_status, current_diff,
            current_untracked, current_submodules,
        )

    initial_state = read_git_state()
    commit, status, diff, untracked_paths, submodules = initial_state

    def hash_untracked(paths: bytes) -> tuple[list[str], str]:
        digest = hashlib.sha256()
        files = []
        for raw_path in paths.split(b"\\0"):
            if not raw_path:
                continue
            relative = os.fsdecode(raw_path)
            candidate = root / relative
            if not candidate.is_file():
                raise CalibrationEvidenceError(
                    f"Untracked source entry is not a regular file: {relative}"
                )
            identity = capture_file_identity(candidate)
            digest.update(raw_path + b"\\0" + identity["sha256"].encode("ascii"))
            files.append(relative)
        return sorted(files), digest.hexdigest()

    untracked_files, untracked_digest = hash_untracked(untracked_paths)
    final_state = read_git_state()
    final_untracked_files, final_untracked_digest = hash_untracked(final_state[3])
    if (
        final_state != initial_state
        or final_untracked_files != untracked_files
        or final_untracked_digest != untracked_digest
    ):
        raise CalibrationEvidenceError(
            "llama.cpp source tree changed while its calibration provenance was being captured."
        )

    return {
        "source_path": str(root),
        "commit": commit,
        "working_tree_dirty": bool(status or diff or untracked_paths),
        "status_sha256": hashlib.sha256(status).hexdigest(),
        "tracked_diff_sha256": hashlib.sha256(diff).hexdigest(),
        "untracked_paths": untracked_files,
        "untracked_content_sha256": untracked_digest,
        "submodule_status": submodules.decode("utf-8", errors="replace").strip(),
    }


def capture_build_manifest(path: str | Path) -> dict:
    """Load a build-produced manifest; never infer missing compiler flags."""
    identity = capture_file_identity(path)
    try:
        manifest = json.loads(Path(identity["path"]).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise CalibrationEvidenceError(
            f"Could not read CUDA build manifest: {exc}"
        ) from exc
    if identity != capture_file_identity(identity["path"]):
        raise CalibrationEvidenceError("CUDA build manifest changed while being read.")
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
    for key in ("build_directory", "cmake_generator", "cmake_build_type",
                "cuda_toolkit_version", "cuda_runtime", "compiler", "compiler_version"):
        if not isinstance(manifest[key], str) or not manifest[key].strip():
            raise CalibrationEvidenceError(f"{key} must be a non-empty string.")
    if (
        not isinstance(manifest["cmake_cache_path"], str)
        or not manifest["cmake_cache_path"].strip()
        or not isinstance(manifest["cmake_cache_sha256"], str)
    ):
        raise CalibrationEvidenceError("cmake_cache_path and cmake_cache_sha256 must be strings.")
    build_directory = Path(manifest["build_directory"]).expanduser().resolve(strict=True)
    if not build_directory.is_dir():
        raise CalibrationEvidenceError("build_directory must identify an existing directory.")
    cmake_cache_path = Path(manifest["cmake_cache_path"]).expanduser().resolve(strict=True)
    if not cmake_cache_path.is_relative_to(build_directory):
        raise CalibrationEvidenceError("CMakeCache.txt must be inside build_directory.")
    cmake_cache = capture_file_identity(cmake_cache_path)
    if manifest["cmake_cache_sha256"] != cmake_cache["sha256"]:
        raise CalibrationEvidenceError("CMakeCache.txt SHA-256 does not match the build manifest.")
    if not isinstance(manifest["linked_cuda_libraries"], list) or not all(
        isinstance(item, (str, dict)) for item in manifest["linked_cuda_libraries"]
    ):
        raise CalibrationEvidenceError(
            "linked_cuda_libraries must be a list of strings or objects."
        )
    linked_library_files = []
    for item in manifest["linked_cuda_libraries"]:
        if isinstance(item, str):
            if not item.strip():
                raise CalibrationEvidenceError("Linked CUDA library names cannot be empty.")
            continue
        if (
            not isinstance(item.get("name"), str)
            or not item["name"].strip()
            or not isinstance(item.get("path"), str)
            or not item["path"].strip()
            or not isinstance(item.get("sha256"), str)
        ):
            raise CalibrationEvidenceError(
                "Linked CUDA library objects require name, path and sha256 fields."
            )
        library_identity = capture_file_identity(item["path"])
        if library_identity["sha256"] != item["sha256"]:
            raise CalibrationEvidenceError(
                f"Linked CUDA library SHA-256 does not match: {item['name']}"
            )
        linked_library_files.append({
            "name": item["name"],
            **library_identity,
            "version": item.get("version"),
        })
    if (
        not isinstance(manifest["cuda_architectures"], list)
        or not manifest["cuda_architectures"]
        or not all(
            isinstance(item, str) and item.strip()
            for item in manifest["cuda_architectures"]
        )
    ):
        raise CalibrationEvidenceError("cuda_architectures must be a non-empty string list.")
    definitions = manifest["compile_definitions"]
    if not isinstance(definitions, dict):
        raise CalibrationEvidenceError("compile_definitions must be an object.")
    required_switches = {"GGML_CUDA_NO_VMM", "GGML_CUDA_NO_POOL_VMM"}
    if not required_switches.issubset(definitions):
        raise CalibrationEvidenceError(
            "compile_definitions must state both GGML_CUDA_NO_VMM and GGML_CUDA_NO_POOL_VMM."
        )
    compile_commands = None
    if manifest.get("compile_commands_path"):
        compile_commands_path = Path(manifest["compile_commands_path"]).expanduser().resolve(strict=True)
        if not compile_commands_path.is_relative_to(build_directory):
            raise CalibrationEvidenceError("compile_commands.json must be inside build_directory.")
        compile_commands = capture_file_identity(compile_commands_path)
    return {
        "file": identity,
        "manifest": manifest,
        "cmake_cache": cmake_cache,
        "compile_commands": compile_commands,
        "linked_cuda_library_files": linked_library_files,
    }


def capture_profile_inputs(path: str | Path, *, gpu_layers: int) -> dict:
    """Capture a proposed profile envelope without registering or enabling it."""
    _validate_gpu_layers(gpu_layers)
    identity = capture_file_identity(path)
    try:
        profile = json.loads(Path(identity["path"]).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise CalibrationEvidenceError(f"Could not read profile candidate: {exc}") from exc
    if identity != capture_file_identity(identity["path"]):
        raise CalibrationEvidenceError("Profile candidate changed while being read.")
    required = {
        "profile_id", "max_images", "max_total_bytes", "max_pixels_per_image",
        "max_total_pixels", "mime_types", "additional_vram_headroom_mb", "gpu_layers",
    }
    if not isinstance(profile, dict) or not required.issubset(profile):
        raise CalibrationEvidenceError("Profile candidate is missing required envelope fields.")
    for key in (
        "max_images", "max_total_bytes", "max_pixels_per_image",
        "max_total_pixels", "additional_vram_headroom_mb", "gpu_layers",
    ):
        value = profile[key]
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise CalibrationEvidenceError(f"Profile candidate {key} must be a positive integer.")
    if profile["max_total_pixels"] < profile["max_pixels_per_image"]:
        raise CalibrationEvidenceError("Profile total-pixel ceiling is below its per-image ceiling.")
    if profile["gpu_layers"] != gpu_layers:
        raise CalibrationEvidenceError("Profile candidate GPU-layer target does not match --gpu-layers.")
    mime_types = profile["mime_types"]
    if (
        not isinstance(mime_types, list)
        or not mime_types
        or not all(
            isinstance(item, str) and item in {"image/jpeg", "image/png", "image/webp"}
            for item in mime_types
        )
    ):
        raise CalibrationEvidenceError("Profile candidate MIME types are invalid.")
    if not isinstance(profile["profile_id"], str) or not profile["profile_id"].strip():
        raise CalibrationEvidenceError("Profile candidate profile_id must be non-empty.")
    return {"file": identity, "profile": profile}


def _validate_artifact_record(
    record: Mapping | None, label: str, *, required: bool
) -> dict | None:
    if record is None:
        if required:
            if label == "projector":
                raise CalibrationEvidenceError(
                    "Calibration requires a registered projector artifact inspection record."
                )
            raise CalibrationEvidenceError(f"Missing {label} artifact inspection record.")
        return None
    if not isinstance(record, Mapping):
        raise CalibrationEvidenceError(f"{label} artifact record must be an object.")
    required_fields = {"path", "size_bytes", "mtime_ns", "sha256"}
    if not required_fields.issubset(record):
        raise CalibrationEvidenceError(f"{label} artifact record is incomplete.")
    if (
        not isinstance(record["path"], str)
        or not record["path"]
        or isinstance(record["size_bytes"], bool)
        or not isinstance(record["size_bytes"], int)
        or record["size_bytes"] < 0
        or isinstance(record["mtime_ns"], bool)
        or not isinstance(record["mtime_ns"], int)
        or record["mtime_ns"] < 0
    ):
        raise CalibrationEvidenceError(f"{label} artifact stat fields are invalid.")
    digest = record["sha256"]
    if (
        not isinstance(digest, str)
        or len(digest) != 64
        or any(char not in "0123456789abcdef" for char in digest.lower())
    ):
        raise CalibrationEvidenceError(f"{label} artifact SHA-256 is invalid.")
    return {key: record[key] for key in ("path", "size_bytes", "mtime_ns", "sha256")}


def _capture_registered_artifact(record: Mapping, label: str) -> dict:
    """Re-hash a registered artifact and reject stale persisted inspection data."""
    expected = _validate_artifact_record(record, label, required=True)
    current = capture_file_identity(expected["path"])
    if current != expected:
        raise CalibrationEvidenceError(
            f"Persisted {label} inspection identity is stale; re-inspect/re-register it."
        )
    return current


def _validate_gpu_identity(identity: Mapping) -> dict:
    fields = ("uuid", "pci_bus_id", "device_name", "driver_version", "total_vram_bytes")
    if not isinstance(identity, Mapping):
        raise CalibrationEvidenceError("Physical GPU identity is unavailable.")
    if any(
        not isinstance(identity.get(key), str) or not identity[key].strip()
        for key in fields[:4]
    ):
        raise CalibrationEvidenceError("Physical GPU identity is incomplete.")
    total = identity.get("total_vram_bytes")
    if isinstance(total, bool) or not isinstance(total, int) or total <= 0:
        raise CalibrationEvidenceError("Physical GPU VRAM capacity is invalid.")
    return {key: identity[key] for key in fields}


def _validate_gpu_layers(gpu_layers: int) -> None:
    if not isinstance(gpu_layers, int) or isinstance(gpu_layers, bool) or gpu_layers < 0:
        raise CalibrationEvidenceError("gpu_layers must be a non-negative integer.")


def _validate_server_record(record: Mapping) -> dict:
    identity = _validate_artifact_record(record, "llama-server", required=True)
    version = record.get("version_output") if isinstance(record, Mapping) else None
    if not isinstance(version, str) or not version.strip():
        raise CalibrationEvidenceError("llama-server version/build output is missing.")
    return {**identity, "version_output": version}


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
    fit_params_path: str | Path | None = None,
    profile_spec_path: str | Path | None = None,
    gpu_identity: Mapping,
    runtime: Mapping,
    gpu_layers: int,
    model_name: str,
    version_runner: Callable[[str | Path], dict] = capture_llama_server,
) -> dict:
    """Create a sealed evidence record for one exact model/runtime envelope."""
    _validate_gpu_layers(gpu_layers)
    if not isinstance(model_name, str) or not model_name.strip():
        raise CalibrationEvidenceError("model_name must be a non-empty string.")
    if not isinstance(runtime, Mapping) or not runtime:
        raise CalibrationEvidenceError("Effective runtime settings are required.")
    model = _capture_registered_artifact(model_record, "model")
    projector = _capture_registered_artifact(
        _validate_artifact_record(projector_record, "projector", required=True),
        "projector",
    )
    server = _validate_server_record(version_runner(executable_path))
    fit_params = (
        capture_file_identity(fit_params_path) if fit_params_path is not None else None
    )
    return _seal({
        "schema_version": EVIDENCE_SCHEMA_VERSION,
        "model_name": model_name,
        "artifacts": {
            "llama_server": server,
            "llama_fit_params": fit_params,
            "model": model,
            "projector": projector,
        },
        "source": capture_source_provenance(source_path),
        "build": capture_build_manifest(build_manifest_path),
        "profile_inputs": (
            capture_profile_inputs(profile_spec_path, gpu_layers=gpu_layers)
            if profile_spec_path is not None else None
        ),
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
    fit_params_path: str | Path | None = None,
    profile_spec_path: str | Path | None = None,
    gpu_identity: Mapping,
    runtime: Mapping,
    gpu_layers: int,
    model_name: str,
    version_runner: Callable[[str | Path], dict] = capture_llama_server,
) -> dict:
    """Re-hash and compare every calibration identity at explicit approval time."""
    if not isinstance(evidence, Mapping):
        raise CalibrationEvidenceError("Calibration evidence must be an object.")
    _validate_gpu_layers(gpu_layers)
    if not isinstance(model_name, str) or not model_name.strip():
        raise CalibrationEvidenceError("model_name must be a non-empty string.")
    supplied = dict(evidence)
    expected_digest = supplied.pop("evidence_sha256", None)
    actual_digest = hashlib.sha256(_canonical_json(supplied)).hexdigest()
    if expected_digest != actual_digest:
        raise CalibrationEvidenceError("Calibration evidence record digest is invalid.")
    if supplied.get("schema_version") != EVIDENCE_SCHEMA_VERSION:
        raise CalibrationEvidenceError("Unsupported calibration evidence schema.")
    expected_fields = {
        "schema_version", "model_name", "artifacts", "source", "build",
        "profile_inputs", "gpu", "runtime",
    }
    if set(supplied) != expected_fields:
        raise CalibrationEvidenceError("Calibration evidence fields do not match the supported schema.")
    current_server = _validate_server_record(version_runner(executable_path))
    current_model = _capture_registered_artifact(model_record, "model")
    current_projector = _capture_registered_artifact(
        _validate_artifact_record(projector_record, "projector", required=True),
        "projector",
    )
    current_fit_params = (
        capture_file_identity(fit_params_path) if fit_params_path is not None else None
    )
    current = {
        "schema_version": EVIDENCE_SCHEMA_VERSION,
        "model_name": model_name,
        "artifacts": {
            "llama_server": current_server,
            "llama_fit_params": current_fit_params,
            "model": current_model,
            "projector": current_projector,
        },
        "source": capture_source_provenance(source_path),
        "build": capture_build_manifest(build_manifest_path),
        "profile_inputs": (
            capture_profile_inputs(profile_spec_path, gpu_layers=gpu_layers)
            if profile_spec_path is not None else None
        ),
        "gpu": _validate_gpu_identity(gpu_identity),
        "runtime": {**dict(runtime), "gpu_layers": gpu_layers},
    }
    mismatches = [key for key in current if supplied.get(key) != current[key]]
    if mismatches:
        raise CalibrationEvidenceError(
            "Calibration evidence no longer matches current inputs: "
            + ", ".join(mismatches)
        )
    return {
        "verified": True,
        "evidence_sha256": expected_digest,
        "model_name": model_name,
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
        raise CalibrationEvidenceError(
            f"Could not read calibration evidence: {exc}"
        ) from exc
    if not isinstance(value, dict):
        raise CalibrationEvidenceError(
            "Calibration evidence file must contain a JSON object."
        )
    return value
