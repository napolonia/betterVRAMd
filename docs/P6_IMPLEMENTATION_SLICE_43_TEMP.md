# P6 Implementation Slice 43: Model-Family Tool Protocols and Persistent Context

**Status:** Implemented; focused automated tests user-validated; live model acceptance pending  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** Slice 42, Live Tool Approval Pause Rendering

## Findings

Two independent defects were identified:

1. Qwen2.5-Coder was being prompted with the generic Qwen2.5 `<tool_call>` format. Its observed response was fenced JSON with `finish_reason="stop"`, not a structured call. The native parser correctly refused to execute it.
2. Tool-call and Tool-result protocol messages existed only in the active request/approval continuation. A later turn in the same saved conversation rebuilt history from visible user/assistant messages and lost the earlier Tool protocol messages.

## Implementation

### Qwen2.5-Coder protocol adapter

- Added `vramd/inference/tool_protocols.py` as a model-family adapter registry.
- Detects Qwen2.5-Coder from the worker-reported model artifact path. Other models remain on the native llama.cpp chat-template/parser path.
- Injects Qwen2.5-Coder's few-shot `<tools>...</tools>` protocol and the active Tool definitions into the system message. It does not send the incompatible native Tool template instructions for this adapter.
- Reconstructs earlier assistant Tool calls as `<tools>` envelopes and Tool results as `<tool_response>` content.
- Parses only explicit `<tools>` envelopes, with a known function name and an object-valued arguments field. Unknown names, malformed blocks, unmarked JSON, fenced JSON, and markers inside Markdown code are returned as ordinary text.
- Holds content streaming until the protocol envelope has been separated from ordinary assistant text. Reasoning events remain independently streamable.
- Normalized calls still enter the existing shared `InferenceToolCall` pipeline, then normal schema validation, authorization, approval, execution, and continuation.

### SSE Tool metadata preservation

- The streaming client previously replaced its saved choice with each new choice chunk. A later finish chunk could therefore discard earlier choice-level `tool_results`, `tool_rounds`, `tool_loop_status`, and incomplete markers before the chat UI processed them.
- The SSE consumer now accumulates those metadata fields while retaining the latest content/finish fields.
- Added a regression test where the approval metadata arrives before a later finish chunk.

### Saved conversation Tool context

- Added schema v12 column `messages.tool_protocol_json`.
- Persist validated assistant Tool-call and matching Tool-result messages against the originating user turn.
- Restore protocol messages immediately after their originating user message and before the final assistant response when preparing later turns.
- Preserve earlier Tool context when branching conversations; clear the edited turn's stale Tool context.
- Persist the protocol tail after a completed Tool loop, including after an approved continuation.

## Security boundaries

- No plain JSON or Markdown-fence execution fallback.
- Parser accepts only the registered Qwen2.5-Coder envelope and only names from the active Tool catalog.
- Existing API dispatch still performs argument-schema validation and authorization.
- No change to plugin permission scopes, approvals, or sandbox enforcement.
- Other model families continue through llama.cpp's native parser.

## Focused validation

- `.venv/bin/python -m pytest tests/test_llama_cpp_chat.py -q`
- `.venv/bin/python -m pytest tests/test_manager_tool_capabilities.py -q`
- `.venv/bin/python -m pytest tests/test_conversation_database.py -q`
- `.venv/bin/python -m pytest tests/test_api_server.py -k queued_conversation_context -q`
- `.venv/bin/python -m pytest tests/test_plugin_chat_tool_loop.py -q`
- `node --check vramd/web/app.js`
- `node --test tests/test_streaming.js`
- `node --test tests/test_webui_toolbox.js`

## Acceptance

- [x] Qwen2.5-Coder uses a model-family-specific prompt/parser instead of the incompatible generic template protocol.
- [x] Fenced JSON remains non-executable.
- [x] Prior Tool calls/results are restored for later turns in the same conversation.
- [x] Approved continuation results are persisted for subsequent turns.
- [x] Other model families retain native parser handling.
- [x] User validates the focused suites: 55 llama.cpp tests, 6 manager capability tests, 53 conversation database tests, 1 queued-context API test, 8 plugin chat-loop tests, 84 streaming tests, and the reported Toolbox suite all passed.
- [ ] User confirms Qwen2.5-Coder produces a live approval card and a final answer without refreshing.
- [ ] User repeats the same test in an existing conversation.
- [ ] Qwen3-VL native compatibility is tested separately.
