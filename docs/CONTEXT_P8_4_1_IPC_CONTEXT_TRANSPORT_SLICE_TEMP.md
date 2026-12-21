# P8.4.1 — IPC Context Event/Reply Transport (Temporary Implementation Slice)

**Status:** Implemented and focused native verification passed  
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

- [x] Re-read the current native IPC frame reader, command dispatcher, writer, and model-turn event emitter.
- [x] Re-read Python `WorkerIPCClient` response dispatch, pending-request handling, and `WorkerProcess.run_model_turn()`.
- [x] Confirm the current cancellation and shutdown paths on both sides.
- [x] Record exact insertion points and current function/type names here before editing.
- [x] Confirm no existing behavior requires changing the public `on_turn_event(data)` contract.

**Checkpoint A:** Source map is current; no implementation assumptions are based solely on earlier notes.

### B. Native Context reply command transport

- [x] Add parsing/validation for `context_prepared`.
- [x] Add parsing/validation for `context_decision`.
- [x] Validate the complete correlation tuple: `model_turn_request_id`, `turn_id`, `stage_id`, `stage_sequence`, and `candidate_revision`.
- [x] Keep Context pending operations in a dedicated map, separate from pending Tool results/model-turn waiters.
- [x] Reject unknown, stale, duplicate, malformed, wrong-stage, wrong-sequence, wrong-revision, and wrong-gate replies without waking another operation.
- [x] Return a correlated acknowledgement for accepted replies and a structured error for rejected replies.
- [x] Ensure writes continue using the existing serialized IPC writer.

**Checkpoint B:** Native accepts only a reply matching one live Context operation and acknowledges it exactly once.

### C. Python Context event dispatch

- [x] Extend the IPC response dispatch path to recognize Context event types.
- [x] Pass the original outer `model_turn` request ID to the internal Context callback.
- [x] Add the separate callback contract `on_context_event(model_turn_request_id, event_data)`.
- [x] Preserve the existing public `on_turn_event(data)` callback and its behavior for status, text, reasoning, and Tool-call events.
- [x] Ensure Context events are not relayed through the Manager's public turn-event callback or API SSE path.
- [x] Ensure the IPC reader invokes the separate internal callback only; WorkerProcess supplies the queue-only callback backed by its Context executor.

**Checkpoint C:** Context events reach the internal Worker path with their original request correlation; existing turn events behave as before.

### D. Python correlated reply submission

- [x] Add Worker IPC methods for `context_prepared` and `context_decision`.
- [x] Include the complete correlation tuple in every reply.
- [x] Track each reply request and its acknowledgement independently of Tool-result requests.
- [x] Distinguish accepted acknowledgements from structured rejection responses.
- [x] Prevent a late acknowledgement from completing or mutating a different stage operation.
- [x] Ensure the Context callback/executor can submit replies without blocking the IPC reader.

**Checkpoint D:** Python can submit both reply types and observe their correlated transport acknowledgements.

### E. Worker executor lifecycle and failure handling

- [x] Establish a separate Worker-owned Context event queue/executor boundary.
- [x] Ensure `run_model_turn()` waiting for completion cannot block the executor needed to answer its Context events.
- [x] Define queue-full behavior as a typed Context failure; never block the IPC reader waiting for queue capacity.
- [x] Convert unexpected executor failures into `context_internal_error` replies when the channel remains usable.
- [x] On Worker shutdown, stop accepting new Context events and resolve accepted outstanding work with `worker_stopping` where possible.
- [x] Ensure peer disconnect and native cancellation release pending native waits.
- [x] Ensure executor shutdown/join does not occur from the IPC reader callback.
- [x] Do not introduce arbitrary timeouts.

**Checkpoint E:** No accepted Context operation is silently abandoned; cancellation, shutdown, and disconnect release pending work.

### F. Transport-level verification

