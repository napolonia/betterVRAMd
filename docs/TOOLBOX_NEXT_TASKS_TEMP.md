# Toolbox Next Tasks

**Status:** Active working backlog. This document contains work not yet implemented or accepted. It is intentionally outside `docs/TOOLBOX/`; implemented capabilities belong in the permanent Toolbox Architecture, Design, and Implementation documents.

**Rule:** Keep this file focused on actionable future work. When an item is implemented and accepted, remove it from this backlog and update the permanent documentation to describe the delivered capability. Temporary implementation notes and test plans should be deleted once their useful decisions and evidence have been reconciled.

## P9. Full Toolbox CLI parity

- [ ] Deliver the complete CLI counterpart of WebUI Toolbox Manage, Settings, and Integrations using the audited scope and implementation slices in [P9 Toolbox CLI Slices](P9_TOOLBOX_CLI_SLICES_TEMP.md).
- [ ] Complete P9.1 through P9.7 in order: read-only service/command foundation; package lifecycle; Integration instances; global Integration defaults; Tool/global settings; sandbox policy; integrated parity and acceptance.
- P9 is a prerequisite for P6 Slice C3. Do not resume C3 Tool activation/invocation implementation until P9 is complete.
- Preserve the P3 CLI baseline. Chat History, per-chat Integration overrides, approvals/activity, and per-operation controls remain outside Toolbox administration and are not pulled into P9.

## 1. First-milestone capabilities

### 1.1 Integration connections and lifecycle
- Preserve the existing isolation boundary: Integration processes must not import from the app `.venv`, user site-packages, arbitrary `PYTHONPATH`, or other packages. No package hooks or arbitrary package-authored installation code.
- [x] Establish generic `builtin` and `http.api` adapter registrations alongside the existing executable MCP STDIO adapter. The application-owned adapter contract/registry, manifest selection, configuration discovery, fail-closed dispatch, and MCP wrapper are implemented and user-validated. Actual non-MCP operation mappings, HTTP SSRF/network-target enforcement, and real built-in operations remain deferred until concrete Tool capabilities require them.

### 1.2 Integration configuration experience
- [x] Implement field-level chat-specific Integration configuration-value overlays, separately from instance selection. Sparse overlays, effective-config validation/fingerprints, process isolation, API/UI reset flows, and conversation cleanup are implemented and user-validated.

### 1.3 Workspace-restricted read-only Files Tool
- Implement and verify read-only access restricted to the betterVRAMd workspace.
- Broader folder selection and write/delete access are outside the initial capability.

### 1.4 Dependency and effective-policy explanation
- [x] Make dependency readiness, effective Tool availability, and effective sandbox permissions understandable in Manage/Settings. B1 is closed and user-validated.
- [x] Add persistent global sandbox defaults and per-plugin policy overrides with user-facing controls. B2 is closed and user-validated, including global/per-plugin persistence, inheritance/reset, effective-policy precedence, fixed filesystem baseline wording, and unsupported/conditional controls.
- The persistent policy controls apply to package-level plugin runtimes only. Integration and Managed Service processes retain their independent policies and launch paths.

### 1.5 Operation controls
- Complete the distinct dependent-component Force Shutdown flow (P6 Slice C2), confirmation, interruption behavior, and cleanup/error contract. Normal shutdown must continue to be blocked while active-use leases exist. Operation-level Cancel and Force Quit are implemented and user-accepted in P6 Slice C1.

### 1.6 CLI Tool interaction parity (P6 Slice C3; depends on P9)
- Deliver the interactive CLI Tool-use experience through the bounded tasks defined in `P6_TOOLBOX_SLICES_TEMP.md`: C3.1 Tool discovery/selection, C3.2 live Tool activity/results, C3.3 approval/denial, C3.4 active-operation Cancel/Force Quit, and C3.5 end-to-end acceptance.
- **Sequence:** complete P9's `vramd toolbox` parity first. Tool activation from `run`/ `chat` depends on Toolbox being the authoritative source for Plugin, Integration, Service relationships, connection configuration/selection, enabled state, and lifecycle operations.
- CLI message submission and streaming through Manager are already verified. Extend the CLI interaction layer without rewriting the shared Worker-turn lifecycle.
- Keep the P3 CLI baseline closed. Chat-history browsing, selection, and management remain WebUI-only; no CLI History feature is planned.
- When C3 resumes, selecting a Tool by its user-facing name starts/enables that Tool and its required Plugin → Integration → Service dependency chain through existing Toolbox services. Users do not select dependency components separately.
- Both `vramd run` and `vramd chat` expose the same `-t, --tools` aliases. One ephemeral Tool session is created per command invocation; omitted selection uses the Toolbox defaults. Global settings remain managed by `vramd toolbox`, not rewritten by invocation-scoped selection.
- Do not implement a second configuration system in C3; reuse P9's Toolbox contracts and persisted state.

