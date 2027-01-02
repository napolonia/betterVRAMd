from types import SimpleNamespace

import pytest

from vramd.cli import inference
from vramd.cli.main import create_parser


def _stub_cli_tool_session(monkeypatch):
    """Keep chat-inference unit tests independent of Toolbox startup."""
    class FakeToolSession:
        def __init__(self, _manager):
            pass

        def start_auto_start_tools(self):
            pass

        def close(self):
            return 0

    monkeypatch.setattr(inference, "CLIToolSession", FakeToolSession)


def test_non_tty_chat_omits_banner_and_prompt(monkeypatch, capsys):
    _stub_cli_tool_session(monkeypatch)
    import builtins
    import sys

    class PipedInput:
        def isatty(self):
            return False

    class Manager:
        config = SimpleNamespace(debug=False)

        def __init__(self):
            self.run_calls = []

        def run(self, **kwargs):
            self.run_calls.append(kwargs)
            return SimpleNamespace(text="answer", reasoning_text="")

    manager = Manager()
    monkeypatch.setattr(sys, "stdin", PipedInput())
    lines = iter(("hello", "/exit"))
    monkeypatch.setattr(builtins, "input", lambda _prompt="": next(lines))

    result = inference.handle_chat(
        SimpleNamespace(
            model=None,
            predict=32,
            force=False,
            quiet=False,
            debug=None,
        ),
        manager,
    )
    captured = capsys.readouterr()

    assert result == 0
    assert len(manager.run_calls) == 1
    assert manager.run_calls[0]["messages"] == [{"role": "user", "content": "hello"}]
    assert captured.out == "Assistant:\nanswer\n\n"
    assert captured.err == ""
    assert "Chatting with" not in captured.out
    assert "You>" not in captured.out



def test_chat_without_model_flag_preserves_manager_active_then_default_resolution(
    monkeypatch, capsys
):
    _stub_cli_tool_session(monkeypatch)
    import builtins
    import sys

    class PipedInput:
        def isatty(self):
            return False

    class Manager:
        config = SimpleNamespace(debug=False)

        def __init__(self):
            self.resolved_model = None

        def get_inference_model(self):
            return "active-model"

        def get_default_model(self):
            return "default-model"

        def run(self, *, model, **_kwargs):
            self.resolved_model = model or self.get_inference_model()
            return SimpleNamespace(text="answer", reasoning_text="")

    manager = Manager()
    monkeypatch.setattr(sys, "stdin", PipedInput())
    lines = iter(("hello", "/exit"))
    monkeypatch.setattr(builtins, "input", lambda _prompt="": next(lines))

    result = inference.handle_chat(
        SimpleNamespace(
            model=None,
            predict=32,
            force=False,
            quiet=True,
            debug=None,
        ),
        manager,
    )
    capsys.readouterr()

    assert result == 0
    assert manager.resolved_model == "active-model"


def test_quiet_tty_chat_keeps_input_prompt_without_welcome_banner(
    monkeypatch, capsys
):
    _stub_cli_tool_session(monkeypatch)
    monkeypatch.setattr(inference, "configure_chat_readline", lambda _session: None)
    monkeypatch.setattr(inference, "save_chat_readline_history", lambda _state: None)
    import builtins
    import sys

    class InteractiveInput:
        def isatty(self):
            return True

    prompts = []
    monkeypatch.setattr(sys, "stdin", InteractiveInput())
    monkeypatch.setattr(
        builtins, "input", lambda prompt="": prompts.append(prompt) or "/exit"
    )

    result = inference.handle_chat(
        SimpleNamespace(
            model=None, predict=32, force=False, quiet=True, debug=None,
        ),
        SimpleNamespace(config=SimpleNamespace(debug=False)),
    )
    captured = capsys.readouterr()

    assert result == 0
    assert prompts == ["You> "]
    assert "Chatting with" not in captured.out
    assert captured.out == ""


