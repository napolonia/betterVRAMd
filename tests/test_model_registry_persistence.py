"""Persistence tests for model registration metadata."""

from pathlib import Path

import pytest

from vramd.models.registry import ModelRegistry


def test_registry_restores_registration_without_loading_model(tmp_path: Path):
    model_path = tmp_path / "example.gguf"
    model_path.write_bytes(b"placeholder model bytes")
    manifest = tmp_path / "state" / "models.json"

    first = ModelRegistry(tmp_path, manifest)
    registered = first.register(model_path)

    restored = ModelRegistry(tmp_path, manifest)

    assert list(restored.models) == ["example"]
    assert restored.get("example").path == model_path.resolve()
    assert restored.get("example").size_bytes == len(b"placeholder model bytes")
    assert restored.get("example").registered_at == registered.registered_at
    assert not list((tmp_path / "state").glob("*.tmp"))
    assert first.default_model == "example"
    assert restored.default_model == "example"


def test_unregister_is_persisted(tmp_path: Path):
    model_path = tmp_path / "example.gguf"
    model_path.write_bytes(b"placeholder")
    manifest = tmp_path / "models.json"

    registry = ModelRegistry(tmp_path, manifest)
    registry.register(model_path)
    registry.unregister("example")

    restored = ModelRegistry(tmp_path, manifest)
    assert restored.models == {}
    assert restored.default_model is None


def test_missing_model_file_does_not_erase_saved_registration(tmp_path: Path):
    model_path = tmp_path / "example.gguf"
    model_path.write_bytes(b"placeholder")
    manifest = tmp_path / "models.json"

    ModelRegistry(tmp_path, manifest).register(model_path)
    model_path.unlink()

    restored = ModelRegistry(tmp_path, manifest)
    assert restored.get("example").path == model_path.resolve()



def test_register_rolls_back_when_manifest_save_fails(tmp_path: Path, monkeypatch):
    model_path = tmp_path / "example.gguf"
    model_path.write_bytes(b"placeholder")
    registry = ModelRegistry(tmp_path, tmp_path / "models.json")

    def fail_save():
        raise RuntimeError("manifest write failed")

    monkeypatch.setattr(registry, "_save", fail_save)

    import pytest

    with pytest.raises(RuntimeError, match="manifest write failed"):
        registry.register(model_path)

    assert registry.models == {}
    assert registry.default_model is None


def test_unregister_restores_registration_when_manifest_save_fails(
    tmp_path: Path, monkeypatch
):
    model_path = tmp_path / "example.gguf"
    model_path.write_bytes(b"placeholder")
    registry = ModelRegistry(tmp_path, tmp_path / "models.json")
    registered = registry.register(model_path)

    def fail_save():
        raise RuntimeError("manifest write failed")

    monkeypatch.setattr(registry, "_save", fail_save)

    import pytest

    with pytest.raises(RuntimeError, match="manifest write failed"):
        registry.unregister("example")

    assert registry.get("example") == registered
    assert registry.default_model == "example"


def test_default_model_selection_persists(tmp_path: Path):
    first_path = tmp_path / "first.gguf"
    second_path = tmp_path / "second.gguf"
    first_path.write_bytes(b"first")
    second_path.write_bytes(b"second")
    manifest = tmp_path / "models.json"

    registry = ModelRegistry(tmp_path, manifest)
    registry.register(first_path)
    registry.register(second_path)
    registry.set_default("second")

    restored = ModelRegistry(tmp_path, manifest)
    assert restored.default_model == "second"


def test_unregistering_default_clears_selection(tmp_path: Path):
    first_path = tmp_path / "first.gguf"
    second_path = tmp_path / "second.gguf"
    first_path.write_bytes(b"first")
    second_path.write_bytes(b"second")
    manifest = tmp_path / "models.json"
    registry = ModelRegistry(tmp_path, manifest)
    registry.register(first_path)
    registry.register(second_path)

    registry.unregister("first")

    assert registry.default_model is None
    assert ModelRegistry(tmp_path, manifest).default_model is None


def test_set_default_requires_registered_model(tmp_path: Path):
    import pytest

    registry = ModelRegistry(tmp_path, tmp_path / "models.json")
    with pytest.raises(KeyError, match="Unknown model"):
        registry.set_default("missing")


