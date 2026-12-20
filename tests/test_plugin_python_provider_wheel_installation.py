from __future__ import annotations

import base64
import csv
import hashlib
import io
from pathlib import Path
import subprocess
import sys
import zipfile

import pytest

import vramd.plugins.python_provider_wheel_installation as installer
from vramd.plugins.python_artifact_cache import CachedPythonWheel
from vramd.plugins.python_lockfile import validate_python_lockfile
from vramd.plugins.python_provider_environment import StagedPythonEnvironment
from vramd.plugins.python_provider_wheel_installation import (
    PythonProviderWheelInstallationError,
    install_provider_wheel_set,
)


def make_wheel(distribution: str, files: dict[str, bytes], *, version: str = "1.0.0") -> bytes:
    dist_info = f"{distribution}-{version}.dist-info"
    payloads = dict(files)
    payloads[f"{dist_info}/METADATA"] = (
        f"Metadata-Version: 2.1\nName: {distribution.replace('_', '-')}\nVersion: {version}\n\n"
    ).encode()
    payloads[f"{dist_info}/WHEEL"] = (
        "Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\nTag: py3-none-any\n\n"
    ).encode()
    record = io.StringIO(newline="")
    writer = csv.writer(record, lineterminator="\n")
    for path, data in sorted(payloads.items()):
        digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode().rstrip("=")
        writer.writerow((path, f"sha256={digest}", str(len(data))))
    writer.writerow((f"{dist_info}/RECORD", "", ""))
    payloads[f"{dist_info}/RECORD"] = record.getvalue().encode()
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path, data in payloads.items():
            archive.writestr(path, data)
    return output.getvalue()


def make_stage(tmp_path: Path, wheels: list[tuple[str, bytes]]) -> StagedPythonEnvironment:
    purelib = tmp_path / "venv" / "lib" / "python3.14" / "site-packages"
    platlib = tmp_path / "venv" / "lib" / "python3.14" / "plat-site-packages"
    purelib.mkdir(parents=True)
    platlib.mkdir(parents=True)
    artifacts = []
    for name, payload in wheels:
        artifacts.append({
            "kind": "python-wheel",
            "name": name,
            "version": "1.0.0",
            "filename": f"{name}-1.0.0-py3-none-any.whl",
            "sha256": hashlib.sha256(payload).hexdigest(),
            "requires_python": None,
            "tags": ["py3-none-any"],
        })
    lockfile = validate_python_lockfile({
        "lock_version": 1,
        "source": "https://pypi.org",
        "artifacts": artifacts,
    })
    return StagedPythonEnvironment(
        provider_installation_id="provider_001",
        operation_id="operation_001",
        location_id="provider-001",
        path=tmp_path / "venv",
        python_executable=tmp_path / "venv" / "bin" / "python",
        purelib=purelib,
        platlib=platlib,
        lockfile=lockfile,
    )


class MemoryCache:
    def __init__(self, artifacts: dict[str, bytes]):
        self.artifacts = artifacts
        self.calls = []

    def get_or_acquire(self, artifact):
        self.calls.append(artifact.filename)
        payload = self.artifacts[artifact.filename]
        path = self._root / artifact.filename
        path.write_bytes(payload)
        return CachedPythonWheel(artifact, path, len(payload), artifact.sha256)

    def bind(self, root: Path):
        self._root = root
        return self


