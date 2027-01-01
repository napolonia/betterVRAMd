# P9 — Remaining Work and Active Handover

**Branch:** `vmm-sleep-wake`  
**Status:** ACTIVE · CLI native Tool invocation validated; broader P9 validation remains  
**Purpose:** This is the concise working roadmap for finishing P9. It supersedes the older documents as the source of truth for *what remains and what to do next*. It does not replace their implementation history or architectural detail.

> **Start here in every P9 session.** Read this document first, then consult the referenced sections of `docs/P9_TOOLBOX_CLI_SLICES_TEMP.md` for implementation history and exact contracts. Do not try to reconcile or rewrite that large historical file as part of ordinary slice work.

## Current handover — P9 CLI completion (2027-01-01)

**This is the active handover and source of truth for the next steps.** The detailed sections below retain the implementation history and earlier validation checkpoints.

### Latest focused validation correction (2027-01-01)

- The first focused run after native CLI Tool wiring reported 231 passed and two stale assertions.
- Commit `6b56f91` updates the manager test to compare the scheduler's immutable tuple of Tool definitions.
- Commit `2767d1c` updates the CLI event test to assert that the in-memory event lookup returns its pending approval request, which is required for timeout recovery.
- Runtime behavior was not changed by these test corrections. Rerun the same focused command before live CLI acceptance.

### CLI Tool invocation and ephemeral-session requirement (2027-01-01)

The user clarified the previously agreed CLI behavior; this is a hard constraint:
- CLI chat and CLI `run` remain ephemeral. No persistent conversation history, no conversation row in WebUI History, and no CLI history browsing/management.
- Only one current CLI chat session is active at a time. The existing generated `cli-<UUID>` session ID is the scope for chat-level Tool availability overrides; clear those overrides on normal exit/EOF/Ctrl+C/error, without touching global settings.
- Do not solve CLI Tool invocation by creating persistent WebUI conversations or changing the CLI history model.

**Latest live failure before this implementation:** `/tools` showed `web.search/web-search` globally enabled and ready, including its SearXNG Integration and Service dependencies. Asking the model to search for the latest Python version still produced a plain inference answer with no Tool activity/result. The earlier “selected but not ready” observation is no longer present in the latest inventory; the remaining defect was that synchronous CLI inference did not advertise or execute native Worker Tool calls.

Source trace:
- Before this slice, `vramd/cli/inference.py` called `app.run()` without a Tool catalogue/native-turn callbacks and appended only `result.text` to in-memory history.
- `CLIToolSession` already owned an ephemeral `cli-<UUID>` availability scope and cleared its Tool availability overrides on exit.
- The API's native Worker Tool path builds a canonical model Tool catalogue, receives Worker Tool-call events, and dispatches through the trusted Runtime Owner invocation service.
- The API's general `dispatch_model_tool_calls()` path also requires persistent request/conversation context. Do not reuse its `functional_test_mode` bypass or manufacture a database conversation for CLI.
- The canonical `ToolboxToolDispatchService` already owns Integration selection, config resolution, leases, process registration, cancellation and lifecycle tracking. Reuse it rather than creating a CLI-specific action executor.

The user clarified the required design:
- Keep CLI chat messages and completed Tool protocol messages in the existing in-memory `history` list.
- Keep the existing `cli-<UUID>` session scope for Tool availability and any session-local approval state.
- Keep Tool calls, results, Tool-event state and approval continuations in memory for the lifetime of that CLI session.
- Do not create a ConversationDatabase row, persist Tool events, create a WebUI History entry, or persist CLI approval choices.
- Clear session overrides, pending approvals and ephemeral Tool event state when the CLI session ends.
- Continue using the canonical Tool catalogue, authorization checks, trusted Runtime Owner dispatch and lifecycle protections. This removes persistence, not security.

### Native synchronous inference callback gap

Source tracing confirmed that `VRAMdManager.run()` already exposed `on_turn_event` and `on_turn_started` parameters but dropped them before `_execute_inference()`; the synchronous path also had no way to supply a Tool catalogue or mark the request as a native model turn. As a result, CLI chat could not receive Worker Tool-call events or submit Tool results even when inventory/readiness was correct.

Implemented on the current branch:
- Commit `64f02ee` forwards `tools` and `native_model_turn` through synchronous `run()` into `submit_request()`.
- It forwards `on_turn_event` and `on_turn_started` through `_execute_inference()` into `execute_next()`.
- Callback and native-turn flag validation was added at the public synchronous entry point.
- Commit `ae70287` adds a regression test covering the catalogue, native-turn flag, Worker event callback, turn registration and Tool-result submission callback.
- User validation is pending.

The Worker native-turn manager path already supports ephemeral turns: it only requires persistent conversation/context-source metadata when those fields are supplied. Therefore CLI can use the native Worker protocol without manufacturing a persistent conversation.

### Ephemeral CLI Tool invocation implementation (2027-01-01)

Implementation is now in progress on the existing branch. No local test result or live acceptance has been claimed yet.

**Synchronous native Worker path**
- Commit `64f02ee` forwards `tools`, `native_model_turn`, `on_turn_event` and `on_turn_started` through `VRAMdManager.run()` and `_execute_inference()` into `submit_request()` and `execute_next()`.
- Commit `ae70287` adds a manager regression test for catalogue forwarding, native-turn ownership, Worker event delivery, turn registration and Tool-result submission.
- CLI chat now builds the canonical per-session model Tool catalogue and uses the native Worker turn when definitions are available.
- The CLI turn driver processes Worker callbacks away from the Worker IPC reader thread, invokes through the Runtime Owner, and submits the result to the exact registered Worker turn.
- Completed Tool call/result protocol messages are retained in the CLI's in-memory chat history so later turns retain the Tool exchange without a database conversation.

**Session-only authorization and invocation**
- Commits `87b1dee` and `b87f9a7` add a `cli` authorization scope. Allow-once and remembered approvals are held in memory; remembered approval lasts only for that CLI session. Closing the scope clears pending approvals, once tokens and remembered approvals. CLI authorization does not read or write the persistent action-approval table.
- Commit `872eda8` adds an in-memory Tool-event lifecycle to the existing `ToolboxToolInvocationService`. It reuses the same authorization and trusted dispatch capability; it does not call the ConversationDatabase for CLI invocation or approval continuation.
- Commits `0cd09c5` and `bac32cf` let the existing Tool operation-control service read either persistent chat events or the invocation service's in-memory CLI events. Cancellation and process lifecycle controls still use the canonical dispatcher and live operation registry.
- Commits `2435bfe`, `98afcd0`, `9947271`, `eabdeb6` and `ec1072f` add a CLI-only event-status operation and expose it through the Runtime Owner client/facade. Cancellation polling therefore never falls back to ConversationDatabase while the CLI event is being created or running.
- Commit `9616f2d` retries the narrow race between the event becoming running and the canonical dispatcher registering its cancellable operation handle.
- Commits `cdcf641` bounds in-memory CLI event retention to 512 entries, pruning only terminal events and refusing new calls if the remaining events are all active/pending.
- Commits `1f272fc`, `50b9e54` and `8190544` expose terminal results/errors and pending approval details through the in-memory event status operation, allowing CLI to recover if the synchronous invocation RPC reaches its timeout while the owner-side action continues.
- Commit `1e32741` applies the same timeout recovery and cancellation handling to approval continuations; commit `d0ce928` tests that recovery path.
- Commit `d1a8935` tests recovery of a completed Tool result after the invocation RPC times out.
- Commit `db7be49` ensures an invalid dispatcher response becomes a terminal failed event rather than leaving the CLI session stuck with a running event.
- Commits `a2e4ee1`, `8b5a521`, `45e61a7` and `e2a6fe9` extend invocation, application, client and facade tests for CLI-only event lookup.
- Commit `71b3b54` adds Runtime Owner operations for CLI invocation, approval resolution and session cleanup. Commits `a7745e5` and `9f91b83` expose them through the typed client and facade.
- Commits `0e5fde8` and `6a1fdfb` connect `CLIToolSession` to those owner operations and ensure session-close failures are not suppressed.
- Commits `8127dbb`, `720f9d2`, `c48d66a` and `8b11610` add the CLI native-turn driver, preserve Tool protocol messages in in-memory history, and keep ordinary chat usable if catalogue lookup fails.
- Commits `1bf4b64` and `4b74e30` respect quiet mode, support cancellation through the existing operation-control path, and isolate CLI activity request IDs from numeric WebUI request IDs so a shared Runtime Owner cannot publish CLI activity into a WebUI stream.
- Commits `f0413ac`, `04189b8`, `417d10c`, `6d759c0`, `e2e1f99`, `5d0f9dd`, `168abb8` and `a7e8100` add application, Runtime Owner client/facade, operation-control, CLI dispatch, approval and in-memory history regression coverage.
- CLI approval choices are explicit: allow once, remember for this CLI chat only, or deny. Non-interactive CLI sessions fail closed and deny actions requiring approval.
- The CLI's existing `cli-<UUID>` availability overrides are still cleared on session close. This keeps the established ToolAvailabilityStore mechanism unchanged; it is the only pre-existing session-scoped Tool setting store retained by this slice. Global Tool settings are untouched.
- The native CLI request deliberately omits `conversation_id` and `context_source`; the llama.cpp IPC contract explicitly permits that pair to be absent together. This avoids creating a synthetic persistent conversation. Consequently, the DB-backed managed-Context preparation/summary path is not active for CLI turns; Tool results remain in the current native turn and in-memory CLI history.

