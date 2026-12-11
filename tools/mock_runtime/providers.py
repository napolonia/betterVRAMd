"""Deterministic metadata and telemetry providers for the mock runtime.

These providers are test/development fixtures. They do not inspect real GGUF
contents or query host RAM, CUDA, NVML, or llama.cpp.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from .runtime import MockModelProfile


@dataclass(frozen=True)
class MockResourceTelemetry:
    """Fixed host/device snapshot consumed by the real resource budget code."""

    total_ram_mb: float = 16384.0
    available_ram_mb: float = 12000.0
    total_swap_mb: float = 4096.0
    available_swap_mb: float = 4096.0
    total_vram_mb: float = 4096.0
    used_vram_mb: float = 0.0
    gpu_name: str = "Simulated GPU"
    gpu_utilization_percent: float = 0.0
    temperature_c: float = 35.0


class SimulatedMetadataInspector:
    """Return deterministic synthetic GGUF-like metadata by fixture filename."""

    def __init__(self, profiles: Sequence[MockModelProfile]):
        self.profiles = {profile.name: profile for profile in profiles}

    def inspect(self, path):
        model_path = Path(path)
        try:
            profile = self.profiles[model_path.stem]
        except KeyError as exc:
            raise KeyError(
                f"No simulated metadata profile for model: {model_path.stem}"
            ) from exc

        if model_path.stem.startswith("mmproj-"):
            profile_name = model_path.stem.removeprefix("mmproj-")
            profile = self.profiles.get(profile_name)
            projector_metadata = {"general.type": "mmproj"}
            if profile is not None and profile.projector_status in {"compatible", "mismatch"}:
                projector_metadata.update({
                    "clip.projector_type": "qwen3vl_merger",
                    "clip.vision.projection_dim": (
                        profile.projector_embedding_length
                        if profile.projector_status == "compatible"
                        else profile.projector_embedding_length + 16
                    ),
                })
            elif profile is not None and profile.projector_status == "unverified":
                projector_metadata["clip.projector_type"] = "unknown"
            return {
                "name": model_path.stem,
                "path": str(model_path),
                "size_bytes": model_path.stat().st_size,
                "architecture": None,
                "context_length": None,
                "metadata": projector_metadata,
                "tensor_count": 0,
                "tensors": [],
                "tensor_bytes": 0,
                "parameter_count": 0,
            }

        block_count = max(1, int(profile.block_count))
        tensor_bytes = max(block_count + 2, int(profile.tensor_bytes))
        fixed_bytes = 16 * 1024 * 1024
        per_block = max(1, (tensor_bytes - fixed_bytes) // block_count)
        tensors = [
            {"name": "output.weight", "size_bytes": 8 * 1024 * 1024},
            {"name": "token_embd.weight", "size_bytes": 8 * 1024 * 1024},
        ]
        tensors.extend(
            {
                "name": f"blk.{index}.attn_q.weight",
                "size_bytes": per_block,
            }
            for index in range(block_count)
        )
        actual_tensor_bytes = sum(item["size_bytes"] for item in tensors)
        return {
            "name": model_path.stem,
            "path": str(model_path),
            "size_bytes": model_path.stat().st_size,
            "architecture": (
                "qwen3vl"
                if profile.projector_status in {"compatible", "mismatch"}
                else "llama"
            ),
            "context_length": 4096,
            "metadata": (
                {
                    "qwen3vl.block_count": block_count,
                    "qwen3vl.attention.head_count": 4,
                    "qwen3vl.embedding_length": profile.projector_embedding_length,
                }
                if profile.projector_status in {"compatible", "mismatch"}
                else {
                    "llama.block_count": block_count,
                    "llama.attention.head_count": 4,
                    "llama.embedding_length": 32,
                }
            ),
            "tensor_count": len(tensors),
            "tensors": tensors,
            "tensor_bytes": actual_tensor_bytes,
            "parameter_count": 1,
        }


class SimulatedSystemMonitor:
    """Provide a stable synthetic host-memory snapshot."""

    def __init__(self, telemetry: MockResourceTelemetry | None = None):
        self.telemetry = telemetry or MockResourceTelemetry()

    def start(self):
        pass

    def stop(self):
        pass

    def get_status(self):
        item = self.telemetry
        used_ram = max(0.0, item.total_ram_mb - item.available_ram_mb)
        used_swap = max(0.0, item.total_swap_mb - item.available_swap_mb)
        return {
            "total_ram_mb": item.total_ram_mb,
            "available_ram_mb": item.available_ram_mb,
            "used_ram_mb": used_ram,
            "ram_percent": (
                used_ram / item.total_ram_mb * 100
                if item.total_ram_mb else 0.0
            ),
            "total_swap_mb": item.total_swap_mb,
            "used_swap_mb": used_swap,
            "available_swap_mb": item.available_swap_mb,
            "swap_percent": (
                used_swap / item.total_swap_mb * 100
                if item.total_swap_mb else 0.0
            ),
            "process_ram_mb": 64.0,
        }


class SimulatedGPUMonitor:
    """Provide a stable synthetic GPU-memory/utilization snapshot."""

    def __init__(self, telemetry: MockResourceTelemetry | None = None):
        self.telemetry = telemetry or MockResourceTelemetry()

    def start(self):
        pass

    def stop(self):
        pass

    def get_status(self):
        item = self.telemetry
        free_vram = max(0.0, item.total_vram_mb - item.used_vram_mb)
        return {
            "device_name": item.gpu_name,
            "total_vram_mb": item.total_vram_mb,
            "used_vram_mb": item.used_vram_mb,
            "free_vram_mb": free_vram,
            "gpu_utilization_percent": item.gpu_utilization_percent,
            "memory_utilization_percent": (
                item.used_vram_mb / item.total_vram_mb * 100
                if item.total_vram_mb else 0.0
            ),
            "temperature_c": item.temperature_c,
            "power_state": 0,
        }


class UnavailableLlamaCppEstimator:
    """Explicitly disable runtime measurement without launching llama.cpp."""

    def estimate(self, *args, **kwargs):
        return {
            "available": False,
            "warnings": ["Mock runtime intentionally skips llama.cpp."],
        }
