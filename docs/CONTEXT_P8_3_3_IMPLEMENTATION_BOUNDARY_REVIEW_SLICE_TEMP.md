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
