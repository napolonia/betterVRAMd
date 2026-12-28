"""Unit tests for safe GPU-layer selection fallbacks."""

import pytest

from vramd.core.budget import ResourceBudget
from vramd.models.estimator import ModelMemoryEstimator
from vramd.models.selector import ModelLayerSelector


def make_budget():
    return ResourceBudget(
        total_vram_mb=100,
        used_vram_mb=0,
        available_vram_mb=100,
        allocatable_vram_mb=100,
        total_ram_mb=100,
        available_ram_mb=100,
        allocatable_ram_mb=100,
        gpu_allowed=True,
        warnings=[],
    )


def test_auto_selection_falls_back_to_cpu_when_gpu_placement_is_unknown():
    metadata = {
        "architecture": "test",
        "tensor_bytes": 3100,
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
            {"name": "output_norm.weight", "size_bytes": 100},
        ],
    }

    selector = ModelLayerSelector(
        estimator=ModelMemoryEstimator(context_size=4096)
    )
    estimate = selector.select(
        metadata,
        make_budget(),
        gpu="auto",
    )

    assert estimate.mode == "cpu"
    assert estimate.gpu_layers == 0
    assert any(
        "GPU-layer placement could not be estimated safely" in warning
        for warning in estimate.warnings
    )


def test_small_positive_gpu_ratio_selects_at_least_output_layer():
    metadata = {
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
    selector = ModelLayerSelector(
        estimator=ModelMemoryEstimator(context_size=4096)
    )

    estimate = selector.select(
        metadata,
        make_budget(),
        gpu=0.01,
    )

    assert estimate.gpu_layers == 1
    assert estimate.mode == "hybrid"


def make_small_model_metadata():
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


def test_max_gpu_policy_reports_estimate_and_effective_vram_budget():
    budget = make_budget()
    budget.allocatable_vram_mb = 0.0001
    selector = ModelLayerSelector(
        estimator=ModelMemoryEstimator(context_size=512)
    )

    with pytest.raises(
        RuntimeError,
        match=r"estimated VRAM .* effective budget",
    ):
        selector.select(make_small_model_metadata(), budget, gpu="max")


def test_auto_cpu_fallback_explains_why_gpu_placement_was_rejected():
    budget = make_budget()
    budget.allocatable_vram_mb = 0.0001
    selector = ModelLayerSelector(
        estimator=ModelMemoryEstimator(context_size=512)
    )

    estimate = selector.select(
        make_small_model_metadata(), budget, gpu="auto"
    )

    assert estimate.mode == "cpu"
    assert any(
        "Highest GPU placement rejected" in warning
        and "effective budget" in warning
        for warning in estimate.warnings
    )


def test_max_gpu_policy_can_explicitly_overcommit_the_vram_budget():
    budget = make_budget()
    budget.allocatable_vram_mb = 0.0001
    selector = ModelLayerSelector(
        estimator=ModelMemoryEstimator(context_size=512)
    )

    estimate = selector.select(
        make_small_model_metadata(),
        budget,
        gpu="max",
        allow_gpu_overcommit=True,
    )

    assert estimate.gpu_layers == estimate.total_layers
    assert estimate.feasible is True
    assert estimate.estimated_vram_mb > budget.allocatable_vram_mb
    assert estimate.available_vram_mb == budget.allocatable_vram_mb
    assert any("GPU budget overcommit is enabled" in warning for warning in estimate.warnings)


def test_gpu_overcommit_does_not_bypass_missing_gpu_telemetry():
    budget = make_budget()
    budget.total_vram_mb = 0
    budget.available_vram_mb = 0
    budget.allocatable_vram_mb = 0
    budget.gpu_allowed = False
    selector = ModelLayerSelector(
        estimator=ModelMemoryEstimator(context_size=512)
    )

    with pytest.raises(RuntimeError, match="GPU policy 'max' requested"):
        selector.select(
            make_small_model_metadata(),
            budget,
            gpu="max",
            allow_gpu_overcommit=True,
        )


def test_gpu_overcommit_does_not_bypass_ram_budget():
    budget = make_budget()
    budget.allocatable_vram_mb = 0.0001
    budget.allocatable_ram_mb = 0
    selector = ModelLayerSelector(
        estimator=ModelMemoryEstimator(context_size=512)
    )

    with pytest.raises(RuntimeError, match="effective budget"):
        selector.select(
            make_small_model_metadata(),
            budget,
            gpu="max",
            allow_gpu_overcommit=True,
        )


def test_selector_preserves_system_ram_kv_cache_placement():
    selector = ModelLayerSelector(
        estimator=ModelMemoryEstimator(context_size=512)
    )

    estimate = selector.select(
        make_small_model_metadata(),
        make_budget(),
        gpu="off",
        kv_cache_placement="ram",
    )

    assert estimate.gpu_layers == 0
    assert estimate.kv_cache_placement == "ram"
    assert estimate.estimated_kv_vram_mb == 0
