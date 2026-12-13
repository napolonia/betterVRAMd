"""Mock-only tests for immutable, request-scoped calibration capabilities."""

import pytest

from vramd.core.calibration import CalibrationCandidate, CalibrationSession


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
