# P8.3.2 IPC Source Mapping Slice (Temporary)

**Status:** Source mapping in progress; no production implementation.
**Application branch:** `vmm-sleep-wake`
**Native fork branch:** `bettervramd-vmm`

## 1. Goal

Map the P8.3.1 logical Context Management IPC contract to the existing Python Worker and native llama.cpp IPC implementation. Identify exact event/request paths, correlation already available, the route-level validation seam, and any documentation/source discrepancies.

This slice is inspection and design only. Do not change production code, build, run tests, load models, or perform inference as part of this investigation.

## 2. Source revisions inspected

### betterVRAMd

Branch `vmm-sleep-wake`, HEAD at inspection: `2ff21ee9b385febde62cbe9461828436fe98ba90`.

| File | Blob SHA |
|---|---|
| `docs/worker-ipc.md` | `f0f35538ea36241764c13b09b2739a3d48df7959` |
| `vramd/worker/ipc.py` | `0467cbcb714bfd189a17dddf4b14583ad634d292` |
| `vramd/worker/process.py` | `fc148e8b1ebe4937c02f3b5f8dd61daa10f1843c` |
| `vramd/inference/llama_cpp.py` | `f0b4c0b5be4f7c4e6bb2587023a2f6c4eb89e83b` |
| `vramd/core/manager.py` | `940903f39146e1b70b87b829e8478306f82fa588` |
| `vramd/api/server.py` | `b6a640c88eaf3c379a3d652c9e5b81c45ca23106` |

### napolonia/llama.cpp

Branch `bettervramd-vmm`, HEAD at inspection: `4ca27e05cfe2c465b538eda14729f64eeded150c` (the fetched source-file blob SHAs below identify the exact inspected files).

| File | Blob SHA |
|---|---|
| `tools/server/server-ipc.h` | `81b86bfcab8df0b393dc1f2006ccc3b9f3ecc744` |
| `tools/server/server-ipc.cpp` | `d3b35d4e8543c9f7ece0555feebbccfe4a07393d` |
| `tools/server/server-http.h` | fetched during this slice |
| `tools/server/server-context.cpp` | `49af44545298e152c454ae7da531b3c57ef3a183` |

Source inspection does not prove which revision the currently installed binary was built from.

## 3. Existing IPC is multiplexed, not single-flight

The current `docs/worker-ipc.md` says:
- only one command may be outstanding;
- the final stream response releases the single-flight channel.

Those statements no longer describe the current implementation.

### Python client

`vramd/worker/ipc.py`:
- `WorkerIPCClient.request()` allocates a monotonically increasing request ID and stores a separate `_PendingRequest` in `self._pending`.
- A write lock serializes complete framed writes; it does not serialize request lifetimes.
- `_reader_loop()` continuously reads frames and `_dispatch_response()` routes each frame to the pending request identified by its response ID.
- Multiple calls can be outstanding concurrently. The legacy `wait_for_channel` argument is accepted but explicitly no longer grants exclusive channel ownership.
- `request_model_turn()` sends command `model_turn` with no client deadline.
- `send_tool_result()` sends a separate `tool_result` command with no client deadline.
- The independent cancellation socket addresses a request ID, not the command channel as a whole.

The IPC reader invokes event callbacks synchronously. Callback work therefore must remain short and non-blocking. The established API event callback only enqueues a stream event; Toolbox work runs on a separate stream-consumer thread.

### Native reader and dispatcher

`tools/server/server-ipc.cpp`:
- `server_ipc_context::run()` is the command-channel reader.
- Shutdown is handled on the reader thread.
- Each ordinary command is dispatched on its own detached dispatcher thread.
- Responses and events are written through `write_frame()`, protected by the native write mutex.
- The native reader remains available while a `model_turn` dispatcher is waiting for Tool results.
- `dispatch()` handles `tool_result` independently from `model_turn`.

`server-ipc.h` and `server-ipc.cpp` maintain Tool wait state in a dedicated `pending_turns` map and condition variable. A `tool_result` command validates the turn and Tool-call ID, stores the result, notifies the condition variable, and returns its own correlated acknowledgement.

**Design consequence:** Context replies can use the existing framed command channel while the original `model_turn` request remains pending. They must be independent commands with their own IPC request IDs. Native Context wait state must be separate from `pending_turns` / Tool-result state.

## 4. Existing Worker event path

