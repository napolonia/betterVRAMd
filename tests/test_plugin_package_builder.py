from __future__ import annotations

import base64
import csv
import hashlib
import io
import json
from pathlib import Path
import zipfile

import pytest

from vramd.plugins import inspect_package
from vramd.plugins.package_builder import PackageBuildError, build_package


def _manifest(*, runtime=None):
    component = {
        "id": "search",
        "type": "tool",
        "name": "Search",
        "description": "Search the web",
        "dependencies": [],
        "actions": [{
            "id": "query",
            "name": "Search",
            "description": "Search for a query",
            "permissions": ["network.search"],
        }],
    }
    if runtime is not None:
        component = {
            "id": "search-provider",
            "type": "integration",
            "name": "Search provider",
            "description": "MCP search provider",
            "dependencies": [],
            "integration_type": "mcp.stdio",
            "runtime": runtime,
        }
    return {
        "manifest_version": 1,
        "plugin": {"id": "sample.search", "name": "Sample Search", "version": "1.0.0"},
        "components": [component],
    }


def _write_source(root: Path, manifest: dict, **files: bytes) -> None:
    root.mkdir(parents=True)
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    for name, payload in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)


def _wheel_payload() -> bytes:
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


def test_build_package_creates_installable_bvrplugin(tmp_path):
    source = tmp_path / "source"
    _write_source(
        source,
        _manifest(),
        **{"src/tool.py": b"def run():\n    return 'ok'\n"},
    )
    output = tmp_path / "dist" / "sample-search.bvrplugin"
    output.parent.mkdir()

    result = build_package(source, output)
    inspected = inspect_package(output)

    assert result.path == output
    assert result.plugin_id == "sample.search"
    assert result.version == "1.0.0"
    assert result.file_count == 2
    assert {item.path for item in inspected.files} == {"manifest.json", "src/tool.py"}
    assert inspected.manifest["plugin"]["id"] == "sample.search"


def test_package_build_is_deterministic(tmp_path):
    source = tmp_path / "source"
    _write_source(source, _manifest(), **{"tool.py": b"print('hello')\n"})
    first = build_package(source, tmp_path / "first.bvrplugin")
    second = build_package(source, tmp_path / "second.bvrplugin")

    assert first.path.read_bytes() == second.path.read_bytes()


def test_package_builder_computes_omitted_integration_wheel_hash(tmp_path):
    source = tmp_path / "source"
    wheel = _wheel_payload()
    wheel_path = "wheels/example-1.2.3-py3-none-any.whl"
    runtime = {
        "kind": "python",
        "entrypoint": "src/server.py",
        "wheels": [{"path": wheel_path}],
    }
    _write_source(
        source,
        _manifest(runtime=runtime),
        **{"src/server.py": b"def main():\n    pass\n", wheel_path: wheel},
    )

    result = build_package(source, tmp_path / "search.bvrplugin")
    inspected = inspect_package(result.path)
    declaration = inspected.manifest["components"][0]["runtime"]["wheels"][0]

    assert declaration["sha256"] == hashlib.sha256(wheel).hexdigest()


def test_package_builder_hashes_managed_service_runtime_wheels(tmp_path):
    source = tmp_path / "source"
    wheel = _wheel_payload()
    wheel_path = "wheels/example-1.2.3-py3-none-any.whl"
    payload = _manifest()
    payload["components"] = [{
        "id": "searxng-engine",
        "type": "service",
        "name": "SearXNG engine",
        "description": "Package-managed local search engine",
        "dependencies": [],
        "runtime": {
            "kind": "python",
            "entrypoint": "searxng/__main__.py",
            "wheels": [{"path": wheel_path}],
        },
    }]
    _write_source(
        source,
        payload,
        **{"searxng/__main__.py": b"pass\n", wheel_path: wheel},
    )

    result = build_package(source, tmp_path / "search-engine.bvrplugin")
    inspected = inspect_package(result.path)
    declaration = inspected.manifest["components"][0]["runtime"]["wheels"][0]

    assert declaration["sha256"] == hashlib.sha256(wheel).hexdigest()



def test_package_builder_generates_declared_provider_lockfile_without_mutating_source(tmp_path, monkeypatch):
    import vramd.plugins.package_builder as builder

    payload = _manifest(runtime={"kind": "python", "entrypoint": "integration.py"})
    payload["manifest_version"] = 2
    payload["components"][0]["provides"] = [{
        "id": "org.example.search.python",
        "version": "1.0.0",
        "kind": "python-runtime",
        "coexistence": "side-by-side",
        "scope": "provider-isolated",
        "provisioning": {
            "strategy": "python-wheel-set",
            "lockfile": "locks/search.json",
            "requirements": "requirements.txt",
        },
    }]
    source = tmp_path / "source"
    _write_source(
        source,
        payload,
        **{
            "integration.py": b"pass\n",
            "requirements.txt": b"example==1.2.3\n",
        },
    )
    generated_lock = json.dumps({
        "lock_version": 1,
        "source": "https://pypi.org",
        "artifacts": [],
    }, indent=2, sort_keys=True).encode("utf-8")
    monkeypatch.setattr(builder, "build_python_provider_lock", lambda _path: generated_lock)

    result = build_package(source, tmp_path / "search.bvrplugin")
    inspected = inspect_package(result.path)

    assert "locks/search.json" in {item.path for item in inspected.files}
    assert not (source / "locks").exists()



