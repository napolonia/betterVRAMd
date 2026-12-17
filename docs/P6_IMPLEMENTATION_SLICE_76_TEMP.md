# P6 Implementation Slice 76: Scheduler/Manager native model-turn execution seam

**Status:** Implemented; user validation pending.  
**Repository/branch:** `napolonia/betterVRAMd` / `vmm-sleep-wake`  
**Previous slice:** `docs/P6_IMPLEMENTATION_SLICE_75_TEMP.md`  
**Architecture reference:** `docs/P6_ARCHITECTURE_ADDENDUM_TEMP.md` (authoritative Worker-owned-turn design).

## Implemented

- Added `native_model_turn` to the Scheduler request model and submission API.
- Native model-turn requests must contain chat messages. Scheduler creates a distinct logical `turn_id` while preserving the ordinary Scheduler request ID.
- Manager dispatches native requests through backend `run_model_turn()` after the normal queue claim, Worker preparation, generation admission, and cancellation setup.
- The Worker receives the structured message snapshot, request-scoped Tool definitions, logical turn ID, and generation settings.
- Worker text/reasoning deltas and status events flow through existing Manager callbacks.
- The terminal Worker assistant message is adapted to `InferenceResult`, then follows ordinary Scheduler completion, cancellation, failure, and lifecycle cleanup.
- Ordinary chat and prompt requests retain their existing `generate_messages()` and `generate()` paths.

## Tests added

- Scheduler native-turn identity, message requirement, and boolean validation.
- Manager native-turn dispatch, payload contents, request tagging, event relay, result adaptation, and normal terminalization.
- Existing ordinary chat tests continue to cover the `generate_messages()` path.

## Scope boundary

The chat API does not yet mark requests as native turns. Tool-call events are not yet dispatched to Toolbox and approvals are not yet connected to `LiveWorkerTurnRegistry`. Those are Slice 77 work.

No timeout, deadline, limit, or security behavior was added.

## Validation

User validation pending. Suggested focused checks:

```bash
.venv/bin/python -m pytest -q tests/test_scheduler_thinking.py tests/test_manager_parallel_inference.py
.venv/bin/python -m compileall -q vramd/core/scheduler.py vramd/core/manager.py
```

## Resume point

Slice 77: connect API chat submission to the Scheduler native-turn flag; enqueue Worker turn events for a separate consumer; bridge Tool-call dispatch and pending approval registration to the live-turn registry; keep the IPC reader callback non-blocking.

## Validation correction

The first user validation exposed that Scheduler only retained `structured_messages`
for conversations already containing Tool-protocol messages. That is insufficient
for a native Worker-owned turn: the Worker command always needs the structured
conversation snapshot, including ordinary user/assistant chat.

- Updated Scheduler to retain the structured snapshot for every native model turn.
- Added a focused Scheduler regression test for native plain-chat requests.
- Kept the legacy compact-message representation and ordinary non-native behavior unchanged.
