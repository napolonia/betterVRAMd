# P6 Implementation Slice 61: awake approval continuation and New Chat follow-up

## Objective

Honor the agreed model-turn lifecycle: keep the same real model awake from the initial Tool call, through Tool execution and approval wait, and through resumed model/Tool rounds. Submit Tool results to follow-up inference for ordinary New Chat turns as well as retries and approval continuations.

## Changes

- A real-model approval continuation records that it owns the existing manager model-turn lease.
- When the initial chat stream pauses for approval, it transfers the lease to the continuation rather than releasing it in the stream's `finally` block.
- The resumed continuation stream adopts the inherited lease without acquiring a second lease. It releases the lease only when the logical turn completes, fails, or is cancelled.
- If the resumed model requests another approval, the same lease is transferred again. A Tool catalogue change while waiting does not prevent adoption of the inherited lease.
- Demo Model continuations explicitly record that they do not own a real model lease.
- The normal queued-model chat path now always passes its follow-up submission callback into the shared Tool loop. Previously, this callback was limited to retries and approval continuations, leaving ordinary New Chat Tool results without a model follow-up.
- Added tests for continuation lease metadata and browser-source lifecycle/follow-up wiring.

## Implementation commits

- `d71617c`: keep model awake across Tool approval and resume normal chat follow-ups
- `5e3bfdd`: persist awake lease ownership in paused Tool continuation
- `2a05379`: preserve inherited model lease if Tool availability changes
- `4e22dc1`: test awake lease ownership across paused Tool continuations
- `3a8ef7e`: cover awake approval lease and New Chat follow-up submission
- `d4c4bcf`: update canonical design record

## Focused validation

Pending user run:

```bash
{
  node --test tests/test_toolbox_navigation.js
  .venv/bin/python -m pytest -q tests/test_plugin_chat_tool_loop.py
  .venv/bin/python -m pytest -q tests/test_api_server.py -k 'continuation or approval or plugin_action_dispatch'
  .venv/bin/python -m compileall -q vramd/api/server.py
  node --check vramd/web/app.js
} | wl-copy
```

## Real-model acceptance

1. Start a new chat with an available Tool selected.
2. Ask the model to invoke it.
3. Confirm the model remains awake while the approval card is waiting.
4. Click Allow once. Confirm the Tool executes, the same model remains awake, and a follow-up inference request is submitted with the Tool result.
5. Confirm the model generates its own final answer. Only then should normal Sleep occur.
6. Repeat with Deny and with a second approval request in the same logical turn.
7. Confirm a Tool execution failure is returned to the model and does not strand the turn.

## Status

Implementation committed. Automated tests and real-model acceptance are pending.