def test_chat_inside_shell_temporarily_switches_and_restores_completion(
    monkeypatch, capsys,
):
    _stub_cli_tool_session(monkeypatch)
    import builtins
    import sys

    class InteractiveInput:
        def isatty(self):
            return True

    events = []
    state = object()
    monkeypatch.setattr(
        inference, "configure_chat_completion",
        lambda _session: events.append("configure") or state,
    )
    monkeypatch.setattr(
        inference, "restore_chat_completion",
        lambda value: events.append(("restore", value)),
    )
    monkeypatch.setattr(
        inference, "configure_chat_readline",
        lambda _session: (_ for _ in ()).throw(
            AssertionError("Shell chat must not replace shell history")
        ),
    )
    monkeypatch.setattr(inference, "save_chat_readline_history", lambda _state: None)
    monkeypatch.setattr(sys, "stdin", InteractiveInput())
    monkeypatch.setattr(builtins, "input", lambda _prompt="": "/exit")

    result = inference.handle_chat(
        SimpleNamespace(
            model=None, predict=32, force=False, quiet=True, debug=None,
            _inside_shell=True,
        ),
        SimpleNamespace(config=SimpleNamespace(debug=False)),
    )
    capsys.readouterr()

    assert result == 0
    assert events == ["configure", ("restore", state)]


def test_interactive_chat_reports_lifecycle_until_response_streams(
    monkeypatch, capsys
):
    _stub_cli_tool_session(monkeypatch)
    monkeypatch.setattr(inference, "configure_chat_readline", lambda _session: None)
    monkeypatch.setattr(inference, "save_chat_readline_history", lambda _state: None)
    import builtins
    import sys

    class InteractiveInput:
        def isatty(self):
            return True

    class Manager:
        config = SimpleNamespace(debug=False)

        def run(self, *, on_progress, on_event, **_kwargs):
            on_progress("inference", "Model is ready; preparing response.")
            on_progress("generating", "Generating response.")
            on_event("content", "answer")
            on_progress("sleeping", "Logical model turn completed; the Scheduler selected Sleep.")
            return SimpleNamespace(text="answer", reasoning_text="")

    lines = iter(("hello", "/exit"))
    monkeypatch.setattr(sys, "stdin", InteractiveInput())
    monkeypatch.setattr(builtins, "input", lambda _prompt="": next(lines))

    result = inference.handle_chat(
        SimpleNamespace(
            model=None, predict=32, force=False, quiet=True, debug=None,
        ),
        Manager(),
    )
    captured = capsys.readouterr()

    assert result == 0
    assert "[submitting] Submitting chat turn." in captured.err
    assert "[inference] Model is ready; preparing response." in captured.err
    assert "[generating] Generating response." in captured.err
    assert "[sleeping]" not in captured.err
    assert "answer" in captured.out


def test_chat_help_documents_local_document_attachment(capsys):
    from vramd.cli.main import create_parser

    try:
        create_parser().parse_args(["chat", "--help"])
    except SystemExit as exc:
        assert exc.code == 0
    else:
        raise AssertionError("Expected chat help to exit successfully")

    output = capsys.readouterr().out
    assert "/file PATH" in output
    assert "/image PATH" in output
    assert "/tools" in output
    assert "active model, then the default model" in output



def test_chat_prompt_interrupt_returns_130(monkeypatch, capsys):
    _stub_cli_tool_session(monkeypatch)
    import builtins
    import sys

    class PipedInput:
        def isatty(self):
            return False

    class Manager:
        config = SimpleNamespace(debug=False)

        def run(self, **_kwargs):
            raise AssertionError("Chat must not submit a request after prompt interruption")

    monkeypatch.setattr(sys, "stdin", PipedInput())
    monkeypatch.setattr(
        builtins,
        "input",
        lambda _prompt="": (_ for _ in ()).throw(KeyboardInterrupt()),
    )

    result = inference.handle_chat(
        SimpleNamespace(
            model=None,
            predict=32,
            force=False,
            quiet=True,
            debug=None,
        ),
        Manager(),
    )
    captured = capsys.readouterr()

    assert result == 130
    assert "Interrupted." in captured.err
    assert captured.out == ""


@pytest.mark.parametrize(
    "command",
    [
        ["run", "--predict", "0", "hello"],
        ["run", "--predict", "-1", "hello"],
        ["chat", "--predict", "0"],
        ["chat", "--predict", "-1"],
    ],
)
def test_inference_commands_reject_non_positive_prediction_limits(command):
    from vramd.cli.main import create_parser

    with pytest.raises(SystemExit):
        create_parser().parse_args(command)


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        (["run", "--predict", "1", "hello"], 1),
        (["chat", "--predict", "17"], 17),
    ],
)
def test_inference_commands_accept_positive_prediction_limits(command, expected):
    from vramd.cli.main import create_parser

    assert create_parser().parse_args(command).predict == expected


