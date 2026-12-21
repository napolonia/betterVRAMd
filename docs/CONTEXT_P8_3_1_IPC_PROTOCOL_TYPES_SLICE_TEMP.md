# P8.3.1 Context Management IPC protocol types and state transitions (TEMP)

**Status:** Design slice, proposed contract  
**Parent:** `docs/CONTEXT_MANAGEMENT_ARCHITECTURE_TEMP.md`, section 20  
**Scope:** Define the logical Python/C++ protocol types, correlation, candidate revisions, and pending-stage state transitions. No production implementation in this slice.

## 1. Goal

Turn the P8.3 logical IPC contract into a concrete, language-neutral interface that can be represented in Python and C++ without changing the existing Worker ownership model or native Tool loop.

The protocol must:
- use the existing framed main IPC channel;
- preserve the existing `model_turn` request and Tool-call/result lifecycle;
- carry the existing conversation identity and pinned canonical source snapshot;
- allow Context Management to prepare a candidate before native route processing;
- let native code report actual processed-prompt measurements before task submission;
- support accept, revise, and fail outcomes;
- handle cancellation, shutdown, duplicate/stale replies and consumer failure;
- keep the selected Worker awake throughout preparation and any same-Worker summary inference, with normal Scheduler lifecycle cleanup after terminal failure.

No production code, tests, builds, model loads, inference, benchmarks, or hardware checks are part of this design slice.

## 2. Existing transport facts and documentation discrepancy

The inspected native implementation uses the existing command-channel AF_UNIX stream with a four-byte big-endian frame length followed by UTF-8 JSON. Frames are capped at 32 MiB. Requests have positive monotonically increasing IDs. The cancellation channel carries the originating request ID separately.

The P8.2 source investigation found that:
- the C++ main reader can dispatch ordinary requests independently while the native `model_turn` dispatcher remains pending;
- the Python side has one main socket reader;
- Python event callbacks run synchronously on that reader thread;
- Context Management work therefore must be enqueued to a separate consumer/executor;
- the consumer can issue an ordinary IPC request on the main channel while the model-turn request remains pending;
- the native side needs a separate Context Management pending-operation map, not reuse of the Tool-result pending map.

The existing `docs/worker-ipc.md` currently says only one command may be outstanding at a time. That statement conflicts with the inspected source behavior and the P8.2 findings. It must be reconciled against the actual Python and C++ implementation before implementation details are copied from that document. This slice follows the inspected source behavior, not the conflicting sentence.

## 3. Correlation model

Every Context Management exchange carries this correlation tuple:

| Field | Type | Owner | Meaning |
| --- | --- | --- | --- |
| `model_turn_request_id` | positive integer | existing IPC | Original pending model-turn request and cancellation identity |
| `turn_id` | existing turn identifier | existing app/native turn | Logical assistant turn |
| `stage_id` | opaque stage identifier | native dispatcher | One initial or Tool-resumed inference stage |
| `stage_sequence` | positive integer | native dispatcher | Monotonic stage order within the logical turn |
| `candidate_revision` | non-negative integer | native dispatcher | Candidate version currently being processed |

The outer IPC request ID remains independent for each reply command. It correlates the reply command's own response only. It must never replace `model_turn_request_id` as the cancellation identity.

A stage ID is distinct from the existing event sequence number. Event sequence remains transport ordering; stage ID identifies the logical stage. Candidate revision identifies a structured message candidate within that stage.

No new conversation or message IDs are introduced. The initial model-turn payload must carry the existing `conversation_id` and execution-time-refreshed canonical source snapshot/coverage manifest. Existing message IDs are retained in provenance and the manifest.

## 4. Logical event types

The native side emits both event types through the existing model-turn event stream. These are internal protocol events, not user-visible chat events.

### 4.1 `context_prepare`

Emitted once at the beginning of each inference stage, before invoking the native chat route.

Logical payload:

- correlation tuple, with `candidate_revision = 0`;
- existing `conversation_id`;
- pinned canonical source snapshot/coverage manifest reference or payload;
- current structured candidate messages;
- per-message provenance;
- request instructions (system/developer);
- request configuration required to reconstruct the candidate, including Tools, formatting and generation options;
- modality/dependency references required to preserve image and document content.

The stage candidate must distinguish:
1. canonical active-chat history, including the current user message;
2. request instructions, which are reapplied but are not durable conversation history;
3. active-turn additions, including ordered assistant Tool calls and completed Tool results.

The first candidate is constructed from the authoritative active-chat snapshot and the active turn state. Context Management validates/reuses a saved summary and applies progressive oldest-first compaction only if the request needs it. It returns a complete structured candidate, not a rendered prompt.

