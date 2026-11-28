import argparse

from vramd.main import create_application


def register_commands(subparsers) -> None:
    #TODO: run and chat not yet implemented in manager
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


def handle_run(args: argparse.Namespace) -> int:
    manager = create_application()
    try:
        result = manager.run(
            model=args.model,
            prompt=args.prompt,
            max_tokens=args.predict,
        )
        print(result)
        return 0
    finally:
        manager.shutdown()


def handle_chat(args: argparse.Namespace) -> int:
    manager = create_application()
    try:
        return manager.chat(model=args.model)
    finally:
        manager.shutdown()