### Native event envelope

In `dispatch_model_turn()`, native `emit_event()`:
- adds `turn_id`;
- increments a per-turn `sequence`;
- writes a `turn_event` frame using the original `model_turn` IPC request ID.

Existing event types are `status`, `text_delta`, `reasoning_delta`, and `tool_call`.

### Python validation and dispatch

`WorkerIPCClient._dispatch_response()` validates:
- event is attached to a pending `model_turn`;
- data is an object;
- type is in the current four-value allowlist;
- `turn_id` is non-empty;
- `sequence` is a positive integer;
- event-specific fields are valid.

It then calls the pending request's `on_turn_event` callback synchronously on the reader thread.

### Application relay

The current path is:

1. `LlamaCppBackend.run_model_turn()` calls `WorkerIPCClient.request_model_turn()`.
2. Its trace callback relays the typed event to the caller.
3. `WorkerProcess.run_model_turn()` currently delegates to its backend without an intermediate Context Management event consumer.
4. Manager's `relay_turn_event()` forwards the event to the callback supplied by the API.
5. API `emit_turn_event()` publishes the event to the request's stream queue. It only enqueues.
6. The API stream-consumer thread handles Tool-call events and dispatches Toolbox work. The Tool result is delivered back through the live Worker-turn registry and `WorkerProcess.submit_tool_result()`.

The callback boundary is important: Context Management must not run tokenization, summary inference, DB work, or wait for another IPC response inside the IPC reader callback.

**Likely Worker-owned insertion point:** `WorkerProcess.run_model_turn()` is the narrow Python ownership boundary. It can route Context Management event types into a Worker-owned queue/executor and continue relaying ordinary turn events to Manager. The executor, not the IPC reader callback, would perform Context Management and submit its correlated reply through the same backend/IPC client. This is a proposed seam, not an implementation decision.

## 5. Existing initial model-turn payload and missing identity

Manager constructs the native payload in `vramd/core/manager.py` in the `native_model_turn` branch:

- `turn_id`
- `messages`
- `tools`
- `generation`

The native `dispatch_model_turn()` validates exactly those required/optional shapes. It does not currently receive:
- `conversation_id`;
- canonical source message IDs;
- the source coverage/fingerprint manifest;
- explicit provenance for canonical history versus request instructions and active-turn additions.

The API already refreshes queued conversation context through `prepare_request` immediately before Manager dispatch. The new payload should carry the existing conversation identity and that refreshed, pinned snapshot/manifest. Do not create replacement message or conversation IDs.

Existing correlation available today:
- outer `model_turn` IPC request ID;
- `turn_id`;
- per-turn event `sequence`.

P8.3.1 adds the proposed per-stage `stage_id`, `stage_sequence`, and `candidate_revision`. The outer IPC request ID is transport correlation and remains distinct from the logical turn/stage tuple.

## 6. Proposed event/reply mapping onto current transport

This is the narrowest mapping consistent with the existing protocol:

| Logical message | Transport direction | Proposed envelope |
|---|---|---|
| `context_prepare` | native event on original `model_turn` request | Existing `turn_event` frame; event data adds context type and correlation/source fields |
| `context_prepared` | Python command to native | Independent command with its own IPC `id`; payload identifies original model-turn request, turn, stage, candidate revision and carries prepared messages/provenance or typed failure |
| `context_validate` | native event on original `model_turn` request | Existing `turn_event` frame; data carries exact post-render/post-tokenization facts and stage correlation |
| `context_decision` | Python command to native | Independent command with its own IPC `id`; payload identifies original model-turn request, turn, stage and candidate revision and carries accept/revise/fail |

The names above are logical command/event names for the design. Exact JSON field names and command naming remain to be finalized.

Python's event validator must recognize the two new Context event types and validate their required fields. The new Context events must not be sent through the public Tool-call consumer as if they were Toolbox requests.

A Worker-owned Context Management executor can call the same `WorkerIPCClient` concurrently with the pending `model_turn` call. The client already supports this. The C++ command reader already dispatches ordinary commands independently while the model-turn dispatcher waits. The native side still needs a distinct pending-context map/condition variable and correlated reply handlers.

## 7. Exact native route validation seam

The native model-turn loop calls `routes.post_chat_completions(http_request)` for every inference stage. The chat route in `tools/server/server-context.cpp`:

1. Parses the OpenAI chat body.
2. Calls `oaicompat_chat_params_parse()`, which renders the chat template and extracts media into route-owned buffers.
3. Calls `handle_completions_impl()`.

In `handle_completions_impl()`:
- the rendered `prompt` is read;
- text prompts are tokenized with `tokenize_input_prompts()`, or MTMD prompts are processed with `process_mtmd_prompt()`;
- `server_task` objects are constructed;
- each task receives the processed `server_tokens` and evaluated `task.params`;
- tasks are submitted by `rd.post_tasks()`.

**The exact pre-submission seam is after the processed inputs and task parameters have been built, but before `rd.post_tasks()`.** At that point the route has the actual processed `server_tokens`, effective per-task output parameters, and can report the slot context from the loaded server metadata/context.

This is the narrow route seam for `context_validate`. It must report multimodal accounting distinctly: `server_tokens.size()` is not necessarily the same as model position count when MTMD chunks/M-RoPE are involved.

### Revision behavior still to design precisely

If Context Management returns `revise`, the native route must not submit the rejected candidate's tasks. The revised structured messages must go back through the complete chat parsing, template rendering, media processing and tokenization path before validation is repeated.

The existing route returns a response generator and has no Context Management decision callback or internal "revise candidate" result type. A small explicit internal callback/result contract is therefore needed between `dispatch_model_turn()` and `handle_completions_impl()`. This slice identifies the insertion point but does not choose that callback's C++ signature or the internal revise propagation mechanism.

The route owns processed MTMD chunks through `server_tokens`/task construction. A rejected candidate must release its route-local buffers/tasks without posting them. A revised candidate must be rebuilt from the revised message body; do not try to patch or reuse a flat media-buffer vector after message order/content changes.

## 8. Summary inference and recursion boundary

The Worker-owned executor can use the same `LlamaCppBackend` / `WorkerIPCClient` to submit a separate `chat_completion` request while the original `model_turn` dispatcher waits at a Context gate or Tool-result gap.

This is supported by the existing multiplexed transport structure. It does not require the IPC reader callback to wait. It does not require a second Worker process.

The summary request needs an explicit internal purpose marker or equivalent Worker-side routing so it bypasses Context Management and cannot recursively trigger another summary. It should not expose Tools. Summary inference must be tied to the same Worker/model and must not wake or select another model.

The `parallel = 1` Tool-gap finding from P8.3.1 remains valid: the inference route releases its slot before the native dispatcher waits for Tool results; the summary request can use that slot sequentially.

## 9. Confirmed facts vs remaining decisions

### Confirmed by source

- IPC is multiplexed in both Python and native implementations.
- `model_turn` and `tool_result` already coexist on the same command channel.
- Native ordinary commands are dispatched independently and writes are serialized.
- Python IPC callbacks execute synchronously on the reader thread.
- The API's existing turn-event callback only enqueues; Toolbox runs in a separate consumer.
- Manager's current native payload lacks conversation/source identity.
- Chat template rendering/media extraction precede `handle_completions_impl()`.
- Processed `server_tokens` and task parameters exist before `rd.post_tasks()`.
- The current native route has no Context Management callback or revise-return mechanism.

### Still open for P8.3.2

1. Final exact JSON field names and strict validation rules.
2. Whether the two Python replies are separate commands or one typed `context_reply` command.
3. Exact C++ pending-context key and lifecycle; it must include the original request and stage correlation and remain separate from Tool wait state.
4. Exact C++ callback/result mechanism for route validation and revise propagation.
5. How WorkerProcess owns and supervises the Context Management executor, including cancellation/shutdown and guaranteed reply/failure for every accepted event.
6. How a summary request is marked to bypass Context Management recursion.
7. The exact source-manifest shape passed from API execution-time refresh to Manager and native dispatcher.

## 10. Scope boundary

No production code has been changed. No tests, builds, model loads, inference, benchmarks, or hardware checks were run. Continue with source mapping and finalize the contract before implementation.


## 11. Additional exact route and Worker findings

### HTTP request extension point

The native `server_http_req` definition is in `tools/server/server-http.h`. Its current fields include:
- request path/body/files;
- the `should_stop` callback;
- `ipc_request_id`;
- optional `diagnostic_sink`.

There is no Context Management callback today. The existing diagnostic sink is a useful precedent for carrying an internal callback through the route request, but Context validation needs a richer return value than a fire-and-forget diagnostic callback.

