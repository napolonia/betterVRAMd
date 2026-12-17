# P6 Implementation Slice 98: Retire API Tool continuation for real-model chats

**Status:** Reviewed; focused regression validation pending.  
**Branch:** `vmm-sleep-wake`  
**Architecture reference:** `docs/P6_ARCHITECTURE_ADDENDUM_TEMP.md`

## Scope

Section C, third item: remove or retire the API server's duplicate iterative model Tool-call loop once Worker ownership is active.

## Current execution-path review

- Persistent queued real-model chat uses `_run_queued_stream()` and the native Worker-owned logical-turn path.
- When a queued real-model result contains Tool calls or a continuation snapshot, the API explicitly skips `_run_chat_tool_loop()`. Worker continuation and Tool-result handoff remain inside the same logical model turn.
- The only remaining call to `_run_chat_tool_loop()` is the built-in `bettervramd-demo` functional-test path. That model is deterministic simulation and does not load a model or perform GPU inference.
- The ordinary non-queued `manager.run()` path does not invoke the Tool loop. The older Slice 78C note saying non-queued compatibility paths retain it was broader than the actual call-site condition and has been corrected.
- Existing Demo integration tests exercise the simulator and should remain; deleting it would remove a useful no-GPU functional-test path rather than change real-model ownership.

## Decision

No runtime change is needed. The API's duplicate iterative model Tool loop is already retired from real-model chat execution. Retain the Demo-only simulator, and keep the API as the stream and Toolbox transport boundary.

## Focused regression validation

```bash
.venv/bin/python -m pytest -q tests/test_plugin_chat_tool_loop_integration.py -k 'demo_model_uses_the_shared_tool_runtime_without_a_gpu_model or demo_tool_round_trip_through_real_chat_stream_endpoint or new_chat_discovers_global_tools_before_first_message_and_completes_demo_round_trip'
.venv/bin/python -m compileall -q vramd/api/server.py
```
