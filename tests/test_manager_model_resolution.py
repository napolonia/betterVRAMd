from pathlib import Path
from types import SimpleNamespace

import pytest

from vramd.core.manager import VRAMDManager


def make_manager(names):
    manager = VRAMDManager.__new__(VRAMDManager)
    manager.model_registry = SimpleNamespace(
        models={name: SimpleNamespace(name=name) for name in names}
    )
    return manager


def test_resolve_model_accepts_unique_case_insensitive_prefix():
    manager = make_manager(["Qwen3.5-4B-Instruct", "Llama-3.1-8B"])

    assert manager._resolve_model("qwen") == "Qwen3.5-4B-Instruct"


def test_resolve_model_prefers_exact_name_over_prefix_matches():
    manager = make_manager(["qwen", "qwen2.5-coder"])

    assert manager._resolve_model("qwen") == "qwen"


def test_resolve_model_reports_ambiguous_prefix_with_matching_names():
    manager = make_manager(["qwen2.5-coder", "qwen3.5-instruct", "llama"])

    with pytest.raises(ValueError) as error:
        manager._resolve_model("qwen")

    message = str(error.value)
    assert "ambiguous" in message
    assert "qwen2.5-coder" in message
    assert "qwen3.5-instruct" in message
    assert "model list" in message


def test_resolve_model_missing_name_lists_registered_models():
    manager = make_manager(["qwen2.5-coder", "llama"])

    with pytest.raises(FileNotFoundError) as error:
        manager._resolve_model("mistral")

    message = str(error.value)
    assert "Model name or GGUF file not found: mistral" in message
    assert "qwen2.5-coder" in message
    assert "llama" in message
    assert "model list" in message


def test_resolve_model_missing_name_explains_empty_registry():
    manager = make_manager([])

    with pytest.raises(FileNotFoundError, match="No models are registered"):
        manager._resolve_model("qwen")