### 4.2 `context_validate`

Emitted after native template rendering and text/MTMD processing, before `rd.post_tasks()`, once for each candidate revision.

Logical payload:

- the full correlation tuple;
- processed server token-list count;
- effective slot context capacity;
- parsed output-token limit/reserve;
- modality and MTMD-used flag;
- media/model-position accounting when available, kept separate from server token-list count;
- any additional native measurements needed to distinguish a hard runtime limit from the application usable-budget/headroom policy.

The event identifies the candidate revision already known to Context Management. It does not need to resend the full message array if the stage consumer retains the candidate by correlation and revision. If the consumer cannot safely retain that state, the event may include an opaque candidate reference, but it must not create a second canonical source of truth.

## 5. Logical reply types

Two new IPC commands are required. Each is a normal command-channel request with its own outer IPC request ID and the full correlation tuple in its payload.

### 5.1 `context_prepared`

Reply to `context_prepare`.

Logical result is a tagged union:

- `ready`: includes the prepared structured message candidate, its per-message provenance, and candidate revision zero.
- `fail`: includes a typed Context Management failure.

The native dispatcher accepts only a `ready` result for the currently pending stage in `PREPARING`. It then invokes the chat route with those messages. A failure terminates the model turn before any candidate inference is submitted.

### 5.2 `context_decision`

Reply to `context_validate`.

Logical result is a tagged union:

- `accept`: authorizes submission of the already processed candidate task. No messages are returned.
- `revise`: includes a replacement structured message candidate and its provenance. The native dispatcher advances the candidate revision by exactly one and fully rebuilds/reprocesses the route.
- `fail`: terminates the stage before inference submission and includes a typed failure.

The reply's correlation tuple identifies the candidate being decided. For `revise`, the replacement is the next candidate revision; the reply must not claim an arbitrary future revision.

### 5.3 Typed failure

Use a stable machine-readable code plus a human-readable message. Initial logical codes:

| Code | Meaning |
| --- | --- |
| `context_too_large` | Mandatory current-turn content still cannot fit after eligible history compaction |
| `summary_generation_failed` | Required summary generation could not complete |
| `source_snapshot_invalid` | Required canonical snapshot or coverage metadata is missing or invalid |
| `source_changed` | A source change invalidated the pinned preparation before it could be safely used |
| `unsupported_content` | Candidate content/dependency cannot be safely reconstructed or processed |
| `context_internal_error` | Unexpected Context Management failure |
| `cancelled` | Originating model turn was cancelled |
| `worker_stopping` | Worker/server shutdown is in progress |

Native route/template/media processing errors that occur before the validation gate remain native route errors. They are not relabeled as Context Management failures.

## 6. State ownership

### 6.1 Native dispatcher owns stage state

The native dispatcher owns:
- stage ID creation and stage sequence;
- candidate revision progression;
- the pending native wait for each event;
- accepting/rejecting replies by correlation and expected state;
- invoking/reinvoking the chat route;
- deciding whether an accepted processed task may be submitted;
- terminal stage cleanup.

The pending Context Management map is separate from the existing pending Tool-result map.

### 6.2 Python Worker Context Management owns preparation state

The Python Worker Context Management consumer owns:
- the per-turn Context Management session;
- association with the existing conversation ID and pinned canonical source snapshot;
- current candidate structured messages and provenance;
- summary validation/reuse and progressive compaction;
- same-Worker summary inference;
- policy evaluation of native validation measurements;
- producing exactly one reply for each event it accepts.

The IPC reader owns only frame/event validation and enqueueing. It must not run summarisation, DB work, inference, or a synchronous wait for a reply.

### 6.3 Persistence remains separate

The Context Management session is transient per logical turn. Durable summaries and source manifests remain conversation-scoped derived state in the database. Worker recreation does not erase durable state. The IPC protocol does not make the Worker process or stage ID a durable summary identity.

## 7. Native stage state machine

A stage follows this state sequence:

```text
CREATED
  -> PREPARING
  -> ROUTE_PROCESSING(candidate_revision=0)
  -> VALIDATING(candidate_revision=0)
       -> ACCEPTED
       -> ROUTE_PROCESSING(candidate_revision=1)  [revise]
       -> FAILED                              [fail]
  -> INFERENCE_RUNNING                         [accept]
  -> COMPLETED
```

Cancellation or shutdown may transition any nonterminal state to `CANCELLED` or `FAILED`.

Detailed transitions:

