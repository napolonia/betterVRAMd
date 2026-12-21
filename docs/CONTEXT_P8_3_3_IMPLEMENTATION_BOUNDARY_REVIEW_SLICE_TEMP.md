# P8.3.3 Implementation-Boundary Review Slice (Temporary)

**Status:** Design review in progress; no production implementation authorized.
**Application branch:** `vmm-sleep-wake`
**Native fork branch:** `bettervramd-vmm`
**Inputs:** P8.3.1 protocol types, P8.3.2 source mapping, Context Management architecture sections 15–20.

## 1. Goal

Close the remaining implementation-boundary questions before any production code changes:
1. Source-manifest creation and API → Manager → native handoff.
2. Native route validation callback and typed revise propagation.
3. Worker-owned Context executor supervision, cancellation and shutdown.
4. Same-Worker summary inference recursion bypass.
5. Ownership and ordering across the full path.

This slice is design/review only. No tests, builds, model loads, inference, benchmarks, hardware checks, or production code changes.

## 2. Source manifest handoff

### Current source path

- Manager calls its `prepare_request(request)` callback after claiming the Scheduler request and before native model-turn dispatch.
- The API callback is `_prepare_queued_conversation_context()`.
- That function reloads the active conversation, resolves selected images/documents, retrieves eligible selected DB message rows, restores persisted Tool protocol, appends the transient Tool-protocol tail, and replaces the inference messages.
- DB rows retain canonical `id`, client `client_message_id`, position, role, stored content, request association, generation metadata and persisted Tool protocol.
- The request currently receives only `messages` and `structured_messages`; source identity is discarded.
- Manager currently forwards only `turn_id`, `messages`, `tools`, and `generation`.

### Proposed boundary

API remains authoritative for DB selection and source refresh. During the existing execution-time refresh, it should attach a separate typed request field alongside the inference messages, conceptually `context_source`:

- existing `conversation_id`;
- ordered selected canonical database message IDs;
- corresponding existing client message IDs and positions;
- eligibility/outcome metadata;
- stable source fingerprints over stored content and persisted Tool protocol;
- attachment/document dependency identities and content revisions;
- selection/eligibility rules version.

Manager forwards `conversation_id` and this separate source snapshot in the initial native `model_turn` payload. It must not derive or rewrite the manifest. Native pins the snapshot for the logical turn and references it from every Context prepare event.

The manifest describes canonical DB source, not the resolved model prompt. Keep resolved attachment/document content in the structured candidate/dependency payload, with dependency fingerprints represented separately.

### Open details

- Reuse an existing canonical JSON/hash helper if one exists; otherwise define stable canonical serialization in the Context subsystem.
- Determine exact attachment/document revision source for every supported reference type.
- Decide whether source manifest is sent once in the initial request and retained natively (preferred), while each stage event carries a reference/identity, rather than copying the full manifest every round.
- Keep client message IDs as secondary provenance; never substitute them for canonical DB message IDs.

## 3. Native route validation callback

### Confirmed source seam

- `dispatch_model_turn()` constructs a request-local `server_http_req`.
- It synchronously invokes `routes.post_chat_completions()`.
- The request remains alive while the returned response generator is consumed.
- Chat route parsing and `oaicompat_chat_params_parse()` render the template and extract media.
- `handle_completions_impl()` tokenizes/processes text or MTMD, creates tasks and assigns task parameters.
- The validation point is after task inputs/parameters exist and before `rd.post_tasks()`.

### Proposed callback

Extend the private managed-Worker route request with a Context validation callback or equivalent internal gate. It receives native measurements plus stage/candidate correlation, emits `context_validate`, waits for the matching decision, and returns a typed result.

The callback must:
- be absent for ordinary public HTTP requests;
- run only on the native model-turn dispatcher/route thread, never the IPC reader;
- wait without an arbitrary timeout;
- be released by reply, cancellation, shutdown, peer disconnect or teardown;
- not submit tasks before an `accept`;
- not submit rejected candidate tasks on `revise` or `fail`.

### Typed revise propagation

The route must not encode `revise` as a normal non-2xx response because `dispatch_model_turn()` currently treats that as an inference failure.

