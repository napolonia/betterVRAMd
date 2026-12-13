"""Mock-only tests for immutable, request-scoped calibration capabilities."""

import pytest

from vramd.core.calibration import (
    CalibrationCandidate,
    CalibrationDiagnosticCollector,
    CalibrationSession,
)


def profile():
    return {
        "profile_id": "candidate-v1",
        "identity": {"gpu": {"uuid": "GPU-fixture"}, "model": {"sha256": "abc"}},
        "max_images": 1,
        "max_total_bytes": 512 * 1024,
        "max_pixels_per_image": 2_000_000,
        "max_total_pixels": 2_000_000,
        "mime_types": {"image/jpeg"},
        "additional_vram_headroom_mb": 256,
        "gpu_layers": 20,
    }


def test_candidate_snapshots_nested_profile_data():
    source = profile()
    candidate = CalibrationCandidate.from_profile(source)
    source["identity"]["gpu"]["uuid"] = "GPU-mutated"
    source["max_images"] = 99

    snapshot = candidate.to_profile()
    assert snapshot["identity"]["gpu"]["uuid"] == "GPU-fixture"
    assert snapshot["max_images"] == 1
    snapshot["identity"]["gpu"]["uuid"] = "mutated-again"
    assert candidate.to_profile()["identity"]["gpu"]["uuid"] == "GPU-fixture"


@pytest.mark.parametrize(
    "change",
    [
        {"max_images": 0},
        {"max_total_bytes": True},
        {"max_pixels_per_image": -1},
        {"max_total_pixels": 1},
        {"additional_vram_headroom_mb": 0},
        {"gpu_layers": False},
        {"mime_types": ["image/svg+xml"]},
        {"identity": {}},
    ],
)
def test_candidate_rejects_invalid_profile_limits_or_identity(change):
    proposed = profile()
    proposed.update(change)
    with pytest.raises(ValueError):
        CalibrationCandidate.from_profile(proposed)


def test_session_authorizes_exactly_one_bound_request_and_can_be_revoked():
    session = CalibrationSession(CalibrationCandidate.from_profile(profile()))

    assert not session.authorizes(41)
    session.bind_request(41)
    assert session.request_id == 41
    assert session.authorizes(41)
    assert not session.authorizes(42)

    with pytest.raises(RuntimeError, match="already bound"):
        session.bind_request(42)

    session.revoke()
    assert session.revoked
    assert session.request_id is None
    assert not session.authorizes(41)
    with pytest.raises(RuntimeError, match="revoked"):
        session.bind_request(43)


@pytest.mark.parametrize("request_id", [-1, True, 1.5, "41"])
def test_session_rejects_invalid_request_ids(request_id):
    session = CalibrationSession(CalibrationCandidate.from_profile(profile()))
    with pytest.raises(ValueError):
        session.bind_request(request_id)



def diagnostic(phase, monotonic_ns, free_bytes=700 * 1024 * 1024):
    return {
        "schema_version": 1,
        "phase": phase,
        "monotonic_ns": monotonic_ns,
        "timestamp_unix_ns": 1_730_000_000_000_000_000 + monotonic_ns,
        "cuda_free_bytes": free_bytes,
        "cuda_total_bytes": 4 * 1024 * 1024 * 1024,
        "device_pci_bus_id": "0000:01:00.0",
        "pid": 4321,
    }


def test_diagnostic_collector_requires_ordered_complete_phases():
    collector = CalibrationDiagnosticCollector("0000:01:00.0")
    for index, phase in enumerate(
        ("request_start", "mtmd_encode", "output_decode_batch", "output_decode_batch", "request_end"),
        start=1,
    ):
        collector(diagnostic(phase, index * 100, free_bytes=700 - index))

    result = collector.finalize()
    assert result["pid"] == 4321
    assert result["device_pci_bus_id"] == "0000:01:00.0"
    assert result["minimum_cuda_free_bytes"] == 695
    assert [event["phase"] for event in result["events"]] == [
        "request_start", "mtmd_encode", "output_decode_batch",
        "output_decode_batch", "request_end",
    ]


def test_diagnostic_collector_rejects_missing_or_misordered_phases():
    collector = CalibrationDiagnosticCollector("0000:01:00.0")
    collector(diagnostic("request_start", 100))
    collector(diagnostic("output_decode_batch", 200))
    with pytest.raises(ValueError, match="before MTMD encode"):
        collector(diagnostic("output_decode_batch", 300))


def test_diagnostic_collector_rejects_identity_timestamp_and_pid_changes():
    collector = CalibrationDiagnosticCollector("0000:01:00.0")
    collector(diagnostic("request_start", 100))
    wrong_device = diagnostic("mtmd_encode", 200)
    wrong_device["device_pci_bus_id"] = "0000:02:00.0"
    with pytest.raises(ValueError, match="PCI identity"):
        collector(wrong_device)

    collector = CalibrationDiagnosticCollector("0000:01:00.0")
    collector(diagnostic("request_start", 100))
    wrong_pid = diagnostic("mtmd_encode", 200)
    wrong_pid["pid"] = 9999
    with pytest.raises(ValueError, match="PID changed"):
        collector(wrong_pid)

    collector = CalibrationDiagnosticCollector("0000:01:00.0")
    collector(diagnostic("request_start", 100))
    with pytest.raises(ValueError, match="strictly increasing"):
        collector(diagnostic("mtmd_encode", 100))
