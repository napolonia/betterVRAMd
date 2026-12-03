"""CLI parser coverage for explicit model loading and default selection."""

from vramd.cli.main import create_parser


def test_chat_and_run_accept_omitted_model():
    parser = create_parser()

    chat = parser.parse_args(["chat"])
    run = parser.parse_args(["run", "hello"])

    assert chat.model is None
    assert run.model is None


def test_model_load_and_default_commands_parse():
    parser = create_parser()

    load = parser.parse_args(["model", "load", "example"])
    load_default = parser.parse_args(["model", "load"])
    show_default = parser.parse_args(["model", "default"])
    set_default = parser.parse_args(["model", "default", "example"])

    assert load.model_command == "load"
    assert load.name == "example"
    assert load_default.name is None
    assert show_default.model_command == "default"
    assert show_default.name is None
    assert set_default.name == "example"
