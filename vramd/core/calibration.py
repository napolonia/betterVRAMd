"""Private immutable data types for manager-owned calibration sessions."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from threading import RLock
import re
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
        "candidate", "_lock", "_request_id", "_revoked", "_diagnostic_consumer",
    )

    def __init__(
        self,
        candidate: CalibrationCandidate,
        diagnostic_consumer=None,
    ):
        if not isinstance(candidate, CalibrationCandidate):
            raise TypeError("candidate must be a CalibrationCandidate.")
        if diagnostic_consumer is not None and not callable(diagnostic_consumer):
            raise TypeError("diagnostic_consumer must be callable or None.")
        self.candidate = candidate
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
                r"[0-9a-fA-F]{4}:[0-9a-fA-F]{2}:[0-9a-fA-F]{2}\\.[0-7]",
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
            if event.get("schema_version") != 1 or isinstance(event.get("schema_version"), bool):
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

    def finalize(self) -> dict[str, Any]:
        """Return raw samples and peak-safe minimum, or reject an incomplete run."""
        with self._lock:
            if not self._ended:
                raise RuntimeError("Calibration diagnostics are incomplete; request_end is missing.")
            return {
                "schema_version": 1,
                "device_pci_bus_id": self.expected_pci_bus_id,
                "pid": self._pid,
                "cuda_total_bytes": self._total_bytes,
                "minimum_cuda_free_bytes": min(
                    event["cuda_free_bytes"] for event in self._events
                ),
                "events": tuple(dict(event) for event in self._events),
            }
