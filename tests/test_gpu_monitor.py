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



def test_calibration_sample_correlates_nvml_memory_with_cuda_phase(monkeypatch):
    monitor = make_monitor()
    monitor.get_device_identity = lambda: {
        "uuid": "GPU-test-uuid",
        "driver_version": "550.65",
        "pci_bus_id": "00000000:01:00.0",
        "device_name": "NVIDIA GeForce GTX 1050",
        "total_vram_bytes": 4096 * MIB,
    }
    memory = SimpleNamespace(
        total=4096 * MIB,
        used=3072 * MIB,
        free=1024 * MIB,
    )
    monkeypatch.setattr(
        gpu.pynvml, "nvmlDeviceGetMemoryInfo", lambda handle: memory
    )
    monkeypatch.setattr(
        gpu.pynvml,
        "nvmlDeviceGetComputeRunningProcesses",
        lambda handle: [
            SimpleNamespace(pid=1234, usedGpuMemory=2048 * MIB),
            SimpleNamespace(pid=5678, usedGpuMemory=512 * MIB),
        ],
        raising=False,
    )
    ticks = iter((100, 120))
    monkeypatch.setattr(gpu.time, "monotonic_ns", lambda: next(ticks))
    monkeypatch.setattr(gpu.time, "time_ns", lambda: 999)

    sample = monitor.capture_calibration_sample(
        "mtmd_encode",
        42,
        cuda_event={
            "phase": "mtmd_encode",
            "pid": 1234,
            "monotonic_ns": 90,
            "device_pci_bus_id": "0000:01:00.0",
            "cuda_free_bytes": 1500 * MIB,
            "cuda_total_bytes": 4096 * MIB,
        },
    )

    assert sample == {
        "schema_version": 1,
        "source": "nvml",
        "phase": "mtmd_encode",
        "request_id": 42,
        "sample_monotonic_before_ns": 100,
        "sample_monotonic_after_ns": 120,
        "sample_monotonic_ns": 110,
        "timestamp_unix_ns": 999,
        "device_uuid": "GPU-test-uuid",
        "device_pci_bus_id": "00000000:01:00.0",
        "driver_version": "550.65",
        "device_name": "NVIDIA GeForce GTX 1050",
        "total_bytes": 4096 * MIB,
        "used_bytes": 3072 * MIB,
        "free_bytes": 1024 * MIB,
        "worker_pid": 1234,
        "worker_process_used_bytes": 2048 * MIB,
        "cuda_event_monotonic_ns": 90,
        "cuda_event_free_bytes": 1500 * MIB,
        "cuda_event_total_bytes": 4096 * MIB,
    }


@pytest.mark.parametrize(
    "event",
    [
        {"pid": True, "monotonic_ns": 1},
        {"pid": 1234, "monotonic_ns": False},
        {"pid": 1234},
    ],
)
def test_calibration_sample_rejects_invalid_cuda_correlation(monkeypatch, event):
    monitor = make_monitor()
    with pytest.raises(ValueError, match="correlation event"):
        monitor.capture_calibration_sample("request_start", 1, cuda_event=event)


def test_calibration_sample_rejects_invalid_phase_and_request_id():
    monitor = make_monitor()
    with pytest.raises(ValueError, match="phase"):
        monitor.capture_calibration_sample("", 1)
    with pytest.raises(ValueError, match="request_id"):
        monitor.capture_calibration_sample("request_start", True)
