# P6 Implementation Slice 74: Live Worker-turn approval handoff registry

**Status:** Implemented; focused Python tests pending user validation.  
**Repository/branch:** `napolonia/betterVRAMd` / `vmm-sleep-wake`  
**Architecture reference:** `docs/P6_ARCHITECTURE_ADDENDUM_TEMP.md`  
**Previous slice:** `docs/P6_IMPLEMENTATION_SLICE_73_TEMP.md`

## Implemented

- Added `vramd/worker/turn_registry.py` with `LiveWorkerTurnRegistry`.
- A live Worker turn is registered by the originating API request ID and native `turn_id`, together with a callback that submits an independent `tool_result` IPC request.
- A pending approval is registered by the exact pair `(request_id, tool_event_id)` and associated with its native `turn_id` and `tool_call_id`.
- Approval resolution can deliver only `completed`, `denied`, or `failed` outcomes. The registry builds the Worker IPC envelope and submits it to the original turn.
- The mapping is reserved before invoking the callback, so concurrent duplicate resolutions cannot submit the same result twice.
- If IPC submission raises, the approval mapping is restored so the caller can retry.
- Unregistering a turn removes all of its pending approval mappings.
- The callback executes outside the registry lock. This is important because submitting `tool_result` waits for an independent IPC acknowledgement.
- `BetterVRAMdAPI` now owns one registry instance as `_live_worker_turns`.

## Tests added

`tests/test_worker_turn_registry.py` covers:
- successful delivery to the original turn and Tool-call ID;
- request/turn identity mismatch rejection;
- denied and failed outcomes;
- cleanup when a turn is unregistered;
- concurrent duplicate resolution;
- restoration after IPC submission failure;
- invalid outcome status rejection.

## Scope boundary

This slice establishes the API-side handoff primitive. It does not yet register live turns from the chat stream, dispatch native `tool_call` events through Toolbox, or connect `resolve_plugin_approval()` to this registry. The existing API-owned inference loop and browser continuation flow therefore remain active until the next integration slice.

No timeouts, limits, or security behavior were added. No inference continuation or Tool protocol message construction was moved into Python.

## User validation

Pending. Run the focused registry tests and compile checks below.

```bash
{
cd ~/projects/betterVRAMd
.venv/bin/python -m pytest -q tests/test_worker_turn_registry.py
.venv/bin/python -m compileall -q vramd/worker/turn_registry.py vramd/api/server.py
} | wl-copy
```

## Resume point

Slice 75: connect the API chat stream to the native `model_turn` IPC call and register its live turn. Keep the stream callback non-blocking: it must hand events to the API's Tool-dispatch path without synchronously waiting for a `tool_result` acknowledgement on the IPC reader thread. Then register approval/event mappings so `resolve_plugin_approval()` can deliver outcomes to the original Worker turn. Preserve the existing browser approval UI while removing the second inference submission for native Worker turns.
