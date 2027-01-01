
"""Central application manager for betterVRAMd."""
import copy
import hashlib
import json
import logging
import math
import os
import tempfile
import threading
from contextlib import contextmanager
from dataclasses import replace
from collections.abc import Callable
from collections.abc import Mapping, Sequence
from enum import Enum
from pathlib import Path
from typing import Any, Protocol

from vramd.core.budget import ResourceBudgetCalculator
from vramd.core.calibration import (
    CalibrationCandidate,
    CalibrationDiagnosticCollector,
    CalibrationSession,
    create_calibration_fixture_images,
)
from vramd.core.config import CONFIG_RUNTIME_EDITABLE_FIELDS, VRAMdConfig, load_config
from vramd.core.dependencies import ManagerDependencies
from vramd.core.lifecycle import LifecycleController
from vramd.core.logging import configure_logging
from vramd.core.reasoning import calculate_reasoning_budget
from vramd.db import AttachmentStore, ConversationDatabase, LibraryStore
from vramd.core.scheduler import (
    InferenceRequest,
    InferenceScheduler,
    RequestStatus,
)
from vramd.inference.base import (
    InferenceCancelledError,
    InferenceRequestError,
    InferenceResult,
)
from vramd.inference.llama_cpp import LlamaCppBackend
from vramd.inference.media import describe_image_workload, load_image
from vramd.models.cache import RAMCacheManager
from vramd.models.estimator import ModelMemoryEstimator
from vramd.models.metadata import ModelMetadataInspector
from vramd.models.llama_estimator import LlamaCppMemoryEstimator
from vramd.models.registry import ModelRegistry
from vramd.models.selector import ModelLayerSelector
from vramd.monitor.gpu import GPUMonitor
from vramd.monitor.system import SystemMonitor

logger = logging.getLogger(__name__)

_RUNTIME_EDITABLE_CONFIG_FIELDS = CONFIG_RUNTIME_EDITABLE_FIELDS

# Inference execution is coordinated by VRAMDManager.
# InferenceScheduler manages request state and queue ordering.
# LifecycleController owns the active worker and backend.

class ManagerState(str, Enum):
    STOPPED = "stopped"
    STARTING = "starting"
    RUNNING = "running"
    STOPPING = "stopping"
    FAILED = "failed"


class ManagedComponent(Protocol):
    """Interface expected from manager-owned components."""

    def start(self) -> None:
        ...

    def stop(self) -> None:
        ...


