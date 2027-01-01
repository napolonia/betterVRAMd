"""Run the standalone betterVRAMd HTTP API service."""

import logging
import os
import signal
import sys
import threading

from vramd.api.server import BetterVRAMdAPI
from vramd.core.config import load_config
from vramd.core.manager import VRAMdManager
from vramd.plugins.toolbox_runtime_owner_process import register_runtime_owner_component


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
    print(
        "\n"
        "+------------------------------------------+\n"
        "|               betterVRAMd                |\n"
        "|        Local Model Runtime Manager       |\n"
        "+------------------------------------------+",
        flush=True,
    )
    manager = VRAMdManager(config)
    api = None
    restart_requested = False
    try:
        api = BetterVRAMdAPI(manager, config)
        register_runtime_owner_component(manager)
        manager.start()
        api.start()
        host, port = api.address
        print(f"betterVRAMd API listening on http://{host}:{port}")
        api.wait_for_shutdown()
        restart_requested = api.restart_requested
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

    if restart_requested:
        # Re-execute the exact Python invocation so the same interpreter,
        # module/script entrypoint, flags, working directory and environment
        # are retained. The API and Manager have already completed shutdown.
        original_argv = list(getattr(sys, "orig_argv", ()) or ())
        restart_argv = (
            [sys.executable, *original_argv[1:]]
            if len(original_argv) > 1
            else [sys.executable, "-m", "vramd.api"]
        )
        # SIG_IGN dispositions survive exec. Restore SIGINT's default OS
        # disposition so the fresh Python interpreter reinstalls its normal
        # KeyboardInterrupt handler for terminal Ctrl+C.
        signal.signal(signal.SIGINT, signal.SIG_DFL)
        logging.getLogger("vramd").info(
            "[SYSTEM] The app will restart momentarily..."
        )
        os.execv(sys.executable, restart_argv)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
