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


## Validation correction

The first post-activation run exposed a runtime adapter contract mismatch: `ActionAuthorizationService` forwarded its legacy `timeout` keyword through the API's durable Tool-event adapter, while `PluginRuntimeService.invoke_action` does not accept that keyword. The adapter now calls the runtime with its four supported positional arguments. No execution timeout or new limit is introduced; the host's Tool request continues waiting for the actual result.

The reported six integration failures all stemmed from this one mismatch, including the approval-resume case. Re-run the focused commands below after pulling the fix; do not mark Slice 78A validated until they pass.

## Focused validation

```bash
.venv/bin/python -m pytest -q tests/test_plugin_chat_tool_delivery.py
.venv/bin/python -m pytest -q tests/test_plugin_chat_tool_loop_integration.py
.venv/bin/python -m compileall -q vramd/api/server.py
```

## Follow-up validation result

The runtime contract fix clears the original dispatch failures. The subsequent focused run reports 10/11 integration tests passing, with the remaining failure isolated to a stale expectation in the first-turn New Chat regression: it expected zero durable Tool events even though this test uses a persistent conversation and the normal trusted dispatch path. The separate Demo functional-test path continues to bypass durable chat Tool events. The regression now asserts that the first-turn New Chat creates one completed event for the correct conversation and action.

The companion delivery suite passed (2 tests), the authorization suite passed (14 tests), and compileall completed successfully. Re-run the integration suite to validate the corrected assertion.
