"""Tests for independent physical and runtime-overhead resource reserves."""

from vramd.core.budget import ResourceBudgetCalculator
from vramd.core.config import VRAMdConfig


def test_runtime_overhead_reserve_is_removed_from_ram_and_vram_budgets():
    config = VRAMdConfig(
        max_ram_mb=4096,
        memory_reserve_mb=1024,
        max_vram_mb=1800,
        minimum_free_vram_mb=512,
        runtime_overhead_reserve_mb=512,
    )
    budget = ResourceBudgetCalculator(config).calculate(
        {"total_ram_mb": 16384, "available_ram_mb": 8192},
        {
            "total_vram_mb": 4096,
            "used_vram_mb": 500,
            "free_vram_mb": 3596,
        },
    )

    assert budget.allocatable_ram_mb == 3584
    # min(1800, 3596 - 512) - 512
    assert budget.allocatable_vram_mb == 1288
    assert any("runtime-overhead reserve" in item for item in budget.warnings)


def test_runtime_overhead_reserve_cannot_make_budgets_negative():
    config = VRAMdConfig(
        max_ram_mb=4096,
        memory_reserve_mb=2048,
        max_vram_mb=1800,
        minimum_free_vram_mb=512,
        runtime_overhead_reserve_mb=8192,
    )
    budget = ResourceBudgetCalculator(config).calculate(
        {"total_ram_mb": 4096, "available_ram_mb": 3072},
        {
            "total_vram_mb": 4096,
            "used_vram_mb": 3500,
            "free_vram_mb": 596,
        },
    )

    assert budget.allocatable_ram_mb == 0
    assert budget.allocatable_vram_mb == 0
    assert budget.gpu_allowed is False