The chat route is installed in `server-context.cpp`:
- `server_routes::post_chat_completions` parses the JSON body;
- `oaicompat_chat_params_parse()` renders the template and extracts media;
- it passes the parsed body, media buffers, and chat session into `handle_completions_impl()`.

Inside `handle_completions_impl()`, the precise ordering is:
1. Read the rendered prompt.
2. Process it into `std::vector<server_tokens> inputs` (text tokenization or MTMD processing).
3. Construct each `server_task`.
4. Assign `task.tokens` and evaluate `task.params`.
5. Add child tasks if configured.
6. Call `rd.post_tasks()`.

The callback therefore belongs after steps 2–5 and before step 6. The callback must be able to return a typed decision to the route. An accepted candidate proceeds to `rd.post_tasks()`; revise/fail must return without posting the rejected candidate.

### Revision propagation constraint

`server_http_res` currently exposes HTTP status/data and an optional stream function. It has no internal Context revision result. The current native `dispatch_model_turn()` treats a non-2xx route response as an inference error. Therefore a revise decision must not be encoded as an ordinary user-facing HTTP error and accidentally terminate the logical turn.

A narrow implementation could add a private typed route result/callback path used only by the managed Worker request. The exact signature and propagation shape remain open. The key invariant is that the native dispatcher receives the revised structured messages, updates its candidate, and invokes the full route again; the route must not submit tasks for the rejected candidate.

### Worker-owned summary inference path

`WorkerProcess` already exposes its model-owning `backend`. `LlamaCppBackend.generate_messages()` submits a normal `chat_completion` IPC command, whereas `run_model_turn()` submits the special `model_turn` command that emits logical-turn events.

This gives a natural recursion boundary for internal summary inference:
- Context Management can submit a Tool-free `chat_completion` through the same Worker's backend.
- It uses the same native server and its ordinary slot/task queue.
- It does not create another `model_turn`, so it does not recursively enter the Context Management stage-event protocol.
- It does not ask Scheduler to select or wake another model.

The Context Management executor must still be separate from the IPC reader callback. It must coordinate its summary request with the current Worker's active turn and cancellation/shutdown lifecycle. Whether it calls the existing `generate_messages()` API or a narrower internal method remains an implementation choice.



## 12. Transport correlation is not currently exposed to the Worker callback

P8.3.1 requires Context replies to identify the original `model_turn_request_id`. The current Python callback contract does not expose that value:

- `WorkerIPCClient._dispatch_response()` reads the outer response `id` and uses it to find `_PendingRequest`.
- For `turn_event`, it calls `pending.on_turn_event(dict(data))`.
- The callback receives the event data only; the outer IPC request ID is not included.
- `request_tag` is the Scheduler/application request tag used for cancellation grouping. It is not the native IPC request ID and must not be substituted.
- `WorkerProcess.run_model_turn()` currently receives only the caller's callback and request tag; it cannot independently infer the native IPC request ID.

This is a concrete gap for a Worker-owned Context Management executor. It needs the original IPC request ID to send a correlated reply while `model_turn` remains pending.

Possible API shapes to resolve:
1. Add a dedicated Context event callback that receives both the outer IPC request ID and event data, leaving the existing public turn-event callback unchanged.
2. Introduce a typed IPC event envelope carrying `request_id` and `data`, then adapt the existing callback boundary.
3. Add the original IPC request ID to Context event data at the Python transport boundary and ensure it is stripped before ordinary API event relay.

Do not use the Scheduler `request_tag` as a substitute. The selected design must preserve the distinction between transport request ID, application request tag, logical `turn_id`, and stage correlation.


## 13. Settled callback boundary and exact logical envelopes

### 13.1 Preserve the existing public event callback

Keep the existing `on_turn_event(data)` callback contract unchanged for `status`, `text_delta`, `reasoning_delta`, and `tool_call`.

Add a separate internal Context event callback at the IPC client/backend boundary:

`on_context_event(model_turn_request_id, event_data)`