### 1.7 VRAM-intensive Tool coordination
- Implement and accept the application-owned Sleep → resource grant → Tool execution → resource release → Wake coordinator.
- Cover failure, cancellation, and same-turn continuation.
- Plugins must not control model residency directly. VRAM-intensive Tools remain unsupported until this coordinator exists and is accepted.

### 1.8 Memory Tool

- Design and implement a dedicated Toolbox **Memory Tool** that lets the assistant manage durable, useful context across conversations, inspired by ChatGPT Memory.
- Define the Tool contract and model-facing actions for proposing, saving, reviewing, updating, and forgetting memories. The assistant must receive an explicit result from each action and must not claim a memory was saved or forgotten unless the Tool confirms success.
- Define how memories are represented, persisted, selected for relevant conversations, and kept separate from conversation history and ordinary plugin state. Include relevance, staleness, correction, and provenance.
- Provide the user-facing controls needed to inspect and manage the Memory Tool's stored memory summary, correct inaccurate details, and request removal. Make clear what removing a memory does and whether source conversations or other source material must also be deleted.
- Require appropriate user authorization for sensitive or consequential memory changes; do not retain secrets or sensitive personal information by default.
- Add focused tests for the Tool contract, persistence, retrieval/relevance, edits, forget/delete behavior, source provenance, authorization, and failure handling. Document privacy, retention, and recovery semantics before accepting the Tool.


## 4. Installation Manager and shared dependency implementation

