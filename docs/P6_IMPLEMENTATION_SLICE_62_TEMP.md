# P6 Implementation Slice 62: continuation handoff rejection diagnostics

## Finding

Real-model testing after Slice 61 showed:
- `POST /v1/plugins/approvals/resolve` returned HTTP 200.
- The approval event reached a terminal state.
- The following `POST /v1/chat/continuations/stream` returned HTTP 400.
- No follow-up inference request appeared, and the chat ended without a final answer.

Therefore the failure is at the HTTP continuation handoff boundary, before model resumption. Slice 61 is not considered real-model validated.

## Changes

- Added safe diagnostics to both early continuation validation gates in the API. The logs show payload keys and safe type/length metadata, plus scheduler-worker and conversation-presence state. The bearer continuation handle itself is never logged.
- The chat UI now includes the safe API error message in its notice, so an HTTP rejection is not hidden behind a generic message.
- Added an API test that enables the scheduler gate, sends the exact expected payload, and confirms the request passes route validation and reaches the single-use continuation store (where a deliberately unknown handle returns 409).
- Added a browser-source regression assertion for surfaced continuation errors.

## Implementation commits

- `fc187a5`: add safe continuation-dispatch diagnostics
- `26841d6`: test exact continuation handoff payload
- `db359b5`: surface continuation rejection details in chat
- `ea6dcf6`: test visible continuation failure details
- `451f9fe`: update canonical design record

## Focused validation

Pending user run:

```bash
{
  node --test tests/test_toolbox_navigation.js
  .venv/bin/python -m pytest -q tests/test_api_server.py -k 'continuation_stream'
  .venv/bin/python -m compileall -q vramd/api/server.py
  node --check vramd/web/app.js
} | wl-copy
```

## Next real-model check

Repeat one Allow-once Tool call. If the continuation still fails, capture the new `Rejected chat continuation` warning and the UI notice. These identify which validation field is failing without exposing the opaque handle. Do not repeat the Tool action if the approval event already shows completed.

## Status

Diagnostics and regression tests committed. Root cause of the observed HTTP 400 remains to be identified from the new safe validation details. The full logical-turn acceptance remains open.
