from __future__ import annotations

import importlib.util
import logging
from pathlib import Path

import pytest


_ENTRYPOINT = (
    Path(__file__).resolve().parents[1]
    / "packages"
    / "web-search"
    / "service.py"
)
_SPEC = importlib.util.spec_from_file_location("web_search_service", _ENTRYPOINT)
assert _SPEC is not None and _SPEC.loader is not None
_SERVICE = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_SERVICE)


def test_service_settings_are_loopback_only_and_enable_json_search(tmp_path):
    settings = _SERVICE.write_local_settings(tmp_path, 43127)
    content = settings.read_text(encoding="utf-8")

    assert "use_default_settings: true" in content
    assert "bind_address: \"127.0.0.1\"" in content
    assert "port: 43127" in content
    assert "    - json" in content
    assert "limiter: false" in content
    secret = (tmp_path / "secret.key").read_text(encoding="ascii").strip()
    assert len(secret) == 64
    assert f'secret_key: "{secret}"' in content
    assert settings.stat().st_mode & 0o777 == 0o600 or settings.stat().st_mode & 0o777 == 0o644


def test_service_settings_preserve_secret_but_refresh_dynamic_port(tmp_path):
    _SERVICE.write_local_settings(tmp_path, 43127)
    secret_before = (tmp_path / "secret.key").read_text(encoding="ascii")
    settings = _SERVICE.write_local_settings(tmp_path, 43128)
    secret_after = (tmp_path / "secret.key").read_text(encoding="ascii")

    assert secret_after == secret_before
    assert "port: 43128" in settings.read_text(encoding="utf-8")


@pytest.mark.parametrize("port", [0, 65536, True, "43127"])
def test_service_settings_reject_invalid_port(tmp_path, port):
    with pytest.raises(ValueError, match="port"):
        _SERVICE.write_local_settings(tmp_path, port)


def test_service_settings_require_existing_real_data_directory(tmp_path):
    with pytest.raises(ValueError, match="existing absolute directory"):
        _SERVICE.write_local_settings(tmp_path / "missing", 43127)


def test_service_settings_reject_secret_symlink(tmp_path):
    target = tmp_path / "target"
    target.write_text("0" * 64, encoding="ascii")
    (tmp_path / "secret.key").symlink_to(target)

    with pytest.raises(RuntimeError, match="symbolic link"):
        _SERVICE.write_local_settings(tmp_path, 43127)


def test_service_settings_reject_settings_symlink(tmp_path):
    target = tmp_path / "target"
    target.write_text("not settings", encoding="utf-8")
    (tmp_path / "settings.yml").symlink_to(target)

    with pytest.raises(RuntimeError, match="symbolic link"):
        _SERVICE.write_local_settings(tmp_path, 43127)


def test_service_main_uses_toolbox_managed_engine_source(tmp_path, monkeypatch):
    engine_root = tmp_path / "searxng-source"
    engine_root.mkdir()
    data_root = tmp_path / "service-data"
    data_root.mkdir()
    observed = {}
    
    def run_module(module, *, run_name, alter_sys):
        observed.update(module=module, run_name=run_name, alter_sys=alter_sys)
        logging.getLogger("searx.engines").debug(
            "duckduckgo diagnostic: HTTP connection error"
        )

    monkeypatch.setattr(
        _SERVICE.importlib, "import_module",
        lambda module: observed.update(imported=module),
    )
    monkeypatch.setattr(_SERVICE.runpy, "run_module", run_module)
    monkeypatch.setattr(
        _SERVICE.sys,
        "argv",
        ["service.py"],
    )
    monkeypatch.setattr(_SERVICE.sys, "path", list(_SERVICE.sys.path))
    monkeypatch.setattr(_SERVICE.os, "environ", dict(_SERVICE.os.environ))
    monkeypatch.setattr(_SERVICE.tempfile, "tempdir", None)

    result = _SERVICE.main([
        "--port", "43127",
        "--data-dir", str(data_root),
        "--engine-dir", str(engine_root),
    ])

    assert result == 0
    assert observed == {
        "imported": "searx",
        "module": "searx.webapp",
        "run_name": "__main__",
        "alter_sys": True,
    }
    diagnostic_log = data_root / "searxng.log"
    assert "duckduckgo diagnostic: HTTP connection error" in diagnostic_log.read_text(
        encoding="utf-8"
    )
    assert diagnostic_log.stat().st_mode & 0o077 == 0
    assert str(engine_root.resolve()) in _SERVICE.sys.path
    assert _SERVICE.os.environ["SEARXNG_SETTINGS_PATH"] == str(data_root / "settings.yml")
    assert _SERVICE.os.environ["TMPDIR"] == str(data_root.resolve())
    assert _SERVICE.tempfile.tempdir == str(data_root.resolve())

def test_service_main_rejects_missing_or_unsafe_engine_source(tmp_path):
    data_root = tmp_path / "service-data"
    data_root.mkdir()
    missing = tmp_path / "missing"

    with pytest.raises(RuntimeError, match="Toolbox-managed"):
        _SERVICE.main([
            "--port", "43127",
            "--data-dir", str(data_root),
            "--engine-dir", str(missing),
        ])
