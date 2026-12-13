from pathlib import Path

from vramd.cli.main import create_parser
from vramd.cli import calibration as cli_calibration


def test_calibration_capture_parser_requires_explicit_artifact_inputs():
    args = create_parser().parse_args([
        "calibration",
        "capture",
        "fixture-model",
        "--gpu-layers",
        "20",
        "--build-manifest",
        "/tmp/llama-build.json",
        "--output",
        "/tmp/fixture-evidence.json",
    ])

    assert args.calibration_command == "capture"
    assert args.model == "fixture-model"
    assert args.gpu_layers == 20
    assert args.build_manifest == Path("/tmp/llama-build.json")
    assert args.output == Path("/tmp/fixture-evidence.json")
    assert args.handler is cli_calibration.handle_capture


def test_calibration_verify_requires_explicit_build_manifest_and_gpu_layers():
    args = create_parser().parse_args([
        "calibration",
        "verify",
        "/tmp/fixture-evidence.json",
        "--gpu-layers",
        "20",
        "--build-manifest",
        "/tmp/llama-build.json",
    ])

    assert args.calibration_command == "verify"
    assert args.evidence == Path("/tmp/fixture-evidence.json")
    assert args.gpu_layers == 20
    assert args.build_manifest == Path("/tmp/llama-build.json")
    assert args.handler is cli_calibration.handle_verify



def test_calibration_run_parser_requires_evidence_image_manifest_and_output():
    args = create_parser().parse_args([
        "calibration",
        "run",
        "/tmp/fixture-evidence.json",
        "/tmp/fixture-image.jpg",
        "--build-manifest",
        "/tmp/llama-build.json",
        "--output",
        "/tmp/fixture-run.json",
    ])

    assert args.calibration_command == "run"
    assert args.evidence == Path("/tmp/fixture-evidence.json")
    assert args.images == [Path("/tmp/fixture-image.jpg")]
    assert args.build_manifest == Path("/tmp/llama-build.json")
    assert args.output == Path("/tmp/fixture-run.json")
    assert args.max_tokens == 32
    assert args.handler is cli_calibration.handle_run


def test_calibration_run_pci_normalization_matches_cuda_bus_id():
    assert cli_calibration._canonical_cuda_pci_bus_id(
        "00000000:01:00.0"
    ) == "0000:01:00.0"


def test_calibration_run_rejects_malformed_pci_identity():
    import pytest

    with pytest.raises(ValueError, match="PCI bus ID"):
        cli_calibration._canonical_cuda_pci_bus_id("not-a-pci-id")


def test_calibration_run_output_rejects_symlink(tmp_path):
    import pytest

    target = tmp_path / "actual.json"
    target.write_text("unchanged", encoding="utf-8")
    link = tmp_path / "run.json"
    link.symlink_to(target)

    with pytest.raises(ValueError, match="symbolic link"):
        cli_calibration._write_run_record(link, {"schema_version": 1})

    assert target.read_text(encoding="utf-8") == "unchanged"