| Current state | Input/event | Next state | Required action |
| --- | --- | --- | --- |
| `CREATED` | stage begins | `PREPARING` | Register pending prepare operation; emit `context_prepare` |
| `PREPARING` | matching `ready` | `ROUTE_PROCESSING(0)` | Clear prepare waiter; invoke native route with candidate |
| `PREPARING` | matching `fail` | `FAILED` | Clear waiter; abort before candidate inference |
| `ROUTE_PROCESSING(r)` | route reaches pre-submit gate | `VALIDATING(r)` | Register validation waiter; emit `context_validate` |
| `VALIDATING(r)` | matching `accept` | `ACCEPTED` | Clear waiter; submit the already processed task |
| `VALIDATING(r)` | matching `revise` | `ROUTE_PROCESSING(r+1)` | Clear waiter; rebuild and reprocess complete route |
| `VALIDATING(r)` | matching `fail` | `FAILED` | Clear waiter; do not submit candidate |
| `ACCEPTED` | native inference completes | `COMPLETED` | Return to existing native model-turn / Tool logic |
| Any nonterminal | matching cancellation | `CANCELLED` | Wake waiters, stop route/inference, clear pending state |
| Any nonterminal | shutdown/channel failure | `FAILED` | Wake waiters and clear pending state |

A Tool-result continuation starts a new stage with a new stage ID and incremented stage sequence. It retains the pinned canonical snapshot and adds the ordered active-turn Tool protocol. It does not reuse the previous stage ID.

## 8. Candidate revision rules

- Candidate revision starts at zero for every stage.
- A `context_validate` event identifies the exact revision that native code processed.
- `accept` and `fail` apply only to that exact revision.
- `revise` must provide the replacement candidate for exactly the next revision.
- Native code must reject stale, duplicate, skipped, wrong-stage, wrong-turn, wrong-request, or wrong-state replies.
- A revision is not an in-place mutation. Native code reparses the structured request, reapplies the active template, reprocesses all relevant text/media, and measures the rebuilt candidate.
- Context Management must make progressive compaction progress. It must not return an unchanged candidate as a new revision.
- The active Tool-call/result exchange, current user message, and request instructions remain intact. Only eligible older canonical history is compacted by this policy.
- If mandatory content cannot fit, Context Management returns `fail(context_too_large)`; native hard limits remain in force regardless of the app decision.

An implementation-level maximum revision/attempt guard remains to be selected after measuring the finite compaction progression and hierarchical-summary fallback. It must not silently truncate content or replace the hard native limit. No arbitrary IPC timeout is introduced.

## 9. Pending-operation and concurrency rules

For each pending operation, native state records:
- original model-turn request ID;
- turn ID;
- stage ID and stage sequence;
- candidate revision;
- expected event/reply type;
- waiter completion/result state.

Only one Context Management exchange may be outstanding for a given stage at a time. The prepare operation completes before route processing; each validation operation completes before task submission or route rebuild.

The main IPC reader must remain free to dispatch the reply command while the model-turn dispatcher waits. Python's event callback only validates and enqueues. A separate consumer/executor handles the event and sends the reply command. The reply command's ordinary acknowledgement is handled by the reader thread and must not be awaited synchronously from that reader callback.

Context Management pending state must not share storage, condition variables, or correlation keys with pending Tool results, even though both use the same outer model-turn request.

## 10. Cancellation, shutdown and consumer failure

Every pending native Context Management wait must wake on:
- its matching reply;
- cancellation of the originating model-turn request ID;
- Worker/server shutdown;
- command-channel peer disconnect or read/write failure;
- explicit logical-turn teardown.

The cancellation channel continues to carry the original model-turn request ID. A reply command's own request ID is never used to cancel the logical turn.

The Python consumer must terminally resolve every event it has accepted:
- successful preparation -> `context_prepared(ready)`;
- preparation failure -> `context_prepared(fail)`;
- validation -> exactly one `context_decision(accept|revise|fail)`;
- cancellation/teardown before work completes -> correlated terminal cancellation/failure where the channel remains usable.

A consumer supervisor must detect a failed executor and resolve its outstanding accepted events. If the Python process or peer disappears, native channel failure wakes pending waiters. A silent live consumer stall remains an operational failure mode to handle in implementation; do not paper over it with an invented timeout.

On terminal failure, native code does not submit the candidate inference task. It clears pending stage resources and releases route/request awake references. Scheduler resumes its normal queue-aware lifecycle policy. Context Management never directly sleeps or wakes the model.

## 11. Same-Worker summary inference

