# Toolbox Next Tasks

**Status:** Active working backlog. This document contains work not yet implemented or accepted. It is intentionally outside `docs/TOOLBOX/`; implemented capabilities belong in the permanent Toolbox Architecture, Design, and Implementation documents.

**Rule:** Keep this file focused on actionable future work. When an item is implemented and accepted, remove it from this backlog and update the permanent documentation to describe the delivered capability. Temporary implementation notes and test plans should be deleted once their useful decisions and evidence have been reconciled.

## 1. First-milestone capabilities

### 1.1 Integration connections and lifecycle
- Complete the active Integration vertical slice using the existing package, provider-runtime, MCP, and Managed Service foundations. New Integrations should use Installation Manager provider-isolated runtimes; retain the package-carried wheel materializer only as a compatibility path. Do not expand package limits or add third-party payloads to the `.bvrplugin` when Toolbox-managed providers are appropriate.
- Ensure package update stages and validates both payload and prepared runtime before switching, preserves configuration/credentials and explicitly persistent component data, and retains the prior working installation if provisioning fails. Uninstall removes managed runtime/dependencies while respecting the existing user choice for associated data. These are current package-level guarantees, not yet a cross-package shared-provider transaction.
- Preserve the existing isolation boundary: Integration processes must not import from the app `.venv`, user site-packages, arbitrary `PYTHONPATH`, or other packages. No package hooks or arbitrary package-authored installation code.
- Implement built-in, direct HTTP/API, and MCP-backed Integration adapters.
- Implement actual connection lifecycle and map Integration capabilities into the common Tool/action model.
- Implement native MCP server connection infrastructure and connection management. MCP is an application capability; plugins are not required to expose MCP servers.

### 1.2 Integration configuration experience
- Add Toolbox UI for creating and configuring Integration instances and connections.
- Support choosing among multiple eligible instances.
- Implement field-level chat-specific configuration-value overlays. Chat-specific Integration instance selection already exists and must remain distinct from configuration-value overlays.

### 1.3 Initial Web Search Tool
- Implement the Web Search Tool and its Integration, then verify the complete chat path.
- Preserve the narrow application-owned automatic-execution behavior when enabled for the chat. Do not generalize this approval exception to other actions.

### 1.4 Workspace-restricted read-only Files Tool
- Implement and verify read-only access restricted to the betterVRAMd workspace.
- Broader folder selection and write/delete access are outside the initial capability.

### 1.5 Dependency and effective-policy explanation
- Make dependency readiness, effective Tool availability, and effective sandbox permissions understandable in Manage/Settings.
- Add persistent global sandbox defaults and per-plugin policy overrides with user-facing controls.

### 1.6 Operation controls
- Complete user-facing operation cancellation and Force Quit, including operation-level cancellation, cleanup, and durable event outcomes.
- Complete the distinct dependent-component Force Shutdown flow, confirmation, interruption behavior, and cleanup/error contract. Normal shutdown must continue to be blocked while active-use leases exist.

### 1.7 CLI Tool interaction parity
- Complete interactive CLI Tool selection, approval/denial, activity/result presentation, cancellation, and Force Quit.
- CLI message submission and streaming through Manager are already verified; this task is the missing interactive Tool experience, not a rewrite of the shared Worker-turn lifecycle.

### 1.9 Memory management

- Design and implement a user-controlled Memory capability inspired by ChatGPT Memory: retain useful, durable preferences and context across conversations so the assistant can apply them without the user repeating them.
- Provide model-assisted memory actions through a dedicated Tool/API contract, with explicit support to propose, save, review, update, and forget memories. The assistant must not silently claim a memory was saved or forgotten unless the operation actually succeeds.
- Provide a clear user-facing place to inspect and manage the memory summary, correct inaccurate details, and remove information. Make the distinction between updating the summary and fully deleting source information clear.
- Keep memory separate from conversation history and ordinary Toolbox plugin state. Define what may be retained, how relevance and staleness are handled, and how memory is selected for a conversation.
- Require user intent/authorization for sensitive or consequential memory changes; avoid retaining secrets or sensitive personal information by default. A request to forget must also account for the original chat and other sources from which a memory may be derived.
- Add focused tests for persistence, retrieval/relevance, edits, forget/delete behavior, source provenance, authorization, and failure handling. Document privacy, retention, and recovery semantics before treating the feature as accepted.

