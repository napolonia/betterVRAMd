from __future__ import annotations

import base64
import csv
import hashlib
import io
import zipfile

import pytest

from vramd.plugins.wheel_validation import (
    MAX_WHEEL_EXPANDED_BYTES,
    MAX_WHEEL_MEMBER_BYTES,
    MAX_WHEEL_MEMBERS,
    WheelValidationError,
    validate_wheel,
)


def make_wheel(
    filename="sample_pkg-1.0.0-py3-none-any.whl",
    *,
    extra_files=None,
    tag="py3-none-any",
    record_hash="sha256",
    record_padding=True,
):
    dist_info = "sample_pkg-1.0.0.dist-info"
    files = {
        "sample_pkg/__init__.py": b"VALUE = 1\n",
        f"{dist_info}/METADATA": b"Metadata-Version: 2.1\nName: sample-pkg\nVersion: 1.0.0\n\n",
        f"{dist_info}/WHEEL": (
            "Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\n"
            f"Tag: {tag}\n\n"
        ).encode(),
    }
    files.update(extra_files or {})
    record = io.StringIO(newline="")
    writer = csv.writer(record, lineterminator="\n")
    for path, payload in sorted(files.items()):
        digest = base64.urlsafe_b64encode(
            hashlib.new(record_hash, payload).digest()
        ).decode()
        if not record_padding:
            digest = digest.rstrip("=")
        writer.writerow((path, f"{record_hash}={digest}", str(len(payload))))
    writer.writerow((f"{dist_info}/RECORD", "", ""))
    files[f"{dist_info}/RECORD"] = record.getvalue().encode()
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path, payload in files.items():
            archive.writestr(path, payload)
    return output.getvalue()


def wheel_error(data, filename, code):
    with pytest.raises(WheelValidationError) as caught:
        validate_wheel(data, filename)
    assert caught.value.code == code
    return caught.value


def test_valid_pure_python_wheel_is_inspected_without_executing_it():
    filename = "sample_pkg-1.0.0-py3-none-any.whl"
    result = validate_wheel(make_wheel(filename), filename)
    assert result.distribution == "sample-pkg"
    assert result.version == "1.0.0"
    assert result.tags == ("py3-none-any",)
    assert result.members == 4


def test_accepts_highly_compressible_member_within_expanded_size_budget():
    filename = "sample_pkg-1.0.0-py3-none-any.whl"
    payload = b"x" * (2 * 1024 * 1024)
    result = validate_wheel(
        make_wheel(filename, extra_files={"sample_pkg/data.txt": payload}),
        filename,
    )
    assert result.expanded_bytes >= len(payload)


def test_accepts_native_cpython_314_and_compatible_abi3_linux_wheels():
    native_tag = "cp314-cp314-manylinux_2_17_x86_64"
    native_name = f"sample_pkg-1.0.0-{native_tag}.whl"
    native = validate_wheel(make_wheel(native_name, tag=native_tag), native_name)
    assert native.tags == (native_tag,)

    abi3_tag = "cp39-abi3-manylinux_2_17_x86_64"
    abi3_name = f"sample_pkg-1.0.0-{abi3_tag}.whl"
    abi3 = validate_wheel(make_wheel(abi3_name, tag=abi3_tag), abi3_name)
    assert abi3.tags == (abi3_tag,)


def test_rejects_non_wheel_filename_and_incompatible_runtime_tag():
    wheel_error(make_wheel(), "sample_pkg-1.0.0.zip", "wheel_filename_invalid")
    incompatible = "sample_pkg-1.0.0-cp313-cp313-manylinux_2_17_x86_64.whl"
    wheel_error(
        make_wheel(incompatible, tag="cp313-cp313-manylinux_2_17_x86_64"),
        incompatible,
        "wheel_incompatible",
    )


def test_rejects_wheel_filename_and_dist_info_identity_mismatch():
    wheel_error(
        make_wheel(),
        "different_pkg-1.0.0-py3-none-any.whl",
        "wheel_identity_mismatch",
    )


