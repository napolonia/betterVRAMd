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
