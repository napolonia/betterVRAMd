from types import SimpleNamespace

from vramd.cli.main import create_parser
import vramd.cli.model as cli_model


class InspectManager:
    config = SimpleNamespace(debug=False)

    def list_models(self):
        return [{"name": "qwen3-test"}]

    def inspect_model(self, name):
        assert name == "qwen3-test"
        return {
            "name": name,
            "path": "/models/qwen3-test.gguf",
            "size_bytes": 1024 * 1024,
            "architecture": "qwen3",
            "context_length": 32768,
            "parameter_count_billions": 4.0,
            "tensor_count": 1234,
            "tensor_size_mb": 999.5,
            "quantization_types": {"Q4_K": 900, "F16": 334},
            "mmproj_compatibility": "compatible",
            "mmproj_compatibility_reasons": [],
            "metadata": {"very": "large raw metadata"},
            "tensors": [{"name": "huge tensor listing"}],
        }


def test_model_inspect_human_output_is_a_compact_summary(monkeypatch, capsys):
    monkeypatch.setattr(
        cli_model,
        "run_with_manager",
        lambda operation, manager=None, **kwargs: operation(manager),
    )
    args = create_parser().parse_args(["model", "inspect", "qwen3"])

    assert cli_model.handle_inspect(args, InspectManager()) == 0
    output = capsys.readouterr().out
    assert "GGUF model inspection" in output
    assert "Architecture" in output
    assert "qwen3" in output
    assert "4.0" in output
    assert "Projector Compatibility" in output
    assert "very" not in output
    assert "huge tensor listing" not in output


def test_model_inspect_json_keeps_full_metadata(monkeypatch, capsys):
    import json

    monkeypatch.setattr(
        cli_model,
        "run_with_manager",
        lambda operation, manager=None, **kwargs: operation(manager),
    )
    args = create_parser().parse_args(["model", "inspect", "qwen3-test", "--json"])

    assert cli_model.handle_inspect(args, InspectManager()) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["metadata"]["very"] == "large raw metadata"
    assert data["tensors"][0]["name"] == "huge tensor listing"


def test_model_register_reports_progress_to_stderr_without_polluting_json(monkeypatch, capsys):
    import json

    class RegisterManager:
        config = SimpleNamespace(debug=False)

        def register_model(self, path, *, mmproj_path=None, progress_callback=None):
            assert path == "/models/test.gguf"
            assert callable(progress_callback)
            progress_callback({
                "stage": "inspecting_model",
                "message": "Reading model GGUF metadata.",
            })
            progress_callback({
                "stage": "hashing_model",
                "progress": 100,
                "message": "Verifying model file integrity (100%).",
            })
            progress_callback({
                "stage": "completed",
                "progress": 100,
                "message": "Model test registered successfully.",
            })
            return {"name": "test"}

    monkeypatch.setattr(
        cli_model,
        "run_with_manager",
        lambda operation, manager=None, **kwargs: operation(manager),
    )
    args = create_parser().parse_args([
        "model", "register", "/models/test.gguf", "--json"
    ])

    assert cli_model.handle_register(args, RegisterManager()) == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out)["name"] == "test"
    assert "Reading model GGUF metadata." in captured.err
    assert "Verifying model file integrity (100%)." in captured.err



def test_model_calibrate_parser_selects_shared_manager_handler():
    from vramd.cli.main import create_parser
    from vramd.cli.model import handle_calibrate

    args = create_parser().parse_args(["model", "calibrate", "vision-model"])

    assert args.model_command == "calibrate"
    assert args.name == "vision-model"
    assert args.handler is handle_calibrate