Evaluate these internal-only options:
1. A private typed managed-route result containing either a normal response generator or a Context revise outcome.
2. A request-scoped internal control object shared by the route and dispatcher, carrying a typed decision and replacement candidate.
3. A narrow refactor of the internal route helper to return a typed outcome alongside the response generator.

Preferred invariant, independent of mechanism:
- route returns without posting tasks for a rejected candidate;
- dispatcher receives the replacement structured messages;
- the full chat parse/template/media/tokenization route runs again;
- candidate revision advances by exactly one;
- public HTTP route behavior remains unchanged when Context callback is absent.

Do not reuse flat MTMD buffers after a changed/reordered candidate.

## 4. Worker Context executor

### Existing insertion points

- `WorkerProcess.run_model_turn()` delegates to the model-owning backend.
- `LlamaCppBackend.run_model_turn()` calls `WorkerIPCClient.request_model_turn()`.
- `WorkerIPCClient._dispatch_response()` runs callbacks synchronously on the single IPC reader thread.
- Existing public event callback relays status/text/reasoning/Tool events to Manager and API.
- The IPC client is multiplexed and can send independent reply commands while the original model_turn request is pending.

### Proposed boundary

Add a dedicated internal Context callback through IPC/backend/WorkerProcess:
`on_context_event(model_turn_request_id, event_data)`.

The IPC reader validates and enqueues only. A Worker-owned Context executor:
- owns per-turn Context session state;
- performs DB-backed derived-summary operations through the existing application-owned persistence boundary;
- performs summary inference on the same Worker's backend;
- sends `context_prepared` and `context_decision` replies using the original model-turn request ID in the payload;
- never forwards Context events to Manager's public event relay;
- guarantees a terminal reply for every accepted event unless the native request is already cancelled or the channel is shutting down.

The existing `on_turn_event(data)` public callback remains unchanged.

### Supervision and lifecycle questions

- Where the executor queue/thread is created and stopped relative to WorkerProcess/backend startup and teardown.
- How accepted events are tracked until a reply acknowledgement arrives.
- How queue saturation or executor exceptions become a typed failure without blocking the IPC reader.
- How cancellation removes or invalidates queued work and prevents a late stale reply from affecting a later stage.
- How shutdown wakes all waiters and joins the executor without deadlocking the IPC reader.
- How one Worker safely handles its own concurrent turn events while maintaining per-turn session isolation.

No arbitrary timeout should be introduced as a substitute for supervision.

## 5. Same-Worker summary inference

Use the Worker's existing backend for a Tool-free `chat_completion`, not another `model_turn`.

Add a private purpose marker at the Worker/backend boundary, e.g. `internal_purpose: "context_summary"`, and consume/strip it before constructing the native chat-completion JSON. It must:
- bypass Context event generation and summary recursion;
- use the same awake Worker/model;
- contain no Tools;
- not ask Scheduler to choose or wake another model;
- use ordinary native slot scheduling.

The source-based `parallel = 1` conclusion remains: summary inference runs sequentially while the previous stage has released its slot, either during the Tool-result wait gap or before task submission at the Context validation gate. Runtime validation is deferred until explicitly authorized.

## 6. End-to-end ownership

| Responsibility | Owner |
|---|---|
| Execution-time active chat refresh, source manifest and dependency fingerprints | API / Conversation DB boundary |
| Queue selection and Worker lifecycle scheduling | Scheduler |
| Request coordination and forwarding source snapshot | Manager |
| Native model-turn/stage correlation, route processing, validation wait and task submission | Native dispatcher/route |
| Per-turn context session, summary policy, compaction and same-Worker summary inference | Worker Context Management |
| Durable derived summary/context rows | Conversation DB / Context Storage |
| Tool execution and approval | Toolbox / API existing Tool path |

Context Management must not:
- select/wake another model;
- directly sleep/wake a Worker;
- mutate canonical conversation history;
- execute Toolbox actions;
- hold a llama inference slot while waiting for Toolbox.

## 7. P8.3.3 acceptance criteria

