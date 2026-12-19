from __future__ import annotations

import base64
import csv
import hashlib
import io
from pathlib import Path
import zipfile

import pytest

from vramd.plugins.runtime_materialization import (
    RuntimeMaterializationError,
    materialize_runtime_wheels,
)


def make_wheel(
    distribution="sample_pkg",
    version="1.0.0",
    files=None,
    *,
    tag="py3-none-any",
):
    dist_info = f"{distribution}-{version}.dist-info"
    payloads = dict(files or {"sample_pkg/__init__.py": b"VALUE = 1\n"})
    payloads[f"{dist_info}/METADATA"] = (
        f"Metadata-Version: 2.1\nName: {distribution.replace('_', '-')}\nVersion: {version}\n\n"
    ).encode()
    payloads[f"{dist_info}/WHEEL"] = (
        f"Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\nTag: {tag}\n\n"
    ).encode()
    record = io.StringIO(newline="")
    writer = csv.writer(record, lineterminator="\n")
    for path, data in sorted(payloads.items()):
        digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode()
        writer.writerow((path, f"sha256={digest}", str(len(data))))
    writer.writerow((f"{dist_info}/RECORD", "", ""))
    payloads[f"{dist_info}/RECORD"] = record.getvalue().encode()
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path, data in payloads.items():
            archive.writestr(path, data)
    return output.getvalue()


def stage_package(tmp_path: Path, wheels: list[tuple[str, bytes]]):
    root = tmp_path / "package"
    root.mkdir()
    declarations = []
    for path, data in wheels:
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        declarations.append({"path": path, "sha256": hashlib.sha256(data).hexdigest()})
    return root, {"wheels": declarations}


def test_materializes_valid_wheel_into_private_package_local_dependencies(tmp_path: Path):
    name = "sample_pkg-1.0.0-py3-none-any.whl"
    data = make_wheel()
    package, runtime = stage_package(tmp_path, [(f"wheels/{name}", data)])

    result = materialize_runtime_wheels(package, runtime, plugin_id="sample.plugin")

    assert result == package / ".bvrplugin-runtime" / "dependencies"
    assert (result / "sample_pkg" / "__init__.py").read_bytes() == b"VALUE = 1\n"
    assert (result / "sample_pkg-1.0.0.dist-info" / "METADATA").is_file()
    assert not (result / "wheels").exists()


def test_maps_only_purelib_and_platlib_data_into_dependency_root(tmp_path: Path):
    name = "sample_pkg-1.0.0-py3-none-any.whl"
    data = make_wheel(files={
        "sample_pkg-1.0.0.data/purelib/sample_pkg/__init__.py": b"VALUE = 2\n",
    })
    package, runtime = stage_package(tmp_path, [(f"wheels/{name}", data)])

    result = materialize_runtime_wheels(package, runtime, plugin_id="sample.plugin")

    assert (result / "sample_pkg" / "__init__.py").read_bytes() == b"VALUE = 2\n"


def test_rejects_staged_wheel_hash_change(tmp_path: Path):
    name = "sample_pkg-1.0.0-py3-none-any.whl"
    package, runtime = stage_package(tmp_path, [(f"wheels/{name}", make_wheel())])
    (package / "wheels" / name).write_bytes(b"changed")

    with pytest.raises(RuntimeMaterializationError) as caught:
        materialize_runtime_wheels(package, runtime, plugin_id="sample.plugin")

    assert caught.value.code == "runtime_wheel_hash_mismatch"
    assert not (package / ".bvrplugin-runtime").exists()


def test_rejects_dependency_path_collisions_across_wheels(tmp_path: Path):
    first_name = "first_pkg-1.0.0-py3-none-any.whl"
    second_name = "second_pkg-1.0.0-py3-none-any.whl"
    first = make_wheel("first_pkg", files={"shared.py": b"first"})
    second = make_wheel("second_pkg", files={"shared.py": b"second"})
    package, runtime = stage_package(
        tmp_path,
        [(f"wheels/{first_name}", first), (f"wheels/{second_name}", second)],
    )

    with pytest.raises(RuntimeMaterializationError) as caught:
        materialize_runtime_wheels(package, runtime, plugin_id="sample.plugin")

    assert caught.value.code == "runtime_path_collision"


def test_rejects_file_directory_collisions_before_creating_runtime(tmp_path: Path):
    first_name = "first_pkg-1.0.0-py3-none-any.whl"
    second_name = "second_pkg-1.0.0-py3-none-any.whl"
    first = make_wheel("first_pkg", files={"shared": b"file"})
    second = make_wheel("second_pkg", files={"shared/child.py": b"child"})
    package, runtime = stage_package(
        tmp_path,
        [(f"wheels/{first_name}", first), (f"wheels/{second_name}", second)],
    )

    with pytest.raises(RuntimeMaterializationError) as caught:
        materialize_runtime_wheels(package, runtime, plugin_id="sample.plugin")

    assert caught.value.code == "runtime_path_collision"
    assert not (package / ".bvrplugin-runtime").exists()


def test_rejects_symlinked_runtime_destination(tmp_path: Path):
    name = "sample_pkg-1.0.0-py3-none-any.whl"
    package, runtime = stage_package(tmp_path, [(f"wheels/{name}", make_wheel())])
    runtime_root = package / ".bvrplugin-runtime"
    outside = tmp_path / "outside"
    outside.mkdir()
    try:
        runtime_root.symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are unavailable")

    with pytest.raises(RuntimeMaterializationError) as caught:
        materialize_runtime_wheels(package, runtime, plugin_id="sample.plugin")

    assert caught.value.code == "runtime_unsafe_directory"
    assert list(outside.iterdir()) == []


def test_empty_wheel_inventory_creates_an_empty_package_local_dependency_root(tmp_path: Path):
    package = tmp_path / "package"
    package.mkdir()

    result = materialize_runtime_wheels(package, {"wheels": []}, plugin_id="sample.plugin")

    assert result == package / ".bvrplugin-runtime" / "dependencies"
    assert result.is_dir()
    assert list(result.iterdir()) == []
