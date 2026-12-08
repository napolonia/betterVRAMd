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


def positive_int(value: str) -> int:
    """Parse a strictly positive integer for CLI limits and counts."""
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("value must be a positive integer.") from exc
    if parsed <= 0:
        raise argparse.ArgumentTypeError("value must be a positive integer.")
    return parsed
