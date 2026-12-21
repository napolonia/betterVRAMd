# P8.4.1 — IPC Context Event/Reply Transport (Temporary Implementation Slice)

**Status:** Not started  
**Branch:** `vmm-sleep-wake`  
**Scope:** Implement the Context Management IPC transport contract only.  
**Prerequisites:** P8.3.1 protocol types, P8.3.2 source mapping, and P8.3.3 implementation-boundary review.

## 1. Objective

Implement and verify the transport needed for a native model turn to exchange Context events and correlated replies with the host-side Python Worker.

This slice establishes the concurrency and correlation plumbing independently. It does **not** activate Context Management, alter prompts, compact history, generate summaries, or intercept the native chat route.

The transport must preserve the existing public turn-event behavior and keep the IPC reader responsive while Context work is handled elsewhere.

## 2. Fixed architecture and constraints

- The existing framed main IPC channel remains the transport.
- Context events travel inside the existing `turn_event` frame, correlated to the original native `model_turn` request ID.
- The outer IPC request ID is distinct from the logical `turn_id`, `stage_id`, stage sequence, and candidate revision.
- Context reply commands are separate from Tool-result delivery and use a separate pending-operation map.
- The Python IPC reader only validates/routes and enqueues Context events. It must not perform DB work, tokenization, summary inference, or wait for replies.
- The existing public `on_turn_event(data)` callback remains unchanged.
- Context processing belongs to a separate Worker-owned executor/callback path.
- No arbitrary Context wait timeout. Matching reply, cancellation, shutdown, or peer disconnect releases a native wait.
- A reply acknowledgement means the reply was accepted by the transport, not that inference succeeded.
- Ordinary HTTP routes and existing completion/chat-completion behavior remain unchanged.
- No production route validation gate is connected in this slice.

## 3. Task list

Work in order. Complete and review one task group before moving to the next. Record changed files, relevant functions, and decisions under each group.

### A. Reconfirm current transport seams

- [ ] Re-read the current native IPC frame reader, command dispatcher, writer, and model-turn event emitter.
- [ ] Re-read Python `WorkerIPCClient` response dispatch, pending-request handling, and `WorkerProcess.run_model_turn()`.
- [ ] Confirm the current cancellation and shutdown paths on both sides.
- [ ] Record exact insertion points and current function/type names here before editing.
- [ ] Confirm no existing behavior requires changing the public `on_turn_event(data)` contract.

**Checkpoint A:** Source map is current; no implementation assumptions are based solely on earlier notes.

### B. Native Context reply command transport

- [ ] Add parsing/validation for `context_prepared`.
- [ ] Add parsing/validation for `context_decision`.
- [ ] Validate the complete correlation tuple: `model_turn_request_id`, `turn_id`, `stage_id`, `stage_sequence`, and `candidate_revision`.
- [ ] Keep Context pending operations in a dedicated map, separate from pending Tool results/model-turn waiters.
- [ ] Reject unknown, stale, duplicate, malformed, wrong-stage, wrong-sequence, wrong-revision, and wrong-gate replies without waking another operation.
- [ ] Return a correlated acknowledgement for accepted replies and a structured error for rejected replies.
- [ ] Ensure writes continue using the existing serialized IPC writer.

**Checkpoint B:** Native accepts only a reply matching one live Context operation and acknowledges it exactly once.

### C. Python Context event dispatch

- [ ] Extend the IPC response dispatch path to recognize Context event types.
- [ ] Pass the original outer `model_turn` request ID to the internal Context callback.
- [ ] Add the separate callback contract `on_context_event(model_turn_request_id, event_data)`.
- [ ] Preserve the existing public `on_turn_event(data)` callback and its behavior for status, text, reasoning, and Tool-call events.
- [ ] Ensure Context events are not relayed through the Manager's public turn-event callback or API SSE path.
- [ ] Ensure the IPC reader callback only enqueues work and returns promptly.

**Checkpoint C:** Context events reach the internal Worker path with their original request correlation; existing turn events behave as before.

### D. Python correlated reply submission

