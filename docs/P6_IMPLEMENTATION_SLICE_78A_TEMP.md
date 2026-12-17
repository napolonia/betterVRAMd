# P6 Implementation Slice 78A: Activate native Worker turns for Tool-enabled chats

**Status:** Implemented; awaiting user validation.  
**Branch:** `vmm-sleep-wake`

## Scope

Select the Worker-owned logical model-turn path for queued chats only when the request has a non-empty, request-scoped Tool catalog.

## Changes

- `_run_queued_stream` sets `native_model_turn=True` when an admitted Tool catalog contains definitions.
- The selection is applied before both normal queued submissions and retry submissions, keeping both on the same Worker-owned turn path.
- The existing Tool definitions remain request-scoped and are passed to the Scheduler with the native-turn flag.
- Chats without active Tool definitions are unchanged. Demo submission remains on its existing mock path.

## Focused validation

```bash
.venv/bin/python -m pytest -q tests/test_plugin_chat_tool_delivery.py
.venv/bin/python -m pytest -q tests/test_plugin_chat_tool_loop_integration.py
.venv/bin/python -m compileall -q vramd/api/server.py
```

