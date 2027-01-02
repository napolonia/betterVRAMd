import io
from types import SimpleNamespace
import json

import pytest

from vramd.cli.main import create_parser
from vramd.cli.model import _select_model_match, handle_load


class ModelLoadManager:
    config = SimpleNamespace(debug=False)

    def __init__(self):
        self.options = None
        self.sleep_calls = []
        self.sleep_result = True

    def list_models(self):
        return [{"name": "qwen"}]

    def load_model(self, name, **options):
        self.options = {"name": name, **options}
        return name or "default-model"

    def sleep_model(self, name):
        self.sleep_calls.append(name)
        return self.sleep_result


def test_model_load_accepts_explicit_gpu_policy(capsys):
    manager = ModelLoadManager()
    args = create_parser().parse_args([
        "model", "load", "qwen", "--gpu", "max",
        "--context", "8192", "--threads", "8", "--json",
    ])

    assert handle_load(args, manager) == 0
    assert manager.options == {
        "name": "qwen",
        "gpu": "max",
        "context_size": 8192,
        "threads": 8,
        "force": False,
        "progress_callback": manager.options["progress_callback"],
    }
    assert manager.sleep_calls == ["qwen"]
    result = json.loads(capsys.readouterr().out)
    assert result == {
        "loaded_model": "qwen",
        "state": "sleeping",
        "retained": True,
    }


def test_model_load_quiet_still_reports_lifecycle_progress(capsys):
    class ProgressManager(ModelLoadManager):
        def load_model(self, name, **options):
            options["progress_callback"]("loading", "Loading model weights.")
            return super().load_model(name, **options)

    manager = ProgressManager()
    args = create_parser().parse_args(["model", "load", "qwen", "--quiet"])

    assert handle_load(args, manager) == 0
    progress = capsys.readouterr().err
    assert "[prepare] Preparing model load" in progress
    assert "[loading] Loading model weights." in progress
    assert "[sleeping] Returning the loaded model to Sleep" in progress


def test_model_load_without_gpu_option_uses_application_policy():
    manager = ModelLoadManager()
    args = create_parser().parse_args(["model", "load", "qwen"])

    assert handle_load(args, manager) == 0
    assert manager.options.get("gpu") is None
    assert manager.sleep_calls == ["qwen"]


def test_model_load_context_and_threads_are_optional():
    manager = ModelLoadManager()
    args = create_parser().parse_args(["model", "load", "qwen"])

    assert handle_load(args, manager) == 0
    assert manager.options.get("context_size") is None
    assert manager.options.get("threads") is None
    assert manager.sleep_calls == ["qwen"]


def test_model_load_parses_numeric_gpu_ratio():
    args = create_parser().parse_args(["model", "load", "qwen", "--gpu", "0.5"])
    assert args.gpu == 0.5


@pytest.mark.parametrize("command", [
    ["model", "load", "qwen", "--gpu", "-0.1"],
    ["model", "load", "qwen", "--gpu", "1.1"],
    ["resource", "estimate", "qwen", "--gpu", "-0.1"],
    ["resource", "estimate", "qwen", "--gpu", "1.1"],
])
def test_model_and_resource_commands_share_gpu_ratio_validation(command):
    with pytest.raises(SystemExit):
        create_parser().parse_args(command)



class ModelSelectionManager:
    def __init__(self, names):
        self.names = names

    def list_models(self):
        return [{"name": name} for name in self.names]


