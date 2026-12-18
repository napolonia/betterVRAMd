"""Run the standalone betterVRAMd HTTP API service."""

import logging
import signal
import threading

from vramd.api.server import BetterVRAMdAPI
from vramd.core.config import load_config
from vramd.main import create_application


def main() -> int:
    config = load_config()
    if not config.api_enabled:
        raise SystemExit(
            "The HTTP API is disabled. Set [api].enabled = true in config/default.toml."
        )

    configured_level = getattr(logging, config.log_level.upper(), logging.INFO)
    logging.basicConfig(
        level=logging.DEBUG if config.debug else configured_level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    manager = create_application(config)
    api = None
    try:
        api = BetterVRAMdAPI(manager, config)
        # Toolbox Tools are part of application startup, not HTTP server startup.
        api.start_auto_start_tools()
        api.start()
        host, port = api.address
        print(f"betterVRAMd API listening on http://{host}:{port}")
        api.wait_for_shutdown()
    except KeyboardInterrupt:
        return 0
    finally:
        # A second Ctrl+C must not interrupt resource cleanup once shutdown
        # has started. This entry point runs on the main thread.
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        try:
            if api is not None:
                api.stop()
        finally:
            # API teardown must never prevent the manager from releasing its
            # worker, model mappings and monitor resources.
            manager.stop()


if __name__ == "__main__":
    raise SystemExit(main())
