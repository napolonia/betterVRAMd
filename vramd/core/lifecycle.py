
"""Coordinate model registration, caching and inference lifecycle."""

import logging
import threading

from vramd.core.budget import ResourceBudget
from vramd.core.config import VRAMdConfig
from vramd.inference.base import InferenceBackend
from vramd.models.cache import RAMCacheManager
from vramd.models.estimator import ModelMemoryEstimate
from vramd.models.metadata import ModelMetadataInspector
from vramd.models.mmproj import assess_projector_compatibility
from vramd.models.registry import ModelInfo, ModelRegistry
from vramd.models.selector import ModelLayerSelector
from vramd.worker.process import WorkerProcess


logger = logging.getLogger(__name__)


class LifecycleController:
    """Coordinate models, RAM caching and inference processes."""

    def __init__(
        self,
        registry: ModelRegistry,
        cache: RAMCacheManager,
        metadata_inspector: ModelMetadataInspector,
        layer_selector: ModelLayerSelector | None = None,
        config: VRAMdConfig | None = None,
    ):
        self._lock = threading.RLock() #Lifecycle concurrency protection

        self.registry = registry
        self.cache = cache
        self.metadata_inspector = metadata_inspector
        self.layer_selector = layer_selector
        self.config = config

        self.worker = (
            WorkerProcess(config)
            if config is not None
            else None
        )

        self._active_model: str | None = None
        self._active_gpu_layers: int | None = None
        self._active_gpu_policy: str | float | None = None

    @property
    def active_model(self) -> str | None:
        """Return the currently active model name."""
        with self._lock:
            return self._active_model

    @property
    def backend(self) -> InferenceBackend | None:
        """Return the active inference backend, if available."""
        with self._lock:
            return self.worker.backend if self.worker else None

    def register_model(
        self, path: str, *, mmproj_path: str | None = None
    ) -> ModelInfo:
        """Register a model and optional explicit projector without loading weights."""
        with self._lock:
            if mmproj_path is None:
                return self.registry.register(path)
            return self.registry.register(path, mmproj_path=mmproj_path)

    def set_model_projector(
        self, name: str, path: str | None
    ) -> ModelInfo:
        """Change projector metadata only when the model runtime is fully unloaded."""
        with self._lock:
            self.registry.get(name)
            cached_names = {
                item["name"] for item in self.cache.list_cached()
            }
            if (
                name == self._active_model
                or name in cached_names
                or self._has_tracked_worker()
            ):
                raise RuntimeError(
                    "Unload the active worker and release model mappings "
                    "before changing a projector association."
                )
            return self.registry.set_projector(name, path)

    def unload_model(self, name: str | None = None) -> str | None:
        """Release a model's worker and mapping without unregistering it."""

        with self._lock:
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
                if target not in cached_names:
                    if self._active_model is None and self._has_tracked_worker():
                        self.shutdown()
                    else:
                        return None
            self._unload_model(target)
            return target

    def unregister_model(self, name: str) -> None:
        """Unregister a model after safely releasing associated resources."""

        with self._lock:
            self.registry.get(name)

            if (
                self._active_model is not None
                and self._active_model != name
            ):
                raise RuntimeError(
                    f"Cannot unregister '{name}' while "
                    f"'{self._active_model}' is active."
                )

            cached_names = {
                item["name"]
                for item in self.cache.list_cached()
            }

            if (
                name == self._active_model
                or name in cached_names
            ):
                self._unload_model(name)

            elif self._has_tracked_worker():
                # Recover an orphaned worker before unregistering.
                self.shutdown()

            self.registry.unregister(name)

    def inspect_model(self, name: str) -> dict:
        """Inspect model and optional projector metadata without loading weights."""
        with self._lock:
            model = self.registry.get(name)
            metadata = self.metadata_inspector.inspect(model.path)
            if model.mmproj_path is not None:
                if not model.mmproj_path.is_file():
                    raise FileNotFoundError(
                        f"Configured multimodal projector not found: "
                        f"{model.mmproj_path}"
                    )
                projector = self.metadata_inspector.inspect(model.mmproj_path)
                compatibility = assess_projector_compatibility(
                    metadata, projector
                )
                metadata["mmproj_compatibility"] = compatibility.status
                metadata["mmproj_compatibility_reasons"] = list(
                    compatibility.reasons
                )
            return metadata

    def select_model_configuration(
        self,
        name: str,
        budget: ResourceBudget,
        gpu: str | float | None = None,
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

            return self.layer_selector.select(
                metadata=metadata,
                budget=budget,
                gpu=gpu,
            )

    def load_model(
        self,
        name: str,
        budget: ResourceBudget,
        gpu: str | float | None = None,
        *,
        force: bool = False,
    ) -> InferenceBackend:
        """Load or wake a registered model without submitting inference."""
        with self._lock:
            self.registry.get(name)
            return self.prepare_model_for_inference(
                name=name,
                budget=budget,
                gpu=gpu,
                force=force,
            )

    def _cache_model(self, name: str):
        """Create a temporary read-only mapping for inference."""
        with self._lock:
            model = self.registry.get(name)

            cached_names = {
                item["name"]
                for item in self.cache.list_cached()
            }

            if cached_names and name not in cached_names:
                raise RuntimeError(
                    "Only one model may be cached at a time. "
                    "Unload the existing model first."
                )

            if (
                self.worker is not None
                and self.worker.is_running
                and name != self._active_model
            ):
                raise RuntimeError(
                    "Cannot cache another model while an "
                    "inference worker is active."
                )

            return self.cache.load(name, model)


    def _load_model(
        self,
        name: str,
        budget: ResourceBudget,
        gpu: str | float | None = None,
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
            
            if self.worker is None:
                raise RuntimeError(
                    "WorkerProcess requires a configuration."
                )

            if self._active_model is not None:
                raise RuntimeError(
                    f"Model '{self._active_model}' is already active. "
                    "Unload it before loading another model."
                )

            if self.worker.is_running:
                raise RuntimeError(
                    "An inference worker is already running."
                )

            # Clear any stale, already-terminated worker reference.
            if self._has_tracked_worker():
                self.worker.stop()

                if self._has_tracked_worker():
                    raise RuntimeError(
                        "Cannot load a model while a previous worker "
                        "process remains tracked."
                    )

            model = self.registry.get(name)

            # Evaluate resource requirements before caching or loading.

            estimate = self.select_model_configuration(
                name=name,
                budget=budget,
                gpu=gpu,
            )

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

            if cached_names and name not in cached_names:
                raise RuntimeError(
                    "Another model is cached. Unload it first."
                )

            cache_created = False

            if name not in cached_names:
                self._cache_model(name)
                cache_created = True

            # Reserve the active-model identity before starting the worker.
            self._active_model = name

            try:
                backend = self.worker.start(
                    model_path=model.path,
                    gpu_layers=selected_gpu_layers,
                    mmproj_path=model.mmproj_path,
                )

                if not self.worker.is_running:
                    raise RuntimeError(
                        "Inference worker stopped immediately "
                        "after becoming ready."
                    )

                self._active_gpu_layers = selected_gpu_layers
                self._active_gpu_policy = gpu
                return backend

            except Exception as exc:

                # Clean up a tracked process if startup failed.
                if (
                    self._has_tracked_worker()
                    and not self.worker.is_running
                ):
                    try:
                        self.worker.stop()
                    except Exception as cleanup_error:
                        raise RuntimeError(
                            f"Model '{name}' startup failed and worker "
                            f"cleanup also failed: {cleanup_error}"
                        ) from exc

                # Preserve model identity and cache if the worker
                # process remains tracked.
                if self._has_tracked_worker():
                    raise RuntimeError(
                        f"Model '{name}' startup failed and the worker "
                        "process remains tracked. The model mapping "
                        "has been retained for safe cleanup."
                    ) from exc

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
    ) -> InferenceBackend:
        """Load a model and retry cleanup if startup leaves tracked state."""
        try:
            return self._load_model(name=name, budget=budget, gpu=gpu)
        except Exception as load_error:
            if self._active_model is not None or self._has_tracked_worker():
                try:
                    self.shutdown()
                except Exception as cleanup_error:
                    raise RuntimeError(
                        "Model loading failed and recovery cleanup "
                        f"also failed: {cleanup_error}"
                    ) from load_error
            raise

    def prepare_model_for_inference(
        self,
        name: str,
        budget: ResourceBudget,
        gpu: str | float | None = None,
        *,
        force: bool = False,
    ) -> InferenceBackend:
        """Load or wake one model, recovering through a full reload if needed."""
        with self._lock:
            logger.info("Preparing model %s for inference", name)
            if gpu is None and self.config is not None:
                gpu = self.config.gpu_offload

            registered_model = self.registry.get(name)
            if not isinstance(force, bool):
                raise TypeError("force must be a boolean.")
            if (
                self._active_model == name
                and self.worker is not None
                and self.worker.is_running
                and not self.worker.is_quarantined
                and self.worker.backend is not None
                and not self.worker.is_asleep
            ):
                # This exact model/projector pair has already passed a real
                # backend load; avoid reparsing GGUF metadata per request.
                return self.worker.backend

            if getattr(registered_model, "mmproj_path", None) is not None:
                model_metadata = self.inspect_model(name)
                compatibility = model_metadata.get("mmproj_compatibility")
                if compatibility == "definite_mismatch":
                    reasons = model_metadata.get(
                        "mmproj_compatibility_reasons", []
                    )
                    detail = " ".join(reasons)
                    if not force:
                        raise RuntimeError(
                            "Model/projector compatibility preflight failed: "
                            f"{detail} Use --force to attempt the llama.cpp load "
                            "anyway; VRAM/RAM safety checks will still apply."
                        )
                    logger.warning(
                        "Forcing model/projector load despite a definite "
                        "metadata mismatch for %s: %s",
                        name,
                        detail,
                    )
                elif compatibility in {
                    "unverified", "structurally_compatible_unverified"
                }:
                    logger.warning(
                        "Model/projector compatibility for %s is %s; metadata "
                        "does not establish runtime compatibility.",
                        name,
                        compatibility,
                    )
            if self._active_model == name:
                worker = self.worker
                if (
                    worker is not None
                    and worker.is_running
                    and not worker.is_quarantined
                    and worker.backend is not None
                    and not worker.is_asleep
                ):
                    return worker.backend

                # The retained model's CPU weights are already resident.
                # For wake, re-check the current GPU placement only rather
                # than counting those CPU weights as a fresh RAM allocation.
                if (
                    worker is not None
                    and worker.is_running
                    and not worker.is_quarantined
                    and worker.backend is not None
                    and worker.is_asleep
                    and self._active_gpu_policy == gpu
                    and self._active_gpu_layers is not None
                    and self._active_gpu_layers > 0
                    and self.layer_selector is not None
                ):
                    current_estimate = self.layer_selector.estimator.estimate(
                        metadata=self.inspect_model(name),
                        budget=budget,
                        gpu_layers=self._active_gpu_layers,
                    )
                    if (
                        budget.gpu_allowed
                        and current_estimate.estimated_vram_mb
                        <= budget.allocatable_vram_mb
                    ):
                        try:
                            logger.info("Requesting WAKE for retained model %s", name)
                            worker.wake_model()
                            logger.info("WAKE completed for retained model %s", name)
                        except Exception as wake_error:
                            try:
                                self.shutdown()
                            except Exception as cleanup_error:
                                raise RuntimeError(
                                    "Model wake failed and full worker "
                                    "unload also failed: "
                                    f"{cleanup_error}"
                                ) from wake_error
                            return self._load_with_recovery(
                                name=name, budget=budget, gpu=gpu
                            )
                        return worker.backend

            estimate = self.select_model_configuration(
                name=name,
                budget=budget,
                gpu=gpu,
            )
            if not estimate.feasible:
                raise RuntimeError(
                    "Selected model configuration is not feasible "
                    "under the current resource budget."
                )

            if self._active_model == name:
                worker = self.worker
                if (
                    worker is not None
                    and worker.is_running
                    and not worker.is_quarantined
                    and worker.backend is not None
                ):
                    if estimate.gpu_layers == self._active_gpu_layers:
                        if worker.is_asleep:
                            try:
                                logger.info("Requesting WAKE for retained model %s", name)
                                worker.wake_model()
                                logger.info("WAKE completed for retained model %s", name)
                            except Exception as wake_error:
                                try:
                                    self.shutdown()
                                except Exception as cleanup_error:
                                    raise RuntimeError(
                                        "Model wake failed and full worker "
                                        "unload also failed: "
                                        f"{cleanup_error}"
                                    ) from wake_error
                                return self._load_with_recovery(
                                    name=name, budget=budget, gpu=gpu
                                )
                        return worker.backend
                    self._unload_model(name)
                else:
                    self.shutdown()
            elif (
                self._active_model is not None
                or self._has_tracked_worker()
                or self.cache.list_cached()
            ):
                self.shutdown()
            try:
                return self._load_with_recovery(
                    name=name,
                    budget=budget,
                    gpu=gpu,
                )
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
            if self._active_model != name:
                raise RuntimeError(
                    f"Cannot abort '{name}': it is not the active model."
                )
            if self.worker is None:
                raise RuntimeError("Active model has no associated worker.")

            self.worker.quarantine(reason)
            try:
                self.shutdown()
            except Exception as cleanup_error:
                raise RuntimeError(
                    "Inference failed; worker is quarantined and cleanup "
                    f"remains required: {cleanup_error}"
                ) from cleanup_error

            logger.info(
                "Worker for model %s unloaded after inference failure",
                name,
            )

    def sleep_model(self, name: str) -> bool:
        """Sleep the active model; fully unload it if sleep fails."""
        with self._lock:
            if self._active_model != name:
                raise RuntimeError(
                    f"Cannot sleep '{name}': it is not the active model."
                )
            if self.worker is None:
                raise RuntimeError("Active model has no associated worker.")
            try:
                logger.info("Requesting SLEEP 2.0 for active model %s", name)
                self.worker.sleep_model()
                logger.info("Model %s entered sleeping state", name)
                return True
            except Exception as sleep_error:
                logger.exception(
                    "Retained sleep failed for model %s; "
                    "falling back to full worker unload",
                    name,
                )
                try:
                    self.shutdown()
                except Exception as cleanup_error:
                    raise RuntimeError(
                        "Model sleep failed and full worker unload "
                        f"also failed: {cleanup_error}"
                    ) from sleep_error
                return False

    def _unload_model(self, name: str) -> None:
        """Stop inference before releasing the temporary model mapping."""
        with self._lock:
            self.registry.get(name)

            if self._active_model is not None:
                if name != self._active_model:
                    raise RuntimeError(
                        f"Cannot unload '{name}': "
                        f"'{self._active_model}' is active."
                    )

                if self.worker is None:
                    raise RuntimeError(
                        "Active model has no associated worker."
                    )

                # Do not release the mapping unless worker shutdown succeeds.
                self.worker.stop()

                self._active_model = None
                self._active_gpu_layers = None
                self._active_gpu_policy = None

            elif self.worker is not None and self.worker.is_running:
                raise RuntimeError(
                    "An inference worker is running without a tracked "
                    "active model. Cache unloading is unsafe."
                )

            elif (
                self.worker is not None
                and self.worker.process is not None
            ):
                # Clear a terminated but still tracked subprocess.
                self.worker.stop()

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


    def get_model_state(self, name: str) -> str:
        """Return the model's registration and active inference state."""

        with self._lock:
            self.registry.get(name)

            if name == self._active_model:
                if (
                    self.worker is None
                    or not self.worker.is_running
                    or self.worker.is_quarantined
                ):
                    return "cleanup_required"
                if self.worker.is_asleep:
                    return "sleeping"
                return "running"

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
            cached_names = {
                item["name"]
                for item in self.cache.list_cached()
            }

            return [
                {
                    "name": model.name,
                    "path": str(model.path),
                    "mmproj_path": (
                        str(model.mmproj_path)
                        if model.mmproj_path is not None
                        else None
                    ),
                    "size_bytes": model.size_bytes,
                    "size_mb": model.size_mb,
                    "state": (
                        "cleanup_required"
                        if (
                            model.name == self._active_model
                            and (
                                self.worker is None
                                or not self.worker.is_running
                                or self.worker.is_quarantined
                            )
                        )
                        else "sleeping"
                        if (
                            model.name == self._active_model
                            and self.worker is not None
                            and self.worker.is_asleep
                        )
                        else "running"
                        if model.name == self._active_model
                        else "cleanup_required"
                        if model.name in cached_names
                        else "registered"
                    ),
                }
                for model in self.registry.models.values()
            ]


    def shutdown(self) -> None:
        """Stop inference before releasing all memory mappings."""
        with self._lock:
            if self.worker is not None:
                if (
                    self.worker.process is not None
                    or self._active_model is not None
                ):
                    self.worker.stop()

            elif self._active_model is not None:
                raise RuntimeError(
                    "Active model has no associated worker. "
                    "Cannot safely release its resources."
                )

            self._active_model = None
            self._active_gpu_layers = None
            self._active_gpu_policy = None

            # Only reached after successful worker shutdown.
            self.cache.clear()


    def _has_tracked_worker(self) -> bool:
        """Return whether a worker subprocess remains tracked."""
        return (
            self.worker is not None
            and self.worker.process is not None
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

            if self.worker is not None and self.worker.process is not None:
                raise RuntimeError(
                    "Cannot clear cache while a worker process "
                    "is still tracked."
                )

            self.cache.clear()