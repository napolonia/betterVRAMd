"""Entry point for the package-owned SearXNG MCP STDIO integration."""
from __future__ import annotations

import json
import os
import sys
from urllib.parse import urlsplit

from searxng import main


SERVICE_ENDPOINTS_ENV = "BETTER_VRAMD_SERVICE_ENDPOINTS"
SEARXNG_SERVICE_PROVIDER = "org.bettervramd.web-search.engine"


def _managed_searxng_endpoint() -> str:
    """Resolve the SearXNG URL from Toolbox's generic Service endpoint map."""
    raw = os.environ.get(SERVICE_ENDPOINTS_ENV)
    if not raw:
        raise RuntimeError("Toolbox did not provide managed Service endpoints.")
    try:
        endpoints = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError("Toolbox Service endpoint data is invalid.") from exc
    if not isinstance(endpoints, dict):
        raise RuntimeError("Toolbox Service endpoint data must be an object.")
    endpoint = endpoints.get(SEARXNG_SERVICE_PROVIDER)
    if not isinstance(endpoint, str):
        raise RuntimeError("The required SearXNG Service endpoint was not provided.")
    try:
        parsed = urlsplit(endpoint)
        port = parsed.port
    except ValueError as exc:
        raise RuntimeError("The managed SearXNG Service endpoint is not a valid loopback HTTP URL.") from exc
    if (
        parsed.scheme != "http"
        or parsed.hostname != "127.0.0.1"
        or port is None
        or not 1 <= port <= 65535
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in ("", "/")
        or parsed.query
        or parsed.fragment
    ):
        raise RuntimeError("The managed SearXNG Service endpoint is not a loopback HTTP URL.")
    return endpoint.rstrip("/")


def main_with_managed_service() -> None:
    """Connect only to the SearXNG Service endpoint supplied by Toolbox."""
    endpoint = _managed_searxng_endpoint()
    sys.argv[1:1] = [
        "--instance-url", endpoint,
        "--transport", "stdio",
    ]
    main()


if __name__ == "__main__":
    main_with_managed_service()
