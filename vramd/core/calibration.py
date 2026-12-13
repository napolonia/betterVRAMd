"""Private immutable data types for manager-owned calibration sessions."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from threading import RLock
import re
import random
from pathlib import Path
from typing import Any, Mapping

_REQUIRED = frozenset({
    "profile_id", "identity", "max_images", "max_total_bytes",
    "max_pixels_per_image", "max_total_pixels", "mime_types",
    "additional_vram_headroom_mb", "gpu_layers",
})
_MIME_TYPES = frozenset({"image/jpeg", "image/png", "image/webp"})


def _positive_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


@dataclass(frozen=True, slots=True)
class CalibrationCandidate:
    """Immutable snapshot of a proposed profile and its evidence identity."""

    _profile_json: str = field(repr=False)

    @classmethod
    def from_profile(cls, profile: Mapping[str, Any]) -> "CalibrationCandidate":
        if not isinstance(profile, Mapping) or not _REQUIRED.issubset(profile):
            raise ValueError("Calibration candidate is missing required profile fields.")
        snapshot = dict(profile)
        if (
            not isinstance(snapshot["profile_id"], str)
            or not snapshot["profile_id"].strip()
            or not isinstance(snapshot["identity"], Mapping)
            or not snapshot["identity"]
            or not _positive_int(snapshot["max_images"])
            or not _positive_int(snapshot["max_total_bytes"])
            or not _positive_int(snapshot["max_pixels_per_image"])
            or not _positive_int(snapshot["max_total_pixels"])
            or snapshot["max_total_pixels"] < snapshot["max_pixels_per_image"]
            or not _positive_int(snapshot["additional_vram_headroom_mb"])
            or not _positive_int(snapshot["gpu_layers"])
        ):
            raise ValueError("Calibration candidate contains invalid limits or identity.")
        mime_types = snapshot["mime_types"]
        if (
            isinstance(mime_types, (str, bytes))
            or not isinstance(mime_types, (list, tuple, set, frozenset))
            or not mime_types
            or not all(isinstance(item, str) and item in _MIME_TYPES for item in mime_types)
        ):
            raise ValueError("Calibration candidate MIME types are invalid.")
        snapshot["mime_types"] = sorted(set(mime_types))
        try:
            encoded = json.dumps(snapshot, sort_keys=True, separators=(",", ":"), allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise ValueError("Calibration candidate identity must be JSON-safe.") from exc
        return cls(encoded)

    @property
    def profile_id(self) -> str:
        return self.to_profile()["profile_id"]

    def to_profile(self) -> dict[str, Any]:
        profile = json.loads(self._profile_json)
        profile["mime_types"] = frozenset(profile["mime_types"])
        return profile


class CalibrationSession:
    """One-request capability with explicit, irreversible revocation."""

    __slots__ = (
        "candidate", "model_name", "worker_pid", "_lock", "_request_id",
        "_revoked", "_diagnostic_consumer",
    )

    def __init__(
        self,
        candidate: CalibrationCandidate,
        diagnostic_consumer=None,
        *,
        model_name: str | None = None,
        worker_pid: int | None = None,
    ):
        if not isinstance(candidate, CalibrationCandidate):
            raise TypeError("candidate must be a CalibrationCandidate.")
        if diagnostic_consumer is not None and not callable(diagnostic_consumer):
            raise TypeError("diagnostic_consumer must be callable or None.")
        if model_name is not None and (
            not isinstance(model_name, str) or not model_name.strip()
        ):
            raise ValueError("model_name must be a non-empty string when supplied.")
        if worker_pid is not None and (
            isinstance(worker_pid, bool)
            or not isinstance(worker_pid, int)
            or worker_pid <= 0
        ):
            raise ValueError("worker_pid must be a positive integer when supplied.")
        self.candidate = candidate
        self.model_name = model_name
        self.worker_pid = worker_pid
        self._lock = RLock()
        self._request_id: int | None = None
        self._revoked = False
        self._diagnostic_consumer = diagnostic_consumer

    @property
    def request_id(self) -> int | None:
        with self._lock:
            return self._request_id

    @property
    def revoked(self) -> bool:
        with self._lock:
            return self._revoked

    @property
    def diagnostic_consumer(self):
        with self._lock:
            return self._diagnostic_consumer

    def bind_request(self, request_id: int) -> None:
        if isinstance(request_id, bool) or not isinstance(request_id, int) or request_id < 0:
            raise ValueError("request_id must be a non-negative integer.")
        with self._lock:
            if self._revoked:
                raise RuntimeError("Calibration session has been revoked.")
            if self._request_id is not None:
                raise RuntimeError("Calibration session is already bound to a request.")
            self._request_id = request_id

    def authorizes(self, request_id: int) -> bool:
        with self._lock:
            return not self._revoked and self._request_id is not None and request_id == self._request_id

    def revoke(self) -> None:
        with self._lock:
            self._revoked = True
            self._request_id = None
            self._diagnostic_consumer = None



class CalibrationDiagnosticCollector:
    """Validate and retain one request's ordered CUDA phase samples."""

    _PHASES = frozenset({
        "request_start", "mtmd_encode", "output_decode_batch", "request_end",
    })

    def __init__(self, expected_pci_bus_id: str):
        if (
            not isinstance(expected_pci_bus_id, str)
            or re.fullmatch(
                r"[0-9a-fA-F]{4}:[0-9a-fA-F]{2}:[0-9a-fA-F]{2}\.[0-7]",
                expected_pci_bus_id,
            ) is None
        ):
            raise ValueError("expected_pci_bus_id must be a canonical PCI bus ID.")
        self.expected_pci_bus_id = expected_pci_bus_id.lower()
        self._lock = RLock()
        self._events: list[dict[str, Any]] = []
        self._last_monotonic_ns = -1
        self._last_timestamp_unix_ns = -1
        self._pid: int | None = None
        self._total_bytes: int | None = None
        self._seen_encode = False
        self._seen_decode = False
        self._ended = False

    def __call__(self, event: dict[str, Any]) -> None:
        if not isinstance(event, dict):
            raise ValueError("Calibration diagnostic event must be an object.")
        with self._lock:
            phase = event.get("phase")
            if type(event.get("schema_version")) is not int or event.get("schema_version") != 1:
                raise ValueError("Calibration diagnostic schema version is unsupported.")
            if phase not in self._PHASES:
                raise ValueError("Calibration diagnostic phase is unsupported.")
            if self._ended:
                raise ValueError("Calibration diagnostics arrived after request_end.")
            if event.get("device_pci_bus_id", "").lower() != self.expected_pci_bus_id:
                raise ValueError("Calibration diagnostic PCI identity does not match the candidate.")
            monotonic_ns = event.get("monotonic_ns")
            timestamp_unix_ns = event.get("timestamp_unix_ns")
            pid = event.get("pid")
            total_bytes = event.get("cuda_total_bytes")
            if (
                isinstance(monotonic_ns, bool) or not isinstance(monotonic_ns, int)
                or monotonic_ns <= self._last_monotonic_ns
                or isinstance(timestamp_unix_ns, bool)
                or not isinstance(timestamp_unix_ns, int)
                or timestamp_unix_ns <= self._last_timestamp_unix_ns
            ):
                raise ValueError("Calibration diagnostic timestamps are not strictly increasing.")
            if self._pid is not None and pid != self._pid:
                raise ValueError("Calibration diagnostic worker PID changed during the request.")
            if self._total_bytes is not None and total_bytes != self._total_bytes:
                raise ValueError("Calibration diagnostic CUDA device capacity changed.")
            if phase == "request_start":
                if self._events:
                    raise ValueError("Calibration request_start must be the first sample.")
            elif not self._events:
                raise ValueError("Calibration phase sample arrived before request_start.")
            if phase == "mtmd_encode":
                self._seen_encode = True
            elif phase == "output_decode_batch":
                if not self._seen_encode:
                    raise ValueError("Output decode sample arrived before MTMD encode.")
                self._seen_decode = True
            elif phase == "request_end":
                if not self._seen_encode or not self._seen_decode:
                    raise ValueError("Calibration request is missing encode or output decode samples.")
                self._ended = True

            self._pid = pid
            self._total_bytes = total_bytes
            self._last_monotonic_ns = monotonic_ns
            self._last_timestamp_unix_ns = timestamp_unix_ns
            self._events.append(dict(event))

    def snapshot(self) -> dict[str, Any]:
        """Return collected CUDA events without implying the series is complete."""
        with self._lock:
            free_values = [
                event["cuda_free_bytes"]
                for event in self._events
                if isinstance(event.get("cuda_free_bytes"), int)
                and not isinstance(event.get("cuda_free_bytes"), bool)
            ]
            return {
                "schema_version": 1,
                "device_pci_bus_id": self.expected_pci_bus_id,
                "pid": self._pid,
                "cuda_total_bytes": self._total_bytes,
                "complete": self._ended,
                "minimum_cuda_free_bytes": min(free_values) if free_values else None,
                "events": tuple(dict(event) for event in self._events),
            }

    def finalize(self) -> dict[str, Any]:
        """Return raw samples and peak-safe minimum, or reject an incomplete run."""
        result = self.snapshot()
        if not result["complete"]:
            raise RuntimeError("Calibration diagnostics are incomplete; request_end is missing.")
        if result["minimum_cuda_free_bytes"] is None:
            raise RuntimeError("Calibration diagnostics contain no valid CUDA free-memory samples.")
        return result