- [x] Add focused tests for valid `context_prepared` and `context_decision` round trips.
- [x] Add focused tests for Python acknowledgement-correlation mismatch and structured native rejection handling.
- [x] Add native command-handler tests for stale, duplicate, wrong-stage, wrong-sequence, wrong-revision, and wrong-gate replies.
- [x] Add focused tests proving Context events are routed internally and ordinary turn events retain their existing callback.
- [x] Add focused tests proving the IPC reader does not wait for Context processing or reply acknowledgement.
- [x] Add focused tests for shutdown resolution, queue-full handling, and executor failure conversion.
- [x] Add focused tests for Python peer-disconnect handling and original model-turn cancellation identity while a Context event is pending.
- [x] Add native tests proving cancellation and peer disconnect wake the C++ Context condition variable.
- [x] Verify Context pending state is independent of Tool-result pending state.
- [x] Review test coverage and implementation against every task above.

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
| Implementation commit | Native test additions committed; Python transport implementation already committed (see records above) |
| Focused test commit/result | Python focused tests passed (10 tests); native `test-server-ipc` passed (1/1) in the user's environment |
| Runtime/build validation | User built `test-server-ipc` successfully and CTest passed 1/1 (2.76 sec) |
| Review outcome | Source review complete; focused Python and native transport verification passed |
| Follow-up slice | To be defined after P8.4.1 review |


### Task Group A source map (reconfirmed)

**Repository revisions inspected**
- betterVRAMd `vmm-sleep-wake`: `vramd/worker/ipc.py` SHA `0467cbcb714bfd189a17dddf4b14583ad634d292`; `vramd/worker/process.py` SHA `fc148e8b1ebe4937c02f3b5f8dd61daa10f1843c`; `vramd/inference/llama_cpp.py` SHA `f0b4c0b5be4f7c4e6bb2587023a2f6c4eb89e83b`.
- llama.cpp `bettervramd-vmm`: `tools/server/server-ipc.cpp` SHA `d3b35d4e8543c9f7ece0555feebbccfe4a07393d`; `tools/server/server-ipc.h` SHA `81b86bfcab8df0b393dc1f2006ccc3b9f3ecc744`; `tools/server/server-context.cpp` SHA `49af44545298e152c454ae7da531b3c57ef3a183`.

**Native insertion points**
- Framing and dispatch: `server_ipc_context::read_frame()`, `write_frame()`, `dispatch()`, and `run()` in `tools/server/server-ipc.cpp`.
- Current command handling: `server_ipc_context::dispatch()`; `tool_result` is handled before `model_turn`, and ordinary commands are dispatched on independent detached threads from `run()`.
- Model-turn event emission and logical-turn loop: `server_ipc_context::dispatch_model_turn()`; its local `emit_event` writes `turn_event` frames correlated to the original model-turn request ID.
- Tool result pending state: `pending_turns`, `begin_turn()`, `register_tool_calls()`, `wait_for_tool_results()`, and `end_turn()`; these use `turn_mutex` and `turn_condition`.
- Serialized frame writes: `server_ipc_context::write_frame()` uses the existing write mutex.
- Cancellation and shutdown: `run_control()` records cancelled outer request IDs and notifies `turn_condition`; `stop()` and `run()` set `stopping` and notify waiters; `dispatch_model_turn()` checks cancellation/peer closure through its `should_stop` callback and cleanup guard.
- Worker teardown: `run()` waits for detached dispatchers to finish after terminating the server context. The cancellation descriptor is separate from the framed command channel.

**Python insertion points**
- Pending request model and reader state: `_PendingRequest`, `WorkerIPCClient.__init__()`, and `request()` in `vramd/worker/ipc.py`.
- Reader thread: `_reader_loop()` calls `_dispatch_response()` directly on the dedicated reader thread.
- Event routing: `_dispatch_response()` validates `turn_event` and invokes `pending.on_turn_event(dict(data))` synchronously. Its currently accepted event types are `status`, `text_delta`, `reasoning_delta`, and `tool_call`.
- Model-turn entry: `request_model_turn()` registers the existing turn callback through `request()`.
- Backend bridge: `LlamaCppBackend.run_model_turn()` wraps the callback for tracing and calls `WorkerIPCClient.request_model_turn()`; `submit_tool_result()` independently calls `send_tool_result()`.
- Worker owner: `WorkerProcess.run_model_turn()` delegates to the backend. `WorkerProcess.stop()` asks the backend to shut down, then closes the IPC channels. There is currently no Context executor or Context callback lifecycle on WorkerProcess.

