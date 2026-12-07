from argparse import Namespace
from types import SimpleNamespace
import json

from vramd.cli.cache import handle_status
from vramd.cli.main import create_parser


class CacheManager:
    config = SimpleNamespace(debug=False)

    def get_cache_status(self):
        return {"cached_models": 2, "used_mb": 512}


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
