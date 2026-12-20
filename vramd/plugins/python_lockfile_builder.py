"""Build hash-pinned Python provider lockfiles from declared requirements inputs.

This runs only as part of package creation. Installation consumes the resulting
lockfile and remains responsible for acquiring provider wheels.
"""
from __future__ import annotations

from email.parser import BytesParser
import hashlib
import json
import re
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

from .python_lockfile import PYPI_INDEX_URL, TARGET_PYTHON_VERSION
from .wheel_validation import parse_wheel_filename


class PythonLockBuildError(ValueError):
    """A declared Python provider runtime could not be resolved into a lock."""


def build_python_provider_lock(
    requirements_path: Path,
    *,
    python_executable: str | None = None,
) -> bytes:
    """Resolve binary wheels and return a validated-format, hash-pinned lock."""
    if not requirements_path.is_file():
        raise PythonLockBuildError(
            f"declared requirements file is not a regular file: {requirements_path.name}"
        )
    python = python_executable or sys.executable
    with tempfile.TemporaryDirectory(prefix="bettervramd-provider-lock-") as temporary:
        temp = Path(temporary)
        report_path = temp / "resolution.json"
        resolve_command = [
            python, "-m", "pip", "install", "--dry-run", "--ignore-installed",
            "--only-binary=:all:", "--python-version", ".".join(map(str, TARGET_PYTHON_VERSION)),
            "--index-url", "https://pypi.org/simple",
            "--disable-pip-version-check", "--report",
            str(report_path), "-r", str(requirements_path),
        ]
        try:
            subprocess.run(resolve_command, check=True)
        except (OSError, subprocess.CalledProcessError) as exc:
            raise PythonLockBuildError(
                f"could not resolve binary-wheel dependencies from {requirements_path.name}: {exc}"
            ) from exc
        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
            resolved = sorted({
                (str(item["metadata"]["name"]), str(item["metadata"]["version"]))
                for item in report["install"]
            }, key=lambda item: (item[0].casefold(), item[1]))
        except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise PythonLockBuildError("pip did not produce a valid dependency-resolution report") from exc

        wheel_dir = temp / "wheels"
        wheel_dir.mkdir()
        for name, version in resolved:
            command = [
                python, "-m", "pip", "download", "--no-deps", "--only-binary=:all:",
                "--disable-pip-version-check", "--python-version", ".".join(map(str, TARGET_PYTHON_VERSION)),
                "--index-url", "https://pypi.org/simple", "--dest", str(wheel_dir),
                f"{name}=={version}",
            ]
            try:
                subprocess.run(command, check=True)
            except (OSError, subprocess.CalledProcessError) as exc:
                raise PythonLockBuildError(
                    f"could not acquire wheel metadata for {name}=={version}: {exc}"
                ) from exc

        wheel_paths = sorted(wheel_dir.glob("*.whl"), key=lambda item: item.name.casefold())
        if len(wheel_paths) != len(resolved):
            raise PythonLockBuildError(
                f"resolved {len(resolved)} distributions but acquired {len(wheel_paths)} wheels"
            )

        artifacts = []
        for wheel_path in wheel_paths:
            try:
                parsed = parse_wheel_filename(wheel_path.name)
                with zipfile.ZipFile(wheel_path) as archive:
                    metadata_paths = [
                        name for name in archive.namelist()
                        if name.endswith(".dist-info/METADATA") and name.count("/") == 1
                    ]
                    if len(metadata_paths) != 1:
                        raise ValueError("wheel has no unique top-level METADATA")
                    metadata = BytesParser().parsebytes(archive.read(metadata_paths[0]))
                if (
                    re.sub(r"[-_.]+", "-", metadata.get("Name", "")).lower()
                    != parsed.distribution
                    or metadata.get("Version") != parsed.version
                ):
                    raise ValueError("wheel filename and metadata identity differ")
                artifacts.append({
                    "kind": "python-wheel",
                    "name": parsed.distribution,
                    "version": parsed.version,
                    "filename": wheel_path.name,
                    "sha256": hashlib.sha256(wheel_path.read_bytes()).hexdigest(),
                    "requires_python": metadata.get("Requires-Python"),
                    "tags": list(parsed.tags),
                })
            except Exception as exc:
                raise PythonLockBuildError(
                    f"could not inspect resolved wheel {wheel_path.name}: {exc}"
                ) from exc

    lock = {
        "lock_version": 1,
        "source": PYPI_INDEX_URL,
        "artifacts": sorted(artifacts, key=lambda item: (item["name"], item["version"], item["filename"])),
    }
    return (json.dumps(lock, indent=2, sort_keys=True) + "\n").encode("utf-8")


__all__ = ["PythonLockBuildError", "build_python_provider_lock"]