Rules:
- The IPC reader obtains `model_turn_request_id` from the outer frame's `id`.
- It validates and routes only `context_prepare` and `context_validate` event types to this callback.
- It routes only existing public event types to `on_turn_event`.
- Context events never enter Manager's public turn-event relay or the API SSE/Tool-call consumer.
- The callback must only enqueue the event into the Worker-owned Context Management executor. It must not perform DB work, tokenization, summary inference, or wait for an IPC reply.
- A queue/executor failure must be handled by the Worker-owned supervisor, which must still resolve the native wait with a typed failure or observe cancellation/shutdown. The reader callback must not synchronously wait for a reply.
- The outer request ID is supplied by the transport; do not copy it into the public event payload or confuse it with `request_tag`.

This keeps the existing Tool-call and public streaming path unchanged while giving Context Management the exact pending request identity.

### 13.2 Event envelope

Context events continue to use the existing outer `turn_event` frame:

```json
{
  "version": 1,
  "id": 41,
  "event": "turn_event",
  "data": {
    "type": "context_prepare",
    "turn_id": "existing-turn-id",
    "sequence": 12,
    "stage_id": "native-stage-id",
    "stage_sequence": 2,
    "candidate_revision": 0,
    "conversation_id": "existing-conversation-id",
    "source_manifest": {},
    "messages": [],
    "provenance": [],
    "instructions": {},
    "request_config": {},
    "dependencies": {}
  }
}
```

For `context_validate`, the data carries the same turn/stage/revision identity and native measurements instead of preparation inputs:

```json
{
  "version": 1,
  "id": 41,
  "event": "turn_event",
  "data": {
    "type": "context_validate",
    "turn_id": "existing-turn-id",
    "sequence": 13,
    "stage_id": "native-stage-id",
    "stage_sequence": 2,
    "candidate_revision": 0,
    "server_token_count": 1234,
    "slot_context_capacity": 4096,
    "output_token_limit": 512,
    "modality": "text",
    "mtmd_used": false,
    "media_position_count": null
  }
}
```

The example values and opaque IDs are illustrative only. `sequence` remains the monotonically increasing event sequence for the whole turn; `stage_sequence` is monotonic per logical stage; `candidate_revision` identifies the exact candidate processed by the route.

### 13.3 Reply commands and payloads

Keep two distinct native commands because they answer different gates and have different result unions. Each is a normal IPC request with its own outer positive `id`; the payload's `model_turn_request_id` identifies the still-pending original `model_turn`.

Common required payload fields:
- `model_turn_request_id`: positive integer, original native `model_turn` IPC request ID;
- `turn_id`: existing non-empty logical turn ID;
- `stage_id`: non-empty native stage ID;
- `stage_sequence`: positive integer;
- `candidate_revision`: non-negative integer identifying the candidate being answered.

`context_prepared` payload:

```json
{
  "model_turn_request_id": 41,
  "turn_id": "existing-turn-id",
  "stage_id": "native-stage-id",
  "stage_sequence": 2,
  "candidate_revision": 0,
  "outcome": "ready",
  "messages": [],
  "provenance": []
}
```

Or a typed failure:

```json
{
  "model_turn_request_id": 41,
  "turn_id": "existing-turn-id",
  "stage_id": "native-stage-id",
  "stage_sequence": 2,
  "candidate_revision": 0,
  "outcome": "fail",
  "error": {
    "code": "context_too_large",
    "message": "The mandatory current context cannot fit."
  }
}
```

`context_decision` payload:

```json
{
  "model_turn_request_id": 41,
  "turn_id": "existing-turn-id",
  "stage_id": "native-stage-id",
  "stage_sequence": 2,
  "candidate_revision": 0,
  "decision": "accept"
}
```

A `revise` decision carries replacement structured messages and provenance:

```json
{
  "model_turn_request_id": 41,
  "turn_id": "existing-turn-id",
  "stage_id": "native-stage-id",
  "stage_sequence": 2,
  "candidate_revision": 0,
  "decision": "revise",
  "messages": [],
  "provenance": []
}
```

A `fail` decision carries the same typed `error` object as `context_prepared`. For `revise`, the supplied `candidate_revision` identifies the candidate being rejected; native code advances to exactly the next revision after accepting the reply. The replacement is never allowed to set an arbitrary revision.

### 13.4 Native pending-operation validation and acknowledgements

The native side maintains a separate pending Context operation map, independent of `pending_turns` and Tool-call results. Key it by the original `model_turn_request_id` plus `turn_id` and `stage_id`; retain expected `stage_sequence`, gate type, and candidate revision in the pending record.

