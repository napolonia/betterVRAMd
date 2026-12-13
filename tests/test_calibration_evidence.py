import json
import os

import pytest

import vramd.core.calibration as calibration


def _fixture(tmp_path):
    executable = tmp_path / "llama-server"
    model = tmp_path / "model.gguf"
    projector = tmp_path / "mmproj.gguf"
    build_dir = tmp_path / "build-cuda"
    build_dir.mkdir()
    cmake_cache = build_dir / "CMakeCache.txt"
    cublas_library = build_dir / "libcublas.so.12"
    manifest = tmp_path / "build-manifest.json"
    executable.write_bytes(b"server-binary")
    model.write_bytes(b"model-content")
    projector.write_bytes(b"projector-content")
    cublas_library.write_bytes(b"fixture-cublas-library")
    cmake_cache.write_text(
        "CMAKE_CUDA_ARCHITECTURES:STRING=61\n"
        "GGML_CUDA_NO_VMM:BOOL=OFF\n"
        "GGML_CUDA_NO_POOL_VMM:BOOL=OFF\n",
        encoding="utf-8",
    )
    manifest.write_text(json.dumps({
        "schema_version": 1,
        "build_directory": str(build_dir),
        "cmake_generator": "Unix Makefiles",
        "cmake_build_type": "Release",
        "cmake_cache_path": str(cmake_cache),
        "cmake_cache_sha256": calibration.capture_file_identity(cmake_cache)["sha256"],
        "cuda_toolkit_version": "12.6",
        "cuda_runtime": "libcudart.so.12",
        "linked_cuda_libraries": [{
            "name": "libcublas.so.12",
            "path": str(cublas_library),
            "sha256": calibration.capture_file_identity(cublas_library)["sha256"],
            "version": "12",
        }],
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
            "untracked_paths": [],
            "untracked_content_sha256": "0" * 64,
            "submodule_status": "",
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
    assert evidence["build"]["cmake_cache"]["sha256"]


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


def test_build_manifest_rejects_mismatched_cmake_cache_digest(tmp_path):
    executable, model, projector, manifest = _fixture(tmp_path)
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    payload["cmake_cache_sha256"] = "0" * 64
    manifest.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(calibration.CalibrationEvidenceError, match="CMakeCache.txt SHA-256"):
        calibration.capture_build_manifest(manifest)


def test_calibration_requires_projector_and_valid_gpu_layer_target(tmp_path, monkeypatch):
    executable, model, projector, manifest = _fixture(tmp_path)
    model_record, projector_record = _records(model, projector)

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
            projector_record=projector_record,
            gpu_identity=_gpu(),
            runtime=_runtime(),
            gpu_layers=True,
            model_name="fixture-model",
            version_runner=_runner,
        )



def test_profile_candidate_is_recorded_and_reverified_without_activation(
    tmp_path, monkeypatch
):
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
            "untracked_paths": [],
            "untracked_content_sha256": "0" * 64,
            "submodule_status": "",
        },
    )
    profile_path = tmp_path / "profile-candidate.json"
    profile = {
        "profile_id": "candidate-v1",
        "max_images": 1,
        "max_total_bytes": 512 * 1024,
        "max_pixels_per_image": 1_228_800,
        "max_total_pixels": 1_228_800,
        "mime_types": ["image/jpeg"],
        "additional_vram_headroom_mb": 256,
        "gpu_layers": 20,
    }
    profile_path.write_text(json.dumps(profile), encoding="utf-8")

    evidence = calibration.create_calibration_evidence(
        executable_path=executable,
        source_path=tmp_path,
        build_manifest_path=manifest,
        model_record=model_record,
        projector_record=projector_record,
        profile_spec_path=profile_path,
        gpu_identity=_gpu(),
        runtime=_runtime(),
        gpu_layers=20,
        model_name="fixture-model",
        version_runner=_runner,
    )
    assert evidence["profile_inputs"]["profile"] == profile

    verified = calibration.verify_calibration_evidence(
        evidence,
        executable_path=executable,
        source_path=tmp_path,
        build_manifest_path=manifest,
        model_record=model_record,
        projector_record=projector_record,
        profile_spec_path=profile_path,
        gpu_identity=_gpu(),
        runtime=_runtime(),
        gpu_layers=20,
        model_name="fixture-model",
        version_runner=_runner,
    )
    assert verified["verified"] is True

    profile["max_images"] = 2
    profile_path.write_text(json.dumps(profile), encoding="utf-8")
    with pytest.raises(calibration.CalibrationEvidenceError, match="no longer matches"):
        calibration.verify_calibration_evidence(
            evidence,
            executable_path=executable,
            source_path=tmp_path,
            build_manifest_path=manifest,
            model_record=model_record,
            projector_record=projector_record,
            profile_spec_path=profile_path,
            gpu_identity=_gpu(),
            runtime=_runtime(),
            gpu_layers=20,
            model_name="fixture-model",
            version_runner=_runner,
        )



