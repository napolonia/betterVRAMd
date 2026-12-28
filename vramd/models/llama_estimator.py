"""Supplementary no-allocation memory estimates from the custom llama.cpp build."""

import os
import re
import subprocess
from copy import deepcopy
from pathlib import Path
from threading import RLock
from typing import Any


_MEMORY_ROW = re.compile(r"^(?P<device>.+?)\s+(?P<model>\d+)\s+(?P<context>\d+)\s+(?P<compute>\d+)\s*$")

_MM_PROJ_ROW = re.compile(r"^MMProj\s+(?P<device>.+?)\s+(?P<total>\d+)\s*$")


class LlamaCppMemoryEstimator:
    """Run llama-fit-params in estimate-only mode without starting the worker."""

    TIMEOUT_SECONDS = 60

    def __init__(self, config):
        self.config = config
        self._cache: dict[tuple, dict[str, Any]] = {}
        self._cache_lock = RLock()

    @staticmethod
    def _fingerprint(path: str | Path | None):
        if path is None:
            return None
        candidate = Path(path).expanduser()
        try:
            stat = candidate.stat()
            return (str(candidate.resolve()), stat.st_mtime_ns, stat.st_size)
        except OSError:
            return (str(candidate), None, None)

    def _executable(self) -> Path | None:
        configured = getattr(self.config, "llama_fit_params", None)
        server = getattr(self.config, "llama_server", None)
        candidate = None
        if configured:
            candidate = Path(configured).expanduser()
        elif server:
            candidate = Path(server).expanduser().with_name("llama-fit-params")
        if candidate is None:
            return None
        if not candidate.is_absolute():
            project_root = getattr(self.config, "project_root", None)
            if project_root is None:
                return None
            candidate = Path(project_root).expanduser() / candidate
        return candidate.resolve()

    @staticmethod
    def _unavailable(reason: str, *, projector_included: bool) -> dict[str, Any]:
        return {
            "available": False,
            "source": "llama.cpp no-allocation fit estimate",
            "estimated_ram_mb": None,
            "estimated_vram_mb": None,
            "devices": [],
            "projector_included": projector_included,
            "projector_estimated_ram_mb": None,
            "projector_estimated_vram_mb": None,
            "warnings": [reason],
        }

    @staticmethod
    def _parse_rows(output: str) -> list[dict[str, Any]]:
        rows = []
        for line in output.splitlines():
            stripped = line.strip()
            projector_match = _MM_PROJ_ROW.match(stripped)
            if projector_match:
                projector_row = projector_match.groupdict()
                device = projector_row["device"].strip()
                if device:
                    rows.append({
                        "device": device,
                        "component": "mmproj",
                        "total_mb": int(projector_row["total"]),
                    })
                continue

            match = _MEMORY_ROW.match(stripped)
            if not match:
                continue
            row = match.groupdict()
            device = row["device"].strip()
            if not device:
                continue
            model_mb = int(row["model"])
            context_mb = int(row["context"])
            compute_mb = int(row["compute"])
            rows.append({
                "device": device,
                "component": "model",
                "model_mb": model_mb,
                "context_mb": context_mb,
                "compute_mb": compute_mb,
                "total_mb": model_mb + context_mb + compute_mb,
            })
        return rows

    def estimate(
        self,
        model_path: str | Path,
        *,
        context_size: int,
        gpu_layers: int,
        mmproj_path: str | Path | None = None,
        parallel_requests: int = 1,
        threads: int | None = None,
        kv_cache_placement: str = "gpu",
    ) -> dict[str, Any]:
        if (
            not isinstance(kv_cache_placement, str)
            or kv_cache_placement not in {"gpu", "ram"}
        ):
            raise ValueError("kv_cache_placement must be 'gpu' or 'ram'.")
        effective_threads = (
            getattr(self.config, "threads", 4) if threads is None else threads
        )
        executable = self._executable()
        key = (
            self._fingerprint(model_path),
            self._fingerprint(mmproj_path),
            self._fingerprint(executable),
            context_size,
            gpu_layers,
            parallel_requests,
            effective_threads,
            kv_cache_placement,
            getattr(self.config, "device_index", 0),
        )
        with self._cache_lock:
            cached = self._cache.get(key)
            if cached is not None:
                return deepcopy(cached)

        result = self._estimate_uncached(
            model_path,
            context_size=context_size,
            gpu_layers=gpu_layers,
            mmproj_path=mmproj_path,
            parallel_requests=parallel_requests,
            threads=effective_threads,
            kv_cache_placement=kv_cache_placement,
        )
        with self._cache_lock:
            if len(self._cache) >= 64:
                self._cache.pop(next(iter(self._cache)))
            self._cache[key] = deepcopy(result)
        return result

    def _estimate_uncached(
        self,
        model_path: str | Path,
        *,
        context_size: int,
        gpu_layers: int,
        mmproj_path: str | Path | None = None,
        parallel_requests: int = 1,
        threads: int | None = None,
        kv_cache_placement: str = "gpu",
    ) -> dict[str, Any]:
        """Estimate main-model and optional MTMD projector memory without weights allocation.

        The helper initializes llama.cpp's backend and reads model metadata,
        but uses llama.cpp's no-allocation model path. It does not start the
        inference worker or load model/projector tensor weights into RAM/VRAM.
        MTMD reports the projector and its compute buffers as aggregate
        per-device totals.
        """
        projector_included = mmproj_path is None
        executable = self._executable()
        if executable is None or not executable.is_file() or not os.access(executable, os.X_OK):
            return self._unavailable(
                f"llama-fit-params executable is unavailable: {executable}",
                projector_included=projector_included,
            )

        model = Path(model_path).expanduser()
        if not model.is_file():
            return self._unavailable(
                f"Model file is unavailable to llama-fit-params: {model}",
                projector_included=projector_included,
            )

        projector = None
        if mmproj_path is not None:
            projector = Path(mmproj_path).expanduser()
            if not projector.is_file():
                return self._unavailable(
                    f"Multimodal projector is unavailable to llama-fit-params: {projector}",
                    projector_included=False,
                )

        command = [
            str(executable),
            "--model", str(model.resolve()),
            "--ctx-size", str(context_size),
            "--n-gpu-layers", str(gpu_layers),
            "--cache-type-k", "f16",
            "--cache-type-v", "f16",
            "--no-kv-unified",
            "--threads", str(getattr(self.config, "threads", 4) if threads is None else threads),
            "--device", f"CUDA{getattr(self.config, 'device_index', 0)}",
            "--parallel", str(parallel_requests),
            "--fit-print", "on",
        ]
        command.append(
            "--no-kv-offload" if kv_cache_placement == "ram" else "--kv-offload"
        )
        if projector is not None:
            command.extend(["--mmproj", str(projector.resolve())])
            if gpu_layers == 0:
                command.append("--no-mmproj-offload")

        try:
            completed = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=self.TIMEOUT_SECONDS,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return self._unavailable(
                f"llama-fit-params exceeded its {self.TIMEOUT_SECONDS}-second timeout.",
                projector_included=projector_included,
            )
        except OSError as error:
            return self._unavailable(
                f"Could not start llama-fit-params: {error}",
                projector_included=projector_included,
            )

        if completed.returncode != 0:
            detail = (completed.stderr or completed.stdout or "").strip()
            if len(detail) > 1000:
                detail = detail[-1000:]
            return self._unavailable(
                "llama-fit-params failed"
                + (f": {detail}" if detail else f" (exit {completed.returncode})."),
                projector_included=projector_included,
            )

        rows = self._parse_rows(completed.stdout)
        if not rows:
            return self._unavailable(
                "llama-fit-params returned no parseable memory breakdown.",
                projector_included=projector_included,
            )
        if not any(row["component"] == "model" for row in rows):
            return self._unavailable(
                "llama-fit-params returned projector rows without a main-model "
                "memory breakdown.",
                projector_included=projector_included,
            )

        host_rows = [
            row for row in rows if row["device"].strip().lower() == "host"
        ]
        device_rows = [
            row for row in rows if row["device"].strip().lower() != "host"
        ]
        host_mb = sum(row["total_mb"] for row in host_rows)
        device_mb = sum(row["total_mb"] for row in device_rows)

        projector_rows = [
            row for row in rows if row["component"] == "mmproj"
        ]
        projector_host_mb = sum(
            row["total_mb"]
            for row in projector_rows
            if row["device"].strip().lower() == "host"
        )
        projector_device_mb = sum(
            row["total_mb"]
            for row in projector_rows
            if row["device"].strip().lower() != "host"
        )
        projector_included = (
            mmproj_path is None or bool(projector_rows)
        )

        warnings = []
        if mmproj_path is not None and not projector_rows:
            warnings.append(
                "llama-fit-params did not return a multimodal projector "
                "memory breakdown. The primary betterVRAMd admission "
                "estimate still includes its conservative projector "
                "file-size allowance."
            )
        warnings.append(
            "This is a no-allocation estimate, not measured runtime usage. "
            "Backend initialization may create a small driver/device context; "
            "model tensor weights are not allocated. Later execution-path "
            "allocations are not included, and betterVRAMd RAM/VRAM limits "
            "and reserves remain authoritative."
        )

        return {
            "available": True,
            "source": "llama.cpp no-allocation fit estimate",
            "kv_cache_placement": kv_cache_placement,
            "estimated_ram_mb": host_mb,
            "estimated_vram_mb": device_mb,
            "devices": rows,
            "projector_included": projector_included,
            "projector_estimated_ram_mb": (
                projector_host_mb if projector_rows else None
            ),
            "projector_estimated_vram_mb": (
                projector_device_mb if projector_rows else None
            ),
            "warnings": warnings,
        }