### 1.8 VRAM-intensive Tool coordination
- Implement and accept the application-owned Sleep → resource grant → Tool execution → resource release → Wake coordinator.
- Cover failure, cancellation, and same-turn continuation.
- Plugins must not control model residency directly. VRAM-intensive Tools remain unsupported until this coordinator exists and is accepted.


## 4. Installation Manager and shared dependency implementation

- [x] Design accepted and reconciled into `docs/TOOLBOX/TOOLBOX_ARCHITECTURE.md`; see `docs/TB_INSTALLATION_MANAGER_SLICE_01_SHARED_DEPENDENCY_DESIGN_TEMP.md` for the detailed decision record.
- [x] **Implementation Slice 01:** provider/requirement manifest contract implemented and user-validated with strict validation and manifest-v1 compatibility. Focused suite: 167 passed (2026-12-19). Checkpoint: `docs/TB_INSTALLATION_MANAGER_IMPL_SLICE_01_PROVIDER_MANIFEST_CONTRACT_TEMP.md`.
- [x] **Implementation Slice 02:** manager-owned provider state store and write-ahead operation journal implemented and user-validated (79 focused tests passed, 2026-12-19). Checkpoint: `docs/TB_INSTALLATION_MANAGER_IMPL_SLICE_02_STATE_STORE_AND_OPERATION_JOURNAL_TEMP.md`.
- [x] **Implementation Slice 03:** pure provider resolver and install/remove preview plans. Exact provider matching, version ranges, coexistence, conflicts, deterministic selection, and uninstall impact are implemented and user-validated (193 focused tests passed, 2026-12-19). Checkpoint: `docs/TB_INSTALLATION_MANAGER_IMPL_SLICE_03_RESOLVER_AND_PREVIEW_PLANS_TEMP.md`.
- [x] **Implementation Slice 04:** concrete provider Python lock-file contract, exact HTTPS wheel acquisition, SHA-256 verification, and verified content-addressed cache. User validation: 244 focused tests passed; existing package-carried runtime materialization compatibility: 7 passed (2026-12-19). Checkpoint: `docs/TB_INSTALLATION_MANAGER_IMPL_SLICE_04_LOCKFILE_AND_VERIFIED_ARTIFACT_CACHE_TEMP.md`.
- [x] **Implementation Slice 05:** provider-isolated CPython 3.14/Linux x86_64 environment staging, exact verified wheel-closure installation, and ownership-aware atomic publication/rollback implemented and user-validated (Checkpoint B: 70 passed; C: 75 passed; D: 23 passed; combined Checkpoint E: 274 passed, 2026-12-19). The existing package-carried runtime materializer remains unchanged. Checkpoint: `docs/TB_INSTALLATION_MANAGER_IMPL_SLICE_05_PROVIDER_ISOLATED_PYTHON_ENVIRONMENT_TEMP.md`.
- [ ] **Implementation Slice 07:** journaled `.bvrplugin` package and shared-provider transaction orchestration. Checkpoint A audit is complete. Checkpoint B aggregate-plan and stable operation-identity increments are user-validated (28 passed, then 31 passed, 2026-12-19). The plan retains the exact package source pin and derives a stable operation ID from its verified digest. The transaction ordering, authoritative graph commit point, pre-/post-commit failure semantics, and snapshot revalidation contract are documented in Slice 07. The manager graph snapshot digest and lock-held compare-before-commit seam are implemented and user-validated (64 passed, 2026-12-19). The safe package staging/publication handle is implemented with explicit publish/rollback/close, existing install_package compatibility, and optional exact source SHA-256 revalidation; user validation passed (17 tests, 0.74s, 2026-12-19). Checkpoint C is complete. Crash/restart cleanup is assigned to Checkpoint D and must use journaled operation ownership rather than filename/age-based stale-stage deletion. Checkpoint D.1 immutable plan-to-journal creation is implemented; focused validation pending. Remaining: side-effect execution/recovery and shared-aware uninstall/update. Shared-aware uninstall/update decisions may be split if needed. Checkpoint: `docs/TB_INSTALLATION_MANAGER_IMPL_SLICE_07_PACKAGE_PROVIDER_TRANSACTION_ORCHESTRATION_TEMP.md`.
- [x] Keep Integration subprocess work in Slice 02 separate from Installation Manager transaction orchestration. Reconcile its older package-carried runtime assumptions in Slice 02: Web Search now declares provider requirements and uses Toolbox-managed provider environments; package-local wheel materialization remains compatibility-only.
- [x] Migrate Web Search/SearXNG to the accepted Installation Manager provisioning contract. The package now declares provider requirements and pinned Service archive metadata; the generic package builder generates provider lockfiles/digests, and Toolbox acquires and provisions the actual artifacts. Authored Tool, Integration, and Service entrypoints remain package-owned.
  - [x] Extend the existing Installation Manager transaction to stage, verify, journal, publish, recover, and compensate a pinned source archive for a Service provider. Keep the existing package-payload `managed-service` strategy intact; archive-backed provisioning is a distinct strategy. User validation: 159 focused tests passed (2026-12-19).
  - [x] Make the generic Toolbox package command prepare declared provider artifacts as part of package creation: resolve requirements inputs into hash-pinned Python provider lockfiles and calculate missing Service source archive digests. Include generated metadata in the `.bvrplugin` without mutating the authored source workspace. User built the Web Search package successfully after package-time preparation was added. Actual wheel and source acquisition/publication remains the Toolbox install transaction.
  - [x] Keep the Web Search Service entrypoint authored by the package, but point it at the SearXNG source installed in the Toolbox-managed provider location. Keep Service data/configuration in the existing application-managed locations. User validation: 18 focused Service entrypoint/archive tests passed (2026-12-20).
  - [x] Keep the MCP Integration entrypoint package-authored without bundling third-party wrapper source. On activation, Toolbox starts committed Service dependencies and injects their provider-ID-to-endpoint map through the allowlisted `BETTER_VRAMD_SERVICE_ENDPOINTS` environment variable. The Web Search entrypoint resolves its declared SearXNG provider ID and validates the loopback endpoint. The Integration process retains Service references until it stops; package update/removal stops it before package mutation. Focused source tests have been added; user-run validation is pending.
  - [ ] Verify the complete App → Toolbox install → provider acquisition/publication → Service start → Integration activation → Tool invocation path, then verify update, shared-provider retention, and uninstall cleanup/retention.
