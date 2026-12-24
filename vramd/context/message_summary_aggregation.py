"""Deterministic aggregation of persisted per-message Context summaries."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any


_SECTIONS = ("CONTEXT", "RETAIN", "OPEN")
_SECTION_HEADINGS = frozenset(_SECTIONS)
_BULLET_PREFIX = re.compile(r"^(?:[-*+]\s+|\d+\.\s+)")


def parse_message_summary(summary: str) -> dict[str, Any]:
    """Parse the stored per-message summary format without invoking a model."""
    if not isinstance(summary, str) or not summary.strip():
        raise ValueError("A per-message summary must contain text.")

    sections: dict[str, list[str]] = {name: [] for name in _SECTIONS}
    current = "CONTEXT"
    for raw_line in summary.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        heading, separator, remainder = line.partition(":")
        normalized_heading = heading.strip().upper()
        if normalized_heading in _SECTION_HEADINGS:
            current = normalized_heading
            line = remainder.strip() if separator else ""
            if not line:
                continue
        elif line.upper() in _SECTION_HEADINGS:
            current = line.upper()
            continue

        line = _BULLET_PREFIX.sub("", line).strip()
        if line:
            sections[current].append(" ".join(line.split()))

    context = " ".join(sections["CONTEXT"]).strip()
    if not context:
        raise ValueError("A per-message summary must contain CONTEXT.")

    return {
        "context": context,
        "retain": tuple(sections["RETAIN"]),
        "open": tuple(sections["OPEN"]),
    }


def build_aggregated_message_summary_context(
    entries: Sequence[Mapping[str, Any]],
) -> str:
    """Render ordered message-summary entries as three independent sections."""
    if not isinstance(entries, Sequence) or isinstance(entries, (str, bytes)):
        raise ValueError("Aggregated summary entries must be a sequence.")

    sections: dict[str, list[str]] = {name: [] for name in _SECTIONS}
    for entry in entries:
        if not isinstance(entry, Mapping):
            raise ValueError("Aggregated summary entries must be mappings.")
        ordinal = entry.get("ordinal")
        if isinstance(ordinal, bool) or not isinstance(ordinal, int) or ordinal < 1:
            raise ValueError("Aggregated summary entry ordinal is invalid.")

        context = entry.get("context")
        if not isinstance(context, str) or not context.strip():
            context = "No summary available."
        sections["CONTEXT"].append(f"#{ordinal} {' '.join(context.split())}")

        for section, key in (("RETAIN", "retain"), ("OPEN", "open")):
            values = entry.get(key, ())
            if not isinstance(values, Sequence) or isinstance(values, (str, bytes)):
                raise ValueError(f"Aggregated {section} values must be a sequence.")
            normalized = [
                " ".join(value.split())
                for value in values
                if isinstance(value, str) and value.strip()
            ]
            if normalized:
                sections[section].append(f"#{ordinal} {'; '.join(normalized)}")

    return "\n\n".join(
        f"{section}:\n" + "\n".join(sections[section])
        for section in _SECTIONS
    )