The implementation does **not** create a ConversationDatabase conversation row, persist Tool events, create a WebUI History entry, or persist CLI approval choices. It does not use `functional_test_mode` or create a second Tool executor.

**Focused validation to run next**
```bash
.venv/bin/python -m pytest \
  tests/test_manager_queue_submission.py \
  tests/test_plugin_action_authorization.py \
  tests/test_toolbox_tool_invocation.py \
  tests/test_toolbox_tool_operation_control.py \
  tests/test_toolbox_tool_activity.py \
  tests/test_toolbox_application.py \
  tests/test_toolbox_application_context.py \
  tests/test_toolbox_application_runtime.py \
  tests/test_toolbox_runtime_owner_client.py \
  tests/test_toolbox_runtime_owner_facade.py \
  tests/test_cli_inference.py \
  -q --tb=short
```

After focused tests pass, live-test `vramd shell` → `chat` with `web.search/web-search`, including a search request, an approval-required action, and session exit cleanup. Confirm the Tool call/result round-trip and that no conversation or Tool-event rows are created. Do not rerun the full suites unless the focused changes reveal a broader regression.


### Update blocker regression test correction (2027-01-01)

User ran `tests/test_cli_toolbox_inventory.py`: **34 passed, 1 failed**. The sole failure was a stale assertion in the committed-dependency test: it still expected the “No dependent package or process was force-stopped” line from the old automatic-retry path, although committed dependency blockers now correctly return before any retry. Renamed the test and changed that assertion to require the line to be absent. Test-only commit: `37f6f98`. Focused rerun pending user validation.

### Confirmed latest CLI chat correction

The user confirmed that the Runtime Owner socket/lifecycle issue is fixed:
- `vramd shell` → `chat` → `/tools` now returns the Tool inventory.
- The Runtime Owner is gone after the shell application exits, as required.

A second issue was exposed: inventory visibility did not mean opted-in Tool runtimes and their dependencies had started. WebUI startup already calls the shared `start_auto_start_tools()` operation, but CLI chat did not.

The correction is committed as **`8515c85`**:
- CLI chat starts its manager and manager-owned Runtime Owner.
- It invokes the existing Runtime Owner `start_auto_start_tools()` operation before accepting chat input.
- It respects persisted global and per-Tool Auto-start settings. It does not start every globally enabled Tool and does not change per-chat availability rules or Integration dependency/selection rules.

The user was asked to verify that `mock-test-tool` has its individual Auto-start preference enabled if it still does not start, and to check whether `web.search`'s Integration connection and dependent Service become ready after Auto-start.

### Latest focused test result

The user ran:

```bash
.venv/bin/python -m pytest \
  tests/test_cli_inference.py \
  tests/test_cli_shell.py \
  tests/test_cli_toolbox_inventory.py \
  tests/test_cli_execution.py \
  -q --tb=short
```

Result after the test-fixture correction: **82 passed in 2.93s** across all four focused CLI modules. This validates the inference tests together with shell, Toolbox inventory, and CLI execution coverage.

### CLI inference test-fixture correction (2027-01-01)

The four failures above were caused by inference-focused tests passing minimal fake Managers into `handle_chat()` without isolating the separate Toolbox session dependency. Chat startup intentionally applies the manager-owned Runtime Owner Auto-start policy; the minimal test doubles cannot provide the real API/application services used by `CLIToolSession`.

- Added a small `_stub_cli_tool_session()` helper to the four inference-only tests. It isolates chat prompt/inference behavior from Toolbox startup.
- Dedicated tests for CLI Tool-session Auto-start, inventory reuse, chat-scoped availability and cleanup remain unchanged and continue to exercise the Toolbox integration separately.
- No production code or Runtime Owner lifecycle/Auto-start behavior was changed.
- Commit: `1cc8c24893b01bf66f17d6d45de7d1350c706ff0`.
- **User validation confirmed (2027-01-01):** all four previously failing tests passed (`4 passed in 5.34s`), followed by all four focused CLI modules (`82 passed in 2.93s`). The correction is validated at both targeted and focused-suite levels.

### Agreed remaining work, in order

The goal is to finish this phase with a reliable, tested CLI and Toolbox foundation, not expand scope.

**Stage 1: CLI package update blocker handling**
- There is one package update command. It updates a package as a whole, whether that package provides Tools, Integrations, or both. Do not create or assume separate Tool-update and Integration-update CLI workflows.
- Guided active-use and dependency-blocker handling is implemented at the CLI boundary. The Runtime Owner now preserves a specific active Integration lease blocker; dependency failures include blocker codes, provider/resource identities and the plan's actionable messages.
- The CLI makes one automatic retry for recognized active-use/dependency blockers after the user has already confirmed that the Runtime Owner may orderly-stop the target package's own runtime. It never force-stops dependent packages. If still blocked, it reports the blocker and exits cleanly.
- The package's own Plugin runtime and Integration processes continue to be stopped only by the existing owner mutation guard/barrier. Dependency ownership, compatibility checks, mutation guards/barriers and rollback safety remain unchanged.
- Implementation is committed. The user has live-tested the successful Tool-package update path: `mock.integration.tool` updated to **v0.1.1**. The Integration-package update was correctly blocked because a separate Tool package still has a committed dependency on its package-owned provider; that behavior is intentionally retained for now.

**Stage 2: Stabilisation and testing**
- The full Python suite is now user-validated: **3,387 passed in 2,351.39s (39m 11s)** on 2027-01-01.
- The full JavaScript suite is user-validated: **193 passed, 0 failed, 0 skipped**.
- The user confirmed that all `bwrap` processes disappeared after the pytest run; they belonged to the previous test processes.
- The broad regression gate is therefore complete. Keep focused tests for subsequent CLI Tool-invocation changes, then perform live CLI/WebUI acceptance.
- Distinguish genuine regressions from stale or incorrectly configured tests; do not assume a failure is stale without examining it.
- Keep the already user-confirmed WebUI duplicate Tool-card issue closed.

**Stage 3: CLI usability polish**
- Only after the update workflow and stabilisation are complete, address the smaller CLI usability issues the user identifies.
- No speculative redesign, unrelated cleanup, or scope expansion.

### WebUI JavaScript suite checkpoint (2027-01-01)

The first broad JavaScript run reported **190 passed, 3 failed**. All three failures were source-location assertions left behind by the API-to-Runtime-Owner boundary extraction, not missing WebUI behavior:
- Integration instance readiness/configuration resolution now lives in `toolbox_application_context.py`, not `api/server.py`.
- Tool summary-default inventory fields and preference reads now live in `toolbox_application_context.py`.
- Integration overlay response construction, including `config_schema`, now lives in `toolbox_application_context.py`.

The HTTP API still delegates these operations through the Runtime Owner. Update the three tests to inspect the owning application-context module while retaining the API delegation assertions. Validation of the adjusted tests and the full JavaScript suite is pending user rerun.

### Immediate next action

**The successful live Tool-package update path is now confirmed.** First run the focused planner regression module covering external provider retention and stable consumer-edge identity. Then continue Stage 2: run the broader Python and JavaScript suites, investigate genuine failures, and complete remaining live CLI/WebUI acceptance. The Integration-provider dependency blocker is an accepted current limitation, not a bug to redesign in this phase.

```bash
.venv/bin/python -m pytest \
  tests/test_cli_toolbox_inventory.py \
  tests/test_integration_process_runtime.py \
  tests/test_package_management_service.py \
  tests/test_toolbox_application.py::test_application_updates_package_inside_owner_runtime_mutation_guards \
  -q --tb=short
```

**Workflow constraints:** Use GitHub for repository inspection and edits; do not use Desktop Commander or create a branch. The user runs local tests/builds/live checks. Keep implementation slices bounded, record user validation only after the user reports it, and update this roadmap rather than duplicating the P9 handover elsewhere.

## 1. Current position

P9 is the work to make `vramd toolbox` a complete terminal administration surface for the existing WebUI Toolbox, using the same domain services and persistent stores. CLI operations must work independently of the WebUI/API process. Runtime state and package mutations must be owned and coordinated by the persistent Runtime Owner, not inferred from persisted settings or obtained by calling the WebUI API.

The Runtime Owner architecture and a substantial portion of its operation surface are implemented. The Runtime Owner is an application-managed process: the manager starts it, owns its child process handle, and shuts it down with the application. CLI commands may attach to an already-running WebUI-owned instance, but must not take over its shutdown. The remaining work is primarily:
1. finish the current API-to-owner boundary audit and validate the latest shared recovery change;
2. connect the remaining Manage lifecycle commands to the Runtime Owner and prove safe standalone semantics;
3. finish and validate the remaining Settings CLI commands;
4. run integrated standalone acceptance.

P9 must be completed before resuming P6 C3 Tool activation/invocation work.

## 2. Status at a glance

