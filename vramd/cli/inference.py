import argparse
import json
import queue
import shlex
import sys
import threading
import uuid

from vramd.cli.execution import report_error, run_with_manager
from vramd.cli.output import InferenceStream, LifecycleReporter
from vramd.cli.utils import positive_int
from vramd.inference.base import InferenceCancelledError
from vramd.inference.documents import (
    MAX_CHAT_DOCUMENTS,
    MAX_CHAT_DOCUMENT_TEXT_BYTES,
    DocumentInputError,
    load_document,
)
from vramd.inference.media import (
    DEFAULT_MAX_IMAGES,
    DEFAULT_MAX_TOTAL_IMAGE_BYTES,
    ImageInputError,
    load_image,
    validate_image_inputs,
)

class CLIToolSession:
    """Ephemeral Tool-availability scope for one interactive CLI chat."""

    def __init__(self, manager):
        self.manager = manager
        self.session_id = "cli-" + uuid.uuid4().hex
        self._api = None

    def _services(self):
        if self._api is None:
            from vramd.api.server import BetterVRAMdAPI

            api = BetterVRAMdAPI(self.manager, queue_worker=False)
            api.prepare_plugin_tool_inventory()
            self._api = api
        return self._api

    def start_auto_start_tools(self):
        """Apply the persisted Toolbox Auto-start policy for this chat process."""
        self._services().start_auto_start_tools()

    def list_tools(self):
        return self._services().list_plugin_tools(self.session_id)

    def set_tool(self, plugin_id, component_id, active):
        return self._services().plugin_tool_availability.set_chat(
            plugin_id, component_id, self.session_id, active
        )

    def _owner(self):
        api = self._services()
        getter = getattr(api, "_get_toolbox_runtime_owner", None)
        if not callable(getter):
            raise RuntimeError("The CLI Toolbox Runtime Owner is unavailable.")
        return getter()

    def build_model_tool_catalog(self):
        return self._services()._build_chat_tool_catalog(self.session_id)

    def tool_summary_enabled(self, plugin_id, component_id):
        for item in self.list_tools():
            if (
                item.get("plugin_id") == plugin_id
                and item.get("component_id") == component_id
            ):
                return item.get("summary_enabled") is True
        return False

    def invoke_tool_action(
        self, plugin_id, component_id, action_id, arguments, *,
        request_id=None, tool_call_id=None, tool_name=None,
        new_tool_event_id=None,
    ):
        event_id = new_tool_event_id or uuid.uuid4().hex
        return self._owner().invoke_cli_tool_action(
            plugin_id, component_id, action_id, arguments, self.session_id,
            request_id=request_id, tool_call_id=tool_call_id, tool_name=tool_name,
            new_tool_event_id=event_id,
        )

    def get_tool_event(self, tool_event_id):
        return self._owner().get_tool_event(tool_event_id)

    def cancel_tool_action(self, tool_event_id):
        return self._owner().cancel_tool_action(self.session_id, tool_event_id)

    def resolve_tool_approval(self, request_id, tool_event_id, decision):
        return self._owner().resolve_cli_tool_approval(
            self.session_id, request_id, tool_event_id, decision
        )

    def close(self):
        if self._api is None:
            return 0
        try:
            getter = getattr(self._api, "_get_toolbox_runtime_owner", None)
            if callable(getter):
                getter().close_cli_tool_session(self.session_id)
        finally:
            cleared = self._api.plugin_tool_availability_store.clear_chat_overrides(
                self.session_id
            )
        return cleared


class ToolCommandUsageError(ValueError):
    """Raised when an interactive /tools command is malformed."""


def _parse_tools_command(message):
    try:
        parts = shlex.split(message)
    except ValueError as exc:
        raise ToolCommandUsageError(f"Invalid /tools command: {exc}") from exc
    if not parts or parts[0].lower() != "/tools":
        return None
    if len(parts) == 1 or (len(parts) == 2 and parts[1].lower() == "list"):
        return "list", None
    if len(parts) != 3 or parts[1].lower() not in {"enable", "disable", "reset"}:
        raise ToolCommandUsageError(
            "Usage: /tools [list] | /tools enable PLUGIN/COMPONENT | "
            "/tools disable PLUGIN/COMPONENT | /tools reset PLUGIN/COMPONENT"
        )
    reference = parts[2]
    if reference.count("/") != 1:
        raise ToolCommandUsageError("Tool reference must be PLUGIN/COMPONENT.")
    plugin_id, component_id = reference.split("/", 1)
    if not plugin_id or not component_id:
        raise ValueError("Tool reference must be PLUGIN/COMPONENT.")
    return parts[1].lower(), (plugin_id, component_id)


