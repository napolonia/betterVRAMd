# P6 Implementation Slice 52: HTTP chat-stream end-to-end coverage

**Status:** Implemented; focused test validation pending.  
**Date:** 2026-12-16  
**Branch:** `vmm-sleep-wake`

## Goal

Close the remaining test gap between direct Tool-loop integration tests and the actual HTTP chat-stream endpoint. Slice 51 exercised the shared orchestration methods, but did not yet prove that the real request handler builds the persistent conversation context, selects the Demo catalogue, emits stream events, dispatches the Tool, persists the Tool event, and returns the model's follow-up answer in one request.

## Changes

- The deterministic integration manager now has a real temporary `AttachmentStore` bound to its `ConversationDatabase`, allowing the test to use the same persistent-turn admission contract as the WebUI.
- Added `test_demo_tool_round_trip_through_real_chat_stream_endpoint`. It starts the API server, submits a persistent streamed chat request using the built-in Demo Model with an explicit non-default priority, and verifies:
  - The request is accepted through `/v1/chat/completions`.
  - A Demo request-submitted event is emitted.
  - The Demo structured Tool call is dispatched through the installed mock plugin runtime.
  - The Tool result is returned to the Demo follow-up inference.
  - The final streamed answer reflects the Tool round-trip.
  - Exactly one completed durable Tool event is saved.
  - No inference-manager request or model Sleep operation occurs.

## Follow-up fix from endpoint test run

The first endpoint run reached the chat handler with a genuine Demo structured Tool call, then failed with `UnboundLocalError` because `priority` was assigned only in the queued-worker branch while the Demo Tool-loop callback also referenced it. Priority is now initialized and validated before the Demo/queued execution split, so both paths and their follow-up callbacks share the same request priority. The endpoint regression supplies priority `2` to cover this path.

## Validation

Focused test command:

```bash
.venv/bin/python -m pytest -q tests/test_plugin_chat_tool_loop_integration.py -k 'demo_tool_round_trip_through_real_chat_stream_endpoint'
```

This slice adds endpoint-level regression coverage only. It does not claim that a real Qwen backend now emits structured Tool calls reliably. The existing Slice 51 manager lease and Demo Model unit tests remain separate acceptance checks.
