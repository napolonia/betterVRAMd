from argparse import Namespace
from types import SimpleNamespace

from vramd.cli.inference import handle_chat, handle_run


class StreamingApp:
    def __init__(self):
        self.config = SimpleNamespace(debug=False)
        self.calls = []

    def run(self, **kwargs):
        self.calls.append(kwargs)
        callback = kwargs.get("on_token")
        if callback is not None:
            callback("hello")
            callback(" world")
        return SimpleNamespace(text="hello world")


def test_cli_run_prints_incremental_output(capsys):
    app = StreamingApp()
    args = Namespace(
        model=None,
        prompt="say hello",
        predict=16,
        force=False,
        debug=False,
    )

    assert handle_run(args, app) == 0
    assert capsys.readouterr().out == "hello world\n"
    assert len(app.calls) == 1
    assert callable(app.calls[0]["on_token"])


def test_cli_chat_prints_incremental_output_and_keeps_final_transcript(
    monkeypatch, capsys
):
    app = StreamingApp()
    args = Namespace(
        model=None,
        predict=16,
        force=False,
        debug=False,
    )
    inputs = iter(["Hi", "/exit"])
    monkeypatch.setattr("builtins.input", lambda _prompt: next(inputs))

    assert handle_chat(args, app) == 0
    output = capsys.readouterr().out
    assert "Assistant> hello world\n" in output
    assert app.calls[0]["messages"] == [{"role": "user", "content": "Hi"}]