When preparation requires a new or updated summary:
- the selected Worker is already awake due to normal Scheduler dispatch;
- the Context Management consumer submits a separate ordinary inference request to the same Worker/model;
- the summary request is bounded, has no Tools, and does not recursively enter Context Management;
- it uses normal native slot scheduling;
- the waiting candidate route has not yet submitted a task or reserved a llama slot;
- the IPC reader callback remains free to receive the summary request response and native stage reply.

The summary request needs an explicit internal purpose marker or equivalent routing distinction so it bypasses Context Management recursion. The exact marker name belongs to implementation types, but this bypass is mandatory.

**The Tool-call gap is explicitly safe with `parallel = 1` from the inspected lifecycle:** the native chat route completes its inference round and its response is consumed/reset before `dispatch_model_turn()` calls `wait_for_tool_results()`. The server releases the inference slot when generation reaches its stop condition. While the native dispatcher waits for Tool results, no inference task from that completed round occupies the slot. Context Management may therefore submit its summary as a separate sequential inference on the same Worker; it does not need a second parallel slot. After the summary finishes, the Tool result is appended and the next inference stage is submitted, again using the one slot.

There is a related but distinct case at the pre-submission validation gate: the candidate route may hold its request/awake reference while waiting for the Context Management decision, but it has not called `rd.post_tasks()` and has not acquired a llama slot. A summary request can use the available slot while that candidate waits. The awake/in-flight reference keeps the server from sleeping; it is not a slot reservation.

This is source-based lifecycle reasoning, not runtime verification. Runtime confirmation is still required that no additional route lock or resource prevents the independent request from progressing. `parallel = 1` limits simultaneous inference tasks, not sequential requests within one logical model turn.

## 12. Remaining implementation details (not semantic design gaps)

P8.3.2 has now mapped the logical protocol to source and settled the proposed transport envelopes and Python callback boundary. The following remain for the P8.3.3 implementation-boundary review:
1. Exact source-manifest construction and transport from the API execution-time refresh through Manager into the native `model_turn` payload.
2. Exact native route callback ownership/lifetime and typed revise propagation back to `dispatch_model_turn()`.
3. Exact Worker-owned Context executor supervision, queueing, cancellation and shutdown ordering.
4. Exact internal summary-purpose marker plumbing through `WorkerProcess` and backend without leaking into native chat JSON.
5. Maximum candidate revision guard, grounded in compaction progress and chunk/merge behavior.
6. Runtime validation of concurrent same-Worker summary inference while a candidate route waits. This remains a later runtime validation task and is not authorized by the source/design slices.

The source-mapping slice defines the proposed JSON field names, tagged outcomes, and internal `on_context_event(model_turn_request_id, event_data)` callback. These choices must not change the correlation, state, ownership, or lifecycle semantics defined here.

## 13. Acceptance criteria for this design slice

- [x] Existing transport and cancellation identity retained.
- [x] Request, turn, stage, sequence and candidate revision correlation defined.
- [x] Preparation and validation represented as distinct events.
- [x] Prepared and decision replies represented as typed outcomes.
- [x] Accept/revise/fail behavior defined.
- [x] Revised candidates require full native route reprocessing.
- [x] Native and Python ownership of pending state defined.
- [x] Duplicate, stale, out-of-order and wrong-state replies addressed.
- [x] Cancellation, shutdown, consumer failure and awake-reference cleanup addressed.
- [x] Same-Worker summary inference and recursion bypass addressed.
- [x] No arbitrary timeout, production code change, test, build or runtime operation introduced.

## 14. Next slice

P8.3.2 source mapping is complete in `docs/CONTEXT_P8_3_2_IPC_SOURCE_MAPPING_SLICE_TEMP.md`. It identified the Python and C++ request/event paths, the native pre-submission route seam, the missing request-ID callback exposure, and the proposed exact Context event/reply envelopes. The obsolete single-flight statement in `docs/worker-ipc.md` has been corrected, and planned Context commands are clearly marked as not implemented.

The next design checkpoint is P8.3.3: review the implementation boundary for source-manifest transport, native route callback/revise propagation, Worker executor supervision/shutdown, and internal summary-purpose routing. No production implementation begins until the user approves that boundary.


## 15. P8.3.3 completion handoff

P8.3.3 is complete in `docs/CONTEXT_P8_3_3_IMPLEMENTATION_BOUNDARY_REVIEW_SLICE_TEMP.md`. The selected native route control is a request-scoped typed proceed/revise/fail object; the source snapshot is forwarded separately as opaque `context_source`; the Worker-owned Context executor belongs to the host-side WorkerProcess. The next implementation boundary is P8.4.1, limited to IPC Context event/reply transport. The native route gate and Context policy remain disconnected until later slices.
