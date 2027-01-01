"""End-to-end fake-model + test-fixture Tool tests through trusted chat orchestration."""

from __future__ import annotations

import json
from contextlib import nullcontext
import sys
import time
import zipfile
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
import urllib.request

import pytest

from vramd.api.server import BetterVRAMdAPI
from vramd.db import ConversationDatabase
from vramd.db.attachments import AttachmentStore
from vramd.inference.base import InferenceResult, InferenceToolCall
from vramd.plugins.chat_continuations import ChatContinuationError
from vramd.plugins.action_authorization import (
    ActionApprovalStore,
    ActionAuthorizationError,
    ActionAuthorizationService,
    ActionExecutionContext,
)
from vramd.plugins.installation import install_package
from vramd.plugins.registry import PluginRegistry
from vramd.plugins.runtime_service import PluginRuntimeService
from vramd.plugins.tool_availability import (
    ToolAvailabilityService,
    ToolAvailabilityStore,
)
from vramd.plugins.linux_sandbox import probe_linux_sandbox


def _function_with_argument(definitions, argument_name):
    return next(
        item["function"]
        for item in definitions
        if argument_name in (
            item.get("function", {})
            .get("parameters", {})
            .get("properties", {})
        )
    )


def _stub_integration_instance_dispatch(api):
    api._resolve_tool_integration_instance = lambda **_kwargs: (None, object())
    api.integration_config_store = SimpleNamespace(
        resolve_effective_config=lambda *_args, **_kwargs: {},
        effective_config_fingerprint=lambda _config: "0" * 64,
        lease_instance=lambda *_args: nullcontext(),
    )


def build_package() -> bytes:
    # Keep the integration package self-contained. It is generated inside the
    # test instead of depending on the retired shared mock-tool fixture.
    manifest = {
        "manifest_version": 1,
        "plugin": {
            "id": "mock-test-tool",
            "name": "Chat Tool Integration Fixture",
            "version": "1.0.1",
            "description": "A local deterministic fixture for chat Tool integration tests.",
            "publisher": "betterVRAMd tests",
        },
        "runtime": {"kind": "python", "entrypoint": "plugin.py"},
        "components": [{
            "id": "test_tool",
            "type": "tool",
            "name": "Test Tool",
            "description": "Returns deterministic test data or a controlled failure.",
            "dependencies": [],
            "actions": [
                {
                    "id": "echo",
                    "name": "Echo test input",
                    "description": "Echo test input: returns the supplied message and optional label.",
                    "permissions": ["testing.echo"],
                    "input_schema": {
                        "type": "object",
                        "properties": {
                            "message": {"type": "string", "minLength": 1, "maxLength": 500},
                            "label": {"type": "string", "maxLength": 80},
                        },
                        "required": ["message"],
                        "additionalProperties": False,
                    },
                },
                {
                    "id": "controlled_failure",
                    "name": "Controlled failure",
                    "description": "Return a controlled test failure: emits a predictable test error.",
                    "permissions": ["testing.failure"],
                    "input_schema": {
                        "type": "object",
                        "properties": {"reason": {"type": "string", "maxLength": 120}},
                        "additionalProperties": False,
                    },
                },
            ],
        }],
    }
    plugin_source = """from __future__ import annotations
import json
import sys

def send(message):
    sys.stdout.write(json.dumps(message, ensure_ascii=False, separators=(",", ":")) + "\\n")
    sys.stdout.flush()

def handle(method, params):
    if method == "initialize":
        if params.get("protocolVersion") != "1" or params.get("pluginId") != "mock-test-tool":
            raise ValueError("Unsupported initialization request.")
        return {"protocolVersion": "1"}
    if method == "tools/call":
        if params.get("componentId") != "test_tool":
            return {"ok": False, "error": {"code": "invalid_test_call", "message": "Invalid test action."}}
        action = params.get("actionId")
        arguments = params.get("arguments") or {}
        if action == "echo":
            return {"ok": True, "result": {
                "message": arguments["message"],
                "label": arguments.get("label"),
                "fixture": "mock-test-tool",
                "note": "Generated locally by the integration fixture.",
            }}
        if action == "controlled_failure":
            return {"ok": False, "error": {
                "code": "mock_test_failure",
                "message": "Controlled test failure.",
            }}
        return {"ok": False, "error": {"code": "unknown_test_action", "message": "Unknown test action."}}
    if method == "shutdown":
        return {}
    raise ValueError("Unsupported RPC method.")

for raw in sys.stdin:
    try:
        request = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        continue
    if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
        continue
    method = request.get("method")
    if method == "initialized":
        continue
    request_id = request.get("id")
    try:
        result = handle(method, request.get("params") or {})
        if request_id is not None:
            send({"jsonrpc": "2.0", "id": request_id, "result": result})
    except Exception:
        if request_id is not None:
            send({"jsonrpc": "2.0", "id": request_id, "error": {
                "code": -32000, "message": "Test plugin request failed.",
            }})
    if method == "shutdown":
        break
"""
    output = BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", json.dumps(manifest))
        archive.writestr("plugin.py", plugin_source)
    return output.getvalue()