def test_run_passes_prompt_as_chat_message_and_reports_lifecycle(monkeypatch, capsys):
    import vramd.cli.inference as cli_inference

    class Manager:
        config = SimpleNamespace(debug=False)

        def __init__(self):
            self.messages = None
            self.run_calls = 0

        def run(self, *, messages, on_progress, on_event, **_kwargs):
            self.run_calls += 1
            self.messages = messages
            on_progress("waking_model", "Waking retained model.")
            on_progress("starting_worker", "Starting worker.")
            on_progress("generating", "Generating response.")
            on_event("content", "answer")
            on_progress("sleeping", "Logical model turn completed; the Scheduler selected Sleep.")
            return SimpleNamespace(text="answer", reasoning_text="")

    manager = Manager()
    monkeypatch.setattr(
        cli_inference,
        "run_with_manager",
        lambda operation, manager=None, **kwargs: operation(manager),
    )
    args = create_parser().parse_args([
        "run", "Explain", "CUDA", "virtual", "memory",
    ])

    assert cli_inference.handle_run(args, manager) == 0
    captured = capsys.readouterr()
    assert manager.run_calls == 1
    assert manager.messages == [
        {"role": "user", "content": "Explain CUDA virtual memory"}
    ]
    assert "[waking model] Waking retained model." in captured.err
    assert "[starting worker] Starting worker." in captured.err
    assert "[generating] Generating response." in captured.err
    assert "[sleeping]" not in captured.err
    assert "answer" in captured.out


def test_run_quiet_still_reports_lifecycle_progress(monkeypatch, capsys):
    import vramd.cli.inference as cli_inference

    class Manager:
        config = SimpleNamespace(debug=False)

        def run(self, *, on_progress, on_event, **_kwargs):
            on_progress("loading_model", "Loading model weights.")
            on_progress("generating", "Generating response.")
            on_event("content", "answer")
            return SimpleNamespace(text="answer", reasoning_text="")

    manager = Manager()
    monkeypatch.setattr(
        cli_inference,
        "run_with_manager",
        lambda operation, manager=None, **kwargs: operation(manager),
    )
    args = create_parser().parse_args([
        "run", "--quiet", "-m", "qwen2.5-0.5b-instruct-q4_k_m",
        "-n", "32", "Reply with one short sentence.",
    ])

    assert cli_inference.handle_run(args, manager) == 0
    captured = capsys.readouterr()
    assert "[loading model] Loading model weights." in captured.err
    assert "[generating] Generating response." in captured.err
    assert "answer" in captured.out


def test_run_help_explains_multiword_prompt(capsys):
    from vramd.cli.main import create_parser

    with pytest.raises(SystemExit) as exc:
        create_parser().parse_args(["run", "--help"])
    assert exc.value.code == 0
    output = capsys.readouterr().out
    assert "passed literally, including repeated spaces and quotes" in output


def test_run_preserves_multiline_prompt_text_for_chat_template(monkeypatch, capsys):
    import vramd.cli.inference as cli_inference

    prompt = 'Line one  with  spaces\n\t"quoted text"\nLine three'

    class Manager:
        config = SimpleNamespace(debug=False)

        def __init__(self):
            self.messages = None

        def run(self, *, messages, **_kwargs):
            self.messages = messages
            return SimpleNamespace(text="answer", reasoning_text="")

    manager = Manager()
    monkeypatch.setattr(
        cli_inference,
        "run_with_manager",
        lambda operation, manager=None, **kwargs: operation(manager),
    )
    args = SimpleNamespace(
        model=None, prompt=prompt, predict=32, force=False,
        debug=False, quiet=True, image=[],
    )

    assert cli_inference.handle_run(args, manager) == 0
    capsys.readouterr()
    assert manager.messages == [{"role": "user", "content": prompt}]

