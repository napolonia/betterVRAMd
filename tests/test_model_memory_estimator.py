import pytest

"""Unit tests for conservative GGUF model and KV-cache memory estimates."""

from vramd.core.budget import ResourceBudget
from vramd.models.estimator import ModelMemoryEstimator


def make_budget(ram_mb=100, vram_mb=100):
    return ResourceBudget(
        total_vram_mb=vram_mb,
        used_vram_mb=0,
        available_vram_mb=vram_mb,
        allocatable_vram_mb=vram_mb,
        total_ram_mb=ram_mb,
        available_ram_mb=ram_mb,
        allocatable_ram_mb=ram_mb,
        gpu_allowed=vram_mb > 0,
        warnings=[],
    )


def make_metadata():
    return {
        "architecture": "test",
        "tensor_bytes": 4100,
        "metadata": {
            "test.block_count": 2,
            "test.embedding_length": 512,
            "test.attention.head_count": 8,
            "test.attention.head_count_kv": 2,
            "test.attention.key_length": 64,
            "test.attention.value_length": 64,
        },
        "tensors": [
            {"name": "blk.0.attn.weight", "size_bytes": 1000},
            {"name": "blk.1.attn.weight", "size_bytes": 2000},
            {"name": "output.weight", "size_bytes": 500},
            {"name": "output_norm.weight", "size_bytes": 100},
            {"name": "token_embd.weight", "size_bytes": 500},
        ],
    }


def test_cpu_estimate_includes_full_f16_kv_cache():
    estimate = ModelMemoryEstimator(context_size=4096).estimate(
        make_metadata(),
        make_budget(),
        gpu_layers=0,
    )

    # 2 layers * 4096 tokens * (128 K + 128 V elements) * 2 bytes.
    expected_kv_mb = 4_194_304 * 1.15 / (1024 ** 2)
    expected_total_mb = (4100 + 4_194_304) * 1.15 / (1024 ** 2)

    assert estimate.kv_cache_estimated is True
    assert estimate.context_size == 4096
    assert estimate.effective_context_size == 4096
    assert estimate.estimated_kv_ram_mb == round(expected_kv_mb, 2)
    assert estimate.estimated_kv_vram_mb == 0
    assert estimate.estimated_ram_mb == round(expected_total_mb, 2)


def test_gpu_kv_cache_follows_offloaded_transformer_layers():
    estimate = ModelMemoryEstimator(context_size=4096).estimate(
        make_metadata(),
        make_budget(),
        gpu_layers=2,  # output layer + final transformer block
    )

    # One of two transformer blocks is offloaded; output layer has no KV.
    expected_kv_mb = 2_097_152 * 1.15 / (1024 ** 2)
    expected_ram_mb = (1500 + 2_097_152) * 1.15 / (1024 ** 2)
    expected_vram_mb = (2600 + 2_097_152) * 1.15 / (1024 ** 2)

    assert estimate.estimated_kv_ram_mb == round(expected_kv_mb, 2)
    assert estimate.estimated_kv_vram_mb == round(expected_kv_mb, 2)
    assert estimate.estimated_ram_mb == round(expected_ram_mb, 2)
    assert estimate.estimated_vram_mb == round(expected_vram_mb, 2)


def test_missing_kv_metadata_fails_closed():
    metadata = make_metadata()
    del metadata["metadata"]["test.attention.head_count"]

    estimate = ModelMemoryEstimator(context_size=100).estimate(
        metadata,
        make_budget(),
        gpu_layers=0,
    )

    assert estimate.kv_cache_estimated is False
    assert estimate.feasible is False
    assert any("infeasible" in warning.lower() for warning in estimate.warnings)


def test_malformed_metadata_and_oversized_byte_counts_fail_cleanly():
    import pytest

    estimator = ModelMemoryEstimator(context_size=512)

    with pytest.raises(ValueError, match="metadata must be a dictionary"):
        estimator.estimate(None, make_budget(), gpu_layers=0)

    metadata = make_metadata()
    metadata["tensor_bytes"] = 10 ** 1000
    with pytest.raises(ValueError, match="Valid tensor_bytes"):
        estimator.estimate(metadata, make_budget(), gpu_layers=0)

    metadata = make_metadata()
    metadata["tensors"][0]["size_bytes"] = 10 ** 1000
    with pytest.raises(ValueError, match="Invalid tensor size"):
        estimator.estimate(metadata, make_budget(), gpu_layers=1)


