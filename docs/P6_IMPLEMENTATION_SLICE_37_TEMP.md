# betterVRAMd P6 Implementation Slice 37: Chat Tool Activity and Approval UI

**Status:** UI implementation and mock fixture implemented; backend runtime diagnostics and real-sandbox integration validated on WSL; browser-level chat acceptance pending  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** Slice 36, Resume Chat After Tool Approval

## Goal

Make model-driven Tool activity visible and actionable in the chat transcript. Users should be able to understand which Tool ran, inspect its outcome without flooding the conversation with raw data, and resolve approval-required actions directly in the paused turn. A successful Allow once or Remember decision must invoke Slice 36's single-use continuation stream so the same assistant turn can finish.

This slice is the first user-facing chat surface for the backend Tool flow. It does not attempt to build the full Toolbox/plugin-management workspace.

## Scope

1. Render conversation-owned `tool_events` from `GET /v1/conversations/{id}` as first-class chat activity rows, correlated to the owning scheduler request/assistant turn using durable event metadata. Do not synthesize or persist chat messages for UI presentation.
2. Show concise identity and lifecycle information: component/action or safe display name, status, and useful timing. Render pending/running/completed/failed/cancelled/interrupted/awaiting-approval states distinctly without exposing internal plugin paths or runtime details.
3. Keep raw arguments/results collapsed by default. Provide explicit expand/collapse controls with bounded, safely formatted JSON/text, and safe error summaries. Do not render untrusted plugin output as HTML.
4. For an `awaiting_approval` event with a matching live approval request, render an approval card with **Allow once**, **Always allow in this chat**, and **Deny** actions. Explain the action at a user-readable level and show bounded arguments for informed consent.
5. Resolve decisions through `POST /v1/plugins/approvals/resolve`, sending only the request ID, durable Tool event ID, and decision. Prevent duplicate clicks while a decision is in flight.
6. On successful Allow once or Remember, use the returned opaque continuation handle with `POST /v1/chat/continuations/stream` and the existing SSE consumer. Continue the same visible assistant turn; do not create a synthetic user message or a second visible assistant answer.
7. Deny must close the approval card and leave the turn incomplete without submitting continuation inference. Display a clear status that the action was denied.
8. Refresh/reload behavior must derive historical activity from durable `tool_events`. Live approval controls are shown only when the current process still has a matching pending approval; interrupted/expired approvals must never be presented as actionable.
9. Update the active chat and History read-only preview consistently. Keep activity ordering deterministic relative to its owning assistant turn.
10. Add focused JS tests for rendering, safe collapsed output, approval actions, single-click behavior, continuation handoff, denial, and stale/missing approval state. Add API tests only if a contract gap is discovered.

## Implementation progress

- Added safe conversation Tool-event rendering to the active chat and History read-only preview. Historical events are correlated to assistant scheduler requests; live events are correlated by durable event IDs across multiple Tool rounds and inserted in deterministic order.
- Added compact lifecycle labels and collapsed-by-default argument/result/error payloads. Payloads are bounded for display and written through `textContent`, never interpreted as HTML.
- Added live approval cards only when the streamed approval request matches the exact durable Tool event ID and includes a live request ID.
- Added Allow once, Always allow in this chat, and Deny controls wired to the existing approval-resolution API.
- Allow once and Remember use only the returned opaque continuation handle with the Slice 36 streaming endpoint. The follow-up response updates the original visible assistant message, including Thinking and request status; the UI does not create a synthetic user message.
- Deny never submits a continuation request. Ambiguous approval/continuation network outcomes are not automatically retried; the UI asks the user to refresh/check status rather than resubmitting a single-use decision.
- Added focused UI assertions for history rendering, collapsed/safe payloads, exact approval binding, decisions, continuation endpoint wiring, and multiple Tool rounds.
- Validation: `node --check vramd/web/app.js` passed; `node --test tests/test_webui_chat_interactions.js` passed (63 tests, 0 failures).
- Fixture validation: `.venv/bin/python -m pytest tests/test_mock_test_tool.py -q` passed (3 tests). The tests cover manifest/package inspection, the standalone JSON-RPC lifecycle and action results, and package construction.
- Remaining: exercise approval, continuation, failure rendering, and historical read-only behavior in the browser using the now-validated WSL runtime. Do not weaken sandbox requirements.

