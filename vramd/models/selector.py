import math

from vramd.core.budget import ResourceBudget
from vramd.models.estimator import (
    ModelMemoryEstimate,
    ModelMemoryEstimator,
)


class NoFeasibleConfigurationError(RuntimeError):
    """Raised when no GPU/CPU configuration fits the resource budget."""

    def __init__(self, cpu_estimate: ModelMemoryEstimate):
        self.cpu_estimate = cpu_estimate

        if (
            not cpu_estimate.kv_cache_estimated
            or not cpu_estimate.recurrent_state_estimated
        ):
            reason = (
                "required KV/recurrent cache memory could not be estimated safely"
            )
        else:
            reason = "even the CPU-only estimate exceeds the safe RAM budget"

        super().__init__(
            f"No feasible model configuration found: {reason}."
        )


class ModelLayerSelector:
    """Select the highest feasible llama.cpp GPU-layer count."""

    def __init__(
        self,
        estimator: ModelMemoryEstimator | None = None,
    ):
        self.estimator = estimator or ModelMemoryEstimator()

    @staticmethod
    def _resource_limit_reasons(estimate, budget) -> list[str]:
        reasons = []
        if not estimate.kv_cache_estimated or not estimate.recurrent_state_estimated:
            reasons.append("KV/recurrent cache memory could not be estimated safely")
        if estimate.estimated_vram_mb > budget.allocatable_vram_mb:
            reasons.append(
                f"estimated VRAM {estimate.estimated_vram_mb:.2f} MiB exceeds "
                f"the effective budget {budget.allocatable_vram_mb:.2f} MiB"
            )
        if estimate.estimated_ram_mb > budget.allocatable_ram_mb:
            reasons.append(
                f"estimated RAM {estimate.estimated_ram_mb:.2f} MiB exceeds "
                f"the effective budget {budget.allocatable_ram_mb:.2f} MiB"
            )
        return reasons

    def select(
        self,
        metadata: dict,
        budget: ResourceBudget,
        gpu: str | float = "auto",
        *,
        allow_gpu_overcommit: bool = False,
        kv_cache_placement: str = "gpu",
    ) -> ModelMemoryEstimate:
        """
        Select a feasible model configuration according to GPU policy.

        Policies:
            auto: Highest feasible GPU offload.
            off: CPU-only.
            max: Full GPU offload; fail if infeasible unless budget overcommit is enabled.
            float: Requested GPU-layer ratio (0.0–1.0).
        """

        if not isinstance(allow_gpu_overcommit, bool):
            raise TypeError("allow_gpu_overcommit must be a boolean.")
        gpu_overcommit_available = (
            allow_gpu_overcommit and budget.total_vram_mb > 0
        )

        if isinstance(gpu, str):
            if gpu not in ("auto", "off", "max"):
                raise ValueError(
                    "gpu must be 'auto', 'off', 'max', "
                    "or a ratio between 0.0 and 1.0."
                )

        elif (
            isinstance(gpu, bool)
            or not isinstance(gpu, (int, float))
            or not math.isfinite(gpu)
            or not 0.0 <= gpu <= 1.0
        ):
            raise ValueError(
                "GPU ratio must be a finite number between 0.0 and 1.0."
            )

        cpu_estimate = self.estimator.estimate(
            metadata,
            budget,
            gpu_layers=0,
            allow_gpu_overcommit=allow_gpu_overcommit,
            kv_cache_placement=kv_cache_placement,
        )

        total_layers = cpu_estimate.total_layers

        architecture = metadata.get("architecture")
        model_metadata = metadata.get("metadata", {})

        block_count = (
            model_metadata.get(
                f"{architecture}.block_count", 0
            )
            if architecture
            else 0
        )

        # Explicit CPU-only policy.
        if gpu == "off" or gpu == 0:
            if cpu_estimate.feasible:
                return cpu_estimate

            raise NoFeasibleConfigurationError(cpu_estimate)

        # Explicit GPU policies must not silently fall back.
        if gpu != "auto":
            if not budget.gpu_allowed and not gpu_overcommit_available:
                raise RuntimeError(
                    f"GPU policy '{gpu}' requested, "
                    "but GPU offloading is unavailable."
                )

            if not block_count or not total_layers:
                raise RuntimeError(
                    "Cannot satisfy the requested GPU policy: "
                    "transformer layer count is unavailable."
                )

            if gpu == "max":
                target_layers = total_layers
            else:
                target_layers = max(1, int(total_layers * gpu))

            estimate = self.estimator.estimate(
                metadata,
                budget,
                gpu_layers=target_layers,
                allow_gpu_overcommit=allow_gpu_overcommit,
                kv_cache_placement=kv_cache_placement,
            )

            if not estimate.feasible:
                if (
                    not estimate.kv_cache_estimated
                    or not estimate.recurrent_state_estimated
                ):
                    raise RuntimeError(
                        "Requested GPU configuration cannot be selected "
                        "safely because KV/recurrent cache memory is unavailable."
                    )
                reasons = self._resource_limit_reasons(estimate, budget)
                reason_text = "; ".join(reasons) or "the estimator could not establish a safe fit"
                raise RuntimeError(
                    f"Requested GPU configuration "
                    f"({target_layers}/{total_layers} layers) "
                    "is not feasible under the current resource budget: "
                    f"{reason_text}."
                )

            return estimate

        # Automatic policy: search from maximum GPU offload downwards.
        if not block_count or (
            not budget.gpu_allowed and not gpu_overcommit_available
        ):
            if cpu_estimate.feasible:
                cpu_estimate.warnings.append(
                    "GPU offloading unavailable or transformer "
                    "block count unavailable; selected CPU-only."
                )
                return cpu_estimate

            raise NoFeasibleConfigurationError(cpu_estimate)

        gpu_estimation_errors = []
        highest_gpu_rejection = None
        for gpu_layers in range(total_layers, 0, -1):
            try:
                estimate = self.estimator.estimate(
                    metadata,
                    budget,
                    gpu_layers=gpu_layers,
                    allow_gpu_overcommit=allow_gpu_overcommit,
                    kv_cache_placement=kv_cache_placement,
                )
            except (TypeError, ValueError) as exc:
                gpu_estimation_errors.append(str(exc))
                continue

            if estimate.feasible:
                if highest_gpu_rejection is not None:
                    reasons = self._resource_limit_reasons(
                        highest_gpu_rejection, budget
                    )
                    if reasons:
                        estimate.warnings.append(
                            "Higher GPU offload was rejected: "
                            + "; ".join(reasons) + "."
                        )
                return estimate
            if highest_gpu_rejection is None:
                highest_gpu_rejection = estimate

        if cpu_estimate.feasible:
            if gpu_estimation_errors:
                cpu_estimate.warnings.append(
                    "GPU-layer placement could not be estimated safely; "
                    "selected CPU-only operation."
                )
                cpu_estimate.warnings.append(
                    f"GPU estimate detail: {gpu_estimation_errors[0]}"
                )
            else:
                cpu_estimate.warnings.append(
                    "No GPU configuration was feasible; "
                    "selected CPU-only operation."
                )
                if highest_gpu_rejection is not None:
                    reasons = self._resource_limit_reasons(
                        highest_gpu_rejection, budget
                    )
                    if reasons:
                        cpu_estimate.warnings.append(
                            "Highest GPU placement rejected: "
                            + "; ".join(reasons) + "."
                        )
            return cpu_estimate

        raise NoFeasibleConfigurationError(cpu_estimate)