- [ ] Source manifest is produced from authoritative DB rows during execution-time refresh.
- [ ] Canonical DB IDs are distinguished from client message IDs.
- [ ] Source snapshot is forwarded separately from model-visible messages.
- [ ] Native route callback lifetime and cancellation behavior are explicit.
- [ ] Typed revise propagation is selected without using an ordinary HTTP error.
- [ ] Rejected candidate tasks cannot be posted.
- [ ] Worker executor queue, supervision, failure and shutdown ordering are explicit.
- [ ] Public turn-event callback remains unchanged.
- [ ] Summary inference bypass marker cannot leak into native chat JSON or recurse.
- [ ] Ownership boundaries remain intact.
- [ ] No production implementation or runtime validation has occurred.

## 8. Next boundary

After P8.3.3 is reviewed and accepted, the user can authorize a narrow implementation slice. The implementation should be split so the IPC correlation/event/reply transport is independently reviewable before native route interception and Context policy are connected. No production code changes are authorized by this document.


## 9. Review decisions and refined implementation boundary

### 9.1 Typed native route outcome: selected design

Select a request-scoped typed Context control object shared by the native model-turn dispatcher and its private chat-route invocation.

Conceptual result:
- `proceed`: route accepted the candidate; normal response generator is returned and consumed.
- `revise`: route did not post any task; replacement structured messages/provenance are stored in the control result; dispatcher discards the route attempt, increments candidate revision exactly once, and reruns the full route.
- `fail`: route did not post any task; typed Context error is returned as the logical model-turn failure.

The request carries an optional pointer/shared handle to this private control object. It is absent for ordinary HTTP requests. The validation callback writes the typed outcome into it after receiving the matching Context decision.

Dispatcher ordering is important:
1. Invoke the private chat route.
2. Inspect the Context control outcome before treating a null response or HTTP status as an inference failure.
3. On `revise`, ensure the rejected response/route resources are released, replace the current candidate, and loop through the full route again.
4. On `fail`, clean up and return the typed logical-turn failure.
5. On `proceed`, require and consume the normal successful stream response.

This avoids using HTTP status/body as an internal control channel and avoids refactoring the public `server_http_context::handler_t` contract. The control object is request-scoped, not global, and cannot be shared across concurrent turns.

The route validation gate remains after complete prompt processing/task construction and before `rd.post_tasks()`. It must not post any child task before an accept decision. A revised candidate must go through the full template, media, tokenization and task-construction path again. Media buffers from the rejected attempt are released with that attempt; never reuse positional MTMD buffers across changed candidates.

### 9.2 Source snapshot transport through the Scheduler request

The current `InferenceRequest` dataclass has no conversation/source field. The API's `prepare_request` callback mutates the claimed request immediately before Manager builds the native payload.

Recommended narrow handoff:
- Add an optional opaque `context_source` field to `InferenceRequest`.
- API `_prepare_queued_conversation_context()` populates it alongside `messages` and `structured_messages` after the authoritative DB refresh.
- Scheduler treats it as opaque metadata: it does not inspect, select, mutate, or own the source snapshot.
- Any Scheduler snapshot/copy path must preserve it when copying a request.
- Manager forwards `conversation_id` and `context_source` separately from model-visible messages, Tools and generation options.
- Native validates the shape and pins it for the logical turn; it does not query the database or recompute fingerprints.

This uses the existing preparation seam and avoids adding conversation selection responsibilities to Scheduler. The manifest is not inferred from prompt messages.

### 9.3 Worker Context executor ownership and lifecycle

The Context executor belongs to the host-side Python `WorkerProcess` instance that owns the model backend, not to the native IPC reader thread and not to the Manager's public event relay.

Proposed lifecycle:
1. WorkerProcess starts its backend and completes the existing readiness handshake.
2. Its Context executor becomes available for model-turn event handling before `run_model_turn()` is dispatched.
3. The backend's dedicated `on_context_event(model_turn_request_id, event_data)` callback enqueues work only.
4. The executor processes accepted Context events, sends reply commands, and tracks their correlated acknowledgements.
5. During stop, the executor first stops accepting new events and resolves queued/in-flight accepted work with typed `worker_stopping` replies where the channel remains usable.
6. Only then does WorkerProcess perform existing graceful backend shutdown/channel teardown and join the executor. If the channel is already gone, native peer-disconnect handling releases the waits.

