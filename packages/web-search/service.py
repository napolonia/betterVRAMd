"""Package-owned SearXNG Service entrypoint for betterVRAMd.

The Toolbox supplies an application-owned data directory and an ephemeral
loopback port. This entrypoint writes the minimal local settings file and then
runs the Toolbox-installed SearXNG source tree in the current managed process.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import importlib
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import runpy
import secrets
import sys
import tempfile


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



@contextmanager
def _diagnostic_logging(data_dir: Path):
    """Route verbose SearXNG diagnostics to a private, bounded log file."""
    log_path = data_dir / "searxng.log"
    if log_path.is_symlink() or (log_path.exists() and not log_path.is_file()):
        raise RuntimeError("SearXNG diagnostic log must be a regular file.")

    handler = RotatingFileHandler(
        log_path,
        maxBytes=2 * 1024 * 1024,
        backupCount=2,
        encoding="utf-8",
    )
    try:
        os.chmod(log_path, 0o600)
    except OSError:
        handler.close()
        raise
    handler.setFormatter(logging.Formatter(
        "%(asctime)s %(levelname)s %(name)s: %(message)s"
    ))

    root = logging.getLogger()
    previous_handlers = tuple(root.handlers)
    previous_level = root.level
    for previous in previous_handlers:
        root.removeHandler(previous)
    root.addHandler(handler)
    root.setLevel(logging.DEBUG)
    try:
        yield log_path
    finally:
        root.removeHandler(handler)
        handler.flush()
        handler.close()
        for previous in previous_handlers:
            root.addHandler(previous)
        root.setLevel(previous_level)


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

    # SearXNG's SQLite cache defaults to tempfile.gettempdir() when no
    # explicit cache DB path is configured. The managed Service sandbox has
    # a private /tmp, but only its Toolbox-owned data directory is writable.
    # Route Python's temporary-file default there before importing SearXNG.
    data_directory = args.data_dir.resolve(strict=True)
    os.environ["TMPDIR"] = str(data_directory)
    tempfile.tempdir = str(data_directory)

    os.environ["SEARXNG_SETTINGS_PATH"] = str(settings_path)
    sys.path.insert(0, str(engine_root))

    # Importing SearXNG initializes its normal production settings without
    # enabling Werkzeug's development debugger/reloader. Replace its default
    # WARNING-only stderr logging with bounded DEBUG diagnostics in Service
    # data, so engine HTTP exceptions are available even while the process runs.
    importlib.import_module("searx")
    with _diagnostic_logging(data_directory):
        runpy.run_module("searx.webapp", run_name="__main__", alter_sys=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