def test_non_tty_chat_reports_file_bearing_inference_progress(
    tmp_path, monkeypatch, capsys
):
    _stub_cli_tool_session(monkeypatch)
    import base64
    import builtins
    import sys

    image_path = tmp_path / "input.png"
    image_path.write_bytes(base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/lS8AAAAASUVORK5CYII="
    ))

    class PipedInput:
        def isatty(self):
            return False

    class Manager:
        config = SimpleNamespace(debug=False)

        def run(self, *, messages, on_progress, **_kwargs):
            content = messages[-1]["content"]
            assert content[0] == {
                "type": "text",
                "text": "Describe the attached image",
            }
            assert content[1]["type"] == "image_file"
            on_progress(
                "validating_images",
                "Validated 1 image attachment(s); checking multimodal admission.",
            )
            on_progress(
                "generating",
                "Model is ready; processing image input and generating response.",
            )
            return SimpleNamespace(text="answer", reasoning_text="")

    monkeypatch.setattr(sys, "stdin", PipedInput())
    lines = iter((f"/image {image_path}", "Describe the attached image", "/exit"))
    monkeypatch.setattr(builtins, "input", lambda _prompt="": next(lines))

    result = inference.handle_chat(
        SimpleNamespace(
            model=None,
            predict=32,
            force=False,
            quiet=False,
            debug=None,
        ),
        Manager(),
    )
    captured = capsys.readouterr()

    assert result == 0
    assert "[validating images] Validated 1 image attachment(s)" in captured.err
    assert "[generating] Model is ready; processing image input" in captured.err
    assert "Chatting with" not in captured.out



def test_cli_tools_command_parsing_and_inventory_formatting():
    from vramd.cli.inference import _format_tool_inventory, _parse_tools_command

    assert _parse_tools_command("/tools") == ("list", None)
    assert _parse_tools_command("/tools --expanded") == ("expanded", None)
    assert _parse_tools_command("/tools list --expanded") == ("expanded", None)
    assert _parse_tools_command("/tools enable web.search/search") == (
        "enable", ("web.search", "search")
    )
    assert _parse_tools_command("/tools reset web.search/search") == (
        "reset", ("web.search", "search")
    )
    with pytest.raises(ValueError, match="PLUGIN/COMPONENT"):
        _parse_tools_command("/tools enable invalid-reference")

    assert _format_tool_inventory([]) == (
        "No installed Tools were found.\n\n"
        "Usage: /tools [--expanded] | /tools enable PLUGIN/COMPONENT | "
        "/tools disable PLUGIN/COMPONENT | /tools reset PLUGIN/COMPONENT"
    )

    tools = [
        {
            "plugin_id": "web.search",
            "component_id": "search",
            "name": "Search",
            "plugin_name": "Web Search",
            "global_enabled": True,
            "chat_override": False,
            "available": False,
            "availability_reasons": ["disabled_in_chat"],
            "dependencies_ready": False,
            "integration_selection_ready": False,
            "dependency_details": [{
                "plugin_id": "searxng",
                "component_id": "integration",
                "name": "SearXNG",
                "type": "integration",
                "status": "blocked",
                "error": "service_not_running",
                "selection": {
                    "status": "selection_required",
                    "source": None,
                    "error": "No eligible connection selected.",
                },
                "blockers": [],
            }],
        },
        {
            "plugin_id": "web.fetch",
            "component_id": "fetch",
            "name": "Fetch",
            "plugin_name": "Web Fetch",
            "global_enabled": True,
            "chat_override": None,
            "available": False,
            "runtime_required": True,
            "runtime_ready": False,
            "availability_reasons": ["runtime_not_ready"],
        },
    ]
    compact = _format_tool_inventory(tools)
    assert "Web Search / Search  DISABLED" in compact
    assert "Web Fetch / Fetch  ENABLED" in compact
    assert "web.search/search" not in compact
    assert "not currently available" not in compact
    assert "Dependency details" not in compact

    expanded = _format_tool_inventory(tools, expanded=True)
    assert "web.search/search" in expanded
    assert "globally enabled" in expanded
    assert "disabled in this chat" in expanded
    assert "not currently available" in expanded
    assert "runtime not ready" in expanded
    assert "SearXNG" in expanded
    assert "service is not running" in expanded
    assert "connection selection: selection required" in expanded
    assert "Plugin runtime is required but is not running." in expanded



