
"""Coordinate model registration, caching and inference lifecycle."""

import hashlib
import logging
import threading
import time
from dataclasses import replace
from pathlib import Path
from typing import Callable

from vramd.core.budget import ResourceBudget
from vramd.core.calibration import CalibrationCandidate
from vramd.core.config import VRAMdConfig
from vramd.inference.base import InferenceBackend
from vramd.models.cache import RAMCacheManager
from vramd.models.estimator import ModelMemoryEstimate, ModelMemoryEstimator
from vramd.models.metadata import ModelMetadataInspector
from vramd.models.llama_estimator import LlamaCppMemoryEstimator
from vramd.models.mmproj import assess_projector_compatibility
from vramd.models.registry import ModelInfo, ModelRegistry
from vramd.models.selector import ModelLayerSelector
from vramd.worker.process import WorkerProcess
from vramd.worker.pool import WorkerPool


logger = logging.getLogger(__name__)

# Compatibility fallback for lightweight integrations predating registry-backed profiles.
MULTIMODAL_ADMISSION_PROFILES: dict[str, dict] = {}


class LifecycleController:
    """Coordinate models, RAM caching and inference processes."""

    def __init__(
        self,
        registry: ModelRegistry,
        cache: RAMCacheManager,
        metadata_inspector: ModelMetadataInspector,
        layer_selector: ModelLayerSelector | None = None,
        config: VRAMdConfig | None = None,
        llama_cpp_estimator: LlamaCppMemoryEstimator | None = None,
        worker_factory=None,
        context_database_provider=None,
    ):
        self._lock = threading.RLock() #Lifecycle concurrency protection

        self.registry = registry
        self.cache = cache
        self.metadata_inspector = metadata_inspector
        self._metadata_cache: dict[tuple[str, int, int], dict] = {}
        self.layer_selector = layer_selector
        self.config = config
        self.llama_cpp_estimator = llama_cpp_estimator or (
            LlamaCppMemoryEstimator(config) if config is not None else None
        )

        def default_worker_factory():
            if context_database_provider is None:
                return WorkerProcess(config)
            return WorkerProcess(
                config,
                context_database_provider=context_database_provider,
            )

        factory = worker_factory or (
            default_worker_factory if config is not None else None
        )
        self.worker_pool = (
            WorkerPool(factory) if factory is not None else None
        )
        # Keep the legacy eager worker on the default path. Injected factories
        # are the sole worker-construction path when supplied.
        self.worker = (
            default_worker_factory()
            if config is not None and worker_factory is None
            else None
        )
        self._model_gpu_layers: dict[str, int] = {}
        self._model_gpu_policy: dict[str, str | float | None] = {}
        self._model_kv_cache_placement: dict[str, str] = {}
        # Advanced-load context belongs to the registered model across internal
        # Worker teardown/recovery, just like its selected GPU policy.
        self._model_context_size: dict[str, int] = {}
        self._model_multimodal_admission: dict[str, dict] = {}
        # Supplied by the manager after its NVML monitor is constructed.
        self.gpu_identity_provider = None
        self._model_last_used: dict[str, float] = {}

        self._active_model: str | None = None
        self._active_gpu_layers: int | None = None
        self._active_gpu_policy: str | float | None = None

    def _worker_for(self, name: str, *, create: bool = True):
        """Return the worker owned by a model, preserving legacy test shells."""
        pool = getattr(self, "worker_pool", None)
        if pool is None:
            return getattr(self, "worker", None)
        worker = pool.get(name)
        current = getattr(self, "worker", None)
        if worker is None and name == getattr(self, "_active_model", None) and current is not None:
            pool.add(name, current)
            worker = current
        if worker is None and create:
            # Reuse the original eagerly-created worker for the first model.
            if current is not None and not pool.models():
                pool.add(name, current)
                worker = current
            else:
                worker = pool.get_or_create(name)
        return worker

    def get_worker_for_model(self, name: str, *, create: bool = True):
        """Return the Worker owned by a model for Scheduler dispatch."""
        return self._worker_for(name, create=create)

    @property
    def active_model(self) -> str | None:
        """Return the currently active model name."""
        with self._lock:
            return self._active_model

    def restore_active_model_selection(self, name: str | None) -> None:
        """Restore the previously selected model pointer without waking any worker."""
        with self._lock:
            if name is None:
                self._active_model = None
                self.worker = None
                self._active_gpu_layers = None
                self._active_gpu_policy = None
                return
            worker = self._worker_for(name, create=False)
            if worker is None or not worker.is_running or worker.is_quarantined:
                self._active_model = None
                self.worker = None
                self._active_gpu_layers = None
                self._active_gpu_policy = None
                return
            self._active_model = name
            self.worker = worker
            self._active_gpu_layers = getattr(self, "_model_gpu_layers", {}).get(name)
            self._active_gpu_policy = getattr(self, "_model_gpu_policy", {}).get(name)

    @property
    def backend(self) -> InferenceBackend | None:
        """Return the active inference backend, if available."""
        with self._lock:
            return self.worker.backend if self.worker else None

    @staticmethod
    def _file_fingerprint(path: str | Path) -> dict:
        resolved = Path(path).expanduser().resolve(strict=True)
        stat = resolved.stat()
        return {
            "path": str(resolved),
            "size_bytes": stat.st_size,
            "mtime_ns": stat.st_mtime_ns,
        }

    @staticmethod
    def _budget_with_multimodal_headroom(
        budget: ResourceBudget,
        additional_vram_headroom_mb: int,
    ) -> ResourceBudget:
        """Reduce only a copied VRAM admission ceiling for image workloads."""
        if (
            isinstance(additional_vram_headroom_mb, bool)
            or not isinstance(additional_vram_headroom_mb, int)
            or additional_vram_headroom_mb < 0
        ):
            raise ValueError("additional_vram_headroom_mb must be a non-negative integer.")
        if additional_vram_headroom_mb == 0:
            return budget
        return replace(
            budget,
            allocatable_vram_mb=max(
                0.0,
                budget.allocatable_vram_mb - additional_vram_headroom_mb,
            ),
        )

    def current_multimodal_calibration_identity(self, name: str) -> dict:
        """Build the exact model/GPU/server/runtime identity used by admission."""
        model = self.registry.get(name)
        if model.mmproj_path is None:
            raise RuntimeError("Model has no registered multimodal projector.")
        identity_provider = getattr(self, "gpu_identity_provider", None)
        if not callable(identity_provider):
            raise RuntimeError("Physical GPU identity is unavailable.")
        gpu_identity = identity_provider()
        required = {
            "uuid", "pci_bus_id", "device_name", "total_vram_bytes",
            "driver_version",
        }
        if not isinstance(gpu_identity, dict) or not required.issubset(gpu_identity):
            raise RuntimeError("Physical GPU identity is incomplete.")
        if not all(
            isinstance(gpu_identity[key], str) and gpu_identity[key].strip()
            for key in ("uuid", "pci_bus_id", "device_name", "driver_version")
        ):
            raise RuntimeError("Physical GPU identity contains invalid fields.")
        total_vram_bytes = gpu_identity["total_vram_bytes"]
        if isinstance(total_vram_bytes, bool) or not isinstance(total_vram_bytes, int) or total_vram_bytes <= 0:
            raise RuntimeError("Physical GPU memory identity is invalid.")
        worker = self._worker_for(name, create=False)
        runtime_config = (
            getattr(worker, "config", None)
            if worker is not None and worker.process is not None
            else None
        ) or self.config
        return {
            "gpu": {key: gpu_identity[key] for key in (
                "uuid", "pci_bus_id", "device_name", "total_vram_bytes", "driver_version"
            )},
            "model": self._file_fingerprint(model.path),
            "mmproj": self._file_fingerprint(model.mmproj_path),
            "llama_server": self._file_fingerprint(runtime_config.llama_server),
            "llama_fit_params": (
                self._file_fingerprint(runtime_config.llama_fit_params)
                if runtime_config.llama_fit_params is not None else None
            ),
            "runtime": {
                "context_size": runtime_config.context_size,
                "parallel_requests": runtime_config.worker_max_parallel_requests,
                "threads": runtime_config.threads,
                "gpu_offload": runtime_config.gpu_offload,
                "kv_cache_placement": getattr(runtime_config, "kv_cache_placement", "gpu"),
                "device_index": runtime_config.device_index,
                "max_vram_mb": runtime_config.max_vram_mb,
                "minimum_free_vram_mb": runtime_config.minimum_free_vram_mb,
                "runtime_overhead_reserve_mb": runtime_config.runtime_overhead_reserve_mb,
                "automatic_budget": runtime_config.automatic_budget,
                "allow_gpu_overcommit": runtime_config.allow_gpu_overcommit,
                "gpu_enabled": runtime_config.gpu_enabled,
                "estimate_safety_multiplier": runtime_config.estimate_safety_multiplier,
            },
        }

    def resolve_multimodal_admission_profile(self, name: str) -> dict | None:
        """Return a profile only when model, projector and server identities match."""
        model = self.registry.get(name)
        if hasattr(model, "multimodal_calibration"):
            calibration = model.multimodal_calibration or {}
            profile = calibration.get("profile") if calibration.get("status") in {"active", "stale"} else None
        else:
            calibration = {}
            profile = MULTIMODAL_ADMISSION_PROFILES.get(name)
        if not isinstance(profile, dict):
            return None
        worker = self._worker_for(name, create=False)
        runtime_config = self.config
        if worker is not None and worker.process is not None:
            runtime_config = getattr(worker, "config", None) or self.config
        try:
            if model.mmproj_path is None:
                return None
            identity_provider = getattr(self, "gpu_identity_provider", None)
            if not callable(identity_provider):
                return None
            gpu_identity = identity_provider()
            if not isinstance(gpu_identity, dict):
                return None
            required_gpu_identity = {
                "uuid", "pci_bus_id", "device_name", "total_vram_bytes",
                "driver_version",
            }
            if not required_gpu_identity.issubset(gpu_identity):
                return None
            if not all(
                isinstance(gpu_identity[key], str) and gpu_identity[key].strip()
                for key in ("uuid", "pci_bus_id", "device_name", "driver_version")
            ):
                return None
            total_vram_bytes = gpu_identity["total_vram_bytes"]
            if (
                isinstance(total_vram_bytes, bool)
                or not isinstance(total_vram_bytes, int)
                or total_vram_bytes <= 0
            ):
                return None
            identity = {
                "gpu": {
                    key: gpu_identity[key]
                    for key in (
                        "uuid", "pci_bus_id", "device_name", "total_vram_bytes",
                        "driver_version",
                    )
                },
                "model": self._file_fingerprint(model.path),
                "mmproj": (
                    self._file_fingerprint(model.mmproj_path)
                    if model.mmproj_path is not None else None
                ),
                "llama_server": self._file_fingerprint(runtime_config.llama_server),
                "llama_fit_params": (
                    self._file_fingerprint(runtime_config.llama_fit_params)
                    if runtime_config.llama_fit_params is not None else None
                ),
                "runtime": {
                    "context_size": runtime_config.context_size,
                    "parallel_requests": runtime_config.worker_max_parallel_requests,
                    "threads": runtime_config.threads,
                    "gpu_offload": runtime_config.gpu_offload,
                    "kv_cache_placement": getattr(runtime_config, "kv_cache_placement", "gpu"),
                    "device_index": runtime_config.device_index,
                    "max_vram_mb": runtime_config.max_vram_mb,
                    "minimum_free_vram_mb": runtime_config.minimum_free_vram_mb,
                    "runtime_overhead_reserve_mb": runtime_config.runtime_overhead_reserve_mb,
                    "automatic_budget": runtime_config.automatic_budget,
                    "allow_gpu_overcommit": runtime_config.allow_gpu_overcommit,
                    "gpu_enabled": runtime_config.gpu_enabled,
                    "estimate_safety_multiplier": runtime_config.estimate_safety_multiplier,
                },
            }
        except Exception:
            # Missing or unavailable physical identity must never fall back
            # to the logical NVML/CUDA device index for profile reuse.
            return None
        if profile.get("identity") != identity:
            if calibration.get("status") == "active" and hasattr(model, "multimodal_calibration"):
                self.registry.set_multimodal_calibration(name, {
                    **calibration, "status": "stale",
                    "reason": "runtime_identity_changed", "stale_detected_at": time.time(),
                })
            return None
        required = {
            "profile_id", "max_images", "max_total_bytes",
            "max_pixels_per_image", "max_total_pixels",
            "mime_types", "additional_vram_headroom_mb", "gpu_layers",
        }
        if not required.issubset(profile):
            return None
        if (
            not isinstance(profile["profile_id"], str)
            or not profile["profile_id"].strip()
            or isinstance(profile["max_images"], bool)
            or not isinstance(profile["max_images"], int)
            or profile["max_images"] < 1
            or isinstance(profile["max_total_bytes"], bool)
            or not isinstance(profile["max_total_bytes"], int)
            or profile["max_total_bytes"] < 1
            or isinstance(profile["max_pixels_per_image"], bool)
            or not isinstance(profile["max_pixels_per_image"], int)
            or profile["max_pixels_per_image"] < 1
            or isinstance(profile["max_total_pixels"], bool)
            or not isinstance(profile["max_total_pixels"], int)
            or profile["max_total_pixels"] < profile["max_pixels_per_image"]
            or not isinstance(profile["mime_types"], (set, frozenset, tuple, list))
            or not profile["mime_types"]
            or not all(
                isinstance(item, str)
                and item in {"image/jpeg", "image/png", "image/webp"}
                for item in profile["mime_types"]
            )
            or isinstance(profile["additional_vram_headroom_mb"], bool)
            or not isinstance(profile["additional_vram_headroom_mb"], int)
            or profile["additional_vram_headroom_mb"] <= 0
            or isinstance(profile["gpu_layers"], bool)
            or not isinstance(profile["gpu_layers"], int)
            or profile["gpu_layers"] <= 0
        ):
            return None
        if calibration.get("status") == "stale" and hasattr(model, "multimodal_calibration"):
            restored = dict(calibration)
            restored["status"] = "active"
            restored.pop("reason", None)
            restored.pop("stale_detected_at", None)
            self.registry.set_multimodal_calibration(name, restored)
        return dict(profile)


    def install_multimodal_calibration_profile(
        self, name: str, profile: dict, *, evidence_path: str | None = None,
        evidence_sha256: str | None = None, experimental: bool = True,
        calibration_summary: dict | None = None,
    ) -> dict:
        """Persist a verified candidate against this model's existing registry entry."""
        from vramd.core.calibration import CalibrationCandidate

        model = self.registry.get(name)
        if model.mmproj_path is None:
            raise ValueError(f"Model '{name}' has no registered multimodal projector.")
        candidate = CalibrationCandidate.from_profile(profile)
        normalized = candidate.to_profile()
        normalized["mime_types"] = sorted(normalized["mime_types"])
        record = {
            "status": "active", "profile": normalized,
            "evidence_path": evidence_path, "evidence_sha256": evidence_sha256,
            "experimental": bool(experimental), "activated_at": time.time(),
            "calibration_summary": calibration_summary,
        }
        self.registry.set_multimodal_calibration(name, record)
        if self.resolve_multimodal_admission_profile(name) is None:
            self.registry.set_multimodal_calibration(name, {
                **record, "status": "stale",
                "reason": "profile_identity_does_not_match_current_runtime",
            })
            raise ValueError(
                "The profile was saved but is stale for the current model, projector, "
                "GPU, server or runtime identity. It remains in the registry for review."
            )
        return dict(record)

    def get_model_gpu_policy(self, name: str) -> str | float | None:
        """Return the last selected GPU policy for a registered model.

        The policy belongs to the model, not to the current Worker process.
        Keep it available while a Worker is being replaced or recovered.
        """
        with self._lock:
            return getattr(self, "_model_gpu_policy", {}).get(name)

    def get_model_kv_cache_placement(self, name: str) -> str | None:
        """Return the last selected KV-cache device for a registered model."""
        with self._lock:
            return getattr(self, "_model_kv_cache_placement", {}).get(name)

    def get_model_context_size(self, name: str) -> int | None:
        """Return a retained Worker's effective context, then the saved selection."""
        with self._lock:
            # Only a Worker explicitly retained in the pool is authoritative here.
            # The legacy self.worker fallback may expose an unrelated/default config.
            pool = getattr(self, "worker_pool", None)
            worker = pool.get(name) if pool is not None else None
            worker_config = (
                getattr(worker, "config", None)
                if worker is not None and getattr(worker, "is_running", False)
                else None
            )
            value = getattr(worker_config, "context_size", None)
            if (
                isinstance(value, bool)
                or not isinstance(value, int)
                or value < 512
            ):
                value = getattr(self, "_model_context_size", {}).get(name)
            if (
                isinstance(value, bool)
                or not isinstance(value, int)
                or value < 512
            ):
                return None
            return value

    def get_retained_worker_snapshot(
        self,
        name: str,
        *,
        require_sleeping: bool = False,
        require_running: bool = True,
        allow_quarantined: bool = False,
    ) -> dict:
        """Return identity and effective settings for one retained worker."""
        with self._lock:
            self.registry.get(name)
            worker = self._worker_for(name, create=False)
            if worker is None or worker.process is None:
                raise RuntimeError(
                    f"Model '{name}' does not have a retained worker process."
                )
            if require_running and not worker.is_running:
                raise RuntimeError(
                    f"Model '{name}' retained worker is not running."
                )
            if worker.is_quarantined and not allow_quarantined:
                raise RuntimeError(
                    f"Model '{name}' retained worker is quarantined."
                )
            if require_sleeping and not worker.is_asleep:
                raise RuntimeError(
                    f"Model '{name}' must be sleeping before calibration; "
                    "the retained worker was left unchanged."
                )
            worker_config = getattr(worker, "config", None)
            if worker_config is None:
                raise RuntimeError(
                    f"Model '{name}' has no retained worker configuration."
                )
            return {
                "config": worker_config,
                "pid": worker.process.pid,
                "gpu_layers": getattr(self, "_model_gpu_layers", {}).get(name),
                "gpu_policy": getattr(self, "_model_gpu_policy", {}).get(name),
                "state": worker.model_state,
                "is_running": worker.is_running,
                "is_quarantined": worker.is_quarantined,
            }

    def get_retained_worker_config(
        self, name: str, *, require_sleeping: bool = True
    ) -> VRAMdConfig:
        """Return the effective config of an existing healthy retained worker."""
        return self.get_retained_worker_snapshot(
            name, require_sleeping=require_sleeping
        )["config"]

    def validate_calibration_candidate(
        self,
        name: str,
        candidate: CalibrationCandidate,
    ) -> dict:
        """Validate a private candidate against the current exact runtime identity."""
        if not isinstance(candidate, CalibrationCandidate):
            raise TypeError("candidate must be a CalibrationCandidate.")
        profile = candidate.to_profile()
        try:
            model = self.registry.get(name)
            if model.mmproj_path is None:
                raise RuntimeError("Calibration requires a registered multimodal projector.")
            identity_provider = getattr(self, "gpu_identity_provider", None)
            if not callable(identity_provider):
                raise RuntimeError("Physical GPU identity is unavailable.")
            gpu_identity = identity_provider()
            required = {
                "uuid", "pci_bus_id", "device_name", "total_vram_bytes",
                "driver_version",
            }
            if not isinstance(gpu_identity, dict) or not required.issubset(gpu_identity):
                raise RuntimeError("Physical GPU identity is incomplete.")
            if not all(
                isinstance(gpu_identity[key], str) and gpu_identity[key].strip()
                for key in ("uuid", "pci_bus_id", "device_name", "driver_version")
            ):
                raise RuntimeError("Physical GPU identity contains invalid fields.")
            total_vram_bytes = gpu_identity["total_vram_bytes"]
            if (
                isinstance(total_vram_bytes, bool)
                or not isinstance(total_vram_bytes, int)
                or total_vram_bytes <= 0
            ):
                raise RuntimeError("Physical GPU memory identity is invalid.")
            worker = self._worker_for(name, create=False)
            worker_config = self.config
            if worker is not None and worker.process is not None:
                if not worker.is_running or worker.is_quarantined:
                    raise RuntimeError(
                        f"Retained worker for '{name}' is not healthy."
                    )
                worker_config = getattr(worker, "config", None)
                if worker_config is None:
                    raise RuntimeError(
                        f"Retained worker for '{name}' has no effective configuration."
                    )
                # GPU-layer placement is deliberately excluded from runtime
                # identity. Automatic calibration may select a safer new
                # placement and replace this healthy sleeping worker after
                # exact admission succeeds. Model/GPU/server/runtime identity
                # remains checked below.
            current_identity = {
                "gpu": {
                    key: gpu_identity[key]
                    for key in (
                        "uuid", "pci_bus_id", "device_name", "total_vram_bytes",
                        "driver_version",
                    )
                },
                "model": self._file_fingerprint(model.path),
                "mmproj": self._file_fingerprint(model.mmproj_path),
                "llama_server": self._file_fingerprint(worker_config.llama_server),
                "llama_fit_params": (
                    self._file_fingerprint(worker_config.llama_fit_params)
                    if worker_config.llama_fit_params is not None else None
                ),
                "runtime": {
                    "context_size": worker_config.context_size,
                    "parallel_requests": worker_config.worker_max_parallel_requests,
                    "threads": worker_config.threads,
                    "gpu_offload": worker_config.gpu_offload,
                    "kv_cache_placement": getattr(worker_config, "kv_cache_placement", "gpu"),
                    "device_index": worker_config.device_index,
                    "max_vram_mb": worker_config.max_vram_mb,
                    "minimum_free_vram_mb": worker_config.minimum_free_vram_mb,
                    "runtime_overhead_reserve_mb": worker_config.runtime_overhead_reserve_mb,
                    "automatic_budget": worker_config.automatic_budget,
                    "allow_gpu_overcommit": worker_config.allow_gpu_overcommit,
                    "gpu_enabled": worker_config.gpu_enabled,
                    "estimate_safety_multiplier": worker_config.estimate_safety_multiplier,
                },
            }
        except Exception as exc:
            raise RuntimeError(
                f"Could not verify the current calibration identity for model '{name}'."
            ) from exc
        if profile["identity"] != current_identity:
            raise RuntimeError(
                "Calibration candidate identity does not match the current model, "
                "projector, server, GPU, driver, and runtime settings."
            )
        return profile

    def get_multimodal_admission_record(self, name: str) -> dict | None:
        """Return a copy of the admission profile used to start a retained worker."""
        with self._lock:
            record = getattr(self, "_model_multimodal_admission", {}).get(name)
            return dict(record) if isinstance(record, dict) else None

    @staticmethod
    def _sha256(
        path: str | Path,
        progress_callback: Callable[[dict], None] | None = None,
        *,
        role: str = "model",
    ) -> str:
        digest = hashlib.sha256()
        file_path = Path(path)
        total = max(1, file_path.stat().st_size)
        processed = 0
        with file_path.open("rb") as file:
            for chunk in iter(lambda: file.read(8 * 1024 * 1024), b""):
                digest.update(chunk)
                processed += len(chunk)
                if progress_callback is not None:
                    progress_callback({
                        "stage": f"hashing_{role}",
                        "progress": min(100, int(processed * 100 / total)),
                        "message": f"Verifying {role} file integrity.",
                    })
        return digest.hexdigest()

    def _inspect_file_record(
        self,
        path: str | Path,
        *,
        role: str = "model",
        progress_callback: Callable[[dict], None] | None = None,
    ) -> dict:
        fingerprint = self._file_fingerprint(path)
        if progress_callback is not None:
            progress_callback({
                "stage": f"inspecting_{role}",
                "progress": None,
                "message": f"Reading {role} GGUF metadata.",
            })
        metadata = self.metadata_inspector.inspect(fingerprint["path"])
        if progress_callback is not None:
            progress_callback({
                "stage": f"hashing_{role}",
                "progress": 0,
                "message": f"Verifying {role} file integrity.",
            })
        return {
            **fingerprint,
            "sha256": self._sha256(
                fingerprint["path"], progress_callback, role=role
            ),
            "metadata": metadata,
        }

    def _build_inspection_record(
        self,
        model_path: str | Path,
        projector_path: str | Path | None,
        *,
        progress_callback: Callable[[dict], None] | None = None,
    ) -> dict:
        model_record = self._inspect_file_record(
            model_path, role="model", progress_callback=progress_callback
        )
        projector_record = (
            self._inspect_file_record(
                projector_path, role="projector", progress_callback=progress_callback
            )
            if projector_path is not None
            else None
        )
        if projector_record is None:
            compatibility = {
                "status": "none",
                "reasons": [],
            }
        else:
            result = assess_projector_compatibility(
                model_record["metadata"],
                projector_record["metadata"],
            )
            compatibility = {
                "status": result.status,
                "reasons": list(result.reasons),
            }
        return {
            "version": 1,
            "model": model_record,
            "projector": projector_record,
            "compatibility": compatibility,
        }

    def _record_file_is_current(
        self, path: str | Path | None, record: dict | None
    ) -> bool:
        if path is None:
            return record is None
        if not isinstance(record, dict):
            return False
        try:
            fingerprint = self._file_fingerprint(path)
        except (OSError, RuntimeError):
            return False
        return all(
            record.get(key) == fingerprint.get(key)
            for key in ("path", "size_bytes", "mtime_ns")
        ) and isinstance(record.get("sha256"), str) and isinstance(
            record.get("metadata"), dict
        )

    def _verified_inspection_record(
        self, name: str, *, force: bool = False,
        inspection_events: list[dict[str, str]] | None = None,
    ) -> dict:
        model = self.registry.get(name)
        previous = self.registry.get_inspection(name)
        projector_path = model.mmproj_path
        previous_model = previous.get("model") if isinstance(previous, dict) else None
        previous_projector = previous.get("projector") if isinstance(previous, dict) else None

        def prepare_file(role: str, path, cached):
            if path is None:
                return None
            fingerprint = self._file_fingerprint(path)
            if not force and self._record_file_is_current(path, cached):
                if inspection_events is not None:
                    inspection_events.append({
                        "role": role,
                        "action": "fingerprint_cache_hit",
                        "path": fingerprint["path"],
                    })
                return cached
            current_hash = self._sha256(fingerprint["path"])
            if (
                not force
                and isinstance(cached, dict)
                and cached.get("sha256") == current_hash
                and isinstance(cached.get("metadata"), dict)
            ):
                if inspection_events is not None:
                    inspection_events.append({
                        "role": role,
                        "action": "hash_verified_metadata_reused",
                        "path": fingerprint["path"],
                    })
                return {
                    **fingerprint,
                    "sha256": current_hash,
                    "metadata": cached["metadata"],
                }
            metadata = self.metadata_inspector.inspect(fingerprint["path"])
            if inspection_events is not None:
                inspection_events.append({
                    "role": role,
                    "action": "metadata_reinspected",
                    "path": fingerprint["path"],
                })
            return {
                **fingerprint,
                "sha256": current_hash,
                "metadata": metadata,
            }

        model_record = prepare_file("model", model.path, previous_model)
        projector_record = prepare_file("projector", projector_path, previous_projector)
        if projector_record is None:
            compatibility = {"status": "none", "reasons": []}
        else:
            result = assess_projector_compatibility(
                model_record["metadata"], projector_record["metadata"]
            )
            compatibility = {
                "status": result.status,
                "reasons": list(result.reasons),
            }
        record = {
            "version": 1,
            "model": model_record,
            "projector": projector_record,
            "compatibility": compatibility,
        }
        if record != previous:
            self.registry.set_inspection(name, record)
        for file_record in (model_record, projector_record):
            if file_record is not None:
                key = (
                    file_record["path"],
                    file_record["size_bytes"],
                    file_record["mtime_ns"],
                )
                self._metadata_cache[key] = dict(file_record["metadata"])
        return record

    def register_model(
        self,
        path: str,
        *,
        mmproj_path: str | None = None,
        progress_callback: Callable[[dict], None] | None = None,
    ) -> ModelInfo:
        """Inspect and identify GGUF files before persisting a registration."""
        with self._lock:
            model_path = Path(path).expanduser().resolve()
            if not model_path.is_file():
                raise FileNotFoundError(f"Model file not found: {model_path}")
            projector_path = (
                Path(mmproj_path).expanduser().resolve()
                if mmproj_path is not None
                else self.registry._find_projector(model_path)
            )
            if model_path.suffix.lower() != ".gguf":
                raise ValueError("Only GGUF models are supported.")
            if model_path.name.lower().startswith("mmproj-"):
                raise ValueError(
                    "Multimodal projectors cannot be registered as independent models."
                )
            if projector_path is not None:
                if not projector_path.is_file():
                    raise FileNotFoundError(
                        f"Multimodal projector file not found: {projector_path}"
                    )
                if projector_path.suffix.lower() != ".gguf":
                    raise ValueError("Multimodal projector must be a GGUF file.")
                if projector_path == model_path:
                    raise ValueError(
                        "Model and multimodal projector must be different files."
                    )
                if projector_path.parent != model_path.parent:
                    raise ValueError(
                        "Model and multimodal projector must be in the same directory."
                    )
            # Registration is deliberately strict: invalid GGUFs never enter
            # the registry, and their full metadata/content identity is saved.
            record = self._build_inspection_record(
                model_path, projector_path, progress_callback=progress_callback
            )
            if progress_callback is not None:
                progress_callback({
                    "stage": "persisting_registration",
                    "progress": None,
                    "message": "Saving model registration and verified metadata.",
                })
            model = self.registry.register(
                model_path,
                **({"mmproj_path": projector_path} if mmproj_path is not None else {}),
                inspection=record,
            )
            for file_record in (record["model"], record["projector"]):
                if file_record is not None:
                    key = (
                        file_record["path"],
                        file_record["size_bytes"],
                        file_record["mtime_ns"],
                    )
                    self._metadata_cache[key] = dict(file_record["metadata"])
            if progress_callback is not None:
                progress_callback({
                    "stage": "registration_complete" if model.mmproj_path is not None else "completed",
                    "progress": 90 if model.mmproj_path is not None else 100,
                    "message": (
                        f"Model {model.name} registered successfully. "
                        + (
                            "Starting automatic multimodal calibration."
                            if model.mmproj_path is not None
                            else "No multimodal projector is associated."
                        )
                    ),
                })
            return model
            for file_record in (record["model"], record["projector"]):
                if file_record is not None:
                    key = (
                        file_record["path"],
                        file_record["size_bytes"],
                        file_record["mtime_ns"],
                    )
                    self._metadata_cache[key] = dict(file_record["metadata"])
            return model

    def set_model_projector(
        self, name: str, path: str | None
    ) -> ModelInfo:
        """Change projector association and refresh its persisted inspection."""
        with self._lock:
            self.registry.get(name)
            cached_names = {
                item["name"] for item in self.cache.list_cached()
            }
            worker = self._worker_for(name, create=False)
            if (
                name == self._active_model
                or name in cached_names
                or (worker is not None and worker.process is not None)
                or (worker is not None and worker.is_running)
            ):
                raise RuntimeError(
                    "Unload the active worker and release model mappings "
                    "before changing a projector association."
                )
            # Ensure the main model metadata is already verified, then reuse it.
            existing = self._verified_inspection_record(name)
            model = self.registry.get(name)
            previous_path = model.mmproj_path
            updated = self.registry.set_projector(name, path)
            try:
                projector_record = (
                    self._inspect_file_record(updated.mmproj_path)
                    if updated.mmproj_path is not None
                    else None
                )
                if projector_record is None:
                    compatibility = {"status": "none", "reasons": []}
                else:
                    result = assess_projector_compatibility(
                        existing["model"]["metadata"],
                        projector_record["metadata"],
                    )
                    compatibility = {
                        "status": result.status,
                        "reasons": list(result.reasons),
                    }
                record = {
                    "version": 1,
                    "model": existing["model"],
                    "projector": projector_record,
                    "compatibility": compatibility,
                }
                self.registry.set_inspection(name, record)
                if projector_record is not None:
                    key = (
                        projector_record["path"],
                        projector_record["size_bytes"],
                        projector_record["mtime_ns"],
                    )
                    self._metadata_cache[key] = dict(projector_record["metadata"])
            except Exception:
                self.registry.set_projector(name, previous_path)
                raise
            return updated

    def unload_model(
        self, name: str | None = None, *, all_models: bool = False
    ) -> str | None:
        """Release one model, or all worker resources, without unregistering models."""

        with self._lock:
            if all_models:
                self.shutdown()
                return None
            target = self._active_model if name is None else name
            if target is None:
                if self._has_tracked_worker() or self.cache.list_cached():
                    self.shutdown()
                return None

            self.registry.get(target)
            if target != self._active_model:
                cached_names = {
                    item["name"] for item in self.cache.list_cached()
                }
                worker = self._worker_for(target, create=False)
                if target not in cached_names and worker is None:
                    getattr(self, "_model_gpu_policy", {}).pop(target, None)
                    getattr(self, "_model_context_size", {}).pop(target, None)
                    getattr(self, "_model_kv_cache_placement", {}).pop(target, None)
                    return None
            self._unload_model(target)
            getattr(self, "_model_gpu_policy", {}).pop(target, None)
            getattr(self, "_model_context_size", {}).pop(target, None)
            getattr(self, "_model_kv_cache_placement", {}).pop(target, None)
            return target

    def unregister_model(self, name: str) -> None:
        """Unregister a model after safely releasing associated resources."""

        with self._lock:
            self.registry.get(name)

            cached_names = {
                item["name"]
                for item in self.cache.list_cached()
            }

            worker = self._worker_for(name, create=False)
            if (
                name == self._active_model
                or name in cached_names
                or worker is not None
            ):
                self._unload_model(name)

            getattr(self, "_model_gpu_policy", {}).pop(name, None)
            getattr(self, "_model_context_size", {}).pop(name, None)
            getattr(self, "_model_kv_cache_placement", {}).pop(name, None)
            self.registry.unregister(name)

    def _inspect_metadata_cached(self, path: str | Path) -> dict:
        """Inspect metadata once per file signature, avoiding repeated GGUF parsing."""
        resolved = Path(path).expanduser().resolve(strict=True)
        stat = resolved.stat()
        key = (str(resolved), stat.st_size, stat.st_mtime_ns)
        cache = getattr(self, "_metadata_cache", None)
        if cache is None:
            cache = {}
            self._metadata_cache = cache
        cached = cache.get(key)
        if cached is not None:
            return dict(cached)
        metadata = self.metadata_inspector.inspect(resolved)
        self._metadata_cache = {
            cache_key: value for cache_key, value in cache.items()
            if cache_key[0] != str(resolved)
        }
        self._metadata_cache[key] = dict(metadata)
        return dict(metadata)

    def inspect_projector_paths(
        self, model_path: str | Path, projector_path: str | Path | None
    ) -> dict:
        """Return compatibility for a model/projector pair without loading weights."""
        with self._lock:
            metadata = self._inspect_metadata_cached(model_path)
            if projector_path is None:
                return {
                    "mmproj_compatibility": "none",
                    "mmproj_compatibility_reasons": [],
                }
            projector = self._inspect_metadata_cached(projector_path)
            compatibility = assess_projector_compatibility(metadata, projector)
            return {
                "mmproj_compatibility": compatibility.status,
                "mmproj_compatibility_reasons": list(compatibility.reasons),
            }

    def inspect_model_with_diagnostics(
        self, name: str
    ) -> tuple[dict, list[dict[str, str]]]:
        """Return inspected metadata and per-file cache/hash/inspection actions."""
        inspection_events: list[dict[str, str]] = []
        with self._lock:
            record = self._verified_inspection_record(
                name, inspection_events=inspection_events
            )
            metadata = dict(record["model"]["metadata"])
            metadata.update({
                "mmproj_compatibility": record["compatibility"]["status"],
                "mmproj_compatibility_reasons": list(
                    record["compatibility"]["reasons"]
                ),
            })
            return metadata, inspection_events

    def inspect_model_with_status(self, name: str) -> tuple[dict, bool]:
        """Return inspected metadata and whether metadata content was reused."""
        metadata, events = self.inspect_model_with_diagnostics(name)
        metadata_reinspected = any(
            event.get("action") == "metadata_reinspected"
            for event in events
        )
        return metadata, not metadata_reinspected

    def inspect_model(self, name: str, *, force: bool = False) -> dict:
        """Return persisted inspection metadata; force re-hashes and re-inspects files."""
        with self._lock:
            record = self._verified_inspection_record(name, force=force)
            metadata = dict(record["model"]["metadata"])
            metadata.update({
                "mmproj_compatibility": record["compatibility"]["status"],
                "mmproj_compatibility_reasons": list(
                    record["compatibility"]["reasons"]
                ),
            })
            return metadata

    def select_model_configuration(
        self,
        name: str,
        budget: ResourceBudget,
        gpu: str | float | None = None,
        *,
        context_size: int | None = None,
        parallel_requests: int | None = None,
        threads: int | None = None,
        kv_cache_placement: str | None = None,
        exact_gpu_layers: int | None = None,
    ) -> ModelMemoryEstimate:
        """Select a feasible CPU/GPU configuration without loading."""
        with self._lock:
            if gpu is None:
                gpu = self.config.gpu_offload  
            
            if self.layer_selector is None:
                raise RuntimeError(
                    "ModelLayerSelector has not been configured."
                )

            model = self.registry.get(name)
            metadata = self.inspect_model(name)
            if model.mmproj_path is not None:
                if not model.mmproj_path.is_file():
                    raise FileNotFoundError(
                        f"Configured multimodal projector not found: "
                        f"{model.mmproj_path}"
                    )
                metadata = dict(metadata)
                metadata["auxiliary_weight_bytes"] = (
                    model.mmproj_path.stat().st_size
                )

            selector = self.layer_selector
            original_estimator = selector.estimator
            configured_context = getattr(self.config, "context_size", 2048)
            configured_parallel = getattr(
                self.config, "worker_max_parallel_requests", 1
            )
            estimator_context = getattr(original_estimator, "context_size", None)
            estimator_parallel = getattr(
                original_estimator, "parallel_requests", None
            )
            if (
                isinstance(estimator_context, bool)
                or not isinstance(estimator_context, int)
                or estimator_context <= 0
            ):
                estimator_context = configured_context
            if (
                isinstance(estimator_parallel, bool)
                or not isinstance(estimator_parallel, int)
                or estimator_parallel <= 0
            ):
                estimator_parallel = configured_parallel
            effective_context_size = (
                context_size if context_size is not None else estimator_context
            )
            effective_parallel_requests = (
                parallel_requests
                if parallel_requests is not None else estimator_parallel
            )
            effective_threads = (
                threads if threads is not None
                else getattr(self.config, "threads", 4)
            )
            effective_kv_cache_placement = (
                getattr(self.config, "kv_cache_placement", "gpu")
                if kv_cache_placement is None else kv_cache_placement
            )
            if (
                not isinstance(effective_kv_cache_placement, str)
                or effective_kv_cache_placement not in {"gpu", "ram"}
            ):
                raise ValueError("kv_cache_placement must be 'gpu' or 'ram'.")
            if (
                effective_context_size != original_estimator.context_size
                or effective_parallel_requests != original_estimator.parallel_requests
            ):
                safety_margin = getattr(
                    original_estimator, "safety_margin", 1.15
                )
                if (
                    isinstance(safety_margin, bool)
                    or not isinstance(safety_margin, (int, float))
                    or safety_margin <= 0
                ):
                    safety_margin = 1.15
                selector.estimator = ModelMemoryEstimator(
                    context_size=effective_context_size,
                    parallel_requests=effective_parallel_requests,
                    safety_margin=float(safety_margin),
                )
            try:
                allow_gpu_overcommit = bool(
                    getattr(self.config, "allow_gpu_overcommit", False)
                    and getattr(self.config, "gpu_enabled", False)
                    and budget.total_vram_mb > 0
                )
                if exact_gpu_layers is not None:
                    if (
                        isinstance(exact_gpu_layers, bool)
                        or not isinstance(exact_gpu_layers, int)
                        or exact_gpu_layers < 0
                    ):
                        raise ValueError("exact_gpu_layers must be a non-negative integer.")
                    if exact_gpu_layers > 0 and not budget.gpu_allowed and not allow_gpu_overcommit:
                        raise RuntimeError(
                            "An exact GPU-layer placement was requested, but GPU "
                            "offloading is unavailable under the current resource budget."
                        )
                    estimate = selector.estimator.estimate(
                        metadata,
                        budget,
                        gpu_layers=exact_gpu_layers,
                        allow_gpu_overcommit=allow_gpu_overcommit,
                        kv_cache_placement=effective_kv_cache_placement,
                    )
                    if not estimate.feasible:
                        reasons = selector._resource_limit_reasons(estimate, budget)
                        detail = "; ".join(reasons) or "the estimator could not establish a safe fit"
                        raise RuntimeError(
                            f"Requested exact GPU placement ({exact_gpu_layers}/"
                            f"{estimate.total_layers} layers) is not feasible under "
                            f"the current resource budget: {detail}."
                        )
                else:
                    estimate = selector.select(
                        metadata=metadata,
                        budget=budget,
                        gpu=gpu,
                        allow_gpu_overcommit=allow_gpu_overcommit,
                        kv_cache_placement=effective_kv_cache_placement,
                    )
                return self._apply_llama_cpp_admission(
                    selector=selector,
                    metadata=metadata,
                    model=model,
                    budget=budget,
                    gpu=gpu,
                    estimate=estimate,
                    context_size=effective_context_size,
                    parallel_requests=effective_parallel_requests,
                    threads=effective_threads,
                    kv_cache_placement=effective_kv_cache_placement,
                    allow_gpu_overcommit=allow_gpu_overcommit,
                    exact_gpu_layers=exact_gpu_layers,
                )
            finally:
                selector.estimator = original_estimator

    def _apply_llama_cpp_admission(
        self,
        *,
        selector,
        metadata: dict,
        model: ModelInfo,
        budget: ResourceBudget,
        gpu: str | float,
        estimate: ModelMemoryEstimate,
        context_size: int,
        parallel_requests: int,
        threads: int,
        kv_cache_placement: str,
        allow_gpu_overcommit: bool,
        exact_gpu_layers: int | None = None,
    ) -> ModelMemoryEstimate:
        """Use llama.cpp's no-allocation fit estimate for supplementary admission."""
        estimator = getattr(self, "llama_cpp_estimator", None)
        model_path = getattr(model, "path", None)
        if estimator is None or model_path is None:
            return estimate

        current = estimate
        rejection_detail = None
        for attempt in range(4):
            fit_estimate = estimator.estimate(
                model_path,
                context_size=context_size,
                gpu_layers=current.gpu_layers,
                mmproj_path=getattr(model, "mmproj_path", None),
                parallel_requests=parallel_requests,
                threads=threads,
                kv_cache_placement=kv_cache_placement,
            )
            current.llama_cpp = fit_estimate
            if not fit_estimate.get("available"):
                details = "; ".join(fit_estimate.get("warnings") or [])
                current.warnings.append(
                    "llama.cpp no-allocation fit estimate is unavailable"
                    + (f": {details}" if details else ".")
                )
                return current

            # Preserve fit-helper diagnostics on successful estimates too.
            for warning in fit_estimate.get("warnings") or []:
                if warning not in current.warnings:
                    current.warnings.append(warning)

            fit_ram = float(fit_estimate.get("estimated_ram_mb") or 0.0)
            fit_vram = float(fit_estimate.get("estimated_vram_mb") or 0.0)
            primary_ram = current.estimated_ram_mb
            primary_vram = current.estimated_vram_mb
            required_ram = max(primary_ram, fit_ram)
            required_vram = max(primary_vram, fit_vram)
            ram_fits = required_ram <= budget.allocatable_ram_mb
            vram_fits = required_vram <= budget.allocatable_vram_mb

            if ram_fits and (vram_fits or (allow_gpu_overcommit and current.gpu_layers > 0)):
                current.estimated_ram_mb = round(required_ram, 2)
                current.estimated_vram_mb = round(required_vram, 2)
                current.available_ram_mb = budget.allocatable_ram_mb
                current.available_vram_mb = budget.allocatable_vram_mb
                current.feasible = True
                if fit_ram > primary_ram or fit_vram > primary_vram:
                    current.warnings.append(
                        "Admission includes llama.cpp's no-allocation fit estimate "
                        f"for context, compute buffers and projector: "
                        f"{fit_ram:.2f} MiB RAM, {fit_vram:.2f} MiB VRAM."
                    )
                if rejection_detail:
                    current.warnings.append(
                        "Automatic GPU placement was reduced because "
                        f"{rejection_detail}; selected "
                        f"{current.gpu_layers}/{current.total_layers} GPU layers."
                    )
                if not vram_fits:
                    current.warnings.append(
                        "GPU budget overcommit is enabled; llama.cpp's estimated "
                        "VRAM footprint exceeds the effective budget."
                    )
                return current

            current.estimated_ram_mb = round(required_ram, 2)
            current.estimated_vram_mb = round(required_vram, 2)
            current.available_ram_mb = budget.allocatable_ram_mb
            current.available_vram_mb = budget.allocatable_vram_mb
            current.feasible = False

            if (
                exact_gpu_layers is not None
                or gpu != "auto"
                or current.gpu_layers == 0
            ):
                raise RuntimeError(
                    "llama.cpp no-allocation estimate exceeds the effective "
                    f"resource budget (RAM {required_ram:.2f}/{budget.allocatable_ram_mb:.2f} MiB, "
                    f"VRAM {required_vram:.2f}/{budget.allocatable_vram_mb:.2f} MiB)."
                )

            overhead_ram = max(0.0, fit_ram - primary_ram)
            overhead_vram = max(0.0, fit_vram - primary_vram)
            if overhead_ram <= 0 and overhead_vram <= 0:
                raise RuntimeError(
                    "llama.cpp reported an infeasible resource footprint, but "
                    "no additional overhead could be derived for a safer placement."
                )

            rejection_detail = (
                f"higher placement ({current.gpu_layers}/{current.total_layers} "
                f"GPU layers) rejected by llama.cpp fit estimate "
                f"({fit_vram:.2f} MiB VRAM)"
            )
            adjusted_budget = replace(
                budget,
                allocatable_ram_mb=max(0.0, budget.allocatable_ram_mb - overhead_ram),
                allocatable_vram_mb=max(0.0, budget.allocatable_vram_mb - overhead_vram),
            )
            previous_layers = current.gpu_layers
            current = selector.select(
                metadata=metadata,
                budget=adjusted_budget,
                gpu="auto",
                allow_gpu_overcommit=False,
                kv_cache_placement=kv_cache_placement,
            )
            if current.gpu_layers >= previous_layers:
                raise RuntimeError(
                    "llama.cpp's additional estimated footprint exceeds the safe budget and "
                    "automatic GPU placement could not reduce the offload safely."
                )

        raise RuntimeError(
            "No GPU placement passed llama.cpp's no-allocation context, compute-buffer "
            "and projector memory admission checks after four adjustments."
            + (f" Last rejection: {rejection_detail}." if rejection_detail else "")
        )

    def load_model(
        self,
        name: str,
        budget: ResourceBudget,
        gpu: str | float | None = None,
        *,
        force: bool = False,
        context_size: int | None = None,
        parallel_requests: int | None = None,
        threads: int | None = None,
        kv_cache_placement: str | None = None,
        progress_callback=None,
    ) -> InferenceBackend:
        """Load or wake a registered model without submitting inference."""
        with self._lock:
            # The shared prepare/load path validates registration before it
            # uses model metadata. Avoid an eager duplicate registry lookup.
            effective_gpu = self.config.gpu_offload if gpu is None else gpu
            effective_context_size = (
                self.config.context_size if context_size is None else context_size
            )
            effective_parallel_requests = (
                self.config.worker_max_parallel_requests
                if parallel_requests is None else parallel_requests
            )
            effective_threads = self.config.threads if threads is None else threads
            effective_kv_cache_placement = (
                getattr(self.config, "kv_cache_placement", "gpu")
                if kv_cache_placement is None else kv_cache_placement
            )
            worker = self._worker_for(name, create=False)
            if worker is not None and worker.is_running:
                worker_config = getattr(worker, "config", self.config)
                retained_policy = getattr(self, "_model_gpu_policy", {}).get(name)
                if (
                    retained_policy != effective_gpu
                    or getattr(worker_config, "context_size", None) != effective_context_size
                    or getattr(worker_config, "worker_max_parallel_requests", None)
                    != effective_parallel_requests
                    or getattr(worker_config, "threads", None) != effective_threads
                    or getattr(worker_config, "kv_cache_placement", "gpu") != effective_kv_cache_placement
                ):
                    self._unload_model(name)
            options = {
                "name": name,
                "budget": budget,
                "gpu": effective_gpu,
                "force": force,
                "context_size": effective_context_size,
                "parallel_requests": effective_parallel_requests,
                "threads": effective_threads,
                "kv_cache_placement": effective_kv_cache_placement,
            }
            if callable(progress_callback):
                options["progress_callback"] = progress_callback
            backend = self.prepare_model_for_inference(**options)
            # Capture the effective launch context only after a successful
            # load/wake. Internal recovery must retain this value, while an
            # explicit user unload clears it.
            getattr(self, "_model_context_size", {}).update({
                name: effective_context_size
            })
            getattr(self, "_model_kv_cache_placement", {}).update({
                name: effective_kv_cache_placement
            })
            return backend

    def _cache_model(self, name: str):
        """Create a temporary read-only mapping for inference."""
        with self._lock:
            model = self.registry.get(name)

            cached_names = {
                item["name"]
                for item in self.cache.list_cached()
            }

            if name in cached_names:
                return self.cache.get(name)
            return self.cache.load(name, model)


    def _load_model(
        self,
        name: str,
        budget: ResourceBudget,
        gpu: str | float | None = None,
        context_size: int | None = None,
        parallel_requests: int | None = None,
        threads: int | None = None,
        kv_cache_placement: str | None = None,
        progress_callback=None,
        exact_gpu_layers: int | None = None,
    ):
        """
        Select, cache and start one model.

        Resource evaluation must succeed before model caching
        or worker startup.

        The caller must supply a current resource budget.
        """
        with self._lock:
            if gpu is None:
                gpu = self.config.gpu_offload
            effective_kv_cache_placement = (
                getattr(self.config, "kv_cache_placement", "gpu")
                if kv_cache_placement is None else kv_cache_placement
            )
            worker_config = self.config
            if (
                context_size is not None
                or parallel_requests is not None
                or threads is not None
                or effective_kv_cache_placement
                != getattr(self.config, "kv_cache_placement", "gpu")
            ):
                worker_updates = {}
                if context_size is not None:
                    worker_updates["context_size"] = context_size
                if parallel_requests is not None:
                    worker_updates["worker_max_parallel_requests"] = parallel_requests
                if threads is not None:
                    worker_updates["threads"] = threads
                worker_updates["kv_cache_placement"] = effective_kv_cache_placement
                worker_config = VRAMdConfig.model_validate({
                    **self.config.model_dump(mode="python"),
                    **worker_updates,
                })
            
            worker = self._worker_for(name, create=False)
            if worker is None and getattr(self, "worker_pool", None) is None:
                raise RuntimeError("WorkerProcess requires a configuration.")
            if worker is not None and worker.is_running:
                raise RuntimeError(
                    f"Worker for model '{name}' is already running."
                )

            # Clear only this model's stale, terminated worker.
            if worker is not None and worker.process is not None:
                worker.stop()
                if worker.process is not None:
                    raise RuntimeError(
                        f"Cannot load '{name}' while its previous worker remains tracked."
                    )

            model = self.registry.get(name)

            # Evaluate resource requirements before caching or loading.

            estimate_options = {
                "name": name, "budget": budget, "gpu": gpu,
                "kv_cache_placement": effective_kv_cache_placement,
            }
            if context_size is not None:
                estimate_options["context_size"] = context_size
            if parallel_requests is not None:
                estimate_options["parallel_requests"] = parallel_requests
            estimate_options["threads"] = worker_config.threads
            if exact_gpu_layers is not None:
                estimate_options["exact_gpu_layers"] = exact_gpu_layers
            estimate = self.select_model_configuration(**estimate_options)

            if not estimate.feasible:
                raise RuntimeError(
                    "Selected model configuration is not feasible "
                    "under the current resource budget."
                )

            selected_gpu_layers = estimate.gpu_layers

            cached_names = {
                item["name"]
                for item in self.cache.list_cached()
            }

            cache_created = False

            if name not in cached_names:
                self._cache_model(name)
                cache_created = True

            # Create/attach the worker only after resource admission and cache
            # mapping have succeeded. A rejected preflight leaves no empty
            # WorkerPool entry behind.
            worker = self._worker_for(name)
            if worker is None:
                raise RuntimeError("WorkerProcess requires a configuration.")
            if worker_config is not self.config:
                worker.config = worker_config
            self.worker = worker
            self._active_model = name

            try:
                if callable(progress_callback):
                    progress_callback("starting_worker", "Starting the model's managed worker.")
                worker_options = {
                    "model_path": model.path,
                    "gpu_layers": selected_gpu_layers,
                    "mmproj_path": model.mmproj_path,
                }
                if callable(progress_callback):
                    worker_options["progress_callback"] = progress_callback
                backend = worker.start(**worker_options)

                if not worker.is_running:
                    raise RuntimeError(
                        "Inference worker stopped immediately "
                        "after becoming ready."
                    )

                self._active_gpu_layers = selected_gpu_layers
                self._active_gpu_policy = gpu
                self._model_gpu_layers[name] = selected_gpu_layers
                self._model_gpu_policy[name] = gpu
                getattr(self, "_model_context_size", {}).update({
                    name: worker_config.context_size
                })
                getattr(self, "_model_kv_cache_placement", {}).update({
                    name: effective_kv_cache_placement
                })
                self._touch_model(name)
                return backend

            except Exception as exc:

                # Clean up a tracked process if startup failed.
                if (
                    worker.process is not None
                    and not worker.is_running
                ):
                    try:
                        worker.stop()
                    except Exception as cleanup_error:
                        raise RuntimeError(
                            f"Model '{name}' startup failed and worker "
                            f"cleanup also failed: {cleanup_error}"
                        ) from exc

                # Preserve model identity and cache if the worker
                # process remains tracked.
                if worker.process is not None or worker.is_running:
                    raise RuntimeError(
                        f"Model '{name}' startup failed and its worker "
                        "process remains tracked. The model mapping "
                        "has been retained for safe cleanup."
                    ) from exc

                # Startup cleanup succeeded. The stopped Worker object is
                # not a retained model and must not remain in the pool,
                # otherwise settings changes are incorrectly blocked.
                pool = getattr(self, "worker_pool", None)
                if pool is not None and pool.get(name) is worker:
                    pool.remove(name)
                if getattr(self, "worker", None) is worker:
                    self.worker = None

                self._active_model = None
                self._active_gpu_layers = None
                self._active_gpu_policy = None

                # Only release a mapping created by this load attempt.
                if cache_created:
                    try:
                        self.cache.unload(name)
                    except Exception as cleanup_error:
                        raise RuntimeError(
                            f"Model '{name}' startup failed and its "
                            f"cache cleanup also failed: {cleanup_error}"
                        ) from exc

                raise


    def _load_with_recovery(
        self,
        name: str,
        budget: ResourceBudget,
        gpu: str | float | None,
        context_size: int | None = None,
        parallel_requests: int | None = None,
        threads: int | None = None,
        kv_cache_placement: str | None = None,
        progress_callback=None,
        exact_gpu_layers: int | None = None,
    ) -> InferenceBackend:
        """Load a model and retry cleanup if startup leaves tracked state."""
        try:
            load_options = {"name": name, "budget": budget, "gpu": gpu}
            if context_size is not None:
                load_options["context_size"] = context_size
            if parallel_requests is not None:
                load_options["parallel_requests"] = parallel_requests
            if threads is not None:
                load_options["threads"] = threads
            if kv_cache_placement is not None:
                load_options["kv_cache_placement"] = kv_cache_placement
            if callable(progress_callback):
                load_options["progress_callback"] = progress_callback
            if exact_gpu_layers is not None:
                load_options["exact_gpu_layers"] = exact_gpu_layers
            return self._load_model(**load_options)
        except Exception as load_error:
            worker = self._worker_for(name, create=False)
            if worker is not None and (
                worker.process is not None or worker.is_running
            ):
                try:
                    self._unload_model(name)
                except Exception as cleanup_error:
                    raise RuntimeError(
                        "Model loading failed and recovery cleanup "
                        f"also failed: {cleanup_error}"
                    ) from load_error
            raise

    def _touch_model(self, name: str) -> None:
        """Record the last successful use of a retained model."""
        last_used = getattr(self, "_model_last_used", None)
        if last_used is None:
            self._model_last_used = {}
            last_used = self._model_last_used
        last_used[name] = time.monotonic()

    def _enforce_retained_worker_limit(self) -> list[str]:
        """Evict least-recently-used sleeping workers above the configured cap.

        Only workers confirmed asleep are eligible for retention eviction.
        Live active, starting, quarantined, or otherwise ambiguous workers are
        never selected. Stopped workers are reconciled separately, and a failed
        stop propagates while preserving the worker and its mapping.
        """
        pool = getattr(self, "worker_pool", None)
        if pool is None:
            return []
        # A retained process can die while another model is active. Reap
        # those stale entries before applying the sleeping-worker cap, even
        # when retention is configured as unlimited. _unload_model verifies
        # process-group shutdown before removing the pool entry or cache map.
        for name, worker in pool.items():
            if not worker.is_running:
                logger.warning(
                    "Reconciling stopped retained worker %s during retention maintenance",
                    name,
                )
                self._unload_model(name)

        limit = getattr(
            getattr(self, "config", None), "max_retained_sleeping_workers", 2
        )
        if limit is None:
            return []
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 0:
            raise RuntimeError("Invalid maximum retained sleeping worker limit.")

        sleeping = [
            name for name, worker in pool.items()
            if worker.is_running and worker.is_asleep and not worker.is_quarantined
        ]
        last_used = getattr(self, "_model_last_used", {})
        evicted = []
        while len(sleeping) > limit:
            victim = min(sleeping, key=lambda item: last_used.get(item, 0.0))
            logger.info(
                "Evicting least-recently-used sleeping model %s "
                "(retained sleeping worker limit: %s)", victim, limit,
            )
            self._unload_model(victim)
            sleeping.remove(victim)
            evicted.append(victim)
        return evicted

    def sleep_active_model_for_switch(self, name: str) -> None:
        """Sleep the active model before the manager takes a fresh resource snapshot.

        The worker retains its process while releasing GPU weights when applicable;
        CPU-only workers make the same logical transition without a memory operation.
        """
        with self._lock:
            if self._active_model is None or self._active_model == name:
                return

            previous_name = self._active_model
            previous = self._worker_for(previous_name, create=False)
            if previous is None or not previous.is_running:
                # A dead or missing active worker must not leave a stale active
                # identity, pool entry, or cache mapping behind. The normal
                # unload path reaps any still-tracked process before releasing
                # the mapping, and refuses to proceed if cleanup is incomplete.
                self._unload_model(previous_name)
                return
            if bool(getattr(previous, "is_quarantined", False)):
                # A quarantined worker may still be processing or cancelling
                # a failed request. Never send it SLEEP; retry full teardown
                # and let an incomplete stop block the model switch.
                logger.warning(
                    "Previous model %s is quarantined; retrying full unload before switching",
                    previous_name,
                )
                self._unload_model(previous_name)
                return
            if previous.is_asleep:
                return

            try:
                previous.sleep_model()
            except Exception:
                logger.exception(
                    "Could not sleep previous model %s; unloading only that worker",
                    previous_name,
                )
                self._unload_model(previous_name)
                return

            self._enforce_retained_worker_limit()

    def prepare_model_for_inference(
        self,
        name: str,
        budget: ResourceBudget,
        gpu: str | float | None = None,
        *,
        force: bool = False,
        context_size: int | None = None,
        parallel_requests: int | None = None,
        threads: int | None = None,
        kv_cache_placement: str | None = None,
        progress_callback=None,
        calibration_candidate: CalibrationCandidate | None = None,
        multimodal_admission_profile_id: str | None = None,
        additional_vram_headroom_mb: int | None = None,
        multimodal_admission_gpu_layers: int | None = None,
    ) -> InferenceBackend:
        """Load or wake a model while retaining other models asleep."""
        with self._lock:
            admission_profile = None
            if calibration_candidate is not None:
                admission_profile = self.validate_calibration_candidate(
                    name, calibration_candidate
                )
            elif multimodal_admission_profile_id is not None:
                admission_profile = self.resolve_multimodal_admission_profile(name)
                if (
                    admission_profile is None
                    or admission_profile.get("profile_id")
                    != multimodal_admission_profile_id
                ):
                    raise RuntimeError(
                        "The requested multimodal admission profile is not valid for this model and runtime."
                    )
            if admission_profile is not None:
                expected_headroom = admission_profile["additional_vram_headroom_mb"]
                expected_layers = admission_profile["gpu_layers"]
                if (
                    additional_vram_headroom_mb is not None
                    and additional_vram_headroom_mb != expected_headroom
                ) or (
                    multimodal_admission_gpu_layers is not None
                    and multimodal_admission_gpu_layers != expected_layers
                ):
                    raise RuntimeError(
                        "Multimodal admission settings do not match the validated profile."
                    )
                budget = self._budget_with_multimodal_headroom(
                    budget, expected_headroom
                )
            elif (
                additional_vram_headroom_mb is not None
                or multimodal_admission_gpu_layers is not None
            ):
                raise RuntimeError(
                    "Multimodal admission settings require a validated profile."
                )
            if callable(progress_callback):
                progress_callback("preparing_gpu", "Checking model placement and preparing memory.")
            logger.info("Preparing model %s for inference", name)

            registered_model = self.registry.get(name)
            if not isinstance(force, bool):
                raise TypeError("force must be a boolean.")
            worker = self._worker_for(name, create=False)
            if worker is None and getattr(self, "worker_pool", None) is None:
                raise RuntimeError("WorkerProcess requires a configuration.")
            retained_policy = getattr(self, "_model_gpu_policy", {}).get(name)
            if retained_policy is None:
                retained_policy = (
                    self._active_gpu_policy
                    if name == self._active_model
                    else getattr(getattr(worker, "config", None), "gpu_offload", None)
                )
            if gpu is None:
                gpu = (
                    retained_policy
                    if worker is not None and retained_policy is not None
                    else self.config.gpu_offload
                )
            worker_config = (
                getattr(worker, "config", self.config)
                if worker is not None else self.config
            )
            retained_context = getattr(worker_config, "context_size", None)
            retained_threads = getattr(worker_config, "threads", None)
            retained_parallel_requests = getattr(
                worker_config, "worker_max_parallel_requests", None
            )
            retained_kv_cache_placement = (
                getattr(self, "_model_kv_cache_placement", {}).get(name)
                or getattr(worker_config, "kv_cache_placement", None)
                or "gpu"
            )
            effective_kv_cache_placement = (
                kv_cache_placement if kv_cache_placement is not None
                else retained_kv_cache_placement
            )
            if (
                not isinstance(effective_kv_cache_placement, str)
                or effective_kv_cache_placement not in {"gpu", "ram"}
            ):
                raise ValueError("kv_cache_placement must be 'gpu' or 'ram'.")
            if (
                isinstance(retained_context, bool)
                or not isinstance(retained_context, int)
                or retained_context <= 0
            ):
                retained_context = None
            if (
                isinstance(retained_threads, bool)
                or not isinstance(retained_threads, int)
                or retained_threads <= 0
            ):
                retained_threads = None
            if (
                isinstance(retained_parallel_requests, bool)
                or not isinstance(retained_parallel_requests, int)
                or retained_parallel_requests <= 0
            ):
                retained_parallel_requests = getattr(
                    self.config, "worker_max_parallel_requests", None
                )
                if (
                    isinstance(retained_parallel_requests, bool)
                    or not isinstance(retained_parallel_requests, int)
                    or retained_parallel_requests <= 0
                ):
                    retained_parallel_requests = None
            effective_context_size = (
                context_size if context_size is not None else retained_context
            )
            effective_parallel_requests = (
                parallel_requests
                if parallel_requests is not None
                else retained_parallel_requests
            )
            effective_threads = (
                threads if threads is not None else retained_threads
            )

            # A sleeping retained worker cannot be reconfigured in place.
            # Reject explicit runtime changes before resource estimation or
            # replacement loading, preserving the retained process unchanged.
            if worker is not None and worker.is_running:
                if (
                    context_size is not None
                    and retained_context is not None
                    and context_size != retained_context
                ):
                    raise RuntimeError(
                        f"Cannot change context_size; retained with context_size={retained_context}."
                    )
                if (
                    threads is not None
                    and retained_threads is not None
                    and threads != retained_threads
                ):
                    raise RuntimeError(
                        f"Cannot change threads; retained with threads={retained_threads}."
                    )

            # The manager normally performs this before taking its resource
            # snapshot. Keep the guard here for direct lifecycle callers.
            self.sleep_active_model_for_switch(name)

            # Do not create or select a new worker until metadata and resource
            # admission have succeeded. A rejected preflight must leave no
            # empty WorkerPool entry behind.
            # A quarantined or dead retained worker cannot be reused.
            if worker is not None and (
                worker.is_quarantined
                or (
                    worker.process is not None
                    and not worker.is_running
                    and (
                        getattr(self, "worker_pool", None) is not None
                        or self._has_tracked_worker()
                    )
                )
            ):
                logger.warning(
                    "Retained worker for %s cannot be reused before inference: "
                    "running=%s asleep=%s quarantined=%s process_tracked=%s "
                    "backend_present=%s model_state=%s; unloading",
                    name, worker.is_running, worker.is_asleep,
                    worker.is_quarantined, worker.process is not None,
                    worker.backend is not None, worker.model_state,
                )
                self._unload_model(name)
                worker = None

            if getattr(registered_model, "mmproj_path", None) is not None:
                model_metadata = self.inspect_model(name)
                compatibility = model_metadata.get("mmproj_compatibility")
                if compatibility == "definite_mismatch":
                    reasons = model_metadata.get("mmproj_compatibility_reasons", [])
                    detail = " ".join(reasons)
                    if not force:
                        raise RuntimeError(
                            "Model/projector compatibility preflight failed: "
                            f"{detail} Use --force to attempt the llama.cpp load "
                            "anyway; VRAM/RAM safety checks will still apply."
                        )
                    logger.warning(
                        "Forcing model/projector load despite a definite "
                        "metadata mismatch for %s: %s", name, detail,
                    )
                elif compatibility in {
                    "unverified", "structurally_compatible_unverified"
                }:
                    logger.warning(
                        "Model/projector compatibility for %s is %s; metadata "
                        "does not establish runtime compatibility.",
                        name, compatibility,
                    )

            wake_failed = False
            # An awake process is reusable only while its IPC backend remains
            # responsive. A stale backend must go through the existing
            # replacement path, whose WorkerProcess.start() performs a fresh
            # readiness handshake before it can be returned to inference.
            if (
                worker is not None
                and worker.is_running
                and not worker.is_quarantined
                and not worker.is_asleep
            ):
                # A sleeping Worker must be woken before probing its IPC
                # readiness. Sleep 2.0 may temporarily make the backend's
                # readiness probe fail even though the retained process and
                # IPC channel are valid and can accept WAKE.
                retained_backend = worker.backend
                try:
                    backend_ready = (
                        retained_backend is not None
                        and retained_backend.is_ready()
                    )
                except Exception:
                    backend_ready = False
                    logger.exception(
                        "Could not verify retained Worker backend readiness for %s",
                        name,
                    )
                if not backend_ready:
                    wake_failed = True
                    logger.warning(
                        "Retained Worker for model %s is not ready; replacing it before inference",
                        name,
                    )

            # Resolve placement from this model's retained worker. Falling
            # back to the currently active model's layer count can misclassify
            # a sleeping GPU worker as CPU-only after switching from a
            # CPU-only model (whose active layer count is zero).
            worker_layers = getattr(worker, "_gpu_layers", None)
            if (
                isinstance(worker_layers, int)
                and not isinstance(worker_layers, bool)
                and worker_layers >= 0
            ):
                # The retained worker is authoritative: its launch-time
                # placement cannot be changed by switching the active model.
                retained_layers = worker_layers
            else:
                retained_layers = getattr(self, "_model_gpu_layers", {}).get(name)
            if retained_layers is None and name == self._active_model:
                retained_layers = self._active_gpu_layers
            if (
                worker is not None
                and worker.is_running
                and not worker.is_quarantined
                and worker.backend is not None
            ):
                if not worker.is_asleep and not wake_failed:
                    self.worker = worker
                    self._active_model = name
                    self._active_gpu_layers = retained_layers
                    self._active_gpu_policy = retained_policy
                    self._touch_model(name)
                    return worker.backend

                settings_match = (
                    (effective_context_size is None or effective_context_size == retained_context)
                    and (effective_parallel_requests is None or effective_parallel_requests == retained_parallel_requests)
                    and (effective_threads is None or effective_threads == retained_threads)
                    and effective_kv_cache_placement == retained_kv_cache_placement
                )
                logger.info(
                    "Retained worker reuse check for %s: running=%s asleep=%s "
                    "quarantined=%s backend_present=%s gpu_policy(retained/request)=%r/%r "
                    "gpu_layers=%r context(retained/request)=%r/%r "
                    "parallel(retained/request)=%r/%r threads(retained/request)=%r/%r "
                    "settings_match=%s wake_failed=%s",
                    name, worker.is_running, worker.is_asleep,
                    worker.is_quarantined, worker.backend is not None,
                    retained_policy, gpu, retained_layers,
                    retained_context, effective_context_size,
                    retained_parallel_requests, effective_parallel_requests,
                    retained_threads, effective_threads, settings_match, wake_failed,
                )
                if (
                    settings_match
                    # "auto" is a permissive request policy: an already
                    # admitted retained placement (including CPU-only "off")
                    # remains valid. Explicit policies must still match so a
                    # deliberate placement change can rebuild the Worker.
                    and (retained_policy == gpu or gpu == "auto")
                    and retained_layers is not None
                    and not wake_failed
                    and not (
                        calibration_candidate is not None
                        and admission_profile is not None
                        and retained_layers != admission_profile["gpu_layers"]
                    )
                ):
                    # A retained sleeping Worker already passed resource
                    # admission when it was created. Re-running layer
                    # selection against a fresh snapshot can choose a
                    # different placement (or reject it) even though this
                    # exact worker and its original placement are still
                    # retained. That must not trigger an unload/reload cycle.
                    # WAKE is the authoritative operation: it either restores
                    # the existing placement or fails, in which case the
                    # established recovery path may replace this Worker.
                    # Recheck current resource availability against the
                    # exact placement already resident in this retained Worker.
                    # Never let automatic selection silently choose a different
                    # layer count, and do not unload the sleeping Worker if the
                    # current budget rejects this wake.
                    if retained_layers > 0:
                        retained_estimate = self.select_model_configuration(
                            name,
                            budget,
                            gpu=gpu,
                            context_size=effective_context_size,
                            parallel_requests=effective_parallel_requests,
                            threads=effective_threads,
                            kv_cache_placement=effective_kv_cache_placement,
                            exact_gpu_layers=retained_layers,
                        )
                        if not retained_estimate.feasible:
                            raise RuntimeError(
                                "The retained worker placement is not feasible "
                                "under the current resource budget."
                            )
                    if (
                        admission_profile is not None
                        and retained_layers != admission_profile["gpu_layers"]
                    ):
                        raise RuntimeError(
                            "Retained worker placement does not match the validated multimodal profile."
                        )
                    try:
                        logger.info(
                            "Requesting WAKE for retained %s worker %s "
                            "(GPU layers: %s)",
                            "CPU-only" if retained_layers == 0 else "GPU-backed",
                            name,
                            retained_layers,
                        )
                        if callable(progress_callback):
                            progress_callback(
                                "waking_model",
                                "Waking the retained model worker.",
                            )
                        worker.wake_model()
                        logger.info("WAKE completed for retained model %s", name)
                        self.worker = worker
                        self._active_model = name
                        self._active_gpu_layers = retained_layers
                        self._active_gpu_policy = retained_policy
                        if admission_profile is not None:
                            self._model_multimodal_admission[name] = {
                                "profile_id": admission_profile["profile_id"],
                                "additional_vram_headroom_mb": admission_profile[
                                    "additional_vram_headroom_mb"
                                ],
                                "gpu_layers": admission_profile["gpu_layers"],
                            }
                        self._touch_model(name)
                        return worker.backend
                    except Exception as wake_error:
                        wake_failed = True
                        logger.exception(
                            "Wake failed for retained model %s; replacing only its worker",
                            name,
                        )
                        if calibration_candidate is not None:
                            worker.quarantine(
                                f"Calibration wake failed: {wake_error}"
                            )
                            raise RuntimeError(
                                "Calibration wake failed; the retained worker "
                                "was quarantined without unloading."
                            ) from wake_error

            if wake_failed and getattr(self, "worker_pool", None) is None:
                # Compatibility path for legacy single-worker controller shells.
                self.shutdown()
                recovery_options = {
                    "name": name, "budget": budget, "gpu": gpu,
                    "kv_cache_placement": effective_kv_cache_placement,
                }
                if effective_context_size is not None:
                    recovery_options["context_size"] = effective_context_size
                if effective_parallel_requests is not None:
                    recovery_options["parallel_requests"] = effective_parallel_requests
                if effective_threads is not None:
                    recovery_options["threads"] = effective_threads
                if admission_profile is not None:
                    recovery_options["exact_gpu_layers"] = admission_profile[
                        "gpu_layers"
                    ]
                if callable(progress_callback):
                    recovery_options["progress_callback"] = progress_callback
                backend = self._load_with_recovery(**recovery_options)
                return backend

            estimate_options = {
                "name": name, "budget": budget, "gpu": gpu,
                "kv_cache_placement": effective_kv_cache_placement,
            }
            if effective_context_size is not None:
                estimate_options["context_size"] = effective_context_size
            if effective_parallel_requests is not None:
                estimate_options["parallel_requests"] = effective_parallel_requests
            estimate_options["threads"] = (
                effective_threads if effective_threads is not None
                else getattr(self.config, "threads", 4)
            )
            if worker is not None:
                logger.warning(
                    "Retained worker for %s is falling through to replacement: "
                    "running=%s asleep=%s quarantined=%s backend_present=%s "
                    "model_state=%s wake_failed=%s retained_layers=%r "
                    "retained_policy=%r request_policy=%r",
                    name, worker.is_running, worker.is_asleep,
                    worker.is_quarantined, worker.backend is not None,
                    worker.model_state, wake_failed, retained_layers,
                    retained_policy, gpu,
                )
            estimate = self.select_model_configuration(**estimate_options)
            if not estimate.feasible:
                raise RuntimeError(
                    "Selected model configuration is not feasible "
                    "under the current resource budget."
                )
            if (
                admission_profile is not None
                and estimate.gpu_layers != admission_profile["gpu_layers"]
            ):
                raise RuntimeError(
                    "Selected GPU layer placement does not match the validated multimodal profile."
                )
            # Only discard a retained process after the replacement placement
            # has passed ordinary resource admission. Changed runtime settings
            # rebuild a sleeping worker rather than waking it with stale settings.
            if (
                worker is not None
                and worker.is_running
                and (worker.is_asleep or wake_failed or worker.is_quarantined)
            ):
                if wake_failed and getattr(self, "worker_pool", None) is None:
                    self.shutdown()
                else:
                    self._unload_model(name)
                worker = None

            try:
                recovery_options = {
                    "name": name, "budget": budget, "gpu": gpu,
                    "kv_cache_placement": effective_kv_cache_placement,
                }
                if effective_context_size is not None:
                    recovery_options["context_size"] = effective_context_size
                if effective_parallel_requests is not None:
                    recovery_options["parallel_requests"] = effective_parallel_requests
                if effective_threads is not None:
                    recovery_options["threads"] = effective_threads
                if admission_profile is not None:
                    recovery_options["exact_gpu_layers"] = admission_profile[
                        "gpu_layers"
                    ]
                if callable(progress_callback):
                    recovery_options["progress_callback"] = progress_callback
                backend = self._load_with_recovery(**recovery_options)
                self.worker = self._worker_for(name, create=False)
                self._active_model = name
                if admission_profile is not None:
                    if estimate.gpu_layers != admission_profile["gpu_layers"]:
                        raise RuntimeError(
                            "Selected GPU layer placement does not match the validated multimodal profile."
                        )
                    self._model_multimodal_admission[name] = {
                        "profile_id": admission_profile["profile_id"],
                        "additional_vram_headroom_mb": admission_profile[
                            "additional_vram_headroom_mb"
                        ],
                        "gpu_layers": admission_profile["gpu_layers"],
                    }
                self._touch_model(name)
                return backend
            except Exception as load_error:
                if force and getattr(registered_model, "mmproj_path", None) is not None:
                    raise RuntimeError(
                        "The forced model/projector load attempt failed. "
                        "llama.cpp could not load this combination: "
                        f"{load_error}"
                    ) from load_error
                raise

    def abort_model(self, name: str, reason: str) -> None:
        """Quarantine and fully unload a worker after inference failure.

        A failed request may leave llama-server processing or cancelling a
        task. Never send SLEEP in this state: mark the worker unusable and
        attempt process shutdown before releasing its model mapping.
        """
        with self._lock:
            worker = self._worker_for(name, create=False)
            if worker is None:
                raise RuntimeError(f"Model '{name}' has no associated worker.")
            worker.quarantine(reason)
            try:
                if not hasattr(self, "registry") or getattr(self, "worker_pool", None) is None:
                    self.shutdown()
                else:
                    self._unload_model(name)
            except Exception as cleanup_error:
                raise RuntimeError(
                    "Inference failed; worker is quarantined and cleanup "
                    f"remains required: {cleanup_error}"
                ) from cleanup_error

            logger.info(
                "Worker for model %s unloaded after inference failure",
                name,
            )

    def quarantine_model(self, name: str, reason: str) -> None:
        """Mark a retained worker unusable without releasing its process or mapping."""
        with self._lock:
            worker = self._worker_for(name, create=False)
            if worker is None:
                raise RuntimeError(f"Model '{name}' has no associated worker.")
            worker.quarantine(reason)

    def sleep_model(
        self, name: str, *, unload_on_failure: bool = True
    ) -> bool:
        """Sleep one retained model; optionally quarantine instead of unloading on failure."""
        if not isinstance(unload_on_failure, bool):
            raise TypeError("unload_on_failure must be a boolean.")
        with self._lock:
            worker = self._worker_for(name, create=False)
            if worker is None:
                raise RuntimeError(f"Model '{name}' has no associated worker.")

            if bool(getattr(worker, "is_quarantined", False)):
                logger.warning(
                    "Model %s is quarantined; refusing to request SLEEP",
                    name,
                )
                if unload_on_failure:
                    self._unload_model(name)
                return False

            try:
                logger.info("Requesting model sleep for %s", name)
                worker.sleep_model()
                logger.info("Model %s entered sleeping state", name)
            except Exception as sleep_error:
                logger.exception("Retained sleep failed for model %s", name)
                if not unload_on_failure:
                    worker.quarantine(
                        f"Retained SLEEP failed during scoped calibration: {sleep_error}"
                    )
                    raise RuntimeError(
                        "Model sleep failed; the retained worker was quarantined "
                        "and preserved without unloading."
                    ) from sleep_error
                try:
                    if not hasattr(self, "registry") or getattr(self, "worker_pool", None) is None:
                        self.shutdown()
                    else:
                        self._unload_model(name)
                except Exception as cleanup_error:
                    raise RuntimeError(
                        "Model sleep failed and full worker unload "
                        f"also failed: {cleanup_error}"
                    ) from sleep_error
                return False

            if unload_on_failure:
                self._enforce_retained_worker_limit()
            return True

    def _sleep_worker_before_unload(self, name: str, worker) -> None:
        """Optionally release resident GPU weights before stopping a worker."""
        if not bool(getattr(self.config, "sleep_before_unload", False)):
            return
        if (
            not worker.is_running
            or worker.is_asleep
            or bool(getattr(worker, "is_quarantined", False))
        ):
            return
        if getattr(self, "_model_gpu_layers", {}).get(name, 0) <= 0:
            return
        logger.info(
            "Sleep-before-unload is enabled; releasing GPU weights for %s first",
            name,
        )
        # A failed SLEEP must abort teardown. Do not proceed to process shutdown
        # while the worker may still own the problematic resident GPU allocations.
        worker.sleep_model()

    def _unload_model(self, name: str) -> None:
        """Stop inference before releasing the temporary model mapping."""
        with self._lock:
            self.registry.get(name)

            worker = self._worker_for(name, create=False)
            if worker is not None:
                # Do not release the mapping unless this worker stops.
                if worker.process is not None or worker.is_running:
                    self._sleep_worker_before_unload(name, worker)
                    worker.stop()
                pool = getattr(self, "worker_pool", None)
                if pool is not None and pool.get(name) is not None:
                    pool.remove(name)
            if name == self._active_model:
                self._active_model = None
                self._active_gpu_layers = None
                self._active_gpu_policy = None
                self.worker = None
            getattr(self, "_model_gpu_layers", {}).pop(name, None)
            # Keep the model's selected policy across internal teardown. A
            # later inference may need to recreate this Worker after eviction
            # or failure, and must not silently fall back to the global policy.
            getattr(self, "_model_multimodal_admission", {}).pop(name, None)
            getattr(self, "_model_last_used", {}).pop(name, None)

            cached_names = {
                item["name"]
                for item in self.cache.list_cached()
            }

            if name in cached_names:
                self.cache.unload(name)


    # # def warm_model(self, name: str) -> None:
    #     """Warm the cached model if warming is explicitly enabled."""
    #     with self._lock:
    #         if (
    #             self.config is not None
    #             and not self.config.warm_cache_enabled
    #         ):
    #             return

    #         self.registry.get(name)

    #         cached_names = {
    #             item["name"]
    #             for item in self.cache.list_cached()
    #         }

    #         if name not in cached_names:
    #             raise RuntimeError(
    #                 f"Cannot warm model '{name}': "
    #                 "model is not cached."
    #             )

    #         self.cache.warm(name)


    def get_parallel_capacity(self, name: str) -> int:
        """Return the retained worker's configured parallel request capacity."""
        with self._lock:
            worker = self._worker_for(name, create=False)
            worker_config = getattr(worker, "config", None) or self.config
            capacity = getattr(
                worker_config,
                "worker_max_parallel_requests",
                1,
            )
            if (
                isinstance(capacity, bool)
                or not isinstance(capacity, int)
                or capacity < 1
            ):
                return 1
            return capacity

    def get_model_state(self, name: str) -> str:
        """Return the model's registration and active inference state."""

        with self._lock:
            self.registry.get(name)

            worker = self._worker_for(name, create=False)
            if worker is not None:
                if worker.process is not None and (
                    not worker.is_running or worker.is_quarantined
                ):
                    return "cleanup_required"
                if worker.is_running:
                    return "sleeping" if worker.is_asleep else "running"

            cached_names = {
                item["name"]
                for item in self.cache.list_cached()
            }

            if name in cached_names:
                return "cleanup_required"

            return "registered"

    def list_models(self) -> list[dict]:
        """List registered models and their current states."""
        with self._lock:
            cached_by_name = {
                item["name"]: item
                for item in self.cache.list_cached()
            }
            models = []
            for model in self.registry.models.values():
                name = model.name
                cached = cached_by_name.get(name)
                worker = self._worker_for(name, create=False)
                process = worker.process if worker is not None else None
                gpu_layers = getattr(self, "_model_gpu_layers", {}).get(name)
                gpu_policy = getattr(self, "_model_gpu_policy", {}).get(name)
                state = self.get_model_state(name)
                models.append({
                    "name": name,
                    "path": str(model.path),
                    "mmproj_path": (
                        str(model.mmproj_path)
                        if model.mmproj_path is not None
                        else None
                    ),
                    "chat_capabilities": (
                        dict(model.chat_capabilities)
                        if model.chat_capabilities is not None
                        else None
                    ),
                    "size_bytes": model.size_bytes,
                    "size_mb": model.size_mb,
                    "state": state,
                    "active": name == self._active_model,
                    "worker_retained": worker is not None,
                    "worker_running": bool(
                        worker is not None and worker.is_running
                    ),
                    "worker_tracked": process is not None,
                    "worker_pid": getattr(process, "pid", None),
                    "worker_quarantined": bool(
                        worker is not None and worker.is_quarantined
                    ),
                    "cached": cached is not None,
                    "cache_size_bytes": (
                        cached.get("size_bytes") if cached is not None else None
                    ),
                    "cache_warmed": (
                        bool(cached.get("warmed")) if cached is not None else False
                    ),
                    "gpu_layers": gpu_layers,
                    "gpu_policy": gpu_policy,
                    "kv_cache_placement": (
                        (getattr(getattr(worker, "config", None), "kv_cache_placement", None) if worker is not None else None)
                        or getattr(self, "_model_kv_cache_placement", {}).get(name)
                        or (getattr(model, "startup_initialization_options", None) or {}).get("kv_cache_placement")
                        or getattr(self.config, "kv_cache_placement", "gpu")
                    ),
                })
            return models


    def _sleep_worker_on_shutdown(self, name: str, worker) -> None:
        """Sleep a healthy retained Worker before shutdown when configured."""
        if not bool(getattr(self.config, "sleep_before_unload", False)):
            return
        if (
            not worker.is_running
            or worker.is_asleep
            or bool(getattr(worker, "is_quarantined", False))
        ):
            return
        logger.info(
            "Sleep-before-unload is enabled; sleeping retained model worker %s",
            name,
        )
        # Shutdown must not tear down a healthy awake Worker before its actual
        # model Sleep operation has completed. CPU-only Workers are included.
        worker.sleep_model()

    def shutdown(self) -> None:
        """Stop inference before releasing all memory mappings."""
        with self._lock:
            pool = getattr(self, "worker_pool", None)
            if pool is not None:
                for model_name, worker in pool.items():
                    if worker.process is not None or worker.is_running:
                        self._sleep_worker_on_shutdown(model_name, worker)
                pool.shutdown_all()
                for model_name, _worker in pool.items():
                    pool.remove(model_name)
            elif self.worker is not None and (
                self.worker.process is not None or self._active_model is not None
            ):
                active_name = self._active_model
                if active_name is not None:
                    self._sleep_worker_on_shutdown(active_name, self.worker)
                self.worker.stop()
            elif self._active_model is not None:
                raise RuntimeError(
                    "Active model has no associated worker. "
                    "Cannot safely release its resources."
                )

            self._active_model = None
            self._active_gpu_layers = None
            self._active_gpu_policy = None
            getattr(self, "_model_gpu_layers", {}).clear()
            getattr(self, "_model_gpu_policy", {}).clear()
            getattr(self, "_model_context_size", {}).clear()
            getattr(self, "_model_kv_cache_placement", {}).clear()
            getattr(self, "_model_multimodal_admission", {}).clear()
            getattr(self, "_model_last_used", {}).clear()
            self.worker = None

            # Only reached after every worker has stopped successfully.
            self.cache.clear()


    def _has_tracked_worker(self) -> bool:
        """Return whether any model worker subprocess remains tracked."""
        pool = getattr(self, "worker_pool", None)
        if pool is not None:
            return any(
                worker.process is not None
                for _, worker in pool.items()
            )
        return self.worker is not None and self.worker.process is not None

    def _has_cleanup_required_worker(self) -> bool:
        """Return whether a tracked worker is actually unhealthy or quarantined."""
        pool = getattr(self, "worker_pool", None)
        if pool is not None:
            return any(
                worker.process is not None
                and (not worker.is_running or worker.is_quarantined)
                for _, worker in pool.items()
            )
        return self.worker is not None and self.worker.process is not None and (
            not self.worker.is_running or self.worker.is_quarantined
        )

    def get_status(self) -> dict:
        """Return an atomic snapshot of active inference resources."""
        with self._lock:
            if self._active_model is not None:
                if (
                    self.worker is None
                    or self.worker.process is None
                    or not self.worker.is_running
                    or self.worker.is_quarantined
                ):
                    model_state = "cleanup_required"
                else:
                    model_state = self.worker.model_state
            elif self.worker is not None and (
                self.worker.process is not None
                or self.worker.is_quarantined
            ):
                model_state = "cleanup_required"
            elif self.worker is not None:
                model_state = self.worker.model_state
            else:
                model_state = "unloaded"

            return {
                "cached_models": len(self.cache.list_cached()),
                "active_model": self._active_model,
                "worker_running": (
                    self.worker.is_running
                    if self.worker is not None
                    else False
                ),
                "worker_tracked": self._has_tracked_worker(),
                "worker_cleanup_required": self._has_cleanup_required_worker(),
                "retained_models": (
                    len(self.worker_pool.models())
                    if getattr(self, "worker_pool", None) is not None
                    else int(self.worker is not None)
                ),
                "retained_sleeping_workers": sum(
                    1 for _name, worker in self.worker_pool.items()
                    if worker.is_running and worker.is_asleep
                ) if getattr(self, "worker_pool", None) is not None else 0,
                "retained_sleeping_worker_limit": getattr(
                    getattr(self, "config", None), "max_retained_sleeping_workers", 2
                ),
                "workers": (
                    self.worker_pool.status()
                    if getattr(self, "worker_pool", None) is not None
                    else {}
                ),
                "model_state": model_state,
            }

    def get_cache_status(self) -> dict:
        """Report temporary model mappings, not Linux page-cache contents."""
        with self._lock:
            list_cache = self.cache.list_cached()
            return {
                "cached_models": list_cache,
                "count": len(list_cache),
            }

    def clear_cache(self) -> None:
        """Clear cached mappings only when no worker can use them."""
        with self._lock:
            if self._active_model is not None:
                raise RuntimeError(
                    "Cannot clear cache while a model is active. "
                    "Unload the model first."
                )

            if self._has_tracked_worker():
                raise RuntimeError(
                    "Cannot clear cache while any model worker process "
                    "is still tracked."
                )

            self.cache.clear()