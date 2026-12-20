from __future__ import annotations

import base64
import csv
import hashlib
import io
import json
import zipfile

import pytest

from vramd.plugins import PackageInspectionError, inspect_package
from vramd.plugins.package import (
    MAX_PACKAGE_FILE_BYTES,
    MAX_PACKAGE_MANIFEST_BYTES,
    PackageFile,
)
from vramd.plugins.python_lockfile import MAX_PYTHON_LOCKFILE_BYTES, PYPI_INDEX_URL


def valid_manifest() -> bytes:
    return json.dumps({
        "manifest_version": 1,
        "plugin": {"id": "sample.plugin", "name": "Sample", "version": "1.0.0"},
        "components": [{
            "id": "search",
            "type": "tool",
            "name": "Search",
            "description": "Search the web",
            "dependencies": [],
            "actions": [{
                "id": "query",
                "name": "Search query",
                "description": "Run a search",
                "permissions": ["network.search"],
            }],
        }],
    }).encode("utf-8")


def make_package(members: list[tuple[str, bytes]], *, compression=zipfile.ZIP_DEFLATED) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=compression) as archive:
        for name, payload in members:
            archive.writestr(name, payload)
    return buffer.getvalue()


def make_wheel_payload() -> bytes:
    dist_info = "example-1.2.3.dist-info"
    files = {
        "example/__init__.py": b"VALUE = 1\n",
        f"{dist_info}/METADATA": b"Metadata-Version: 2.1\nName: example\nVersion: 1.2.3\n\n",
        f"{dist_info}/WHEEL": b"Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\nTag: py3-none-any\n\n",
    }
    record = io.StringIO(newline="")
    writer = csv.writer(record, lineterminator="\n")
    for path, payload in sorted(files.items()):
        digest = base64.urlsafe_b64encode(hashlib.sha256(payload).digest()).decode("ascii")
        writer.writerow((path, f"sha256={digest}", str(len(payload))))
    writer.writerow((f"{dist_info}/RECORD", "", ""))
    files[f"{dist_info}/RECORD"] = record.getvalue().encode("utf-8")
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path, payload in files.items():
            archive.writestr(path, payload)
    return output.getvalue()


def package_error(source, code: str) -> PackageInspectionError:
    # The public API accepts paths and seekable binary streams, not raw bytes.
    if isinstance(source, (bytes, bytearray)):
        source = io.BytesIO(source)
    with pytest.raises(PackageInspectionError) as caught:
        inspect_package(source)
    assert caught.value.code == code
    return caught.value


def integration_manifest(*, entrypoint="src/server.py", wheel_path="wheels/example-1.2.3-py3-none-any.whl", wheel_hash=None):
    return {
        "manifest_version": 1,
        "plugin": {"id": "sample.plugin", "name": "Sample", "version": "1.0.0"},
        "components": [{
            "id": "search-provider",
            "type": "integration",
            "name": "Search provider",
            "description": "MCP-backed search provider",
            "dependencies": [],
            "integration_type": "mcp.stdio",
            "runtime": {
                "kind": "python",
                "entrypoint": entrypoint,
                "wheels": [] if wheel_path is None else [{
                    "path": wheel_path,
                    "sha256": wheel_hash or hashlib.sha256(b"wheel-payload").hexdigest(),
                }],
            },
        }],
    }


def test_integration_runtime_entrypoint_and_wheel_inventory_are_verified():
    wheel_path = "wheels/example-1.2.3-py3-none-any.whl"
    wheel_bytes = make_wheel_payload()
    payload = integration_manifest(wheel_hash=hashlib.sha256(wheel_bytes).hexdigest())
    package = make_package([
        ("manifest.json", json.dumps(payload).encode("utf-8")),
        ("src/server.py", b"print('ready')"),
        (wheel_path, wheel_bytes),
    ])

    result = inspect_package(io.BytesIO(package))

    assert result.manifest["components"][0]["runtime"]["entrypoint"] == "src/server.py"


def test_integration_runtime_entrypoint_must_exist_and_be_non_empty():
    payload = integration_manifest(wheel_path=None)
    missing = make_package([("manifest.json", json.dumps(payload).encode("utf-8"))])
    error = package_error(io.BytesIO(missing), "integration_runtime_entrypoint_missing")
    assert error.member == "src/server.py"

    empty = make_package([
        ("manifest.json", json.dumps(payload).encode("utf-8")),
        ("src/server.py", b""),
    ])
    error = package_error(io.BytesIO(empty), "integration_runtime_entrypoint_empty")
    assert error.member == "src/server.py"


