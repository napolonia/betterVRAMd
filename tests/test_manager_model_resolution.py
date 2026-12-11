from types import SimpleNamespace

import pytest

from vramd.core.manager import VRAMdManager


def make_manager(names):
    manager = VRAMdManager.__new__(VRAMdManager)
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


def test_projector_file_browser_lists_only_matching_projectors_in_model_folder(tmp_path):
    model_path = tmp_path / "model.gguf"
    projector_path = tmp_path / "mmproj-model-BF16.gguf"
    unrelated_path = tmp_path / "mmproj-another-model-BF16.gguf"
    model_path.write_bytes(b"model")
    projector_path.write_bytes(b"projector")
    unrelated_path.write_bytes(b"unrelated")
    (tmp_path / "notes.txt").write_text("not a model")

    model = SimpleNamespace(path=model_path, mmproj_path=None)
    manager = VRAMdManager.__new__(VRAMdManager)
    manager.model_registry = SimpleNamespace(
        get=lambda name: model,
        _projector_candidates=lambda path: [projector_path.resolve()],
    )

    result = manager.browse_projector_files("demo")

    assert result["current"] == str(tmp_path.resolve())
    assert result["files"] == [
        {"name": projector_path.name, "path": str(projector_path.resolve())}
    ]
    assert result["selected"] is None
    assert "directories" not in result


def test_projector_file_browser_rejects_navigation_outside_model_folder(tmp_path):
    model_path = tmp_path / "model.gguf"
    model_path.write_bytes(b"model")
    outside = tmp_path.parent

    manager = VRAMdManager.__new__(VRAMdManager)
    manager.model_registry = SimpleNamespace(
        get=lambda name: SimpleNamespace(path=model_path, mmproj_path=None),
        _projector_candidates=lambda path: [],
    )

    with pytest.raises(ValueError, match="limited to the model's own directory"):
        manager.browse_projector_files("demo", outside)
