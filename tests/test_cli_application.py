import json

import vramd

from vramd.cli.main import create_parser


def test_version_command_emits_plain_version_by_default(monkeypatch, capsys):
    monkeypatch.setattr(vramd, "__version__", "9.8.7")
    parser = create_parser()
    args = parser.parse_args(["version"])

    assert args.requires_manager is False
    assert args.handler(args) == 0
    assert capsys.readouterr().out == "9.8.7\n"


def test_version_command_emits_clean_json_when_requested(monkeypatch, capsys):
    monkeypatch.setattr(vramd, "__version__", "9.8.7")
    parser = create_parser()
    args = parser.parse_args(["version", "--json"])

    assert args.json is True
    assert args.handler(args) == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out) == {"version": "9.8.7"}
    assert captured.err == ""



def _leaf_parsers(parser):
    import argparse

    children = [
        child
        for action in parser._actions
        if isinstance(action, argparse._SubParsersAction)
        for child in action.choices.values()
    ]
    if not children:
        yield parser
        return
    for child in children:
        yield from _leaf_parsers(child)


def test_every_leaf_command_has_consistent_terminal_options():
    parser = create_parser()

    for leaf in _leaf_parsers(parser):
        options = leaf._option_string_actions
        assert "--debug" in options, leaf.prog
        assert "--no-debug" in options, leaf.prog
        assert "--no-color" in options, leaf.prog
        assert "--quiet" in options, leaf.prog


def test_model_load_help_documents_estimate_and_worker_options(capsys):
    from vramd.cli.main import main

    assert main(["model", "load", "--help"]) == 0
    output = capsys.readouterr().out

    for option in ("--estimate", "--gpu", "--context", "--parallel", "--threads"):
        assert option in output
    assert "without loading or waking" in output


def test_model_register_help_explains_registration_and_projector(capsys):
    from vramd.cli.main import main

    assert main(["model", "register", "--help"]) == 0
    output = capsys.readouterr().out
    normalized_output = " ".join(output.split())

    assert "GGUF_PATH" in normalized_output
    assert "does not load model weights" in normalized_output
    assert "--mmproj GGUF_PATH" in normalized_output
    assert "use 'vramd model load' before inference" in normalized_output


def test_resource_estimate_and_queue_cancel_help_identify_arguments(capsys):
    from vramd.cli.main import main

    assert main(["resource", "estimate", "--help"]) == 0
    estimate_help = capsys.readouterr().out
    assert "MODEL" in estimate_help
    assert "Name of a registered model to estimate" in estimate_help

    assert main(["queue", "cancel", "--help"]) == 0
    cancel_help = capsys.readouterr().out
    assert "REQUEST_ID" in cancel_help
    assert "vramd queue list" in cancel_help


def test_run_help_explains_required_quoted_prompt(capsys):
    from vramd.cli.main import main

    assert main(["run", "--help"]) == 0
    output = capsys.readouterr().out

    assert "PROMPT" in output
    assert "positional and required" in output
    assert "Quote it when it contains spaces" in output


def test_model_management_help_identifies_model_arguments_and_unload_scope(capsys):
    from vramd.cli.main import main

    expected = {
        "info": "Registered model name to display",
        "inspect": "Registered model name to inspect",
        "default": "Registered model name; omit to show the current default",
        "unload": "use 'all' to release every model resource",
        "unregister": "Registered model name to remove from the registry",
    }
    for command, phrase in expected.items():
        assert main(["model", command, "--help"]) == 0
        output = " ".join(capsys.readouterr().out.split())
        assert "MODEL" in output
        assert phrase in output