def test_integration_runtime_wheel_must_exist_and_match_sha256():
    wheel_path = "wheels/example-1.2.3-py3-none-any.whl"
    payload = integration_manifest()
    missing = make_package([
        ("manifest.json", json.dumps(payload).encode("utf-8")),
        ("src/server.py", b"print('ready')"),
    ])
    error = package_error(io.BytesIO(missing), "runtime_wheel_missing")
    assert error.member == wheel_path

    wrong_hash = make_package([
        ("manifest.json", json.dumps(payload).encode("utf-8")),
        ("src/server.py", b"print('ready')"),
        (wheel_path, b"different-wheel-payload"),
    ])
    error = package_error(io.BytesIO(wrong_hash), "runtime_wheel_hash_mismatch")
    assert error.member == wheel_path


def test_declared_runtime_wheel_is_structurally_validated_after_hash_check():
    wheel_path = "wheels/example-1.2.3-py3-none-any.whl"
    invalid_wheel = b"not a wheel archive"
    payload = integration_manifest(wheel_hash=hashlib.sha256(invalid_wheel).hexdigest())
    package = make_package([
        ("manifest.json", json.dumps(payload).encode("utf-8")),
        ("src/server.py", b"print('ready')"),
        (wheel_path, invalid_wheel),
    ])
    error = package_error(package, "runtime_wheel_invalid")
    assert error.member == wheel_path


def test_runtime_entrypoint_must_exist_as_non_empty_package_file():
    payload = json.loads(valid_manifest())
    payload["runtime"] = {"kind": "python", "entrypoint": "src/main.py"}
    package = make_package([
        ("manifest.json", json.dumps(payload).encode("utf-8")),
        ("src/main.py", b"print('ready')"),
    ])
    result = inspect_package(io.BytesIO(package))
    assert result.manifest["runtime"]["entrypoint"] == "src/main.py"

    missing = make_package([("manifest.json", json.dumps(payload).encode("utf-8"))])
    error = package_error(io.BytesIO(missing), "runtime_entrypoint_missing")
    assert error.member == "src/main.py"

    empty = make_package([
        ("manifest.json", json.dumps(payload).encode("utf-8")),
        ("src/main.py", b""),
    ])
    error = package_error(io.BytesIO(empty), "runtime_entrypoint_empty")
    assert error.member == "src/main.py"


def test_inspects_valid_package_and_returns_sorted_inventory():
    source = make_package([
        ("z-last.txt", b"last"),
        ("manifest.json", valid_manifest()),
        ("assets/icon.svg", b"<svg/>"),
    ])

    result = inspect_package(io.BytesIO(source))

    assert result.manifest["plugin"]["id"] == "sample.plugin"
    assert result.files == (
        PackageFile("assets/icon.svg", 6, zipfile.crc32(b"<svg/>")),
        PackageFile("manifest.json", len(valid_manifest()), zipfile.crc32(valid_manifest())),
        PackageFile("z-last.txt", 4, zipfile.crc32(b"last")),
    )


def test_inspection_accepts_a_filesystem_path(tmp_path):
    path = tmp_path / "sample.bvrplugin"
    path.write_bytes(make_package([("manifest.json", valid_manifest())]))

    result = inspect_package(path)

    assert result.manifest["plugin"]["name"] == "Sample"


def test_caller_stream_stays_open_and_original_position_is_restored():
    source = io.BytesIO(b"prefix" + make_package([("manifest.json", valid_manifest())]))
    source.seek(3)

    inspect_package(source)

    assert not source.closed
    assert source.tell() == 3


def test_caller_stream_position_is_restored_after_failure():
    source = io.BytesIO(b"prefix" + b"not a zip")
    source.seek(2)

    package_error(source, "invalid_zip")

    assert not source.closed
    assert source.tell() == 2


def test_rejects_non_seekable_and_text_streams():
    class NonSeekable(io.BytesIO):
        def seekable(self):
            return False

    package_error(NonSeekable(b"anything"), "invalid_source")
    package_error(io.StringIO("not binary"), "invalid_source")


def test_rejects_non_zip_input():
    package_error(io.BytesIO(b"not a zip archive"), "invalid_zip")


def test_requires_exactly_one_root_manifest():
    package_error(make_package([("payload.txt", b"x")]), "manifest_count")

    # Nested manifest.json files are ordinary payload; only the root manifest
    # is authoritative for the package.
    result = inspect_package(io.BytesIO(make_package([
        ("manifest.json", valid_manifest()),
        ("nested/manifest.json", b"payload"),
    ])))
    assert "nested/manifest.json" in {item.path for item in result.files}