def test_rejects_mismatched_metadata_tag():
    filename = "sample_pkg-1.0.0-py3-none-any.whl"
    wheel_error(
        make_wheel(filename, tag="cp314-cp314-manylinux_2_17_x86_64"),
        filename,
        "wheel_tag_metadata_mismatch",
    )


def test_rejects_pth_startup_customization():
    filename = "sample_pkg-1.0.0-py3-none-any.whl"
    wheel_error(
        make_wheel(filename, extra_files={"sample.pth": b"import os; os.system('x')"}),
        filename,
        "wheel_startup_customization",
    )


def test_allows_normal_package_directories_named_scripts_bin_and_headers():
    filename = "sample_pkg-1.0.0-py3-none-any.whl"
    result = validate_wheel(
        make_wheel(filename, extra_files={
            "sample_pkg/scripts/helper.py": b"VALUE = 1\n",
            "sample_pkg/bin/helper.py": b"VALUE = 2\n",
            "sample_pkg/headers/example.h": b"#define VALUE 1\n",
        }),
        filename,
    )
    assert result.distribution == "sample-pkg"


def test_rejects_unsupported_wheel_data_schemes():
    filename = "sample_pkg-1.0.0-py3-none-any.whl"
    wheel_error(
        make_wheel(filename, extra_files={
            "sample_pkg-1.0.0.data/scripts/launch": b"#!/bin/sh\n"
        }),
        filename,
        "wheel_data_scheme_unsupported",
    )


def test_rejects_record_hash_tampering():
    filename = "sample_pkg-1.0.0-py3-none-any.whl"
    data = make_wheel(filename)
    with zipfile.ZipFile(io.BytesIO(data), "r") as source:
        entries = {name: source.read(name) for name in source.namelist()}
    entries["sample_pkg/__init__.py"] = b"VALUE = 2\n"
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for path, payload in entries.items():
            archive.writestr(path, payload)
    wheel_error(output.getvalue(), filename, "wheel_record_integrity_mismatch")


def test_wheel_archive_member_count_has_an_independent_bound():
    filename = "sample_pkg-1.0.0-py3-none-any.whl"
    dist_info = "sample_pkg-1.0.0.dist-info"
    files = {
        f"sample_pkg/data-{index}.txt": b"x"
        for index in range(MAX_WHEEL_MEMBERS)
    }
    files.update({
        f"{dist_info}/METADATA": b"Metadata-Version: 2.1\nName: sample-pkg\nVersion: 1.0.0\n\n",
        f"{dist_info}/WHEEL": b"Wheel-Version: 1.0\nTag: py3-none-any\n",
        f"{dist_info}/RECORD": b"",
    })
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for path, payload in files.items():
            archive.writestr(path, payload)
    wheel_error(output.getvalue(), filename, "wheel_member_count")


def test_single_wheel_member_can_use_the_full_wheel_expanded_size_budget():
    assert MAX_WHEEL_EXPANDED_BYTES > 64 * 1024 * 1024
    assert MAX_WHEEL_MEMBER_BYTES == MAX_WHEEL_EXPANDED_BYTES


@pytest.mark.parametrize("algorithm", ["sha384", "sha512"])
def test_accepts_stronger_standard_record_hash_algorithms(algorithm):
    filename = "sample_pkg-1.0.0-py3-none-any.whl"
    result = validate_wheel(
        make_wheel(filename, record_hash=algorithm),
        filename,
    )
    assert result.distribution == "sample-pkg"


def test_rejects_weak_record_hash_algorithms():
    filename = "sample_pkg-1.0.0-py3-none-any.whl"
    wheel_error(
        make_wheel(filename, record_hash="sha1"),
        filename,
        "wheel_record_hash_invalid",
    )


def test_accepts_unpadded_urlsafe_record_hashes():
    filename = "sample_pkg-1.0.0-py3-none-any.whl"
    result = validate_wheel(
        make_wheel(filename, record_padding=False),
        filename,
    )
    assert result.distribution == "sample-pkg"
