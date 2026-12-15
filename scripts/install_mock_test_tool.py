#!/usr/bin/env python3
"""Build and install the harmless mock-test-tool through the local API."""
from __future__ import annotations

import argparse
import base64
import json
import os
from pathlib import Path
import sys
import urllib.error
import urllib.request
import zipfile
from io import BytesIO


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "examples" / "mock_test_tool"
PACKAGE_FILES = ("manifest.json", "plugin.py")


def build_package() -> bytes:
    output = BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for relative in PACKAGE_FILES:
            path = FIXTURE / relative
            archive.writestr(relative, path.read_bytes())
    return output.getvalue()


def install(base_url: str) -> dict[str, object]:
    package = build_package()
    payload = json.dumps({
        "package_base64": base64.b64encode(package).decode("ascii"),
    }).encode("utf-8")
    request = urllib.request.Request(
        base_url.rstrip("/") + "/v1/plugins/install",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read(4096).decode("utf-8", errors="replace")
        raise RuntimeError(f"Plugin installation failed (HTTP {exc.code}): {detail}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(
            f"Could not reach betterVRAMd API at {base_url!r}: {exc.reason}"
        ) from exc
    if not isinstance(result, dict) or not isinstance(result.get("data"), dict):
        raise RuntimeError("API returned an unexpected installation response.")
    return result["data"]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--base-url",
        default=os.environ.get("BETTER_VRAMD_API_URL", "http://127.0.0.1:8765"),
        help="betterVRAMd API base URL (default: %(default)s)",
    )
    args = parser.parse_args()
    try:
        installed = install(args.base_url)
    except (OSError, ValueError, RuntimeError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(
        f"Installed {installed.get('id')} v{installed.get('version')} "
        f"(status: {installed.get('status')})."
    )
    print("The plugin is installed but not started or enabled.")
    print("Review examples/mock_test_tool/README.md for the safe test sequence.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