def test_set_default_rolls_back_when_manifest_save_fails(
    tmp_path: Path, monkeypatch
):
    first_path = tmp_path / "first.gguf"
    second_path = tmp_path / "second.gguf"
    first_path.write_bytes(b"first")
    second_path.write_bytes(b"second")
    registry = ModelRegistry(tmp_path, tmp_path / "models.json")
    registry.register(first_path)
    registry.register(second_path)

    def fail_save():
        raise RuntimeError("manifest write failed")

    monkeypatch.setattr(registry, "_save", fail_save)

    import pytest

    with pytest.raises(RuntimeError, match="manifest write failed"):
        registry.set_default("second")

    assert registry.default_model == "first"


def test_legacy_manifest_without_default_uses_first_registration(tmp_path: Path):
    import json

    manifest = tmp_path / "models.json"
    manifest.write_text(json.dumps({
        "version": 1,
        "models": [
            {
                "name": "first",
                "path": str(tmp_path / "first.gguf"),
                "size_bytes": 1,
                "format": "gguf",
                "registered_at": 1.0,
                "mmproj_path": None,
            },
            {
                "name": "second",
                "path": str(tmp_path / "second.gguf"),
                "size_bytes": 2,
                "format": "gguf",
                "registered_at": 2.0,
                "mmproj_path": None,
            },
        ],
    }))

    registry = ModelRegistry(tmp_path, manifest)

    assert registry.default_model == "first"


def test_explicit_projector_registration_persists_and_restores(tmp_path: Path):
    model_path = tmp_path / "example-q4.gguf"
    projector_path = tmp_path / "qwen3-projector-bf16.gguf"
    manifest = tmp_path / "models.json"
    model_path.write_bytes(b"model")
    projector_path.write_bytes(b"projector")

    registered = ModelRegistry(tmp_path, manifest).register(
        model_path, mmproj_path=projector_path
    )
    restored = ModelRegistry(tmp_path, manifest).get("example-q4")

    assert registered.mmproj_path == projector_path.resolve()
    assert restored.mmproj_path == projector_path.resolve()


def test_explicit_projector_registration_rejects_missing_file(tmp_path: Path):
    import pytest

    model_path = tmp_path / "example.gguf"
    model_path.write_bytes(b"model")
    registry = ModelRegistry(tmp_path, tmp_path / "models.json")

    with pytest.raises(FileNotFoundError, match="projector file not found"):
        registry.register(model_path, mmproj_path=tmp_path / "mmproj-missing.gguf")

    assert registry.models == {}


def test_explicit_projector_registration_rejects_same_file(tmp_path: Path):
    import pytest

    model_path = tmp_path / "example.gguf"
    model_path.write_bytes(b"model")
    registry = ModelRegistry(tmp_path, tmp_path / "models.json")

    with pytest.raises(ValueError, match="must be different files"):
        registry.register(model_path, mmproj_path=model_path)

    assert registry.models == {}



def test_explicit_projector_registration_rejects_file_outside_model_directory(tmp_path: Path):
    model_directory = tmp_path / "models"
    projector_directory = tmp_path / "projectors"
    model_directory.mkdir()
    projector_directory.mkdir()
    model_path = model_directory / "example.gguf"
    projector_path = projector_directory / "mmproj-example.gguf"
    model_path.write_bytes(b"model")
    projector_path.write_bytes(b"projector")
    registry = ModelRegistry(model_directory, tmp_path / "models.json")

    with pytest.raises(ValueError, match="must be in the same directory"):
        registry.register(model_path, mmproj_path=projector_path)

    assert registry.models == {}

def test_explicit_projector_registration_rejects_non_gguf(tmp_path: Path):
    import pytest

    model_path = tmp_path / "example.gguf"
    projector_path = tmp_path / "mmproj-example.bin"
    model_path.write_bytes(b"model")
    projector_path.write_bytes(b"projector")
    registry = ModelRegistry(tmp_path, tmp_path / "models.json")

    with pytest.raises(ValueError, match="must be a GGUF"):
        registry.register(model_path, mmproj_path=projector_path)

    assert registry.models == {}