class DeterministicFakeModelManager:
    """A scheduler submission boundary backed by deterministic model responses."""

    def __init__(self, tmp_path: Path):
        self.config = SimpleNamespace(
            api_host="127.0.0.1",
            api_port=0,
            api_authentication=False,
            api_api_key_file=None,
            plugin_runtime_enabled=False,
            plugin_data_directory=tmp_path / "application-data",
            plugin_workspace_directory=tmp_path / "application-workspaces",
        )
        self.scheduler = SimpleNamespace(history_limit=16)
        self.conversation_database = ConversationDatabase(
            tmp_path / "conversations.sqlite3"
        )
        self.attachment_store = AttachmentStore(
            tmp_path / "attachments", self.conversation_database
        )
        self.api = None
        self.requests = []
        self._request_id = 100
        self.sleep_calls = []
        self.action_id = "echo"

    def submit_request(self, **kwargs):
        self._request_id += 1
        request = SimpleNamespace(request_id=self._request_id)
        self.requests.append(kwargs)
        kwargs["on_submitted"](request)

        messages = kwargs["messages"]
        tool_messages = [item for item in messages if item.get("role") == "tool"]
        if tool_messages:
            assistant_turns = [
                item for item in messages
                if item.get("role") == "assistant" and item.get("tool_calls")
            ]
            calls = [
                call for assistant_turn in assistant_turns
                for call in assistant_turn["tool_calls"]
            ]
            assert [item["tool_call_id"] for item in tool_messages] == [
                item["id"] for item in calls
            ]
            outcomes = [json.loads(item["content"]) for item in tool_messages]
            if self.action_id == "multi_round" and len(assistant_turns) == 1:
                failure = _function_with_argument(
                    kwargs.get("tools") or (), "reason"
                )
                result = InferenceResult(
                    text="",
                    prompt_tokens=6,
                    completion_tokens=2,
                    finish_reason="tool_calls",
                    tool_calls=(
                        InferenceToolCall(
                            id="fake-call-round-2",
                            name=failure["name"],
                            arguments={"reason": "second bounded round"},
                        ),
                    ),
                )
            elif self.action_id == "multi_round":
                # The final model response should describe the latest round's
                # outcome, not summarize all accumulated Tool history as a batch.
                outcome = outcomes[-1]
                if outcome["status"] == "completed":
                    text = "The mock Tool returned: " + outcome["result"]["message"]
                else:
                    text = (
                        "The mock Tool failed safely with code "
                        + outcome["error"]["code"]
                        + "."
                    )
                result = InferenceResult(
                    text=text,
                    prompt_tokens=7,
                    completion_tokens=5,
                    finish_reason="stop",
                )
            else:
                if len(outcomes) == 1:
                    outcome = outcomes[0]
                    if outcome["status"] == "completed":
                        text = (
                            "The mock Tool returned: "
                            + outcome["result"]["message"]
                        )
                    else:
                        text = (
                            "The mock Tool failed safely with code "
                            + outcome["error"]["code"]
                            + "."
                        )
                else:
                    text = "Batch results: " + "; ".join(
                        (
                            f"{outcome['status']}:{outcome['result']['message']}"
                            if outcome["status"] == "completed"
                            else f"{outcome['status']}:{outcome['error']['code']}"
                        )
                        for outcome in outcomes
                    )
                result = InferenceResult(
                    text=text,
                    prompt_tokens=7,
                    completion_tokens=5,
                    finish_reason="stop",
                )
        else:
            definitions = kwargs.get("tools") or ()
            if not definitions:
                result = InferenceResult(
                    text="Ordinary chat completed without Tools.",
                    prompt_tokens=5,
                    completion_tokens=4,
                    finish_reason="stop",
                )
            else:
                assert len(definitions) == 2
                if self.action_id == "both":
                    echo = _function_with_argument(definitions, "message")
                    failure = _function_with_argument(definitions, "reason")
                    calls = (
                        InferenceToolCall(
                            id="fake-call-echo",
                            name=echo["name"],
                            arguments={
                                "message": "first batch result",
                                "label": "slice-39-batch",
                            },
                        ),
                        InferenceToolCall(
                            id="fake-call-failure",
                            name=failure["name"],
                            arguments={"reason": "second batch result"},
                        ),
                    )
                else:
                    function = _function_with_argument(
                        definitions,
                        "message" if self.action_id in {"echo", "multi_round"}
                        else "reason",
                    )
                    arguments = (
                        {
                            "message": "hello from deterministic fake model",
                            "label": "slice-39",
                        }
                        if self.action_id in {"echo", "multi_round"}
                        else {"reason": "exercise controlled failure"}
                    )
                    calls = (
                        InferenceToolCall(
                            id="fake-call-1",
                            name=function["name"],
                            arguments=arguments,
                        ),
                    )
                result = InferenceResult(
                    text="",
                    prompt_tokens=5,
                    completion_tokens=2,
                    finish_reason="tool_calls",
                    tool_calls=calls,
                )

        self.api._publish_stream_event(
            request.request_id,
            {
                "type": "completed",
                "request": SimpleNamespace(
                    status="completed",
                    result=result,
                    error=None,
                ),
            },
        )
        return request

    def sleep_model(self, model_name):
        self.sleep_calls.append(model_name)


@pytest.fixture
def mock_tool_chat(tmp_path):
    if sys.platform != "linux":
        pytest.skip("The real plugin sandbox integration requires Linux.")
    sandbox = probe_linux_sandbox()
    if not sandbox.ready_for_backend:
        pytest.skip(
            "Real Bubblewrap sandbox prerequisites unavailable: "
            f"{sandbox.namespace_error or sandbox.failure_code}"
        )

    manager = DeterministicFakeModelManager(tmp_path)
    api = BetterVRAMdAPI(manager, manager.config, queue_worker=False)
    manager.api = api

    plugin_root = tmp_path / "installed-plugins"
    registry = PluginRegistry(tmp_path / "installed_plugins.json")
    package_path = tmp_path / "mock-test-tool.bvrplugin"
    package_path.write_bytes(build_package())
    installed = install_package(package_path, plugin_root)
    registry.register_installation(installed.plugin_id, installed.plugin_version)

    api.plugin_root = plugin_root
    api.plugin_registry = registry
    api.plugin_action_approval_store = ActionApprovalStore(
        tmp_path / "action-approvals.sqlite3"
    )
    api.plugin_action_authorization = ActionAuthorizationService(
        approval_store=api.plugin_action_approval_store,
        manifest_resolver=api._resolve_installed_plugin_manifest,
    )
    api.plugin_tool_availability_store = ToolAvailabilityStore(
        tmp_path / "tool-availability.sqlite3"
    )
    api.plugin_tool_availability = ToolAvailabilityService(
        api.plugin_tool_availability_store,
        api._resolve_installed_plugin_manifest,
        installation_identity=lambda plugin_id: (
            registry.get_entry(plugin_id).installed_at
        ),
    )
    api.plugin_tool_availability.set_global(
        "mock-test-tool", "test_tool", True
    )

    runtime = PluginRuntimeService.from_application(
        enabled=True,
        registry=registry,
        plugin_root=plugin_root,
        python_executable=sys.executable,
        application_package=Path(__file__).resolve().parents[1] / "vramd",
        runtime_roots=tuple(dict.fromkeys((Path(sys.prefix), Path(sys.base_prefix)))),
        data_root=tmp_path / "plugin-data",
        workspace_root=tmp_path / "plugin-workspaces",
    )
    api.plugin_runtime_service = runtime
    # This fixture has no canonical Installation Manager state path, so HTTP
    # inventory reads use the same pathless application runtime as embedded
    # hosts rather than attaching to the user's persistent Runtime Owner.
    api._toolbox_lifecycle_owner = api._get_toolbox_application_runtime()
    started = runtime.start("mock-test-tool")
    assert started["state"] == "running", started
    # Match the real-runtime stability check: a successful initialize handshake
    # alone must not hide a process that exits immediately afterwards.
    time.sleep(2.5)
    assert runtime.status("mock-test-tool")["state"] == "running"

    conversation = manager.conversation_database.create_conversation(
        "Slice 39 mock-model integration"
    )
    try:
        yield api, manager, conversation
    finally:
        runtime.close()


def _persist_user_turn(manager, conversation_id, context, messages) -> None:
    """Mirror the durable user-message write performed by the chat API before queueing."""
    manager.conversation_database.append_message(
        conversation_id,
        "user",
        messages[0]["content"],
        client_message_id=context["current_client_message_id"],
    )


