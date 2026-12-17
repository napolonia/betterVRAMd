# P6 Implementation Slice 78B: Route persistent chats through Worker-owned turns

**Status:** Implemented; awaiting user validation.  
**Branch:** `vmm-sleep-wake`  
**Architecture reference:** `docs/P6_ARCHITECTURE_ADDENDUM_TEMP.md`

## Scope

Extend native Worker-owned turn activation from Tool-enabled persistent chats to every persistent queued chat, including ordinary text chats with no Tool catalog.

The Demo model remains on its separate functional-test submission path.

## Changes

- `_run_queued_stream` now marks persistent chat-message submissions as `native_model_turn=True`, independent of whether a Tool catalog is present.
- Request-scoped Tool definitions are still attached only when the catalog contains definitions.
- The same activation option is applied to the retry/submit-operation path and the ordinary Manager submission path.
- Prompt/completion requests are not switched by this chat-only selection.
- The Demo model is explicitly excluded and keeps its existing functional-test path.
- Added a regression assertion that an ordinary persistent chat without selected Tools is submitted as a native Worker-owned turn.

## Why

The architecture addendum assigns the complete logical model turn to the Worker, not only Tool-enabled turns. Tool definitions are optional inputs to a chat turn; their presence must not determine who owns inference lifecycle and completion.

## Focused validation

```bash
.venv/bin/python -m pytest -q tests/test_plugin_chat_tool_loop_integration.py
.venv/bin/python -m compileall -q vramd/api/server.py
```

## Boundary

This slice changes queued persistent chat activation and its regression coverage. It does not change the separate Demo path, prompt/completion requests, Toolbox execution, or Scheduler queue/Sleep policy. Real native Worker acceptance remains necessary after the focused tests pass.
