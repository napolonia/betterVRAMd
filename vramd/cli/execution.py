import sys
import traceback
from collections.abc import Callable
from typing import TypeVar

from vramd.core.config import VRAMdConfig, load_config
from vramd.core.manager import VRAMdManager
from vramd.main import create_application

T = TypeVar("T")


def report_error(exc: Exception, debug: bool = False) -> None:
    """Display an exception, with a traceback when debug mode is enabled."""

    if debug:
        traceback.print_exception(
            type(exc),
            exc,
            exc.__traceback__,
            file=sys.stderr,
        )
    else:
        print(f"Error: {exc}", file=sys.stderr)


def run_with_manager(
    operation: Callable[[VRAMdManager], T],
    manager: VRAMdManager | None = None,
    debug: bool | None = None,
) -> T | int:
    """Execute an operation using an existing or newly created manager."""

    if manager is not None:
        effective_debug = (
            manager.config.debug if debug is None else debug
        )

        try:
            return operation(manager)
        except Exception as exc:
            report_error(exc, effective_debug)
            return 1

    app = None
    effective_debug = bool(debug)
    result: T | int = 1

    try:
        config: VRAMdConfig = load_config()

        if debug is not None:
            config = config.model_copy(update={"debug": debug})

        effective_debug = config.debug
        app = create_application(config)
        result = operation(app)

    except Exception as exc:
        report_error(exc, effective_debug)

    finally:
        if app is not None:
            try:
                app.stop()
            except Exception as exc:
                report_error(exc, effective_debug)
                result = 1

    return result