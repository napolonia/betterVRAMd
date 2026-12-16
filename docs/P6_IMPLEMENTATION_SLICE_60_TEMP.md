# P6 Implementation Slice 60: approval pause/resume for every Tool outcome

## Objective

Keep one logical model turn open while a Tool awaits user approval. Once the user chooses Allow once, Deny, or Always allow for this chat, return the Tool outcome to the waiting model and let the model decide the next step.

## Changes

- The initial streamed response marks approval as `paused`, not `incomplete`. The WebUI shows that the turn is waiting for approval.
- Denial updates the durable Tool event to `cancelled` and returns the preserved continuation handle instead of discarding it.
- Allow/Always approval returns the continuation for every terminal Tool outcome, not only successful execution.
- Approval preflight failures and invocation exceptions become bounded, safe failed Tool outcomes. They no longer strand the model turn.
- Continuation reconstruction accepts durable `completed`, `failed`, and `cancelled` event states. The model receives either the Tool result or a status/error payload.
- The WebUI resumes after Deny as well as Allow, and recognizes a second approval pause during continuation.

## Implementation commits

- `5977fb9`: terminal Tool outcomes resume paused model turn
- `7980571`: route approval preflight failures through continuation
- `bddca44`: mark approval as a paused chat turn
- `cfe962c`: keep chat turn open while approval is pending
- `a30f870`: require the paused assistant turn for every outcome
- `ffaf655`: add browser-source lifecycle regression
- `e29ca65`: handle repeated approval pauses in continuation streams
- `b999c09`: update canonical design record

## Focused validation

Pending user run:

```bash
{
  git pull --ff-only origin vmm-sleep-wake
  node --test tests/test_toolbox_navigation.js
  node --check vramd/web/app.js
  .venv/bin/python -m pytest -q tests/test_api_server.py -k 'continuation or approval'
  .venv/bin/python -m compileall -q vramd/api/server.py
} | wl-copy
```

## Acceptance

After automated tests pass, exercise a real model-driven Tool call and verify:

1. The assistant turn displays a waiting state while approval is pending, not an incomplete/final answer.
2. Allow once returns the Tool result to the same model turn.
3. Deny returns a cancelled outcome to the same model turn.
4. Always allow returns the Tool result and remembers the decision only for the current chat.
5. A Tool execution failure returns a failed outcome to the model.
6. After each outcome, the model produces its own follow-up response or requests another Tool/approval.

## Status

Implementation committed. Automated tests and real-model acceptance are pending.
