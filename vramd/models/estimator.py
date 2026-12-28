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
    estimated_auxiliary_ram_mb: float
    estimated_auxiliary_vram_mb: float
    estimated_recurrent_ram_mb: float
    estimated_recurrent_vram_mb: float
    kv_cache_estimated: bool
    recurrent_state_estimated: bool
    available_ram_mb: float
    available_vram_mb: float
    feasible: bool
    warnings: list[str]
    kv_cache_placement: str = "gpu"
    llama_cpp: dict | None = None


class ModelMemoryEstimator:
    """Estimate model weights, attention KV and supported recurrent state."""

    SAFETY_MARGIN = 1.15
    MAX_BLOCK_COUNT = 4096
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
    UNSUPPORTED_HYBRID_ARCHITECTURES = frozenset({
        "jamba",
        "falcon-h1",
        "plamo2",
        "granitehybrid",
        "lfm2",
        "lfm2moe",
        "zaya1",
        "nemotron_h",
        "nemotron_h_moe",
        "metis16",
        "qwen3next",
        "kimi-linear",
        "bailingmoe3",
        "kimi-k3",
        "kimi-k31",
        "raon1",
        "glm5-next",
        "clover_moe",
        "qwen4exp",
        "deepseek4",
        "deepseek41",
        "minimax-01",
        "zonos3",
        "inkling2",
        "inkling2_loop",
    })

    def __init__(
        self,
        context_size: int = 2048,
        parallel_requests: int = 1,
        safety_margin: float = SAFETY_MARGIN,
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
        if (
            isinstance(safety_margin, bool)
            or not isinstance(safety_margin, (int, float))
            or not math.isfinite(safety_margin)
            or safety_margin < 1.0
        ):
            raise ValueError(
                "safety_margin must be a finite number greater than or equal to 1.0."
            )
        self.context_size = context_size
        self.parallel_requests = parallel_requests
        self.safety_margin = float(safety_margin)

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

    @staticmethod
    def _is_finite_number(value) -> bool:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return False
        try:
            return math.isfinite(value)
        except OverflowError:
            # Very large Python integers cannot be converted to float by
            # math.isfinite; treat malformed byte counts as invalid.
            return False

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
    def _get_layer_cache_layout(
        cls,
        metadata: dict,
        block_count: int,
    ) -> tuple[list[int], list[int]] | None:
        """Return (attention-KV layer indices, recurrent layer indices)."""
        architecture = metadata.get("architecture")
        model_metadata = metadata.get("metadata", {})
        if not architecture or not isinstance(model_metadata, dict):
            return None

        prefix = f"{architecture}."
        if architecture in cls.UNSUPPORTED_HYBRID_ARCHITECTURES:
            # llama.cpp identifies these architectures as hybrid. Until their
            # recurrent/state cache layouts have dedicated estimators, do not
            # treat them as ordinary attention-only models.
            return None

        unsupported_prefixes = (
            prefix + "attention.indexer.",
            prefix + "kda.",
            prefix + "wkv.",
            prefix + "posnet.",
            prefix + "convnext.",
        )
        if any(
            key.startswith(unsupported)
            for key in model_metadata
            for unsupported in unsupported_prefixes
        ):
            # DSA/indexer, KDA, WKV and auxiliary encoder/cache layouts need
            # architecture-specific allocation models.
            return None

        raw_nextn = model_metadata.get(prefix + "nextn_predict_layers", 0)
        if raw_nextn is None or (
            isinstance(raw_nextn, int)
            and not isinstance(raw_nextn, bool)
            and raw_nextn == 0
        ):
            nextn_layers = 0
        else:
            nextn_layers = cls._positive_int(raw_nextn)
            if nextn_layers is None:
                return None
        if nextn_layers > block_count:
            return None
        if nextn_layers > 0 and architecture not in ("qwen35", "qwen35moe"):
            # Main-context cache filters for other MTP architectures need
            # architecture-specific handling before they can be estimated.
            return None

        trunk_layers = block_count - nextn_layers
        recurrent_key = prefix + "attention.recurrent_layers"
        has_ssm_metadata = any(
            key.startswith(prefix + "ssm.")
            for key in model_metadata
        )

        def decode_recurrent_mask(raw) -> list[bool] | None:
            if not isinstance(raw, (list, tuple)) or len(raw) != block_count:
                return None
            result = []
            for value in raw:
                if isinstance(value, bool):
                    result.append(value)
                elif isinstance(value, int) and value in (0, 1):
                    result.append(bool(value))
                else:
                    return None
            return result

        recurrent_mask = None
        if architecture == "lfm3":
            raw_kv_heads = model_metadata.get(
                prefix + "attention.head_count_kv"
            )
            if not isinstance(raw_kv_heads, (list, tuple)) or len(raw_kv_heads) != block_count:
                return None
            if any(
                isinstance(value, bool)
                or not isinstance(value, int)
                or value < 0
                for value in raw_kv_heads
            ) or not any(value > 0 for value in raw_kv_heads) or not any(
                value == 0 for value in raw_kv_heads
            ):
                return None
            raw_swa_pattern = model_metadata.get(
                prefix + "attention.sliding_window_pattern"
            )
            sliding_window = cls._positive_int(
                model_metadata.get(prefix + "attention.sliding_window")
            )
            if (
                not isinstance(raw_swa_pattern, (list, tuple))
                or len(raw_swa_pattern) != block_count
                or any(type(value) is not bool for value in raw_swa_pattern)
                or not any(raw_swa_pattern)
                or sliding_window is None
            ):
                return None
            recurrent_mask = [value == 0 for value in raw_kv_heads]
        elif recurrent_key in model_metadata:
            recurrent_mask = decode_recurrent_mask(
                model_metadata[recurrent_key]
            )
            if recurrent_mask is None:
                return None
        elif architecture in ("qwen35", "qwen35moe"):
            raw_interval = model_metadata.get(
                prefix + "full_attention_interval",
                4,
            )
            interval = cls._positive_int(raw_interval)
            if interval is None:
                return None
            recurrent_mask = [
                index < trunk_layers and (index + 1) % interval != 0
                for index in range(block_count)
            ]
        elif has_ssm_metadata or prefix + "full_attention_interval" in model_metadata:
            # Other recurrent layouts need their own state/cache model.
            return None
        else:
            recurrent_mask = [False] * block_count

        # nextn_predict_layers are auxiliary prediction blocks, not part of
        # the main recurrent/attention cache model. A recurrent flag in that
        # tail would require a separate MTP state estimator; fail closed.
        if any(recurrent_mask[trunk_layers:]):
            return None

        recurrent_layers = [
            index
            for index in range(trunk_layers)
            if recurrent_mask[index]
        ]
        if recurrent_layers and architecture not in ("qwen35", "qwen35moe", "lfm3"):
            return None
        if recurrent_layers and architecture in ("qwen35", "qwen35moe") and not has_ssm_metadata:
            return None

        attention_layers = [
            index
            for index in range(trunk_layers)
            if not recurrent_mask[index]
        ]
        return attention_layers, recurrent_layers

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

        kv_head_key = prefix + "attention.head_count_kv"
        if kv_head_key in model_metadata:
            raw_kv_head_count = model_metadata[kv_head_key]
            if architecture == "lfm3" and isinstance(raw_kv_head_count, (list, tuple)):
                if not raw_kv_head_count or any(
                    isinstance(value, bool)
                    or not isinstance(value, int)
                    or value < 0
                    or value > head_count
                    for value in raw_kv_head_count
                ):
                    return None
                kv_head_count = max(raw_kv_head_count)
                if kv_head_count <= 0:
                    return None
            else:
                kv_head_count = cls._positive_int(raw_kv_head_count)
                if kv_head_count is None:
                    return None
        else:
            kv_head_count = head_count
        if kv_head_count > head_count:
            return None

        key_lengths = []
        value_lengths = []
        for key in (
            "attention.key_length",
            "attention.key_length_swa",
        ):
            metadata_key = prefix + key
            if metadata_key in model_metadata:
                value = cls._positive_int(model_metadata[metadata_key])
                if value is None:
                    return None
                key_lengths.append(value)

        for key in (
            "attention.value_length",
            "attention.value_length_swa",
        ):
            metadata_key = prefix + key
            if metadata_key in model_metadata:
                value = cls._positive_int(model_metadata[metadata_key])
                if value is None:
                    return None
                value_lengths.append(value)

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
        kv_cache_placement: str = "gpu",
    ) -> tuple[int, int] | None:
        dimensions = self._get_kv_dimensions(metadata)
        layout = self._get_layer_cache_layout(metadata, block_count)
        if (
            dimensions is None
            or layout is None
            or block_count <= 0
            or self.effective_context_size <= 0
        ):
            return None

        attention_layers, _ = layout
        key_width, value_width = dimensions
        bytes_per_token_per_layer = (
            key_width * self.KV_CACHE_TYPE_K_BYTES
            + value_width * self.KV_CACHE_TYPE_V_BYTES
        )
        total_bytes = (
            bytes_per_token_per_layer
            * self.effective_context_size
            * len(attention_layers)
        )

        # -ngl includes the output layer; transformer blocks are offloaded
        # from the end of n_layer_all toward the beginning.
        gpu_block_count = min(block_count, max(0, gpu_layers - 1))
        first_gpu_block = block_count - gpu_block_count
        gpu_attention_count = sum(
            index >= first_gpu_block for index in attention_layers
        )
        gpu_bytes = (
            bytes_per_token_per_layer
            * self.effective_context_size
            * gpu_attention_count
        )
        if kv_cache_placement == "ram":
            gpu_bytes = 0
        return total_bytes - gpu_bytes, gpu_bytes

    def _estimate_recurrent_state(
        self,
        metadata: dict,
        block_count: int,
        gpu_layers: int,
    ) -> tuple[int, int] | None:
        layout = self._get_layer_cache_layout(metadata, block_count)
        if layout is None:
            return None

        _, recurrent_layers = layout
        if not recurrent_layers:
            return 0, 0

        architecture = metadata.get("architecture")
        model_metadata = metadata.get("metadata", {})
        prefix = f"{architecture}."
        if architecture == "lfm3":
            embedding_length = self._positive_int(
                model_metadata.get(prefix + "embedding_length")
            )
            cache_length = self._positive_int(
                model_metadata.get(prefix + "shortconv.l_cache")
            )
            if embedding_length is None or cache_length is None or cache_length <= 1:
                return None
            # llama.cpp's LFM3 recurrent cache stores the previous
            # (l_cache - 1) hidden vectors as F32 short-convolution state.
            bytes_per_layer = (
                embedding_length
                * (cache_length - 1)
                * 4
                * self.parallel_requests
            )
            gpu_block_count = min(block_count, max(0, gpu_layers - 1))
            first_gpu_block = block_count - gpu_block_count
            gpu_recurrent_count = sum(
                index >= first_gpu_block for index in recurrent_layers
            )
            total_bytes = bytes_per_layer * len(recurrent_layers)
            gpu_bytes = bytes_per_layer * gpu_recurrent_count
            return total_bytes - gpu_bytes, gpu_bytes

        d_conv = self._positive_int(
            model_metadata.get(prefix + "ssm.conv_kernel")
        )
        d_inner = self._positive_int(
            model_metadata.get(prefix + "ssm.inner_size")
        )
        d_state = self._positive_int(
            model_metadata.get(prefix + "ssm.state_size")
        )
        n_group = self._positive_int(
            model_metadata.get(prefix + "ssm.group_count")
        )
        if None in (d_conv, d_inner, d_state, n_group):
            return None

        # llama.cpp's Qwen3.5 GDN recurrent cache uses F32 R and S tensors.
        n_embd_r = (d_conv - 1) * (d_inner + 2 * n_group * d_state)
        n_embd_s = d_state * d_inner
        bytes_per_layer = (
            (n_embd_r + n_embd_s)
            * 4
            * self.parallel_requests
        )

        gpu_block_count = min(block_count, max(0, gpu_layers - 1))
        first_gpu_block = block_count - gpu_block_count
        gpu_recurrent_count = sum(
            index >= first_gpu_block for index in recurrent_layers
        )
        total_bytes = bytes_per_layer * len(recurrent_layers)
        gpu_bytes = bytes_per_layer * gpu_recurrent_count
        return total_bytes - gpu_bytes, gpu_bytes

    def estimate(
        self,
        metadata: dict,
        budget: ResourceBudget,
        gpu_layers: int = 0,
        *,
        allow_gpu_overcommit: bool = False,
        kv_cache_placement: str = "gpu",
    ) -> ModelMemoryEstimate:
        if isinstance(gpu_layers, bool) or not isinstance(gpu_layers, int):
            raise TypeError("gpu_layers must be an integer.")
        if not isinstance(allow_gpu_overcommit, bool):
            raise TypeError("allow_gpu_overcommit must be a boolean.")
        if (
            not isinstance(kv_cache_placement, str)
            or kv_cache_placement not in {"gpu", "ram"}
        ):
            raise ValueError("kv_cache_placement must be 'gpu' or 'ram'.")

        if not isinstance(metadata, dict):
            raise ValueError("Model metadata must be a dictionary.")

        warnings = []
        auxiliary_weight_bytes = metadata.get("auxiliary_weight_bytes", 0)
        if (
            not self._is_finite_number(auxiliary_weight_bytes)
            or auxiliary_weight_bytes < 0
            or (
                isinstance(auxiliary_weight_bytes, float)
                and not auxiliary_weight_bytes.is_integer()
            )
        ):
            raise ValueError("Invalid auxiliary_weight_bytes for estimation.")
        auxiliary_weight_bytes = int(auxiliary_weight_bytes)

        tensor_bytes = metadata.get("tensor_bytes")
        if (
            not self._is_finite_number(tensor_bytes)
            or tensor_bytes <= 0
            or (
                isinstance(tensor_bytes, float)
                and not tensor_bytes.is_integer()
            )
        ):
            raise ValueError("Valid tensor_bytes are required for estimation.")

        block_count = self._get_layer_count(metadata)
        if block_count > self.MAX_BLOCK_COUNT:
            raise ValueError(
                "Transformer block count exceeds the estimator safety limit."
            )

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
                    not self._is_finite_number(raw_size_bytes)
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
                if (
                    name.startswith("token_embd_norm.")
                    and metadata.get("architecture") in ("jina-bert-v2", "jina-bert-v3")
                ):
                    # Jina BERT uses token_embd_norm as a repeating tensor
                    # on block 0, not as the output norm.
                    layer_bytes[0] = layer_bytes.get(0, 0) + size_bytes
                    continue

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
            kv_cache_placement=kv_cache_placement,
        )
        kv_cache_estimated = kv_estimate is not None
        if kv_estimate is None:
            kv_ram_bytes = 0
            kv_gpu_bytes = 0
            warnings.append(
                "KV-cache dimensions or layer layout could not be derived "
                "safely from GGUF metadata; this configuration is infeasible."
            )
        else:
            kv_ram_bytes, kv_gpu_bytes = kv_estimate
            warnings.append(
                "KV-cache estimate uses the model's attention-layer layout "
                "and the maximum regular/sliding-window dimensions."
            )

        recurrent_estimate = self._estimate_recurrent_state(
            metadata=metadata,
            block_count=block_count,
            gpu_layers=gpu_layers,
        )
        recurrent_state_estimated = recurrent_estimate is not None
        if recurrent_estimate is None:
            recurrent_ram_bytes = 0
            recurrent_gpu_bytes = 0
            warnings.append(
                "Recurrent-state memory could not be derived safely; "
                "this configuration is marked infeasible."
            )
        else:
            recurrent_ram_bytes, recurrent_gpu_bytes = recurrent_estimate
            if recurrent_ram_bytes or recurrent_gpu_bytes:
                if metadata.get("architecture") == "lfm3":
                    warnings.append(
                        "LFM3 short-convolution state is included using F32 "
                        "cache rows and the configured parallel slot count."
                    )
                else:
                    warnings.append(
                        "Qwen3.5 recurrent-state memory is included using F32 "
                        "R/S tensors and the configured parallel slot count."
                    )

        # Auxiliary GGUF weights (currently mmproj) are placed with the
        # main model: GPU when GPU layers are requested, CPU otherwise.
        # The file size is a conservative upper bound including GGUF metadata.
        auxiliary_ram_bytes = 0
        auxiliary_vram_bytes = 0
        if auxiliary_weight_bytes:
            if gpu_layers > 0:
                auxiliary_vram_bytes = auxiliary_weight_bytes
                gpu_bytes += auxiliary_weight_bytes
                warnings.append(
                    "Auxiliary GGUF file-size headroom is included separately "
                    "in the VRAM estimate; this is not measured MTMD runtime usage."
                )
            else:
                auxiliary_ram_bytes = auxiliary_weight_bytes
                warnings.append(
                    "Auxiliary GGUF file-size headroom is included separately "
                    "in the RAM estimate; this is not measured MTMD runtime usage."
                )

        ram_weight_bytes = max(0, total_tensor_bytes - gpu_weight_bytes)
        if gpu_layers == 0:
            ram_weight_bytes += auxiliary_weight_bytes
        estimated_ram_mb = (
            (
                ram_weight_bytes
                + kv_ram_bytes
                + recurrent_ram_bytes
            )
            * self.safety_margin
            / (1024 ** 2)
        )
        estimated_vram_mb = (
            (
                gpu_bytes
                + kv_gpu_bytes
                + recurrent_gpu_bytes
            )
            * self.safety_margin
            / (1024 ** 2)
        )
        estimated_kv_ram_mb = (
            kv_ram_bytes * self.safety_margin / (1024 ** 2)
        )
        estimated_kv_vram_mb = (
            kv_gpu_bytes * self.safety_margin / (1024 ** 2)
        )
        estimated_auxiliary_ram_mb = (
            auxiliary_ram_bytes * self.safety_margin / (1024 ** 2)
        )
        estimated_auxiliary_vram_mb = (
            auxiliary_vram_bytes * self.safety_margin / (1024 ** 2)
        )
        estimated_recurrent_ram_mb = (
            recurrent_ram_bytes * self.safety_margin / (1024 ** 2)
        )
        estimated_recurrent_vram_mb = (
            recurrent_gpu_bytes * self.safety_margin / (1024 ** 2)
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

        gpu_over_budget = (
            gpu_layers > 0
            and (
                not budget.gpu_allowed
                or estimated_vram_mb > budget.allocatable_vram_mb
            )
        )
        gpu_overcommit_available = (
            allow_gpu_overcommit and budget.total_vram_mb > 0
        )
        feasible = (
            kv_cache_estimated
            and recurrent_state_estimated
            and estimated_ram_mb <= budget.allocatable_ram_mb
            and (
                gpu_layers == 0
                or (
                    (budget.gpu_allowed or gpu_overcommit_available)
                    and (
                        allow_gpu_overcommit
                        or estimated_vram_mb <= budget.allocatable_vram_mb
                    )
                )
            )
        )

        if estimated_ram_mb > budget.allocatable_ram_mb:
            warnings.append("Insufficient safe RAM budget.")
        if gpu_over_budget:
            if gpu_overcommit_available:
                warnings.append(
                    "GPU budget overcommit is enabled: the model estimate "
                    f"({estimated_vram_mb:.2f} MiB) exceeds the effective "
                    f"VRAM budget ({budget.allocatable_vram_mb:.2f} MiB). "
                    "The GPU allocator is the final limit; loading or inference "
                    "may fail if physical free VRAM is insufficient."
                )
            else:
                warnings.append("Insufficient safe VRAM budget.")

        return ModelMemoryEstimate(
            mode=mode,
            kv_cache_placement=kv_cache_placement,
            gpu_layers=gpu_layers,
            total_layers=total_layers,
            context_size=self.context_size,
            effective_context_size=self.effective_context_size,
            parallel_requests=self.parallel_requests,
            estimated_ram_mb=round(estimated_ram_mb, 2),
            estimated_vram_mb=round(estimated_vram_mb, 2),
            estimated_kv_ram_mb=round(estimated_kv_ram_mb, 2),
            estimated_kv_vram_mb=round(estimated_kv_vram_mb, 2),
            estimated_auxiliary_ram_mb=round(estimated_auxiliary_ram_mb, 2),
            estimated_auxiliary_vram_mb=round(estimated_auxiliary_vram_mb, 2),
            kv_cache_estimated=kv_cache_estimated,
            recurrent_state_estimated=recurrent_state_estimated,
            estimated_recurrent_ram_mb=round(estimated_recurrent_ram_mb, 2),
            estimated_recurrent_vram_mb=round(estimated_recurrent_vram_mb, 2),
            available_ram_mb=budget.allocatable_ram_mb,
            available_vram_mb=budget.allocatable_vram_mb,
            feasible=feasible,
            warnings=warnings,
        )

    @staticmethod
    def to_dict(estimate: ModelMemoryEstimate) -> dict:
        result = asdict(estimate)
        if result.get("llama_cpp") is None:
            result.pop("llama_cpp", None)
        return result
