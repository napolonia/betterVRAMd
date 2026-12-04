"""Tests for resilient, read-only NVML telemetry."""

from types import SimpleNamespace

import pytest

from vramd.monitor import gpu


MIB = 1024 * 1024


def make_monitor():
    monitor = gpu.GPUMonitor(device_index=0)
    monitor.handle = object()
    monitor.initialized = True
    return monitor


def test_optional_nvml_telemetry_failure_preserves_memory_snapshot(monkeypatch):
    memory = SimpleNamespace(
        total=4096 * MIB,
        used=512 * MIB,
        free=3584 * MIB,
    )
    monkeypatch.setattr(
        gpu.pynvml,
        "nvmlDeviceGetMemoryInfo",
        lambda handle: memory,
    )

    def unavailable(*args):
        raise gpu.pynvml.NVMLError_Unknown()

    monkeypatch.setattr(
        gpu.pynvml,
        "nvmlDeviceGetUtilizationRates",
        unavailable,
    )
    monkeypatch.setattr(
        gpu.pynvml,
        "nvmlDeviceGetTemperature",
        unavailable,
    )
    monkeypatch.setattr(
        gpu.pynvml,
        "nvmlDeviceGetPowerState",
        unavailable,
    )
    monkeypatch.setattr(
        gpu.pynvml,
        "nvmlDeviceGetName",
        lambda handle: b"NVIDIA GeForce GTX 1050",
    )

    snapshot = make_monitor().get_snapshot()

    assert snapshot.device_name == "NVIDIA GeForce GTX 1050"
    assert snapshot.total_vram_mb == 4096
    assert snapshot.used_vram_mb == 512
    assert snapshot.free_vram_mb == 3584
    assert snapshot.gpu_utilization_percent is None
    assert snapshot.memory_utilization_percent is None
    assert snapshot.temperature_c is None
    assert snapshot.power_state is None


def test_required_nvml_memory_query_failure_is_not_silenced(monkeypatch):
    def unavailable(handle):
        raise gpu.pynvml.NVMLError_Unknown()

    monkeypatch.setattr(
        gpu.pynvml,
        "nvmlDeviceGetMemoryInfo",
        unavailable,
    )

    with pytest.raises(gpu.pynvml.NVMLError):
        make_monitor().get_snapshot()
