# P8.4.2 — Request-Scoped Context Source Handoff (Temporary Implementation Slice)

**Status:** Not started  
**Branch:** `vmm-sleep-wake`  
**Scope:** Trace and implement the request-scoped handoff of canonical conversation source identity from the API execution-time refresh to the native `model_turn` dispatcher.  
**Prerequisites:** P8.3.1 protocol types, P8.3.2 source mapping, P8.3.3 implementation-boundary review, and P8.4.1 IPC Context transport.

## 1. Objective

Carry the authoritative source snapshot required by Context Management alongside the model-visible structured messages, without reconstructing identity from the rendered prompt and without changing canonical conversation history.

The handoff must preserve:
- the existing `conversation_id`;
- ordered canonical database message IDs;
- the agreed source fingerprints and dependency revisions;
- the distinction between canonical source material and transient active-turn Tool-protocol additions.

The snapshot is pinned for the lifetime of one logical `model_turn`. Later Tool-resumed stages reuse that same canonical snapshot and add their current active-turn material separately.

This slice establishes identity transport only. It does **not** emit Context events, activate the native route gate, implement compaction, generate summaries, or change inference behavior.

## 2. Fixed architecture and constraints

- Canonical conversation history remains owned by `ConversationDatabase`.
- The source snapshot is created from the execution-time conversation refresh, not from stale request-construction state.
- The API refresh point is `_prepare_queued_conversation_context()`, subject to source re-verification.
- The API retains the source snapshot separately from `request.structured_messages`.
- Scheduler preserves the opaque snapshot and does not interpret or mutate it.
- Manager forwards `conversation_id` and the source snapshot separately from messages, Tools, and generation options.
- The native `model_turn` dispatcher pins the snapshot for the logical turn; it must not regenerate or infer canonical IDs from message content.
- Canonical database message `id` is the identity used for coverage. `client_message_id` is secondary provenance only.
- Persisted assistant Tool protocol belongs to the canonical source fingerprint. Transient Tool-call/result additions belong to the active-turn payload and are not silently folded into the pinned canonical snapshot.
- Attachment/document dependency identity and revision are represented separately from resolved inference payload bytes/content.
- No new conversation or message identity system is introduced.
- Existing public HTTP behavior, model-visible messages, Tool flow, cancellation identity, and Scheduler-owned sleep/wake behavior remain unchanged.
- Do not connect Context policy or native route validation in this slice.

## 3. Task list

Work in order. Complete and review one task group before moving to the next. Record changed files, exact functions, tests, and decisions under each group.

### A. Reconfirm the current source path

- [ ] Inspect the current API execution-time refresh and identify where canonical DB rows, persisted Tool protocol, transient Tool protocol, and resolved attachments are available.
- [ ] Inspect the current request/Scheduler/Manager data structures and confirm whether an opaque source snapshot already exists in whole or in part.
- [ ] Inspect the current native `model_turn` payload parser and dispatcher state.
- [ ] Re-read the P8.3.3 canonical serialization, fingerprint, and dependency-identity decisions before implementing any helper.
- [ ] Confirm the current branch revisions and exact insertion points; do not rely solely on this task description.
- [ ] Record the source-to-native data flow and any already-implemented portions here.

**Checkpoint A:** Current source path and implementation state are verified. No duplicate or conflicting snapshot mechanism is introduced.

### B. Define and verify the snapshot contract

- [ ] Confirm the exact serialized fields and canonical ordering against P8.3.3.
- [ ] Confirm how message identity, role/content, persisted Tool-call/result protocol, and dependency revisions contribute to fingerprints.
- [ ] Confirm how transient active-turn Tool protocol is represented separately from canonical source coverage.
- [ ] Confirm snapshot validation behavior for missing, malformed, duplicated, or inconsistent source entries.
- [ ] Keep the snapshot opaque to Scheduler and unrelated Manager logic.

**Checkpoint B:** A single, documented request-scoped source snapshot contract is established, consistent with P8.3.3.

### C. Attach the snapshot at API execution-time refresh

- [ ] Build or refresh the snapshot from the same canonical DB rows selected for the inference request.
- [ ] Preserve canonical database message IDs before row identity is discarded during structured-message construction.
- [ ] Include the agreed source fingerprints and dependency revisions.
- [ ] Keep transient Tool-protocol tail/additions distinct from canonical source coverage.
- [ ] Attach the snapshot and existing `conversation_id` to the claimed `InferenceRequest` without inserting them into model-visible messages.
- [ ] Preserve current attachment/document resolution and request preparation behavior.

**Checkpoint C:** The claimed request carries structured inference messages plus a separate authoritative source snapshot from the same execution-time database read.

### D. Preserve the snapshot through Scheduler and Manager

- [ ] Trace every relevant request copy/claim/retry boundary to ensure the opaque snapshot is retained where required.
- [ ] Preserve the snapshot through Scheduler without interpretation or mutation.
- [ ] Forward `conversation_id` and the source snapshot as separate native `model_turn` payload fields.
- [ ] Ensure retries, edits, regenerations, and branches use the correct execution-time refreshed source snapshot for their own inference submission.
- [ ] Ensure no stale snapshot is accidentally reused after the canonical conversation changes.
- [ ] Do not alter request queueing, Worker selection, or lifecycle ownership.

**Checkpoint D:** The exact source snapshot created for a queued inference request reaches the selected Worker unchanged and separately from model-visible content.

### E. Native payload retention

