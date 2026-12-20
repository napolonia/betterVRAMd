"""Build validated .bvrplugin archives from declarative package source directories."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import stat
import tempfile
import urllib.request
from typing import Any
import zipfile

from .manifest import parse_manifest
from .python_lockfile_builder import PythonLockBuildError, build_python_provider_lock
from .package import (
    MAX_PACKAGE_ARCHIVE_BYTES,
    PackageInspectionError,
    inspect_package,
)


_EXCLUDED_DIRECTORIES = frozenset({
    ".git",
    ".venv",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".bvrplugin-runtime",
})
_EXCLUDED_FILES = frozenset({".DS_Store"})


class PackageBuildError(ValueError):
    """A package source tree cannot be safely turned into a .bvrplugin."""


@dataclass(frozen=True, slots=True)
class PackageBuildResult:
    path: Path
    plugin_id: str
    version: str
    file_count: int
    archive_size: int


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON object key {key!r}")
        result[key] = value
    return result


def _collect_source_files(source_root: Path) -> dict[str, Path]:
    files: dict[str, Path] = {}

    def visit(directory: Path, relative: PurePosixPath) -> None:
        try:
            with os.scandir(directory) as iterator:
                entries = sorted(iterator, key=lambda item: item.name)
        except OSError as exc:
            raise PackageBuildError(f"cannot read package source directory {directory}: {exc}") from exc

        for entry in entries:
            if entry.name in _EXCLUDED_FILES:
                continue
            path = Path(entry.path)
            member = relative / entry.name
            try:
                mode = path.lstat().st_mode
            except OSError as exc:
                raise PackageBuildError(f"cannot inspect package source member {member}: {exc}") from exc

            if stat.S_ISLNK(mode):
                raise PackageBuildError(f"symbolic links are not allowed in package sources: {member}")
            if stat.S_ISDIR(mode):
                if entry.name in _EXCLUDED_DIRECTORIES:
                    continue
                visit(path, member)
                continue
            if not stat.S_ISREG(mode):
                raise PackageBuildError(f"only regular files and directories are allowed: {member}")
            if path.suffix == ".pyc":
                continue

            member_name = member.as_posix()
            if member_name in files:
                raise PackageBuildError(f"duplicate package source path: {member_name}")
            files[member_name] = path

    visit(source_root, PurePosixPath())
    if "manifest.json" not in files:
        raise PackageBuildError("package source directory must contain a root manifest.json")
    return files


def _prepare_source_archive_hashes(raw: dict[str, Any]) -> None:
    """Resolve missing source archive digests before validating the build manifest."""
    components = raw.get("components")
    if not isinstance(components, list):
        return
    for component in components:
        if not isinstance(component, dict):
            continue
        providers = component.get("provides")
        if not isinstance(providers, list):
            continue
        for provider in providers:
            if not isinstance(provider, dict):
                continue
            provisioning = provider.get("provisioning")
            if not isinstance(provisioning, dict) or provisioning.get("strategy") != "managed-service-archive":
                continue
            archive = provisioning.get("archive")
            if not isinstance(archive, dict) or archive.get("sha256"):
                continue
            url = archive.get("url")
            if not isinstance(url, str) or not url.startswith("https://"):
                continue
            request = urllib.request.Request(
                url,
                headers={"User-Agent": "betterVRAMd-toolbox-package-builder"},
            )
            digest = hashlib.sha256()
            try:
                with urllib.request.urlopen(request) as response:
                    while True:
                        chunk = response.read(1024 * 1024)
                        if not chunk:
                            break
                        digest.update(chunk)
            except Exception as exc:
                raise PackageBuildError(
                    f"could not prepare hash for declared Service source archive {url}: {exc}"
                ) from exc
            archive["sha256"] = digest.hexdigest()


def _load_build_manifest(files: dict[str, Path]) -> dict[str, Any]:
    manifest_path = files["manifest.json"]
    try:
        raw = json.loads(
            manifest_path.read_text(encoding="utf-8"),
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=lambda value: (_ for _ in ()).throw(ValueError(
                f"non-standard JSON constant {value!r} is not allowed"
            )),
        )
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError, RecursionError) as exc:
        raise PackageBuildError(f"cannot read package manifest: {exc}") from exc

    if isinstance(raw, dict):
        _prepare_source_archive_hashes(raw)

    # Package authors may omit wheel digests in their source manifest. The
    # builder computes them from the exact wheel payload; the installed
    # manifest always contains the required SHA-256 value.
    if isinstance(raw, dict):
        components = raw.get("components")
        if isinstance(components, list):
            for component in components:
                if not isinstance(component, dict):
                    continue
                runtime = component.get("runtime")
                if not isinstance(runtime, dict):
                    continue
                wheels = runtime.get("wheels")
                if not isinstance(wheels, list):
                    continue
                for wheel in wheels:
                    if not isinstance(wheel, dict) or set(wheel) not in (
                        {"path"},
                        {"path", "sha256"},
                    ):
                        continue
                    wheel_path = wheel.get("path")
                    if not isinstance(wheel_path, str):
                        continue
                    source_file = files.get(wheel_path)
                    if source_file is None:
                        continue
                    if set(wheel) == {"path"}:
                        try:
                            wheel["sha256"] = hashlib.sha256(source_file.read_bytes()).hexdigest()
                        except OSError as exc:
                            raise PackageBuildError(
                                f"cannot hash declared runtime wheel {wheel_path}: {exc}"
                            ) from exc

    try:
        return parse_manifest(raw)
    except Exception as exc:
        raise PackageBuildError(f"package manifest is invalid: {exc}") from exc


def _prepare_python_provider_locks(
    manifest: dict[str, Any],
    files: dict[str, Path],
) -> dict[str, bytes]:
    """Generate declared provider lockfiles in the build output, not the source tree."""
    generated: dict[str, bytes] = {}
    for component in manifest.get("components", []):
        if not isinstance(component, dict):
            continue
        for provider in component.get("provides", []):
            if not isinstance(provider, dict) or provider.get("kind") != "python-runtime":
                continue
            provisioning = provider.get("provisioning")
            if not isinstance(provisioning, dict) or provisioning.get("strategy") != "python-wheel-set":
                continue
            lockfile = provisioning.get("lockfile")
            requirements = provisioning.get("requirements")
            if not isinstance(lockfile, str):
                raise PackageBuildError("Python provider declaration has no valid lockfile path")
            if requirements is None:
                # A prebuilt lockfile may be committed directly in the package source.
                if lockfile not in files:
                    raise PackageBuildError(
                        f"Python provider lockfile is missing and no requirements source was declared: {lockfile}"
                    )
                continue
            if not isinstance(requirements, str) or requirements not in files:
                raise PackageBuildError(
                    f"Python provider requirements file is missing from package source: {requirements}"
                )
            try:
                payload = build_python_provider_lock(files[requirements])
            except PythonLockBuildError as exc:
                raise PackageBuildError(
                    f"could not prepare Python provider lockfile {lockfile}: {exc}"
                ) from exc
            existing = generated.get(lockfile)
            if existing is not None and existing != payload:
                raise PackageBuildError(
                    f"multiple Python providers generate different contents for {lockfile}"
                )
            if lockfile in files:
                raise PackageBuildError(
                    f"generated provider lockfile conflicts with a source file: {lockfile}"
                )
            generated[lockfile] = payload
    return generated


def build_package(
    source_directory: str | os.PathLike[str],
    output_path: str | os.PathLike[str],
    *,
    overwrite: bool = False,
) -> PackageBuildResult:
    """Prepare declared provider artifacts and create a deterministic .bvrplugin."""
    source_input = Path(source_directory).expanduser()
    output = Path(output_path).expanduser()

    try:
        source_mode = source_input.lstat().st_mode
    except OSError as exc:
        raise PackageBuildError(f"package source directory does not exist: {source_input}") from exc
    if stat.S_ISLNK(source_mode) or not stat.S_ISDIR(source_mode):
        raise PackageBuildError("package source must be a real directory, not a symlink")
    source_root = source_input.resolve()

    if output.suffix.casefold() != ".bvrplugin":
        raise PackageBuildError("output filename must use the .bvrplugin extension")
    output_parent = output.parent.resolve()
    if not output_parent.is_dir():
        raise PackageBuildError(f"output directory does not exist: {output_parent}")
    output = output_parent / output.name
    try:
        output.relative_to(source_root)
    except ValueError:
        pass
    else:
        raise PackageBuildError("output file must be outside the package source directory")

    if output.exists() and not overwrite:
        raise PackageBuildError(f"output already exists (use --force to replace it): {output}")

    files = _collect_source_files(source_root)
    manifest = _load_build_manifest(files)
    generated_files = _prepare_python_provider_locks(manifest, files)
    manifest_bytes = (json.dumps(
        manifest, ensure_ascii=False, indent=2, sort_keys=True
    ) + "\n").encode("utf-8")

    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            prefix=f".{output.name}.",
            suffix=".tmp",
            dir=output_parent,
            delete=False,
        ) as temporary:
            temporary_path = Path(temporary.name)

        with zipfile.ZipFile(
            temporary_path,
            mode="w",
            compression=zipfile.ZIP_DEFLATED,
            compresslevel=9,
        ) as archive:
            members: list[tuple[str, Path | bytes | None]] = [("manifest.json", None)]
            members.extend(
                (name, path) for name, path in sorted(files.items()) if name != "manifest.json"
            )
            members.extend(sorted(generated_files.items()))
            for name, source in sorted(members, key=lambda item: item[0]):
                payload = (
                    manifest_bytes if source is None
                    else source if isinstance(source, bytes)
                    else source.read_bytes()
                )
                info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = (stat.S_IFREG | 0o644) << 16
                archive.writestr(info, payload, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)

        archive_size = temporary_path.stat().st_size
        if archive_size > MAX_PACKAGE_ARCHIVE_BYTES:
            raise PackageBuildError(
                f"built archive exceeds the {MAX_PACKAGE_ARCHIVE_BYTES}-byte package limit"
            )

        try:
            inspection = inspect_package(temporary_path)
        except PackageInspectionError as exc:
            location = f" at {exc.member}" if exc.member else ""
            raise PackageBuildError(
                f"built package failed installation-format validation ({exc.code}){location}: {exc}"
            ) from exc

        if output.exists() and not overwrite:
            raise PackageBuildError(f"output already exists (use --force to replace it): {output}")
        os.replace(temporary_path, output)
        temporary_path = None

        return PackageBuildResult(
            path=output,
            plugin_id=inspection.manifest["plugin"]["id"],
            version=inspection.manifest["plugin"]["version"],
            file_count=len(inspection.files),
            archive_size=archive_size,
        )
    except PackageBuildError:
        raise
    except (OSError, zipfile.BadZipFile, RuntimeError) as exc:
        raise PackageBuildError(f"could not build package: {exc}") from exc
    finally:
        if temporary_path is not None:
            try:
                temporary_path.unlink()
            except FileNotFoundError:
                pass


__all__ = ["PackageBuildError", "PackageBuildResult", "build_package"]