def _remember_mock_action(api, conversation_id, action_id):
    context = ActionExecutionContext(
        "chat", conversation_id, True, True, "a" * 32
    )
    decision = api.plugin_action_authorization.request(
        "mock-test-tool", "test_tool", action_id, context
    )
    assert decision.approval_request is not None
    api.plugin_action_authorization.remember_for_context(
        decision.approval_request.request_id,
        "mock-test-tool",
        "test_tool",
        action_id,
        context,
    )


@pytest.mark.parametrize(
    ("action_id", "expected_status", "expected_text"),
    [
        (
            "echo",
            "completed",
            "The mock Tool returned: hello from deterministic fake model",
        ),
        (
            "controlled_failure",
            "failed",
            "The mock Tool failed safely with code mock_test_failure.",
        ),
    ],
)
def test_fake_model_round_trip_uses_trusted_mock_tool_runtime(
    mock_tool_chat, action_id, expected_status, expected_text
):
    api, manager, conversation = mock_tool_chat
    conversation_id = conversation["id"]
    manager.action_id = action_id
    _remember_mock_action(api, conversation_id, action_id)

    initial_catalog = api._build_chat_tool_catalog(conversation_id)
    assert len(initial_catalog.definitions) == 2
    state = {"request_id": None}
    messages = [{"role": "user", "content": "Use the mock Tool."}]
    context = {
        "conversation_id": conversation_id,
        "current_client_message_id": "slice39-user-message",
        "client_message_ids": ["slice39-user-message"],
    }
    _persist_user_turn(manager, conversation_id, context, messages)

    initial = api._run_queued_stream(
        model_name="deterministic-fake-model",
        prompt=None,
        messages=messages,
        options={},
        priority=0,
        on_request_started=lambda request_id: state.update(request_id=request_id),
        conversation_context=context,
        tool_catalog=initial_catalog,
        on_token=lambda _token: None,
        on_event=lambda *_args: None,
        on_progress=lambda *_args: None,
        is_disconnected=lambda: False,
        write_keepalive=lambda: True,
        write_submitted=lambda _request_id: True,
    )

    result, rounds, loop_status, _usage, _elapsed = api._run_chat_tool_loop(
        result=initial,
        messages=messages,
        model_name="deterministic-fake-model",
        options={},
        priority=0,
        conversation_context=context,
        on_request_started=lambda request_id: state.update(request_id=request_id),
        get_request_id=lambda: state["request_id"],
        on_event=lambda *_args: None,
        on_progress=lambda *_args: None,
        is_disconnected=lambda: False,
        write_keepalive=lambda: True,
        write_submitted=lambda _request_id: True,
    )

    assert result.text == expected_text
    assert loop_status == "completed"
    assert len(rounds) == 1
    assert rounds[0]["tool_results"][0]["status"] == expected_status
    assert len(manager.requests) == 2

    first_request = manager.requests[0]
    assert len(first_request["tools"]) == 2
    assert all(
        "mock-test-tool" not in item["function"]["name"]
        for item in first_request["tools"]
    )
    followup = manager.requests[1]["messages"]
    assert followup[-2]["role"] == "assistant"
    assert followup[-2]["tool_calls"][0]["id"] == "fake-call-1"
    assert followup[-1]["role"] == "tool"
    assert followup[-1]["tool_call_id"] == "fake-call-1"
    assert manager.sleep_calls == []

    saved = manager.conversation_database.get_conversation(conversation_id)
    assert len(saved["tool_events"]) == 1
    event = saved["tool_events"][0]
    assert event["action_id"] == action_id
    assert event["status"] == expected_status
    assert api.plugin_runtime_service.status("mock-test-tool")["state"] == "running"


def test_first_turn_new_chat_tool_call_does_not_require_history_context_ids(
    mock_tool_chat,
):
    api, manager, _existing_conversation = mock_tool_chat
    conversation = manager.conversation_database.create_conversation("New Chat first turn")
    conversation_id = conversation["id"]
    manager.action_id = "echo"
    _remember_mock_action(api, conversation_id, "echo")

    # New Chat has no prior-message context selection. That must not remove
    # the application-owned conversation scope needed for Tool dispatch.
    context = api._persistent_chat_tool_context(
        {
            "user_message": {"conversation_id": conversation_id},
            "client_message_id": "new-chat-first-message",
        },
        None,
        None,
    )
    assert context == {
        "conversation_id": conversation_id,
        "current_client_message_id": "new-chat-first-message",
        "client_message_ids": [],
        "image_context_attachment_ids": None,
    }
    messages = [{"role": "user", "content": "Use the mock Tool on my first message."}]
    _persist_user_turn(manager, conversation_id, context, messages)

    catalog = api._build_chat_tool_catalog(conversation_id)
    assert len(catalog.definitions) == 2
    state = {"request_id": None}
    initial = api._run_queued_stream(
        model_name="deterministic-fake-model",
        prompt=None,
        messages=messages,
        options={},
        priority=0,
        on_request_started=lambda request_id: state.update(request_id=request_id),
        conversation_context=context,
        tool_catalog=catalog,
        on_token=lambda _token: None,
        on_event=lambda *_args: None,
        on_progress=lambda *_args: None,
        is_disconnected=lambda: False,
        write_keepalive=lambda: True,
        write_submitted=lambda _request_id: True,
    )

    result, rounds, status, _usage, _elapsed = api._run_chat_tool_loop(
        result=initial,
        messages=messages,
        model_name="deterministic-fake-model",
        options={},
        priority=0,
        conversation_context=context,
        on_request_started=lambda request_id: state.update(request_id=request_id),
        get_request_id=lambda: state["request_id"],
        on_event=lambda *_args: None,
        on_progress=lambda *_args: None,
        is_disconnected=lambda: False,
        write_keepalive=lambda: True,
        write_submitted=lambda _request_id: True,
    )

    assert status == "completed"
    assert result.text == (
        "The mock Tool returned: hello from deterministic fake model"
    )
    assert len(rounds) == 1
    assert rounds[0]["tool_results"][0]["status"] == "completed"
    assert len(manager.requests) == 2
    # This is a persistent New Chat request, not the separate Demo path.
    # Its first-turn Tool execution must still create a durable completed event.
    saved = manager.conversation_database.get_conversation(conversation_id)
    assert len(saved["tool_events"]) == 1
    event = saved["tool_events"][0]
    assert event["conversation_id"] == conversation_id
    assert event["action_id"] == "echo"
    assert event["status"] == "completed"