**Confirmed transport behavior**
1. Python request IDs are monotonically allocated and each `_PendingRequest` is stored independently in `_pending`. Multiple requests can be outstanding concurrently.
2. Python response frames are correlated by their outer `id`. The reader dispatches event callbacks synchronously; callback work therefore must remain enqueue-only.
3. Python `_write_frame()` serializes frame writes with `_write_lock`. `_abort()` marks the client closed, clears pending requests, wakes their waiters, and closes both the main and cancellation sockets.
4. Native `run()` reads framed requests and dispatches ordinary commands on independent detached threads. `write_frame()` serializes response/event frames with `write_mutex`.
5. Native `tool_result` is accepted on a separate command-dispatch thread while `dispatch_model_turn()` waits on `turn_condition`. Context reply commands can use the same concurrent-command pattern but must have their own pending map and condition/state, not reuse `pending_turns`.
6. Native cancellation is keyed by the original outer request ID. Cancellation/shutdown/peer-close paths already notify the Tool condition; a new Context condition must receive equivalent notifications.
7. Native model-turn events already carry the original outer request ID and logical `turn_id`; `emit_event` assigns a monotonically increasing per-turn `sequence`. Context event routing can therefore preserve the outer ID without changing public turn-event payloads.

**Public callback decision**
The current public callback is used by Manager to relay user-facing status, content, reasoning, and Tool-call events. Keep its accepted event set and behavior unchanged. Context event types must be recognized as a separate internal event class and delivered to a distinct callback. The callback executes on the reader thread and must only enqueue; all Context processing and reply submission happen elsewhere.

**Task Group A checkpoint**
Source mapping is current. No implementation assumptions were taken from prior notes without checking the current branch revisions. No production code was changed.


### Task Group B implementation record

Implemented in the custom llama.cpp fork, branch `bettervramd-vmm`:
- `tools/server/server-ipc.h`: added the native Context gate type, pending-operation record, separate pending map/condition variable, and registration/wait API for the later model-turn event integration.
- `tools/server/server-ipc.cpp`: added `context_prepared` and `context_decision` command parsing; validates the full correlation tuple, tagged outcome/decision, required messages/provenance arrays, and the defined typed failure codes.
- Native pending Context operations are separate from `pending_turns`/Tool results. Operations are keyed by original model-turn request ID and stage/gate; both prepare and validate can exist sequentially for the same stage.
- Reply validation checks active originating request, turn/stage/sequence/revision, and expected gate. Duplicate replies are rejected even after the waiter consumes the first reply, until the logical turn is cleaned up.
- Accepted replies return a normal correlated acknowledgement. Rejections return a correlated structured IPC error. Frame writes continue through the existing serialized `write_frame()` path.
- Added no-timeout wait support and wake notifications for cancellation, shutdown, peer disconnect, and turn teardown. The model-turn event emitter/route gate is not connected in this task group.

**Source commits:** `23b7c8f2de794bb70adb3f4b4fab806a12b09e3e`, `6112581de253f2afae084b67cba79b1c6add3d43`, `414a9002a36ed773574a263c76cc7f35c80db7e8`, `30e73a9361730002e96124eb3aac66f5479c05e3`, `d741bb2183425e5e27da3689fdd90929fbe93112`, `30391c6d32aaf6ff0be645128673a3864e3b8d05`, `7b0ad96fd4bb492039831db9e7ed0607945ba0a6`, `8ff1b4f9653b23f7e7a9e42a7b36a8941354333f`, `e87c7cbdf7f003b2ea42bcf4eccf81f9ef056090`, `5d352b47dde32f091bf88623c3b93aa7da4908b8`, `3200546e05e3dbb9e9a5d98f60b207f3d6bce89c`.

**Validation status:** Source-reviewed only. No build or tests were run. Focused tests remain in Task Group F; user runtime/build validation remains separately controlled.


### Task Groups C and D implementation record

