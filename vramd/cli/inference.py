import argparse

from vramd.cli.execution import report_error, run_with_manager


def register_commands(subparsers) -> None:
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
    chat.add_argument(
        "-n", "--predict",
        type=int,
        default=512,
        help="Maximum number of tokens per response.",
    )
    chat.set_defaults(handler=handle_chat)


def handle_run(args: argparse.Namespace, manager=None) -> int:
    def operation(app):
        result = app.run(
            model=args.model,
            prompt=args.prompt,
            max_tokens=args.predict,
        )
        print(result.text)
        return 0

    return run_with_manager(operation, manager, debug=getattr(args, "debug", None))


def handle_chat(args: argparse.Namespace, manager=None) -> int:
    def operation(app):
        history: list[tuple[str, str]] = []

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

            prompt = _build_chat_prompt(history, message)

            try:
                result = app.run(
                    model=args.model,
                    prompt=prompt,
                    max_tokens=args.predict,
                )
            except Exception as exc:
                report_error(exc, getattr(args, "debug", app.config.debug))
                continue

            response = result.text
            print(f"Assistant> {response}")
            history.extend((("User", message), ("Assistant", response)))

        return 0

    return run_with_manager(
        operation,
        manager,
        debug=getattr(args, "debug", None),
    )


def _build_chat_prompt(
    history: list[tuple[str, str]],
    message: str,
) -> str:
    """Build a plain-text conversation transcript for completion backends."""
    parts = [
        "Continue the following conversation as the assistant.",
    ]
    parts.extend(
        f"{role}:\n{content}"
        for role, content in history
    )
    parts.append(f"User:\n{message}")
    parts.append("Assistant:")
    return "\n\n".join(parts)
