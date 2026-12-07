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


def test_model_register_accepts_explicit_mmproj():
    parser = create_parser()

    register = parser.parse_args([
        "model", "register", "/models/example.gguf",
        "--mmproj", "/models/mmproj-example.gguf",
    ])

    assert register.model_command == "register"
    assert register.path == "/models/example.gguf"
    assert register.mmproj_path == "/models/mmproj-example.gguf"


def test_leaf_commands_accept_json_and_no_color_options():
    parser = create_parser()

    status = parser.parse_args(["status", "--json"])
    chat = parser.parse_args(["chat", "--no-color"])
    models = parser.parse_args(["model", "list", "--json"])
    resources = parser.parse_args(["resource", "status", "--json"])
    config_validate = parser.parse_args(["config", "validate", "--json"])

    assert status.json is True
    assert status.no_color is False
    # Streaming run/chat commands intentionally expose plain text channels,
    # not a misleading JSON flag for incremental output.
    assert not hasattr(chat, "json")
    assert chat.no_color is True
    assert models.json is True
    assert resources.json is True
    assert config_validate.json is True
