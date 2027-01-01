"""Application initialization for betterVRAMd."""
import sys
from collections.abc import Callable, Sequence

from vramd.core.config import VRAMdConfig, load_config
from vramd.core.manager import VRAMdManager

#Core: VRAMDManager, lifecycle, scheduler, resource management and ConversationManager.
#CLI: terminal commands and interactive shell.
#API: future HTTP interface exposing approved manager operations.
#GUI: future graphical interface, communicating through the API or an appropriate application service layer.


def create_application(
    config: VRAMdConfig | None = None,
    *,
    configure_manager: Callable[[VRAMdManager], None] | None = None,
) -> VRAMdManager:
    """Create, initialize and return a running application manager."""
    manager = VRAMdManager(config=config)

    try:
        if configure_manager is not None:
            configure_manager(manager)
        manager.start()
    except Exception as startup_error:
        try:
            manager.stop()
        except Exception as cleanup_error:
            startup_error.add_note(
                f"Additional cleanup attempt failed: {cleanup_error}"
            )

        raise

    return manager


def main(argv: Sequence[str] | None = None) -> int:
    """Start betterVRAMd using the configured interface."""

    try:
        config = load_config()
    except Exception as exc:
        print(f"Error loading application configuration: {exc}", file=sys.stderr)
        return 1

    if config.interface == "cli":
        from vramd.cli.main import main as cli_main

        return cli_main(argv)

    if config.interface == "gui":
        print(
            "The graphical interface is not implemented yet.",
            file=sys.stderr,
        )
        return 1

    print(
        f"Unsupported application interface: {config.interface}",
        file=sys.stderr,
    )
    return 1