@pytest.mark.parametrize("block_count", [True, 0, -1, 1.5, "invalid"])
def test_invalid_transformer_block_counts_fail_closed(block_count):
    metadata = make_metadata()
    metadata["metadata"]["test.block_count"] = block_count

    estimate = ModelMemoryEstimator(context_size=512).estimate(
        metadata,
        make_budget(),
        gpu_layers=0,
    )

    assert estimate.kv_cache_estimated is False
    assert estimate.feasible is False


def test_extreme_transformer_block_count_is_rejected_before_layout_expansion():
    metadata = make_metadata()
    metadata["metadata"]["test.block_count"] = 10 ** 1000

    with pytest.raises(ValueError, match="safety limit"):
        ModelMemoryEstimator(context_size=512).estimate(
            metadata,
            make_budget(),
            gpu_layers=0,
        )


def test_non_mapping_gguf_metadata_fails_closed():
    metadata = make_metadata()
    metadata["metadata"] = []

    estimate = ModelMemoryEstimator(context_size=512).estimate(
        metadata,
        make_budget(),
        gpu_layers=0,
    )

    assert estimate.kv_cache_estimated is False
    assert estimate.recurrent_state_estimated is False
    assert estimate.feasible is False


def test_malformed_recurrent_layer_mask_fails_closed():
    metadata = make_metadata()
    metadata["architecture"] = "qwen35"
    metadata["metadata"] = {
        key.replace("test.", "qwen35."): value
        for key, value in metadata["metadata"].items()
    }
    metadata["metadata"]["qwen35.attention.recurrent_layers"] = [True]
    metadata["metadata"]["qwen35.ssm.conv_kernel"] = 4
    metadata["metadata"]["qwen35.ssm.inner_size"] = 128
    metadata["metadata"]["qwen35.ssm.state_size"] = 16
    metadata["metadata"]["qwen35.ssm.group_count"] = 2

    estimate = ModelMemoryEstimator(context_size=512).estimate(
        metadata,
        make_budget(),
        gpu_layers=0,
    )

    assert estimate.kv_cache_estimated is False
    assert estimate.recurrent_state_estimated is False
    assert estimate.feasible is False


def test_kv_head_count_greater_than_attention_head_count_fails_closed():
    metadata = make_metadata()
    metadata["metadata"]["test.attention.head_count_kv"] = 16

    estimate = ModelMemoryEstimator(context_size=512).estimate(
        metadata,
        make_budget(),
        gpu_layers=0,
    )

    assert estimate.kv_cache_estimated is False
    assert estimate.feasible is False


def test_gpu_estimate_rejects_missing_tensor_fields_and_out_of_range_blocks():
    metadata = make_metadata()
    del metadata["tensors"][0]["size_bytes"]

    with pytest.raises(ValueError, match="Invalid tensor metadata"):
        ModelMemoryEstimator(context_size=512).estimate(
            metadata,
            make_budget(),
            gpu_layers=1,
        )

    metadata = make_metadata()
    metadata["tensors"][0]["name"] = "blk.2.attn.weight"

    with pytest.raises(ValueError, match="invalid transformer block"):
        ModelMemoryEstimator(context_size=512).estimate(
            metadata,
            make_budget(),
            gpu_layers=1,
        )


def test_tensor_total_mismatch_uses_inspected_tensor_sum_with_warning():
    metadata = make_metadata()
    metadata["tensor_bytes"] = 9999

    estimate = ModelMemoryEstimator(context_size=512).estimate(
        metadata,
        make_budget(),
        gpu_layers=1,
    )

    assert any("differs from aggregate metadata" in warning for warning in estimate.warnings)


def test_invalid_context_size_is_rejected():
    import pytest

    with pytest.raises(ValueError, match="context_size"):
        ModelMemoryEstimator(context_size=0)


def test_kv_cache_budget_scales_with_total_context_size():
    half_context = ModelMemoryEstimator(
        context_size=2048,
    ).estimate(make_metadata(), make_budget(), gpu_layers=0)
    full_context = ModelMemoryEstimator(
        context_size=4096,
    ).estimate(make_metadata(), make_budget(), gpu_layers=0)

    assert full_context.estimated_kv_ram_mb == round(
        half_context.estimated_kv_ram_mb * 2,
        2,
    )


