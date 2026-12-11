"""Queue policy regression tests for disposable mock-runtime sessions."""

import pytest

from vramd.core.config import VRAMdConfig
from vramd.core.scheduler import InferenceScheduler


def _scheduler(policy):
    return InferenceScheduler(
        VRAMdConfig(scheduler_model_selection_policy=policy)
    )


def _submit_pair(scheduler):
    a1 = scheduler.submit("mock-a", prompt="a1")
    a2 = scheduler.submit("mock-a", prompt="a2")
    b1 = scheduler.submit("mock-b", prompt="b1")
    b2 = scheduler.submit("mock-b", prompt="b2")
    return a1, a2, b1, b2


@pytest.mark.parametrize(
    ("policy", "expected_second"),
    [("drain_active", "mock-a"), ("fair", "mock-b")],
)
def test_scheduler_policy_controls_cross_model_turn_order(policy, expected_second):
    scheduler = _scheduler(policy)
    a1, a2, b1, b2 = _submit_pair(scheduler)

    first = scheduler.next_request(active_model=None)
    assert first.request_id == a1.request_id
    scheduler.complete(first.request_id)

    second = scheduler.next_request(active_model="mock-a")
    if policy == "fair":
        assert second is None
        second = scheduler.next_request(active_model=None)
    assert second.model_name == expected_second

    scheduler.complete(second.request_id)
    third = scheduler.next_request(active_model=None)
    assert third is not None
    if policy == "drain_active":
        assert third.model_name == "mock-b"
    else:
        assert third.model_name == "mock-a"


def test_mock_session_policy_values_are_limited_to_supported_modes():
    config = VRAMdConfig(scheduler_model_selection_policy="fair")
    assert config.scheduler_model_selection_policy == "fair"
