"""Tests for bounded Chat reasoning generation policy."""

import pytest

from vramd.core.reasoning import calculate_reasoning_budget


@pytest.mark.parametrize(
    ("max_tokens", "reasoning_cap", "answer_reserve", "expected"),
    [
        (512, 256, 128, 256),
        (1024, 256, 128, 256),
        (512, 1024, 128, 384),
        (256, 512, 128, 128),
        (128, 512, 128, 0),
        (64, 512, 128, 0),
        (512, 0, 128, 0),
    ],
)
def test_reasoning_budget_never_consumes_reserved_answer_capacity(
    max_tokens, reasoning_cap, answer_reserve, expected
):
    assert calculate_reasoning_budget(
        max_tokens, reasoning_cap, answer_reserve
    ) == expected
    assert calculate_reasoning_budget(
        max_tokens, reasoning_cap, answer_reserve
    ) <= max_tokens - min(max_tokens, answer_reserve)


@pytest.mark.parametrize(
    ("max_tokens", "reasoning_cap", "answer_reserve"),
    [
        (0, 100, 10),
        (True, 100, 10),
        (100, -1, 10),
        (100, True, 10),
        (100, 10, 0),
        (100, 10, False),
    ],
)
def test_reasoning_budget_rejects_invalid_values(
    max_tokens, reasoning_cap, answer_reserve
):
    with pytest.raises(ValueError):
        calculate_reasoning_budget(max_tokens, reasoning_cap, answer_reserve)
