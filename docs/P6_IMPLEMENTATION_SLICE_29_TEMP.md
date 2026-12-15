# betterVRAMd P6 Implementation Slice 29: Tool Invocation Event Orchestration

**Status:** Implemented and user-validated  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** Slice 28 persistent Tool activity events

## Goal

Connect the existing trusted application Tool-dispatch entrypoint to the Slice 28 conversation event lifecycle. Every admitted action attempt must have one durable event that moves through approval and execution without turning history into a runnable queue.

## Starting point

- Slice 25 provides bounded invocation of a declared action on an already-running plugin.
- Slice 26 provides application-owned action authorization and chat-scoped remembered/one-time approvals.
- Slice 27 enforces global Tool availability and per-chat activation before authorization.
- Slice 28 persists bounded Tool events and enforces their lifecycle, but event creation/update is not yet connected to invocation.
- `BetterVRAMdAPI.invoke_plugin_action` is the trusted application entrypoint. It requires a server-built chat execution context and applies availability before authorization.

## Scope

1. Persist one Tool event for each trusted action attempt after the Tool availability gate passes.
2. Persist an approval-required attempt as `awaiting_approval`, retaining the exact action identity and bounded arguments.
3. Allow a trusted retry to continue the same event using its event ID after a one-time approval token is issued or a remembered approval is granted.
4. Transition an approved attempt to `running` immediately before runtime dispatch.
5. Persist validated successful action results as `completed`; persist action/plugin/runtime failures as `failed` with safe, bounded error details.
6. Verify that a supplied event ID belongs to the same conversation and exact plugin/component/action identity before continuing it.
7. Keep event persistence failures fail-closed: do not execute an action if its required event cannot be created or advanced.
8. Add focused tests for approval pause/resume, successful completion, failure, mismatched event identity, and no dispatch when persistence fails.

## Lifecycle

- New attempt: create `pending`.
- Approval required: `pending -> awaiting_approval`; do not dispatch.
- Approved attempt: `pending -> running` or `awaiting_approval -> running`.
- Successful plugin response: `running -> completed`.
- Plugin-declared failure or invocation exception: `running -> failed`.
- A previously awaiting event may be continued only by a trusted caller supplying the same event ID and chat scope. Restart recovery remains Slice 28 behavior: incomplete events become interrupted and are never resumed automatically.

## Security and integrity constraints

- The chat identity comes only from `ActionExecutionContext` constructed by trusted application code, never from plugin/model arguments.
- Availability remains the first gate. A disabled or inactive Tool is rejected before an event is created or authorization is attempted.
- Authorization remains immediately before dispatch. The event record is observability/history, not proof of approval.
- The one-time approval token remains application-issued and is consumed by Slice 26 authorization. An event ID is not an approval token.
- Event continuation must match conversation, plugin, component, and action exactly. It must not permit argument or identity substitution.
- Plugin results are persisted only after Slice 25 has validated and bounded them. Error records contain stable safe codes/messages, not tracebacks or raw plugin text.
- A database failure must prevent plugin dispatch; there is no unrecorded execution fallback.
- Historical Tool events are never interpreted as instructions or replayed.

## Explicit non-goals

- No model tool-call protocol, inference backend changes, or model-driven planning loop.
- No new public HTTP action-dispatch endpoint. The entrypoint remains trusted/internal.
- No approval/activity UI or WebUI event rendering.
- No operation cancellation/Force Quit transport.
- No Tool auto-start, plugin restart, retry, or execution after application restart.
- No Integration lifecycle or resource-scope expansion.

## Implementation progress

- [x] Add trusted event creation/continuation around `BetterVRAMdAPI.invoke_plugin_action`.
- [x] Persist approval-pending, running, completed, and failed transitions.
- [x] Fail closed if event persistence fails.
- [x] Add focused API invocation lifecycle tests.
- [x] User-run focused validation.
- [x] Reconcile the completed slice into `docs/P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`.

## Focused validation plan

```bash
.venv/bin/python -m pytest tests/test_plugin_invocation_events.py -q
.venv/bin/python -m pytest tests/test_api_server.py -k "plugin_action_dispatch" -q
.venv/bin/python -m compileall -q vramd/api/server.py
```

User-run focused validation on 2026-12-15:

- `.venv/bin/python -m pytest tests/test_plugin_invocation_events.py -q` — **5 passed in 4.33s**.
- `.venv/bin/python -m pytest tests/test_api_server.py -k "plugin_action_dispatch" -q` — **1 passed, 193 deselected in 1.32s**.

The requested `compileall` command was not included in the reported results.

## Exit criteria

The trusted action-dispatch path creates and updates one durable conversation event per attempt, preserves approval pauses without dispatch, resumes only through a trusted same-action continuation, records bounded outcomes, and never executes when event persistence fails. Model-driven invocation and user-facing UI remain separate slices.