def test_auto_projector_discovery_rejects_ambiguous_candidates(tmp_path: Path):
    import pytest

    model_path = tmp_path / "example.gguf"
    model_path.write_bytes(b"model")
    (tmp_path / "mmproj-example-a.gguf").write_bytes(b"projector a")
    (tmp_path / "mmproj-example-b.gguf").write_bytes(b"projector b")

    registry = ModelRegistry(tmp_path, tmp_path / "models.json")
    with pytest.raises(ValueError, match="Multiple matching multimodal projectors"):
        registry.register(model_path)

    assert registry.models == {}


def test_auto_projector_discovery_requires_model_stem_boundary(tmp_path: Path):
    model_path = tmp_path / "example-q4.gguf"
    model_path.write_bytes(b"model")
    near_match = tmp_path / "mmproj-example-q4ish-BF16.gguf"
    near_match.write_bytes(b"unrelated projector")

    registered = ModelRegistry(tmp_path, tmp_path / "models.json").register(
        model_path
    )

    assert registered.mmproj_path is None


def test_projector_association_can_be_updated_and_cleared(tmp_path: Path):
    model_path = tmp_path / "example.gguf"
    first_projector = tmp_path / "projector-a.gguf"
    second_projector = tmp_path / "projector-b.gguf"
    manifest = tmp_path / "models.json"
    model_path.write_bytes(b"model")
    first_projector.write_bytes(b"first")
    second_projector.write_bytes(b"second")

    registry = ModelRegistry(tmp_path, manifest)
    registry.register(model_path)
    updated = registry.set_projector("example", first_projector)
    assert updated.mmproj_path == first_projector.resolve()
    assert ModelRegistry(tmp_path, manifest).get("example").mmproj_path == first_projector.resolve()

    replaced = registry.set_projector("example", second_projector)
    assert replaced.mmproj_path == second_projector.resolve()
    assert ModelRegistry(tmp_path, manifest).get("example").mmproj_path == second_projector.resolve()

    cleared = registry.set_projector("example", None)
    assert cleared.mmproj_path is None
    assert ModelRegistry(tmp_path, manifest).get("example").mmproj_path is None



def test_projector_association_rejects_file_outside_model_directory(tmp_path: Path):
    model_directory = tmp_path / "models"
    projector_directory = tmp_path / "projectors"
    model_directory.mkdir()
    projector_directory.mkdir()
    model_path = model_directory / "example.gguf"
    projector_path = projector_directory / "projector.gguf"
    model_path.write_bytes(b"model")
    projector_path.write_bytes(b"projector")
    registry = ModelRegistry(model_directory, tmp_path / "models.json")
    registry.register(model_path)

    with pytest.raises(ValueError, match="must be in the same directory"):
        registry.set_projector("example", projector_path)

    assert registry.get("example").mmproj_path is None


def test_projector_association_rolls_back_when_manifest_save_fails(
    tmp_path: Path, monkeypatch
):
    model_path = tmp_path / "example.gguf"
    projector_path = tmp_path / "projector.gguf"
    model_path.write_bytes(b"model")
    projector_path.write_bytes(b"projector")
    registry = ModelRegistry(tmp_path, tmp_path / "models.json")
    registered = registry.register(model_path)

    def fail_save():
        raise RuntimeError("manifest write failed")

    monkeypatch.setattr(registry, "_save", fail_save)
    import pytest
    with pytest.raises(RuntimeError, match="manifest write failed"):
        registry.set_projector("example", projector_path)

    assert registry.get("example") == registered
    assert registry.get("example").mmproj_path is None


def test_projector_association_rejects_missing_or_invalid_files(tmp_path: Path):
    import pytest
    model_path = tmp_path / "example.gguf"
    invalid_path = tmp_path / "projector.bin"
    model_path.write_bytes(b"model")
    invalid_path.write_bytes(b"not gguf")
    registry = ModelRegistry(tmp_path, tmp_path / "models.json")
    registry.register(model_path)

    with pytest.raises(FileNotFoundError, match="projector file not found"):
        registry.set_projector("example", tmp_path / "missing.gguf")
    with pytest.raises(ValueError, match="must be a GGUF"):
        registry.set_projector("example", invalid_path)
    with pytest.raises(ValueError, match="must be different files"):
        registry.set_projector("example", model_path)
    assert registry.get("example").mmproj_path is None



