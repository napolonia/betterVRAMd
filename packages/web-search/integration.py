"""Entry point for the package-owned SearXNG MCP STDIO integration."""
from __future__ import annotations

import os
import sys

from searxng import main


def main_with_managed_service() -> None:
    """Connect only to the Service endpoint supplied by Toolbox."""
    endpoint = os.environ.get("BETTER_VRAMD_SEARXNG_URL")
    if not endpoint:
        raise RuntimeError(
            "Toolbox did not provide the managed SearXNG Service endpoint."
        )
    sys.argv[1:1] = ["--instance-url", endpoint, "--transport", "stdio"]
    main()


if __name__ == "__main__":
    main_with_managed_service()
