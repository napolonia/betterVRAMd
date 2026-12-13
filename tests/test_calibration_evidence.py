import json
import os
from pathlib import Path

import pytest

from vramd.core import calibration


def _artifact(path: Path) -> dict:
    path.write_bytes(path.name.encode())
    identity = calibration._file_identity(path)
    return {**identity, "sha256": calibration._sha256_file(path), "metadata": {}}


@pytest.fixture
def evidence_inputs(tmp_path, monkeypatch):
    model = _artifact(tmp_path / "model.gguf")
    projector = _artifact(tmp_path / "mmproj.gguf")
    server = tmp_path / "llama-server"
    server.write_text("#!/bin/sh\necho 'llama.cpp test build'\n", encoding="utf-8")
    server.chmod(0o755)
    manifest = tmp_path / "build.json"
    manifest.write_text(json.dumps({"cuda": "12.6", "compiler": "g++-13"}), encoding="utf-8")
    source = tmp_path / "llama.cpp"
    source.mkdir()
    monkeypatch.setattr(
        calibration,
        "_source_provenance",
        lambda path: {"path": str(Path(path).resolve()), "revision": "a" * 40, "tracked_changes": False},
    )
    kwargs = {
        "executable_path": server,
        "source_path": source,
        "build_manifest_path": manifest,
        "model_record": model,
        "projector_record": projector,
        "fit_params_path": None,
        "profile_spec_path": None,
        "gpu_identity": {
            "uuid": "GPU-test",
            "pci_bus_id": "0000:01:00.0",
            "device_name": "Test GPU",
            "total_vram_bytes": 4 * 1024**3,
            "driver_version": "test-driver",
        },
        "runtime": {"context_size": 4096, "threads": 4, "gpu_offload": "max"},
        "gpu_layers": 20,
        "model_name": "fixture-model",
    }
    return kwargs, model, projector, server, manifest


def test_calibration_evidence_round_trip_and_verify(evidence_inputs, tmp_path):
    kwargs, *_ = evidence_inputs
    evidence = calibration.create_calibration_evidence(**kwargs)
    target = calibration.write_evidence(tmp_path / "evidence.json", evidence)

    loaded = calibration.read_evidence(target)
    result = calibration.verify_calibration_evidence(loaded, **kwargs)

    assert result["verified"] is True
    assert result["model_name"] == "fixture-model"
    assert result["gpu_layers"] == 20
    assert loaded["artifacts"]["model"]["sha256"] == kwargs["model_record"]["sha256"]


def test_calibration_evidence_detects_tampering(evidence_inputs, tmp_path):
    kwargs, *_ = evidence_inputs
    evidence = calibration.create_calibration_evidence(**kwargs)
    target = calibration.write_evidence(tmp_path / "evidence.json", evidence)
    payload = json.loads(target.read_text(encoding="utf-8"))
    payload["gpu_layers"] = 21
    target.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(ValueError, match="integrity"):
        calibration.read_evidence(target)


def test_calibration_evidence_verification_detects_runtime_drift(evidence_inputs):
    kwargs, *_ = evidence_inputs
    evidence = calibration.create_calibration_evidence(**kwargs)
    changed = dict(kwargs)
    changed["runtime"] = {**kwargs["runtime"], "context_size": 8192}

    with pytest.raises(ValueError, match="does not match"):
        calibration.verify_calibration_evidence(evidence, **changed)


def test_calibration_evidence_rejects_changed_artifact_bytes(evidence_inputs):
    kwargs, model, *_ = evidence_inputs
    evidence = calibration.create_calibration_evidence(**kwargs)
    Path(model["path"]).write_bytes(b"changed model")

    with pytest.raises(ValueError, match="hash no longer matches"):
        calibration.verify_calibration_evidence(evidence, **kwargs)


def test_calibration_evidence_records_candidate_without_enabling_it(evidence_inputs, tmp_path):
    kwargs, *_ = evidence_inputs
    spec = tmp_path / "profile.json"
    spec.write_text(json.dumps({
        "max_images": 1,
        "max_total_bytes": 1024 * 1024,
        "max_pixels_per_image": 1024 * 1024,
        "max_total_pixels": 1024 * 1024,
        "mime_types": ["image/jpeg"],
        "additional_vram_headroom_mb": 256,
    }), encoding="utf-8")
    kwargs = {**kwargs, "profile_spec_path": spec}
    evidence = calibration.create_calibration_evidence(**kwargs)

    assert evidence["profile_candidate"]["identity"] == evidence["identity"]
    assert evidence["profile_candidate"]["gpu_layers"] == 20
    assert evidence["profile_candidate"]["mime_types"] == ["image/jpeg"]



def test_automatic_calibration_fixtures_cover_bounded_jpeg_and_png_workload(tmp_path):
    pytest.importorskip("PIL")
    from PIL import Image

    from vramd.core.calibration import create_calibration_fixture_images

    paths = create_calibration_fixture_images(tmp_path / "fixtures")

    assert [path.name for path in paths] == [
        "calibration.jpg",
        "calibration.png",
        "calibration-high-byte.jpg",
    ]
    assert all(path.is_file() and 0 < path.stat().st_size <= 8 * 1024 * 1024 for path in paths)
    for path in paths:
        with Image.open(path) as image:
            assert image.size == (1280, 960)
            assert image.format in {"JPEG", "PNG"}
