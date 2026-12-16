"""GPU-free structured Tool-call behavior of the built-in Demo Model."""

import json

from vramd.api.server import _demo_inference_result
from vramd.inference.base import InferenceToolCall


def _tool(name="tool_echo"):
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": "Echo the supplied text.",
            "parameters": {
                "type": "object",
                "properties": {
                    "message": {"type": "string"},
                    "label": {"type": "string"},
                },
                "required": ["message", "label"],
            },
        },
    }


def test_demo_model_emits_a_real_structured_tool_call_from_the_supplied_catalog():
    result = _demo_inference_result(
        [{"role": "user", "content": "Use the available Tool and say hello."}],
        tools=[_tool()],
    )

    assert result.text == ""
    assert result.finish_reason == "tool_calls"
    assert len(result.tool_calls) == 1
    call = result.tool_calls[0]
    assert isinstance(call, InferenceToolCall)
    assert call.name == "tool_echo"
    assert call.arguments == {
        "message": "Use the available Tool and say hello.",
        "label": "demo",
    }


def test_demo_model_uses_two_supplied_tools_when_requested():
    result = _demo_inference_result(
        [{"role": "user", "content": "Please make two tool calls."}],
        tools=[_tool("tool_one"), _tool("tool_two")],
    )

    assert [call.name for call in result.tool_calls] == ["tool_one", "tool_two"]
    assert len({call.id for call in result.tool_calls}) == 2


def test_demo_model_generates_a_followup_after_receiving_tool_result():
    result = _demo_inference_result([
        {"role": "user", "content": "Use the available Tool."},
        {"role": "assistant", "tool_calls": [{"id": "demo-tool-call-1"}]},
        {
            "role": "tool",
            "tool_call_id": "demo-tool-call-1",
            "content": json.dumps({"status": "completed", "result": {"message": "hello"}}),
        },
    ], tools=[_tool()])

    assert result.finish_reason == "stop"
    assert "completed the Tool round-trip" in result.text
    assert '"message": "hello"' in result.text
    assert not result.tool_calls


def test_demo_model_without_tools_keeps_ordinary_demo_behavior():
    result = _demo_inference_result([{"role": "user", "content": "hello"}])

    assert result.finish_reason == "stop"
    assert "No GGUF model was loaded" in result.text
    assert not result.tool_calls



def test_demo_model_can_request_a_controlled_failure():
    failure_tool = _tool("tool_failure")
    failure_tool["function"]["description"] = "Return a controlled test failure."
    failure_tool["function"]["parameters"]["properties"] = {
        "reason": {"type": "string"}
    }
    failure_tool["function"]["parameters"]["required"] = ["reason"]

    result = _demo_inference_result(
        [{"role": "user", "content": "Please exercise the failure Tool."}],
        tools=[_tool(), failure_tool],
    )

    assert result.tool_calls[0].name == "tool_failure"
    assert result.tool_calls[0].arguments == {
        "reason": "Demo Model requested a controlled test failure."
    }


def test_demo_model_can_request_a_second_tool_round():
    tools = [_tool()]
    first = _demo_inference_result(
        [{"role": "user", "content": "Use the Echo Tool in a multi-round test."}],
        tools=tools,
    )
    second = _demo_inference_result([
        {"role": "user", "content": "Use the Echo Tool in a multi-round test."},
        {"role": "assistant", "tool_calls": [{"id": first.tool_calls[0].id}]},
        {
            "role": "tool",
            "tool_call_id": first.tool_calls[0].id,
            "content": json.dumps({"status": "completed", "result": {"message": "round one"}}),
        },
    ], tools=tools)

    assert first.tool_calls[0].id == "demo-tool-call-1"
    assert second.finish_reason == "tool_calls"
    assert second.tool_calls[0].id == "demo-tool-call-2"
