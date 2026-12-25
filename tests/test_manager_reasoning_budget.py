"""Manager-level tests for reasoning-budget assignment.

These tests exercise request construction only; they do not start a worker or
initialize GPU monitoring.
"""

from threading import RLock
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from vramd.core.manager import ManagerState, VRAMdManager


@pytest.fixture
def manager():
    instance = VRAMdManager.__new__(VRAMdManager)
    instance._submission_lock = RLock()
    instance.state = ManagerState.RUNNING
    instance.config = SimpleNamespace(
        reasoning_budget_tokens=256,
        reasoning_answer_reserve_tokens=128,
        reasoning_transition_reserve_tokens=8,
    )
    instance.scheduler = Mock()
    instance.scheduler.submit.return_value = SimpleNamespace(request_id=1)
    return instance


@pytest.mark.parametrize(
    ("max_tokens", "expected"),
    [
        (1024, 256),
        (512, 256),
        (200, 64),
        (128, 0),
        (64, 0),
    ],
)
def test_chat_submission_assigns_budget_without_exceeding_answer_reserve(
    manager, max_tokens, expected
):
    manager.submit_request(
        model_name="demo",
        messages=[{"role": "user", "content": "Question"}],
        max_tokens=max_tokens,
        thinking=True,
    )

    assert manager.scheduler.submit.call_args.kwargs["reasoning_budget_tokens"] == expected


def test_chat_submission_forwards_top_k_to_scheduler(manager):
    manager.submit_request(
        model_name="demo",
        messages=[{"role": "user", "content": "Question"}],
        top_k=23,
    )
    assert manager.scheduler.submit.call_args.kwargs["top_k"] == 23


def test_chat_submission_disables_budget_when_thinking_is_off(manager):
    manager.submit_request(
        model_name="demo",
        messages=[{"role": "user", "content": "Question"}],
        max_tokens=512,
        thinking=False,
    )

    assert manager.scheduler.submit.call_args.kwargs["reasoning_budget_tokens"] is None


def test_chat_submission_preserves_explicit_reasoning_budget(manager):
    manager.submit_request(
        model_name="demo",
        messages=[{"role": "user", "content": "Question"}],
        max_tokens=512,
        thinking=True,
        reasoning_budget_tokens=42,
    )

    assert manager.scheduler.submit.call_args.kwargs["reasoning_budget_tokens"] == 42


def test_text_submission_does_not_receive_chat_reasoning_budget(manager):
    manager.submit_request(
        model_name="demo",
        prompt="Plain completion",
        max_tokens=512,
    )

    assert manager.scheduler.submit.call_args.kwargs["reasoning_budget_tokens"] is None