Statuses below distinguish user-validated work from code that is implemented but not yet validated.

| Area | Status | What that means |
|---|---|---|
| P9.0.1 shared package install service | **Complete · user-validated** | Shared local package transaction service and CLI recovery-before-Manage preflight exist. |
| P9.0.2 shared update/uninstall transactions | **Service extraction implemented** | Shared update/uninstall transaction operations exist. CLI update/uninstall are still API-backed and are not standalone-ready. |
| P9.0.3 Runtime Owner and API boundary | **Implemented · final audit/validation in progress** | Persistent owner, authenticated client/facade, RPC dispatch, Integration/Service/Tool lifecycle ownership and many settings operations are implemented. Latest API recovery delegation still needs focused validation. |
| P9.1 CLI foundation/inventory | **Partially complete** | Local package build/inspect and owner-backed package/Tool inventory exist. Recheck all inventory/readiness output against the standalone contract. |
| P9.2.1 package build/inspect | **Complete · user-validated** | Both legacy and explicit build forms remain; inspect is read-only. |
| P9.2.2 Manage install | **Implemented · user-validated focused recovery tests** | Local shared-service install and recovery-before-install are in place. |
| P9.2.3 Manage update/uninstall | **Implemented · focused validation complete; live acceptance pending** | CLI uses standalone Runtime Owner operations with shared runtime/Integration safeguards. Live CLI update/uninstall with API stopped and API/CLI contention remain. |
| P9.2.4 Manage start/stop/Force Shutdown | **Manager lifecycle implemented · acceptance pending** | Runtime Owner startup/shutdown is manager-owned for API, CLI chat and shell. Remaining command-level lifecycle acceptance and live checks are tracked below. |
| P9.2.5 integrated Manage lifecycle acceptance | **Not started** | Depends on 2.3 and 2.4. |
| P9.3 Integration connection CRUD | **Complete · user-validated** | Owner-backed CLI list/show/add/update/enable/disable/remove. |
| P9.4 global Integration defaults | **Complete · user-validated** | Owner-backed list/set/clear. |
| P9.5.1 global and per-Tool preferences | **Complete · user-validated** | Auto-start master, availability, per-Tool Auto-start, summary preference/default reset and any-chat authorization. |
| P9.5.2 manifest-declared Tool configuration | **Implemented · user validation pending** | Owner-backed config show/set with schema validation and preservation of unrelated/reserved config. |
| P9.6 sandbox policy administration | **Not started** | CLI global policy, per-plugin overrides, effective display and reset. |
| P9.7 integrated parity/acceptance | **Not started** | Cross-surface and API-stopped acceptance, then permanent documentation reconciliation. |

Do not upgrade a status based only on implementation commits. User test output is the validation record.

## 3. Immediate next action

<badge color="warning">NEXT · FOCUSED VALIDATION REQUIRED</badge>

The latest code change removed the duplicate Installation Manager recovery/bootstrap implementation from `BetterVRAMdAPI`. API startup now constructs the shared `PackageManagementService` and calls its locked `recover()` method. Tool-inventory preparation uses the same shared recovery path.

The change is documented in the historical P9 file under **“Remaining API-side Toolbox references audit”**. Implementation commits recorded there:
- `d6bed32` — shared API recovery adapter and removal of API-owned duplicate recovery logic.
- `a551a6d` — startup/recovery regression tests.
- `6d0d0cf` — Tool-inventory preparation uses shared recovery.

User validation completed on 2027-01-01: the exact four-test selection passed **4 passed in 7.12s**.

Command used:

```bash
.venv/bin/python -m pytest \
  tests/test_api_server.py::test_api_startup_uses_shared_package_recovery_before_tool_auto_start \
  tests/test_api_server.py::test_api_startup_recovers_committed_plugin_removal \
  tests/test_api_server.py::test_api_startup_defers_credential_cleanup_when_secret_service_is_unavailable \
  tests/test_api_server.py::test_api_start_waits_for_an_in_progress_stop_then_restarts \
  -q --tb=short
```

The API-boundary audit is now unblocked.

Recent adjacent user validation already recorded in the historical document:
- Tool component settings read through Runtime Owner: **1 passed in 9.68s**.
- Native Worker summary preference, missing-manifest-default and inventory delegation selection: **3 passed in 29.48s**.
- Chat-scoped Tool availability owner/API selection: **8 passed in 23.02s**.
- Tool inventory application/client/facade/API selection: **7 passed in 70.04s**.
- Broad plugin suite after owner migrations: **1,225 passed in 60.15s**.

These are separate checkpoints, not substitutes for the four tests above.

## 4. Remaining work, in dependency order

### A. Finish P9.0.3 API/Runtime Owner boundary audit

After the immediate tests pass:

**Audit checkpoint — approval listing route**

- The API route `GET /v1/plugins/approvals` bypassed the existing `BetterVRAMdAPI.list_plugin_approvals()` adapter and read `plugin_action_authorization.list_approvals()` directly from the API-local application context.
- Changed the route to use the adapter. Normal persistent-owner execution now reads through the typed Runtime Owner facade; the explicit in-process lifecycle-owner compatibility path remains intact.
- Added `test_plugin_approval_api_delegates_listing_to_runtime_owner_adapter`.
- Implementation commits: `0b58d8c65aa0cc4b4e53053620787a740d531b74` (API route), `45fc4450df77ba85bdc5475ccec7331b3c65c4a5` (regression test).
- User validation completed on 2027-01-01: **2 passed in 16.65s**. The approval-listing route correction is now user-validated.

**Chat-scoped Integration selection/configuration-overlay audit**

The remaining direct API-to-store paths are:

- `GET /v1/plugins/integrations/selections?conversation_id=...`: builds the component catalog, lists Integration instances, and resolves both global and effective chat selection directly through the API-local `integration_config_store`.
- `POST /v1/plugins/integrations/selections` with `conversation_id`: builds the catalog, writes the chat selection, then resolves the effective selection in the API process.
- `DELETE /v1/plugins/integrations/selections` with `conversation_id`: clears the chat selection directly in the API process.
- `GET /v1/plugins/integrations/instances/{plugin}/{component}/{instance}/config-overlay?conversation_id=...`: resolves the Integration component and instance, reads the base config and sparse overlay, resolves effective config, and fingerprints it in the API process.
- `PUT /v1/plugins/integrations/instances/{plugin}/{component}/{instance}/config-overlay`: validates/persists the overlay and resolves the effective config directly in the API process.
- `DELETE /v1/plugins/integrations/instances/{plugin}/{component}/{instance}/config-overlay`: clears the whole overlay or one path and resolves the effective config directly in the API process.

The typed Runtime Owner surface initially had only Integration instance CRUD and global selection list/set/clear operations. The focused implementation below extends the canonical owner surface with chat-scoped selection and overlay operations.

**Adjacent API boundary regression-test cleanup (2027-01-01):** a subsequent focused run exposed two stale test expectations, unrelated to the chat-scoped Integration routes:
- The in-process application runtime deliberately receives an API adapter callback for Tool Auto-start, so `start_tool_components` is not a method bound to the runtime object. Updated the runtime-graph test to assert the callback delegates to the API adapter.
- The persistent Runtime Owner contract is `runtime_snapshot()`; the facade retains `plugin_runtime_snapshot()` only as a compatibility alias. Updated the API adapter test double to expose the canonical owner method.
- Test-only commits: `ef845cfd8dd2e59d2a603e3794d08200ccf46080` and `13029f1a69fb32a73c7bd010ebd94d398cdc5089`.
- Follow-up local result: the snapshot fixture correction passed; the first revised graph test still failed because it invoked real plugin discovery without an installed-plugin fixture. Corrected it again to stub `runtime.start_plugin_components` and verify the graph callback delegates to that runtime operation. Test commit: `91413951285493703697a537bf6128c0236b8a13`.
- User validation completed: the two corrected runtime-graph/owner-fixture tests passed (**2 passed in 5.51s**).

**Boundary conclusion:** these are normal-path domain operations, not HTTP adaptation. The API retains request-shape validation, conversation existence checks, URL/path parsing, and HTTP error/status mapping. Catalog construction, instance lookup, selection resolution/mutation, overlay validation/persistence, effective-config resolution, and fingerprinting now execute inside the Runtime Owner/application context.

**Implementation checkpoint (2027-01-01):**
- Extended `ToolboxApplicationContext` with chat-scoped selection set/clear and overlay get/put/clear operations. Chat selection listing now returns the existing global/effective response shape and `chat_override_active`.
- Added owner application dispatch operations, typed Runtime Owner client methods, and facade methods.
- Added API adapters for both the persistent owner and the explicitly injected in-process compatibility path.
- Replaced all six direct API-local selection/overlay paths with those adapters. The API still validates request shape and conversation existence, parses the instance URL, and maps Integration errors to HTTP responses.
- Preserved blocked-dependency selection readability and overlay resolution with `allow_unready=True`; no disabled-connection behavior was changed.
- Added route-delegation, API-adapter, application-dispatch, and typed-client tests.
- Implementation commits: `ba7ddaa` (context operations), `f773f11` (application dispatch), `d7ef48e` (typed client), `44acaa6` (facade), `00c7113` (API adapters), `24b824f` (route delegation).
- Test commits: `475b291`, `725a226`, `fdb4f88`, `ee524f1`, `3e944d5`.
- Follow-up compatibility fix: `e2876f8` preserves the no-argument global-list adapter contract for existing narrow test doubles.
- **User validation completed on 2027-01-01:** the eight-test focused command initially reported 7 passed and one stale expected-call-shape failure. After correcting that test expectation in `a8a10d6`, the isolated failing test passed (**1 passed in 3.71s**). Together these results validate all eight focused tests. The chat-scoped Integration selection/config-overlay slice is now user-validated.