A reply is accepted only if:
- the original model-turn request is still active and not cancelled;
- turn and stage identities match;
- stage sequence and candidate revision match the currently pending gate;
- the reply command matches the gate (`context_prepared` only for prepare; `context_decision` only for validate);
- the outcome/decision is one of the defined values and its required fields are present;
- no reply has already been accepted for that gate.

A stale, duplicate, wrong-stage, wrong-revision, or wrong-gate reply returns a correlated `ok:false` IPC response with a stable error code and does not wake the wrong waiter.

A valid reply returns a normal correlated success acknowledgement, for example:

```json
{
  "version": 1,
  "id": 52,
  "ok": true,
  "result": {
    "accepted": true,
    "turn_id": "existing-turn-id",
    "stage_id": "native-stage-id",
    "candidate_revision": 0
  }
}
```

The acknowledgement confirms only that native code accepted the reply into the pending gate. It does not claim the subsequent inference succeeded.

### 13.5 Wait, cancellation and executor failure

- Native Context waits have no arbitrary timeout.
- The wait predicate is released by a matching valid reply, original model-turn cancellation, Worker shutdown, peer disconnect, or explicit pending-operation teardown.
- Cancellation/shutdown/peer disconnect wakes every Context waiter associated with the affected model-turn request.
- Ending a stage removes its pending Context operation; ending a turn removes all residual Context state for that turn.
- Worker Context Management supervises its executor and must guarantee one terminal reply for each accepted event unless the native request has already been cancelled or the channel is shutting down.
- The Python IPC reader remains free to receive the acknowledgement and all other concurrent responses while Context work runs.

### 13.6 Internal summary request marker

Summary inference uses the existing `chat_completion` command, not `model_turn`. Add a private request-purpose marker to the internal backend call (not a user-visible generation option), e.g. `internal_purpose: "context_summary"`.

The marker is consumed/stripped by the Python backend before constructing the native HTTP chat payload. It is for Worker-side routing, diagnostics and recursion prevention only; the native chat route does not need to understand it. The summary call must:
- use the same awake Worker's backend and model;
- have no Tools;
- bypass Context Management event creation;
- not invoke Scheduler or select/wake another model.

The exact marker name can be finalized during implementation, but it must remain internal and must not leak into the model's chat-completion JSON or template.

## 14. P8.3.2 design outcome

The transport and callback design is now sufficiently concrete to implement without changing the existing public turn-event callback contract:
- dedicated internal Context callback receives outer model-turn request ID plus Context event data;
- two correlated reply commands, `context_prepared` and `context_decision`;
- exact common stage correlation fields and tagged result unions;
- native Context pending state separate from Tool-result state;
- native route gate remains before `rd.post_tasks()`;
- Worker-owned executor performs Context work and same-Worker summary inference.

The remaining work before production implementation is a focused P8.3.3 implementation-boundary review: confirm source-manifest construction/transport, route callback ownership/lifetime and typed revise propagation, executor supervision and shutdown ordering, and the exact internal summary-purpose plumbing. No production changes are authorized by this design slice.


## 15. Source-manifest transport mapping

A further pass through the execution-time refresh located the exact source boundary and confirms the current identity gap.

### API execution-time refresh

`vramd/api/server.py::_prepare_queued_conversation_context()`:
1. Reads the queued request's cached conversation selection from `_queued_conversation_contexts`.
2. Reloads the active conversation through `ConversationDatabase.get_conversation(conversation_id)`.
3. Resolves selected image context and builds the ordered selected user client-message IDs.
4. Calls `get_context_messages_for_turn()` to retrieve selected eligible user/assistant rows.
5. Resolves durable image/document content for inference.
6. Replays persisted assistant Tool protocol from each assistant row's `tool_protocol`.
7. Appends trusted transient Tool protocol tail from the queued context.
8. Replaces `request.messages` and `request.structured_messages` with the execution-time-refreshed inference representation.

The source rows returned by the DB retain more identity than the final structured prompt:
- `id`: canonical database message ID;
- `client_message_id`: existing client-side message ID;
- `conversation_id`;
- `position`;
- `role`;
- stored `content`;
- `request_id`;
- generation metadata/retry context;
- persisted `tool_protocol`.

The DB selection input `client_message_ids` is a list of existing client-message IDs, not the database message IDs required by the source-coverage manifest. Both identities are available on the selected DB rows. The source manifest must use the existing DB message `id` values and may retain client IDs as secondary provenance; it must not mislabel client IDs as canonical DB message IDs.

