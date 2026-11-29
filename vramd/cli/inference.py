import argparse

from vramd.cli.execution import run_with_manager


def register_commands(subparsers) -> None:
    #TODO: run and chat not yet implemented in manager, manager will be the one managing load/unload..
    run = subparsers.add_parser(
        "run",
        help="Generate a single response.",
    )
    run.add_argument(
        "-m", "--model",
        required=True,
        help="Registered model name or GGUF file path.",
    )
    run.add_argument("prompt", help="Input prompt.")
    run.add_argument(
        "-n", "--predict",
        type=int,
        default=None,
        help="Maximum number of tokens to generate.",
    )
    run.set_defaults(handler=handle_run)

    chat = subparsers.add_parser(
        "chat",
        help="Start an interactive conversation.",
    )
    chat.add_argument(
        "-m", "--model",
        required=True,
        help="Registered model name or GGUF file path.",
    )
    chat.set_defaults(handler=handle_chat)


def handle_run(args: argparse.Namespace, manager=None) -> int:
    def operation(app):
        result = app.run(
            model=args.model,
            prompt=args.prompt,
            max_tokens=args.predict,
        )
        if result is not None:
            print(result)
        return 0

    return run_with_manager(operation, manager, debug=getattr(args, "debug", None))


def handle_chat(args: argparse.Namespace, manager=None) -> int:
    def operation(app):
        app.chat(model=args.model)
        return 0

    return run_with_manager(
        operation,
        manager,
        debug=getattr(args, "debug", None),
    )