- The package-carried wheel materializer remains as a compatibility path for older package declarations. Web Search uses the Installation Manager provider path; actual installed-package runtime verification remains open below.


## 2. Platform enforcement and validation

- Demonstrate real memory and process-count enforcement through a writable delegated cgroup v2 subtree in the user's WSL environment. Existing fixture tests and controller discovery are not equivalent to actual kernel enforcement.
- Decide and implement CPU percentage/quota enforcement if required. `RLIMIT_CPU` is cumulative CPU time, not a scheduler quota.
- Implement Windows plugin sandbox enforcement and protected process-bound credential delivery. The current AppContainer, ACL, Job Object, and named-pipe concepts are design direction only.
- Complete broader cross-platform sandbox acceptance.
- Preserve fail-closed behavior. Unsupported platforms or unavailable required controls must never fall back to unrestricted plugin execution.

## 3. Native model compatibility and regression evidence

- Capture the exact runtime-selected llama.cpp chat-template identity (Section E issue E-006). This is an evidence gap, not a demonstrated application dispatch failure.
- Keep Qwen Coder native Tool-call behavior as a model-specific compatibility observation unless new evidence demonstrates an application defect. The tested Qwen Instruct and Qwen3-VL paths passed their accepted scenarios.
- A combined deterministic automated Worker IPC → Manager/Scheduler → API/Toolbox → Worker Tool-result → final-completion regression is optional follow-up coverage. Focused boundary tests and the accepted real-model campaign already exist; this is not a live-acceptance blocker.

## 5. Explicitly deferred scope

These items are not current first-milestone commitments unless the user reprioritizes them:
- Online package catalogue/download distribution, publisher identity verification, package signing/provenance, and update trust infrastructure.
- Agent-specific availability, permissions, settings, and approval review. A chat-created agent remains bounded by its parent chat.
- Capability-based matching across different Integration components beyond exact manifest v1 component references.
- General filesystem access beyond the initial workspace-restricted read-only Files capability.
- VRAM-intensive Tool execution until the application-owned resource coordinator is implemented and accepted.

