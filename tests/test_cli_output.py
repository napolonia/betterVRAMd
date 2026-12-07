import io
import json

from vramd.cli.output import emit, render_panel, render_table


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