def test_malformed_cli_tools_command_shows_usage_without_traceback(
    monkeypatch, capsys
):
    import builtins
    import sys

    class PipedInput:
        def isatty(self):
            return False

    class FakeToolSession:
        instance = None

        def __init__(self, _manager):
            self.closed = False
            FakeToolSession.instance = self

        def start_auto_start_tools(self):
            self.auto_start_called = True

        def close(self):
            self.closed = True

    class Manager:
        config = SimpleNamespace(debug=True)

    monkeypatch.setattr(sys, "stdin", PipedInput())
    monkeypatch.setattr(inference, "CLIToolSession", FakeToolSession)
    lines = iter(("/tools enable", "/exit"))
    monkeypatch.setattr(builtins, "input", lambda _prompt="": next(lines))

    result = inference.handle_chat(
        SimpleNamespace(
            model=None, predict=32, force=False, quiet=True, debug=True,
        ),
        Manager(),
    )
    captured = capsys.readouterr()

    assert result == 0
    assert FakeToolSession.instance.auto_start_called is True
    assert "Error: Usage: /tools" in captured.err
    assert "Traceback" not in captured.err
    assert "ValueError" not in captured.err



def test_cli_tools_commands_are_session_scoped_and_do_not_submit_inference(
    monkeypatch, capsys
):
    import builtins
    import sys

    class PipedInput:
        def isatty(self):
            return False

    class FakeToolSession:
        def __init__(self, _manager):
            self.session_id = "cli-test-session"
            self.actions = []
            self.closed = False
            FakeToolSession.instances.append(self)

        instances = []

        def list_tools(self):
            return [{
                "plugin_id": "web.search",
                "component_id": "search",
                "name": "Search",
                "global_enabled": True,
                "chat_override": None,
                "available": True,
            }]

        def set_tool(self, plugin_id, component_id, active):
            self.actions.append((plugin_id, component_id, active))
            return {"available": active is not False}

        def start_auto_start_tools(self):
            self.auto_start_called = True

        def close(self):
            self.closed = True

    class Manager:
        config = SimpleNamespace(debug=False)

        def run(self, **_kwargs):
            raise AssertionError("Tool commands must not submit inference")

    monkeypatch.setattr(sys, "stdin", PipedInput())
    monkeypatch.setattr(inference, "CLIToolSession", FakeToolSession)
    lines = iter((
        "/tools",
        "/tools disable web.search/search",
        "/tools enable web.search/search",
        "/tools reset web.search/search",
        "/exit",
    ))
    monkeypatch.setattr(builtins, "input", lambda _prompt="": next(lines))

    result = inference.handle_chat(
        SimpleNamespace(
            model=None, predict=32, force=False, quiet=True, debug=None,
        ),
        Manager(),
    )
    output = capsys.readouterr().out
    session = FakeToolSession.instances[-1]

    assert result == 0
    assert session.auto_start_called is True
    assert session.actions == [
        ("web.search", "search", False),
        ("web.search", "search", True),
        ("web.search", "search", None),
    ]
    assert session.closed is True
    assert "Tools for this CLI chat:" in output
    assert "web.search/search" in output
    assert "Usage: /tools" in output


def test_cli_tool_session_is_closed_on_prompt_interrupt(monkeypatch, capsys):
    import builtins
    import sys

    class PipedInput:
        def isatty(self):
            return False

    class FakeToolSession:
        instance = None

        def __init__(self, _manager):
            self.closed = False
            FakeToolSession.instance = self

        def start_auto_start_tools(self):
            self.auto_start_called = True

        def close(self):
            self.closed = True

    class Manager:
        config = SimpleNamespace(debug=False)

    monkeypatch.setattr(sys, "stdin", PipedInput())
    monkeypatch.setattr(inference, "CLIToolSession", FakeToolSession)
    monkeypatch.setattr(
        builtins, "input",
        lambda _prompt="": (_ for _ in ()).throw(KeyboardInterrupt()),
    )

    result = inference.handle_chat(
        SimpleNamespace(
            model=None, predict=32, force=False, quiet=True, debug=None,
        ),
        Manager(),
    )
    capsys.readouterr()

    assert result == 130
    assert FakeToolSession.instance.auto_start_called is True
    assert FakeToolSession.instance.closed is True