def test_context_padding_and_parallel_slot_partition_are_accounted_for():
    padded = ModelMemoryEstimator(context_size=4097)
    parallel = ModelMemoryEstimator(
        context_size=4096,
        parallel_requests=3,
    )

    assert padded.effective_context_size == 4352
    # llama.cpp pads each non-unified slot to 256 tokens.
    assert parallel.effective_context_size == 4608



def test_parallel_slots_account_for_per_slot_padding_and_recurrent_state():
    metadata = {
        "architecture": "qwen35",
        "tensor_bytes": 6100,
        "metadata": {
            "qwen35.block_count": 4,
            "qwen35.embedding_length": 128,
            "qwen35.attention.head_count": 4,
            "qwen35.attention.head_count_kv": 2,
            "qwen35.attention.key_length": 32,
            "qwen35.attention.value_length": 32,
            "qwen35.attention.recurrent_layers": [
                True, False, True, False,
            ],
            "qwen35.ssm.conv_kernel": 4,
            "qwen35.ssm.inner_size": 128,
            "qwen35.ssm.state_size": 16,
            "qwen35.ssm.group_count": 2,
        },
        "tensors": [
            {"name": f"blk.{index}.weight", "size_bytes": 1000}
            for index in range(4)
        ] + [
            {"name": "output.weight", "size_bytes": 500},
            {"name": "output_norm.weight", "size_bytes": 100},
            {"name": "token_embd.weight", "size_bytes": 500},
        ],
    }

    single = ModelMemoryEstimator(
        context_size=4097,
        parallel_requests=1,
    ).estimate(metadata, make_budget(), gpu_layers=0)
    parallel = ModelMemoryEstimator(
        context_size=4097,
        parallel_requests=3,
    ).estimate(metadata, make_budget(), gpu_layers=0)

    # llama.cpp rounds each sequence slot to 256 tokens. Three slots therefore
    # reserve 3 * 1536 tokens, versus 4352 tokens for one slot.
    assert single.effective_context_size == 4352
    assert parallel.effective_context_size == 4608
    assert parallel.estimated_kv_ram_mb > single.estimated_kv_ram_mb

    # Recurrent state is allocated per slot, independent of context padding.
    # Compare against the byte-level formula because the public MB values are
    # rounded to two decimals, so multiplying the single-slot display value
    # introduces a second rounding error.
    recurrent_bytes_per_layer = (
        (3 * (128 + 2 * 2 * 16) + 16 * 128) * 4
    )
    expected_recurrent_ram_mb = (
        recurrent_bytes_per_layer * 2 * 3 * 1.15 / (1024 ** 2)
    )
    assert parallel.estimated_recurrent_ram_mb == round(
        expected_recurrent_ram_mb,
        2,
    )
    assert parallel.estimated_recurrent_ram_mb > single.estimated_recurrent_ram_mb
    assert parallel.parallel_requests == 3

def test_mla_kv_layout_fails_closed():
    metadata = make_metadata()
    metadata["metadata"]["test.attention.kv_lora_rank"] = 128

    estimate = ModelMemoryEstimator(context_size=4096).estimate(
        metadata,
        make_budget(),
        gpu_layers=0,
    )

    assert estimate.kv_cache_estimated is False
    assert estimate.feasible is False


def test_tied_output_embedding_is_counted_as_gpu_duplicate():
    metadata = make_metadata()
    metadata["tensors"] = [
        tensor for tensor in metadata["tensors"]
        if not tensor["name"].startswith("output.")
    ]
    metadata["tensor_bytes"] = sum(
        tensor["size_bytes"] for tensor in metadata["tensors"]
    )

    estimate = ModelMemoryEstimator(context_size=4096).estimate(
        metadata,
        make_budget(),
        gpu_layers=2,
    )

    # The input embedding remains in RAM; llama.cpp duplicates it for output.
    expected_ram_mb = (1500 + 2_097_152) * 1.15 / (1024 ** 2)
    expected_vram_mb = (2600 + 2_097_152) * 1.15 / (1024 ** 2)

    assert estimate.estimated_ram_mb == round(expected_ram_mb, 2)
    assert estimate.estimated_vram_mb == round(expected_vram_mb, 2)
    assert any("tied token-embedding output duplicate" in warning for warning in estimate.warnings)


