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


def manager(*, queued=0, running=0, active_model=None, worker_state="sleeping"):
    value = VRAMdManager.__new__(VRAMdManager)
    value.state = ManagerState.RUNNING
    value._submission_lock = threading.RLock()
    value._operation_lock = threading.RLock()
    value._inference_condition = threading.Condition(threading.RLock())
    value._active_inference_count = 0
    value._inference_transition = False
    value._synchronous_execution = False
    value._calibration_session = None
    value.scheduler = SimpleNamespace(
        get_status=lambda: {"queued": queued, "running": running},
    )
    state = {"value": worker_state}
    pid = {"value": 12345}
    worker_config = SimpleNamespace(context_size=6144)
    value.lifecycle = SimpleNamespace(
        active_model=active_model,
        get_retained_worker_snapshot=lambda name, **kwargs: {
            "config": worker_config,
            "pid": pid["value"],
            "gpu_layers": 8,
            "state": state["value"],
            "is_running": state["value"] == "sleeping",
            "is_quarantined": state["value"] == "cleanup_required",
        },
        validate_calibration_candidate=lambda name, candidate: {
            "profile_id": candidate.profile_id,
            "gpu_layers": 8,
        },
        get_model_state=lambda name: state["value"],
    )
    value._test_worker_state = state
    value._test_worker_pid = pid
    return value


def begin(value):
    return value.begin_calibration_session(
        candidate(), lambda sample: None, model_name="fixture-model"
    )


def test_manager_calibration_session_requires_idle_manager_and_retained_sleeping_worker():
    value = manager()
    session = begin(value)
    assert value._calibration_session is session
    assert session.request_id is None

    with pytest.raises(RuntimeError, match="already active"):
        begin(value)


@pytest.mark.parametrize(
    ("queued", "running", "active_model"),
    [(1, 0, None), (0, 1, None), (0, 0, "other-model")],
)
def test_manager_rejects_calibration_when_queue_or_worker_is_not_idle(
    queued, running, active_model
):
    value = manager(queued=queued, running=running, active_model=active_model)
    with pytest.raises(RuntimeError):
        begin(value)
    assert value._calibration_session is None


def test_existing_sleeping_worker_is_the_calibration_target():
    value = manager(active_model="fixture-model")
    session = begin(value)

    assert session.model_name == "fixture-model"
    assert session.worker_pid == 12345


def test_calibration_blocks_concurrent_model_lifecycle_operations():
    value = manager()
    begin(value)

    with pytest.raises(RuntimeError, match="blocked during a calibration session"):
        with value._exclusive_inference_operation():
            pass


def test_ordinary_submissions_are_blocked_while_calibration_owns_manager():
    value = manager()
    begin(value)

    with pytest.raises(RuntimeError, match="blocked during a calibration session"):
        value.submit_request("fixture-model", "ordinary text prompt")


def test_calibration_request_must_target_the_reserved_worker(monkeypatch):
    value = manager()
    session = begin(value)

    with pytest.raises(RuntimeError, match="does not match the retained worker"):
        value._submit_calibration_request(
            session,
            "other-model",
            [{"role": "user", "content": "image placeholder"}],
        )


def test_calibration_session_cannot_be_submitted_through_another_manager():
    first = manager()
    second = manager()
    session = begin(first)

    with pytest.raises(RuntimeError, match="not active"):
        second._submit_calibration_request(
            session,
            "fixture-model",
            [{"role": "user", "content": "not an image"}],
        )



def test_manager_ends_unsubmitted_session_and_revokes_capability():
    value = manager()
    session = begin(value)

    value.end_calibration_session(session)

    assert session.revoked
    assert value._calibration_session is None


def test_manager_refuses_to_end_session_if_retained_worker_pid_changes():
    value = manager()
    session = begin(value)
    value._test_worker_pid["value"] = 54321

    with pytest.raises(RuntimeError, match="process changed during calibration"):
        value.end_calibration_session(session)

    assert value._calibration_session is session
    assert not session.revoked


