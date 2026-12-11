"""Shared, dependency-free terminal output helpers for the betterVRAMd CLI."""

from __future__ import annotations

import json
import os
import re
import shutil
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
    if isinstance(value, set):
        return [_to_data(item) for item in sorted(value, key=lambda item: str(item))]
    if isinstance(value, (list, tuple)):
        return [_to_data(item) for item in value]
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, Path):
        return str(value)
    return value


def _humanize_label(value: str) -> str:
    """Title-case labels while retaining common technical abbreviations."""
    label = value.replace("_", " ").title()
    replacements = {
        "Ram": "RAM", "Vram": "VRAM", "Mib": "MiB", "Gib": "GiB",
        "Gpu": "GPU", "Cpu": "CPU", "Kv": "KV", "Json": "JSON",
        "Id": "ID", "Gguf": "GGUF",
    }
    pattern = r"\\b(" + "|".join(replacements) + r")\\b"
    return re.sub(pattern, lambda match: replacements[match.group(0)], label)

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
            width = max(len(_humanize_label(key)) for key, _ in rows)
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


def render_table(
    rows: Sequence[Mapping[str, Any]],
    title: str = "Results",
    *,
    width: int | None = None,
) -> str:
    """Render mapping rows as an aligned ASCII table.

    When attached to a terminal, long columns are shortened to fit its width.
    Redirected output remains untruncated and stable for logs and scripts.
    """
    if not rows:
        return "(no entries)"
    columns = list(dict.fromkeys(str(key) for row in rows for key in row))
    headers = [_humanize_label(column) for column in columns]
    values = [[_display_value(row.get(column)) for column in columns] for row in rows]
    widths = [
        max(len(headers[index]), *(len(row[index]) for row in values))
        for index in range(len(columns))
    ]

    if width is None and getattr(sys.stdout, "isatty", lambda: False)():
        width = shutil.get_terminal_size((120, 24)).columns
    if width is not None:
        # "| " + " | ".join(cells) + " |" consumes 3 chars per column plus
        # one final border. Keep at least one visible character per cell.
        available = max(len(columns) + 1, width - (3 * len(columns) + 1))
        while sum(widths) > available:
            candidates = [index for index, cell_width in enumerate(widths) if cell_width > 1]
            if not candidates:
                break
            widest = max(candidates, key=lambda index: widths[index])
            widths[widest] -= 1

    def fit(value: str, cell_width: int) -> str:
        if len(value) <= cell_width:
            return value
        if cell_width == 1:
            return "…"
        return value[: cell_width - 1] + "…"

    fitted_headers = [fit(value, widths[index]) for index, value in enumerate(headers)]
    fitted_values = [
        [fit(value, widths[index]) for index, value in enumerate(row)]
        for row in values
    ]
    table_width = sum(widths) + 3 * len(columns) + 1
    display_title = fit(title, max(1, table_width))

    def line(left: str, middle: str, right: str) -> str:
        return left + middle.join("-" * (cell_width + 2) for cell_width in widths) + right

    def cells(items: Sequence[str]) -> str:
        return "| " + " | ".join(
            f"{item:<{widths[index]}}" for index, item in enumerate(items)
        ) + " |"

    output = [display_title, line("+", "+", "+"), cells(fitted_headers), line("+", "+", "+")]
    output.extend(cells(row) for row in fitted_values)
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
        print(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False, default=str), file=output)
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



class LifecycleReporter:
    """Report lifecycle progress in-place, with optional terminal emphasis."""

    def __init__(
        self,
        stream: TextIO | None = None,
        *,
        enabled: bool = True,
        color: bool | None = None,
    ) -> None:
        self.stream = stream or sys.stderr
        self.enabled = enabled
        self._interactive = bool(
            getattr(self.stream, "isatty", lambda: False)()
        )
        self._color = self._interactive and color is not False and (
            color is True
            or (
                "NO_COLOR" not in os.environ
                and os.environ.get("TERM", "").lower() != "dumb"
            )
        )
        self._line_width = 0

    def update(self, stage: str, message: str) -> None:
        if not self.enabled:
            return
        line = f"[{stage}] {message}"
        if self._interactive:
            line = f"◆ [{stage.upper()}] {message}"
            padding = max(0, self._line_width - len(line))
            display_line = f"\x1b[1;96m{line}\x1b[0m" if self._color else line
            print("\r" + display_line + (" " * padding), end="", file=self.stream, flush=True)
            self._line_width = max(self._line_width, len(line))
        else:
            print(line, file=self.stream, flush=True)

    def finish(self) -> None:
        if self.enabled and self._interactive and self._line_width:
            print(file=self.stream, flush=True)
            self._line_width = 0


class InferenceStream:
    """Render explicit model-emitted reasoning and answer deltas separately."""

    separator = ""

    def __init__(
        self,
        *,
        content_title: str = "Response",
        stream: TextIO | None = None,
        quiet: bool = False,
    ) -> None:
        self.stream = stream or sys.stdout
        self.content_title = content_title
        self.quiet = quiet
        self._section: str | None = None

    def on_token(self, value: str) -> None:
        self.on_event("content", value)

    def on_event(self, channel: str, value: str) -> None:
        if not isinstance(value, str) or not value:
            return
        if channel == "thinking":
            title = "Reasoning"
        elif channel == "content":
            title = self.content_title
        else:
            return

        if title != self._section:
            if self._section is not None:
                print(file=self.stream)
            print(f"{title}:", file=self.stream)
            self._section = title
        print(value, end="", file=self.stream, flush=True)

    def finish(self, result: Any = None) -> None:
        # Non-streaming or legacy backends may only populate the final result.
        # Use it only when no deltas were emitted, avoiding duplicate output.
        if self._section is None and result is not None:
            reasoning = getattr(result, "reasoning_text", "")
            content = getattr(result, "text", "")
            if reasoning:
                self.on_event("thinking", reasoning)
            if content:
                self.on_event("content", content)
        if self._section is not None:
            print(file=self.stream)
            self._section = None


def add_output_options(parser, *, json_output: bool = False) -> None:
    """Add consistent output switches to a command parser."""
    if json_output:
        parser.add_argument(
            "--json",
            action="store_true",
            help="Emit machine-readable JSON instead of human-readable output.",
        )
