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


def test_physical_gpu_identity_requires_uuid_pci_name_and_memory(monkeypatch):
    monitor = make_monitor()
    memory = SimpleNamespace(total=4096 * MIB)
    pci = SimpleNamespace(busId=b"00000000:01:00.0")

    monkeypatch.setattr(
        gpu.pynvml, "nvmlDeviceGetUUID", lambda handle: b"GPU-test-uuid"
    )
    monkeypatch.setattr(
        gpu.pynvml, "nvmlSystemGetDriverVersion", lambda: b"550.65"
    )
    monkeypatch.setattr(
        gpu.pynvml, "nvmlDeviceGetPciInfo", lambda handle: pci
    )
    monkeypatch.setattr(
        gpu.pynvml, "nvmlDeviceGetName", lambda handle: b"NVIDIA GeForce GTX 1050"
    )
    monkeypatch.setattr(
        gpu.pynvml, "nvmlDeviceGetMemoryInfo", lambda handle: memory
    )

    assert monitor.get_device_identity() == {
        "uuid": "GPU-test-uuid",
        "driver_version": "550.65",
        "pci_bus_id": "00000000:01:00.0",
        "device_name": "NVIDIA GeForce GTX 1050",
        "total_vram_bytes": 4096 * MIB,
    }


def test_physical_gpu_identity_fails_when_stable_identity_is_unavailable(monkeypatch):
    monitor = make_monitor()
    monkeypatch.setattr(
        gpu.pynvml,
        "nvmlDeviceGetUUID",
        lambda handle: (_ for _ in ()).throw(gpu.pynvml.NVMLError_Unknown()),
    )

    with pytest.raises(gpu.pynvml.NVMLError):
        monitor.get_device_identity()


def test_physical_gpu_identity_fails_when_driver_version_is_unavailable(monkeypatch):
    monitor = make_monitor()
    monkeypatch.setattr(
        gpu.pynvml, "nvmlDeviceGetUUID", lambda handle: b"GPU-test-uuid"
    )
    monkeypatch.setattr(
        gpu.pynvml,
        "nvmlSystemGetDriverVersion",
        lambda: (_ for _ in ()).throw(gpu.pynvml.NVMLError_Unknown()),
    )

    with pytest.raises(gpu.pynvml.NVMLError):
        monitor.get_device_identity()
