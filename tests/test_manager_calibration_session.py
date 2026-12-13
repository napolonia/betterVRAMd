"""Mock-only tests for manager-owned calibration isolation."""

import threading
from types import SimpleNamespace

import pytest

from vramd.core.calibration import CalibrationCandidate
from vramd.core import manager as manager_module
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



def test_calibration_submission_binds_exactly_one_request(monkeypatch):
    value = manager()
    submitted = []
    value.scheduler.submit = lambda model_name, **kwargs: (
        submitted.append((model_name, kwargs))
        or SimpleNamespace(request_id=456)
    )
    value.scheduler.cancel_if_queued = lambda request_id: True
    monkeypatch.setattr(
        manager_module,
        "describe_image_workload",
        lambda messages: SimpleNamespace(image_count=1),
    )
    session = value.begin_calibration_session(candidate(), lambda sample: None)
    request = value._submit_calibration_request(
        session,
        "fixture-model",
        [{"role": "user", "content": "image placeholder"}],
        max_tokens=8,
    )

    assert request.request_id == 456
    assert session.request_id == 456
    assert submitted[0][0] == "fixture-model"
    assert submitted[0][1]["messages"][0]["role"] == "user"

    with pytest.raises(RuntimeError, match="already owns a request"):
        value._submit_calibration_request(
            session,
            "fixture-model",
            [{"role": "user", "content": "second image"}],
        )


def test_calibration_submission_callback_failure_cancels_and_revokes(monkeypatch):
    value = manager()
    cancelled = []
    value.scheduler.submit = lambda model_name, **kwargs: SimpleNamespace(request_id=789)
    value.scheduler.cancel_if_queued = lambda request_id: cancelled.append(request_id) or True
    monkeypatch.setattr(
        manager_module,
        "describe_image_workload",
        lambda messages: SimpleNamespace(image_count=1),
    )
    session = value.begin_calibration_session(candidate(), lambda sample: None)

    def fail_persistence(request):
        raise OSError("persistence failed")

    with pytest.raises(OSError, match="persistence failed"):
        value._submit_calibration_request(
            session,
            "fixture-model",
            [{"role": "user", "content": "image placeholder"}],
            on_submitted=fail_persistence,
        )

    assert cancelled == [789]
    assert session.revoked
    assert value._calibration_session is None


@pytest.mark.parametrize(("queued", "running"), [(1, 0), (0, 1)])
def test_manager_keeps_calibration_reservation_while_requests_remain(queued, running):
    value = manager()
    session = value.begin_calibration_session(candidate(), lambda sample: None)
    # Requests can remain after a session was acquired, for example when a
    # teardown/cancellation path races with scheduler completion.
    value.scheduler.get_status = lambda: {"queued": queued, "running": running}

    with pytest.raises(RuntimeError, match="requests remain queued or running"):
        value.end_calibration_session(session)

    assert value._calibration_session is session
    assert not session.revoked


def test_manager_keeps_calibration_reservation_for_nonterminal_owned_request():
    value = manager()
    session = value.begin_calibration_session(candidate(), lambda sample: None)
    session.bind_request(987)
    value.scheduler.get_request = lambda request_id: SimpleNamespace(
        status=manager_module.RequestStatus.RUNNING
    )

    with pytest.raises(RuntimeError, match="has not reached a terminal state"):
        value.end_calibration_session(session)

    assert value._calibration_session is session
    assert not session.revoked


def test_revoked_calibration_capability_still_reserves_manager_until_worker_teardown():
    value = manager()
    session = value.begin_calibration_session(candidate(), lambda sample: None)
    value._revoke_calibration_capability(session)
    value.lifecycle.active_model = "fixture-model"

    with pytest.raises(RuntimeError, match="worker remains active"):
        value.end_calibration_session(session)

    assert session.revoked
    assert value._calibration_session is session
    with pytest.raises(RuntimeError, match="already active"):
        value.begin_calibration_session(candidate(), lambda sample: None)

    value.lifecycle.active_model = None
    value.end_calibration_session(session)
    assert value._calibration_session is None