def test_approval_pauses_then_resumes_the_same_fake_model_turn(mock_tool_chat):
    api, manager, conversation = mock_tool_chat
    conversation_id = conversation["id"]
    manager.action_id = "echo"
    catalog = api._build_chat_tool_catalog(conversation_id)
    state = {"request_id": None}
    messages = [{"role": "user", "content": "Use the mock Tool after approval."}]
    context = {
        "conversation_id": conversation_id,
        "current_client_message_id": "slice39-approval-message",
        "client_message_ids": ["slice39-approval-message"],
    }
    _persist_user_turn(manager, conversation_id, context, messages)

    initial = api._run_queued_stream(
        model_name="deterministic-fake-model",
        prompt=None,
        messages=messages,
        options={},
        priority=0,
        on_request_started=lambda request_id: state.update(request_id=request_id),
        conversation_context=context,
        tool_catalog=catalog,
        on_token=lambda _token: None,
        on_event=lambda *_args: None,
        on_progress=lambda *_args: None,
        is_disconnected=lambda: False,
        write_keepalive=lambda: True,
        write_submitted=lambda _request_id: True,
    )
    paused, rounds, status, _usage, _elapsed = api._run_chat_tool_loop(
        result=initial,
        messages=messages,
        model_name="deterministic-fake-model",
        options={},
        priority=0,
        conversation_context=context,
        on_request_started=lambda request_id: state.update(request_id=request_id),
        get_request_id=lambda: state["request_id"],
        on_event=lambda *_args: None,
        on_progress=lambda *_args: None,
        is_disconnected=lambda: False,
        write_keepalive=lambda: True,
        write_submitted=lambda _request_id: True,
    )

    assert status == "awaiting_approval"
    assert paused.tool_calls[0].id == "fake-call-1"
    assert len(manager.requests) == 1
    pending = rounds[0]["tool_results"][0]
    assert pending["status"] == "awaiting_approval"
    event_id = pending["tool_event_id"]
    approval_id = pending["approval_request"]["request_id"]
    saved = manager.conversation_database.get_conversation(conversation_id)
    assert saved["tool_events"][0]["status"] == "awaiting_approval"

    approval = api.resolve_plugin_approval(
        approval_id, event_id, "allow_once"
    )
    assert approval["status"] == "completed"
    assert approval["tool_event"]["status"] == "completed"
    continuation = api.claim_chat_continuation(
        approval["continuation_handle"], conversation_id
    )
    assert continuation["resumed_tool_outcomes"][0]["status"] == "completed"
    # The opaque continuation is single-use, even when the approval event
    # itself remains durably completed.
    with pytest.raises(ChatContinuationError):
        api.claim_chat_continuation(
            approval["continuation_handle"], conversation_id
        )

    resumed_context = dict(continuation["conversation_context"])
    resumed_context["base_message_count"] = continuation["base_message_count"]
    resumed_context["tool_protocol_messages"] = continuation["tool_protocol_messages"]
    resumed_catalog = api._build_chat_tool_catalog(conversation_id)
    final = api._run_queued_stream(
        model_name=continuation["model_name"],
        prompt=None,
        messages=continuation["messages"],
        options=continuation["options"],
        priority=continuation["priority"],
        on_request_started=lambda request_id: state.update(request_id=request_id),
        conversation_context=resumed_context,
        tool_catalog=resumed_catalog,
        on_token=lambda _token: None,
        on_event=lambda *_args: None,
        on_progress=lambda *_args: None,
        is_disconnected=lambda: False,
        write_keepalive=lambda: True,
        write_submitted=lambda _request_id: True,
    )

    resumed_result, resumed_rounds, resumed_status, _usage, _elapsed = (
        api._run_chat_tool_loop(
            result=final,
            messages=continuation["messages"],
            model_name=continuation["model_name"],
            options=continuation["options"],
            priority=continuation["priority"],
            conversation_context=resumed_context,
            on_request_started=lambda request_id: state.update(request_id=request_id),
            get_request_id=lambda: state["request_id"],
            on_event=lambda *_args: None,
            on_progress=lambda *_args: None,
            is_disconnected=lambda: False,
            write_keepalive=lambda: True,
            write_submitted=lambda _request_id: True,
            continuation_state=continuation,
        )
    )

    assert resumed_result.text == (
        "The mock Tool returned: hello from deterministic fake model"
    )
    assert resumed_status == "completed"
    assert resumed_rounds[0]["tool_results"][0]["status"] == "completed"
    assert len(manager.requests) == 2
    assert manager.requests[1]["messages"][-1]["tool_call_id"] == "fake-call-1"
    saved = manager.conversation_database.get_conversation(conversation_id)
    assert saved["tool_events"][0]["status"] == "completed"



def test_denied_approval_cancels_event_and_discards_continuation(mock_tool_chat):
    api, manager, conversation = mock_tool_chat
    conversation_id = conversation["id"]
    catalog = api._build_chat_tool_catalog(conversation_id)
    state = {"request_id": None}
    messages = [{"role": "user", "content": "Use the mock Tool only if approved."}]
    context = {
        "conversation_id": conversation_id,
        "current_client_message_id": "slice39-denial-message",
        "client_message_ids": ["slice39-denial-message"],
    }
    _persist_user_turn(manager, conversation_id, context, messages)

    initial = api._run_queued_stream(
        model_name="deterministic-fake-model",
        prompt=None,
        messages=messages,
        options={},
        priority=0,
        on_request_started=lambda request_id: state.update(request_id=request_id),
        conversation_context=context,
        tool_catalog=catalog,
        on_token=lambda _token: None,
        on_event=lambda *_args: None,
        on_progress=lambda *_args: None,
        is_disconnected=lambda: False,
        write_keepalive=lambda: True,
        write_submitted=lambda _request_id: True,
    )
    paused, rounds, status, _usage, _elapsed = api._run_chat_tool_loop(
        result=initial,
        messages=messages,
        model_name="deterministic-fake-model",
        options={},
        priority=0,
        conversation_context=context,
        on_request_started=lambda request_id: state.update(request_id=request_id),
        get_request_id=lambda: state["request_id"],
        on_event=lambda *_args: None,
        on_progress=lambda *_args: None,
        is_disconnected=lambda: False,
        write_keepalive=lambda: True,
        write_submitted=lambda _request_id: True,
    )

    assert status == "awaiting_approval"
    assert paused.tool_calls[0].id == "fake-call-1"
    pending = rounds[0]["tool_results"][0]
    event_id = pending["tool_event_id"]
    approval_id = pending["approval_request"]["request_id"]

    denied = api.resolve_plugin_approval(approval_id, event_id, "deny")
    assert denied["status"] == "cancelled"
    assert denied["tool_event"]["status"] == "cancelled"
    assert denied["tool_event"]["error"]["code"] == "user_denied"
    assert api._chat_continuation_bindings == {}
    assert len(manager.requests) == 1
    assert api.plugin_runtime_service.status("mock-test-tool")["state"] == "running"

    saved = manager.conversation_database.get_conversation(conversation_id)
    assert saved["tool_events"][0]["status"] == "cancelled"
    with pytest.raises(ActionAuthorizationError):
        api.resolve_plugin_approval(approval_id, event_id, "allow_once")
    assert len(manager.requests) == 1