## 6. Completed items removed from this backlog

- Numbered P6 implementation slices: reconciled into permanent Toolbox documents and deleted.
- Chat Tool selector: compact per-chat switches and runtime-aware start confirmation implemented, focused tests passed, and browser behavior user-verified.
- Toolbox Manage: package-level simple-list presentation, package Start/Stop, and collapsed Advanced component details with independent per-Tool Auto-start implemented and browser-verified. The illustrative `simple-list.png` was deleted after its layout decisions were captured in permanent Design documentation.
- Toolbox Settings and startup: collapsed per-Tool settings, global Auto-start master, and manager-owned startup orchestration implemented, tested, and user-verified.
- Mock-test feature and its dedicated development harness, fixture, and tests removed after the feature was retired.
- Worker Readiness Gate: implementation and user validation completed. The readiness check, wake-before-readiness-probe ordering, retained Worker launch-setting reuse, retained GPU/CPU placement behavior, Tool-turn Sleep acknowledgement, and retained-worker limit enforcement are recorded in the permanent Implementation acceptance section.
- P6 Section E live-model campaign: Phases 0–10 complete and accepted for the tested native llama.cpp scenarios, including Qwen3-VL repeated-call and multi-call reruns. Detailed acceptance evidence is summarized in the permanent Implementation document.
- Bubblewrap SIGKILL lifecycle issue: resolved by moving launcher ownership to the main application process, independent of WebSocket-bound thread lifetime.
- WebUI conversation Edit, Backup, and Branch: recovered and user-verified. Editing the latest user prompt now immediately submits fresh inference without a Branch/Backup choice, removes the previous answer from the active timeline, and clears stale retry context. Editing an earlier prompt offers **Branch conversation** or **Backup and replace**: Branch creates a separate chat and leaves the original timeline intact; Backup preserves the displaced continuation as a restorable backup, replaces the active tail with the edited prompt, and runs fresh inference. Edited prompt resubmission preserves its saved generation options while retaining strict client-message identity checks; reusing an ID with genuinely different content/options remains rejected. Regression coverage includes API persistence/resubmission for earlier and latest edits, backup/restore and branch behavior, and WebUI edit/backup/branch timeline handling. Commits: `40aaeeda` (choice flow), `0da1595e` and `cfdb52f7` (WebUI regression coverage), `262116c7` (diagnostic persistence assertion), `824469d8` (preserve edited generation options), `4e8ce90e` (clear stale latest-edit retry context), and `913f6970` (latest-edit regression test). Acceptance: `.venv/bin/python -m pytest -q tests/test_conversation_api.py -k 'edited_backup_prompt or edit or branch_prompt'` (6 passed); `.venv/bin/python -m pytest -q tests/test_conversation_api.py -k 'edited_latest_prompt or edit_latest_conversation_message'` (2 passed); `node --test tests/test_webui_chat_interactions.js` (69 passed). User confirmed the Edit behavior is fully recovered in the WebUI.
- Regeneration Tool-protocol isolation: fixed and user-verified. A regenerated assistant answer now starts with fresh attempt-local Tool protocol/continuation state rather than inheriting calls and results from the previous assistant attempt. The retry context retains conversation selection, current message identity, client-message history, and image-context attachment IDs, while removing `completed_tool_protocol_messages`, `pending_native_tool_protocol_calls`, `tool_protocol_messages`, `base_message_count`, `tool_rounds`, and `resumed_tool_outcomes`. This prevents successive regenerations from accumulating prior Tool calls and causing later user turns to request duplicate Tools. Commits: `140eecca` (implementation) and `b0a9aa06` (regression test). Acceptance: `.venv/bin/python -m pytest -q tests/test_api_server.py -k 'regeneration_context_drops_previous_attempt_tool_protocol_state or streaming_regenerate_rebuilds_saved_turn_after_scheduler_restart or native_tool_protocol_is_persisted_with_the_assistant_response'` (3 passed); user verified the browser flow of Tool call → Regenerate → new message, including repeated regeneration, no longer accumulates Tool calls.
