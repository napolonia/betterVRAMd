import argparse

from vramd.cli.execution import report_error, run_with_manager


def register_commands(subparsers) -> None:
    run = subparsers.add_parser(
        "run",
        help="Generate a single response.",
    )
    run.add_argument(
        "-m", "--model",
        default=None,
        help="Registered model name or GGUF file path (defaults to the selected model).",
    )
    run.add_argument("prompt", help="Input prompt.")
    run.add_argument(
        "--force",
        action="store_true",
        help="Attempt loading despite definite model/projector metadata mismatches; resource limits still apply.",
    )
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
        default=None,
        help="Registered model name or GGUF file path (defaults to the selected model).",
    )
    chat.add_argument(
        "--force",
        action="store_true",
        help="Attempt loading despite definite model/projector metadata mismatches; resource limits still apply.",
    )
    chat.add_argument(
        "-n", "--predict",
        type=int,
        default=512,
        help="Maximum number of tokens per response.",
    )
    chat.set_defaults(handler=handle_chat)


def handle_run(args: argparse.Namespace, manager=None) -> int:
    def operation(app):
        app.run(
            model=args.model,
            prompt=args.prompt,
            max_tokens=args.predict,
            force=args.force,
            on_token=lambda token: print(token, end="", flush=True),
        )
        print()
        return 0

    return run_with_manager(operation, manager, debug=getattr(args, "debug", None))


def handle_chat(args: argparse.Namespace, manager=None) -> int:
    def operation(app):
        history: list[dict[str, str]] = []

        print("Interactive chat. Use /clear to reset context or /exit to quit.")

        while True:
            try:
                message = input("You> ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                break

            if not message:
                continue

            command = message.lower()
            if command in {"/exit", "/quit", "exit", "quit"}:
                break
            if command == "/clear":
                history.clear()
                print("Conversation context cleared.")
                continue

            pending_messages = [*history, {"role": "user", "content": message}]

            print("Assistant> ", end="", flush=True)
            try:
                result = app.run(
                    model=args.model,
                    messages=pending_messages,
                    max_tokens=args.predict,
                    force=args.force,
                    on_token=lambda token: print(token, end="", flush=True),
                )
                print()
            except Exception as exc:
                print()
                report_error(exc, getattr(args, "debug", app.config.debug))
                continue

            response = result.text
            history.extend((
                {"role": "user", "content": message},
                {"role": "assistant", "content": response},
            ))

        return 0

    return run_with_manager(
        operation,
        manager,
        debug=getattr(args, "debug", None),
    )

