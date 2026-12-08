import argparse


def parse_gpu_policy(value: str) -> str | float:
    if value in {"auto", "off", "max"}:
        return value

    try:
        ratio = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            "GPU policy must be auto, off, max, or a ratio from 0 to 1."
        ) from exc

    if not 0 <= ratio <= 1:
        raise argparse.ArgumentTypeError(
            "GPU ratio must be between 0 and 1."
        )

    return ratio


def int_at_least(value: str, minimum: int) -> int:
    """Parse an integer constrained to a minimum value."""
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"value must be an integer greater than or equal to {minimum}."
        ) from exc
    if parsed < minimum:
        raise argparse.ArgumentTypeError(
            f"value must be an integer greater than or equal to {minimum}."
        )
    return parsed


def positive_int(value: str) -> int:
    """Parse a strictly positive integer for CLI limits and counts."""
    return int_at_least(value, 1)


def context_size_int(value: str) -> int:
    """Parse a context size at or above the application's 512-token minimum."""
    return int_at_least(value, 512)