def test_ordinary_chat_without_selected_tools_skips_tool_loop(mock_tool_chat):
    api, manager, conversation = mock_tool_chat
    conversation_id = conversation["id"]
    messages = [{"role": "user", "content": "Just answer normally."}]
    context = {
        "conversation_id": conversation_id,
        "current_client_message_id": "slice39-no-tools-message",
        "client_message_ids": ["slice39-no-tools-message"],
    }
    _persist_user_turn(manager, conversation_id, context, messages)
    state = {"request_id": None}

    initial = api._run_queued_stream(
        model_name="deterministic-fake-model",
        prompt=None,
        messages=messages,
        options={},
        priority=0,
        on_request_started=lambda request_id: state.update(request_id=request_id),
        conversation_context=context,
        tool_catalog=None,
        on_token=lambda _token: None,
        on_event=lambda *_args: None,
        on_progress=lambda *_args: None,
        is_disconnected=lambda: False,
        write_keepalive=lambda: True,
        write_submitted=lambda _request_id: True,
    )
    result, rounds, status, _usage, _elapsed = api._run_chat_tool_loop(
        result=initial,
        messages=messages,
        model_name="deterministic-fake-model",
        options={},
        priority=0,
        conversation_context=context,
        on_request_started=lambda request_id: state.update(request_id=request_id),
        get_request_id=lambda: state["request_id"],
        on_event=lambda *_args: None,
        on_progress=lambda *_args: None,
        is_disconnected=lambda: False,
        write_keepalive=lambda: True,
        write_submitted=lambda _request_id: True,
    )

    assert result.text == "Ordinary chat completed without Tools."
    # No Tool calls means the orchestration loop leaves its status unset;
    # the normal chat completion path owns the completed response state.
    assert status is None
    assert rounds == []
    assert len(manager.requests) == 1
    assert manager.requests[0]["native_model_turn"] is True
    assert not manager.requests[0].get("tools")
    assert manager.sleep_calls == []
    assert manager.conversation_database.get_conversation(conversation_id)["tool_events"] == []
    assert api.plugin_runtime_service.status("mock-test-tool")["state"] == "running"



def test_fake_model_multi_call_batch_preserves_order_and_result_correlation(
    mock_tool_chat,
):
    api, manager, conversation = mock_tool_chat
    conversation_id = conversation["id"]
    manager.action_id = "both"
    _remember_mock_action(api, conversation_id, "echo")
    _remember_mock_action(api, conversation_id, "controlled_failure")
    catalog = api._build_chat_tool_catalog(conversation_id)
    messages = [{"role": "user", "content": "Run both mock Tools."}]
    context = {
        "conversation_id": conversation_id,
        "current_client_message_id": "slice39-multi-call-message",
        "client_message_ids": ["slice39-multi-call-message"],
    }
    _persist_user_turn(manager, conversation_id, context, messages)
    state = {"request_id": None}

    initial = api._run_queued_stream(
        model_name="deterministic-fake-model",
        prompt=None,
        messages=messages,
        options={},
        priority=0,
        on_request_started=lambda request_id: state.update(request_id=request_id),
        conversation_context=context,
        tool_catalog=catalog,
        on_token=lambda _token: None,
        on_event=lambda *_args: None,
        on_progress=lambda *_args: None,
        is_disconnected=lambda: False,
        write_keepalive=lambda: True,
        write_submitted=lambda _request_id: True,
    )
    result, rounds, status, _usage, _elapsed = api._run_chat_tool_loop(
        result=initial,
        messages=messages,
        model_name="deterministic-fake-model",
        options={},
        priority=0,
        conversation_context=context,
        on_request_started=lambda request_id: state.update(request_id=request_id),
        get_request_id=lambda: state["request_id"],
        on_event=lambda *_args: None,
        on_progress=lambda *_args: None,
        is_disconnected=lambda: False,
        write_keepalive=lambda: True,
        write_submitted=lambda _request_id: True,
    )

    assert result.text == (
        "Batch results: completed:first batch result;"
        " failed:mock_test_failure"
    )
    assert status == "completed"
    assert len(rounds) == 1
    assert [call["id"] for call in rounds[0]["tool_calls"]] == [
        "fake-call-echo", "fake-call-failure"
    ]
    assert [outcome["status"] for outcome in rounds[0]["tool_results"]] == [
        "completed", "failed"
    ]
    assert len(manager.requests) == 2
    followup = manager.requests[1]["messages"]
    assistant_call = next(
        item for item in reversed(followup)
        if item.get("role") == "assistant" and item.get("tool_calls")
    )
    tool_messages = [item for item in followup if item.get("role") == "tool"]
    assert [item["id"] for item in assistant_call["tool_calls"]] == [
        "fake-call-echo", "fake-call-failure"
    ]
    assert [item["tool_call_id"] for item in tool_messages] == [
        "fake-call-echo", "fake-call-failure"
    ]
    assert json.loads(tool_messages[0]["content"])["result"]["message"] == (
        "first batch result"
    )
    assert json.loads(tool_messages[1]["content"])["error"]["code"] == (
        "mock_test_failure"
    )
    saved = manager.conversation_database.get_conversation(conversation_id)
    assert [event["action_id"] for event in saved["tool_events"]] == [
        "echo", "controlled_failure"
    ]
    assert [event["status"] for event in saved["tool_events"]] == [
        "completed", "failed"
    ]
    assert manager.sleep_calls == []



