import os
from pathlib import Path

import pytest

from vramd.core.config import VRAMdConfig
from vramd.core.manager import ManagerState, VRAMdManager
from vramd.models.metadata import ModelMetadataError


def make_manager(tmp_path: Path):
    config = VRAMdConfig(
        gpu_enabled=False,
        model_directory=tmp_path / "models",
        registry_file=tmp_path / "registry.json",
        cache_directory=tmp_path / "cache",
        log_directory=tmp_path / "logs",
    )
    manager = VRAMdManager(config)
    inspected = []

    def inspect_fixture(path):
        resolved = Path(path).expanduser().resolve()
        content = resolved.read_bytes()
        inspected.append(str(resolved))
        if content.startswith(b"INVALID"):
            raise ModelMetadataError("invalid GGUF fixture")
        return {
            "name": resolved.stem,
            "path": str(resolved),
            "size_bytes": len(content),
            "architecture": "test-architecture",
            "context_length": 4096,
            "metadata": {
                "general.architecture": "test-architecture",
                "fixture.content": content.decode("utf-8", errors="replace"),
            },
            "tensor_count": 0,
            "tensors": [],
            "parameter_count": 0,
            "parameter_count_billions": 0.0,
            "quantization_types": {},
            "tensor_bytes": 0,
            "tensor_size_mb": 0.0,
        }

    manager.metadata_inspector.inspect = inspect_fixture
    manager.state = ManagerState.RUNNING
    return manager, inspected


def test_registration_persists_inspection_and_content_identity(tmp_path):
    model_path = tmp_path / "model.gguf"
    model_path.write_bytes(b"valid model fixture")
    manager, inspected = make_manager(tmp_path)

    manager.register_model(str(model_path))

    record = manager.model_registry.get_inspection("model")
    assert record["version"] == 1
    assert record["model"]["path"] == str(model_path.resolve())
    assert len(record["model"]["sha256"]) == 64
    assert record["model"]["metadata"]["metadata"]["fixture.content"] == (
        "valid model fixture"
    )
    assert record["projector"] is None
    assert record["compatibility"]["status"] == "none"
    assert inspected == [str(model_path.resolve())]

    restored = VRAMdManager(manager.config)
    assert restored.model_registry.get_inspection("model") == record


def test_invalid_gguf_is_rejected_without_registering(tmp_path):
    model_path = tmp_path / "invalid.gguf"
    model_path.write_bytes(b"INVALID model fixture")
    manager, _ = make_manager(tmp_path)

    with pytest.raises(ModelMetadataError, match="invalid GGUF"):
        manager.register_model(str(model_path))

    assert manager.model_registry.models == {}
    assert manager.model_registry.inspections == {}


def test_unchanged_registration_uses_persisted_metadata_without_hash_or_parse(
    tmp_path, monkeypatch
):
    model_path = tmp_path / "model.gguf"
    model_path.write_bytes(b"valid model fixture")
    manager, inspected = make_manager(tmp_path)
    manager.register_model(str(model_path))
    inspected.clear()

    def unexpected_hash(path):
        raise AssertionError("unchanged files must not be hashed on startup")

    def unexpected_inspection(path):
        raise AssertionError("unchanged files must not be re-parsed on startup")

    monkeypatch.setattr(manager.lifecycle, "_sha256", unexpected_hash)
    monkeypatch.setattr(manager.metadata_inspector, "inspect", unexpected_inspection)

    metadata = manager.inspect_model("model")

    assert metadata["metadata"]["fixture.content"] == "valid model fixture"
    assert inspected == []


def test_changed_fingerprint_with_matching_hash_refreshes_without_reinspection(
    tmp_path, monkeypatch
):
    model_path = tmp_path / "model.gguf"
    model_path.write_bytes(b"valid model fixture")
    manager, inspected = make_manager(tmp_path)
    manager.register_model(str(model_path))
    inspected.clear()

    before = manager.model_registry.get_inspection("model")["model"]["mtime_ns"]
    os.utime(model_path, ns=(model_path.stat().st_atime_ns, before + 2_000_000))
    original_hash = manager.lifecycle._sha256
    hashes = []

    def tracked_hash(path):
        hashes.append(str(path))
        return original_hash(path)

    def unexpected_inspection(path):
        raise AssertionError("matching content hash should reuse parsed metadata")

    monkeypatch.setattr(manager.lifecycle, "_sha256", tracked_hash)
    monkeypatch.setattr(manager.metadata_inspector, "inspect", unexpected_inspection)

    metadata = manager.inspect_model("model")
    record = manager.model_registry.get_inspection("model")

    assert metadata["metadata"]["fixture.content"] == "valid model fixture"
    assert hashes == [str(model_path.resolve())]
    assert record["model"]["mtime_ns"] == model_path.stat().st_mtime_ns
    assert record["model"]["mtime_ns"] != before


def test_changed_content_is_reinspected_and_persisted(tmp_path):
    model_path = tmp_path / "model.gguf"
    model_path.write_bytes(b"valid model fixture")
    manager, inspected = make_manager(tmp_path)
    manager.register_model(str(model_path))
    old_hash = manager.model_registry.get_inspection("model")["model"]["sha256"]
    inspected.clear()

    model_path.write_bytes(b"updated model fixture")
    metadata = manager.inspect_model("model")
    record = manager.model_registry.get_inspection("model")

    assert inspected == [str(model_path.resolve())]
    assert metadata["metadata"]["fixture.content"] == "updated model fixture"
    assert record["model"]["sha256"] != old_hash


