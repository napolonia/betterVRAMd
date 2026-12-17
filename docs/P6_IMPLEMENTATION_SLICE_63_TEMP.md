# P6 Implementation Slice 63: continuation option restoration and no-expiry approval waits

## Objective

Make approval continuation resume the original inference turn without rejecting its saved generation settings, and keep the model awake while the user takes as long as needed to decide.

## Findings

- The initial request stores the normalized generation options, including `thinking: None` when no explicit thinking preference was selected.
- Continuation restoration passed that saved `None` back through the client-input validator, which correctly rejects an explicitly supplied non-boolean `thinking` value. This produced HTTP 400 after approval had already succeeded.
- Continuation state had a five-minute TTL, and the approval-to-continuation binding had a separate five-minute expiry. Both could discard a valid paused turn while waiting for the user.

## Changes

- Added a continuation-specific options restoration helper. It removes an unset `thinking: None` preference before validation, while keeping the normal API validation strict for client-supplied values.
- Removed the continuation-store TTL. A paused continuation remains available until it is claimed, explicitly discarded, replaced, or the API process exits.
- Removed the separate five-minute approval-binding expiry. Approval waits no longer expire automatically.
- Updated continuation binding storage to retain the opaque handle directly and corrected discard behavior for that representation.
- If continuation setup fails after its snapshot has been claimed but before streaming begins, release the inherited real-model turn lease.
- The normal stream-finalization path continues to release the inherited lease after a final answer or an incomplete/failed turn. An approval pause is the only path that transfers lease ownership onward.
- Added regression coverage for restoring an unset thinking preference and for single-use, conversation-scoped continuation claims without expiry.

## Timeout policy

No timeout or deadline is applied to waiting for approval or resuming a paused model turn. Do not add a replacement timer or automatic lease expiry.

## Implementation commits

- `de7f0b6`: restore saved continuation generation options
- `19a0669`: remove continuation-store expiry
- `54cf633`: correct continuation discard after expiry removal
- `aa7be41`: test saved continuation thinking defaults
- `cbafb16`: test non-expiring single-use continuation state
- `1dc0424`: remove expired wording from continuation errors
- `6a8871b`: release inherited lease when continuation setup fails

## Focused validation

Pending user run:

```bash
{
  .venv/bin/python -m pytest -q tests/test_api_server.py -k 'saved_continuation_options or continuation_stream'
  .venv/bin/python -m pytest -q tests/test_chat_continuation_store.py
  .venv/bin/python -m pytest -q tests/test_plugin_chat_tool_loop.py
  .venv/bin/python -m compileall -q vramd/api/server.py vramd/plugins/chat_continuations.py
  node --check vramd/web/app.js
} | wl-copy
```

## Acceptance

1. Start a real-model chat and request the Echo Tool.
2. Confirm the model stays awake while the approval card waits, with no expiry.
3. Allow the action. Confirm the result reaches the same model turn and it produces its own final answer.
4. Deny the action. Confirm the denial reaches the model as a Tool result and the model continues.
5. Confirm the model can request another Tool after the first result.
6. Confirm a Tool execution failure is returned as a Tool failure result, not an inference failure.
7. Confirm a genuine application continuation failure does not strand the model awake. If no final answer is produced, the turn lease is released and normal manager Sleep behavior resumes when the queue is idle.

## Status

Implementation committed. Focused automated validation and real-model acceptance are pending.
