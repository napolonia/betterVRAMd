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
