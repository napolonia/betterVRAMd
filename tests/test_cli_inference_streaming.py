import base64
import argparse
from argparse import Namespace
from types import SimpleNamespace

import pytest

from vramd.cli.inference import handle_chat, handle_run, register_commands


class StubCLIToolSession:
    """Keep inference-focused CLI tests independent of Toolbox lifecycle."""

    def __init__(self, _manager):
        pass

    def start_auto_start_tools(self):
        pass

    def list_tools(self):
        return []

    def set_tool(self, _plugin_id, _component_id, _active):
        return {}

    def close(self):
        return 0


@pytest.fixture(autouse=True)
def _stub_cli_tool_session(monkeypatch):
    monkeypatch.setattr(
        "vramd.cli.inference.CLIToolSession",
        StubCLIToolSession,
    )


class StreamingApp:
    def __init__(self):
        self.config = SimpleNamespace(debug=False)
        self.calls = []

    def get_default_model(self):
        return None

    def run(self, **kwargs):
        self.calls.append(kwargs)
        callback = kwargs.get("on_event")
        if callback is not None:
            callback("content", "hello")
            callback("content", " world")
        else:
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
    output = capsys.readouterr().out
    assert "Inference request" not in output
    assert "Response:" in output
    assert "hello world" in output
    assert len(app.calls) == 1
    assert callable(app.calls[0]["on_event"])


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
    assert "Chatting with" not in output  # Non-TTY sessions omit the interactive banner.
    assert "Assistant:" in output
    assert "hello world" in output
    assert "------------------------------------------------------------------------" not in output
    assert callable(app.calls[0]["on_event"])
    assert callable(app.calls[0]["on_progress"])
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
    output = capsys.readouterr().out
    assert "Inference request" not in output
    assert "hello world" in output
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
    assert callable(app.calls[0]["on_progress"])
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
    assert args.prompt == ["Describe these"]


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



def test_cli_chat_separates_model_emitted_reasoning_from_answer(monkeypatch, capsys):
    class ReasoningApp(StreamingApp):
        def run(self, **kwargs):
            self.calls.append(kwargs)
            callback = kwargs["on_event"]
            callback("thinking", "Let me consider this.")
            callback("content", "The answer is 42.")
            return SimpleNamespace(
                text="The answer is 42.",
                reasoning_text="Let me consider this.",
            )

    app = ReasoningApp()
    args = Namespace(model=None, predict=16, force=False, debug=False)
    inputs = iter(["Question", "/exit"])
    monkeypatch.setattr("builtins.input", lambda _prompt: next(inputs))

    assert handle_chat(args, app) == 0
    output = capsys.readouterr().out
    assert "Reasoning" in output
    assert "Let me consider this." in output
    assert "Assistant" in output
    assert "The answer is 42." in output


def test_cli_run_reports_cooperative_cancellation(capsys):
    from vramd.inference.base import InferenceCancelledError

    class CancelledApp(StreamingApp):
        def run(self, **kwargs):
            raise InferenceCancelledError("Inference request was cancelled.")

    app = CancelledApp()
    args = Namespace(
        model=None,
        prompt="cancel me",
        predict=16,
        force=False,
        debug=False,
    )

    assert handle_run(args, app) == 130
    assert "Cancelled:" in capsys.readouterr().err


def test_cli_chat_ctrl_c_requests_cancellation_and_exits(
    monkeypatch, capsys
):
    class InterruptedApp(StreamingApp):
        def __init__(self):
            super().__init__()
            self.cancel_requested = False

        def run(self, **kwargs):
            raise KeyboardInterrupt

        def cancel_active_request(self):
            self.cancel_requested = True
            return True

    app = InterruptedApp()
    args = Namespace(model=None, predict=16, force=False, debug=False)
    inputs = iter(["Question"])
    monkeypatch.setattr("builtins.input", lambda _prompt: next(inputs))

    assert handle_chat(args, app) == 130
    assert app.cancel_requested is True
    assert "exiting chat" in capsys.readouterr().err


def test_cli_run_quiet_suppresses_banner_but_preserves_answer(capsys):
    app = StreamingApp()
    args = Namespace(
        model=None,
        prompt="say hello",
        predict=16,
        force=False,
        debug=False,
        quiet=True,
    )

    assert handle_run(args, app) == 0
    output = capsys.readouterr().out
    assert "Inference request" not in output
    assert "Response:" in output
    assert "hello world" in output
    assert output.endswith("\n")



