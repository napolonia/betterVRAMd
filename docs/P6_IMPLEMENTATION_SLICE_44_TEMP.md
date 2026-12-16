# P6 Implementation Slice 44 — Tool-call interoperability and final-answer streaming

Date: 2026-12-16

## Problem evidence

Live Qwen2.5-Coder output used the model-family `<tools>` envelope and a `parameters` member, while the adapter accepted only `arguments`. The call was therefore left as assistant text and never dispatched.

Live Qwen2.5-0.5B-Instruct output produced a native structured Tool call and the mock fixture completed. The server then submitted follow-up inference, but the Tool loop supplied a no-op token callback. The follow-up model's final answer chunks were discarded, leaving the client with the tool result and an incomplete/no-final-answer state.

## Changes

1. Qwen2.5-Coder parser accepts exactly one of `arguments` or `parameters`, validates the active catalog name and mapping-shaped arguments, then normalizes to `InferenceToolCall.arguments`. Payloads containing both aliases are rejected.
2. `_run_chat_tool_loop` now accepts the original stream's token callback.
3. Follow-up inference forwards generated tokens through that callback instead of a no-op.
4. The normal chat streaming endpoint connects its `emit_token` callback to the Tool loop.
5. Added parser regression coverage for the actual Coder payload and token-forwarding regression coverage for the post-tool answer path.

## Scope and safety

No changes to action authorization, approval requirements, plugin sandboxing, tool catalog ownership, or scheduler execution semantics. Only validated structured calls enter dispatch. Tool result and final assistant text remain part of the same original response.

## Focused validation

```bash
.venv/bin/python -m pytest tests/test_llama_cpp_chat.py -q
.venv/bin/python -m pytest tests/test_plugin_chat_tool_loop.py -q
.venv/bin/python -m pytest tests/test_api_server.py -k 'tool or chat' -q
```

Status: implementation committed; user validation pending.
