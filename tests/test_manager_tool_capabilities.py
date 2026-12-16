"""Tests for runtime-only model Tool-call capability reporting."""

from types import SimpleNamespace

from vramd.core.config import VRAMdConfig
from vramd.core.manager import VRAMdManager


def make_manager(tmp_path):
    config = VRAMdConfig(
        gpu_enabled=False,
        model_directory=tmp_path / "models",
        registry_file=tmp_path / "registry.json",
        cache_directory=tmp_path / "cache",
        log_directory=tmp_path / "logs",
    )
    manager = VRAMdManager(config)
    config.model_directory.mkdir(parents=True)
    model_path = config.model_directory / "demo.gguf"
    model_path.write_bytes(b"GGUF")
    manager.model_registry.register(model_path)
    manager.model_registry.set_default("demo")
    return manager


def test_model_list_reports_runtime_tool_call_capabilities_without_persisting(tmp_path):
    manager = make_manager(tmp_path)
    manager._refresh_tool_capabilities("demo", SimpleNamespace(
        get_tool_capabilities=lambda: {
            "supports_tools": True,
            "supports_tool_calls": True,
            "supports_parallel_tool_calls": False,
            "chat_template_available": True,
            "chat_template_tool_use_available": True,
            "tool_call_protocol": None,
        }
    ))

    model = manager.list_models()[0]
    assert model["tool_calling_status"] == "supported"
    assert model["tool_capabilities"] == {
        "supports_tools": True,
        "supports_tool_calls": True,
        "supports_parallel_tool_calls": False,
        "chat_template_available": True,
        "chat_template_tool_use_available": True,
        "tool_call_protocol": None,
    }
    assert not hasattr(manager.model_registry.get("demo"), "tool_capabilities")


def test_model_list_distinguishes_unsupported_and_unknown_tool_calling(tmp_path):
    manager = make_manager(tmp_path)
    manager._refresh_tool_capabilities("demo", SimpleNamespace(
        get_tool_capabilities=lambda: {
            "supports_tools": True,
            "supports_tool_calls": False,
            "supports_parallel_tool_calls": None,
            "chat_template_available": True,
            "chat_template_tool_use_available": False,
            "tool_call_protocol": None,
        }
    ))
    model = manager.list_models()[0]
    assert model["tool_calling_status"] == "unsupported"

    manager._refresh_tool_capabilities("demo", SimpleNamespace(
        get_tool_capabilities=lambda: None
    ))
    model = manager.list_models()[0]
    assert model["tool_calling_status"] == "unknown"
    assert model["tool_capabilities"]["supports_tool_calls"] is None


def test_model_list_marks_parser_only_tool_support_as_limited(tmp_path):
    manager = make_manager(tmp_path)
    manager._refresh_tool_capabilities("demo", SimpleNamespace(
        get_tool_capabilities=lambda: {
            "supports_tools": False,
            "supports_tool_calls": True,
            "supports_parallel_tool_calls": False,
            "chat_template_available": True,
            "chat_template_tool_use_available": False,
            "tool_call_protocol": None,
        }
    ))
    model = manager.list_models()[0]
    assert model["tool_calling_status"] == "limited"


def test_model_list_exposes_the_selected_model_family_adapter(tmp_path):
    manager = make_manager(tmp_path)
    manager._refresh_tool_capabilities("demo", SimpleNamespace(
        get_tool_capabilities=lambda: {
            "supports_tools": True,
            "supports_tool_calls": True,
            "supports_parallel_tool_calls": False,
            "chat_template_available": True,
            "chat_template_tool_use_available": False,
            "tool_call_protocol": "qwen2_5_coder",
        }
    ))

    model = manager.list_models()[0]

    assert model["tool_capabilities"]["tool_call_protocol"] == "qwen2_5_coder"
    assert model["tool_calling_status"] == "adapter_available"


def test_model_list_keeps_tool_calling_unknown_without_a_probe(tmp_path):
    manager = make_manager(tmp_path)
    model = manager.list_models()[0]
    assert model["tool_calling_status"] == "unknown"
    assert model["tool_capabilities"] is None


def test_model_list_reports_verified_tool_calls_after_a_real_structured_result(tmp_path):
    manager = make_manager(tmp_path)
    manager._refresh_tool_capabilities("demo", SimpleNamespace(
        get_tool_capabilities=lambda: {
            "supports_tools": None,
            "supports_tool_calls": None,
            "supports_parallel_tool_calls": None,
            "chat_template_available": None,
            "chat_template_tool_use_available": None,
            "tool_call_protocol": None,
        }
    ))
    manager._tool_call_observed_models.add("demo")

    model = manager.list_models()[0]
    assert model["tool_calling_status"] == "verified"
    assert model["tool_calling_observed"] is True
    assert model["tool_capabilities"]["supports_tool_calls"] is None