The executor must not hold WorkerProcess lifecycle locks while performing summary inference or waiting for IPC acknowledgements. Backend shutdown must not be called from the IPC reader callback.

### 9.4 Persistence adapter injection

WorkerProcess is currently constructed by LifecycleController's worker factory with configuration only. The Context executor needs access to the application-owned Context Storage/Conversation DB boundary, but must not create a second database or own canonical history.

Before implementation, add an explicit injected Context persistence/service adapter (or factory) to the Worker construction path. The adapter exposes only the Context-derived storage operations required by the Worker. It must not expose arbitrary conversation mutation APIs. The application remains the DB owner; Worker Context Management owns policy and calls the narrow adapter.

The exact injection point depends on when Manager's ConversationDatabase is initialized. Resolve that ordering in the first implementation slice rather than capturing a stale database handle or reaching into API globals.

### 9.5 Event callback and executor failure behavior

Keep `on_turn_event(data)` unchanged. The IPC reader dispatches Context events to a separate callback that receives the outer request ID and enqueues them.

The executor must maintain a per-event state record keyed by the complete correlation tuple. It should send one reply command for each accepted event and retain the operation until the correlated acknowledgement arrives. A late acknowledgement for a cancelled/finished stage is ignored only if the IPC client still recognizes the reply request; native rejects stale stage replies without waking another waiter.

Queue saturation is a typed Context failure, not a reason to block the IPC reader. Unexpected executor exceptions become `context_internal_error`; shutdown becomes `worker_stopping`; an already cancelled native request needs no reply. Native pending waits are released on cancellation, shutdown or peer disconnect.

Do not create a worker-wide serial executor that can deadlock by waiting for a model-turn completion before processing the Context event needed by that turn. The executor may serialize Context operations, but its summary inference and reply work must be independent of the original `run_model_turn()` caller thread and IPC reader.

### 9.6 Summary request marker

Keep the purpose marker entirely in the host-side Python backend call path. The Context executor calls a dedicated internal method or a `chat_completion` method with an internal purpose argument. The backend consumes it before serializing the IPC payload; it is not a native request field, user generation option, template variable or model-visible message.

The recursion boundary is structural: only `model_turn` emits Context events. Summary inference uses ordinary `chat_completion`, with Tools omitted. Do not rely on a marker sent to llama.cpp to suppress recursion.

## 10. Revised acceptance status

- [x] Source manifest creation point identified at API execution-time refresh.
- [x] Canonical DB IDs distinguished from client message IDs.
- [x] Separate opaque source snapshot handoff through InferenceRequest/Manager identified.
- [x] Native request-scoped route control object selected for typed proceed/revise/fail.
- [x] Rejected candidate cannot post tasks; revised candidate must re-enter the full route.
- [x] Existing public turn-event callback remains unchanged.
- [x] Same-Worker summary inference uses ordinary Tool-free chat_completion and does not recurse.
- [x] WorkerProcess ownership/lifecycle boundary identified.
- [ ] Exact Context persistence adapter injection ordering must be resolved during implementation.
- [ ] Exact C++ type definitions and function signatures are implementation details for the native transport slice.
- [ ] Runtime validation remains deferred and requires explicit authorization.

## 11. Recommended first implementation slice

P8.4.1 should implement only the **IPC Context event/reply transport**, without activating Context policy or modifying prompt construction:
- add native command parsing and pending Context operation correlation;
- emit synthetic/testable Context event payloads through the existing model-turn event frame;
- add the Python internal Context callback preserving the original public callback;
- add correlated reply submission/acknowledgement support;
- ensure cancellation, shutdown and peer disconnect release native waiters;
- keep the native route validation callback disconnected for this slice.

This isolates the most cross-cutting concurrency contract before adding route interception. The next slice can then connect the request-scoped route control object and pre-submit validation gate. Context storage, summary generation and compaction policy come later.

P8.3.3 is now design-complete for the source/ownership/typed-control boundaries, with the persistence adapter initialization ordering explicitly retained as an implementation prerequisite. No production code has been changed or authorized by this review.