def test_cli_tool_session_reuses_application_inventory_and_cleans_up_scope(monkeypatch):
    from vramd.cli.inference import CLIToolSession

    class FakeStore:
        def __init__(self):
            self.cleared = []

        def clear_chat_overrides(self, session_id):
            self.cleared.append(session_id)
            return 1

    class FakeAvailability:
        def __init__(self):
            self.updated = []

        def set_chat(self, plugin_id, component_id, session_id, active):
            self.updated.append((plugin_id, component_id, session_id, active))
            return {"available": active is not False}

    class FakeAPI:
        instances = []

        def __init__(self, manager, queue_worker):
            assert manager is manager_ref
            assert queue_worker is False
            self.plugin_tool_availability_store = FakeStore()
            self.plugin_tool_availability = FakeAvailability()
            FakeAPI.instances.append(self)

        def prepare_plugin_tool_inventory(self):
            self.prepared = True

        def start_auto_start_tools(self):
            self.auto_start_started = True

        def list_plugin_tools(self, session_id):
            return [{"session_id": session_id}]

    manager_ref = object()
    import vramd.api.server
    monkeypatch.setattr(vramd.api.server, "BetterVRAMdAPI", FakeAPI)

    first = CLIToolSession(manager_ref)
    second = CLIToolSession(manager_ref)
    assert first.session_id != second.session_id
    assert first.session_id.startswith("cli-")
    assert len(first.session_id) == 36

    assert first.list_tools() == [{"session_id": first.session_id}]
    api = FakeAPI.instances[0]
    assert api.prepared is True
    first.start_auto_start_tools()
    assert api.auto_start_started is True
    assert first.set_tool("web.search", "search", False)["available"] is False
    assert api.plugin_tool_availability.updated == [
        ("web.search", "search", first.session_id, False)
    ]
    assert first.close() == 1
    assert api.plugin_tool_availability_store.cleared == [first.session_id]
    assert second.close() == 0



def test_chat_command_requires_manager_owned_runtime_owner():
    from vramd.cli.main import command_requires_toolbox_runtime_owner

    args = create_parser().parse_args(["chat"])
    assert command_requires_toolbox_runtime_owner(args)



def test_cli_native_tool_call_uses_session_dispatch_and_retains_protocol_messages(capsys):
    binding = SimpleNamespace(
        plugin_id="web.search", component_id="search", action_id="search"
    )
    catalog = SimpleNamespace(
        resolve=lambda name: binding if name == "tool_search" else None
    )

    class Session:
        def tool_summary_enabled(self, plugin_id, component_id):
            assert (plugin_id, component_id) == ("web.search", "search")
            return True

        def invoke_tool_action(self, *args, **kwargs):
            assert args == (
                "web.search", "search", "search", {"query": "python"}
            )
            assert kwargs["request_id"] == 19
            return {
                "ok": True,
                "result": {"version": "3.14.2"},
                "tool_event_id": "e" * 32,
            }

    submitted = []
    protocol = []
    inference._dispatch_cli_tool_call(
        Session(),
        catalog,
        {
            "type": "tool_call",
            "turn_id": "turn-1",
            "tool_call_id": "call-1",
            "name": "tool_search",
            "arguments": {"query": "python"},
        },
        request_id=19,
        submit_tool_result=submitted.append,
        interactive=False,
        protocol_messages=protocol,
    )

    assert len(submitted) == 1
    assert submitted[0]["status"] == "completed"
    assert submitted[0]["summary_enabled"] is True
    assert submitted[0]["tool_event_id"] == "e" * 32
    assert '"version":"3.14.2"' in submitted[0]["content"]
    assert protocol[0]["role"] == "assistant"
    assert protocol[0]["tool_calls"][0]["id"] == "call-1"
    assert protocol[1] == {
        "role": "tool",
        "tool_call_id": "call-1",
        "content": submitted[0]["content"],
    }


    output = capsys.readouterr().out
    assert "Tool result (web.search/search):" in output
    assert '"version": "3.14.2"' in output