# Calibration evidence is deliberately separate from the production profile
# registry. It records exact inputs and is integrity-sealed, but never activates
# an admission profile.
import hashlib
import os
import subprocess
import tempfile
import time
from pathlib import Path


def create_calibration_fixture_images(directory: str | Path) -> list[Path]:
    """Create a deterministic, bounded JPEG/PNG workload for one-time setup."""
    try:
        from PIL import Image
    except ImportError as exc:
        raise RuntimeError(
            "Pillow is required for automatic multimodal calibration."
        ) from exc

    target = Path(directory).expanduser().resolve()
    target.mkdir(parents=True, exist_ok=True)
    width, height = 1280, 960
    pixels = random.Random(0xB37E).randbytes(width * height * 3)
    image = Image.frombytes("RGB", (width, height), pixels)
    jpeg = target / "calibration.jpg"
    png = target / "calibration.png"
    high_byte_jpeg = target / "calibration-high-byte.jpg"
    image.save(jpeg, format="JPEG", quality=90, optimize=True)
    image.save(png, format="PNG", optimize=True, compress_level=9)
    image.save(
        high_byte_jpeg, format="JPEG", quality=100, subsampling=0,
        optimize=False, progressive=False,
    )
    paths = [jpeg, png, high_byte_jpeg]
    for path in paths:
        if not path.is_file() or path.stat().st_size <= 0 or path.stat().st_size > 8 * 1024 * 1024:
            raise RuntimeError(f"Generated calibration fixture is outside the 8 MiB limit: {path.name}")
    return paths