def test_fake_model_multi_round_uses_fresh_runtime_dispatch_and_correlated_history(
    mock_tool_chat,
):
    api, manager, conversation = mock_tool_chat
    conversation_id = conversation["id"]
    manager.action_id = "multi_round"
    _remember_mock_action(api, conversation_id, "echo")
    _remember_mock_action(api, conversation_id, "controlled_failure")
    catalog = api._build_chat_tool_catalog(conversation_id)
    messages = [{"role": "user", "content": "Use both Tools in separate rounds."}]
    context = {
        "conversation_id": conversation_id,
        "current_client_message_id": "slice39-multi-round-message",
        "client_message_ids": ["slice39-multi-round-message"],
    }
    _persist_user_turn(manager, conversation_id, context, messages)
    state = {"request_id": None}

    initial = api._run_queued_stream(
        model_name="deterministic-fake-model",
        prompt=None,
        messages=messages,
        options={},
        priority=0,
        on_request_started=lambda request_id: state.update(request_id=request_id),
        conversation_context=context,
        tool_catalog=catalog,
        on_token=lambda _token: None,
        on_event=lambda *_args: None,
        on_progress=lambda *_args: None,
        is_disconnected=lambda: False,
        write_keepalive=lambda: True,
        write_submitted=lambda _request_id: True,
    )
    result, rounds, status, _usage, _elapsed = api._run_chat_tool_loop(
        result=initial,
        messages=messages,
        model_name="deterministic-fake-model",
        options={},
        priority=0,
        conversation_context=context,
        on_request_started=lambda request_id: state.update(request_id=request_id),
        get_request_id=lambda: state["request_id"],
        on_event=lambda *_args: None,
        on_progress=lambda *_args: None,
        is_disconnected=lambda: False,
        write_keepalive=lambda: True,
        write_submitted=lambda _request_id: True,
    )

    assert status == "completed"
    assert result.text == "The mock Tool failed safely with code mock_test_failure."
    assert len(rounds) == 2
    assert [call["id"] for round_item in rounds for call in round_item["tool_calls"]] == [
        "fake-call-1", "fake-call-round-2"
    ]
    assert len(manager.requests) == 3
    second_request_messages = manager.requests[1]["messages"]
    second_assistant = next(
        item for item in reversed(second_request_messages)
        if item.get("role") == "assistant" and item.get("tool_calls")
    )
    second_tool = next(
        item for item in reversed(second_request_messages)
        if item.get("role") == "tool"
    )
    assert second_assistant["tool_calls"][0]["id"] == "fake-call-1"
    assert second_tool["tool_call_id"] == "fake-call-1"
    final_messages = manager.requests[2]["messages"]
    assistant_turns = [
        item for item in final_messages
        if item.get("role") == "assistant" and item.get("tool_calls")
    ]
    tool_messages = [item for item in final_messages if item.get("role") == "tool"]
    assert [item["tool_calls"][0]["id"] for item in assistant_turns] == [
        "fake-call-1", "fake-call-round-2"
    ]
    assert [item["tool_call_id"] for item in tool_messages] == [
        "fake-call-1", "fake-call-round-2"
    ]
    saved = manager.conversation_database.get_conversation(conversation_id)
    assert [event["action_id"] for event in saved["tool_events"]] == [
        "echo", "controlled_failure"
    ]
    assert [event["status"] for event in saved["tool_events"]] == [
        "completed", "failed"
    ]
    assert manager.sleep_calls == []



def test_demo_model_uses_the_shared_tool_runtime_without_a_gpu_model(mock_tool_chat):
    api, manager, conversation = mock_tool_chat
    conversation_id = conversation["id"]
    _remember_mock_action(api, conversation_id, "echo")

    catalog = api._build_chat_tool_catalog(conversation_id)
    assert len(catalog.definitions) == 2
    messages = [{"role": "user", "content": "Use the Echo Tool and say hello."}]
    context = {
        "conversation_id": conversation_id,
        "current_client_message_id": "demo-tool-user-message",
        "client_message_ids": [],
    }
    _persist_user_turn(manager, conversation_id, context, messages)
    state = {"request_id": None}

    initial = api._run_queued_stream(
        model_name="bettervramd-demo",
        prompt=None,
        messages=messages,
        options={},
        priority=0,
        on_request_started=lambda request_id: state.update(request_id=request_id),
        conversation_context=context,
        tool_catalog=catalog,
        on_token=lambda _token: None,
        on_event=lambda *_args: None,
        on_progress=lambda *_args: None,
        submit_operation=lambda on_submitted, on_progress: api._submit_demo_request(
            messages, catalog.definitions, on_submitted
        ),
        is_disconnected=lambda: False,
        write_keepalive=lambda: True,
        write_submitted=lambda _request_id: True,
    )

    result, rounds, status, _usage, _elapsed = api._run_chat_tool_loop(
        result=initial,
        messages=messages,
        model_name="bettervramd-demo",
        options={},
        priority=0,
        conversation_context=context,
        on_request_started=lambda request_id: state.update(request_id=request_id),
        get_request_id=lambda: state["request_id"],
        on_event=lambda *_args: None,
        on_progress=lambda *_args: None,
        is_disconnected=lambda: False,
        write_keepalive=lambda: True,
        write_submitted=lambda _request_id: True,
        submit_followup=lambda followup_messages, followup_options, on_submitted, _on_progress: (
            api._submit_demo_request(
                followup_messages,
                followup_options.get("tools", ()),
                on_submitted,
            )
        ),
    )

    assert status == "completed"
    assert len(rounds) == 1
    assert "completed the Tool round-trip" in result.text
    assert manager.requests == []
    assert manager.sleep_calls == []

    saved = manager.conversation_database.get_conversation(conversation_id)
    assert saved["tool_events"] == []