Focused validation command:
```bash
.venv/bin/python -m pytest \
  tests/test_api_server.py::test_integration_chat_config_overlay_api_reads_merges_and_resets_paths \
  tests/test_api_server.py::test_integration_selection_api_supports_global_defaults_chat_overrides_and_reset \
  tests/test_api_server.py::test_integration_selection_api_remains_readable_when_dependency_is_blocked \
  tests/test_api_server.py::test_integration_selection_api_rejects_disabled_or_undeclared_instances \
  tests/test_api_server.py::test_chat_integration_selection_and_overlay_routes_delegate_to_runtime_owner \
  tests/test_api_server.py::test_api_global_integration_selection_adapters_delegate_to_injected_runtime_owner \
  tests/test_toolbox_application.py::test_application_dispatches_global_integration_selection_operations \
  tests/test_toolbox_runtime_owner_client.py::test_typed_owner_client_maps_global_integration_selection_operations_to_rpc \
  -q --tb=short
```

**Conversation-deletion Integration overlay cleanup boundary**

The conversation DELETE route previously reached through `owner.manager.integration_config_store.clear_chat_config_overlays()` after the conversation database committed the deletion. This bypassed the canonical Runtime Owner in persistent-owner execution.

Implementation now delegates bulk cleanup through the owner/application boundary:
- Added `ToolboxApplicationContext.clear_chat_integration_config_overlays()`, which invokes the existing store bulk-delete method and returns the removed count.
- Added the `toolbox.integration-config-overlay.clear-conversation` application operation, typed client method, and Runtime Owner facade method.
- Added the API adapter for persistent-owner execution and the explicit in-process compatibility path.
- Replaced API-local store access in the DELETE route with the adapter. Conversation deletion remains in the API. Overlay cleanup remains best-effort after deletion: failures are logged and do not change the successful deletion response.
- Added application-dispatch, typed-client, API-adapter, and conversation-delete success/failure regression coverage.
- Implementation commits: `21c7587` (context), `00817ef` (application), `590ba97` (client), `2d51358` (facade), `7b394c2` (API).
- Test commits: `fac792b` (application), `382084a` (client), `8efda1b` (API tests).
- **User validation completed on 2027-01-01:** focused command passed (**5 passed in 37.00s**). Conversation-deletion Integration overlay cleanup is now validated.

Focused validation:
```bash
.venv/bin/python -m pytest \
  tests/test_api_server.py::test_conversation_delete_cleans_integration_config_overlays \
  tests/test_api_server.py::test_conversation_delete_succeeds_when_integration_overlay_cleanup_fails \
  tests/test_api_server.py::test_api_global_integration_selection_adapters_delegate_to_injected_runtime_owner \
  tests/test_toolbox_application.py::test_application_dispatches_global_integration_selection_operations \
  tests/test_toolbox_runtime_owner_client.py::test_typed_owner_client_maps_global_integration_selection_operations_to_rpc \
  -q --tb=short
```

Preserve the established behavior: conversation existence/deletion remains API/database work; cleanup is owner-held and best-effort. Do not change disabled-connection behavior.

**Approval mutation boundary identified and implemented (2027-01-01)**

The three approval mutation routes (`approve-once`, `remember`, and `revoke`) previously invoked `owner.plugin_action_authorization` directly in the API process. These operations mutate pending approval state or persistent authorization records, so they belong to the canonical Runtime Owner.

- Added `toolbox.approvals.approve-once`, `toolbox.approvals.remember`, and `toolbox.approvals.revoke` application operations.
- Added typed Runtime Owner client and facade methods.
- Added API adapters for persistent-owner and explicit in-process compatibility execution; remote authorization errors are translated back to `ActionAuthorizationError` to preserve HTTP status/error mapping.
- Replaced direct authorization-service access in the three HTTP routes. Request validation and HTTP response shaping remain in the API.
- Added application, client, API adapter, and route delegation tests.
- Commits: application `bdd90b3`; client `bb8f6fe`; facade `018caa1`; API `0dac21f`, `8e5ca8f`; tests `c168520`, `d135166`, `9814c9c`, `75bd6c2`.
- **User validation completed on 2027-01-01:** the focused six-test selection passed (**6 passed in 68.90s**). Approval mutation delegation is now user-validated.

Focused validation:
```bash
.venv/bin/python -m pytest \
  tests/test_api_server.py::test_plugin_approval_mutation_routes_delegate_to_runtime_owner_adapters \
  tests/test_api_server.py::test_api_approval_mutation_adapters_delegate_to_injected_runtime_owner \
  tests/test_api_server.py::test_plugin_approval_api_reviews_chat_scope_and_revokes_exact_action \
  tests/test_api_server.py::test_plugin_approval_api_rejects_unknown_pending_requests \
  tests/test_toolbox_application.py::test_application_dispatches_plugin_approval_mutations \
  tests/test_toolbox_runtime_owner_client.py::test_typed_owner_client_maps_approval_mutations_to_rpc \
  -q --tb=short
```

Preserve owner-only pending approval state and existing `ActionAuthorizationError` mapping. Do not move API-side conversation/tool-event continuation orchestration as part of this slice.

Next: continue Section 4A audit for remaining normal-path API access to Toolbox-owned state or lifecycle. The chat Tool approval-resolution path was inspected: when a persistent Runtime Owner is attached, `resolve_plugin_approval()` delegates the durable event/authorization/invocation transaction to `owner.resolve_tool_approval()` and uses the returned result only to resume the API-owned Worker/native Tool-protocol continuation. Its direct database/availability/authorization fallback is limited to the explicit no-owner embedded/fixture path. Preserve that compatibility path and the API-owned continuation registry; no change is indicated in this slice.

The `_build_chat_tool_catalog()` boundary has now been implemented and locally validated. Runtime Owner builds a fresh catalog snapshot from its installed Plugin discovery and canonical per-chat Tool availability service, returning model-facing definitions plus exact ephemeral-name-to-action bindings. The typed client validates the snapshot; the API reconstructs its existing `ModelToolCatalog` for inference and dispatch. The explicit embedded/test compatibility path dispatches through the local Toolbox application. Worker orchestration, queued catalog lifetime, function-name resolution, and continuation callbacks remain API-side. The existing builder still enforces fail-closed availability filtering and the 128-definition cap. Focused validation: the first run passed 11 tests and exposed a test-fixture branch-selection error in the API delegation test; after correcting the fixture to clear its injected lifecycle/runtime owner references, the isolated failing test passed (**1 passed in 15.06s**), completing the 12-test focused slice.

**Lazy Runtime Owner attachment during approval resolution (2027-01-01):** `resolve_plugin_approval()` previously selected the persistent Runtime Owner only when `_toolbox_runtime_owner` was already cached on the API object. A pending approval can survive an API restart, while owner attachment is lazy, so the first approval-resolution request after restart could incorrectly enter the API-local compatibility transaction. Updated the method to attach through `_get_toolbox_runtime_owner()` when a canonical installation state path exists and no explicit in-process lifecycle owner was injected. The explicit lifecycle-owner/pathless embedded fallback and API-owned Worker continuation delivery remain unchanged. Added `test_pending_approval_lazily_attaches_persistent_runtime_owner`.

The first implementation attempt placed the lazy attachment in `cancel_plugin_action()` rather than `resolve_plugin_approval()`; the focused regression exposed that placement error. The misplaced change was reverted and the attachment was moved to the approval resolver itself.

- Corrected implementation commit: `78c7552debd019b848f4efe09d9b14e9917b42f9`.
- **User validation completed on 2027-01-01:** the focused approval-resolution selection passed (**3 passed in 87.55s**), including the lazy-attachment regression, native Worker live-turn resume, and existing approval review/revoke behavior.

Validation command:
```bash
.venv/bin/python -m pytest \
  tests/test_api_server.py::test_pending_approval_lazily_attaches_persistent_runtime_owner \
  tests/test_api_server.py::test_native_worker_approval_resolution_reports_live_turn_resume \
  tests/test_api_server.py::test_plugin_approval_api_reviews_chat_scope_and_revokes_exact_action \
  -q --tb=short
```

**Lazy Runtime Owner attachment for Tool cancellation and Force Quit (2027-01-01):** the same API-restart gap also existed in `cancel_plugin_action()` and `force_quit_plugin_action()`. Both methods used the persistent owner only when it was already cached, then fell back to the API-local operation control. A live Tool process and its operation-control handle can remain in the persistent Runtime Owner after the API process restarts. Both methods now lazily attach to the persistent owner when the canonical installation state path exists and no explicit in-process lifecycle owner was injected. Pathless/explicit embedded compatibility behavior is unchanged.