def test_manager_refuses_to_end_session_while_retained_worker_is_awake():
    value = manager()
    session = begin(value)
    value._test_worker_state["value"] = "running"
    value.lifecycle.active_model = "fixture-model"

    with pytest.raises(RuntimeError, match="worker is awake"):
        value.end_calibration_session(session)

    assert not session.revoked
    assert value._calibration_session is session

    value._test_worker_state["value"] = "sleeping"
    value.end_calibration_session(session)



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
    session = begin(value)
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
    session = begin(value)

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
    session = begin(value)
    # Requests can remain after a session was acquired, for example when a
    # teardown/cancellation path races with scheduler completion.
    value.scheduler.get_status = lambda: {"queued": queued, "running": running}

    with pytest.raises(RuntimeError, match="requests remain queued or running"):
        value.end_calibration_session(session)

    assert value._calibration_session is session
    assert not session.revoked


def test_manager_keeps_calibration_reservation_for_nonterminal_owned_request():
    value = manager()
    session = begin(value)
    session.bind_request(987)
    value.scheduler.get_request = lambda request_id: SimpleNamespace(
        status=manager_module.RequestStatus.RUNNING
    )

    with pytest.raises(RuntimeError, match="has not reached a terminal state"):
        value.end_calibration_session(session)

    assert value._calibration_session is session
    assert not session.revoked


def test_revoked_calibration_capability_can_release_quarantined_retained_worker():
    value = manager()
    session = begin(value)
    value._revoke_calibration_capability(session)
    value.lifecycle.active_model = "fixture-model"
    value._test_worker_state["value"] = "cleanup_required"

    value.end_calibration_session(session)

    assert session.revoked
    assert value._calibration_session is None




def test_model_registration_automatically_attempts_multimodal_calibration():
    value = VRAMdManager.__new__(VRAMdManager)
    value.state = ManagerState.RUNNING
    value._operation_lock = threading.RLock()
    value._startup_model_compatibility = {}
    model = SimpleNamespace(
        name="vision-model",
        mmproj_path="/models/mmproj-vision.gguf",
    )
    value.lifecycle = SimpleNamespace(
        register_model=lambda path, **kwargs: model,
    )
    value.model_registry = SimpleNamespace(
        get_inspection=lambda name: {
            "compatibility": {"status": "compatible", "reasons": []},
        },
    )
    attempted = []
    value.calibrate_model = lambda name, progress_callback=None: (
        attempted.append((name, progress_callback))
        or {"model": name, "status": "active"}
    )

    callback = lambda event: None
    registered = value.register_model("/models/vision-model.gguf", progress_callback=callback)

    assert registered is model
    assert attempted == [("vision-model", callback)]


def test_model_registration_without_projector_does_not_attempt_calibration():
    value = VRAMdManager.__new__(VRAMdManager)
    value.state = ManagerState.RUNNING
    value._operation_lock = threading.RLock()
    value._startup_model_compatibility = {}
    model = SimpleNamespace(name="text-model", mmproj_path=None)
    value.lifecycle = SimpleNamespace(register_model=lambda path, **kwargs: model)
    value.model_registry = SimpleNamespace(
        get_inspection=lambda name: {"compatibility": {"status": "none", "reasons": []}},
    )
    attempted = []
    value.calibrate_model = lambda *args, **kwargs: attempted.append(args)

    value.register_model("/models/text-model.gguf")

    assert attempted == []



def test_assigning_projector_automatically_attempts_calibration():
    from contextlib import nullcontext

    value = VRAMDManager.__new__(VRAMDManager)
    value.state = ManagerState.RUNNING
    value._exclusive_inference_operation = lambda: nullcontext()
    value._startup_discovered_models = []
    value._startup_model_compatibility = {}
    updated = SimpleNamespace(
        name="vision-model",
        path=__import__("pathlib").Path("/models/vision-model.gguf"),
        mmproj_path=__import__("pathlib").Path("/models/mmproj-vision.gguf"),
        multimodal_calibration={"status": "pending", "profile": None},
    )
    value.lifecycle = SimpleNamespace(
        set_model_projector=lambda name, path: updated,
    )
    value.model_registry = SimpleNamespace(
        get_inspection=lambda name: {
            "compatibility": {"status": "compatible", "reasons": []},
        },
    )
    attempted = []
    value.calibrate_model = lambda name: attempted.append(name)

    result = value.set_model_projector("vision-model", "/models/mmproj-vision.gguf")

    assert result is updated
    assert attempted == ["vision-model"]
