"""Application initialization for betterVRAMd."""
from vramd.core.config import VRAMdConfig, load_config
from vramd.core.manager import VRAMdManager

#Core: VRAMDManager, lifecycle, scheduler, resource management and ConversationManager.
#CLI: terminal commands and interactive shell.
#API: future HTTP interface exposing approved manager operations.
#GUI: future graphical interface, communicating through the API or an appropriate application service layer.


def create_application(
    config: VRAMdConfig | None = None,
) -> VRAMdManager:
    """Create, initialize and return a running application manager."""
    manager = VRAMdManager(config=config)

    try:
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