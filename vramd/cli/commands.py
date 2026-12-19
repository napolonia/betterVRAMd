
from vramd.cli import (
    application,
    cache,
    calibration,
    config,
    inference,
    model,
    queue,
    resource,
    shell,
    toolbox,
)


def register_commands(subparsers) -> None:
    application.register_commands(subparsers)
    model.register_commands(subparsers)
    calibration.register_commands(subparsers)
    resource.register_commands(subparsers)
    inference.register_commands(subparsers)
    queue.register_commands(subparsers)
    cache.register_commands(subparsers)
    config.register_commands(subparsers)
    shell.register_commands(subparsers)
    toolbox.register_commands(subparsers)
