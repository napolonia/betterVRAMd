"""Tests for request-scoped chat thinking options."""

from types import SimpleNamespace

import pytest

from vramd.core.scheduler import InferenceScheduler


@pytest.fixture
def scheduler():
    return InferenceScheduler(SimpleNamespace(
        scheduler_enabled=True,
        queue_enabled=True,
        max_queue_size=8,
        priority_enabled=True,
        scheduler_history_limit=32,
    ))


def test_scheduler_preserves_explicit_thinking_mode(scheduler):
    request = scheduler.submit(
        model_name="reasoning",
        messages=[{"role": "user", "content": "Question"}],
        thinking=True,
    )

    assert request.thinking is True


@pytest.mark.parametrize("value", ["yes", 1, 0, None])
def test_scheduler_rejects_non_boolean_thinking_values(scheduler, value):
    if value is None:
        pytest.skip("None means use the model's default template behavior.")
    with pytest.raises(TypeError, match="thinking must be a boolean"):
        scheduler.submit(
            model_name="reasoning",
            messages=[{"role": "user", "content": "Question"}],
            thinking=value,
        )


def test_scheduler_rejects_thinking_mode_for_plain_prompt(scheduler):
    with pytest.raises(ValueError, match="only for chat messages"):
        scheduler.submit(
            model_name="reasoning",
            prompt="Question",
            thinking=True,
        )
