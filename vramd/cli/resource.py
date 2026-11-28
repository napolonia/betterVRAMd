import argparse

from vramd.main import create_application


def register_commands(subparsers) -> None:
    parser = subparsers.add_parser(
        "resource",
        help="Inspect RAM, VRAM and resource budgets.",
    )
    commands = parser.add_subparsers(dest="resource_command")

    status = commands.add_parser(
        "status",
        help="Show current RAM and VRAM usage.",
    )
    status.set_defaults(handler=handle_status)

    #TODO: extend it later to accept the --gpu policy
    estimate = commands.add_parser(
        "estimate",
        help="Estimate model memory requirements.",
    )
    estimate.add_argument("name")
    estimate.set_defaults(handler=handle_estimate)

    budget = commands.add_parser(
        "budget",
        help="Show the available resource budget.",
    )
    budget.set_defaults(handler=handle_budget)


def _run(operation) -> int:
    manager = create_application()
    try:
        result = operation(manager)
        print(result)
        return 0
    finally:
        manager.shutdown()


def handle_status(args: argparse.Namespace) -> int:
    return _run(lambda manager: manager.get_resource_status())


def handle_estimate(args: argparse.Namespace) -> int:
    return _run(
        lambda manager: manager.estimate_model_memory(args.name)
    )


def handle_budget(args: argparse.Namespace) -> int:
    return _run(lambda manager: manager.get_resource_budget())