- [ ] Parse and validate the new `model_turn` source fields in the native IPC boundary.
- [ ] Retain the pinned `conversation_id` and source snapshot for the lifetime of the logical turn.
- [ ] Make the pinned source identity available to later stage construction without regenerating it from the mutable active-turn message array.
- [ ] Keep later Tool-result additions separate and ordered.
- [ ] Ensure malformed/missing required source metadata follows an explicit typed error policy agreed during Task Group B; do not silently fabricate identity.
- [ ] Preserve existing `model_turn`, Tool-result, cancellation, and response behavior.

**Checkpoint E:** Native logical-turn state retains one immutable canonical source snapshot for the full turn, including across Tool continuations.

### F. Focused regression coverage

- [ ] Test API snapshot construction from canonical DB rows, including canonical IDs versus client IDs.
- [ ] Test persisted Tool protocol inclusion and transient Tool protocol separation.
- [ ] Test dependency revision/fingerprint representation.
- [ ] Test opaque preservation through Scheduler and Manager.
- [ ] Test native payload validation and turn-lifetime retention.
- [ ] Test that Tool-result continuation reuses the pinned source snapshot while active-turn additions evolve.
- [ ] Test retry/edit/regenerate/branch refresh behavior where the current architecture routes through this handoff.
- [ ] Test that public/model-visible message payloads and existing Tool protocol behavior remain unchanged.
- [ ] Review tests against every task above.

**Checkpoint F:** Focused source-handoff behavior and failure cases are covered. Test execution/build verification remains under the user's control.

## 4. Explicit non-goals

Do not implement any of the following in P8.4.2:

- [ ] Native `context_prepare` or `context_validate` event emission.
- [ ] Native route control/gate integration or proceed/revise/fail behavior.
- [ ] Context preparation or validation policy.
- [ ] Token accounting, budget calculation, or compaction.
- [ ] Summary generation, summary persistence, or summary reuse.
- [ ] Conversation Context database schema or persistence adapter.
- [ ] Tool-result summarization or changes to Tool execution.
- [ ] Changes to canonical conversation history or public HTTP/SSE behavior.
- [ ] Scheduler/Manager lifecycle or sleep/wake changes.

These belong to later bounded slices.

## 5. Acceptance criteria

P8.4.2 is complete only when:

1. The source snapshot is built from the authoritative execution-time canonical conversation read.
2. Canonical DB message IDs and agreed fingerprints/dependency revisions are preserved.
3. Persisted Tool protocol and transient active-turn Tool additions remain distinguishable.
4. The snapshot is carried separately from model-visible structured messages.
5. Scheduler preserves it opaquely and Manager forwards it with the existing conversation ID.
6. Native `model_turn` state pins it for the complete logical turn and all Tool continuations.
7. Retry/edit/regenerate/branch paths receive a fresh, correct snapshot.
8. Focused tests cover construction, transport, validation, and continuation behavior.
9. No Context event, route gate, compaction policy, summary behavior, or inference behavior is activated.

## 6. Implementation discipline

- Keep changes narrow and grouped by the task list above.
- Do not refactor unrelated API, Scheduler, Manager, Worker, or IPC behavior.
- Do not assume a current code path is correct without tracing it.
- Do not run tests, builds, model loads, inference, benchmarks, GPU queries, or hardware checks unless explicitly authorized by the user.
- After each task group, report changed files, completed checklist items, unresolved decisions, and the next bounded task group.
- Update this document as decisions are made; do not silently expand the slice.
- If source inspection reveals a dependency outside this boundary, record it as a follow-up instead of implementing it here.

## 7. Cross-session handoff and collaboration

This slice may span multiple ChatGPT sessions. The task list and this section are the durable handoff; update them as implementation progresses so a new session can continue without relying on chat history.

### Repository and implementation workflow

- Implement against `napolonia/betterVRAMd`, branch `vmm-sleep-wake`, and the corresponding `napolonia/llama.cpp` branch `bettervramd-vmm` when native changes are required.
- Use GitHub repository tools to inspect files, make edits, and commit implementation changes. Do **not** use Desktop Commander or remote desktop access for this slice.
- Do not run local commands, tests, builds, model loads, inference, benchmarks, GPU queries, or hardware checks. The user will perform all build and test execution and report the results.
- Tests may be authored or updated as part of implementation. Record the exact commands the user should run, but do not execute them.
- Keep commits scoped to the task group and repository being changed. Record each commit SHA and its purpose below or in the relevant task-group checkpoint.

### Required handoff update at each session boundary

Before ending a session, update this document with:

1. The last completed task group and checkpoint, including any partially completed checklist items.
2. The exact files/functions changed and the relevant commit SHAs in each repository.
3. Decisions confirmed, unresolved questions, and any discovered follow-up dependencies.
4. Focused test/build commands for the user to run, plus results only after the user reports them. Never imply that unrun tests passed.
5. The single next task group and its first concrete inspection or implementation action.

A new ChatGPT session should read this slice document first, then inspect the current GitHub branch state and the referenced architecture/P8.3.3 decisions before continuing. It must resume from the recorded checkpoint, use GitHub tools for implementation, avoid Desktop Commander, and leave all test/build execution to the user. Do not restart completed task groups or assume unverified local state.

## 8. Completion record

| Item | Result |
|---|---|
| Implementation commits | Pending |
| Focused test commits/results | Pending |
| Runtime/build validation | Pending user-authorized run |
| Review outcome | Pending |
| Follow-up slice | Native Context stage event emission and route-gate integration, subject to P8.4.2 findings |