def test_rejects_invalid_manifest_and_retains_structured_issues():
    error = package_error(
        make_package([("manifest.json", b'{"manifest_version": 1}')]),
        "manifest_invalid",
    )

    assert error.member == "manifest.json"
    assert error.manifest_issues


@pytest.mark.parametrize("member", [
    "../escape.txt",
    "/absolute.txt",
    "C:/drive.txt",
    r"folder\\escape.txt",
    "folder//empty.txt",
    "folder/./dot.txt",
    "folder/../parent.txt",
    "CON.txt",
    "trailing./name.txt",
])
def test_rejects_unsafe_member_paths(member):
    package_error(
        make_package([("manifest.json", valid_manifest()), (member, b"x")]),
        "invalid_member_path",
    )


def test_rejects_casefold_duplicate_paths():
    package_error(make_package([
        ("manifest.json", valid_manifest()),
        ("Assets/Icon.txt", b"a"),
        ("assets/icon.txt", b"b"),
    ]), "duplicate_member")


def test_rejects_unicode_normalization_duplicate_paths():
    package_error(make_package([
        ("manifest.json", valid_manifest()),
        ("caf\u00e9.txt", b"a"),
        ("cafe\u0301.txt", b"b"),
    ]), "duplicate_member")


def test_rejects_file_directory_prefix_conflict():
    package_error(make_package([
        ("manifest.json", valid_manifest()),
        ("assets", b"file"),
        ("assets/icon.txt", b"child"),
    ]), "member_path_conflict")


def test_accepts_highly_compressible_package_member_within_total_size_budget():
    package = make_package([
        ("manifest.json", valid_manifest()),
        ("assets/repetitive.txt", b"x" * (2 * 1024 * 1024)),
    ])
    result = inspect_package(io.BytesIO(package))
    assert any(item.path == "assets/repetitive.txt" for item in result.files)


def test_accepts_single_package_file_larger_than_old_per_file_cap():
    payload = (bytes(range(256)) * 80_000)
    package = make_package([
        ("manifest.json", valid_manifest()),
        ("assets/large-authored-file.bin", payload),
    ])
    result = inspect_package(io.BytesIO(package))
    large_file = next(item for item in result.files if item.path == "assets/large-authored-file.bin")
    assert large_file.size == len(payload)


def test_rejects_oversized_regular_member_from_directory_metadata():
    # The limit is checked before reading/decompressing the member payload.
    buffer = io.BytesIO()
    info = zipfile.ZipInfo("large.bin")
    info.file_size = MAX_PACKAGE_FILE_BYTES + 1
    info.compress_size = 1
    info.CRC = 0
    info.compress_type = zipfile.ZIP_STORED
    # Build a small archive then patch the central-directory size field.
    buffer.write(make_package([("manifest.json", valid_manifest()), ("large.bin", b"x")]))
    raw = bytearray(buffer.getvalue())
    filename = b"large.bin"
    name_offset = raw.find(filename)
    central = raw.rfind(b"PK\x01\x02")
    assert central >= 0
    name_length = int.from_bytes(raw[central + 28:central + 30], "little")
    assert raw[central + 46:central + 46 + name_length] == filename
    raw[central + 24:central + 28] = (MAX_PACKAGE_FILE_BYTES + 1).to_bytes(4, "little")
    package_error(io.BytesIO(raw), "member_too_large")


def test_rejects_manifest_larger_than_manifest_limit():
    oversized = b" " * (MAX_PACKAGE_MANIFEST_BYTES + 1)
    package_error(
        make_package([("manifest.json", oversized)], compression=zipfile.ZIP_STORED),
        "manifest_too_large",
    )


def test_corrupt_member_crc_is_rejected():
    raw = bytearray(make_package([
        ("manifest.json", valid_manifest()),
        ("payload.bin", b"payload-data"),
    ]))
    # Alter the central-directory CRC for payload.bin. The payload remains
    # decompressible, so zipfile must detect the mismatch when reading to EOF.
    filename = b"payload.bin"
    central = raw.rfind(b"PK\x01\x02")
    assert central >= 0
    name_length = int.from_bytes(raw[central + 28:central + 30], "little")
    assert raw[central + 46:central + 46 + name_length] == filename
    raw[central + 16] ^= 0x01

    error = package_error(io.BytesIO(raw), "member_read_failed")
    assert error.member == "payload.bin"