def test_cli_tool_result_renders_mcp_text_content():
    assert inference._format_cli_tool_result({
        "content": [
            {"type": "text", "text": "Result one"},
            {"type": "text", "text": "Result two"},
        ],
        "isError": False,
    }) == "Result one\nResult two"


def test_cli_native_tool_call_approval_is_session_scoped(monkeypatch):
    binding = SimpleNamespace(
        plugin_id="web.search", component_id="search", action_id="search"
    )
    catalog = SimpleNamespace(resolve=lambda _name: binding)
    decisions = []

    class Session:
        def tool_summary_enabled(self, *_args):
            return False

        def invoke_tool_action(self, *_args, **_kwargs):
            return {
                "ok": False,
                "tool_event_id": "a" * 32,
                "approval_request": {
                    "request_id": "approval-1",
                    "permissions": ["network.read"],
                },
            }

        def resolve_tool_approval(self, request_id, event_id, decision):
            decisions.append((request_id, event_id, decision))
            return {
                "ok": True,
                "result": {"approved": True},
                "tool_event_id": event_id,
            }

    monkeypatch.setattr("builtins.input", lambda _prompt="": "r")
    submitted = []
    inference._dispatch_cli_tool_call(
        Session(),
        catalog,
        {
            "type": "tool_call",
            "turn_id": "turn-2",
            "tool_call_id": "call-2",
            "name": "tool_search",
            "arguments": {},
        },
        request_id=20,
        submit_tool_result=submitted.append,
        interactive=True,
        protocol_messages=[],
    )

    assert decisions == [("approval-1", "a" * 32, "remember")]
    assert submitted[0]["status"] == "completed"
    assert '"approved":true' in submitted[0]["content"]


def test_cli_native_tool_turn_relays_worker_calls_and_results():
    binding = SimpleNamespace(
        plugin_id="mock.plugin", component_id="search", action_id="search"
    )
    catalog = SimpleNamespace(
        definitions=({"type": "function"},),
        resolve=lambda _name: binding,
    )
    submitted = []

    class Session:
        def tool_summary_enabled(self, *_args):
            return False

        def invoke_tool_action(self, *_args, **_kwargs):
            return {"ok": True, "result": {"found": 1}, "tool_event_id": "b" * 32}

    class App:
        def run(self, **kwargs):
            kwargs["on_request_started"](23)
            kwargs["on_turn_started"](
                "turn-3", lambda payload: submitted.append(payload) or {"accepted": True}
            )
            kwargs["on_turn_event"]({
                "type": "tool_call",
                "turn_id": "turn-3",
                "tool_call_id": "call-3",
                "name": "tool_search",
                "arguments": {"query": "hello"},
            })
            return SimpleNamespace(text="final answer")

    protocol = []
    events = []
    progress = []
    result = inference._run_cli_native_tool_turn(
        App(),
        model=None,
        messages=[{"role": "user", "content": "search"}],
        max_tokens=64,
        force=False,
        catalog=catalog,
        session=Session(),
        on_event=lambda channel, value: events.append((channel, value)),
        on_progress=lambda stage, message: progress.append((stage, message)),
        interactive=False,
        protocol_messages=protocol,
    )

    assert result.text == "final answer"
    assert submitted[0]["turn_id"] == "turn-3"
    assert submitted[0]["tool_call_id"] == "call-3"
    assert submitted[0]["status"] == "completed"
    assert protocol[1]["role"] == "tool"


