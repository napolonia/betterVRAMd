
from dataclasses import dataclass, asdict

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