- [ ] Add Worker IPC methods for `context_prepared` and `context_decision`.
- [ ] Include the complete correlation tuple in every reply.
- [ ] Track each reply request and its acknowledgement independently of Tool-result requests.
- [ ] Distinguish accepted acknowledgements from structured rejection responses.
- [ ] Prevent a late acknowledgement from completing or mutating a different stage operation.
- [ ] Ensure the Context callback/executor can submit replies without blocking the IPC reader.

**Checkpoint D:** Python can submit both reply types and observe their correlated transport acknowledgements.

### E. Worker executor lifecycle and failure handling

- [ ] Establish a separate Worker-owned Context event queue/executor boundary.
- [ ] Ensure `run_model_turn()` waiting for completion cannot block the executor needed to answer its Context events.
- [ ] Define queue-full behavior as a typed Context failure; never block the IPC reader waiting for queue capacity.
- [ ] Convert unexpected executor failures into `context_internal_error` replies when the channel remains usable.
- [ ] On Worker shutdown, stop accepting new Context events and resolve accepted outstanding work with `worker_stopping` where possible.
- [ ] Ensure peer disconnect and native cancellation release pending native waits.
- [ ] Ensure executor shutdown/join does not occur from the IPC reader callback.
- [ ] Do not introduce arbitrary timeouts.

**Checkpoint E:** No accepted Context operation is silently abandoned; cancellation, shutdown, and disconnect release pending work.

### F. Transport-level verification

- [ ] Add focused tests for valid `context_prepared` and `context_decision` round trips.
- [ ] Add focused tests for correlation mismatch, stale replies, duplicate replies, and wrong-stage/wrong-revision replies.
- [ ] Add focused tests proving Context events are routed internally and ordinary turn events retain their existing callback.
- [ ] Add focused tests proving the IPC reader does not wait for Context processing or reply acknowledgement.
- [ ] Add focused tests for cancellation, shutdown, peer disconnect, queue-full, and executor failure behavior.
- [ ] Verify Context pending state is independent of Tool-result pending state.
- [ ] Review test coverage and implementation against every task above.

**Checkpoint F:** Transport contract is covered by focused tests. Runtime/build validation is a separate user-authorized activity.

## 4. Explicit non-goals

Do not implement any of the following in P8.4.1:

- [ ] API source-manifest construction or `context_source` population.
- [ ] Scheduler/Manager source-manifest forwarding.
- [ ] Conversation Context database schema or persistence adapter.
- [ ] Summary generation, summary updates, or compaction policy.
- [ ] Token budgeting or native prompt validation.
- [ ] Native chat-route interception or the request-scoped proceed/revise/fail control object.
- [ ] Tool-result summarization or Tool protocol changes.
- [ ] Changes to canonical conversation history or message selection.
- [ ] Changes to public HTTP routes or public turn-event semantics.

These belong to later slices and must not be pulled into this implementation.

## 5. Acceptance criteria

P8.4.1 is complete only when:

1. Native Context replies are correlated to exactly one live operation and cannot wake another operation.
2. Python Context events reach the Worker-owned internal path with the original native request ID.
3. The public turn-event callback and existing Tool-result flow remain unchanged.
4. Context replies are acknowledged independently of Tool-result delivery.
5. The IPC reader remains non-blocking with respect to Context processing.
6. Cancellation, shutdown, peer disconnect, and executor failure cannot leave a native Context wait stranded.
7. No arbitrary timeout is introduced.
8. Focused tests cover the transport contract and failure paths.
9. No route gate, Context policy, summary generation, or prompt mutation has been introduced.

## 6. Implementation discipline

- Keep changes narrow and grouped by the task list above.
- Do not refactor unrelated IPC or Worker behavior.
- Do not assume a current code path is correct without tracing it.
- Do not run builds, tests, model loads, inference, benchmarks, or hardware checks unless explicitly authorized by the user.
- After each task group, report the changed files, completed checklist items, unresolved decisions, and the next bounded task group.
- Update this document as decisions are made; do not silently expand the slice.
- If source inspection reveals a requirement outside this boundary, record it as a follow-up instead of implementing it here.

## 7. Completion record

| Item | Result |
|---|---|
| Implementation commit | Not started |
| Focused test commit/result | Not started |
| Runtime/build validation | Not authorized |
| Review outcome | Not started |
| Follow-up slice | To be defined after P8.4.1 review |
