# P6 Implementation Slice 72: Python Worker model-turn IPC transport

**Status:** Implemented; focused Python tests pending user validation.  
**Repository/branch:** `napolonia/betterVRAMd` / `vmm-sleep-wake`  
**Native protocol:** `napolonia/llama.cpp` / `bettervramd-vmm`  
**Architecture reference:** `docs/P6_ARCHITECTURE_ADDENDUM_TEMP.md`

## Purpose

Connect the Python IPC client to the native `model_turn` and `tool_result` commands without moving inference continuation into Python.

## Changes

- Added typed `turn_event` dispatch to the multiplexed IPC reader, correlated to the original `model_turn` request.
- Validates event type, logical turn ID, sequence, and event-specific payload fields before delivering events to the caller.
- Added `request_model_turn()`, which keeps the original IPC request pending until the native Worker returns its terminal logical-turn response.
- Added `send_tool_result()`, which sends an independent IPC request while the original model-turn request remains pending.
- Added `LlamaCppBackend.run_model_turn()` and `submit_tool_result()` wrappers for the native commands.
- The model-turn and Tool-result IPC waits have no client-side deadline. Existing timeout behavior for legacy commands is unchanged.
- Added focused socket-pair tests for concurrent model-turn/Tool-result correlation and rejection of turn events attached to non-model-turn requests.

## Boundary

- This slice only provides Python transport/backend methods. The API/WebUI approval and Toolbox dispatch path is not yet connected to these methods.
- Existing API Tool-loop behavior remains active until the application transport migration is complete.
- Manager/Scheduler logical-turn ownership and queue-driven Sleep integration remain future work.
- No timeout, limit, or security behavior was added.

## Validation

Run:

```bash
{
cd ~/projects/betterVRAMd
.venv/bin/python -m pytest -q tests/test_worker_turn_ipc.py tests/test_worker_ipc.py
.venv/bin/python -m compileall -q vramd/worker/ipc.py vramd/inference/llama_cpp.py
} | wl-copy
```

## Resume point

Next slice: connect the API's existing Toolbox approval/execution transport to Worker turn events and independent `tool_result` submissions. The API may present approvals and execute Toolbox actions, but it must not append model messages or request follow-up inference rounds.