- [x] Shared-dependency design accepted and reconciled into `docs/TOOLBOX/TOOLBOX_ARCHITECTURE.md`, Section 17.
- [x] **Implementation Slice 01:** provider/requirement manifest contract implemented and user-validated with strict validation and manifest-v1 compatibility. Focused suite: 167 passed (2026-12-19).
- [x] **Implementation Slice 02:** manager-owned provider state store and write-ahead operation journal implemented and user-validated (79 focused tests passed, 2026-12-19).
- [x] **Implementation Slice 03:** pure provider resolver and install/remove preview plans. Exact provider matching, version ranges, coexistence, conflicts, deterministic selection, and uninstall impact are implemented and user-validated (193 focused tests passed, 2026-12-19).
- [x] **Implementation Slice 04:** concrete provider Python lock-file contract, exact HTTPS wheel acquisition, SHA-256 verification, and verified content-addressed cache. User validation: 244 focused tests passed; existing package-carried runtime materialization compatibility: 7 passed (2026-12-19).
- [x] **Implementation Slice 05:** provider-isolated CPython 3.14/Linux x86_64 environment staging, exact verified wheel-closure installation, and ownership-aware atomic publication/rollback implemented and user-validated (Checkpoint B: 70 passed; C: 75 passed; D: 23 passed; combined Checkpoint E: 274 passed, 2026-12-19). The existing package-carried runtime materializer remains unchanged.
- [x] **Implementation Slice 07:** journaled package install, shared-aware package removal, and package update transactions are implemented and user-validated. The coordinator execution module passed **72 tests**; the full API server module passed **225 tests**, including package mutation and startup-recovery routes. Permanent acceptance evidence is recorded in `docs/TOOLBOX/TOOLBOX_IMPLEMENTATION.md`.
- [x] Keep Integration subprocess work in Slice 02 separate from Installation Manager transaction orchestration. Reconcile its older package-carried runtime assumptions in Slice 02: Web Search now declares provider requirements and uses Toolbox-managed provider environments; package-local wheel materialization remains compatibility-only.
- [x] Migrate Web Search/SearXNG to the accepted Installation Manager provisioning contract. The package now declares provider requirements and pinned Service archive metadata; the generic package builder generates provider lockfiles/digests, and Toolbox acquires and provisions the actual artifacts. Authored Tool, Integration, and Service entrypoints remain package-owned.
  - [x] Extend the existing Installation Manager transaction to stage, verify, journal, publish, recover, and compensate a pinned source archive for a Service provider. Keep the existing package-payload `managed-service` strategy intact; archive-backed provisioning is a distinct strategy. User validation: 159 focused tests passed (2026-12-19).
  - [x] Make the generic Toolbox package command prepare declared provider artifacts as part of package creation: resolve requirements inputs into hash-pinned Python provider lockfiles and calculate missing Service source archive digests. Include generated metadata in the `.bvrplugin` without mutating the authored source workspace. User built the Web Search package successfully after package-time preparation was added. Actual wheel and source acquisition/publication remains the Toolbox install transaction.
  - [x] Keep the Web Search Service entrypoint authored by the package, but point it at the SearXNG source installed in the Toolbox-managed provider location. Keep Service data/configuration in the existing application-managed locations. User validation: 18 focused Service entrypoint/archive tests passed (2026-12-20).
  - [x] Keep the MCP Integration entrypoint package-authored without bundling third-party wrapper source. On activation, Toolbox starts committed Service dependencies and injects their provider-ID-to-endpoint map through the allowlisted `BETTER_VRAMD_SERVICE_ENDPOINTS` environment variable. The Web Search entrypoint resolves its declared SearXNG provider ID and validates the loopback endpoint. The Integration process retains Service references until it stops; package update/removal stops it before package mutation. The actual manifest planning/launch regressions and installed Web Search chat path were user-verified in Integration Connections Slice 06.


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
- Installation Manager Implementation Slice 07: journaled package install, shared-aware removal, and package update orchestration accepted. The package update execution module passed 72 tests and the full API server module passed 225 tests. Permanent behavior and validation evidence are recorded in `docs/TOOLBOX/TOOLBOX_IMPLEMENTATION.md`.
- Provider-backed Integration lifecycle and Web Search: native MCP connection management, Service-before-Integration activation, endpoint injection, authorized Tool dispatch, actual-manifest provider graph/launch regressions, shared-provider retention, recovery, and shutdown ordering accepted and recorded in permanent Toolbox documentation. The installed Web Search Tool chat path was user-verified.
- Chat Tool selector: compact per-chat switches and runtime-aware start confirmation implemented, focused tests passed, and browser behavior user-verified.
- Toolbox Manage: package-level simple-list presentation, package Start/Stop, and collapsed Advanced component details with independent per-Tool Auto-start implemented and browser-verified. The illustrative `simple-list.png` was deleted after its layout decisions were captured in permanent Design documentation.
- Toolbox Settings and startup: collapsed per-Tool settings, global Auto-start master, and manager-owned startup orchestration implemented, tested, and user-verified.
- Mock-test feature and its dedicated development harness, fixture, and tests removed after the feature was retired.
- Worker Readiness Gate: implementation and user validation completed. The readiness check, wake-before-readiness-probe ordering, retained Worker launch-setting reuse, retained GPU/CPU placement behavior, Tool-turn Sleep acknowledgement, and retained-worker limit enforcement are recorded in the permanent Implementation acceptance section.
- P6 Section E live-model campaign: Phases 0–10 complete and accepted for the tested native llama.cpp scenarios, including Qwen3-VL repeated-call and multi-call reruns. Detailed acceptance evidence is summarized in the permanent Implementation document.
- Bubblewrap SIGKILL lifecycle issue: resolved by moving launcher ownership to the main application process, independent of WebSocket-bound thread lifetime.
- WebUI conversation Edit, Backup, and Branch: recovered and user-verified. Editing the latest user prompt now immediately submits fresh inference without a Branch/Backup choice, removes the previous answer from the active timeline, and clears stale retry context. Editing an earlier prompt offers **Branch conversation** or **Backup and replace**: Branch creates a separate chat and leaves the original timeline intact; Backup preserves the displaced continuation as a restorable backup, replaces the active tail with the edited prompt, and runs fresh inference. Edited prompt resubmission preserves its saved generation options while retaining strict client-message identity checks; reusing an ID with genuinely different content/options remains rejected. Regression coverage includes API persistence/resubmission for earlier and latest edits, backup/restore and branch behavior, and WebUI edit/backup/branch timeline handling. Commits: `40aaeeda` (choice flow), `0da1595e` and `cfdb52f7` (WebUI regression coverage), `262116c7` (diagnostic persistence assertion), `824469d8` (preserve edited generation options), `4e8ce90e` (clear stale latest-edit retry context), and `913f6970` (latest-edit regression test). Acceptance: `.venv/bin/python -m pytest -q tests/test_conversation_api.py -k 'edited_backup_prompt or edit or branch_prompt'` (6 passed); `.venv/bin/python -m pytest -q tests/test_conversation_api.py -k 'edited_latest_prompt or edit_latest_conversation_message'` (2 passed); `node --test tests/test_webui_chat_interactions.js` (69 passed). User confirmed the Edit behavior is fully recovered in the WebUI.
- Regeneration Tool-protocol isolation: fixed and user-verified. A regenerated assistant answer now starts with fresh attempt-local Tool protocol/continuation state rather than inheriting calls and results from the previous assistant attempt. The retry context retains conversation selection, current message identity, client-message history, and image-context attachment IDs, while removing `completed_tool_protocol_messages`, `pending_native_tool_protocol_calls`, `tool_protocol_messages`, `base_message_count`, `tool_rounds`, and `resumed_tool_outcomes`. This prevents successive regenerations from accumulating prior Tool calls and causing later user turns to request duplicate Tools. Commits: `140eecca` (implementation) and `b0a9aa06` (regression test). Acceptance: `.venv/bin/python -m pytest -q tests/test_api_server.py -k 'regeneration_context_drops_previous_attempt_tool_protocol_state or streaming_regenerate_rebuilds_saved_turn_after_scheduler_restart or native_tool_protocol_is_persisted_with_the_assistant_response'` (3 passed); user verified the browser flow of Tool call → Regenerate → new message, including repeated regeneration, no longer accumulates Tool calls.