## Backend runtime validation follow-up

The first WSL activation exposed a process-lifecycle failure: the API reported the fixture as running immediately after startup, but its Bubblewrap process exited with status `-9` shortly afterward. Installation, registration, global availability, and chat-scoped availability were confirmed independently of the WebUI.

- Updated `PluginProcessHost` to capture the bounded stderr tail before closing the process connection on unexpected exit or startup failure.
- Unexpected non-zero exits now produce a warning containing the exit code and escaped stderr tail. The host retains the diagnostic text in its internal failure state; public runtime status continues to expose only a safe generic failure.
- Added `tests/test_plugin_mock_runtime_integration.py`, an opt-in real-sandbox test that installs the repository fixture, starts it through `PluginRuntimeService.from_application`, invokes both `echo` and `controlled_failure` through JSON-RPC, verifies the process remains alive, and shuts it down cleanly.
- The integration test skips when the real Linux namespace, Landlock, seccomp, or Bubblewrap prerequisites are unavailable. It does not weaken sandbox policy or substitute a fake launcher.
- WSL validation completed on 2026-12-16: `tests/test_plugin_host.py -q` — **24 passed in 0.20s**; `tests/test_plugin_mock_runtime_integration.py -q -rs` — **1 passed in 3.23s**. The real Bubblewrap process survived the post-start wait, both JSON-RPC actions (successful echo and controlled failure) completed with expected results, the process remained running after the action failure, and graceful shutdown reached `stopped`. The integration test did not skip, so the real sandbox path was exercised.

## Harmless test fixture

The repository now includes `examples/mock_test_tool/`, a real, installable plugin package fixture:

- Plugin ID: `mock-test-tool`
- Tool component: `test_tool`
- `echo`: returns the supplied message and optional label as a predictable result.
- `controlled_failure`: returns a predictable, non-sensitive Tool failure.
- Both actions use the normal approval path.
- The plugin has no network, filesystem, credential, or model operations.
- It uses the normal manifest, package installer, sandboxed process runtime, JSON-RPC transport, availability, authorization, event, and continuation paths. No test-only runtime bypass is introduced.

Install it against a running local API with:

```bash
.venv/bin/python scripts/install_mock_test_tool.py
```

The installer builds a ZIP archive with the `.bvrplugin` package contents in memory and calls the existing package-install API. The API stages the uploaded bytes as a temporary `.bvrplugin` file and passes it through the normal package inspection and install/register transaction. It does not start the plugin or enable it. Runtime execution still requires the explicit `plugins.runtime_enabled` configuration and the supported Linux Bubblewrap sandbox. The fixture README documents the manual activation and test sequence.

## Security and lifecycle constraints

- The browser never supplies action identity, arguments, Tool results, catalog names, or continuation snapshot data.
- The API remains authoritative for approval/event pairing and action execution.
- UI actions send only the exact approval request ID, Tool event ID, and decision.
- Continuation requests send only the opaque handle, conversation ID, and `stream=true`.
- Never retry an approval resolution or continuation automatically after an ambiguous network failure; both operations are single-use.
- Raw arguments/results are untrusted data and must be rendered as text, bounded, and collapsed by default.
- Historical Tool events are display-only. They must never trigger execution or continuation.
- A pending approval without a live matching approval request is not actionable.
- Remembered approvals remain chat-scoped. This UI must not imply global or agent-wide permission.

## Explicit non-goals

- Toolbox plugin discovery, install/uninstall, or global plugin configuration.
- Agent approval UI or agent-specific remembered permissions.
- Full Integration/MCP management UI.
- Tool cancellation/Force Quit controls; these require a separate lifecycle/UX slice.
- New backend authorization semantics or changes to Slice 35/36 continuation security.
- Replaying or reconstructing pending approvals after process restart.

## Exit criteria

A chat displays durable Tool activity in the correct turn, with safe collapsed details. An awaiting-approval event exposes only valid, matching live decisions. Allow once and Remember resume the original assistant turn through the Slice 36 stream; Deny never resumes. Reloaded history remains informative but cannot replay or re-authorize old actions. Automated UI checks and WSL real-sandbox runtime checks pass; browser-level approval/continuation and history acceptance remains outstanding.
