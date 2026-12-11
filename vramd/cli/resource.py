import argparse
import shutil
import textwrap

from vramd.cli.execution import run_with_manager
from vramd.cli.output import LifecycleReporter, add_output_options, emit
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
            "  vramd resource estimate --list\n"
            "  vramd resource estimate my-model\n"
            "  vramd resource estimate my-model --gpu 0.75 --context 8192 --parallel 2\n"
            "Values omitted here inherit the corresponding global Settings values."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    estimate.add_argument(
        "name",
        nargs="?",
        metavar="MODEL",
        help="Name of a registered model to estimate (full name or unique prefix); omit to list registered models.",
    )
    estimate.add_argument(
        "--list",
        action="store_true",
        help="List registered models instead of estimating one.",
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


def emit_model_resource_estimate(estimate, model_name: str, *, json_output: bool = False) -> None:
    """Render model estimates consistently for resource estimate and model load --estimate."""
    if json_output:
        emit(estimate, title="Model resource estimate", json_output=True)
        return

    summary = {
        "Model": model_name,
        "Placement": estimate.get("mode"),
        "GPU layers": f"{estimate.get('gpu_layers')} / {estimate.get('total_layers')}",
        "Feasible": estimate.get("feasible"),
        "Estimated RAM (MiB)": estimate.get("estimated_ram_mb"),
        "Estimated VRAM (MiB)": estimate.get("estimated_vram_mb"),
        "Available RAM (MiB)": estimate.get("available_ram_mb"),
        "Available VRAM (MiB)": estimate.get("available_vram_mb"),
        "Context": estimate.get("context_size"),
        "Effective context": estimate.get("effective_context_size"),
        "Parallel slots": estimate.get("parallel_requests"),
    }
    emit(summary, title="Model resource estimate")
    details = {
        "KV cache": {
            "RAM (MiB)": estimate.get("estimated_kv_ram_mb"),
            "VRAM (MiB)": estimate.get("estimated_kv_vram_mb"),
            "Estimated": estimate.get("kv_cache_estimated"),
        },
        "Recurrent state": {
            "RAM (MiB)": estimate.get("estimated_recurrent_ram_mb"),
            "VRAM (MiB)": estimate.get("estimated_recurrent_vram_mb"),
            "Estimated": estimate.get("recurrent_state_estimated"),
        },
        "Auxiliary weights": {
            "RAM (MiB)": estimate.get("estimated_auxiliary_ram_mb"),
            "VRAM (MiB)": estimate.get("estimated_auxiliary_vram_mb"),
        },
    }
    for title, values in details.items():
        display_title = "KV Cache" if title == "KV cache" else title
        emit(values, title=display_title)
    warnings = estimate.get("warnings") or []
    if warnings:
        print("Notes:")
        width = max(40, shutil.get_terminal_size((100, 24)).columns)
        for warning in warnings:
            print(textwrap.fill(
                f"- {warning}",
                width=width,
                subsequent_indent="  ",
                break_long_words=False,
                break_on_hyphens=False,
            ))
    llama_cpp = estimate.get("llama_cpp")
    if llama_cpp:
        _emit_measured_estimate(llama_cpp)


def handle_estimate(args: argparse.Namespace, manager=None) -> int:
    def operation(app):
        if args.list or not args.name:
            models = app.list_models()
            if args.name:
                selected = _select_model_match(args.name, app, args)
                models = [item for item in models if item.get("name") == selected]
            if getattr(args, "json", False):
                emit(models, title="Registered models", json_output=True)
            else:
                summary = [
                    {
                        "name": item.get("name"),
                        "size_mb": item.get("size_mb"),
                        "state": item.get("state"),
                        "is_default": item.get("is_default", False),
                    }
                    for item in models
                ]
                emit(summary, title="Registered models")
            return 0

        selected_name = _select_model_match(args.name, app, args)
        reporter = LifecycleReporter()
        reporter.update(
            "ESTIMATE",
            f"Calculating resource requirements for {selected_name}...",
        )
        try:
            estimate = app.estimate_model_memory(
                selected_name,
                gpu=args.gpu,
                context_size=args.context_size,
                parallel_requests=args.parallel_requests,
                threads=args.threads,
            )
        finally:
            reporter.finish()
        emit_model_resource_estimate(
            estimate,
            selected_name,
            json_output=getattr(args, "json", False),
        )
        return 0

    return run_with_manager(
        operation,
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


def _emit_measured_estimate(value) -> None:
    """Render measured llama.cpp data compactly without a wide padded table."""
    width = max(40, shutil.get_terminal_size((100, 24)).columns)
    print("llama.cpp measured estimate:")
    if not isinstance(value, dict):
        print(textwrap.fill(
            str(value), width=width,
            initial_indent="  ", subsequent_indent="    ",
        ))
        return

    def render(mapping, indent=2):
        for key, item in mapping.items():
            prefix = " " * indent
            if isinstance(item, dict):
                print(f"{prefix}{key}:")
                render(item, indent + 2)
            else:
                if isinstance(item, (list, tuple)):
                    rendered = ", ".join(str(part) for part in item) if item else "none"
                else:
                    rendered = str(item)
                print(textwrap.fill(
                    f"{prefix}{key}: {rendered}",
                    width=width,
                    subsequent_indent=" " * (indent + 2),
                    break_long_words=False,
                    break_on_hyphens=False,
                ))

    render(value)