def test_jina_bert_token_embedding_norm_follows_first_layer_placement():
    metadata = make_metadata()
    metadata["architecture"] = "jina-bert-v2"
    metadata["metadata"] = {
        key.replace("test.", "jina-bert-v2."): value
        for key, value in metadata["metadata"].items()
    }
    # Use MB-scale synthetic weights so the two-decimal public estimate
    # can distinguish tensor placement from the KV-cache contribution.
    for tensor in metadata["tensors"]:
        tensor["size_bytes"] *= 1_000_000
    metadata["tensor_bytes"] *= 1_000_000
    metadata["tensors"].append({
        "name": "token_embd_norm.weight",
        "size_bytes": 200_000_000,
    })
    metadata["tensor_bytes"] += 200_000_000

    output_only = ModelMemoryEstimator(context_size=512).estimate(
        metadata,
        make_budget(),
        gpu_layers=1,
    )
    all_layers = ModelMemoryEstimator(context_size=512).estimate(
        metadata,
        make_budget(),
        gpu_layers=3,
    )

    # With only the output layer offloaded, block-0 norm stays in RAM.
    assert output_only.estimated_vram_mb - output_only.estimated_kv_vram_mb == round(
        600_000_000 * 1.15 / (1024 ** 2),
        2,
    )
    assert output_only.estimated_ram_mb == round(
        (3_700_000_000 + 4 * 512 * (128 + 128)) * 1.15 / (1024 ** 2),
        2,
    )

    # Once all blocks are offloaded, block-0 norm follows its block.
    assert all_layers.estimated_vram_mb - all_layers.estimated_kv_vram_mb == round(
        (600_000_000 + 1000_000_000 + 2000_000_000 + 200_000_000)
        * 1.15 / (1024 ** 2),
        2,
    )


def test_output_norm_is_assigned_to_gpu_output_layer():
    estimate = ModelMemoryEstimator(context_size=4096).estimate(
        make_metadata(),
        make_budget(),
        gpu_layers=1,
    )

    # The output head and output_norm are on the output device; no transformer
    # block is offloaded at -ngl 1.
    expected_vram_mb = 600 * 1.15 / (1024 ** 2)
    expected_ram_mb = (4100 - 600 + 4_194_304) * 1.15 / (1024 ** 2)

    assert estimate.estimated_vram_mb == round(expected_vram_mb, 2)
    assert estimate.estimated_ram_mb == round(expected_ram_mb, 2)


def test_unknown_non_layer_tensor_is_counted_in_ram_and_vram():
    metadata = make_metadata()
    unknown_bytes = 2_000_000
    metadata["tensors"].append({
        "name": "custom.extra.weight",
        "size_bytes": unknown_bytes,
    })
    metadata["tensor_bytes"] += unknown_bytes

    estimate = ModelMemoryEstimator(context_size=4096).estimate(
        metadata,
        make_budget(),
        gpu_layers=1,
    )

    expected_vram_mb = (600 + unknown_bytes) * 1.15 / (1024 ** 2)
    expected_ram_mb = (
        4100 + unknown_bytes - 600 + 4_194_304
    ) * 1.15 / (1024 ** 2)

    assert estimate.estimated_vram_mb == round(expected_vram_mb, 2)
    assert estimate.estimated_ram_mb == round(expected_ram_mb, 2)
    assert any("Unclassified non-layer tensors" in warning for warning in estimate.warnings)


def test_kv_estimate_uses_larger_sliding_window_head_dimensions():
    metadata = make_metadata()
    metadata["metadata"]["test.attention.key_length_swa"] = 128
    metadata["metadata"]["test.attention.value_length_swa"] = 128

    estimate = ModelMemoryEstimator(context_size=4096).estimate(
        metadata,
        make_budget(),
        gpu_layers=0,
    )

    # The SWA dimensions are twice the regular dimensions, so the safe
    # estimate uses twice the regular full-context KV cache.
    expected_kv_mb = 8_388_608 * 1.15 / (1024 ** 2)
    assert estimate.estimated_kv_ram_mb == round(expected_kv_mb, 2)


