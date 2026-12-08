"""Tests for bounded Chat reasoning generation policy."""

import pytest

from vramd.core.reasoning import calculate_reasoning_budget


@pytest.mark.parametrize(
    ("max_tokens", "reasoning_cap", "answer_reserve", "transition_reserve", "expected"),
    [
        (512, 256, 128, 8, 256),
        (1024, 256, 128, 8, 256),
        (512, 1024, 128, 8, 376),
        (512, 1024, 128, 32, 352),
        (256, 512, 128, 8, 120),
        (128, 512, 128, 8, 0),
        (64, 512, 128, 8, 0),
        (512, 0, 128, 8, 0),
    ],
)
def test_reasoning_budget_preserves_answer_and_transition_capacity(
    max_tokens, reasoning_cap, answer_reserve, transition_reserve, expected
):
    budget = calculate_reasoning_budget(
        max_tokens, reasoning_cap, answer_reserve, transition_reserve
    )
    assert budget == expected
    assert budget <= max(
        0, max_tokens - answer_reserve - transition_reserve
    )


@pytest.mark.parametrize(
    ("max_tokens", "reasoning_cap", "answer_reserve", "transition_reserve"),
    [
        (0, 100, 10, 8),
        (True, 100, 10, 8),
        (100, -1, 10, 8),
        (100, True, 10, 8),
        (100, 10, 0, 8),
        (100, 10, False, 8),
        (100, 10, 10, -1),
        (100, 10, 10, True),
    ],
)
def test_reasoning_budget_rejects_invalid_values(
    max_tokens, reasoning_cap, answer_reserve, transition_reserve
):
    with pytest.raises(ValueError):
        calculate_reasoning_budget(
            max_tokens, reasoning_cap, answer_reserve, transition_reserve
        )
