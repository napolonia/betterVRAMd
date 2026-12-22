# P8.4.3 — Native Context Stage Events and Route Gate (Temporary Implementation Slice)

**Status:** Complete; Task Groups A-H implemented/reviewed; Groups A-G closed, final cross-document/source review complete, and focused native/Python verification user-passed. Known test-harness limitations and deferred policy work are recorded below.  
**Branch:** `vmm-sleep-wake`  
**Native repository:** `napolonia/llama.cpp`, branch `bettervramd-vmm`  
**Scope:** Connect the existing Context IPC transport and pinned source handoff to the native model-turn stage lifecycle. Emit Context preparation/validation events and integrate the typed proceed/revise/fail route gate without implementing context policy, budgeting, compaction, or summaries.  
**Prerequisites:** P8.3.1 protocol types, P8.3.2 source mapping, P8.3.3 implementation-boundary decisions, P8.4.1 IPC Context transport, and P8.4.2 request-scoped source handoff.

## 1. Objective

Connect the already implemented transport and source-identity foundations to the native inference lifecycle.

For every managed initial inference stage and every Tool-result continuation stage:

1. Native creates and identifies the stage.
2. Native emits `context_prepare` before invoking the native chat route.
3. The Worker-owned Context executor returns a correlated `context_prepared` candidate.
4. The native route applies the template and processes text/multimodal input.
5. Before `rd.post_tasks()`, native emits `context_validate` with authoritative processing and capacity measurements.
6. The Worker returns one correlated `context_decision`: `accept`, `revise`, or `fail`.
7. Native submits only an accepted, fully processed candidate. A revised candidate is rebuilt through the complete route; a failed candidate is never submitted.

The same pinned canonical source snapshot from P8.4.2 remains authoritative for the complete logical turn. Tool calls/results continue to evolve in the active-turn message sequence independently of that snapshot.

This slice connects the control path. It does **not** implement the actual Context Management policy. Its completion must leave existing inference behavior unchanged until a later policy slice deliberately changes candidate preparation or acceptance.

## 2. Fixed architecture and constraints

### 2.1 Existing transport and source handoff are foundations, not reimplementation tasks

- P8.4.1 already implements native Context reply parsing/correlation, Python event dispatch, the Worker-owned Context event executor, cancellation/disconnect/shutdown handling, and correlated acknowledgements.
- P8.4.2 already carries `conversation_id` and the canonical `context_source` snapshot separately through API, Scheduler, Manager, Worker and native logical-turn state.
- Reuse these contracts. Reconfirm current source and exact function names before changing code; do not duplicate transport, source-manifest, or executor mechanisms.
- Native `pending_turn` retains the pinned source snapshot for the logical turn. Do not reconstruct it from mutable active-turn messages.

### 2.2 Event lifecycle and correlation

- Emit `context_prepare` before the initial route invocation and before every Tool-result continuation route invocation.
- Emit `context_validate` after template rendering and text/MTMD processing, but before `rd.post_tasks()`.
- Use the existing correlation tuple: `model_turn_request_id`, `turn_id`, `stage_id`, `stage_sequence`, and `candidate_revision`.
- Stage sequence advances for each initial/Tool-resumed inference stage in one logical turn. Candidate revision starts at zero for a stage and advances exactly once for each accepted `revise` decision.
- The outer IPC request ID for each reply remains independent of the original model-turn request/cancellation ID.
- A Tool-result continuation gets a new stage identity/sequence, the same pinned canonical source snapshot, and the evolved ordered active-turn messages.
- A revised candidate remains in the same stage, advances candidate revision, and is reprocessed from the beginning of the native route. Do not reuse processed prompt/token/media state from the rejected candidate.
- A revision does not silently trigger another `context_prepare` unless the reviewed protocol explicitly requires it; follow the P8.3.3 stage state machine.

### 2.3 Source and message provenance

- `context_prepare` must expose the existing conversation identity and pinned source snapshot, plus the structured candidate and provenance needed to distinguish:
  - canonical DB-backed messages;
  - request-level system/developer instructions;
  - active-turn additions, including complete ordered Tool-call/result exchanges.
- Canonical DB message `id` remains identity; `client_message_id` remains secondary provenance.
- Persisted assistant Tool protocol remains part of canonical source identity. Transient Tool protocol and native Tool-call/result additions remain active-turn material outside the pinned source manifest.
- Do not invent a parallel conversation/message identity system or derive canonical identity from rendered prompt text.
- Preserve message order, structured content, multimodal parts and per-message provenance through prepare/revise replies.

### 2.4 Native route gate

- Follow the P8.3.3 typed request-scoped control-object decision:
  - `proceed`: consume the normal successful route response;
  - `revise`: the route posted no task; replace the structured candidate, advance revision once, and rerun the complete route;
  - `fail`: the route posted no task; return a typed logical-turn failure.
- The control object is optional and exists only for a managed native `model_turn` invocation.
- Check the Context control outcome before interpreting a null route response or HTTP status. Do not encode `revise` as an HTTP error.
- The validation gate is strictly before `rd.post_tasks()`. A rejected candidate must never submit inference.
- Ordinary HTTP routes and ordinary `completion`/`chat_completion` requests retain their existing handlers and behavior.
- Preserve existing native hard prompt-limit enforcement. Application policy and native hard limits remain separate responsibilities.

### 2.5 Worker and IPC boundaries

- The IPC reader validates/routes Context events and enqueues them only. It must not perform Context work, wait for replies, or block on queue capacity.
- The Worker-owned Context executor handles the event and submits the correlated reply using the existing reply methods.
- Context events must never enter Manager's public turn-event relay, API SSE, or Toolbox Tool-call handling.
- Preserve the existing public `on_turn_event(data)` contract and Tool-result flow.
- No arbitrary Context wait timeout. Matching reply, cancellation, shutdown, or peer disconnect must release a native wait.
- Keep Context pending state independent of Tool-result pending state.

### 2.6 No policy activation in this slice

- Do not implement token budgeting, usable-budget policy, compaction, summary generation/reuse, Context persistence, or summary inference.
- Do not mutate canonical conversation history.
- Do not change Scheduler-owned sleep/wake, Worker selection, Manager ownership, or Tool execution.
- The Context executor's missing-handler behavior remains fail-closed. P8.4.3 adds an explicit selectable **pass-through mode**: prepare returns the candidate unchanged with provenance intact; validation returns `accept`. This mode remains available as a user-selectable setting even after real Context policies are introduced. It is not the executor's implicit default, and selecting it must be an explicit configuration choice. It performs no DB access, tokenization, budgeting, compaction, summary generation, inference, or canonical-history mutation.

## 3. Task list

Work in order. Complete and review one task group before moving to the next. Record changed files, exact functions, commits, tests, and decisions under each group.

### A. Reconfirm current native and Worker source paths

- [x] Inspect the current `bettervramd-vmm` branch and exact revisions of native IPC dispatcher, model-turn stage loop, route invocation, chat-template/media processing, and task-submission path.
- [x] Identify the exact initial-stage and Tool-continuation insertion points.
- [x] Trace how native `turn_event` frames are emitted and how `context_prepare`/`context_validate` envelopes must be shaped for the existing Python reader.
- [x] Re-read `server_ipc_context::pending_turn`, pinned source accessor, Context pending-operation map, cancellation, peer-disconnect and teardown paths.
- [x] Re-read Python `WorkerIPCClient`, `WorkerProcess`, and `ContextEventExecutor`; confirm the current handler injection point and current no-handler behavior.
- [x] Reconfirm the P8.3.3 control-object decision and architecture Sections 20-21 against current source.
- [x] Inspect current tests and fixtures before deciding which existing tests should be extended.
- [x] Record exact source files, functions, types, current branch SHAs and insertion points below.

**Checkpoint A:** Current native stage/route and Worker executor seams are verified. No implementation assumptions rely only on this task description.

#### Task Group A findings (2026-12-21)

**Inspected branch heads**

- Native fork: `napolonia/llama.cpp`, branch `bettervramd-vmm`, HEAD `6e2d146a412341df0463a2d45b93deffa2f3c641`.
- Application: `napolonia/betterVRAMd`, branch `vmm-sleep-wake`, HEAD `de74810261ccd86b80882b7c0a455b2a4dc67946`.
- These are the exact branch heads inspected for this checkpoint. No source files were changed during Task Group A.

**Native dispatcher and logical-turn state**

- `tools/server/server-ipc.cpp`
  - `server_ipc_context::dispatch_model_turn()` is the native logical-turn dispatcher. It registers the turn with `begin_turn()`, copies the initial structured `messages` into a dispatcher-local JSON value, and builds the per-round `generation` request.
  - The initial stage currently reaches `routes.post_chat_completions(http_request)` directly inside the `for (;;)` loop. This is the initial-stage insertion point for Context preparation.
  - After a Tool-call round, the dispatcher appends the assistant Tool-call message and each ordered Tool result to the same active `messages` value, updates `generation["messages"]`, and continues the loop. The next loop iteration is the Tool-continuation insertion point. It must create a new stage identity/sequence while retaining the same pinned source snapshot.
  - The existing `sequence` captured by `emit_event` is the public turn-event sequence. It is not the Context `stage_sequence`; the latter must be separate.
  - `emit_event()` writes the existing outer `turn_event` frame with the originating model-turn IPC request ID. The event data currently receives `turn_id` and public `sequence`; no Context stage events are emitted yet.
  - `begin_turn()`, `get_turn_context_source()`, and `end_turn()` manage the pinned `conversation_id` and `context_source`. The accessor returns a copy; terminal cleanup removes the turn and any Context operations for it.
  - `begin_context_operation()` and `wait_for_context_reply()` already maintain Context pending operations independently from Tool-result waits. They correlate request, turn, stage, stage sequence, candidate revision and gate, and wake on cancellation, shutdown or peer disconnect.
  - The `context_prepared` and `context_decision` branches in `dispatch()` already validate reply payloads, reject stale/wrong-gate/duplicate correlation, store one reply, and acknowledge it with the complete correlation tuple.
  - `run()` dispatches commands concurrently and tracks active request IDs; `run_control()` receives cancellation on the independent socket and notifies both Tool and Context waiters. Peer closure and shutdown also notify waiters and drain active dispatchers.

- `tools/server/server-ipc.h`
  - `server_ipc_context::pending_turn` currently stores `request_id`, pending Tool results, `conversation_id`, and the pinned `context_source`.
  - `pending_context_operation` and `pending_context_operations` hold Context reply state separately from `pending_turn::tool_results`.

**Native route and processing boundary**

- `tools/server/server-context.cpp`
  - `server_routes::post_chat_completions` parses the OpenAI chat body, extracts media files, creates a `common_chat_session`, and calls `handle_completions_impl()`.
  - `server_routes::handle_completions_impl()` receives the rendered prompt and session. It processes OAI chat multimodal input with `process_mtmd_prompt()` when MTMD is active; otherwise it uses `tokenize_input_prompts()`. It then constructs the `server_task` objects.
  - The authoritative validation insertion point is after task/input construction and immediately before `rd.post_tasks(std::move(tasks), chat_session)`. The route must return without posting tasks for `revise` or `fail`.
- `tools/server/server-common.cpp`
  - `oaicompat_chat_params_parse()` parses structured OAI messages and media, builds `common_chat_templates_inputs`, applies the active chat template through `common_chat_session`, and returns the rendered prompt and generation parameters.
  - A revised candidate must re-enter `post_chat_completions` so this parser, template rendering, media extraction, and the complete `handle_completions_impl()` processing path run again.
- `tools/server/server-http.h`
  - `server_http_req` currently carries `should_stop`, `ipc_request_id`, and the optional diagnostic sink. It has no Context control handle. The P8.3.3 request-scoped typed control object therefore remains to be added at the private managed-route boundary; do not alter the public HTTP handler contract.

**Python Worker and IPC path**

- `vramd/worker/ipc.py`
  - `WorkerIPCClient.request_model_turn()` registers the internal Context callback independently from the public turn-event callback.
  - `WorkerIPCClient._dispatch_response()` validates the outer `turn_event` frame. It routes `context_prepare` and `context_validate` only to `on_context_event(request_id, data)`; public `on_turn_event` accepts only status, text/reasoning deltas, and Tool-call events.
  - `send_context_prepared()`, `send_context_decision()`, and `_send_context_reply()` issue independent IPC reply requests and validate the native acknowledgement against the full correlation tuple.
- `vramd/worker/context_executor.py`
  - `ContextEventExecutor.enqueue()` validates the event envelope, records the correlation key, and enqueues without executing Context work or waiting for IPC.
  - Its dedicated worker thread invokes the injected handler and submits one correlated reply. Queue saturation and handler/shutdown failures become typed failures.
  - When `handler` is absent, the executor currently raises `Context Management event handler is not configured.` and sends a typed `context_internal_error`; this is the current intentional fail-closed behavior, not a pass-through handler.
- `vramd/worker/process.py`
  - `WorkerProcess.__init__()` accepts optional `context_event_handler`, defaulting to `None`.
  - `start()` starts the Context executor after the native ready handshake and injects the reply methods and configured handler.
  - `run_model_turn()` passes `executor.enqueue` as the Context callback. The reply methods route back through the same owned backend.
  - `stop()` stops intake and fails pending events before backend shutdown, then joins the executor. A Context reply transport failure closes the IPC peer to release native waits.
  - Production construction in `vramd/core/lifecycle.py` currently calls `WorkerProcess(config)` without a handler. The no-handler fail-closed behavior is therefore active until Group B explicitly chooses and wires the temporary compatibility handler.
- `vramd/inference/llama_cpp.py`
  - `LlamaCppBackend.run_model_turn()` forwards the separate Context callback to `WorkerIPCClient`; its Context reply methods use the independent reply commands.

**Existing tests and intended extension points**

- Native `tests/test-server-ipc.cpp`: `ipc_fixture` provides a stub `post_chat_completions` route. Existing `test_model_turn_waits_for_tool_result_then_continues()` covers the active Tool-continuation loop and pinned source. `test_context_reply_rejects_mismatches_and_duplicates()` and `test_context_wait_wakes_on_cancellation_and_peer_disconnect()` exercise the reply/pending-operation transport by manually registering operations. They do not yet exercise automatic stage-event emission, route validation, task-submission ordering, or revise/rebuild behavior. Extend this fixture for native end-to-end stage/gate tests.
- Python `tests/test_context_ipc_transport.py` covers Context event dispatch, correlated reply commands/acknowledgements, reader responsiveness, peer disconnect and preservation of the original model-turn cancellation identity.
- Python `tests/test_context_event_executor.py` covers off-reader execution, correlation, queue saturation, shutdown races and handler failure.
- Python `tests/test_worker_turn_dispatch.py` verifies Worker callback injection and Context reply routing. `tests/test_worker_turn_ipc.py` protects the independent Tool-result path while a model turn remains pending.
- `tests/test_llama_cpp_ipc.py` covers backend IPC behavior; it currently has no dedicated Context event/handler integration case.

**Task Group A conclusion:** The existing native reply transport and Python executor path are usable foundations. The two missing native links are (1) stage preparation emission in `dispatch_model_turn()`, including a new stage identity for every Tool-resumed round, and (2) a request-scoped route control/validation seam carried through `server_http_req` to the pre-`rd.post_tasks()` boundary. The Python handler injection point exists, but production currently has no handler configured. Group B must settle the no-policy compatibility handler explicitly before it is wired.

### B. Confirm event payload and compatibility behavior

- [x] Map the P8.3.1 event/reply schema and P8.3.3 provenance/control decisions to the current P8.4.1 transport types.
- [x] Specify the exact `context_prepare` payload, including correlation, conversation ID, pinned source identity, candidate messages and provenance.
- [x] Specify the exact `context_validate` payload, including correlation and authoritative native measurements.
- [x] Confirm stage-sequence and candidate-revision transitions, including how a revised candidate is reprocessed.
- [x] Confirm how the same pinned source snapshot is referenced across Tool-result continuation stages while active-turn messages evolve.
- [x] Decide whether legacy native `model_turn` requests without the P8.4.2 conversation/source pair bypass Context gating unchanged; preserve the P8.4.2 compatibility contract unless an explicit architecture decision supersedes it.
- [x] Confirm the transparent pass-through handler behavior (unchanged candidate/provenance for prepare; `accept` for validate) as an explicit selectable mode that remains available after policy implementation.
- [x] Confirm typed errors for prepare failure, validation failure, executor failure, cancellation, shutdown and disconnect.
- [x] Keep ordinary HTTP and non-`model_turn` routes outside the gate.

**Checkpoint B:** The protocol and compatibility contract are mapped and specified. The user confirmed the transparent pass-through behavior on 2026-12-21 and clarified that it must remain available as a selectable setting after real policies are introduced. Implementation may now proceed.

#### Task Group B findings and payload contract (2026-12-21)

**Protocol and correlation**

- P8.3.1 Sections 3-10, P8.3.2 Sections 13.2-13.3, P8.3.3 Section 9.1, and Context Management Architecture Sections 20.1-20.7 agree on the same contract.
- The full reply correlation tuple is `model_turn_request_id`, `turn_id`, `stage_id`, `stage_sequence`, and `candidate_revision`.
- On the event, `model_turn_request_id` is supplied by the existing outer `turn_event.id`; it is passed to the Worker callback and inserted into the reply by `ContextEventExecutor`. Do not duplicate it in event data or confuse it with the independent outer ID of `context_prepared`/`context_decision`.
- `sequence` remains the public turn-event ordering counter. `stage_sequence` is a separate monotonically increasing inference-stage counter.
- Initial stage: create a unique `stage_id`, increment `stage_sequence` from 1, set `candidate_revision=0`, emit one `context_prepare`.
- A `context_prepared(ready)` reply supplies the complete structured candidate and aligned provenance for that stage. A prepare failure is terminal before route invocation.
- Each candidate revision receives one `context_validate`. `accept` authorizes the already processed task; `fail` is terminal; `revise` carries the replacement messages/provenance for exactly the next revision. The reply identifies the rejected revision. Native increments once, retains the same stage ID/sequence, and reruns the complete route without another prepare event.
- A Tool-result continuation creates a new stage ID, increments stage sequence, resets candidate revision to zero, reuses the pinned source manifest, and appends the ordered Tool protocol to the active candidate/provenance.
- Legacy `model_turn` requests with neither `conversation_id` nor `context_source` bypass Context events and the route gate unchanged. The pair remains all-or-nothing. Ordinary HTTP, `completion`, and `chat_completion` requests remain outside the gate.

**Exact `context_prepare` event data**

The event is sent in the existing outer `turn_event` frame. Its `data` object is:

```json
{
  "type": "context_prepare",
  "turn_id": "<existing logical turn>",
  "sequence": 1,
  "stage_id": "<native-generated stage ID>",
  "stage_sequence": 1,
  "candidate_revision": 0,
  "conversation_id": "<existing conversation ID>",
  "source_manifest": {},
  "messages": [],
  "provenance": [],
  "instructions": { "messages": [] },
  "request_config": {
    "tools": [],
    "generation": {}
  },
  "dependencies": { "items": [] }
}
```

- `source_manifest` is a detached copy of the complete pinned P8.4.2 `context_source` object. Native obtains it from `get_turn_context_source()`; it does not reconstruct or mutate the canonical snapshot.
- `messages` is the current structured candidate in original order, before native template rendering.
- `provenance` is a one-to-one array aligned with `messages`. This requires a separate `context_provenance` sidecar on the initial native `model_turn` payload, populated by the API while it still has the selected DB rows and their exact mapping to the prepared messages. Do not infer canonical identity later by comparing rendered prompt text or message content.
- Provenance categories:
  - `canonical_history`: canonical DB-backed user/assistant messages, carrying canonical `message_id`, optional secondary `client_message_id`, position, selection/outcome metadata and source fingerprint.
  - `canonical_history` with `component="persisted_tool_protocol"`: a replayed protocol message owned by the canonical assistant DB row, carrying its owner `message_id` and protocol index. Persisted Tool protocol is included in that row's source fingerprint.
  - `request_instruction`: request-level system/developer messages, with role and instruction index. These are preserved on every candidate revision and are not added to the canonical source manifest.
  - `active_turn_addition`: transient queued Tool-protocol tail and native Tool-call/result messages, with an origin marker and Tool-call identity where applicable. These remain outside the pinned canonical manifest.
- `instructions.messages` repeats the immutable system/developer instruction messages as an explicit request-instruction view; the same messages remain in the ordered candidate and provenance array.
- `request_config` contains the current Tool definitions and generation/formatting options required to rebuild the route, excluding the candidate `messages` array. The native route remains responsible for rendering these options.
- `dependencies.items` mirrors the dependency entries in `source_manifest.dependencies` for direct handler access. It does not create a second source of truth.
- A ready reply must return the full replacement `messages` and aligned `provenance`. The original request instructions and active-turn protocol must remain intact.

**Exact `context_validate` event data**

```json
{
  "type": "context_validate",
  "turn_id": "<existing logical turn>",
  "sequence": 2,
  "stage_id": "<same stage ID>",
  "stage_sequence": 1,
  "candidate_revision": 0,
  "server_token_count": 1234,
  "model_position_count": 1234,
  "slot_context_capacity": 4096,
  "output_token_limit": 512,
  "modality": "text",
  "mtmd_used": false,
  "media_position_count": null
}
```

Metric semantics are grounded in the current native route:

- `server_token_count` is `server_task.tokens.size()`, the processed server token-list count. Media placeholders are part of this list and must not be silently equated with model positions.
- `model_position_count` is `server_task.tokens.pos_next()`. The current `server_tokens` implementation accounts for MTMD chunks whose model-position count differs from their token-list entries. This is the authoritative total model-position count for the processed candidate.
- `slot_context_capacity` is `server_context_meta.slot_n_ctx`, populated from `server_context_impl::n_ctx_slot()`.
- `output_token_limit` is the parsed `server_task.params.n_predict` value after `eval_llama_cmpl_schema()`. Native uses `-1` for no explicit output-token cap; the Python event validator must allow exactly this sentinel as well as non-negative finite limits. Context policy can then apply its configured reserve when the request is unbounded. Normal Manager submissions currently supply a positive `max_tokens`.
- `modality` is `text` when no media files contribute to the parsed chat request and `multimodal` when media files contribute. This is a coarse input-modality classification, not a media MIME inventory.
- `mtmd_used` records whether this route actually used `process_mtmd_prompt()`. It can be true for text-only input when the loaded server has an MTMD context; it is not synonymous with the presence of media.
- `media_position_count` remains null until the native token wrapper exposes a reliable media-only position subtotal. Do not fill it with the total model-position count. `model_position_count` already provides the authoritative total needed for context-capacity policy.
- These measurements are captured from the processed `server_task` immediately before `rd.post_tasks()`, after template/media processing and task parameter evaluation. No Python estimate or global default substitutes for them.

**Provenance handoff gap identified**

The current API execution-time refresh builds `prepared_structured_messages` but intentionally strips DB IDs from those model-visible messages. The separate `context_source` manifest retains canonical IDs/fingerprints, but it does not identify which expanded structured messages came from each row. This is especially important when a canonical assistant row expands into multiple persisted Tool-protocol messages. Therefore:
- Add optional `context_provenance` to `InferenceRequest` as a separate sidecar, not inside `context_source`.
- Build it in `_prepare_queued_conversation_context()` in lockstep with `prepared_structured_messages`, using the actual selected DB row while appending each candidate message.
- Preserve it through Scheduler request copies and retries.
- Forward a detached copy from Manager in the initial native `model_turn` payload.
- Native validates that it is present for persistent managed turns and has exactly one entry per candidate message. It then evolves the local provenance array alongside native Tool-call/result additions.
- The canonical `context_source` remains unchanged and contains only canonical source rows/dependencies. Request instructions and active-turn additions never become canonical source coverage.

**Current reader compatibility refinements required**

The existing Python IPC reader validates `output_token_limit` as a non-negative integer and does not yet validate `model_position_count`. The native contract above requires:
- permit `output_token_limit == -1` as the native unlimited sentinel; reject values below -1;
- validate `model_position_count` as a non-negative integer;
- keep `media_position_count` optional and null unless a true media-only subtotal is implemented;
- validate prepare provenance length against the candidate message count at the Worker/native boundary, not merely that both are lists.

**Typed failure mapping**

- Prepare and validation handler failures return their typed `error.code` and `error.message` in the respective reply union.
- Missing/invalid pinned source or provenance fails closed before route submission (`source_snapshot_invalid` or `unsupported_content` as appropriate).
- Executor exceptions/queue saturation use `context_internal_error`; executor shutdown uses `worker_stopping`.
- Native route/template/media/tokenization exceptions remain native route errors, not Context errors.
- Cancellation uses the original model-turn request ID and existing cancellation channel. Shutdown and peer disconnect wake Context waiters through existing native cleanup. No arbitrary timeout is introduced.

**Confirmed pass-through mode decision (2026-12-21)**

The proposed temporary compatibility handler is deliberately minimal:
- `context_prepare` returns `outcome="ready"` with the exact input `messages` and `provenance`, unchanged.
- `context_validate` returns `decision="accept"`.
- It performs no DB access, tokenization, budgeting, compaction, summary generation, inference, or canonical-history mutation.
- Keep `ContextEventExecutor`'s missing-handler behavior fail-closed. Configure pass-through explicitly through the production Worker construction path when the corresponding setting selects it; do not silently make it the executor's implicit default. Preserve it as a selectable mode alongside future real policies.


### C. Emit native stage preparation events

**Purpose:** Establish trustworthy per-message provenance before native route entry. The canonical `context_source` manifest remains the pinned database-source snapshot; `context_provenance` is a separate sidecar aligned one-to-one with the structured candidate messages.

- [x] Build one provenance entry alongside every structured candidate message while `_prepare_queued_conversation_context()` still has the selected database row.
- [x] Record canonical DB `message_id`, secondary `client_message_id`, `position`, selection/outcome metadata, and the same source fingerprint used by the pinned manifest.
- [x] Associate each expanded persisted assistant Tool-protocol message with its owning canonical assistant `message_id`, protocol index, and owner fingerprint.
- [x] Record request system/developer instructions with role and instruction index.
- [x] Mark queued transient Tool-protocol tail entries as active-turn additions and retain Tool-call identity where present.
- [x] Add the sidecar to `InferenceRequest`; preserve detached copies through Scheduler snapshots/retries; forward it separately from `context_source` in Manager's initial native payload.
- [x] Validate sidecar/message alignment and canonical provenance against the pinned source manifest in native code. Native owns active-turn provenance evolution; provenance is never inferred from message text or inserted into `context_source`.
- [x] Create one native-generated stage identity and sequence for the initial inference stage; each Tool-result continuation receives the next stage sequence and a distinct stage ID.
- [x] Emit `context_prepare` before every managed native route invocation.
- [x] Include turn/stage/revision correlation, conversation identity, pinned source manifest, structured candidate, aligned provenance, request instructions/configuration and dependency envelope. The outer event frame ID remains the original model-turn request ID.
- [x] Register and wait for the matching `context_prepared` operation through the existing native Context pending-operation mechanism.
- [x] Validate ready/fail outcomes and require aligned, structurally valid messages/provenance before replacing the candidate.
- [x] Reuse full-correlation pending-operation checks so stale, duplicate, wrong-stage, wrong-sequence, wrong-revision and wrong-request replies cannot release the current stage.
- [x] Keep the original model-turn request ID as cancellation identity; reply commands retain independent outer request IDs.
- [x] Preserve legacy/non-managed `model_turn` requests without the conversation/source/provenance triple unchanged.

**Checkpoint C: COMPLETE AND USER-VERIFIED (2026-12-21).** A managed stage cannot enter the native chat route until its correlated preparation reply is accepted.

#### Task Group C implementation record

**Application provenance sidecar**

- `vramd/core/scheduler.py`: added `InferenceRequest.context_provenance`; detached copies are preserved through request creation/claim, getters, lists, phase updates, completion/failure/cancellation snapshots. Commits `7e97aded`, `10a89c3e`.
- `vramd/api/server.py`: builds one sidecar entry beside each structured candidate message while selected DB rows are available. Canonical and persisted Tool-protocol entries carry owning DB identity and source fingerprint; request instructions and queued Tool protocol are classified separately; active Tool message indices refer to the complete candidate array. Commits `37e524c9`, `71377163`, `a4e87201`, `fb1a7863`.
- `vramd/core/manager.py`: forwards a detached sidecar separately from `context_source` and rejects persistent native requests with missing/misaligned provenance. Commit `d60cc9bf`.
- Focused application regression coverage: canonical source identity, persisted and active Tool protocol, Scheduler detachment, and Manager forwarding. Commits `1adc4df3`, `fed8a7b5`, `b765360d`, `72290a09`, `47d1a258`, `487a0331`.

**Native preparation stage**

- `tools/server/server-ipc.cpp`: validates the persistent request's provenance sidecar, emits internal `context_prepare` before route entry, waits on the existing correlated prepare operation, validates the returned candidate, and only then updates structured route messages. Stage identity is `<turn_id>:stage:<stage_sequence>`; candidate revision begins at zero. Legacy requests without the persistent source/provenance triple bypass this gate.
- Native dispatcher appends explicit active-turn provenance for its own assistant Tool-call and Tool-result messages before preparing a continuation stage.
- The prepare event includes `source_manifest`, `messages`, `provenance`, `instructions.messages`, `request_config.tools/generation`, and `dependencies.items`, matching the Python IPC event validator.
- Native commits: `70c75f02`, `320c74b8`, `9805e5fe`, `63570fe5`, `e139288a`.
- `tests/test-server-ipc.cpp`: covers both initial and Tool-continuation prepare events, stage sequence/identity, pinned source/dependencies, initial provenance, native Tool-call/result provenance, and rejection of provenance that disagrees with the pinned manifest.

#### Group C user-run verification (2026-12-21)

- `tests/test_conversation_api.py -k 'queued_context_refresh'`: **4 passed, 67 deselected**.
- `tests/test_scheduler_parallel.py -k 'opaque_context_source'`: **1 passed, 28 deselected**.
- `tests/test_manager_parallel_inference.py -k 'dispatches_native_model_turn'`: **1 passed, 26 deselected**.
- Native `test-server-ipc`: build succeeded; CTest **1/1 passed**.

Group C implementation and focused verification are complete. No Group C work remains open.
 
### D. Emit native validation events at the task-submission boundary

- [x] Locate the authoritative post-template, post-text/MTMD processing point immediately before `rd.post_tasks()`.
- [x] Build `context_validate` from native measurements, not estimates from Python.
- [x] Include processed server token-list count, model-position count, effective slot context capacity, output-token limit, modality/MTMD path, and nullable media-position accounting as distinct metrics.
- [x] Register and wait for the matching `context_decision` through the existing native Context pending-operation mechanism.
- [x] On `accept`, submit the already processed task exactly once.
- [x] On `fail`, return a typed logical-turn failure without submitting a task.
- [ ] On `revise`, do not submit the rejected task; advance candidate revision exactly once and pass the replacement candidate to the full route-rebuild path. The current Group D route fails closed without submitting; candidate advancement/rebuild remain Group F work.
- [x] Ensure every initial and Tool-resumed stage reaches this same validation boundary.
- [x] Ensure ordinary HTTP routes do not acquire this gate.

**Checkpoint D:** Every managed stage is validated after authoritative processing and before task submission; rejected candidates cannot reach the scheduler. The route currently fails closed with typed `unsupported_content` when a `revise` decision arrives; Group F will replace this temporary terminal handling with the full same-stage route rebuild and monotonic candidate revision.

**Group D implementation record (user-verified 2026-12-22)**

Native repository `napolonia/llama.cpp`, branch `bettervramd-vmm`:
- `tools/server/server-http.h`: added the request-scoped private `context_stage_control` object, attached only to managed native model-turn requests.
- `tools/server/server-ipc.cpp`: attaches the control object to each managed route invocation; registers, emits and waits for correlated `context_validate`; preserves typed Context failures and cancellation.
- `tools/server/server-context.cpp`: emits native measurements at the post-template/post-media/post-tokenization/post-parameter-evaluation boundary immediately before `rd.post_tasks()`; submits only on `accept`.
- `tests/test-server-ipc.cpp`: extends the managed initial + Tool-continuation test to exercise correlated validation decisions and assert exactly one prepare and validate event per stage.
- Native commits: `3b5894055b0407dd769085d7a0f24063d698a06e`, `9324952a03850078eb8d1b6b8af05b25d39fe6a3`, `9751ea75004de8b9da26a8ea82b21439776a69c9`, `3ddfee6429a9da4d0ef1246ab8e7a5336d9c1be8`, `f375c80b23b7507573a21a6844a95f4e64f5bd61`, `d238be87cf670c5c0f2af52b9b588d551e16bb82`, `de28962ea73aa3f12674f103a2617168745dd820`.
- Native follow-up compiler-fix commits: `ac78fcee61a3eb13596199c14c9d9fc8c73622ec` (use common_json in the private callback signature) and `7fab1a9d51356064acc0152aab967b2a723eef30` (move stage identity declarations to the enclosing loop scope).

Application repository `napolonia/betterVRAMd`, branch `vmm-sleep-wake`:
- `vramd/worker/ipc.py`: validates nonnegative `model_position_count` and permits `output_token_limit == -1` as the sole unbounded sentinel.
- `tests/test_context_ipc_transport.py`: exercises a validation event with the unbounded output-token sentinel.
- App commits: `c73147894d181bf1fd6cf2546ccaf713b32428af`, `1b8368f3c36a0e0ab63424deb76a761d6701df40`.
- App Group D verification commits: `c73147894d181bf1fd6cf2546ccaf713b32428af`, `1b8368f3c36a0e0ab63424deb76a761d6701df40`.

**Focused user-run verification (2026-12-22):**

Native:
```bash
cmake --build build-cuda --target test-server-ipc -j2 &&
ctest --test-dir build-cuda -R '^test-server-ipc$' --output-on-failure
```
Result: build succeeded; **1/1 test passed**.

Application:
```bash
.venv/bin/python -m pytest -q tests/test_context_ipc_transport.py
```
Result: **6 passed**.

Group D is closed. The user reviewed the implementation and reported both focused checks passing.

### E. Integrate the Worker-owned Context handler

- [x] Inject the reviewed temporary pass-through handler into the existing Worker-owned Context executor without moving work onto the IPC reader.
- [x] For `context_prepare`, return the candidate unchanged with its provenance and correlation intact.
- [x] For `context_validate`, return `accept` with the full correlation tuple.
- [x] Preserve typed failure behavior if the handler raises, is unavailable, or cannot submit its reply.
- [x] Ensure a reply is claimed/sent at most once, including races with cancellation and Worker shutdown.
- [x] Ensure no arbitrary timeout, blocking queue operation, or new polling loop is introduced.
- [x] Do not add DB persistence, tokenization, compaction, summary inference, or Context policy.

**Checkpoint E:** The new native gate has a minimal Worker-owned responder that preserves current candidate content and allows existing inference behavior to continue unchanged.

### F. Implement full-route revision and Tool-stage lifecycle

- [x] Rebuild revised candidates through the complete route parse/template/media/tokenization path; never mutate or reuse the rejected processed task.
- [x] Advance candidate revision monotonically and reject stale/duplicate replies from earlier revisions.
- [x] Ensure a revised candidate remains in the same stage and a Tool-result continuation starts a new stage sequence.
- [x] Ensure Tool-result continuation reuses the pinned canonical source snapshot and adds active-turn Tool messages in their original order.
- [x] Preserve current user content, instructions, multimodal parts, and complete active-turn Tool exchanges through the no-op handler.
- [x] Ensure final completion, route error, typed Context failure, cancellation, peer disconnect and Worker teardown release stage and logical-turn state.
- [x] Confirm no Context event leaks to public turn events, API SSE or Toolbox execution.

**Checkpoint F:** Stage progression, revision, Tool continuation and all terminal cleanup paths preserve the established logical-turn and source-identity contracts.

### G. Focused regression coverage

- [x] Native test: initial managed stage emits `context_prepare` with the exact correlation and pinned source identity. The route-revision test now asserts the conversation ID, full source manifest, original candidate/provenance, instructions, request config and dependency envelope.
- [x] Native IPC test emits `context_validate` and waits for the decision; source review confirms the real route invokes it after prompt/template/media/tokenization and task construction, immediately before task submission.
- [x] Dispatcher regression tests cover `revise`/`fail`; source review confirms the real route returns before `rd.post_tasks()` for both. No direct task-queue spy is available in the model-free IPC fixture.
- [x] Native IPC test verifies typed `fail` terminates and releases pinned source; source review confirms the real route returns before `rd.post_tasks()`. No direct task-queue spy is available in the model-free IPC fixture.
- [x] Native IPC test verifies route re-entry with revised structured messages and one revision advance; source review confirms the same full chat route is re-entered, rebuilding template/media/tokenization/task state. The model-free fixture cannot inspect the real processed media/task objects directly.
- [x] Native test: stale, duplicate, wrong-stage, wrong-sequence, wrong-revision and wrong-gate replies are rejected.
- [x] Native test: Tool-result continuation gets a new stage sequence and retains the same canonical source snapshot while active-turn messages evolve.
- [x] Native test: cancellation, peer disconnect and teardown release Context waits and pinned state. Existing low-level wait tests cover cancellation/disconnect; new managed-turn tests assert cancellation and Worker shutdown release the pinned source and do not enter the route.
- [x] Python test: pass-through handler preserves messages/provenance and returns correlated `accept`.
- [x] Python test: executor remains off the IPC reader and public `on_turn_event` behavior is unchanged.
- [x] Python test: handler failure and shutdown/cancellation races cannot double-reply or strand a native wait.
- [x] Existing IPC regressions cover legacy non-persistent turns and ordinary chat-completion dispatch; source review confirms only persistent managed `model_turn` requests receive the private Context control object. No dedicated real HTTP-server integration test was added.
- [x] Regression test: public model-visible payload and Tool-call/result behavior are unchanged under the pass-through handler.
- [x] Reviewed native IPC tests, Python executor/transport tests and the native route boundary against the Group A-H acceptance criteria. Known limitation: the model-free IPC fixture does not directly spy on `rd.post_tasks()` or real media/task objects; those exact boundaries were verified by source inspection rather than a new production test seam.

**Checkpoint G:** Native stage/gate and Worker responder behavior are covered by focused tests. Test/build execution remains under the user's control.

### H. Final review and completion

- [x] Reviewed the complete implementation against P8.3.1-P8.3.3, P8.4.1, P8.4.2 and this task list.
- [x] Source review and native IPC tests verify every initial and Tool-resumed managed stage enters prepare once at revision zero and validates each candidate revision once.
- [x] Native dispatcher tests and source review verify `revise` never posts the rejected task and rebuilds through the complete route from structured messages.
- [x] Reviewed legacy model-turn bypass, ordinary HTTP route isolation, private Context-event routing, existing Tool execution/continuation, cancellation and Worker/Scheduler lifecycle boundaries.
- [x] Recorded implementation files/functions, native/application commits, user-run focused verification and unresolved follow-ups in this checkpoint.
- [x] Updated `docs/worker-ipc.md` after native implementation and user-run native/Python focused verification; the document describes implemented behavior and preserves the explicit no-policy boundary.
- [x] User-run focused native and Python verification passed; P8.4.3 is complete.

**Checkpoint H:** P8.4.3 is complete and its cross-session handoff records the next separately bounded Context Management policy slice.

## 4. Explicit non-goals

Do not implement any of the following in P8.4.3:

- [ ] Token counting policy, usable-budget/headroom calculations or context budgeting decisions.
- [ ] History compaction, truncation, summarization or summary reuse.
- [ ] Context database schema, persistence adapter or summary storage.
- [ ] Same-Worker summary inference or Tool-free summary request routing.
- [ ] Tool-result summarization or changes to Toolbox/Tool execution.
- [ ] Canonical conversation-history mutation or new conversation/message identity.
- [ ] New public HTTP/SSE events or changes to the public turn-event contract.
- [ ] Changes to Scheduler/Manager ownership, Worker selection, queueing or automatic sleep/wake.
- [ ] Changes to model loading, calibration, admission or GPU/resource policy.
- [ ] General IPC refactoring or unrelated test-suite cleanup.

These belong to later bounded slices or separate maintenance work.

## 5. Acceptance criteria

P8.4.3 is complete only when:

1. Every managed initial and Tool-resumed native inference stage emits a correlated `context_prepare` before route invocation.
2. Every managed candidate emits a correlated `context_validate` after authoritative template/media processing and before `rd.post_tasks()`.
3. Native waits use the existing Context pending-operation transport and preserve cancellation identity; no arbitrary timeout is introduced.
4. The Worker-owned executor responds through the reviewed no-policy compatibility handler without blocking the IPC reader.
5. `accept`, `revise`, and `fail` follow the P8.3.3 typed control contract.
6. A revised candidate is fully reprocessed and the rejected candidate is never submitted.
7. Tool continuations retain the pinned P8.4.2 source snapshot while active-turn messages evolve separately.
8. Context events remain private and do not alter public turn events, API SSE, Tool execution or ordinary HTTP routes.
9. Legacy/non-managed paths preserve their existing behavior.
10. Focused native and Python regression tests pass under user-run verification.
11. No Context budgeting policy, compaction, summaries or canonical history mutation is activated.

## 6. Separate follow-up: test-suite reconciliation

Test-suite reconciliation was intentionally kept separate from P8.4.3 implementation. It was completed and user-verified on 2026-12-21 (see the full-suite regression reconciliation and final verification records below). The following items preserve the original reconciliation procedure as historical context, not as pending work:

Original reconciliation procedure:

1. Start from the exact current user-reported test output and current branch HEAD; do not assume historical failures are still present.
2. Classify each failure as:
   - stale test expectation after an intentional architecture/UI/API change;
   - test not updated after a valid application-side fix;
   - genuine application regression;
   - fixture/mock drift or test isolation problem;
   - environment/build/setup failure.
3. Trace each failure to the current implementation and the relevant architecture/task decision before editing.
4. Fix production behavior when the application is wrong; update tests only when the expected behavior has legitimately changed.
5. Preserve regression coverage. Do not delete, broadly skip, weaken assertions, or change expected behavior merely to obtain a green suite.
6. Keep repairs grouped and targeted; record the exact test, diagnosis, changed files, commit and user-run result for each group.
7. Run tests only when the user runs them and reports results.

This reconciliation is the immediate next work item after the slice document is committed. It is not authorization to begin P8.4.3 implementation.

## 7. Implementation discipline

- Keep changes narrow and grouped by the task list above.
- Do not refactor unrelated native route, IPC, Worker, Scheduler, Manager or API behavior.
- Do not assume a current code path is correct without tracing it against the current branch.
- Use GitHub repository tools to inspect and edit source/document files. Do not use Desktop Commander or remote desktop access.
- Do not run local commands, tests, builds, model loads, inference, benchmarks, GPU queries or hardware checks. The user performs all execution and reports the results.
- Tests may be authored or updated as part of implementation. Record exact commands for the user to run; never claim an unrun test passed.
- Keep commits scoped to the task group and repository. Record each commit SHA and purpose.
- After each task group, report changed files/functions, completed checklist items, unresolved decisions and the next bounded task group.
- Update this document as decisions are made; do not silently expand the slice.
- If source inspection reveals a dependency outside this boundary, record it as a follow-up instead of implementing it here.

## 8. Cross-session handoff and collaboration

This slice may span multiple ChatGPT sessions. This section and the task groups above are the durable handoff; update them as implementation progresses so a new session can continue without relying on chat history.

### Repository and implementation workflow

- Application repository: `napolonia/betterVRAMd`, branch `vmm-sleep-wake`.
- Native repository: `napolonia/llama.cpp`, branch `bettervramd-vmm`.
- Use GitHub repository tools for source inspection, edits and commits. Do **not** use Desktop Commander or remote desktop access.
- Do not run local commands, tests, builds, model loads, inference, benchmarks, GPU queries or hardware checks. The user will perform all execution.
- The user prefers bounded implementation slices and targeted checkpoints. Do not expand a task group into unrelated cleanup.
- Preserve the architecture boundaries: canonical history belongs to `ConversationDatabase`; Scheduler owns automatic sleep/wake; Worker owns the backend, Tool wait and Context executor; Toolbox executes Tools separately; native llama.cpp owns prompt processing/tokenization and hard prompt limits.
- Do not connect Context policy, persistence, compaction or summaries in P8.4.3.

### Required handoff update at each session boundary

Before ending a session, update this document with:

1. The last completed task group/checkpoint and any partially completed items.
2. Exact files/functions changed and relevant commit SHAs in each repository.
3. Decisions confirmed, unresolved questions and discovered follow-up dependencies.
4. Focused test/build commands for the user to run, plus results only after the user reports them. Never imply unrun tests passed.
5. The single next task group and its first concrete inspection or implementation action.
6. The separate test-suite reconciliation status, without mixing its changes into P8.4.3.

A new ChatGPT session must:

1. Read this slice document first.
2. Inspect the current GitHub branch heads and source state; do not trust recorded SHAs as proof that no later changes exist.
3. Re-read the relevant P8.3.1-P8.3.3 decisions, P8.4.1 and P8.4.2 records, Context Architecture Sections 20-21, and `docs/worker-ipc.md`.
4. Resume from the last recorded checkpoint without restarting completed groups.
5. Use GitHub tools only for implementation and leave all test/build execution to the user.

## 9. Current implementation handoff (updated 2026-12-22)

**Completed and user-verified:**
- Task Groups A-D are complete. Group C provenance sidecar and native preparation-stage behavior are verified.
- Group D post-processing validation gate is verified: native build + CTest `test-server-ipc` passed 1/1; `tests/test_context_ipc_transport.py` passed 6/6.
- Group E Worker-owned selectable pass-through responder is reviewed, explicitly accepted by the user, and closed. Focused Python verification: **29 passed in 0.23s**.

**Current Group F implementation and verification:**
- Native repository: `napolonia/llama.cpp`, branch `bettervramd-vmm`, current HEAD `af835ba32539bba6f90ec88e6a000951c9509983`.
- Application repository: `napolonia/betterVRAMd`, branch `vmm-sleep-wake`, current HEAD `c6b03a179aa276fd68939a0cb6a5555aa344d819`.
- A validation `revise` decision now returns control to the native dispatcher without posting a task or encoding revision as an HTTP error. The dispatcher validates the replacement candidate, advances its revision, and invokes the same chat route again with the replacement structured messages.
- Revisions retain the same stage ID and sequence; each Tool-result continuation still creates the next stage sequence and starts at revision zero.
- Candidate revisions preserve the current user message, request instructions and active-turn additions exactly, and preserve the relative order/source identity of all retained messages. Older canonical history may be omitted.
- Native regression tests now cover full-route re-entry, stale reply rejection, Tool-stage revision with ordered Tool additions, typed failure cleanup, and rejection of altered current-user content.
- Focused native verification was run by the user on 2026-12-22. The build succeeded and `test-server-ipc` passed 1/1.
- The first test run exposed a fixture-only source-position mismatch: the test prepended an older canonical history row but left the current-user row at position 0 while its candidate provenance correctly identified position 1. The source manifest fixture now shifts the current-user row to position 1. The production validator was correct and was not changed for this issue.
- The test retains a useful failure diagnostic that reports which lifecycle exchanges occurred, route-call count, and observed Context events.
- Native follow-up commits: `70fcc84d2c005e02250ca9729285570a79208bff` (Tool-stage revision test uses the prepared candidate rather than expecting messages in `context_validate`), `9571b714de2cf26611a6cc95f2ed58706c7d2704` (lifecycle diagnostics), `8edbe4d5d7d6637a7ccd2b3bf7e6f875e3d06b26` (collect diagnostic events), and `af835ba32539bba6f90ec88e6a000951c9509983` (align canonical source positions in the revision fixture).

**Focused user-run verification (2026-12-22):**

```bash
cmake --build build-cuda --target test-server-ipc -j2 &&
ctest --test-dir build-cuda -R '^test-server-ipc

## 10. Separate test-suite reconciliation checkpoint (2026-12-21)

This work is separate from P8.4.3 implementation. P8.4.3 remains planned and no native Context stage/gate source changes have been made.

### Baseline reported by user

User ran `.venv/bin/python -m pytest -q` on 2026-12-21:

- 2,537 passed
- 46 failed
- 249.57 seconds

Failures were grouped into:
- 25 conversation API failures (mostly HTTP 400, plus two generation-metadata expectation mismatches)
- 1 streaming retry HTTP 500
- 2 Manager thinking-capability lifecycle failures
- 9 plugin approval/invocation failures
- 3 plugin continuation/tool delivery usage or fixture failures
- 1 Web Search package version expectation
- 1 Manager retry call expectation
- 4 Worker stop lifecycle fixture failures

### Diagnoses and changes made; user verification pending

| Failure cluster | Diagnosis | Changes |
|---|---|---|
| Conversation turn submissions returning 400 | API persisted `reasoning_budget_tokens=None`; DB correctly rejects a null optional integer. The same shared path affected text, image, Library, and retry/idempotency cases. | Omit the optional generation option when unset. Commit `b65e632e`. |
| Two assistant metadata equality failures | API emitted `reasoning_tokens: null` when no measurement existed; optional metadata should remain absent. | Include the metadata key only when a valid count exists. Commit `b65e632e`. |
| Manager unsupported-thinking tests | Manager checked reasoning-channel availability but not per-request thinking-toggle capability. A template can expose a reasoning channel without supporting the toggle. | Require both `supports_reasoning_channel` and `supports_thinking_toggle` for explicit per-request thinking mode, for cached and freshly discovered capabilities. Commit `dc6c58cf`. |
| Plugin approval/invocation tests | Unit fixtures constructed `BetterVRAMdAPI` via `object.__new__` but omitted installed-manifest resolution state. The production API resolves declared actions through the installed registry. | Inject an explicit in-memory manifest resolver in these focused event/approval fixtures. Commits `9bc2c5d0`, `a93202a1`. |
| Tool-loop and resumed-continuation usage expectations | Usage totals now include the optional `reasoning_tokens` field, represented as `None` when unavailable. The older expected dictionaries listed only prompt/completion counts. | Update expected usage shape without weakening value assertions. Commits `5341e45b`, `6b5f1bd2`. |
| Tool retry delivery fixture | The retry request fixture predates the `native_model_turn` field now forwarded by Manager retry. | Add `native_model_turn=False` to the fixture. Commit `32753919`. |
| Manager retry call expectation | Manager retry now forwards the native logical-turn ownership flag. | Assert `native_model_turn=False` for the legacy request fixture. Commit `bface1276`. |
| Worker stop lifecycle fixtures | These tests construct `WorkerProcess` with `__new__` and bypass `__init__`, so the new Context executor field was absent. Normal Worker construction initializes it. | Initialize the field in the test fixture. Commit `38d6545a`. |
| Web Search package version | The workspace manifest is now version `0.2.5`; the test still asserted the older `0.2.1`. | Align the assertion with the current package manifest. Commit `cfe38aa1`. |
| Streaming retry HTTP 500 | The test's synthetic historical request omitted `reasoning_budget_tokens`, which the current retry path reads from the request snapshot. | Add the optional field to the synthetic request fixture. Commit `40061748`. |

### Focused verification requested from user

The assistant has not run any tests. After the above changes, user should run:

```bash
.venv/bin/python -m pytest -q \
  tests/test_conversation_api.py \
  tests/test_manager_module_lifecycle.py \
  tests/test_plugin_approval_resolution.py \
  tests/test_plugin_invocation_events.py \
  tests/test_plugin_chat_continuations.py \
  tests/test_plugin_chat_tool_delivery.py \
  tests/test_plugin_chat_tool_loop.py \
  tests/test_plugin_package_builder.py \
  tests/test_request_phases.py \
  tests/test_sleep_wake_lifecycle.py
```

Record the exact result here before proceeding. If any failures remain, inspect the new traceback/assertion against current source; do not assume the initial diagnosis was complete. Only after these focused results are reviewed should the user decide whether to rerun the full suite.

### Current checkpoint

- Production fixes committed: `b65e632e`, `dc6c58cf`, `a427e887` (unknown cached thinking capability now refreshes before rejection).
- Test-fixture/expectation updates committed: `9bc2c5d0`, `a93202a1`, `32753919`, `5341e45b`, `6b5f1bd2`, `bface1276`, `38d6545a`, `cfe38aa1`, `40061748`.
- Focused verification: pending user run.
- P8.4.3 implementation: not started.
- Next action: user runs the focused command above and reports the result; then reconcile any remaining failures individually.


### User caution and behavior-preservation review (2026-12-21)

User explicitly warned that this failure batch may overlap recent, not-yet-retested fixes to:
- Edit-message / edit-and-resubmit generation-option persistence.
- Chat Thinking checkbox ON/OFF behavior.

Do not treat these as unrelated stale tests, and do not request the focused batch or full suite until the following review is complete.

#### Edit-message behavior to preserve

- Database generation-options serializer intentionally accepts and validates `reasoning_budget_tokens` as a non-negative integer; it must not be weakened to accept arbitrary null/invalid values.
- Commits `0f79280` and `740b437` added/persisted this field. User previously ran the focused persistence checks successfully (2 passed).
- WebUI edit and branch-resubmit paths construct generation options containing `reasoning_budget_tokens`; they include the explicit `thinking` boolean when the selected model advertises reasoning support.
- Edit/resubmit must preserve selected model and generation settings; an explicit `thinking: false` is meaningful and must not be dropped.
- The new conversation-turn route currently builds the persistence dictionary with `reasoning_budget_tokens` even when the API default is `None`. Commit `b65e632e` changed this route to omit the key when unset. This is a proposed consistency fix at the route boundary, not a change to the strict database serializer or edit endpoint. It remains unverified and must be reviewed against the current intended API contract before being treated as final.

#### Thinking ON/OFF behavior to preserve

- Native Worker model-turn generation must forward explicit `true` and `false` as `generation.chat_template_kwargs.enable_thinking`; do not add `reasoning_effort` or replace this with a top-level `thinking` field.
- The llama.cpp chat-completion backend uses the same `chat_template_kwargs.enable_thinking` mapping.
- When OFF, hidden reasoning text must not be exposed in the assistant result/events, but reasoning token counts remain available for accounting.
- Relevant existing regression coverage is in `tests/test_manager_parallel_inference.py` and `tests/test_llama_cpp_chat.py`; prior commits include `0c02a3a` and `09ab523`, and the established template-only switch tests were updated in `990f570f5968a172db567ce63b4af9f262ce7326`.
- Manager capability validation added in this reconciliation checks both `supports_reasoning_channel` and `supports_thinking_toggle`. The two failing Manager lifecycle tests explicitly expect unsupported toggles to be rejected before generation (and to sleep a newly awakened healthy Worker). These are intentional behavior tests, not stale lifecycle expectations.
- **Review finding:** current WebUI `updateThinkingControl()` enables the checkbox based on `supports_reasoning_channel` alone, while Manager now also requires `supports_thinking_toggle`. Edit/branch generation-option construction and ordinary chat submission also key off reasoning-channel support. This capability-gate mismatch must be resolved deliberately so the UI never offers a toggle that the Manager will reject, while preserving explicit OFF as `false` for supported models.

#### Hold point

- Do not ask the user to run the previously proposed combined focused command yet.
- Do not label the two Manager failures stale.
- Review the UI capability predicate and all three submission paths (ordinary Chat, in-place edit, branch edit/regenerate) together with the native true/false forwarding tests.
- Review the edit generation-options serializer and the new-turn persistence route together; keep strict DB validation.
- Revisit the plugin test fixture changes separately. In particular, the injected manifest resolver in the two plugin fixture commits is a test seam and must not mask installed-registry behavior that those tests intend to cover.
- After these reviews, update this checkpoint with the final code/test changes and only then request a targeted user-run batch.

### Behavior-preservation review completed (2026-12-21)

The hold point above is now cleared for a **targeted user-run verification only**. No tests, builds, model loads, or inference runs were performed by the assistant.

#### Thinking capability contract and UI alignment

- Reviewed the native llama.cpp capability implementation in `common/chat.cpp`:
  - `supports_reasoning_channel` is determined by whether the template accepts `enable_thinking=true`.
  - `supports_thinking_toggle` is true only when reasoning-channel support exists **and** rendering with `enable_thinking=true` differs from rendering with `false`.
  - Therefore the Manager's requirement for both flags is intentional and correctly reflects the native capability contract.
- Python `LlamaCppBackend.get_chat_capabilities()` reads and validates both flags as strict booleans. It does not conflate channel support with actual toggle support.
- Added `supportsPerRequestThinking()` in the WebUI and applied it consistently to:
  - Thinking checkbox visibility/enabled state.
  - Ordinary Chat submission.
  - In-place edit-and-resubmit.
  - Branch edit/resubmit.
- The checkbox is hidden when per-request switching is unsupported. For supported templates, the selected per-model preference is still sent as an explicit boolean, including `false`.
- Regenerate already submits the checkbox value only when the control is enabled, so explicit OFF remains `false` and unsupported models omit the field.
- Added static WebUI regression coverage for the capability predicate and all submission paths.
- Native Worker and llama.cpp backend forwarding were inspected and left unchanged:
  - Explicit true/false still maps to `chat_template_kwargs.enable_thinking`.
  - No `reasoning_effort` substitution or top-level `thinking` replacement was introduced.
  - Existing Manager result finalization continues to suppress hidden reasoning text when OFF while retaining reasoning-token accounting.
- Manager's two lifecycle tests are intentional:
  - A cached explicit false capability rejects before model preparation.
  - Unknown cached capabilities are refreshed after preparation; a newly discovered unsupported toggle rejects generation and sleeps the healthy Worker.
  - The temporary earlier behavior that rejected unknown cached capabilities was reverted by `a427e887`; the final implementation is correct.

Commits:
- `170841fa`: align WebUI Thinking controls and payload gates with the native toggle capability.
- `524214f2`, `d5e23e9c`, `001ecc00`: add and refine static regression coverage for ordinary Chat, edit, branch, regenerate, and explicit OFF behavior.

#### Edit-message and generation-option persistence

- Rechecked the strict `ConversationDatabase._serialize_generation_options()` contract. It still accepts `reasoning_budget_tokens` only as a non-negative integer and rejects null, booleans, and invalid values. No serializer relaxation was made.
- The edit endpoint continues to persist the generation-options object supplied by the WebUI. The current edit and branch builders supply only supported fields, include the numeric reasoning budget, and include the Thinking boolean only when the selected template supports the toggle.
- Reviewed `b65e632e`: the ordinary `/v1/conversations/{id}/turns` route now omits `reasoning_budget_tokens` from the persisted options when its value is `None`. This is correct optional-field handling at the API boundary, not a weakening of database validation and not a change to edit persistence.
- The same commit omits `reasoning_tokens` from assistant generation metadata when no measurement is available, matching the existing optional metadata contract.
- The synthetic streaming-retry request fixture now includes `reasoning_budget_tokens=None`, because the retry path reads that optional request attribute.

#### Plugin and fixture reconciliation

- The manifest-resolver injections in `9bc2c5d0` and `a93202a1` are appropriate test seams: those tests construct `BetterVRAMdAPI` with `object.__new__` and explicitly test durable event/approval behavior using an in-memory manifest. They do not claim to test installed-registry discovery. Their manifests have no config schema, so the path under test does not need `plugin_config_store`.
- The plugin-declared failure path previously persisted and returned the plugin's untrusted error message. It now preserves the bounded error code but uses a generic message in the returned Tool result and durable event. This addresses the existing safety regression without changing successful Tool execution.
  - Commit `26b2e2cb`.
- Other fixture/expectation changes were checked against current contracts:
  - `native_model_turn=False` on synthetic legacy retry requests.
  - `reasoning_tokens=None` in Tool-loop usage totals when the model supplies no measurement; the usage accumulator deliberately includes all three counters as nullable values.
  - `_context_event_executor=None` for manually constructed Worker fixtures that bypass `__init__`.
  - Web Search package version assertion updated to the actual manifest version `0.2.5`.
- No lifecycle boundary, Tool execution path, native Worker true/false behavior, or P8 Context implementation was changed as part of this review.

#### Targeted verification for the user

Please run these commands locally. The assistant has not executed them.

Python regression batch:

```bash
.venv/bin/python -m pytest -q \
  tests/test_conversation_api.py \
  tests/test_manager_module_lifecycle.py \
  tests/test_manager_parallel_inference.py \
  tests/test_llama_cpp_chat.py \
  tests/test_plugin_approval_resolution.py \
  tests/test_plugin_invocation_events.py \
  tests/test_plugin_chat_continuations.py \
  tests/test_plugin_chat_tool_delivery.py \
  tests/test_plugin_chat_tool_loop.py \
  tests/test_plugin_package_builder.py \
  tests/test_request_phases.py \
  tests/test_sleep_wake_lifecycle.py
```

WebUI regression:

```bash
node --test tests/test_webui_chat_interactions.js
```

Report both exact results before any full-suite rerun. If anything fails, reconcile that failure against the current source rather than reverting the recent edit/Thinking behavior or relabeling intentional Manager lifecycle tests as stale.

#### Current checkpoint

- Behavior-preservation review: complete.
- Targeted verification: pending user run.
- P8.4.3 native stage/gate implementation: not started.
- Next step after results: fix only confirmed remaining failures, then decide whether to rerun the full suite.

### Targeted verification checkpoint (user-run, 2026-12-21)

The user ran the requested Python regression batch and WebUI test. Results:

- Python batch: **347 passed, 6 failed** in 49.97s.
- WebUI: **70 passed, 0 failed**.

The six Python failures were traced to three distinct causes:

1. **Runtime exception detail persisted in a Tool event**
   - The previous sanitization change covered plugin-declared failure responses, but the failing test exercises a runtime exception after dispatch.
   - The runtime wrapper still persisted the exception text, leaking private runtime detail into the durable event.
   - Fixed by retaining the exception's bounded error code and storing the generic message "Tool action failed during execution." The original exception is still re-raised unchanged to preserve caller behavior.
   - Commit: 5ef48a71.

2. **Web Search package-builder test expected an obsolete download path**
   - The Web Search source manifest now contains a pinned SHA-256 for its service archive.
   - The builder downloads and computes a digest only when the source manifest omits one. The test's mocked urlopen was therefore never called, and its expectation of the mock payload digest was stale.
   - Updated the test to assert that the generated package preserves the source manifest's pinned digest. The separate test for computing a missing digest remains in place.
   - Commit: 770d671e.

3. **Three duplicate WorkerProcess test fixtures were not updated**
   - tests/test_sleep_wake_lifecycle.py contains four repeated worker fixture definitions. The earlier edit initialized _context_event_executor in only the first one.
   - Updated the remaining three fixtures to initialize it to None, matching the already-updated first fixture and the manually constructed Worker shell.
   - Commit: 833c5b9b.

No tests, builds, model loads, or inference runs were performed by the assistant. The user should now rerun only the three affected files:

```bash
.venv/bin/python -m pytest -q \\
  tests/test_plugin_invocation_events.py \\
  tests/test_plugin_package_builder.py \\
  tests/test_sleep_wake_lifecycle.py
```

If these pass, the prior 347 passing tests and the 70 WebUI tests remain valid for the exact code revision already tested, but the Python batch should still be rerun once as a whole after this small reconciliation to establish a clean combined result.

P8.4.3 native stage/gate implementation remains unstarted.

### Full-suite regression reconciliation (2026-12-21)

User ran `.venv/bin/python -m pytest -q`:
- 2,582 passed.
- 1 failed: `tests/test_dashboard_feedback.py::test_chat_composer_keeps_model_and_thinking_controls_in_toolbar_and_supports_enter_send`.

This is a stale static assertion, not a WebUI regression. The test required the old unconditional `wrap.hidden = false;` behavior. The current capability-aware implementation correctly uses `wrap.hidden = !supported;`, hiding the per-request Thinking control when the selected model's template does not support switching. The dedicated WebUI regression test already verifies this contract and passed all 70 tests.

Updated the stale assertion to require `wrap.hidden = !supported;`.

Commit: `74aef094`.

Verification pending: user should rerun the single dashboard test, then the full suite. No tests were run by the assistant. P8.4.3 native stage/gate implementation remains not started.


### Final regression and browser verification checkpoint (user-run, 2026-12-21)

The user reran the complete JavaScript and Python suites after the dashboard assertion correction and confirmed both relevant features in the browser.

Automated results:

- `node --test tests/*.js`: **155 passed, 0 failed**.
- `.venv/bin/python -m pytest -q`: **2,583 passed, 0 failed** in 262.76 seconds.
- Combined automated result: **2,738 passed, 0 failed**.

Manual browser verification:

- The user tested the WebUI in-browser and confirmed that both recently reviewed features continue to work correctly:
  - Per-request Thinking control behavior.
  - Edit-message / edit-and-resubmit behavior.

This completes the test-suite reconciliation and behavior-preservation verification checkpoint. The full automated suite is green, and the user has confirmed the relevant behavior in the actual browser.

**P8.4.3 status:** The prerequisite regression gate is cleared. P8.4.3 native stage/gate implementation is now **ready to start**. No P8.4.3 implementation is recorded as completed by this checkpoint; the next work remains Task Group A, reconfirming the exact current native and Worker source paths before any implementation changes. --output-on-failure`
  Result: build completed and **1/1 test passed**.
</verified>

**Checkpoint C:** Application provenance construction, detached Scheduler/Manager propagation, native persistent-request validation, and initial/Tool-continuation `context_prepare` behavior are implemented and have passed the focused user-run verification above. Group C is closed. Proceed to Group D only; do not begin Group E until Group D has been implemented and reviewed.

### D. Emit native validation events at the task-submission boundary

- [ ] Locate the authoritative post-template, post-text/MTMD processing point immediately before `rd.post_tasks()`.
- [ ] Build `context_validate` from native measurements, not estimates from Python.
- [ ] Include at minimum processed server token-list count, effective slot context capacity, output-token limit/reserve, modality/MTMD path, and available media/model-position accounting as distinct metrics.
- [ ] Register and wait for the matching `context_decision` through the existing native Context pending-operation mechanism.
- [ ] On `accept`, submit the already processed task exactly once.
- [ ] On `fail`, return a typed logical-turn failure without submitting a task.
- [ ] On `revise`, do not submit the rejected task; advance candidate revision exactly once and pass the replacement candidate to the full route-rebuild path.
- [ ] Ensure every initial and Tool-resumed stage reaches this same validation boundary.
- [ ] Ensure ordinary HTTP routes do not acquire this gate.

**Checkpoint D:** Every managed stage is validated after authoritative processing and before task submission; rejected candidates cannot reach the scheduler.

### E. Integrate the Worker-owned Context handler

- [ ] Inject the reviewed temporary pass-through handler into the existing Worker-owned Context executor without moving work onto the IPC reader.
- [ ] For `context_prepare`, return the candidate unchanged with its provenance and correlation intact.
- [ ] For `context_validate`, return `accept` with the full correlation tuple.
- [ ] Preserve typed failure behavior if the handler raises, is unavailable, or cannot submit its reply.
- [ ] Ensure a reply is claimed/sent at most once, including races with cancellation and Worker shutdown.
- [ ] Ensure no arbitrary timeout, blocking queue operation, or new polling loop is introduced.
- [ ] Do not add DB persistence, tokenization, compaction, summary inference, or Context policy.

**Checkpoint E:** The new native gate has a minimal Worker-owned responder that preserves current candidate content and allows existing inference behavior to continue unchanged.

### F. Implement full-route revision and Tool-stage lifecycle

- [ ] Rebuild revised candidates through the complete route parse/template/media/tokenization path; never mutate or reuse the rejected processed task.
- [ ] Advance candidate revision monotonically and reject stale/duplicate replies from earlier revisions.
- [ ] Ensure a revised candidate remains in the same stage and a Tool-result continuation starts a new stage sequence.
- [ ] Ensure Tool-result continuation reuses the pinned canonical source snapshot and adds active-turn Tool messages in their original order.
- [ ] Preserve current user content, instructions, multimodal parts, and complete active-turn Tool exchanges through the no-op handler.
- [ ] Ensure final completion, route error, typed Context failure, cancellation, peer disconnect and Worker teardown release stage and logical-turn state.
- [ ] Confirm no Context event leaks to public turn events, API SSE or Toolbox execution.

**Checkpoint F:** Stage progression, revision, Tool continuation and all terminal cleanup paths preserve the established logical-turn and source-identity contracts.

### G. Focused regression coverage

- [ ] Native test: initial managed stage emits `context_prepare` with the exact correlation and pinned source identity.
- [ ] Native test: initial stage emits `context_validate` after processing and before task submission.
- [ ] Native test: no task is submitted before an `accept` decision.
- [ ] Native test: `fail` terminates without task submission.
- [ ] Native test: `revise` rebuilds the complete route, advances revision once, and does not reuse processed task/media state.
- [ ] Native test: stale, duplicate, wrong-stage, wrong-sequence, wrong-revision and wrong-gate replies are rejected.
- [ ] Native test: Tool-result continuation gets a new stage sequence and retains the same canonical source snapshot while active-turn messages evolve.
- [ ] Native test: cancellation, peer disconnect and teardown release Context waits and pinned state.
- [ ] Python test: pass-through handler preserves messages/provenance and returns correlated `accept`.
- [ ] Python test: executor remains off the IPC reader and public `on_turn_event` behavior is unchanged.
- [ ] Python test: handler failure and shutdown/cancellation races cannot double-reply or strand a native wait.
- [ ] Regression test: legacy non-persistent `model_turn` and ordinary HTTP routes retain their existing behavior.
- [ ] Regression test: public model-visible payload and Tool-call/result behavior are unchanged under the pass-through handler.
- [ ] Review tests against every task and acceptance criterion above.

**Checkpoint G:** Native stage/gate and Worker responder behavior are covered by focused tests. Test/build execution remains under the user's control.

### H. Final review and completion

- [ ] Review the complete source diff against P8.3.1-P8.3.3, P8.4.1, P8.4.2 and this task list.
- [ ] Verify every initial and Tool-resumed managed stage passes through prepare and validate exactly once per candidate revision.
- [ ] Verify `revise` never posts the rejected candidate and always rebuilds from structured messages.
- [ ] Verify legacy routes, ordinary HTTP routes, public turn events, Tool execution and lifecycle boundaries remain unchanged.
- [ ] Record exact files/functions, commits in both repositories, user-run focused commands/results and unresolved follow-ups.
- [ ] Update `docs/worker-ipc.md` only after behavior is implemented and verified; do not mark planned behavior implemented prematurely.
- [ ] Mark this slice complete only after user-run focused native and Python verification passes.

**Checkpoint H:** P8.4.3 is complete and its cross-session handoff records the next separately bounded Context Management policy slice.

## 4. Explicit non-goals

Do not implement any of the following in P8.4.3:

- [ ] Token counting policy, usable-budget/headroom calculations or context budgeting decisions.
- [ ] History compaction, truncation, summarization or summary reuse.
- [ ] Context database schema, persistence adapter or summary storage.
- [ ] Same-Worker summary inference or Tool-free summary request routing.
- [ ] Tool-result summarization or changes to Toolbox/Tool execution.
- [ ] Canonical conversation-history mutation or new conversation/message identity.
- [ ] New public HTTP/SSE events or changes to the public turn-event contract.
- [ ] Changes to Scheduler/Manager ownership, Worker selection, queueing or automatic sleep/wake.
- [ ] Changes to model loading, calibration, admission or GPU/resource policy.
- [ ] General IPC refactoring or unrelated test-suite cleanup.

These belong to later bounded slices or separate maintenance work.

## 5. Acceptance criteria

P8.4.3 is complete only when:

1. Every managed initial and Tool-resumed native inference stage emits a correlated `context_prepare` before route invocation.
2. Every managed candidate emits a correlated `context_validate` after authoritative template/media processing and before `rd.post_tasks()`.
3. Native waits use the existing Context pending-operation transport and preserve cancellation identity; no arbitrary timeout is introduced.
4. The Worker-owned executor responds through the reviewed no-policy compatibility handler without blocking the IPC reader.
5. `accept`, `revise`, and `fail` follow the P8.3.3 typed control contract.
6. A revised candidate is fully reprocessed and the rejected candidate is never submitted.
7. Tool continuations retain the pinned P8.4.2 source snapshot while active-turn messages evolve separately.
8. Context events remain private and do not alter public turn events, API SSE, Tool execution or ordinary HTTP routes.
9. Legacy/non-managed paths preserve their existing behavior.
10. Focused native and Python regression tests pass under user-run verification.
11. No Context budgeting policy, compaction, summaries or canonical history mutation is activated.

## 6. Separate follow-up: test-suite reconciliation

Test-suite reconciliation is intentionally separate from P8.4.3 implementation and must not be hidden inside this slice.

After this document is created, reconcile the user's currently failing tests as a distinct bounded task:

1. Start from the exact current user-reported test output and current branch HEAD; do not assume historical failures are still present.
2. Classify each failure as:
   - stale test expectation after an intentional architecture/UI/API change;
   - test not updated after a valid application-side fix;
   - genuine application regression;
   - fixture/mock drift or test isolation problem;
   - environment/build/setup failure.
3. Trace each failure to the current implementation and the relevant architecture/task decision before editing.
4. Fix production behavior when the application is wrong; update tests only when the expected behavior has legitimately changed.
5. Preserve regression coverage. Do not delete, broadly skip, weaken assertions, or change expected behavior merely to obtain a green suite.
6. Keep repairs grouped and targeted; record the exact test, diagnosis, changed files, commit and user-run result for each group.
7. Run tests only when the user runs them and reports results.

This reconciliation is the immediate next work item after the slice document is committed. It is not authorization to begin P8.4.3 implementation.

## 7. Implementation discipline

- Keep changes narrow and grouped by the task list above.
- Do not refactor unrelated native route, IPC, Worker, Scheduler, Manager or API behavior.
- Do not assume a current code path is correct without tracing it against the current branch.
- Use GitHub repository tools to inspect and edit source/document files. Do not use Desktop Commander or remote desktop access.
- Do not run local commands, tests, builds, model loads, inference, benchmarks, GPU queries or hardware checks. The user performs all execution and reports the results.
- Tests may be authored or updated as part of implementation. Record exact commands for the user to run; never claim an unrun test passed.
- Keep commits scoped to the task group and repository. Record each commit SHA and purpose.
- After each task group, report changed files/functions, completed checklist items, unresolved decisions and the next bounded task group.
- Update this document as decisions are made; do not silently expand the slice.
- If source inspection reveals a dependency outside this boundary, record it as a follow-up instead of implementing it here.

## 8. Cross-session handoff and collaboration

This slice may span multiple ChatGPT sessions. This section and the task groups above are the durable handoff; update them as implementation progresses so a new session can continue without relying on chat history.

### Repository and implementation workflow

- Application repository: `napolonia/betterVRAMd`, branch `vmm-sleep-wake`.
- Native repository: `napolonia/llama.cpp`, branch `bettervramd-vmm`.
- Use GitHub repository tools for source inspection, edits and commits. Do **not** use Desktop Commander or remote desktop access.
- Do not run local commands, tests, builds, model loads, inference, benchmarks, GPU queries or hardware checks. The user will perform all execution.
- The user prefers bounded implementation slices and targeted checkpoints. Do not expand a task group into unrelated cleanup.
- Preserve the architecture boundaries: canonical history belongs to `ConversationDatabase`; Scheduler owns automatic sleep/wake; Worker owns the backend, Tool wait and Context executor; Toolbox executes Tools separately; native llama.cpp owns prompt processing/tokenization and hard prompt limits.
- Do not connect Context policy, persistence, compaction or summaries in P8.4.3.

### Required handoff update at each session boundary

Before ending a session, update this document with:

1. The last completed task group/checkpoint and any partially completed items.
2. Exact files/functions changed and relevant commit SHAs in each repository.
3. Decisions confirmed, unresolved questions and discovered follow-up dependencies.
4. Focused test/build commands for the user to run, plus results only after the user reports them. Never imply unrun tests passed.
5. The single next task group and its first concrete inspection or implementation action.
6. The separate test-suite reconciliation status, without mixing its changes into P8.4.3.

A new ChatGPT session must:

1. Read this slice document first.
2. Inspect the current GitHub branch heads and source state; do not trust recorded SHAs as proof that no later changes exist.
3. Re-read the relevant P8.3.1-P8.3.3 decisions, P8.4.1 and P8.4.2 records, Context Architecture Sections 20-21, and `docs/worker-ipc.md`.
4. Resume from the last recorded checkpoint without restarting completed groups.
5. Use GitHub tools only for implementation and leave all test/build execution to the user.

## 9. Initial handoff

**Completed before implementation:** P8.4.1 transport and P8.4.2 source handoff are recorded as complete. The user most recently reported the native command:

```bash
cmake --build build-cuda --target test-server-ipc -j2 &&
ctest --test-dir build-cuda -R '^test-server-ipc$' --output-on-failure
```

Result: native target compiled/linked; CTest `test-server-ipc` passed 1/1 (3.15 seconds test time, 3.17 seconds total). This is focused native IPC verification, not a full native suite or inference validation.

**P8.4.3 implementation status:** Not started. No P8.4.3 source files changed.

**Immediate next action:** Reconcile the user's current test failures as a separate task, using fresh failure output and current source. No current P8.4.3 implementation should begin until that reconciliation step is complete or the user explicitly reprioritizes it.

**Known unresolved decision before P8.4.3 implementation:** Confirm the temporary no-policy pass-through handler contract in Task Group B. Proposed behavior is unchanged candidate/provenance on prepare and `accept` on validate. The P8.4.1 executor currently fails explicitly when no handler is configured; do not assume that should remain the runtime behavior once the route gate is connected.


## 10. Separate test-suite reconciliation checkpoint (2026-12-21)

This work is separate from P8.4.3 implementation. P8.4.3 remains planned and no native Context stage/gate source changes have been made.

### Baseline reported by user

User ran `.venv/bin/python -m pytest -q` on 2026-12-21:

- 2,537 passed
- 46 failed
- 249.57 seconds

Failures were grouped into:
- 25 conversation API failures (mostly HTTP 400, plus two generation-metadata expectation mismatches)
- 1 streaming retry HTTP 500
- 2 Manager thinking-capability lifecycle failures
- 9 plugin approval/invocation failures
- 3 plugin continuation/tool delivery usage or fixture failures
- 1 Web Search package version expectation
- 1 Manager retry call expectation
- 4 Worker stop lifecycle fixture failures

### Diagnoses and changes made; user verification pending

| Failure cluster | Diagnosis | Changes |
|---|---|---|
| Conversation turn submissions returning 400 | API persisted `reasoning_budget_tokens=None`; DB correctly rejects a null optional integer. The same shared path affected text, image, Library, and retry/idempotency cases. | Omit the optional generation option when unset. Commit `b65e632e`. |
| Two assistant metadata equality failures | API emitted `reasoning_tokens: null` when no measurement existed; optional metadata should remain absent. | Include the metadata key only when a valid count exists. Commit `b65e632e`. |
| Manager unsupported-thinking tests | Manager checked reasoning-channel availability but not per-request thinking-toggle capability. A template can expose a reasoning channel without supporting the toggle. | Require both `supports_reasoning_channel` and `supports_thinking_toggle` for explicit per-request thinking mode, for cached and freshly discovered capabilities. Commit `dc6c58cf`. |
| Plugin approval/invocation tests | Unit fixtures constructed `BetterVRAMdAPI` via `object.__new__` but omitted installed-manifest resolution state. The production API resolves declared actions through the installed registry. | Inject an explicit in-memory manifest resolver in these focused event/approval fixtures. Commits `9bc2c5d0`, `a93202a1`. |
| Tool-loop and resumed-continuation usage expectations | Usage totals now include the optional `reasoning_tokens` field, represented as `None` when unavailable. The older expected dictionaries listed only prompt/completion counts. | Update expected usage shape without weakening value assertions. Commits `5341e45b`, `6b5f1bd2`. |
| Tool retry delivery fixture | The retry request fixture predates the `native_model_turn` field now forwarded by Manager retry. | Add `native_model_turn=False` to the fixture. Commit `32753919`. |
| Manager retry call expectation | Manager retry now forwards the native logical-turn ownership flag. | Assert `native_model_turn=False` for the legacy request fixture. Commit `bface1276`. |
| Worker stop lifecycle fixtures | These tests construct `WorkerProcess` with `__new__` and bypass `__init__`, so the new Context executor field was absent. Normal Worker construction initializes it. | Initialize the field in the test fixture. Commit `38d6545a`. |
| Web Search package version | The workspace manifest is now version `0.2.5`; the test still asserted the older `0.2.1`. | Align the assertion with the current package manifest. Commit `cfe38aa1`. |
| Streaming retry HTTP 500 | The test's synthetic historical request omitted `reasoning_budget_tokens`, which the current retry path reads from the request snapshot. | Add the optional field to the synthetic request fixture. Commit `40061748`. |

### Focused verification requested from user

The assistant has not run any tests. After the above changes, user should run:

```bash
.venv/bin/python -m pytest -q \
  tests/test_conversation_api.py \
  tests/test_manager_module_lifecycle.py \
  tests/test_plugin_approval_resolution.py \
  tests/test_plugin_invocation_events.py \
  tests/test_plugin_chat_continuations.py \
  tests/test_plugin_chat_tool_delivery.py \
  tests/test_plugin_chat_tool_loop.py \
  tests/test_plugin_package_builder.py \
  tests/test_request_phases.py \
  tests/test_sleep_wake_lifecycle.py
```

Record the exact result here before proceeding. If any failures remain, inspect the new traceback/assertion against current source; do not assume the initial diagnosis was complete. Only after these focused results are reviewed should the user decide whether to rerun the full suite.

### Current checkpoint

- Production fixes committed: `b65e632e`, `dc6c58cf`, `a427e887` (unknown cached thinking capability now refreshes before rejection).
- Test-fixture/expectation updates committed: `9bc2c5d0`, `a93202a1`, `32753919`, `5341e45b`, `6b5f1bd2`, `bface1276`, `38d6545a`, `cfe38aa1`, `40061748`.
- Focused verification: pending user run.
- P8.4.3 implementation: not started.
- Next action: user runs the focused command above and reports the result; then reconcile any remaining failures individually.


### User caution and behavior-preservation review (2026-12-21)

User explicitly warned that this failure batch may overlap recent, not-yet-retested fixes to:
- Edit-message / edit-and-resubmit generation-option persistence.
- Chat Thinking checkbox ON/OFF behavior.

Do not treat these as unrelated stale tests, and do not request the focused batch or full suite until the following review is complete.

#### Edit-message behavior to preserve

- Database generation-options serializer intentionally accepts and validates `reasoning_budget_tokens` as a non-negative integer; it must not be weakened to accept arbitrary null/invalid values.
- Commits `0f79280` and `740b437` added/persisted this field. User previously ran the focused persistence checks successfully (2 passed).
- WebUI edit and branch-resubmit paths construct generation options containing `reasoning_budget_tokens`; they include the explicit `thinking` boolean when the selected model advertises reasoning support.
- Edit/resubmit must preserve selected model and generation settings; an explicit `thinking: false` is meaningful and must not be dropped.
- The new conversation-turn route currently builds the persistence dictionary with `reasoning_budget_tokens` even when the API default is `None`. Commit `b65e632e` changed this route to omit the key when unset. This is a proposed consistency fix at the route boundary, not a change to the strict database serializer or edit endpoint. It remains unverified and must be reviewed against the current intended API contract before being treated as final.

#### Thinking ON/OFF behavior to preserve

- Native Worker model-turn generation must forward explicit `true` and `false` as `generation.chat_template_kwargs.enable_thinking`; do not add `reasoning_effort` or replace this with a top-level `thinking` field.
- The llama.cpp chat-completion backend uses the same `chat_template_kwargs.enable_thinking` mapping.
- When OFF, hidden reasoning text must not be exposed in the assistant result/events, but reasoning token counts remain available for accounting.
- Relevant existing regression coverage is in `tests/test_manager_parallel_inference.py` and `tests/test_llama_cpp_chat.py`; prior commits include `0c02a3a` and `09ab523`, and the established template-only switch tests were updated in `990f570f5968a172db567ce63b4af9f262ce7326`.
- Manager capability validation added in this reconciliation checks both `supports_reasoning_channel` and `supports_thinking_toggle`. The two failing Manager lifecycle tests explicitly expect unsupported toggles to be rejected before generation (and to sleep a newly awakened healthy Worker). These are intentional behavior tests, not stale lifecycle expectations.
- **Review finding:** current WebUI `updateThinkingControl()` enables the checkbox based on `supports_reasoning_channel` alone, while Manager now also requires `supports_thinking_toggle`. Edit/branch generation-option construction and ordinary chat submission also key off reasoning-channel support. This capability-gate mismatch must be resolved deliberately so the UI never offers a toggle that the Manager will reject, while preserving explicit OFF as `false` for supported models.

#### Hold point

- Do not ask the user to run the previously proposed combined focused command yet.
- Do not label the two Manager failures stale.
- Review the UI capability predicate and all three submission paths (ordinary Chat, in-place edit, branch edit/regenerate) together with the native true/false forwarding tests.
- Review the edit generation-options serializer and the new-turn persistence route together; keep strict DB validation.
- Revisit the plugin test fixture changes separately. In particular, the injected manifest resolver in the two plugin fixture commits is a test seam and must not mask installed-registry behavior that those tests intend to cover.
- After these reviews, update this checkpoint with the final code/test changes and only then request a targeted user-run batch.

### Behavior-preservation review completed (2026-12-21)

The hold point above is now cleared for a **targeted user-run verification only**. No tests, builds, model loads, or inference runs were performed by the assistant.

#### Thinking capability contract and UI alignment

- Reviewed the native llama.cpp capability implementation in `common/chat.cpp`:
  - `supports_reasoning_channel` is determined by whether the template accepts `enable_thinking=true`.
  - `supports_thinking_toggle` is true only when reasoning-channel support exists **and** rendering with `enable_thinking=true` differs from rendering with `false`.
  - Therefore the Manager's requirement for both flags is intentional and correctly reflects the native capability contract.
- Python `LlamaCppBackend.get_chat_capabilities()` reads and validates both flags as strict booleans. It does not conflate channel support with actual toggle support.
- Added `supportsPerRequestThinking()` in the WebUI and applied it consistently to:
  - Thinking checkbox visibility/enabled state.
  - Ordinary Chat submission.
  - In-place edit-and-resubmit.
  - Branch edit/resubmit.
- The checkbox is hidden when per-request switching is unsupported. For supported templates, the selected per-model preference is still sent as an explicit boolean, including `false`.
- Regenerate already submits the checkbox value only when the control is enabled, so explicit OFF remains `false` and unsupported models omit the field.
- Added static WebUI regression coverage for the capability predicate and all submission paths.
- Native Worker and llama.cpp backend forwarding were inspected and left unchanged:
  - Explicit true/false still maps to `chat_template_kwargs.enable_thinking`.
  - No `reasoning_effort` substitution or top-level `thinking` replacement was introduced.
  - Existing Manager result finalization continues to suppress hidden reasoning text when OFF while retaining reasoning-token accounting.
- Manager's two lifecycle tests are intentional:
  - A cached explicit false capability rejects before model preparation.
  - Unknown cached capabilities are refreshed after preparation; a newly discovered unsupported toggle rejects generation and sleeps the healthy Worker.
  - The temporary earlier behavior that rejected unknown cached capabilities was reverted by `a427e887`; the final implementation is correct.

Commits:
- `170841fa`: align WebUI Thinking controls and payload gates with the native toggle capability.
- `524214f2`, `d5e23e9c`, `001ecc00`: add and refine static regression coverage for ordinary Chat, edit, branch, regenerate, and explicit OFF behavior.

#### Edit-message and generation-option persistence

- Rechecked the strict `ConversationDatabase._serialize_generation_options()` contract. It still accepts `reasoning_budget_tokens` only as a non-negative integer and rejects null, booleans, and invalid values. No serializer relaxation was made.
- The edit endpoint continues to persist the generation-options object supplied by the WebUI. The current edit and branch builders supply only supported fields, include the numeric reasoning budget, and include the Thinking boolean only when the selected template supports the toggle.
- Reviewed `b65e632e`: the ordinary `/v1/conversations/{id}/turns` route now omits `reasoning_budget_tokens` from the persisted options when its value is `None`. This is correct optional-field handling at the API boundary, not a weakening of database validation and not a change to edit persistence.
- The same commit omits `reasoning_tokens` from assistant generation metadata when no measurement is available, matching the existing optional metadata contract.
- The synthetic streaming-retry request fixture now includes `reasoning_budget_tokens=None`, because the retry path reads that optional request attribute.

#### Plugin and fixture reconciliation

- The manifest-resolver injections in `9bc2c5d0` and `a93202a1` are appropriate test seams: those tests construct `BetterVRAMdAPI` with `object.__new__` and explicitly test durable event/approval behavior using an in-memory manifest. They do not claim to test installed-registry discovery. Their manifests have no config schema, so the path under test does not need `plugin_config_store`.
- The plugin-declared failure path previously persisted and returned the plugin's untrusted error message. It now preserves the bounded error code but uses a generic message in the returned Tool result and durable event. This addresses the existing safety regression without changing successful Tool execution.
  - Commit `26b2e2cb`.
- Other fixture/expectation changes were checked against current contracts:
  - `native_model_turn=False` on synthetic legacy retry requests.
  - `reasoning_tokens=None` in Tool-loop usage totals when the model supplies no measurement; the usage accumulator deliberately includes all three counters as nullable values.
  - `_context_event_executor=None` for manually constructed Worker fixtures that bypass `__init__`.
  - Web Search package version assertion updated to the actual manifest version `0.2.5`.
- No lifecycle boundary, Tool execution path, native Worker true/false behavior, or P8 Context implementation was changed as part of this review.

#### Targeted verification for the user

Please run these commands locally. The assistant has not executed them.

Python regression batch:

```bash
.venv/bin/python -m pytest -q \
  tests/test_conversation_api.py \
  tests/test_manager_module_lifecycle.py \
  tests/test_manager_parallel_inference.py \
  tests/test_llama_cpp_chat.py \
  tests/test_plugin_approval_resolution.py \
  tests/test_plugin_invocation_events.py \
  tests/test_plugin_chat_continuations.py \
  tests/test_plugin_chat_tool_delivery.py \
  tests/test_plugin_chat_tool_loop.py \
  tests/test_plugin_package_builder.py \
  tests/test_request_phases.py \
  tests/test_sleep_wake_lifecycle.py
```

WebUI regression:

```bash
node --test tests/test_webui_chat_interactions.js
```

Report both exact results before any full-suite rerun. If anything fails, reconcile that failure against the current source rather than reverting the recent edit/Thinking behavior or relabeling intentional Manager lifecycle tests as stale.

#### Current checkpoint

- Behavior-preservation review: complete.
- Targeted verification: pending user run.
- P8.4.3 native stage/gate implementation: not started.
- Next step after results: fix only confirmed remaining failures, then decide whether to rerun the full suite.

### Targeted verification checkpoint (user-run, 2026-12-21)

The user ran the requested Python regression batch and WebUI test. Results:

- Python batch: **347 passed, 6 failed** in 49.97s.
- WebUI: **70 passed, 0 failed**.

The six Python failures were traced to three distinct causes:

1. **Runtime exception detail persisted in a Tool event**
   - The previous sanitization change covered plugin-declared failure responses, but the failing test exercises a runtime exception after dispatch.
   - The runtime wrapper still persisted the exception text, leaking private runtime detail into the durable event.
   - Fixed by retaining the exception's bounded error code and storing the generic message "Tool action failed during execution." The original exception is still re-raised unchanged to preserve caller behavior.
   - Commit: 5ef48a71.

2. **Web Search package-builder test expected an obsolete download path**
   - The Web Search source manifest now contains a pinned SHA-256 for its service archive.
   - The builder downloads and computes a digest only when the source manifest omits one. The test's mocked urlopen was therefore never called, and its expectation of the mock payload digest was stale.
   - Updated the test to assert that the generated package preserves the source manifest's pinned digest. The separate test for computing a missing digest remains in place.
   - Commit: 770d671e.

3. **Three duplicate WorkerProcess test fixtures were not updated**
   - tests/test_sleep_wake_lifecycle.py contains four repeated worker fixture definitions. The earlier edit initialized _context_event_executor in only the first one.
   - Updated the remaining three fixtures to initialize it to None, matching the already-updated first fixture and the manually constructed Worker shell.
   - Commit: 833c5b9b.

No tests, builds, model loads, or inference runs were performed by the assistant. The user should now rerun only the three affected files:

```bash
.venv/bin/python -m pytest -q \\
  tests/test_plugin_invocation_events.py \\
  tests/test_plugin_package_builder.py \\
  tests/test_sleep_wake_lifecycle.py
```

If these pass, the prior 347 passing tests and the 70 WebUI tests remain valid for the exact code revision already tested, but the Python batch should still be rerun once as a whole after this small reconciliation to establish a clean combined result.

P8.4.3 native stage/gate implementation remains unstarted.

### Full-suite regression reconciliation (2026-12-21)

User ran `.venv/bin/python -m pytest -q`:
- 2,582 passed.
- 1 failed: `tests/test_dashboard_feedback.py::test_chat_composer_keeps_model_and_thinking_controls_in_toolbar_and_supports_enter_send`.

This is a stale static assertion, not a WebUI regression. The test required the old unconditional `wrap.hidden = false;` behavior. The current capability-aware implementation correctly uses `wrap.hidden = !supported;`, hiding the per-request Thinking control when the selected model's template does not support switching. The dedicated WebUI regression test already verifies this contract and passed all 70 tests.

Updated the stale assertion to require `wrap.hidden = !supported;`.

Commit: `74aef094`.

Verification pending: user should rerun the single dashboard test, then the full suite. No tests were run by the assistant. P8.4.3 native stage/gate implementation remains not started.


### Final regression and browser verification checkpoint (user-run, 2026-12-21)

The user reran the complete JavaScript and Python suites after the dashboard assertion correction and confirmed both relevant features in the browser.

Automated results:

- `node --test tests/*.js`: **155 passed, 0 failed**.
- `.venv/bin/python -m pytest -q`: **2,583 passed, 0 failed** in 262.76 seconds.
- Combined automated result: **2,738 passed, 0 failed**.

Manual browser verification:

- The user tested the WebUI in-browser and confirmed that both recently reviewed features continue to work correctly:
  - Per-request Thinking control behavior.
  - Edit-message / edit-and-resubmit behavior.

This completes the test-suite reconciliation and behavior-preservation verification checkpoint. The full automated suite is green, and the user has confirmed the relevant behavior in the actual browser.

**P8.4.3 status:** The prerequisite regression gate is cleared. P8.4.3 native stage/gate implementation is now **ready to start**. No P8.4.3 implementation is recorded as completed by this checkpoint; the next work remains Task Group A, reconfirming the exact current native and Worker source paths before any implementation changes. --output-on-failure
```

Application:
```bash
.venv/bin/python -m pytest -q tests/test_conversation_api.py -k 'queued_context_refresh'
.venv/bin/python -m pytest -q tests/test_scheduler_parallel.py -k 'opaque_context_source'
.venv/bin/python -m pytest -q tests/test_manager_parallel_inference.py -k 'dispatches_native_model_turn'
```

No tests or builds have been run by the assistant. The implementation and focused regression tests are committed; the user's execution and results are required before treating Checkpoint C as verified.

### D. Emit native validation events at the task-submission boundary

- [ ] Locate the authoritative post-template, post-text/MTMD processing point immediately before `rd.post_tasks()`.
- [ ] Build `context_validate` from native measurements, not estimates from Python.
- [ ] Include at minimum processed server token-list count, effective slot context capacity, output-token limit/reserve, modality/MTMD path, and available media/model-position accounting as distinct metrics.
- [ ] Register and wait for the matching `context_decision` through the existing native Context pending-operation mechanism.
- [ ] On `accept`, submit the already processed task exactly once.
- [ ] On `fail`, return a typed logical-turn failure without submitting a task.
- [ ] On `revise`, do not submit the rejected task; advance candidate revision exactly once and pass the replacement candidate to the full route-rebuild path.
- [ ] Ensure every initial and Tool-resumed stage reaches this same validation boundary.
- [ ] Ensure ordinary HTTP routes do not acquire this gate.

**Checkpoint D:** Every managed stage is validated after authoritative processing and before task submission; rejected candidates cannot reach the scheduler.

### E. Integrate the Worker-owned Context handler

- [ ] Inject the reviewed temporary pass-through handler into the existing Worker-owned Context executor without moving work onto the IPC reader.
- [ ] For `context_prepare`, return the candidate unchanged with its provenance and correlation intact.
- [ ] For `context_validate`, return `accept` with the full correlation tuple.
- [ ] Preserve typed failure behavior if the handler raises, is unavailable, or cannot submit its reply.
- [ ] Ensure a reply is claimed/sent at most once, including races with cancellation and Worker shutdown.
- [ ] Ensure no arbitrary timeout, blocking queue operation, or new polling loop is introduced.
- [ ] Do not add DB persistence, tokenization, compaction, summary inference, or Context policy.

**Checkpoint E:** The new native gate has a minimal Worker-owned responder that preserves current candidate content and allows existing inference behavior to continue unchanged.

### F. Implement full-route revision and Tool-stage lifecycle

- [ ] Rebuild revised candidates through the complete route parse/template/media/tokenization path; never mutate or reuse the rejected processed task.
- [ ] Advance candidate revision monotonically and reject stale/duplicate replies from earlier revisions.
- [ ] Ensure a revised candidate remains in the same stage and a Tool-result continuation starts a new stage sequence.
- [ ] Ensure Tool-result continuation reuses the pinned canonical source snapshot and adds active-turn Tool messages in their original order.
- [ ] Preserve current user content, instructions, multimodal parts, and complete active-turn Tool exchanges through the no-op handler.
- [ ] Ensure final completion, route error, typed Context failure, cancellation, peer disconnect and Worker teardown release stage and logical-turn state.
- [ ] Confirm no Context event leaks to public turn events, API SSE or Toolbox execution.

**Checkpoint F:** Stage progression, revision, Tool continuation and all terminal cleanup paths preserve the established logical-turn and source-identity contracts.

### G. Focused regression coverage

- [ ] Native test: initial managed stage emits `context_prepare` with the exact correlation and pinned source identity.
- [ ] Native test: initial stage emits `context_validate` after processing and before task submission.
- [ ] Native test: no task is submitted before an `accept` decision.
- [ ] Native test: `fail` terminates without task submission.
- [ ] Native test: `revise` rebuilds the complete route, advances revision once, and does not reuse processed task/media state.
- [ ] Native test: stale, duplicate, wrong-stage, wrong-sequence, wrong-revision and wrong-gate replies are rejected.
- [ ] Native test: Tool-result continuation gets a new stage sequence and retains the same canonical source snapshot while active-turn messages evolve.
- [ ] Native test: cancellation, peer disconnect and teardown release Context waits and pinned state.
- [ ] Python test: pass-through handler preserves messages/provenance and returns correlated `accept`.
- [ ] Python test: executor remains off the IPC reader and public `on_turn_event` behavior is unchanged.
- [ ] Python test: handler failure and shutdown/cancellation races cannot double-reply or strand a native wait.
- [ ] Regression test: legacy non-persistent `model_turn` and ordinary HTTP routes retain their existing behavior.
- [ ] Regression test: public model-visible payload and Tool-call/result behavior are unchanged under the pass-through handler.
- [ ] Review tests against every task and acceptance criterion above.

**Checkpoint G:** Native stage/gate and Worker responder behavior are covered by focused tests. Test/build execution remains under the user's control.

### H. Final review and completion

- [ ] Review the complete source diff against P8.3.1-P8.3.3, P8.4.1, P8.4.2 and this task list.
- [ ] Verify every initial and Tool-resumed managed stage passes through prepare and validate exactly once per candidate revision.
- [ ] Verify `revise` never posts the rejected candidate and always rebuilds from structured messages.
- [ ] Verify legacy routes, ordinary HTTP routes, public turn events, Tool execution and lifecycle boundaries remain unchanged.
- [ ] Record exact files/functions, commits in both repositories, user-run focused commands/results and unresolved follow-ups.
- [ ] Update `docs/worker-ipc.md` only after behavior is implemented and verified; do not mark planned behavior implemented prematurely.
- [ ] Mark this slice complete only after user-run focused native and Python verification passes.

**Checkpoint H:** P8.4.3 is complete and its cross-session handoff records the next separately bounded Context Management policy slice.

## 4. Explicit non-goals

Do not implement any of the following in P8.4.3:

- [ ] Token counting policy, usable-budget/headroom calculations or context budgeting decisions.
- [ ] History compaction, truncation, summarization or summary reuse.
- [ ] Context database schema, persistence adapter or summary storage.
- [ ] Same-Worker summary inference or Tool-free summary request routing.
- [ ] Tool-result summarization or changes to Toolbox/Tool execution.
- [ ] Canonical conversation-history mutation or new conversation/message identity.
- [ ] New public HTTP/SSE events or changes to the public turn-event contract.
- [ ] Changes to Scheduler/Manager ownership, Worker selection, queueing or automatic sleep/wake.
- [ ] Changes to model loading, calibration, admission or GPU/resource policy.
- [ ] General IPC refactoring or unrelated test-suite cleanup.

These belong to later bounded slices or separate maintenance work.

## 5. Acceptance criteria

P8.4.3 is complete only when:

1. Every managed initial and Tool-resumed native inference stage emits a correlated `context_prepare` before route invocation.
2. Every managed candidate emits a correlated `context_validate` after authoritative template/media processing and before `rd.post_tasks()`.
3. Native waits use the existing Context pending-operation transport and preserve cancellation identity; no arbitrary timeout is introduced.
4. The Worker-owned executor responds through the reviewed no-policy compatibility handler without blocking the IPC reader.
5. `accept`, `revise`, and `fail` follow the P8.3.3 typed control contract.
6. A revised candidate is fully reprocessed and the rejected candidate is never submitted.
7. Tool continuations retain the pinned P8.4.2 source snapshot while active-turn messages evolve separately.
8. Context events remain private and do not alter public turn events, API SSE, Tool execution or ordinary HTTP routes.
9. Legacy/non-managed paths preserve their existing behavior.
10. Focused native and Python regression tests pass under user-run verification.
11. No Context budgeting policy, compaction, summaries or canonical history mutation is activated.

## 6. Separate follow-up: test-suite reconciliation

Test-suite reconciliation is intentionally separate from P8.4.3 implementation and must not be hidden inside this slice.

After this document is created, reconcile the user's currently failing tests as a distinct bounded task:

1. Start from the exact current user-reported test output and current branch HEAD; do not assume historical failures are still present.
2. Classify each failure as:
   - stale test expectation after an intentional architecture/UI/API change;
   - test not updated after a valid application-side fix;
   - genuine application regression;
   - fixture/mock drift or test isolation problem;
   - environment/build/setup failure.
3. Trace each failure to the current implementation and the relevant architecture/task decision before editing.
4. Fix production behavior when the application is wrong; update tests only when the expected behavior has legitimately changed.
5. Preserve regression coverage. Do not delete, broadly skip, weaken assertions, or change expected behavior merely to obtain a green suite.
6. Keep repairs grouped and targeted; record the exact test, diagnosis, changed files, commit and user-run result for each group.
7. Run tests only when the user runs them and reports results.

This reconciliation is the immediate next work item after the slice document is committed. It is not authorization to begin P8.4.3 implementation.

## 7. Implementation discipline

- Keep changes narrow and grouped by the task list above.
- Do not refactor unrelated native route, IPC, Worker, Scheduler, Manager or API behavior.
- Do not assume a current code path is correct without tracing it against the current branch.
- Use GitHub repository tools to inspect and edit source/document files. Do not use Desktop Commander or remote desktop access.
- Do not run local commands, tests, builds, model loads, inference, benchmarks, GPU queries or hardware checks. The user performs all execution and reports the results.
- Tests may be authored or updated as part of implementation. Record exact commands for the user to run; never claim an unrun test passed.
- Keep commits scoped to the task group and repository. Record each commit SHA and purpose.
- After each task group, report changed files/functions, completed checklist items, unresolved decisions and the next bounded task group.
- Update this document as decisions are made; do not silently expand the slice.
- If source inspection reveals a dependency outside this boundary, record it as a follow-up instead of implementing it here.

## 8. Cross-session handoff and collaboration

This slice may span multiple ChatGPT sessions. This section and the task groups above are the durable handoff; update them as implementation progresses so a new session can continue without relying on chat history.

### Repository and implementation workflow

- Application repository: `napolonia/betterVRAMd`, branch `vmm-sleep-wake`.
- Native repository: `napolonia/llama.cpp`, branch `bettervramd-vmm`.
- Use GitHub repository tools for source inspection, edits and commits. Do **not** use Desktop Commander or remote desktop access.
- Do not run local commands, tests, builds, model loads, inference, benchmarks, GPU queries or hardware checks. The user will perform all execution.
- The user prefers bounded implementation slices and targeted checkpoints. Do not expand a task group into unrelated cleanup.
- Preserve the architecture boundaries: canonical history belongs to `ConversationDatabase`; Scheduler owns automatic sleep/wake; Worker owns the backend, Tool wait and Context executor; Toolbox executes Tools separately; native llama.cpp owns prompt processing/tokenization and hard prompt limits.
- Do not connect Context policy, persistence, compaction or summaries in P8.4.3.

### Required handoff update at each session boundary

Before ending a session, update this document with:

1. The last completed task group/checkpoint and any partially completed items.
2. Exact files/functions changed and relevant commit SHAs in each repository.
3. Decisions confirmed, unresolved questions and discovered follow-up dependencies.
4. Focused test/build commands for the user to run, plus results only after the user reports them. Never imply unrun tests passed.
5. The single next task group and its first concrete inspection or implementation action.
6. The separate test-suite reconciliation status, without mixing its changes into P8.4.3.

A new ChatGPT session must:

1. Read this slice document first.
2. Inspect the current GitHub branch heads and source state; do not trust recorded SHAs as proof that no later changes exist.
3. Re-read the relevant P8.3.1-P8.3.3 decisions, P8.4.1 and P8.4.2 records, Context Architecture Sections 20-21, and `docs/worker-ipc.md`.
4. Resume from the last recorded checkpoint without restarting completed groups.
5. Use GitHub tools only for implementation and leave all test/build execution to the user.

## 9. Initial handoff

**Completed before implementation:** P8.4.1 transport and P8.4.2 source handoff are recorded as complete. The user most recently reported the native command:

```bash
cmake --build build-cuda --target test-server-ipc -j2 &&
ctest --test-dir build-cuda -R '^test-server-ipc$' --output-on-failure
```

Result: native target compiled/linked; CTest `test-server-ipc` passed 1/1 (3.15 seconds test time, 3.17 seconds total). This is focused native IPC verification, not a full native suite or inference validation.

**P8.4.3 implementation status:** Not started. No P8.4.3 source files changed.

**Immediate next action:** Reconcile the user's current test failures as a separate task, using fresh failure output and current source. No current P8.4.3 implementation should begin until that reconciliation step is complete or the user explicitly reprioritizes it.

**Known unresolved decision before P8.4.3 implementation:** Confirm the temporary no-policy pass-through handler contract in Task Group B. Proposed behavior is unchanged candidate/provenance on prepare and `accept` on validate. The P8.4.1 executor currently fails explicitly when no handler is configured; do not assume that should remain the runtime behavior once the route gate is connected.


## 10. Separate test-suite reconciliation checkpoint (2026-12-21)

This work is separate from P8.4.3 implementation. P8.4.3 remains planned and no native Context stage/gate source changes have been made.

### Baseline reported by user

User ran `.venv/bin/python -m pytest -q` on 2026-12-21:

- 2,537 passed
- 46 failed
- 249.57 seconds

Failures were grouped into:
- 25 conversation API failures (mostly HTTP 400, plus two generation-metadata expectation mismatches)
- 1 streaming retry HTTP 500
- 2 Manager thinking-capability lifecycle failures
- 9 plugin approval/invocation failures
- 3 plugin continuation/tool delivery usage or fixture failures
- 1 Web Search package version expectation
- 1 Manager retry call expectation
- 4 Worker stop lifecycle fixture failures

### Diagnoses and changes made; user verification pending

| Failure cluster | Diagnosis | Changes |
|---|---|---|
| Conversation turn submissions returning 400 | API persisted `reasoning_budget_tokens=None`; DB correctly rejects a null optional integer. The same shared path affected text, image, Library, and retry/idempotency cases. | Omit the optional generation option when unset. Commit `b65e632e`. |
| Two assistant metadata equality failures | API emitted `reasoning_tokens: null` when no measurement existed; optional metadata should remain absent. | Include the metadata key only when a valid count exists. Commit `b65e632e`. |
| Manager unsupported-thinking tests | Manager checked reasoning-channel availability but not per-request thinking-toggle capability. A template can expose a reasoning channel without supporting the toggle. | Require both `supports_reasoning_channel` and `supports_thinking_toggle` for explicit per-request thinking mode, for cached and freshly discovered capabilities. Commit `dc6c58cf`. |
| Plugin approval/invocation tests | Unit fixtures constructed `BetterVRAMdAPI` via `object.__new__` but omitted installed-manifest resolution state. The production API resolves declared actions through the installed registry. | Inject an explicit in-memory manifest resolver in these focused event/approval fixtures. Commits `9bc2c5d0`, `a93202a1`. |
| Tool-loop and resumed-continuation usage expectations | Usage totals now include the optional `reasoning_tokens` field, represented as `None` when unavailable. The older expected dictionaries listed only prompt/completion counts. | Update expected usage shape without weakening value assertions. Commits `5341e45b`, `6b5f1bd2`. |
| Tool retry delivery fixture | The retry request fixture predates the `native_model_turn` field now forwarded by Manager retry. | Add `native_model_turn=False` to the fixture. Commit `32753919`. |
| Manager retry call expectation | Manager retry now forwards the native logical-turn ownership flag. | Assert `native_model_turn=False` for the legacy request fixture. Commit `bface1276`. |
| Worker stop lifecycle fixtures | These tests construct `WorkerProcess` with `__new__` and bypass `__init__`, so the new Context executor field was absent. Normal Worker construction initializes it. | Initialize the field in the test fixture. Commit `38d6545a`. |
| Web Search package version | The workspace manifest is now version `0.2.5`; the test still asserted the older `0.2.1`. | Align the assertion with the current package manifest. Commit `cfe38aa1`. |
| Streaming retry HTTP 500 | The test's synthetic historical request omitted `reasoning_budget_tokens`, which the current retry path reads from the request snapshot. | Add the optional field to the synthetic request fixture. Commit `40061748`. |

### Focused verification requested from user

The assistant has not run any tests. After the above changes, user should run:

```bash
.venv/bin/python -m pytest -q \
  tests/test_conversation_api.py \
  tests/test_manager_module_lifecycle.py \
  tests/test_plugin_approval_resolution.py \
  tests/test_plugin_invocation_events.py \
  tests/test_plugin_chat_continuations.py \
  tests/test_plugin_chat_tool_delivery.py \
  tests/test_plugin_chat_tool_loop.py \
  tests/test_plugin_package_builder.py \
  tests/test_request_phases.py \
  tests/test_sleep_wake_lifecycle.py
```

Record the exact result here before proceeding. If any failures remain, inspect the new traceback/assertion against current source; do not assume the initial diagnosis was complete. Only after these focused results are reviewed should the user decide whether to rerun the full suite.

### Current checkpoint

- Production fixes committed: `b65e632e`, `dc6c58cf`, `a427e887` (unknown cached thinking capability now refreshes before rejection).
- Test-fixture/expectation updates committed: `9bc2c5d0`, `a93202a1`, `32753919`, `5341e45b`, `6b5f1bd2`, `bface1276`, `38d6545a`, `cfe38aa1`, `40061748`.
- Focused verification: pending user run.
- P8.4.3 implementation: not started.
- Next action: user runs the focused command above and reports the result; then reconcile any remaining failures individually.


### User caution and behavior-preservation review (2026-12-21)

User explicitly warned that this failure batch may overlap recent, not-yet-retested fixes to:
- Edit-message / edit-and-resubmit generation-option persistence.
- Chat Thinking checkbox ON/OFF behavior.

Do not treat these as unrelated stale tests, and do not request the focused batch or full suite until the following review is complete.

#### Edit-message behavior to preserve

- Database generation-options serializer intentionally accepts and validates `reasoning_budget_tokens` as a non-negative integer; it must not be weakened to accept arbitrary null/invalid values.
- Commits `0f79280` and `740b437` added/persisted this field. User previously ran the focused persistence checks successfully (2 passed).
- WebUI edit and branch-resubmit paths construct generation options containing `reasoning_budget_tokens`; they include the explicit `thinking` boolean when the selected model advertises reasoning support.
- Edit/resubmit must preserve selected model and generation settings; an explicit `thinking: false` is meaningful and must not be dropped.
- The new conversation-turn route currently builds the persistence dictionary with `reasoning_budget_tokens` even when the API default is `None`. Commit `b65e632e` changed this route to omit the key when unset. This is a proposed consistency fix at the route boundary, not a change to the strict database serializer or edit endpoint. It remains unverified and must be reviewed against the current intended API contract before being treated as final.

#### Thinking ON/OFF behavior to preserve

- Native Worker model-turn generation must forward explicit `true` and `false` as `generation.chat_template_kwargs.enable_thinking`; do not add `reasoning_effort` or replace this with a top-level `thinking` field.
- The llama.cpp chat-completion backend uses the same `chat_template_kwargs.enable_thinking` mapping.
- When OFF, hidden reasoning text must not be exposed in the assistant result/events, but reasoning token counts remain available for accounting.
- Relevant existing regression coverage is in `tests/test_manager_parallel_inference.py` and `tests/test_llama_cpp_chat.py`; prior commits include `0c02a3a` and `09ab523`, and the established template-only switch tests were updated in `990f570f5968a172db567ce63b4af9f262ce7326`.
- Manager capability validation added in this reconciliation checks both `supports_reasoning_channel` and `supports_thinking_toggle`. The two failing Manager lifecycle tests explicitly expect unsupported toggles to be rejected before generation (and to sleep a newly awakened healthy Worker). These are intentional behavior tests, not stale lifecycle expectations.
- **Review finding:** current WebUI `updateThinkingControl()` enables the checkbox based on `supports_reasoning_channel` alone, while Manager now also requires `supports_thinking_toggle`. Edit/branch generation-option construction and ordinary chat submission also key off reasoning-channel support. This capability-gate mismatch must be resolved deliberately so the UI never offers a toggle that the Manager will reject, while preserving explicit OFF as `false` for supported models.

#### Hold point

- Do not ask the user to run the previously proposed combined focused command yet.
- Do not label the two Manager failures stale.
- Review the UI capability predicate and all three submission paths (ordinary Chat, in-place edit, branch edit/regenerate) together with the native true/false forwarding tests.
- Review the edit generation-options serializer and the new-turn persistence route together; keep strict DB validation.
- Revisit the plugin test fixture changes separately. In particular, the injected manifest resolver in the two plugin fixture commits is a test seam and must not mask installed-registry behavior that those tests intend to cover.
- After these reviews, update this checkpoint with the final code/test changes and only then request a targeted user-run batch.

### Behavior-preservation review completed (2026-12-21)

The hold point above is now cleared for a **targeted user-run verification only**. No tests, builds, model loads, or inference runs were performed by the assistant.

#### Thinking capability contract and UI alignment

- Reviewed the native llama.cpp capability implementation in `common/chat.cpp`:
  - `supports_reasoning_channel` is determined by whether the template accepts `enable_thinking=true`.
  - `supports_thinking_toggle` is true only when reasoning-channel support exists **and** rendering with `enable_thinking=true` differs from rendering with `false`.
  - Therefore the Manager's requirement for both flags is intentional and correctly reflects the native capability contract.
- Python `LlamaCppBackend.get_chat_capabilities()` reads and validates both flags as strict booleans. It does not conflate channel support with actual toggle support.
- Added `supportsPerRequestThinking()` in the WebUI and applied it consistently to:
  - Thinking checkbox visibility/enabled state.
  - Ordinary Chat submission.
  - In-place edit-and-resubmit.
  - Branch edit/resubmit.
- The checkbox is hidden when per-request switching is unsupported. For supported templates, the selected per-model preference is still sent as an explicit boolean, including `false`.
- Regenerate already submits the checkbox value only when the control is enabled, so explicit OFF remains `false` and unsupported models omit the field.
- Added static WebUI regression coverage for the capability predicate and all submission paths.
- Native Worker and llama.cpp backend forwarding were inspected and left unchanged:
  - Explicit true/false still maps to `chat_template_kwargs.enable_thinking`.
  - No `reasoning_effort` substitution or top-level `thinking` replacement was introduced.
  - Existing Manager result finalization continues to suppress hidden reasoning text when OFF while retaining reasoning-token accounting.
- Manager's two lifecycle tests are intentional:
  - A cached explicit false capability rejects before model preparation.
  - Unknown cached capabilities are refreshed after preparation; a newly discovered unsupported toggle rejects generation and sleeps the healthy Worker.
  - The temporary earlier behavior that rejected unknown cached capabilities was reverted by `a427e887`; the final implementation is correct.

Commits:
- `170841fa`: align WebUI Thinking controls and payload gates with the native toggle capability.
- `524214f2`, `d5e23e9c`, `001ecc00`: add and refine static regression coverage for ordinary Chat, edit, branch, regenerate, and explicit OFF behavior.

#### Edit-message and generation-option persistence

- Rechecked the strict `ConversationDatabase._serialize_generation_options()` contract. It still accepts `reasoning_budget_tokens` only as a non-negative integer and rejects null, booleans, and invalid values. No serializer relaxation was made.
- The edit endpoint continues to persist the generation-options object supplied by the WebUI. The current edit and branch builders supply only supported fields, include the numeric reasoning budget, and include the Thinking boolean only when the selected template supports the toggle.
- Reviewed `b65e632e`: the ordinary `/v1/conversations/{id}/turns` route now omits `reasoning_budget_tokens` from the persisted options when its value is `None`. This is correct optional-field handling at the API boundary, not a weakening of database validation and not a change to edit persistence.
- The same commit omits `reasoning_tokens` from assistant generation metadata when no measurement is available, matching the existing optional metadata contract.
- The synthetic streaming-retry request fixture now includes `reasoning_budget_tokens=None`, because the retry path reads that optional request attribute.

#### Plugin and fixture reconciliation

- The manifest-resolver injections in `9bc2c5d0` and `a93202a1` are appropriate test seams: those tests construct `BetterVRAMdAPI` with `object.__new__` and explicitly test durable event/approval behavior using an in-memory manifest. They do not claim to test installed-registry discovery. Their manifests have no config schema, so the path under test does not need `plugin_config_store`.
- The plugin-declared failure path previously persisted and returned the plugin's untrusted error message. It now preserves the bounded error code but uses a generic message in the returned Tool result and durable event. This addresses the existing safety regression without changing successful Tool execution.
  - Commit `26b2e2cb`.
- Other fixture/expectation changes were checked against current contracts:
  - `native_model_turn=False` on synthetic legacy retry requests.
  - `reasoning_tokens=None` in Tool-loop usage totals when the model supplies no measurement; the usage accumulator deliberately includes all three counters as nullable values.
  - `_context_event_executor=None` for manually constructed Worker fixtures that bypass `__init__`.
  - Web Search package version assertion updated to the actual manifest version `0.2.5`.
- No lifecycle boundary, Tool execution path, native Worker true/false behavior, or P8 Context implementation was changed as part of this review.

#### Targeted verification for the user

Please run these commands locally. The assistant has not executed them.

Python regression batch:

```bash
.venv/bin/python -m pytest -q \
  tests/test_conversation_api.py \
  tests/test_manager_module_lifecycle.py \
  tests/test_manager_parallel_inference.py \
  tests/test_llama_cpp_chat.py \
  tests/test_plugin_approval_resolution.py \
  tests/test_plugin_invocation_events.py \
  tests/test_plugin_chat_continuations.py \
  tests/test_plugin_chat_tool_delivery.py \
  tests/test_plugin_chat_tool_loop.py \
  tests/test_plugin_package_builder.py \
  tests/test_request_phases.py \
  tests/test_sleep_wake_lifecycle.py
```

WebUI regression:

```bash
node --test tests/test_webui_chat_interactions.js
```

Report both exact results before any full-suite rerun. If anything fails, reconcile that failure against the current source rather than reverting the recent edit/Thinking behavior or relabeling intentional Manager lifecycle tests as stale.

#### Current checkpoint

- Behavior-preservation review: complete.
- Targeted verification: pending user run.
- P8.4.3 native stage/gate implementation: not started.
- Next step after results: fix only confirmed remaining failures, then decide whether to rerun the full suite.

### Targeted verification checkpoint (user-run, 2026-12-21)

The user ran the requested Python regression batch and WebUI test. Results:

- Python batch: **347 passed, 6 failed** in 49.97s.
- WebUI: **70 passed, 0 failed**.

The six Python failures were traced to three distinct causes:

1. **Runtime exception detail persisted in a Tool event**
   - The previous sanitization change covered plugin-declared failure responses, but the failing test exercises a runtime exception after dispatch.
   - The runtime wrapper still persisted the exception text, leaking private runtime detail into the durable event.
   - Fixed by retaining the exception's bounded error code and storing the generic message "Tool action failed during execution." The original exception is still re-raised unchanged to preserve caller behavior.
   - Commit: 5ef48a71.

2. **Web Search package-builder test expected an obsolete download path**
   - The Web Search source manifest now contains a pinned SHA-256 for its service archive.
   - The builder downloads and computes a digest only when the source manifest omits one. The test's mocked urlopen was therefore never called, and its expectation of the mock payload digest was stale.
   - Updated the test to assert that the generated package preserves the source manifest's pinned digest. The separate test for computing a missing digest remains in place.
   - Commit: 770d671e.

3. **Three duplicate WorkerProcess test fixtures were not updated**
   - tests/test_sleep_wake_lifecycle.py contains four repeated worker fixture definitions. The earlier edit initialized _context_event_executor in only the first one.
   - Updated the remaining three fixtures to initialize it to None, matching the already-updated first fixture and the manually constructed Worker shell.
   - Commit: 833c5b9b.

No tests, builds, model loads, or inference runs were performed by the assistant. The user should now rerun only the three affected files:

```bash
.venv/bin/python -m pytest -q \\
  tests/test_plugin_invocation_events.py \\
  tests/test_plugin_package_builder.py \\
  tests/test_sleep_wake_lifecycle.py
```

If these pass, the prior 347 passing tests and the 70 WebUI tests remain valid for the exact code revision already tested, but the Python batch should still be rerun once as a whole after this small reconciliation to establish a clean combined result.

P8.4.3 native stage/gate implementation remains unstarted.

### Full-suite regression reconciliation (2026-12-21)

User ran `.venv/bin/python -m pytest -q`:
- 2,582 passed.
- 1 failed: `tests/test_dashboard_feedback.py::test_chat_composer_keeps_model_and_thinking_controls_in_toolbar_and_supports_enter_send`.

This is a stale static assertion, not a WebUI regression. The test required the old unconditional `wrap.hidden = false;` behavior. The current capability-aware implementation correctly uses `wrap.hidden = !supported;`, hiding the per-request Thinking control when the selected model's template does not support switching. The dedicated WebUI regression test already verifies this contract and passed all 70 tests.

Updated the stale assertion to require `wrap.hidden = !supported;`.

Commit: `74aef094`.

Verification pending: user should rerun the single dashboard test, then the full suite. No tests were run by the assistant. P8.4.3 native stage/gate implementation remains not started.


### Final regression and browser verification checkpoint (user-run, 2026-12-21)

The user reran the complete JavaScript and Python suites after the dashboard assertion correction and confirmed both relevant features in the browser.

Automated results:

- `node --test tests/*.js`: **155 passed, 0 failed**.
- `.venv/bin/python -m pytest -q`: **2,583 passed, 0 failed** in 262.76 seconds.
- Combined automated result: **2,738 passed, 0 failed**.

Manual browser verification:

- The user tested the WebUI in-browser and confirmed that both recently reviewed features continue to work correctly:
  - Per-request Thinking control behavior.
  - Edit-message / edit-and-resubmit behavior.

This completes the test-suite reconciliation and behavior-preservation verification checkpoint. The full automated suite is green, and the user has confirmed the relevant behavior in the actual browser.

**P8.4.3 status:** The prerequisite regression gate is cleared. P8.4.3 native stage/gate implementation is now **ready to start**. No P8.4.3 implementation is recorded as completed by this checkpoint; the next work remains Task Group A, reconfirming the exact current native and Worker source paths before any implementation changes.

### Group D review and closure (2026-12-22)

The user reviewed Group D after running the focused native and application checks. Both passed:

- Native build and CTest: test-server-ipc built successfully; **1/1 passed**.
- Application: tests/test_context_ipc_transport.py: **6 passed**.

The two native compiler corrections are committed:
- ac78fcee61a3eb13596199c14c9d9fc8c73622ec: use common_json for the callback type in server-http.h.
- 7fab1a9d51356064acc0152aab967b2a723eef30: declare stage identity and revision at the enclosing stage-loop scope.

Group D is closed. The temporary fail-closed response to revise remains intentional until Group F implements complete route rebuilding.

### Group E implementation record (reviewed, accepted and closed)

Application repository napolonia/betterVRAMd, branch vmm-sleep-wake:
- vramd/worker/context_executor.py: added pass_through_context_event_handler(). For prepare it deep-copies and returns the structured candidate messages and provenance unchanged; for validation it returns accept. The executor continues to attach the immutable correlation tuple and submit replies on its existing worker thread.
- vramd/worker/process.py: selects the handler only when context_management_mode == "pass_through"; an explicit context_event_handler=None still overrides configuration, and fail_closed leaves the handler absent. Missing-handler behavior in ContextEventExecutor remains fail-closed.
- vramd/core/config.py: added the validated context_management_mode setting with fail_closed and pass_through choices, mapped into the advanced Settings inventory as a restart-required Context Management setting.
- config/default.toml: explicitly selects pass_through to preserve current managed inference behavior while this slice has no active policy. The Pydantic/programmatic default remains fail_closed; the executor itself has no implicit pass-through default.
- Tests cover structured/multimodal/Tool candidate preservation, acceptance, Worker mode selection, persistent advanced-setting configuration, executor fail-closed behavior, reply transport failure, and cancellation handling.
- Code review found no blocking implementation issue. It identified a missing direct regression test for native cancellation while replying to a Context operation; added test_context_event_executor.py::test_cancelled_native_context_operation_does_not_trigger_transport_failure.
- Corrected the TOML fixture in test_context_management_mode_is_loaded_persisted_and_exposed_as_advanced_setting to write actual newline characters rather than literal backslash-n sequences.
- Application commits include: 06db69863f5bbfad266f65695d0ccbf23cef1dd9, 5f03bc7571e16e6bc5beaafd1dbaf89ebb5157c8, e27bc278e933579bd48b389ed2dd51c0e80e1f0c, f3ec45442806623ae2f267831c96e2be2771f042, 86bae0521c9cebfd4d8db35068528504c39564c7, d3f8394f34b2a79723c43094f3309cbef2df3da6, 65549ff4c87cd91311c7aa8ccd72fba021053ce9, 87b51787c369c28dba99441619697ae14de1b4c3, 29ac774c3bbd56513b90091207bd48cffdd1c0e4, a326cbb31a655aeabcbd232f8ce196e4bb8980fc, 61d03614ca75bafc05038fda43f849df54e0f54a, abb3a157676f32bdaf8c1b3bd086058bc7f09382.

Native repository: no Group E changes. The native stage gate and IPC transport are reused as implemented in Groups C and D.

**Focused user-run verification (2026-12-22):**

```bash
.venv/bin/python -m pytest -q \\
  tests/test_context_event_executor.py \\
  tests/test_worker_turn_dispatch.py \\
  tests/test_config_persistence.py
```

Result: **29 passed in 0.23s**. This includes the added cancellation regression test. The TOML fixture correction resolved the sole failure from the previous 28-pass run.

Group E implementation and focused verification are complete. The user reviewed and explicitly accepted Group E on 2026-12-22. Group E is closed and Group F may proceed. No tests or builds were run by the assistant.

### Group F implementation, verification and review checkpoint (closed)

Native repository `napolonia/llama.cpp`, branch `bettervramd-vmm`, Group F verified HEAD `af835ba32539bba6f90ec88e6a000951c9509983`; Group G current HEAD `7c7437a713946175ca0ea4d5bf92e5264ebdc413`:

- `tools/server/server-http.h`: `server_http_req::context_stage_control` carries the shared decision result and validation callback, scoped to a managed route request.
- `tools/server/server-context.cpp`: `handle_completions_impl()` invokes validation after prompt/template/media/tokenization and task construction, immediately before `rd.post_tasks()`. `revise` and `fail` return without posting; only `accept` reaches task submission.
- `tools/server/server-ipc.cpp`:
  - The initial `context_prepare` occurs once per stage at revision zero. Validation is correlated per candidate revision.
  - The dispatcher consumes the decision before interpreting a null route response or HTTP status. A valid `revise` replaces structured `generation.messages`, increments the revision once, and re-enters the same complete chat route. Parsing, template rendering, media processing, tokenization and task construction therefore run again; the rejected processed task is not reused.
  - `fail` becomes the typed logical-turn error; `accept` requires a normal successful route response.
  - Revision validation permits omission of older canonical history while enforcing an ordered subsequence of retained source provenance. Request instructions, the current user message including multimodal parts, and all active-turn additions remain unchanged and in order. Active-turn `message_index` may shift when older history is omitted.
  - Previously consumed operations remain registered until logical-turn cleanup, allowing stale/duplicate replies to be rejected. Candidate revision is bounded to the supported non-negative protocol range.
  - Tool-result continuation advances the stage sequence, resets candidate revision to zero, retains the pinned source snapshot, and appends ordered assistant Tool-call/result provenance.
  - Request-scoped state is released through the existing logical-turn cleanup on terminal completion/error/cancellation.
- `tests/test-server-ipc.cpp`: route-reentry and Tool-continuation revision tests, stale-reply rejection, typed failure cleanup, altered current-user rejection, reply-correlation mismatch/duplicate rejection, cancellation and peer-disconnect wakeups.
- Native commits include `e2587f675f21c712a2f20238fd921520f6547688`, `6fdc6d3aa3c8eeeac944110bc5c0d814a6b84730`, `6832de23bf84e2ce9e80eccf020e5c2448420cd5`, `2d54deef1041d04b29ad3b0ff213d3e3644fedf9`, `858622db0c7aa4e11515bc34dd8f642613083c21`, `8dbefc65aca9f37d9f5a0fdbcc8d795f77413861`, `d10a35c75b059dcd245608b700fd426710addd7c`, `b5a1c7d8e610c9558df1e7b79e0c82cee46f8879`, `c06473dec773882e77c6053988d921880bd442a0`, `e7196cabe5ed714ab4c7036ce8882688a95a0576`, `959892dad4d2d551b5882fc71fee85bcf197e5bf`, `70fcc84d2c005e02250ca9729285570a79208bff`, `9571b714de2cf26611a6cc95f2ed58706c7d2704`, `8edbe4d5d7d6637a7ccd2b3bf7e6f875e3d06b26`, and `af835ba32539bba6f90ec88e6a000951c9509983`.

**Focused user-run verification (2026-12-22):**

```bash
cmake --build build-cuda --target test-server-ipc -j2 &&
ctest --test-dir build-cuda -R '^test-server-ipc
 --output-on-failure
```

Result: build succeeded; **1/1 test passed**.

Group F focused verification is complete. Group F implementation review remains open; do not begin Group G until that review is completed. Do not update `docs/worker-ipc.md` until implementation review and verification are complete.

## 10. Separate test-suite reconciliation checkpoint (2026-12-21)

This work is separate from P8.4.3 implementation. P8.4.3 remains planned and no native Context stage/gate source changes have been made.

### Baseline reported by user

User ran `.venv/bin/python -m pytest -q` on 2026-12-21:

- 2,537 passed
- 46 failed
- 249.57 seconds

Failures were grouped into:
- 25 conversation API failures (mostly HTTP 400, plus two generation-metadata expectation mismatches)
- 1 streaming retry HTTP 500
- 2 Manager thinking-capability lifecycle failures
- 9 plugin approval/invocation failures
- 3 plugin continuation/tool delivery usage or fixture failures
- 1 Web Search package version expectation
- 1 Manager retry call expectation
- 4 Worker stop lifecycle fixture failures

### Diagnoses and changes made; user verification pending

| Failure cluster | Diagnosis | Changes |
|---|---|---|
| Conversation turn submissions returning 400 | API persisted `reasoning_budget_tokens=None`; DB correctly rejects a null optional integer. The same shared path affected text, image, Library, and retry/idempotency cases. | Omit the optional generation option when unset. Commit `b65e632e`. |
| Two assistant metadata equality failures | API emitted `reasoning_tokens: null` when no measurement existed; optional metadata should remain absent. | Include the metadata key only when a valid count exists. Commit `b65e632e`. |
| Manager unsupported-thinking tests | Manager checked reasoning-channel availability but not per-request thinking-toggle capability. A template can expose a reasoning channel without supporting the toggle. | Require both `supports_reasoning_channel` and `supports_thinking_toggle` for explicit per-request thinking mode, for cached and freshly discovered capabilities. Commit `dc6c58cf`. |
| Plugin approval/invocation tests | Unit fixtures constructed `BetterVRAMdAPI` via `object.__new__` but omitted installed-manifest resolution state. The production API resolves declared actions through the installed registry. | Inject an explicit in-memory manifest resolver in these focused event/approval fixtures. Commits `9bc2c5d0`, `a93202a1`. |
| Tool-loop and resumed-continuation usage expectations | Usage totals now include the optional `reasoning_tokens` field, represented as `None` when unavailable. The older expected dictionaries listed only prompt/completion counts. | Update expected usage shape without weakening value assertions. Commits `5341e45b`, `6b5f1bd2`. |
| Tool retry delivery fixture | The retry request fixture predates the `native_model_turn` field now forwarded by Manager retry. | Add `native_model_turn=False` to the fixture. Commit `32753919`. |
| Manager retry call expectation | Manager retry now forwards the native logical-turn ownership flag. | Assert `native_model_turn=False` for the legacy request fixture. Commit `bface1276`. |
| Worker stop lifecycle fixtures | These tests construct `WorkerProcess` with `__new__` and bypass `__init__`, so the new Context executor field was absent. Normal Worker construction initializes it. | Initialize the field in the test fixture. Commit `38d6545a`. |
| Web Search package version | The workspace manifest is now version `0.2.5`; the test still asserted the older `0.2.1`. | Align the assertion with the current package manifest. Commit `cfe38aa1`. |
| Streaming retry HTTP 500 | The test's synthetic historical request omitted `reasoning_budget_tokens`, which the current retry path reads from the request snapshot. | Add the optional field to the synthetic request fixture. Commit `40061748`. |

### Focused verification requested from user

The assistant has not run any tests. After the above changes, user should run:

```bash
.venv/bin/python -m pytest -q \
  tests/test_conversation_api.py \
  tests/test_manager_module_lifecycle.py \
  tests/test_plugin_approval_resolution.py \
  tests/test_plugin_invocation_events.py \
  tests/test_plugin_chat_continuations.py \
  tests/test_plugin_chat_tool_delivery.py \
  tests/test_plugin_chat_tool_loop.py \
  tests/test_plugin_package_builder.py \
  tests/test_request_phases.py \
  tests/test_sleep_wake_lifecycle.py
```

Record the exact result here before proceeding. If any failures remain, inspect the new traceback/assertion against current source; do not assume the initial diagnosis was complete. Only after these focused results are reviewed should the user decide whether to rerun the full suite.

### Current checkpoint

- Production fixes committed: `b65e632e`, `dc6c58cf`, `a427e887` (unknown cached thinking capability now refreshes before rejection).
- Test-fixture/expectation updates committed: `9bc2c5d0`, `a93202a1`, `32753919`, `5341e45b`, `6b5f1bd2`, `bface1276`, `38d6545a`, `cfe38aa1`, `40061748`.
- Focused verification: pending user run.
- P8.4.3 implementation: not started.
- Next action: user runs the focused command above and reports the result; then reconcile any remaining failures individually.


### User caution and behavior-preservation review (2026-12-21)

User explicitly warned that this failure batch may overlap recent, not-yet-retested fixes to:
- Edit-message / edit-and-resubmit generation-option persistence.
- Chat Thinking checkbox ON/OFF behavior.

Do not treat these as unrelated stale tests, and do not request the focused batch or full suite until the following review is complete.

#### Edit-message behavior to preserve

- Database generation-options serializer intentionally accepts and validates `reasoning_budget_tokens` as a non-negative integer; it must not be weakened to accept arbitrary null/invalid values.
- Commits `0f79280` and `740b437` added/persisted this field. User previously ran the focused persistence checks successfully (2 passed).
- WebUI edit and branch-resubmit paths construct generation options containing `reasoning_budget_tokens`; they include the explicit `thinking` boolean when the selected model advertises reasoning support.
- Edit/resubmit must preserve selected model and generation settings; an explicit `thinking: false` is meaningful and must not be dropped.
- The new conversation-turn route currently builds the persistence dictionary with `reasoning_budget_tokens` even when the API default is `None`. Commit `b65e632e` changed this route to omit the key when unset. This is a proposed consistency fix at the route boundary, not a change to the strict database serializer or edit endpoint. It remains unverified and must be reviewed against the current intended API contract before being treated as final.

#### Thinking ON/OFF behavior to preserve

- Native Worker model-turn generation must forward explicit `true` and `false` as `generation.chat_template_kwargs.enable_thinking`; do not add `reasoning_effort` or replace this with a top-level `thinking` field.
- The llama.cpp chat-completion backend uses the same `chat_template_kwargs.enable_thinking` mapping.
- When OFF, hidden reasoning text must not be exposed in the assistant result/events, but reasoning token counts remain available for accounting.
- Relevant existing regression coverage is in `tests/test_manager_parallel_inference.py` and `tests/test_llama_cpp_chat.py`; prior commits include `0c02a3a` and `09ab523`, and the established template-only switch tests were updated in `990f570f5968a172db567ce63b4af9f262ce7326`.
- Manager capability validation added in this reconciliation checks both `supports_reasoning_channel` and `supports_thinking_toggle`. The two failing Manager lifecycle tests explicitly expect unsupported toggles to be rejected before generation (and to sleep a newly awakened healthy Worker). These are intentional behavior tests, not stale lifecycle expectations.
- **Review finding:** current WebUI `updateThinkingControl()` enables the checkbox based on `supports_reasoning_channel` alone, while Manager now also requires `supports_thinking_toggle`. Edit/branch generation-option construction and ordinary chat submission also key off reasoning-channel support. This capability-gate mismatch must be resolved deliberately so the UI never offers a toggle that the Manager will reject, while preserving explicit OFF as `false` for supported models.

#### Hold point

- Do not ask the user to run the previously proposed combined focused command yet.
- Do not label the two Manager failures stale.
- Review the UI capability predicate and all three submission paths (ordinary Chat, in-place edit, branch edit/regenerate) together with the native true/false forwarding tests.
- Review the edit generation-options serializer and the new-turn persistence route together; keep strict DB validation.
- Revisit the plugin test fixture changes separately. In particular, the injected manifest resolver in the two plugin fixture commits is a test seam and must not mask installed-registry behavior that those tests intend to cover.
- After these reviews, update this checkpoint with the final code/test changes and only then request a targeted user-run batch.

### Behavior-preservation review completed (2026-12-21)

The hold point above is now cleared for a **targeted user-run verification only**. No tests, builds, model loads, or inference runs were performed by the assistant.

#### Thinking capability contract and UI alignment

- Reviewed the native llama.cpp capability implementation in `common/chat.cpp`:
  - `supports_reasoning_channel` is determined by whether the template accepts `enable_thinking=true`.
  - `supports_thinking_toggle` is true only when reasoning-channel support exists **and** rendering with `enable_thinking=true` differs from rendering with `false`.
  - Therefore the Manager's requirement for both flags is intentional and correctly reflects the native capability contract.
- Python `LlamaCppBackend.get_chat_capabilities()` reads and validates both flags as strict booleans. It does not conflate channel support with actual toggle support.
- Added `supportsPerRequestThinking()` in the WebUI and applied it consistently to:
  - Thinking checkbox visibility/enabled state.
  - Ordinary Chat submission.
  - In-place edit-and-resubmit.
  - Branch edit/resubmit.
- The checkbox is hidden when per-request switching is unsupported. For supported templates, the selected per-model preference is still sent as an explicit boolean, including `false`.
- Regenerate already submits the checkbox value only when the control is enabled, so explicit OFF remains `false` and unsupported models omit the field.
- Added static WebUI regression coverage for the capability predicate and all submission paths.
- Native Worker and llama.cpp backend forwarding were inspected and left unchanged:
  - Explicit true/false still maps to `chat_template_kwargs.enable_thinking`.
  - No `reasoning_effort` substitution or top-level `thinking` replacement was introduced.
  - Existing Manager result finalization continues to suppress hidden reasoning text when OFF while retaining reasoning-token accounting.
- Manager's two lifecycle tests are intentional:
  - A cached explicit false capability rejects before model preparation.
  - Unknown cached capabilities are refreshed after preparation; a newly discovered unsupported toggle rejects generation and sleeps the healthy Worker.
  - The temporary earlier behavior that rejected unknown cached capabilities was reverted by `a427e887`; the final implementation is correct.

Commits:
- `170841fa`: align WebUI Thinking controls and payload gates with the native toggle capability.
- `524214f2`, `d5e23e9c`, `001ecc00`: add and refine static regression coverage for ordinary Chat, edit, branch, regenerate, and explicit OFF behavior.

#### Edit-message and generation-option persistence

- Rechecked the strict `ConversationDatabase._serialize_generation_options()` contract. It still accepts `reasoning_budget_tokens` only as a non-negative integer and rejects null, booleans, and invalid values. No serializer relaxation was made.
- The edit endpoint continues to persist the generation-options object supplied by the WebUI. The current edit and branch builders supply only supported fields, include the numeric reasoning budget, and include the Thinking boolean only when the selected template supports the toggle.
- Reviewed `b65e632e`: the ordinary `/v1/conversations/{id}/turns` route now omits `reasoning_budget_tokens` from the persisted options when its value is `None`. This is correct optional-field handling at the API boundary, not a weakening of database validation and not a change to edit persistence.
- The same commit omits `reasoning_tokens` from assistant generation metadata when no measurement is available, matching the existing optional metadata contract.
- The synthetic streaming-retry request fixture now includes `reasoning_budget_tokens=None`, because the retry path reads that optional request attribute.

#### Plugin and fixture reconciliation

- The manifest-resolver injections in `9bc2c5d0` and `a93202a1` are appropriate test seams: those tests construct `BetterVRAMdAPI` with `object.__new__` and explicitly test durable event/approval behavior using an in-memory manifest. They do not claim to test installed-registry discovery. Their manifests have no config schema, so the path under test does not need `plugin_config_store`.
- The plugin-declared failure path previously persisted and returned the plugin's untrusted error message. It now preserves the bounded error code but uses a generic message in the returned Tool result and durable event. This addresses the existing safety regression without changing successful Tool execution.
  - Commit `26b2e2cb`.
- Other fixture/expectation changes were checked against current contracts:
  - `native_model_turn=False` on synthetic legacy retry requests.
  - `reasoning_tokens=None` in Tool-loop usage totals when the model supplies no measurement; the usage accumulator deliberately includes all three counters as nullable values.
  - `_context_event_executor=None` for manually constructed Worker fixtures that bypass `__init__`.
  - Web Search package version assertion updated to the actual manifest version `0.2.5`.
- No lifecycle boundary, Tool execution path, native Worker true/false behavior, or P8 Context implementation was changed as part of this review.

#### Targeted verification for the user

Please run these commands locally. The assistant has not executed them.

Python regression batch:

```bash
.venv/bin/python -m pytest -q \
  tests/test_conversation_api.py \
  tests/test_manager_module_lifecycle.py \
  tests/test_manager_parallel_inference.py \
  tests/test_llama_cpp_chat.py \
  tests/test_plugin_approval_resolution.py \
  tests/test_plugin_invocation_events.py \
  tests/test_plugin_chat_continuations.py \
  tests/test_plugin_chat_tool_delivery.py \
  tests/test_plugin_chat_tool_loop.py \
  tests/test_plugin_package_builder.py \
  tests/test_request_phases.py \
  tests/test_sleep_wake_lifecycle.py
```

WebUI regression:

```bash
node --test tests/test_webui_chat_interactions.js
```

Report both exact results before any full-suite rerun. If anything fails, reconcile that failure against the current source rather than reverting the recent edit/Thinking behavior or relabeling intentional Manager lifecycle tests as stale.

#### Current checkpoint

- Behavior-preservation review: complete.
- Targeted verification: pending user run.
- P8.4.3 native stage/gate implementation: not started.
- Next step after results: fix only confirmed remaining failures, then decide whether to rerun the full suite.

### Targeted verification checkpoint (user-run, 2026-12-21)

The user ran the requested Python regression batch and WebUI test. Results:

- Python batch: **347 passed, 6 failed** in 49.97s.
- WebUI: **70 passed, 0 failed**.

The six Python failures were traced to three distinct causes:

1. **Runtime exception detail persisted in a Tool event**
   - The previous sanitization change covered plugin-declared failure responses, but the failing test exercises a runtime exception after dispatch.
   - The runtime wrapper still persisted the exception text, leaking private runtime detail into the durable event.
   - Fixed by retaining the exception's bounded error code and storing the generic message "Tool action failed during execution." The original exception is still re-raised unchanged to preserve caller behavior.
   - Commit: 5ef48a71.

2. **Web Search package-builder test expected an obsolete download path**
   - The Web Search source manifest now contains a pinned SHA-256 for its service archive.
   - The builder downloads and computes a digest only when the source manifest omits one. The test's mocked urlopen was therefore never called, and its expectation of the mock payload digest was stale.
   - Updated the test to assert that the generated package preserves the source manifest's pinned digest. The separate test for computing a missing digest remains in place.
   - Commit: 770d671e.

3. **Three duplicate WorkerProcess test fixtures were not updated**
   - tests/test_sleep_wake_lifecycle.py contains four repeated worker fixture definitions. The earlier edit initialized _context_event_executor in only the first one.
   - Updated the remaining three fixtures to initialize it to None, matching the already-updated first fixture and the manually constructed Worker shell.
   - Commit: 833c5b9b.

No tests, builds, model loads, or inference runs were performed by the assistant. The user should now rerun only the three affected files:

```bash
.venv/bin/python -m pytest -q \\
  tests/test_plugin_invocation_events.py \\
  tests/test_plugin_package_builder.py \\
  tests/test_sleep_wake_lifecycle.py
```

If these pass, the prior 347 passing tests and the 70 WebUI tests remain valid for the exact code revision already tested, but the Python batch should still be rerun once as a whole after this small reconciliation to establish a clean combined result.

P8.4.3 native stage/gate implementation remains unstarted.

### Full-suite regression reconciliation (2026-12-21)

User ran `.venv/bin/python -m pytest -q`:
- 2,582 passed.
- 1 failed: `tests/test_dashboard_feedback.py::test_chat_composer_keeps_model_and_thinking_controls_in_toolbar_and_supports_enter_send`.

This is a stale static assertion, not a WebUI regression. The test required the old unconditional `wrap.hidden = false;` behavior. The current capability-aware implementation correctly uses `wrap.hidden = !supported;`, hiding the per-request Thinking control when the selected model's template does not support switching. The dedicated WebUI regression test already verifies this contract and passed all 70 tests.

Updated the stale assertion to require `wrap.hidden = !supported;`.

Commit: `74aef094`.

Verification pending: user should rerun the single dashboard test, then the full suite. No tests were run by the assistant. P8.4.3 native stage/gate implementation remains not started.


### Final regression and browser verification checkpoint (user-run, 2026-12-21)

The user reran the complete JavaScript and Python suites after the dashboard assertion correction and confirmed both relevant features in the browser.

Automated results:

- `node --test tests/*.js`: **155 passed, 0 failed**.
- `.venv/bin/python -m pytest -q`: **2,583 passed, 0 failed** in 262.76 seconds.
- Combined automated result: **2,738 passed, 0 failed**.

Manual browser verification:

- The user tested the WebUI in-browser and confirmed that both recently reviewed features continue to work correctly:
  - Per-request Thinking control behavior.
  - Edit-message / edit-and-resubmit behavior.

This completes the test-suite reconciliation and behavior-preservation verification checkpoint. The full automated suite is green, and the user has confirmed the relevant behavior in the actual browser.

**P8.4.3 status:** The prerequisite regression gate is cleared. P8.4.3 native stage/gate implementation is now **ready to start**. No P8.4.3 implementation is recorded as completed by this checkpoint; the next work remains Task Group A, reconfirming the exact current native and Worker source paths before any implementation changes. --output-on-failure`
  Result: build completed and **1/1 test passed**.
</verified>

**Checkpoint C:** Application provenance construction, detached Scheduler/Manager propagation, native persistent-request validation, and initial/Tool-continuation `context_prepare` behavior are implemented and have passed the focused user-run verification above. Group C is closed. Proceed to Group D only; do not begin Group E until Group D has been implemented and reviewed.

### D. Emit native validation events at the task-submission boundary

- [ ] Locate the authoritative post-template, post-text/MTMD processing point immediately before `rd.post_tasks()`.
- [ ] Build `context_validate` from native measurements, not estimates from Python.
- [ ] Include at minimum processed server token-list count, effective slot context capacity, output-token limit/reserve, modality/MTMD path, and available media/model-position accounting as distinct metrics.
- [ ] Register and wait for the matching `context_decision` through the existing native Context pending-operation mechanism.
- [ ] On `accept`, submit the already processed task exactly once.
- [ ] On `fail`, return a typed logical-turn failure without submitting a task.
- [ ] On `revise`, do not submit the rejected task; advance candidate revision exactly once and pass the replacement candidate to the full route-rebuild path.
- [ ] Ensure every initial and Tool-resumed stage reaches this same validation boundary.
- [ ] Ensure ordinary HTTP routes do not acquire this gate.

**Checkpoint D:** Every managed stage is validated after authoritative processing and before task submission; rejected candidates cannot reach the scheduler.

### E. Integrate the Worker-owned Context handler

- [ ] Inject the reviewed temporary pass-through handler into the existing Worker-owned Context executor without moving work onto the IPC reader.
- [ ] For `context_prepare`, return the candidate unchanged with its provenance and correlation intact.
- [ ] For `context_validate`, return `accept` with the full correlation tuple.
- [ ] Preserve typed failure behavior if the handler raises, is unavailable, or cannot submit its reply.
- [ ] Ensure a reply is claimed/sent at most once, including races with cancellation and Worker shutdown.
- [ ] Ensure no arbitrary timeout, blocking queue operation, or new polling loop is introduced.
- [ ] Do not add DB persistence, tokenization, compaction, summary inference, or Context policy.

**Checkpoint E:** The new native gate has a minimal Worker-owned responder that preserves current candidate content and allows existing inference behavior to continue unchanged.

### F. Implement full-route revision and Tool-stage lifecycle

- [ ] Rebuild revised candidates through the complete route parse/template/media/tokenization path; never mutate or reuse the rejected processed task.
- [ ] Advance candidate revision monotonically and reject stale/duplicate replies from earlier revisions.
- [ ] Ensure a revised candidate remains in the same stage and a Tool-result continuation starts a new stage sequence.
- [ ] Ensure Tool-result continuation reuses the pinned canonical source snapshot and adds active-turn Tool messages in their original order.
- [ ] Preserve current user content, instructions, multimodal parts, and complete active-turn Tool exchanges through the no-op handler.
- [ ] Ensure final completion, route error, typed Context failure, cancellation, peer disconnect and Worker teardown release stage and logical-turn state.
- [ ] Confirm no Context event leaks to public turn events, API SSE or Toolbox execution.

**Checkpoint F:** Stage progression, revision, Tool continuation and all terminal cleanup paths preserve the established logical-turn and source-identity contracts.

### G. Focused regression coverage

- [ ] Native test: initial managed stage emits `context_prepare` with the exact correlation and pinned source identity.
- [ ] Native test: initial stage emits `context_validate` after processing and before task submission.
- [ ] Native test: no task is submitted before an `accept` decision.
- [ ] Native test: `fail` terminates without task submission.
- [ ] Native test: `revise` rebuilds the complete route, advances revision once, and does not reuse processed task/media state.
- [ ] Native test: stale, duplicate, wrong-stage, wrong-sequence, wrong-revision and wrong-gate replies are rejected.
- [ ] Native test: Tool-result continuation gets a new stage sequence and retains the same canonical source snapshot while active-turn messages evolve.
- [ ] Native test: cancellation, peer disconnect and teardown release Context waits and pinned state.
- [ ] Python test: pass-through handler preserves messages/provenance and returns correlated `accept`.
- [ ] Python test: executor remains off the IPC reader and public `on_turn_event` behavior is unchanged.
- [ ] Python test: handler failure and shutdown/cancellation races cannot double-reply or strand a native wait.
- [ ] Regression test: legacy non-persistent `model_turn` and ordinary HTTP routes retain their existing behavior.
- [ ] Regression test: public model-visible payload and Tool-call/result behavior are unchanged under the pass-through handler.
- [ ] Review tests against every task and acceptance criterion above.

**Checkpoint G:** Native stage/gate and Worker responder behavior are covered by focused tests. Test/build execution remains under the user's control.

### H. Final review and completion

- [ ] Review the complete source diff against P8.3.1-P8.3.3, P8.4.1, P8.4.2 and this task list.
- [ ] Verify every initial and Tool-resumed managed stage passes through prepare and validate exactly once per candidate revision.
- [ ] Verify `revise` never posts the rejected candidate and always rebuilds from structured messages.
- [ ] Verify legacy routes, ordinary HTTP routes, public turn events, Tool execution and lifecycle boundaries remain unchanged.
- [ ] Record exact files/functions, commits in both repositories, user-run focused commands/results and unresolved follow-ups.
- [ ] Update `docs/worker-ipc.md` only after behavior is implemented and verified; do not mark planned behavior implemented prematurely.
- [ ] Mark this slice complete only after user-run focused native and Python verification passes.

**Checkpoint H:** P8.4.3 is complete and its cross-session handoff records the next separately bounded Context Management policy slice.

## 4. Explicit non-goals

Do not implement any of the following in P8.4.3:

- [ ] Token counting policy, usable-budget/headroom calculations or context budgeting decisions.
- [ ] History compaction, truncation, summarization or summary reuse.
- [ ] Context database schema, persistence adapter or summary storage.
- [ ] Same-Worker summary inference or Tool-free summary request routing.
- [ ] Tool-result summarization or changes to Toolbox/Tool execution.
- [ ] Canonical conversation-history mutation or new conversation/message identity.
- [ ] New public HTTP/SSE events or changes to the public turn-event contract.
- [ ] Changes to Scheduler/Manager ownership, Worker selection, queueing or automatic sleep/wake.
- [ ] Changes to model loading, calibration, admission or GPU/resource policy.
- [ ] General IPC refactoring or unrelated test-suite cleanup.

These belong to later bounded slices or separate maintenance work.

## 5. Acceptance criteria

P8.4.3 is complete only when:

1. Every managed initial and Tool-resumed native inference stage emits a correlated `context_prepare` before route invocation.
2. Every managed candidate emits a correlated `context_validate` after authoritative template/media processing and before `rd.post_tasks()`.
3. Native waits use the existing Context pending-operation transport and preserve cancellation identity; no arbitrary timeout is introduced.
4. The Worker-owned executor responds through the reviewed no-policy compatibility handler without blocking the IPC reader.
5. `accept`, `revise`, and `fail` follow the P8.3.3 typed control contract.
6. A revised candidate is fully reprocessed and the rejected candidate is never submitted.
7. Tool continuations retain the pinned P8.4.2 source snapshot while active-turn messages evolve separately.
8. Context events remain private and do not alter public turn events, API SSE, Tool execution or ordinary HTTP routes.
9. Legacy/non-managed paths preserve their existing behavior.
10. Focused native and Python regression tests pass under user-run verification.
11. No Context budgeting policy, compaction, summaries or canonical history mutation is activated.

## 6. Separate follow-up: test-suite reconciliation

Test-suite reconciliation is intentionally separate from P8.4.3 implementation and must not be hidden inside this slice.

After this document is created, reconcile the user's currently failing tests as a distinct bounded task:

1. Start from the exact current user-reported test output and current branch HEAD; do not assume historical failures are still present.
2. Classify each failure as:
   - stale test expectation after an intentional architecture/UI/API change;
   - test not updated after a valid application-side fix;
   - genuine application regression;
   - fixture/mock drift or test isolation problem;
   - environment/build/setup failure.
3. Trace each failure to the current implementation and the relevant architecture/task decision before editing.
4. Fix production behavior when the application is wrong; update tests only when the expected behavior has legitimately changed.
5. Preserve regression coverage. Do not delete, broadly skip, weaken assertions, or change expected behavior merely to obtain a green suite.
6. Keep repairs grouped and targeted; record the exact test, diagnosis, changed files, commit and user-run result for each group.
7. Run tests only when the user runs them and reports results.

This reconciliation is the immediate next work item after the slice document is committed. It is not authorization to begin P8.4.3 implementation.

## 7. Implementation discipline

- Keep changes narrow and grouped by the task list above.
- Do not refactor unrelated native route, IPC, Worker, Scheduler, Manager or API behavior.
- Do not assume a current code path is correct without tracing it against the current branch.
- Use GitHub repository tools to inspect and edit source/document files. Do not use Desktop Commander or remote desktop access.
- Do not run local commands, tests, builds, model loads, inference, benchmarks, GPU queries or hardware checks. The user performs all execution and reports the results.
- Tests may be authored or updated as part of implementation. Record exact commands for the user to run; never claim an unrun test passed.
- Keep commits scoped to the task group and repository. Record each commit SHA and purpose.
- After each task group, report changed files/functions, completed checklist items, unresolved decisions and the next bounded task group.
- Update this document as decisions are made; do not silently expand the slice.
- If source inspection reveals a dependency outside this boundary, record it as a follow-up instead of implementing it here.

## 8. Cross-session handoff and collaboration

This slice may span multiple ChatGPT sessions. This section and the task groups above are the durable handoff; update them as implementation progresses so a new session can continue without relying on chat history.

### Repository and implementation workflow

- Application repository: `napolonia/betterVRAMd`, branch `vmm-sleep-wake`.
- Native repository: `napolonia/llama.cpp`, branch `bettervramd-vmm`.
- Use GitHub repository tools for source inspection, edits and commits. Do **not** use Desktop Commander or remote desktop access.
- Do not run local commands, tests, builds, model loads, inference, benchmarks, GPU queries or hardware checks. The user will perform all execution.
- The user prefers bounded implementation slices and targeted checkpoints. Do not expand a task group into unrelated cleanup.
- Preserve the architecture boundaries: canonical history belongs to `ConversationDatabase`; Scheduler owns automatic sleep/wake; Worker owns the backend, Tool wait and Context executor; Toolbox executes Tools separately; native llama.cpp owns prompt processing/tokenization and hard prompt limits.
- Do not connect Context policy, persistence, compaction or summaries in P8.4.3.

### Required handoff update at each session boundary

Before ending a session, update this document with:

1. The last completed task group/checkpoint and any partially completed items.
2. Exact files/functions changed and relevant commit SHAs in each repository.
3. Decisions confirmed, unresolved questions and discovered follow-up dependencies.
4. Focused test/build commands for the user to run, plus results only after the user reports them. Never imply unrun tests passed.
5. The single next task group and its first concrete inspection or implementation action.
6. The separate test-suite reconciliation status, without mixing its changes into P8.4.3.

A new ChatGPT session must:

1. Read this slice document first.
2. Inspect the current GitHub branch heads and source state; do not trust recorded SHAs as proof that no later changes exist.
3. Re-read the relevant P8.3.1-P8.3.3 decisions, P8.4.1 and P8.4.2 records, Context Architecture Sections 20-21, and `docs/worker-ipc.md`.
4. Resume from the last recorded checkpoint without restarting completed groups.
5. Use GitHub tools only for implementation and leave all test/build execution to the user.

## 9. Initial handoff

**Completed before implementation:** P8.4.1 transport and P8.4.2 source handoff are recorded as complete. The user most recently reported the native command:

```bash
cmake --build build-cuda --target test-server-ipc -j2 &&
ctest --test-dir build-cuda -R '^test-server-ipc$' --output-on-failure
```

Result: native target compiled/linked; CTest `test-server-ipc` passed 1/1 (3.15 seconds test time, 3.17 seconds total). This is focused native IPC verification, not a full native suite or inference validation.

**P8.4.3 implementation status:** Not started. No P8.4.3 source files changed.

**Immediate next action:** Reconcile the user's current test failures as a separate task, using fresh failure output and current source. No current P8.4.3 implementation should begin until that reconciliation step is complete or the user explicitly reprioritizes it.

**Known unresolved decision before P8.4.3 implementation:** Confirm the temporary no-policy pass-through handler contract in Task Group B. Proposed behavior is unchanged candidate/provenance on prepare and `accept` on validate. The P8.4.1 executor currently fails explicitly when no handler is configured; do not assume that should remain the runtime behavior once the route gate is connected.


## 10. Separate test-suite reconciliation checkpoint (2026-12-21)

This work is separate from P8.4.3 implementation. P8.4.3 remains planned and no native Context stage/gate source changes have been made.

### Baseline reported by user

User ran `.venv/bin/python -m pytest -q` on 2026-12-21:

- 2,537 passed
- 46 failed
- 249.57 seconds

Failures were grouped into:
- 25 conversation API failures (mostly HTTP 400, plus two generation-metadata expectation mismatches)
- 1 streaming retry HTTP 500
- 2 Manager thinking-capability lifecycle failures
- 9 plugin approval/invocation failures
- 3 plugin continuation/tool delivery usage or fixture failures
- 1 Web Search package version expectation
- 1 Manager retry call expectation
- 4 Worker stop lifecycle fixture failures

### Diagnoses and changes made; user verification pending

| Failure cluster | Diagnosis | Changes |
|---|---|---|
| Conversation turn submissions returning 400 | API persisted `reasoning_budget_tokens=None`; DB correctly rejects a null optional integer. The same shared path affected text, image, Library, and retry/idempotency cases. | Omit the optional generation option when unset. Commit `b65e632e`. |
| Two assistant metadata equality failures | API emitted `reasoning_tokens: null` when no measurement existed; optional metadata should remain absent. | Include the metadata key only when a valid count exists. Commit `b65e632e`. |
| Manager unsupported-thinking tests | Manager checked reasoning-channel availability but not per-request thinking-toggle capability. A template can expose a reasoning channel without supporting the toggle. | Require both `supports_reasoning_channel` and `supports_thinking_toggle` for explicit per-request thinking mode, for cached and freshly discovered capabilities. Commit `dc6c58cf`. |
| Plugin approval/invocation tests | Unit fixtures constructed `BetterVRAMdAPI` via `object.__new__` but omitted installed-manifest resolution state. The production API resolves declared actions through the installed registry. | Inject an explicit in-memory manifest resolver in these focused event/approval fixtures. Commits `9bc2c5d0`, `a93202a1`. |
| Tool-loop and resumed-continuation usage expectations | Usage totals now include the optional `reasoning_tokens` field, represented as `None` when unavailable. The older expected dictionaries listed only prompt/completion counts. | Update expected usage shape without weakening value assertions. Commits `5341e45b`, `6b5f1bd2`. |
| Tool retry delivery fixture | The retry request fixture predates the `native_model_turn` field now forwarded by Manager retry. | Add `native_model_turn=False` to the fixture. Commit `32753919`. |
| Manager retry call expectation | Manager retry now forwards the native logical-turn ownership flag. | Assert `native_model_turn=False` for the legacy request fixture. Commit `bface1276`. |
| Worker stop lifecycle fixtures | These tests construct `WorkerProcess` with `__new__` and bypass `__init__`, so the new Context executor field was absent. Normal Worker construction initializes it. | Initialize the field in the test fixture. Commit `38d6545a`. |
| Web Search package version | The workspace manifest is now version `0.2.5`; the test still asserted the older `0.2.1`. | Align the assertion with the current package manifest. Commit `cfe38aa1`. |
| Streaming retry HTTP 500 | The test's synthetic historical request omitted `reasoning_budget_tokens`, which the current retry path reads from the request snapshot. | Add the optional field to the synthetic request fixture. Commit `40061748`. |

### Focused verification requested from user

The assistant has not run any tests. After the above changes, user should run:

```bash
.venv/bin/python -m pytest -q \
  tests/test_conversation_api.py \
  tests/test_manager_module_lifecycle.py \
  tests/test_plugin_approval_resolution.py \
  tests/test_plugin_invocation_events.py \
  tests/test_plugin_chat_continuations.py \
  tests/test_plugin_chat_tool_delivery.py \
  tests/test_plugin_chat_tool_loop.py \
  tests/test_plugin_package_builder.py \
  tests/test_request_phases.py \
  tests/test_sleep_wake_lifecycle.py
```

Record the exact result here before proceeding. If any failures remain, inspect the new traceback/assertion against current source; do not assume the initial diagnosis was complete. Only after these focused results are reviewed should the user decide whether to rerun the full suite.

### Current checkpoint

- Production fixes committed: `b65e632e`, `dc6c58cf`, `a427e887` (unknown cached thinking capability now refreshes before rejection).
- Test-fixture/expectation updates committed: `9bc2c5d0`, `a93202a1`, `32753919`, `5341e45b`, `6b5f1bd2`, `bface1276`, `38d6545a`, `cfe38aa1`, `40061748`.
- Focused verification: pending user run.
- P8.4.3 implementation: not started.
- Next action: user runs the focused command above and reports the result; then reconcile any remaining failures individually.


### User caution and behavior-preservation review (2026-12-21)

User explicitly warned that this failure batch may overlap recent, not-yet-retested fixes to:
- Edit-message / edit-and-resubmit generation-option persistence.
- Chat Thinking checkbox ON/OFF behavior.

Do not treat these as unrelated stale tests, and do not request the focused batch or full suite until the following review is complete.

#### Edit-message behavior to preserve

- Database generation-options serializer intentionally accepts and validates `reasoning_budget_tokens` as a non-negative integer; it must not be weakened to accept arbitrary null/invalid values.
- Commits `0f79280` and `740b437` added/persisted this field. User previously ran the focused persistence checks successfully (2 passed).
- WebUI edit and branch-resubmit paths construct generation options containing `reasoning_budget_tokens`; they include the explicit `thinking` boolean when the selected model advertises reasoning support.
- Edit/resubmit must preserve selected model and generation settings; an explicit `thinking: false` is meaningful and must not be dropped.
- The new conversation-turn route currently builds the persistence dictionary with `reasoning_budget_tokens` even when the API default is `None`. Commit `b65e632e` changed this route to omit the key when unset. This is a proposed consistency fix at the route boundary, not a change to the strict database serializer or edit endpoint. It remains unverified and must be reviewed against the current intended API contract before being treated as final.

#### Thinking ON/OFF behavior to preserve

- Native Worker model-turn generation must forward explicit `true` and `false` as `generation.chat_template_kwargs.enable_thinking`; do not add `reasoning_effort` or replace this with a top-level `thinking` field.
- The llama.cpp chat-completion backend uses the same `chat_template_kwargs.enable_thinking` mapping.
- When OFF, hidden reasoning text must not be exposed in the assistant result/events, but reasoning token counts remain available for accounting.
- Relevant existing regression coverage is in `tests/test_manager_parallel_inference.py` and `tests/test_llama_cpp_chat.py`; prior commits include `0c02a3a` and `09ab523`, and the established template-only switch tests were updated in `990f570f5968a172db567ce63b4af9f262ce7326`.
- Manager capability validation added in this reconciliation checks both `supports_reasoning_channel` and `supports_thinking_toggle`. The two failing Manager lifecycle tests explicitly expect unsupported toggles to be rejected before generation (and to sleep a newly awakened healthy Worker). These are intentional behavior tests, not stale lifecycle expectations.
- **Review finding:** current WebUI `updateThinkingControl()` enables the checkbox based on `supports_reasoning_channel` alone, while Manager now also requires `supports_thinking_toggle`. Edit/branch generation-option construction and ordinary chat submission also key off reasoning-channel support. This capability-gate mismatch must be resolved deliberately so the UI never offers a toggle that the Manager will reject, while preserving explicit OFF as `false` for supported models.

#### Hold point

- Do not ask the user to run the previously proposed combined focused command yet.
- Do not label the two Manager failures stale.
- Review the UI capability predicate and all three submission paths (ordinary Chat, in-place edit, branch edit/regenerate) together with the native true/false forwarding tests.
- Review the edit generation-options serializer and the new-turn persistence route together; keep strict DB validation.
- Revisit the plugin test fixture changes separately. In particular, the injected manifest resolver in the two plugin fixture commits is a test seam and must not mask installed-registry behavior that those tests intend to cover.
- After these reviews, update this checkpoint with the final code/test changes and only then request a targeted user-run batch.

### Behavior-preservation review completed (2026-12-21)

The hold point above is now cleared for a **targeted user-run verification only**. No tests, builds, model loads, or inference runs were performed by the assistant.

#### Thinking capability contract and UI alignment

- Reviewed the native llama.cpp capability implementation in `common/chat.cpp`:
  - `supports_reasoning_channel` is determined by whether the template accepts `enable_thinking=true`.
  - `supports_thinking_toggle` is true only when reasoning-channel support exists **and** rendering with `enable_thinking=true` differs from rendering with `false`.
  - Therefore the Manager's requirement for both flags is intentional and correctly reflects the native capability contract.
- Python `LlamaCppBackend.get_chat_capabilities()` reads and validates both flags as strict booleans. It does not conflate channel support with actual toggle support.
- Added `supportsPerRequestThinking()` in the WebUI and applied it consistently to:
  - Thinking checkbox visibility/enabled state.
  - Ordinary Chat submission.
  - In-place edit-and-resubmit.
  - Branch edit/resubmit.
- The checkbox is hidden when per-request switching is unsupported. For supported templates, the selected per-model preference is still sent as an explicit boolean, including `false`.
- Regenerate already submits the checkbox value only when the control is enabled, so explicit OFF remains `false` and unsupported models omit the field.
- Added static WebUI regression coverage for the capability predicate and all submission paths.
- Native Worker and llama.cpp backend forwarding were inspected and left unchanged:
  - Explicit true/false still maps to `chat_template_kwargs.enable_thinking`.
  - No `reasoning_effort` substitution or top-level `thinking` replacement was introduced.
  - Existing Manager result finalization continues to suppress hidden reasoning text when OFF while retaining reasoning-token accounting.
- Manager's two lifecycle tests are intentional:
  - A cached explicit false capability rejects before model preparation.
  - Unknown cached capabilities are refreshed after preparation; a newly discovered unsupported toggle rejects generation and sleeps the healthy Worker.
  - The temporary earlier behavior that rejected unknown cached capabilities was reverted by `a427e887`; the final implementation is correct.

Commits:
- `170841fa`: align WebUI Thinking controls and payload gates with the native toggle capability.
- `524214f2`, `d5e23e9c`, `001ecc00`: add and refine static regression coverage for ordinary Chat, edit, branch, regenerate, and explicit OFF behavior.

#### Edit-message and generation-option persistence

- Rechecked the strict `ConversationDatabase._serialize_generation_options()` contract. It still accepts `reasoning_budget_tokens` only as a non-negative integer and rejects null, booleans, and invalid values. No serializer relaxation was made.
- The edit endpoint continues to persist the generation-options object supplied by the WebUI. The current edit and branch builders supply only supported fields, include the numeric reasoning budget, and include the Thinking boolean only when the selected template supports the toggle.
- Reviewed `b65e632e`: the ordinary `/v1/conversations/{id}/turns` route now omits `reasoning_budget_tokens` from the persisted options when its value is `None`. This is correct optional-field handling at the API boundary, not a weakening of database validation and not a change to edit persistence.
- The same commit omits `reasoning_tokens` from assistant generation metadata when no measurement is available, matching the existing optional metadata contract.
- The synthetic streaming-retry request fixture now includes `reasoning_budget_tokens=None`, because the retry path reads that optional request attribute.

#### Plugin and fixture reconciliation

- The manifest-resolver injections in `9bc2c5d0` and `a93202a1` are appropriate test seams: those tests construct `BetterVRAMdAPI` with `object.__new__` and explicitly test durable event/approval behavior using an in-memory manifest. They do not claim to test installed-registry discovery. Their manifests have no config schema, so the path under test does not need `plugin_config_store`.
- The plugin-declared failure path previously persisted and returned the plugin's untrusted error message. It now preserves the bounded error code but uses a generic message in the returned Tool result and durable event. This addresses the existing safety regression without changing successful Tool execution.
  - Commit `26b2e2cb`.
- Other fixture/expectation changes were checked against current contracts:
  - `native_model_turn=False` on synthetic legacy retry requests.
  - `reasoning_tokens=None` in Tool-loop usage totals when the model supplies no measurement; the usage accumulator deliberately includes all three counters as nullable values.
  - `_context_event_executor=None` for manually constructed Worker fixtures that bypass `__init__`.
  - Web Search package version assertion updated to the actual manifest version `0.2.5`.
- No lifecycle boundary, Tool execution path, native Worker true/false behavior, or P8 Context implementation was changed as part of this review.

#### Targeted verification for the user

Please run these commands locally. The assistant has not executed them.

Python regression batch:

```bash
.venv/bin/python -m pytest -q \
  tests/test_conversation_api.py \
  tests/test_manager_module_lifecycle.py \
  tests/test_manager_parallel_inference.py \
  tests/test_llama_cpp_chat.py \
  tests/test_plugin_approval_resolution.py \
  tests/test_plugin_invocation_events.py \
  tests/test_plugin_chat_continuations.py \
  tests/test_plugin_chat_tool_delivery.py \
  tests/test_plugin_chat_tool_loop.py \
  tests/test_plugin_package_builder.py \
  tests/test_request_phases.py \
  tests/test_sleep_wake_lifecycle.py
```

WebUI regression:

```bash
node --test tests/test_webui_chat_interactions.js
```

Report both exact results before any full-suite rerun. If anything fails, reconcile that failure against the current source rather than reverting the recent edit/Thinking behavior or relabeling intentional Manager lifecycle tests as stale.

#### Current checkpoint

- Behavior-preservation review: complete.
- Targeted verification: pending user run.
- P8.4.3 native stage/gate implementation: not started.
- Next step after results: fix only confirmed remaining failures, then decide whether to rerun the full suite.

### Targeted verification checkpoint (user-run, 2026-12-21)

The user ran the requested Python regression batch and WebUI test. Results:

- Python batch: **347 passed, 6 failed** in 49.97s.
- WebUI: **70 passed, 0 failed**.

The six Python failures were traced to three distinct causes:

1. **Runtime exception detail persisted in a Tool event**
   - The previous sanitization change covered plugin-declared failure responses, but the failing test exercises a runtime exception after dispatch.
   - The runtime wrapper still persisted the exception text, leaking private runtime detail into the durable event.
   - Fixed by retaining the exception's bounded error code and storing the generic message "Tool action failed during execution." The original exception is still re-raised unchanged to preserve caller behavior.
   - Commit: 5ef48a71.

2. **Web Search package-builder test expected an obsolete download path**
   - The Web Search source manifest now contains a pinned SHA-256 for its service archive.
   - The builder downloads and computes a digest only when the source manifest omits one. The test's mocked urlopen was therefore never called, and its expectation of the mock payload digest was stale.
   - Updated the test to assert that the generated package preserves the source manifest's pinned digest. The separate test for computing a missing digest remains in place.
   - Commit: 770d671e.

3. **Three duplicate WorkerProcess test fixtures were not updated**
   - tests/test_sleep_wake_lifecycle.py contains four repeated worker fixture definitions. The earlier edit initialized _context_event_executor in only the first one.
   - Updated the remaining three fixtures to initialize it to None, matching the already-updated first fixture and the manually constructed Worker shell.
   - Commit: 833c5b9b.

No tests, builds, model loads, or inference runs were performed by the assistant. The user should now rerun only the three affected files:

```bash
.venv/bin/python -m pytest -q \\
  tests/test_plugin_invocation_events.py \\
  tests/test_plugin_package_builder.py \\
  tests/test_sleep_wake_lifecycle.py
```

If these pass, the prior 347 passing tests and the 70 WebUI tests remain valid for the exact code revision already tested, but the Python batch should still be rerun once as a whole after this small reconciliation to establish a clean combined result.

P8.4.3 native stage/gate implementation remains unstarted.

### Full-suite regression reconciliation (2026-12-21)

User ran `.venv/bin/python -m pytest -q`:
- 2,582 passed.
- 1 failed: `tests/test_dashboard_feedback.py::test_chat_composer_keeps_model_and_thinking_controls_in_toolbar_and_supports_enter_send`.

This is a stale static assertion, not a WebUI regression. The test required the old unconditional `wrap.hidden = false;` behavior. The current capability-aware implementation correctly uses `wrap.hidden = !supported;`, hiding the per-request Thinking control when the selected model's template does not support switching. The dedicated WebUI regression test already verifies this contract and passed all 70 tests.

Updated the stale assertion to require `wrap.hidden = !supported;`.

Commit: `74aef094`.

Verification pending: user should rerun the single dashboard test, then the full suite. No tests were run by the assistant. P8.4.3 native stage/gate implementation remains not started.


### Final regression and browser verification checkpoint (user-run, 2026-12-21)

The user reran the complete JavaScript and Python suites after the dashboard assertion correction and confirmed both relevant features in the browser.

Automated results:

- `node --test tests/*.js`: **155 passed, 0 failed**.
- `.venv/bin/python -m pytest -q`: **2,583 passed, 0 failed** in 262.76 seconds.
- Combined automated result: **2,738 passed, 0 failed**.

Manual browser verification:

- The user tested the WebUI in-browser and confirmed that both recently reviewed features continue to work correctly:
  - Per-request Thinking control behavior.
  - Edit-message / edit-and-resubmit behavior.

This completes the test-suite reconciliation and behavior-preservation verification checkpoint. The full automated suite is green, and the user has confirmed the relevant behavior in the actual browser.

**P8.4.3 status:** The prerequisite regression gate is cleared. P8.4.3 native stage/gate implementation is now **ready to start**. No P8.4.3 implementation is recorded as completed by this checkpoint; the next work remains Task Group A, reconfirming the exact current native and Worker source paths before any implementation changes. --output-on-failure
```

Application:
```bash
.venv/bin/python -m pytest -q tests/test_conversation_api.py -k 'queued_context_refresh'
.venv/bin/python -m pytest -q tests/test_scheduler_parallel.py -k 'opaque_context_source'
.venv/bin/python -m pytest -q tests/test_manager_parallel_inference.py -k 'dispatches_native_model_turn'
```

No tests or builds have been run by the assistant. The implementation and focused regression tests are committed; the user's execution and results are required before treating Checkpoint C as verified.

### D. Emit native validation events at the task-submission boundary

- [ ] Locate the authoritative post-template, post-text/MTMD processing point immediately before `rd.post_tasks()`.
- [ ] Build `context_validate` from native measurements, not estimates from Python.
- [ ] Include at minimum processed server token-list count, effective slot context capacity, output-token limit/reserve, modality/MTMD path, and available media/model-position accounting as distinct metrics.
- [ ] Register and wait for the matching `context_decision` through the existing native Context pending-operation mechanism.
- [ ] On `accept`, submit the already processed task exactly once.
- [ ] On `fail`, return a typed logical-turn failure without submitting a task.
- [ ] On `revise`, do not submit the rejected task; advance candidate revision exactly once and pass the replacement candidate to the full route-rebuild path.
- [ ] Ensure every initial and Tool-resumed stage reaches this same validation boundary.
- [ ] Ensure ordinary HTTP routes do not acquire this gate.

**Checkpoint D:** Every managed stage is validated after authoritative processing and before task submission; rejected candidates cannot reach the scheduler.

### E. Integrate the Worker-owned Context handler

- [ ] Inject the reviewed temporary pass-through handler into the existing Worker-owned Context executor without moving work onto the IPC reader.
- [ ] For `context_prepare`, return the candidate unchanged with its provenance and correlation intact.
- [ ] For `context_validate`, return `accept` with the full correlation tuple.
- [ ] Preserve typed failure behavior if the handler raises, is unavailable, or cannot submit its reply.
- [ ] Ensure a reply is claimed/sent at most once, including races with cancellation and Worker shutdown.
- [ ] Ensure no arbitrary timeout, blocking queue operation, or new polling loop is introduced.
- [ ] Do not add DB persistence, tokenization, compaction, summary inference, or Context policy.

**Checkpoint E:** The new native gate has a minimal Worker-owned responder that preserves current candidate content and allows existing inference behavior to continue unchanged.

### F. Implement full-route revision and Tool-stage lifecycle

- [ ] Rebuild revised candidates through the complete route parse/template/media/tokenization path; never mutate or reuse the rejected processed task.
- [ ] Advance candidate revision monotonically and reject stale/duplicate replies from earlier revisions.
- [ ] Ensure a revised candidate remains in the same stage and a Tool-result continuation starts a new stage sequence.
- [ ] Ensure Tool-result continuation reuses the pinned canonical source snapshot and adds active-turn Tool messages in their original order.
- [ ] Preserve current user content, instructions, multimodal parts, and complete active-turn Tool exchanges through the no-op handler.
- [ ] Ensure final completion, route error, typed Context failure, cancellation, peer disconnect and Worker teardown release stage and logical-turn state.
- [ ] Confirm no Context event leaks to public turn events, API SSE or Toolbox execution.

**Checkpoint F:** Stage progression, revision, Tool continuation and all terminal cleanup paths preserve the established logical-turn and source-identity contracts.

### G. Focused regression coverage

- [ ] Native test: initial managed stage emits `context_prepare` with the exact correlation and pinned source identity.
- [ ] Native test: initial stage emits `context_validate` after processing and before task submission.
- [ ] Native test: no task is submitted before an `accept` decision.
- [ ] Native test: `fail` terminates without task submission.
- [ ] Native test: `revise` rebuilds the complete route, advances revision once, and does not reuse processed task/media state.
- [ ] Native test: stale, duplicate, wrong-stage, wrong-sequence, wrong-revision and wrong-gate replies are rejected.
- [ ] Native test: Tool-result continuation gets a new stage sequence and retains the same canonical source snapshot while active-turn messages evolve.
- [ ] Native test: cancellation, peer disconnect and teardown release Context waits and pinned state.
- [ ] Python test: pass-through handler preserves messages/provenance and returns correlated `accept`.
- [ ] Python test: executor remains off the IPC reader and public `on_turn_event` behavior is unchanged.
- [ ] Python test: handler failure and shutdown/cancellation races cannot double-reply or strand a native wait.
- [ ] Regression test: legacy non-persistent `model_turn` and ordinary HTTP routes retain their existing behavior.
- [ ] Regression test: public model-visible payload and Tool-call/result behavior are unchanged under the pass-through handler.
- [ ] Review tests against every task and acceptance criterion above.

**Checkpoint G:** Native stage/gate and Worker responder behavior are covered by focused tests. Test/build execution remains under the user's control.

### H. Final review and completion

- [ ] Review the complete source diff against P8.3.1-P8.3.3, P8.4.1, P8.4.2 and this task list.
- [ ] Verify every initial and Tool-resumed managed stage passes through prepare and validate exactly once per candidate revision.
- [ ] Verify `revise` never posts the rejected candidate and always rebuilds from structured messages.
- [ ] Verify legacy routes, ordinary HTTP routes, public turn events, Tool execution and lifecycle boundaries remain unchanged.
- [ ] Record exact files/functions, commits in both repositories, user-run focused commands/results and unresolved follow-ups.
- [ ] Update `docs/worker-ipc.md` only after behavior is implemented and verified; do not mark planned behavior implemented prematurely.
- [ ] Mark this slice complete only after user-run focused native and Python verification passes.

**Checkpoint H:** P8.4.3 is complete and its cross-session handoff records the next separately bounded Context Management policy slice.

## 4. Explicit non-goals

Do not implement any of the following in P8.4.3:

- [ ] Token counting policy, usable-budget/headroom calculations or context budgeting decisions.
- [ ] History compaction, truncation, summarization or summary reuse.
- [ ] Context database schema, persistence adapter or summary storage.
- [ ] Same-Worker summary inference or Tool-free summary request routing.
- [ ] Tool-result summarization or changes to Toolbox/Tool execution.
- [ ] Canonical conversation-history mutation or new conversation/message identity.
- [ ] New public HTTP/SSE events or changes to the public turn-event contract.
- [ ] Changes to Scheduler/Manager ownership, Worker selection, queueing or automatic sleep/wake.
- [ ] Changes to model loading, calibration, admission or GPU/resource policy.
- [ ] General IPC refactoring or unrelated test-suite cleanup.

These belong to later bounded slices or separate maintenance work.

## 5. Acceptance criteria

P8.4.3 is complete only when:

1. Every managed initial and Tool-resumed native inference stage emits a correlated `context_prepare` before route invocation.
2. Every managed candidate emits a correlated `context_validate` after authoritative template/media processing and before `rd.post_tasks()`.
3. Native waits use the existing Context pending-operation transport and preserve cancellation identity; no arbitrary timeout is introduced.
4. The Worker-owned executor responds through the reviewed no-policy compatibility handler without blocking the IPC reader.
5. `accept`, `revise`, and `fail` follow the P8.3.3 typed control contract.
6. A revised candidate is fully reprocessed and the rejected candidate is never submitted.
7. Tool continuations retain the pinned P8.4.2 source snapshot while active-turn messages evolve separately.
8. Context events remain private and do not alter public turn events, API SSE, Tool execution or ordinary HTTP routes.
9. Legacy/non-managed paths preserve their existing behavior.
10. Focused native and Python regression tests pass under user-run verification.
11. No Context budgeting policy, compaction, summaries or canonical history mutation is activated.

## 6. Separate follow-up: test-suite reconciliation

Test-suite reconciliation is intentionally separate from P8.4.3 implementation and must not be hidden inside this slice.

After this document is created, reconcile the user's currently failing tests as a distinct bounded task:

1. Start from the exact current user-reported test output and current branch HEAD; do not assume historical failures are still present.
2. Classify each failure as:
   - stale test expectation after an intentional architecture/UI/API change;
   - test not updated after a valid application-side fix;
   - genuine application regression;
   - fixture/mock drift or test isolation problem;
   - environment/build/setup failure.
3. Trace each failure to the current implementation and the relevant architecture/task decision before editing.
4. Fix production behavior when the application is wrong; update tests only when the expected behavior has legitimately changed.
5. Preserve regression coverage. Do not delete, broadly skip, weaken assertions, or change expected behavior merely to obtain a green suite.
6. Keep repairs grouped and targeted; record the exact test, diagnosis, changed files, commit and user-run result for each group.
7. Run tests only when the user runs them and reports results.

This reconciliation is the immediate next work item after the slice document is committed. It is not authorization to begin P8.4.3 implementation.

## 7. Implementation discipline

- Keep changes narrow and grouped by the task list above.
- Do not refactor unrelated native route, IPC, Worker, Scheduler, Manager or API behavior.
- Do not assume a current code path is correct without tracing it against the current branch.
- Use GitHub repository tools to inspect and edit source/document files. Do not use Desktop Commander or remote desktop access.
- Do not run local commands, tests, builds, model loads, inference, benchmarks, GPU queries or hardware checks. The user performs all execution and reports the results.
- Tests may be authored or updated as part of implementation. Record exact commands for the user to run; never claim an unrun test passed.
- Keep commits scoped to the task group and repository. Record each commit SHA and purpose.
- After each task group, report changed files/functions, completed checklist items, unresolved decisions and the next bounded task group.
- Update this document as decisions are made; do not silently expand the slice.
- If source inspection reveals a dependency outside this boundary, record it as a follow-up instead of implementing it here.

## 8. Cross-session handoff and collaboration

This slice may span multiple ChatGPT sessions. This section and the task groups above are the durable handoff; update them as implementation progresses so a new session can continue without relying on chat history.

### Repository and implementation workflow

- Application repository: `napolonia/betterVRAMd`, branch `vmm-sleep-wake`.
- Native repository: `napolonia/llama.cpp`, branch `bettervramd-vmm`.
- Use GitHub repository tools for source inspection, edits and commits. Do **not** use Desktop Commander or remote desktop access.
- Do not run local commands, tests, builds, model loads, inference, benchmarks, GPU queries or hardware checks. The user will perform all execution.
- The user prefers bounded implementation slices and targeted checkpoints. Do not expand a task group into unrelated cleanup.
- Preserve the architecture boundaries: canonical history belongs to `ConversationDatabase`; Scheduler owns automatic sleep/wake; Worker owns the backend, Tool wait and Context executor; Toolbox executes Tools separately; native llama.cpp owns prompt processing/tokenization and hard prompt limits.
- Do not connect Context policy, persistence, compaction or summaries in P8.4.3.

### Required handoff update at each session boundary

Before ending a session, update this document with:

1. The last completed task group/checkpoint and any partially completed items.
2. Exact files/functions changed and relevant commit SHAs in each repository.
3. Decisions confirmed, unresolved questions and discovered follow-up dependencies.
4. Focused test/build commands for the user to run, plus results only after the user reports them. Never imply unrun tests passed.
5. The single next task group and its first concrete inspection or implementation action.
6. The separate test-suite reconciliation status, without mixing its changes into P8.4.3.

A new ChatGPT session must:

1. Read this slice document first.
2. Inspect the current GitHub branch heads and source state; do not trust recorded SHAs as proof that no later changes exist.
3. Re-read the relevant P8.3.1-P8.3.3 decisions, P8.4.1 and P8.4.2 records, Context Architecture Sections 20-21, and `docs/worker-ipc.md`.
4. Resume from the last recorded checkpoint without restarting completed groups.
5. Use GitHub tools only for implementation and leave all test/build execution to the user.

## 9. Initial handoff

**Completed before implementation:** P8.4.1 transport and P8.4.2 source handoff are recorded as complete. The user most recently reported the native command:

```bash
cmake --build build-cuda --target test-server-ipc -j2 &&
ctest --test-dir build-cuda -R '^test-server-ipc$' --output-on-failure
```

Result: native target compiled/linked; CTest `test-server-ipc` passed 1/1 (3.15 seconds test time, 3.17 seconds total). This is focused native IPC verification, not a full native suite or inference validation.

**P8.4.3 implementation status:** Not started. No P8.4.3 source files changed.

**Immediate next action:** Reconcile the user's current test failures as a separate task, using fresh failure output and current source. No current P8.4.3 implementation should begin until that reconciliation step is complete or the user explicitly reprioritizes it.

**Known unresolved decision before P8.4.3 implementation:** Confirm the temporary no-policy pass-through handler contract in Task Group B. Proposed behavior is unchanged candidate/provenance on prepare and `accept` on validate. The P8.4.1 executor currently fails explicitly when no handler is configured; do not assume that should remain the runtime behavior once the route gate is connected.


## 10. Separate test-suite reconciliation checkpoint (2026-12-21)

This work is separate from P8.4.3 implementation. P8.4.3 remains planned and no native Context stage/gate source changes have been made.

### Baseline reported by user

User ran `.venv/bin/python -m pytest -q` on 2026-12-21:

- 2,537 passed
- 46 failed
- 249.57 seconds

Failures were grouped into:
- 25 conversation API failures (mostly HTTP 400, plus two generation-metadata expectation mismatches)
- 1 streaming retry HTTP 500
- 2 Manager thinking-capability lifecycle failures
- 9 plugin approval/invocation failures
- 3 plugin continuation/tool delivery usage or fixture failures
- 1 Web Search package version expectation
- 1 Manager retry call expectation
- 4 Worker stop lifecycle fixture failures

### Diagnoses and changes made; user verification pending

| Failure cluster | Diagnosis | Changes |
|---|---|---|
| Conversation turn submissions returning 400 | API persisted `reasoning_budget_tokens=None`; DB correctly rejects a null optional integer. The same shared path affected text, image, Library, and retry/idempotency cases. | Omit the optional generation option when unset. Commit `b65e632e`. |
| Two assistant metadata equality failures | API emitted `reasoning_tokens: null` when no measurement existed; optional metadata should remain absent. | Include the metadata key only when a valid count exists. Commit `b65e632e`. |
| Manager unsupported-thinking tests | Manager checked reasoning-channel availability but not per-request thinking-toggle capability. A template can expose a reasoning channel without supporting the toggle. | Require both `supports_reasoning_channel` and `supports_thinking_toggle` for explicit per-request thinking mode, for cached and freshly discovered capabilities. Commit `dc6c58cf`. |
| Plugin approval/invocation tests | Unit fixtures constructed `BetterVRAMdAPI` via `object.__new__` but omitted installed-manifest resolution state. The production API resolves declared actions through the installed registry. | Inject an explicit in-memory manifest resolver in these focused event/approval fixtures. Commits `9bc2c5d0`, `a93202a1`. |
| Tool-loop and resumed-continuation usage expectations | Usage totals now include the optional `reasoning_tokens` field, represented as `None` when unavailable. The older expected dictionaries listed only prompt/completion counts. | Update expected usage shape without weakening value assertions. Commits `5341e45b`, `6b5f1bd2`. |
| Tool retry delivery fixture | The retry request fixture predates the `native_model_turn` field now forwarded by Manager retry. | Add `native_model_turn=False` to the fixture. Commit `32753919`. |
| Manager retry call expectation | Manager retry now forwards the native logical-turn ownership flag. | Assert `native_model_turn=False` for the legacy request fixture. Commit `bface1276`. |
| Worker stop lifecycle fixtures | These tests construct `WorkerProcess` with `__new__` and bypass `__init__`, so the new Context executor field was absent. Normal Worker construction initializes it. | Initialize the field in the test fixture. Commit `38d6545a`. |
| Web Search package version | The workspace manifest is now version `0.2.5`; the test still asserted the older `0.2.1`. | Align the assertion with the current package manifest. Commit `cfe38aa1`. |
| Streaming retry HTTP 500 | The test's synthetic historical request omitted `reasoning_budget_tokens`, which the current retry path reads from the request snapshot. | Add the optional field to the synthetic request fixture. Commit `40061748`. |

### Focused verification requested from user

The assistant has not run any tests. After the above changes, user should run:

```bash
.venv/bin/python -m pytest -q \
  tests/test_conversation_api.py \
  tests/test_manager_module_lifecycle.py \
  tests/test_plugin_approval_resolution.py \
  tests/test_plugin_invocation_events.py \
  tests/test_plugin_chat_continuations.py \
  tests/test_plugin_chat_tool_delivery.py \
  tests/test_plugin_chat_tool_loop.py \
  tests/test_plugin_package_builder.py \
  tests/test_request_phases.py \
  tests/test_sleep_wake_lifecycle.py
```

Record the exact result here before proceeding. If any failures remain, inspect the new traceback/assertion against current source; do not assume the initial diagnosis was complete. Only after these focused results are reviewed should the user decide whether to rerun the full suite.

### Current checkpoint

- Production fixes committed: `b65e632e`, `dc6c58cf`, `a427e887` (unknown cached thinking capability now refreshes before rejection).
- Test-fixture/expectation updates committed: `9bc2c5d0`, `a93202a1`, `32753919`, `5341e45b`, `6b5f1bd2`, `bface1276`, `38d6545a`, `cfe38aa1`, `40061748`.
- Focused verification: pending user run.
- P8.4.3 implementation: not started.
- Next action: user runs the focused command above and reports the result; then reconcile any remaining failures individually.


### User caution and behavior-preservation review (2026-12-21)

User explicitly warned that this failure batch may overlap recent, not-yet-retested fixes to:
- Edit-message / edit-and-resubmit generation-option persistence.
- Chat Thinking checkbox ON/OFF behavior.

Do not treat these as unrelated stale tests, and do not request the focused batch or full suite until the following review is complete.

#### Edit-message behavior to preserve

- Database generation-options serializer intentionally accepts and validates `reasoning_budget_tokens` as a non-negative integer; it must not be weakened to accept arbitrary null/invalid values.
- Commits `0f79280` and `740b437` added/persisted this field. User previously ran the focused persistence checks successfully (2 passed).
- WebUI edit and branch-resubmit paths construct generation options containing `reasoning_budget_tokens`; they include the explicit `thinking` boolean when the selected model advertises reasoning support.
- Edit/resubmit must preserve selected model and generation settings; an explicit `thinking: false` is meaningful and must not be dropped.
- The new conversation-turn route currently builds the persistence dictionary with `reasoning_budget_tokens` even when the API default is `None`. Commit `b65e632e` changed this route to omit the key when unset. This is a proposed consistency fix at the route boundary, not a change to the strict database serializer or edit endpoint. It remains unverified and must be reviewed against the current intended API contract before being treated as final.

#### Thinking ON/OFF behavior to preserve

- Native Worker model-turn generation must forward explicit `true` and `false` as `generation.chat_template_kwargs.enable_thinking`; do not add `reasoning_effort` or replace this with a top-level `thinking` field.
- The llama.cpp chat-completion backend uses the same `chat_template_kwargs.enable_thinking` mapping.
- When OFF, hidden reasoning text must not be exposed in the assistant result/events, but reasoning token counts remain available for accounting.
- Relevant existing regression coverage is in `tests/test_manager_parallel_inference.py` and `tests/test_llama_cpp_chat.py`; prior commits include `0c02a3a` and `09ab523`, and the established template-only switch tests were updated in `990f570f5968a172db567ce63b4af9f262ce7326`.
- Manager capability validation added in this reconciliation checks both `supports_reasoning_channel` and `supports_thinking_toggle`. The two failing Manager lifecycle tests explicitly expect unsupported toggles to be rejected before generation (and to sleep a newly awakened healthy Worker). These are intentional behavior tests, not stale lifecycle expectations.
- **Review finding:** current WebUI `updateThinkingControl()` enables the checkbox based on `supports_reasoning_channel` alone, while Manager now also requires `supports_thinking_toggle`. Edit/branch generation-option construction and ordinary chat submission also key off reasoning-channel support. This capability-gate mismatch must be resolved deliberately so the UI never offers a toggle that the Manager will reject, while preserving explicit OFF as `false` for supported models.

#### Hold point

- Do not ask the user to run the previously proposed combined focused command yet.
- Do not label the two Manager failures stale.
- Review the UI capability predicate and all three submission paths (ordinary Chat, in-place edit, branch edit/regenerate) together with the native true/false forwarding tests.
- Review the edit generation-options serializer and the new-turn persistence route together; keep strict DB validation.
- Revisit the plugin test fixture changes separately. In particular, the injected manifest resolver in the two plugin fixture commits is a test seam and must not mask installed-registry behavior that those tests intend to cover.
- After these reviews, update this checkpoint with the final code/test changes and only then request a targeted user-run batch.

### Behavior-preservation review completed (2026-12-21)

The hold point above is now cleared for a **targeted user-run verification only**. No tests, builds, model loads, or inference runs were performed by the assistant.

#### Thinking capability contract and UI alignment

- Reviewed the native llama.cpp capability implementation in `common/chat.cpp`:
  - `supports_reasoning_channel` is determined by whether the template accepts `enable_thinking=true`.
  - `supports_thinking_toggle` is true only when reasoning-channel support exists **and** rendering with `enable_thinking=true` differs from rendering with `false`.
  - Therefore the Manager's requirement for both flags is intentional and correctly reflects the native capability contract.
- Python `LlamaCppBackend.get_chat_capabilities()` reads and validates both flags as strict booleans. It does not conflate channel support with actual toggle support.
- Added `supportsPerRequestThinking()` in the WebUI and applied it consistently to:
  - Thinking checkbox visibility/enabled state.
  - Ordinary Chat submission.
  - In-place edit-and-resubmit.
  - Branch edit/resubmit.
- The checkbox is hidden when per-request switching is unsupported. For supported templates, the selected per-model preference is still sent as an explicit boolean, including `false`.
- Regenerate already submits the checkbox value only when the control is enabled, so explicit OFF remains `false` and unsupported models omit the field.
- Added static WebUI regression coverage for the capability predicate and all submission paths.
- Native Worker and llama.cpp backend forwarding were inspected and left unchanged:
  - Explicit true/false still maps to `chat_template_kwargs.enable_thinking`.
  - No `reasoning_effort` substitution or top-level `thinking` replacement was introduced.
  - Existing Manager result finalization continues to suppress hidden reasoning text when OFF while retaining reasoning-token accounting.
- Manager's two lifecycle tests are intentional:
  - A cached explicit false capability rejects before model preparation.
  - Unknown cached capabilities are refreshed after preparation; a newly discovered unsupported toggle rejects generation and sleeps the healthy Worker.
  - The temporary earlier behavior that rejected unknown cached capabilities was reverted by `a427e887`; the final implementation is correct.

Commits:
- `170841fa`: align WebUI Thinking controls and payload gates with the native toggle capability.
- `524214f2`, `d5e23e9c`, `001ecc00`: add and refine static regression coverage for ordinary Chat, edit, branch, regenerate, and explicit OFF behavior.

#### Edit-message and generation-option persistence

- Rechecked the strict `ConversationDatabase._serialize_generation_options()` contract. It still accepts `reasoning_budget_tokens` only as a non-negative integer and rejects null, booleans, and invalid values. No serializer relaxation was made.
- The edit endpoint continues to persist the generation-options object supplied by the WebUI. The current edit and branch builders supply only supported fields, include the numeric reasoning budget, and include the Thinking boolean only when the selected template supports the toggle.
- Reviewed `b65e632e`: the ordinary `/v1/conversations/{id}/turns` route now omits `reasoning_budget_tokens` from the persisted options when its value is `None`. This is correct optional-field handling at the API boundary, not a weakening of database validation and not a change to edit persistence.
- The same commit omits `reasoning_tokens` from assistant generation metadata when no measurement is available, matching the existing optional metadata contract.
- The synthetic streaming-retry request fixture now includes `reasoning_budget_tokens=None`, because the retry path reads that optional request attribute.

#### Plugin and fixture reconciliation

- The manifest-resolver injections in `9bc2c5d0` and `a93202a1` are appropriate test seams: those tests construct `BetterVRAMdAPI` with `object.__new__` and explicitly test durable event/approval behavior using an in-memory manifest. They do not claim to test installed-registry discovery. Their manifests have no config schema, so the path under test does not need `plugin_config_store`.
- The plugin-declared failure path previously persisted and returned the plugin's untrusted error message. It now preserves the bounded error code but uses a generic message in the returned Tool result and durable event. This addresses the existing safety regression without changing successful Tool execution.
  - Commit `26b2e2cb`.
- Other fixture/expectation changes were checked against current contracts:
  - `native_model_turn=False` on synthetic legacy retry requests.
  - `reasoning_tokens=None` in Tool-loop usage totals when the model supplies no measurement; the usage accumulator deliberately includes all three counters as nullable values.
  - `_context_event_executor=None` for manually constructed Worker fixtures that bypass `__init__`.
  - Web Search package version assertion updated to the actual manifest version `0.2.5`.
- No lifecycle boundary, Tool execution path, native Worker true/false behavior, or P8 Context implementation was changed as part of this review.

#### Targeted verification for the user

Please run these commands locally. The assistant has not executed them.

Python regression batch:

```bash
.venv/bin/python -m pytest -q \
  tests/test_conversation_api.py \
  tests/test_manager_module_lifecycle.py \
  tests/test_manager_parallel_inference.py \
  tests/test_llama_cpp_chat.py \
  tests/test_plugin_approval_resolution.py \
  tests/test_plugin_invocation_events.py \
  tests/test_plugin_chat_continuations.py \
  tests/test_plugin_chat_tool_delivery.py \
  tests/test_plugin_chat_tool_loop.py \
  tests/test_plugin_package_builder.py \
  tests/test_request_phases.py \
  tests/test_sleep_wake_lifecycle.py
```

WebUI regression:

```bash
node --test tests/test_webui_chat_interactions.js
```

Report both exact results before any full-suite rerun. If anything fails, reconcile that failure against the current source rather than reverting the recent edit/Thinking behavior or relabeling intentional Manager lifecycle tests as stale.

#### Current checkpoint

- Behavior-preservation review: complete.
- Targeted verification: pending user run.
- P8.4.3 native stage/gate implementation: not started.
- Next step after results: fix only confirmed remaining failures, then decide whether to rerun the full suite.

### Targeted verification checkpoint (user-run, 2026-12-21)

The user ran the requested Python regression batch and WebUI test. Results:

- Python batch: **347 passed, 6 failed** in 49.97s.
- WebUI: **70 passed, 0 failed**.

The six Python failures were traced to three distinct causes:

1. **Runtime exception detail persisted in a Tool event**
   - The previous sanitization change covered plugin-declared failure responses, but the failing test exercises a runtime exception after dispatch.
   - The runtime wrapper still persisted the exception text, leaking private runtime detail into the durable event.
   - Fixed by retaining the exception's bounded error code and storing the generic message "Tool action failed during execution." The original exception is still re-raised unchanged to preserve caller behavior.
   - Commit: 5ef48a71.

2. **Web Search package-builder test expected an obsolete download path**
   - The Web Search source manifest now contains a pinned SHA-256 for its service archive.
   - The builder downloads and computes a digest only when the source manifest omits one. The test's mocked urlopen was therefore never called, and its expectation of the mock payload digest was stale.
   - Updated the test to assert that the generated package preserves the source manifest's pinned digest. The separate test for computing a missing digest remains in place.
   - Commit: 770d671e.

3. **Three duplicate WorkerProcess test fixtures were not updated**
   - tests/test_sleep_wake_lifecycle.py contains four repeated worker fixture definitions. The earlier edit initialized _context_event_executor in only the first one.
   - Updated the remaining three fixtures to initialize it to None, matching the already-updated first fixture and the manually constructed Worker shell.
   - Commit: 833c5b9b.

No tests, builds, model loads, or inference runs were performed by the assistant. The user should now rerun only the three affected files:

```bash
.venv/bin/python -m pytest -q \\
  tests/test_plugin_invocation_events.py \\
  tests/test_plugin_package_builder.py \\
  tests/test_sleep_wake_lifecycle.py
```

If these pass, the prior 347 passing tests and the 70 WebUI tests remain valid for the exact code revision already tested, but the Python batch should still be rerun once as a whole after this small reconciliation to establish a clean combined result.

P8.4.3 native stage/gate implementation remains unstarted.

### Full-suite regression reconciliation (2026-12-21)

User ran `.venv/bin/python -m pytest -q`:
- 2,582 passed.
- 1 failed: `tests/test_dashboard_feedback.py::test_chat_composer_keeps_model_and_thinking_controls_in_toolbar_and_supports_enter_send`.

This is a stale static assertion, not a WebUI regression. The test required the old unconditional `wrap.hidden = false;` behavior. The current capability-aware implementation correctly uses `wrap.hidden = !supported;`, hiding the per-request Thinking control when the selected model's template does not support switching. The dedicated WebUI regression test already verifies this contract and passed all 70 tests.

Updated the stale assertion to require `wrap.hidden = !supported;`.

Commit: `74aef094`.

Verification pending: user should rerun the single dashboard test, then the full suite. No tests were run by the assistant. P8.4.3 native stage/gate implementation remains not started.


### Final regression and browser verification checkpoint (user-run, 2026-12-21)

The user reran the complete JavaScript and Python suites after the dashboard assertion correction and confirmed both relevant features in the browser.

Automated results:

- `node --test tests/*.js`: **155 passed, 0 failed**.
- `.venv/bin/python -m pytest -q`: **2,583 passed, 0 failed** in 262.76 seconds.
- Combined automated result: **2,738 passed, 0 failed**.

Manual browser verification:

- The user tested the WebUI in-browser and confirmed that both recently reviewed features continue to work correctly:
  - Per-request Thinking control behavior.
  - Edit-message / edit-and-resubmit behavior.

This completes the test-suite reconciliation and behavior-preservation verification checkpoint. The full automated suite is green, and the user has confirmed the relevant behavior in the actual browser.

**P8.4.3 status:** The prerequisite regression gate is cleared. P8.4.3 native stage/gate implementation is now **ready to start**. No P8.4.3 implementation is recorded as completed by this checkpoint; the next work remains Task Group A, reconfirming the exact current native and Worker source paths before any implementation changes.

### Group D review and closure (2026-12-22)

The user reviewed Group D after running the focused native and application checks. Both passed:

- Native build and CTest: test-server-ipc built successfully; **1/1 passed**.
- Application: tests/test_context_ipc_transport.py: **6 passed**.

The two native compiler corrections are committed:
- ac78fcee61a3eb13596199c14c9d9fc8c73622ec: use common_json for the callback type in server-http.h.
- 7fab1a9d51356064acc0152aab967b2a723eef30: declare stage identity and revision at the enclosing stage-loop scope.

Group D is closed. The temporary fail-closed response to revise remains intentional until Group F implements complete route rebuilding.

### Group E implementation record (reviewed, accepted and closed)

Application repository napolonia/betterVRAMd, branch vmm-sleep-wake:
- vramd/worker/context_executor.py: added pass_through_context_event_handler(). For prepare it deep-copies and returns the structured candidate messages and provenance unchanged; for validation it returns accept. The executor continues to attach the immutable correlation tuple and submit replies on its existing worker thread.
- vramd/worker/process.py: selects the handler only when context_management_mode == "pass_through"; an explicit context_event_handler=None still overrides configuration, and fail_closed leaves the handler absent. Missing-handler behavior in ContextEventExecutor remains fail-closed.
- vramd/core/config.py: added the validated context_management_mode setting with fail_closed and pass_through choices, mapped into the advanced Settings inventory as a restart-required Context Management setting.
- config/default.toml: explicitly selects pass_through to preserve current managed inference behavior while this slice has no active policy. The Pydantic/programmatic default remains fail_closed; the executor itself has no implicit pass-through default.
- Tests cover structured/multimodal/Tool candidate preservation, acceptance, Worker mode selection, persistent advanced-setting configuration, executor fail-closed behavior, reply transport failure, and cancellation handling.
- Code review found no blocking implementation issue. It identified a missing direct regression test for native cancellation while replying to a Context operation; added test_context_event_executor.py::test_cancelled_native_context_operation_does_not_trigger_transport_failure.
- Corrected the TOML fixture in test_context_management_mode_is_loaded_persisted_and_exposed_as_advanced_setting to write actual newline characters rather than literal backslash-n sequences.
- Application commits include: 06db69863f5bbfad266f65695d0ccbf23cef1dd9, 5f03bc7571e16e6bc5beaafd1dbaf89ebb5157c8, e27bc278e933579bd48b389ed2dd51c0e80e1f0c, f3ec45442806623ae2f267831c96e2be2771f042, 86bae0521c9cebfd4d8db35068528504c39564c7, d3f8394f34b2a79723c43094f3309cbef2df3da6, 65549ff4c87cd91311c7aa8ccd72fba021053ce9, 87b51787c369c28dba99441619697ae14de1b4c3, 29ac774c3bbd56513b90091207bd48cffdd1c0e4, a326cbb31a655aeabcbd232f8ce196e4bb8980fc, 61d03614ca75bafc05038fda43f849df54e0f54a, abb3a157676f32bdaf8c1b3bd086058bc7f09382.

Native repository: no Group E changes. The native stage gate and IPC transport are reused as implemented in Groups C and D.

**Focused user-run verification (2026-12-22):**

```bash
.venv/bin/python -m pytest -q \\
  tests/test_context_event_executor.py \\
  tests/test_worker_turn_dispatch.py \\
  tests/test_config_persistence.py
```

Result: **29 passed in 0.23s**. This includes the added cancellation regression test. The TOML fixture correction resolved the sole failure from the previous 28-pass run.

Group E implementation and focused verification are complete. The user reviewed and explicitly accepted Group E on 2026-12-22. Group E is closed and Group F may proceed. No tests or builds were run by the assistant.

### Group F implementation checkpoint (native changes committed; user verification pending)

Native repository `napolonia/llama.cpp`, branch `bettervramd-vmm`:

- `tools/server/server-http.h`: `server_http_req::context_stage_control` now carries a shared decision result so the dispatcher can inspect the validation outcome before interpreting the route response.
- `tools/server/server-context.cpp`: `handle_completions_impl()` returns no route response for `revise` and `fail`, before `rd.post_tasks()`. Only `accept` reaches task submission. The route remains the same `post_chat_completions()` path for every revision.
- `tools/server/server-ipc.cpp`:
  - The candidate revision is mutable within one stage. The initial `context_prepare` remains once per stage at revision zero.
  - The validation callback stores the full correlated decision in the request-scoped control result.
  - The dispatcher consumes `revise` before checking for a null route response or HTTP status, validates the replacement candidate, increments the revision once, updates structured `generation.messages`, and calls `routes.post_chat_completions()` again. This re-enters `oaicompat_chat_params_parse()`, template rendering, media extraction/processing, tokenization and task construction. The rejected processed task is not reused.
  - `fail` becomes the typed logical-turn error. `accept` requires the normal route response.
  - Revision validation permits older canonical history to be omitted while requiring retained provenance to remain an ordered subsequence. Request instructions, the current user message (including multimodal parts), and all active-turn additions must remain unchanged and in order. Active-turn `message_index` is allowed to shift when older history is removed.
  - Candidate revision is bounded to the protocol's non-negative integer range. Previously consumed revision operations remain recorded until logical-turn cleanup, so stale/duplicate replies are rejected by the existing correlation map.
- `tests/test-server-ipc.cpp`:
  - Added a route-reentry test proving the same stage/sequence is retained, revision advances from zero to one, preparation is not repeated, old revision replies are rejected, and a historical message can be omitted while request instructions and multimodal current-user content remain unchanged.
  - Extended the Tool-continuation test to revise and rebuild the Tool-resumed stage while retaining the ordered assistant Tool-call/result additions and pinned source snapshot.
  - Added typed Context failure cleanup and rejection of a revision that alters current-user content.
- Native commits:
  - `e2587f675f21c712a2f20238fd921520f6547688` request-scoped decision result.
  - `6fdc6d3aa3c8eeeac944110bc5c0d814a6b84730` route returns revise/fail before task submission.
  - `6832de23bf84e2ce9e80eccf020e5c2448420cd5` dispatcher full-route revision loop.
  - `2d54deef1041d04b29ad3b0ff213d3e3644fedf9` candidate revision scope.
  - `858622db0c7aa4e11515bc34dd8f642613083c21` protected content and provenance ordering.
  - `8dbefc65aca9f37d9f5a0fdbcc8d795f77413861`, `d10a35c75b059dcd245608b700fd426710addd7c`, `b5a1c7d8e610c9558df1e7b79e0c82cee46f8879`, `c06473dec773882e77c6053988d921880bd442a0`, `e7196cabe5ed714ab4c7036ce8882688a95a0576`: focused native regression coverage and explicit route-stub return types.
  - `959892dad4d2d551b5882fc71fee85bcf197e5bf`: keep the request object alive through response streaming because response generators retain its address until `on_complete()`.

**Focused user-run verification requested:**

```bash
cmake --build build-cuda --target test-server-ipc -j2 &&
ctest --test-dir build-cuda -R '^test-server-ipc$' --output-on-failure
```

No native build or test has been run by the assistant. Group F implementation is committed but remains under review and user verification. Group G coverage review and Group H final review remain open.
 --output-on-failure
```

Result: build succeeded; **1/1 test passed**.

**Implementation review (2026-12-22):** Reviewed the complete Group F native diff from Group D's `7fab1a9d51356064acc0152aab967b2a723eef30` baseline across the four changed files. No blocking implementation issue was found. The route decision is checked before null-response/status handling; rejected tasks cannot reach `rd.post_tasks()`; revision re-enters the same route; correlation state remains available to reject duplicates; and terminal cleanup remains owned by the logical-turn RAII cleanup. Group F is closed. Group G may proceed.

### Group G coverage review checkpoint (underway)

The existing coverage includes native route re-entry, same-stage revision progression, stale/duplicate and wrong-correlation reply rejection, Tool-stage revision, typed failure cleanup, invalid current-user revision rejection, low-level cancellation/peer-disconnect wakeups, Python executor off-reader-thread behavior, full correlation tuple, queue saturation, shutdown/handler failure, pass-through candidate preservation, fail-closed behavior, cancellation/transport-failure handling, and proof that Context events do not leak into public turn events.

Group G added two targeted native assertions/tests:
- The initial revision-test prepare event now asserts the pinned conversation ID and full source manifest, candidate/provenance, instructions, request config and dependency envelope. Native commit: `fa8b569247c6f7ff07ace5feda2ed7ff4328a751`.
- Added `test_context_cancellation_during_prepare_releases_pinned_source()`, which cancels a real managed IPC turn while its initial prepare reply is pending and asserts the route is never invoked, the logical turn returns `cancelled`, and the pinned source snapshot is released. Registered in the native test executable. Native commits: `33ba36bb662d394b0512ec9b79be970a440fe449` and `4c53a5aedbf5931ba5fdfa26a94be55c3ffa9121`. A further `test_context_worker_shutdown_during_prepare_releases_pinned_source()` covers Worker teardown during a pending prepare. Native commit: `7c7437a713946175ca0ea4d5bf92e5264ebdc413`.

Remaining coverage gaps:
- The native IPC fixture injects `routes.post_chat_completions` as a route stub. It verifies dispatcher re-entry and Context decisions but does not execute the real `server_context::handle_completions_impl()` implementation. Thus it does not directly prove via a test spy that `rd.post_tasks()` is not called for `revise`/`fail`, or that `context_validate` is reached after actual prompt/media/token processing. Source inspection confirms the gate is immediately before `rd.post_tasks()`, but this is not a test assertion.
- Review whether an existing server integration harness can exercise that boundary without introducing a model dependency or broad refactor. If not, record the limitation rather than adding a test-only production seam.
- Full managed-turn cleanup on Worker teardown and ordinary HTTP route non-interference still need explicit coverage review.

**Harness review:** `test-server-ipc` links the server implementation but its fixture injects `routes.post_chat_completions` as a route stub. `test-server-component` is explicitly model-free and does not exercise `server_context::handle_completions_impl()`. The existing server integration suite starts a real model-backed server, so it is not a narrow model-free option for this focused CTest target. No production test seam has been added solely to expose `rd.post_tasks()`.

**Focused verification requested from user:**

```bash
cmake --build build-cuda --target test-server-ipc -j2 &&
ctest --test-dir build-cuda -R '^test-server-ipc
 --output-on-failure
```

Result: build succeeded; **1/1 test passed**.

Group F focused verification is complete. Group F implementation review remains open; do not begin Group G until that review is completed. Do not update `docs/worker-ipc.md` until implementation review and verification are complete.

## 10. Separate test-suite reconciliation checkpoint (2026-12-21)

This work is separate from P8.4.3 implementation. P8.4.3 remains planned and no native Context stage/gate source changes have been made.

### Baseline reported by user

User ran `.venv/bin/python -m pytest -q` on 2026-12-21:

- 2,537 passed
- 46 failed
- 249.57 seconds

Failures were grouped into:
- 25 conversation API failures (mostly HTTP 400, plus two generation-metadata expectation mismatches)
- 1 streaming retry HTTP 500
- 2 Manager thinking-capability lifecycle failures
- 9 plugin approval/invocation failures
- 3 plugin continuation/tool delivery usage or fixture failures
- 1 Web Search package version expectation
- 1 Manager retry call expectation
- 4 Worker stop lifecycle fixture failures

### Diagnoses and changes made; user verification pending

| Failure cluster | Diagnosis | Changes |
|---|---|---|
| Conversation turn submissions returning 400 | API persisted `reasoning_budget_tokens=None`; DB correctly rejects a null optional integer. The same shared path affected text, image, Library, and retry/idempotency cases. | Omit the optional generation option when unset. Commit `b65e632e`. |
| Two assistant metadata equality failures | API emitted `reasoning_tokens: null` when no measurement existed; optional metadata should remain absent. | Include the metadata key only when a valid count exists. Commit `b65e632e`. |
| Manager unsupported-thinking tests | Manager checked reasoning-channel availability but not per-request thinking-toggle capability. A template can expose a reasoning channel without supporting the toggle. | Require both `supports_reasoning_channel` and `supports_thinking_toggle` for explicit per-request thinking mode, for cached and freshly discovered capabilities. Commit `dc6c58cf`. |
| Plugin approval/invocation tests | Unit fixtures constructed `BetterVRAMdAPI` via `object.__new__` but omitted installed-manifest resolution state. The production API resolves declared actions through the installed registry. | Inject an explicit in-memory manifest resolver in these focused event/approval fixtures. Commits `9bc2c5d0`, `a93202a1`. |
| Tool-loop and resumed-continuation usage expectations | Usage totals now include the optional `reasoning_tokens` field, represented as `None` when unavailable. The older expected dictionaries listed only prompt/completion counts. | Update expected usage shape without weakening value assertions. Commits `5341e45b`, `6b5f1bd2`. |
| Tool retry delivery fixture | The retry request fixture predates the `native_model_turn` field now forwarded by Manager retry. | Add `native_model_turn=False` to the fixture. Commit `32753919`. |
| Manager retry call expectation | Manager retry now forwards the native logical-turn ownership flag. | Assert `native_model_turn=False` for the legacy request fixture. Commit `bface1276`. |
| Worker stop lifecycle fixtures | These tests construct `WorkerProcess` with `__new__` and bypass `__init__`, so the new Context executor field was absent. Normal Worker construction initializes it. | Initialize the field in the test fixture. Commit `38d6545a`. |
| Web Search package version | The workspace manifest is now version `0.2.5`; the test still asserted the older `0.2.1`. | Align the assertion with the current package manifest. Commit `cfe38aa1`. |
| Streaming retry HTTP 500 | The test's synthetic historical request omitted `reasoning_budget_tokens`, which the current retry path reads from the request snapshot. | Add the optional field to the synthetic request fixture. Commit `40061748`. |

### Focused verification requested from user

The assistant has not run any tests. After the above changes, user should run:

```bash
.venv/bin/python -m pytest -q \
  tests/test_conversation_api.py \
  tests/test_manager_module_lifecycle.py \
  tests/test_plugin_approval_resolution.py \
  tests/test_plugin_invocation_events.py \
  tests/test_plugin_chat_continuations.py \
  tests/test_plugin_chat_tool_delivery.py \
  tests/test_plugin_chat_tool_loop.py \
  tests/test_plugin_package_builder.py \
  tests/test_request_phases.py \
  tests/test_sleep_wake_lifecycle.py
```

Record the exact result here before proceeding. If any failures remain, inspect the new traceback/assertion against current source; do not assume the initial diagnosis was complete. Only after these focused results are reviewed should the user decide whether to rerun the full suite.

### Current checkpoint

- Production fixes committed: `b65e632e`, `dc6c58cf`, `a427e887` (unknown cached thinking capability now refreshes before rejection).
- Test-fixture/expectation updates committed: `9bc2c5d0`, `a93202a1`, `32753919`, `5341e45b`, `6b5f1bd2`, `bface1276`, `38d6545a`, `cfe38aa1`, `40061748`.
- Focused verification: pending user run.
- P8.4.3 implementation: not started.
- Next action: user runs the focused command above and reports the result; then reconcile any remaining failures individually.


### User caution and behavior-preservation review (2026-12-21)

User explicitly warned that this failure batch may overlap recent, not-yet-retested fixes to:
- Edit-message / edit-and-resubmit generation-option persistence.
- Chat Thinking checkbox ON/OFF behavior.

Do not treat these as unrelated stale tests, and do not request the focused batch or full suite until the following review is complete.

#### Edit-message behavior to preserve

- Database generation-options serializer intentionally accepts and validates `reasoning_budget_tokens` as a non-negative integer; it must not be weakened to accept arbitrary null/invalid values.
- Commits `0f79280` and `740b437` added/persisted this field. User previously ran the focused persistence checks successfully (2 passed).
- WebUI edit and branch-resubmit paths construct generation options containing `reasoning_budget_tokens`; they include the explicit `thinking` boolean when the selected model advertises reasoning support.
- Edit/resubmit must preserve selected model and generation settings; an explicit `thinking: false` is meaningful and must not be dropped.
- The new conversation-turn route currently builds the persistence dictionary with `reasoning_budget_tokens` even when the API default is `None`. Commit `b65e632e` changed this route to omit the key when unset. This is a proposed consistency fix at the route boundary, not a change to the strict database serializer or edit endpoint. It remains unverified and must be reviewed against the current intended API contract before being treated as final.

#### Thinking ON/OFF behavior to preserve

- Native Worker model-turn generation must forward explicit `true` and `false` as `generation.chat_template_kwargs.enable_thinking`; do not add `reasoning_effort` or replace this with a top-level `thinking` field.
- The llama.cpp chat-completion backend uses the same `chat_template_kwargs.enable_thinking` mapping.
- When OFF, hidden reasoning text must not be exposed in the assistant result/events, but reasoning token counts remain available for accounting.
- Relevant existing regression coverage is in `tests/test_manager_parallel_inference.py` and `tests/test_llama_cpp_chat.py`; prior commits include `0c02a3a` and `09ab523`, and the established template-only switch tests were updated in `990f570f5968a172db567ce63b4af9f262ce7326`.
- Manager capability validation added in this reconciliation checks both `supports_reasoning_channel` and `supports_thinking_toggle`. The two failing Manager lifecycle tests explicitly expect unsupported toggles to be rejected before generation (and to sleep a newly awakened healthy Worker). These are intentional behavior tests, not stale lifecycle expectations.
- **Review finding:** current WebUI `updateThinkingControl()` enables the checkbox based on `supports_reasoning_channel` alone, while Manager now also requires `supports_thinking_toggle`. Edit/branch generation-option construction and ordinary chat submission also key off reasoning-channel support. This capability-gate mismatch must be resolved deliberately so the UI never offers a toggle that the Manager will reject, while preserving explicit OFF as `false` for supported models.

#### Hold point

- Do not ask the user to run the previously proposed combined focused command yet.
- Do not label the two Manager failures stale.
- Review the UI capability predicate and all three submission paths (ordinary Chat, in-place edit, branch edit/regenerate) together with the native true/false forwarding tests.
- Review the edit generation-options serializer and the new-turn persistence route together; keep strict DB validation.
- Revisit the plugin test fixture changes separately. In particular, the injected manifest resolver in the two plugin fixture commits is a test seam and must not mask installed-registry behavior that those tests intend to cover.
- After these reviews, update this checkpoint with the final code/test changes and only then request a targeted user-run batch.

### Behavior-preservation review completed (2026-12-21)

The hold point above is now cleared for a **targeted user-run verification only**. No tests, builds, model loads, or inference runs were performed by the assistant.

#### Thinking capability contract and UI alignment

- Reviewed the native llama.cpp capability implementation in `common/chat.cpp`:
  - `supports_reasoning_channel` is determined by whether the template accepts `enable_thinking=true`.
  - `supports_thinking_toggle` is true only when reasoning-channel support exists **and** rendering with `enable_thinking=true` differs from rendering with `false`.
  - Therefore the Manager's requirement for both flags is intentional and correctly reflects the native capability contract.
- Python `LlamaCppBackend.get_chat_capabilities()` reads and validates both flags as strict booleans. It does not conflate channel support with actual toggle support.
- Added `supportsPerRequestThinking()` in the WebUI and applied it consistently to:
  - Thinking checkbox visibility/enabled state.
  - Ordinary Chat submission.
  - In-place edit-and-resubmit.
  - Branch edit/resubmit.
- The checkbox is hidden when per-request switching is unsupported. For supported templates, the selected per-model preference is still sent as an explicit boolean, including `false`.
- Regenerate already submits the checkbox value only when the control is enabled, so explicit OFF remains `false` and unsupported models omit the field.
- Added static WebUI regression coverage for the capability predicate and all submission paths.
- Native Worker and llama.cpp backend forwarding were inspected and left unchanged:
  - Explicit true/false still maps to `chat_template_kwargs.enable_thinking`.
  - No `reasoning_effort` substitution or top-level `thinking` replacement was introduced.
  - Existing Manager result finalization continues to suppress hidden reasoning text when OFF while retaining reasoning-token accounting.
- Manager's two lifecycle tests are intentional:
  - A cached explicit false capability rejects before model preparation.
  - Unknown cached capabilities are refreshed after preparation; a newly discovered unsupported toggle rejects generation and sleeps the healthy Worker.
  - The temporary earlier behavior that rejected unknown cached capabilities was reverted by `a427e887`; the final implementation is correct.

Commits:
- `170841fa`: align WebUI Thinking controls and payload gates with the native toggle capability.
- `524214f2`, `d5e23e9c`, `001ecc00`: add and refine static regression coverage for ordinary Chat, edit, branch, regenerate, and explicit OFF behavior.

#### Edit-message and generation-option persistence

- Rechecked the strict `ConversationDatabase._serialize_generation_options()` contract. It still accepts `reasoning_budget_tokens` only as a non-negative integer and rejects null, booleans, and invalid values. No serializer relaxation was made.
- The edit endpoint continues to persist the generation-options object supplied by the WebUI. The current edit and branch builders supply only supported fields, include the numeric reasoning budget, and include the Thinking boolean only when the selected template supports the toggle.
- Reviewed `b65e632e`: the ordinary `/v1/conversations/{id}/turns` route now omits `reasoning_budget_tokens` from the persisted options when its value is `None`. This is correct optional-field handling at the API boundary, not a weakening of database validation and not a change to edit persistence.
- The same commit omits `reasoning_tokens` from assistant generation metadata when no measurement is available, matching the existing optional metadata contract.
- The synthetic streaming-retry request fixture now includes `reasoning_budget_tokens=None`, because the retry path reads that optional request attribute.

#### Plugin and fixture reconciliation

- The manifest-resolver injections in `9bc2c5d0` and `a93202a1` are appropriate test seams: those tests construct `BetterVRAMdAPI` with `object.__new__` and explicitly test durable event/approval behavior using an in-memory manifest. They do not claim to test installed-registry discovery. Their manifests have no config schema, so the path under test does not need `plugin_config_store`.
- The plugin-declared failure path previously persisted and returned the plugin's untrusted error message. It now preserves the bounded error code but uses a generic message in the returned Tool result and durable event. This addresses the existing safety regression without changing successful Tool execution.
  - Commit `26b2e2cb`.
- Other fixture/expectation changes were checked against current contracts:
  - `native_model_turn=False` on synthetic legacy retry requests.
  - `reasoning_tokens=None` in Tool-loop usage totals when the model supplies no measurement; the usage accumulator deliberately includes all three counters as nullable values.
  - `_context_event_executor=None` for manually constructed Worker fixtures that bypass `__init__`.
  - Web Search package version assertion updated to the actual manifest version `0.2.5`.
- No lifecycle boundary, Tool execution path, native Worker true/false behavior, or P8 Context implementation was changed as part of this review.

#### Targeted verification for the user

Please run these commands locally. The assistant has not executed them.

Python regression batch:

```bash
.venv/bin/python -m pytest -q \
  tests/test_conversation_api.py \
  tests/test_manager_module_lifecycle.py \
  tests/test_manager_parallel_inference.py \
  tests/test_llama_cpp_chat.py \
  tests/test_plugin_approval_resolution.py \
  tests/test_plugin_invocation_events.py \
  tests/test_plugin_chat_continuations.py \
  tests/test_plugin_chat_tool_delivery.py \
  tests/test_plugin_chat_tool_loop.py \
  tests/test_plugin_package_builder.py \
  tests/test_request_phases.py \
  tests/test_sleep_wake_lifecycle.py
```

WebUI regression:

```bash
node --test tests/test_webui_chat_interactions.js
```

Report both exact results before any full-suite rerun. If anything fails, reconcile that failure against the current source rather than reverting the recent edit/Thinking behavior or relabeling intentional Manager lifecycle tests as stale.

#### Current checkpoint

- Behavior-preservation review: complete.
- Targeted verification: pending user run.
- P8.4.3 native stage/gate implementation: not started.
- Next step after results: fix only confirmed remaining failures, then decide whether to rerun the full suite.

### Targeted verification checkpoint (user-run, 2026-12-21)

The user ran the requested Python regression batch and WebUI test. Results:

- Python batch: **347 passed, 6 failed** in 49.97s.
- WebUI: **70 passed, 0 failed**.

The six Python failures were traced to three distinct causes:

1. **Runtime exception detail persisted in a Tool event**
   - The previous sanitization change covered plugin-declared failure responses, but the failing test exercises a runtime exception after dispatch.
   - The runtime wrapper still persisted the exception text, leaking private runtime detail into the durable event.
   - Fixed by retaining the exception's bounded error code and storing the generic message "Tool action failed during execution." The original exception is still re-raised unchanged to preserve caller behavior.
   - Commit: 5ef48a71.

2. **Web Search package-builder test expected an obsolete download path**
   - The Web Search source manifest now contains a pinned SHA-256 for its service archive.
   - The builder downloads and computes a digest only when the source manifest omits one. The test's mocked urlopen was therefore never called, and its expectation of the mock payload digest was stale.
   - Updated the test to assert that the generated package preserves the source manifest's pinned digest. The separate test for computing a missing digest remains in place.
   - Commit: 770d671e.

3. **Three duplicate WorkerProcess test fixtures were not updated**
   - tests/test_sleep_wake_lifecycle.py contains four repeated worker fixture definitions. The earlier edit initialized _context_event_executor in only the first one.
   - Updated the remaining three fixtures to initialize it to None, matching the already-updated first fixture and the manually constructed Worker shell.
   - Commit: 833c5b9b.

No tests, builds, model loads, or inference runs were performed by the assistant. The user should now rerun only the three affected files:

```bash
.venv/bin/python -m pytest -q \\
  tests/test_plugin_invocation_events.py \\
  tests/test_plugin_package_builder.py \\
  tests/test_sleep_wake_lifecycle.py
```

If these pass, the prior 347 passing tests and the 70 WebUI tests remain valid for the exact code revision already tested, but the Python batch should still be rerun once as a whole after this small reconciliation to establish a clean combined result.

P8.4.3 native stage/gate implementation remains unstarted.

### Full-suite regression reconciliation (2026-12-21)

User ran `.venv/bin/python -m pytest -q`:
- 2,582 passed.
- 1 failed: `tests/test_dashboard_feedback.py::test_chat_composer_keeps_model_and_thinking_controls_in_toolbar_and_supports_enter_send`.

This is a stale static assertion, not a WebUI regression. The test required the old unconditional `wrap.hidden = false;` behavior. The current capability-aware implementation correctly uses `wrap.hidden = !supported;`, hiding the per-request Thinking control when the selected model's template does not support switching. The dedicated WebUI regression test already verifies this contract and passed all 70 tests.

Updated the stale assertion to require `wrap.hidden = !supported;`.

Commit: `74aef094`.

Verification pending: user should rerun the single dashboard test, then the full suite. No tests were run by the assistant. P8.4.3 native stage/gate implementation remains not started.


### Final regression and browser verification checkpoint (user-run, 2026-12-21)

The user reran the complete JavaScript and Python suites after the dashboard assertion correction and confirmed both relevant features in the browser.

Automated results:

- `node --test tests/*.js`: **155 passed, 0 failed**.
- `.venv/bin/python -m pytest -q`: **2,583 passed, 0 failed** in 262.76 seconds.
- Combined automated result: **2,738 passed, 0 failed**.

Manual browser verification:

- The user tested the WebUI in-browser and confirmed that both recently reviewed features continue to work correctly:
  - Per-request Thinking control behavior.
  - Edit-message / edit-and-resubmit behavior.

This completes the test-suite reconciliation and behavior-preservation verification checkpoint. The full automated suite is green, and the user has confirmed the relevant behavior in the actual browser.

**P8.4.3 status:** The prerequisite regression gate is cleared. P8.4.3 native stage/gate implementation is now **ready to start**. No P8.4.3 implementation is recorded as completed by this checkpoint; the next work remains Task Group A, reconfirming the exact current native and Worker source paths before any implementation changes. --output-on-failure`
  Result: build completed and **1/1 test passed**.
</verified>

**Checkpoint C:** Application provenance construction, detached Scheduler/Manager propagation, native persistent-request validation, and initial/Tool-continuation `context_prepare` behavior are implemented and have passed the focused user-run verification above. Group C is closed. Proceed to Group D only; do not begin Group E until Group D has been implemented and reviewed.

### D. Emit native validation events at the task-submission boundary

- [ ] Locate the authoritative post-template, post-text/MTMD processing point immediately before `rd.post_tasks()`.
- [ ] Build `context_validate` from native measurements, not estimates from Python.
- [ ] Include at minimum processed server token-list count, effective slot context capacity, output-token limit/reserve, modality/MTMD path, and available media/model-position accounting as distinct metrics.
- [ ] Register and wait for the matching `context_decision` through the existing native Context pending-operation mechanism.
- [ ] On `accept`, submit the already processed task exactly once.
- [ ] On `fail`, return a typed logical-turn failure without submitting a task.
- [ ] On `revise`, do not submit the rejected task; advance candidate revision exactly once and pass the replacement candidate to the full route-rebuild path.
- [ ] Ensure every initial and Tool-resumed stage reaches this same validation boundary.
- [ ] Ensure ordinary HTTP routes do not acquire this gate.

**Checkpoint D:** Every managed stage is validated after authoritative processing and before task submission; rejected candidates cannot reach the scheduler.

### E. Integrate the Worker-owned Context handler

- [ ] Inject the reviewed temporary pass-through handler into the existing Worker-owned Context executor without moving work onto the IPC reader.
- [ ] For `context_prepare`, return the candidate unchanged with its provenance and correlation intact.
- [ ] For `context_validate`, return `accept` with the full correlation tuple.
- [ ] Preserve typed failure behavior if the handler raises, is unavailable, or cannot submit its reply.
- [ ] Ensure a reply is claimed/sent at most once, including races with cancellation and Worker shutdown.
- [ ] Ensure no arbitrary timeout, blocking queue operation, or new polling loop is introduced.
- [ ] Do not add DB persistence, tokenization, compaction, summary inference, or Context policy.

**Checkpoint E:** The new native gate has a minimal Worker-owned responder that preserves current candidate content and allows existing inference behavior to continue unchanged.

### F. Implement full-route revision and Tool-stage lifecycle

- [ ] Rebuild revised candidates through the complete route parse/template/media/tokenization path; never mutate or reuse the rejected processed task.
- [ ] Advance candidate revision monotonically and reject stale/duplicate replies from earlier revisions.
- [ ] Ensure a revised candidate remains in the same stage and a Tool-result continuation starts a new stage sequence.
- [ ] Ensure Tool-result continuation reuses the pinned canonical source snapshot and adds active-turn Tool messages in their original order.
- [ ] Preserve current user content, instructions, multimodal parts, and complete active-turn Tool exchanges through the no-op handler.
- [ ] Ensure final completion, route error, typed Context failure, cancellation, peer disconnect and Worker teardown release stage and logical-turn state.
- [ ] Confirm no Context event leaks to public turn events, API SSE or Toolbox execution.

**Checkpoint F:** Stage progression, revision, Tool continuation and all terminal cleanup paths preserve the established logical-turn and source-identity contracts.

### G. Focused regression coverage

- [ ] Native test: initial managed stage emits `context_prepare` with the exact correlation and pinned source identity.
- [ ] Native test: initial stage emits `context_validate` after processing and before task submission.
- [ ] Native test: no task is submitted before an `accept` decision.
- [ ] Native test: `fail` terminates without task submission.
- [ ] Native test: `revise` rebuilds the complete route, advances revision once, and does not reuse processed task/media state.
- [ ] Native test: stale, duplicate, wrong-stage, wrong-sequence, wrong-revision and wrong-gate replies are rejected.
- [ ] Native test: Tool-result continuation gets a new stage sequence and retains the same canonical source snapshot while active-turn messages evolve.
- [ ] Native test: cancellation, peer disconnect and teardown release Context waits and pinned state.
- [ ] Python test: pass-through handler preserves messages/provenance and returns correlated `accept`.
- [ ] Python test: executor remains off the IPC reader and public `on_turn_event` behavior is unchanged.
- [ ] Python test: handler failure and shutdown/cancellation races cannot double-reply or strand a native wait.
- [ ] Regression test: legacy non-persistent `model_turn` and ordinary HTTP routes retain their existing behavior.
- [ ] Regression test: public model-visible payload and Tool-call/result behavior are unchanged under the pass-through handler.
- [ ] Review tests against every task and acceptance criterion above.

**Checkpoint G:** Native stage/gate and Worker responder behavior are covered by focused tests. Test/build execution remains under the user's control.

### H. Final review and completion

- [ ] Review the complete source diff against P8.3.1-P8.3.3, P8.4.1, P8.4.2 and this task list.
- [ ] Verify every initial and Tool-resumed managed stage passes through prepare and validate exactly once per candidate revision.
- [ ] Verify `revise` never posts the rejected candidate and always rebuilds from structured messages.
- [ ] Verify legacy routes, ordinary HTTP routes, public turn events, Tool execution and lifecycle boundaries remain unchanged.
- [ ] Record exact files/functions, commits in both repositories, user-run focused commands/results and unresolved follow-ups.
- [ ] Update `docs/worker-ipc.md` only after behavior is implemented and verified; do not mark planned behavior implemented prematurely.
- [ ] Mark this slice complete only after user-run focused native and Python verification passes.

**Checkpoint H:** P8.4.3 is complete and its cross-session handoff records the next separately bounded Context Management policy slice.

## 4. Explicit non-goals

Do not implement any of the following in P8.4.3:

- [ ] Token counting policy, usable-budget/headroom calculations or context budgeting decisions.
- [ ] History compaction, truncation, summarization or summary reuse.
- [ ] Context database schema, persistence adapter or summary storage.
- [ ] Same-Worker summary inference or Tool-free summary request routing.
- [ ] Tool-result summarization or changes to Toolbox/Tool execution.
- [ ] Canonical conversation-history mutation or new conversation/message identity.
- [ ] New public HTTP/SSE events or changes to the public turn-event contract.
- [ ] Changes to Scheduler/Manager ownership, Worker selection, queueing or automatic sleep/wake.
- [ ] Changes to model loading, calibration, admission or GPU/resource policy.
- [ ] General IPC refactoring or unrelated test-suite cleanup.

These belong to later bounded slices or separate maintenance work.

## 5. Acceptance criteria

P8.4.3 is complete only when:

1. Every managed initial and Tool-resumed native inference stage emits a correlated `context_prepare` before route invocation.
2. Every managed candidate emits a correlated `context_validate` after authoritative template/media processing and before `rd.post_tasks()`.
3. Native waits use the existing Context pending-operation transport and preserve cancellation identity; no arbitrary timeout is introduced.
4. The Worker-owned executor responds through the reviewed no-policy compatibility handler without blocking the IPC reader.
5. `accept`, `revise`, and `fail` follow the P8.3.3 typed control contract.
6. A revised candidate is fully reprocessed and the rejected candidate is never submitted.
7. Tool continuations retain the pinned P8.4.2 source snapshot while active-turn messages evolve separately.
8. Context events remain private and do not alter public turn events, API SSE, Tool execution or ordinary HTTP routes.
9. Legacy/non-managed paths preserve their existing behavior.
10. Focused native and Python regression tests pass under user-run verification.
11. No Context budgeting policy, compaction, summaries or canonical history mutation is activated.

## 6. Separate follow-up: test-suite reconciliation

Test-suite reconciliation is intentionally separate from P8.4.3 implementation and must not be hidden inside this slice.

After this document is created, reconcile the user's currently failing tests as a distinct bounded task:

1. Start from the exact current user-reported test output and current branch HEAD; do not assume historical failures are still present.
2. Classify each failure as:
   - stale test expectation after an intentional architecture/UI/API change;
   - test not updated after a valid application-side fix;
   - genuine application regression;
   - fixture/mock drift or test isolation problem;
   - environment/build/setup failure.
3. Trace each failure to the current implementation and the relevant architecture/task decision before editing.
4. Fix production behavior when the application is wrong; update tests only when the expected behavior has legitimately changed.
5. Preserve regression coverage. Do not delete, broadly skip, weaken assertions, or change expected behavior merely to obtain a green suite.
6. Keep repairs grouped and targeted; record the exact test, diagnosis, changed files, commit and user-run result for each group.
7. Run tests only when the user runs them and reports results.

This reconciliation is the immediate next work item after the slice document is committed. It is not authorization to begin P8.4.3 implementation.

## 7. Implementation discipline

- Keep changes narrow and grouped by the task list above.
- Do not refactor unrelated native route, IPC, Worker, Scheduler, Manager or API behavior.
- Do not assume a current code path is correct without tracing it against the current branch.
- Use GitHub repository tools to inspect and edit source/document files. Do not use Desktop Commander or remote desktop access.
- Do not run local commands, tests, builds, model loads, inference, benchmarks, GPU queries or hardware checks. The user performs all execution and reports the results.
- Tests may be authored or updated as part of implementation. Record exact commands for the user to run; never claim an unrun test passed.
- Keep commits scoped to the task group and repository. Record each commit SHA and purpose.
- After each task group, report changed files/functions, completed checklist items, unresolved decisions and the next bounded task group.
- Update this document as decisions are made; do not silently expand the slice.
- If source inspection reveals a dependency outside this boundary, record it as a follow-up instead of implementing it here.

## 8. Cross-session handoff and collaboration

This slice may span multiple ChatGPT sessions. This section and the task groups above are the durable handoff; update them as implementation progresses so a new session can continue without relying on chat history.

### Repository and implementation workflow

- Application repository: `napolonia/betterVRAMd`, branch `vmm-sleep-wake`.
- Native repository: `napolonia/llama.cpp`, branch `bettervramd-vmm`.
- Use GitHub repository tools for source inspection, edits and commits. Do **not** use Desktop Commander or remote desktop access.
- Do not run local commands, tests, builds, model loads, inference, benchmarks, GPU queries or hardware checks. The user will perform all execution.
- The user prefers bounded implementation slices and targeted checkpoints. Do not expand a task group into unrelated cleanup.
- Preserve the architecture boundaries: canonical history belongs to `ConversationDatabase`; Scheduler owns automatic sleep/wake; Worker owns the backend, Tool wait and Context executor; Toolbox executes Tools separately; native llama.cpp owns prompt processing/tokenization and hard prompt limits.
- Do not connect Context policy, persistence, compaction or summaries in P8.4.3.

### Required handoff update at each session boundary

Before ending a session, update this document with:

1. The last completed task group/checkpoint and any partially completed items.
2. Exact files/functions changed and relevant commit SHAs in each repository.
3. Decisions confirmed, unresolved questions and discovered follow-up dependencies.
4. Focused test/build commands for the user to run, plus results only after the user reports them. Never imply unrun tests passed.
5. The single next task group and its first concrete inspection or implementation action.
6. The separate test-suite reconciliation status, without mixing its changes into P8.4.3.

A new ChatGPT session must:

1. Read this slice document first.
2. Inspect the current GitHub branch heads and source state; do not trust recorded SHAs as proof that no later changes exist.
3. Re-read the relevant P8.3.1-P8.3.3 decisions, P8.4.1 and P8.4.2 records, Context Architecture Sections 20-21, and `docs/worker-ipc.md`.
4. Resume from the last recorded checkpoint without restarting completed groups.
5. Use GitHub tools only for implementation and leave all test/build execution to the user.

## 9. Initial handoff

**Completed before implementation:** P8.4.1 transport and P8.4.2 source handoff are recorded as complete. The user most recently reported the native command:

```bash
cmake --build build-cuda --target test-server-ipc -j2 &&
ctest --test-dir build-cuda -R '^test-server-ipc$' --output-on-failure
```

Result: native target compiled/linked; CTest `test-server-ipc` passed 1/1 (3.15 seconds test time, 3.17 seconds total). This is focused native IPC verification, not a full native suite or inference validation.

**P8.4.3 implementation status:** Not started. No P8.4.3 source files changed.

**Immediate next action:** Reconcile the user's current test failures as a separate task, using fresh failure output and current source. No current P8.4.3 implementation should begin until that reconciliation step is complete or the user explicitly reprioritizes it.

**Known unresolved decision before P8.4.3 implementation:** Confirm the temporary no-policy pass-through handler contract in Task Group B. Proposed behavior is unchanged candidate/provenance on prepare and `accept` on validate. The P8.4.1 executor currently fails explicitly when no handler is configured; do not assume that should remain the runtime behavior once the route gate is connected.


## 10. Separate test-suite reconciliation checkpoint (2026-12-21)

This work is separate from P8.4.3 implementation. P8.4.3 remains planned and no native Context stage/gate source changes have been made.

### Baseline reported by user

User ran `.venv/bin/python -m pytest -q` on 2026-12-21:

- 2,537 passed
- 46 failed
- 249.57 seconds

Failures were grouped into:
- 25 conversation API failures (mostly HTTP 400, plus two generation-metadata expectation mismatches)
- 1 streaming retry HTTP 500
- 2 Manager thinking-capability lifecycle failures
- 9 plugin approval/invocation failures
- 3 plugin continuation/tool delivery usage or fixture failures
- 1 Web Search package version expectation
- 1 Manager retry call expectation
- 4 Worker stop lifecycle fixture failures

### Diagnoses and changes made; user verification pending

| Failure cluster | Diagnosis | Changes |
|---|---|---|
| Conversation turn submissions returning 400 | API persisted `reasoning_budget_tokens=None`; DB correctly rejects a null optional integer. The same shared path affected text, image, Library, and retry/idempotency cases. | Omit the optional generation option when unset. Commit `b65e632e`. |
| Two assistant metadata equality failures | API emitted `reasoning_tokens: null` when no measurement existed; optional metadata should remain absent. | Include the metadata key only when a valid count exists. Commit `b65e632e`. |
| Manager unsupported-thinking tests | Manager checked reasoning-channel availability but not per-request thinking-toggle capability. A template can expose a reasoning channel without supporting the toggle. | Require both `supports_reasoning_channel` and `supports_thinking_toggle` for explicit per-request thinking mode, for cached and freshly discovered capabilities. Commit `dc6c58cf`. |
| Plugin approval/invocation tests | Unit fixtures constructed `BetterVRAMdAPI` via `object.__new__` but omitted installed-manifest resolution state. The production API resolves declared actions through the installed registry. | Inject an explicit in-memory manifest resolver in these focused event/approval fixtures. Commits `9bc2c5d0`, `a93202a1`. |
| Tool-loop and resumed-continuation usage expectations | Usage totals now include the optional `reasoning_tokens` field, represented as `None` when unavailable. The older expected dictionaries listed only prompt/completion counts. | Update expected usage shape without weakening value assertions. Commits `5341e45b`, `6b5f1bd2`. |
| Tool retry delivery fixture | The retry request fixture predates the `native_model_turn` field now forwarded by Manager retry. | Add `native_model_turn=False` to the fixture. Commit `32753919`. |
| Manager retry call expectation | Manager retry now forwards the native logical-turn ownership flag. | Assert `native_model_turn=False` for the legacy request fixture. Commit `bface1276`. |
| Worker stop lifecycle fixtures | These tests construct `WorkerProcess` with `__new__` and bypass `__init__`, so the new Context executor field was absent. Normal Worker construction initializes it. | Initialize the field in the test fixture. Commit `38d6545a`. |
| Web Search package version | The workspace manifest is now version `0.2.5`; the test still asserted the older `0.2.1`. | Align the assertion with the current package manifest. Commit `cfe38aa1`. |
| Streaming retry HTTP 500 | The test's synthetic historical request omitted `reasoning_budget_tokens`, which the current retry path reads from the request snapshot. | Add the optional field to the synthetic request fixture. Commit `40061748`. |

### Focused verification requested from user

The assistant has not run any tests. After the above changes, user should run:

```bash
.venv/bin/python -m pytest -q \
  tests/test_conversation_api.py \
  tests/test_manager_module_lifecycle.py \
  tests/test_plugin_approval_resolution.py \
  tests/test_plugin_invocation_events.py \
  tests/test_plugin_chat_continuations.py \
  tests/test_plugin_chat_tool_delivery.py \
  tests/test_plugin_chat_tool_loop.py \
  tests/test_plugin_package_builder.py \
  tests/test_request_phases.py \
  tests/test_sleep_wake_lifecycle.py
```

Record the exact result here before proceeding. If any failures remain, inspect the new traceback/assertion against current source; do not assume the initial diagnosis was complete. Only after these focused results are reviewed should the user decide whether to rerun the full suite.

### Current checkpoint

- Production fixes committed: `b65e632e`, `dc6c58cf`, `a427e887` (unknown cached thinking capability now refreshes before rejection).
- Test-fixture/expectation updates committed: `9bc2c5d0`, `a93202a1`, `32753919`, `5341e45b`, `6b5f1bd2`, `bface1276`, `38d6545a`, `cfe38aa1`, `40061748`.
- Focused verification: pending user run.
- P8.4.3 implementation: not started.
- Next action: user runs the focused command above and reports the result; then reconcile any remaining failures individually.


### User caution and behavior-preservation review (2026-12-21)

User explicitly warned that this failure batch may overlap recent, not-yet-retested fixes to:
- Edit-message / edit-and-resubmit generation-option persistence.
- Chat Thinking checkbox ON/OFF behavior.

Do not treat these as unrelated stale tests, and do not request the focused batch or full suite until the following review is complete.

#### Edit-message behavior to preserve

- Database generation-options serializer intentionally accepts and validates `reasoning_budget_tokens` as a non-negative integer; it must not be weakened to accept arbitrary null/invalid values.
- Commits `0f79280` and `740b437` added/persisted this field. User previously ran the focused persistence checks successfully (2 passed).
- WebUI edit and branch-resubmit paths construct generation options containing `reasoning_budget_tokens`; they include the explicit `thinking` boolean when the selected model advertises reasoning support.
- Edit/resubmit must preserve selected model and generation settings; an explicit `thinking: false` is meaningful and must not be dropped.
- The new conversation-turn route currently builds the persistence dictionary with `reasoning_budget_tokens` even when the API default is `None`. Commit `b65e632e` changed this route to omit the key when unset. This is a proposed consistency fix at the route boundary, not a change to the strict database serializer or edit endpoint. It remains unverified and must be reviewed against the current intended API contract before being treated as final.

#### Thinking ON/OFF behavior to preserve

- Native Worker model-turn generation must forward explicit `true` and `false` as `generation.chat_template_kwargs.enable_thinking`; do not add `reasoning_effort` or replace this with a top-level `thinking` field.
- The llama.cpp chat-completion backend uses the same `chat_template_kwargs.enable_thinking` mapping.
- When OFF, hidden reasoning text must not be exposed in the assistant result/events, but reasoning token counts remain available for accounting.
- Relevant existing regression coverage is in `tests/test_manager_parallel_inference.py` and `tests/test_llama_cpp_chat.py`; prior commits include `0c02a3a` and `09ab523`, and the established template-only switch tests were updated in `990f570f5968a172db567ce63b4af9f262ce7326`.
- Manager capability validation added in this reconciliation checks both `supports_reasoning_channel` and `supports_thinking_toggle`. The two failing Manager lifecycle tests explicitly expect unsupported toggles to be rejected before generation (and to sleep a newly awakened healthy Worker). These are intentional behavior tests, not stale lifecycle expectations.
- **Review finding:** current WebUI `updateThinkingControl()` enables the checkbox based on `supports_reasoning_channel` alone, while Manager now also requires `supports_thinking_toggle`. Edit/branch generation-option construction and ordinary chat submission also key off reasoning-channel support. This capability-gate mismatch must be resolved deliberately so the UI never offers a toggle that the Manager will reject, while preserving explicit OFF as `false` for supported models.

#### Hold point

- Do not ask the user to run the previously proposed combined focused command yet.
- Do not label the two Manager failures stale.
- Review the UI capability predicate and all three submission paths (ordinary Chat, in-place edit, branch edit/regenerate) together with the native true/false forwarding tests.
- Review the edit generation-options serializer and the new-turn persistence route together; keep strict DB validation.
- Revisit the plugin test fixture changes separately. In particular, the injected manifest resolver in the two plugin fixture commits is a test seam and must not mask installed-registry behavior that those tests intend to cover.
- After these reviews, update this checkpoint with the final code/test changes and only then request a targeted user-run batch.

### Behavior-preservation review completed (2026-12-21)

The hold point above is now cleared for a **targeted user-run verification only**. No tests, builds, model loads, or inference runs were performed by the assistant.

#### Thinking capability contract and UI alignment

- Reviewed the native llama.cpp capability implementation in `common/chat.cpp`:
  - `supports_reasoning_channel` is determined by whether the template accepts `enable_thinking=true`.
  - `supports_thinking_toggle` is true only when reasoning-channel support exists **and** rendering with `enable_thinking=true` differs from rendering with `false`.
  - Therefore the Manager's requirement for both flags is intentional and correctly reflects the native capability contract.
- Python `LlamaCppBackend.get_chat_capabilities()` reads and validates both flags as strict booleans. It does not conflate channel support with actual toggle support.
- Added `supportsPerRequestThinking()` in the WebUI and applied it consistently to:
  - Thinking checkbox visibility/enabled state.
  - Ordinary Chat submission.
  - In-place edit-and-resubmit.
  - Branch edit/resubmit.
- The checkbox is hidden when per-request switching is unsupported. For supported templates, the selected per-model preference is still sent as an explicit boolean, including `false`.
- Regenerate already submits the checkbox value only when the control is enabled, so explicit OFF remains `false` and unsupported models omit the field.
- Added static WebUI regression coverage for the capability predicate and all submission paths.
- Native Worker and llama.cpp backend forwarding were inspected and left unchanged:
  - Explicit true/false still maps to `chat_template_kwargs.enable_thinking`.
  - No `reasoning_effort` substitution or top-level `thinking` replacement was introduced.
  - Existing Manager result finalization continues to suppress hidden reasoning text when OFF while retaining reasoning-token accounting.
- Manager's two lifecycle tests are intentional:
  - A cached explicit false capability rejects before model preparation.
  - Unknown cached capabilities are refreshed after preparation; a newly discovered unsupported toggle rejects generation and sleeps the healthy Worker.
  - The temporary earlier behavior that rejected unknown cached capabilities was reverted by `a427e887`; the final implementation is correct.

Commits:
- `170841fa`: align WebUI Thinking controls and payload gates with the native toggle capability.
- `524214f2`, `d5e23e9c`, `001ecc00`: add and refine static regression coverage for ordinary Chat, edit, branch, regenerate, and explicit OFF behavior.

#### Edit-message and generation-option persistence

- Rechecked the strict `ConversationDatabase._serialize_generation_options()` contract. It still accepts `reasoning_budget_tokens` only as a non-negative integer and rejects null, booleans, and invalid values. No serializer relaxation was made.
- The edit endpoint continues to persist the generation-options object supplied by the WebUI. The current edit and branch builders supply only supported fields, include the numeric reasoning budget, and include the Thinking boolean only when the selected template supports the toggle.
- Reviewed `b65e632e`: the ordinary `/v1/conversations/{id}/turns` route now omits `reasoning_budget_tokens` from the persisted options when its value is `None`. This is correct optional-field handling at the API boundary, not a weakening of database validation and not a change to edit persistence.
- The same commit omits `reasoning_tokens` from assistant generation metadata when no measurement is available, matching the existing optional metadata contract.
- The synthetic streaming-retry request fixture now includes `reasoning_budget_tokens=None`, because the retry path reads that optional request attribute.

#### Plugin and fixture reconciliation

- The manifest-resolver injections in `9bc2c5d0` and `a93202a1` are appropriate test seams: those tests construct `BetterVRAMdAPI` with `object.__new__` and explicitly test durable event/approval behavior using an in-memory manifest. They do not claim to test installed-registry discovery. Their manifests have no config schema, so the path under test does not need `plugin_config_store`.
- The plugin-declared failure path previously persisted and returned the plugin's untrusted error message. It now preserves the bounded error code but uses a generic message in the returned Tool result and durable event. This addresses the existing safety regression without changing successful Tool execution.
  - Commit `26b2e2cb`.
- Other fixture/expectation changes were checked against current contracts:
  - `native_model_turn=False` on synthetic legacy retry requests.
  - `reasoning_tokens=None` in Tool-loop usage totals when the model supplies no measurement; the usage accumulator deliberately includes all three counters as nullable values.
  - `_context_event_executor=None` for manually constructed Worker fixtures that bypass `__init__`.
  - Web Search package version assertion updated to the actual manifest version `0.2.5`.
- No lifecycle boundary, Tool execution path, native Worker true/false behavior, or P8 Context implementation was changed as part of this review.

#### Targeted verification for the user

Please run these commands locally. The assistant has not executed them.

Python regression batch:

```bash
.venv/bin/python -m pytest -q \
  tests/test_conversation_api.py \
  tests/test_manager_module_lifecycle.py \
  tests/test_manager_parallel_inference.py \
  tests/test_llama_cpp_chat.py \
  tests/test_plugin_approval_resolution.py \
  tests/test_plugin_invocation_events.py \
  tests/test_plugin_chat_continuations.py \
  tests/test_plugin_chat_tool_delivery.py \
  tests/test_plugin_chat_tool_loop.py \
  tests/test_plugin_package_builder.py \
  tests/test_request_phases.py \
  tests/test_sleep_wake_lifecycle.py
```

WebUI regression:

```bash
node --test tests/test_webui_chat_interactions.js
```

Report both exact results before any full-suite rerun. If anything fails, reconcile that failure against the current source rather than reverting the recent edit/Thinking behavior or relabeling intentional Manager lifecycle tests as stale.

#### Current checkpoint

- Behavior-preservation review: complete.
- Targeted verification: pending user run.
- P8.4.3 native stage/gate implementation: not started.
- Next step after results: fix only confirmed remaining failures, then decide whether to rerun the full suite.

### Targeted verification checkpoint (user-run, 2026-12-21)

The user ran the requested Python regression batch and WebUI test. Results:

- Python batch: **347 passed, 6 failed** in 49.97s.
- WebUI: **70 passed, 0 failed**.

The six Python failures were traced to three distinct causes:

1. **Runtime exception detail persisted in a Tool event**
   - The previous sanitization change covered plugin-declared failure responses, but the failing test exercises a runtime exception after dispatch.
   - The runtime wrapper still persisted the exception text, leaking private runtime detail into the durable event.
   - Fixed by retaining the exception's bounded error code and storing the generic message "Tool action failed during execution." The original exception is still re-raised unchanged to preserve caller behavior.
   - Commit: 5ef48a71.

2. **Web Search package-builder test expected an obsolete download path**
   - The Web Search source manifest now contains a pinned SHA-256 for its service archive.
   - The builder downloads and computes a digest only when the source manifest omits one. The test's mocked urlopen was therefore never called, and its expectation of the mock payload digest was stale.
   - Updated the test to assert that the generated package preserves the source manifest's pinned digest. The separate test for computing a missing digest remains in place.
   - Commit: 770d671e.

3. **Three duplicate WorkerProcess test fixtures were not updated**
   - tests/test_sleep_wake_lifecycle.py contains four repeated worker fixture definitions. The earlier edit initialized _context_event_executor in only the first one.
   - Updated the remaining three fixtures to initialize it to None, matching the already-updated first fixture and the manually constructed Worker shell.
   - Commit: 833c5b9b.

No tests, builds, model loads, or inference runs were performed by the assistant. The user should now rerun only the three affected files:

```bash
.venv/bin/python -m pytest -q \\
  tests/test_plugin_invocation_events.py \\
  tests/test_plugin_package_builder.py \\
  tests/test_sleep_wake_lifecycle.py
```

If these pass, the prior 347 passing tests and the 70 WebUI tests remain valid for the exact code revision already tested, but the Python batch should still be rerun once as a whole after this small reconciliation to establish a clean combined result.

P8.4.3 native stage/gate implementation remains unstarted.

### Full-suite regression reconciliation (2026-12-21)

User ran `.venv/bin/python -m pytest -q`:
- 2,582 passed.
- 1 failed: `tests/test_dashboard_feedback.py::test_chat_composer_keeps_model_and_thinking_controls_in_toolbar_and_supports_enter_send`.

This is a stale static assertion, not a WebUI regression. The test required the old unconditional `wrap.hidden = false;` behavior. The current capability-aware implementation correctly uses `wrap.hidden = !supported;`, hiding the per-request Thinking control when the selected model's template does not support switching. The dedicated WebUI regression test already verifies this contract and passed all 70 tests.

Updated the stale assertion to require `wrap.hidden = !supported;`.

Commit: `74aef094`.

Verification pending: user should rerun the single dashboard test, then the full suite. No tests were run by the assistant. P8.4.3 native stage/gate implementation remains not started.


### Final regression and browser verification checkpoint (user-run, 2026-12-21)

The user reran the complete JavaScript and Python suites after the dashboard assertion correction and confirmed both relevant features in the browser.

Automated results:

- `node --test tests/*.js`: **155 passed, 0 failed**.
- `.venv/bin/python -m pytest -q`: **2,583 passed, 0 failed** in 262.76 seconds.
- Combined automated result: **2,738 passed, 0 failed**.

Manual browser verification:

- The user tested the WebUI in-browser and confirmed that both recently reviewed features continue to work correctly:
  - Per-request Thinking control behavior.
  - Edit-message / edit-and-resubmit behavior.

This completes the test-suite reconciliation and behavior-preservation verification checkpoint. The full automated suite is green, and the user has confirmed the relevant behavior in the actual browser.

**P8.4.3 status:** The prerequisite regression gate is cleared. P8.4.3 native stage/gate implementation is now **ready to start**. No P8.4.3 implementation is recorded as completed by this checkpoint; the next work remains Task Group A, reconfirming the exact current native and Worker source paths before any implementation changes. --output-on-failure
```

Application:
```bash
.venv/bin/python -m pytest -q tests/test_conversation_api.py -k 'queued_context_refresh'
.venv/bin/python -m pytest -q tests/test_scheduler_parallel.py -k 'opaque_context_source'
.venv/bin/python -m pytest -q tests/test_manager_parallel_inference.py -k 'dispatches_native_model_turn'
```

No tests or builds have been run by the assistant. The implementation and focused regression tests are committed; the user's execution and results are required before treating Checkpoint C as verified.

### D. Emit native validation events at the task-submission boundary

- [ ] Locate the authoritative post-template, post-text/MTMD processing point immediately before `rd.post_tasks()`.
- [ ] Build `context_validate` from native measurements, not estimates from Python.
- [ ] Include at minimum processed server token-list count, effective slot context capacity, output-token limit/reserve, modality/MTMD path, and available media/model-position accounting as distinct metrics.
- [ ] Register and wait for the matching `context_decision` through the existing native Context pending-operation mechanism.
- [ ] On `accept`, submit the already processed task exactly once.
- [ ] On `fail`, return a typed logical-turn failure without submitting a task.
- [ ] On `revise`, do not submit the rejected task; advance candidate revision exactly once and pass the replacement candidate to the full route-rebuild path.
- [ ] Ensure every initial and Tool-resumed stage reaches this same validation boundary.
- [ ] Ensure ordinary HTTP routes do not acquire this gate.

**Checkpoint D:** Every managed stage is validated after authoritative processing and before task submission; rejected candidates cannot reach the scheduler.

### E. Integrate the Worker-owned Context handler

- [ ] Inject the reviewed temporary pass-through handler into the existing Worker-owned Context executor without moving work onto the IPC reader.
- [ ] For `context_prepare`, return the candidate unchanged with its provenance and correlation intact.
- [ ] For `context_validate`, return `accept` with the full correlation tuple.
- [ ] Preserve typed failure behavior if the handler raises, is unavailable, or cannot submit its reply.
- [ ] Ensure a reply is claimed/sent at most once, including races with cancellation and Worker shutdown.
- [ ] Ensure no arbitrary timeout, blocking queue operation, or new polling loop is introduced.
- [ ] Do not add DB persistence, tokenization, compaction, summary inference, or Context policy.

**Checkpoint E:** The new native gate has a minimal Worker-owned responder that preserves current candidate content and allows existing inference behavior to continue unchanged.

### F. Implement full-route revision and Tool-stage lifecycle

- [ ] Rebuild revised candidates through the complete route parse/template/media/tokenization path; never mutate or reuse the rejected processed task.
- [ ] Advance candidate revision monotonically and reject stale/duplicate replies from earlier revisions.
- [ ] Ensure a revised candidate remains in the same stage and a Tool-result continuation starts a new stage sequence.
- [ ] Ensure Tool-result continuation reuses the pinned canonical source snapshot and adds active-turn Tool messages in their original order.
- [ ] Preserve current user content, instructions, multimodal parts, and complete active-turn Tool exchanges through the no-op handler.
- [ ] Ensure final completion, route error, typed Context failure, cancellation, peer disconnect and Worker teardown release stage and logical-turn state.
- [ ] Confirm no Context event leaks to public turn events, API SSE or Toolbox execution.

**Checkpoint F:** Stage progression, revision, Tool continuation and all terminal cleanup paths preserve the established logical-turn and source-identity contracts.

### G. Focused regression coverage

- [ ] Native test: initial managed stage emits `context_prepare` with the exact correlation and pinned source identity.
- [ ] Native test: initial stage emits `context_validate` after processing and before task submission.
- [ ] Native test: no task is submitted before an `accept` decision.
- [ ] Native test: `fail` terminates without task submission.
- [ ] Native test: `revise` rebuilds the complete route, advances revision once, and does not reuse processed task/media state.
- [ ] Native test: stale, duplicate, wrong-stage, wrong-sequence, wrong-revision and wrong-gate replies are rejected.
- [ ] Native test: Tool-result continuation gets a new stage sequence and retains the same canonical source snapshot while active-turn messages evolve.
- [ ] Native test: cancellation, peer disconnect and teardown release Context waits and pinned state.
- [ ] Python test: pass-through handler preserves messages/provenance and returns correlated `accept`.
- [ ] Python test: executor remains off the IPC reader and public `on_turn_event` behavior is unchanged.
- [ ] Python test: handler failure and shutdown/cancellation races cannot double-reply or strand a native wait.
- [ ] Regression test: legacy non-persistent `model_turn` and ordinary HTTP routes retain their existing behavior.
- [ ] Regression test: public model-visible payload and Tool-call/result behavior are unchanged under the pass-through handler.
- [ ] Review tests against every task and acceptance criterion above.

**Checkpoint G:** Native stage/gate and Worker responder behavior are covered by focused tests. Test/build execution remains under the user's control.

### H. Final review and completion

- [ ] Review the complete source diff against P8.3.1-P8.3.3, P8.4.1, P8.4.2 and this task list.
- [ ] Verify every initial and Tool-resumed managed stage passes through prepare and validate exactly once per candidate revision.
- [ ] Verify `revise` never posts the rejected candidate and always rebuilds from structured messages.
- [ ] Verify legacy routes, ordinary HTTP routes, public turn events, Tool execution and lifecycle boundaries remain unchanged.
- [ ] Record exact files/functions, commits in both repositories, user-run focused commands/results and unresolved follow-ups.
- [ ] Update `docs/worker-ipc.md` only after behavior is implemented and verified; do not mark planned behavior implemented prematurely.
- [ ] Mark this slice complete only after user-run focused native and Python verification passes.

**Checkpoint H:** P8.4.3 is complete and its cross-session handoff records the next separately bounded Context Management policy slice.

## 4. Explicit non-goals

Do not implement any of the following in P8.4.3:

- [ ] Token counting policy, usable-budget/headroom calculations or context budgeting decisions.
- [ ] History compaction, truncation, summarization or summary reuse.
- [ ] Context database schema, persistence adapter or summary storage.
- [ ] Same-Worker summary inference or Tool-free summary request routing.
- [ ] Tool-result summarization or changes to Toolbox/Tool execution.
- [ ] Canonical conversation-history mutation or new conversation/message identity.
- [ ] New public HTTP/SSE events or changes to the public turn-event contract.
- [ ] Changes to Scheduler/Manager ownership, Worker selection, queueing or automatic sleep/wake.
- [ ] Changes to model loading, calibration, admission or GPU/resource policy.
- [ ] General IPC refactoring or unrelated test-suite cleanup.

These belong to later bounded slices or separate maintenance work.

## 5. Acceptance criteria

P8.4.3 is complete only when:

1. Every managed initial and Tool-resumed native inference stage emits a correlated `context_prepare` before route invocation.
2. Every managed candidate emits a correlated `context_validate` after authoritative template/media processing and before `rd.post_tasks()`.
3. Native waits use the existing Context pending-operation transport and preserve cancellation identity; no arbitrary timeout is introduced.
4. The Worker-owned executor responds through the reviewed no-policy compatibility handler without blocking the IPC reader.
5. `accept`, `revise`, and `fail` follow the P8.3.3 typed control contract.
6. A revised candidate is fully reprocessed and the rejected candidate is never submitted.
7. Tool continuations retain the pinned P8.4.2 source snapshot while active-turn messages evolve separately.
8. Context events remain private and do not alter public turn events, API SSE, Tool execution or ordinary HTTP routes.
9. Legacy/non-managed paths preserve their existing behavior.
10. Focused native and Python regression tests pass under user-run verification.
11. No Context budgeting policy, compaction, summaries or canonical history mutation is activated.

## 6. Separate follow-up: test-suite reconciliation

Test-suite reconciliation is intentionally separate from P8.4.3 implementation and must not be hidden inside this slice.

After this document is created, reconcile the user's currently failing tests as a distinct bounded task:

1. Start from the exact current user-reported test output and current branch HEAD; do not assume historical failures are still present.
2. Classify each failure as:
   - stale test expectation after an intentional architecture/UI/API change;
   - test not updated after a valid application-side fix;
   - genuine application regression;
   - fixture/mock drift or test isolation problem;
   - environment/build/setup failure.
3. Trace each failure to the current implementation and the relevant architecture/task decision before editing.
4. Fix production behavior when the application is wrong; update tests only when the expected behavior has legitimately changed.
5. Preserve regression coverage. Do not delete, broadly skip, weaken assertions, or change expected behavior merely to obtain a green suite.
6. Keep repairs grouped and targeted; record the exact test, diagnosis, changed files, commit and user-run result for each group.
7. Run tests only when the user runs them and reports results.

This reconciliation is the immediate next work item after the slice document is committed. It is not authorization to begin P8.4.3 implementation.

## 7. Implementation discipline

- Keep changes narrow and grouped by the task list above.
- Do not refactor unrelated native route, IPC, Worker, Scheduler, Manager or API behavior.
- Do not assume a current code path is correct without tracing it against the current branch.
- Use GitHub repository tools to inspect and edit source/document files. Do not use Desktop Commander or remote desktop access.
- Do not run local commands, tests, builds, model loads, inference, benchmarks, GPU queries or hardware checks. The user performs all execution and reports the results.
- Tests may be authored or updated as part of implementation. Record exact commands for the user to run; never claim an unrun test passed.
- Keep commits scoped to the task group and repository. Record each commit SHA and purpose.
- After each task group, report changed files/functions, completed checklist items, unresolved decisions and the next bounded task group.
- Update this document as decisions are made; do not silently expand the slice.
- If source inspection reveals a dependency outside this boundary, record it as a follow-up instead of implementing it here.

## 8. Cross-session handoff and collaboration

This slice may span multiple ChatGPT sessions. This section and the task groups above are the durable handoff; update them as implementation progresses so a new session can continue without relying on chat history.

### Repository and implementation workflow

- Application repository: `napolonia/betterVRAMd`, branch `vmm-sleep-wake`.
- Native repository: `napolonia/llama.cpp`, branch `bettervramd-vmm`.
- Use GitHub repository tools for source inspection, edits and commits. Do **not** use Desktop Commander or remote desktop access.
- Do not run local commands, tests, builds, model loads, inference, benchmarks, GPU queries or hardware checks. The user will perform all execution.
- The user prefers bounded implementation slices and targeted checkpoints. Do not expand a task group into unrelated cleanup.
- Preserve the architecture boundaries: canonical history belongs to `ConversationDatabase`; Scheduler owns automatic sleep/wake; Worker owns the backend, Tool wait and Context executor; Toolbox executes Tools separately; native llama.cpp owns prompt processing/tokenization and hard prompt limits.
- Do not connect Context policy, persistence, compaction or summaries in P8.4.3.

### Required handoff update at each session boundary

Before ending a session, update this document with:

1. The last completed task group/checkpoint and any partially completed items.
2. Exact files/functions changed and relevant commit SHAs in each repository.
3. Decisions confirmed, unresolved questions and discovered follow-up dependencies.
4. Focused test/build commands for the user to run, plus results only after the user reports them. Never imply unrun tests passed.
5. The single next task group and its first concrete inspection or implementation action.
6. The separate test-suite reconciliation status, without mixing its changes into P8.4.3.

A new ChatGPT session must:

1. Read this slice document first.
2. Inspect the current GitHub branch heads and source state; do not trust recorded SHAs as proof that no later changes exist.
3. Re-read the relevant P8.3.1-P8.3.3 decisions, P8.4.1 and P8.4.2 records, Context Architecture Sections 20-21, and `docs/worker-ipc.md`.
4. Resume from the last recorded checkpoint without restarting completed groups.
5. Use GitHub tools only for implementation and leave all test/build execution to the user.

## 9. Initial handoff

**Completed before implementation:** P8.4.1 transport and P8.4.2 source handoff are recorded as complete. The user most recently reported the native command:

```bash
cmake --build build-cuda --target test-server-ipc -j2 &&
ctest --test-dir build-cuda -R '^test-server-ipc$' --output-on-failure
```

Result: native target compiled/linked; CTest `test-server-ipc` passed 1/1 (3.15 seconds test time, 3.17 seconds total). This is focused native IPC verification, not a full native suite or inference validation.

**P8.4.3 implementation status:** Not started. No P8.4.3 source files changed.

**Immediate next action:** Reconcile the user's current test failures as a separate task, using fresh failure output and current source. No current P8.4.3 implementation should begin until that reconciliation step is complete or the user explicitly reprioritizes it.

**Known unresolved decision before P8.4.3 implementation:** Confirm the temporary no-policy pass-through handler contract in Task Group B. Proposed behavior is unchanged candidate/provenance on prepare and `accept` on validate. The P8.4.1 executor currently fails explicitly when no handler is configured; do not assume that should remain the runtime behavior once the route gate is connected.


## 10. Separate test-suite reconciliation checkpoint (2026-12-21)

This work is separate from P8.4.3 implementation. P8.4.3 remains planned and no native Context stage/gate source changes have been made.

### Baseline reported by user

User ran `.venv/bin/python -m pytest -q` on 2026-12-21:

- 2,537 passed
- 46 failed
- 249.57 seconds

Failures were grouped into:
- 25 conversation API failures (mostly HTTP 400, plus two generation-metadata expectation mismatches)
- 1 streaming retry HTTP 500
- 2 Manager thinking-capability lifecycle failures
- 9 plugin approval/invocation failures
- 3 plugin continuation/tool delivery usage or fixture failures
- 1 Web Search package version expectation
- 1 Manager retry call expectation
- 4 Worker stop lifecycle fixture failures

### Diagnoses and changes made; user verification pending

| Failure cluster | Diagnosis | Changes |
|---|---|---|
| Conversation turn submissions returning 400 | API persisted `reasoning_budget_tokens=None`; DB correctly rejects a null optional integer. The same shared path affected text, image, Library, and retry/idempotency cases. | Omit the optional generation option when unset. Commit `b65e632e`. |
| Two assistant metadata equality failures | API emitted `reasoning_tokens: null` when no measurement existed; optional metadata should remain absent. | Include the metadata key only when a valid count exists. Commit `b65e632e`. |
| Manager unsupported-thinking tests | Manager checked reasoning-channel availability but not per-request thinking-toggle capability. A template can expose a reasoning channel without supporting the toggle. | Require both `supports_reasoning_channel` and `supports_thinking_toggle` for explicit per-request thinking mode, for cached and freshly discovered capabilities. Commit `dc6c58cf`. |
| Plugin approval/invocation tests | Unit fixtures constructed `BetterVRAMdAPI` via `object.__new__` but omitted installed-manifest resolution state. The production API resolves declared actions through the installed registry. | Inject an explicit in-memory manifest resolver in these focused event/approval fixtures. Commits `9bc2c5d0`, `a93202a1`. |
| Tool-loop and resumed-continuation usage expectations | Usage totals now include the optional `reasoning_tokens` field, represented as `None` when unavailable. The older expected dictionaries listed only prompt/completion counts. | Update expected usage shape without weakening value assertions. Commits `5341e45b`, `6b5f1bd2`. |
| Tool retry delivery fixture | The retry request fixture predates the `native_model_turn` field now forwarded by Manager retry. | Add `native_model_turn=False` to the fixture. Commit `32753919`. |
| Manager retry call expectation | Manager retry now forwards the native logical-turn ownership flag. | Assert `native_model_turn=False` for the legacy request fixture. Commit `bface1276`. |
| Worker stop lifecycle fixtures | These tests construct `WorkerProcess` with `__new__` and bypass `__init__`, so the new Context executor field was absent. Normal Worker construction initializes it. | Initialize the field in the test fixture. Commit `38d6545a`. |
| Web Search package version | The workspace manifest is now version `0.2.5`; the test still asserted the older `0.2.1`. | Align the assertion with the current package manifest. Commit `cfe38aa1`. |
| Streaming retry HTTP 500 | The test's synthetic historical request omitted `reasoning_budget_tokens`, which the current retry path reads from the request snapshot. | Add the optional field to the synthetic request fixture. Commit `40061748`. |

### Focused verification requested from user

The assistant has not run any tests. After the above changes, user should run:

```bash
.venv/bin/python -m pytest -q \
  tests/test_conversation_api.py \
  tests/test_manager_module_lifecycle.py \
  tests/test_plugin_approval_resolution.py \
  tests/test_plugin_invocation_events.py \
  tests/test_plugin_chat_continuations.py \
  tests/test_plugin_chat_tool_delivery.py \
  tests/test_plugin_chat_tool_loop.py \
  tests/test_plugin_package_builder.py \
  tests/test_request_phases.py \
  tests/test_sleep_wake_lifecycle.py
```

Record the exact result here before proceeding. If any failures remain, inspect the new traceback/assertion against current source; do not assume the initial diagnosis was complete. Only after these focused results are reviewed should the user decide whether to rerun the full suite.

### Current checkpoint

- Production fixes committed: `b65e632e`, `dc6c58cf`, `a427e887` (unknown cached thinking capability now refreshes before rejection).
- Test-fixture/expectation updates committed: `9bc2c5d0`, `a93202a1`, `32753919`, `5341e45b`, `6b5f1bd2`, `bface1276`, `38d6545a`, `cfe38aa1`, `40061748`.
- Focused verification: pending user run.
- P8.4.3 implementation: not started.
- Next action: user runs the focused command above and reports the result; then reconcile any remaining failures individually.


### User caution and behavior-preservation review (2026-12-21)

User explicitly warned that this failure batch may overlap recent, not-yet-retested fixes to:
- Edit-message / edit-and-resubmit generation-option persistence.
- Chat Thinking checkbox ON/OFF behavior.

Do not treat these as unrelated stale tests, and do not request the focused batch or full suite until the following review is complete.

#### Edit-message behavior to preserve

- Database generation-options serializer intentionally accepts and validates `reasoning_budget_tokens` as a non-negative integer; it must not be weakened to accept arbitrary null/invalid values.
- Commits `0f79280` and `740b437` added/persisted this field. User previously ran the focused persistence checks successfully (2 passed).
- WebUI edit and branch-resubmit paths construct generation options containing `reasoning_budget_tokens`; they include the explicit `thinking` boolean when the selected model advertises reasoning support.
- Edit/resubmit must preserve selected model and generation settings; an explicit `thinking: false` is meaningful and must not be dropped.
- The new conversation-turn route currently builds the persistence dictionary with `reasoning_budget_tokens` even when the API default is `None`. Commit `b65e632e` changed this route to omit the key when unset. This is a proposed consistency fix at the route boundary, not a change to the strict database serializer or edit endpoint. It remains unverified and must be reviewed against the current intended API contract before being treated as final.

#### Thinking ON/OFF behavior to preserve

- Native Worker model-turn generation must forward explicit `true` and `false` as `generation.chat_template_kwargs.enable_thinking`; do not add `reasoning_effort` or replace this with a top-level `thinking` field.
- The llama.cpp chat-completion backend uses the same `chat_template_kwargs.enable_thinking` mapping.
- When OFF, hidden reasoning text must not be exposed in the assistant result/events, but reasoning token counts remain available for accounting.
- Relevant existing regression coverage is in `tests/test_manager_parallel_inference.py` and `tests/test_llama_cpp_chat.py`; prior commits include `0c02a3a` and `09ab523`, and the established template-only switch tests were updated in `990f570f5968a172db567ce63b4af9f262ce7326`.
- Manager capability validation added in this reconciliation checks both `supports_reasoning_channel` and `supports_thinking_toggle`. The two failing Manager lifecycle tests explicitly expect unsupported toggles to be rejected before generation (and to sleep a newly awakened healthy Worker). These are intentional behavior tests, not stale lifecycle expectations.
- **Review finding:** current WebUI `updateThinkingControl()` enables the checkbox based on `supports_reasoning_channel` alone, while Manager now also requires `supports_thinking_toggle`. Edit/branch generation-option construction and ordinary chat submission also key off reasoning-channel support. This capability-gate mismatch must be resolved deliberately so the UI never offers a toggle that the Manager will reject, while preserving explicit OFF as `false` for supported models.

#### Hold point

- Do not ask the user to run the previously proposed combined focused command yet.
- Do not label the two Manager failures stale.
- Review the UI capability predicate and all three submission paths (ordinary Chat, in-place edit, branch edit/regenerate) together with the native true/false forwarding tests.
- Review the edit generation-options serializer and the new-turn persistence route together; keep strict DB validation.
- Revisit the plugin test fixture changes separately. In particular, the injected manifest resolver in the two plugin fixture commits is a test seam and must not mask installed-registry behavior that those tests intend to cover.
- After these reviews, update this checkpoint with the final code/test changes and only then request a targeted user-run batch.

### Behavior-preservation review completed (2026-12-21)

The hold point above is now cleared for a **targeted user-run verification only**. No tests, builds, model loads, or inference runs were performed by the assistant.

#### Thinking capability contract and UI alignment

- Reviewed the native llama.cpp capability implementation in `common/chat.cpp`:
  - `supports_reasoning_channel` is determined by whether the template accepts `enable_thinking=true`.
  - `supports_thinking_toggle` is true only when reasoning-channel support exists **and** rendering with `enable_thinking=true` differs from rendering with `false`.
  - Therefore the Manager's requirement for both flags is intentional and correctly reflects the native capability contract.
- Python `LlamaCppBackend.get_chat_capabilities()` reads and validates both flags as strict booleans. It does not conflate channel support with actual toggle support.
- Added `supportsPerRequestThinking()` in the WebUI and applied it consistently to:
  - Thinking checkbox visibility/enabled state.
  - Ordinary Chat submission.
  - In-place edit-and-resubmit.
  - Branch edit/resubmit.
- The checkbox is hidden when per-request switching is unsupported. For supported templates, the selected per-model preference is still sent as an explicit boolean, including `false`.
- Regenerate already submits the checkbox value only when the control is enabled, so explicit OFF remains `false` and unsupported models omit the field.
- Added static WebUI regression coverage for the capability predicate and all submission paths.
- Native Worker and llama.cpp backend forwarding were inspected and left unchanged:
  - Explicit true/false still maps to `chat_template_kwargs.enable_thinking`.
  - No `reasoning_effort` substitution or top-level `thinking` replacement was introduced.
  - Existing Manager result finalization continues to suppress hidden reasoning text when OFF while retaining reasoning-token accounting.
- Manager's two lifecycle tests are intentional:
  - A cached explicit false capability rejects before model preparation.
  - Unknown cached capabilities are refreshed after preparation; a newly discovered unsupported toggle rejects generation and sleeps the healthy Worker.
  - The temporary earlier behavior that rejected unknown cached capabilities was reverted by `a427e887`; the final implementation is correct.

Commits:
- `170841fa`: align WebUI Thinking controls and payload gates with the native toggle capability.
- `524214f2`, `d5e23e9c`, `001ecc00`: add and refine static regression coverage for ordinary Chat, edit, branch, regenerate, and explicit OFF behavior.

#### Edit-message and generation-option persistence

- Rechecked the strict `ConversationDatabase._serialize_generation_options()` contract. It still accepts `reasoning_budget_tokens` only as a non-negative integer and rejects null, booleans, and invalid values. No serializer relaxation was made.
- The edit endpoint continues to persist the generation-options object supplied by the WebUI. The current edit and branch builders supply only supported fields, include the numeric reasoning budget, and include the Thinking boolean only when the selected template supports the toggle.
- Reviewed `b65e632e`: the ordinary `/v1/conversations/{id}/turns` route now omits `reasoning_budget_tokens` from the persisted options when its value is `None`. This is correct optional-field handling at the API boundary, not a weakening of database validation and not a change to edit persistence.
- The same commit omits `reasoning_tokens` from assistant generation metadata when no measurement is available, matching the existing optional metadata contract.
- The synthetic streaming-retry request fixture now includes `reasoning_budget_tokens=None`, because the retry path reads that optional request attribute.

#### Plugin and fixture reconciliation

- The manifest-resolver injections in `9bc2c5d0` and `a93202a1` are appropriate test seams: those tests construct `BetterVRAMdAPI` with `object.__new__` and explicitly test durable event/approval behavior using an in-memory manifest. They do not claim to test installed-registry discovery. Their manifests have no config schema, so the path under test does not need `plugin_config_store`.
- The plugin-declared failure path previously persisted and returned the plugin's untrusted error message. It now preserves the bounded error code but uses a generic message in the returned Tool result and durable event. This addresses the existing safety regression without changing successful Tool execution.
  - Commit `26b2e2cb`.
- Other fixture/expectation changes were checked against current contracts:
  - `native_model_turn=False` on synthetic legacy retry requests.
  - `reasoning_tokens=None` in Tool-loop usage totals when the model supplies no measurement; the usage accumulator deliberately includes all three counters as nullable values.
  - `_context_event_executor=None` for manually constructed Worker fixtures that bypass `__init__`.
  - Web Search package version assertion updated to the actual manifest version `0.2.5`.
- No lifecycle boundary, Tool execution path, native Worker true/false behavior, or P8 Context implementation was changed as part of this review.

#### Targeted verification for the user

Please run these commands locally. The assistant has not executed them.

Python regression batch:

```bash
.venv/bin/python -m pytest -q \
  tests/test_conversation_api.py \
  tests/test_manager_module_lifecycle.py \
  tests/test_manager_parallel_inference.py \
  tests/test_llama_cpp_chat.py \
  tests/test_plugin_approval_resolution.py \
  tests/test_plugin_invocation_events.py \
  tests/test_plugin_chat_continuations.py \
  tests/test_plugin_chat_tool_delivery.py \
  tests/test_plugin_chat_tool_loop.py \
  tests/test_plugin_package_builder.py \
  tests/test_request_phases.py \
  tests/test_sleep_wake_lifecycle.py
```

WebUI regression:

```bash
node --test tests/test_webui_chat_interactions.js
```

Report both exact results before any full-suite rerun. If anything fails, reconcile that failure against the current source rather than reverting the recent edit/Thinking behavior or relabeling intentional Manager lifecycle tests as stale.

#### Current checkpoint

- Behavior-preservation review: complete.
- Targeted verification: pending user run.
- P8.4.3 native stage/gate implementation: not started.
- Next step after results: fix only confirmed remaining failures, then decide whether to rerun the full suite.

### Targeted verification checkpoint (user-run, 2026-12-21)

The user ran the requested Python regression batch and WebUI test. Results:

- Python batch: **347 passed, 6 failed** in 49.97s.
- WebUI: **70 passed, 0 failed**.

The six Python failures were traced to three distinct causes:

1. **Runtime exception detail persisted in a Tool event**
   - The previous sanitization change covered plugin-declared failure responses, but the failing test exercises a runtime exception after dispatch.
   - The runtime wrapper still persisted the exception text, leaking private runtime detail into the durable event.
   - Fixed by retaining the exception's bounded error code and storing the generic message "Tool action failed during execution." The original exception is still re-raised unchanged to preserve caller behavior.
   - Commit: 5ef48a71.

2. **Web Search package-builder test expected an obsolete download path**
   - The Web Search source manifest now contains a pinned SHA-256 for its service archive.
   - The builder downloads and computes a digest only when the source manifest omits one. The test's mocked urlopen was therefore never called, and its expectation of the mock payload digest was stale.
   - Updated the test to assert that the generated package preserves the source manifest's pinned digest. The separate test for computing a missing digest remains in place.
   - Commit: 770d671e.

3. **Three duplicate WorkerProcess test fixtures were not updated**
   - tests/test_sleep_wake_lifecycle.py contains four repeated worker fixture definitions. The earlier edit initialized _context_event_executor in only the first one.
   - Updated the remaining three fixtures to initialize it to None, matching the already-updated first fixture and the manually constructed Worker shell.
   - Commit: 833c5b9b.

No tests, builds, model loads, or inference runs were performed by the assistant. The user should now rerun only the three affected files:

```bash
.venv/bin/python -m pytest -q \\
  tests/test_plugin_invocation_events.py \\
  tests/test_plugin_package_builder.py \\
  tests/test_sleep_wake_lifecycle.py
```

If these pass, the prior 347 passing tests and the 70 WebUI tests remain valid for the exact code revision already tested, but the Python batch should still be rerun once as a whole after this small reconciliation to establish a clean combined result.

P8.4.3 native stage/gate implementation remains unstarted.

### Full-suite regression reconciliation (2026-12-21)

User ran `.venv/bin/python -m pytest -q`:
- 2,582 passed.
- 1 failed: `tests/test_dashboard_feedback.py::test_chat_composer_keeps_model_and_thinking_controls_in_toolbar_and_supports_enter_send`.

This is a stale static assertion, not a WebUI regression. The test required the old unconditional `wrap.hidden = false;` behavior. The current capability-aware implementation correctly uses `wrap.hidden = !supported;`, hiding the per-request Thinking control when the selected model's template does not support switching. The dedicated WebUI regression test already verifies this contract and passed all 70 tests.

Updated the stale assertion to require `wrap.hidden = !supported;`.

Commit: `74aef094`.

Verification pending: user should rerun the single dashboard test, then the full suite. No tests were run by the assistant. P8.4.3 native stage/gate implementation remains not started.


### Final regression and browser verification checkpoint (user-run, 2026-12-21)

The user reran the complete JavaScript and Python suites after the dashboard assertion correction and confirmed both relevant features in the browser.

Automated results:

- `node --test tests/*.js`: **155 passed, 0 failed**.
- `.venv/bin/python -m pytest -q`: **2,583 passed, 0 failed** in 262.76 seconds.
- Combined automated result: **2,738 passed, 0 failed**.

Manual browser verification:

- The user tested the WebUI in-browser and confirmed that both recently reviewed features continue to work correctly:
  - Per-request Thinking control behavior.
  - Edit-message / edit-and-resubmit behavior.

This completes the test-suite reconciliation and behavior-preservation verification checkpoint. The full automated suite is green, and the user has confirmed the relevant behavior in the actual browser.

**P8.4.3 status:** The prerequisite regression gate is cleared. P8.4.3 native stage/gate implementation is now **ready to start**. No P8.4.3 implementation is recorded as completed by this checkpoint; the next work remains Task Group A, reconfirming the exact current native and Worker source paths before any implementation changes.

### Group D review and closure (2026-12-22)

The user reviewed Group D after running the focused native and application checks. Both passed:

- Native build and CTest: test-server-ipc built successfully; **1/1 passed**.
- Application: tests/test_context_ipc_transport.py: **6 passed**.

The two native compiler corrections are committed:
- ac78fcee61a3eb13596199c14c9d9fc8c73622ec: use common_json for the callback type in server-http.h.
- 7fab1a9d51356064acc0152aab967b2a723eef30: declare stage identity and revision at the enclosing stage-loop scope.

Group D is closed. The temporary fail-closed response to revise remains intentional until Group F implements complete route rebuilding.

### Group E implementation record (reviewed, accepted and closed)

Application repository napolonia/betterVRAMd, branch vmm-sleep-wake:
- vramd/worker/context_executor.py: added pass_through_context_event_handler(). For prepare it deep-copies and returns the structured candidate messages and provenance unchanged; for validation it returns accept. The executor continues to attach the immutable correlation tuple and submit replies on its existing worker thread.
- vramd/worker/process.py: selects the handler only when context_management_mode == "pass_through"; an explicit context_event_handler=None still overrides configuration, and fail_closed leaves the handler absent. Missing-handler behavior in ContextEventExecutor remains fail-closed.
- vramd/core/config.py: added the validated context_management_mode setting with fail_closed and pass_through choices, mapped into the advanced Settings inventory as a restart-required Context Management setting.
- config/default.toml: explicitly selects pass_through to preserve current managed inference behavior while this slice has no active policy. The Pydantic/programmatic default remains fail_closed; the executor itself has no implicit pass-through default.
- Tests cover structured/multimodal/Tool candidate preservation, acceptance, Worker mode selection, persistent advanced-setting configuration, executor fail-closed behavior, reply transport failure, and cancellation handling.
- Code review found no blocking implementation issue. It identified a missing direct regression test for native cancellation while replying to a Context operation; added test_context_event_executor.py::test_cancelled_native_context_operation_does_not_trigger_transport_failure.
- Corrected the TOML fixture in test_context_management_mode_is_loaded_persisted_and_exposed_as_advanced_setting to write actual newline characters rather than literal backslash-n sequences.
- Application commits include: 06db69863f5bbfad266f65695d0ccbf23cef1dd9, 5f03bc7571e16e6bc5beaafd1dbaf89ebb5157c8, e27bc278e933579bd48b389ed2dd51c0e80e1f0c, f3ec45442806623ae2f267831c96e2be2771f042, 86bae0521c9cebfd4d8db35068528504c39564c7, d3f8394f34b2a79723c43094f3309cbef2df3da6, 65549ff4c87cd91311c7aa8ccd72fba021053ce9, 87b51787c369c28dba99441619697ae14de1b4c3, 29ac774c3bbd56513b90091207bd48cffdd1c0e4, a326cbb31a655aeabcbd232f8ce196e4bb8980fc, 61d03614ca75bafc05038fda43f849df54e0f54a, abb3a157676f32bdaf8c1b3bd086058bc7f09382.

Native repository: no Group E changes. The native stage gate and IPC transport are reused as implemented in Groups C and D.

**Focused user-run verification (2026-12-22):**

```bash
.venv/bin/python -m pytest -q \\
  tests/test_context_event_executor.py \\
  tests/test_worker_turn_dispatch.py \\
  tests/test_config_persistence.py
```

Result: **29 passed in 0.23s**. This includes the added cancellation regression test. The TOML fixture correction resolved the sole failure from the previous 28-pass run.

Group E implementation and focused verification are complete. The user reviewed and explicitly accepted Group E on 2026-12-22. Group E is closed and Group F may proceed. No tests or builds were run by the assistant.

### Group F implementation checkpoint (native changes committed; user verification pending)

Native repository `napolonia/llama.cpp`, branch `bettervramd-vmm`:

- `tools/server/server-http.h`: `server_http_req::context_stage_control` now carries a shared decision result so the dispatcher can inspect the validation outcome before interpreting the route response.
- `tools/server/server-context.cpp`: `handle_completions_impl()` returns no route response for `revise` and `fail`, before `rd.post_tasks()`. Only `accept` reaches task submission. The route remains the same `post_chat_completions()` path for every revision.
- `tools/server/server-ipc.cpp`:
  - The candidate revision is mutable within one stage. The initial `context_prepare` remains once per stage at revision zero.
  - The validation callback stores the full correlated decision in the request-scoped control result.
  - The dispatcher consumes `revise` before checking for a null route response or HTTP status, validates the replacement candidate, increments the revision once, updates structured `generation.messages`, and calls `routes.post_chat_completions()` again. This re-enters `oaicompat_chat_params_parse()`, template rendering, media extraction/processing, tokenization and task construction. The rejected processed task is not reused.
  - `fail` becomes the typed logical-turn error. `accept` requires the normal route response.
  - Revision validation permits older canonical history to be omitted while requiring retained provenance to remain an ordered subsequence. Request instructions, the current user message (including multimodal parts), and all active-turn additions must remain unchanged and in order. Active-turn `message_index` is allowed to shift when older history is removed.
  - Candidate revision is bounded to the protocol's non-negative integer range. Previously consumed revision operations remain recorded until logical-turn cleanup, so stale/duplicate replies are rejected by the existing correlation map.
- `tests/test-server-ipc.cpp`:
  - Added a route-reentry test proving the same stage/sequence is retained, revision advances from zero to one, preparation is not repeated, old revision replies are rejected, and a historical message can be omitted while request instructions and multimodal current-user content remain unchanged.
  - Extended the Tool-continuation test to revise and rebuild the Tool-resumed stage while retaining the ordered assistant Tool-call/result additions and pinned source snapshot.
  - Added typed Context failure cleanup and rejection of a revision that alters current-user content.
- Native commits:
  - `e2587f675f21c712a2f20238fd921520f6547688` request-scoped decision result.
  - `6fdc6d3aa3c8eeeac944110bc5c0d814a6b84730` route returns revise/fail before task submission.
  - `6832de23bf84e2ce9e80eccf020e5c2448420cd5` dispatcher full-route revision loop.
  - `2d54deef1041d04b29ad3b0ff213d3e3644fedf9` candidate revision scope.
  - `858622db0c7aa4e11515bc34dd8f642613083c21` protected content and provenance ordering.
  - `8dbefc65aca9f37d9f5a0fdbcc8d795f77413861`, `d10a35c75b059dcd245608b700fd426710addd7c`, `b5a1c7d8e610c9558df1e7b79e0c82cee46f8879`, `c06473dec773882e77c6053988d921880bd442a0`, `e7196cabe5ed714ab4c7036ce8882688a95a0576`: focused native regression coverage and explicit route-stub return types.
  - `959892dad4d2d551b5882fc71fee85bcf197e5bf`: keep the request object alive through response streaming because response generators retain its address until `on_complete()`.

**Focused user-run verification requested:**

```bash
cmake --build build-cuda --target test-server-ipc -j2 &&
ctest --test-dir build-cuda -R '^test-server-ipc$' --output-on-failure
```

No native build or test has been run by the assistant. Group F implementation is committed but remains under review and user verification. Group G coverage review and Group H final review remain open.
 --output-on-failure
```

The newly added Group G native assertions/cancellation/shutdown tests have not yet been run by the user. After that result, review the remaining real-route task-submission coverage gap and decide whether source-level review is sufficient or a separately scoped test seam is warranted. Group H remains gated on Group G completion.
 --output-on-failure
```

Result: build succeeded; **1/1 test passed**.

Group F focused verification is complete. Group F implementation review remains open; do not begin Group G until that review is completed. Do not update `docs/worker-ipc.md` until implementation review and verification are complete.

## 10. Separate test-suite reconciliation checkpoint (2026-12-21)

This work is separate from P8.4.3 implementation. P8.4.3 remains planned and no native Context stage/gate source changes have been made.

### Baseline reported by user

User ran `.venv/bin/python -m pytest -q` on 2026-12-21:

- 2,537 passed
- 46 failed
- 249.57 seconds

Failures were grouped into:
- 25 conversation API failures (mostly HTTP 400, plus two generation-metadata expectation mismatches)
- 1 streaming retry HTTP 500
- 2 Manager thinking-capability lifecycle failures
- 9 plugin approval/invocation failures
- 3 plugin continuation/tool delivery usage or fixture failures
- 1 Web Search package version expectation
- 1 Manager retry call expectation
- 4 Worker stop lifecycle fixture failures

### Diagnoses and changes made; user verification pending

| Failure cluster | Diagnosis | Changes |
|---|---|---|
| Conversation turn submissions returning 400 | API persisted `reasoning_budget_tokens=None`; DB correctly rejects a null optional integer. The same shared path affected text, image, Library, and retry/idempotency cases. | Omit the optional generation option when unset. Commit `b65e632e`. |
| Two assistant metadata equality failures | API emitted `reasoning_tokens: null` when no measurement existed; optional metadata should remain absent. | Include the metadata key only when a valid count exists. Commit `b65e632e`. |
| Manager unsupported-thinking tests | Manager checked reasoning-channel availability but not per-request thinking-toggle capability. A template can expose a reasoning channel without supporting the toggle. | Require both `supports_reasoning_channel` and `supports_thinking_toggle` for explicit per-request thinking mode, for cached and freshly discovered capabilities. Commit `dc6c58cf`. |
| Plugin approval/invocation tests | Unit fixtures constructed `BetterVRAMdAPI` via `object.__new__` but omitted installed-manifest resolution state. The production API resolves declared actions through the installed registry. | Inject an explicit in-memory manifest resolver in these focused event/approval fixtures. Commits `9bc2c5d0`, `a93202a1`. |
| Tool-loop and resumed-continuation usage expectations | Usage totals now include the optional `reasoning_tokens` field, represented as `None` when unavailable. The older expected dictionaries listed only prompt/completion counts. | Update expected usage shape without weakening value assertions. Commits `5341e45b`, `6b5f1bd2`. |
| Tool retry delivery fixture | The retry request fixture predates the `native_model_turn` field now forwarded by Manager retry. | Add `native_model_turn=False` to the fixture. Commit `32753919`. |
| Manager retry call expectation | Manager retry now forwards the native logical-turn ownership flag. | Assert `native_model_turn=False` for the legacy request fixture. Commit `bface1276`. |
| Worker stop lifecycle fixtures | These tests construct `WorkerProcess` with `__new__` and bypass `__init__`, so the new Context executor field was absent. Normal Worker construction initializes it. | Initialize the field in the test fixture. Commit `38d6545a`. |
| Web Search package version | The workspace manifest is now version `0.2.5`; the test still asserted the older `0.2.1`. | Align the assertion with the current package manifest. Commit `cfe38aa1`. |
| Streaming retry HTTP 500 | The test's synthetic historical request omitted `reasoning_budget_tokens`, which the current retry path reads from the request snapshot. | Add the optional field to the synthetic request fixture. Commit `40061748`. |

### Focused verification requested from user

The assistant has not run any tests. After the above changes, user should run:

```bash
.venv/bin/python -m pytest -q \
  tests/test_conversation_api.py \
  tests/test_manager_module_lifecycle.py \
  tests/test_plugin_approval_resolution.py \
  tests/test_plugin_invocation_events.py \
  tests/test_plugin_chat_continuations.py \
  tests/test_plugin_chat_tool_delivery.py \
  tests/test_plugin_chat_tool_loop.py \
  tests/test_plugin_package_builder.py \
  tests/test_request_phases.py \
  tests/test_sleep_wake_lifecycle.py
```

Record the exact result here before proceeding. If any failures remain, inspect the new traceback/assertion against current source; do not assume the initial diagnosis was complete. Only after these focused results are reviewed should the user decide whether to rerun the full suite.

### Current checkpoint

- Production fixes committed: `b65e632e`, `dc6c58cf`, `a427e887` (unknown cached thinking capability now refreshes before rejection).
- Test-fixture/expectation updates committed: `9bc2c5d0`, `a93202a1`, `32753919`, `5341e45b`, `6b5f1bd2`, `bface1276`, `38d6545a`, `cfe38aa1`, `40061748`.
- Focused verification: pending user run.
- P8.4.3 implementation: not started.
- Next action: user runs the focused command above and reports the result; then reconcile any remaining failures individually.


### User caution and behavior-preservation review (2026-12-21)

User explicitly warned that this failure batch may overlap recent, not-yet-retested fixes to:
- Edit-message / edit-and-resubmit generation-option persistence.
- Chat Thinking checkbox ON/OFF behavior.

Do not treat these as unrelated stale tests, and do not request the focused batch or full suite until the following review is complete.

#### Edit-message behavior to preserve

- Database generation-options serializer intentionally accepts and validates `reasoning_budget_tokens` as a non-negative integer; it must not be weakened to accept arbitrary null/invalid values.
- Commits `0f79280` and `740b437` added/persisted this field. User previously ran the focused persistence checks successfully (2 passed).
- WebUI edit and branch-resubmit paths construct generation options containing `reasoning_budget_tokens`; they include the explicit `thinking` boolean when the selected model advertises reasoning support.
- Edit/resubmit must preserve selected model and generation settings; an explicit `thinking: false` is meaningful and must not be dropped.
- The new conversation-turn route currently builds the persistence dictionary with `reasoning_budget_tokens` even when the API default is `None`. Commit `b65e632e` changed this route to omit the key when unset. This is a proposed consistency fix at the route boundary, not a change to the strict database serializer or edit endpoint. It remains unverified and must be reviewed against the current intended API contract before being treated as final.

#### Thinking ON/OFF behavior to preserve

- Native Worker model-turn generation must forward explicit `true` and `false` as `generation.chat_template_kwargs.enable_thinking`; do not add `reasoning_effort` or replace this with a top-level `thinking` field.
- The llama.cpp chat-completion backend uses the same `chat_template_kwargs.enable_thinking` mapping.
- When OFF, hidden reasoning text must not be exposed in the assistant result/events, but reasoning token counts remain available for accounting.
- Relevant existing regression coverage is in `tests/test_manager_parallel_inference.py` and `tests/test_llama_cpp_chat.py`; prior commits include `0c02a3a` and `09ab523`, and the established template-only switch tests were updated in `990f570f5968a172db567ce63b4af9f262ce7326`.
- Manager capability validation added in this reconciliation checks both `supports_reasoning_channel` and `supports_thinking_toggle`. The two failing Manager lifecycle tests explicitly expect unsupported toggles to be rejected before generation (and to sleep a newly awakened healthy Worker). These are intentional behavior tests, not stale lifecycle expectations.
- **Review finding:** current WebUI `updateThinkingControl()` enables the checkbox based on `supports_reasoning_channel` alone, while Manager now also requires `supports_thinking_toggle`. Edit/branch generation-option construction and ordinary chat submission also key off reasoning-channel support. This capability-gate mismatch must be resolved deliberately so the UI never offers a toggle that the Manager will reject, while preserving explicit OFF as `false` for supported models.

#### Hold point

- Do not ask the user to run the previously proposed combined focused command yet.
- Do not label the two Manager failures stale.
- Review the UI capability predicate and all three submission paths (ordinary Chat, in-place edit, branch edit/regenerate) together with the native true/false forwarding tests.
- Review the edit generation-options serializer and the new-turn persistence route together; keep strict DB validation.
- Revisit the plugin test fixture changes separately. In particular, the injected manifest resolver in the two plugin fixture commits is a test seam and must not mask installed-registry behavior that those tests intend to cover.
- After these reviews, update this checkpoint with the final code/test changes and only then request a targeted user-run batch.

### Behavior-preservation review completed (2026-12-21)

The hold point above is now cleared for a **targeted user-run verification only**. No tests, builds, model loads, or inference runs were performed by the assistant.

#### Thinking capability contract and UI alignment

- Reviewed the native llama.cpp capability implementation in `common/chat.cpp`:
  - `supports_reasoning_channel` is determined by whether the template accepts `enable_thinking=true`.
  - `supports_thinking_toggle` is true only when reasoning-channel support exists **and** rendering with `enable_thinking=true` differs from rendering with `false`.
  - Therefore the Manager's requirement for both flags is intentional and correctly reflects the native capability contract.
- Python `LlamaCppBackend.get_chat_capabilities()` reads and validates both flags as strict booleans. It does not conflate channel support with actual toggle support.
- Added `supportsPerRequestThinking()` in the WebUI and applied it consistently to:
  - Thinking checkbox visibility/enabled state.
  - Ordinary Chat submission.
  - In-place edit-and-resubmit.
  - Branch edit/resubmit.
- The checkbox is hidden when per-request switching is unsupported. For supported templates, the selected per-model preference is still sent as an explicit boolean, including `false`.
- Regenerate already submits the checkbox value only when the control is enabled, so explicit OFF remains `false` and unsupported models omit the field.
- Added static WebUI regression coverage for the capability predicate and all submission paths.
- Native Worker and llama.cpp backend forwarding were inspected and left unchanged:
  - Explicit true/false still maps to `chat_template_kwargs.enable_thinking`.
  - No `reasoning_effort` substitution or top-level `thinking` replacement was introduced.
  - Existing Manager result finalization continues to suppress hidden reasoning text when OFF while retaining reasoning-token accounting.
- Manager's two lifecycle tests are intentional:
  - A cached explicit false capability rejects before model preparation.
  - Unknown cached capabilities are refreshed after preparation; a newly discovered unsupported toggle rejects generation and sleeps the healthy Worker.
  - The temporary earlier behavior that rejected unknown cached capabilities was reverted by `a427e887`; the final implementation is correct.

Commits:
- `170841fa`: align WebUI Thinking controls and payload gates with the native toggle capability.
- `524214f2`, `d5e23e9c`, `001ecc00`: add and refine static regression coverage for ordinary Chat, edit, branch, regenerate, and explicit OFF behavior.

#### Edit-message and generation-option persistence

- Rechecked the strict `ConversationDatabase._serialize_generation_options()` contract. It still accepts `reasoning_budget_tokens` only as a non-negative integer and rejects null, booleans, and invalid values. No serializer relaxation was made.
- The edit endpoint continues to persist the generation-options object supplied by the WebUI. The current edit and branch builders supply only supported fields, include the numeric reasoning budget, and include the Thinking boolean only when the selected template supports the toggle.
- Reviewed `b65e632e`: the ordinary `/v1/conversations/{id}/turns` route now omits `reasoning_budget_tokens` from the persisted options when its value is `None`. This is correct optional-field handling at the API boundary, not a weakening of database validation and not a change to edit persistence.
- The same commit omits `reasoning_tokens` from assistant generation metadata when no measurement is available, matching the existing optional metadata contract.
- The synthetic streaming-retry request fixture now includes `reasoning_budget_tokens=None`, because the retry path reads that optional request attribute.

#### Plugin and fixture reconciliation

- The manifest-resolver injections in `9bc2c5d0` and `a93202a1` are appropriate test seams: those tests construct `BetterVRAMdAPI` with `object.__new__` and explicitly test durable event/approval behavior using an in-memory manifest. They do not claim to test installed-registry discovery. Their manifests have no config schema, so the path under test does not need `plugin_config_store`.
- The plugin-declared failure path previously persisted and returned the plugin's untrusted error message. It now preserves the bounded error code but uses a generic message in the returned Tool result and durable event. This addresses the existing safety regression without changing successful Tool execution.
  - Commit `26b2e2cb`.
- Other fixture/expectation changes were checked against current contracts:
  - `native_model_turn=False` on synthetic legacy retry requests.
  - `reasoning_tokens=None` in Tool-loop usage totals when the model supplies no measurement; the usage accumulator deliberately includes all three counters as nullable values.
  - `_context_event_executor=None` for manually constructed Worker fixtures that bypass `__init__`.
  - Web Search package version assertion updated to the actual manifest version `0.2.5`.
- No lifecycle boundary, Tool execution path, native Worker true/false behavior, or P8 Context implementation was changed as part of this review.

#### Targeted verification for the user

Please run these commands locally. The assistant has not executed them.

Python regression batch:

```bash
.venv/bin/python -m pytest -q \
  tests/test_conversation_api.py \
  tests/test_manager_module_lifecycle.py \
  tests/test_manager_parallel_inference.py \
  tests/test_llama_cpp_chat.py \
  tests/test_plugin_approval_resolution.py \
  tests/test_plugin_invocation_events.py \
  tests/test_plugin_chat_continuations.py \
  tests/test_plugin_chat_tool_delivery.py \
  tests/test_plugin_chat_tool_loop.py \
  tests/test_plugin_package_builder.py \
  tests/test_request_phases.py \
  tests/test_sleep_wake_lifecycle.py
```

WebUI regression:

```bash
node --test tests/test_webui_chat_interactions.js
```

Report both exact results before any full-suite rerun. If anything fails, reconcile that failure against the current source rather than reverting the recent edit/Thinking behavior or relabeling intentional Manager lifecycle tests as stale.

#### Current checkpoint

- Behavior-preservation review: complete.
- Targeted verification: pending user run.
- P8.4.3 native stage/gate implementation: not started.
- Next step after results: fix only confirmed remaining failures, then decide whether to rerun the full suite.

### Targeted verification checkpoint (user-run, 2026-12-21)

The user ran the requested Python regression batch and WebUI test. Results:

- Python batch: **347 passed, 6 failed** in 49.97s.
- WebUI: **70 passed, 0 failed**.

The six Python failures were traced to three distinct causes:

1. **Runtime exception detail persisted in a Tool event**
   - The previous sanitization change covered plugin-declared failure responses, but the failing test exercises a runtime exception after dispatch.
   - The runtime wrapper still persisted the exception text, leaking private runtime detail into the durable event.
   - Fixed by retaining the exception's bounded error code and storing the generic message "Tool action failed during execution." The original exception is still re-raised unchanged to preserve caller behavior.
   - Commit: 5ef48a71.

2. **Web Search package-builder test expected an obsolete download path**
   - The Web Search source manifest now contains a pinned SHA-256 for its service archive.
   - The builder downloads and computes a digest only when the source manifest omits one. The test's mocked urlopen was therefore never called, and its expectation of the mock payload digest was stale.
   - Updated the test to assert that the generated package preserves the source manifest's pinned digest. The separate test for computing a missing digest remains in place.
   - Commit: 770d671e.

3. **Three duplicate WorkerProcess test fixtures were not updated**
   - tests/test_sleep_wake_lifecycle.py contains four repeated worker fixture definitions. The earlier edit initialized _context_event_executor in only the first one.
   - Updated the remaining three fixtures to initialize it to None, matching the already-updated first fixture and the manually constructed Worker shell.
   - Commit: 833c5b9b.

No tests, builds, model loads, or inference runs were performed by the assistant. The user should now rerun only the three affected files:

```bash
.venv/bin/python -m pytest -q \\
  tests/test_plugin_invocation_events.py \\
  tests/test_plugin_package_builder.py \\
  tests/test_sleep_wake_lifecycle.py
```

If these pass, the prior 347 passing tests and the 70 WebUI tests remain valid for the exact code revision already tested, but the Python batch should still be rerun once as a whole after this small reconciliation to establish a clean combined result.

P8.4.3 native stage/gate implementation remains unstarted.

### Full-suite regression reconciliation (2026-12-21)

User ran `.venv/bin/python -m pytest -q`:
- 2,582 passed.
- 1 failed: `tests/test_dashboard_feedback.py::test_chat_composer_keeps_model_and_thinking_controls_in_toolbar_and_supports_enter_send`.

This is a stale static assertion, not a WebUI regression. The test required the old unconditional `wrap.hidden = false;` behavior. The current capability-aware implementation correctly uses `wrap.hidden = !supported;`, hiding the per-request Thinking control when the selected model's template does not support switching. The dedicated WebUI regression test already verifies this contract and passed all 70 tests.

Updated the stale assertion to require `wrap.hidden = !supported;`.

Commit: `74aef094`.

Verification pending: user should rerun the single dashboard test, then the full suite. No tests were run by the assistant. P8.4.3 native stage/gate implementation remains not started.


### Final regression and browser verification checkpoint (user-run, 2026-12-21)

The user reran the complete JavaScript and Python suites after the dashboard assertion correction and confirmed both relevant features in the browser.

Automated results:

- `node --test tests/*.js`: **155 passed, 0 failed**.
- `.venv/bin/python -m pytest -q`: **2,583 passed, 0 failed** in 262.76 seconds.
- Combined automated result: **2,738 passed, 0 failed**.

Manual browser verification:

- The user tested the WebUI in-browser and confirmed that both recently reviewed features continue to work correctly:
  - Per-request Thinking control behavior.
  - Edit-message / edit-and-resubmit behavior.

This completes the test-suite reconciliation and behavior-preservation verification checkpoint. The full automated suite is green, and the user has confirmed the relevant behavior in the actual browser.

**P8.4.3 status:** The prerequisite regression gate is cleared. P8.4.3 native stage/gate implementation is now **ready to start**. No P8.4.3 implementation is recorded as completed by this checkpoint; the next work remains Task Group A, reconfirming the exact current native and Worker source paths before any implementation changes. --output-on-failure`
  Result: build completed and **1/1 test passed**.
</verified>

**Checkpoint C:** Application provenance construction, detached Scheduler/Manager propagation, native persistent-request validation, and initial/Tool-continuation `context_prepare` behavior are implemented and have passed the focused user-run verification above. Group C is closed. Proceed to Group D only; do not begin Group E until Group D has been implemented and reviewed.

### D. Emit native validation events at the task-submission boundary

- [ ] Locate the authoritative post-template, post-text/MTMD processing point immediately before `rd.post_tasks()`.
- [ ] Build `context_validate` from native measurements, not estimates from Python.
- [ ] Include at minimum processed server token-list count, effective slot context capacity, output-token limit/reserve, modality/MTMD path, and available media/model-position accounting as distinct metrics.
- [ ] Register and wait for the matching `context_decision` through the existing native Context pending-operation mechanism.
- [ ] On `accept`, submit the already processed task exactly once.
- [ ] On `fail`, return a typed logical-turn failure without submitting a task.
- [ ] On `revise`, do not submit the rejected task; advance candidate revision exactly once and pass the replacement candidate to the full route-rebuild path.
- [ ] Ensure every initial and Tool-resumed stage reaches this same validation boundary.
- [ ] Ensure ordinary HTTP routes do not acquire this gate.

**Checkpoint D:** Every managed stage is validated after authoritative processing and before task submission; rejected candidates cannot reach the scheduler.

### E. Integrate the Worker-owned Context handler

- [ ] Inject the reviewed temporary pass-through handler into the existing Worker-owned Context executor without moving work onto the IPC reader.
- [ ] For `context_prepare`, return the candidate unchanged with its provenance and correlation intact.
- [ ] For `context_validate`, return `accept` with the full correlation tuple.
- [ ] Preserve typed failure behavior if the handler raises, is unavailable, or cannot submit its reply.
- [ ] Ensure a reply is claimed/sent at most once, including races with cancellation and Worker shutdown.
- [ ] Ensure no arbitrary timeout, blocking queue operation, or new polling loop is introduced.
- [ ] Do not add DB persistence, tokenization, compaction, summary inference, or Context policy.

**Checkpoint E:** The new native gate has a minimal Worker-owned responder that preserves current candidate content and allows existing inference behavior to continue unchanged.

### F. Implement full-route revision and Tool-stage lifecycle

- [ ] Rebuild revised candidates through the complete route parse/template/media/tokenization path; never mutate or reuse the rejected processed task.
- [ ] Advance candidate revision monotonically and reject stale/duplicate replies from earlier revisions.
- [ ] Ensure a revised candidate remains in the same stage and a Tool-result continuation starts a new stage sequence.
- [ ] Ensure Tool-result continuation reuses the pinned canonical source snapshot and adds active-turn Tool messages in their original order.
- [ ] Preserve current user content, instructions, multimodal parts, and complete active-turn Tool exchanges through the no-op handler.
- [ ] Ensure final completion, route error, typed Context failure, cancellation, peer disconnect and Worker teardown release stage and logical-turn state.
- [ ] Confirm no Context event leaks to public turn events, API SSE or Toolbox execution.

**Checkpoint F:** Stage progression, revision, Tool continuation and all terminal cleanup paths preserve the established logical-turn and source-identity contracts.

### G. Focused regression coverage

- [ ] Native test: initial managed stage emits `context_prepare` with the exact correlation and pinned source identity.
- [ ] Native test: initial stage emits `context_validate` after processing and before task submission.
- [ ] Native test: no task is submitted before an `accept` decision.
- [ ] Native test: `fail` terminates without task submission.
- [ ] Native test: `revise` rebuilds the complete route, advances revision once, and does not reuse processed task/media state.
- [ ] Native test: stale, duplicate, wrong-stage, wrong-sequence, wrong-revision and wrong-gate replies are rejected.
- [ ] Native test: Tool-result continuation gets a new stage sequence and retains the same canonical source snapshot while active-turn messages evolve.
- [ ] Native test: cancellation, peer disconnect and teardown release Context waits and pinned state.
- [ ] Python test: pass-through handler preserves messages/provenance and returns correlated `accept`.
- [ ] Python test: executor remains off the IPC reader and public `on_turn_event` behavior is unchanged.
- [ ] Python test: handler failure and shutdown/cancellation races cannot double-reply or strand a native wait.
- [ ] Regression test: legacy non-persistent `model_turn` and ordinary HTTP routes retain their existing behavior.
- [ ] Regression test: public model-visible payload and Tool-call/result behavior are unchanged under the pass-through handler.
- [ ] Review tests against every task and acceptance criterion above.

**Checkpoint G:** Native stage/gate and Worker responder behavior are covered by focused tests. Test/build execution remains under the user's control.

### H. Final review and completion

- [ ] Review the complete source diff against P8.3.1-P8.3.3, P8.4.1, P8.4.2 and this task list.
- [ ] Verify every initial and Tool-resumed managed stage passes through prepare and validate exactly once per candidate revision.
- [ ] Verify `revise` never posts the rejected candidate and always rebuilds from structured messages.
- [ ] Verify legacy routes, ordinary HTTP routes, public turn events, Tool execution and lifecycle boundaries remain unchanged.
- [ ] Record exact files/functions, commits in both repositories, user-run focused commands/results and unresolved follow-ups.
- [ ] Update `docs/worker-ipc.md` only after behavior is implemented and verified; do not mark planned behavior implemented prematurely.
- [ ] Mark this slice complete only after user-run focused native and Python verification passes.

**Checkpoint H:** P8.4.3 is complete and its cross-session handoff records the next separately bounded Context Management policy slice.

## 4. Explicit non-goals

Do not implement any of the following in P8.4.3:

- [ ] Token counting policy, usable-budget/headroom calculations or context budgeting decisions.
- [ ] History compaction, truncation, summarization or summary reuse.
- [ ] Context database schema, persistence adapter or summary storage.
- [ ] Same-Worker summary inference or Tool-free summary request routing.
- [ ] Tool-result summarization or changes to Toolbox/Tool execution.
- [ ] Canonical conversation-history mutation or new conversation/message identity.
- [ ] New public HTTP/SSE events or changes to the public turn-event contract.
- [ ] Changes to Scheduler/Manager ownership, Worker selection, queueing or automatic sleep/wake.
- [ ] Changes to model loading, calibration, admission or GPU/resource policy.
- [ ] General IPC refactoring or unrelated test-suite cleanup.

These belong to later bounded slices or separate maintenance work.

## 5. Acceptance criteria

P8.4.3 is complete only when:

1. Every managed initial and Tool-resumed native inference stage emits a correlated `context_prepare` before route invocation.
2. Every managed candidate emits a correlated `context_validate` after authoritative template/media processing and before `rd.post_tasks()`.
3. Native waits use the existing Context pending-operation transport and preserve cancellation identity; no arbitrary timeout is introduced.
4. The Worker-owned executor responds through the reviewed no-policy compatibility handler without blocking the IPC reader.
5. `accept`, `revise`, and `fail` follow the P8.3.3 typed control contract.
6. A revised candidate is fully reprocessed and the rejected candidate is never submitted.
7. Tool continuations retain the pinned P8.4.2 source snapshot while active-turn messages evolve separately.
8. Context events remain private and do not alter public turn events, API SSE, Tool execution or ordinary HTTP routes.
9. Legacy/non-managed paths preserve their existing behavior.
10. Focused native and Python regression tests pass under user-run verification.
11. No Context budgeting policy, compaction, summaries or canonical history mutation is activated.

## 6. Separate follow-up: test-suite reconciliation

Test-suite reconciliation is intentionally separate from P8.4.3 implementation and must not be hidden inside this slice.

After this document is created, reconcile the user's currently failing tests as a distinct bounded task:

1. Start from the exact current user-reported test output and current branch HEAD; do not assume historical failures are still present.
2. Classify each failure as:
   - stale test expectation after an intentional architecture/UI/API change;
   - test not updated after a valid application-side fix;
   - genuine application regression;
   - fixture/mock drift or test isolation problem;
   - environment/build/setup failure.
3. Trace each failure to the current implementation and the relevant architecture/task decision before editing.
4. Fix production behavior when the application is wrong; update tests only when the expected behavior has legitimately changed.
5. Preserve regression coverage. Do not delete, broadly skip, weaken assertions, or change expected behavior merely to obtain a green suite.
6. Keep repairs grouped and targeted; record the exact test, diagnosis, changed files, commit and user-run result for each group.
7. Run tests only when the user runs them and reports results.

This reconciliation is the immediate next work item after the slice document is committed. It is not authorization to begin P8.4.3 implementation.

## 7. Implementation discipline

- Keep changes narrow and grouped by the task list above.
- Do not refactor unrelated native route, IPC, Worker, Scheduler, Manager or API behavior.
- Do not assume a current code path is correct without tracing it against the current branch.
- Use GitHub repository tools to inspect and edit source/document files. Do not use Desktop Commander or remote desktop access.
- Do not run local commands, tests, builds, model loads, inference, benchmarks, GPU queries or hardware checks. The user performs all execution and reports the results.
- Tests may be authored or updated as part of implementation. Record exact commands for the user to run; never claim an unrun test passed.
- Keep commits scoped to the task group and repository. Record each commit SHA and purpose.
- After each task group, report changed files/functions, completed checklist items, unresolved decisions and the next bounded task group.
- Update this document as decisions are made; do not silently expand the slice.
- If source inspection reveals a dependency outside this boundary, record it as a follow-up instead of implementing it here.

## 8. Cross-session handoff and collaboration

This slice may span multiple ChatGPT sessions. This section and the task groups above are the durable handoff; update them as implementation progresses so a new session can continue without relying on chat history.

### Repository and implementation workflow

- Application repository: `napolonia/betterVRAMd`, branch `vmm-sleep-wake`.
- Native repository: `napolonia/llama.cpp`, branch `bettervramd-vmm`.
- Use GitHub repository tools for source inspection, edits and commits. Do **not** use Desktop Commander or remote desktop access.
- Do not run local commands, tests, builds, model loads, inference, benchmarks, GPU queries or hardware checks. The user will perform all execution.
- The user prefers bounded implementation slices and targeted checkpoints. Do not expand a task group into unrelated cleanup.
- Preserve the architecture boundaries: canonical history belongs to `ConversationDatabase`; Scheduler owns automatic sleep/wake; Worker owns the backend, Tool wait and Context executor; Toolbox executes Tools separately; native llama.cpp owns prompt processing/tokenization and hard prompt limits.
- Do not connect Context policy, persistence, compaction or summaries in P8.4.3.

### Required handoff update at each session boundary

Before ending a session, update this document with:

1. The last completed task group/checkpoint and any partially completed items.
2. Exact files/functions changed and relevant commit SHAs in each repository.
3. Decisions confirmed, unresolved questions and discovered follow-up dependencies.
4. Focused test/build commands for the user to run, plus results only after the user reports them. Never imply unrun tests passed.
5. The single next task group and its first concrete inspection or implementation action.
6. The separate test-suite reconciliation status, without mixing its changes into P8.4.3.

A new ChatGPT session must:

1. Read this slice document first.
2. Inspect the current GitHub branch heads and source state; do not trust recorded SHAs as proof that no later changes exist.
3. Re-read the relevant P8.3.1-P8.3.3 decisions, P8.4.1 and P8.4.2 records, Context Architecture Sections 20-21, and `docs/worker-ipc.md`.
4. Resume from the last recorded checkpoint without restarting completed groups.
5. Use GitHub tools only for implementation and leave all test/build execution to the user.

## 9. Initial handoff

**Completed before implementation:** P8.4.1 transport and P8.4.2 source handoff are recorded as complete. The user most recently reported the native command:

```bash
cmake --build build-cuda --target test-server-ipc -j2 &&
ctest --test-dir build-cuda -R '^test-server-ipc$' --output-on-failure
```

Result: native target compiled/linked; CTest `test-server-ipc` passed 1/1 (3.15 seconds test time, 3.17 seconds total). This is focused native IPC verification, not a full native suite or inference validation.

**P8.4.3 implementation status:** Not started. No P8.4.3 source files changed.

**Immediate next action:** Reconcile the user's current test failures as a separate task, using fresh failure output and current source. No current P8.4.3 implementation should begin until that reconciliation step is complete or the user explicitly reprioritizes it.

**Known unresolved decision before P8.4.3 implementation:** Confirm the temporary no-policy pass-through handler contract in Task Group B. Proposed behavior is unchanged candidate/provenance on prepare and `accept` on validate. The P8.4.1 executor currently fails explicitly when no handler is configured; do not assume that should remain the runtime behavior once the route gate is connected.


## 10. Separate test-suite reconciliation checkpoint (2026-12-21)

This work is separate from P8.4.3 implementation. P8.4.3 remains planned and no native Context stage/gate source changes have been made.

### Baseline reported by user

User ran `.venv/bin/python -m pytest -q` on 2026-12-21:

- 2,537 passed
- 46 failed
- 249.57 seconds

Failures were grouped into:
- 25 conversation API failures (mostly HTTP 400, plus two generation-metadata expectation mismatches)
- 1 streaming retry HTTP 500
- 2 Manager thinking-capability lifecycle failures
- 9 plugin approval/invocation failures
- 3 plugin continuation/tool delivery usage or fixture failures
- 1 Web Search package version expectation
- 1 Manager retry call expectation
- 4 Worker stop lifecycle fixture failures

### Diagnoses and changes made; user verification pending

| Failure cluster | Diagnosis | Changes |
|---|---|---|
| Conversation turn submissions returning 400 | API persisted `reasoning_budget_tokens=None`; DB correctly rejects a null optional integer. The same shared path affected text, image, Library, and retry/idempotency cases. | Omit the optional generation option when unset. Commit `b65e632e`. |
| Two assistant metadata equality failures | API emitted `reasoning_tokens: null` when no measurement existed; optional metadata should remain absent. | Include the metadata key only when a valid count exists. Commit `b65e632e`. |
| Manager unsupported-thinking tests | Manager checked reasoning-channel availability but not per-request thinking-toggle capability. A template can expose a reasoning channel without supporting the toggle. | Require both `supports_reasoning_channel` and `supports_thinking_toggle` for explicit per-request thinking mode, for cached and freshly discovered capabilities. Commit `dc6c58cf`. |
| Plugin approval/invocation tests | Unit fixtures constructed `BetterVRAMdAPI` via `object.__new__` but omitted installed-manifest resolution state. The production API resolves declared actions through the installed registry. | Inject an explicit in-memory manifest resolver in these focused event/approval fixtures. Commits `9bc2c5d0`, `a93202a1`. |
| Tool-loop and resumed-continuation usage expectations | Usage totals now include the optional `reasoning_tokens` field, represented as `None` when unavailable. The older expected dictionaries listed only prompt/completion counts. | Update expected usage shape without weakening value assertions. Commits `5341e45b`, `6b5f1bd2`. |
| Tool retry delivery fixture | The retry request fixture predates the `native_model_turn` field now forwarded by Manager retry. | Add `native_model_turn=False` to the fixture. Commit `32753919`. |
| Manager retry call expectation | Manager retry now forwards the native logical-turn ownership flag. | Assert `native_model_turn=False` for the legacy request fixture. Commit `bface1276`. |
| Worker stop lifecycle fixtures | These tests construct `WorkerProcess` with `__new__` and bypass `__init__`, so the new Context executor field was absent. Normal Worker construction initializes it. | Initialize the field in the test fixture. Commit `38d6545a`. |
| Web Search package version | The workspace manifest is now version `0.2.5`; the test still asserted the older `0.2.1`. | Align the assertion with the current package manifest. Commit `cfe38aa1`. |
| Streaming retry HTTP 500 | The test's synthetic historical request omitted `reasoning_budget_tokens`, which the current retry path reads from the request snapshot. | Add the optional field to the synthetic request fixture. Commit `40061748`. |

### Focused verification requested from user

The assistant has not run any tests. After the above changes, user should run:

```bash
.venv/bin/python -m pytest -q \
  tests/test_conversation_api.py \
  tests/test_manager_module_lifecycle.py \
  tests/test_plugin_approval_resolution.py \
  tests/test_plugin_invocation_events.py \
  tests/test_plugin_chat_continuations.py \
  tests/test_plugin_chat_tool_delivery.py \
  tests/test_plugin_chat_tool_loop.py \
  tests/test_plugin_package_builder.py \
  tests/test_request_phases.py \
  tests/test_sleep_wake_lifecycle.py
```

Record the exact result here before proceeding. If any failures remain, inspect the new traceback/assertion against current source; do not assume the initial diagnosis was complete. Only after these focused results are reviewed should the user decide whether to rerun the full suite.

### Current checkpoint

- Production fixes committed: `b65e632e`, `dc6c58cf`, `a427e887` (unknown cached thinking capability now refreshes before rejection).
- Test-fixture/expectation updates committed: `9bc2c5d0`, `a93202a1`, `32753919`, `5341e45b`, `6b5f1bd2`, `bface1276`, `38d6545a`, `cfe38aa1`, `40061748`.
- Focused verification: pending user run.
- P8.4.3 implementation: not started.
- Next action: user runs the focused command above and reports the result; then reconcile any remaining failures individually.


### User caution and behavior-preservation review (2026-12-21)

User explicitly warned that this failure batch may overlap recent, not-yet-retested fixes to:
- Edit-message / edit-and-resubmit generation-option persistence.
- Chat Thinking checkbox ON/OFF behavior.

Do not treat these as unrelated stale tests, and do not request the focused batch or full suite until the following review is complete.

#### Edit-message behavior to preserve

- Database generation-options serializer intentionally accepts and validates `reasoning_budget_tokens` as a non-negative integer; it must not be weakened to accept arbitrary null/invalid values.
- Commits `0f79280` and `740b437` added/persisted this field. User previously ran the focused persistence checks successfully (2 passed).
- WebUI edit and branch-resubmit paths construct generation options containing `reasoning_budget_tokens`; they include the explicit `thinking` boolean when the selected model advertises reasoning support.
- Edit/resubmit must preserve selected model and generation settings; an explicit `thinking: false` is meaningful and must not be dropped.
- The new conversation-turn route currently builds the persistence dictionary with `reasoning_budget_tokens` even when the API default is `None`. Commit `b65e632e` changed this route to omit the key when unset. This is a proposed consistency fix at the route boundary, not a change to the strict database serializer or edit endpoint. It remains unverified and must be reviewed against the current intended API contract before being treated as final.

#### Thinking ON/OFF behavior to preserve

- Native Worker model-turn generation must forward explicit `true` and `false` as `generation.chat_template_kwargs.enable_thinking`; do not add `reasoning_effort` or replace this with a top-level `thinking` field.
- The llama.cpp chat-completion backend uses the same `chat_template_kwargs.enable_thinking` mapping.
- When OFF, hidden reasoning text must not be exposed in the assistant result/events, but reasoning token counts remain available for accounting.
- Relevant existing regression coverage is in `tests/test_manager_parallel_inference.py` and `tests/test_llama_cpp_chat.py`; prior commits include `0c02a3a` and `09ab523`, and the established template-only switch tests were updated in `990f570f5968a172db567ce63b4af9f262ce7326`.
- Manager capability validation added in this reconciliation checks both `supports_reasoning_channel` and `supports_thinking_toggle`. The two failing Manager lifecycle tests explicitly expect unsupported toggles to be rejected before generation (and to sleep a newly awakened healthy Worker). These are intentional behavior tests, not stale lifecycle expectations.
- **Review finding:** current WebUI `updateThinkingControl()` enables the checkbox based on `supports_reasoning_channel` alone, while Manager now also requires `supports_thinking_toggle`. Edit/branch generation-option construction and ordinary chat submission also key off reasoning-channel support. This capability-gate mismatch must be resolved deliberately so the UI never offers a toggle that the Manager will reject, while preserving explicit OFF as `false` for supported models.

#### Hold point

- Do not ask the user to run the previously proposed combined focused command yet.
- Do not label the two Manager failures stale.
- Review the UI capability predicate and all three submission paths (ordinary Chat, in-place edit, branch edit/regenerate) together with the native true/false forwarding tests.
- Review the edit generation-options serializer and the new-turn persistence route together; keep strict DB validation.
- Revisit the plugin test fixture changes separately. In particular, the injected manifest resolver in the two plugin fixture commits is a test seam and must not mask installed-registry behavior that those tests intend to cover.
- After these reviews, update this checkpoint with the final code/test changes and only then request a targeted user-run batch.

### Behavior-preservation review completed (2026-12-21)

The hold point above is now cleared for a **targeted user-run verification only**. No tests, builds, model loads, or inference runs were performed by the assistant.

#### Thinking capability contract and UI alignment

- Reviewed the native llama.cpp capability implementation in `common/chat.cpp`:
  - `supports_reasoning_channel` is determined by whether the template accepts `enable_thinking=true`.
  - `supports_thinking_toggle` is true only when reasoning-channel support exists **and** rendering with `enable_thinking=true` differs from rendering with `false`.
  - Therefore the Manager's requirement for both flags is intentional and correctly reflects the native capability contract.
- Python `LlamaCppBackend.get_chat_capabilities()` reads and validates both flags as strict booleans. It does not conflate channel support with actual toggle support.
- Added `supportsPerRequestThinking()` in the WebUI and applied it consistently to:
  - Thinking checkbox visibility/enabled state.
  - Ordinary Chat submission.
  - In-place edit-and-resubmit.
  - Branch edit/resubmit.
- The checkbox is hidden when per-request switching is unsupported. For supported templates, the selected per-model preference is still sent as an explicit boolean, including `false`.
- Regenerate already submits the checkbox value only when the control is enabled, so explicit OFF remains `false` and unsupported models omit the field.
- Added static WebUI regression coverage for the capability predicate and all submission paths.
- Native Worker and llama.cpp backend forwarding were inspected and left unchanged:
  - Explicit true/false still maps to `chat_template_kwargs.enable_thinking`.
  - No `reasoning_effort` substitution or top-level `thinking` replacement was introduced.
  - Existing Manager result finalization continues to suppress hidden reasoning text when OFF while retaining reasoning-token accounting.
- Manager's two lifecycle tests are intentional:
  - A cached explicit false capability rejects before model preparation.
  - Unknown cached capabilities are refreshed after preparation; a newly discovered unsupported toggle rejects generation and sleeps the healthy Worker.
  - The temporary earlier behavior that rejected unknown cached capabilities was reverted by `a427e887`; the final implementation is correct.

Commits:
- `170841fa`: align WebUI Thinking controls and payload gates with the native toggle capability.
- `524214f2`, `d5e23e9c`, `001ecc00`: add and refine static regression coverage for ordinary Chat, edit, branch, regenerate, and explicit OFF behavior.

#### Edit-message and generation-option persistence

- Rechecked the strict `ConversationDatabase._serialize_generation_options()` contract. It still accepts `reasoning_budget_tokens` only as a non-negative integer and rejects null, booleans, and invalid values. No serializer relaxation was made.
- The edit endpoint continues to persist the generation-options object supplied by the WebUI. The current edit and branch builders supply only supported fields, include the numeric reasoning budget, and include the Thinking boolean only when the selected template supports the toggle.
- Reviewed `b65e632e`: the ordinary `/v1/conversations/{id}/turns` route now omits `reasoning_budget_tokens` from the persisted options when its value is `None`. This is correct optional-field handling at the API boundary, not a weakening of database validation and not a change to edit persistence.
- The same commit omits `reasoning_tokens` from assistant generation metadata when no measurement is available, matching the existing optional metadata contract.
- The synthetic streaming-retry request fixture now includes `reasoning_budget_tokens=None`, because the retry path reads that optional request attribute.

#### Plugin and fixture reconciliation

- The manifest-resolver injections in `9bc2c5d0` and `a93202a1` are appropriate test seams: those tests construct `BetterVRAMdAPI` with `object.__new__` and explicitly test durable event/approval behavior using an in-memory manifest. They do not claim to test installed-registry discovery. Their manifests have no config schema, so the path under test does not need `plugin_config_store`.
- The plugin-declared failure path previously persisted and returned the plugin's untrusted error message. It now preserves the bounded error code but uses a generic message in the returned Tool result and durable event. This addresses the existing safety regression without changing successful Tool execution.
  - Commit `26b2e2cb`.
- Other fixture/expectation changes were checked against current contracts:
  - `native_model_turn=False` on synthetic legacy retry requests.
  - `reasoning_tokens=None` in Tool-loop usage totals when the model supplies no measurement; the usage accumulator deliberately includes all three counters as nullable values.
  - `_context_event_executor=None` for manually constructed Worker fixtures that bypass `__init__`.
  - Web Search package version assertion updated to the actual manifest version `0.2.5`.
- No lifecycle boundary, Tool execution path, native Worker true/false behavior, or P8 Context implementation was changed as part of this review.

#### Targeted verification for the user

Please run these commands locally. The assistant has not executed them.

Python regression batch:

```bash
.venv/bin/python -m pytest -q \
  tests/test_conversation_api.py \
  tests/test_manager_module_lifecycle.py \
  tests/test_manager_parallel_inference.py \
  tests/test_llama_cpp_chat.py \
  tests/test_plugin_approval_resolution.py \
  tests/test_plugin_invocation_events.py \
  tests/test_plugin_chat_continuations.py \
  tests/test_plugin_chat_tool_delivery.py \
  tests/test_plugin_chat_tool_loop.py \
  tests/test_plugin_package_builder.py \
  tests/test_request_phases.py \
  tests/test_sleep_wake_lifecycle.py
```

WebUI regression:

```bash
node --test tests/test_webui_chat_interactions.js
```

Report both exact results before any full-suite rerun. If anything fails, reconcile that failure against the current source rather than reverting the recent edit/Thinking behavior or relabeling intentional Manager lifecycle tests as stale.

#### Current checkpoint

- Behavior-preservation review: complete.
- Targeted verification: pending user run.
- P8.4.3 native stage/gate implementation: not started.
- Next step after results: fix only confirmed remaining failures, then decide whether to rerun the full suite.

### Targeted verification checkpoint (user-run, 2026-12-21)

The user ran the requested Python regression batch and WebUI test. Results:

- Python batch: **347 passed, 6 failed** in 49.97s.
- WebUI: **70 passed, 0 failed**.

The six Python failures were traced to three distinct causes:

1. **Runtime exception detail persisted in a Tool event**
   - The previous sanitization change covered plugin-declared failure responses, but the failing test exercises a runtime exception after dispatch.
   - The runtime wrapper still persisted the exception text, leaking private runtime detail into the durable event.
   - Fixed by retaining the exception's bounded error code and storing the generic message "Tool action failed during execution." The original exception is still re-raised unchanged to preserve caller behavior.
   - Commit: 5ef48a71.

2. **Web Search package-builder test expected an obsolete download path**
   - The Web Search source manifest now contains a pinned SHA-256 for its service archive.
   - The builder downloads and computes a digest only when the source manifest omits one. The test's mocked urlopen was therefore never called, and its expectation of the mock payload digest was stale.
   - Updated the test to assert that the generated package preserves the source manifest's pinned digest. The separate test for computing a missing digest remains in place.
   - Commit: 770d671e.

3. **Three duplicate WorkerProcess test fixtures were not updated**
   - tests/test_sleep_wake_lifecycle.py contains four repeated worker fixture definitions. The earlier edit initialized _context_event_executor in only the first one.
   - Updated the remaining three fixtures to initialize it to None, matching the already-updated first fixture and the manually constructed Worker shell.
   - Commit: 833c5b9b.

No tests, builds, model loads, or inference runs were performed by the assistant. The user should now rerun only the three affected files:

```bash
.venv/bin/python -m pytest -q \\
  tests/test_plugin_invocation_events.py \\
  tests/test_plugin_package_builder.py \\
  tests/test_sleep_wake_lifecycle.py
```

If these pass, the prior 347 passing tests and the 70 WebUI tests remain valid for the exact code revision already tested, but the Python batch should still be rerun once as a whole after this small reconciliation to establish a clean combined result.

P8.4.3 native stage/gate implementation remains unstarted.

### Full-suite regression reconciliation (2026-12-21)

User ran `.venv/bin/python -m pytest -q`:
- 2,582 passed.
- 1 failed: `tests/test_dashboard_feedback.py::test_chat_composer_keeps_model_and_thinking_controls_in_toolbar_and_supports_enter_send`.

This is a stale static assertion, not a WebUI regression. The test required the old unconditional `wrap.hidden = false;` behavior. The current capability-aware implementation correctly uses `wrap.hidden = !supported;`, hiding the per-request Thinking control when the selected model's template does not support switching. The dedicated WebUI regression test already verifies this contract and passed all 70 tests.

Updated the stale assertion to require `wrap.hidden = !supported;`.

Commit: `74aef094`.

Verification pending: user should rerun the single dashboard test, then the full suite. No tests were run by the assistant. P8.4.3 native stage/gate implementation remains not started.


### Final regression and browser verification checkpoint (user-run, 2026-12-21)

The user reran the complete JavaScript and Python suites after the dashboard assertion correction and confirmed both relevant features in the browser.

Automated results:

- `node --test tests/*.js`: **155 passed, 0 failed**.
- `.venv/bin/python -m pytest -q`: **2,583 passed, 0 failed** in 262.76 seconds.
- Combined automated result: **2,738 passed, 0 failed**.

Manual browser verification:

- The user tested the WebUI in-browser and confirmed that both recently reviewed features continue to work correctly:
  - Per-request Thinking control behavior.
  - Edit-message / edit-and-resubmit behavior.

This completes the test-suite reconciliation and behavior-preservation verification checkpoint. The full automated suite is green, and the user has confirmed the relevant behavior in the actual browser.

**P8.4.3 status:** The prerequisite regression gate is cleared. P8.4.3 native stage/gate implementation is now **ready to start**. No P8.4.3 implementation is recorded as completed by this checkpoint; the next work remains Task Group A, reconfirming the exact current native and Worker source paths before any implementation changes. --output-on-failure
```

Application:
```bash
.venv/bin/python -m pytest -q tests/test_conversation_api.py -k 'queued_context_refresh'
.venv/bin/python -m pytest -q tests/test_scheduler_parallel.py -k 'opaque_context_source'
.venv/bin/python -m pytest -q tests/test_manager_parallel_inference.py -k 'dispatches_native_model_turn'
```

No tests or builds have been run by the assistant. The implementation and focused regression tests are committed; the user's execution and results are required before treating Checkpoint C as verified.

### D. Emit native validation events at the task-submission boundary

- [ ] Locate the authoritative post-template, post-text/MTMD processing point immediately before `rd.post_tasks()`.
- [ ] Build `context_validate` from native measurements, not estimates from Python.
- [ ] Include at minimum processed server token-list count, effective slot context capacity, output-token limit/reserve, modality/MTMD path, and available media/model-position accounting as distinct metrics.
- [ ] Register and wait for the matching `context_decision` through the existing native Context pending-operation mechanism.
- [ ] On `accept`, submit the already processed task exactly once.
- [ ] On `fail`, return a typed logical-turn failure without submitting a task.
- [ ] On `revise`, do not submit the rejected task; advance candidate revision exactly once and pass the replacement candidate to the full route-rebuild path.
- [ ] Ensure every initial and Tool-resumed stage reaches this same validation boundary.
- [ ] Ensure ordinary HTTP routes do not acquire this gate.

**Checkpoint D:** Every managed stage is validated after authoritative processing and before task submission; rejected candidates cannot reach the scheduler.

### E. Integrate the Worker-owned Context handler

- [ ] Inject the reviewed temporary pass-through handler into the existing Worker-owned Context executor without moving work onto the IPC reader.
- [ ] For `context_prepare`, return the candidate unchanged with its provenance and correlation intact.
- [ ] For `context_validate`, return `accept` with the full correlation tuple.
- [ ] Preserve typed failure behavior if the handler raises, is unavailable, or cannot submit its reply.
- [ ] Ensure a reply is claimed/sent at most once, including races with cancellation and Worker shutdown.
- [ ] Ensure no arbitrary timeout, blocking queue operation, or new polling loop is introduced.
- [ ] Do not add DB persistence, tokenization, compaction, summary inference, or Context policy.

**Checkpoint E:** The new native gate has a minimal Worker-owned responder that preserves current candidate content and allows existing inference behavior to continue unchanged.

### F. Implement full-route revision and Tool-stage lifecycle

- [ ] Rebuild revised candidates through the complete route parse/template/media/tokenization path; never mutate or reuse the rejected processed task.
- [ ] Advance candidate revision monotonically and reject stale/duplicate replies from earlier revisions.
- [ ] Ensure a revised candidate remains in the same stage and a Tool-result continuation starts a new stage sequence.
- [ ] Ensure Tool-result continuation reuses the pinned canonical source snapshot and adds active-turn Tool messages in their original order.
- [ ] Preserve current user content, instructions, multimodal parts, and complete active-turn Tool exchanges through the no-op handler.
- [ ] Ensure final completion, route error, typed Context failure, cancellation, peer disconnect and Worker teardown release stage and logical-turn state.
- [ ] Confirm no Context event leaks to public turn events, API SSE or Toolbox execution.

**Checkpoint F:** Stage progression, revision, Tool continuation and all terminal cleanup paths preserve the established logical-turn and source-identity contracts.

### G. Focused regression coverage

- [ ] Native test: initial managed stage emits `context_prepare` with the exact correlation and pinned source identity.
- [ ] Native test: initial stage emits `context_validate` after processing and before task submission.
- [ ] Native test: no task is submitted before an `accept` decision.
- [ ] Native test: `fail` terminates without task submission.
- [ ] Native test: `revise` rebuilds the complete route, advances revision once, and does not reuse processed task/media state.
- [ ] Native test: stale, duplicate, wrong-stage, wrong-sequence, wrong-revision and wrong-gate replies are rejected.
- [ ] Native test: Tool-result continuation gets a new stage sequence and retains the same canonical source snapshot while active-turn messages evolve.
- [ ] Native test: cancellation, peer disconnect and teardown release Context waits and pinned state.
- [ ] Python test: pass-through handler preserves messages/provenance and returns correlated `accept`.
- [ ] Python test: executor remains off the IPC reader and public `on_turn_event` behavior is unchanged.
- [ ] Python test: handler failure and shutdown/cancellation races cannot double-reply or strand a native wait.
- [ ] Regression test: legacy non-persistent `model_turn` and ordinary HTTP routes retain their existing behavior.
- [ ] Regression test: public model-visible payload and Tool-call/result behavior are unchanged under the pass-through handler.
- [ ] Review tests against every task and acceptance criterion above.

**Checkpoint G:** Native stage/gate and Worker responder behavior are covered by focused tests. Test/build execution remains under the user's control.

### H. Final review and completion

- [ ] Review the complete source diff against P8.3.1-P8.3.3, P8.4.1, P8.4.2 and this task list.
- [ ] Verify every initial and Tool-resumed managed stage passes through prepare and validate exactly once per candidate revision.
- [ ] Verify `revise` never posts the rejected candidate and always rebuilds from structured messages.
- [ ] Verify legacy routes, ordinary HTTP routes, public turn events, Tool execution and lifecycle boundaries remain unchanged.
- [ ] Record exact files/functions, commits in both repositories, user-run focused commands/results and unresolved follow-ups.
- [ ] Update `docs/worker-ipc.md` only after behavior is implemented and verified; do not mark planned behavior implemented prematurely.
- [ ] Mark this slice complete only after user-run focused native and Python verification passes.

**Checkpoint H:** P8.4.3 is complete and its cross-session handoff records the next separately bounded Context Management policy slice.

## 4. Explicit non-goals

Do not implement any of the following in P8.4.3:

- [ ] Token counting policy, usable-budget/headroom calculations or context budgeting decisions.
- [ ] History compaction, truncation, summarization or summary reuse.
- [ ] Context database schema, persistence adapter or summary storage.
- [ ] Same-Worker summary inference or Tool-free summary request routing.
- [ ] Tool-result summarization or changes to Toolbox/Tool execution.
- [ ] Canonical conversation-history mutation or new conversation/message identity.
- [ ] New public HTTP/SSE events or changes to the public turn-event contract.
- [ ] Changes to Scheduler/Manager ownership, Worker selection, queueing or automatic sleep/wake.
- [ ] Changes to model loading, calibration, admission or GPU/resource policy.
- [ ] General IPC refactoring or unrelated test-suite cleanup.

These belong to later bounded slices or separate maintenance work.

## 5. Acceptance criteria

P8.4.3 is complete only when:

1. Every managed initial and Tool-resumed native inference stage emits a correlated `context_prepare` before route invocation.
2. Every managed candidate emits a correlated `context_validate` after authoritative template/media processing and before `rd.post_tasks()`.
3. Native waits use the existing Context pending-operation transport and preserve cancellation identity; no arbitrary timeout is introduced.
4. The Worker-owned executor responds through the reviewed no-policy compatibility handler without blocking the IPC reader.
5. `accept`, `revise`, and `fail` follow the P8.3.3 typed control contract.
6. A revised candidate is fully reprocessed and the rejected candidate is never submitted.
7. Tool continuations retain the pinned P8.4.2 source snapshot while active-turn messages evolve separately.
8. Context events remain private and do not alter public turn events, API SSE, Tool execution or ordinary HTTP routes.
9. Legacy/non-managed paths preserve their existing behavior.
10. Focused native and Python regression tests pass under user-run verification.
11. No Context budgeting policy, compaction, summaries or canonical history mutation is activated.

## 6. Separate follow-up: test-suite reconciliation

Test-suite reconciliation is intentionally separate from P8.4.3 implementation and must not be hidden inside this slice.

After this document is created, reconcile the user's currently failing tests as a distinct bounded task:

1. Start from the exact current user-reported test output and current branch HEAD; do not assume historical failures are still present.
2. Classify each failure as:
   - stale test expectation after an intentional architecture/UI/API change;
   - test not updated after a valid application-side fix;
   - genuine application regression;
   - fixture/mock drift or test isolation problem;
   - environment/build/setup failure.
3. Trace each failure to the current implementation and the relevant architecture/task decision before editing.
4. Fix production behavior when the application is wrong; update tests only when the expected behavior has legitimately changed.
5. Preserve regression coverage. Do not delete, broadly skip, weaken assertions, or change expected behavior merely to obtain a green suite.
6. Keep repairs grouped and targeted; record the exact test, diagnosis, changed files, commit and user-run result for each group.
7. Run tests only when the user runs them and reports results.

This reconciliation is the immediate next work item after the slice document is committed. It is not authorization to begin P8.4.3 implementation.

## 7. Implementation discipline

- Keep changes narrow and grouped by the task list above.
- Do not refactor unrelated native route, IPC, Worker, Scheduler, Manager or API behavior.
- Do not assume a current code path is correct without tracing it against the current branch.
- Use GitHub repository tools to inspect and edit source/document files. Do not use Desktop Commander or remote desktop access.
- Do not run local commands, tests, builds, model loads, inference, benchmarks, GPU queries or hardware checks. The user performs all execution and reports the results.
- Tests may be authored or updated as part of implementation. Record exact commands for the user to run; never claim an unrun test passed.
- Keep commits scoped to the task group and repository. Record each commit SHA and purpose.
- After each task group, report changed files/functions, completed checklist items, unresolved decisions and the next bounded task group.
- Update this document as decisions are made; do not silently expand the slice.
- If source inspection reveals a dependency outside this boundary, record it as a follow-up instead of implementing it here.

## 8. Cross-session handoff and collaboration

This slice may span multiple ChatGPT sessions. This section and the task groups above are the durable handoff; update them as implementation progresses so a new session can continue without relying on chat history.

### Repository and implementation workflow

- Application repository: `napolonia/betterVRAMd`, branch `vmm-sleep-wake`.
- Native repository: `napolonia/llama.cpp`, branch `bettervramd-vmm`.
- Use GitHub repository tools for source inspection, edits and commits. Do **not** use Desktop Commander or remote desktop access.
- Do not run local commands, tests, builds, model loads, inference, benchmarks, GPU queries or hardware checks. The user will perform all execution.
- The user prefers bounded implementation slices and targeted checkpoints. Do not expand a task group into unrelated cleanup.
- Preserve the architecture boundaries: canonical history belongs to `ConversationDatabase`; Scheduler owns automatic sleep/wake; Worker owns the backend, Tool wait and Context executor; Toolbox executes Tools separately; native llama.cpp owns prompt processing/tokenization and hard prompt limits.
- Do not connect Context policy, persistence, compaction or summaries in P8.4.3.

### Required handoff update at each session boundary

Before ending a session, update this document with:

1. The last completed task group/checkpoint and any partially completed items.
2. Exact files/functions changed and relevant commit SHAs in each repository.
3. Decisions confirmed, unresolved questions and discovered follow-up dependencies.
4. Focused test/build commands for the user to run, plus results only after the user reports them. Never imply unrun tests passed.
5. The single next task group and its first concrete inspection or implementation action.
6. The separate test-suite reconciliation status, without mixing its changes into P8.4.3.

A new ChatGPT session must:

1. Read this slice document first.
2. Inspect the current GitHub branch heads and source state; do not trust recorded SHAs as proof that no later changes exist.
3. Re-read the relevant P8.3.1-P8.3.3 decisions, P8.4.1 and P8.4.2 records, Context Architecture Sections 20-21, and `docs/worker-ipc.md`.
4. Resume from the last recorded checkpoint without restarting completed groups.
5. Use GitHub tools only for implementation and leave all test/build execution to the user.

## 9. Initial handoff

**Completed before implementation:** P8.4.1 transport and P8.4.2 source handoff are recorded as complete. The user most recently reported the native command:

```bash
cmake --build build-cuda --target test-server-ipc -j2 &&
ctest --test-dir build-cuda -R '^test-server-ipc$' --output-on-failure
```

Result: native target compiled/linked; CTest `test-server-ipc` passed 1/1 (3.15 seconds test time, 3.17 seconds total). This is focused native IPC verification, not a full native suite or inference validation.

**P8.4.3 implementation status:** Not started. No P8.4.3 source files changed.

**Immediate next action:** Reconcile the user's current test failures as a separate task, using fresh failure output and current source. No current P8.4.3 implementation should begin until that reconciliation step is complete or the user explicitly reprioritizes it.

**Known unresolved decision before P8.4.3 implementation:** Confirm the temporary no-policy pass-through handler contract in Task Group B. Proposed behavior is unchanged candidate/provenance on prepare and `accept` on validate. The P8.4.1 executor currently fails explicitly when no handler is configured; do not assume that should remain the runtime behavior once the route gate is connected.


## 10. Separate test-suite reconciliation checkpoint (2026-12-21)

This work is separate from P8.4.3 implementation. P8.4.3 remains planned and no native Context stage/gate source changes have been made.

### Baseline reported by user

User ran `.venv/bin/python -m pytest -q` on 2026-12-21:

- 2,537 passed
- 46 failed
- 249.57 seconds

Failures were grouped into:
- 25 conversation API failures (mostly HTTP 400, plus two generation-metadata expectation mismatches)
- 1 streaming retry HTTP 500
- 2 Manager thinking-capability lifecycle failures
- 9 plugin approval/invocation failures
- 3 plugin continuation/tool delivery usage or fixture failures
- 1 Web Search package version expectation
- 1 Manager retry call expectation
- 4 Worker stop lifecycle fixture failures

### Diagnoses and changes made; user verification pending

| Failure cluster | Diagnosis | Changes |
|---|---|---|
| Conversation turn submissions returning 400 | API persisted `reasoning_budget_tokens=None`; DB correctly rejects a null optional integer. The same shared path affected text, image, Library, and retry/idempotency cases. | Omit the optional generation option when unset. Commit `b65e632e`. |
| Two assistant metadata equality failures | API emitted `reasoning_tokens: null` when no measurement existed; optional metadata should remain absent. | Include the metadata key only when a valid count exists. Commit `b65e632e`. |
| Manager unsupported-thinking tests | Manager checked reasoning-channel availability but not per-request thinking-toggle capability. A template can expose a reasoning channel without supporting the toggle. | Require both `supports_reasoning_channel` and `supports_thinking_toggle` for explicit per-request thinking mode, for cached and freshly discovered capabilities. Commit `dc6c58cf`. |
| Plugin approval/invocation tests | Unit fixtures constructed `BetterVRAMdAPI` via `object.__new__` but omitted installed-manifest resolution state. The production API resolves declared actions through the installed registry. | Inject an explicit in-memory manifest resolver in these focused event/approval fixtures. Commits `9bc2c5d0`, `a93202a1`. |
| Tool-loop and resumed-continuation usage expectations | Usage totals now include the optional `reasoning_tokens` field, represented as `None` when unavailable. The older expected dictionaries listed only prompt/completion counts. | Update expected usage shape without weakening value assertions. Commits `5341e45b`, `6b5f1bd2`. |
| Tool retry delivery fixture | The retry request fixture predates the `native_model_turn` field now forwarded by Manager retry. | Add `native_model_turn=False` to the fixture. Commit `32753919`. |
| Manager retry call expectation | Manager retry now forwards the native logical-turn ownership flag. | Assert `native_model_turn=False` for the legacy request fixture. Commit `bface1276`. |
| Worker stop lifecycle fixtures | These tests construct `WorkerProcess` with `__new__` and bypass `__init__`, so the new Context executor field was absent. Normal Worker construction initializes it. | Initialize the field in the test fixture. Commit `38d6545a`. |
| Web Search package version | The workspace manifest is now version `0.2.5`; the test still asserted the older `0.2.1`. | Align the assertion with the current package manifest. Commit `cfe38aa1`. |
| Streaming retry HTTP 500 | The test's synthetic historical request omitted `reasoning_budget_tokens`, which the current retry path reads from the request snapshot. | Add the optional field to the synthetic request fixture. Commit `40061748`. |

### Focused verification requested from user

The assistant has not run any tests. After the above changes, user should run:

```bash
.venv/bin/python -m pytest -q \
  tests/test_conversation_api.py \
  tests/test_manager_module_lifecycle.py \
  tests/test_plugin_approval_resolution.py \
  tests/test_plugin_invocation_events.py \
  tests/test_plugin_chat_continuations.py \
  tests/test_plugin_chat_tool_delivery.py \
  tests/test_plugin_chat_tool_loop.py \
  tests/test_plugin_package_builder.py \
  tests/test_request_phases.py \
  tests/test_sleep_wake_lifecycle.py
```

Record the exact result here before proceeding. If any failures remain, inspect the new traceback/assertion against current source; do not assume the initial diagnosis was complete. Only after these focused results are reviewed should the user decide whether to rerun the full suite.

### Current checkpoint

- Production fixes committed: `b65e632e`, `dc6c58cf`, `a427e887` (unknown cached thinking capability now refreshes before rejection).
- Test-fixture/expectation updates committed: `9bc2c5d0`, `a93202a1`, `32753919`, `5341e45b`, `6b5f1bd2`, `bface1276`, `38d6545a`, `cfe38aa1`, `40061748`.
- Focused verification: pending user run.
- P8.4.3 implementation: not started.
- Next action: user runs the focused command above and reports the result; then reconcile any remaining failures individually.


### User caution and behavior-preservation review (2026-12-21)

User explicitly warned that this failure batch may overlap recent, not-yet-retested fixes to:
- Edit-message / edit-and-resubmit generation-option persistence.
- Chat Thinking checkbox ON/OFF behavior.

Do not treat these as unrelated stale tests, and do not request the focused batch or full suite until the following review is complete.

#### Edit-message behavior to preserve

- Database generation-options serializer intentionally accepts and validates `reasoning_budget_tokens` as a non-negative integer; it must not be weakened to accept arbitrary null/invalid values.
- Commits `0f79280` and `740b437` added/persisted this field. User previously ran the focused persistence checks successfully (2 passed).
- WebUI edit and branch-resubmit paths construct generation options containing `reasoning_budget_tokens`; they include the explicit `thinking` boolean when the selected model advertises reasoning support.
- Edit/resubmit must preserve selected model and generation settings; an explicit `thinking: false` is meaningful and must not be dropped.
- The new conversation-turn route currently builds the persistence dictionary with `reasoning_budget_tokens` even when the API default is `None`. Commit `b65e632e` changed this route to omit the key when unset. This is a proposed consistency fix at the route boundary, not a change to the strict database serializer or edit endpoint. It remains unverified and must be reviewed against the current intended API contract before being treated as final.

#### Thinking ON/OFF behavior to preserve

- Native Worker model-turn generation must forward explicit `true` and `false` as `generation.chat_template_kwargs.enable_thinking`; do not add `reasoning_effort` or replace this with a top-level `thinking` field.
- The llama.cpp chat-completion backend uses the same `chat_template_kwargs.enable_thinking` mapping.
- When OFF, hidden reasoning text must not be exposed in the assistant result/events, but reasoning token counts remain available for accounting.
- Relevant existing regression coverage is in `tests/test_manager_parallel_inference.py` and `tests/test_llama_cpp_chat.py`; prior commits include `0c02a3a` and `09ab523`, and the established template-only switch tests were updated in `990f570f5968a172db567ce63b4af9f262ce7326`.
- Manager capability validation added in this reconciliation checks both `supports_reasoning_channel` and `supports_thinking_toggle`. The two failing Manager lifecycle tests explicitly expect unsupported toggles to be rejected before generation (and to sleep a newly awakened healthy Worker). These are intentional behavior tests, not stale lifecycle expectations.
- **Review finding:** current WebUI `updateThinkingControl()` enables the checkbox based on `supports_reasoning_channel` alone, while Manager now also requires `supports_thinking_toggle`. Edit/branch generation-option construction and ordinary chat submission also key off reasoning-channel support. This capability-gate mismatch must be resolved deliberately so the UI never offers a toggle that the Manager will reject, while preserving explicit OFF as `false` for supported models.

#### Hold point

- Do not ask the user to run the previously proposed combined focused command yet.
- Do not label the two Manager failures stale.
- Review the UI capability predicate and all three submission paths (ordinary Chat, in-place edit, branch edit/regenerate) together with the native true/false forwarding tests.
- Review the edit generation-options serializer and the new-turn persistence route together; keep strict DB validation.
- Revisit the plugin test fixture changes separately. In particular, the injected manifest resolver in the two plugin fixture commits is a test seam and must not mask installed-registry behavior that those tests intend to cover.
- After these reviews, update this checkpoint with the final code/test changes and only then request a targeted user-run batch.

### Behavior-preservation review completed (2026-12-21)

The hold point above is now cleared for a **targeted user-run verification only**. No tests, builds, model loads, or inference runs were performed by the assistant.

#### Thinking capability contract and UI alignment

- Reviewed the native llama.cpp capability implementation in `common/chat.cpp`:
  - `supports_reasoning_channel` is determined by whether the template accepts `enable_thinking=true`.
  - `supports_thinking_toggle` is true only when reasoning-channel support exists **and** rendering with `enable_thinking=true` differs from rendering with `false`.
  - Therefore the Manager's requirement for both flags is intentional and correctly reflects the native capability contract.
- Python `LlamaCppBackend.get_chat_capabilities()` reads and validates both flags as strict booleans. It does not conflate channel support with actual toggle support.
- Added `supportsPerRequestThinking()` in the WebUI and applied it consistently to:
  - Thinking checkbox visibility/enabled state.
  - Ordinary Chat submission.
  - In-place edit-and-resubmit.
  - Branch edit/resubmit.
- The checkbox is hidden when per-request switching is unsupported. For supported templates, the selected per-model preference is still sent as an explicit boolean, including `false`.
- Regenerate already submits the checkbox value only when the control is enabled, so explicit OFF remains `false` and unsupported models omit the field.
- Added static WebUI regression coverage for the capability predicate and all submission paths.
- Native Worker and llama.cpp backend forwarding were inspected and left unchanged:
  - Explicit true/false still maps to `chat_template_kwargs.enable_thinking`.
  - No `reasoning_effort` substitution or top-level `thinking` replacement was introduced.
  - Existing Manager result finalization continues to suppress hidden reasoning text when OFF while retaining reasoning-token accounting.
- Manager's two lifecycle tests are intentional:
  - A cached explicit false capability rejects before model preparation.
  - Unknown cached capabilities are refreshed after preparation; a newly discovered unsupported toggle rejects generation and sleeps the healthy Worker.
  - The temporary earlier behavior that rejected unknown cached capabilities was reverted by `a427e887`; the final implementation is correct.

Commits:
- `170841fa`: align WebUI Thinking controls and payload gates with the native toggle capability.
- `524214f2`, `d5e23e9c`, `001ecc00`: add and refine static regression coverage for ordinary Chat, edit, branch, regenerate, and explicit OFF behavior.

#### Edit-message and generation-option persistence

- Rechecked the strict `ConversationDatabase._serialize_generation_options()` contract. It still accepts `reasoning_budget_tokens` only as a non-negative integer and rejects null, booleans, and invalid values. No serializer relaxation was made.
- The edit endpoint continues to persist the generation-options object supplied by the WebUI. The current edit and branch builders supply only supported fields, include the numeric reasoning budget, and include the Thinking boolean only when the selected template supports the toggle.
- Reviewed `b65e632e`: the ordinary `/v1/conversations/{id}/turns` route now omits `reasoning_budget_tokens` from the persisted options when its value is `None`. This is correct optional-field handling at the API boundary, not a weakening of database validation and not a change to edit persistence.
- The same commit omits `reasoning_tokens` from assistant generation metadata when no measurement is available, matching the existing optional metadata contract.
- The synthetic streaming-retry request fixture now includes `reasoning_budget_tokens=None`, because the retry path reads that optional request attribute.

#### Plugin and fixture reconciliation

- The manifest-resolver injections in `9bc2c5d0` and `a93202a1` are appropriate test seams: those tests construct `BetterVRAMdAPI` with `object.__new__` and explicitly test durable event/approval behavior using an in-memory manifest. They do not claim to test installed-registry discovery. Their manifests have no config schema, so the path under test does not need `plugin_config_store`.
- The plugin-declared failure path previously persisted and returned the plugin's untrusted error message. It now preserves the bounded error code but uses a generic message in the returned Tool result and durable event. This addresses the existing safety regression without changing successful Tool execution.
  - Commit `26b2e2cb`.
- Other fixture/expectation changes were checked against current contracts:
  - `native_model_turn=False` on synthetic legacy retry requests.
  - `reasoning_tokens=None` in Tool-loop usage totals when the model supplies no measurement; the usage accumulator deliberately includes all three counters as nullable values.
  - `_context_event_executor=None` for manually constructed Worker fixtures that bypass `__init__`.
  - Web Search package version assertion updated to the actual manifest version `0.2.5`.
- No lifecycle boundary, Tool execution path, native Worker true/false behavior, or P8 Context implementation was changed as part of this review.

#### Targeted verification for the user

Please run these commands locally. The assistant has not executed them.

Python regression batch:

```bash
.venv/bin/python -m pytest -q \
  tests/test_conversation_api.py \
  tests/test_manager_module_lifecycle.py \
  tests/test_manager_parallel_inference.py \
  tests/test_llama_cpp_chat.py \
  tests/test_plugin_approval_resolution.py \
  tests/test_plugin_invocation_events.py \
  tests/test_plugin_chat_continuations.py \
  tests/test_plugin_chat_tool_delivery.py \
  tests/test_plugin_chat_tool_loop.py \
  tests/test_plugin_package_builder.py \
  tests/test_request_phases.py \
  tests/test_sleep_wake_lifecycle.py
```

WebUI regression:

```bash
node --test tests/test_webui_chat_interactions.js
```

Report both exact results before any full-suite rerun. If anything fails, reconcile that failure against the current source rather than reverting the recent edit/Thinking behavior or relabeling intentional Manager lifecycle tests as stale.

#### Current checkpoint

- Behavior-preservation review: complete.
- Targeted verification: pending user run.
- P8.4.3 native stage/gate implementation: not started.
- Next step after results: fix only confirmed remaining failures, then decide whether to rerun the full suite.

### Targeted verification checkpoint (user-run, 2026-12-21)

The user ran the requested Python regression batch and WebUI test. Results:

- Python batch: **347 passed, 6 failed** in 49.97s.
- WebUI: **70 passed, 0 failed**.

The six Python failures were traced to three distinct causes:

1. **Runtime exception detail persisted in a Tool event**
   - The previous sanitization change covered plugin-declared failure responses, but the failing test exercises a runtime exception after dispatch.
   - The runtime wrapper still persisted the exception text, leaking private runtime detail into the durable event.
   - Fixed by retaining the exception's bounded error code and storing the generic message "Tool action failed during execution." The original exception is still re-raised unchanged to preserve caller behavior.
   - Commit: 5ef48a71.

2. **Web Search package-builder test expected an obsolete download path**
   - The Web Search source manifest now contains a pinned SHA-256 for its service archive.
   - The builder downloads and computes a digest only when the source manifest omits one. The test's mocked urlopen was therefore never called, and its expectation of the mock payload digest was stale.
   - Updated the test to assert that the generated package preserves the source manifest's pinned digest. The separate test for computing a missing digest remains in place.
   - Commit: 770d671e.

3. **Three duplicate WorkerProcess test fixtures were not updated**
   - tests/test_sleep_wake_lifecycle.py contains four repeated worker fixture definitions. The earlier edit initialized _context_event_executor in only the first one.
   - Updated the remaining three fixtures to initialize it to None, matching the already-updated first fixture and the manually constructed Worker shell.
   - Commit: 833c5b9b.

No tests, builds, model loads, or inference runs were performed by the assistant. The user should now rerun only the three affected files:

```bash
.venv/bin/python -m pytest -q \\
  tests/test_plugin_invocation_events.py \\
  tests/test_plugin_package_builder.py \\
  tests/test_sleep_wake_lifecycle.py
```

If these pass, the prior 347 passing tests and the 70 WebUI tests remain valid for the exact code revision already tested, but the Python batch should still be rerun once as a whole after this small reconciliation to establish a clean combined result.

P8.4.3 native stage/gate implementation remains unstarted.

### Full-suite regression reconciliation (2026-12-21)

User ran `.venv/bin/python -m pytest -q`:
- 2,582 passed.
- 1 failed: `tests/test_dashboard_feedback.py::test_chat_composer_keeps_model_and_thinking_controls_in_toolbar_and_supports_enter_send`.

This is a stale static assertion, not a WebUI regression. The test required the old unconditional `wrap.hidden = false;` behavior. The current capability-aware implementation correctly uses `wrap.hidden = !supported;`, hiding the per-request Thinking control when the selected model's template does not support switching. The dedicated WebUI regression test already verifies this contract and passed all 70 tests.

Updated the stale assertion to require `wrap.hidden = !supported;`.

Commit: `74aef094`.

Verification pending: user should rerun the single dashboard test, then the full suite. No tests were run by the assistant. P8.4.3 native stage/gate implementation remains not started.


### Final regression and browser verification checkpoint (user-run, 2026-12-21)

The user reran the complete JavaScript and Python suites after the dashboard assertion correction and confirmed both relevant features in the browser.

Automated results:

- `node --test tests/*.js`: **155 passed, 0 failed**.
- `.venv/bin/python -m pytest -q`: **2,583 passed, 0 failed** in 262.76 seconds.
- Combined automated result: **2,738 passed, 0 failed**.

Manual browser verification:

- The user tested the WebUI in-browser and confirmed that both recently reviewed features continue to work correctly:
  - Per-request Thinking control behavior.
  - Edit-message / edit-and-resubmit behavior.

This completes the test-suite reconciliation and behavior-preservation verification checkpoint. The full automated suite is green, and the user has confirmed the relevant behavior in the actual browser.

**P8.4.3 status:** The prerequisite regression gate is cleared. P8.4.3 native stage/gate implementation is now **ready to start**. No P8.4.3 implementation is recorded as completed by this checkpoint; the next work remains Task Group A, reconfirming the exact current native and Worker source paths before any implementation changes.

### Group D review and closure (2026-12-22)

The user reviewed Group D after running the focused native and application checks. Both passed:

- Native build and CTest: test-server-ipc built successfully; **1/1 passed**.
- Application: tests/test_context_ipc_transport.py: **6 passed**.

The two native compiler corrections are committed:
- ac78fcee61a3eb13596199c14c9d9fc8c73622ec: use common_json for the callback type in server-http.h.
- 7fab1a9d51356064acc0152aab967b2a723eef30: declare stage identity and revision at the enclosing stage-loop scope.

Group D is closed. The temporary fail-closed response to revise remains intentional until Group F implements complete route rebuilding.

### Group E implementation record (reviewed, accepted and closed)

Application repository napolonia/betterVRAMd, branch vmm-sleep-wake:
- vramd/worker/context_executor.py: added pass_through_context_event_handler(). For prepare it deep-copies and returns the structured candidate messages and provenance unchanged; for validation it returns accept. The executor continues to attach the immutable correlation tuple and submit replies on its existing worker thread.
- vramd/worker/process.py: selects the handler only when context_management_mode == "pass_through"; an explicit context_event_handler=None still overrides configuration, and fail_closed leaves the handler absent. Missing-handler behavior in ContextEventExecutor remains fail-closed.
- vramd/core/config.py: added the validated context_management_mode setting with fail_closed and pass_through choices, mapped into the advanced Settings inventory as a restart-required Context Management setting.
- config/default.toml: explicitly selects pass_through to preserve current managed inference behavior while this slice has no active policy. The Pydantic/programmatic default remains fail_closed; the executor itself has no implicit pass-through default.
- Tests cover structured/multimodal/Tool candidate preservation, acceptance, Worker mode selection, persistent advanced-setting configuration, executor fail-closed behavior, reply transport failure, and cancellation handling.
- Code review found no blocking implementation issue. It identified a missing direct regression test for native cancellation while replying to a Context operation; added test_context_event_executor.py::test_cancelled_native_context_operation_does_not_trigger_transport_failure.
- Corrected the TOML fixture in test_context_management_mode_is_loaded_persisted_and_exposed_as_advanced_setting to write actual newline characters rather than literal backslash-n sequences.
- Application commits include: 06db69863f5bbfad266f65695d0ccbf23cef1dd9, 5f03bc7571e16e6bc5beaafd1dbaf89ebb5157c8, e27bc278e933579bd48b389ed2dd51c0e80e1f0c, f3ec45442806623ae2f267831c96e2be2771f042, 86bae0521c9cebfd4d8db35068528504c39564c7, d3f8394f34b2a79723c43094f3309cbef2df3da6, 65549ff4c87cd91311c7aa8ccd72fba021053ce9, 87b51787c369c28dba99441619697ae14de1b4c3, 29ac774c3bbd56513b90091207bd48cffdd1c0e4, a326cbb31a655aeabcbd232f8ce196e4bb8980fc, 61d03614ca75bafc05038fda43f849df54e0f54a, abb3a157676f32bdaf8c1b3bd086058bc7f09382.

Native repository: no Group E changes. The native stage gate and IPC transport are reused as implemented in Groups C and D.

**Focused user-run verification (2026-12-22):**

```bash
.venv/bin/python -m pytest -q \\
  tests/test_context_event_executor.py \\
  tests/test_worker_turn_dispatch.py \\
  tests/test_config_persistence.py
```

Result: **29 passed in 0.23s**. This includes the added cancellation regression test. The TOML fixture correction resolved the sole failure from the previous 28-pass run.

Group E implementation and focused verification are complete. The user reviewed and explicitly accepted Group E on 2026-12-22. Group E is closed and Group F may proceed. No tests or builds were run by the assistant.

### Group F implementation checkpoint (native changes committed; user verification pending)

Native repository `napolonia/llama.cpp`, branch `bettervramd-vmm`:

- `tools/server/server-http.h`: `server_http_req::context_stage_control` now carries a shared decision result so the dispatcher can inspect the validation outcome before interpreting the route response.
- `tools/server/server-context.cpp`: `handle_completions_impl()` returns no route response for `revise` and `fail`, before `rd.post_tasks()`. Only `accept` reaches task submission. The route remains the same `post_chat_completions()` path for every revision.
- `tools/server/server-ipc.cpp`:
  - The candidate revision is mutable within one stage. The initial `context_prepare` remains once per stage at revision zero.
  - The validation callback stores the full correlated decision in the request-scoped control result.
  - The dispatcher consumes `revise` before checking for a null route response or HTTP status, validates the replacement candidate, increments the revision once, updates structured `generation.messages`, and calls `routes.post_chat_completions()` again. This re-enters `oaicompat_chat_params_parse()`, template rendering, media extraction/processing, tokenization and task construction. The rejected processed task is not reused.
  - `fail` becomes the typed logical-turn error. `accept` requires the normal route response.
  - Revision validation permits older canonical history to be omitted while requiring retained provenance to remain an ordered subsequence. Request instructions, the current user message (including multimodal parts), and all active-turn additions must remain unchanged and in order. Active-turn `message_index` is allowed to shift when older history is removed.
  - Candidate revision is bounded to the protocol's non-negative integer range. Previously consumed revision operations remain recorded until logical-turn cleanup, so stale/duplicate replies are rejected by the existing correlation map.
- `tests/test-server-ipc.cpp`:
  - Added a route-reentry test proving the same stage/sequence is retained, revision advances from zero to one, preparation is not repeated, old revision replies are rejected, and a historical message can be omitted while request instructions and multimodal current-user content remain unchanged.
  - Extended the Tool-continuation test to revise and rebuild the Tool-resumed stage while retaining the ordered assistant Tool-call/result additions and pinned source snapshot.
  - Added typed Context failure cleanup and rejection of a revision that alters current-user content.
- Native commits:
  - `e2587f675f21c712a2f20238fd921520f6547688` request-scoped decision result.
  - `6fdc6d3aa3c8eeeac944110bc5c0d814a6b84730` route returns revise/fail before task submission.
  - `6832de23bf84e2ce9e80eccf020e5c2448420cd5` dispatcher full-route revision loop.
  - `2d54deef1041d04b29ad3b0ff213d3e3644fedf9` candidate revision scope.
  - `858622db0c7aa4e11515bc34dd8f642613083c21` protected content and provenance ordering.
  - `8dbefc65aca9f37d9f5a0fdbcc8d795f77413861`, `d10a35c75b059dcd245608b700fd426710addd7c`, `b5a1c7d8e610c9558df1e7b79e0c82cee46f8879`, `c06473dec773882e77c6053988d921880bd442a0`, `e7196cabe5ed714ab4c7036ce8882688a95a0576`: focused native regression coverage and explicit route-stub return types.
  - `959892dad4d2d551b5882fc71fee85bcf197e5bf`: keep the request object alive through response streaming because response generators retain its address until `on_complete()`.

**Focused user-run verification requested:**

```bash
cmake --build build-cuda --target test-server-ipc -j2 &&
ctest --test-dir build-cuda -R '^test-server-ipc$' --output-on-failure
```

No native build or test has been run by the assistant. Group F implementation is committed but remains under review and user verification. Group G coverage review and Group H final review remain open.


### Group G coverage review and verification checkpoint (user-run, 2026-12-22)

The user ran the updated native target after the Group G test additions:

```bash
cmake --build build-cuda --target test-server-ipc -j2 &&
ctest --test-dir build-cuda -R '^test-server-ipc$' --output-on-failure
```

Result: build/link succeeded; **1/1 test passed** (2.77 seconds).

Coverage review outcome:
- The prepare payload assertions now cover conversation/source identity, candidate/provenance, instructions, request config and dependencies.
- Native IPC tests cover validation event exchange, typed fail termination, route re-entry for revised candidates, Tool-stage revision, stale/duplicate/mismatched replies, cancellation and Worker shutdown cleanup.
- Python tests cover pass-through, correlation, executor threading, transport failure, cancellation and public-event isolation.
- Existing legacy model-turn and ordinary chat-completion IPC paths remain covered; source inspection confirms the private Context control object is attached only to persistent managed model-turn route requests.
- The real route's validation callback is visibly placed after prompt/template/media/tokenization and task construction and immediately before `rd.post_tasks()`. Both `revise` and `fail` return before that submission point. A revised candidate re-enters the same complete route.

**Explicit coverage limitation:** the focused model-free IPC fixture replaces `routes.post_chat_completions` with a stub. It cannot directly spy on the real server queue submission or inspect actual processed media/task objects. The existing model-free server component test does not cover this private route implementation; a real server integration test would require a model-backed harness. We chose not to add a production-only test seam or broaden this slice for that purpose. The boundary is covered by source review plus dispatcher regression tests, and the limitation is retained for any future dedicated native route-integration test.

Group G is closed on that documented basis. Group H final cross-document/source review is now underway. No tests or builds were run by the assistant.


### Group H final review and P8.4.3 completion (2026-12-22)

**Cross-slice source/design review:** completed against P8.3.1, P8.3.2, P8.3.3, P8.4.1, P8.4.2, the P8.4.3 task list and the current source in both repositories.

Review conclusions:
- Protocol identity and ownership remain consistent: the outer model-turn request ID, logical `turn_id`, native `stage_id`, `stage_sequence`, and `candidate_revision` are distinct and correlated as designed. Context pending operations remain separate from Tool-result waits.
- Persistent managed turns carry `conversation_id`, `context_source`, and `context_provenance` together. The native dispatcher pins the canonical source snapshot for the full logical turn. Legacy non-persistent turns bypass the Context stage gate.
- Every initial and Tool-resumed stage emits one prepare at revision zero. Every processed candidate revision is validated once. Tool continuation advances the stage sequence, resets candidate revision, retains the pinned source snapshot and adds ordered native Tool-call/result provenance.
- The real chat route invokes validation after parsing, template rendering, media processing, tokenization and task construction. It returns before `rd.post_tasks()` for `revise` and `fail`; only `accept` reaches submission. Revision updates structured messages and re-enters the same complete route.
- Context event handling remains on the Worker-owned executor, off the IPC reader. Internal Context events do not enter public turn events/API SSE or Toolbox execution. Existing Tool execution, Scheduler queue-aware sleep/wake and Worker ownership boundaries remain intact.
- Cancellation, peer disconnect and Worker shutdown resolve pending Context waits and release logical-turn state. No arbitrary Context IPC timeout was added.
- `docs/worker-ipc.md` now documents the live prepare/validate/revise/accept/fail protocol, correlation tuple, Tool-stage lifecycle, measurement semantics and legacy/ordinary-route boundaries. Commit: `fe4dda4ea179d408f863fd4e13c2c3e63ef903df`.

**Focused user-run verification:**

Native:
```bash
cmake --build build-cuda --target test-server-ipc -j2 &&
ctest --test-dir build-cuda -R '^test-server-ipc$' --output-on-failure
```
Result: build/link succeeded; **1/1 test passed** (2.77 seconds).

Python:
```bash
.venv/bin/python -m pytest -q \\
  tests/test_context_event_executor.py \\
  tests/test_worker_turn_dispatch.py \\
  tests/test_config_persistence.py
```
Result: **29 passed in 0.23s**. These Python tests were the focused Group E verification; Group G changed only native tests, so no Python source changed after that passing run.

**Relevant repository heads:**
- Native `napolonia/llama.cpp`, branch `bettervramd-vmm`: `7c7437a713946175ca0ea4d5bf92e5264ebdc413`.
- Application `napolonia/betterVRAMd`, branch `vmm-sleep-wake`: `0376e020022cbbcf459be764f6d3e2d9bcd461d2` (final P8.4.3 checkpoint update; `docs/worker-ipc.md` protocol documentation commit is `fe4dda4ea179d408f863fd4e13c2c3e63ef903df`).

**Recorded limitations/follow-ups:**
- The model-free native IPC fixture does not directly spy on `rd.post_tasks()` or inspect real processed media/task objects. The route boundary is covered by source review and dispatcher regression tests; a future model-backed integration test may add direct end-to-end coverage without a production-only seam.
- `media_position_count` remains `null` until llama.cpp exposes a reliable media-only subtotal. `model_position_count` remains the authoritative total model-position measurement.
- P8.4.3 implements the stage/gate and a selectable pass-through handler only. Context budgeting, history compaction, summary generation, policies and persistent summary state remain outside this slice and belong to separately scoped follow-up work.

**P8.4.3 is complete.** The next bounded work is the Context Management policy slice; it must build on this verified stage/gate without changing the canonical-history/source-of-truth contract or Worker/Scheduler ownership boundaries. No builds, tests, model loads or inference runs were performed by the assistant.