def test_cli_chat_uses_native_tools_and_keeps_tool_protocol_in_memory_history(
    monkeypatch, capsys,
):
    import builtins
    import sys

    class PipedInput:
        def isatty(self):
            return False

    binding = SimpleNamespace(
        plugin_id="web.search", component_id="search", action_id="search"
    )
    catalog = SimpleNamespace(
        definitions=({"type": "function"},),
        resolve=lambda name: binding if name == "tool_search" else None,
    )

    class FakeToolSession:
        instance = None

        def __init__(self, _manager):
            self.closed = False
            FakeToolSession.instance = self

        def start_auto_start_tools(self):
            pass

        def build_model_tool_catalog(self):
            return catalog

        def tool_summary_enabled(self, *_args):
            return False

        def invoke_tool_action(self, *_args, **_kwargs):
            return {
                "ok": True,
                "result": {"latest": "3.14.2"},
                "tool_event_id": "d" * 32,
            }

        def close(self):
            self.closed = True

    class Manager:
        config = SimpleNamespace(debug=False)

        def __init__(self):
            self.calls = []
            self.tool_results = []

        def run(self, **kwargs):
            self.calls.append(kwargs)
            request_id = len(self.calls)
            kwargs["on_request_started"](request_id)
            kwargs["on_turn_started"](
                f"turn-{request_id}",
                lambda payload: self.tool_results.append(payload) or {"accepted": True},
            )
            if request_id == 1:
                kwargs["on_turn_event"]({
                    "type": "tool_call",
                    "turn_id": "turn-1",
                    "tool_call_id": "call-1",
                    "name": "tool_search",
                    "arguments": {"query": "latest Python"},
                })
            return SimpleNamespace(text=f"answer-{request_id}", reasoning_text="")

    manager = Manager()
    monkeypatch.setattr(sys, "stdin", PipedInput())
    monkeypatch.setattr(inference, "CLIToolSession", FakeToolSession)
    lines = iter(("search", "follow-up", "/exit"))
    monkeypatch.setattr(builtins, "input", lambda _prompt="": next(lines))

    result = inference.handle_chat(
        SimpleNamespace(
            model=None, predict=64, force=False, quiet=True, debug=None,
        ),
        manager,
    )
    capsys.readouterr()

    assert result == 0
    assert len(manager.calls) == 2
    assert all(call["native_model_turn"] is True for call in manager.calls)
    assert manager.calls[0]["tools"] == list(catalog.definitions)
    assert manager.tool_results[0]["status"] == "completed"
    second_messages = manager.calls[1]["messages"]
    assert [message["role"] for message in second_messages] == [
        "user", "assistant", "tool", "assistant", "user"
    ]
    assert second_messages[2]["tool_call_id"] == "call-1"
    assert '"latest":"3.14.2"' in second_messages[2]["content"]
    assert FakeToolSession.instance.closed is True


def test_cli_tool_activity_request_ids_are_isolated_from_webui_stream_ids():
    captured = {}

    class Owner:
        def invoke_cli_tool_action(self, *args, **kwargs):
            captured["args"] = args
            captured["kwargs"] = kwargs
            return {"ok": True}

    class API:
        def _get_toolbox_runtime_owner(self):
            return Owner()

    session = inference.CLIToolSession(SimpleNamespace())
    session._api = API()
    session.session_id = "cli-session-abc"

    result = session.invoke_tool_action(
        "sample.plugin", "tool", "read", {},
        request_id=17, tool_call_id="call-17", tool_name="tool_read",
    )

    assert result == {"ok": True}
    assert captured["kwargs"]["request_id"] == "cli-session-abc:17"


def test_cli_tool_invocation_recovers_terminal_result_after_owner_rpc_timeout():
    binding = SimpleNamespace(
        plugin_id="sample.plugin", component_id="tool", action_id="read"
    )

    class Session:
        def invoke_tool_action(self, *_args, **_kwargs):
            raise TimeoutError("owner RPC timed out after dispatch")

        def get_tool_event(self, event_id):
            return {
                "tool_event_id": event_id,
                "session_id": "cli-session",
                "status": "completed",
                "result": {"done": True},
            }

    result = inference._invoke_cli_tool_action_interruptibly(
        Session(), binding, {}, request_id="cli-session:1",
        tool_call_id="call-1", tool_name="tool_read", event_id="f" * 32,
    )

    assert result == {
        "ok": True,
        "result": {"done": True},
        "tool_event_id": "f" * 32,
    }


def test_cli_approval_continuation_recovers_after_owner_rpc_timeout():
    class Session:
        def resolve_tool_approval(self, *_args):
            raise TimeoutError("approval continuation RPC timed out")

        def get_tool_event(self, event_id):
            return {
                "tool_event_id": event_id,
                "session_id": "cli-session",
                "status": "completed",
                "result": {"approved": True},
            }

    result = inference._resolve_cli_tool_approval_interruptibly(
        Session(), "approval-1", "a" * 32, "allow_once"
    )

    assert result == {
        "ok": True,
        "result": {"approved": True},
        "tool_event_id": "a" * 32,
    }
