import json
import os
from pathlib import Path

import pytest

import vramd.core.calibration as calibration


def _fixture(tmp_path):
    executable = tmp_path / "llama-server"
    model = tmp_path / "model.gguf"
    projector = tmp_path / "mmproj.gguf"
    manifest = tmp_path / "build-manifest.json"
    executable.write_bytes(b"server-binary")
    model.write_bytes(b"model-content")
    projector.write_bytes(b"projector-content")
    manifest.write_text(json.dumps({
        "schema_version": 1,
        "cuda_toolkit_version": "12.6",
        "cuda_runtime": "libcudart.so.12",
        "linked_cuda_libraries": [{"name": "libcublas.so", "version": "12"}],
        "cuda_architectures": ["61"],
        "compiler": "GNU",
        "compiler_version": "13.3",
        "compile_definitions": {
            "GGML_CUDA_NO_VMM": "OFF",
            "GGML_CUDA_NO_POOL_VMM": "OFF",
        },
    }), encoding="utf-8")
    return executable, model, projector, manifest


def _gpu():
    return {
        "uuid": "GPU-fixture",
        "pci_bus_id": "00000000:01:00.0",
        "device_name": "NVIDIA GeForce GTX 1050",
        "driver_version": "550.65",
        "total_vram_bytes": 4096 * 1024 * 1024,
    }


def _runtime():
    return {
        "context_size": 2048,
        "parallel_requests": 1,
        "threads": 4,
        "gpu_offload": "auto",
        "device_index": 0,
        "max_vram_mb": 4000,
        "minimum_free_vram_mb": 256,
        "runtime_overhead_reserve_mb": 512,
        "automatic_budget": False,
        "allow_gpu_overcommit": False,
        "gpu_enabled": True,
        "estimate_safety_multiplier": 1.15,
    }


def _runner(path):
    return {
        **calibration.capture_file_identity(path),
        "version_output": "version: fixture\nbuild: CUDA",
    }


def _records(model, projector):
    return (
        calibration.capture_file_identity(model),
        calibration.capture_file_identity(projector),
    )


def _capture(tmp_path, monkeypatch):
    executable, model, projector, manifest = _fixture(tmp_path)
    model_record, projector_record = _records(model, projector)
    monkeypatch.setattr(
        calibration, "capture_source_provenance",
        lambda _path: {
            "source_path": str(tmp_path / "llama.cpp"),
            "commit": "abc123",
            "working_tree_dirty": False,
            "status_sha256": "0" * 64,
            "tracked_diff_sha256": "0" * 64,
            "untracked_paths_sha256": "0" * 64,
        },
    )
    monkeypatch.setattr(
        calibration, "capture_build_manifest",
        lambda _path: {
            "file": calibration.capture_file_identity(manifest),
            "manifest": json.loads(manifest.read_text(encoding="utf-8")),
        },
    )
    evidence = calibration.create_calibration_evidence(
        executable_path=executable,
        source_path=tmp_path,
        build_manifest_path=manifest,
        model_record=model_record,
        projector_record=projector_record,
        gpu_identity=_gpu(),
        runtime=_runtime(),
        gpu_layers=20,
        model_name="fixture-model",
        version_runner=_runner,
    )
    return executable, model, projector, manifest, model_record, projector_record, evidence


def test_calibration_evidence_captures_artifacts_and_verifies_exact_identity(
    tmp_path, monkeypatch
):
    executable, model, projector, manifest, model_record, projector_record, evidence = (
        _capture(tmp_path, monkeypatch)
    )

    result = calibration.verify_calibration_evidence(
        evidence,
        executable_path=executable,
        source_path=tmp_path,
        build_manifest_path=manifest,
        model_record=model_record,
        projector_record=projector_record,
        gpu_identity=_gpu(),
        runtime=_runtime(),
        gpu_layers=20,
        model_name="fixture-model",
        version_runner=_runner,
    )

    assert result["verified"] is True
    assert result["llama_server_sha256"] == calibration.capture_file_identity(executable)["sha256"]
    assert evidence["artifacts"]["model"]["sha256"] == calibration.capture_file_identity(model)["sha256"]
    assert evidence["artifacts"]["projector"]["sha256"] == calibration.capture_file_identity(projector)["sha256"]
    assert evidence["build"]["manifest"]["cuda_architectures"] == ["61"]


