"""Private immutable data types for manager-owned calibration sessions."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from threading import RLock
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