def test_qwen35_hybrid_kv_and_recurrent_state_are_split_by_layer():
    metadata = {
        "architecture": "qwen35",
        "tensor_bytes": 6100,
        "metadata": {
            "qwen35.block_count": 5,
            "qwen35.nextn_predict_layers": 1,
            "qwen35.embedding_length": 128,
            "qwen35.attention.head_count": 4,
            "qwen35.attention.head_count_kv": 2,
            "qwen35.attention.key_length": 32,
            "qwen35.attention.value_length": 32,
            "qwen35.attention.recurrent_layers": [
                True, False, True, False, False,
            ],
            "qwen35.ssm.conv_kernel": 4,
            "qwen35.ssm.inner_size": 128,
            "qwen35.ssm.state_size": 16,
            "qwen35.ssm.group_count": 2,
        },
        "tensors": [
            {"name": f"blk.{index}.weight", "size_bytes": 1000}
            for index in range(5)
        ] + [
            {"name": "output.weight", "size_bytes": 500},
            {"name": "output_norm.weight", "size_bytes": 100},
            {"name": "token_embd.weight", "size_bytes": 500},
        ],
    }

    estimate = ModelMemoryEstimator(
        context_size=512,
        parallel_requests=2,
    ).estimate(
        metadata,
        make_budget(),
        gpu_layers=4,  # output + blocks 2, 3 and the MTP block 4
    )

    # Only trunk attention blocks 1 and 3 have KV; block 3 is on GPU.
    expected_kv_mb = 131_072 * 1.15 / (1024 ** 2)

    # Recurrent blocks 0 and 2 each allocate (R + S) F32 state per slot.
    # Block 2 is on GPU; block 0 remains in RAM.
    recurrent_per_layer = (
        (3 * (128 + 2 * 2 * 16) + 16 * 128) * 4 * 2
    )
    expected_recurrent_mb = recurrent_per_layer * 1.15 / (1024 ** 2)

    assert estimate.kv_cache_estimated is True
    assert estimate.recurrent_state_estimated is True
    assert estimate.estimated_kv_ram_mb == round(expected_kv_mb, 2)
    assert estimate.estimated_kv_vram_mb == round(expected_kv_mb, 2)
    assert estimate.estimated_recurrent_ram_mb == round(expected_recurrent_mb, 2)
    assert estimate.estimated_recurrent_vram_mb == round(expected_recurrent_mb, 2)


def test_qwen35_recurrent_mask_rejects_recurrent_mtp_tail():
    metadata = make_metadata()
    metadata["architecture"] = "qwen35"
    metadata["metadata"] = {
        key.replace("test.", "qwen35."): value
        for key, value in metadata["metadata"].items()
    }
    metadata["metadata"]["qwen35.nextn_predict_layers"] = 1
    metadata["metadata"]["qwen35.attention.recurrent_layers"] = [
        False, True,
    ]
    metadata["metadata"]["qwen35.ssm.conv_kernel"] = 4
    metadata["metadata"]["qwen35.ssm.inner_size"] = 128
    metadata["metadata"]["qwen35.ssm.state_size"] = 16
    metadata["metadata"]["qwen35.ssm.group_count"] = 2

    estimate = ModelMemoryEstimator(context_size=512).estimate(
        metadata,
        make_budget(),
        gpu_layers=0,
    )

    # The second block is the MTP tail, which this estimator does not model.
    assert estimate.kv_cache_estimated is False
    assert estimate.recurrent_state_estimated is False
    assert estimate.feasible is False


def test_qwen35_full_attention_interval_fallback_models_recurrent_state():
    metadata = {
        "architecture": "qwen35",
        "tensor_bytes": 5100,
        "metadata": {
            "qwen35.block_count": 4,
            "qwen35.full_attention_interval": 2,
            "qwen35.embedding_length": 128,
            "qwen35.attention.head_count": 4,
            "qwen35.attention.head_count_kv": 2,
            "qwen35.attention.key_length": 32,
            "qwen35.attention.value_length": 32,
            "qwen35.ssm.conv_kernel": 4,
            "qwen35.ssm.inner_size": 128,
            "qwen35.ssm.state_size": 16,
            "qwen35.ssm.group_count": 2,
        },
        "tensors": [
            {"name": f"blk.{index}.weight", "size_bytes": 1000}
            for index in range(4)
        ] + [
            {"name": "output.weight", "size_bytes": 500},
            {"name": "output_norm.weight", "size_bytes": 100},
            {"name": "token_embd.weight", "size_bytes": 500},
        ],
    }

    estimate = ModelMemoryEstimator(context_size=512).estimate(
        metadata,
        make_budget(),
        gpu_layers=3,
    )

    assert estimate.kv_cache_estimated is True
    assert estimate.recurrent_state_estimated is True
    assert estimate.estimated_kv_ram_mb == round(
        131_072 * 1.15 / (1024 ** 2),
        2,
    )
    assert estimate.estimated_recurrent_ram_mb == round(
        10_496 * 1.15 / (1024 ** 2),
        2,
    )


