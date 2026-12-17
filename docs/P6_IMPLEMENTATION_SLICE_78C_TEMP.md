# P6 Implementation Slice 78C: Retire API-side continuation for persistent chats

**Status:** Implemented; awaiting user validation.  
**Branch:** `vmm-sleep-wake`  
**Architecture reference:** `docs/P6_ARCHITECTURE_ADDENDUM_TEMP.md`

## Scope

Stop invoking the API server's legacy iterative model/Tool continuation loop for persistent queued chats. These chats now enter the native Worker-owned turn path from Slice 78B.

## Changes

- Persistent queued chats (excluding the separate Demo model) no longer call `_run_chat_tool_loop`.
- The API stream consumer continues to relay Worker token/reasoning/status events.
- Worker `tool_call` events continue to be dispatched to the separate Toolbox, with results and approval outcomes returned to the same live Worker turn.
- The API-side loop remains available for the Demo functional-test path and non-queued compatibility paths.
- Native Worker completion metadata is read from the completed inference result; no synthetic follow-up model requests are submitted by the API.

## Why

Calling the API-owned loop after a native Worker turn is redundant and leaves the old ownership path in the persistent-chat execution route. The Worker already owns inference continuation and only returns after the logical turn completes. The API must not independently inspect a model Tool-call result and submit another inference round.

## Focused validation

```bash
.venv/bin/python -m pytest -q tests/test_plugin_chat_tool_loop_integration.py tests/test_plugin_chat_tool_delivery.py
.venv/bin/python -m compileall -q vramd/api/server.py
```

## Boundary

This slice removes the duplicate API continuation call for persistent queued chats. It does not move Toolbox execution or approval presentation into llama.cpp, change the Demo path, or alter Scheduler Sleep policy. Real native Worker acceptance remains required.