- Implementation commit: `0acaaad03776f9751af7ce2cefc57ce6aaf5457b`.
- Regression tests: `test_tool_cancellation_lazily_attaches_persistent_runtime_owner` and `test_tool_force_quit_lazily_attaches_persistent_runtime_owner`.
- Test commit: `6d8ea089b1a4ce83860cadf35e8ec295bfa7f625`.
- **User validation completed on 2027-01-01:** focused selection passed (**5 passed in 148.31s**), covering both new restart cases, lazy approval resolution, persisted cancellation terminal event, and exact-event Force Quit API behavior.

Validation command:
```bash
.venv/bin/python -m pytest \
  tests/test_api_server.py::test_tool_cancellation_lazily_attaches_persistent_runtime_owner \
  tests/test_api_server.py::test_tool_force_quit_lazily_attaches_persistent_runtime_owner \
  tests/test_api_server.py::test_pending_approval_lazily_attaches_persistent_runtime_owner \
  tests/test_api_server.py::test_confirmed_tool_cancellation_persists_cancelled_terminal_event \
  tests/test_api_server.py::test_plugin_operation_force_quit_api_requires_exact_active_conversation_event \
  -q --tb=short
```
```bash
.venv/bin/python -m pytest \
  tests/test_api_server.py::test_tool_cancellation_lazily_attaches_persistent_runtime_owner \
  tests/test_api_server.py::test_tool_force_quit_lazily_attaches_persistent_runtime_owner \
  tests/test_api_server.py::test_pending_approval_lazily_attaches_persistent_runtime_owner \
  tests/test_api_server.py::test_confirmed_tool_cancellation_persists_cancelled_terminal_event \
  tests/test_plugin_operation_force_quit_api_requires_exact_active_conversation_event \
  -q --tb=short
```


**Section 4A audit conclusion (2027-01-01):** the remaining `vramd/api/server.py` references were traced to their call paths. Normal persistent-installation paths now delegate installed-package inventory/status, Tool catalog construction, Tool invocation and durable Tool event/approval transactions, Integration selection/config-overlay operations, approval listing/mutations, lifecycle operations, cancellation and Force Quit to the Runtime Owner/application context. The API retains HTTP validation/error mapping, chat/Worker orchestration and continuation delivery. Remaining direct service references are confined to explicit embedded/fixture compatibility adapters, injected lifecycle-owner paths, cleanup of caller-owned in-process runtimes, or the dedicated functional-test execution path. No further production-path ownership leak was identified in this audit pass.

The API-restart edge case for pending approvals, cancellation and Force Quit is covered by lazy persistent-owner attachment and user-validated regression tests. Startup/shutdown and rollback continue to distinguish a persistent owner attachment from a caller-owned compatibility runtime. No changes were made to deferred disabled-Integration connection semantics.

**Section 4A acceptance:** satisfied by the focused implementation/audit checkpoints recorded above. The full test suite remains independently tracked and is not implied by these focused validations.

**Historical transition note:** this was the next action at the time of the Section 4A audit. It has since been implemented and focused-validated as recorded in Section B. Follow the current handover at the top of this document for today's work.

### B. Complete P9.2.3 Manage update/uninstall as standalone operations

<badge color="success">IMPLEMENTED · FOCUSED VALIDATION PASSED · LIVE ACCEPTANCE PENDING</badge>

The CLI mutation path has been moved off the WebUI API and onto the existing persistent Runtime Owner operations. Do not rebuild package update/uninstall transactions.

Implemented:
1. `manage update` now runs local package-journal recovery and the target cleanup guard, then attaches through `ToolboxRuntimeOwnerFacade` and calls the typed `update_package()` operation with an absolute, owner-local package path.
2. `manage uninstall` follows the same recovery/cleanup sequence and calls typed `uninstall_package()`, preserving retain/delete data policy and cleanup-pending output.
3. Removed the CLI `ToolboxAPIClient`, `ToolboxRuntimeStatusClient`, API preflight, HTTP request construction, API authentication dependency and API endpoint configuration from package mutation.
4. Updated confirmation text/help. Update warns that the Runtime Owner may orderly-stop the package runtime. Uninstall still confirms explicitly; delete-data still requires typing the exact Plugin ID. Non-interactive calls fail closed without `--yes`.
5. The existing owner operations were audited rather than duplicated:
   - Update reserves the Plugin runtime mutation guard with orderly stop allowed, begins the Integration package-mutation barrier, captures active Managed Service references, and delegates dependency/ownership planning plus the journaled update/rollback to `PackageManagementService.update_package()`. Active dependent Service references remain blockers.
   - Uninstall reserves the Plugin runtime mutation guard, begins the Integration package-mutation barrier, captures active references, and delegates quarantine, dependency graph commit, registry mutation and configuration/credential cleanup to `PackageManagementService.uninstall_package()`. It also releases Managed Service dependencies and records cleanup-pending when cleanup cannot complete.
   - Both operations execute inside the persistent Runtime Owner, so API and CLI share the same live runtime graph, mutation guards and Integration leases/barrier. The package service's canonical Installation Manager operation lock serializes journaled package mutation/recovery across processes.
6. Extended the typed Runtime Owner client to use its long package-operation timeout for update and uninstall as well as install; the ordinary 2-second timeout remains for short control/status RPCs.
7. Added CLI regression coverage for owner dispatch, local recovery ordering, absence of WebUI configuration/API dependency, confirmation and cleanup-pending reporting. Existing application tests cover owner-side mutation guard/barrier ordering, active references and Managed Service release; typed client/facade tests cover RPC forwarding.

Implementation commits:
- `a7790fa03a8a56e7d3c9ea0915089d962fe06b29` — long timeout for package mutations.
- `73f8ef0a2dfa559eb24fd6caef9a18f120e9656a`, `8b8179f8d442e31e7a8e62f63a36b5be2d8e9d60`, `10761def086fb4e33f07fc7fe61ce69a2e0559b2`, `87c516c42f08fe48dab3425ac73228defd163353` — standalone CLI owner dispatch and removal of API dependencies/help cleanup.
- `47c52be370fe728171ecfc4204d61bf8c4bf3240`, `190ba57ed8ab63078e09b7a0502e89dae4df2e6a`, `d6e1cb23dd983ccfc992febeb5d26eb58e07e2b0`, `17c703c8f7a8c08d227743b2d2461f91d51d4241` — CLI regression coverage, including explicit non-interactive `--yes` use.
- `4046486c9d03269b3207b01b98e3c853c54cc24a` — long-timeout regression coverage.
- `3f535243ca765281e89884f206ea275469a1eaa0` — preserve zero-argument facade forwarding for global Integration selection listing.

**User focused validation completed on 2027-01-01:** the complete 76-test Section B selection passed (**76 passed in 8.57s**). The first run exposed a facade compatibility issue; after the forwarding fix above, the full selection passed.

Validation command:
```bash
.venv/bin/python -m pytest \
  tests/test_cli_toolbox_inventory.py \
  tests/test_toolbox_application.py::test_application_updates_package_inside_owner_runtime_mutation_guards \
  tests/test_toolbox_application.py::test_application_uninstalls_package_inside_owner_runtime_mutation_guards \
  tests/test_toolbox_application.py::test_application_uninstall_delete_policy_uses_owner_credential_store \
  tests/test_toolbox_runtime_owner_client.py::test_typed_owner_client_updates_package_with_owner_local_source_path \
  tests/test_toolbox_runtime_owner_client.py::test_typed_owner_client_uninstalls_package_with_explicit_data_policy \
  tests/test_toolbox_runtime_owner_client.py::test_typed_owner_client_uses_longer_timeout_for_all_package_mutations \
  tests/test_toolbox_runtime_owner_facade.py \
  tests/test_package_management_service.py \
  -q --tb=short
```

Focused validation is complete. Remaining acceptance: perform a live CLI update and uninstall with the WebUI/API stopped, plus confirm that API and CLI contend through the same live Runtime Owner guards. Do not mark P9.2.3 complete until those live checks are reported by the user.

Historical details: `P9_TOOLBOX_CLI_SLICES_TEMP.md`, sections **P9.2.3**, **Owner-side package uninstall operation**, **Owner-side package update operation**, and **CLI standalone package recovery regression coverage**.

### C. P9.2.4 Manage runtime lifecycle — manager registration implemented; acceptance pending

Add/complete:
- `toolbox manage start PLUGIN`
- `toolbox manage stop PLUGIN`
- `toolbox manage force-shutdown PLUGIN`

Requirements:
1. All operations go through the persistent Runtime Owner. No API HTTP fallback.
2. Preserve package-level lifecycle semantics and the full Tool → Integration → Managed Service dependency graph.
3. Preserve startup ordering, rollback, stop/reap guarantees, leases, process-sharing safety and uncertain-child fail-closed behavior.
4. Force Shutdown must retain dependency closure, active Tool operation interruption, durable terminal-event verification and explicit danger confirmation.
5. **Current approved lifecycle:** Runtime Owner lifetime follows the application manager. The manager starts it and shuts it down with the application. CLI chat/shell must register and use the same manager-owned component; a CLI attaching to a WebUI-owned instance must leave shutdown to the WebUI manager. No Runtime Owner may run independently after its owning application exits. (This supersedes the earlier one-shot persistence wording.)
6. Runtime status must be authoritative. If the owner cannot establish status, report unknown/error; never fabricate stopped/ready.
7. Test concurrent CLI/API operations and owner shutdown/restart behavior.

