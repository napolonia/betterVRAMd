"""Mock-only tests for manager-owned calibration isolation."""

import threading
from types import SimpleNamespace

import pytest

from vramd.core.calibration import CalibrationCandidate
from vramd.core.manager import ManagerState, VRAMdManager


def candidate():
    return CalibrationCandidate.from_profile({
        "profile_id": "candidate-v1",
        "identity": {"gpu": {"uuid": "fixture"}, "model": {"sha256": "abc"}},
        "max_images": 1,
        "max_total_bytes": 1024,
        "max_pixels_per_image": 1000,
        "max_total_pixels": 1000,
        "mime_types": {"image/jpeg"},
        "additional_vram_headroom_mb": 128,
        "gpu_layers": 8,
    })


def manager(*, queued=0, running=0, active_model=None):
    value = VRAMdManager.__new__(VRAMdManager)
    value.state = ManagerState.RUNNING
    value._submission_lock = threading.RLock()
    value._inference_condition = threading.Condition(threading.RLock())
    value._active_inference_count = 0
    value._inference_transition = False
    value._synchronous_execution = False
    value._calibration_session = None
    value.scheduler = SimpleNamespace(
        get_status=lambda: {"queued": queued, "running": running},
    )
    value.lifecycle = SimpleNamespace(active_model=active_model)
    return value


def test_manager_calibration_session_requires_idle_empty_manager():
    value = manager()
    session = value.begin_calibration_session(candidate(), lambda sample: None)
    assert value._calibration_session is session
    assert session.request_id is None

    with pytest.raises(RuntimeError, match="already active"):
        value.begin_calibration_session(candidate(), lambda sample: None)


@pytest.mark.parametrize(
    ("queued", "running", "active_model"),
    [(1, 0, None), (0, 1, None), (0, 0, "retained-model")],
)
def test_manager_rejects_calibration_when_queue_or_worker_is_not_idle(
    queued, running, active_model
):
    value = manager(queued=queued, running=running, active_model=active_model)
    with pytest.raises(RuntimeError):
        value.begin_calibration_session(candidate(), lambda sample: None)
    assert value._calibration_session is None


def test_ordinary_submissions_are_blocked_while_calibration_owns_manager():
    value = manager()
    value.begin_calibration_session(candidate(), lambda sample: None)

    with pytest.raises(RuntimeError, match="blocked during a calibration session"):
        value.submit_request("fixture-model", "ordinary text prompt")


def test_calibration_session_cannot_be_submitted_through_another_manager():
    first = manager()
    second = manager()
    session = first.begin_calibration_session(candidate(), lambda sample: None)

    with pytest.raises(RuntimeError, match="not active"):
        second._submit_calibration_request(
            session,
            "fixture-model",
            [{"role": "user", "content": "not an image"}],
        )



def test_manager_ends_unsubmitted_session_and_revokes_capability():
    value = manager()
    session = value.begin_calibration_session(candidate(), lambda sample: None)

    value.end_calibration_session(session)

    assert session.revoked
    assert value._calibration_session is None


def test_manager_refuses_to_end_session_while_worker_remains_active():
    value = manager(active_model="fixture-model")
    value.lifecycle.active_model = None
    session = value.begin_calibration_session(candidate(), lambda sample: None)
    value.lifecycle.active_model = "fixture-model"

    with pytest.raises(RuntimeError, match="worker remains active"):
        value.end_calibration_session(session)

    assert not session.revoked
    assert value._calibration_session is session