def test_demo_tool_round_trip_through_real_chat_stream_endpoint(mock_tool_chat):
    api, manager, conversation = mock_tool_chat
    conversation_id = conversation["id"]
    api.start()
    host, port = api.address
    content = "Use the Echo Tool and say hello."
    request = urllib.request.Request(
        f"http://{host}:{port}/v1/chat/completions",
        data=json.dumps({
            "model": "bettervramd-demo",
            "messages": [{"role": "user", "content": content}],
            "conversation_id": conversation_id,
            "client_message_id": "slice-52-demo-endpoint",
            "conversation_content": content,
            "priority": 2,
            "stream": True,
        }).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            body = response.read().decode("utf-8")
    finally:
        api.stop()

    chunks = [
        json.loads(line[6:])
        for line in body.splitlines()
        if line.startswith("data: {")
    ]
    content_text = "".join(
        choice.get("delta", {}).get("content", "")
        for chunk in chunks
        for choice in chunk.get("choices", [])
    )
    assert "completed the Tool round-trip" in content_text
    assert "hello" in content_text
    tool_activity = [
        chunk.get("activity")
        for chunk in chunks
        if chunk.get("object") == "bettervramd.request"
        and chunk.get("type") == "tool_activity"
    ]
    assert [item["status"] for item in tool_activity] == ["running", "completed"]
    assert tool_activity[0]["activity_id"] == tool_activity[1]["activity_id"]
    assert tool_activity[0]["name"] == "Echo test input"
    # The deterministic Demo Model supplies the full prompt for free-form string fields;
    # semantic extraction (for example, reducing this to only "hello") belongs to a real model.
    assert tool_activity[1]["result"]["message"] == content
    assert any(
        chunk.get("object") == "bettervramd.request"
        and chunk.get("type") == "submitted"
        and str(chunk.get("request_id", "")).isdigit()
        and int(chunk["request_id"]) >= 1_000_000_000
        for chunk in chunks
    )
    assert manager.requests == []
    assert manager.sleep_calls == []

    saved = manager.conversation_database.get_conversation(conversation_id)
    # Demo functional-test dispatch deliberately bypasses durable chat Tool events.
    assert saved["tool_events"] == []


def test_new_chat_discovers_global_tools_before_first_message_and_completes_demo_round_trip(
    mock_tool_chat,
):
    api, manager, _existing_conversation = mock_tool_chat
    api.start()
    host, port = api.address
    base_url = f"http://{host}:{port}"
    try:
        # The New Chat selector loads its inventory before a conversation ID
        # exists. Globally enabled, dependency-ready Tools are selected by default.
        inventory_request = urllib.request.Request(
            f"{base_url}/v1/plugins/tools",
            method="GET",
        )
        with urllib.request.urlopen(inventory_request, timeout=10) as response:
            inventory = json.loads(response.read().decode("utf-8"))
        tool = next(
            item for item in inventory["data"]
            if item.get("plugin_id") == "mock-test-tool"
            and item.get("component_id") == "test_tool"
        )
        assert tool["global_enabled"] is True
        assert tool["dependencies_ready"] is True
        assert "available" not in tool

        # Match the WebUI first-message flow: create the chat only after the
        # user starts a New Chat, then submit its first message without any
        # history-context IDs or pre-existing chat approval state.
        create_request = urllib.request.Request(
            f"{base_url}/v1/conversations",
            data=json.dumps({"title": "New Chat first Tool turn", "pinned": True}).encode("utf-8"),
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(create_request, timeout=10) as response:
            conversation = json.loads(response.read().decode("utf-8"))["data"]
        conversation_id = conversation["id"]

        content = "Use the Echo Tool and say hello."
        chat_request = urllib.request.Request(
            f"{base_url}/v1/chat/completions",
            data=json.dumps({
                "model": "bettervramd-demo",
                "messages": [{"role": "user", "content": content}],
                "conversation_id": conversation_id,
                "client_message_id": "slice-56-new-chat-first-turn",
                "conversation_content": content,
                "stream": True,
            }).encode("utf-8"),
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(chat_request, timeout=10) as response:
            body = response.read().decode("utf-8")
    finally:
        api.stop()

    chunks = [
        json.loads(line[6:])
        for line in body.splitlines()
        if line.startswith("data: {")
    ]
    content_text = "".join(
        choice.get("delta", {}).get("content", "")
        for chunk in chunks
        for choice in chunk.get("choices", [])
    )
    assert "completed the Tool round-trip" in content_text
    assert "hello" in content_text
    assert any(
        chunk.get("object") == "bettervramd.request"
        and chunk.get("type") == "submitted"
        and str(chunk.get("request_id", "")).isdigit()
        and int(chunk["request_id"]) >= 1_000_000_000
        for chunk in chunks
    )
    assert manager.requests == []
    assert manager.sleep_calls == []
    saved = manager.conversation_database.get_conversation(conversation_id)
    assert saved["tool_events"] == []

def test_declared_mcp_tool_error_preserves_server_text():
    api = object.__new__(BetterVRAMdAPI)
    manifest = {
        "components": [
            {
                "id": "web-search",
                "type": "tool",
                "actions": [{
                    "id": "search",
                    "input_schema": {
                        "type": "object",
                        "properties": {"query": {"type": "string"}},
                        "required": ["query"],
                        "additionalProperties": False,
                    },
                    "integration": {
                        "plugin_id": "web.search",
                        "component_id": "searxng-mcp",
                        "tool": "web_search",
                    },
                }],
            },
            {
                "id": "searxng-mcp",
                "type": "integration",
                "integration_type": "mcp.stdio",
            },
        ],
    }
    api._resolve_installed_plugin_manifest = lambda _plugin_id: manifest
    _stub_integration_instance_dispatch(api)
    api.integration_connections = SimpleNamespace(
        bind_instance=lambda *_args: None,
        call_tool=lambda *_args, **_kwargs: {
            "isError": True,
            "content": [{
                "type": "text",
                "text": "SearXNG search failed: backend returned HTTP 503.",
            }],
        }
    )

    response = api._invoke_declared_tool_action(
        "web.search", "web-search", "search", {"query": "python 3.14"}
    )

    assert response["ok"] is False
    assert response["error"]["code"] == "integration_tool_error"
    assert response["error"]["message"] == (
        "SearXNG search failed: backend returned HTTP 503."
    )


def test_declared_mcp_tool_exception_preserves_connection_detail():
    api = object.__new__(BetterVRAMdAPI)
    manifest = {
        "components": [
            {
                "id": "web-search",
                "type": "tool",
                "actions": [{
                    "id": "search",
                    "input_schema": {
                        "type": "object",
                        "properties": {"query": {"type": "string"}},
                        "required": ["query"],
                        "additionalProperties": False,
                    },
                    "integration": {
                        "plugin_id": "web.search",
                        "component_id": "searxng-mcp",
                        "tool": "web_search",
                    },
                }],
            },
            {
                "id": "searxng-mcp",
                "type": "integration",
                "integration_type": "mcp.stdio",
            },
        ],
    }
    api._resolve_installed_plugin_manifest = lambda _plugin_id: manifest
    _stub_integration_instance_dispatch(api)

    def fail_call(*_args, **_kwargs):
        from vramd.plugins.integration_connections import IntegrationConnectionError
        raise IntegrationConnectionError(
            "Integration MCP tool invocation failed: search backend unavailable."
        )

    api.integration_connections = SimpleNamespace(bind_instance=lambda *_args: None, call_tool=fail_call)

    with pytest.raises(ActionAuthorizationError, match="search backend unavailable"):
        api._invoke_declared_tool_action(
            "web.search", "web-search", "search", {"query": "python 3.14"}
        )

def test_direct_tool_test_endpoint_invokes_declared_action_without_a_model(mock_tool_chat):
    api, manager, conversation = mock_tool_chat
    conversation_id = conversation["id"]
    _remember_mock_action(api, conversation_id, "echo")
    api.start()
    host, port = api.address
    request = urllib.request.Request(
        f"http://{host}:{port}/v1/plugins/tools/test",
        data=json.dumps({
            "plugin_id": "mock-test-tool",
            "component_id": "test_tool",
            "action_id": "echo",
            "arguments": {"message": "direct invocation works"},
            "conversation_id": conversation_id,
        }).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            payload = json.loads(response.read().decode("utf-8"))
    finally:
        api.stop()

    result = payload["data"]
    assert result["ok"] is True
    assert result["result"]["message"] == "direct invocation works"
    saved = manager.conversation_database.get_conversation(conversation_id)
    assert len(saved["tool_events"]) == 1
    event = saved["tool_events"][0]
    assert event["action_id"] == "echo"
    assert event["arguments"] == {"message": "direct invocation works"}
    assert event["status"] == "completed"


def _build_web_search_chat_fixture_package() -> bytes:
    """Build a minimal declared Web Search Tool + MCP Integration package."""
    manifest = {
        "manifest_version": 2,
        "plugin": {
            "id": "web.search",
            "name": "Web Search",
            "version": "0.2.3",
        },
        "components": [
            {
                "id": "web-search",
                "type": "tool",
                "name": "Web Search",
                "description": "Search the web through its declared Integration.",
                "dependencies": [
                    {"plugin_id": "web.search", "component_id": "searxng-mcp"}
                ],
                "provides": [],
                "requires": [],
                "actions": [
                    {
                        "id": "search",
                        "name": "Search the web",
                        "description": "Search the web and return matching results.",
                        "permissions": ["network.search"],
                        "input_schema": {
                            "type": "object",
                            "properties": {"query": {"type": "string", "minLength": 1}},
                            "required": ["query"],
                            "additionalProperties": False,
                        },
                        "integration": {
                            "plugin_id": "web.search",
                            "component_id": "searxng-mcp",
                            "tool": "web_search",
                        },
                    }
                ],
            },
            {
                "id": "searxng-mcp",
                "type": "integration",
                "name": "SearXNG MCP Integration",
                "description": "Test MCP Integration boundary.",
                "dependencies": [],
                "integration_type": "mcp.stdio",
                "runtime": {"kind": "python", "entrypoint": "integration.py"},
                "provides": [
                    {
                        "id": "org.bettervramd.web-search.integration",
                        "version": "1.0.0",
                        "kind": "integration",
                        "coexistence": "side-by-side",
                        "scope": "package",
                        "instances": {"cardinality": "single", "sharing": "shared"},
                        "provisioning": {"strategy": "package-payload"},
                    }
                ],
                "requires": [],
            },
        ],
    }
    output = BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", json.dumps(manifest))
        archive.writestr(
            "integration.py",
            "raise RuntimeError('The test injects the MCP connection boundary.')\n",
        )
    return output.getvalue()


def test_web_search_model_tool_dispatch_uses_trusted_chat_and_integration_path(
    mock_tool_chat,
):
    from vramd.plugins.components import ComponentRef
    from vramd.plugins.integrations import IntegrationInstanceRef

    api, manager, conversation = mock_tool_chat
    conversation_id = conversation["id"]

    # Install a minimal package declaration so discovery and the model-facing
    # Tool catalogue use the same installed-manifest path as the real package.
    package_path = Path(api.plugin_root).parent / "web-search-chat-fixture.bvrplugin"
    package_path.write_bytes(_build_web_search_chat_fixture_package())
    installed = install_package(package_path, api.plugin_root)
    api.plugin_registry.register_installation(
        installed.plugin_id, installed.plugin_version
    )
    # The fixture has no running Integration process. Model its readiness as
    # satisfied so this test can focus on the trusted chat-to-MCP dispatch path.
    api.plugin_tool_availability = ToolAvailabilityService(
        api.plugin_tool_availability_store,
        api._resolve_installed_plugin_manifest,
        dependency_ready=lambda _plugin_id, _component_id, _tool: True,
        installation_identity=lambda plugin_id: (
            api.plugin_registry.get_entry(plugin_id).installed_at
        ),
    )
    api.plugin_tool_availability.set_global("web.search", "web-search", True)
    # The API aliases are deliberately replaceable in this fixture. Sync the
    # canonical Toolbox context before requesting its model-facing catalogue.
    api._get_toolbox_application_runtime()

    authorization_context = ActionExecutionContext(
        "chat", conversation_id, True, True, "b" * 32
    )
    decision = api.plugin_action_authorization.request(
        "web.search", "web-search", "search", authorization_context
    )
    assert decision.approval_request is not None
    api.plugin_action_authorization.remember_for_context(
        decision.approval_request.request_id,
        "web.search",
        "web-search",
        "search",
        authorization_context,
    )

    catalog = api._build_chat_tool_catalog(conversation_id)
    binding_names = {
        (binding.plugin_id, binding.component_id, binding.action_id): name
        for name, binding in catalog.bindings().items()
    }
    function_name = binding_names[("web.search", "web-search", "search")]
    request_id = 987654
    with api._queued_conversation_contexts_lock:
        api._queued_tool_catalogs[request_id] = catalog
        api._queued_conversation_contexts[request_id] = {
            "conversation_id": conversation_id,
            "functional_test_mode": False,
        }

    calls = []
    operation_ids = []

    def call_tool(
        plugin_id, component_id, tool_name, arguments, *,
        instance_ref, config, config_fingerprint,
        operation_id=None, on_started=None,
    ):
        assert config == {}
        assert config_fingerprint == "44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a"
        assert api.integration_config_store.usage_tracker.usage_count(instance_ref) == 1
        assert isinstance(operation_id, str) and len(operation_id) == 32
        operation_ids.append(operation_id)
        if on_started is not None:
            on_started()
        calls.append((plugin_id, component_id, tool_name, arguments, instance_ref))
        return {
            "isError": False,
            "content": [
                {"type": "text", "text": "Found the Python documentation."}
            ],
        }

    api.integration_connections = SimpleNamespace(call_tool=call_tool)
    # The application registry owns the adapter instance. Rebind it when this
    # test replaces the connection manager, rather than leaving the adapter
    # attached to the API's original manager.
    from vramd.plugins.integration_adapters import MCPStdioIntegrationAdapter
    api.integration_adapters.register(
        "mcp.stdio",
        MCPStdioIntegrationAdapter(api.integration_connections),
        execution_mode="managed_process",
        replace=True,
    )

    outcomes = api.dispatch_model_tool_calls(
        request_id,
        [
            InferenceToolCall(
                id="web-search-call-1",
                name=function_name,
                arguments={"query": "Python documentation"},
            )
        ],
    )

    expected_ref = IntegrationInstanceRef(
        ComponentRef("web.search", "searxng-mcp"), "default"
    )
    assert calls == [
        (
            "web.search",
            "searxng-mcp",
            "web_search",
            {"query": "Python documentation"},
            expected_ref,
        )
    ]
    assert len(operation_ids) == 1
    assert api.integration_config_store.usage_tracker.usage_count(expected_ref) == 0
    assert len(outcomes) == 1
    assert outcomes[0]["tool_call_id"] == "web-search-call-1"
    assert outcomes[0]["status"] == "completed"
    assert outcomes[0]["result"]["content"][0]["text"] == (
        "Found the Python documentation."
    )

    saved = manager.conversation_database.get_conversation(conversation_id)
    assert len(saved["tool_events"]) == 1
    event = saved["tool_events"][0]
    assert event["plugin_id"] == "web.search"
    assert event["component_id"] == "web-search"
    assert event["action_id"] == "search"
    assert event["arguments"] == {"query": "Python documentation"}
    assert event["status"] == "completed"
    assert event["result"]["content"][0]["text"] == (
        "Found the Python documentation."
    )

