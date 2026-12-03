"""Persistence tests for model registration metadata."""

from pathlib import Path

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


def test_unregister_is_persisted(tmp_path: Path):
    model_path = tmp_path / "example.gguf"
    model_path.write_bytes(b"placeholder")
    manifest = tmp_path / "models.json"

    registry = ModelRegistry(tmp_path, manifest)
    registry.register(model_path)
    registry.unregister("example")

    restored = ModelRegistry(tmp_path, manifest)
    assert restored.models == {}


def test_missing_model_file_does_not_erase_saved_registration(tmp_path: Path):
    model_path = tmp_path / "example.gguf"
    model_path.write_bytes(b"placeholder")
    manifest = tmp_path / "models.json"

    ModelRegistry(tmp_path, manifest).register(model_path)
    model_path.unlink()

    restored = ModelRegistry(tmp_path, manifest)
    assert restored.get("example").path == model_path.resolve()