_EVIDENCE_SCHEMA_VERSION = 1
_EVIDENCE_HASH_FIELD = "evidence_sha256"


def _canonical_json(value: Any) -> bytes:
    try:
        return json.dumps(
            value, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ValueError("Calibration evidence contains non-JSON data.") from exc


def _sha256_file(path: str | Path) -> str:
    resolved = Path(path).expanduser().resolve(strict=True)
    if not resolved.is_file():
        raise ValueError(f"Calibration input is not a regular file: {resolved}")
    digest = hashlib.sha256()
    with resolved.open("rb") as stream:
        for chunk in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _file_identity(path: str | Path) -> dict[str, Any]:
    resolved = Path(path).expanduser().resolve(strict=True)
    if not resolved.is_file():
        raise ValueError(f"Calibration input is not a regular file: {resolved}")
    stat = resolved.stat()
    return {
        "path": str(resolved),
        "size_bytes": stat.st_size,
        "mtime_ns": stat.st_mtime_ns,
    }


def _verified_artifact_record(
    record: Mapping[str, Any], role: str
) -> dict[str, Any]:
    if not isinstance(record, Mapping):
        raise ValueError(f"Verified {role} artifact record is missing.")
    path = record.get("path")
    expected_hash = record.get("sha256")
    if not isinstance(path, str) or not path:
        raise ValueError(f"Verified {role} artifact has no path.")
    if not isinstance(expected_hash, str) or re.fullmatch(r"[0-9a-f]{64}", expected_hash) is None:
        raise ValueError(f"Verified {role} artifact has no valid SHA-256.")
    identity = _file_identity(path)
    actual_hash = _sha256_file(path)
    if actual_hash != expected_hash:
        raise ValueError(f"Registered {role} artifact hash no longer matches its file.")
    return {**identity, "sha256": actual_hash}


def _load_json_object(path: str | Path, label: str) -> dict[str, Any]:
    resolved = Path(path).expanduser().resolve(strict=True)
    if not resolved.is_file():
        raise ValueError(f"{label} must be a regular file.")
    try:
        value = json.loads(resolved.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{label} is unreadable or invalid JSON.") from exc
    if not isinstance(value, dict):
        raise ValueError(f"{label} must contain a JSON object.")
    return value


def _source_provenance(source_path: str | Path) -> dict[str, Any]:
    root = Path(source_path).expanduser().resolve(strict=True)
    if not root.is_dir():
        raise ValueError("llama.cpp source path must be a directory.")

    def git(*args: str) -> str:
        result = subprocess.run(
            ["git", "-C", str(root), *args],
            check=True,
            capture_output=True,
            text=True,
            timeout=15,
        )
        return result.stdout.strip()

    try:
        revision = git("rev-parse", "HEAD")
        dirty = bool(git("status", "--porcelain", "--untracked-files=no"))
        diff = subprocess.run(
            ["git", "-C", str(root), "diff", "--binary", "HEAD"],
            check=True,
            capture_output=True,
            timeout=30,
        ).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError("Could not establish llama.cpp source revision.") from exc
    if re.fullmatch(r"[0-9a-fA-F]{40,64}", revision) is None:
        raise ValueError("llama.cpp source revision is not a full Git object ID.")
    return {
        "path": str(root),
        "revision": revision.lower(),
        "tracked_changes": dirty,
        "tracked_diff_sha256": hashlib.sha256(diff).hexdigest(),
    }


def _server_version(executable_path: str | Path) -> str:
    executable = Path(executable_path).expanduser().resolve(strict=True)
    if not executable.is_file():
        raise ValueError("Configured llama-server executable is not a regular file.")
    if not os.access(executable, os.X_OK):
        raise ValueError("Configured llama-server executable is not executable.")
    try:
        result = subprocess.run(
            [str(executable), "--version"],
            check=True,
            capture_output=True,
            text=True,
            timeout=20,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError("Could not execute llama-server --version.") from exc
    output = (result.stdout + "\n" + result.stderr).strip()
    if not output:
        raise ValueError("llama-server --version returned no version information.")
    return output[:4096]


def _build_manifest_record(path: str | Path) -> dict[str, Any]:
    manifest_path = Path(path).expanduser().resolve(strict=True)
    manifest = _load_json_object(manifest_path, "Build manifest")
    record = {
        **_file_identity(manifest_path),
        "sha256": _sha256_file(manifest_path),
        "contents": manifest,
    }

    # If the manifest enumerates linked libraries, bind each one to its bytes.
    libraries = manifest.get("linked_libraries", [])
    if not isinstance(libraries, list):
        raise ValueError("Build manifest linked_libraries must be a list.")
    verified_libraries = []
    for item in libraries:
        library_path = item.get("path") if isinstance(item, dict) else item
        if not isinstance(library_path, str) or not library_path:
            raise ValueError("Build manifest contains an invalid linked-library path.")
        verified_libraries.append({
            **_file_identity(library_path),
            "sha256": _sha256_file(library_path),
        })
    record["linked_libraries"] = verified_libraries
    return record


def _profile_candidate(
    profile_spec_path: str | Path | None,
    identity: dict[str, Any],
    gpu_layers: int,
) -> dict[str, Any] | None:
    if profile_spec_path is None:
        return None
    spec = _load_json_object(profile_spec_path, "Profile specification")
    profile = dict(spec)
    profile["identity"] = identity
    profile["gpu_layers"] = gpu_layers
    profile.setdefault(
        "profile_id",
        "candidate-" + hashlib.sha256(_canonical_json(profile)).hexdigest()[:16],
    )
    candidate = CalibrationCandidate.from_profile(profile)
    normalized = candidate.to_profile()
    normalized["mime_types"] = sorted(normalized["mime_types"])
    return normalized


def _seal_evidence(evidence: dict[str, Any]) -> dict[str, Any]:
    sealed = dict(evidence)
    sealed.pop(_EVIDENCE_HASH_FIELD, None)
    sealed[_EVIDENCE_HASH_FIELD] = hashlib.sha256(_canonical_json(sealed)).hexdigest()
    return sealed


def create_calibration_evidence(
    *,
    executable_path: str | Path,
    source_path: str | Path,
    build_manifest_path: str | Path,
    model_record: Mapping[str, Any],
    projector_record: Mapping[str, Any],
    fit_params_path: str | Path | None,
    profile_spec_path: str | Path | None,
    gpu_identity: Mapping[str, Any],
    runtime: Mapping[str, Any],
    gpu_layers: int,
    model_name: str,
) -> dict[str, Any]:
    """Capture a sealed, read-only identity record for one calibration target."""
    if not isinstance(model_name, str) or not model_name.strip():
        raise ValueError("model_name must be a non-empty string.")
    if not _positive_int(gpu_layers):
        raise ValueError("gpu_layers must be a positive integer.")
    if not isinstance(gpu_identity, Mapping):
        raise ValueError("Physical GPU identity is unavailable.")
    required_gpu = {
        "uuid", "pci_bus_id", "device_name", "total_vram_bytes", "driver_version"
    }
    if not required_gpu.issubset(gpu_identity):
        raise ValueError("Physical GPU identity is incomplete.")
    if not all(
        isinstance(gpu_identity[key], str) and gpu_identity[key].strip()
        for key in ("uuid", "pci_bus_id", "device_name", "driver_version")
    ) or not _positive_int(gpu_identity["total_vram_bytes"]):
        raise ValueError("Physical GPU identity contains invalid values.")
    if not isinstance(runtime, Mapping) or not runtime:
        raise ValueError("Runtime settings must be a non-empty object.")

    model = _verified_artifact_record(model_record, "model")
    projector = _verified_artifact_record(projector_record, "projector")
    server_path = Path(executable_path).expanduser().resolve(strict=True)
    server = {
        **_file_identity(server_path),
        "sha256": _sha256_file(server_path),
        "version": _server_version(server_path),
    }
    fit_params = (
        {
            **_file_identity(fit_params_path),
            "sha256": _sha256_file(fit_params_path),
        }
        if fit_params_path is not None
        else None
    )
    gpu = {
        key: gpu_identity[key]
        for key in (
            "uuid", "pci_bus_id", "device_name", "total_vram_bytes",
            "driver_version",
        )
    }
    identity = {
        "gpu": gpu,
        "model": {key: model[key] for key in ("path", "size_bytes", "mtime_ns")},
        "mmproj": {key: projector[key] for key in ("path", "size_bytes", "mtime_ns")},
        "llama_server": {key: server[key] for key in ("path", "size_bytes", "mtime_ns")},
        "llama_fit_params": (
            {key: fit_params[key] for key in ("path", "size_bytes", "mtime_ns")}
            if fit_params is not None else None
        ),
        "runtime": dict(runtime),
    }
    profile = _profile_candidate(profile_spec_path, identity, gpu_layers)
    evidence = {
        "schema_version": _EVIDENCE_SCHEMA_VERSION,
        "captured_at_unix_ns": time.time_ns(),
        "model_name": model_name,
        "gpu_layers": gpu_layers,
        "identity": identity,
        "artifacts": {
            "model": model,
            "projector": projector,
            "llama_server": server,
            "llama_fit_params": fit_params,
        },
        "source": _source_provenance(source_path),
        "build_manifest": _build_manifest_record(build_manifest_path),
        "profile_candidate": profile,
    }
    return _seal_evidence(evidence)


def read_evidence(path: str | Path) -> dict[str, Any]:
    """Read and authenticate a calibration evidence file."""
    requested_path = Path(path).expanduser()
    if requested_path.is_symlink():
        raise ValueError("Calibration evidence must not be a symbolic link.")
    evidence_path = requested_path.resolve(strict=True)
    if not evidence_path.is_file():
        raise ValueError("Calibration evidence must be a regular, non-symlink file.")
    try:
        evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("Calibration evidence is unreadable or invalid JSON.") from exc
    if not isinstance(evidence, dict) or evidence.get("schema_version") != _EVIDENCE_SCHEMA_VERSION:
        raise ValueError("Calibration evidence schema version is unsupported.")
    supplied_hash = evidence.get(_EVIDENCE_HASH_FIELD)
    if not isinstance(supplied_hash, str) or re.fullmatch(r"[0-9a-f]{64}", supplied_hash) is None:
        raise ValueError("Calibration evidence has no valid integrity seal.")
    expected = dict(evidence)
    expected.pop(_EVIDENCE_HASH_FIELD, None)
    actual_hash = hashlib.sha256(_canonical_json(expected)).hexdigest()
    if actual_hash != supplied_hash:
        raise ValueError("Calibration evidence integrity check failed.")
    return evidence


def write_evidence(path: str | Path, evidence: Mapping[str, Any]) -> Path:
    """Atomically write a sealed evidence record without following symlinks."""
    if not isinstance(evidence, Mapping):
        raise TypeError("evidence must be a mapping.")
    sealed = read_evidence_payload(dict(evidence))
    target = Path(path).expanduser().absolute()
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_symlink():
        raise ValueError("Calibration evidence output cannot be a symbolic link.")
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{target.name}.", suffix=".tmp", dir=target.parent
    )
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(sealed, stream, indent=2, sort_keys=True, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary_name, target)
        os.chmod(target, 0o600)
        directory_fd = os.open(target.parent, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    except Exception:
        try:
            os.unlink(temporary_name)
        except FileNotFoundError:
            pass
        raise
    return target.resolve()


def read_evidence_payload(evidence: dict[str, Any]) -> dict[str, Any]:
    """Validate an in-memory evidence object using the same seal as disk reads."""
    if not isinstance(evidence, dict) or evidence.get("schema_version") != _EVIDENCE_SCHEMA_VERSION:
        raise ValueError("Calibration evidence schema version is unsupported.")
    supplied_hash = evidence.get(_EVIDENCE_HASH_FIELD)
    expected = dict(evidence)
    expected.pop(_EVIDENCE_HASH_FIELD, None)
    actual_hash = hashlib.sha256(_canonical_json(expected)).hexdigest()
    if not isinstance(supplied_hash, str) or supplied_hash != actual_hash:
        raise ValueError("Calibration evidence integrity check failed.")
    return evidence


def verify_calibration_evidence(
    evidence: Mapping[str, Any],
    *,
    executable_path: str | Path,
    source_path: str | Path,
    build_manifest_path: str | Path,
    model_record: Mapping[str, Any],
    projector_record: Mapping[str, Any],
    fit_params_path: str | Path | None,
    profile_spec_path: str | Path | None,
    gpu_identity: Mapping[str, Any],
    runtime: Mapping[str, Any],
    gpu_layers: int,
    model_name: str,
) -> dict[str, Any]:
    """Rebuild current identity and compare it with a previously sealed record."""
    if not isinstance(evidence, Mapping):
        raise TypeError("evidence must be a mapping.")
    captured = read_evidence_payload(dict(evidence))
    current = create_calibration_evidence(
        executable_path=executable_path,
        source_path=source_path,
        build_manifest_path=build_manifest_path,
        model_record=model_record,
        projector_record=projector_record,
        fit_params_path=fit_params_path,
        profile_spec_path=profile_spec_path,
        gpu_identity=gpu_identity,
        runtime=runtime,
        gpu_layers=gpu_layers,
        model_name=model_name,
    )
    captured_comparable = dict(captured)
    current_comparable = dict(current)
    for value in (captured_comparable, current_comparable):
        value.pop("captured_at_unix_ns", None)
        value.pop(_EVIDENCE_HASH_FIELD, None)
    if _canonical_json(captured_comparable) != _canonical_json(current_comparable):
        raise ValueError(
            "Calibration evidence does not match the current executable, model/projector, "
            "source/build, GPU/driver, runtime settings, profile candidate or GPU-layer target."
        )
    return {
        "verified": True,
        "model_name": model_name,
        "gpu_layers": gpu_layers,
        "evidence_sha256": captured[_EVIDENCE_HASH_FIELD],
        "identity": captured["identity"],
    }
