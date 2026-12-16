"""Model-family adapters for structured Tool-call protocols.

Adapters are selected from model metadata and normalize model-native envelopes
into the shared InferenceToolCall boundary. Ordinary JSON and Markdown text are
never treated as executable Tool calls.
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from vramd.inference.base import InferenceToolCall


_QWEN25_CODER_BLOCK = re.compile(r"<tools>\s*(.*?)\s*</tools>", re.DOTALL)


def detect_tool_call_protocol(model_path: object) -> str | None:
    """Select a registered protocol adapter from the model artifact identity."""
    if not isinstance(model_path, str) or not model_path.strip():
        return None
    artifact = Path(model_path).name.casefold().replace("_", "-")
    if "qwen2.5-coder" in artifact or "qwen2-5-coder" in artifact:
        return "qwen2_5_coder"
    return "native"


def _tool_function(tool: Mapping[str, Any]) -> Mapping[str, Any]:
    function = tool.get("function")
    return function if isinstance(function, Mapping) else tool


def prepare_qwen25_coder_messages(
    messages: Sequence[Mapping[str, Any]],
    tools: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Build the Qwen2.5-Coder <tools> protocol prompt and history."""
    definitions = []
    for tool in tools:
        if not isinstance(tool, Mapping):
            raise ValueError("Tool definitions must be objects.")
        function = _tool_function(tool)
        if not isinstance(function.get("name"), str) or not function["name"]:
            raise ValueError("Tool definitions require a function name.")
        definitions.append(dict(function))

    instruction = (
        "Available tools:\n"
        + json.dumps(definitions, ensure_ascii=False, separators=(",", ":"))
        + "\n\nWhen you need to call a tool, use <tools> tags like these examples:\n\n"
        "User: What's the weather in Tokyo?\n"
        "Assistant: <tools>\n"
        "{\"name\":\"example_tool\",\"arguments\":{\"city\":\"Tokyo\"}}\n"
        "</tools>\n\n"
        "User: How about in Paris and Berlin?\n"
        "Assistant: <tools>\n"
        "{\"name\":\"example_tool\",\"arguments\":{\"city\":\"Paris\"}}\n"
        "</tools>\n"
        "<tools>\n"
        "{\"name\":\"example_tool\",\"arguments\":{\"city\":\"Berlin\"}}\n"
        "</tools>"
    )

    result: list[dict[str, Any]] = []
    system_index = next(
        (index for index, item in enumerate(messages)
         if item.get("role") in {"system", "developer"}),
        None,
    )
    for message in messages:
        role = message.get("role")
        if role == "assistant" and isinstance(message.get("tool_calls"), Sequence):
            calls = []
            for call in message["tool_calls"]:
                function = call.get("function") if isinstance(call, Mapping) else None
                if not isinstance(function, Mapping):
                    raise ValueError("Assistant Tool history contains an invalid call.")
                arguments = function.get("arguments")
                try:
                    parsed_arguments = json.loads(arguments) if isinstance(arguments, str) else arguments
                except (json.JSONDecodeError, TypeError, RecursionError):
                    raise ValueError("Assistant Tool history contains invalid arguments.") from None
                if not isinstance(parsed_arguments, Mapping):
                    raise ValueError("Assistant Tool history arguments must be objects.")
                calls.append(
                    "<tools>\n"
                    + json.dumps(
                        {"name": function.get("name"), "arguments": dict(parsed_arguments)},
                        ensure_ascii=False,
                        separators=(",", ":"),
                    )
                    + "\n</tools>"
                )
            prefix = message.get("content")
            content = (str(prefix).strip() + "\n" if isinstance(prefix, str) and prefix.strip() else "")
            content += "\n".join(calls)
            result.append({"role": "assistant", "content": content})
            continue
        if role == "tool":
            content = message.get("content")
            if not isinstance(content, str):
                raise ValueError("Tool history results must be text.")
            result.append({
                "role": "tool",
                "tool_call_id": message.get("tool_call_id"),
                "content": "<tool_response>\n" + content + "\n</tool_response>",
            })
            continue
        result.append(dict(message))

    if system_index is None:
        result.insert(0, {"role": "system", "content": instruction})
    else:
        current = result[system_index].get("content")
        if not isinstance(current, str):
            raise ValueError("System instructions must be text for the Qwen2.5-Coder adapter.")
        result[system_index] = {
            **result[system_index],
            "content": current.rstrip() + "\n\n" + instruction,
        }
    return result


def parse_qwen25_coder_tool_calls(
    text: str,
    tools: Sequence[Mapping[str, Any]],
) -> tuple[str, tuple[InferenceToolCall, ...]]:
    """Parse only explicit <tools> envelopes; leave all unmarked text untouched."""
    matches = []
    for match in _QWEN25_CODER_BLOCK.finditer(text):
        prefix = text[:match.start()]
        fence_count = len(re.findall(r"(?m)^ *(?:`{3,}|~{3,})", prefix))
        if fence_count % 2 == 0 and prefix.count("`") % 2 == 0:
            matches.append(match)
    if not matches:
        return text, ()

    allowed_names = {
        str(_tool_function(tool).get("name"))
        for tool in tools
        if isinstance(tool, Mapping) and isinstance(_tool_function(tool).get("name"), str)
    }
    calls: list[InferenceToolCall] = []
    pieces: list[str] = []
    previous_end = 0
    try:
        for match in matches:
            pieces.append(text[previous_end:match.start()])
            payload = json.loads(match.group(1).strip())
            entries = payload if isinstance(payload, list) else [payload]
            if not entries or len(entries) > 16 or len(calls) + len(entries) > 16:
                return text, ()
            for entry in entries:
                if (
                    not isinstance(entry, Mapping)
                    or set(entry) not in (
                        {"name", "arguments"},
                        {"name", "parameters"},
                    )
                    or not isinstance(entry.get("name"), str)
                    or entry["name"] not in allowed_names
                ):
                    return text, ()
                # Qwen2.5-Coder checkpoints commonly emit "parameters"
                # in this envelope, while the documented example uses
                # "arguments". Normalize both at this model-family boundary.
                arguments = entry.get("arguments", entry.get("parameters"))
                if not isinstance(arguments, Mapping):
                    return text, ()
                calls.append(
                    InferenceToolCall(
                        id="qwen25-" + uuid.uuid4().hex,
                        name=entry["name"],
                        arguments=dict(arguments),
                    )
                )
            previous_end = match.end()
        pieces.append(text[previous_end:])
    except (json.JSONDecodeError, TypeError, ValueError, RecursionError):
        return text, ()
    return "".join(pieces).strip(), tuple(calls)