def test_chat_capabilities_persist_and_restore(tmp_path: Path):
    model_path = tmp_path / "reasoning.gguf"
    model_path.write_bytes(b"placeholder")
    manifest = tmp_path / "models.json"
    registry = ModelRegistry(tmp_path, manifest)
    registry.register(model_path)

    capabilities = {
        "supports_reasoning_channel": True,
        "supports_thinking_toggle": True,
        "supports_reasoning_budget": True,
    }
    registry.set_chat_capabilities("reasoning", capabilities)

    restored = ModelRegistry(tmp_path, manifest)
    assert restored.get("reasoning").chat_capabilities == capabilities
    assert restored.list_models()[0]["chat_capabilities"] == capabilities


def test_legacy_two_field_chat_capabilities_default_budget_to_false(tmp_path: Path):
    import json

    model_path = tmp_path / "legacy.gguf"
    model_path.write_bytes(b"placeholder")
    manifest = tmp_path / "models.json"
    registry = ModelRegistry(tmp_path, manifest)
    registry.register(model_path)

    payload = json.loads(manifest.read_text(encoding="utf-8"))
    payload["models"][0]["chat_capabilities"] = {
        "supports_reasoning_channel": True,
        "supports_thinking_toggle": True,
    }
    manifest.write_text(json.dumps(payload), encoding="utf-8")

    restored = ModelRegistry(tmp_path, manifest)
    assert restored.get("legacy").chat_capabilities == {
        "supports_reasoning_channel": True,
        "supports_thinking_toggle": True,
        "supports_reasoning_budget": False,
    }


def test_chat_capabilities_reject_budget_without_reasoning_channel(tmp_path: Path):
    model_path = tmp_path / "plain.gguf"
    model_path.write_bytes(b"placeholder")
    registry = ModelRegistry(tmp_path, tmp_path / "models.json")
    registry.register(model_path)

    with pytest.raises(ValueError, match="reasoning budget requires a reasoning channel"):
        registry.set_chat_capabilities("plain", {
            "supports_reasoning_channel": False,
            "supports_thinking_toggle": False,
            "supports_reasoning_budget": True,
        })


def test_chat_capability_update_rolls_back_when_manifest_save_fails(
    tmp_path: Path, monkeypatch
):
    model_path = tmp_path / "reasoning.gguf"
    model_path.write_bytes(b"placeholder")
    registry = ModelRegistry(tmp_path, tmp_path / "models.json")
    registry.register(model_path)
    previous = {
        "supports_reasoning_channel": False,
        "supports_thinking_toggle": False,
        "supports_reasoning_budget": False,
    }
    registry.set_chat_capabilities("reasoning", previous)

    def fail_save():
        raise RuntimeError("manifest write failed")

    monkeypatch.setattr(registry, "_save", fail_save)
    updated = {
        "supports_reasoning_channel": True,
        "supports_thinking_toggle": True,
        "supports_reasoning_budget": True,
    }
    import pytest
    with pytest.raises(RuntimeError, match="manifest write failed"):
        registry.set_chat_capabilities("reasoning", updated)

    assert registry.get("reasoning").chat_capabilities == previous


def test_chat_capability_update_rejects_non_boolean_or_unknown_fields(tmp_path: Path):
    import pytest

    model_path = tmp_path / "reasoning.gguf"
    model_path.write_bytes(b"placeholder")
    registry = ModelRegistry(tmp_path, tmp_path / "models.json")
    registry.register(model_path)

    with pytest.raises(ValueError, match="three boolean capability fields"):
        registry.set_chat_capabilities("reasoning", {
            "supports_reasoning_channel": True,
            "supports_thinking_toggle": 1,
            "supports_reasoning_budget": False,
        })



def test_chat_capabilities_reject_toggle_without_reasoning_channel(tmp_path: Path):
    import pytest

    model_path = tmp_path / "reasoning.gguf"
    model_path.write_bytes(b"placeholder")
    registry = ModelRegistry(tmp_path, tmp_path / "models.json")
    registry.register(model_path)

    with pytest.raises(ValueError, match="requires a reasoning channel"):
        registry.set_chat_capabilities("reasoning", {
            "supports_reasoning_channel": False,
            "supports_thinking_toggle": True,
            "supports_reasoning_budget": True,
        })


