"""Tests for reusable deterministic mock metadata and telemetry providers."""

from pathlib import Path

from tools.mock_runtime import (
    MockModelProfile,
    MockResourceTelemetry,
    SimulatedGPUMonitor,
    SimulatedMetadataInspector,
    SimulatedSystemMonitor,
    UnavailableLlamaCppEstimator,
)


def test_metadata_inspector_uses_profile_without_parsing_placeholder_weights(tmp_path):
    model_path = tmp_path / "mock-small.gguf"
    model_path.write_bytes(b"not a real GGUF file")
    inspector = SimulatedMetadataInspector([
        MockModelProfile(
            name="mock-small",
            tensor_bytes=128 * 1024 * 1024,
            block_count=4,
        )
    ])

    metadata = inspector.inspect(model_path)

    assert metadata["name"] == "mock-small"
    assert metadata["size_bytes"] == len(b"not a real GGUF file")
    assert metadata["metadata"]["llama.block_count"] == 4
    assert metadata["tensor_bytes"] == 128 * 1024 * 1024
    assert metadata["tensor_count"] == 6


def test_simulated_monitors_report_configured_ram_and_vram_pressure():
    telemetry = MockResourceTelemetry(
        total_ram_mb=8192,
        available_ram_mb=2048,
        total_swap_mb=2048,
        available_swap_mb=1024,
        total_vram_mb=4096,
        used_vram_mb=3072,
        gpu_name="Mock GPU 4GB",
        gpu_utilization_percent=25,
        temperature_c=48,
    )
    system = SimulatedSystemMonitor(telemetry).get_status()
    gpu = SimulatedGPUMonitor(telemetry).get_status()

    assert system["used_ram_mb"] == 6144
    assert system["available_ram_mb"] == 2048
    assert system["used_swap_mb"] == 1024
    assert gpu["device_name"] == "Mock GPU 4GB"
    assert gpu["used_vram_mb"] == 3072
    assert gpu["free_vram_mb"] == 1024
    assert gpu["memory_utilization_percent"] == 75
    assert gpu["temperature_c"] == 48


def test_mock_llama_cpp_estimator_never_reports_a_runtime_measurement():
    result = UnavailableLlamaCppEstimator().estimate("ignored")

    assert result["available"] is False
    assert "Mock runtime intentionally skips llama.cpp." in result["warnings"]
