# Toolbox Next Tasks

**Status:** Active working backlog. This document contains work not yet implemented or accepted. It is intentionally outside `docs/TOOLBOX/`; implemented capabilities belong in the permanent Toolbox Architecture, Design, and Implementation documents.

**Rule:** Keep this file focused on actionable future work. When an item is implemented and accepted, remove it from this backlog and update the permanent documentation to describe the delivered capability. Temporary implementation notes and test plans should be deleted once their useful decisions and evidence have been reconciled.

## 1. First-milestone capabilities

### 1.1 Integration connections and lifecycle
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

### 1.8 VRAM-intensive Tool coordination
- Implement and accept the application-owned Sleep → resource grant → Tool execution → resource release → Wake coordinator.
- Cover failure, cancellation, and same-turn continuation.
- Plugins must not control model residency directly. VRAM-intensive Tools remain unsupported until this coordinator exists and is accepted.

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

## 4. WebUI conversation Edit, Backup, and Branch regression

Restore the complete, previously working conversation-edit workflow. The current regression is broader than the reported duplicate client-message ID error.

### Required user flow

1. Normal conversation proceeds as message → inference → output, repeated for subsequent messages.
2. The user clicks **Edit** on any earlier user message. The UI presents a clear **Backup** or **Branch** choice.
3. **Backup** rewrites the current conversation from the selected message:
   - Preserve the displaced conversation tail, including every later user message, assistant output, and associated conversation data, as a recoverable backup.
   - Replace the selected message with the edited content and run a fresh inference.
   - The active conversation continues from that new inference. None of the displaced later messages or outputs remain in its active timeline.
   - The backup must contain the complete displaced tail, not merely the selected prompt or a partial branch.
4. **Branch** creates a separate chat from the selected point, applies the edited content there, and runs a fresh inference. The original conversation, including its entire later timeline, remains unchanged.

### Investigation and acceptance

- Reproduce both paths in the WebUI, including editing the first message after multiple subsequent user/assistant turns.
- Trace the full UI → branch/backup creation → persisted message identity → inference submission → active timeline/history restoration flow. Do not assume the client-message ID error is the sole root cause.
- Preserve strict idempotency: genuinely reusing a client message ID with different content must still be rejected. Fix identity/payload handling at the correct lifecycle boundary rather than weakening server validation.
- Verify backup contents and restore behavior, active conversation truncation/replacement, and branch isolation. Include attachments and generation settings where applicable.
- Add focused API, persistence, and browser-source regression tests for both paths, then verify both workflows end-to-end in the WebUI.
- Reported browser error observed during this regression: `Request failed: Check the submitted values and try again. Client message ID was already used for different content. Review the highlighted fields or request parameters.`
- Reported request ID: `0462aff9fe7240419140283ac26a0473`.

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
