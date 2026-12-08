from argparse import Namespace
from types import SimpleNamespace
import json

from vramd.cli.cache import handle_clear, handle_status
from vramd.cli.main import create_parser


class CacheManager:
    config = SimpleNamespace(debug=False)

    def get_cache_status(self):
        return {"cached_models": 2, "used_mb": 512}

    def clear_cache(self):
        return None


def test_cache_status_uses_shared_ascii_output(capsys):
    args = Namespace(json=False, debug=False)

    assert handle_status(args, CacheManager()) == 0
    output = capsys.readouterr().out

    assert "betterVRAMd cache" in output
    assert "Cached Models : 2" in output
    assert "Used Mb       : 512" in output


def test_cache_status_supports_json_output(capsys):
    parser = create_parser()
    args = parser.parse_args(["cache", "status", "--json"])

    assert handle_status(args, CacheManager()) == 0
    output = capsys.readouterr().out

    assert json.loads(output) == {"cached_models": 2, "used_mb": 512}



def test_cache_clear_reports_success_and_remaining_cache_status(capsys):
    parser = create_parser()
    args = parser.parse_args(["cache", "clear", "--json"])

    assert handle_clear(args, CacheManager()) == 0
    assert json.loads(capsys.readouterr().out) == {
        "cleared": True,
        "cache": {"cached_models": 2, "used_mb": 512},
    }


def test_cache_clear_calls_manager_and_reports_plain_result(capsys):
    class ClearingManager(CacheManager):
        def __init__(self):
            self.cleared = False

        def clear_cache(self):
            self.cleared = True

    manager = ClearingManager()
    args = create_parser().parse_args(["cache", "clear"])

    assert handle_clear(args, manager) == 0
    output = capsys.readouterr().out
    assert manager.cleared is True
    assert "Cleared" in output
    assert "Cached Models" in output