**C. Python event dispatch**
- `WorkerIPCClient._PendingRequest` now has a distinct `on_context_event` callback.
- `WorkerIPCClient.request()` and `request_model_turn()` carry the callback with the original outer request ID supplied by `_dispatch_response()`.
- `_dispatch_response()` validates `context_prepare` and `context_validate` envelopes and invokes only the internal Context callback for those event types. They are not forwarded to `on_turn_event`.
- The existing public callback's accepted event types and behavior remain unchanged.
- The callback is invoked synchronously on the reader thread by design; its concrete WorkerProcess implementation must enqueue only. That queue-only callback is part of Task Group E, not yet present.

**D. Correlated reply submission**
- Added `send_context_prepared()` and `send_context_decision()` to WorkerIPCClient. Each uses the existing multiplexed request registry and an independent outer request ID, with no arbitrary timeout.
- Python validates the complete correlation payload before sending and verifies that the accepted acknowledgement echoes the full tuple.
- LlamaCppBackend and WorkerProcess expose separate Context reply methods. Tool-result submission remains unchanged.
- Native success acknowledgements now echo `model_turn_request_id`, `turn_id`, `stage_id`, `stage_sequence`, and `candidate_revision`, allowing Python to reject mismatched/late acknowledgements.

**Source commits:** betterVRAMd `a3c568b680e266318e72ceb987c9e75f3fdbe7c3`, `e40fc1f4d6378bd3ec22a4d15202213cacae0f0d`, `31c735032b1581c8ec2bd6adb1587e88d062f1fc`, `811ea1b45551295e2e89b701fdcc79de4e32bcc7`, `c8c80bb34b36e990574cc36e203a4c0809e63ba0`, `6bfa9c942eb129605e3ed1e9a422d9db1c4018d0`; llama.cpp `e87c7cbdf7f003b2ea42bcf4eccf81f9ef056090`.

**Validation status:** Source-reviewed only. No tests or builds were run. Task Group E will supply the actual queue-only WorkerProcess callback and supervise outstanding Context events.


### Task Group E implementation record

- Added `vramd/worker/context_executor.py` with a dedicated condition-driven executor thread, a bounded work queue, and a non-blocking overflow lane. The IPC callback only validates the event key and enqueues it; queue saturation becomes a typed `context_internal_error` reply.
- The executor owns accepted-event correlation records and a single-reply claim, preventing a concurrent shutdown failure reply and a late handler result from answering the same native gate twice.
- A configured handler returns outcome fields; the executor adds the immutable correlation tuple and submits through the distinct WorkerProcess reply methods. Until a Context policy handler is injected by a later slice, events fail explicitly with `context_internal_error` rather than leaving native waits stranded.
- Unexpected handler/executor failures are converted to typed failures when possible. If a reply cannot be delivered or acknowledged, the Worker closes the IPC peer channel so native waiters are released through disconnect handling.
- WorkerProcess starts the executor only after the backend readiness handshake, owns its lifecycle, and passes its enqueue-only callback to the backend for each model turn.
- Worker shutdown stops intake and attempts `worker_stopping` replies before native IPC shutdown, then joins the executor after channel closure. No Context wait timeout or polling timer was introduced.
- The persistence/service adapter and actual Context preparation/validation policy remain deliberately outside P8.4.1.

**Source commits:** `d6a9cfd842193120729550eb2755c75a83d7d397`, `5558baff61454a8af003629141bc1a21e148792a`, `506e50569b26493d791c746aed0556a80bc1925f`, `108821ea14e9009250557c82d50e5a8ae7f9953e`, `d4dc02f67f1b1918d7b41e7e3a639bd8da8942f6`.

**Validation status:** Source-reviewed only. No tests or builds were run. Focused test coverage remains Task Group F.


### Task Group F test work (not executed)

Added focused mock-only Python coverage:
- `tests/test_context_ipc_transport.py`: prepare/decision command round trips while `model_turn` remains pending; original request-ID delivery to the internal callback; public status events remain on the public callback; full acknowledgement correlation; mismatched acknowledgement rejection; native structured rejection without losing the IPC channel; reader responsiveness while the Context handler is deliberately blocked on the separate executor thread; peer-disconnect wake of Python reply waiters; and cancellation-channel preservation of the original model-turn request ID while a Context event is pending.
- `tests/test_context_event_executor.py`: off-reader-thread execution, immutable correlation propagation, queue saturation failure, shutdown `worker_stopping` resolution with duplicate-send prevention, and handler exception conversion to `context_internal_error`.
- Updated `tests/test_worker_turn_dispatch.py` for WorkerProcess-owned Context callback dispatch.

