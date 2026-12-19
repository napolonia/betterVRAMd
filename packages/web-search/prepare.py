"""Prepare the Web Search package and its provider lock files.

Upstream component source is included in the package. Python dependency wheels
are resolved and hashed here, but are not bundled: Toolbox fetches them into
separate, reusable provider environments during installation.
"""
from __future__ import annotations

from email import message_from_bytes
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import tarfile
import tempfile
from urllib.request import Request, urlopen
import zipfile


ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parents[1]))

from vramd.plugins.wheel_validation import parse_wheel_filename

ENGINE_REPOSITORY = "searxng/searxng"
ENGINE_COMMIT = "d370bd309721f54f4548c93c13fc2161153c4634"
WRAPPER_REPOSITORY = "danchev/searXNG"
WRAPPER_COMMIT = "7d22476b84374896ac1e0ec4745dae9a25ec512f"
MAX_SOURCE_ARCHIVE_BYTES = 100 * 1024 * 1024


class PreparationError(RuntimeError):
    """The Web Search package could not be prepared."""


def _download_source(repository: str, commit: str) -> bytes:
    url = f"https://codeload.github.com/{repository}/tar.gz/{commit}"
    request = Request(url, headers={"User-Agent": "betterVRAMd-package-builder"})
    try:
        with urlopen(request, timeout=90) as response:
            payload = response.read(MAX_SOURCE_ARCHIVE_BYTES + 1)
    except Exception as exc:
        raise PreparationError(f"Could not download pinned source {repository}@{commit}: {exc}") from exc
    if len(payload) > MAX_SOURCE_ARCHIVE_BYTES:
        raise PreparationError(f"Pinned source archive for {repository} exceeds the size limit.")
    return payload


