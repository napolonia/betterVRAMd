
"""Central application manager for betterVRAMd."""
import threading
from enum import Enum
from typing import Any, Protocol

from vramd.core.budget import ResourceBudgetCalculator
from vramd.core.config import VRAMdConfig, load_config
from vramd.core.lifecycle import LifecycleController
from vramd.core.scheduler import InferenceRequest, InferenceScheduler
from vramd.models.cache import RAMCacheManager
from vramd.models.estimator import ModelMemoryEstimator
from vramd.models.metadata import ModelMetadataInspector
from vramd.models.registry import ModelRegistry
from vramd.models.selector import ModelLayerSelector
from vramd.monitor.gpu import GPUMonitor
from vramd.monitor.system import SystemMonitor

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

    def __init__(self, config: VRAMdConfig | None = None):
        self.config = config or load_config()
        self.state = ManagerState.STOPPED
        self._operation_lock = threading.RLock()

        self.components: dict[str, ManagedComponent] = {}
        self._started_components: list[str] = []

        self.last_error: str | None = None

        # Model management.
        self.model_registry = ModelRegistry(
            self.config.model_directory
        )

        self.ram_cache = RAMCacheManager()

        self.metadata_inspector = ModelMetadataInspector(
            self.config
        )

        # Memory estimation and GPU-layer selection.
        self.memory_estimator = ModelMemoryEstimator()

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
        )

        # Inference scheduling.
        self.scheduler = InferenceScheduler(self.config)

        # Resource monitoring.
        self.system_monitor = SystemMonitor()

        self.gpu_monitor = (
            GPUMonitor(self.config.device_index)
            if self.config.gpu_enabled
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

    def register_component(
        self,
        name: str,
        component: ManagedComponent,
    ) -> None:
        """Register a component before manager startup."""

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

            self.state = ManagerState.STARTING
            self.last_error = None

            try:
                for name, component in self.components.items():
                    # Record before starting so a partially initialized
                    # component also receives a cleanup attempt.
                    self._started_components.append(name)
                    component.start()

                self.state = ManagerState.RUNNING

            except Exception as error:
                self.last_error = str(error)
                self.state = ManagerState.FAILED

                cleanup_errors = self._stop_started_components()

                if not cleanup_errors:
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

    def stop(self) -> None:
        """Stop components and release cached model mappings."""

        with self._operation_lock:
            if self.state == ManagerState.STOPPED:
                try:
                    self.lifecycle.shutdown()
                    self.last_error = None
                except Exception as error:
                    self.state = ManagerState.FAILED
                    self.last_error = str(error)

                    raise RuntimeError(
                        f"Shutdown encountered errors: {self.last_error}"
                    ) from error

                return

            self.state = ManagerState.STOPPING

            errors = self._stop_started_components()

            if not errors:
                try:
                    self.lifecycle.shutdown()
                except Exception as error:
                    errors.append(f"lifecycle: {error}")

            if errors:
                self.state = ManagerState.FAILED
                self.last_error = "; ".join(errors)

                raise RuntimeError(
                    f"Shutdown encountered errors: {self.last_error}"
                )

            self.state = ManagerState.STOPPED
            self.last_error = None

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
        lifecycle_status = self.lifecycle.get_status()

        return {
            "application": self.config.app_name,
            "version": self.config.version,
            "state": self.state.value,
            "registered_components": list(self.components.keys()),
            "active_components": list(self._started_components),
            "registered_models": len(self.model_registry.models),
            "cached_models": lifecycle_status["cached_models"],
            "active_model": lifecycle_status["active_model"],
            "worker_running": lifecycle_status["worker_running"],
            "scheduler": self.scheduler.get_status(),
            "last_error": self.last_error,
        }

    def get_resource_status(self) -> dict:
        """Collect passive system and GPU measurements."""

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

        status = self.get_resource_status()

        return self.budget_calculator.calculate(
            system=status["system"],
            gpu=status["gpu"],
        )

    def estimate_model_memory(
        self,
        name: str,
        gpu_layers: int = 0,
    ) -> dict:
        """Estimate model memory requirements without loading it."""

        with self._operation_lock:
            metadata = self.lifecycle.inspect_model(name)
            budget = self.get_resource_budget()

            estimate = self.memory_estimator.estimate(
                metadata=metadata,
                budget=budget,
                gpu_layers=gpu_layers,
            )

            return self.memory_estimator.to_dict(estimate)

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

    def load_model(
        self,
        name: str,
        gpu: str | float | None = None,
    ):
        with self._operation_lock:
            if self.state != ManagerState.RUNNING:
                raise RuntimeError("VRAMDManager is not running.")

            if gpu is None:
                gpu = self.config.gpu_offload

            budget = self.get_resource_budget()

            return self.lifecycle.load_model(
                name=name,
                budget=budget,
                gpu=gpu,
            )
        
    def unload_model(self, name: str | None = None) -> None:
        """Unload the specified model or the currently active model."""

        with self._operation_lock:
            if self.state != ManagerState.RUNNING:
                raise RuntimeError(
                    "Model unloading requires a running manager."
                )

            target = (
                self.lifecycle.active_model
                if name is None
                else name
            )

            if target is None:
                return

            self.lifecycle.unload_model(target)

    def execute_next(self) -> InferenceRequest | None:
        """Execute the next queued inference request, if one is available."""

        with self._operation_lock:
            if self.state != ManagerState.RUNNING:
                raise RuntimeError(
                    "VRAMDManager must be running to execute inference."
                )

            request = self.scheduler.next_request()

            if request is None:
                return None

            try:
                active_model = self.lifecycle.active_model

                if active_model != request.model_name:
                    raise RuntimeError(
                        f"Request requires model '{request.model_name}', "
                        f"but active model is '{active_model}'."
                    )

                backend = self.lifecycle.backend

                if backend is None or not backend.is_ready():
                    raise RuntimeError(
                        "The active inference backend is unavailable."
                    )

                result = backend.generate(
                    request.prompt,
                    max_tokens=request.max_tokens,
                    temperature=request.temperature,
                    top_p=request.top_p,
                    stop=request.stop,
                    timeout=request.timeout,
                )
            
            except Exception as exc:
                return self.scheduler.fail(request.request_id, str(exc))
            
            return self.scheduler.complete(request.request_id, result)

    # Model management.

    def register_model(self, path: str):
        """Register a model without loading its weights."""

        return self.lifecycle.register_model(path)

    def list_models(self) -> list[dict]:
        """List registered models and their residency states."""

        return self.lifecycle.list_models()

    def get_model_info(self, name: str) -> dict:
        """Return registered model metadata."""
        from dataclasses import asdict

        info = asdict(self.model_registry.get(name))
        info["path"] = str(info["path"])
        info["mmproj_path"] = (
            str(info["mmproj_path"])
            if info["mmproj_path"] is not None
            else None
        )
        return info

    def inspect_model(self, name: str) -> dict:
        """Inspect model metadata without loading its weights."""

        return self.lifecycle.inspect_model(name)

    def unregister_model(self, name: str) -> None:
        """Unregister a model and release associated resources safely."""

        self.lifecycle.unregister_model(name)

    # Queue operations.

    def submit_request(
        self,
        model_name: str,
        prompt: str,
        **kwargs: Any,
    ) -> InferenceRequest:
        """Submit an inference request through the scheduler."""

        return self.scheduler.submit(
            model_name=model_name,
            prompt=prompt,
            **kwargs,
        )

    def get_queue_status(self) -> dict:
        """Return inference queue statistics."""

        return self.scheduler.get_status()

    def list_requests(self) -> list[InferenceRequest]:
        """Return snapshots of registered inference requests."""

        return self.scheduler.list_requests()

    def cancel_request(self, request_id: int) -> None:
        """Cancel a queued inference request."""

        self.scheduler.cancel(request_id)

    # Cache operations.

    def get_cache_status(self) -> dict:
        """Return cache status through the lifecycle controller."""
        return self.lifecycle.get_cache_status()

    def clear_cache(self) -> None:
        """Clear cached model mappings safely."""
        with self._operation_lock:
            if self.state != ManagerState.RUNNING:
                raise RuntimeError(
                    "Cache management requires a running manager."
                )

            self.lifecycle.clear_cache()

    # Configuration operations.

    def get_config(self) -> dict:
        """Return the active application configuration."""
        return self.config.model_dump(mode="json")

    def validate_config(self) -> dict:
        """Validate the active application configuration."""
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