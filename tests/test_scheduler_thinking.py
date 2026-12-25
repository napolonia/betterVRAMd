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


def test_scheduler_preserves_top_k_and_rejects_invalid_values(scheduler):
    request = scheduler.submit(
        model_name="reasoning",
        messages=[{"role": "user", "content": "Question"}],
        top_k=23,
    )
    assert request.top_k == 23

    for value in (True, -1, 1.5, "20"):
        with pytest.raises(ValueError, match="top_k must be a non-negative integer"):
            scheduler.submit(
                model_name="reasoning",
                messages=[{"role": "user", "content": "Question"}],
                top_k=value,
            )


def test_scheduler_preserves_explicit_thinking_mode(scheduler):
    request = scheduler.submit(
        model_name="reasoning",
        messages=[{"role": "user", "content": "Question"}],
        thinking=True,
    )

    assert request.thinking is True


@pytest.mark.parametrize("value", ["yes", 1, 0])
def test_scheduler_rejects_non_boolean_thinking_values(scheduler, value):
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


def test_scheduler_marks_native_model_turn_and_assigns_turn_identity(scheduler):
    request = scheduler.submit(
        model_name="reasoning",
        messages=[{"role": "user", "content": "Question"}],
        native_model_turn=True,
    )

    assert request.native_model_turn is True
    assert isinstance(request.turn_id, str)
    assert request.turn_id.startswith("turn-")
    assert scheduler.get_request(request.request_id).turn_id == request.turn_id



def test_scheduler_retains_structured_messages_for_native_plain_chat(scheduler):
    messages = [{"role": "user", "content": "Question"}]

    request = scheduler.submit(
        model_name="reasoning",
        messages=messages,
        native_model_turn=True,
    )

    assert request.structured_messages == ({"role": "user", "content": "Question"},)
    assert request.messages == (("user", "Question"),)


def test_scheduler_rejects_native_model_turn_for_plain_prompt(scheduler):
    with pytest.raises(ValueError, match="require chat messages"):
        scheduler.submit(
            model_name="reasoning",
            prompt="Question",
            native_model_turn=True,
        )


def test_scheduler_rejects_non_boolean_native_model_turn(scheduler):
    with pytest.raises(TypeError, match="native_model_turn must be a boolean"):
        scheduler.submit(
            model_name="reasoning",
            messages=[{"role": "user", "content": "Question"}],
            native_model_turn="yes",
        )
