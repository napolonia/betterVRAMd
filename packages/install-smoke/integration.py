"""Minimal entrypoint bundled with the installation smoke-test package."""
from __future__ import annotations


def ping() -> dict[str, str]:
    return {"status": "ok", "source": "install.smoke"}


if __name__ == "__main__":
    print("Installation Smoke Test integration payload is present.")
