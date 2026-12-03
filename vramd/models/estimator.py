import math
import re
from dataclasses import asdict, dataclass

from vramd.core.budget import ResourceBudget


@dataclass
class ModelMemoryEstimate:
    mode: str
    gpu_layers: int
    total_layers: int
    context_size: int
    effective_context_size: int
    parallel_requests: int
    estimated_ram_mb: float
    estimated_vram_mb: float
    estimated_kv_ram_mb: float
    estimated_kv_vram_mb: float
    kv_cache_estimated: bool
    available_ram_mb: float
    available_vram_mb: float
    feasible: bool
    warnings: list[str]


class ModelMemoryEstimator:
    """Estimate model weights and KV-cache placement without allocating."""

    SAFETY_MARGIN = 1.15
    KV_CACHE_TYPE_K_BYTES = 2  # llama.cpp backend is explicitly configured F16.
    KV_CACHE_TYPE_V_BYTES = 2

    LAYER_PATTERN = re.compile(r"(?:^|\.)blk\.(\d+)(?:\.|$)")
    OUTPUT_LAYER_PREFIXES = (
        "output_norm.",
        "output_res_query.",
        "cls.",
        "cls_out.",
        "cls_norm.",
        "token_embd_norm.",
    )

    def __init__(
        self,
        context_size: int = 2048,
        parallel_requests: int = 1,
    ):
        for name, value in (
            ("context_size", context_size),
            ("parallel_requests", parallel_requests),
        ):
            if (
                isinstance(value, bool)
                or not isinstance(value, int)
                or value <= 0
            ):
                raise ValueError(f"{name} must be a positive integer.")
        self.context_size = context_size
        self.parallel_requests = parallel_requests

        # llama.cpp pads n_ctx to 256, then (with non-unified KV) pads
        # each sequence's n_ctx_seq to 256 and rounds total n_ctx upward.
        padded_total = ((context_size + 255) // 256) * 256
        per_sequence = padded_total // parallel_requests
        padded_per_sequence = (
            ((per_sequence + 255) // 256) * 256
            if per_sequence > 0
            else 0
        )
        self.effective_context_size = (
            padded_per_sequence * parallel_requests
        )

    @staticmethod
    def _positive_int(value) -> int | None:
        if isinstance(value, bool):
            return None
        if isinstance(value, float) and (
            not math.isfinite(value) or not value.is_integer()
        ):
            return None
        try:
            result = int(value)
        except (TypeError, ValueError, OverflowError):
            return None
        return result if result > 0 else None

    @classmethod
    def _get_layer_count(cls, metadata: dict) -> int:
        architecture = metadata.get("architecture")
        model_metadata = metadata.get("metadata", {})

        if not architecture or not isinstance(model_metadata, dict):
            return 0

        value = cls._positive_int(
            model_metadata.get(f"{architecture}.block_count")
        )
        return value or 0

    @classmethod
    def _get_kv_dimensions(cls, metadata: dict) -> tuple[int, int] | None:
        """Return K/V embedding widths per transformer layer.

        Missing KV-head metadata falls back to the full attention-head count,
        which is an upper bound for standard grouped-query attention.
        """
        architecture = metadata.get("architecture")
        model_metadata = metadata.get("metadata", {})
        if not architecture or not isinstance(model_metadata, dict):
            return None

        prefix = f"{architecture}."

        # MLA stores a compressed latent KV representation; the standard
        # per-head K/V formula below does not model that allocation safely.
        if (
            prefix + "attention.kv_lora_rank" in model_metadata
            or prefix + "attention.q_lora_rank" in model_metadata
            or prefix + "attention.key_length_mla" in model_metadata
            or prefix + "attention.value_length_mla" in model_metadata
            or prefix + "attention.key_length_mla_swa" in model_metadata
            or prefix + "attention.value_length_mla_swa" in model_metadata
        ):
            return None

        head_count = cls._positive_int(
            model_metadata.get(prefix + "attention.head_count")
        )
        embedding_length = cls._positive_int(
            model_metadata.get(prefix + "embedding_length")
        )
        if head_count is None or embedding_length is None:
            return None

        kv_head_count = cls._positive_int(
            model_metadata.get(prefix + "attention.head_count_kv")
        ) or head_count
        if kv_head_count > head_count:
            return None

        key_lengths = [
            cls._positive_int(model_metadata.get(prefix + key))
            for key in (
                "attention.key_length",
                "attention.key_length_swa",
            )
        ]
        value_lengths = [
            cls._positive_int(model_metadata.get(prefix + key))
            for key in (
                "attention.value_length",
                "attention.value_length_swa",
            )
        ]
        key_lengths = [value for value in key_lengths if value is not None]
        value_lengths = [value for value in value_lengths if value is not None]

        if not key_lengths or not value_lengths:
            default_head_length, remainder = divmod(
                embedding_length,
                head_count,
            )
            if remainder:
                return None
            key_lengths.append(default_head_length)
            value_lengths.append(default_head_length)

        # Full-attention and sliding-window layers may have different head
        # dimensions. Use the maximum metadata dimension for a safe bound.
        key_length = max(key_lengths)
        value_length = max(value_lengths)

        return kv_head_count * key_length, kv_head_count * value_length

    def _estimate_kv_cache(
        self,
        metadata: dict,
        block_count: int,
        gpu_layers: int,
    ) -> tuple[int, int] | None:
        dimensions = self._get_kv_dimensions(metadata)
        if (
            dimensions is None
            or block_count <= 0
            or self.effective_context_size <= 0
        ):
            return None

        key_width, value_width = dimensions
        bytes_per_token_per_layer = (
            key_width * self.KV_CACHE_TYPE_K_BYTES
            + value_width * self.KV_CACHE_TYPE_V_BYTES
        )
        total_bytes = (
            bytes_per_token_per_layer
            * self.effective_context_size
            * block_count
        )

        # llama.cpp's -ngl count includes the output layer, which has no KV.
        gpu_block_count = min(block_count, max(0, gpu_layers - 1))
        gpu_bytes = (
            bytes_per_token_per_layer
            * self.effective_context_size
            * gpu_block_count
        )
        return total_bytes - gpu_bytes, gpu_bytes

    def estimate(
        self,
        metadata: dict,
        budget: ResourceBudget,
        gpu_layers: int = 0,
    ) -> ModelMemoryEstimate:
        if isinstance(gpu_layers, bool) or not isinstance(gpu_layers, int):
            raise TypeError("gpu_layers must be an integer.")

        warnings = []
        tensor_bytes = metadata.get("tensor_bytes")
        if (
            isinstance(tensor_bytes, bool)
            or not isinstance(tensor_bytes, (int, float))
            or not math.isfinite(tensor_bytes)
            or tensor_bytes <= 0
            or (
                isinstance(tensor_bytes, float)
                and not tensor_bytes.is_integer()
            )
        ):
            raise ValueError("Valid tensor_bytes are required for estimation.")

        block_count = self._get_layer_count(metadata)
        if block_count < 0:
            raise ValueError("Invalid transformer block count.")

        # llama.cpp counts the output layer in -ngl.
        total_layers = block_count + 1
        if gpu_layers < 0:
            raise ValueError("gpu_layers cannot be negative.")
        if gpu_layers > total_layers:
            raise ValueError(
                f"Requested {gpu_layers} GPU layers, but llama.cpp supports "
                f"at most {total_layers} offload layers for this model."
            )

        gpu_bytes = 0
        gpu_weight_bytes = 0
        total_tensor_bytes = int(tensor_bytes)

        if gpu_layers > 0:
            tensors = metadata.get("tensors")
            if not isinstance(tensors, list) or not tensors:
                raise ValueError(
                    "Full tensor metadata is required for GPU-layer estimation."
                )

            output_weight_bytes = 0
            output_aux_bytes = 0
            token_embedding_bytes = 0
            unknown_non_layer_bytes = 0
            layer_bytes = {}
            inspected_tensor_bytes = 0

            for tensor in tensors:
                try:
                    name = str(tensor["name"])
                    raw_size_bytes = tensor["size_bytes"]
                except (KeyError, TypeError, ValueError):
                    raise ValueError("Invalid tensor metadata encountered.")

                if (
                    isinstance(raw_size_bytes, bool)
                    or not isinstance(raw_size_bytes, (int, float))
                    or not math.isfinite(raw_size_bytes)
                    or raw_size_bytes < 0
                    or (
                        isinstance(raw_size_bytes, float)
                        and not raw_size_bytes.is_integer()
                    )
                ):
                    raise ValueError(f"Invalid tensor size: {name}")

                size_bytes = int(raw_size_bytes)
                if size_bytes < 0:
                    raise ValueError(f"Invalid tensor size: {name}")

                inspected_tensor_bytes += size_bytes
                if name.startswith("output."):
                    output_weight_bytes += size_bytes
                    continue

                if name.startswith(self.OUTPUT_LAYER_PREFIXES):
                    output_aux_bytes += size_bytes
                    continue

                if name.startswith("token_embd."):
                    token_embedding_bytes += size_bytes
                    continue

                match = self.LAYER_PATTERN.search(name)
                if match:
                    layer_index = int(match.group(1))
                    if layer_index >= block_count:
                        raise ValueError(
                            f"Tensor {name} references an invalid transformer block."
                        )
                    layer_bytes[layer_index] = (
                        layer_bytes.get(layer_index, 0) + size_bytes
                    )
                else:
                    unknown_non_layer_bytes += size_bytes

            if inspected_tensor_bytes <= 0:
                raise ValueError("No measurable tensor data found.")

            if inspected_tensor_bytes != total_tensor_bytes:
                warnings.append(
                    "Tensor byte total differs from aggregate metadata. "
                    "Using the inspected tensor total."
                )
                total_tensor_bytes = inspected_tensor_bytes

            tied_output_duplicate = output_weight_bytes <= 0
            if tied_output_duplicate and token_embedding_bytes <= 0:
                raise ValueError(
                    "Neither output.weight nor token-embedding tensors "
                    "could be identified. GPU estimation cannot safely proceed."
                )

            # Output norm and other recognized output tensors are placed with
            # the output layer by llama.cpp.
            gpu_weight_bytes = output_weight_bytes + output_aux_bytes
            gpu_bytes = gpu_weight_bytes
            if tied_output_duplicate:
                # llama.cpp duplicates token_embd as output when output.weight
                # is absent; the input embedding remains on the CPU.
                gpu_bytes += token_embedding_bytes
                warnings.append(
                    "No output.weight tensor was found; estimating the "
                    "llama.cpp tied token-embedding output duplicate on the "
                    "GPU while retaining the input embedding in RAM."
                )

            # Unknown non-layer tensors may be assigned to an output or
            # device-specific buffer. Count them in both RAM and VRAM rather
            # than assuming an optimistic placement.
            gpu_bytes += unknown_non_layer_bytes
            if unknown_non_layer_bytes:
                warnings.append(
                    "Unclassified non-layer tensors are conservatively counted "
                    "in both RAM and VRAM when GPU offload is requested."
                )

            selected_block_count = gpu_layers - 1
            if selected_block_count > 0:
                first_gpu_block = block_count - selected_block_count
                for block_index in range(first_gpu_block, block_count):
                    if block_index not in layer_bytes:
                        raise ValueError(
                            f"Missing tensor information for transformer block "
                            f"{block_index}."
                        )
                    gpu_bytes += layer_bytes[block_index]
                    gpu_weight_bytes += layer_bytes[block_index]

            warnings.append(
                "Known output-layer prefixes are counted on the output device; "
                "other architecture-specific placement may remain conservative."
            )

        kv_estimate = self._estimate_kv_cache(
            metadata=metadata,
            block_count=block_count,
            gpu_layers=gpu_layers,
        )
        kv_cache_estimated = kv_estimate is not None
        if kv_estimate is None:
            kv_ram_bytes = 0
            kv_gpu_bytes = 0
            warnings.append(
                "KV-cache dimensions could not be derived safely from GGUF "
                "metadata; this configuration is marked infeasible."
            )
        else:
            kv_ram_bytes, kv_gpu_bytes = kv_estimate
            warnings.append(
                "KV-cache estimate conservatively assumes every transformer "
                "block has K/V state; hybrid recurrent layers may use less."
            )

        ram_weight_bytes = max(0, total_tensor_bytes - gpu_weight_bytes)
        estimated_ram_mb = (
            (ram_weight_bytes + kv_ram_bytes)
            * self.SAFETY_MARGIN
            / (1024 ** 2)
        )
        estimated_vram_mb = (
            (gpu_bytes + kv_gpu_bytes)
            * self.SAFETY_MARGIN
            / (1024 ** 2)
        )
        estimated_kv_ram_mb = (
            kv_ram_bytes * self.SAFETY_MARGIN / (1024 ** 2)
        )
        estimated_kv_vram_mb = (
            kv_gpu_bytes * self.SAFETY_MARGIN / (1024 ** 2)
        )

        if gpu_layers == 0:
            mode = "cpu"
        elif gpu_layers == total_layers:
            mode = "gpu"
        else:
            mode = "hybrid"

        warnings.append(
            "Computation buffers, graph/workspace allocations and other "
            "inference runtime overhead are not included."
        )

        feasible = (
            kv_cache_estimated
            and estimated_ram_mb <= budget.allocatable_ram_mb
            and (
                gpu_layers == 0
                or (
                    budget.gpu_allowed
                    and estimated_vram_mb <= budget.allocatable_vram_mb
                )
            )
        )

        if estimated_ram_mb > budget.allocatable_ram_mb:
            warnings.append("Insufficient safe RAM budget.")
        if (
            gpu_layers > 0
            and (
                not budget.gpu_allowed
                or estimated_vram_mb > budget.allocatable_vram_mb
            )
        ):
            warnings.append("Insufficient safe VRAM budget.")

        return ModelMemoryEstimate(
            mode=mode,
            gpu_layers=gpu_layers,
            total_layers=total_layers,
            context_size=self.context_size,
            effective_context_size=self.effective_context_size,
            parallel_requests=self.parallel_requests,
            estimated_ram_mb=round(estimated_ram_mb, 2),
            estimated_vram_mb=round(estimated_vram_mb, 2),
            estimated_kv_ram_mb=round(estimated_kv_ram_mb, 2),
            estimated_kv_vram_mb=round(estimated_kv_vram_mb, 2),
            kv_cache_estimated=kv_cache_estimated,
            available_ram_mb=budget.allocatable_ram_mb,
            available_vram_mb=budget.allocatable_vram_mb,
            feasible=feasible,
            warnings=warnings,
        )

    @staticmethod
    def to_dict(estimate: ModelMemoryEstimate) -> dict:
        return asdict(estimate)