**Acceptance:** start/stop/Force Shutdown work with API/WebUI stopped, preserve dependency semantics, and obey application-scoped lifetime. A one-shot CLI invocation leaves no Runtime Owner or managed child processes running when it exits.

Historical details: `P9_TOOLBOX_CLI_SLICES_TEMP.md`, **P9.2.4** and Runtime Owner lifecycle/dispatcher sections.

### D. Finish P9.1 inventory/readiness consistency

**Synchronous Tool invocation RPC timeout correction (2027-01-01, implementation pending focused validation):**

The first live WebUI Tool invocation after the inventory fix timed out in the Runtime Owner IPC receive path while waiting for toolbox.tool.invoke. The typed client was sending this synchronous owner operation through its ordinary 2-second control-RPC client. The owner-side authorization/dispatch path can take longer (the invocation service's default authorization timeout is 30 seconds), while the API-side event-delivery loop polls the durable event separately.

- Added a dedicated tool_invocation_timeout client, defaulting to 60 seconds, and routed only toolbox.tool.invoke through it.
- Ordinary event reads, approval resolution, cancellation, Force Quit, status/control RPCs retain the short default timeout. Package operations and Auto-start retain their existing independent timeout clients.
- Added regression coverage asserting the Tool invocation request uses the dedicated timeout and does not change the other operation timeouts.
- Implementation/test commits are recorded in the latest branch history; focused validation is pending.

**Runtime Owner inventory response-envelope correction (2027-01-01, implementation pending user validation):**

Live API startup exposed that the component readiness catalogue and Tool inventory dispatcher operations returned raw lists, while the Runtime Owner IPC success contract requires a JSON object/Mapping. The owner therefore rejected both operations with `Runtime Owner operation returned an invalid result`, making `GET /v1/plugins/components` and `GET /v1/plugins/tools` unavailable.

- Changed both dispatcher results to the object envelope `{"items": [...]}`.
- Updated the typed client to validate and unwrap `items`, preserving the existing list return shape for API callers.
- Updated application-dispatch and typed-client regression fixtures.
- Implementation commits: `3f0e969afafaef0793611089ae1705032b64f763` (dispatcher), `f16b8d93f03da5751fa581836c0bd386006c92bc` (typed client), `61ed220ccca5e4e53e1bc41cdf1ee08cdd6e2c32`, `ddfc1cff9a7ded419b0b11f28d81990776942f4e`, and `96d0fde5d250cd1a8e67ea5c189f2e1f00a2d2f5` (tests).
- Focused validation and live API endpoint checks remain pending. Do not mark inventory/readiness consistency complete until user results are reported.

Revisit the original P9.1 checklist after the owner-backed package and Tool inventory migrations:
- `manage list/show/components` should use authoritative owner inventory/readiness where available.
- Clearly distinguish package installation state, component readiness, configured Integration instance enabled state, and actual process runtime state.
- Never label persisted enabled configuration as a running process.
- Report unknown when no live owner status can be obtained.
- Keep list output concise and show commands detailed/actionable.
- Verify orphan inventory and package detail behavior remain compatible.

Do not reopen already validated Integration connection CRUD or global Integration defaults unless a concrete regression requires it.

### E. Validate P9.5.2 manifest-declared Tool configuration

Run the focused Python selection already recorded in the historical section for P9.5.2. Verify:
- config show reads through the Runtime Owner;
- config set accepts a JSON object patch;
- invalid/unreadable/non-object input is rejected before owner startup/contact;
- schema validation remains owner-side;
- unrelated plugin config and reserved `bettervramd_*` fields survive;
- no secrets are accepted or printed.

No JavaScript tests are needed unless WebUI files change.

### F. Implement P9.6 sandbox policy administration

Implement:
- `toolbox settings sandbox show`
- global policy set for supported fields;
- per-plugin policy set with inheritance;
- per-plugin reset to global defaults.

Use existing Runtime Owner operations and sandbox policy store. Preserve exact supported fields, inheritance, validation, fail-closed defaults and effective-policy reporting. Explain that these policies apply to package-level Tool runtimes, not Integration/Managed Service processes. Do not overstate CPU/cgroup enforcement.

### G. P9.7 integrated acceptance and closeout

1. Check root/nested help and examples for consistency.
2. Check safe confirmations, non-interactive behavior and error messages.
3. Prove CLI mutations appear in WebUI and vice versa through shared stores.
4. Run Manage install/update/uninstall/start/stop/Force Shutdown with API/WebUI stopped.
5. Test owner attachment, concurrent API/CLI mutation, owner restart and recovery after interrupted package operations.
6. Run focused tests for each changed slice; only run broad suites when the accumulated change justifies it.
7. User runs final Python/JavaScript suites and interactive CLI acceptance.
8. Update permanent Toolbox architecture/implementation status documents with accepted behavior. Keep temporary handover documents temporary.

## 5. Architectural decisions and constraints to preserve

- Work only in `napolonia/betterVRAMd`, branch `vmm-sleep-wake`. Do not create a branch.
- Use GitHub for repository inspection and edits. The user runs local tests/builds/live checks. Do not use Desktop Commander.
- CLI and WebUI are independent applications. Neither may call the other or require the other's process.
- The persistent Runtime Owner owns live Toolbox lifecycle and authoritative runtime state. API and CLI are adapters/clients.
- Shared package-management services and persistent stores remain canonical. No CLI-only duplicate transaction/configuration format.
- Installation Manager recovery is journal-driven, idempotent and protected by the canonical operation lock. It must run from standalone CLI Manage operations, not only API startup.
- Preserve package mutation exclusion against active Plugin/Integration/Managed Service use. Do not weaken mutation guards to make CLI operations pass.
- Preserve the one authoritative Integration/Service process graph, leases, stop/reap guarantees, Force Shutdown semantics and cleanup-pending reporting.
- Persisted Integration instance enabled state is configuration, not process readiness.
- Keep chat-specific Integration overlays out of P9. They remain in Chat → Configure. Do not reopen deferred disabled-connection semantics unless explicitly requested.
- Keep P6 C3 per-chat Tool activation/invocation, chat approval UI and chat Tool activity out of P9.
- Do not add credential CRUD or secret command-line arguments. Keep secret values out of CLI output.
- No WebUI files changed means no JavaScript tests are required. Ask only for tests relevant to the changed files.
- Keep slices small. Record implementation separately from user validation. Never claim tests/live checks passed without the user's result.
- Provide bounded test commands; when useful, wrap shell snippets in `{ ...; } | wl-copy`.

## 6. Historical references

Use these for detailed design, implementation history, exact operation contracts and older test evidence:

- `docs/P9_TOOLBOX_CLI_SLICES_TEMP.md` — full P9 implementation history, operation contracts, owner RPC coverage, test checkpoints and previous CLI slices. Treat older status badges as historical unless this handover explicitly repeats their current status.
- `docs/TODO_NOW_TEMP.md` — general project handover and prior work. Its P6 material is not the active P9 roadmap.
- `docs/ARCHITECTURE.md`, `docs/ROADMAP.md`, `docs/DEVELOPMENT_STATUS.md`, and `docs/TOOLBOX/` — permanent architecture and project direction. Consult the relevant sections before changing ownership contracts.

**Historical next-session note superseded by the current handover above.** Preserve API-owned Worker continuation delivery and explicit embedded compatibility paths.


### Runtime Owner application-lifetime correction (2027-01-01)

The previous P9.2.4 requirement that a successful one-shot CLI `manage start` survive CLI exit was not an approved product decision and is superseded. betterVRAMd is one application: the application manager owns the Runtime Owner process and all package/Integration/Managed Service children. Manager shutdown must stop the Runtime Owner, which performs strict child cleanup before releasing its endpoint and singleton lock.

Implementation in progress:
- API entrypoint registers the Runtime Owner process as a manager-owned component before manager startup.
- CLI commands that use live Runtime Owner operations register the same component before manager startup; the normal CLI manager teardown then shuts down a Runtime Owner launched by that CLI invocation.
- A CLI attaching to a Runtime Owner already started by a live WebUI manager does not claim shutdown ownership.
- Client facades are attach-only; process launch belongs to the manager component.
- Startup rollback and shutdown failures retain strict Runtime Owner cleanup behavior.


### CLI chat Runtime Owner registration correction (2027-01-01)

The interactive CLI chat path also uses the Runtime Owner through its session-scoped `/tools` command. It now registers the Runtime Owner component before standalone chat manager startup. The long-lived `vramd shell` registers the component before starting its shared manager, and dispatches chat through that already-managed application. Thus `/tools` inventory and per-chat Tool overrides attach to a manager-started owner, and the owner is stopped when the standalone chat or shell application exits.


### CLI chat Toolbox Auto-start correction (2027-01-01)

CLI chat now invokes the Runtime Owner's existing `start_auto_start_tools()` operation after the manager has started and before accepting chat input. This applies the same persisted global and per-Tool Auto-start policy used by API startup. It does not implicitly start every globally enabled Tool: only Tools opted into Auto-start are eligible, and existing Integration selection/dependency readiness rules remain authoritative.


### Update-workflow scope clarification (2027-01-01)

The user confirmed that the intended update entrypoint is the single `vramd toolbox manage update` command. It updates an entire installed package, regardless of whether its manifest provides Tools, Integrations, or both. Do not conflate this with Integration instance configuration CRUD (`toolbox integrations update`), which is not the P9 update workflow. Stage 1 is scoped only to guided blocker handling for package update.


### Guided package-update blocker implementation (2027-01-01)

Implemented on `vmm-sleep-wake`:

- `integration_in_use` is now preserved when an Integration package-mutation barrier cannot stop a connection because an active operation holds its usage lease. A single underlying stop error is no longer hidden behind a generic package-stop error; the mutation barrier is still released on failure.
- `dependency_removal_blocked` now carries bounded blocker detail: blocker code, provider/resource identity where available, and the preview's explanation. The package transaction still aborts before creating/executing the replacement plan.
- `toolbox manage update` now recognizes those two blocker classes. Interactive users receive specific guidance and may confirm one retry after resolving the blocker. Non-interactive invocations, including `--yes`, never retry automatically and print instructions to resolve the blocker and rerun.
- The CLI does not stop or force-stop dependent packages. The package's own Plugin runtime and Integration processes remain governed by the existing Runtime Owner mutation guard/barrier. No separate Tool or Integration package-update command was introduced.

Implementation commits:
- `9db482d`, `67d7899` — preserve active Integration lease blocker code, including multiple leased connections.
- `8802e59` — include actionable package dependency-blocker details.
- `c2b2c4a` — guided CLI blocker explanation and one explicit retry.
- `37dfdea`, `20f4ac4` — Integration lease blocker regression coverage, including multiple active leases.
- `28fa3d6` — CLI blocker/retry regression coverage.
- `bb29545` — package dependency detail regression coverage.

**Validation status:** user-confirmed focused regression selection: **63 passed in 5.42s**. The next checkpoint is live CLI package-update acceptance, including a successful update and a safely blocked update/retry scenario. Do not mark Stage 1 fully complete until live acceptance is reported.


### Focused blocker regression validation (2027-01-01)

User ran the Stage 1 focused command:

```text
63 passed in 5.42s
```

This validates the focused CLI, Integration process runtime, package management service and Runtime Owner mutation-guard regression selection. Live CLI package-update acceptance remains the next checkpoint; broader Stage 2 suites follow it.

### Separate package-update confirmations (2027-01-01)

The interactive `toolbox manage update` flow now asks two independent questions: first whether to update the named package from the supplied archive, then whether to continue knowing the Runtime Owner may orderly-stop that package's runtime during replacement. Declining either cancels before package recovery or Runtime Owner attachment. `--yes` continues to bypass both prompts as the deliberate non-interactive confirmation path.

Implementation commits: `233fd3c` (CLI prompts), `17f055e` (regression assertion for both prompts). User should verify the two-prompt flow live; Stage 1 acceptance is still pending.

### Package-update retry workflow correction (2027-01-01)

The user clarified that the second confirmation already authorizes the Runtime Owner to orderly-stop the package's own runtime during replacement. The CLI must not ask a third time whether to retry after an active-use blocker. It now makes one automatic retry for the recognized `integration_in_use` and `dependency_removal_blocked` errors. The Runtime Owner's existing mutation guard/barrier remains responsible for orderly stopping the package's own runtime and Integration processes; the CLI does not stop dependent packages. If the automatic retry remains blocked, the command reports the blocker and exits with failure. Unexpected retry errors still propagate.

The retry is automatic for interactive and `--yes` invocations because both have already passed the applicable confirmation path. Regression tests now assert two confirmation prompts only, one automatic retry, clean reporting when the retry remains blocked, and no dependent-package force stop.

Implementation commits: `d164040`, `9c85ce7` (automatic retry after confirmed orderly-stop and clearer output); `ae5623b`, `c3c1a1e` (automatic retry regression coverage). Focused test execution and live CLI validation are pending.

### Tool-package update preview diagnostics (2027-01-01)

A live update attempt for `mock.integration.tool` passed both CLI confirmations and reached the Runtime Owner, but failed before transaction execution because the replacement install preview was non-executable. The previous combined error only said that both removal and replacement previews must be executable, hiding the actual dependency-resolution blocker.

- `333d2db` — report bounded structured blocker details from whichever update preview is non-executable, including component, requirement, provider/resource identity and message where available.
- `c003315` — regression test for replacement-preview blocker detail reporting.
- **Validation pending:** run the focused planner test and retry the Tool package update to capture the actual dependency blocker. No dependency guard or transaction safety check was relaxed.


### External package-owned provider retention during consumer update (2027-01-01)

The live Tool update diagnostic identified a planner bug rather than a malformed Tool manifest. The Tool requires `org.bettervramd.mock.integration`, whose installed provider record is supplied by the separate `mock.integration` package. When planning an update of the consuming Tool package, the removal preview released the Tool's last consumer edge and incorrectly marked that external package-owned provider as cleanup-eligible. The replacement snapshot consequently removed the provider, so dependency resolution could no longer reuse it and reported `provider_source_unavailable`.

- `0905e46` — retain a provider installation when its ownership is proven as `package-owned` by a different installed package. Releasing a consumer's last edge must not remove another package's provider declaration.
- `6419101` — add an end-to-end planner regression covering removal preview, replacement snapshot, and reuse of the external provider during package update.
- This does not relax supplier-package uninstall protection: removing the package that actually supplies the provider still checks all remaining consumers and blocks when required.
- **Validation pending:** rerun `tests/test_plugin_installation_manager_plans.py`, then retry the live `mock.integration.tool` update. No transaction or graph mutation occurred in the failed live attempt.


### Stable consumer-edge identity during package update (2027-01-01)

The next live Tool update attempt passed provider resolution and reached update-plan composition, where it failed with `Replacement consumer edge identities collide with released edges`. Consumer-edge IDs are deterministic logical binding identities (consumer + requirement + provider installation), so an unchanged dependency naturally has the same ID in the old and replacement package versions.

- `9dafdcc` — allow an unchanged released edge to remain committed when the replacement resolves the same consumer, requirement, provider, and resource. It is omitted from both the removal list and replacement staging list. If the deterministic ID maps to different binding details, the planner still fails closed.
- `f16c68c` — add regression tests for retaining an unchanged edge and rejecting a same-ID/different-binding collision.
- `62529ac` — compare against the full original graph edge record, because the removal preview's released-edge summary intentionally omits the provider ID.
- **User validation completed (2027-01-01):** `.venv/bin/python -m pytest tests/test_plugin_installation_manager_plans.py -q --tb=short` passed **60 tests in 2.61s**. The subsequent live `mock.integration.tool` update also succeeded, as recorded below.


### Live Tool-package update acceptance (2027-01-01)

The user successfully ran:

```text
vramd> toolbox manage update mock.integration.tool dist/mock-integration-tool.bvrplugin
Update mock.integration.tool from package dist/mock-integration-tool.bvrplugin? [y/N] y
The Runtime Owner may orderly-stop the package runtime during replacement. Continue? [y/N] y
Plugin mock.integration.tool v0.1.1: updated.
```

This confirms the successful CLI package-update path end-to-end after the planner fixes for external package-owned provider retention and unchanged consumer-edge identity. The separate Integration package update remains blocked while `mock.integration.tool` has a committed dependency on the Integration package's provider; the user explicitly chose to retain this fail-closed behavior for now.

**Validation complete:** the user ran `.venv/bin/python -m pytest tests/test_plugin_installation_manager_plans.py -q --tb=short` and reported **60 passed in 2.61s**. Stage 1's successful live Tool-package update and focused planner validation are now complete. Proceed with broader Stage 2 Python/JavaScript stabilisation and investigate genuine regressions.


### Stage 2 Python failure triage — first bounded fixes (2027-01-01)

The first full Python-suite summary contained a large cascade of conversation/API setup errors, plus CLI inference failures and API response-shape failures. Representative tracebacks identified these causes:

- The conversation and Library HTTP fixtures started BetterVRAMdAPI without explicitly injecting the embedded compatibility runtime. Their default configuration has a persistent Installation Manager state path, so API startup correctly tries to attach to the manager-owned Runtime Owner. The mock Managers in these tests do not start that process. The fixtures now explicitly inject _get_toolbox_application_runtime(), matching the established api_server fixture pattern. Production Runtime Owner ownership/startup behavior is unchanged.
- The inference-only CLI tests used minimal fake Managers but did not isolate the separate CLIToolSession dependency. An autouse test fixture now stubs that session in tests/test_cli_inference_streaming.py; dedicated Toolbox/CLI integration tests continue to cover the real session.
- The API's embedded compatibility path returned the Runtime dispatch envelope ({"items": [...]}) from Tool and component inventory methods, whereas the persistent Runtime Owner client returns the item list. Both API adapter paths now normalize the local envelope to the same list contract. This fixes the API contract rather than weakening test assertions.
- The API shutdown-order unit test now explicitly injects the in-process lifecycle runtime, so it tests cleanup ordering for a caller-owned compatibility runtime rather than accidentally exercising production's manager-owned shutdown delegation.

Implementation commits: 0cc7ca0 (normalize local Tool/component inventory results); 0c9d3c1 and 5c4bb33 (conversation and Library fixtures); ad39f1d (shutdown-order test); b30cc83 (CLI inference test isolation).

The prior CLI inference fixture note above claimed the helper was present, but the current branch file did not contain it; this correction now adds the isolation directly to the actual test module.

**User validation pending.** First rerun the focused modules:

```bash
.venv/bin/python -m pytest \
  tests/test_conversation_api.py \
  tests/test_library.py \
  tests/test_cli_inference_streaming.py \
  tests/test_api_server.py -q --tb=short
```

Then reassess the remaining full-suite failures. The JavaScript suite remains user-confirmed green at 193 passed, 0 failed. Stage 2 is not complete.


### Stage 2 Python focused rerun — second bounded test corrections (2027-01-01)

The user reran the focused conversation, Library, CLI inference and API server modules after the first fixture/API fixes. Result: **429 passed, 3 failed**. The remaining failures were test setup/expectation issues:

- Two conversation API tests construct additional API instances outside the shared fixture. Those instances now explicitly inject the embedded compatibility runtime, consistent with the lightweight mock manager used by the tests. They are testing conversation restart reconciliation and stream retry ordering, not persistent Runtime Owner bootstrap.
- The terminal cursor test assumed clear() resets the process-wide cursor to zero. The actual buffer intentionally keeps _next_id monotonic while clearing retained entries. The test now obtains the first emitted entry's actual ID and requests entries after that cursor. It also checks the formatted log message suffix rather than assuming the buffer stores an unformatted message; the production formatter includes timestamp, level and logger.

Implementation commits: 26e1282 (conversation API test runtime injection); 1a2cfee (monotonic terminal cursor test). **User validation pending.** Rerun the same four focused modules before the next full Python suite.


### Stage 2 Python triage — remaining focused failures (2027-01-01)

The user reran the three previously failing tests after the second bounded corrections:

```text
3 passed in 26.04s
```

This confirms the two conversation API fixture injections and monotonic terminal cursor test are fixed.

A separate focused run then isolated three failures (19 passed):

- Two `tests/test_cli_toolbox_package.py` tests still mocked the removed `ToolboxAPIClient` and `_require_package_runtime_preflight` workflow. The production CLI now performs local recovery/cleanup readiness, then calls the persistent Runtime Owner directly. The tests now mock `_runtime_owner`, assert the canonical operation order and absolute package path, and ensure a pending cleanup blocks before Runtime Owner access.
- `test_web_search_model_tool_dispatch_uses_trusted_chat_and_integration_path` replaces API compatibility aliases after the fixture's embedded Toolbox context has already been synchronized. The test now calls `_get_toolbox_application_runtime()` after replacing Tool availability, which synchronizes the deliberate API aliases into the canonical application context before model-catalog generation. This preserves the production application-context path rather than bypassing it.

Implementation commits: `11f3214` (CLI update tests use Runtime Owner seam); `62c5e61` (sync replaced Tool availability into embedded Toolbox context in integration test). **User validation pending.** Run the isolated 22-test selection again, then rerun the four-module focused selection and full Python suite as appropriate. Stage 2 remains open.


### Stage 2 Python validation — CLI package and Web Search integration tests (2027-01-01)

User reran the isolated CLI package and Tool chat integration selection after commits `11f3214` and `62c5e61`:

```text
22 passed in 48.44s
```

This confirms the two CLI Runtime Owner test updates and the embedded Toolbox context synchronization test correction. Together with the previously user-confirmed three targeted fixes (two conversation API cases and terminal cursor), the recent focused regressions are resolved. Next validation: rerun the four-module focused selection (`test_conversation_api.py`, `test_library.py`, `test_cli_inference_streaming.py`, `test_api_server.py`), then rerun the full Python suite. Stage 2 remains open pending full-suite and live acceptance.


### Stage 2 live acceptance — package lifecycle and update diagnostics (2027-01-01)

The user reports live CLI acceptance for package lifecycle operations:
- Tool package install works.
- Tool package update works.
- Tool package uninstall works with both keep-data and delete-data policies.

Two Integration-package update diagnostics were then observed:

1. A mistyped/nonexistent archive path reached the Runtime Owner and surfaced as a Python traceback (package_source_unavailable). The CLI now checks that the archive exists and is a regular, non-symlink file before prompting, recovery, or Runtime Owner attachment. Expected package input/validation failures are reported as concise CLI errors rather than escaping as tracebacks.
2. Updating mock.integration was blocked by provider_payload_package_owned: another installed package still consumes a provider implementation owned by mock.integration. This is a committed dependency, not an active runtime lease. The CLI previously retried every dependency_removal_blocked result, although stopping the target package cannot release a committed consumer edge. It now retries dependency blockers only when their detail explicitly identifies active use; committed provider ownership blockers are reported without a pointless retry. Dependency ownership remains fail-closed and no dependent package is stopped.

Implementation:
- dae1d5e — local package-path validation and blocker-aware retry classification.
- 2611e87 — remove unused local stat binding.
- a4946bf — regression tests for missing archive paths and non-retryable committed dependency blockers.

Focused validation pending: run tests/test_cli_toolbox_inventory.py and the relevant package/Integration mutation tests. The user's broader Python suite remains deferred while short live acceptance and focused checks continue. Integration connection/provider dependency behavior remains the active investigation; do not weaken ownership guards or treat a committed provider consumer edge as a runtime process blocker.


### CLI chat native Tool invocation and result visibility — validated (2027-01-01)

The CLI chat native Tool-call path now displays the actual Tool result immediately after each invocation, before submitting it back to the Worker. MCP text content blocks are rendered as readable text; structured and other result values are pretty-printed as JSON. Failed calls display their error details. The existing `--quiet` behavior suppresses this output.

**User validation completed:**
- The focused native invocation architecture selection passed **233 tests**.
- After adding terminal result display, `tests/test_cli_inference.py` passed **28 tests in 5.54s**.
- The user then performed a live `vramd chat` Web Search request. The terminal displayed three actual search results, including the Python Developer's Guide, the official Python Source Releases page, and Python version support information.
- The model received the returned results and produced a final answer. The user identified the earlier poor response as insufficient generation budget (`-n`), not a Tool invocation or Web Search integration defect.

This validates the complete CLI native Tool round-trip: canonical Tool catalogue and readiness, model-generated Tool call, Runtime Owner dispatch, Integration execution, result display, result submission to the same Worker turn, and resumed model inference. CLI chat remains ephemeral; no persistent conversation or Tool-event history was introduced.

Implementation commits:
- `a64cc3f` — display native Tool results in CLI chat.
- `e35768d` — render multiple MCP text blocks on separate lines.
- `8a9d9e8`, `719ceb2` — regression coverage for structured and MCP text result rendering.

**Status:** CLI native Tool calling and visible result round-trip are validated. Do not reopen or modify the Web Search schema/integration on the basis of the earlier low-`-n` response. Continue with the remaining broader P9 validation.


### CLI package-update test fixtures follow archive-path validation (2027-01-01)

A focused run of `tests/test_cli_toolbox_package.py` reported two failures in the local-recovery/update tests. Both supplied a nonexistent relative `new.bvrplugin` path. The production CLI now deliberately validates that the archive exists and is a regular non-symlink file before recovery or Runtime Owner access, so those tests exited at the intended input-validation boundary before exercising their recovery assertions.

- Commit `ee6227c` updates both tests to create a temporary existing package-file fixture and pass its path. Production validation and recovery ordering are unchanged.
- **User validation pending:** rerun `tests/test_cli_toolbox_package.py` and the broader focused selection.


Follow-up fixture assertion correction:
- Commit `47abfe7` updates the expected Runtime Owner package path to `str(package_file.absolute())`, matching the temporary archive created by the test. The prior assertion still expected the old repository-relative fixture path.
- **User validation pending:** rerun `tests/test_cli_toolbox_package.py`.


### Manager lifecycle tests updated for CLI native Tool callbacks (2027-01-01)

A bounded validation selection containing `tests/test_manager_module_lifecycle.py` found three stale mock-call expectations after `VRAMdManager.run()` and `_execute_inference()` gained native Tool-turn support. Runtime calls correctly pass `tools=None`, `native_model_turn=False`, `on_turn_event=None`, and `on_turn_started=None`; the tests still asserted the pre-native-Tool call signatures.

- Commit `4c8fd55` updates only those three expected call signatures. No production behavior changed.
- The user is intentionally excluding `tests/test_api_server.py` and `tests/test_conversation_api.py` from this validation pass because together they take more than 30 minutes. Continue with bounded selections and do not request those suites unless a specific issue requires them.
- **User validation pending:** rerun `tests/test_manager_module_lifecycle.py` and the bounded selection.
