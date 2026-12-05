import base64
import argparse
from argparse import Namespace
from types import SimpleNamespace

from vramd.cli.inference import handle_chat, handle_run, register_commands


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


def test_cli_run_attaches_local_images_without_changing_text_only_arguments(tmp_path, capsys):
    image_path = tmp_path / "input.png"
    image_path.write_bytes(base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/lS8AAAAASUVORK5CYII="
    ))
    app = StreamingApp()
    args = Namespace(
        model=None,
        prompt="What is shown?",
        predict=16,
        force=False,
        image=[str(image_path)],
        debug=False,
    )

    assert handle_run(args, app) == 0
    assert capsys.readouterr().out == "hello world\n"
    assert app.calls[0]["messages"][0]["content"][0] == {
        "type": "text",
        "text": "What is shown?",
    }
    assert app.calls[0]["messages"][0]["content"][1]["type"] == "image_file"
    assert "prompt" not in app.calls[0]


def test_cli_chat_image_is_consumed_by_next_turn_and_kept_in_history(
    tmp_path, monkeypatch, capsys
):
    image_path = tmp_path / "input.png"
    image_path.write_bytes(base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/lS8AAAAASUVORK5CYII="
    ))
    app = StreamingApp()
    args = Namespace(model=None, predict=16, force=False, debug=False)
    inputs = iter([f'/image "{image_path}"', "Describe it", "Next question", "/exit"])
    monkeypatch.setattr("builtins.input", lambda _prompt: next(inputs))

    assert handle_chat(args, app) == 0
    capsys.readouterr()
    assert len(app.calls) == 2
    first_user = app.calls[0]["messages"][-1]["content"]
    assert first_user[0] == {"type": "text", "text": "Describe it"}
    assert first_user[1]["type"] == "image_file"
    assert app.calls[1]["messages"][-1] == {
        "role": "user",
        "content": "Next question",
    }
    assert app.calls[1]["messages"][0]["content"] == first_user


def test_cli_chat_clear_discards_pending_images(tmp_path, monkeypatch, capsys):
    image_path = tmp_path / "input.png"
    image_path.write_bytes(base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/lS8AAAAASUVORK5CYII="
    ))
    app = StreamingApp()
    args = Namespace(model=None, predict=16, force=False, debug=False)
    inputs = iter([f"/image {image_path}", "/clear", "plain text", "/exit"])
    monkeypatch.setattr("builtins.input", lambda _prompt: next(inputs))

    assert handle_chat(args, app) == 0
    capsys.readouterr()
    assert app.calls[0]["messages"] == [{"role": "user", "content": "plain text"}]


def test_cli_parser_accepts_repeated_image_options():
    parser = argparse.ArgumentParser()
    subparsers = parser.add_subparsers()
    register_commands(subparsers)

    args = parser.parse_args([
        "run",
        "--image", "first.png",
        "--image", "second.webp",
        "Describe these",
    ])

    assert args.image == ["first.png", "second.webp"]
    assert args.prompt == "Describe these"


def test_cli_chat_enforces_image_budget_across_history(
    tmp_path, monkeypatch, capsys
):
    image_path = tmp_path / "input.png"
    image_path.write_bytes(base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/lS8AAAAASUVORK5CYII="
    ))
    app = StreamingApp()
    args = Namespace(model=None, predict=16, force=False, debug=False)
    inputs = iter([
        *[f"/image {image_path}" for _ in range(4)],
        "Describe all four",
        f"/image {image_path}",
        "What about these?",
        "/exit",
    ])
    monkeypatch.setattr("builtins.input", lambda _prompt: next(inputs))

    assert handle_chat(args, app) == 0
    captured = capsys.readouterr()
    assert "At most 4 images" in captured.err
    assert len(app.calls) == 2
    assert app.calls[1]["messages"][-1]["content"] == "What about these?"