def test_discover_accepts_an_explicit_directory_without_registering_models(tmp_path):
    from vramd.models.registry import ModelRegistry

    directory = tmp_path / "alternate-models"
    directory.mkdir()
    model = directory / "candidate.gguf"
    model.write_bytes(b"gguf")
    (directory / "mmproj-candidate.gguf").write_bytes(b"projector")
    (directory / "mmproj-unrelated.gguf").write_bytes(b"projector")

    registry = ModelRegistry(tmp_path / "default", tmp_path / "registry.json")
    discovered = registry.discover(directory=directory)

    assert discovered == [model.resolve()]
    assert registry.models == {}


def test_discover_rejects_missing_or_non_directory_paths(tmp_path):
    from vramd.models.registry import ModelRegistry

    registry = ModelRegistry(tmp_path / "default", tmp_path / "registry.json")
    with pytest.raises(FileNotFoundError):
        registry.discover(directory=tmp_path / "missing")
    file_path = tmp_path / "not-a-directory.gguf"
    file_path.write_text("not a directory", encoding="utf-8")
    with pytest.raises(ValueError, match="not a directory"):
        registry.discover(directory=file_path)


def test_discover_returns_empty_when_default_directory_is_missing(tmp_path: Path):
    registry = ModelRegistry(tmp_path / "not-created", tmp_path / "registry.json")

    assert registry.discover() == []


def test_discover_finds_nested_models_and_excludes_nested_projectors(tmp_path: Path):
    root = tmp_path / "workspace"
    nested = root / "huggingface-repo" / "model-folder"
    nested.mkdir(parents=True)
    model = nested / "actual-model.gguf"
    model.write_bytes(b"model")
    (nested / "mmproj-actual-model-BF16.gguf").write_bytes(b"projector")
    (root / "top-level.gguf").write_bytes(b"top")

    registry = ModelRegistry(tmp_path / "default", tmp_path / "registry.json")

    assert registry.discover(directory=root) == [
        model.resolve(),
        (root / "top-level.gguf").resolve(),
    ]
    assert registry.models == {}


def test_discover_does_not_follow_symlinked_files_outside_selected_root(tmp_path: Path):
    root = tmp_path / "workspace"
    root.mkdir()
    outside = tmp_path / "outside.gguf"
    outside.write_bytes(b"outside")
    inside = root / "inside.gguf"
    inside.write_bytes(b"inside")
    (root / "external-link.gguf").symlink_to(outside)

    registry = ModelRegistry(tmp_path / "default", tmp_path / "registry.json")

    assert registry.discover(directory=root) == [inside.resolve()]


def test_manager_discovery_marks_registered_models_by_resolved_path_not_stem(tmp_path):
    from threading import RLock

    from vramd.core.manager import VRAMdManager
    from vramd.models.registry import ModelRegistry

    configured = tmp_path / "configured"
    registered_dir = tmp_path / "registered-elsewhere"
    collision_dir = tmp_path / "different-model"
    configured.mkdir()
    registered_dir.mkdir()
    collision_dir.mkdir()
    registered_path = registered_dir / "shared-name.gguf"
    collision_path = collision_dir / "shared-name.gguf"
    registered_path.write_bytes(b"registered")
    collision_path.write_bytes(b"not registered")

    registry = ModelRegistry(configured, tmp_path / "registry.json")
    registry.register(registered_path)

    manager = VRAMdManager.__new__(VRAMdManager)
    manager._operation_lock = RLock()
    manager.model_registry = registry
    manager._startup_prepared = False

    registered_result = manager.discover_models(directory=registered_dir)
    collision_result = manager.discover_models(directory=collision_dir)

    assert registered_result[0]["registered"] is True
    assert collision_result[0]["registered"] is False



def test_multimodal_calibration_is_persisted_with_registered_model(tmp_path: Path):
    model_path = tmp_path / "example.gguf"
    projector_path = tmp_path / "mmproj-example.gguf"
    manifest = tmp_path / "models.json"
    model_path.write_bytes(b"model")
    projector_path.write_bytes(b"projector")

    registry = ModelRegistry(tmp_path, manifest)
    registered = registry.register(model_path, mmproj_path=projector_path)
    assert registered.multimodal_calibration["status"] == "pending"

    profile = {"profile_id": "fixture-profile"}
    registry.set_multimodal_calibration("example", {
        "status": "active",
        "profile": profile,
        "experimental": True,
    })

    restored = ModelRegistry(tmp_path, manifest)
    assert restored.get("example").multimodal_calibration == {
        "status": "active",
        "profile": profile,
        "experimental": True,
    }


