from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest


_ENTRYPOINT = Path(__file__).resolve().parents[1] / "packages" / "web-search" / "integration.py"
_PROVIDER = "org.bettervramd.web-search.engine"


def _load_entrypoint(monkeypatch, called):
    fake_searxng = SimpleNamespace(main=lambda: called.append(list(sys.argv)))
    monkeypatch.setitem(sys.modules, "searxng", fake_searxng)
    spec = importlib.util.spec_from_file_location("web_search_integration_test", _ENTRYPOINT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_web_search_integration_uses_toolbox_service_endpoint_map(monkeypatch):
    called = []
    module = _load_entrypoint(monkeypatch, called)
    monkeypatch.setattr(
        sys, "argv", ["integration.py", "--timeout", "30"]
    )
    monkeypatch.setenv(
        "BETTER_VRAMD_SERVICE_ENDPOINTS",
        json.dumps({_PROVIDER: "http://127.0.0.1:43127"}),
    )

    module.main_with_managed_service()

    assert called == [[
        "integration.py",
        "--instance-url", "http://127.0.0.1:43127",
        "--transport", "stdio",
        "--timeout", "30",
    ]]


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://127.0.0.1:43127",
        "http://localhost:43127",
        "http://127.0.0.1",
        "http://user@127.0.0.1:43127",
        "http://127.0.0.1:43127/search",
        "http://127.0.0.1:99999",
    ],
)
def test_web_search_integration_rejects_non_loopback_or_invalid_endpoint(monkeypatch, endpoint):
    module = _load_entrypoint(monkeypatch, [])
    monkeypatch.setenv(
        "BETTER_VRAMD_SERVICE_ENDPOINTS",
        json.dumps({_PROVIDER: endpoint}),
    )

    with pytest.raises(RuntimeError, match="loopback HTTP URL"):
        module._managed_searxng_endpoint()


def test_web_search_integration_requires_its_service_provider(monkeypatch):
    module = _load_entrypoint(monkeypatch, [])
    monkeypatch.setenv("BETTER_VRAMD_SERVICE_ENDPOINTS", "{}")

    with pytest.raises(RuntimeError, match="SearXNG Service endpoint"):
        module._managed_searxng_endpoint()