The native Context pending state is visibly separate in C++ (`pending_context_operations`, `context_mutex`, `context_condition`) from Tool state (`pending_turns`, `turn_mutex`, `turn_condition`). It is keyed by original request, stage, gate, and candidate revision so a stage can retain duplicate-detection state for prior revisions while accepting the next candidate revision.

**Native test coverage added:** `tests/test-server-ipc.cpp` now exercises:
- A stale originating model-turn request ID.
- Wrong stage, wrong stage sequence, wrong candidate revision, and wrong gate rejection.
- Duplicate reply rejection after the first reply has been accepted.
- Successful native `context_decision` and `context_prepared` reply acceptance and waiter delivery.
- Native Context condition-variable wake on cancellation and peer disconnect.

The existing CMake registration was confirmed in `tools/server/CMakeLists.txt`: `test-server-ipc` is already built and registered as a `behavior` test when native server tests are enabled. No CMake change was necessary.

**Task Group F review:** Python tests cover the reader/executor boundary, acknowledgement correlation, queue saturation, shutdown, failure conversion, disconnect, and cancellation identity. Native tests now cover the C++ command parser, pending-operation correlation, duplicate protection, and cancellation/disconnect wake paths. The native test executable has now been built and executed successfully by the user; compile/runtime correctness for this focused target is established.

**Execution record:** the assistant did not run tests, builds, model loads, inference, benchmarks, or hardware checks. The user ran the focused native build and test and reported success.


**Additional Task F commits:** `80bccb20c54681dc5337bb7ce9a53e64195dda89`, `eb6430211120c2c3d4ca4d61e923b377e55c4e37`, `f66ef1ce4186d33f6788643385e78aab5ea5b73f`, `5c07681a3156ef00543304719c948bae11f2a659`, `f70a9af422a3591abfe72edd0ce69a825071d3af`, `2a791d1c03d79500a50ee2500b9121a857140577`, `2c4276a4108779a76be7ba731417a69da38236fa`, `b76b99f8ffd333e05039e20fb6303f959da4e0f3`, `1960bc287a638c159defb79d62a4e6a8cbff69bd`, `e019388eec5fb3e844643cae06fd0f8a9142f7b9`, `b4017f383566e55b32d3a56ea1e2f66e8f644d31`. `docs/worker-ipc.md` status was also updated in `a238c91656f33174d14ac469aa436ef5995ce213` to distinguish implemented reply transport from not-yet-emitted Context events.

**Latest test additions:** `a5613d0d2936d522970c8659024e868ede85b15d`, `d79cf3b1cf25a3010c44ebad8e8ad7a7c2330942`.


### Task Group F native verification addition

- Added native cases in `tests/test-server-ipc.cpp` for stale request IDs, wrong stage, wrong sequence, wrong revision, wrong gate, duplicate replies, valid prepare/decision replies, cancellation wake, and peer-disconnect wake.
- The tests drive the real IPC dispatcher over the existing socketpair fixture while a real `model_turn` request is active, then register a Context operation against that request. This exercises the command parser and pending-operation map rather than calling a test-only parser.
- Confirmed `test-server-ipc` is already registered by `tools/server/CMakeLists.txt` under the `behavior` label; no CMake edit was required.
- Native test source commits: `df94296fe2b2d600436e17ba230171f63e8289ae`, `64ff0a023ee0e1e09c2d35b51aeda8d099fae35b`, `34e36cc700406ecc828974d6fd2b0a270804e691`.
- **Not executed:** no CMake configure/build or native test run was performed. User verification remains outstanding.


### Task Group F native verification result

- User ran `cmake --build build-cuda --target test-server-ipc -j2` successfully; the executable linked.
- User ran `ctest --test-dir build-cuda -R '^test-server-ipc$' --output-on-failure` successfully.
- Result: `1/1` test passed, `0` failed; `test-server-ipc` completed in `2.76 sec` (total CTest time `2.78 sec`).
- This closes the focused native build/runtime verification for P8.4.1. No broader suite or inference validation is implied.
