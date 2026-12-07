import json
from argparse import Namespace
from types import SimpleNamespace

from vramd.cli.model import handle_unload


class UnloadManager:
    config = SimpleNamespace(debug=False)

    def __init__(self):
        self.unload_calls = []

    def unload_model(self, name=None):
        self.unload_calls.append(name)
        return None


def test_model_unload_all_releases_all_resources(capsys):
    manager = UnloadManager()
    args = Namespace(name="all", json=True, debug=False)

    assert handle_unload(args, manager) == 0

    assert manager.unload_calls == [None]
    result = json.loads(capsys.readouterr().out)
    assert result == {"scope": "all", "resources_released": True}
