"""Unit tests for safe GPU-layer selection fallbacks."""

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