### Current loss of source metadata

After the API has built the final structured messages, it assigns only those messages to `request.structured_messages`. It does not attach:
- `conversation_id`;
- the selected ordered DB message IDs;
- the source rows/fingerprints;
- attachment/document dependency revisions;
- the selection/eligibility rules version.

Manager's native payload currently contains only `turn_id`, `messages`, `tools`, and `generation`. Therefore the source manifest cannot be reconstructed reliably from the structured prompt alone. This is the exact handoff gap to close.

### Proposed narrow handoff

During the existing API execution-time refresh, preserve a separate request-scoped source snapshot alongside `request.structured_messages`, conceptually:

- `conversation_id`: existing active conversation ID;
- `source_manifest`: ordered selected canonical DB message IDs, client IDs, positions, eligibility/outcome, and stable fingerprints;
- `dependencies`: attachment/document references and content revisions that contributed;
- `selection_rules_version`: the eligibility/selection rules version used for this refresh.

Manager forwards this separate metadata in the native `model_turn` payload. It must not be inserted into model-visible `messages`, Tool definitions, or generation options. The native dispatcher pins it for the lifetime of the logical turn and references it from every `context_prepare` event. Later Tool-resumed stages reuse the pinned source snapshot and add only their transient active-turn protocol messages.

This is a proposed request-field/handoff contract, not an instruction to recompute source data in Manager or native code. API remains the owner of the authoritative DB refresh; Worker Context Management consumes the pinned manifest and prepared structured candidate.

### Fingerprint detail still open

The DB row exposes stored content and persisted Tool protocol, so a canonical message fingerprint can be computed before attachment/document resolution changes the inference representation. The exact canonical serialization/hash helper and dependency fingerprint source need to be chosen in P8.3.3. Do not fingerprint only the resolved prompt text: that loses the distinction between canonical source and its materialized inference representation.


## 16. Native route callback lifetime and revise propagation seam

A final source check narrows the C++ callback lifetime:

- `dispatch_model_turn()` constructs `server_http_req http_request` as a local object.
- It invokes `routes.post_chat_completions(http_request)` synchronously.
- The returned response generator is consumed before `dispatch_model_turn()` returns, while the local request remains alive.
- The route's `server_res_generator::set_req(&req)` stores a pointer to that request for stream/cancellation checks; the request therefore already has a lifetime spanning response consumption.
- The validation gate in `handle_completions_impl()` runs before `rd.post_tasks()`.

This supports a request-scoped internal validation callback carried on `server_http_req`. The callback can capture the native dispatcher event emitter and stage correlation, emit `context_validate`, wait on the distinct pending-context condition variable, and return a typed decision. The Python IPC reader remains independent and can receive the reply command while the dispatcher thread is waiting.

The unresolved part is not callback lifetime; it is how a `revise` result exits the current route without being mistaken for a normal HTTP/inference failure, while returning replacement messages to the outer `dispatch_model_turn()` loop.

Do not encode revise as an ordinary non-2xx HTTP response. The current dispatcher treats non-2xx route responses as inference failures. A dedicated internal route outcome is needed, with one of these shapes to evaluate in P8.3.3:
1. A private typed result returned by an internal managed-chat route wrapper, containing either the normal response generator or a Context revise outcome.
2. A request-scoped internal control object shared by the route and dispatcher, with a typed revise state and replacement candidate; the route returns without posting tasks and the dispatcher detects that state before consuming a normal response.
3. A narrow refactor of the internal route helper to return a typed outcome alongside the response generator.

The selected mechanism must preserve the public HTTP route behavior when no private Context callback is present, and must ensure rejected candidate tasks are never posted. The full route parser/template/media/tokenization path must be rerun by the outer logical-turn stage loop for each replacement.


## 17. P8.3.3 handoff update

The P8.3.3 implementation-boundary review is complete in `docs/CONTEXT_P8_3_3_IMPLEMENTATION_BOUNDARY_REVIEW_SLICE_TEMP.md`. It selects the request-scoped typed Context control object for proceed/revise/fail, defines the opaque `context_source` handoff through InferenceRequest and Manager, and assigns the executor to the host-side WorkerProcess. The next implementation boundary is P8.4.1: IPC Context event/reply transport only, with native route interception and Context policy left disconnected.
