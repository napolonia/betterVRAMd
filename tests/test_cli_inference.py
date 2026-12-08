from types import SimpleNamespace

from vramd.cli import inference


def test_non_tty_chat_omits_banner_and_prompt(monkeypatch, capsys):
    import builtins
    import sys

    class PipedInput:
        def isatty(self):
            return False

    class Manager:
        config = SimpleNamespace(debug=False)

        def run(self, **_kwargs):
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
    assert captured.out == "Assistant:\\nanswer\\n\\n"
    assert captured.err == ""
    assert "Chatting with" not in captured.out
    assert "You>" not in captured.out
