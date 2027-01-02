import sys
import traceback
from collections.abc import Callable

from vramd.core.config import VRAMdConfig, load_config
from vramd.core.manager import VRAMdManager
from vramd.main import create_application


class CommandCancelled(ValueError):
    """Raised when a user intentionally declines an interactive CLI choice."""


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
    operation: Callable[[VRAMdManager], int],
    manager: VRAMdManager | None = None,
    debug: bool | None = None,
    suppress_console_logs: bool = False,
    configure_manager: Callable[[VRAMdManager], None] | None = None,
) -> int:
    """Execute an operation using an existing or newly created manager."""

    if manager is not None:
        effective_debug = bool(debug)

        try:
            result = operation(manager)

            if not isinstance(result, int) or isinstance(result, bool):
                raise TypeError(
                    "CLI command handlers must return an integer exit code."
                )

            return result

        except KeyboardInterrupt:
            print("Interrupted.", file=sys.stderr)
            return 130
        except CommandCancelled:
            print("Cancelled.", file=sys.stderr)
            return 0
        except Exception as exc:
            report_error(exc, effective_debug)
            return 1

    app = None
    effective_debug = bool(debug)
    result = 1

    try:
        config: VRAMdConfig = load_config()

        updates = {}
        if debug is not None:
            updates["debug"] = debug
        if suppress_console_logs:
            # Interactive inference should show the answer, not lifecycle INFO
            # messages. File logging remains enabled for diagnostics.
            updates["console_logging"] = False
        if updates:
            config = config.model_copy(update=updates)

        # Tracebacks are opt-in per command via --debug. A persisted
        # application debug setting may increase log detail, but must not
        # expose Python tracebacks in ordinary CLI output.
        effective_debug = bool(debug)
        app = (
            create_application(config)
            if configure_manager is None
            else create_application(config, configure_manager=configure_manager)
        )

        result = operation(app)

        if not isinstance(result, int) or isinstance(result, bool):
            raise TypeError(
                "CLI command handlers must return an integer exit code."
            )

    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        result = 130
    except CommandCancelled:
        print("Cancelled.", file=sys.stderr)
        result = 0
    except Exception as exc:
        report_error(exc, effective_debug)
        result = 1

    finally:
        if app is not None:
            try:
                app.stop()
            except Exception as exc:
                report_error(exc, effective_debug)
                if result != 130:
                    result = 1

    return result