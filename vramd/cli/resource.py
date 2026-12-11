import argparse

from vramd.cli.execution import run_with_manager
from vramd.cli.output import add_output_options, emit
from vramd.cli.utils import context_size_int, parse_gpu_policy, positive_int
from vramd.cli.model import _select_model_match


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
    add_output_options(status, json_output=True)
    status.set_defaults(handler=handle_status)

    estimate = commands.add_parser(
        "estimate",
        help="Estimate model memory requirements.",
        epilog=(
            "Examples:\n"
            "  vramd resource estimate my-model\n"
            "  vramd resource estimate my-model --gpu 0.75 --context 8192 --parallel 2\n"
            "Values omitted here inherit the corresponding global Settings values."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    estimate.add_argument(
        "name",
        metavar="MODEL",
        help="Name of a registered model to estimate.",
    )
    estimate.add_argument(
        "--gpu",
        type=parse_gpu_policy,
        default=None,
        help="GPU offload policy: auto, off, max, or a ratio from 0 to 1.",
    )
    estimate.add_argument(
        "--context",
        "--context-size",
        dest="context_size",
        type=context_size_int,
        default=None,
        help="Context size to include in the estimate; defaults to global Settings.",
    )
    estimate.add_argument(
        "--parallel",
        "--parallel-requests",
        dest="parallel_requests",
        type=positive_int,
        default=None,
        help="Parallel inference slots to include in the estimate; defaults to global Settings.",
    )
    estimate.add_argument(
        "--threads",
        type=positive_int,
        default=None,
        help="Worker CPU thread count for llama.cpp's compute-buffer estimate.",
    )
    add_output_options(estimate, json_output=True)
    estimate.set_defaults(handler=handle_estimate)

    budget = commands.add_parser(
        "budget",
        help="Show the available resource budget.",
    )
    add_output_options(budget, json_output=True)
    budget.set_defaults(handler=handle_budget)


def handle_status(args: argparse.Namespace, manager=None) -> int:
    return run_with_manager(
        lambda app: _print_result(app.get_resource_status(), args),
        manager,
        debug=getattr(args, "debug", None),
    )


def handle_estimate(args: argparse.Namespace, manager=None) -> int:
    return run_with_manager(
        lambda app: _print_result(
            app.estimate_model_memory(
                _select_model_match(args.name, app, args),
                gpu=args.gpu,
                context_size=args.context_size,
                parallel_requests=args.parallel_requests,
                threads=args.threads,
            ),
            args,
        ),
        manager,
        debug=getattr(args, "debug", None),
    )


def handle_budget(args: argparse.Namespace, manager=None) -> int:
    return run_with_manager(
        lambda app: _print_result(app.get_resource_budget(), args),
        manager,
        debug=getattr(args, "debug", None),
    )


def _print_result(result, args) -> int:
    emit(
        result,
        title="betterVRAMd resources",
        json_output=getattr(args, "json", False),
    )
    return 0
