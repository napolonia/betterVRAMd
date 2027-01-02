import argparse
import json
import queue
import shlex
import sys
import threading
import time
import uuid

from vramd.cli.execution import report_error, run_with_manager
from vramd.cli.chat_terminal import (
    configure_chat_completion,
    configure_chat_readline,
    restore_chat_completion,
    save_chat_readline_history,
)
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
        # Keep CLI activity correlation out of the API's numeric request-id
        # namespace so a shared Runtime Owner cannot publish it into a WebUI stream.
        owner_request_id = (
            f"{self.session_id}:{request_id}"
            if request_id is not None else self.session_id
        )
        return self._owner().invoke_cli_tool_action(
            plugin_id, component_id, action_id, arguments, self.session_id,
            request_id=owner_request_id, tool_call_id=tool_call_id, tool_name=tool_name,
            new_tool_event_id=event_id,
        )

    def get_tool_event(self, tool_event_id):
        return self._owner().get_cli_tool_event(self.session_id, tool_event_id)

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
    if len(parts) == 1:
        return "list", None
    if len(parts) == 2 and parts[1].lower() in {"list", "--expanded"}:
        return ("expanded" if parts[1].lower() == "--expanded" else "list"), None
    if len(parts) == 3 and parts[1].lower() == "list" and parts[2].lower() == "--expanded":
        return "expanded", None
    if len(parts) == 2 and parts[1].lower() == "help":
        return "help", None
    if len(parts) != 3 or parts[1].lower() not in {"enable", "disable", "reset"}:
        raise ToolCommandUsageError(
            "Usage: /tools [list] [--expanded] | /tools --expanded | "
            "/tools enable PLUGIN/COMPONENT | /tools disable PLUGIN/COMPONENT | "
            "/tools reset PLUGIN/COMPONENT"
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


_TOOLS_USAGE = (
    "Usage: /tools [--expanded] | /tools enable PLUGIN/COMPONENT | "
    "/tools disable PLUGIN/COMPONENT | /tools reset PLUGIN/COMPONENT"
)


def _format_tool_inventory(tools, *, expanded=False):
    if not tools:
        return "No installed Tools were found.\n\n" + _TOOLS_USAGE
    lines = ["Tools for this CLI chat:"]
    for tool in tools:
        identity = f"{tool.get('plugin_id', '?')}/{tool.get('component_id', '?')}"
        name = tool.get("name") or tool.get("component_id") or identity
        plugin_name = tool.get("plugin_name")
        display_name = f"{plugin_name} / {name}" if plugin_name and plugin_name != name else name
        override = tool.get("chat_override")
        effective_enabled = (
            bool(tool.get("global_enabled")) if override is None else bool(override)
        )
        state = "ENABLED" if effective_enabled else "DISABLED"
        if not expanded:
            lines.append(f"  {display_name}  {state}")
            continue

        global_state = "globally enabled" if tool.get("global_enabled") else "globally disabled"
        chat_state = (
            "disabled in this chat" if override is False
            else ("inherits global setting" if override is None else "enabled in this chat")
        )
        readiness = "ready" if tool.get("available") else "not currently available"
        lines.append(f"  {display_name} [{identity}]")
        lines.append(f"    Chat: {state.lower()} ({chat_state})")
        lines.append(f"    Global: {global_state}")
        lines.append(f"    Availability: {readiness}")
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
    lines.extend(("", _TOOLS_USAGE))
    return "\n".join(lines)

def _handle_tools_command(message, session):
    parsed = _parse_tools_command(message)
    if parsed is None:
        return False
    action, target = parsed
    if action in {"list", "expanded"}:
        print(_format_tool_inventory(session.list_tools(), expanded=action == "expanded"))
        return True
    if action == "help":
        print(_TOOLS_USAGE)
        return True
    plugin_id, component_id = target
    active = {"enable": True, "disable": False, "reset": None}[action]
    state = session.set_tool(plugin_id, component_id, active)
    label = "reset to global default" if active is None else ("enabled" if active else "disabled")
    print(f"Tool {plugin_id}/{component_id} {label} for this CLI chat.")
    if state.get("available") is False and active is True:
        print("The Tool is selected but is not currently ready.")
    return True



def _format_cli_tool_result(value):
    """Render a native Tool result for the interactive CLI."""
    if isinstance(value, str):
        return value

    if isinstance(value, dict):
        content = value.get("content")
        if isinstance(content, list):
            rendered = []
            for item in content:
                if isinstance(item, dict) and isinstance(item.get("text"), str):
                    rendered.append(item["text"])
                else:
                    rendered.append(json.dumps(
                        item, ensure_ascii=False, indent=2, default=str
                    ))
            if rendered:
                return "\n".join(rendered)

        structured = value.get("structuredContent")
        if isinstance(structured, dict):
            return json.dumps(
                structured, ensure_ascii=False, indent=2, default=str
            )

    return json.dumps(value, ensure_ascii=False, indent=2, default=str)




def _run_cli_tool_operation_interruptibly(
    session, event_id, operation, *, recover_pending_approval=True,
):
    outcome = {}
    finished = threading.Event()

    def invoke():
        try:
            outcome["result"] = operation()
        except BaseException as exc:
            outcome["error"] = exc
        finally:
            finished.set()

    def event_response():
        event = session.get_tool_event(event_id)
        if not isinstance(event, dict):
            return None
        status = event.get("status")
        if status == "awaiting_approval":
            approval = event.get("approval_request")
            if recover_pending_approval and isinstance(approval, dict):
                return {
                    "ok": False,
                    "approval_request": approval,
                    "tool_event_id": event_id,
                }
            return None
        if status == "completed":
            return {
                "ok": True,
                "result": event.get("result"),
                "tool_event_id": event_id,
            }
        if status in {"failed", "cancelled", "interrupted"}:
            return {
                "ok": False,
                "status": status,
                "error": event.get("error") if isinstance(event.get("error"), dict) else {
                    "code": "tool_invocation_failed",
                    "message": "Tool action did not complete successfully.",
                },
                "tool_event_id": event_id,
            }
        return None

    thread = threading.Thread(
        target=invoke, name="cli-tool-operation", daemon=True
    )
    thread.start()
    try:
        while not finished.wait(0.1):
            pass
        if "result" in outcome:
            thread.join()
            result = outcome["result"]
            if not isinstance(result, dict):
                raise RuntimeError("Runtime Owner returned an invalid CLI Tool result.")
            return result

        error = outcome.get("error")
        try:
            response = event_response()
        except Exception as event_error:
            thread.join()
            if error is not None:
                raise error from event_error
            raise event_error
        if response is not None:
            thread.join()
            return response

        # The short-lived invocation RPC may time out while the owner-owned
        # operation continues. Recover its terminal result from session memory.
        while True:
            try:
                response = event_response()
            except Exception as exc:
                if error is not None:
                    raise error from exc
                raise
            if response is not None:
                thread.join()
                return response
            if finished.is_set() and not recover_pending_approval:
                try:
                    event = session.get_tool_event(event_id)
                except Exception:
                    if error is not None:
                        raise error
                    raise
                if event.get("status") == "awaiting_approval":
                    return {
                        "ok": False,
                        "status": "awaiting_approval",
                        "tool_event_id": event_id,
                        "error": {
                            "code": "approval_resolution_timeout",
                            "message": "The CLI approval continuation did not complete.",
                        },
                    }
            time.sleep(0.1)
    except KeyboardInterrupt:
        cancel_sent = False
        while True:
            try:
                event = session.get_tool_event(event_id)
                status = event.get("status") if isinstance(event, dict) else None
                if status == "running" and not cancel_sent:
                    try:
                        cancellation = session.cancel_tool_action(event_id)
                        cancel_sent = (
                            isinstance(cancellation, dict)
                            and cancellation.get("cancel_requested") is True
                        )
                    except Exception as exc:
                        # The event becomes "running" just before the canonical
                        # dispatcher registers its cancellable operation handle.
                        cancel_sent = (
                            getattr(exc, "code", None) != "tool_operation_not_active"
                        )
                elif (
                    status in {"completed", "failed", "cancelled", "interrupted", "awaiting_approval"}
                    or (status == "pending" and finished.is_set())
                ):
                    break
            except Exception:
                if finished.is_set():
                    break
            if finished.is_set() and cancel_sent:
                try:
                    event = session.get_tool_event(event_id)
                    if event.get("status") != "running":
                        break
                except Exception:
                    break
            time.sleep(0.1)
        thread.join()
        raise


def _invoke_cli_tool_action_interruptibly(
    session, binding, arguments, *, request_id, tool_call_id, tool_name, event_id,
):
    return _run_cli_tool_operation_interruptibly(
        session,
        event_id,
        lambda: session.invoke_tool_action(
            binding.plugin_id,
            binding.component_id,
            binding.action_id,
            arguments,
            request_id=request_id,
            tool_call_id=tool_call_id,
            tool_name=tool_name,
            new_tool_event_id=event_id,
        ),
    )


def _resolve_cli_tool_approval_interruptibly(
    session, request_id, event_id, decision,
):
    return _run_cli_tool_operation_interruptibly(
        session,
        event_id,
        lambda: session.resolve_tool_approval(
            request_id, event_id, decision
        ),
        recover_pending_approval=False,
    )


def _dispatch_cli_tool_call(
    session,
    catalog,
    event,
    *,
    request_id,
    submit_tool_result,
    interactive,
    protocol_messages,
    quiet=False,
):
    call_id = event.get("tool_call_id")
    function_name = event.get("name")
    arguments = event.get("arguments")
    turn_id = event.get("turn_id")
    if (
        not isinstance(call_id, str) or not call_id or len(call_id) > 128
        or not isinstance(function_name, str) or not function_name
        or not isinstance(turn_id, str) or not turn_id
        or not isinstance(arguments, dict)
    ):
        raise RuntimeError("Worker returned a malformed native Tool call.")
    try:
        arguments_text = json.dumps(
            arguments, ensure_ascii=False, allow_nan=False, separators=(",", ":")
        )
        encoded = arguments_text.encode("utf-8")
    except (TypeError, ValueError, UnicodeError) as exc:
        raise RuntimeError("Worker returned invalid Tool arguments.") from exc

    binding = catalog.resolve(function_name)
    if binding is None:
        content = json.dumps({
            "error": {
                "code": "tool_name_unrecognized",
                "message": "The model returned a Tool name outside this request's catalogue.",
            }
        }, separators=(",", ":"))
        protocol_messages.extend([
            {
                "role": "assistant", "content": None,
                "tool_calls": [{
                    "id": call_id, "type": "function",
                    "function": {"name": function_name, "arguments": arguments_text},
                }],
            },
            {"role": "tool", "tool_call_id": call_id, "content": content},
        ])
        submit_tool_result({
            "turn_id": turn_id,
            "tool_call_id": call_id,
            "status": "failed",
            "content": content,
        })
        return

    if len(encoded) > 256 * 1024:
        content = json.dumps({
            "error": {
                "code": "tool_arguments_too_large",
                "message": "Tool arguments exceed the supported size limit.",
            }
        }, separators=(",", ":"))
        protocol_messages.extend([
            {
                "role": "assistant", "content": None,
                "tool_calls": [{
                    "id": call_id, "type": "function",
                    "function": {"name": function_name, "arguments": arguments_text},
                }],
            },
            {"role": "tool", "tool_call_id": call_id, "content": content},
        ])
        submit_tool_result({
            "turn_id": turn_id,
            "tool_call_id": call_id,
            "status": "failed",
            "content": content,
        })
        return

    event_id = uuid.uuid4().hex
    try:
        summary_enabled = session.tool_summary_enabled(
            binding.plugin_id, binding.component_id
        )
    except Exception:
        summary_enabled = False
    try:
        response = _invoke_cli_tool_action_interruptibly(
            session, binding, arguments,
            request_id=request_id,
            tool_call_id=call_id,
            tool_name=function_name,
            event_id=event_id,
        )
    except KeyboardInterrupt:
        raise
    except Exception as exc:
        response = {
            "ok": False,
            "tool_event_id": event_id,
            "error": {
                "code": str(getattr(exc, "code", "tool_invocation_failed"))[:128],
                "message": "Tool action could not be invoked.",
            },
        }

    approval = response.get("approval_request")
    if isinstance(approval, dict):
        permissions = approval.get("permissions")
        permission_text = (
            ", ".join(str(item) for item in permissions)
            if isinstance(permissions, list) and permissions else "no declared permissions"
        )
        if interactive:
            print(
                f"Tool {binding.plugin_id}/{binding.component_id} requires approval "
                f"({permission_text})."
            )
            choice = input(
                "Allow once [y], remember for this CLI chat [r], deny [N]? "
            ).strip().lower()
            decision = (
                "allow_once" if choice in {"y", "yes"}
                else "remember" if choice in {"r", "remember"}
                else "deny"
            )
        else:
            print(
                f"Tool {binding.plugin_id}/{binding.component_id} requires approval; "
                "denying because this CLI session is non-interactive.",
                file=sys.stderr,
            )
            decision = "deny"
        response = _resolve_cli_tool_approval_interruptibly(
            session,
            approval.get("request_id", ""),
            response.get("tool_event_id", event_id),
            decision,
        )

    tool_event_id = response.get("tool_event_id", event_id)
    if response.get("ok") is True:
        status = "completed"
        content_value = response.get("result")
        if not quiet:
            print(f"Tool {binding.plugin_id}/{binding.component_id}: completed.")
    else:
        error = response.get("error")
        error = error if isinstance(error, dict) else {
            "code": "tool_action_failed",
            "message": "Tool action failed.",
        }
        denied = response.get("status") == "cancelled" or error.get("code") == "user_denied"
        status = "denied" if denied else "failed"
        content_value = {"error": error}
        if not quiet:
            print(
                f"Tool {binding.plugin_id}/{binding.component_id}: {status}.",
                file=sys.stderr if status == "failed" else sys.stdout,
            )
    if not quiet:
        heading = "Tool result" if response.get("ok") is True else "Tool error details"
        print(f"{heading} ({binding.plugin_id}/{binding.component_id}):")
        rendered_result = _format_cli_tool_result(content_value)
        if rendered_result:
            print(rendered_result)

    try:
        content = json.dumps(
            content_value, ensure_ascii=False, allow_nan=False, separators=(",", ":")
        )
    except (TypeError, ValueError, UnicodeError, RecursionError):
        status = "failed"
        content = json.dumps({
            "error": {
                "code": "tool_result_serialization_failed",
                "message": "Tool result could not be transferred to the model.",
            }
        }, separators=(",", ":"))
    payload = {
        "turn_id": turn_id,
        "tool_call_id": call_id,
        "status": status,
        "content": content,
        "summary_enabled": summary_enabled,
    }
    if isinstance(tool_event_id, str) and tool_event_id:
        payload["tool_event_id"] = tool_event_id
    protocol_messages.extend([
        {
            "role": "assistant", "content": None,
            "tool_calls": [{
                "id": call_id, "type": "function",
                "function": {"name": function_name, "arguments": arguments_text},
            }],
        },
        {"role": "tool", "tool_call_id": call_id, "content": content},
    ])
    submit_tool_result(payload)


def _run_cli_native_tool_turn(
    app,
    *,
    model,
    messages,
    max_tokens,
    force,
    catalog,
    session,
    on_event,
    on_progress,
    interactive,
    protocol_messages,
    quiet=False,
):
    events = queue.Queue()
    finished = threading.Event()
    state = {}

    def run_inference():
        try:
            state["result"] = app.run(
                model=model,
                messages=messages,
                max_tokens=max_tokens,
                force=force,
                tools=list(catalog.definitions),
                native_model_turn=True,
                on_event=lambda channel, value: events.put(("event", channel, value)),
                on_progress=lambda stage, message: events.put(
                    ("progress", stage, message)
                ),
                on_request_started=lambda request_id: state.update(
                    request_id=request_id
                ),
                on_turn_event=lambda event: events.put(("worker_event", event)),
                on_turn_started=lambda turn_id, submit: events.put(
                    ("turn_started", turn_id, submit)
                ),
            )
        except BaseException as exc:
            state["error"] = exc
        finally:
            finished.set()

    thread = threading.Thread(
        target=run_inference, name="cli-native-tool-turn", daemon=True
    )
    thread.start()
    try:
        while not finished.is_set() or not events.empty():
            try:
                item = events.get(timeout=0.1)
            except queue.Empty:
                continue
            kind = item[0]
            if kind == "event":
                on_event(item[1], item[2])
            elif kind == "progress":
                on_progress(item[1], item[2])
            elif kind == "turn_started":
                state["turn_id"] = item[1]
                state["submit_tool_result"] = item[2]
            elif kind == "worker_event":
                event = item[1]
                if not isinstance(event, dict) or event.get("type") != "tool_call":
                    continue
                if event.get("turn_id") != state.get("turn_id"):
                    raise RuntimeError(
                        "Native Worker Tool call does not belong to the registered turn."
                    )
                submit = state.get("submit_tool_result")
                if not callable(submit):
                    raise RuntimeError(
                        "Native Worker Tool call arrived before turn registration."
                    )
                _dispatch_cli_tool_call(
                    session,
                    catalog,
                    event,
                    request_id=state.get("request_id"),
                    submit_tool_result=submit,
                    interactive=interactive,
                    protocol_messages=protocol_messages,
                    quiet=quiet,
                )
    except BaseException:
        cancel = getattr(app, "cancel_active_request", None)
        if callable(cancel):
            try:
                cancel()
            except Exception:
                pass
        thread.join()
        raise
    thread.join()
    if "error" in state:
        raise state["error"]
    return state.get("result")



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
        # Quiet mode suppresses banners and routine logs, not the live status
        # of an operation that may otherwise leave the terminal silent.
        progress = LifecycleReporter(
            enabled=True,
            color=False if getattr(args, "no_color", False) else None,
        )
        progress.update("submitting", "Submitting inference request.")
        response_started = False

        def report_progress(stage, message):
            # Once response text is streaming, lifecycle updates (notably the
            # Scheduler's final Sleep transition) must not share the terminal
            # with the response body.
            if not response_started:
                progress.update(stage.replace("_", " "), message)

        def on_event(channel, value):
            nonlocal response_started
            response_started = True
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
        show_input_prompt = interactive
        if show_chat_ui:
            implicit_model = getattr(app, "get_inference_model", None)
            selected_model = args.model or (
                implicit_model() if callable(implicit_model) else app.get_default_model()
            ) or "default model"
            print(
                f"Chatting with {selected_model}. "
                "Use /help for chat commands, /image PATH or /file PATH to attach media/documents, "
                "/tools to inspect or configure Tools, /clear to reset context, or /exit to leave."
            )

        tool_session = CLIToolSession(app)
        readline_state = None
        completion_state = None
        try:
            tool_session.start_auto_start_tools()
            if interactive:
                if getattr(args, "_inside_shell", False):
                    completion_state = configure_chat_completion(tool_session)
                else:
                    readline_state = configure_chat_readline(tool_session)
            while True:
                try:
                    message = input("You> " if show_input_prompt else "").strip()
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
                if command in {"/help", "/help chat"}:
                    print(
                        "Chat commands:\n"
                        "  /help                 Show this help\n"
                        "  /model                Show the selected model\n"
                        "  /tools [list]         List Tools (name and chat enablement)\n"
                        "  /tools --expanded     Show availability and dependency details\n"
                        "  /tools enable PLUGIN/COMPONENT\n"
                        "  /tools disable PLUGIN/COMPONENT\n"
                        "  /tools reset PLUGIN/COMPONENT\n"
                        "  /image PATH           Attach an image\n"
                        "  /file PATH            Attach a text document\n"
                        "  /clear (or clear)     Clear conversation context\n"
                        "  /exit (or exit)       Leave chat"
                    )
                    continue
                if command == "/model" or command.startswith("/model "):
                    try:
                        model_parts = shlex.split(message)
                    except ValueError as exc:
                        print(f"Invalid /model command: {exc}", file=sys.stderr)
                        continue
                    if len(model_parts) == 1:
                        implicit_model = getattr(app, "get_inference_model", None)
                        selected_model = args.model or (
                            implicit_model()
                            if callable(implicit_model)
                            else app.get_default_model()
                        ) or "default model"
                        print(f"Selected model: {selected_model}")
                    elif len(model_parts) == 2 and model_parts[1] in {"-h", "--help"}:
                        print("Usage: /model (show the model selected for this chat)")
                        print(
                            "Model selection is fixed when chat starts; "
                            "pass -m/--model to vramd chat."
                        )
                    else:
                        print(
                            "Usage: /model. Model selection is fixed when chat starts.",
                            file=sys.stderr,
                        )
                    continue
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
                if command in {"/clear", "clear"}:
                    history.clear()
                    pending_images.clear()
                    pending_documents.clear()
                    history_document_count = 0
                    history_document_bytes = 0
                    if show_chat_ui:
                        print("Conversation context and pending attachments cleared.")
                    continue
                if command.startswith("/") and not command.startswith(("/image", "/file")):
                    print(
                        f"Unknown chat command: {message}. "
                        "Type /help for available commands.",
                        file=sys.stderr,
                    )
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
                # progress display even in quiet mode; quiet suppresses banners/logs.
                progress = LifecycleReporter(
                    enabled=interactive or has_attachments,
                    color=False if getattr(args, "no_color", False) else None,
                )
                stream_started = False
                progress.update("submitting", "Submitting chat turn.")
    
                def report_progress(stage, message):
                    if not stream_started:
                        if (
                            str(stage).strip().lower() == "inference"
                            and str(message).strip().lower() == "inference"
                        ):
                            return
                        progress.update(stage.replace("_", " "), message)
    
                def on_event(channel, value):
                    nonlocal stream_started
                    if channel in {"thinking", "content"}:
                        stream_started = True
                        progress.finish()
                    stream.on_event(channel, value)
    
                protocol_messages = []
                try:
                    catalog_builder = getattr(
                        tool_session, "build_model_tool_catalog", None
                    )
                    catalog = None
                    if callable(catalog_builder):
                        try:
                            catalog = catalog_builder()
                        except Exception as exc:
                            report_error(
                                exc, getattr(args, "debug", app.config.debug)
                            )
                    if catalog is not None and getattr(catalog, "definitions", None):
                        result = _run_cli_native_tool_turn(
                            app,
                            model=args.model,
                            messages=pending_messages,
                            max_tokens=args.predict,
                            force=args.force,
                            catalog=catalog,
                            session=tool_session,
                            on_event=on_event,
                            on_progress=report_progress,
                            interactive=interactive,
                            protocol_messages=protocol_messages,
                            quiet=quiet,
                        )
                    else:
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
                    *protocol_messages,
                    {"role": "assistant", "content": response},
                ))
                history_document_count += len(turn_documents)
                history_document_bytes += sum(
                    int(item["content_text_size_bytes"]) for item in turn_documents
                )
    
            return 0
        finally:
            save_chat_readline_history(readline_state)
            restore_chat_completion(completion_state)
            tool_session.close()

    return run_with_manager(
        operation,
        manager,
        debug=getattr(args, "debug", None),
        suppress_console_logs=True,
    )