def test_package_builder_prepares_missing_service_archive_digest(tmp_path, monkeypatch):
    import vramd.plugins.package_builder as builder

    archive_bytes = b"pinned source archive"
    monkeypatch.setattr(
        builder.urllib.request,
        "urlopen",
        lambda *_args, **_kwargs: io.BytesIO(archive_bytes),
    )
    raw = {
        "components": [{
            "provides": [{
                "kind": "service",
                "provisioning": {
                    "strategy": "managed-service-archive",
                    "archive": {
                        "url": "https://example.invalid/source.tar.gz",
                        "revision": "abcdef1234567",
                        "strip_prefix": "source-abcdef",
                    },
                },
            }],
        }],
    }

    builder._prepare_source_archive_hashes(raw)

    assert raw["components"][0]["provides"][0]["provisioning"]["archive"]["sha256"] == hashlib.sha256(archive_bytes).hexdigest()



def test_web_search_workspace_builds_with_generated_provider_artifacts(tmp_path, monkeypatch):
    import vramd.plugins.package_builder as builder

    workspace = Path(__file__).resolve().parents[1] / "packages" / "web-search"
    lock_payload = json.dumps({
        "lock_version": 1,
        "source": "https://pypi.org",
        "artifacts": [],
    }, indent=2, sort_keys=True).encode("utf-8")
    monkeypatch.setattr(builder, "build_python_provider_lock", lambda _path: lock_payload)
    # The workspace now pins this archive digest in its source manifest.
    # The builder must preserve the pin instead of fetching/re-hashing it.
    result = build_package(workspace, tmp_path / "web-search.bvrplugin")
    inspected = inspect_package(result.path)

    assert inspected.manifest["plugin"]["id"] == "web.search"
    assert inspected.manifest["plugin"]["version"] == "0.2.5"
    assert {"locks/searxng-engine.json", "locks/searxng-mcp.json"} <= {
        item.path for item in inspected.files
    }
    service_provider = inspected.manifest["components"][2]["provides"][0]
    source_manifest = json.loads((workspace / "manifest.json").read_text(encoding="utf-8"))
    source_archive = source_manifest["components"][2]["provides"][0]["provisioning"]["archive"]
    assert service_provider["provisioning"]["archive"]["sha256"] == source_archive["sha256"]

    generated_version = service_provider["provisioning"]["archive"]["generated_files"][0]
    assert generated_version["path"] == "searx/version_frozen.py"
    assert generated_version["content"] == (
        'VERSION_STRING = "2026.12.18+d370bd3"\n'
        "VERSION_TAG = VERSION_STRING\n"
        'DOCKER_TAG = "2026.12.18-d370bd3"\n'
        'GIT_URL = "https://github.com/searxng/searxng"\n'
        'GIT_BRANCH = "archive"\n'
    )
    assert generated_version["sha256"] == hashlib.sha256(
        generated_version["content"].encode("utf-8")
    ).hexdigest()


def test_package_builder_rejects_missing_manifest_and_invalid_manifest(tmp_path):
    source = tmp_path / "missing"
    source.mkdir()
    with pytest.raises(PackageBuildError, match="root manifest.json"):
        build_package(source, tmp_path / "missing.bvrplugin")

    invalid = tmp_path / "invalid"
    _write_source(invalid, {"manifest_version": 999})
    with pytest.raises(PackageBuildError, match="manifest is invalid"):
        build_package(invalid, tmp_path / "invalid.bvrplugin")


def test_package_builder_rejects_symlinked_source_files(tmp_path):
    source = tmp_path / "source"
    _write_source(source, _manifest(), **{"tool.py": b"pass\n"})
    target = tmp_path / "outside.py"
    target.write_text("pass\n", encoding="utf-8")
    (source / "linked.py").symlink_to(target)

    with pytest.raises(PackageBuildError, match="symbolic links"):
        build_package(source, tmp_path / "linked.bvrplugin")


def test_package_builder_requires_bvrplugin_extension_and_explicit_overwrite(tmp_path):
    source = tmp_path / "source"
    _write_source(source, _manifest(), **{"tool.py": b"pass\n"})

    with pytest.raises(PackageBuildError, match="extension"):
        build_package(source, tmp_path / "package.zip")

    output = tmp_path / "package.bvrplugin"
    build_package(source, output)
    with pytest.raises(PackageBuildError, match="already exists"):
        build_package(source, output)

    replacement = build_package(source, output, overwrite=True)
    assert replacement.path == output


def test_package_builder_preserves_manifest_v2_provider_requirements(tmp_path):
    payload = _manifest()
    payload["manifest_version"] = 2
    payload["components"][0]["requires"] = [{
        "id": "workspace-files",
        "provider": "org.bettervramd.capability.files.readonly",
        "version": ">=1.0.0 <2.0.0",
        "kind": "application-capability",
        "scopes": ["application"],
        "selection": "reuse-compatible",
    }]
    source = tmp_path / "source"
    _write_source(source, payload, **{"tool.py": b"def run(): return None\n"})

    result = build_package(source, tmp_path / "sample.bvrplugin")
    inspected = inspect_package(result.path)

    assert inspected.manifest["manifest_version"] == 2
    assert inspected.manifest["components"][0]["requires"][0]["id"] == "workspace-files"
