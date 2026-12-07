from argparse import Namespace
from types import SimpleNamespace

from vramd.cli.model import handle_list


class ModelListManager:
    config = SimpleNamespace(debug=False)

    def list_models(self):
        return [
            {
                "name": "qwen2.5-coder-3b-instruct-q4_k_m",
                "path": "/models/qwen.gguf",
                "mmproj_path": None,
                "chat_capabilities": {"tools": False},
                "size_bytes": 2104932800,
                "size_mb": 2007.42,
                "state": "sleeping",
                "active": False,
                "worker_retained": True,
                "worker_running": True,
                "worker_tracked": True,
                "worker_pid": 1234,
                "worker_quarantined": False,
                "cached": False,
                "cache_size_bytes": None,
                "cache_warmed": False,
                "gpu_layers": 10,
                "gpu_policy": "auto",
                "is_default": True,
            }
        ]


def test_model_list_shows_compact_human_summary(capsys):
    args = Namespace(json=False, debug=False)

    assert handle_list(args, ModelListManager()) == 0
    output = capsys.readouterr().out

    assert "Name" in output
    assert "Size Mb" in output
    assert "State" in output
    assert "Is Default" in output
    assert "qwen2.5-coder-3b-instruct-q4_k_m" in output
    assert "2007.42" in output
    assert "sleeping" in output
    assert "Path" not in output
    assert "Worker Pid" not in output


def test_model_list_json_keeps_full_registry_metadata(capsys):
    import json

    args = Namespace(json=True, debug=False)

    assert handle_list(args, ModelListManager()) == 0
    data = json.loads(capsys.readouterr().out)

    assert data[0]["path"] == "/models/qwen.gguf"
    assert data[0]["worker_pid"] == 1234
    assert data[0]["is_default"] is True