def test_forced_inspection_rehashes_and_reparses_unchanged_file(tmp_path):
    model_path = tmp_path / "model.gguf"
    model_path.write_bytes(b"valid model fixture")
    manager, inspected = make_manager(tmp_path)
    manager.register_model(str(model_path))
    inspected.clear()

    manager.inspect_model("model", force=True)

    assert inspected == [str(model_path.resolve())]


def test_projector_association_inspects_and_persists_projector(tmp_path):
    model_path = tmp_path / "vision-model.gguf"
    projector_path = tmp_path / "mmproj-vision-model-bf16.gguf"
    model_path.write_bytes(b"valid model fixture")
    projector_path.write_bytes(b"valid projector fixture")
    manager, inspected = make_manager(tmp_path)
    manager.register_model(str(model_path))
    inspected.clear()

    manager.set_model_projector("vision-model", str(projector_path))

    record = manager.model_registry.get_inspection("vision-model")
    assert inspected == [str(projector_path.resolve())]
    assert record["projector"]["path"] == str(projector_path.resolve())
    assert len(record["projector"]["sha256"]) == 64
    assert record["compatibility"]["status"] == "unverified"

def test_missing_legacy_inspection_record_is_upgraded(tmp_path):
    model_path = tmp_path / "legacy.gguf"
    model_path.write_bytes(b"valid legacy fixture")
    manager, inspected = make_manager(tmp_path)
    manager.register_model(str(model_path))
    manager.model_registry.inspections["legacy"] = None
    manager.model_registry._save()
    inspected.clear()

    manager.inspect_model("legacy")

    assert inspected == [str(model_path.resolve())]
    assert manager.model_registry.get_inspection("legacy")["model"]["sha256"]


def test_changed_projector_content_is_reinspected_and_persisted(tmp_path):
    model_path = tmp_path / "vision-model.gguf"
    projector_path = tmp_path / "custom-projector.gguf"
    model_path.write_bytes(b"valid model fixture")
    projector_path.write_bytes(b"valid projector fixture")
    manager, inspected = make_manager(tmp_path)
    manager.register_model(str(model_path), mmproj_path=str(projector_path))
    old_hash = manager.model_registry.get_inspection(
        "vision-model"
    )["projector"]["sha256"]
    inspected.clear()

    projector_path.write_bytes(b"updated projector fixture")
    manager.inspect_model("vision-model")
    record = manager.model_registry.get_inspection("vision-model")

    assert inspected == [str(projector_path.resolve())]
    assert record["projector"]["sha256"] != old_hash
    assert record["projector"]["metadata"]["metadata"]["fixture.content"] == (
        "updated projector fixture"
    )


def test_inspection_status_distinguishes_cached_metadata_from_reinspection(tmp_path):
    model_path = tmp_path / "model.gguf"
    model_path.write_bytes(b"valid model fixture")
    manager, inspected = make_manager(tmp_path)
    manager.register_model(str(model_path))
    inspected.clear()

    metadata, cached = manager.lifecycle.inspect_model_with_status("model")

    assert cached is True
    assert metadata["metadata"]["fixture.content"] == "valid model fixture"
    assert inspected == []

    model_path.write_bytes(b"updated model fixture")
    metadata, cached = manager.lifecycle.inspect_model_with_status("model")

    assert cached is False
    assert metadata["metadata"]["fixture.content"] == "updated model fixture"
    assert inspected == [str(model_path.resolve())]

def test_inspection_diagnostics_distinguish_fingerprint_hash_and_reinspection(
    tmp_path,
):
    model_path = tmp_path / "vision-model.gguf"
    projector_path = tmp_path / "mmproj-vision-model.gguf"
    model_path.write_bytes(b"valid model fixture")
    projector_path.write_bytes(b"valid projector fixture")
    manager, _ = make_manager(tmp_path)
    manager.register_model(str(model_path), mmproj_path=str(projector_path))

    _, events = manager.lifecycle.inspect_model_with_diagnostics("vision-model")
    assert {(event["role"], event["action"]) for event in events} == {
        ("model", "fingerprint_cache_hit"),
        ("projector", "fingerprint_cache_hit"),
    }

    previous_mtime = model_path.stat().st_mtime_ns
    os.utime(
        model_path,
        ns=(model_path.stat().st_atime_ns, previous_mtime + 2_000_000),
    )
    _, events = manager.lifecycle.inspect_model_with_diagnostics("vision-model")
    assert ("model", "hash_verified_metadata_reused") in {
        (event["role"], event["action"]) for event in events
    }
    assert ("projector", "fingerprint_cache_hit") in {
        (event["role"], event["action"]) for event in events
    }

    model_path.write_bytes(b"updated model fixture")
    metadata, events = manager.lifecycle.inspect_model_with_diagnostics("vision-model")
    assert metadata["metadata"]["fixture.content"] == "updated model fixture"
    assert ("model", "metadata_reinspected") in {
        (event["role"], event["action"]) for event in events
    }
