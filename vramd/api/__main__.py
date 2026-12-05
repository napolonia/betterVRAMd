"""Run the standalone betterVRAMd HTTP API service."""

import logging

from vramd.core.config import load_config
from vramd.main import create_application
from vramd.api.server import BetterVRAMdAPI


def main() -> int:
    config = load_config()
    if not config.api_enabled:
        raise SystemExit(
            "The HTTP API is disabled. Set [api].enabled = true in config/default.toml."
        )

    logging.basicConfig(
        level=getattr(logging, config.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    manager = create_application(config)
    api = BetterVRAMdAPI(manager, config)
    try:
        api.start()
        host, port = api.address
        print(f"betterVRAMd API listening on http://{host}:{port}")
        import threading
        threading.Event().wait()
    except KeyboardInterrupt:
        return 0
    finally:
        api.stop()
        manager.stop()


if __name__ == "__main__":
    raise SystemExit(main())