def _tool_readiness_label(value):
    labels = {
        "dependencies_not_ready": "dependencies not ready",
        "integration_selection_not_ready": "Integration connection selection not ready",
        "runtime_not_ready": "plugin runtime not ready",
        "disabled_in_chat": "disabled in this chat",
        "globally_disabled": "globally disabled",
        "service_not_running": "service is not running",
        "component_catalog_unavailable": "component catalog unavailable",
        "dependency_missing": "dependency is missing",
        "dependency_cycle": "dependency cycle detected",
        "dependency_depth_exceeded": "dependency depth limit exceeded",
    }
    text = str(value or "unknown").strip()
    return labels.get(text, text.replace("_", " "))


def _format_tool_dependency_detail(item, depth=0):
    if not isinstance(item, dict):
        return []
    component_type = str(item.get("type") or "dependency").capitalize()
    name = item.get("name") or item.get("component_id") or "unknown"
    plugin_id = item.get("plugin_id")
    component_id = item.get("component_id")
    identity = f" [{plugin_id}/{component_id}]" if plugin_id and component_id else ""
    status = _tool_readiness_label(item.get("status", "unknown"))
    error = item.get("error")
    detail = f"{'  ' * depth}{component_type} {name}{identity}: {status}"
    if error:
        detail += f" ({_tool_readiness_label(error)})"
    selection = item.get("selection")
    if isinstance(selection, dict):
        selection_status = _tool_readiness_label(selection.get("status", "unknown"))
        detail += f"; connection selection: {selection_status}"
        source = selection.get("source")
        if source:
            detail += f" via {str(source).replace('_', ' ')}"
        selection_error = selection.get("error")
        if selection_error:
            detail += f" ({selection_error})"
    lines = [detail]
    blockers = item.get("blockers")
    if isinstance(blockers, list):
        for blocker in blockers:
            lines.extend(_format_tool_dependency_detail(blocker, depth + 1))
    return lines


def _format_tool_inventory(tools):
    if not tools:
        return "No installed Tools were found."
    lines = ["Tools for this CLI chat:"]
    for tool in tools:
        identity = f"{tool.get('plugin_id', '?')}/{tool.get('component_id', '?')}"
        global_state = "globally enabled" if tool.get("global_enabled") else "globally disabled"
        override = tool.get("chat_override")
        chat_state = (
            "disabled in this chat" if override is False
            else ("inherits global setting" if override is None else "enabled in this chat")
        )
        readiness = "ready" if tool.get("available") else "not currently available"
        name = tool.get("name") or tool.get("component_id") or identity
        plugin_name = tool.get("plugin_name")
        display_name = f"{plugin_name} / {name}" if plugin_name and plugin_name != name else name
        lines.append(f"  {identity}  {display_name}: {global_state}, {chat_state}, {readiness}")
        reasons = tool.get("availability_reasons")
        if isinstance(reasons, list) and reasons:
            lines.append("    " + "; ".join(_tool_readiness_label(reason) for reason in reasons))
        if tool.get("runtime_required") and tool.get("runtime_ready") is False:
            lines.append("    Plugin runtime is required but is not running.")
        dependencies = tool.get("dependency_details")
        if isinstance(dependencies, list) and dependencies:
            lines.append("    Dependency details:")
            for dependency in dependencies:
                lines.extend(_format_tool_dependency_detail(dependency, 3))
    return "\n".join(lines)


def _handle_tools_command(message, session):
    parsed = _parse_tools_command(message)
    if parsed is None:
        return False
    action, target = parsed
    if action == "list":
        print(_format_tool_inventory(session.list_tools()))
        return True
    plugin_id, component_id = target
    active = {"enable": True, "disable": False, "reset": None}[action]
    state = session.set_tool(plugin_id, component_id, active)
    label = "reset to global default" if active is None else ("enabled" if active else "disabled")
    print(f"Tool {plugin_id}/{component_id} {label} for this CLI chat.")
    if state.get("available") is False and active is True:
        print("The Tool is selected but is not currently ready.")
    return True





