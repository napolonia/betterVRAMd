"""Regression tests for the Qwen2.5-Coder structured Tool protocol."""

from vramd.inference.tool_protocols import (
    detect_tool_call_protocol,
    parse_qwen25_coder_tool_calls,
    prepare_qwen25_coder_messages,
)


TOOLS = [{
    "type": "function",
    "function": {
        "name": "tool_echo",
        "description": "Echo a message",
        "parameters": {
            "type": "object",
            "properties": {"message": {"type": "string"}},
            "required": ["message"],
        },
    },
}]


def test_detects_qwen25_coder_from_worker_model_path():
    assert detect_tool_call_protocol("/models/Qwen2.5-Coder-3B-Instruct.gguf") == "qwen2_5_coder"
    assert detect_tool_call_protocol("/models/Qwen3-4B-Instruct.gguf") == "native"


def test_adapter_adds_model_native_tools_instruction_to_system_message():
    messages = prepare_qwen25_coder_messages(
        [{"role": "user", "content": "Echo hello"}],
        TOOLS,
    )

    assert messages[0]["role"] == "system"
    assert "Available tools:" in messages[0]["content"]
    assert '"name":"tool_echo"' in messages[0]["content"]
    assert "<tools>" in messages[0]["content"]
    assert messages[1] == {"role": "user", "content": "Echo hello"}


def test_parser_accepts_only_explicit_qwen_tool_envelopes():
    content, calls = parse_qwen25_coder_tool_calls(
        '<tools>{"name":"tool_echo","arguments":{"message":"hello"}}</tools>',
        TOOLS,
    )

    assert content == ""
    assert len(calls) == 1
    assert calls[0].name == "tool_echo"
    assert calls[0].arguments == {"message": "hello"}


def test_parser_accepts_qwen_parameters_alias():
    content, calls = parse_qwen25_coder_tool_calls(
        '<tools>{"name":"tool_echo","parameters":{"message":"hello"}}</tools>',
        TOOLS,
    )

    assert content == ""
    assert len(calls) == 1
    assert calls[0].arguments == {"message": "hello"}


def test_parser_does_not_execute_fenced_json_or_unmarked_text():
    fenced = ' ```json\n{"name":"tool_echo","arguments":{"message":"hello"}}\n``` '
    content, calls = parse_qwen25_coder_tool_calls(fenced, TOOLS)
    assert content == fenced
    assert calls == ()

    plain = '{"name":"tool_echo","arguments":{"message":"hello"}}'
    content, calls = parse_qwen25_coder_tool_calls(plain, TOOLS)
    assert content == plain
    assert calls == ()
