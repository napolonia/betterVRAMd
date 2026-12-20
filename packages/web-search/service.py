"""Package-owned SearXNG Service entrypoint for betterVRAMd.

The Toolbox supplies an application-owned data directory and an ephemeral
loopback port. This entrypoint writes the minimal local settings file and then
runs the Toolbox-installed SearXNG source tree in the current managed process.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import runpy
import secrets
import sys
import tempfile
import types


def _load_or_create_secret(data_dir: Path) -> str:
    secret_path = data_dir / "secret.key"
    if secret_path.is_symlink():
        raise RuntimeError("SearXNG secret file must not be a symbolic link.")
    if secret_path.exists():
        if not secret_path.is_file():
            raise RuntimeError("SearXNG secret path is not a regular file.")
        secret = secret_path.read_text(encoding="ascii").strip()
        if len(secret) != 64 or any(char not in "0123456789abcdef" for char in secret):
            raise RuntimeError("SearXNG secret file is invalid.")
        return secret

    secret = secrets.token_hex(32)
    descriptor = os.open(secret_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="ascii") as stream:
        stream.write(secret + "\n")
        stream.flush()
        os.fsync(stream.fileno())
    return secret


def write_local_settings(data_dir: Path, port: int) -> Path:
    """Create/update SearXNG settings for one loopback-only service instance."""
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        raise ValueError("SearXNG port must be between 1 and 65535.")
    if not data_dir.is_absolute() or data_dir.is_symlink() or not data_dir.is_dir():
        raise ValueError("SearXNG data directory must be an existing absolute directory.")
    secret = _load_or_create_secret(data_dir)
    settings = (
        "use_default_settings: true\n"
        "general:\n"
        "  debug: false\n"
        "  instance_name: betterVRAMd\n"
        "search:\n"
        "  formats:\n"
        "    - html\n"
        "    - json\n"
        "server:\n"
        f"  port: {port}\n"
        '  bind_address: "127.0.0.1"\n'
        "  limiter: false\n"
        f'  secret_key: "{secret}"\n'
    )
    destination = data_dir / "settings.yml"
    if destination.is_symlink():
        raise RuntimeError("SearXNG settings file must not be a symbolic link.")
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=".settings-", suffix=".tmp", dir=data_dir
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(settings)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary_name, destination)
    except Exception:
        try:
            os.unlink(temporary_name)
        except FileNotFoundError:
            pass
        raise
    return destination


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the package-managed SearXNG engine.")
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--engine-dir", type=Path, required=True)
    args = parser.parse_args(argv)

    engine_root = args.engine_dir
    if not engine_root.is_absolute() or engine_root.is_symlink() or not engine_root.is_dir():
        raise RuntimeError("Toolbox-managed SearXNG engine source is missing or unsafe.")
    engine_root = engine_root.resolve(strict=True)
    settings_path = write_local_settings(args.data_dir, args.port)
    os.environ["SEARXNG_SETTINGS_PATH"] = str(settings_path)
    sys.path.insert(0, str(engine_root))

    # The engine is installed from a pinned source archive, not a Git
    # checkout. SearXNG otherwise falls back to running `git show` while
    # importing searx.version, which is unavailable in the Service sandbox.
    # Supply the same frozen metadata that its archive build generates.
    frozen_version = types.ModuleType("searx.version_frozen")
    frozen_version.VERSION_STRING = "2026.12.18+d370bd3"
    frozen_version.VERSION_TAG = frozen_version.VERSION_STRING
    frozen_version.DOCKER_TAG = "2026.12.18-d370bd3"
    frozen_version.GIT_URL = "https://github.com/searxng/searxng"
    frozen_version.GIT_BRANCH = "archive"
    sys.modules["searx.version_frozen"] = frozen_version

    runpy.run_module("searx.webapp", run_name="__main__", alter_sys=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