def test_calibration_run_executes_one_isolated_request_and_writes_raw_samples(
    tmp_path, monkeypatch
):
    import json
    from types import SimpleNamespace

    from vramd.core.calibration import CalibrationCandidate

    profile = {
        "profile_id": "candidate-fixture",
        "identity": {"gpu": {"uuid": "fixture", "pci_bus_id": "0000:01:00.0"}},
        "max_images": 1,
        "max_total_bytes": 1024 * 1024,
        "max_pixels_per_image": 1024 * 1024,
        "max_total_pixels": 1024 * 1024,
        "mime_types": ["image/jpeg"],
        "additional_vram_headroom_mb": 256,
        "gpu_layers": 20,
    }
    evidence = {
        "model_name": "fixture-model",
        "gpu_layers": 20,
        "identity": profile["identity"],
        "profile_candidate": profile,
        "evidence_sha256": "a" * 64,
    }
    image = SimpleNamespace(
        path=tmp_path / "image.jpg",
        sha256="b" * 64,
        mime_type="image/jpeg",
        size_bytes=123,
        width=16,
        height=8,
        to_message_part=lambda: {"type": "image_file", "path": str(tmp_path / "image.jpg")},
    )
    monkeypatch.setattr(cli_calibration, "read_evidence", lambda path: evidence)
    monkeypatch.setattr(cli_calibration, "_verified_artifacts", lambda app, name: ({}, {}))
    verified = {}
    def verify_evidence(*args, **kwargs):
        verified.update(kwargs)
        return {"verified": True}
    monkeypatch.setattr(cli_calibration, "verify_calibration_evidence", verify_evidence)
    monkeypatch.setattr(cli_calibration, "_physical_gpu_identity", lambda app: {})
    monkeypatch.setattr(cli_calibration, "load_image", lambda path: image)

    class Monitor:
        def capture_calibration_sample(self, phase, request_id, *, cuda_event=None):
            return {"phase": phase, "request_id": request_id, "source": "nvml"}

    class FakeManager:
        def __init__(self):
            self.config = SimpleNamespace(
                debug=False,
                llama_server="/tmp/llama-server",
                llama_cpp_directory="/tmp/llama.cpp",
                llama_fit_params=None,
                context_size=2048,
                worker_max_parallel_requests=1,
                threads=4,
                gpu_offload="max",
                device_index=0,
                max_vram_mb=4000,
                minimum_free_vram_mb=256,
                runtime_overhead_reserve_mb=512,
                automatic_budget=True,
                allow_gpu_overcommit=False,
                gpu_enabled=True,
                estimate_safety_multiplier=1.0,
            )
            self.gpu_monitor = Monitor()
            self.worker_config = SimpleNamespace(
                **{
                    **vars(self.config),
                    "context_size": 6144,
                }
            )
            self.lifecycle = SimpleNamespace(
                active_model="fixture-model",
                get_retained_worker_config=lambda name, require_sleeping=True: self.worker_config,
                get_retained_worker_snapshot=lambda name, **kwargs: {
                    "config": self.worker_config,
                    "pid": 456,
                    "gpu_layers": 20,
                },
                get_model_state=lambda name: "sleeping",
            )
            self._calibration_session = None
            self.scheduler = SimpleNamespace(cancel_if_queued=lambda request_id: True)

        def begin_calibration_session(self, candidate, consumer, *, model_name):
            self.calibration_model_name = model_name
            self.candidate = candidate
            self._calibration_session = SimpleNamespace(
                diagnostic_consumer=consumer,
                worker_pid=456,
            )
            return self._calibration_session

        def _submit_calibration_request(self, session, model_name, messages, **kwargs):
            self.messages = messages
            self.request_options = kwargs
            return SimpleNamespace(request_id=123)

        def execute_next(self, *, request_id):
            assert request_id == 123
            for index, phase in enumerate((
                "request_start", "mtmd_encode", "output_decode_batch", "request_end"
            ), start=1):
                self._calibration_session.diagnostic_consumer({
                    "schema_version": 1,
                    "phase": phase,
                    "device_pci_bus_id": "0000:01:00.0",
                    "monotonic_ns": index,
                    "timestamp_unix_ns": index,
                    "pid": 456,
                    "cuda_free_bytes": 1024,
                    "cuda_total_bytes": 4096,
                })
            self._calibration_session = None
            return SimpleNamespace(
                status=SimpleNamespace(value="completed"),
                result=SimpleNamespace(text="fixture response"),
                error=None,
            )

    manager = FakeManager()
    args = create_parser().parse_args([
        "calibration", "run",
        str(tmp_path / "evidence.json"),
        str(tmp_path / "image.jpg"),
        "--build-manifest", str(tmp_path / "build.json"),
        "--output", str(tmp_path / "run.json"),
    ])

    assert cli_calibration.handle_run(args, manager) == 0

    record = json.loads((tmp_path / "run.json").read_text(encoding="utf-8"))
    assert record["request_status"] == "completed"
    assert record["cuda"]["complete"] is True
    assert len(record["cuda"]["events"]) == 4
    assert len(record["nvml"]) == 4
    assert record["inputs"][0]["sha256"] == "b" * 64
    assert record["workload"]["image_count"] == 1
    assert record["workload"]["total_pixels"] == 128
    assert record["candidate_profile_id"] == "candidate-fixture"
    assert verified["runtime"]["context_size"] == 6144
    assert manager.config.context_size == 2048
    assert record["worker_lifecycle"] == {
        "pid_before": 456,
        "pid_after": 456,
        "state_after": "sleeping",
        "same_process": True,
        "returned_to_sleep": True,
    }
    assert manager._calibration_session is None
    assert isinstance(manager.candidate, CalibrationCandidate)
    assert manager.calibration_model_name == "fixture-model"