def _copy_archive_tree(payload: bytes, source_prefix: str, destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    try:
        archive = tarfile.open(fileobj=__import__("io").BytesIO(payload), mode="r:gz")
    except (tarfile.TarError, OSError) as exc:
        raise PreparationError("A downloaded upstream source archive is invalid.") from exc
    found = False
    with archive:
        for member in archive.getmembers():
            path = PurePosixPath(member.name)
            if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
                raise PreparationError("Upstream source archive contains an unsafe path.")
            if len(path.parts) < 2 or path.parts[1] != source_prefix:
                continue
            relative = PurePosixPath(*path.parts[2:])
            if not relative.parts:
                continue
            target = destination.joinpath(*relative.parts)
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
                found = True
                continue
            if not member.isfile() or member.issym() or member.islnk():
                raise PreparationError("Upstream source archive contains a non-regular source entry.")
            target.parent.mkdir(parents=True, exist_ok=True)
            source = archive.extractfile(member)
            if source is None:
                raise PreparationError("Could not read an upstream source file.")
            with source, target.open("wb") as output:
                shutil.copyfileobj(source, output)
            found = True
    if not found or not any(destination.iterdir()):
        raise PreparationError(f"Expected upstream source directory {source_prefix!r} was not found.")


def _copy_license(payload: bytes, destination: Path) -> None:
    with tarfile.open(fileobj=__import__("io").BytesIO(payload), mode="r:gz") as archive:
        matches = [
            item for item in archive.getmembers()
            if PurePosixPath(item.name).name == "LICENSE"
            and len(PurePosixPath(item.name).parts) == 2
        ]
        if len(matches) != 1 or not matches[0].isfile():
            raise PreparationError("Could not find an upstream license file.")
        source = archive.extractfile(matches[0])
        if source is None:
            raise PreparationError("Could not read an upstream license file.")
        with source, destination.open("wb") as output:
            shutil.copyfileobj(source, output)


def _resolve_runtime(python: Path, requirements: Path, report_path: Path) -> list[tuple[str, str]]:
    command = [
        str(python), "-m", "pip", "install", "--dry-run", "--ignore-installed",
        "--only-binary=:all:", "--disable-pip-version-check", "--report",
        str(report_path), "-r", str(requirements),
    ]
    try:
        subprocess.run(command, cwd=ROOT, check=True)
    except subprocess.CalledProcessError as exc:
        raise PreparationError(
            f"Could not resolve a complete binary-wheel runtime from {requirements.name}. "
            "No dependencies were installed."
        ) from exc
    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
        return sorted({
            (str(item["metadata"]["name"]), str(item["metadata"]["version"]))
            for item in report["install"]
        }, key=lambda item: (item[0].casefold(), item[1]))
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise PreparationError("pip did not produce a valid dependency-resolution report.") from exc


def _wheel_metadata(path: Path) -> tuple[str | None, list[str]]:
    with zipfile.ZipFile(path) as archive:
        metadata_files = [
            name for name in archive.namelist()
            if name.endswith(".dist-info/METADATA") and name.count("/") == 1
        ]
        if len(metadata_files) != 1:
            raise PreparationError(f"Wheel {path.name} has no unique METADATA file.")
        metadata = message_from_bytes(archive.read(metadata_files[0]))
    parsed = parse_wheel_filename(path.name)
    return metadata.get("Requires-Python"), list(parsed.tags)


def _download_and_lock(
    python: Path, resolved: list[tuple[str, str]], lock_path: Path
) -> None:
    with tempfile.TemporaryDirectory(prefix="bettervramd-wheel-set-") as temporary:
        wheel_dir = Path(temporary)
        for name, version in resolved:
            command = [
                str(python), "-m", "pip", "download", "--no-deps",
                "--only-binary=:all:", "--disable-pip-version-check",
                "--dest", str(wheel_dir), f"{name}=={version}",
            ]
            try:
                subprocess.run(command, cwd=ROOT, check=True)
            except subprocess.CalledProcessError as exc:
                raise PreparationError(f"Could not download {name}=={version} as a wheel.") from exc
        wheels = sorted(wheel_dir.glob("*.whl"), key=lambda item: item.name.casefold())
        if len(wheels) != len(resolved):
            raise PreparationError(
                f"Expected {len(resolved)} wheels for {lock_path.name}, downloaded {len(wheels)}."
            )
        artifacts = []
        for wheel in wheels:
            parsed = parse_wheel_filename(wheel.name)
            requires_python, tags = _wheel_metadata(wheel)
            artifacts.append({
                "kind": "python-wheel",
                "name": parsed.distribution,
                "version": parsed.version,
                "filename": wheel.name,
                "sha256": hashlib.sha256(wheel.read_bytes()).hexdigest(),
                "requires_python": requires_python,
                "tags": list(tags),
            })
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock = {"lock_version": 1, "source": "https://pypi.org", "artifacts": artifacts}
    lock_path.write_text(json.dumps(lock, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _manifest() -> dict:
    integration_provider = "org.bettervramd.web-search.integration"
    service_provider = "org.bettervramd.web-search.engine"
    integration_python = "org.bettervramd.web-search.integration-python"
    service_python = "org.bettervramd.web-search.engine-python"
    return {
        "manifest_version": 2,
        "plugin": {"id": "web.search", "name": "Web Search", "version": "0.2.0"},
        "components": [
            {
                "id": "web-search",
                "type": "tool",
                "name": "Web Search",
                "description": "Search the web through the package-managed local SearXNG engine.",
                "dependencies": [{"plugin_id": "web.search", "component_id": "searxng-mcp"}],
                "provides": [],
                "requires": [{
                    "id": "search-integration",
                    "provider": integration_provider,
                    "version": ">=1.0.0 <2.0.0",
                    "kind": "integration",
                    "scopes": ["package"],
                    "selection": "reuse-compatible",
                    "optional": False,
                }],
                "actions": [{
                    "id": "search",
                    "name": "Search the web",
                    "description": "Search the web and return matching result titles, URLs, and snippets.",
                    "permissions": ["network.search"],
                    "input_schema": {
                        "type": "object",
                        "properties": {
                            "query": {"type": "string", "minLength": 1, "maxLength": 2000},
                            "categories": {"type": "array", "items": {"type": "string"}},
                            "engines": {"type": "array", "items": {"type": "string"}},
                            "language": {"type": "string"},
                            "max_results": {"type": "integer", "minimum": 1, "maximum": 100},
                            "time_range": {"type": "string", "enum": ["day", "week", "month", "year"]},
                        },
                        "required": ["query"],
                        "additionalProperties": False,
                    },
                }],
            },
            {
                "id": "searxng-mcp",
                "type": "integration",
                "name": "SearXNG MCP Integration",
                "description": "Local MCP STDIO wrapper connected to the package-managed SearXNG Service.",
                "dependencies": [{"plugin_id": "web.search", "component_id": "searxng-engine"}],
                "integration_type": "mcp.stdio",
                "runtime": {"kind": "python", "entrypoint": "integration.py"},
                "provides": [
                    {
                        "id": integration_provider, "version": "1.0.0", "kind": "integration",
                        "coexistence": "side-by-side", "scope": "package",
                        "instances": {"cardinality": "single", "sharing": "shared"},
                        "provisioning": {"strategy": "package-payload"},
                    },
                    {
                        "id": integration_python, "version": "1.0.0", "kind": "python-runtime",
                        "coexistence": "side-by-side", "scope": "provider-isolated",
                        "provisioning": {"strategy": "python-wheel-set", "lockfile": "locks/searxng-mcp.json"},
                    },
                ],
                "requires": [
                    {
                        "id": "searxng-service", "provider": service_provider,
                        "version": ">=1.0.0 <2.0.0", "kind": "service",
                        "scopes": ["service-instance"], "selection": "reuse-compatible",
                        "optional": False,
                    },
                    {
                        "id": "mcp-python-runtime", "provider": integration_python,
                        "version": "=1.0.0", "kind": "python-runtime",
                        "scopes": ["provider-isolated"], "selection": "reuse-compatible",
                        "optional": False,
                    },
                ],
            },
            {
                "id": "searxng-engine",
                "type": "service",
                "name": "SearXNG Engine Service",
                "description": "Package-managed local SearXNG HTTP search engine.",
                "dependencies": [],
                "runtime": {"kind": "python", "entrypoint": "service.py"},
                "provides": [
                    {
                        "id": service_provider, "version": "1.0.0", "kind": "service",
                        "coexistence": "side-by-side", "scope": "service-instance",
                        "instances": {"cardinality": "multiple", "sharing": "shared"},
                        "provisioning": {"strategy": "managed-service"},
                    },
                    {
                        "id": service_python, "version": "1.0.0", "kind": "python-runtime",
                        "coexistence": "side-by-side", "scope": "provider-isolated",
                        "provisioning": {"strategy": "python-wheel-set", "lockfile": "locks/searxng-engine.json"},
                    },
                ],
                "requires": [{
                    "id": "engine-python-runtime", "provider": service_python,
                    "version": "=1.0.0", "kind": "python-runtime",
                    "scopes": ["provider-isolated"], "selection": "reuse-compatible",
                    "optional": False,
                }],
            },
        ],
    }


def prepare(python_executable: str | os.PathLike[str] = sys.executable) -> Path:
    python = Path(python_executable).resolve(strict=True)
    if not python.is_file():
        raise PreparationError("The selected Python executable is not a regular file.")
    generated = (
        ROOT / "engine", ROOT / "searxng", ROOT / "licenses", ROOT / "locks",
        ROOT / "manifest.json", ROOT / "resolved-runtime.txt",
    )
    for path in generated:
        if path.is_symlink():
            raise PreparationError(f"Refusing to replace generated symlink: {path}")
        if path.is_dir():
            shutil.rmtree(path)
        elif path.exists():
            path.unlink()

    engine_archive = _download_source(ENGINE_REPOSITORY, ENGINE_COMMIT)
    wrapper_archive = _download_source(WRAPPER_REPOSITORY, WRAPPER_COMMIT)
    _copy_archive_tree(engine_archive, "searx", ROOT / "engine" / "searx")
    _copy_archive_tree(wrapper_archive, "searxng", ROOT / "searxng")
    licenses = ROOT / "licenses"
    licenses.mkdir()
    _copy_license(engine_archive, licenses / "searxng-engine-LICENSE")
    _copy_license(wrapper_archive, licenses / "searxng-mcp-LICENSE")

    frozen_version = (
        '# SPDX-License-Identifier: AGPL-3.0-or-later\n'
        'VERSION_STRING = "2026.12.18+d370bd3"\n'
        'VERSION_TAG = "2026.12.18+d370bd3"\n'
        'DOCKER_TAG = "2026.12.18-d370bd3"\n'
        'GIT_URL = "https://github.com/searxng/searxng"\n'
        'GIT_BRANCH = "master"\n'
    )
    (ROOT / "engine" / "searx" / "version_frozen.py").write_text(frozen_version, encoding="utf-8")

    engine_requirements = ROOT / "requirements-engine.txt"
    integration_requirements = ROOT / "requirements-integration.txt"
    with tempfile.TemporaryDirectory(prefix="bettervramd-web-search-") as temporary:
        temp = Path(temporary)
        engine_report, integration_report = temp / "engine-report.json", temp / "integration-report.json"
        engine = _resolve_runtime(python, engine_requirements, engine_report)
        integration = _resolve_runtime(python, integration_requirements, integration_report)
    _download_and_lock(python, engine, ROOT / "locks" / "searxng-engine.json")
    _download_and_lock(python, integration, ROOT / "locks" / "searxng-mcp.json")
    manifest = _manifest()
    (ROOT / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (ROOT / "resolved-runtime.txt").write_text(
        "SearXNG engine:\n" + "\n".join(f"{n}=={v}" for n, v in engine)
        + "\n\nSearXNG MCP Integration:\n" + "\n".join(f"{n}=={v}" for n, v in integration) + "\n",
        encoding="utf-8",
    )
    return ROOT / "manifest.json"


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser(description="Prepare Web Search source and provider lock files.")
    parser.add_argument("--python", default=sys.executable, help="Python 3.14 interpreter used by betterVRAMd.")
    args = parser.parse_args()
    manifest = prepare(args.python)
    print(f"Prepared Web Search package source: {ROOT}")
    print(f"Generated manifest: {manifest}")
    print("Generated two independent Python provider lock files.")
    print("Next: run the betterVRAMd toolbox package command to build the .bvrplugin.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except PreparationError as exc:
        print(f"Web Search preparation failed: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