def test_unsupported_recurrent_architecture_fails_closed():
    metadata = make_metadata()
    metadata["architecture"] = "other"
    old_metadata = metadata["metadata"]
    metadata["metadata"] = {
        key.replace("test.", "other."): value
        for key, value in old_metadata.items()
    }
    metadata["metadata"]["other.attention.recurrent_layers"] = [True, False]
    metadata["metadata"]["other.ssm.state_size"] = 16

    estimate = ModelMemoryEstimator(context_size=4096).estimate(
        metadata,
        make_budget(),
        gpu_layers=0,
    )

    assert estimate.kv_cache_estimated is False
    assert estimate.recurrent_state_estimated is False
    assert estimate.feasible is False


def test_dsa_indexer_cache_layout_fails_closed():
    metadata = make_metadata()
    metadata["metadata"]["test.attention.indexer.head_count"] = 4

    estimate = ModelMemoryEstimator(context_size=4096).estimate(
        metadata,
        make_budget(),
        gpu_layers=0,
    )

    assert estimate.kv_cache_estimated is False
    assert estimate.feasible is False


def test_kda_wkv_and_auxiliary_encoder_layouts_fail_closed():
    for key in (
        "test.kda.head_dim",
        "test.wkv.head_size",
        "test.posnet.embedding_length",
        "test.convnext.embedding_length",
    ):
        metadata = make_metadata()
        metadata["metadata"][key] = 128

        estimate = ModelMemoryEstimator(context_size=4096).estimate(
            metadata,
            make_budget(),
            gpu_layers=0,
        )

        assert estimate.kv_cache_estimated is False
        assert estimate.feasible is False


def test_fractional_kv_dimension_metadata_fails_closed():
    metadata = make_metadata()
    metadata["metadata"]["test.attention.key_length"] = 64.5

    estimate = ModelMemoryEstimator(context_size=4096).estimate(
        metadata,
        make_budget(),
        gpu_layers=0,
    )

    assert estimate.kv_cache_estimated is False
    assert estimate.feasible is False


def test_unmodeled_llama_cpp_hybrid_architectures_fail_closed():
    for architecture in ("qwen3next", "granitehybrid", "lfm2", "clover_moe"):
        metadata = make_metadata()
        metadata["architecture"] = architecture
        metadata["metadata"] = {
            key.replace("test.", architecture + "."): value
            for key, value in metadata["metadata"].items()
        }

        estimate = ModelMemoryEstimator(context_size=4096).estimate(
            metadata,
            make_budget(),
            gpu_layers=0,
        )

        assert estimate.kv_cache_estimated is False
        assert estimate.recurrent_state_estimated is False
        assert estimate.feasible is False


def test_auxiliary_weights_are_budgeted_on_the_selected_device():
    metadata = make_metadata()
    metadata["auxiliary_weight_bytes"] = 1_000_000
    estimator = ModelMemoryEstimator(context_size=512)

    cpu = estimator.estimate(metadata, make_budget(), gpu_layers=0)
    hybrid = estimator.estimate(metadata, make_budget(), gpu_layers=1)

    expected_mb = round(1_000_000 * estimator.SAFETY_MARGIN / (1024 ** 2), 2)
    assert cpu.estimated_ram_mb > 0
    assert cpu.estimated_vram_mb == 0
    base_cpu = estimator.estimate(
        make_metadata(), make_budget(), gpu_layers=0
    )
    base_hybrid = estimator.estimate(
        make_metadata(), make_budget(), gpu_layers=1
    )
    assert cpu.estimated_ram_mb == round(
        base_cpu.estimated_ram_mb + expected_mb, 2
    )
    assert cpu.estimated_auxiliary_ram_mb == expected_mb
    assert cpu.estimated_auxiliary_vram_mb == 0
    assert hybrid.estimated_vram_mb == round(
        base_hybrid.estimated_vram_mb + expected_mb, 2
    )
    assert hybrid.estimated_auxiliary_ram_mb == 0
    assert hybrid.estimated_auxiliary_vram_mb == expected_mb
    assert any(
        "Auxiliary GGUF file-size headroom is included separately" in warning
        for warning in hybrid.warnings
    )