def test_source_provenance_hashes_untracked_file_contents(tmp_path):
    import subprocess

    source = tmp_path / "llama.cpp"
    source.mkdir()
    subprocess.run(["git", "-C", str(source), "init"], check=True, capture_output=True)
    subprocess.run(
        ["git", "-C", str(source), "config", "user.email", "calibration-test@example.invalid"],
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(source), "config", "user.name", "Calibration Test"],
        check=True,
    )
    tracked = source / "tracked.txt"
    tracked.write_text("committed source", encoding="utf-8")
    subprocess.run(["git", "-C", str(source), "add", "tracked.txt"], check=True)
    subprocess.run(
        ["git", "-C", str(source), "commit", "-m", "fixture"],
        check=True,
        capture_output=True,
    )
    untracked = source / "new-source.cpp"
    untracked.write_text("first version", encoding="utf-8")

    first = calibration.capture_source_provenance(source)
    untracked.write_text("second version", encoding="utf-8")
    second = calibration.capture_source_provenance(source)

    assert first["commit"] == second["commit"]
    assert first["working_tree_dirty"] is True
    assert first["untracked_paths"] == ["new-source.cpp"]
    assert first["untracked_content_sha256"] != second["untracked_content_sha256"]


def test_source_provenance_rejects_tracked_change_during_capture(tmp_path, monkeypatch):
    import subprocess

    source = tmp_path / "llama.cpp"
    source.mkdir()
    subprocess.run(["git", "-C", str(source), "init"], check=True, capture_output=True)
    subprocess.run(
        ["git", "-C", str(source), "config", "user.email", "calibration-test@example.invalid"],
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(source), "config", "user.name", "Calibration Test"],
        check=True,
    )
    tracked = source / "tracked.txt"
    tracked.write_text("committed source", encoding="utf-8")
    subprocess.run(["git", "-C", str(source), "add", "tracked.txt"], check=True)
    subprocess.run(
        ["git", "-C", str(source), "commit", "-m", "fixture"],
        check=True,
        capture_output=True,
    )

    original_git_bytes = calibration._git_bytes
    changed = False

    def mutate_after_initial_diff(root, *arguments):
        nonlocal changed
        result = original_git_bytes(root, *arguments)
        if arguments == ("diff", "--binary", "HEAD") and not changed:
            changed = True
            tracked.write_text("changed during capture", encoding="utf-8")
        return result

    monkeypatch.setattr(calibration, "_git_bytes", mutate_after_initial_diff)

    with pytest.raises(
        calibration.CalibrationEvidenceError,
        match="source tree changed while its calibration provenance was being captured",
    ):
        calibration.capture_source_provenance(source)


def test_llama_server_capture_rejects_executable_changed_during_version_query(
    tmp_path, monkeypatch
):
    executable = tmp_path / "llama-server"
    executable.write_bytes(b"original-server")
    executable.chmod(0o755)

    def replace_during_version(_command, **_kwargs):
        executable.write_bytes(b"replacement-server")
        return "fixture version"

    monkeypatch.setattr(calibration, "_run", replace_during_version)

    with pytest.raises(calibration.CalibrationEvidenceError, match="changed while its version"):
        calibration.capture_llama_server(executable)


def test_build_manifest_rejects_linked_cuda_library_digest_mismatch(tmp_path):
    executable, model, projector, manifest = _fixture(tmp_path)
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    payload["linked_cuda_libraries"][0]["sha256"] = "0" * 64
    manifest.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(calibration.CalibrationEvidenceError, match="Linked CUDA library SHA-256"):
        calibration.capture_build_manifest(manifest)
