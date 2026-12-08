"""Chat reasoning-budget policy helpers."""

from __future__ import annotations


def calculate_reasoning_budget(
    max_tokens: int,
    reasoning_budget_tokens: int,
    answer_reserve_tokens: int,
    transition_reserve_tokens: int = 8,
) -> int:
    """Return a reasoning cap that leaves answer capacity inside max_tokens.

    The result is a subdivision of the caller's total generation allowance.
    It never increases max_tokens, and a small generation allowance can reduce
    the reasoning budget to zero so the model can enter its answer phase
    immediately.
    """
    for name, value, minimum in (
        ("max_tokens", max_tokens, 1),
        ("reasoning_budget_tokens", reasoning_budget_tokens, 0),
        ("answer_reserve_tokens", answer_reserve_tokens, 1),
        ("transition_reserve_tokens", transition_reserve_tokens, 0),
    ):
        if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
            raise ValueError(f"{name} must be an integer greater than or equal to {minimum}.")

    return min(
        reasoning_budget_tokens,
        max(0, max_tokens - answer_reserve_tokens - transition_reserve_tokens),
    )