def test_source_archive_bytes_are_not_modified():
    original = make_package([("manifest.json", valid_manifest()), ("payload.txt", b"keep")])
    source = io.BytesIO(original)

    inspect_package(source)

    assert source.getvalue() == original



def test_accepts_packages_with_bundled_runtime_entry_counts_over_legacy_limit():
    members = [("manifest.json", valid_manifest())]
    members.extend((f"runtime/module_{index:03d}.py", b"") for index in range(300))

    result = inspect_package(io.BytesIO(make_package(members)))

    assert len(result.files) == 301


def test_inspects_manifest_v2_provider_requirements_without_resolving_them():
    payload = json.loads(valid_manifest())
    payload["manifest_version"] = 2
    payload["components"][0]["requires"] = [{
        "id": "workspace-files",
        "provider": "org.bettervramd.capability.files.readonly",
        "version": ">=1.0.0 <2.0.0",
        "kind": "application-capability",
        "scopes": ["application"],
        "selection": "reuse-compatible",
    }]
    package = make_package([
        ("manifest.json", json.dumps(payload).encode("utf-8")),
        ("tool.py", b"def run(): return None\n"),
    ])

    result = inspect_package(io.BytesIO(package))

    assert result.manifest["manifest_version"] == 2
    assert result.manifest["components"][0]["requires"][0]["provider"] == "org.bettervramd.capability.files.readonly"


def valid_python_lockfile():
    return json.dumps({
        "lock_version": 1,
        "source": PYPI_INDEX_URL,
        "artifacts": [],
    }).encode("utf-8")


def _manifest_with_python_runtime_provider(lockfile="locks/runtime.json"):
    return {
        "manifest_version": 2,
        "plugin": {"id": "sample.service", "name": "Sample Service", "version": "1.0.0"},
        "components": [{
            "id": "engine",
            "type": "service",
            "name": "Engine",
            "description": "Managed engine",
            "dependencies": [],
            "runtime": {"kind": "python", "entrypoint": "engine/main.py", "wheels": []},
            "provides": [{
                "id": "org.example.engine.runtime",
                "version": "1.0.0",
                "kind": "python-runtime",
                "coexistence": "side-by-side",
                "scope": "provider-isolated",
                "provisioning": {
                    "strategy": "python-wheel-set",
                    "lockfile": lockfile,
                },
            }],
        }],
    }


def test_provider_runtime_lockfile_must_exist_in_package():
    payload = _manifest_with_python_runtime_provider()
    package = make_package([
        ("manifest.json", json.dumps(payload).encode("utf-8")),
        ("engine/main.py", b"pass\n"),
    ])
    error = package_error(package, "provider_lockfile_missing")
    assert error.member == "locks/runtime.json"


def test_provider_runtime_lockfile_must_be_non_empty():
    payload = _manifest_with_python_runtime_provider()
    package = make_package([
        ("manifest.json", json.dumps(payload).encode("utf-8")),
        ("engine/main.py", b"pass\n"),
        ("locks/runtime.json", b""),
    ])
    error = package_error(package, "provider_lockfile_empty")
    assert error.member == "locks/runtime.json"


def test_provider_runtime_lockfile_is_included_in_package_inventory():
    payload = _manifest_with_python_runtime_provider()
    package = make_package([
        ("manifest.json", json.dumps(payload).encode("utf-8")),
        ("engine/main.py", b"pass\n"),
        ("locks/runtime.json", valid_python_lockfile()),
    ])

    result = inspect_package(io.BytesIO(package))

    assert "locks/runtime.json" in {item.path for item in result.files}



def test_provider_runtime_lockfile_must_be_valid_versioned_json():
    payload = _manifest_with_python_runtime_provider()
    package = make_package([
        ("manifest.json", json.dumps(payload).encode("utf-8")),
        ("engine/main.py", b"pass\\n"),
        ("locks/runtime.json", b'{"lock_version":1}'),
    ])
    error = package_error(package, "provider_lockfile_invalid")
    assert error.member == "locks/runtime.json"


def test_provider_runtime_lockfile_size_is_bounded():
    payload = _manifest_with_python_runtime_provider()
    package = make_package([
        ("manifest.json", json.dumps(payload).encode("utf-8")),
        ("engine/main.py", b"pass\\n"),
        ("locks/runtime.json", b" " * (MAX_PYTHON_LOCKFILE_BYTES + 1)),
    ], compression=zipfile.ZIP_STORED)
    error = package_error(package, "provider_lockfile_too_large")
    assert error.member == "locks/runtime.json"