def register_commands(subparsers) -> None:
    run = subparsers.add_parser(
        "run",
        help="Generate a single response from a required prompt.",
        epilog=(
            "Examples:\n"
            '  vramd run "Explain CUDA virtual memory management"\n'
            '  vramd run -m my-model --image diagram.png "Explain this image"\n'
            "PROMPT is positional and required. In the vramd> shell, all text after the run options is "
            "passed literally, including repeated spaces and quotes. For multiline text, use a brace block:\n"
            "  vramd> run -n 300 {\n"
            "      first line\n"
            "      second line\n"
            "  }\n"
            "The closing brace must be on its own line. The text inside the block is preserved. "
            "For the standalone vramd run command, use your terminal's normal argument quoting."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    run.add_argument(
        "-m", "--model",
        default=None,
        metavar="MODEL",
        help="Registered model name or GGUF path; defaults to the active model, then the configured default.",
    )
    run.add_argument(
        "--image",
        action="append",
        default=[],
        metavar="PATH",
        help="Attach a local JPEG, PNG or WebP image (may be repeated).",
    )
    run.add_argument(
        "prompt",
        nargs="+",
        metavar="PROMPT",
        help="Required positional prompt; in the vramd> shell the prompt is accepted as a literal text block.",
    )
    run.add_argument(
        "--force",
        action="store_true",
        help="Attempt loading despite definite model/projector metadata mismatches; resource limits still apply.",
    )
    run.add_argument(
        "-n", "--predict",
        type=positive_int,
        default=None,
        metavar="TOKENS",
        help="Positive maximum number of tokens to generate.",
    )
    run.set_defaults(handler=handle_run)

    chat = subparsers.add_parser(
        "chat",
        help="Start an interactive conversation.",
        epilog=(
            "Example:\n"
            "  vramd chat -m my-model\n"
            "Inside chat, use /image PATH or /file PATH to attach local files, or /tools to inspect and configure chat Tool availability.\n"
            "If -m is omitted, model selection uses the active model, then the default model."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    chat.add_argument(
        "-m", "--model",
        default=None,
        metavar="MODEL",
        help="Registered model name or GGUF path; defaults to the active model, then the configured default.",
    )
    chat.add_argument(
        "--force",
        action="store_true",
        help="Attempt loading despite definite model/projector metadata mismatches; resource limits still apply.",
    )
    chat.add_argument(
        "-n", "--predict",
        type=positive_int,
        default=512,
        metavar="TOKENS",
        help="Positive maximum number of tokens per response (default: 512).",
    )
    chat.set_defaults(handler=handle_chat)


def handle_run(args: argparse.Namespace, manager=None) -> int:
    def operation(app):
        image_paths = getattr(args, "image", None) or []
        quiet = getattr(args, "quiet", False)
        stream = InferenceStream(quiet=quiet)
        progress = LifecycleReporter(
            enabled=not quiet,
            color=False if getattr(args, "no_color", False) else None,
        )
        progress.update("submitting", "Submitting inference request.")
        def report_progress(stage, message):
            progress.update(stage.replace("_", " "), message)

        def on_event(channel, value):
            progress.finish()
            stream.on_event(channel, value)
        try:
            prompt = (
                args.prompt
                if isinstance(args.prompt, str)
                else " ".join(args.prompt)
            )
            if image_paths:
                if len(image_paths) > DEFAULT_MAX_IMAGES:
                    raise ImageInputError(
                        f"At most {DEFAULT_MAX_IMAGES} images are allowed per request."
                    )
                images = []
                for path in image_paths:
                    images = list(validate_image_inputs([*images, load_image(path)]))
                content = [{"type": "text", "text": prompt}]
                content.extend(image.to_message_part() for image in images)
                del images
                result = app.run(
                    model=args.model,
                    messages=[{"role": "user", "content": content}],
                    max_tokens=args.predict,
                    force=args.force,
                    on_event=on_event,
                    on_progress=report_progress,
                )
            else:
                result = app.run(
                    model=args.model,
                    messages=[{"role": "user", "content": prompt}],
                    max_tokens=args.predict,
                    force=args.force,
                    on_event=on_event,
                    on_progress=report_progress,
                )
        except KeyboardInterrupt:
            progress.finish()
            cancel = getattr(app, "cancel_active_request", None)
            if callable(cancel):
                try:
                    cancel()
                except Exception as exc:
                    report_error(exc, getattr(args, "debug", app.config.debug))
            stream.finish()
            print("Inference cancelled.", file=sys.stderr)
            return 130
        except InferenceCancelledError as exc:
            progress.finish()
            stream.finish()
            print(f"Cancelled: {exc}", file=sys.stderr)
            return 130
        except Exception:
            progress.finish()
            stream.finish()
            raise
        progress.finish()
        stream.finish(result)
        return 0

    return run_with_manager(
        operation,
        manager,
        debug=getattr(args, "debug", None),
        suppress_console_logs=True,
    )


def handle_chat(args: argparse.Namespace, manager=None) -> int:
    def operation(app):
        history: list[dict[str, object]] = []
        pending_images = []
        pending_documents: list[dict[str, object]] = []
        history_document_count = 0
        history_document_bytes = 0

        quiet = getattr(args, "quiet", False)
        interactive = bool(getattr(sys.stdin, "isatty", lambda: False)())
        show_chat_ui = not quiet and interactive
        if show_chat_ui:
            implicit_model = getattr(app, "get_inference_model", None)
            selected_model = args.model or (
                implicit_model() if callable(implicit_model) else app.get_default_model()
            ) or "default model"
            print(
                f"Chatting with {selected_model}. "
                "Use /image PATH or /file PATH to attach media/documents, "
                "/tools to inspect or configure Tools, /clear to reset context, or /exit to leave."
            )

        tool_session = CLIToolSession(app)
        try:
            tool_session.start_auto_start_tools()
            while True:
                try:
                    message = input("You> " if show_chat_ui else "").strip()
                except EOFError:
                    if interactive:
                        print()
                    break
                except KeyboardInterrupt:
                    if interactive:
                        print()
                    print("Interrupted.", file=sys.stderr)
                    return 130
    
                if not message:
                    continue
    
                command = message.lower()
                if command == "/tools" or command.startswith("/tools "):
                    try:
                        _handle_tools_command(message, tool_session)
                    except ToolCommandUsageError as exc:
                        print(f"Error: {exc}", file=sys.stderr)
                    except Exception as exc:
                        report_error(exc, getattr(args, "debug", app.config.debug))
                    continue
                if command in {"/exit", "/quit", "exit", "quit"}:
                    break
                if command == "/clear":
                    history.clear()
                    pending_images.clear()
                    pending_documents.clear()
                    history_document_count = 0
                    history_document_bytes = 0
                    if show_chat_ui:
                        print("Conversation context and pending attachments cleared.")
                    continue
                if command.startswith("/image"):
                    try:
                        parsed = shlex.split(message)
                        if len(parsed) != 2 or parsed[0].lower() != "/image":
                            raise ValueError("Usage: /image PATH")
                        candidate = load_image(parsed[1])
                        pending_parts = [image.to_message_part() for image in pending_images]
                        history_parts = [
                            part
                            for item in history
                            if isinstance(item.get("content"), (list, tuple))
                            for part in item["content"]
                            if isinstance(part, dict) and part.get("type") == "image_file"
                        ]
                        all_parts = [*history_parts, *pending_parts, candidate.to_message_part()]
                        if len(all_parts) > DEFAULT_MAX_IMAGES:
                            raise ImageInputError(
                                f"At most {DEFAULT_MAX_IMAGES} images are allowed in the conversation context."
                            )
                        total_bytes = sum(int(part["size_bytes"]) for part in all_parts)
                        if total_bytes > DEFAULT_MAX_TOTAL_IMAGE_BYTES:
                            raise ImageInputError(
                                "Combined image size in the conversation exceeds the 16 MiB request limit."
                            )
                        pending_images[:] = list(validate_image_inputs([*pending_images, candidate]))
                        if show_chat_ui:
                            print("Attached image: " + str(candidate.path))
                    except Exception as exc:
                        report_error(exc, getattr(args, "debug", app.config.debug))
                    continue
                if message.lower().startswith("/file"):
                    try:
                        parsed = shlex.split(message)
                        if len(parsed) != 2 or parsed[0].lower() != "/file":
                            raise ValueError("Usage: /file PATH")
                        if history_document_count + len(pending_documents) >= MAX_CHAT_DOCUMENTS:
                            raise DocumentInputError(
                                f"At most {MAX_CHAT_DOCUMENTS} documents may be attached "
                                "to one conversation."
                            )
                        document = load_document(parsed[1])
                        combined_bytes = history_document_bytes + sum(
                            int(item["content_text_size_bytes"]) for item in pending_documents
                        ) + int(document["content_text_size_bytes"])
                        if combined_bytes > MAX_CHAT_DOCUMENT_TEXT_BYTES:
                            raise DocumentInputError(
                                "Combined extracted document text exceeds the 128 KiB chat attachment limit."
                            )
                        pending_documents.append(document)
                        if show_chat_ui:
                            print("Attached document: " + str(document["filename"]))
                    except Exception as exc:
                        report_error(exc, getattr(args, "debug", app.config.debug))
                    continue
    
                user_text = message
                if pending_documents:
                    document_blocks = [
                        f"--- Attached document: {item['filename']} ---\n"
                        f"{item['content_text']}\n"
                        f"--- End attached document: {item['filename']} ---"
                        for item in pending_documents
                    ]
                    user_text += "\n\n" + "\n\n".join(document_blocks)
    
                turn_documents = list(pending_documents)
                has_attachments = bool(pending_images or turn_documents)
                user_content: object = user_text
                if pending_images:
                    parts = [{"type": "text", "text": user_text}]
                    parts.extend(image.to_message_part() for image in pending_images)
                    user_content = parts
                pending_images.clear()
                pending_documents.clear()
                pending_messages = [*history, {"role": "user", "content": user_content}]
    
                stream = InferenceStream(content_title="Assistant", quiet=quiet)
                # Keep ordinary piped text chat quiet, while exposing lifecycle
                # progress for file-bearing requests. Interactive chat retains its
                # normal progress display; --quiet suppresses both paths.
                progress = LifecycleReporter(
                    enabled=not quiet and (interactive or has_attachments),
                    color=False if getattr(args, "no_color", False) else None,
                )
                progress.update("submitting", "Submitting chat request.")
                stream_started = False
    
                def report_progress(stage, message):
                    if not stream_started:
                        progress.update(stage.replace("_", " "), message)
    
                def on_event(channel, value):
                    nonlocal stream_started
                    if channel in {"thinking", "content"}:
                        stream_started = True
                        progress.finish()
                    stream.on_event(channel, value)
    
                try:
                    result = app.run(
                        model=args.model,
                        messages=pending_messages,
                        max_tokens=args.predict,
                        force=args.force,
                        on_event=on_event,
                        on_progress=report_progress,
                    )
                    progress.finish()
                    stream.finish(result)
                    print()
                except KeyboardInterrupt:
                    progress.finish()
                    cancel = getattr(app, "cancel_active_request", None)
                    if callable(cancel):
                        try:
                            cancel()
                        except Exception as exc:
                            report_error(exc, getattr(args, "debug", app.config.debug))
                    stream.finish()
                    print("Inference interrupted; exiting chat.", file=sys.stderr)
                    return 130
                except InferenceCancelledError as exc:
                    progress.finish()
                    stream.finish()
                    print(f"Cancelled: {exc}", file=sys.stderr)
                    continue
                except Exception as exc:
                    progress.finish()
                    stream.finish()
                    report_error(exc, getattr(args, "debug", app.config.debug))
                    continue
    
                response = result.text
                history.extend((
                    {"role": "user", "content": user_content},
                    {"role": "assistant", "content": response},
                ))
                history_document_count += len(turn_documents)
                history_document_bytes += sum(
                    int(item["content_text_size_bytes"]) for item in turn_documents
                )
    
            return 0
        finally:
            tool_session.close()

    return run_with_manager(
        operation,
        manager,
        debug=getattr(args, "debug", None),
        suppress_console_logs=True,
    )