def test_invalid_auxiliary_weight_size_fails_closed():
    import pytest

    metadata = make_metadata()
    metadata["auxiliary_weight_bytes"] = -1

    with pytest.raises(ValueError, match="auxiliary_weight_bytes"):
        ModelMemoryEstimator(context_size=512).estimate(
            metadata, make_budget(), gpu_layers=0
        )


def test_estimate_safety_multiplier_is_configurable_down_to_one():
    metadata = make_metadata()
    budget = make_budget()
    default = ModelMemoryEstimator(context_size=512).estimate(
        metadata, budget, gpu_layers=2
    )
    uninflated = ModelMemoryEstimator(
        context_size=512, safety_margin=1.0
    ).estimate(metadata, budget, gpu_layers=2)

    assert default.estimated_ram_mb == pytest.approx(
        uninflated.estimated_ram_mb * 1.15, abs=0.01
    )
    assert default.estimated_vram_mb == pytest.approx(
        uninflated.estimated_vram_mb * 1.15, abs=0.01
    )
    assert default.estimated_kv_vram_mb == pytest.approx(
        uninflated.estimated_kv_vram_mb * 1.15, abs=0.01
    )


@pytest.mark.parametrize("value", [0.99, 0, -1, float("nan"), float("inf"), True])
def test_estimate_safety_multiplier_rejects_invalid_values(value):
    with pytest.raises(ValueError, match="safety_margin"):
        ModelMemoryEstimator(safety_margin=value)


def test_lfm3_hybrid_kv_and_shortconv_state_are_estimated():
    metadata = make_metadata()
    metadata["architecture"] = "lfm3"
    kv_heads = [0, 0, 4, 0, 4, 0, 4, 0, 4, 0, 4, 0,
                4, 0, 4, 0, 4, 0, 4, 0, 4, 4, 0, 0]
    metadata["metadata"] = {
        "lfm3.block_count": 24,
        "lfm3.embedding_length": 2048,
        "lfm3.attention.head_count": 16,
        "lfm3.attention.head_count_kv": kv_heads,
        "lfm3.attention.key_length": 128,
        "lfm3.attention.value_length": 128,
        "lfm3.attention.sliding_window": 256,
        "lfm3.attention.sliding_window_pattern": [
            index in {4, 9, 14, 19, 21} for index in range(24)
        ],
        "lfm3.shortconv.l_cache": 7,
    }

    estimate = ModelMemoryEstimator(context_size=4096).estimate(
        metadata,
        make_budget(ram_mb=512, vram_mb=512),
        gpu_layers=0,
    )

    assert estimate.kv_cache_estimated is True
    assert estimate.recurrent_state_estimated is True
    assert estimate.feasible is True
    expected_kv_bytes = 2048 * 4096 * 11
    expected_recurrent_bytes = 2048 * (7 - 1) * 4 * 13
    assert estimate.estimated_kv_ram_mb == round(
        expected_kv_bytes * 1.15 / (1024 ** 2), 2
    )
    assert estimate.estimated_recurrent_ram_mb == round(
        expected_recurrent_bytes * 1.15 / (1024 ** 2), 2
    )


@pytest.mark.parametrize("gpu_layers", [0, 1, 2, 3])
def test_system_ram_kv_cache_is_independent_of_gpu_weight_placement(gpu_layers):
    estimator = ModelMemoryEstimator(context_size=4096)
    budget = make_budget(ram_mb=256, vram_mb=256)
    gpu_cache = estimator.estimate(
        make_metadata(), budget, gpu_layers=gpu_layers,
        kv_cache_placement="gpu",
    )
    ram_cache = estimator.estimate(
        make_metadata(), budget, gpu_layers=gpu_layers,
        kv_cache_placement="ram",
    )

    assert ram_cache.gpu_layers == gpu_cache.gpu_layers == gpu_layers
    assert ram_cache.mode == gpu_cache.mode
    assert ram_cache.kv_cache_placement == "ram"
    assert gpu_cache.kv_cache_placement == "gpu"
    assert ram_cache.estimated_kv_vram_mb == 0
    assert ram_cache.estimated_kv_ram_mb == pytest.approx(
        gpu_cache.estimated_kv_ram_mb + gpu_cache.estimated_kv_vram_mb, abs=0.01
    )
    # Weight placement is unchanged; only the attention KV cache moves.
    assert ram_cache.estimated_vram_mb == pytest.approx(
        gpu_cache.estimated_vram_mb - gpu_cache.estimated_kv_vram_mb, abs=0.01
    )