def test_verification_rejects_same_size_model_replacement_even_if_mtime_is_restored(
    tmp_path, monkeypatch
):
    executable, model, projector, manifest, model_record, projector_record, evidence = (
        _capture(tmp_path, monkeypatch)
    )
    original_stat = model.stat()
    model.write_bytes(b"MODEL-content")
    os.utime(model, ns=(original_stat.st_atime_ns, original_stat.st_mtime_ns))

    with pytest.raises(calibration.CalibrationEvidenceError, match="model inspection identity is stale"):
        calibration.verify_calibration_evidence(
            evidence,
            executable_path=executable,
            source_path=tmp_path,
            build_manifest_path=manifest,
            model_record=model_record,
            projector_record=projector_record,
            gpu_identity=_gpu(),
            runtime=_runtime(),
            gpu_layers=20,
            model_name="fixture-model",
            version_runner=_runner,
        )


def test_verification_rejects_runtime_gpu_and_artifact_changes(tmp_path, monkeypatch):
    executable, model, projector, manifest, model_record, projector_record, evidence = (
        _capture(tmp_path, monkeypatch)
    )
    with pytest.raises(calibration.CalibrationEvidenceError, match="no longer matches"):
        calibration.verify_calibration_evidence(
            evidence,
            executable_path=executable,
            source_path=tmp_path,
            build_manifest_path=manifest,
            model_record=model_record,
            projector_record=projector_record,
            gpu_identity={**_gpu(), "driver_version": "different"},
            runtime=_runtime(),
            gpu_layers=20,
            model_name="fixture-model",
            version_runner=_runner,
        )

    with pytest.raises(calibration.CalibrationEvidenceError, match="no longer matches"):
        calibration.verify_calibration_evidence(
            evidence,
            executable_path=executable,
            source_path=tmp_path,
            build_manifest_path=manifest,
            model_record=model_record,
            projector_record=projector_record,
            gpu_identity=_gpu(),
            runtime=_runtime(),
            gpu_layers=21,
            model_name="fixture-model",
            version_runner=_runner,
        )

    executable.write_bytes(b"changed-server")
    with pytest.raises(calibration.CalibrationEvidenceError, match="no longer matches"):
        calibration.verify_calibration_evidence(
            evidence,
            executable_path=executable,
            source_path=tmp_path,
            build_manifest_path=manifest,
            model_record=model_record,
            projector_record=projector_record,
            gpu_identity=_gpu(),
            runtime=_runtime(),
            gpu_layers=20,
            model_name="fixture-model",
            version_runner=_runner,
        )


def test_evidence_digest_detects_record_tampering(tmp_path, monkeypatch):
    executable, model, projector, manifest, model_record, projector_record, evidence = (
        _capture(tmp_path, monkeypatch)
    )
    tampered = dict(evidence)
    tampered["runtime"] = {**evidence["runtime"], "threads": 99}

    with pytest.raises(calibration.CalibrationEvidenceError, match="digest is invalid"):
        calibration.verify_calibration_evidence(
            tampered,
            executable_path=executable,
            source_path=tmp_path,
            build_manifest_path=manifest,
            model_record=model_record,
            projector_record=projector_record,
            gpu_identity=_gpu(),
            runtime=_runtime(),
            gpu_layers=20,
            model_name="fixture-model",
            version_runner=_runner,
        )


def test_evidence_file_round_trip_is_json_and_atomic(tmp_path, monkeypatch):
    *_, evidence = _capture(tmp_path, monkeypatch)
    target = calibration.write_evidence(tmp_path / "evidence.json", evidence)

    assert target.is_file()
    assert calibration.read_evidence(target) == evidence
    assert json.loads(target.read_text(encoding="utf-8"))["evidence_sha256"]


def test_build_manifest_rejects_missing_provenance_fields(tmp_path):
    manifest = tmp_path / "incomplete.json"
    manifest.write_text(json.dumps({"schema_version": 1}), encoding="utf-8")

    with pytest.raises(calibration.CalibrationEvidenceError, match="missing required fields"):
        calibration.capture_build_manifest(manifest)


def test_calibration_requires_projector_and_valid_gpu_layer_target(tmp_path, monkeypatch):
    executable, model, projector, manifest = _fixture(tmp_path)
    model_record, _projector_record = _records(model, projector)

    with pytest.raises(calibration.CalibrationEvidenceError, match="requires a registered projector"):
        calibration.create_calibration_evidence(
            executable_path=executable,
            source_path=tmp_path,
            build_manifest_path=manifest,
            model_record=model_record,
            projector_record=None,
            gpu_identity=_gpu(),
            runtime=_runtime(),
            gpu_layers=20,
            model_name="fixture-model",
            version_runner=_runner,
        )

    with pytest.raises(calibration.CalibrationEvidenceError, match="gpu_layers"):
        calibration.create_calibration_evidence(
            executable_path=executable,
            source_path=tmp_path,
            build_manifest_path=manifest,
            model_record=model_record,
            projector_record=_projector_record,
            gpu_identity=_gpu(),
            runtime=_runtime(),
            gpu_layers=True,
            model_name="fixture-model",
            version_runner=_runner,
        )
