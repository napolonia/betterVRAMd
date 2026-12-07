import io
import json

from vramd.cli.output import emit, render_panel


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
    assert "Queued : 1" in rendered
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