class VRAMdManager:
    """Central coordinator for betterVRAMd."""

    def __init__(
        self,
        config: VRAMdConfig | None = None,
        *,
        dependencies: ManagerDependencies | None = None,
    ):
        dependencies = dependencies or ManagerDependencies()
        self.config = config or load_config()
        configure_logging(self.config)
        self.state = ManagerState.STOPPED
        self._operation_lock = threading.RLock()
        # Request admission must remain independent of the long-held lifecycle
        # lock used while a model is preparing, generating, and sleeping.
        self._submission_lock = threading.RLock()
        self._active_cancel_lock = threading.Lock()
        self._active_cancel_request_id: int | None = None
        self._active_cancel_callback = None
        self._active_cancel_callbacks: dict[int, Callable[[], bool]] = {}
        self._request_progress_callbacks: dict[int, Callable[[str, str], None]] = {}
        self._inference_condition = threading.Condition(threading.RLock())
        self._active_inference_model: str | None = None
        self._active_inference_count = 0
        self._inference_transition = False
        self._synchronous_execution = False
        self._synchronous_request_id: int | None = None
        self._active_model_abort_reason: str | None = None
        self._model_turn_leases: dict[str, int] = {}
        self._calibration_session: CalibrationSession | None = None
        self._conversation_database: ConversationDatabase | None = None
        self._conversation_database_lock = threading.Lock()
        self._attachment_store: AttachmentStore | None = None
        self._library_store: LibraryStore | None = None

        self.components: dict[str, ManagedComponent] = {}
        self._started_components: list[str] = []

        self.last_error: str | None = None
        self._startup_prepared = False
        self._startup_discovered_models: list[dict[str, Any]] = []
        self._startup_model_compatibility: dict[str, dict[str, Any]] = {}
        self._startup_initialization_status: dict[str, dict[str, str]] = {}
        # Runtime-only worker/template Tool protocol metadata.
        self._tool_capabilities: dict[str, dict[str, bool | None | str]] = {}
        self._tool_call_observed_models: set[str] = set()

        # Model management.
        self.model_registry = ModelRegistry(
            self.config.model_directory,
            self.config.registry_file,
        )

        self.ram_cache = RAMCacheManager()

        self.metadata_inspector = (
            dependencies.metadata_inspector
            if dependencies.metadata_inspector is not None
            else ModelMetadataInspector(self.config)
        )
        self.llama_cpp_estimator = (
            dependencies.llama_cpp_estimator
            if dependencies.llama_cpp_estimator is not None
            else LlamaCppMemoryEstimator(self.config)
        )

        # Memory estimation and GPU-layer selection.
        self.memory_estimator = ModelMemoryEstimator(
            context_size=self.config.context_size,
            parallel_requests=self.config.worker_max_parallel_requests,
            safety_margin=self.config.estimate_safety_multiplier,
        )

        self.layer_selector = ModelLayerSelector(
            estimator=self.memory_estimator
        )

        # Lifecycle coordination.
        self.lifecycle = LifecycleController(
            registry=self.model_registry,
            cache=self.ram_cache,
            metadata_inspector=self.metadata_inspector,
            layer_selector=self.layer_selector,
            config=self.config,
            llama_cpp_estimator=self.llama_cpp_estimator,
            worker_factory=dependencies.worker_factory,
            context_database_provider=(
                (lambda: self.conversation_database)
                if self.config.context_management_mode == "managed"
                else None
            ),
        )

        # Inference scheduling.
        self.scheduler = InferenceScheduler(self.config)

        # Resource monitoring.
        self.system_monitor = (
            dependencies.system_monitor
            if dependencies.system_monitor is not None
            else SystemMonitor()
        )

        self.gpu_monitor = (
            dependencies.gpu_monitor
            if dependencies.gpu_monitor is not None
            else (
                GPUMonitor(self.config.device_index)
                if self.config.gpu_enabled
                else None
            )
        )

        # The lifecycle binds image profiles to the same physical NVML
        # device used for memory budgeting. Missing support stays fail-closed.
        self.lifecycle.gpu_identity_provider = (
            getattr(self.gpu_monitor, "get_device_identity", None)
            if self.gpu_monitor is not None
            else None
        )

        self.register_component(
            "system_monitor",
            self.system_monitor,
        )

        if self.gpu_monitor is not None:
            self.register_component(
                "gpu_monitor",
                self.gpu_monitor,
            )

        self.budget_calculator = ResourceBudgetCalculator(
            self.config
        )

    @contextmanager
    def _exclusive_inference_operation(self):
        """Pause request admission and wait until the active model is unused."""
        with self._inference_condition:
            with self._submission_lock:
                if getattr(self, "_calibration_session", None) is not None:
                    raise RuntimeError(
                        "Model lifecycle operations are blocked during a calibration session."
                    )
            while (
                self._active_inference_count
                or self._inference_transition
                or self._synchronous_execution
            ):
                self._inference_condition.wait()
            self._inference_transition = True
        try:
            with self._operation_lock:
                yield
        finally:
            with self._inference_condition:
                self._inference_transition = False
                self._inference_condition.notify_all()

    @property
    def conversation_database(self) -> ConversationDatabase:
        """Return the lazily initialized persistent conversation store."""
        with self._conversation_database_lock:
            if self._conversation_database is None:
                self._conversation_database = ConversationDatabase(
                    self.config.conversation_database_file
                )
            return self._conversation_database

    @property
    def attachment_store(self) -> AttachmentStore:
        """Return the lazily initialized managed image attachment store."""
        database = self.conversation_database
        with self._conversation_database_lock:
            if self._attachment_store is None:
                self._attachment_store = AttachmentStore(
                    self.config.attachment_directory,
                    database,
                )
            return self._attachment_store

    @property
    def library_store(self) -> LibraryStore:
        """Return the lazily initialized managed document Library."""
        with self._conversation_database_lock:
            if self._library_store is None:
                self._library_store = LibraryStore(self.config.library_directory)
            return self._library_store

    def register_component(
        self,
        name: str,
        component: ManagedComponent,
    ) -> None:
        """Register a component before manager startup."""

        with self._operation_lock:
            if self.state != ManagerState.STOPPED:
                raise RuntimeError(
                    "Components can only be registered while stopped."
                )

            if not isinstance(name, str) or not name.strip():
                raise ValueError(
                    "Component name cannot be empty."
                )

            if name in self.components:
                raise ValueError(
                    f"Component already registered: {name}"
                )

            if not callable(getattr(component, "start", None)):
                raise TypeError(
                    "Managed component must implement start()."
                )

            if not callable(getattr(component, "stop", None)):
                raise TypeError(
                    "Managed component must implement stop()."
                )

            self.components[name] = component

    def start(self) -> None:
        """Start registered application components."""
        with self._operation_lock:
            if self.state == ManagerState.RUNNING:
                return

            if self.state != ManagerState.STOPPED:
                raise RuntimeError(
                    f"Cannot start manager in state: {self.state.value}"
                )

            with self._submission_lock:
                self.state = ManagerState.STARTING
            self.last_error = None

            try:
                logger.info("Startup: initialising runtime services.")
                for name, component in self.components.items():
                    # Record before starting so a partially initialized
                    # component also receives a cleanup attempt.
                    self._started_components.append(name)
                    logger.info("Startup: starting %s.", name.replace("_", " "))
                    component.start()

                self._prepare_startup_model_state()

                with self._submission_lock:
                    self.state = ManagerState.RUNNING
                self._initialize_startup_models()
                logger.info("Startup complete. betterVRAMd is ready.")
 
            except Exception as error:
                self.last_error = str(error)
                logger.exception("betterVRAMd manager startup failed")
                with self._submission_lock:
                    self.state = ManagerState.FAILED

                cleanup_errors = self._stop_started_components()

                try:
                    self.lifecycle.shutdown()
                except Exception as cleanup_error:
                    cleanup_errors.append(
                        f"lifecycle: {cleanup_error}"
                    )

                if cleanup_errors:
                    self.last_error += (
                        "; cleanup: "
                        + "; ".join(cleanup_errors)
                    )

                raise RuntimeError(
                    f"betterVRAMd startup failed: {self.last_error}"
                ) from error

    def _prepare_startup_model_state(self) -> None:
        """Discover model files and prepare metadata before the API is exposed."""
        # Some lightweight manager integrations construct the coordinator
        # without the model subsystem. Startup must remain valid for them.
        if not hasattr(self, "model_registry"):
            self._startup_model_compatibility = {}
            self._startup_discovered_models = []
            self._startup_prepared = True
            return

        registered = dict(self.model_registry.models)
        logger.info(
            "Startup: loaded model registry (%d registered model(s)).",
            len(registered),
        )

        self._startup_model_compatibility = {}
        for index, (name, model) in enumerate(registered.items(), start=1):
            try:
                inspect_with_diagnostics = getattr(
                    self.lifecycle, "inspect_model_with_diagnostics", None
                )
                if callable(inspect_with_diagnostics):
                    inspected, inspection_events = inspect_with_diagnostics(name)
                    actions = {
                        event.get("action")
                        for event in inspection_events
                        if isinstance(event, dict)
                    }
                    if actions and actions.issubset({"fingerprint_cache_hit"}):
                        logger.info(
                            "Startup: metadata cache hit (%d/%d): %s; model/projector fingerprints unchanged.",
                            index, len(registered), name,
                        )
                    elif "metadata_reinspected" in actions:
                        logger.info(
                            "Startup: metadata reinspection (%d/%d): %s; content identity changed or no verified metadata was available.",
                            index, len(registered), name,
                        )
                    elif "hash_verified_metadata_reused" in actions:
                        logger.info(
                            "Startup: metadata hash verified (%d/%d): %s; changed file fingerprint had matching content and persisted metadata was reused.",
                            index, len(registered), name,
                        )
                    else:
                        logger.info(
                            "Startup: metadata inspection completed (%d/%d): %s.",
                            index, len(registered), name,
                        )
                    for event in inspection_events:
                        logger.debug(
                            "Startup metadata %s %s: %s",
                            event.get("role", "file"),
                            event.get("action", "unknown"),
                            event.get("path", ""),
                        )
                else:
                    inspect_with_status = getattr(
                        self.lifecycle, "inspect_model_with_status", None
                    )
                    if callable(inspect_with_status):
                        inspected, metadata_cached = inspect_with_status(name)
                    else:
                        inspected = self.lifecycle.inspect_model(name)
                        metadata_cached = False
                    if metadata_cached:
                        logger.info(
                            "Startup: using cached metadata (%d/%d): %s",
                            index, len(registered), name,
                        )
                    else:
                        logger.info(
                            "Startup: inspecting registered model metadata (%d/%d): %s",
                            index, len(registered), name,
                        )
                self._startup_model_compatibility[name] = {
                    "mmproj_compatibility": inspected.get(
                        "mmproj_compatibility",
                        "none" if model.mmproj_path is None else "unverified",
                    ),
                    "mmproj_compatibility_reasons": list(
                        inspected.get("mmproj_compatibility_reasons", [])
                    ),
                }
            except Exception as error:
                logger.warning(
                    "Startup: metadata inspection failed for %s: %s",
                    name, error,
                )
                self._startup_model_compatibility[name] = {
                    "mmproj_compatibility": (
                        "none" if model.mmproj_path is None else "unverified"
                    ),
                    "mmproj_compatibility_reasons": (
                        [] if model.mmproj_path is None
                        else [f"Startup metadata inspection failed: {error}"]
                    ),
                }

        logger.info(
            "Startup: discovering GGUF models in %s.",
            self.model_registry.model_directory,
        )
        self._startup_discovered_models = []
        try:
            paths = self.model_registry.discover()
        except Exception as error:
            logger.warning("Startup: model-directory discovery failed: %s", error)
            paths = []

        logger.info(
            "Startup: found %d model candidate(s); preparing projector compatibility.",
            len(paths),
        )
        registered_paths = {
            str(model.path.expanduser().resolve()): (name, model)
            for name, model in registered.items()
        }
        for index, path in enumerate(paths, start=1):
            name = path.stem
            registered_entry = registered_paths.get(str(path.resolve()))
            if registered_entry is not None:
                registered_name, registered_model = registered_entry
                projector = registered_model.mmproj_path
                projector_error = None
            else:
                registered_name = None
                try:
                    projector = self.model_registry._find_projector(path)
                    projector_error = None
                except ValueError as error:
                    projector = None
                    projector_error = str(error)
            compatibility = (
                dict(self._startup_model_compatibility.get(registered_name, {}))
                if registered_name is not None
                else {
                    "mmproj_compatibility": (
                        "not_checked" if projector is not None else "none"
                    ),
                    "mmproj_compatibility_reasons": [],
                }
            )
            if projector is not None and registered_name is None:
                logger.info(
                    "Startup: inspecting discovered model/projector pair (%d/%d): %s",
                    index, len(paths), name,
                )
                try:
                    compatibility = self.lifecycle.inspect_projector_paths(
                        path, projector
                    )
                except Exception as error:
                    logger.warning(
                        "Startup: projector inspection failed for %s: %s",
                        name, error,
                    )
                    compatibility = {
                        "mmproj_compatibility": "unverified",
                        "mmproj_compatibility_reasons": [
                            f"Startup metadata inspection failed: {error}"
                        ],
                    }

            try:
                self._startup_discovered_models.append({
                    "name": name,
                    "filename": path.name,
                    "path": str(path),
                    "size_bytes": path.stat().st_size,
                    "mmproj_path": str(projector) if projector is not None else None,
                    "projector_error": projector_error,
                    "mmproj_compatibility": compatibility.get(
                        "mmproj_compatibility",
                        "not_checked" if projector is not None else "none",
                    ),
                    "mmproj_compatibility_reasons": list(
                        compatibility.get("mmproj_compatibility_reasons", [])
                    ),
                    "registered": registered_name is not None,
                })
            except OSError as error:
                logger.warning(
                    "Startup: skipping model candidate that changed during discovery (%s): %s",
                    path, error,
                )

        self._startup_prepared = True
        logger.info(
            "Startup: model preparation complete (%d registered, %d discovered).",
            len(registered), len(self._startup_discovered_models),
        )

    def _record_startup_initialization(
        self, name: str, status: str, stage: str, message: str
    ) -> None:
        if not hasattr(self, "_startup_initialization_status"):
            self._startup_initialization_status = {}
        self._startup_initialization_status[name] = {
            "status": status,
            "stage": stage,
            "message": message,
        }

    def _initialize_startup_models(self) -> None:
        """Initialize selected models sequentially and retain them asleep."""
        registry = getattr(self, "model_registry", None)
        if registry is None:
            # Lightweight manager instances used by component-only startup paths
            # may intentionally omit the model registry.
            return
        selected = [
            name for name, model in registry.models.items()
            if getattr(model, "startup_initialize", False) is True
        ]
        if not selected:
            return

        limit = getattr(self.config, "max_retained_sleeping_workers", 2)
        if limit is None:
            limit = len(selected)
        logger.info(
            "Startup: initializing %d model(s) for retained sleep (retention limit: %d).",
            len(selected), limit,
        )
        previous_active_model = self.lifecycle.active_model
        retained_count = 0
        for index, name in enumerate(selected, start=1):
            if retained_count >= limit:
                message = (
                    "Skipped because the configured retained sleeping-worker limit "
                    f"is {limit}; increase that limit and restart to include this model."
                )
                self._record_startup_initialization(
                    name, "skipped", "retention_limit", message
                )
                logger.warning("Startup: %s: %s", name, message)
                continue

            self._record_startup_initialization(
                name, "loading", "queued",
                f"Initializing selected model {index} of {len(selected)}.",
            )
            logger.info(
                "Startup: initializing selected model (%d/%d): %s.",
                index, len(selected), name,
            )

            def report(stage: str, message: str, *, model_name: str = name) -> None:
                self._record_startup_initialization(
                    model_name, "loading", stage, message
                )
                logger.info("Startup: model %s [%s]: %s", model_name, stage, message)

            try:
                startup_options = dict(
                    getattr(
                        registry.models[name],
                        "startup_initialization_options",
                        {},
                    ) or {}
                )
                load_kwargs = {"progress_callback": report}
                if "gpu" in startup_options:
                    load_kwargs["gpu"] = startup_options["gpu"]
                if "context_size" in startup_options:
                    load_kwargs["context_size"] = startup_options["context_size"]
                if "parallel_requests" in startup_options:
                    load_kwargs["parallel_requests"] = startup_options["parallel_requests"]
                if "kv_cache_placement" in startup_options:
                    load_kwargs["kv_cache_placement"] = startup_options["kv_cache_placement"]
                self.load_model(name, **load_kwargs)
                self._record_startup_initialization(
                    name, "sleeping", "sleeping",
                    "Initialization complete; putting the retained worker to sleep.",
                )
                retained = self.sleep_model(name)
                if not retained:
                    raise RuntimeError(
                        "The worker could not be retained in the sleeping state."
                    )
                self._record_startup_initialization(
                    name, "ready", "sleeping",
                    "Initialized and retained as a sleeping worker.",
                )
                retained_count += 1
                logger.info(
                    "Startup: model %s initialized and retained asleep.", name
                )
            except Exception as error:
                message = str(error) or error.__class__.__name__
                self._record_startup_initialization(
                    name, "failed", "failed", message
                )
                logger.exception(
                    "Startup: automatic initialization failed for model %s", name
                )

        # Startup preparation must not change the user's active/default model
        # selection. The initialized workers remain retained but asleep.
        self.lifecycle.restore_active_model_selection(previous_active_model)

    def stop(self) -> None:
        """Stop components and release cached model mappings."""

        # Close admission before waiting for in-flight generations to drain.
        with self._submission_lock:
            if self.state != ManagerState.STOPPED:
                self.state = ManagerState.STOPPING
        with self._inference_condition:
            while (
                self._active_inference_count
                or self._inference_transition
                or self._synchronous_execution
            ):
                self._inference_condition.wait()

        with self._operation_lock:
            if self.state == ManagerState.STOPPED:
                try:
                    self.lifecycle.shutdown()
                    self.last_error = None
                except Exception as error:
                    with self._submission_lock:
                        self.state = ManagerState.FAILED
                    self.last_error = str(error)

                    raise RuntimeError(
                        f"Shutdown encountered errors: {self.last_error}"
                    ) from error

                return

            with self._submission_lock:
                self.state = ManagerState.STOPPING

            errors = self._stop_started_components()

            try:
                self.lifecycle.shutdown()
            except Exception as error:
                errors.append(f"lifecycle: {error}")

            if errors:
                with self._submission_lock:
                    self.state = ManagerState.FAILED
                self.last_error = "; ".join(errors)

                raise RuntimeError(
                    f"Shutdown encountered errors: {self.last_error}"
                )

            with self._submission_lock:
                self.state = ManagerState.STOPPED
            self.last_error = None
            logger.info("betterVRAMd manager stopped")

    def _stop_started_components(self) -> list[str]:
        """Stop components in reverse startup order."""

        errors = []
        failed_components = []

        for name in reversed(self._started_components):
            component = self.components[name]

            try:
                component.stop()

            except Exception as error:
                errors.append(f"{name}: {error}")
                failed_components.append(name)

        # Preserve components whose shutdown failed.
        self._started_components = list(
            reversed(failed_components)
        )

        return errors

    def get_status(self) -> dict[str, Any]:
        """Return a snapshot of manager state."""

        with self._operation_lock:
            lifecycle_status = self.lifecycle.get_status()

            return {
                "application": self.config.app_name,
                "version": self.config.version,
                "state": self.state.value,
                "registered_components": list(self.components.keys()),
                "active_components": list(self._started_components),
                "registered_models": len(self.model_registry.models),
                "default_model": self.model_registry.default_model,
                "cached_models": lifecycle_status["cached_models"],
                "active_model": lifecycle_status["active_model"],
                "worker_running": lifecycle_status["worker_running"],
                "worker_tracked": lifecycle_status.get("worker_tracked", False),
                "model_state": lifecycle_status["model_state"],
                "retained_models": lifecycle_status.get("retained_models", 0),
                "workers": lifecycle_status.get("workers", {}),
                "startup_initialization": {
                    name: dict(value)
                    for name, value in getattr(self, "_startup_initialization_status", {}).items()
                },
                "scheduler": self.scheduler.get_status(),
                "last_error": self.last_error,
            }

    def get_resource_status(self) -> dict:
        """Collect passive system and GPU measurements."""

        with self._operation_lock:

            if self.state != ManagerState.RUNNING:
                raise RuntimeError(
                    "Resource monitoring requires a running manager."
                )

            status = {
                "system": self.system_monitor.get_status(),
                "gpu": None,
            }

            if self.gpu_monitor is not None:
                status["gpu"] = self.gpu_monitor.get_status()

            return status

    def get_resource_budget(self):
        """Calculate safe resource limits from current measurements."""

        with self._operation_lock:
            status = self.get_resource_status()

            return self.budget_calculator.calculate(
                system=status["system"],
                gpu=status["gpu"],
            )

    def estimate_model_memory(
        self,
        name: str,
        gpu: str | float | None = None,
        *,
        context_size: int | None = None,
        parallel_requests: int | None = None,
        threads: int | None = None,
        kv_cache_placement: str | None = None,
    ) -> dict:
        """Estimate resources using the same launch options as a model worker."""

        with self._operation_lock:
            load_updates = {}
            if gpu is not None:
                load_updates["gpu_offload"] = gpu
            if context_size is not None:
                load_updates["context_size"] = context_size
            if parallel_requests is not None:
                load_updates["worker_max_parallel_requests"] = parallel_requests
            if threads is not None:
                load_updates["threads"] = threads
            if kv_cache_placement is not None:
                load_updates["kv_cache_placement"] = kv_cache_placement
            if load_updates:
                # Validate overrides without changing the manager's global config.
                VRAMdConfig.model_validate({
                    **self.config.model_dump(mode="python"),
                    **load_updates,
                })

            effective_context_size = (
                self.config.context_size if context_size is None else context_size
            )
            effective_parallel_requests = (
                self.config.worker_max_parallel_requests
                if parallel_requests is None else parallel_requests
            )
            effective_threads = self.config.threads if threads is None else threads
            effective_gpu = self.config.gpu_offload if gpu is None else gpu
            effective_kv_cache_placement = kv_cache_placement
            if effective_kv_cache_placement is None:
                kv_cache_getter = getattr(
                    self.lifecycle, "get_model_kv_cache_placement", None
                )
                retained_kv_cache_placement = (
                    kv_cache_getter(name) if callable(kv_cache_getter) else None
                )
                effective_kv_cache_placement = (
                    retained_kv_cache_placement
                    if retained_kv_cache_placement in {"gpu", "ram"}
                    else self.config.kv_cache_placement
                )

            budget = self.get_resource_budget()
            estimate = self.lifecycle.select_model_configuration(
                name=name,
                budget=budget,
                gpu=effective_gpu,
                context_size=effective_context_size,
                parallel_requests=effective_parallel_requests,
                threads=effective_threads,
                kv_cache_placement=effective_kv_cache_placement,
            )
            result = self.memory_estimator.to_dict(estimate)
            result["worker_options"] = {
                "gpu": effective_gpu,
                "context_size": effective_context_size,
                "parallel_requests": effective_parallel_requests,
                "threads": effective_threads,
                "kv_cache_placement": effective_kv_cache_placement,
            }
            return result
        
    def select_model_configuration(
        self,
        name: str,
        gpu: str | float | None = None,
    ) -> dict:
        """Select a feasible model configuration without loading it."""

        with self._operation_lock:
            if gpu is None:
                gpu = self.config.gpu_offload

            budget = self.get_resource_budget()

            estimate = self.lifecycle.select_model_configuration(
                name=name,
                budget=budget,
                gpu=gpu,
            )

            return self.memory_estimator.to_dict(estimate)

    def _refresh_chat_capabilities(self, model_name: str, backend) -> None:
        """Cache template capabilities after a worker is already awake."""
        getter = getattr(backend, "get_chat_capabilities", None)
        if not callable(getter):
            return
        try:
            capabilities = getter()
            if isinstance(capabilities, dict):
                self.model_registry.set_chat_capabilities(model_name, capabilities)
        except Exception:
            # Capability discovery is advisory and must never fail model loading
            # or inference. Missing metadata simply keeps the toggle unavailable.
            logger.exception(
                "Could not refresh chat-template capabilities for model %s",
                model_name,
            )

    def _refresh_tool_capabilities(self, model_name: str, backend) -> None:
        """Cache model/template Tool support reported by the awake worker."""
        # Lightweight integrations may construct the manager via __new__.
        if not isinstance(getattr(self, "_tool_capabilities", None), dict):
            self._tool_capabilities = {}
        getter = getattr(backend, "get_tool_capabilities", None)
        if not callable(getter):
            self._tool_capabilities.pop(model_name, None)
            return
        try:
            capabilities = getter()
            if capabilities is None:
                self._tool_capabilities[model_name] = {
                    "supports_tools": None,
                    "supports_tool_calls": None,
                    "supports_parallel_tool_calls": None,
                    "chat_template_available": None,
                    "chat_template_tool_use_available": None,
                    "tool_call_protocol": None,
                }
                return
            if not isinstance(capabilities, dict):
                raise TypeError("tool capabilities must be an object or None")
            allowed = {
                "supports_tools", "supports_tool_calls",
                "supports_parallel_tool_calls", "chat_template_available",
                "chat_template_tool_use_available", "tool_call_protocol",
            }
            normalized = {
                key: capabilities.get(key)
                for key in allowed
            }
            bool_keys = allowed - {"tool_call_protocol"}
            if any(
                normalized[key] is not None and type(normalized[key]) is not bool
                for key in bool_keys
            ):
                raise ValueError("tool capability values must be boolean or None")
            if normalized["tool_call_protocol"] not in {
                None,
                "openai_chat_completions_v1",
            }:
                raise ValueError("unsupported Tool-call protocol adapter")
            self._tool_capabilities[model_name] = normalized
        except Exception:
            logger.exception(
                "Could not refresh Tool-call capabilities for model %s", model_name
            )
            self._tool_capabilities[model_name] = {
                "supports_tools": None,
                "supports_tool_calls": None,
                "supports_parallel_tool_calls": None,
                "chat_template_available": None,
                "chat_template_tool_use_available": None,
                "tool_call_protocol": None,
            }

    def load_model(
        self,
        model: str | None = None,
        gpu: str | float | None = None,
        *,
        force: bool = False,
        context_size: int | None = None,
        parallel_requests: int | None = None,
        threads: int | None = None,
        kv_cache_placement: str | None = None,
        progress_callback=None,
    ) -> str:
        """Load or wake a model without submitting an inference request."""
        def report(stage: str, message: str) -> None:
            if callable(progress_callback):
                progress_callback(stage, message)

        with self._exclusive_inference_operation():
            if self.state != ManagerState.RUNNING:
                raise RuntimeError("Model loading requires a running manager.")

            if model is None:
                model_name = self.get_default_model()
                if model_name is None:
                    raise RuntimeError(
                        "No default model is selected. Register a model "
                        "or set one with 'model default NAME'."
                    )
            else:
                model_name = self._resolve_model(model)
            load_updates = {}
            if gpu is not None:
                load_updates["gpu_offload"] = gpu
            if context_size is not None:
                load_updates["context_size"] = context_size
            if parallel_requests is not None:
                load_updates["worker_max_parallel_requests"] = parallel_requests
            if threads is not None:
                load_updates["threads"] = threads
            if kv_cache_placement is not None:
                load_updates["kv_cache_placement"] = kv_cache_placement
            if load_updates:
                # Validate per-model launch settings without mutating the
                # application's global configuration.
                VRAMdConfig.model_validate({
                    **self.config.model_dump(mode="python"),
                    **load_updates,
                })

            report("preparing_gpu", "Releasing the previous active model and checking available resources.")
            # Release the previous worker's GPU weights before measuring the
            # budget used to admit this model.
            self.lifecycle.sleep_active_model_for_switch(model_name)
            budget = self.get_resource_budget()
            load_options = {
                "name": model_name,
                "budget": budget,
                "gpu": gpu,
                "force": force,
            }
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
            backend = self.lifecycle.load_model(**load_options)
            self._refresh_chat_capabilities(model_name, backend)
            self._refresh_tool_capabilities(model_name, backend)
            report("ready", "The model worker is ready.")
            return model_name

        
    def sleep_model(self, name: str) -> bool:
        """Put one retained model to sleep without unregistering it."""

        with self._exclusive_inference_operation():
            if self.state != ManagerState.RUNNING:
                raise RuntimeError("Model sleeping requires a running manager.")
            model_name = self._resolve_model(name)
            return self.lifecycle.sleep_model(model_name)

    def unload_model(self, name: str | None = None) -> str | None:
        """Release one model's resources while preserving its registration."""

        with self._exclusive_inference_operation():
            if self.state != ManagerState.RUNNING:
                raise RuntimeError(
                    "Model unloading requires a running manager."
                )
            return self.lifecycle.unload_model(name)

    def unload_all_models(self) -> None:
        """Release every worker and RAM mapping without unregistering models."""

        with self._exclusive_inference_operation():
            if self.state != ManagerState.RUNNING:
                raise RuntimeError(
                    "Model unloading requires a running manager."
                )
            self.lifecycle.unload_model(all_models=True)

    def _resolve_model(self, model: str) -> str:
        """Resolve a registered model name or GGUF path.

        Register valid models automatically when they are not
        already registered. Existing registrations are reused
        only when their resolved paths match.
        """

        if not isinstance(model, str) or not model.strip():
            raise ValueError("Model name or path cannot be empty.")

        registered_models = self.model_registry.models

        # Exact names always win. Then accept a unique case-insensitive
        # prefix so users can type a convenient short model name in the shell.
        if model in registered_models:
            return model

        normalized = model.casefold()
        exact_matches = [
            name for name in registered_models
            if name.casefold() == normalized
        ]
        if len(exact_matches) == 1:
            return exact_matches[0]

        prefix_matches = sorted(
            name for name in registered_models
            if name.casefold().startswith(normalized)
        )
        if len(prefix_matches) == 1:
            return prefix_matches[0]
        if len(prefix_matches) > 1:
            choices = "\\n".join(f"  - {name}" for name in prefix_matches)
            raise ValueError(
                f"Model name '{model}' is ambiguous. Matching registered models:\\n"
                f"{choices}\\nUse a more specific name or run 'model list'."
            )

        model_path = Path(model).expanduser().resolve()

        if not model_path.is_file():
            available = sorted(registered_models)
            if available:
                choices = "\\n".join(f"  - {name}" for name in available)
                detail = (
                    f"Registered models:\\n{choices}\\n"
                    "Use a registered name, a unique name prefix, or run 'model list'."
                )
            else:
                detail = "No models are registered. Use 'model register PATH' first."
            raise FileNotFoundError(
                f"Model name or GGUF file not found: {model}\\n{detail}"
            )

        if model_path.suffix.lower() != ".gguf":
            raise ValueError("Only GGUF models are supported.")

        if model_path.name.lower().startswith("mmproj-"):
            raise ValueError(
                "Multimodal projectors cannot be registered "
                "as independent models."
            )

        model_name = model_path.stem
        existing = self.model_registry.models.get(model_name)

        if existing is not None:
            registered_path = existing.path.expanduser().resolve()

            if registered_path == model_path:
                return model_name

            raise ValueError(
                f"Model name conflict: '{model_name}' is already "
                f"registered from '{registered_path}', not "
                f"'{model_path}'. Unregister the existing model "
                "before registering the alternative."
            )

        registered = self.register_model(str(model_path))
        return registered.name

    def run(
        self,
        model: str | None = None,
        prompt: str | None = None,
        *,
        messages: Sequence[Mapping[str, Any]] | None = None,
        max_tokens: int | None = None,
        temperature: float = 0.7,
        top_p: float = 0.95,
        top_k: int = 40,
        stop: Sequence[str] | None = None,
        timeout: float | None = None,
        force: bool = False,
        thinking: bool | None = None,
        tools: Sequence[Mapping[str, Any]] | None = None,
        native_model_turn: bool = False,
        on_token: Callable[[str], None] | None = None,
        on_event: Callable[[str, str], None] | None = None,
        on_turn_event: Callable[[dict[str, Any]], None] | None = None,
        on_turn_started: Callable[[str, Callable[[dict[str, Any]], Any]], None] | None = None,
        on_request_started: Callable[[int], None] | None = None,
        on_progress: Callable[[str, str], None] | None = None,
    ) -> InferenceResult:
        """Execute one inference request using the requested model."""
        if on_token is not None and not callable(on_token):
            raise TypeError("on_token must be callable.")
        if on_event is not None and not callable(on_event):
            raise TypeError("on_event must be callable.")
        if on_progress is not None and not callable(on_progress):
            raise TypeError("on_progress must be callable.")
        if on_turn_event is not None and not callable(on_turn_event):
            raise TypeError("on_turn_event must be callable.")
        if on_turn_started is not None and not callable(on_turn_started):
            raise TypeError("on_turn_started must be callable.")
        if type(native_model_turn) is not bool:
            raise TypeError("native_model_turn must be a boolean.")

        with self._operation_lock:
            if self.state != ManagerState.RUNNING:
                raise RuntimeError(
                    "VRAMdManager must be running to execute inference."
                )

            if (prompt is None) == (messages is None):
                raise ValueError("Provide exactly one of prompt or messages.")

            if prompt is not None and (
                not isinstance(prompt, str) or not prompt.strip()
            ):
                raise ValueError("Prompt cannot be empty.")

            if max_tokens is None:
                max_tokens = 512

            if model is None:
                model_name = self.get_inference_model()
                if model_name is None:
                    raise RuntimeError(
                        "No active or default model is available. Register a model "
                        "or set one with 'model default NAME'."
                    )
            else:
                model_name = self._resolve_model(model)

            execution_options = {
                "model_name": model_name,
                "prompt": prompt,
                "messages": messages,
                "max_tokens": max_tokens,
                "temperature": temperature,
                "top_p": top_p,
                "top_k": top_k,
                "stop": stop,
                "timeout": timeout,
                "force": force,
                "thinking": thinking,
                "tools": tools,
                "native_model_turn": native_model_turn,
            }
            if on_turn_event is not None:
                execution_options["on_turn_event"] = on_turn_event
            if on_turn_started is not None:
                execution_options["on_turn_started"] = on_turn_started
            if on_token is not None:
                execution_options["on_token"] = on_token
            if on_event is not None:
                execution_options["on_event"] = on_event
            if on_request_started is not None:
                execution_options["on_request_started"] = on_request_started
            if on_progress is not None:
                execution_options["on_progress"] = on_progress

        return self._execute_inference(**execution_options)


    def _execute_inference(
        self,
        model_name: str,
        prompt: str | None = None,
        *,
        messages: Sequence[Mapping[str, str]] | None = None,
        max_tokens: int = 512,
        temperature: float = 0.7,
        top_p: float = 0.95,
        top_k: int = 40,
        stop: Sequence[str] | None = None,
        timeout: float | None = None,
        force: bool = False,
        thinking: bool | None = None,
        on_token: Callable[[str], None] | None = None,
        on_event: Callable[[str, str], None] | None = None,
        on_turn_event: Callable[[dict[str, Any]], None] | None = None,
        on_turn_started: Callable[[str, Callable[[dict[str, Any]], Any]], None] | None = None,
        tools: Sequence[Mapping[str, Any]] | None = None,
        native_model_turn: bool = False,
        on_request_started: Callable[[int], None] | None = None,
        on_progress: Callable[[str, str], None] | None = None,
    ) -> InferenceResult:
        """Submit and execute one synchronous inference request."""
        with self._inference_condition:
            if self.state != ManagerState.RUNNING:
                raise RuntimeError("VRAMDManager must be running to execute inference.")
            while self._inference_transition:
                self._inference_condition.wait()
            if self.state != ManagerState.RUNNING:
                raise RuntimeError("VRAMDManager is stopping.")
            if self._synchronous_execution:
                raise RuntimeError("A synchronous inference request is already active.")
            self._synchronous_execution = True
            self._synchronous_request_id = None
        try:
            # Keep the synchronous run path's empty-queue check and submission
            # atomic with respect to API/CLI request admission. Release this lock
            # before generation so new requests can queue behind the active run.
            with self._submission_lock:
                queue_status = self.get_queue_status()
                if queue_status["queued"] > 0 or queue_status["running"] > 0:
                    raise RuntimeError(
                        "Cannot execute run while other inference requests "
                        "are queued or running."
                    )
                request = self.submit_request(
                    model_name=model_name,
                    prompt=prompt,
                    messages=messages,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    top_p=top_p,
                    top_k=top_k,
                    stop=stop,
                    timeout=timeout,
                    thinking=thinking,
                    force=force,
                    tools=tools,
                    native_model_turn=native_model_turn,
                )

            with self._inference_condition:
                self._synchronous_request_id = request.request_id

            if on_request_started is not None:
                try:
                    on_request_started(request.request_id)
                except Exception:
                    logger.exception(
                        "Could not notify the caller that inference request %s started",
                        request.request_id,
                    )

            try:
                execute_options = {
                    "request_id": request.request_id,
                    "on_token": on_token,
                    "on_event": on_event,
                    "on_turn_event": on_turn_event,
                    "on_turn_started": on_turn_started,
                }
                if on_progress is not None:
                    execute_options["on_progress"] = on_progress
                completed = self.execute_next(**execute_options)
            except Exception:
                self.scheduler.cancel_if_queued(request.request_id)
                raise

            if completed is None:
                self.scheduler.cancel_if_queued(request.request_id)
                raise RuntimeError(
                    "The inference scheduler did not execute the request."
                )

            if completed.request_id != request.request_id:
                raise RuntimeError(
                    "The scheduler executed an unexpected request."
                )

            if completed.status == RequestStatus.CANCELLED:
                raise InferenceCancelledError(
                    "Inference request was cancelled."
                )

            if completed.status == RequestStatus.FAILED:
                if (
                    isinstance(completed.error_code, str)
                    and completed.error_code.startswith("context_")
                ):
                    error = InferenceRequestError(
                        "Context processing failed. Check the application logs."
                    )
                    error.code = completed.error_code
                    error.details = copy.deepcopy(completed.error_details)
                    completed_diagnostics = getattr(
                        completed.result, "context_diagnostics", None
                    )
                    if isinstance(completed_diagnostics, Mapping):
                        error.context_diagnostics = copy.deepcopy(
                            dict(completed_diagnostics)
                        )
                    raise error
                raise RuntimeError(
                    f"Inference failed: {completed.error}"
                )

            if completed.status != RequestStatus.COMPLETED:
                raise RuntimeError(
                    f"Unexpected inference request state: "
                    f"{completed.status.value}"
                )

            if not isinstance(completed.result, InferenceResult):
                raise TypeError(
                    "Inference backend returned an invalid result."
                )

            return completed.result
        finally:
            with self._inference_condition:
                self._synchronous_execution = False
                self._synchronous_request_id = None
                self._inference_condition.notify_all()

    def _admit_generation(self) -> None:
        """Atomically reject generation after a sibling request fails."""
        with self._inference_condition:
            abort_reason = self._active_model_abort_reason
            if abort_reason is not None:
                raise RuntimeError(
                    "Cannot begin generation because another request has "
                    f"marked the active worker for abort: {abort_reason}"
                )

    def _set_request_phase(self, request_id: int, phase: str) -> None:
        """Record diagnostics without allowing telemetry to interrupt inference."""
        try:
            self.scheduler.set_phase(request_id, phase)
        except Exception:
            logger.exception(
                "Could not update phase %s for inference request %s",
                phase,
                request_id,
            )

    def acquire_model_turn_lease(self, model_name: str) -> None:
        """Keep a model awake while an application-owned chat turn uses Tools."""
        if not isinstance(model_name, str) or not model_name.strip():
            raise ValueError("model_name must be a non-empty string.")
        with self._inference_condition:
            if self.state != ManagerState.RUNNING:
                raise RuntimeError("VRAMDManager must be running to lease a model turn.")
            self._model_turn_leases[model_name] = (
                self._model_turn_leases.get(model_name, 0) + 1
            )
            self._inference_condition.notify_all()

    def release_model_turn_lease(self, model_name: str) -> None:
        """Release a Tool-turn lease and let Scheduler decide Worker residency."""
        if not isinstance(model_name, str) or not model_name.strip():
            raise ValueError("model_name must be a non-empty string.")
        should_sleep = False
        with self._inference_condition:
            count = self._model_turn_leases.get(model_name, 0)
            if count <= 1:
                self._model_turn_leases.pop(model_name, None)
            else:
                self._model_turn_leases[model_name] = count - 1
            if (
                count > 0
                and self._model_turn_leases.get(model_name, 0) == 0
                and self._active_inference_count == 0
                and self._active_inference_model == model_name
                and not self._inference_transition
            ):
                with self._submission_lock:
                    should_sleep = self.scheduler.should_sleep_model(
                        model_name,
                        model_turn_leased=False,
                    )
                if should_sleep:
                    self._inference_transition = True
        if not should_sleep:
            with self._inference_condition:
                self._inference_condition.notify_all()
            return
        try:
            with self._operation_lock:
                if (
                    self.lifecycle.active_model == model_name
                    and self.lifecycle.backend is not None
                ):
                    worker_getter = getattr(
                        self.lifecycle, "get_worker_for_model", None
                    )
                    if not callable(worker_getter):
                        worker_getter = getattr(self.lifecycle, "_worker_for", None)
                    worker = (
                        worker_getter(model_name, create=False)
                        if callable(worker_getter)
                        else None
                    )
                    sleep_worker = getattr(worker, "sleep_model", None)
                    if worker is not None and callable(sleep_worker):
                        if not bool(getattr(worker, "is_asleep", False)):
                            sleep_worker()
                        # WorkerProcess.sleep_model() signals success by
                        # completing without an exception and transitioning
                        # its state. Its return value is intentionally None.
                        slept = bool(getattr(worker, "is_asleep", False))
                    else:
                        slept = False
                    if not slept:
                        logger.warning(
                            "Could not sleep model %s after its Tool turn lease ended",
                            model_name,
                        )
                    else:
                        enforce_retained_limit = getattr(
                            self.lifecycle, "_enforce_retained_worker_limit", None
                        )
                        if callable(enforce_retained_limit):
                            enforce_retained_limit()
        finally:
            with self._inference_condition:
                if (
                    self._active_inference_count == 0
                    and self._active_inference_model == model_name
                ):
                    self._active_inference_model = None
                self._inference_transition = False
                self._inference_condition.notify_all()

    def dispatch_next(
        self,
        *,
        request_id: int | None = None,
        on_token: Callable[[str], None] | None = None,
        on_event: Callable[[str, str], None] | None = None,
        on_turn_event: Callable[[dict[str, Any]], None] | None = None,
        on_turn_started: Callable[[str, Callable[[dict[str, Any]], Any]], None] | None = None,
        on_request_started: Callable[[int], None] | None = None,
        prepare_request: Callable[[InferenceRequest], None] | None = None,
        on_progress: Callable[[str, str], None] | None = None,
    ) -> InferenceRequest | None:
        """Let the Scheduler select a request and hand it to model execution.

        Manager supplies the model-specific preparation/Worker callback; the
        Scheduler owns queue selection and the claimed-request handoff.
        """
        with self._inference_condition:
            if self.state != ManagerState.RUNNING:
                raise RuntimeError("VRAMDManager must be running to dispatch inference.")
            if (
                self._inference_transition
                or self._active_model_abort_reason is not None
                or (
                    self._synchronous_execution
                    and (
                        request_id is None
                        or request_id != self._synchronous_request_id
                    )
                )
            ):
                return None
            active_model = self._active_inference_model
            max_running = self.config.worker_max_parallel_requests
            capacity_getter = getattr(self.lifecycle, "get_parallel_capacity", None)
            if active_model is not None and callable(capacity_getter):
                max_running = capacity_getter(active_model)

        dispatch_started = False

        def dispatch_claimed(
            request: InferenceRequest,
            selected_worker: Any = None,
        ) -> InferenceRequest | None:
            nonlocal dispatch_started
            dispatch_started = True
            return self.execute_next(
                request_id=request.request_id,
                on_token=on_token,
                on_event=on_event,
                on_turn_event=on_turn_event,
                on_turn_started=on_turn_started,
                on_request_started=on_request_started,
                prepare_request=prepare_request,
                on_progress=on_progress,
                _claimed_request=request,
                _selected_worker=selected_worker,
            )

        worker_resolver = getattr(self.lifecycle, "get_worker_for_model", None)
        dispatched = self.scheduler.dispatch_next(
            dispatch_claimed,
            request_id=request_id,
            active_model=active_model,
            max_running=max_running,
            worker_resolver=worker_resolver if callable(worker_resolver) else None,
        )
        if dispatch_started:
            return dispatched

        # Preserve Manager's existing idle-worker release behavior when the
        # Scheduler has no dispatchable request.
        return self.execute_next(
            request_id=request_id,
            on_token=on_token,
            on_event=on_event,
            on_turn_event=on_turn_event,
            on_turn_started=on_turn_started,
            on_request_started=on_request_started,
            prepare_request=prepare_request,
            on_progress=on_progress,
        )

    def execute_next(
        self,
        *,
        request_id: int | None = None,
        on_token: Callable[[str], None] | None = None,
        on_event: Callable[[str, str], None] | None = None,
        on_turn_event: Callable[[dict[str, Any]], None] | None = None,
        on_turn_started: Callable[[str, Callable[[dict[str, Any]], Any]], None] | None = None,
        on_request_started: Callable[[int], None] | None = None,
        prepare_request: Callable[[InferenceRequest], None] | None = None,
        on_progress: Callable[[str, str], None] | None = None,
        _claimed_request: InferenceRequest | None = None,
        _selected_worker: Any = None,
    ) -> InferenceRequest | None:
        """Execute one request, sharing one prepared model up to its slot capacity."""

        if on_token is not None and not callable(on_token):
            raise TypeError("on_token must be callable.")
        if on_event is not None and not callable(on_event):
            raise TypeError("on_event must be callable.")
        if on_turn_event is not None and not callable(on_turn_event):
            raise TypeError("on_turn_event must be callable.")
        if on_turn_started is not None and not callable(on_turn_started):
            raise TypeError("on_turn_started must be callable.")
        if on_request_started is not None and not callable(on_request_started):
            raise TypeError("on_request_started must be callable.")
        if prepare_request is not None and not callable(prepare_request):
            raise TypeError("prepare_request must be callable.")
        if on_progress is not None and not callable(on_progress):
            raise TypeError("on_progress must be callable.")

        def report_progress(stage: str, message: str) -> None:
            if on_progress is not None:
                try:
                    on_progress(stage, message)
                except Exception:
                    logger.exception("Could not report CLI inference progress.")

        release_idle_model = False
        with self._inference_condition:
            if self.state != ManagerState.RUNNING:
                raise RuntimeError("VRAMDManager must be running to execute inference.")
            if (
                self._inference_transition
                or self._active_model_abort_reason is not None
                or (
                    self._synchronous_execution
                    and (
                        request_id is None
                        or request_id != self._synchronous_request_id
                    )
                )
            ):
                return None
            active_model = self._active_inference_model
            max_running = self.config.worker_max_parallel_requests
            capacity_getter = getattr(self.lifecycle, "get_parallel_capacity", None)
            if active_model is not None and callable(capacity_getter):
                max_running = capacity_getter(active_model)
            with self._submission_lock:
                calibration_session = None
                request = _claimed_request
                if request is None:
                    request = self.scheduler.next_request(
                        request_id=request_id,
                        active_model=active_model,
                        max_running=max_running,
                    )
                else:
                    if request_id is not None and request.request_id != request_id:
                        raise ValueError("Claimed request does not match request_id.")
                    current_request = self.scheduler.get_request(request.request_id)
                    if current_request.status != RequestStatus.RUNNING:
                        raise RuntimeError("Scheduler-dispatched request is no longer running.")
                    request = current_request
                active_calibration = getattr(self, "_calibration_session", None)
                if (
                    request is not None
                    and active_calibration is not None
                    and active_calibration.authorizes(request.request_id)
                ):
                    calibration_session = active_calibration
                if request is not None and on_progress is None:
                    on_progress = self._request_progress_callbacks.get(request.request_id)
                if (
                    request is None
                    and active_model is not None
                    and self._active_inference_count == 0
                    and self._model_turn_leases.get(active_model, 0) == 0
                ):
                    if self.scheduler.should_sleep_model(
                        active_model,
                        model_turn_leased=(
                            self._model_turn_leases.get(active_model, 0) > 0
                        ),
                    ):
                        # Queued work may have been cancelled after the previous
                        # request retained this model, or a competing model may
                        # have arrived before the next fair batch could start.
                        self._inference_transition = True
                        release_idle_model = True
            if request is None and not release_idle_model:
                return None
            if request is not None:
                if self._active_inference_model is None:
                    self._active_inference_model = request.model_name
                    self._active_model_abort_reason = None
                self._active_inference_count += 1

        if release_idle_model:
            try:
                with self._operation_lock:
                    if (
                        self.lifecycle.active_model == active_model
                        and self.lifecycle.backend is not None
                    ):
                        slept = self.lifecycle.sleep_model(active_model)
                        if not slept:
                            logger.warning(
                                "Could not sleep drained model %s after its scheduling turn ended",
                                active_model,
                            )
            except Exception:
                logger.exception(
                    "Could not release idle drained model %s", active_model
                )
            finally:
                with self._inference_condition:
                    if (
                        self._active_inference_count == 0
                        and self._active_inference_model == active_model
                    ):
                        self._active_inference_model = None
                    self._inference_transition = False
                    self._inference_condition.notify_all()
            return None

        calibration_request = (
            calibration_session is not None
            and calibration_session.authorizes(request.request_id)
        )

        if on_request_started is not None:
            try:
                on_request_started(request.request_id)
            except Exception:
                logger.exception(
                    "Could not notify the caller that queued request %s started",
                    request.request_id,
                )

        logger.info(
            "Inference request %s started for model %s",
            request.request_id,
            request.model_name,
        )
        execution_error: Exception | None = None
        cancelled = False
        interrupted = False
        cleanup_error: Exception | None = None
        failure_phase: str | None = None
        result = None
        context_diagnostics = None
        context_error_code = None
        context_error_details = None
        partial_text = ""
        partial_reasoning = ""
        model_ready = False
        safe_to_sleep_after_error = False
        generation_started = False
        backend = None

        def emit_partial_token(token: str) -> None:
            nonlocal partial_text
            partial_text += token
            if on_token is not None:
                on_token(token)

        def emit_partial_event(channel: str, token: str) -> None:
            nonlocal partial_text, partial_reasoning
            if channel == "thinking":
                partial_reasoning += token
            elif channel == "content":
                partial_text += token
            if on_event is not None:
                on_event(channel, token)
            elif channel == "content" and on_token is not None:
                # Chat events are richer than token callbacks. Route content
                # through exactly one public callback to avoid duplicate SSE
                # chunks when callers provide both callbacks.
                on_token(token)

        try:
            if prepare_request is not None:
                prepare_request(request)

            image_workload = (
                describe_image_workload(request.messages)
                if request.messages is not None else None
            )
            if image_workload is not None:
                report_progress(
                    "validating_images",
                    f"Validated {image_workload.image_count} image attachment(s).",
                )
                # P4 calibration is an explicit diagnostic workflow, not a
                # prerequisite for ordinary image inference. Only requests
                # carrying the manager-owned calibration capability are
                # checked against its candidate profile. Normal image requests
                # continue through the same resource admission as text requests.
                if calibration_request:
                    admission_profile = calibration_session.candidate.to_profile()
                    if (
                        image_workload.image_count > admission_profile["max_images"]
                        or image_workload.total_bytes > admission_profile["max_total_bytes"]
                        or image_workload.max_pixels_per_image
                        > admission_profile["max_pixels_per_image"]
                        or image_workload.total_pixels
                        > admission_profile["max_total_pixels"]
                        or not image_workload.mime_types.issubset(
                            set(admission_profile["mime_types"])
                        )
                    ):
                        raise RuntimeError(
                            "Calibration image request exceeds its candidate profile."
                        )
            # Multimodal requests use the same model lifecycle and current
            # resource admission as text requests. Image payload validation
            # and encoding remain in the inference backend.
            # Model selection, loading and switching are exclusive. Once the
            # first request has prepared the active model, sibling requests
            # reuse its ready backend and proceed directly to generation.
            with self._operation_lock:
                if self.state != ManagerState.RUNNING:
                    raise RuntimeError("VRAMDManager is stopping.")

                model_info = self.model_registry.get(request.model_name)
                cached_capabilities = getattr(model_info, "chat_capabilities", None)
                if request.thinking is not None and (
                    isinstance(cached_capabilities, dict)
                    and (
                        cached_capabilities.get("supports_reasoning_channel") is False
                        or cached_capabilities.get("supports_thinking_toggle") is False
                    )
                ):
                    raise RuntimeError(
                        "This model or chat template cannot switch thinking mode per request."
                    )

                backend = self.lifecycle.backend
                model_state = self.lifecycle.get_model_state(request.model_name)
                backend_ready = (
                    backend is not None
                    and backend.is_ready()
                    and model_state == "running"
                )
                if (
                    self.lifecycle.active_model != request.model_name
                    or not backend_ready
                ):
                    retained_state = self.lifecycle.get_model_state(request.model_name)
                    if retained_state == "cleanup_required":
                        logger.warning(
                            "Inference preparation is unloading %s because its lifecycle "
                            "state is cleanup_required",
                            request.model_name,
                        )
                        self.lifecycle.unload_model(request.model_name)

                    report_progress(
                        "preparing_gpu",
                        "Preparing model placement and available memory.",
                    )
                    self.lifecycle.sleep_active_model_for_switch(request.model_name)
                    budget = self.get_resource_budget()
                    # A retained model owns its launch configuration. Chat
                    # selection must not silently replace its per-model
                    # Advanced settings with application-wide defaults.
                    worker_getter = getattr(
                        self.lifecycle, "get_worker_for_model", None
                    )
                    retained_worker = (
                        worker_getter(request.model_name, create=False)
                        if callable(worker_getter) else None
                    )
                    retained_config = (
                        getattr(retained_worker, "config", None)
                        if retained_worker is not None
                        and getattr(retained_worker, "is_running", False)
                        and not getattr(retained_worker, "is_quarantined", False)
                        else None
                    )
                    runtime_config = retained_config or self.config
                    context_size = runtime_config.context_size
                    context_size_getter = getattr(
                        self.lifecycle, "get_model_context_size", None
                    )
                    if callable(context_size_getter):
                        retained_context_size = context_size_getter(
                            request.model_name
                        )
                        if (
                            isinstance(retained_context_size, int)
                            and not isinstance(retained_context_size, bool)
                            and retained_context_size > 0
                        ):
                            context_size = retained_context_size
                    gpu_policy = None
                    gpu_policy_getter = getattr(
                        self.lifecycle, "get_model_gpu_policy", None
                    )
                    if callable(gpu_policy_getter):
                        retained_gpu_policy = gpu_policy_getter(request.model_name)
                        if (
                            isinstance(retained_gpu_policy, (str, int, float))
                            and not isinstance(retained_gpu_policy, bool)
                        ):
                            gpu_policy = retained_gpu_policy
                    kv_cache_placement = None
                    kv_cache_getter = getattr(
                        self.lifecycle, "get_model_kv_cache_placement", None
                    )
                    if callable(kv_cache_getter):
                        retained_kv_cache_placement = kv_cache_getter(
                            request.model_name
                        )
                        if retained_kv_cache_placement in {"gpu", "ram"}:
                            kv_cache_placement = retained_kv_cache_placement
                    if kv_cache_placement is None:
                        kv_cache_placement = getattr(
                            runtime_config, "kv_cache_placement", "gpu"
                        )
                    prepare_options = {
                        "name": request.model_name,
                        "budget": budget,
                        "gpu": (
                            gpu_policy
                            if gpu_policy is not None
                            else runtime_config.gpu_offload
                        ),
                        "context_size": context_size,
                        "parallel_requests": runtime_config.worker_max_parallel_requests,
                        "threads": runtime_config.threads,
                        "kv_cache_placement": kv_cache_placement,
                        "force": request.force,
                    }
                    if on_progress is not None:
                        prepare_options["progress_callback"] = report_progress
                    self.lifecycle.prepare_model_for_inference(**prepare_options)

                model_ready = True
                report_progress(
                    "generating",
                    (
                        "Model is ready; processing image input and generating response."
                        if image_workload is not None
                        else "Model is ready; generating response."
                    ),
                )
                logger.info(
                    "Model %s is ready for inference request %s",
                    request.model_name,
                    request.request_id,
                )
                backend = self.lifecycle.backend
                if backend is None or not backend.is_ready():
                    raise RuntimeError("The active inference backend is unavailable.")

                # Model preparation may unload and replace a retained Worker
                # when its launch-time settings or placement no longer match.
                # The Scheduler's pre-preparation selection can therefore be
                # stale. Refresh the model-owned Worker after preparation so
                # native turn dispatch and its cleanup use the current owner.
                worker_getter = getattr(
                    self.lifecycle, "get_worker_for_model", None
                )
                if not callable(worker_getter):
                    worker_getter = getattr(
                        self.lifecycle, "_worker_for", None
                    )
                if callable(worker_getter):
                    current_worker = worker_getter(
                        request.model_name, create=False
                    )
                    if current_worker is not None:
                        _selected_worker = current_worker
                        readiness_check = getattr(
                            current_worker, "is_ready_for_inference", None
                        )
                        if callable(readiness_check) and not readiness_check():
                            raise RuntimeError(
                                "The model Worker is not ready for inference; "
                                "dispatch was blocked."
                            )

                safe_to_sleep_after_error = True
                self._refresh_chat_capabilities(request.model_name, backend)
                self._refresh_tool_capabilities(request.model_name, backend)
                model_info = self.model_registry.get(request.model_name)
                capabilities = getattr(model_info, "chat_capabilities", None)
                if request.thinking is not None and (
                    not isinstance(capabilities, dict)
                    or capabilities.get("supports_reasoning_channel") is not True
                    or capabilities.get("supports_thinking_toggle") is not True
                ):
                    raise RuntimeError(
                        "This model or chat template cannot switch thinking mode per request."
                    )
                reasoning_channel = (
                    isinstance(capabilities, dict)
                    and capabilities.get("supports_reasoning_channel") is True
                )
                reasoning_budget_supported = (
                    isinstance(capabilities, dict)
                    and capabilities.get("supports_reasoning_budget") is True
                )
                cancel_callback = getattr(backend, "cancel_active", None)
                if callable(cancel_callback):
                    if isinstance(backend, LlamaCppBackend):
                        request_cancel_callback = (
                            lambda callback=cancel_callback, rid=request.request_id:
                            callback(rid)
                        )
                    else:
                        request_cancel_callback = cancel_callback
                else:
                    request_cancel_callback = None
                with self._active_cancel_lock:
                    if request_cancel_callback is not None:
                        self._active_cancel_callbacks[request.request_id] = (
                            request_cancel_callback
                        )
                    self._active_cancel_request_id = request.request_id
                    self._active_cancel_callback = request_cancel_callback

            if self.scheduler.is_cancel_requested(request.request_id):
                raise InferenceCancelledError(
                    "Inference request was cancelled before generation began."
                )

            # This lock acquisition is the generation-admission boundary.
            # Requests admitted before a sibling publishes an abort may drain;
            # requests arriving after it must not touch the failing worker.
            self._admit_generation()
            safe_to_sleep_after_error = False
            generation_started = True
            self._set_request_phase(request.request_id, "generating")
            logger.info(
                "Beginning inference request %s for model %s",
                request.request_id,
                request.model_name,
            )
            generation_options = {
                "max_tokens": request.max_tokens,
                "temperature": request.temperature,
                "top_p": request.top_p,
                "top_k": request.top_k,
                "stop": request.stop,
                "timeout": request.timeout,
            }
            # The scheduler owns the validated request-scoped Tool snapshot.
            # Forward a detached copy only for chat requests that explicitly
            # carry Tools; each backend must enforce its own protocol capability
            # and fail closed when structured Tool calling is unsupported.
            if request.tools:
                generation_options["tools"] = copy.deepcopy(request.tools)
            if isinstance(backend, LlamaCppBackend):
                generation_options["request_tag"] = request.request_id

            if request.summary_generation:
                generate_summary = getattr(backend, "generate_summary", None)
                if not callable(generate_summary):
                    raise RuntimeError(
                        "The active inference backend does not support bounded Context summaries."
                    )
                summary_messages = request.structured_messages
                if not isinstance(summary_messages, (tuple, list)) or not summary_messages:
                    raise RuntimeError(
                        "A scheduled Context summary request has no structured messages."
                    )
                report_progress(
                    "summary_generating",
                    "The model Worker is generating the Context summary.",
                )
                result = generate_summary(
                    copy.deepcopy(list(summary_messages)),
                    context_capacity=request.summary_context_capacity,
                    max_input_tokens=request.summary_max_input_tokens,
                    max_tokens=request.max_tokens,
                    **(
                        {"history_text": request.summary_history_text}
                        if isinstance(backend, LlamaCppBackend) else {}
                    ),
                    temperature=request.temperature,
                    top_p=request.top_p,
                    request_tag=(
                        request.request_id
                        if isinstance(backend, LlamaCppBackend) else None
                    ),
                    on_progress=report_progress,
                )
            elif request.native_model_turn:
                worker = _selected_worker
                if worker is None:
                    worker_getter = getattr(self.lifecycle, "get_worker_for_model", None)
                    if not callable(worker_getter):
                        worker_getter = getattr(self.lifecycle, "_worker_for", None)
                    worker = (
                        worker_getter(request.model_name, create=False)
                        if callable(worker_getter)
                        else None
                    )
                # Scheduler selected this model-owned Worker before handing
                # over the request. The backend remains its IPC transport.
                turn_dispatcher = worker if worker is not None else backend
                run_model_turn = getattr(turn_dispatcher, "run_model_turn", None)
                if not callable(run_model_turn):
                    raise RuntimeError(
                        "The active model Worker does not support native model turns."
                    )
                turn_id = request.turn_id
                if not isinstance(turn_id, str) or not turn_id:
                    raise RuntimeError("Native model-turn request has no turn ID.")
                submit_tool_result = getattr(turn_dispatcher, "submit_tool_result", None)
                if on_turn_started is not None:
                    if not callable(submit_tool_result):
                        raise RuntimeError("The active inference backend cannot receive native Tool results.")
                    on_turn_started(turn_id, submit_tool_result)
                generation = {
                    "max_tokens": request.max_tokens,
                    "temperature": request.temperature,
                    "top_p": request.top_p,
                    "top_k": request.top_k,
                }
                if request.stop is not None:
                    generation["stop"] = list(request.stop)
                if request.thinking is not None:
                    generation["chat_template_kwargs"] = {
                        "enable_thinking": request.thinking,
                    }
                if request.reasoning_budget_tokens is not None:
                    if reasoning_budget_supported:
                        generation["reasoning_budget_tokens"] = (
                            request.reasoning_budget_tokens
                        )
                    else:
                        logger.warning(
                            "Model %s does not advertise reasoning-budget support; "
                            "the configured %s-token reasoning cap cannot be enforced.",
                            request.model_name,
                            request.reasoning_budget_tokens,
                        )
                saw_tool_call = False

                def relay_turn_event(event: dict) -> None:
                    nonlocal saw_tool_call, partial_reasoning
                    event_type = event.get("type")
                    if event_type == "progress":
                        stage = event.get("stage")
                        message = event.get("message")
                        if isinstance(stage, str) and isinstance(message, str):
                            report_progress(stage, message)
                        return
                    # The IPC reader callback must remain a transport-only path.
                    # API callers enqueue this event for their own consumer;
                    # Toolbox work and approval handling never run here.
                    if on_turn_event is not None:
                        on_turn_event(dict(event))
                    if event_type in {"status", "tool_call"}:
                        logger.debug(
                            "[CHAT_TRACE request=%s turn=%s stage=worker_event] %s",
                            request.request_id,
                            turn_id,
                            json.dumps(event, ensure_ascii=False, default=str),
                        )
                    if event_type == "text_delta":
                        text = event.get("text")
                        if isinstance(text, str) and text:
                            emit_partial_event("content", text)
                    elif event_type == "reasoning_delta":
                        text = event.get("text")
                        if isinstance(text, str) and text:
                            if request.thinking is False:
                                # Keep private accounting data without exposing
                                # reasoning that the user explicitly disabled.
                                partial_reasoning += text
                            else:
                                emit_partial_event("thinking", text)
                    elif event_type == "tool_call":
                        saw_tool_call = True
                    elif event_type == "status":
                        status = event.get("status")
                        if isinstance(status, str):
                            report_progress(status, status.replace("_", " ").capitalize())
 
                native_payload = {
                    "turn_id": turn_id,
                    "messages": copy.deepcopy(list(request.structured_messages or ())),
                    "tools": copy.deepcopy(list(request.tools)),
                    "generation": generation,
                }
                if request.conversation_id is not None or request.context_source is not None:
                    if (
                        not isinstance(request.conversation_id, str)
                        or not request.conversation_id
                        or not isinstance(request.context_source, Mapping)
                        or not request.context_source
                    ):
                        raise RuntimeError(
                            "Persistent native model turns require a conversation ID "
                            "and a non-empty Context source snapshot."
                        )
                    native_payload["conversation_id"] = request.conversation_id
                    native_payload["context_source"] = copy.deepcopy(
                        dict(request.context_source)
                    )
                    context_summary_source = getattr(
                        request, "context_summary_source", None
                    )
                    if isinstance(context_summary_source, Mapping):
                        native_payload["context_summary_source"] = copy.deepcopy(
                            dict(context_summary_source)
                        )
                    context_provenance = getattr(
                        request, "context_provenance", None
                    )
                    if (
                        not isinstance(context_provenance, (tuple, list))
                        or len(context_provenance) != len(native_payload["messages"])
                    ):
                        raise RuntimeError(
                            "Persistent native model turns require provenance aligned "
                            "with every structured candidate message."
                        )
                    native_payload["context_provenance"] = copy.deepcopy(
                        list(context_provenance)
                    )
                    canonical_history_source = getattr(
                        request, "canonical_history_source", None
                    )
                    if isinstance(canonical_history_source, Mapping):
                        native_payload["canonical_history_source"] = copy.deepcopy(
                            dict(canonical_history_source)
                        )
                logger.debug(
                    "[CHAT_TRACE request=%s turn=%s stage=manager_to_worker] "
                    "model=%s messages=%s tools=%s generation=%s",
                    request.request_id,
                    turn_id,
                    request.model_name,
                    json.dumps(native_payload["messages"], ensure_ascii=False, default=str),
                    json.dumps(native_payload["tools"], ensure_ascii=False, default=str),
                    json.dumps(native_payload["generation"], ensure_ascii=False, default=str),
                )
                native_response = run_model_turn(
                    native_payload,
                    on_event=relay_turn_event,
                    request_tag=request.request_id,
                )
                if not isinstance(native_response, Mapping):
                    raise RuntimeError("Native Worker returned an invalid model-turn response.")
                raw_context_diagnostics = native_response.get("context_diagnostics")
                if isinstance(raw_context_diagnostics, Mapping):
                    context_diagnostics = copy.deepcopy(dict(raw_context_diagnostics))
                final_message = native_response.get("message")
                if not isinstance(final_message, Mapping):
                    raise RuntimeError("Native Worker model turn returned no final assistant message.")
                logger.debug(
                    "[CHAT_TRACE request=%s turn=%s stage=worker_final] %s",
                    request.request_id,
                    turn_id,
                    json.dumps(dict(native_response), ensure_ascii=False, default=str),
                )
                final_text = final_message.get("content", "")
                if not isinstance(final_text, str):
                    raise RuntimeError("Native Worker final assistant content is not text.")
                final_reasoning = final_message.get("reasoning_content", "")
                if not isinstance(final_reasoning, str):
                    final_reasoning = ""
                # The Worker response is the terminal signal for the complete
                # logical turn. Intermediate Tool-call events never reach this
                # point because the Worker remains inside run_model_turn.
                self.scheduler.report_worker_turn_completed(
                    request.request_id,
                    turn_id,
                    native_response,
                )
                result_text = partial_text or final_text
                reasoning_count_text = partial_reasoning or final_reasoning
                result_reasoning = (
                    "" if request.thinking is False else reasoning_count_text
                )
                native_usage = native_response.get("usage")
                if not isinstance(native_usage, Mapping):
                    native_usage = {}
                prompt_tokens = native_usage.get("prompt_tokens")
                completion_tokens = native_usage.get("completion_tokens")
                usage_details = native_usage.get("completion_tokens_details")
                reasoning_tokens = (
                    usage_details.get("reasoning_tokens")
                    if isinstance(usage_details, Mapping)
                    else native_usage.get("reasoning_tokens")
                )

                def valid_token_count(value):
                    return (
                        value
                        if isinstance(value, int)
                        and not isinstance(value, bool)
                        and value >= 0
                        else None
                    )

                prompt_tokens = valid_token_count(prompt_tokens)
                completion_tokens = valid_token_count(completion_tokens)
                reasoning_tokens = valid_token_count(reasoning_tokens)
                token_counter = getattr(backend, "count_text_tokens", None)
                if reasoning_tokens is None:
                    if reasoning_count_text and callable(token_counter):
                        reasoning_tokens = token_counter(
                            reasoning_count_text,
                            timeout=request.timeout,
                            request_tag=request.request_id,
                        )
                    elif reasoning_channel and not reasoning_count_text:
                        reasoning_tokens = 0
                if completion_tokens is None and callable(token_counter):
                    answer_tokens = token_counter(
                        result_text,
                        timeout=request.timeout,
                        request_tag=request.request_id,
                    )
                    if answer_tokens is not None and (
                        reasoning_tokens is not None or not reasoning_channel
                    ):
                        completion_tokens = answer_tokens + (reasoning_tokens or 0)
                native_timings = native_response.get("timings")
                if not isinstance(native_timings, Mapping):
                    native_timings = {}
                generation_rate = native_timings.get("predicted_per_second")
                if (
                    isinstance(generation_rate, bool)
                    or not isinstance(generation_rate, (int, float))
                    or not math.isfinite(generation_rate)
                    or generation_rate < 0
                ):
                    generation_rate = None
                native_finish_reason = native_response.get("finish_reason")
                if not isinstance(native_finish_reason, str):
                    native_finish_reason = None
                assistant_message_summary = native_response.get("assistant_message_summary")
                result = InferenceResult(
                    text=result_text,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    reasoning_tokens=reasoning_tokens,
                    reasoning_text=result_reasoning,
                    generation_tokens_per_second=generation_rate,
                    finish_reason=native_finish_reason,
                    context_diagnostics=context_diagnostics,
                    message_summary=(
                        assistant_message_summary
                        if isinstance(assistant_message_summary, str) else None
                    ),
                )
                if saw_tool_call:
                    self._tool_call_observed_models.add(request.model_name)
            elif request.messages is not None:
                generation_options["thinking"] = request.thinking
                generation_options["reasoning_channel"] = reasoning_channel
                if (
                    reasoning_channel
                    and reasoning_budget_supported
                    and request.thinking is not False
                    and request.reasoning_budget_tokens is not None
                ):
                    generation_options["reasoning_budget_tokens"] = (
                        request.reasoning_budget_tokens
                    )
                if on_event is not None or on_token is not None or reasoning_channel:
                    # Chat backends emit content through on_event when it is
                    # available. Supplying on_token as well duplicates every
                    # content delta in the API queue relay.
                    generation_options["on_event"] = emit_partial_event
                structured_messages = (
                    copy.deepcopy(request.structured_messages)
                    if request.structured_messages is not None
                    else [
                        {"role": role, "content": content}
                        for role, content in request.messages
                    ]
                )
                if calibration_request:
                    diagnostic_consumer = calibration_session.diagnostic_consumer
                    if not callable(diagnostic_consumer):
                        raise RuntimeError(
                            "Calibration session has no active diagnostic collector."
                        )
                    generation_options["on_diagnostic"] = diagnostic_consumer
                result = backend.generate_messages(
                    structured_messages,
                    **generation_options,
                )
            else:
                if on_token is not None:
                    generation_options["on_token"] = emit_partial_token
                result = backend.generate(
                    request.prompt,
                    **generation_options,
                )

            if isinstance(result, InferenceResult) and result.tool_calls:
                self._tool_call_observed_models.add(request.model_name)

            if (
                isinstance(result, InferenceResult)
                and (on_token is not None or on_event is not None)
            ):
                result = replace(
                    result,
                    text=partial_text or result.text,
                    reasoning_text=(
                        ""
                        if request.thinking is False
                        else partial_reasoning or result.reasoning_text
                    ),
                )
            if self.scheduler.is_cancel_requested(request.request_id):
                raise InferenceCancelledError("Inference request was cancelled.")

        except KeyboardInterrupt as exc:
            raw_context_diagnostics = getattr(exc, "context_diagnostics", None)
            if isinstance(raw_context_diagnostics, Mapping):
                context_diagnostics = copy.deepcopy(dict(raw_context_diagnostics))
            # Preserve the interrupt for the CLI, but first let the normal
            # cleanup path terminalize the scheduler request and release any
            # calibration reservation after worker teardown.
            cancelled = True
            interrupted = True
            if not self.scheduler.is_cancel_requested(request.request_id):
                self.scheduler.request_cancel_running(request.request_id)

            # KeyboardInterrupt unwinds the blocking backend call before its
            # normal cancellation path can run. Signal the active worker over
            # its independent cancellation channel before lifecycle teardown.
            with self._active_cancel_lock:
                cancel_callback = getattr(
                    self, "_active_cancel_callbacks", {}
                ).get(request.request_id)
                if (
                    cancel_callback is None
                    and getattr(self, "_active_cancel_request_id", None)
                    == request.request_id
                ):
                    cancel_callback = getattr(
                        self, "_active_cancel_callback", None
                    )
            if cancel_callback is not None:
                try:
                    if not cancel_callback():
                        logger.warning(
                            "Backend did not accept cancellation for interrupted "
                            "request %s; continuing with worker teardown",
                            request.request_id,
                        )
                except Exception:
                    logger.exception(
                        "Could not signal backend cancellation for interrupted "
                        "request %s; continuing with worker teardown",
                        request.request_id,
                    )

            logger.info(
                "Inference request %s interrupted by the user",
                request.request_id,
            )
        except InferenceCancelledError as exc:
            cancelled = True
            raw_context_diagnostics = getattr(exc, "context_diagnostics", None)
            if isinstance(raw_context_diagnostics, Mapping):
                context_diagnostics = copy.deepcopy(dict(raw_context_diagnostics))
            logger.info(
                "Inference request %s acknowledged cancellation",
                request.request_id,
            )
        except Exception as exc:
            execution_error = exc
            raw_context_diagnostics = getattr(exc, "context_diagnostics", None)
            if isinstance(raw_context_diagnostics, Mapping):
                context_diagnostics = copy.deepcopy(dict(raw_context_diagnostics))
            raw_error_code = getattr(exc, "code", None)
            if isinstance(raw_error_code, str) and raw_error_code.startswith("context_"):
                context_error_code = raw_error_code[:128]
                raw_error_details = getattr(exc, "details", None)
                if isinstance(raw_error_details, Mapping):
                    context_error_details = copy.deepcopy(dict(raw_error_details))
            failure_phase = "generating" if generation_started else "preparing"
            if model_ready and generation_started:
                with self._inference_condition:
                    if self._active_model_abort_reason is None:
                        self._active_model_abort_reason = str(exc)
            logger.error("Inference request %s failed: %s", request.request_id, exc)
        finally:
            report_progress(
                "cleaning_up",
                "Finishing the request and updating worker state.",
            )
            self._set_request_phase(request.request_id, "cleaning_up")
            if (
                execution_error is None
                and self.scheduler.is_cancel_requested(request.request_id)
            ):
                cancelled = True
            with self._active_cancel_lock:
                self._active_cancel_callbacks.pop(request.request_id, None)
                if self._active_cancel_request_id == request.request_id:
                    if self._active_cancel_callbacks:
                        latest_id = next(reversed(self._active_cancel_callbacks))
                        self._active_cancel_request_id = latest_id
                        self._active_cancel_callback = (
                            self._active_cancel_callbacks[latest_id]
                        )
                    else:
                        self._active_cancel_request_id = None
                        self._active_cancel_callback = None

            if isinstance(backend, LlamaCppBackend):
                try:
                    backend.release_request(request.request_id)
                except Exception:
                    logger.exception(
                        "Could not release cancellation state for request %s",
                        request.request_id,
                    )

            if (
                model_ready
                and execution_error is not None
                and not safe_to_sleep_after_error
            ):
                with self._inference_condition:
                    if self._active_model_abort_reason is None:
                        self._active_model_abort_reason = str(execution_error)

            cleanup_model = None
            abort_reason = None
            is_last_request = False
            retain_model_for_queued_work = False
            with self._inference_condition:
                self._active_inference_count -= 1
                if self._active_inference_count < 0:
                    self._active_inference_count = 0
                    logger.error("Active inference request count underflow")
                if self._active_inference_count == 0:
                    is_last_request = True
                    cleanup_model = self._active_inference_model
                    abort_reason = self._active_model_abort_reason
                    with self._submission_lock:
                        if (
                            execution_error is None
                            and not cancelled
                            and not interrupted
                        ):
                            # Every successful request keeps its Worker until
                            # Scheduler.complete() has inspected the queue and
                            # selected the post-completion Sleep/dispatch action.
                            retain_model_for_queued_work = True
                        else:
                            retain_model_for_queued_work = (
                                cleanup_model is not None
                                and (
                                    # Keep the active-model identity until the
                                    # API releases the logical Tool-turn lease.
                                    # Otherwise release_model_turn_lease cannot
                                    # apply Scheduler's final Sleep decision after
                                    # a failed Worker request.
                                    self._model_turn_leases.get(cleanup_model, 0) > 0
                                    or (
                                        not calibration_request
                                        and not bool(self._active_model_abort_reason)
                                        and not self.scheduler.should_sleep_model(
                                            cleanup_model,
                                            model_turn_leased=False,
                                            completing_request_id=request.request_id,
                                        )
                                    )
                                )
                            )
                    self._inference_transition = True

            if is_last_request:
                try:
                    with self._operation_lock:
                        if calibration_request:
                            active_model = self.lifecycle.active_model
                            if active_model is not None:
                                worker_state = self.lifecycle.get_model_state(active_model)
                                if worker_state == "sleeping":
                                    logger.info(
                                        "Calibration worker %s is already sleeping; preserving it",
                                        active_model,
                                    )
                                elif (
                                    execution_error is None
                                    and not cancelled
                                    and not interrupted
                                    and abort_reason is None
                                ):
                                    logger.info(
                                        "Returning retained calibration worker %s to SLEEP 2.0",
                                        active_model,
                                    )
                                    slept = self.lifecycle.sleep_model(
                                        active_model, unload_on_failure=False
                                    )
                                    if not slept:
                                        raise RuntimeError(
                                            "Calibration worker could not return to sleep; "
                                            "it remains tracked and quarantined."
                                        )
                                    report_progress(
                                        "sleeping",
                                        "Calibration request completed; retained worker is sleeping.",
                                    )
                                else:
                                    reason = (
                                        str(execution_error)
                                        if execution_error is not None
                                        else "Calibration request was cancelled or interrupted."
                                    )
                                    logger.warning(
                                        "Preserving calibration worker %s in quarantine: %s",
                                        active_model,
                                        reason,
                                    )
                                    self.lifecycle.quarantine_model(active_model, reason)
                        # Failure cleanup is deferred until the request has
                        # been terminalized in Scheduler. The final drained
                        # request then asks Scheduler whether the Worker may
                        # Sleep; Manager only performs the selected Worker action.
                except Exception as cleanup_exception:
                    cleanup_error = cleanup_exception
                    if execution_error is None:
                        execution_error = cleanup_exception
                        failure_phase = "cleaning_up"
                    else:
                        execution_error = RuntimeError(
                            f"{execution_error}; post-inference cleanup also failed: "
                            f"{cleanup_exception}"
                        )
        partial_result = result
        if partial_result is None and (
            partial_text or partial_reasoning or context_diagnostics is not None
        ):
            partial_result = InferenceResult(
                text=partial_text,
                reasoning_text=partial_reasoning,
                context_diagnostics=context_diagnostics,
            )
        elif (
            context_diagnostics is not None
            and isinstance(partial_result, InferenceResult)
            and partial_result.context_diagnostics is None
        ):
            partial_result = replace(
                partial_result,
                context_diagnostics=context_diagnostics,
            )

        def sleep_after_terminal_request():
            # Cancellation and interruption also end a request. Once Scheduler
            # has terminalized it, apply the same no-remaining-work Sleep rule.
            should_sleep = self.scheduler.should_sleep_model(
                request.model_name,
                model_turn_leased=(
                    self._model_turn_leases.get(request.model_name, 0) > 0
                ),
            )
            if not should_sleep:
                return
            with self._operation_lock:
                if self.lifecycle.active_model != request.model_name:
                    return
                worker = _selected_worker
                if worker is None:
                    worker_getter = getattr(
                        self.lifecycle, "get_worker_for_model", None
                    )
                    if callable(worker_getter):
                        worker = worker_getter(request.model_name, create=False)
                if worker is None:
                    logger.warning(
                        "Scheduler selected Sleep after cancellation for %s, "
                        "but its Worker is unavailable",
                        request.model_name,
                    )
                    return
                if not bool(getattr(worker, "is_asleep", False)):
                    worker.sleep_model()
                report_progress(
                    "sleeping",
                    "Request ended; no queued work remains, so the Worker is sleeping.",
                )

        def cleanup_failed_worker_after_drain():
            if (
                calibration_request
                or not is_last_request
                or not abort_reason
                or cleanup_model != request.model_name
            ):
                return
            if not self.scheduler.should_sleep_after_failure(
                cleanup_model,
                model_turn_leased=(
                    self._model_turn_leases.get(cleanup_model, 0) > 0
                ),
            ):
                return

            with self._operation_lock:
                if self.lifecycle.active_model != cleanup_model:
                    return
                worker = _selected_worker
                if worker is None:
                    worker_getter = getattr(
                        self.lifecycle, "get_worker_for_model", None
                    )
                    if callable(worker_getter):
                        worker = worker_getter(cleanup_model, create=False)
                backend_health = self.lifecycle.backend
                try:
                    worker_healthy = (
                        worker is not None
                        and bool(getattr(worker, "is_running", False))
                        and not bool(getattr(worker, "is_quarantined", False))
                        and backend_health is not None
                        and callable(getattr(backend_health, "is_ready", None))
                        and bool(backend_health.is_ready())
                    )
                except Exception:
                    logger.exception(
                        "Could not verify Worker health after inference failure for %s",
                        cleanup_model,
                    )
                    worker_healthy = False
                if worker_healthy:
                    try:
                        if not bool(getattr(worker, "is_asleep", False)):
                            worker.sleep_model()
                        report_progress(
                            "sleeping",
                            "Failed request batch drained; healthy Worker returned to Sleep.",
                        )
                        return
                    except Exception:
                        logger.exception(
                            "Healthy Worker Sleep failed after inference failure for %s; "
                            "using existing worker teardown",
                            cleanup_model,
                        )
                logger.warning(
                    "Worker %s is unhealthy after inference failure; using existing teardown: %s",
                    cleanup_model,
                    abort_reason,
                )
                try:
                    self.lifecycle.abort_model(cleanup_model, abort_reason)
                except Exception as cleanup_failure:
                    logger.exception(
                        "Worker teardown remains incomplete after inference failure for %s",
                        cleanup_model,
                    )
                    return cleanup_failure
            return None

        try:
            if interrupted:
                self.scheduler.mark_cancelled(
                    request.request_id,
                    **({"result": partial_result} if partial_result is not None else {}),
                )
                cleanup_failed_worker_after_drain()
                sleep_after_terminal_request()
                raise KeyboardInterrupt
            if cancelled and execution_error is None and cleanup_error is None:
                if partial_result is not None:
                    cancelled_request = self.scheduler.mark_cancelled(
                        request.request_id,
                        result=partial_result,
                    )
                else:
                    cancelled_request = self.scheduler.mark_cancelled(request.request_id)
                cleanup_failed_worker_after_drain()
                sleep_after_terminal_request()
                return cancelled_request
            if execution_error is not None:
                failure_options = {"failure_phase": failure_phase}
                if partial_result is not None:
                    failure_options["result"] = partial_result
                if cleanup_error is not None:
                    failure_options["cleanup_error"] = str(cleanup_error)
                failed_request = self.scheduler.fail(
                    request.request_id,
                    str(execution_error),
                    error_code=context_error_code,
                    error_details=context_error_details,
                    **failure_options,
                )
                cleanup_failure = cleanup_failed_worker_after_drain()
                if cleanup_failure is not None:
                    failed_request = self.scheduler.record_cleanup_error(
                        request.request_id,
                        str(cleanup_failure),
                    )
                if safe_to_sleep_after_error:
                    sleep_after_terminal_request()
                return failed_request
            logger.info("Inference request %s completed", request.request_id)
            with self._submission_lock:
                completed_request = self.scheduler.complete(
                    request.request_id,
                    result,
                    model_turn_leased=(
                        self._model_turn_leases.get(request.model_name, 0) > 0
                    ),
                )
                # Scheduler has already inspected the queue and selected the
                # post-completion action. Manager only carries out Worker Sleep.
                should_sleep = completed_request.post_completion_action in {
                    "sleep", "sleep_then_dispatch"
                }
                retain_model_for_queued_work = completed_request.post_completion_action in {
                    "dispatch_next", "keep_awake"
                }
            cleanup_failed_worker_after_drain()
            if should_sleep:
                sleep_released = False
                try:
                    with self._operation_lock:
                        if (
                            self.lifecycle.active_model != request.model_name
                            or self.lifecycle.backend is None
                        ):
                            sleep_released = True
                        else:
                            worker = _selected_worker
                            if worker is None:
                                worker_getter = getattr(
                                    self.lifecycle, "get_worker_for_model", None
                                )
                                if not callable(worker_getter):
                                    worker_getter = getattr(
                                        self.lifecycle, "_worker_for", None
                                    )
                                worker = (
                                    worker_getter(request.model_name, create=False)
                                    if callable(worker_getter)
                                    else None
                                )
                            if worker is None:
                                raise RuntimeError(
                                    "Scheduler selected Sleep but the model Worker is unavailable."
                                )
                            if bool(getattr(worker, "is_asleep", False)):
                                slept = True
                            else:
                                # Scheduler chose Sleep; Manager only forwards the
                                # instruction. WorkerProcess owns the actual operation.
                                try:
                                    worker.sleep_model()
                                    slept = True
                                except Exception:
                                    logger.exception(
                                        "Worker Sleep failed for model %s; unloading "
                                        "the failed Worker",
                                        request.model_name,
                                    )
                                    unload_worker = getattr(
                                        self.lifecycle, "unload_model", None
                                    )
                                    if callable(unload_worker):
                                        unload_worker(request.model_name)
                                    slept = False
                                else:
                                    enforce_retained = getattr(
                                        self.lifecycle,
                                        "_enforce_retained_worker_limit",
                                        None,
                                    )
                                    if callable(enforce_retained):
                                        enforce_retained()
                            sleep_released = bool(slept) or (
                                self.lifecycle.active_model != request.model_name
                                or self.lifecycle.backend is None
                            )
                            if slept:
                                report_progress(
                                    "sleeping",
                                    "Logical model turn completed; the Scheduler selected Sleep.",
                                )
                            else:
                                logger.warning(
                                    "Scheduler selected Sleep for model %s, but the Worker "
                                    "could not enter the sleeping state",
                                    request.model_name,
                                )
                except Exception:
                    logger.exception(
                        "Scheduler selected Sleep for model %s, but Worker Sleep failed",
                        request.model_name,
                    )
                finally:
                    with self._inference_condition:
                        if (
                            sleep_released
                            and self._active_inference_count == 0
                            and self._active_inference_model == request.model_name
                        ):
                            self._active_inference_model = None
                        self._inference_condition.notify_all()
            return completed_request
        finally:
            with self._submission_lock:
                self._request_progress_callbacks.pop(request.request_id, None)
            if calibration_request:
                try:
                    self._revoke_calibration_capability(calibration_session)
                    self.end_calibration_session(calibration_session)
                except Exception:
                    logger.exception(
                        "Calibration session remains reserved because worker teardown is incomplete"
                    )
            if is_last_request:
                with self._inference_condition:
                    if not retain_model_for_queued_work:
                        self._active_inference_model = None
                    self._active_inference_count = 0
                    self._active_model_abort_reason = None
                    self._inference_transition = False
                    self._inference_condition.notify_all()

    # Model management.

    def register_model(
        self,
        path: str,
        *,
        mmproj_path: str | None = None,
        progress_callback=None,
    ):
        """Register a model and automatically attempt one-time multimodal setup."""

        with self._operation_lock:
            registration_options = {}
            if mmproj_path is not None:
                registration_options["mmproj_path"] = mmproj_path
            if progress_callback is not None:
                registration_options["progress_callback"] = progress_callback
            model = self.lifecycle.register_model(path, **registration_options)
            mmproj_path = getattr(model, "mmproj_path", None)
            model_name = getattr(model, "name", None)
            if isinstance(model_name, str):
                record = self.model_registry.get_inspection(model_name)
                compatibility = (
                    record.get("compatibility", {})
                    if isinstance(record, dict)
                    else {}
                )
                self._startup_model_compatibility[model_name] = {
                    "mmproj_compatibility": compatibility.get(
                        "status",
                        "none" if mmproj_path is None else "not_checked",
                    ),
                    "mmproj_compatibility_reasons": list(
                        compatibility.get("reasons", [])
                    ),
                }
        if mmproj_path is not None and isinstance(model_name, str):
            try:
                self.calibrate_model(model_name, progress_callback=progress_callback)
            except Exception:
                logger.exception(
                    "Automatic multimodal calibration could not be started for %s",
                    model_name,
                )
        return model

    def calibrate_model(self, name: str, *, progress_callback=None) -> dict[str, Any]:
        """Run one bounded setup probe and persist its experimental profile."""
        model = self.model_registry.get(name)
        if model.mmproj_path is None:
            raise ValueError(f"Model '{name}' has no registered multimodal projector.")
        current = dict(model.multimodal_calibration or {})
        previous_active_model = self.lifecycle.active_model
        if current.get("status") == "calibrating":
            return {"model": name, "status": "pending", "reason": "calibration_already_running"}

        def report(stage: str, message: str) -> None:
            if callable(progress_callback):
                try:
                    progress_callback({
                        "stage": stage, "progress": None, "message": message,
                    })
                except Exception:
                    logger.debug("Calibration progress callback failed", exc_info=True)

        def save_failure(reason: str, *, pending: bool = False) -> dict[str, Any]:
            latest = dict(self.model_registry.get(name).multimodal_calibration or {})
            if (
                latest.get("status") in {"active", "stale"}
                and isinstance(latest.get("profile"), dict)
                and latest.get("profile") != current.get("profile")
            ):
                latest["last_calibration_error"] = reason
                self.model_registry.set_multimodal_calibration(name, latest)
                return {
                    "model": name,
                    "status": latest["status"],
                    "profile_id": latest["profile"].get("profile_id"),
                    "reason": reason,
                }
            if current.get("status") in {"active", "stale"} and isinstance(current.get("profile"), dict):
                self.model_registry.set_multimodal_calibration(name, current)
                resolved = self.lifecycle.resolve_multimodal_admission_profile(name)
                restored = dict(self.model_registry.get(name).multimodal_calibration or current)
                if resolved is not None:
                    restored["status"] = "active"
                    restored["last_calibration_error"] = reason
                    self.model_registry.set_multimodal_calibration(name, restored)
                    return {
                        "model": name, "status": "active",
                        "profile_id": resolved["profile_id"], "reason": reason,
                    }
                if restored.get("status") == "stale":
                    restored["last_calibration_error"] = reason
                    self.model_registry.set_multimodal_calibration(name, restored)
                    return {"model": name, "status": "stale", "reason": reason}
            record = {
                **current,
                "status": "pending" if pending else "failed",
                "reason": reason,
            }
            self.model_registry.set_multimodal_calibration(name, record)
            return {"model": name, "status": record["status"], "reason": reason}

        if self.state != ManagerState.RUNNING:
            return save_failure("manager_not_running", pending=True)
        if self.gpu_monitor is None or not callable(
            getattr(self.gpu_monitor, "capture_calibration_sample", None)
        ):
            return save_failure("cuda_nvml_calibration_telemetry_unavailable", pending=True)

        try:
            with tempfile.TemporaryDirectory(prefix="bettervramd-calibration-") as directory:
                report("preparing_calibration", "Preparing a bounded multimodal calibration workload.")
                fixture_paths = create_calibration_fixture_images(directory)
                image_paths = [
                    fixture_paths[0], fixture_paths[1], fixture_paths[2], fixture_paths[0]
                ]
                images = [load_image(path) for path in image_paths]
                measured_total_bytes = sum(image.size_bytes for image in images)
                max_total_bytes = 16 * 1024 * 1024
                if measured_total_bytes > max_total_bytes:
                    raise RuntimeError("Generated calibration workload exceeds the 16 MiB request limit.")

                with self._exclusive_inference_operation():
                    if self.state != ManagerState.RUNNING:
                        return save_failure("manager_not_running", pending=True)
                    queue_status = self.scheduler.get_status()
                    if queue_status.get("queued") or queue_status.get("running"):
                        return save_failure("inference_queue_busy", pending=True)
                    active_name = self.lifecycle.active_model
                    if active_name not in {None, name}:
                        try:
                            active_state = self.lifecycle.get_model_state(active_name)
                        except Exception:
                            active_state = "unknown"
                        if active_state != "sleeping":
                            return save_failure("another_model_is_active", pending=True)

                    # Keep calibration placement selection and final admission on
                    # the same resource snapshot. A second snapshot can shrink
                    # the available budget between these checks and reject the
                    # exact placement that was just selected.
                    budget = self.get_resource_budget()
                    worker_snapshot = None
                    try:
                        worker_snapshot = self.lifecycle.get_retained_worker_snapshot(
                            name, require_sleeping=True
                        )
                    except RuntimeError:
                        worker_snapshot = None
                    existing_worker = self.lifecycle._worker_for(name, create=False)
                    if worker_snapshot is None and existing_worker is not None:
                        if existing_worker.is_quarantined:
                            return save_failure("retained_worker_quarantined", pending=True)
                        if not existing_worker.is_running:
                            return save_failure("retained_worker_not_healthy", pending=True)
                        if not existing_worker.is_asleep:
                            return save_failure("model_worker_is_not_sleeping", pending=True)
                        return save_failure("retained_worker_snapshot_unavailable", pending=True)
                    if worker_snapshot is None and active_name == name:
                        return save_failure("model_worker_is_not_sleeping", pending=True)
                    calibration_budget = self.lifecycle._budget_with_multimodal_headroom(
                        budget, 64
                    )
                    if worker_snapshot is not None:
                        worker_config = worker_snapshot["config"]
                        gpu_policy = (
                            worker_snapshot.get("gpu_policy")
                            or worker_config.gpu_offload
                        )
                        placement_policy = "auto"
                        context_size = worker_config.context_size
                        parallel_requests = worker_config.worker_max_parallel_requests
                        threads = worker_config.threads
                        kv_cache_placement = getattr(worker_config, "kv_cache_placement", "gpu")
                    else:
                        gpu_policy = self.config.gpu_offload
                        placement_policy = gpu_policy
                        context_size = self.config.context_size
                        parallel_requests = self.config.worker_max_parallel_requests
                        threads = self.config.threads
                        kv_cache_placement = getattr(self.config, "kv_cache_placement", "gpu")

                    # A retained sleeping worker may have been admitted under an
                    # older, roomier VRAM snapshot. Re-select placement against
                    # the current calibration budget instead of blindly pinning
                    # its old layer count. The lifecycle may replace that worker
                    # only after the new exact placement passes admission.
                    estimate = self.lifecycle.select_model_configuration(
                        name=name,
                        budget=calibration_budget,
                        gpu=placement_policy,
                        context_size=context_size,
                        parallel_requests=parallel_requests,
                        threads=threads,
                        kv_cache_placement=kv_cache_placement,
                    )
                    gpu_layers = estimate.gpu_layers if estimate.feasible else None
                    if isinstance(gpu_layers, bool) or not isinstance(gpu_layers, int) or gpu_layers <= 0:
                        return save_failure("no_feasible_cuda_gpu_layer_placement", pending=True)

                    identity = self.lifecycle.current_multimodal_calibration_identity(name)
                    profile = {
                        "profile_id": "auto-" + hashlib.sha256(
                            (name + repr(identity) + str(gpu_layers)).encode("utf-8")
                        ).hexdigest()[:16],
                        "identity": identity,
                        "max_images": 4,
                        "max_total_bytes": max_total_bytes,
                        "max_pixels_per_image": 1280 * 960,
                        "max_total_pixels": 4 * 1280 * 960,
                        "mime_types": ["image/jpeg", "image/png"],
                        "additional_vram_headroom_mb": 64,
                        "gpu_layers": gpu_layers,
                    }
                    candidate = CalibrationCandidate.from_profile(profile)
                    self.model_registry.set_multimodal_calibration(name, {
                        **(self.model_registry.get(name).multimodal_calibration or {}),
                        "status": "calibrating",
                        "previous_status": current.get("status", "pending"),
                        "profile": current.get("profile"),
                        "reason": None,
                    })
                    report("preparing_worker", "Preparing the model with the provisional image-memory reserve.")
                    self.lifecycle.prepare_model_for_inference(
                        name,
                        budget,
                        gpu=gpu_policy,
                        context_size=context_size,
                        parallel_requests=parallel_requests,
                        threads=threads,
                        kv_cache_placement=kv_cache_placement,
                        calibration_candidate=candidate,
                        progress_callback=lambda stage, message: report(stage, message),
                    )
                    if not self.lifecycle.sleep_model(name, unload_on_failure=False):
                        raise RuntimeError("The calibration worker could not be returned to sleep.")

                report("running_probe", "Running one bounded four-image calibration request.")
                collector = CalibrationDiagnosticCollector(
                    self._canonical_calibration_pci(identity["gpu"]["pci_bus_id"])
                )
                nvml_samples = []
                request_holder: dict[str, int] = {}

                def consume_diagnostic(event: dict[str, Any]) -> None:
                    collector(event)
                    request_id = request_holder.get("request_id")
                    if request_id is None:
                        raise RuntimeError("Calibration telemetry arrived before request binding.")
                    nvml_samples.append(
                        self.gpu_monitor.capture_calibration_sample(
                            event["phase"], request_id, cuda_event=event
                        )
                    )

                session = self.begin_calibration_session(
                    candidate, consume_diagnostic, model_name=name
                )
                request = None
                completed = None
                try:
                    messages = [{
                        "role": "user",
                        "content": [
                            {"type": "text", "text": "Describe these images briefly."},
                            *(image.to_message_part() for image in images),
                        ],
                    }]
                    request = self._submit_calibration_request(
                        session, name, messages,
                        max_tokens=32, temperature=0.0, top_p=1.0,
                    )
                    request_holder["request_id"] = request.request_id
                    completed = self.execute_next(request_id=request.request_id)
                finally:
                    if self._calibration_session is session:
                        try:
                            if request is not None:
                                self.scheduler.cancel_if_queued(request.request_id)
                            self._revoke_calibration_capability(session)
                            self.end_calibration_session(session)
                        except Exception:
                            logger.exception("Automatic calibration cleanup remains reserved.")

                if completed is None or completed.status != RequestStatus.COMPLETED:
                    raise RuntimeError(
                        completed.error if completed is not None and completed.error
                        else "Calibration probe did not complete successfully."
                    )
                diagnostics = collector.finalize()
                required_free_mb = max(
                    int(identity["runtime"]["minimum_free_vram_mb"]),
                    int(identity["runtime"]["runtime_overhead_reserve_mb"]),
                )
                required_free_bytes = required_free_mb * 1024 * 1024
                if diagnostics["minimum_cuda_free_bytes"] < required_free_bytes:
                    raise RuntimeError(
                        "Calibration probe breached the configured CUDA free-memory reserve "
                        f"({diagnostics['minimum_cuda_free_bytes'] / (1024 * 1024):.1f} MiB free; "
                        f"{required_free_mb} MiB required)."
                    )
                if len(nvml_samples) != len(diagnostics["events"]):
                    raise RuntimeError("Calibration CUDA/NVML sample series is incomplete.")
                after = self.lifecycle.get_retained_worker_snapshot(
                    name, require_sleeping=True
                )
                if session.worker_pid != after["pid"]:
                    raise RuntimeError("Calibration changed the retained worker process.")
                if self._calibration_session is None:
                    self.lifecycle.restore_active_model_selection(previous_active_model)
                summary = {
                    "method": "single_bounded_setup_probe",
                    "experimental": True,
                    "additional_vram_headroom_mb": 64,
                    "headroom_basis": "provisional_fixed_reserve_not_a_multi_run_derived_margin",
                    "image_count": len(images),
                    "total_bytes": measured_total_bytes,
                    "admitted_max_total_bytes": max_total_bytes,
                    "total_pixels": sum(image.width * image.height for image in images),
                    "minimum_cuda_free_bytes": diagnostics["minimum_cuda_free_bytes"],
                    "cuda_samples": len(diagnostics["events"]),
                    "nvml_samples": len(nvml_samples),
                    "worker_pid": after["pid"],
                    "worker_returned_to_sleep": True,
                    "inputs": [
                        {
                            "fixture": image.path.name,
                            "sha256": image.sha256,
                            "mime_type": image.mime_type,
                            "size_bytes": image.size_bytes,
                            "width": image.width,
                            "height": image.height,
                        }
                        for image in images
                    ],
                }
                record = self.lifecycle.install_multimodal_calibration_profile(
                    name, profile, experimental=True, calibration_summary=summary
                )
                report("completed", "Multimodal calibration completed and the profile was saved.")
                return {
                    "model": name,
                    "status": record["status"],
                    "profile_id": profile["profile_id"],
                    "experimental": True,
                    "summary": summary,
                }
        except Exception as error:
            logger.exception("Automatic multimodal calibration failed for %s", name)
            report("calibration_failed", f"Calibration did not complete: {error}")
            if self._calibration_session is None:
                try:
                    if self.lifecycle.get_model_state(name) in {"sleeping", "registered", "unloaded"}:
                        self.lifecycle.restore_active_model_selection(previous_active_model)
                except Exception:
                    logger.debug("Could not restore the previous active model selection.", exc_info=True)
            reason = str(error)
            normalized_reason = reason.casefold()
            retryable = any(token in normalized_reason for token in (
                "unavailable", "not feasible", "resource budget", "not running",
                "not sleeping", "busy", "pillow is required",
            ))
            return save_failure(reason, pending=retryable)

    @staticmethod
    def _canonical_calibration_pci(value: str) -> str:
        import re
        match = re.fullmatch(
            r"([0-9a-fA-F]{4,8}):([0-9a-fA-F]{2}):([0-9a-fA-F]{2})\.([0-7])",
            value if isinstance(value, str) else "",
        )
        if match is None:
            raise ValueError("Physical GPU PCI bus identity is invalid.")
        domain, bus, device, function = match.groups()
        return f"{int(domain, 16):04x}:{bus.lower()}:{device.lower()}.{function}"

    def set_model_projector(self, name: str, path: str | None):
        """Update a model's projector association through lifecycle safety checks."""
        with self._exclusive_inference_operation():
            if self.state != ManagerState.RUNNING:
                raise RuntimeError(
                    "Changing a projector association requires a running manager."
                )
            updated = self.lifecycle.set_model_projector(name, path)
            record = self.model_registry.get_inspection(name)
            compatibility = (
                record.get("compatibility", {})
                if isinstance(record, dict)
                else {}
            )
            self._startup_model_compatibility[name] = {
                "mmproj_compatibility": compatibility.get(
                    "status",
                    "none" if updated.mmproj_path is None else "not_checked",
                ),
                "mmproj_compatibility_reasons": list(
                    compatibility.get("reasons", [])
                ),
            }
            for candidate in self._startup_discovered_models:
                if candidate.get("path") == str(updated.path.expanduser().resolve()):
                    candidate["registered"] = True
                    candidate["mmproj_path"] = (
                        str(updated.mmproj_path) if updated.mmproj_path is not None else None
                    )
                    candidate["mmproj_compatibility"] = self._startup_model_compatibility[
                        name
                    ]["mmproj_compatibility"]
                    candidate["mmproj_compatibility_reasons"] = list(
                        self._startup_model_compatibility[name][
                            "mmproj_compatibility_reasons"
                        ]
                    )
        if updated.mmproj_path is not None:
            try:
                self.calibrate_model(name)
            except Exception:
                logger.exception(
                    "Automatic multimodal calibration could not be started for %s",
                    name,
                )
        return updated

    def get_default_model(self) -> str | None:
        """Return the persisted default model name, if one is selected."""
        with self._operation_lock:
            return self.model_registry.default_model

    def get_inference_model(self) -> str | None:
        """Prefer the currently selected/loaded model, then the persisted default."""
        with self._operation_lock:
            active_model = self.lifecycle.active_model
            if isinstance(active_model, str) and active_model in self.model_registry.models:
                return active_model
            return self.model_registry.default_model

    def set_model_startup_initialization(
        self, name: str, enabled: bool, options: dict | None = None
    ) -> dict[str, Any]:
        """Persist the per-model initialize-then-sleep preference and load options."""
        if type(enabled) is not bool:
            raise TypeError("startup initialization preference must be a boolean")
        if options is not None:
            if not isinstance(options, dict) or set(options) - {
                "gpu", "context_size", "parallel_requests", "kv_cache_placement"
            }:
                raise ValueError("invalid startup initialization options")
            config_updates = {}
            if "gpu" in options:
                config_updates["gpu_offload"] = options["gpu"]
            if "context_size" in options:
                config_updates["context_size"] = options["context_size"]
            if "parallel_requests" in options:
                config_updates["worker_max_parallel_requests"] = options["parallel_requests"]
            if options.get("kv_cache_placement") is not None:
                config_updates["kv_cache_placement"] = options["kv_cache_placement"]
            VRAMdConfig.model_validate({
                **self.config.model_dump(mode="python"),
                **config_updates,
            })
        with self._operation_lock:
            if self.state != ManagerState.RUNNING:
                raise RuntimeError(
                    "Changing startup initialization requires a running manager."
                )
            model = self.model_registry.set_startup_initialization(
                name, enabled, options
            )
            if enabled:
                if not hasattr(self, "_startup_initialization_status"):
                    self._startup_initialization_status = {}
                self._startup_initialization_status[name] = {
                    "status": "scheduled",
                    "stage": "next_startup",
                    "message": "Will initialize and sleep when betterVRAMd next starts.",
                }
            else:
                getattr(self, "_startup_initialization_status", {}).pop(name, None)
            startup_options = getattr(
                model, "startup_initialization_options", {}
            )
            return {
                "name": name,
                "startup_initialize": model.startup_initialize,
                "startup_initialization_options": (
                    dict(startup_options)
                    if isinstance(startup_options, Mapping)
                    else {}
                ),
                "startup_initialization_status": dict(
                    getattr(self, "_startup_initialization_status", {}).get(name, {})
                ),
            }

    def set_default_model(self, name: str) -> str:
        """Persist the registered model used when inference omits -m."""
        with self._operation_lock:
            if self.state != ManagerState.RUNNING:
                raise RuntimeError(
                    "Changing the default model requires a running manager."
                )
            return self.model_registry.set_default(name)

    def discover_models(self, directory: str | Path | None = None) -> list[dict]:
        """Return startup-prepared candidates or scan an explicitly selected directory."""
        with self._operation_lock:
            selected_directory = (
                Path(directory).expanduser().resolve()
                if directory is not None else
                self.model_registry.model_directory.expanduser().resolve()
            )
            configured_directory = self.model_registry.model_directory.expanduser().resolve()
            if (
                (directory is None or selected_directory == configured_directory)
                and self._startup_prepared
            ):
                registered_paths = {
                    str(model.path.expanduser().resolve()): (name, model)
                    for name, model in self.model_registry.models.items()
                }
                prepared = []
                for item in self._startup_discovered_models:
                    candidate = dict(item)
                    registered_entry = registered_paths.get(candidate["path"])
                    candidate["registered"] = registered_entry is not None
                    if registered_entry is not None:
                        registered_name, registered_model = registered_entry
                        candidate["mmproj_path"] = (
                            str(registered_model.mmproj_path)
                            if registered_model.mmproj_path is not None else None
                        )
                        compatibility = self._startup_model_compatibility.get(registered_name)
                        if compatibility is not None:
                            candidate.update(compatibility)
                    prepared.append(candidate)
                return prepared

            registered_paths = {
                str(model.path.expanduser().resolve())
                for model in self.model_registry.models.values()
            }
            paths = self.model_registry.discover(directory=directory)
            discovered = []
            for path in paths:
                projector = None
                projector_error = None
                try:
                    projector = self.model_registry._find_projector(path)
                except ValueError as error:
                    projector_error = str(error)
                compatibility = {
                    "mmproj_compatibility": (
                        "not_checked" if projector is not None else "none"
                    ),
                    "mmproj_compatibility_reasons": [],
                }
                discovered.append({
                    "name": path.stem,
                    "filename": path.name,
                    "path": str(path),
                    "size_bytes": path.stat().st_size,
                    "mmproj_path": str(projector) if projector is not None else None,
                    "projector_error": projector_error,
                    **compatibility,
                    "registered": str(path.resolve()) in registered_paths,
                })
            return discovered

    def browse_projector_files(
        self, name: str, directory: str | Path | None = None
    ) -> dict:
        """List only projector files whose names match this registered model."""
        model = self.model_registry.get(name)
        try:
            model_file = model.path.expanduser().resolve(strict=True)
            root = model_file.parent
            if directory is not None:
                requested = Path(directory).expanduser().resolve(strict=True)
                if requested != root:
                    raise ValueError(
                        "Projector selection is limited to the model's own directory."
                    )
            candidates = self.model_registry._projector_candidates(model_file)
            current_projector = (
                model.mmproj_path.expanduser().resolve()
                if model.mmproj_path is not None else None
            )
            if current_projector is not None and current_projector.parent == root:
                if current_projector not in candidates and current_projector.is_file():
                    candidates.append(current_projector)
            files = [
                {"name": candidate.name, "path": str(candidate)}
                for candidate in sorted(candidates, key=lambda item: item.name.casefold())
                if candidate != model_file and candidate.is_file()
            ]
        except (OSError, RuntimeError) as exc:
            raise ValueError(f"Unable to list projector candidates: {exc}") from exc
        return {
            "current": str(root),
            "files": files,
            "selected": str(current_projector) if current_projector else None,
        }

    def inspect_projector_candidate(self, name: str, path: str | Path) -> dict:
        """Preview a candidate projector after enforcing the model-directory boundary."""
        with self._operation_lock:
            model = self.model_registry.get(name)
            model_path = model.path.expanduser().resolve(strict=True)
            candidate = Path(path).expanduser().resolve(strict=True)
            if (
                candidate == model_path
                or candidate.parent != model_path.parent
                or candidate.suffix.lower() != ".gguf"
            ):
                raise ValueError(
                    "Projector candidates must be GGUF mmproj files in the model's directory."
                )
            available = {
                Path(entry["path"]).resolve()
                for entry in self.browse_projector_files(name)["files"]
            }
            if candidate not in available:
                raise ValueError("The selected file is not an available projector candidate.")
            return self.lifecycle.inspect_projector_paths(model_path, candidate)

    def browse_model_directories(self, directory: str | Path | None = None) -> dict:
        """List immediate child directories for the WebUI model-folder picker."""
        selected = directory if directory is not None else self.config.model_directory
        try:
            current = Path(selected).expanduser().resolve(strict=True)
            if not current.is_dir():
                raise ValueError(f"Not a directory: {current}")
            directories = []
            with os.scandir(current) as entries:
                for entry in entries:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            child = Path(entry.path)
                            directories.append({"name": entry.name, "path": str(child)})
                    except OSError:
                        continue
            directories.sort(key=lambda item: item["name"].casefold())
        except (OSError, RuntimeError) as exc:
            raise ValueError(f"Unable to browse this directory: {exc}") from exc
        parent = current.parent if current.parent != current else current
        return {
            "current": str(current),
            "parent": str(parent),
            "directories": directories,
        }

    def list_models(self) -> list[dict]:
        """List registered models, residency states and default selection."""

        with self._operation_lock:
            default_model = self.get_default_model()
            models = self.lifecycle.list_models()
            for model_info in models:
                model_name = model_info["name"]
                model_info["is_default"] = model_name == default_model
                model_record = self.model_registry.get(model_name)
                model_info["startup_initialize"] = getattr(model_record, "startup_initialize", False) is True
                context_size_getter = getattr(
                    self.lifecycle, "get_model_context_size", None
                )
                if callable(context_size_getter):
                    effective_context_size = context_size_getter(model_name)
                    if (
                        isinstance(effective_context_size, int)
                        and not isinstance(effective_context_size, bool)
                        and effective_context_size >= 512
                    ):
                        model_info["context_size"] = effective_context_size
                startup_options = getattr(
                    model_record, "startup_initialization_options", {}
                )
                model_info["startup_initialization_options"] = (
                    dict(startup_options)
                    if isinstance(startup_options, Mapping)
                    else {}
                )
                model_info["startup_initialization_status"] = dict(
                    getattr(self, "_startup_initialization_status", {}).get(model_name, {})
                )
                prepared = getattr(
                    self, "_startup_model_compatibility", {}
                ).get(model_info["name"])
                if prepared is None:
                    has_projector = bool(model_info.get("mmproj_path"))
                    prepared = {
                        "mmproj_compatibility": (
                            "not_checked" if has_projector else "none"
                        ),
                        "mmproj_compatibility_reasons": [],
                    }
                model_info.update(prepared)
            return models

    def get_model_info(self, name: str) -> dict:
        """Return registered model metadata."""

        with self._operation_lock:
            from dataclasses import asdict

            info = asdict(self.model_registry.get(name))
            info["path"] = str(info["path"])
            info["mmproj_path"] = (
                str(info["mmproj_path"])
                if info["mmproj_path"] is not None
                else None
            )
            info.pop("multimodal_calibration", None)
            return info

    def inspect_model(self, name: str, *, force: bool = False) -> dict:
        """Inspect cached metadata, or force full file verification and reinspection."""

        with self._operation_lock:
            if force:
                return self.lifecycle.inspect_model(name, force=True)
            return self.lifecycle.inspect_model(name)

    def unregister_model(self, name: str) -> None:
        """Unregister a model and release associated resources safely."""

        with self._exclusive_inference_operation():
            model = self.model_registry.get(name)
            resolved_path = str(model.path.expanduser().resolve())
            self.lifecycle.unregister_model(name)
            getattr(self, "_startup_model_compatibility", {}).pop(name, None)
            getattr(self, "_startup_initialization_status", {}).pop(name, None)
            for candidate in getattr(self, "_startup_discovered_models", []):
                if candidate.get("path") == resolved_path:
                    candidate["registered"] = False

    # Queue operations.

    def submit_request(
        self,
        model_name: str,
        prompt: str | None = None,
        *,
        on_submitted: Callable[[InferenceRequest], None] | None = None,
        on_progress: Callable[[str, str], None] | None = None,
        **kwargs: Any,
    ) -> InferenceRequest:
        """Submit a request and optionally persist its ID before queue claim."""

        if on_submitted is not None and not callable(on_submitted):
            raise TypeError("on_submitted must be callable.")
        if on_progress is not None and not callable(on_progress):
            raise TypeError("on_progress must be callable.")
        with self._submission_lock:
            if self.state != ManagerState.RUNNING:
                raise RuntimeError(
                    "VRAMDManager must be running to submit inference requests."
                )
            if getattr(self, "_calibration_session", None) is not None:
                raise RuntimeError(
                    "Ordinary inference submissions are blocked during a calibration session."
                )
            messages = kwargs.get("messages")
            thinking = kwargs.get("thinking")
            if messages is not None and thinking is not False:
                if kwargs.get("reasoning_budget_tokens") is None:
                    max_tokens = kwargs.get("max_tokens", 512)
                    if max_tokens is None:
                        max_tokens = 512
                    kwargs["reasoning_budget_tokens"] = calculate_reasoning_budget(
                        max_tokens,
                        self.config.reasoning_budget_tokens,
                        self.config.reasoning_answer_reserve_tokens,
                        self.config.reasoning_transition_reserve_tokens,
                    )
            else:
                kwargs["reasoning_budget_tokens"] = None
            request = self.scheduler.submit(
                model_name=model_name,
                prompt=prompt,
                **kwargs,
            )
            if on_progress is not None:
                self._request_progress_callbacks[request.request_id] = on_progress
            if on_submitted is not None:
                try:
                    on_submitted(request)
                except Exception:
                    # The worker cannot claim this request while the
                    # submission lock is held, so failed persistence can
                    # safely cancel it before it becomes executable.
                    self.scheduler.cancel_if_queued(request.request_id)
                    self._request_progress_callbacks.pop(request.request_id, None)
                    raise
            return request

    def begin_calibration_session(
        self,
        candidate: CalibrationCandidate,
        diagnostic_consumer: Callable[[dict[str, Any]], None],
        *,
        model_name: str,
    ) -> CalibrationSession:
        """Reserve an idle manager for one image request on a retained sleeping worker.

        The candidate remains private to this one request and never changes the
        production profile registry or ordinary image-admission policy.
        """
        if not isinstance(candidate, CalibrationCandidate):
            raise TypeError("candidate must be a CalibrationCandidate.")
        if not callable(diagnostic_consumer):
            raise TypeError("diagnostic_consumer must be callable.")
        if not isinstance(model_name, str) or not model_name.strip():
            raise ValueError("model_name must be a non-empty string.")
        # Match execute_next's lock order: inference condition before submission.
        with self._inference_condition:
            with self._submission_lock:
                if self.state != ManagerState.RUNNING:
                    raise RuntimeError("Calibration requires a running manager.")
                if getattr(self, "_calibration_session", None) is not None:
                    raise RuntimeError("A calibration session is already active.")
                status = self.scheduler.get_status()
                if status["queued"] or status["running"]:
                    raise RuntimeError(
                        "Calibration requires an empty inference queue and no running requests."
                    )
                if (
                    self._active_inference_count
                    or self._inference_transition
                    or self._synchronous_execution
                ):
                    raise RuntimeError("Calibration requires an idle inference manager.")
                if self.lifecycle.active_model not in {None, model_name}:
                    raise RuntimeError(
                        "Calibration cannot take ownership while a different model is active."
                    )
                snapshot_getter = getattr(
                    self.lifecycle, "get_retained_worker_snapshot", None
                )
                validate_candidate = getattr(
                    self.lifecycle, "validate_calibration_candidate", None
                )
                if not callable(snapshot_getter) or not callable(validate_candidate):
                    raise RuntimeError(
                        "Calibration requires lifecycle support for retained-worker validation."
                    )
                worker_snapshot = snapshot_getter(
                    model_name, require_sleeping=True
                )
                candidate_profile = candidate.to_profile()
                if worker_snapshot.get("gpu_layers") != candidate_profile["gpu_layers"]:
                    raise RuntimeError(
                        "The retained worker GPU-layer placement does not match the candidate."
                    )
                validate_candidate(model_name, candidate)
                if self.lifecycle.get_model_state(model_name) != "sleeping":
                    raise RuntimeError(
                        "Calibration requires the selected retained worker to be sleeping."
                    )
                session = CalibrationSession(
                    candidate,
                    diagnostic_consumer,
                    model_name=model_name,
                    worker_pid=worker_snapshot["pid"],
                )
                self._calibration_session = session
                return session

    def _submit_calibration_request(
        self,
        session: CalibrationSession,
        model_name: str,
        messages: Sequence[Mapping[str, Any]],
        *,
        on_submitted: Callable[[InferenceRequest], None] | None = None,
        **kwargs: Any,
    ) -> InferenceRequest:
        """Queue the one image request owned by the active calibration session."""
        if on_submitted is not None and not callable(on_submitted):
            raise TypeError("on_submitted must be callable.")
        with self._submission_lock:
            if self._calibration_session is not session or session.revoked:
                raise RuntimeError("Calibration session is not active.")
            if model_name != session.model_name:
                raise RuntimeError(
                    "Calibration request model does not match the retained worker reservation."
                )
            if describe_image_workload(messages) is None:
                raise ValueError("A calibration request must contain image input.")
            if session.request_id is not None:
                raise RuntimeError("Calibration session already owns a request.")
            if self.state != ManagerState.RUNNING:
                raise RuntimeError("VRAMDManager must be running to submit calibration.")
            kwargs["messages"] = messages
            kwargs["reasoning_budget_tokens"] = None
            request = self.scheduler.submit(
                model_name=model_name,
                **kwargs,
            )
            try:
                session.bind_request(request.request_id)
                if on_submitted is not None:
                    on_submitted(request)
            except Exception:
                self.scheduler.cancel_if_queued(request.request_id)
                session.revoke()
                self._calibration_session = None
                raise
            return request

    def _revoke_calibration_capability(self, session: CalibrationSession) -> None:
        """Revoke authorization while retaining the manager reservation if cleanup failed."""
        with self._submission_lock:
            if self._calibration_session is not session:
                raise RuntimeError("Calibration session ownership has changed.")
            session.revoke()

    def end_calibration_session(self, session: CalibrationSession) -> None:
        """End a calibration reservation after the retained worker sleeps or is quarantined."""
        with self._submission_lock:
            if self._calibration_session is not session:
                raise RuntimeError("Calibration session ownership has changed.")
            status = self.scheduler.get_status()
            if status["queued"] or status["running"]:
                raise RuntimeError(
                    "Cannot end calibration while inference requests remain queued or running."
                )
            if session.request_id is not None:
                request = self.scheduler.get_request(session.request_id)
                if request.status not in {
                    RequestStatus.COMPLETED,
                    RequestStatus.FAILED,
                    RequestStatus.CANCELLED,
                }:
                    raise RuntimeError("Calibration request has not reached a terminal state.")
            if session.model_name is not None:
                worker_state = self.lifecycle.get_model_state(session.model_name)
                if worker_state not in {"sleeping", "cleanup_required"}:
                    raise RuntimeError(
                        "Cannot end calibration while the retained worker is awake; "
                        "it must sleep or remain quarantined."
                    )
                snapshot_getter = getattr(
                    self.lifecycle, "get_retained_worker_snapshot", None
                )
                if not callable(snapshot_getter):
                    raise RuntimeError(
                        "Cannot verify retained worker identity at calibration release."
                    )
                worker_snapshot = snapshot_getter(
                    session.model_name,
                    require_sleeping=False,
                    require_running=False,
                    allow_quarantined=True,
                )
                if (
                    session.worker_pid is not None
                    and worker_snapshot.get("pid") != session.worker_pid
                ):
                    raise RuntimeError(
                        "The retained worker process changed during calibration; "
                        "the manager reservation remains active."
                    )
                if self.lifecycle.active_model not in {None, session.model_name}:
                    raise RuntimeError(
                        "Cannot end calibration while a different model is active."
                    )
            elif self.lifecycle.active_model is not None:
                raise RuntimeError(
                    "Cannot end calibration while a model worker remains active."
                )
            session.revoke()
            self._calibration_session = None

    def get_queue_status(self) -> dict:
        """Return inference queue statistics."""

        return self.scheduler.get_status()

    def get_request(self, request_id: int) -> InferenceRequest:
        """Return one scheduler-owned request snapshot by ID."""

        return self.scheduler.get_request(request_id)

    def list_requests(self) -> list[InferenceRequest]:
        """Return snapshots of registered inference requests."""

        return self.scheduler.list_requests()

    def retry_request(
        self,
        request_id: int,
        *,
        on_submitted: Callable[[InferenceRequest], None] | None = None,
        on_progress: Callable[[str, str], None] | None = None,
        tools: Sequence[Mapping[str, Any]] | None = None,
    ) -> InferenceRequest:
        """Re-enqueue a terminal request with its original input and options.

        The submission hook lets callers restore durable request associations
        before a queue worker can claim the retry.
        """

        if on_submitted is not None and not callable(on_submitted):
            raise TypeError("on_submitted must be callable.")
        if on_progress is not None and not callable(on_progress):
            raise TypeError("on_progress must be callable.")
        request = self.scheduler.get_request(request_id)
        if request.status.value not in {"completed", "failed", "cancelled"}:
            raise RuntimeError(
                "Only completed, failed, or cancelled requests can be retried."
            )

        structured_messages = getattr(request, "structured_messages", None)
        request_messages = getattr(request, "messages", None)
        messages = (
            copy.deepcopy(structured_messages)
            if structured_messages is not None
            else (
                [{"role": role, "content": content} for role, content in request_messages]
                if request_messages is not None else None
            )
        )
        submit_options = {
            "priority": request.priority,
            "max_tokens": request.max_tokens,
            "temperature": request.temperature,
            "top_p": request.top_p,
            "stop": request.stop,
            "timeout": request.timeout,
            "thinking": request.thinking,
            "reasoning_budget_tokens": request.reasoning_budget_tokens,
            "force": request.force,
            "native_model_turn": request.native_model_turn,
        }
        if tools is not None:
            submit_options["tools"] = tools
        elif request.tools:
            submit_options["tools"] = request.tools
        if on_submitted is not None:
            submit_options["on_submitted"] = on_submitted
        if on_progress is not None:
            submit_options["on_progress"] = on_progress
        return self.submit_request(
            model_name=request.model_name,
            prompt=request.prompt,
            messages=messages,
            **submit_options,
        )

    def cancel_request(self, request_id: int) -> str:
        """Cancel a queued request or request cooperative active cancellation."""
        if self.scheduler.cancel_if_queued(request_id):
            with self._submission_lock:
                self._request_progress_callbacks.pop(request_id, None)
            return "cancelled"

        request = self.scheduler.request_cancel_running(request_id)
        if request.phase == "preparing":
            return "requested"
        if request.phase == "cleaning_up":
            self.scheduler.clear_cancel_request(request_id)
            raise RuntimeError("Inference request is already in cleanup and cannot be cancelled.")

        with self._active_cancel_lock:
            callbacks = getattr(self, "_active_cancel_callbacks", {})
            callback = callbacks.get(request_id)
            if (
                callback is None
                and getattr(self, "_active_cancel_request_id", None) == request_id
            ):
                callback = getattr(self, "_active_cancel_callback", None)
        if callback is None:
            self.scheduler.clear_cancel_request(request_id)
            raise RuntimeError(
                "The worker is not currently inside an interruptible completion command."
            )
        try:
            accepted = callback()
        except Exception:
            self.scheduler.clear_cancel_request(request_id)
            raise
        if not accepted:
            self.scheduler.clear_cancel_request(request_id)
            raise RuntimeError(
                "The worker is not currently inside an interruptible completion command."
            )
        return "requested"

    def cancel_active_request(self) -> bool:
        """Cooperatively cancel the current generation, if one is active."""
        with self._active_cancel_lock:
            callbacks = getattr(self, "_active_cancel_callbacks", {})
            request_id = (
                max(callbacks)
                if callbacks
                else getattr(self, "_active_cancel_request_id", None)
            )
        if request_id is None:
            return False
        try:
            return self.cancel_request(request_id) == "requested"
        except RuntimeError:
            # The request may have entered cleanup between the snapshot and
            # cancellation. In that case there is no active generation left
            # to interrupt and lifecycle cleanup must proceed normally.
            return False

    # Cache operations.

    def get_cache_status(self) -> dict:
        """Return cache status through the lifecycle controller."""
        with self._operation_lock:
            return self.lifecycle.get_cache_status()

    def clear_cache(self) -> None:
        """Clear cached model mappings safely."""
        with self._exclusive_inference_operation():
            if self.state != ManagerState.RUNNING:
                raise RuntimeError(
                    "Cache management requires a running manager."
                )

            self.lifecycle.clear_cache()

    # Configuration operations.

    def get_config(self) -> dict:
        """Return the active application configuration."""

        with self._operation_lock:
            return self.config.model_dump(mode="json")

    def update_config(self, updates: Mapping[str, Any]) -> dict:
        """Apply a validated, session-only update to safe runtime settings.

        Worker launch settings can only change while no worker or model mapping
        is retained. The API intentionally exposes a small allowlist rather
        than permitting arbitrary edits to paths, security or service settings.
        """
        if not isinstance(updates, Mapping):
            raise TypeError("Configuration updates must be an object.")
        if not updates:
            raise ValueError("At least one configuration setting is required.")
        unknown = set(updates) - _RUNTIME_EDITABLE_CONFIG_FIELDS
        if unknown:
            names = ", ".join(sorted(str(name) for name in unknown))
            raise ValueError(f"Configuration settings are not editable: {names}.")

        with self._operation_lock:
            if self.state != ManagerState.RUNNING:
                raise RuntimeError("Configuration editing requires a running manager.")

            queue = self.scheduler.get_status()
            if queue["queued"] or queue["running"]:
                raise RuntimeError(
                    "Configuration cannot be changed while requests are queued or running."
                )

            pool = getattr(self.lifecycle, "worker_pool", None)
            retained_workers = pool.items() if pool is not None else ()
            compatibility_worker = self.lifecycle.worker
            if (
                self.lifecycle.active_model is not None
                or (
                    compatibility_worker is not None
                    and compatibility_worker.process is not None
                )
                or any(worker.process is not None for _, worker in retained_workers)
                or self.ram_cache.list_cached()
            ):
                raise RuntimeError(
                    "Unload the active model and release its cache before editing worker settings."
                )

            values = self.config.model_dump(mode="python")
            values.update(dict(updates))
            validated = VRAMdConfig.model_validate(values)

            # Keep every component that reads mutable runtime settings on the
            # same validated configuration object.
            self.config = validated
            self.lifecycle.config = validated
            if compatibility_worker is not None:
                compatibility_worker.config = validated
            for _, retained_worker in retained_workers:
                retained_worker.config = validated
            self.metadata_inspector.config = validated
            self.budget_calculator.config = validated
            self.memory_estimator.context_size = validated.context_size
            self.memory_estimator.safety_margin = validated.estimate_safety_multiplier

            logger.info(
                "Updated runtime configuration settings: %s",
                ", ".join(sorted(updates)),
            )
            return self.get_config()

    def validate_config(self) -> dict:
        """Validate the active application configuration."""

        with self._operation_lock:
            try:
                VRAMdConfig.model_validate(
                    self.config.model_dump()
                )
            except Exception as exc:
                return {
                    "valid": False,
                    "error": str(exc),
                }

            return {
                "valid": True,
                "error": None,
            }
