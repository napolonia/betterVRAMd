from types import SimpleNamespace

from vramd.cli import inference


def _stub_tool_session(monkeypatch):
    class Session:
        def __init__(self, _manager):
            pass

        def start_auto_start_tools(self):
            pass

        def close(self):
            pass

    monkeypatch.setattr(inference, "CLIToolSession", Session)


def test_chat_commands_are_handled_without_sending_them_to_model(monkeypatch, capsys):
    import builtins
    import sys

    _stub_tool_session(monkeypatch)

    class TTY:
        def isatty(self):
            return True

    monkeypatch.setattr(inference, "configure_chat_readline", lambda _session: None)
    monkeypatch.setattr(inference, "save_chat_readline_history", lambda _state: None)

    class Manager:
        config = SimpleNamespace(debug=False)

        def __init__(self):
            self.messages = []

        def run(self, **kwargs):
            self.messages.append(kwargs["messages"])
            kwargs["on_progress"]("inference", "Inference")
            kwargs["on_event"]("content", "answer")
            return SimpleNamespace(text="answer", reasoning_text="")

    manager = Manager()
    lines = iter(("/help", "/model -h", "/tools help", "/unknown", "hello", "/exit"))
    monkeypatch.setattr(sys, "stdin", TTY())
    monkeypatch.setattr(builtins, "input", lambda _prompt="": next(lines))

    result = inference.handle_chat(
        SimpleNamespace(model="test-model", predict=32, force=False, quiet=False, debug=None),
        manager,
    )
    captured = capsys.readouterr()

    assert result == 0
    assert manager.messages == [[{"role": "user", "content": "hello"}]]
    assert "Chat commands:" in captured.out
    assert "Usage: /model" in captured.out
    assert "Usage: /tools" in captured.out
    assert "Unknown chat command: /unknown" in captured.err
    assert "INFERENCE" not in captured.err
    assert "INFERENCE" not in captured.out
    assert "Assistant:\nanswer" in captured.out


def test_model_command_reports_selected_model(monkeypatch, capsys):
    import builtins
    import sys

    _stub_tool_session(monkeypatch)

    class Pipe:
        def isatty(self):
            return False

    manager = SimpleNamespace(
        config=SimpleNamespace(debug=False),
        get_inference_model=lambda: "active-model",
        run=lambda **_kwargs: SimpleNamespace(text="", reasoning_text=""),
    )
    lines = iter(("/model", "/exit"))
    monkeypatch.setattr(sys, "stdin", Pipe())
    monkeypatch.setattr(builtins, "input", lambda _prompt="": next(lines))

    result = inference.handle_chat(
        SimpleNamespace(model=None, predict=32, force=False, quiet=True, debug=None),
        manager,
    )

    assert result == 0
    assert "Selected model: active-model" in capsys.readouterr().out
