
from dataclasses import dataclass, asdict
import re
import time

import pynvml


@dataclass
class GPUMemorySnapshot:
    device_name: str
    total_vram_mb: float
    used_vram_mb: float
    free_vram_mb: float
    gpu_utilization_percent: int | None
    memory_utilization_percent: int | None
    temperature_c: int | None
    power_state: int | None


class GPUMonitor:
    """Read-only NVIDIA GPU monitoring through NVML."""

    def __init__(self, device_index: int = 0):
        self.device_index = device_index
        self.handle = None
        self.initialized = False

    @staticmethod
    def _to_mb(value: int) -> float:
        return round(value / (1024 ** 2), 2)

    def start(self) -> None:
        if self.initialized:
            return

        pynvml.nvmlInit()

        try:
            self.handle = pynvml.nvmlDeviceGetHandleByIndex(
                self.device_index
            )
            self.initialized = True

        except Exception:
            self.handle = None
            pynvml.nvmlShutdown()
            raise

    def get_snapshot(self) -> GPUMemorySnapshot:
        if not self.initialized or self.handle is None:
            raise RuntimeError("GPU monitor is not initialized.")

        # Memory totals are required for safe resource budgeting. Other
        # telemetry is diagnostic only and must not block model loading when
        # a driver/WSL NVML query is temporarily unavailable.
        memory = pynvml.nvmlDeviceGetMemoryInfo(self.handle)

        try:
            utilization = pynvml.nvmlDeviceGetUtilizationRates(
                self.handle
            )
            gpu_utilization = utilization.gpu
            memory_utilization = utilization.memory
        except pynvml.NVMLError:
            gpu_utilization = None
            memory_utilization = None

        try:
            temperature = pynvml.nvmlDeviceGetTemperature(
                self.handle,
                pynvml.NVML_TEMPERATURE_GPU,
            )
        except pynvml.NVMLError:
            temperature = None

        try:
            power_state = pynvml.nvmlDeviceGetPowerState(self.handle)
        except pynvml.NVMLError:
            power_state = None

        name = pynvml.nvmlDeviceGetName(self.handle)

        if isinstance(name, bytes):
            name = name.decode("utf-8")

        return GPUMemorySnapshot(
            device_name=name,
            total_vram_mb=self._to_mb(memory.total),
            used_vram_mb=self._to_mb(memory.used),
            free_vram_mb=self._to_mb(memory.free),
            gpu_utilization_percent=gpu_utilization,
            memory_utilization_percent=memory_utilization,
            temperature_c=temperature,
            power_state=power_state,
        )

    @staticmethod
    def _decode_nvml_text(value) -> str:
        if isinstance(value, bytes):
            value = value.decode("utf-8", errors="strict")
        if not isinstance(value, str) or not value.strip():
            raise RuntimeError("NVML returned an empty GPU identity field.")
        return value.strip().rstrip("\x00")

    def get_device_identity(self) -> dict:
        """Return stable physical-device identity for calibration binding.

        Unlike optional utilization telemetry, UUID, PCI bus ID, driver
        version, name and memory capacity are mandatory here. Callers must fail closed when
        NVML cannot establish the complete identity.
        """
        if not self.initialized or self.handle is None:
            raise RuntimeError("GPU monitor is not initialized.")

        uuid = self._decode_nvml_text(
            pynvml.nvmlDeviceGetUUID(self.handle)
        )
        driver_version = self._decode_nvml_text(
            pynvml.nvmlSystemGetDriverVersion()
        )
        pci = pynvml.nvmlDeviceGetPciInfo(self.handle)
        pci_bus_id = self._decode_nvml_text(
            getattr(pci, "busId", None)
            or getattr(pci, "busIdLegacy", None)
        )
        name = self._decode_nvml_text(
            pynvml.nvmlDeviceGetName(self.handle)
        )
        memory = pynvml.nvmlDeviceGetMemoryInfo(self.handle)
        total_vram_bytes = memory.total
        if (
            isinstance(total_vram_bytes, bool)
            or not isinstance(total_vram_bytes, int)
            or total_vram_bytes <= 0
        ):
            raise RuntimeError("NVML returned an invalid GPU memory capacity.")

        return {
            "uuid": uuid,
            "driver_version": driver_version,
            "pci_bus_id": pci_bus_id,
            "device_name": name,
            "total_vram_bytes": total_vram_bytes,
        }

    def capture_calibration_sample(
        self,
        phase: str,
        request_id: int,
        *,
        cuda_event: dict | None = None,
    ) -> dict:
        """Capture a timestamped NVML sample correlated to one CUDA phase event.

        NVML device-wide values remain separate from CUDA allocator values. The
        CUDA event is retained only as a correlation anchor; neither reading is
        substituted for the other.
        """
        if not isinstance(phase, str) or not phase.strip():
            raise ValueError("Calibration sample phase must be non-empty.")
        if isinstance(request_id, bool) or not isinstance(request_id, int) or request_id < 0:
            raise ValueError("Calibration sample request_id must be non-negative.")
        if cuda_event is not None:
            if not isinstance(cuda_event, dict):
                raise TypeError("cuda_event must be a mapping or None.")
            if (
                isinstance(cuda_event.get("monotonic_ns"), bool)
                or not isinstance(cuda_event.get("monotonic_ns"), int)
                or isinstance(cuda_event.get("pid"), bool)
                or not isinstance(cuda_event.get("pid"), int)
                or cuda_event.get("phase") != phase
            ):
                raise ValueError("CUDA correlation event has invalid phase, timestamp or PID.")
            cuda_pci = cuda_event.get("device_pci_bus_id")
            pci_match = (
                re.fullmatch(
                    r"([0-9a-fA-F]{4,8}):([0-9a-fA-F]{2}):([0-9a-fA-F]{2})\\.([0-7])",
                    cuda_pci,
                )
                if isinstance(cuda_pci, str) else None
            )
            if pci_match is None:
                raise ValueError("CUDA correlation event has an invalid PCI bus ID.")
            cuda_pci = (
                f"{int(pci_match.group(1), 16):04x}:"
                f"{pci_match.group(2).lower()}:{pci_match.group(3).lower()}."
                f"{pci_match.group(4)}"
            )

        before_ns = time.monotonic_ns()
        identity = self.get_device_identity()
        nvml_pci_match = re.fullmatch(
            r"([0-9a-fA-F]{4,8}):([0-9a-fA-F]{2}):([0-9a-fA-F]{2})\\.([0-7])",
            identity["pci_bus_id"],
        )
        if nvml_pci_match is None:
            raise RuntimeError("NVML returned an invalid PCI bus ID for calibration.")
        nvml_pci = (
            f"{int(nvml_pci_match.group(1), 16):04x}:"
            f"{nvml_pci_match.group(2).lower()}:{nvml_pci_match.group(3).lower()}."
            f"{nvml_pci_match.group(4)}"
        )
        if cuda_event is not None and cuda_pci != nvml_pci:
            raise RuntimeError("CUDA and NVML calibration samples identify different GPUs.")
        memory = pynvml.nvmlDeviceGetMemoryInfo(self.handle)
        if memory.total != identity["total_vram_bytes"]:
            raise RuntimeError("NVML GPU memory capacity changed during calibration sampling.")
        after_ns = time.monotonic_ns()
        worker_pid = cuda_event.get("pid") if cuda_event is not None else None
        process_used_bytes = None
        if worker_pid is not None:
            process_query = getattr(
                pynvml, "nvmlDeviceGetComputeRunningProcesses", None
            )
            if callable(process_query):
                try:
                    processes = process_query(self.handle)
                except pynvml.NVMLError:
                    processes = None
                if processes is not None:
                    for process in processes:
                        if getattr(process, "pid", None) == worker_pid:
                            process_used_bytes = getattr(
                                process, "usedGpuMemory", None
                            )
                            break

        return {
            "schema_version": 1,
            "source": "nvml",
            "phase": phase,
            "request_id": request_id,
            "sample_monotonic_before_ns": before_ns,
            "sample_monotonic_after_ns": after_ns,
            "sample_monotonic_ns": (before_ns + after_ns) // 2,
            "timestamp_unix_ns": time.time_ns(),
            "device_uuid": identity["uuid"],
            "device_pci_bus_id": identity["pci_bus_id"],
            "driver_version": identity["driver_version"],
            "device_name": identity["device_name"],
            "total_bytes": memory.total,
            "used_bytes": memory.used,
            "free_bytes": memory.free,
            "worker_pid": worker_pid,
            "worker_process_used_bytes": process_used_bytes,
            "cuda_event_monotonic_ns": (
                cuda_event["monotonic_ns"] if cuda_event is not None else None
            ),
            "cuda_event_free_bytes": (
                cuda_event.get("cuda_free_bytes") if cuda_event is not None else None
            ),
            "cuda_event_total_bytes": (
                cuda_event.get("cuda_total_bytes") if cuda_event is not None else None
            ),
        }

    def get_status(self) -> dict:
        return asdict(self.get_snapshot())

    def stop(self) -> None:
        if not self.initialized:
            return

        try:
            pynvml.nvmlShutdown()
        finally:
            self.handle = None
            self.initialized = False
