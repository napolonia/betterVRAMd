# P6 Implementation Slice 53: persistent turn request linking across Tool rounds

**Status:** Implemented; focused test validation pending.  
**Date:** 2026-12-16  
**Branch:** `vmm-sleep-wake`

## Goal

Allow a single persistent chat turn to submit its initial inference request and subsequent Tool follow-up inference requests without trying to consume the same user-message claim more than once.

## Failure observed

The Slice 52 HTTP endpoint regression successfully reached the chat handler with a structured Demo Tool call and entered the shared Tool loop. The Tool executed far enough for the loop to submit follow-up inference. The follow-up request then invoked the same request-start callback as the initial request.

That callback unconditionally called `_link_persistent_conversation_request` for the same `conversation_turn`. The initial request had already replaced the message's pending claim ID with its request ID, so the follow-up attempt failed with:

```
ConversationNotFoundError: Conversation message claim is no longer active.
```

This failure occurred at persistent message/request association, after structured Tool-call parsing and before the final streamed answer.

## Change

- `request_started` now links the persistent conversation message only when there is no previous request ID for the current streamed turn.
- Follow-up requests update the active request ID used for cancellation/stream state, but do not attempt to claim the original user message again.
- Continuation requests retain their existing first-request-only linking guard.

## Validation

Run the Slice 52 endpoint regression:

```bash
.venv/bin/python -m pytest -q tests/test_plugin_chat_tool_loop_integration.py -k 'demo_tool_round_trip_through_real_chat_stream_endpoint'
```

Validation remains pending user execution. If this passes, it confirms the endpoint can complete the Demo Tool round-trip through the persistent request-linking boundary. It does not yet establish real-model/backend compatibility.
