"""Shared, dependency-free terminal output helpers for the betterVRAMd CLI."""

from __future__ import annotations

import json
import sys
from collections.abc import Mapping, Sequence
from dataclasses import asdict, is_dataclass
from enum import Enum
from pathlib import Path
from typing import Any, TextIO


def _to_data(value: Any) -> Any:
    if is_dataclass(value) and not isinstance(value, type):
        return _to_data(asdict(value))
    if isinstance(value, Mapping):
        return {str(key): _to_data(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_to_data(item) for item in value]
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, Path):
        return str(value)
    return value


def _display_value(value: Any) -> str:
    value = _to_data(value)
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


def render_table(rows: Sequence[Mapping[str, Any]], title: str = "Results") -> str:
    """Render a sequence of mappings as a compact ASCII table."""
    if not rows:
        return "(no entries)"
    columns = list(dict.fromkeys(str(key) for row in rows for key in row))
    headers = [column.replace("_", " ").title() for column in columns]
    values = [[_display_value(row.get(column)) for column in columns] for row in rows]
    widths = [
        max(len(headers[index]), *(len(row[index]) for row in values))
        for index in range(len(columns))
    ]

    def line(left: str, middle: str, right: str) -> str:
        return left + middle.join("-" * (width + 2) for width in widths) + right

    def cells(items: Sequence[str]) -> str:
        return "| " + " | ".join(
            f"{item:<{widths[index]}}" for index, item in enumerate(items)
        ) + " |"

    output = [title, line("+", "+", "+"), cells(headers), line("+", "+", "+")]
    output.extend(cells(row) for row in values)
    output.append(line("+", "+", "+"))
    return "\n".join(output)


def emit(
    value: Any,
    *,
    title: str = "betterVRAMd",
    json_output: bool = False,
    stream: TextIO | None = None,
) -> None:
    """Write JSON for automation or an ASCII panel for interactive use."""
    output = stream or sys.stdout
    value = _to_data(value)
    if json_output:
        print(json.dumps(value, indent=2, ensure_ascii=False, default=str), file=output)
        return
    if isinstance(value, Mapping):
        print(render_panel(title, value), file=output)
    elif isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        if not value:
            print("(no entries)", file=output)
        elif all(isinstance(item, Mapping) for item in value):
            print(render_table(value, title=title), file=output)
        else:
            for item in value:
                if isinstance(item, Mapping):
                    print(render_panel(title, item), file=output)
                else:
                    print(item, file=output)
    elif value is not None:
        print(value, file=output)


def add_output_options(parser, *, json_output: bool = False) -> None:
    """Add consistent output switches to a command parser."""
    if json_output:
        parser.add_argument(
            "--json",
            action="store_true",
            help="Emit machine-readable JSON instead of human-readable output.",
        )
    parser.add_argument(
        "--no-color",
        action="store_true",
        help="Disable terminal colors (plain output is the default).",
    )
