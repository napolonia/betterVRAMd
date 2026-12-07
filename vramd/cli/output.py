"""Shared, dependency-free terminal output helpers for the betterVRAMd CLI."""

from __future__ import annotations

import json
import sys
from collections.abc import Mapping, Sequence
from typing import Any, TextIO


def _display_value(value: Any) -> str:
    if value is None:
        return "None"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, Mapping):
        return f"{len(value)} entries"
    if isinstance(value, (list, tuple, set)):
        if not value:
            return "None"
        return ", ".join(str(item) for item in value)
    return str(value)


def render_panel(title: str, values: Mapping[str, Any]) -> str:
    """Render a mapping as readable ASCII panels, including nested sections."""
    lines: list[str] = []
    sections: list[tuple[str, list[tuple[str, Any]]]] = []
    scalar_rows: list[tuple[str, Any]] = []

    for key, value in values.items():
        if isinstance(value, Mapping):
            if scalar_rows:
                sections.append(("", scalar_rows))
                scalar_rows = []
            sections.append((str(key), list(value.items())))
        else:
            scalar_rows.append((str(key), value))
    if scalar_rows:
        sections.append(("", scalar_rows))

    rendered_sections: list[list[str]] = []
    for section_name, rows in sections:
        block: list[str] = []
        if section_name:
            block.append(f"[ {section_name.replace('_', ' ').title()} ]")
        if rows:
            width = max(len(key.replace("_", " ").title()) for key, _ in rows)
            for key, value in rows:
                label = key.replace("_", " ").title()
                block.append(f"{label:<{width}} : {_display_value(value)}")
        rendered_sections.append(block)

    content_width = max(
        [len(title), *(len(line) for block in rendered_sections for line in block)],
        default=len(title),
    )
    border = "+" + "-" * (content_width + 2) + "+"
    lines.extend((border, f"| {title:<{content_width}} |", border))
    for index, block in enumerate(rendered_sections):
        if index:
            lines.append("|" + " " * (content_width + 2) + "|")
        for line in block:
            lines.append(f"| {line:<{content_width}} |")
    lines.append(border)
    return "\n".join(lines)


def emit(
    value: Any,
    *,
    title: str = "betterVRAMd",
    json_output: bool = False,
    stream: TextIO | None = None,
) -> None:
    """Write JSON for automation or an ASCII panel for interactive use."""
    output = stream or sys.stdout
    if json_output:
        print(json.dumps(value, indent=2, ensure_ascii=False, default=str), file=output)
        return
    if isinstance(value, Mapping):
        print(render_panel(title, value), file=output)
    elif isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        if not value:
            print("(no entries)", file=output)
        else:
            for index, item in enumerate(value, start=1):
                if isinstance(item, Mapping):
                    print(render_panel(f"{title} #{index}", item), file=output)
                else:
                    print(item, file=output)
    elif value is not None:
        print(value, file=output)