def test_projector_reassociation_invalidates_only_that_models_profile(tmp_path: Path):
    model_path = tmp_path / "example.gguf"
    first_projector = tmp_path / "mmproj-example-a.gguf"
    second_projector = tmp_path / "mmproj-example-b.gguf"
    model_path.write_bytes(b"model")
    first_projector.write_bytes(b"projector-a")
    second_projector.write_bytes(b"projector-b")
    registry = ModelRegistry(tmp_path, tmp_path / "models.json")
    registry.register(model_path, mmproj_path=first_projector)
    registry.set_multimodal_calibration("example", {
        "status": "active", "profile": {"profile_id": "old-profile"}
    })

    registry.set_projector("example", second_projector)

    calibration = registry.get("example").multimodal_calibration
    assert calibration["status"] == "stale"
    assert calibration["profile"] == {"profile_id": "old-profile"}
    assert calibration["reason"] == "projector_association_changed"
    restored = ModelRegistry(tmp_path, tmp_path / "models.json")
    assert restored.get("example").mmproj_path == second_projector.resolve()
    assert restored.get("example").multimodal_calibration == calibration



def test_calibrating_state_is_persisted_and_restored(tmp_path: Path):
    model_path = tmp_path / "vision.gguf"
    projector_path = tmp_path / "mmproj-vision.gguf"
    manifest = tmp_path / "models.json"
    model_path.write_bytes(b"model")
    projector_path.write_bytes(b"projector")
    registry = ModelRegistry(tmp_path, manifest)
    registry.register(model_path, mmproj_path=projector_path)

    registry.set_multimodal_calibration("vision", {
        "status": "calibrating",
        "previous_status": "pending",
        "profile": None,
    })

    restored = ModelRegistry(tmp_path, manifest)
    assert restored.get("vision").multimodal_calibration["status"] == "calibrating"



def test_removing_projector_preserves_profile_as_stale_history(tmp_path: Path):
    model_path = tmp_path / "example.gguf"
    projector_path = tmp_path / "mmproj-example.gguf"
    manifest = tmp_path / "models.json"
    model_path.write_bytes(b"model")
    projector_path.write_bytes(b"projector")
    registry = ModelRegistry(tmp_path, manifest)
    registry.register(model_path, mmproj_path=projector_path)
    profile = {"profile_id": "previous-profile"}
    registry.set_multimodal_calibration("example", {
        "status": "active",
        "profile": profile,
    })

    registry.set_projector("example", None)

    calibration = registry.get("example").multimodal_calibration
    assert calibration["status"] == "stale"
    assert calibration["profile"] == profile
    restored = ModelRegistry(tmp_path, manifest)
    assert restored.get("example").mmproj_path is None
    assert restored.get("example").multimodal_calibration == calibration



def test_startup_initialization_preference_is_persisted(tmp_path: Path):
    model_path = tmp_path / "example.gguf"
    manifest = tmp_path / "models.json"
    model_path.write_bytes(b"model")

    registry = ModelRegistry(tmp_path, manifest)
    registered = registry.register(model_path)
    assert registered.startup_initialize is False

    registry.set_startup_initialization(
        "example",
        True,
        {"gpu": 0.65, "context_size": 4096, "parallel_requests": 2, "kv_cache_placement": "ram"},
    )
    restored = ModelRegistry(tmp_path, manifest)
    assert restored.get("example").startup_initialize is True
    assert restored.get("example").startup_initialization_options == {
        "gpu": 0.65, "context_size": 4096, "parallel_requests": 2, "kv_cache_placement": "ram",
    }

    restored.set_startup_initialization("example", False)
    disabled = ModelRegistry(tmp_path, manifest).get("example")
    assert disabled.startup_initialize is False
    assert disabled.startup_initialization_options == {
        "gpu": 0.65, "context_size": 4096, "parallel_requests": 2, "kv_cache_placement": "ram",
    }