def test_installs_exact_multi_wheel_closure_and_preserves_dist_info(tmp_path: Path):
    first = make_wheel("alpha_pkg", {"alpha_pkg/__init__.py": b"VALUE = 11\n"})
    second = make_wheel("beta_pkg", {
        "beta_pkg/__init__.py": b"VALUE = 22\n",
        "beta_pkg-1.0.0.data/purelib/beta_pkg/data.txt": b"payload",
        "beta_pkg-1.0.0.data/platlib/beta_native.py": b"VALUE = 33\\n",
    })
    stage = make_stage(tmp_path, [("alpha_pkg", first), ("beta_pkg", second)])
    cache = MemoryCache({
        "alpha_pkg-1.0.0-py3-none-any.whl": first,
        "beta_pkg-1.0.0-py3-none-any.whl": second,
    }).bind(tmp_path / "cache")
    cache._root.mkdir()

    result = install_provider_wheel_set(stage, cache)

    assert result.wheel_count == 2
    assert result.file_count == 10
    assert (stage.purelib / "alpha_pkg" / "__init__.py").read_bytes() == b"VALUE = 11\n"
    assert (stage.purelib / "beta_pkg" / "data.txt").read_bytes() == b"payload"
    assert (stage.purelib / "alpha_pkg-1.0.0.dist-info" / "METADATA").is_file()
    assert (stage.platlib / "beta_native.py").read_bytes() == b"VALUE = 33\\n"
    imported = subprocess.run(
        [
            sys.executable,
            "-I",
            "-S",
            "-c",
            "import sys; sys.path[:0] = sys.argv[1:]; import alpha_pkg, beta_pkg; "
            "assert alpha_pkg.VALUE == 11 and beta_pkg.VALUE == 22",
            str(stage.purelib),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    assert imported.returncode == 0, imported.stderr
    assert cache.calls == [
        "alpha_pkg-1.0.0-py3-none-any.whl",
        "beta_pkg-1.0.0-py3-none-any.whl",
    ]


def test_rejects_cross_wheel_collisions_before_writing_any_file(tmp_path: Path):
    first = make_wheel("alpha_pkg", {"shared.py": b"alpha"})
    second = make_wheel("beta_pkg", {"shared.py": b"beta"})
    stage = make_stage(tmp_path, [("alpha_pkg", first), ("beta_pkg", second)])
    cache_root = tmp_path / "cache"
    cache_root.mkdir()
    cache = MemoryCache({
        "alpha_pkg-1.0.0-py3-none-any.whl": first,
        "beta_pkg-1.0.0-py3-none-any.whl": second,
    }).bind(cache_root)

    with pytest.raises(PythonProviderWheelInstallationError) as error:
        install_provider_wheel_set(stage, cache)

    assert error.value.code == "wheel_path_collision"
    assert list(stage.purelib.iterdir()) == []


def test_rehashes_cached_bytes_immediately_before_installation(tmp_path: Path):
    wheel = make_wheel("alpha_pkg", {"alpha_pkg/__init__.py": b"VALUE = 1\n"})
    stage = make_stage(tmp_path, [("alpha_pkg", wheel)])
    cache_root = tmp_path / "cache"
    cache_root.mkdir()
    changed = wheel + b"tampered"
    cache = MemoryCache({
        "alpha_pkg-1.0.0-py3-none-any.whl": changed,
    }).bind(cache_root)

    with pytest.raises(PythonProviderWheelInstallationError) as error:
        install_provider_wheel_set(stage, cache)

    assert error.value.code == "cache_digest_mismatch"
    assert list(stage.purelib.iterdir()) == []


def test_rejects_invalid_later_wheel_without_partial_installation(tmp_path: Path):
    first = make_wheel("alpha_pkg", {"alpha_pkg/__init__.py": b"VALUE = 1\n"})
    second = b"not a wheel"
    stage = make_stage(tmp_path, [("alpha_pkg", first), ("beta_pkg", second)])
    cache_root = tmp_path / "cache"
    cache_root.mkdir()
    cache = MemoryCache({
        "alpha_pkg-1.0.0-py3-none-any.whl": first,
        "beta_pkg-1.0.0-py3-none-any.whl": second,
    }).bind(cache_root)

    with pytest.raises(PythonProviderWheelInstallationError) as error:
        install_provider_wheel_set(stage, cache)

    assert error.value.code == "wheel_validation_failed"
    assert list(stage.purelib.iterdir()) == []


def test_enforces_aggregate_limits_before_writing(tmp_path: Path, monkeypatch):
    first = make_wheel("alpha_pkg", {"alpha_pkg/__init__.py": b"VALUE = 1\n"})
    stage = make_stage(tmp_path, [("alpha_pkg", first)])
    cache_root = tmp_path / "cache"
    cache_root.mkdir()
    cache = MemoryCache({
        "alpha_pkg-1.0.0-py3-none-any.whl": first,
    }).bind(cache_root)
    monkeypatch.setattr(installer, "MAX_RUNTIME_WHEEL_MEMBERS", 1)

    with pytest.raises(PythonProviderWheelInstallationError) as error:
        install_provider_wheel_set(stage, cache)

    assert error.value.code == "aggregate_member_limit"
    assert list(stage.purelib.iterdir()) == []


def test_reports_wheel_preparation_and_file_installation_progress(tmp_path: Path):
    wheel = make_wheel("alpha_pkg", {"alpha_pkg/__init__.py": b"VALUE = 1\\n"})
    stage = make_stage(tmp_path, [("alpha_pkg", wheel)])
    cache_root = tmp_path / "cache"
    cache_root.mkdir()
    cache = MemoryCache({
        "alpha_pkg-1.0.0-py3-none-any.whl": wheel,
    }).bind(cache_root)
    progress = []

    result = install_provider_wheel_set(stage, cache, progress_callback=progress.append)

    assert result.wheel_count == 1
    assert any("Acquiring and verifying Python wheel 1/1" in item for item in progress)
    assert any("Preparing verified wheel contents 1/1" in item for item in progress)
    assert any("Verified wheel contents prepared 1/1" in item for item in progress)
    assert any("Installing" in item and "Python package files" in item for item in progress)