def test_cli_chat_attaches_local_text_file_to_next_turn_and_history(
    tmp_path, monkeypatch, capsys
):
    document = tmp_path / "project notes.md"
    document.write_text("# Project notes\nKeep the VMM lifecycle manager-owned.", encoding="utf-8")
    app = StreamingApp()
    args = Namespace(model=None, predict=16, force=False, debug=False)
    inputs = iter([
        f'/file "{document}"',
        "Summarize the attached notes.",
        "What did the notes say about lifecycle?",
        "/exit",
    ])
    monkeypatch.setattr("builtins.input", lambda _prompt: next(inputs))

    assert handle_chat(args, app) == 0
    capsys.readouterr()

    first_content = app.calls[0]["messages"][-1]["content"]
    assert "Summarize the attached notes." in first_content
    assert "--- Attached document: project notes.md ---" in first_content
    assert "# Project notes" in first_content
    assert "manager-owned" in first_content
    assert app.calls[1]["messages"][0]["content"] == first_content


def test_cli_chat_clear_discards_pending_documents(tmp_path, monkeypatch, capsys):
    document = tmp_path / "notes.txt"
    document.write_text("Do not include this after clear.", encoding="utf-8")
    app = StreamingApp()
    args = Namespace(model=None, predict=16, force=False, debug=False)
    inputs = iter([f"/file {document}", "/clear", "plain text", "/exit"])
    monkeypatch.setattr("builtins.input", lambda _prompt: next(inputs))

    assert handle_chat(args, app) == 0
    capsys.readouterr()
    assert app.calls[0]["messages"] == [{"role": "user", "content": "plain text"}]


def test_cli_chat_limits_pending_documents_and_combined_text(
    tmp_path, monkeypatch, capsys
):
    documents = []
    for index in range(5):
        path = tmp_path / f"note-{index}.txt"
        path.write_text(f"Document {index}", encoding="utf-8")
        documents.append(path)
    app = StreamingApp()
    args = Namespace(model=None, predict=16, force=False, debug=False)
    inputs = iter([*(f"/file {path}" for path in documents), "Read the attached files", "/exit"])
    monkeypatch.setattr("builtins.input", lambda _prompt: next(inputs))

    assert handle_chat(args, app) == 0
    captured = capsys.readouterr()
    assert "At most 4 documents" in captured.err
    content = app.calls[0]["messages"][-1]["content"]
    assert content.count("--- Attached document:") == 4


def test_cli_document_loader_rejects_unsupported_and_oversized_text(tmp_path):
    import pytest

    from vramd.inference.documents import DocumentInputError, load_document

    unsupported = tmp_path / "archive.zip"
    unsupported.write_bytes(b"not a supported chat document")
    with pytest.raises(DocumentInputError, match="Supported chat documents"):
        load_document(unsupported)

    oversized = tmp_path / "large.txt"
    oversized.write_text("x" * (128 * 1024 + 1), encoding="utf-8")
    with pytest.raises(DocumentInputError, match="128 KiB"):
        load_document(oversized)



def test_cli_chat_enforces_combined_document_text_budget_across_history(
    tmp_path, monkeypatch, capsys
):
    first = tmp_path / "first.txt"
    second = tmp_path / "second.txt"
    first.write_text("a" * (70 * 1024), encoding="utf-8")
    second.write_text("b" * (70 * 1024), encoding="utf-8")
    app = StreamingApp()
    args = Namespace(model=None, predict=16, force=False, debug=False)
    inputs = iter([
        f"/file {first}",
        "Read the first document.",
        f"/file {second}",
        "Read the second document.",
        "/exit",
    ])
    monkeypatch.setattr("builtins.input", lambda _prompt: next(inputs))

    assert handle_chat(args, app) == 0
    captured = capsys.readouterr()
    assert "Combined extracted document text exceeds" in captured.err
    assert len(app.calls) == 2
    assert "first.txt" in app.calls[1]["messages"][0]["content"]
    assert "second.txt" not in app.calls[1]["messages"][-1]["content"]



def test_cli_document_loader_extracts_pdf_text(tmp_path, monkeypatch):
    from vramd.inference import documents

    pdf = tmp_path / "report.pdf"
    pdf.write_bytes(b"%PDF-test fixture")
    monkeypatch.setattr(
        documents,
        "extract_pdf_text",
        lambda data, **_kwargs: "Extracted report text",
    )

    loaded = documents.load_document(pdf)
    assert loaded["filename"] == "report.pdf"
    assert loaded["content_text"] == "Extracted report text"