def test_ambiguous_model_prefix_prompts_and_returns_selected_model(monkeypatch, capsys):
    monkeypatch.setattr("vramd.cli.model.sys.stdin", SimpleNamespace(isatty=lambda: True))
    answers = iter(["2"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    args = SimpleNamespace(json=False)

    selected = _select_model_match(
        "qwen",
        ModelSelectionManager(["qwen2.5-coder", "qwen3.5-instruct"]),
        args,
    )

    assert selected == "qwen3.5-instruct"
    output = capsys.readouterr().err
    assert "1. qwen2.5-coder" in output
    assert "2. qwen3.5-instruct" in output
    assert "0. Cancel" in output


def test_ambiguous_model_prefix_can_be_cancelled(monkeypatch):
    monkeypatch.setattr("vramd.cli.model.sys.stdin", io.StringIO(""))
    monkeypatch.setattr("vramd.cli.model.sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt: "0")

    with pytest.raises(ValueError, match="Model selection cancelled"):
        _select_model_match(
            "qwen",
            ModelSelectionManager(["qwen2.5-coder", "qwen3.5-instruct"]),
            SimpleNamespace(json=False),
        )


def test_ambiguous_model_prefix_does_not_prompt_for_json(monkeypatch):
    monkeypatch.setattr("vramd.cli.model.sys.stdin", io.StringIO(""))
    monkeypatch.setattr("vramd.cli.model.sys.stdin.isatty", lambda: True)
    monkeypatch.setattr(
        "builtins.input",
        lambda prompt: pytest.fail("JSON mode must not prompt"),
    )

    selected = _select_model_match(
        "qwen",
        ModelSelectionManager(["qwen2.5-coder", "qwen3.5-instruct"]),
        SimpleNamespace(json=True),
    )

    assert selected == "qwen"



def test_unique_case_insensitive_model_prefix_resolves_to_registered_name(monkeypatch):
    monkeypatch.setattr(
        "vramd.cli.model.sys.stdin",
        SimpleNamespace(isatty=lambda: True),
    )

    selected = _select_model_match(
        "QWEN3.5",
        ModelSelectionManager(["qwen2.5-coder", "qwen3.5-instruct"]),
        SimpleNamespace(json=False),
    )

    assert selected == "qwen3.5-instruct"





@pytest.mark.parametrize("json_output", [False, True])
def test_unique_case_insensitive_model_prefix_resolves_without_prompt(
    monkeypatch, json_output
):
    monkeypatch.setattr(
        "vramd.cli.model.sys.stdin",
        SimpleNamespace(isatty=lambda: False),
    )
    monkeypatch.setattr(
        "builtins.input",
        lambda prompt: pytest.fail("Unique model prefixes must not prompt"),
    )

    selected = _select_model_match(
        "QWEN3.5",
        ModelSelectionManager(["qwen2.5-coder", "qwen3.5-instruct"]),
        SimpleNamespace(json=json_output),
    )

    assert selected == "qwen3.5-instruct"


def test_case_insensitive_exact_model_name_resolves_to_registered_name(monkeypatch):
    monkeypatch.setattr(
        "vramd.cli.model.sys.stdin",
        SimpleNamespace(isatty=lambda: True),
    )

    selected = _select_model_match(
        "QWEN3.5-INSTRUCT",
        ModelSelectionManager(["qwen3.5-instruct"]),
        SimpleNamespace(json=False),
    )

    assert selected == "qwen3.5-instruct"



class ModelEstimateManager(ModelLoadManager):
    def __init__(self):
        super().__init__()
        self.estimate = None
        self.load_calls = 0
        self.list_models_calls = 0

    def list_models(self):
        self.list_models_calls += 1
        return [{"name": "qwen3.5-instruct"}]

    def get_default_model(self):
        return "qwen3.5-instruct"

    def estimate_model_memory(self, name, **options):
        self.estimate = {"name": name, **options}
        return {"model": name, "ram_mb": 4096, "vram_mb": 2048}

    def load_model(self, name, **options):
        self.load_calls += 1
        raise AssertionError("An estimate must never load or wake a model")


def test_model_load_estimate_uses_default_model_when_name_is_omitted(capsys):
    manager = ModelEstimateManager()
    args = create_parser().parse_args(["model", "load", "--estimate", "--json"])

    assert handle_load(args, manager) == 0
    assert manager.estimate == {"name": "qwen3.5-instruct"}
    assert manager.load_calls == 0
    assert json.loads(capsys.readouterr().out)["model"] == "qwen3.5-instruct"


def test_model_load_estimate_rejects_force_without_loading(capsys):
    manager = ModelEstimateManager()
    args = create_parser().parse_args([
        "model", "load", "qwen3.5", "--estimate", "--force",
    ])

    assert handle_load(args, manager) == 1
    assert manager.estimate is None
    assert manager.load_calls == 0
    assert manager.list_models_calls == 0
    assert "--force cannot be combined with --estimate" in capsys.readouterr().err



def test_ambiguous_model_prefix_does_not_prompt_for_non_tty(monkeypatch):
    monkeypatch.setattr(
        "vramd.cli.model.sys.stdin",
        SimpleNamespace(isatty=lambda: False),
    )
    monkeypatch.setattr(
        "builtins.input",
        lambda prompt: pytest.fail("Non-interactive mode must not prompt"),
    )

    selected = _select_model_match(
        "qwen",
        ModelSelectionManager(["qwen2.5-coder", "qwen3.5-instruct"]),
        SimpleNamespace(json=False),
    )

    # Leave the ambiguous input intact so the manager can report its normal
    # non-interactive model-resolution error.
    assert selected == "qwen"


@pytest.mark.parametrize(
    "command",
    [
        ["model", "load", "qwen", "--context", "511"],
        ["model", "load", "qwen", "--parallel", "0"],
        ["model", "load", "qwen", "--threads", "0"],
        ["resource", "estimate", "qwen", "--context", "511"],
        ["resource", "estimate", "qwen", "--parallel", "0"],
        ["resource", "estimate", "qwen", "--threads", "0"],
    ],
)
def test_model_and_resource_commands_reject_invalid_worker_counts(command):
    with pytest.raises(SystemExit):
        create_parser().parse_args(command)


def test_model_and_resource_commands_accept_minimum_worker_counts():
    parser = create_parser()
    model_args = parser.parse_args([
        "model", "load", "qwen", "--context", "512", "--parallel", "1", "--threads", "1"
    ])
    estimate_args = parser.parse_args([
        "resource", "estimate", "qwen", "--context", "512", "--parallel", "1", "--threads", "1"
    ])

    assert (
        model_args.context_size,
        model_args.parallel_requests,
        model_args.threads,
    ) == (512, 1, 1)
    assert (
        estimate_args.context_size,
        estimate_args.parallel_requests,
        estimate_args.threads,
    ) == (512, 1, 1)


def test_model_load_reports_safe_unload_when_sleep_cannot_be_retained(capsys):
    manager = ModelLoadManager()
    manager.sleep_result = False
    args = create_parser().parse_args(["model", "load", "qwen", "--json"])

    assert handle_load(args, manager) == 1
    assert manager.sleep_calls == ["qwen"]
    result = json.loads(capsys.readouterr().out)
    assert result["state"] == "unloaded"
    assert result["retained"] is False
    assert "unloaded for safety" in result["message"]