def test_calibration_cleanup_revokes_and_attempts_release_when_cancellation_fails():
    calls = []
    session = object()

    class Scheduler:
        def cancel_if_queued(self, request_id):
            calls.append(("cancel", request_id))
            raise OSError("scheduler unavailable")

    class Manager:
        _calibration_session = session
        scheduler = Scheduler()

        def _revoke_calibration_capability(self, owned_session):
            assert owned_session is session
            calls.append(("revoke",))

        def end_calibration_session(self, owned_session):
            assert owned_session is session
            calls.append(("release",))
            raise RuntimeError("worker remains active")

    request = type("Request", (), {"request_id": 123})()
    error = cli_calibration._cleanup_calibration_session(Manager(), session, request)

    assert calls == [("cancel", 123), ("revoke",), ("release",)]
    assert "request cancellation failed: scheduler unavailable" in error
    assert "session release failed: worker remains active" in error


def test_calibration_cleanup_attempts_release_when_capability_revocation_fails():
    calls = []
    session = object()

    class Manager:
        _calibration_session = session
        scheduler = type("Scheduler", (), {"cancel_if_queued": lambda self, request_id: calls.append(("cancel", request_id))})()

        def _revoke_calibration_capability(self, owned_session):
            calls.append(("revoke",))
            raise RuntimeError("revocation failed")

        def end_calibration_session(self, owned_session):
            calls.append(("release",))
            raise RuntimeError("reservation retained")

    error = cli_calibration._cleanup_calibration_session(Manager(), session, None)

    assert calls == [("revoke",), ("release",)]
    assert "capability revocation failed: revocation failed" in error
    assert "session release failed: reservation retained" in error



def test_calibration_capture_reports_gpu_from_sealed_identity(tmp_path, monkeypatch, capsys):
    from types import SimpleNamespace

    evidence = {
        "evidence_sha256": "a" * 64,
        "identity": {"gpu": {"uuid": "GPU-fixture", "pci_bus_id": "0000:01:00.0"}},
        "artifacts": {"llama_server": {"sha256": "b" * 64}},
    }
    target = tmp_path / "evidence.json"
    app = SimpleNamespace(
        config=SimpleNamespace(
            llama_server="/tmp/llama-server",
            llama_cpp_directory="/tmp/llama.cpp",
            llama_fit_params=None,
            context_size=4096,
            worker_max_parallel_requests=1,
            threads=4,
            gpu_offload="max",
            device_index=0,
            max_vram_mb=4000,
            minimum_free_vram_mb=256,
            runtime_overhead_reserve_mb=512,
            automatic_budget=True,
            allow_gpu_overcommit=False,
            gpu_enabled=True,
            estimate_safety_multiplier=1.0,
        ),
        lifecycle=SimpleNamespace(),
    )
    monkeypatch.setattr(cli_calibration, "_verified_artifacts", lambda manager, name: ({}, {}))
    monkeypatch.setattr(cli_calibration, "_physical_gpu_identity", lambda manager: {})
    monkeypatch.setattr(cli_calibration, "create_calibration_evidence", lambda **kwargs: evidence)
    monkeypatch.setattr(cli_calibration, "write_evidence", lambda path, value: target)
    monkeypatch.setattr(cli_calibration, "run_with_manager", lambda operation, manager, debug=None: operation(manager))

    args = SimpleNamespace(
        model="fixture-model",
        gpu_layers=16,
        llama_source=Path("/tmp/llama.cpp"),
        build_manifest=Path("/tmp/build.json"),
        profile_spec=Path("/tmp/profile.json"),
        output=target,
        debug=False,
    )

    assert cli_calibration.handle_capture(args, app) == 0
    import json
    output = json.loads(capsys.readouterr().out)
    assert output["captured"] is True
    assert output["gpu_uuid"] == "GPU-fixture"
    assert output["gpu_layers"] == 16



def test_calibration_activate_parser_requires_evidence_and_build_manifest():
    args = create_parser().parse_args([
        "calibration",
        "activate",
        "/tmp/fixture-evidence.json",
        "--build-manifest",
        "/tmp/llama-build.json",
    ])

    assert args.calibration_command == "activate"
    assert args.evidence == Path("/tmp/fixture-evidence.json")
    assert args.build_manifest == Path("/tmp/llama-build.json")
    assert args.handler is cli_calibration.handle_activate
