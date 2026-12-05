"""Supplementary no-allocation memory estimates from the custom llama.cpp build."""

import os
import re
import subprocess
from pathlib import Path
from typing import Any


_MEMORY_ROW = re.compile(r"^(?P<device>.+?)\s+(?P<model>\d+)\s+(?P<context>\d+)\s+(?P<compute>\d+)\s*$")


class LlamaCppMemoryEstimator:
    """Run llama-fit-params in estimate-only mode without starting the worker."""

    TIMEOUT_SECONDS = 60

    def __init__(self, config):
        self.config = config

    def _executable(self) -> Path:
        configured = getattr(self.config, "llama_fit_params", None)
        if configured:
            return Path(configured).expanduser()
        return Path(self.config.llama_server).expanduser().with_name(
            "llama-fit-params"
        )

    @staticmethod
    def _unavailable(reason: str, *, projector_included: bool) -> dict[str, Any]:
        return {
            "available": False,
            "source": "llama.cpp no-allocation measurement",
            "estimated_ram_mb": None,
            "estimated_vram_mb": None,
            "devices": [],
            "projector_included": projector_included,
            "warnings": [reason],
        }

    @staticmethod
    def _parse_rows(output: str) -> list[dict[str, Any]]:
        rows = []
        for line in output.splitlines():
            match = _MEMORY_ROW.match(line.strip())
            if not match:
                continue
            row = match.groupdict()
            model_mb = int(row["model"])
            context_mb = int(row["context"])
            compute_mb = int(row["compute"])
            rows.append({
                "device": row["device"].strip(),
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
    ) -> dict[str, Any]:
        """Measure llama.cpp model/context buffers with no tensor allocation.

        The helper initializes llama.cpp's backend and reads model metadata,
        but uses llama.cpp's no-allocation model path. It does not start the
        inference worker or load model weights into RAM/VRAM.
        """
        projector_included = mmproj_path is None
        executable = self._executable()
        if not executable.is_file() or not os.access(executable, os.X_OK):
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

        command = [
            str(executable),
            "--model", str(model.resolve()),
            "--ctx-size", str(context_size),
            "--n-gpu-layers", str(gpu_layers),
            "--cache-type-k", "f16",
            "--cache-type-v", "f16",
            "--kv-offload",
            "--no-kv-unified",
            "--threads", str(self.config.threads),
            "--parallel", str(parallel_requests),
            "--fit-print", "on",
        ]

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

        host_rows = [
            row for row in rows if row["device"].strip().lower() == "host"
        ]
        device_rows = [
            row for row in rows if row["device"].strip().lower() != "host"
        ]
        host_mb = sum(row["total_mb"] for row in host_rows)
        device_mb = sum(row["total_mb"] for row in device_rows)

        warnings = []
        if not projector_included:
            warnings.append(
                "The llama.cpp breakdown does not include the associated "
                "multimodal projector; the betterVRAMd estimate accounts for "
                "the projector separately."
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
            "source": "llama.cpp no-allocation measurement",
            "estimated_ram_mb": host_mb,
            "estimated_vram_mb": device_mb,
            "devices": rows,
            "projector_included": projector_included,
            "warnings": warnings,
        }
