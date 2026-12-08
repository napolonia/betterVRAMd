import io
import json

from vramd.cli.output import (
    InferenceStream,
    LifecycleReporter,
    emit,
    render_panel,
    render_table,
)


def test_cli_help_documents_quoted_prompts_and_common_load_estimate_flows(capsys):
    from vramd.cli.main import create_parser

    parser = create_parser()
    for argv, expected in (
        (["run", "--help"], ['vramd run "Explain CUDA virtual memory management"', "PROMPT"]),
        (["model", "load", "--help"], ["--estimate", "vramd model load my-model"]),
        (["resource", "estimate", "--help"], ["vramd resource estimate my-model", "--parallel"]),
    ):
        try:
            parser.parse_args(argv)
        except SystemExit as exc:
            assert exc.code == 0
        else:
            raise AssertionError(f"Expected help exit for {argv}")
        output = capsys.readouterr().out
        for fragment in expected:
            assert fragment in output


def test_chat_banner_uses_the_same_implicit_model_as_inference():
    from pathlib import Path

    source = (
        Path(__file__).parents[1] / "vramd" / "cli" / "inference.py"
    ).read_text(encoding="utf-8")

    assert 'getattr(app, "get_inference_model", None)' in source
    assert "implicit_model() if callable(implicit_model) else app.get_default_model()" in source


def test_render_panel_uses_ascii_structure_and_formats_nested_sections():
    rendered = render_panel(
        "betterVRAMd status",
        {
            "application": "betterVRAMd",
            "state": "running",
            "scheduler": {"queued": 1, "running": 0},
            "last_error": None,
        },
    )

    assert rendered.startswith("+")
    assert "| betterVRAMd status" in rendered
    assert "[ Scheduler ]" in rendered
    assert "Queued  : 1" in rendered
    assert "Running : 0" in rendered
    assert "Last Error : None" in rendered


def test_emit_json_is_machine_readable_and_preserves_values():
    value = {"state": "running", "worker_running": False}
    stream = io.StringIO()

    emit(value, json_output=True, stream=stream)

    assert json.loads(stream.getvalue()) == value


def test_emit_empty_sequence_is_explicit():
    stream = io.StringIO()

    emit([], stream=stream)

    assert stream.getvalue().strip() == "(no entries)"


def test_render_table_formats_mapping_rows():
    rendered = render_table(
        [
            {"name": "alpha", "is_default": True},
            {"name": "beta", "is_default": False},
        ],
        title="Registered models",
    )

    assert "Registered models" in rendered
    assert "| Name  | Is Default |" in rendered
    assert "| alpha | Yes        |" in rendered
    assert "| beta  | No         |" in rendered



def test_render_table_truncates_long_cells_to_requested_width():
    rendered = render_table(
        [
            {"model_name": "a-very-long-model-name-that-would-overflow", "state": "sleeping"},
            {"model_name": "another-long-model-name-that-would-overflow", "state": "ready"},
        ],
        title="Registered models",
        width=40,
    )

    table_lines = rendered.splitlines()[1:]
    assert all(len(line) <= 40 for line in table_lines)
    assert "…" in rendered


def test_render_table_keeps_full_values_when_width_is_not_limited():
    long_name = "a-very-long-model-name-that-must-remain-intact"
    rendered = render_table([{"model_name": long_name}], title="Models")

    assert long_name in rendered


def test_lifecycle_reporter_uses_plain_lines_when_output_is_redirected():
    stream = io.StringIO()
    reporter = LifecycleReporter(stream)

    reporter.update("starting", "Starting worker")
    reporter.update("ready", "Model is ready")
    reporter.finish()

    output = stream.getvalue()
    assert "[starting] Starting worker" in output
    assert "[ready] Model is ready" in output
    assert "\r" not in output
    assert "\x1b" not in output


def test_lifecycle_reporter_updates_one_line_on_a_tty():
    class TerminalBuffer(io.StringIO):
        def isatty(self):
            return True

    stream = TerminalBuffer()
    reporter = LifecycleReporter(stream)

    reporter.update("starting", "Starting worker")
    reporter.update("ready", "Model is ready")
    reporter.finish()

    output = stream.getvalue()
    assert output.count("\r") == 2
    assert output.endswith("\n")
    assert "\x1b[1;96m" in output
    assert output.count("\x1b[0m") == 2
    assert "◆ [STARTING] Starting worker" in output
    assert "◆ [READY] Model is ready" in output


def test_inference_stream_keeps_reasoning_and_final_answer_in_separate_sections():
    stream = io.StringIO()
    output = InferenceStream(content_title="Assistant", stream=stream)

    output.on_event("thinking", "Reasoning text")
    output.on_event("content", "Final answer")
    output.finish()

    rendered = stream.getvalue()
    assert rendered.index("Reasoning") < rendered.index("Reasoning text")
    assert rendered.index("Reasoning text") < rendered.index("Assistant")
    assert rendered.index("Assistant") < rendered.index("Final answer")
    assert "internal" not in rendered


def test_quiet_lifecycle_reporter_suppresses_progress():
    stream = io.StringIO()
    reporter = LifecycleReporter(stream, enabled=False)

    reporter.update("prepare", "Preparing model")
    reporter.finish()

    assert stream.getvalue() == ""


def test_quiet_inference_stream_keeps_channel_labels_without_decoration():
    stream = io.StringIO()
    output = InferenceStream(stream=stream, quiet=True)

    output.on_event("thinking", "Reasoning text")
    output.on_event("content", "Final answer")
    output.finish()

    assert stream.getvalue() == "Reasoning:\nReasoning text\nResponse:\nFinal answer\n"
    assert "----" not in stream.getvalue()



def test_emit_json_sorts_sets_for_deterministic_script_output():
    stream = io.StringIO()

    emit({"models": {"gamma", "alpha", "beta"}}, json_output=True, stream=stream)

    assert json.loads(stream.getvalue()) == {
        "models": ["alpha", "beta", "gamma"],
    }



def test_emit_json_rejects_non_finite_numbers():
    import pytest

    stream = io.StringIO()
    with pytest.raises(ValueError, match="Out of range float values"):
        emit({"estimate": float("nan")}, json_output=True, stream=stream)
    assert stream.getvalue() == ""


def test_redirected_table_output_preserves_complete_values(monkeypatch):
    import sys

    class RedirectedBuffer(io.StringIO):
        def isatty(self):
            return False

    stream = RedirectedBuffer()
    monkeypatch.setattr(sys, "stdout", stream)
    long_name = "model-" + ("x" * 240)

    emit([{"name": long_name}], title="Models")

    rendered = stream.getvalue()
    assert long_name in rendered
    assert "\r" not in rendered
    assert "\x1b[" not in rendered



def test_lifecycle_reporter_respects_no_color_override_on_a_tty():
    class TerminalBuffer(io.StringIO):
        def isatty(self):
            return True

    stream = TerminalBuffer()
    reporter = LifecycleReporter(stream, color=False)

    reporter.update("loading", "Loading model")
    reporter.finish()

    output = stream.getvalue()
    assert "\x1b" not in output
    assert "◆ [LOADING] Loading model" in output
