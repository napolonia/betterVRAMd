# P6 Architecture Addendum: Worker-Owned Model Turn

**Status:** Core Worker-owned Tool architecture and the revised Section E live end-to-end model campaign are complete and user-accepted for the tested native llama.cpp models/scenarios. Focused automated tests cover native IPC, Toolbox dispatch/approval handoff, Scheduler ownership, event correlation, and client transport. A single combined automated native Worker-to-Toolbox-to-Worker regression remains optional follow-up, not an acceptance prerequisite. Qwen Coder native Tool-call compatibility remains model-specific/open; the tested Qwen3-VL repeated-call and multi-call reruns passed.  
**Branch:** `vmm-sleep-wake`  
**Purpose:** Preserve the agreed ownership boundary for model inference, Tool round-trips, streaming, and Sleep/Wake so subsequent P6 slices do not continue patching the current split lifecycle.

## Working rule: verify before reusing existing implementation

**Do not assume the previous implementation is correct. Verify it against the agreed architecture and required behavior before moving it forward, updating it, building on it, or treating it as complete.**

Existing code is evidence of what was implemented, not evidence that the requirement was correctly implemented. The current work is a correction and, where necessary, a remake of behavior that was previously implemented in a different way and did not work as intended.

For every addendum task:

- [ ] Read and understand the current code path and its actual runtime responsibility.
- [ ] Compare the behavior and ownership against this addendum, not merely against existing code or earlier design notes.
- [ ] Identify whether the existing implementation genuinely satisfies the requirement.
- [ ] If it does not, correct or replace it rather than preserving it just because it already exists.
- [ ] Verify the resulting behavior with focused tests and, where required, real-model acceptance before marking the task complete or building the next task on top of it.

Do not justify an architectural mismatch on the grounds that the code already exists. Do not treat earlier implementation decisions, tests, or documentation as proof that the intended behavior is working. The agreed architecture and demonstrated behavior are the source of truth.

## 1. Core decision

The Worker owns the complete model turn.

The Worker is the process that owns the loaded model (currently the llama.cpp worker process). When it receives a message to process, it starts inference, streams progress and output, handles any Tool-call round-trips, waits while the user decides whether a Tool call is allowed, feeds the Tool outcome back into the same model turn, and continues until the model produces its final answer or the turn otherwise ends.

A Tool call is **not** the end of the model turn. An approval wait is **not** the end of the model turn. The model must receive the Tool outcome and get the opportunity to continue.

## 2. Component responsibilities

### Manager

- Receives user messages from the WebUI, CLI, or another application interface.
- Submits the request to the Scheduler.
- Handles application-level coordination.
- Does not own the iterative inference/Tool-call loop.

### Scheduler

- Owns the request queue and dispatch/scheduling decisions.
- Selects the appropriate Worker and asks it to process work.
- Tracks whether the Worker has completed the logical message turn.
- After completion, checks whether more messages are queued:
  - If work remains, dispatch the next message to the appropriate Worker.
  - If no work remains, request Sleep for the Worker.
- Owns the **decision** about when Sleep is appropriate. The Worker performs the actual model/process Sleep operation.

### Worker

- Owns the loaded model and its inference lifecycle.
- Starts inference when dispatched a message.
- Streams inference activity and generated output.
- Detects structured Tool calls returned by the model.
- Requests Tool execution from the separate Toolbox.
- Remains in the same logical model turn while waiting for the user's Allow/Not Allow decision.
- Receives the Tool result, including a Tool-level failure result, and feeds it back to the model.
- Continues inference, including further Tool calls, until a final answer is produced or the turn otherwise terminates.
- Reports logical-turn completion to the Scheduler.
- Implements the actual Sleep/Wake operations when instructed by the Scheduler.

### Toolbox

- Runs separately from the model Worker.
- Receives Tool execution requests from the Worker.
- Handles the Allow/Not Allow approval interaction through the application-facing approval path.
- Executes an allowed Tool and returns its result to the Worker.
- Returns Tool-level failures as results for the model to process. A Tool failure is not, by itself, an application/inference-turn failure.

### WebUI / CLI / API boundary

- Delivers user messages into the Manager.
- Displays the stream and approval request to the user.
- Relays the user's Allow/Not Allow decision to the pending Tool operation.
- Does not own or independently orchestrate the model's iterative inference loop.

The application boundary may transport events and approval decisions, but that transport role must not make it the owner of the model turn.

## 3. Intended end-to-end flow

1. User sends a message through WebUI or CLI.
2. Manager submits it to the Scheduler.
3. Scheduler selects the Worker that owns the target model and dispatches the message.
4. Worker starts inference and streams what is happening.
5. If the model requests a Tool, Worker sends the request to the Toolbox.
6. The user is shown Allow / Not Allow. Worker remains in the same logical turn while the decision is pending.
7. Toolbox executes the Tool if allowed, or returns the denial outcome if not allowed.
8. Toolbox returns the outcome to Worker.
9. Worker supplies that outcome to the model and resumes inference.
10. Steps 5–9 repeat as needed for additional Tool calls.
11. Worker streams the model's final answer and reports the logical turn complete.
12. Scheduler checks its queue:
    - No queued messages: Scheduler tells Worker to Sleep.
    - Queued messages: Scheduler dispatches the next message and the Worker continues working.

## 4. Sleep/Wake ownership

The distinction is explicit:

- **Scheduler owns the policy/decision:** whether the Worker should Sleep or continue, based on logical-turn completion and queue state.
- **Worker owns the mechanism:** it performs the actual Sleep/Wake operation on the model-owning process.

Sleep must not be triggered merely because one inference round returned a Tool call, because approval is pending, or because a Tool is executing. Those are intermediate states inside one logical model turn.

The expected normal lifecycle is: dispatch/wake as needed → complete the full logical turn (including Tool round-trips) → Scheduler checks all queued and active work for the Worker → Sleep only when no work remains.

There are exactly four application-level situations that require model Sleep:

1. **Normal drained inference:** after inference/logical-turn work stops, the Scheduler confirms that no queued or active work remains for that Worker, then directs Sleep. A queued Tool continuation, approval wait, another inference request, or any other queued work for that Worker keeps it awake.
2. **Explicit model management:** an explicit WebUI/API Sleep request is coordinated by Manager and executed by the model-owning Worker. An explicit Wake request is likewise coordinated by Manager and executed by the Worker. These user-directed actions are separate from automatic Scheduler policy.
3. **Inference failure or unexpected stop:** once work on the affected Worker has stopped and concurrent work has safely drained, failure handling must leave a healthy retained model asleep. If the Worker is unhealthy, quarantined, or cannot accept Sleep, do not pretend Sleep succeeded; perform the existing safe worker teardown/recovery path instead. A failure in one request must not Sleep a Worker still serving sibling work.
4. **Application exit:** when the existing shutdown setting that governs Sleep-on-exit is enabled, orderly application shutdown must request Sleep for every healthy retained model before worker teardown. When disabled, preserve the configured shutdown behavior. Reuse the existing setting if it expresses this behavior; do not introduce a duplicate flag.

**Ownership remains unchanged across all four situations:** Scheduler decides automatic post-work Sleep; Manager coordinates explicit UI/API actions, failure cleanup, and application shutdown; the Worker performs the actual Sleep/Wake operation. Lifecycle may remain the Manager's implementation service for explicit management and recovery, but it must not independently override Scheduler policy for normal queued work.

## 5. Current implementation divergence to resolve

The current code path splits one logical model turn across components:

- `vramd/core/manager.py` dispatches individual inference rounds through the backend and receives inference results.
- `vramd/api/server.py` currently owns the iterative Tool-call loop, invokes the plugin runtime, handles approval continuation, and submits follow-up inference rounds.
- `vramd/core/scheduler.py` owns queueing and request scheduling but does not own the complete model-turn lifecycle.
- `vramd/inference/llama_cpp.py` communicates with the separate model-owning Worker process over IPC; the Worker performs model operations, including actual Sleep/Wake commands.

This split is not the agreed target. In particular, the API server's ownership of the iterative Tool loop and the Manager's per-round inference dispatch fragment the logical model turn. The Sleep/Wake behavior must be reconciled with the Scheduler-owned queue/completion lifecycle rather than patched as an isolated symptom.

## 6. Implementation direction

The model-owning Worker is currently the separate native `napolonia/llama.cpp` process. Therefore, implementing the Worker responsibilities in this addendum requires changes in that native repository as well as in betterVRAMd's Python IPC/backend and application transport. The native fork is part of this architecture's implementation, not a change to the architecture or a move of Tool execution into llama.cpp. llama.cpp owns inference rounds and continuation; betterVRAMd's separate Toolbox still executes Tools and returns outcomes through IPC.


Refactor the boundary so the Worker owns the complete inference turn and Tool-result continuation. The Toolbox remains a separate execution service. The application/API layer remains responsible for presenting streams and approval prompts and relaying the user's decision, but it must provide the Worker with the Tool outcome rather than taking ownership of the inference loop.

The Worker-to-Toolbox request/result and approval relay contract must be designed as part of that refactor. Do not assume the Worker can directly call API-server functions; define the actual IPC/event boundary required to preserve streaming and approval.

The Scheduler must receive a clear logical-turn completion signal, then make the queue/Sleep decision described above.

## 7. Explicit constraints for this work

- Do not add timeouts to Tool execution, approval waits, or model continuation.
- Do not add new limits or security work as part of this architectural correction.
- Do not treat a Tool call or approval pause as completion of the model turn.
- Do not move Sleep policy into the Worker. Scheduler decides; Worker performs.
- Keep the implementation focused on restoring the agreed ownership model and correct Sleep-after-queue behavior.

## 8. Acceptance criteria

- A user message is dispatched through Manager → Scheduler → model-owning Worker.
- Worker owns inference, streaming, Tool-call detection, Tool-result handoff, and all follow-up inference rounds for that logical turn.
- The model remains active while a Tool approval is pending.
- Allow and Not Allow both produce an outcome returned to the same model turn.
- A Tool execution failure is returned to the model as a Tool result so the model can continue.
- Multiple Tool calls in one logical turn work without creating duplicate assistant turns or losing the model continuation.
- Worker reports completion only after the logical turn is complete, not after an intermediate inference round.
- Scheduler checks the queue after completion.
- Scheduler requests Sleep only when no messages remain queued; otherwise it dispatches the next message.
- Actual Sleep/Wake is performed by the Worker process.


## 9. Visual architecture and flow

```mermaid
flowchart TD
    U["User: WebUI / CLI"] --> M["Manager<br/>Receive message and submit"]
    M --> S["Scheduler<br/>Queue, select Worker, dispatch"]
    S --> W["Model Worker<br/>Owns complete logical model turn"]
    W --> I["Run inference and stream events"]
    I --> D{"Model requested a Tool?"}
    D -- "No" --> F["Stream final answer"]
    D -- "Yes" --> T["Toolbox<br/>Separate Tool execution service"]
    T --> A["Approval presented to user<br/>Allow / Not Allow"]
    A --> X{"Allowed?"}
    X -- "Allow" --> E["Execute Tool"]
    X -- "Not Allow" --> R["Create denial result"]
    E --> O["Return Tool result or Tool failure"]
    R --> O
    O --> C["Worker feeds outcome to same model turn"]
    C --> I
    F --> Z["Worker reports logical turn complete"]
    Z --> Q{"Scheduler: more messages queued?"}
    Q -- "Yes" --> N["Dispatch next message"]
    N --> W
    Q -- "No" --> SL["Scheduler requests Sleep"]
    SL --> SP["Worker performs actual model Sleep"]
```

The loop from inference through Tool execution/approval and back to inference remains inside one logical Worker-owned turn. The WebUI/API transports stream and approval events; it does not own that loop.

## 10. Implementation task checklist

Tick each item only when the implementation and its focused verification are complete. These are implementation tasks for the agreed design, not claims that the current code already satisfies them.

### A. Establish the Worker-owned turn boundary

- [x] Define the Worker command/request representing one complete logical model turn.
- [x] Define how the Worker streams tokens, reasoning/status events, Tool requests, and final completion to the application.
- [x] Define the Worker ↔ Toolbox request/result contract, including correlation of each Tool call to its originating model turn.
- [x] Define how Allow / Not Allow decisions are relayed back to the pending Worker turn.
- [x] Define Worker waiting for Tool outcomes without ending the turn or releasing the model's active state.

### B. Move the complete inference and Tool loop into the Worker

- [x] Make the Worker start inference when Scheduler dispatches a message. Slice 95 verifies the production handoff order: Scheduler claims the request and resolves its model-owned Worker, Manager performs model admission/preparation, then that selected Worker starts `run_model_turn()`. User validation passed: **1 Manager test and 2 Scheduler tests**, plus `compileall`.
- [x] Keep inference-round handling inside the Worker for the full logical turn. Implemented in native Slice 71: one `model_turn` remains open across Tool-result waits and continuation.
- [x] Move structured Tool-call detection and iterative continuation out of the API server's turn orchestration. Native Slices 70–71 implement detection and continuation; Slice 78C retires the duplicate API continuation loop for persistent chats.
- [x] Have the Worker request Tool execution from the separate Toolbox. The Worker emits correlated complete `tool_call` events; the API transports them to Toolbox.
- [x] Feed Allow outcomes back to the model as Tool results. The API relays the Toolbox outcome through the pending Worker's `tool_result` command.
- [x] Feed Not Allow outcomes back to the model as Tool results. Denial is represented as a Tool outcome and returned to the same pending turn.
- [x] Feed Tool execution failures back to the model as Tool failure results. The protocol supports the `failed` outcome and returns it to the pending turn.
- [x] Support multiple sequential Tool calls within the same logical turn. The Worker handles complete Tool-call batches and continues inference after their results.
- [x] Ensure the model produces its own final answer after Tool outcomes. The Worker returns its terminal response only after a round completes without Tool calls.
- [x] Ensure intermediate Tool-call rounds do not create duplicate or empty assistant answers. The native turn emits one terminal final message after continuation; persistent chats no longer run the API's duplicate continuation loop.

**Section B status:** Complete. The Worker-owned inference/Tool loop was validated in native Slice 71 (native `test-server-ipc`: 1/1 passed); the Scheduler-to-Worker dispatch handoff was validated in Slice 95 (**1 Manager test and 2 Scheduler tests**, plus `compileall`). Section C's WebUI transport/presentation boundary is complete. CLI submission and streaming lifecycle are verified, but full CLI Tool activity/approval interaction parity remains outside the accepted WebUI path. Section E live acceptance is complete for the tested native Worker scenarios.

### C. Keep the application boundary as transport and presentation

- [x] Keep WebUI and CLI message submission through Manager. Slice 96 verifies CLI `run` and interactive `chat` each call `VRAMDManager.run()` with the user message; the WebUI queued chat route already has `test_streaming_chat_submits_to_scheduler_and_relays_worker_events`, which verifies `manager.submit_request()` and confirms it does not use the synchronous `manager.run()` path.
- [x] Keep streaming display in the application clients. Slice 97 verifies the existing client-owned display paths: CLI `InferenceStream` renders incremental answer and reasoning events; WebUI `streaming.js` consumes SSE and forwards reasoning/content/progress/Tool activity to `app.js`; API tests verify SSE chunking and separate reasoning/answer deltas. No runtime change was needed.
- [x] Keep approval prompts and Allow / Not Allow controls in the WebUI application client.
- [x] Relay WebUI approval decisions to the pending Worker/Toolbox operation without taking over inference orchestration. Full CLI Tool approval/activity interaction remains a separate open compatibility item.
- [x] Remove or retire the API server's duplicate iterative model Tool-call loop once Worker ownership is active. Slice 78C routes persistent queued model chats through the Worker-owned turn and bypasses `_run_chat_tool_loop`; current call-site review confirms the remaining loop is used only by the deterministic Demo-model functional-test path, not by real-model inference. Slice 98 records this boundary. User validation passed: **3 Demo integration tests**, plus API server `compileall`.
- [x] Preserve conversation history, event correlation, and visible Tool status across the complete turn. Slice 99 closes a live-display gap: native Worker Tool activity now emits `running` before Toolbox dispatch and updates the same activity ID with approval/terminal status. User validation passed: **3 native API Tool-call/approval tests, 8 conversation Tool-event tests, and 64 WebUI interaction tests**; `compileall` succeeded. The conversation Tool-event test was corrected to expect the current schema version **12**. See `TOOLBOX/TOOLBOX_ARCHITECTURE.md#11-worker-owned-model-turn`.

### D. Restore Scheduler-owned queue and Sleep decisions

- [x] Ensure Manager submits messages to Scheduler rather than orchestrating individual inference rounds. Manager submission remains queue-only; Slice 81 routes the API queue consumer through the Scheduler dispatch entry point. Focused user validation passed: 29 Scheduler/Manager tests and 2 API queue-worker regression tests (31 total).
- [x] Ensure Scheduler selects the Worker for the target model and dispatches the message. Slice 82 adds Scheduler-side Worker resolution and passes the selected Worker into native model-turn dispatch; user-validated with 32 focused tests passing. Manager still owns model preparation and Wake coordination.
- [x] Provide Scheduler with an unambiguous logical-turn completion signal from Worker. Slice 83 adds a Scheduler-validated terminal report carrying the exact turn ID and final assistant response; user-validated with 34 focused tests passing.
- [x] Do not report completion when inference merely yields a Tool call. Slice 91 tightens the Scheduler's terminal-response contract to reject a completed response that still contains assistant `tool_calls`; user-validated with **5 focused tests passing** and `compileall` succeeding.
- [x] Do not report completion while approval is pending or a Tool is executing. Slice 92 verified the synchronous Worker-turn/Tool-result handoff and added Scheduler regression coverage for `awaiting_approval` and `tool_executing`. User validation passed: Scheduler **1 passed**; API approval handoff **2 passed**; `compileall` succeeded.
- [x] After logical-turn completion, have Scheduler inspect the queue. Slice 84 moves this inspection into Scheduler completion and returns an explicit next-action directive; user-validated with **37 focused tests passing**.
- [x] If the queue contains work, dispatch the next message without an unnecessary Sleep/Wake cycle. Slice 84 returns `dispatch_next` for retained same-model work and `sleep_then_dispatch` when the selected policy requires releasing the current model first; user-validated with **37 focused tests passing**.
- [x] If the queue is empty, have Scheduler request Worker Sleep. Slice 84 returns `sleep` only when no queued work or active model-turn lease requires retaining the Worker; user-validated with **37 focused tests passing**.
- [x] Ensure Worker performs the actual model/process Sleep and Wake operations. `WorkerProcess.sleep_model()` and `wake_model()` own the native IPC/state transitions; Slice 85 also makes `run_model_turn()` wake its own sleeping Worker before dispatch; user-validated with **5 Worker dispatch tests and 65 Sleep/Wake lifecycle tests passing**, plus a clean compile check.
- [x] Ensure no other component independently triggers Sleep at intermediate points in the logical turn. Slice 93 verified Manager/Scheduler/Lifecycle/API Sleep paths and added a regression test proving release of a Tool-turn lease cannot Sleep a Worker while its request remains RUNNING; validated with **2 manager tests, 2 Tool-loop integration tests, and compileall success**.
- [x] Verify normal inference, including non-native and native turns, sleeps only after Scheduler confirms no active or queued work remains for that Worker. Slice 94 validated: **3 Manager tests and 3 Scheduler tests passed**; `compileall` succeeded. Coverage confirms a non-native Worker stays awake for queued same-model work and Sleeps only after the final request, alongside existing native-turn and parallel-request coverage.
- [x] Verify explicit WebUI/API Sleep and Wake actions are coordinated by Manager and executed by the Worker, independently of automatic scheduling. Slice 89 adds Manager tests proving explicit Sleep delegates through Lifecycle to the model Worker, while explicit Wake uses the existing model admission/load path; neither action consults Scheduler policy. Existing API route tests cover WebUI/API entry points, and Lifecycle/Worker tests cover the actual Worker Sleep/Wake operations.
- [x] Verify inference failure/cancellation drains sibling work before Sleep; if the Worker is unhealthy, use safe teardown/recovery rather than issuing a false-success Sleep. Slice 88 user validation passed: **46 tests passed** across `tests/test_manager_parallel_inference.py` and `tests/test_scheduler_parallel.py`; `compileall` completed without errors.
- [x] Verify orderly application exit sleeps every healthy retained model when the existing Sleep-on-exit setting is enabled, and preserves behavior when disabled. Slice 90 validated: focused shutdown tests 2 passed; complete `tests/test_sleep_wake_lifecycle.py` suite 67 passed.

## Slice 88 implementation note: Sleep healthy Workers after failed batches drain

Inference failure cleanup no longer unconditionally aborts and unloads the model. The final request in the active batch first terminalizes its Scheduler request, then asks Scheduler whether failure cleanup may Sleep the model Worker. Scheduler waits until no same-model request remains RUNNING and no model-turn lease remains; queued requests do not keep a failed batch's Worker awake because later dispatch can Wake it again.

Manager checks the selected Worker and its backend health. A healthy, non-quarantined running Worker receives the actual Sleep operation directly. If the Worker is stopped, quarantined, backend-unready, health cannot be established, or Sleep itself fails, Manager uses the existing Lifecycle abort/teardown path. An earlier failing request does not Sleep or tear down a Worker while sibling requests remain active; the last sibling's terminal path performs cleanup. Calibration continues to use its separate existing cleanup path.

Focused tests cover healthy failure Sleep, unhealthy Worker teardown, parallel sibling drain, Scheduler sibling/queue policy, and model-turn lease retention. User validation passed: 46 tests across `tests/test_manager_parallel_inference.py` and `tests/test_scheduler_parallel.py`; compileall completed without errors. See TOOLBOX/TOOLBOX_ARCHITECTURE.md#11-worker-owned-model-turn.


### E. Focused verification and acceptance

- [x] Normal text message streams a final answer and then Sleeps when the queue is empty.
- [x] Tool call → Allow → Tool result → same model continues → final answer.
- [x] Tool call → Not Allow → denial result → same model continues → final answer.
- [x] Tool execution failure → failure result → same model continues.
- [x] Multiple Tool calls in one model turn complete correctly.
- [x] Worker remains active throughout the approval wait.
- [x] No duplicate assistant messages or premature “no final answer” result appears during Tool continuation.
- [x] A queued message is processed after the current logical turn without an unnecessary Sleep.
- [x] With no queued messages, Sleep occurs after the final answer, not before.
- [x] WebUI and CLI both use the same Worker-owned turn lifecycle.
- [x] Targeted automated tests cover the Worker, Toolbox, Scheduler, and API transport boundaries. Focused suites were user-validated across Slices 68–99; a single combined native Worker-to-Toolbox regression is optional follow-up.
- [x] Real-model acceptance confirms the complete flow end to end for the tested native llama.cpp path. Revised Section E Phases 0–10 are complete; Qwen3-VL Phase 5 and 6 reruns passed. Qwen Coder compatibility and model response-quality caveats remain recorded.

**Completion rule:** Check an item only after its behavior exists and the relevant focused test or real-model acceptance has passed. Keep unfinished items visible; do not mark architectural intentions as completed.

**Section E live-test status (2026-12-18):** The staged live campaign is complete. Real-model WebUI scenarios exercised the native Worker Tool path end to end, including Echo Tool execution, approval/denial, same-turn continuation, Tool-result correlation/persistence, repeated Tool use across turns, and multiple Tool calls in one turn. Qwen3-VL reruns for Phases 5 and 6 passed. Earlier Qwen Instruct failures remain historical; Qwen Coder native Tool-call compatibility remains model-specific/open. The source review identified a separate automated-coverage gap: a deterministic mock integration test spanning the same boundaries is not yet present. This does not mean the live end-to-end test was not performed. See `docs/P6_SECTION_E_LIVE_TEST_RESULTS_TEMP.md`.

## Slice 78A implementation note: authorization/runtime contract

The API's durable Tool-event adapter sits between `ActionAuthorizationService` and `PluginRuntimeService`. The authorization service still carries a legacy `timeout` keyword, but the runtime service's `invoke_action` contract intentionally accepts only the plugin, component, action, and arguments. The adapter must not forward that unrelated keyword into the runtime. The host action request remains unbounded (`timeout=None`), consistent with the agreed Worker/Tool flow and the rule against adding execution limits in this architecture correction.

Slice 78A's focused mock-model integration tests cover direct Tool execution, approval resume, ordered multi-call batches, and multi-round continuation. All must pass before treating native Worker-turn activation as validated.


## Slice 78B implementation note: persistent chat activation

Persistent queued chat requests now select the native Worker-owned logical-turn path whether or not a request-scoped Tool catalog is present. Tool definitions remain optional inputs; they no longer determine turn ownership. The separate Demo functional-test path and prompt/completion requests remain unchanged. Slice details and focused validation are recorded in `TOOLBOX/TOOLBOX_ARCHITECTURE.md#11-worker-owned-model-turn`.


## Slice 78C implementation note: retire API continuation for persistent chats

Persistent queued chats no longer enter the API server's legacy iterative model/Tool continuation loop after native Worker dispatch. The API remains the stream and Toolbox transport boundary: it relays Worker events, dispatches Toolbox requests, and returns outcomes to the pending Worker turn. The Demo functional-test path and non-queued compatibility path retain the legacy loop. See `TOOLBOX/TOOLBOX_ARCHITECTURE.md#11-worker-owned-model-turn`.


## Slice 79 implementation note: Scheduler-owned completion and Sleep decision

The Scheduler now exposes the single queue-policy decision for whether a model Worker should Sleep after its logical turn. It considers queued work for the same model, competing queued models under the configured fair policy, active sibling requests, and an active model-turn lease. Manager uses this decision when releasing an idle model and after native Worker-owned turns.

For a successful native model turn, Manager defers the Sleep operation until after the Scheduler has recorded the completed request. It then asks the Scheduler whether the Worker should Sleep and performs the requested Worker-side operation. When same-model work remains under the active scheduling policy, the Worker stays awake for the next dispatch. This keeps the Scheduler responsible for the decision and the Manager/Worker path responsible for carrying it out.
- Follow-up: `should_sleep_model()` excludes the completing request during pre-terminal cleanup, so ordinary, image, and interrupted inference retain their established Sleep behavior while still respecting active sibling requests.


## Slice 79 user validation

The focused Scheduler and Manager parallel-inference suites passed in the user's environment: **27 passed**. Slice 79 is validated. At the time of this Slice 79 checkpoint, the broader Worker-owned-turn architecture and end-to-end acceptance were still in progress; later Slices 80–99 and the revised Section E campaign closed those items.


## Slice 80 implementation progress

- Added logical-turn dispatch methods to the model-owned `WorkerProcess`: `run_model_turn` and `submit_tool_result`. Both verify that the owned process and IPC backend are active before forwarding the operation.
- Updated Manager's native-turn path to dispatch through the model's `WorkerProcess` when available, rather than calling the backend as the application-level dispatch surface. The backend remains the Worker-owned IPC transport.
- Added focused WorkerProcess dispatch tests in `tests/test_worker_turn_dispatch.py`.
- This is an incremental Worker dispatch boundary, not completion of Scheduler-owned dispatch. The Scheduler → Worker dispatch checklist remains open until the Scheduler actually selects and dispatches work without the API queue thread driving `Manager.execute_next()`.



## Slice 81 implementation note: Scheduler dispatch entry point

The Scheduler now exposes `dispatch_next()`: it claims the next request under its existing queue/model-selection policy and hands the claimed request to the registered execution callback. Manager exposes `dispatch_next()` as the application-facing entry point, supplies the model-specific execution callback, and accepts the already-claimed request without claiming it a second time. The API queue consumer now uses this entry point for production Manager instances; lightweight manager doubles retain a compatibility fallback using the legacy `execute_next()` callback signature.

This establishes the Scheduler-owned request-selection/dispatch handoff and removes the API queue consumer's direct call to `Manager.execute_next()`. It does **not** yet complete Scheduler-to-Worker ownership: Manager still performs model preparation and resolves the model-owned Worker before invoking the Worker turn. The Scheduler also does not yet receive a direct Worker completion signal or own the post-completion dispatch/Sleep lifecycle. Those remain open in Section D.

Focused coverage added for the Scheduler dispatch callback and Manager's pre-claimed execution path. User validation passed 29 Scheduler/Manager tests and 2 API queue-worker regression tests (31 total). The API compatibility fallback retains the legacy `execute_next()` callback signature. See `TOOLBOX/TOOLBOX_ARCHITECTURE.md#11-worker-owned-model-turn`.


## Slice 82 implementation note: Scheduler-selected Worker

Scheduler dispatch can now resolve the Worker associated with the selected request's model and pass that Worker alongside the claimed request to the execution callback. Lifecycle exposes the model-owned Worker lookup, Manager supplies it to Scheduler, and native model-turn dispatch uses the selected Worker rather than performing its own lookup. If the callback declines the handoff or raises before terminalizing the request, Scheduler returns the claim to QUEUED. Manager still performs model preparation and Wake coordination; direct Worker completion notification and Scheduler-owned post-completion queue/Sleep orchestration remain unfinished. User validated the focused Scheduler and Manager suites: **32 passed**. See `TOOLBOX/TOOLBOX_ARCHITECTURE.md#11-worker-owned-model-turn`.


## Slice 83 implementation note: explicit Worker logical-turn completion

The Scheduler now requires a native model-turn completion report before accepting `complete()` for that request. The report is correlated against the scheduled request's turn ID and is accepted only when the Worker response has terminal status `completed` and contains a final assistant message. Manager forwards the terminal response returned by the selected model Worker to this Scheduler contract after validating the response. Intermediate states such as `waiting_for_tool`, mismatched turn IDs, and missing final assistant messages cannot satisfy the completion requirement. Non-native inference request completion remains unchanged.

This is a first explicit completion handshake at the Worker response boundary. The Scheduler still does not autonomously drive the next dispatch or request Sleep after receiving the signal; Manager continues to perform request finalization and the current Sleep action. User validation passed: **34 tests passed** in the focused Scheduler and Manager suites. See `TOOLBOX/TOOLBOX_ARCHITECTURE.md#11-worker-owned-model-turn`.


## Slice 84 implementation note: Scheduler post-completion directive

Scheduler completion now inspects queued work after marking a native logical turn complete and stores a `post_completion_action` on the completed request. The directive is `dispatch_next` when queued work can proceed while retaining the current Worker, `sleep_then_dispatch` when queue policy requires releasing the current model before selecting the next request, `sleep` when the queue is empty and no active lease/sibling requires retention, or `keep_awake` when an active sibling or lease still needs the Worker. Manager no longer independently calls `should_sleep_model()` for successful native-turn completion; it forwards the Scheduler's Sleep directive to the model Worker. The API queue consumer's existing loop asks Scheduler for the next request after each completed dispatch. Non-native and calibration cleanup paths retain their existing behavior. Focused validation is pending. See `TOOLBOX/TOOLBOX_ARCHITECTURE.md#11-worker-owned-model-turn`.


## Slice 85 implementation note: Worker-owned Wake at turn dispatch

`WorkerProcess.run_model_turn()` now checks its own retained state and performs `wake_model()` before dispatch when the model Worker is sleeping. This keeps the final Wake action at the model-owning Worker boundary rather than relying solely on an upstream caller to remember the transition. An already-awake Worker is dispatched directly.

The existing `WorkerProcess.sleep_model()` remains the owner of the actual Sleep operation and native SLEEP IPC. The Scheduler continues to choose the post-completion action; Manager forwards the Scheduler's Sleep instruction directly to the selected Worker; LifecycleController remains responsible for model admission and recovery. Model admission and retained-worker recovery remain in LifecycleController and are not changed by this slice.

Focused tests cover sleeping-worker Wake-before-dispatch and the no-extra-Wake path for an already-awake Worker. Slice 85 user validation passed: **5 tests passed** in `tests/test_worker_turn_dispatch.py`, **65 tests passed** in the focused `tests/test_sleep_wake_lifecycle.py` selection, and `compileall` completed without errors.


## Slice 87 implementation note: Scheduler-owned Sleep for all normal inference

Successful non-native inference previously entered the lifecycle Sleep path before Scheduler completion, while native logical turns used the Scheduler's post-completion directive. This split meant normal text/image requests could Sleep without Scheduler first making the post-completion decision.

The successful-request cleanup path now retains the active Worker until Scheduler.complete() records completion and inspects the queue for both native and non-native requests. Scheduler assigns the same sleep, keep_awake, dispatch_next, or sleep_then_dispatch directive to either request type. Manager forwards a Sleep directive directly to the selected model Worker; it no longer calls the Lifecycle Sleep wrapper for successful normal inference. Native turns still require the explicit terminal Worker completion handshake. Calibration, explicit management, application shutdown, and failure cleanup remain separate paths.

Added Scheduler coverage for non-native empty-queue Sleep and queued same-model continuation, plus Manager coverage that confirms ordinary inference uses the Scheduler directive and Worker Sleep operation. User validation passed: **40 tests passed** across `tests/test_manager_parallel_inference.py` and `tests/test_scheduler_parallel.py`; `compileall` completed without errors. A follow-up also ensures KeyboardInterrupt and explicit cancellation terminalize in Scheduler before Manager forwards Sleep when no active/queued work or model-turn lease remains. The same 40-test focused suite passed after that fix. See TOOLBOX/TOOLBOX_ARCHITECTURE.md#11-worker-owned-model-turn.

## Slice 86 implementation note: Scheduler-directed Sleep executes at Worker

For successful native logical turns, Manager forwards the Scheduler's `sleep` or `sleep_then_dispatch` directive to the selected model Worker by calling its `sleep_model()` operation directly. It does not route this native-turn Sleep through `LifecycleController.sleep_model()`. The Worker owns the actual CPU/GPU Sleep mechanism and its backend IPC; Manager does not select or construct the operation.

LifecycleController's sleep wrapper remains available for existing non-native, calibration, explicit model-management, and recovery paths. Scheduler queue policy and its post-completion directives are unchanged. User validation passed: **14 tests** in `tests/test_manager_parallel_inference.py`. See `TOOLBOX/TOOLBOX_ARCHITECTURE.md#11-worker-owned-model-turn`.


## Slice 89 implementation note: explicit WebUI/API Sleep and Wake ownership

Verified the explicit model-management path separately from automatic inference scheduling:

- WebUI/API Sleep enters VRAMDManager.sleep_model(). Manager validates/resolves the model and coordinates the existing LifecycleController.sleep_model() service. Lifecycle resolves the model-owning Worker and invokes WorkerProcess.sleep_model(); existing failure recovery and retained-worker maintenance remain intact.
- WebUI/API Wake enters the existing model-load endpoint and VRAMDManager.load_model(). Manager coordinates model resolution, switching the previous active model to Sleep, resource-budget calculation, and Lifecycle model admission. Lifecycle reuses a retained Worker and invokes WorkerProcess.wake_model() when its retained configuration is reusable. An unloaded model follows the normal worker creation/load path.
- These explicit actions do not ask Scheduler to choose whether Sleep or Wake should occur. Scheduler policy remains responsible only for automatic inference queue/completion decisions.
- No ownership rewrite was needed: Lifecycle remains Manager's implementation service for explicit management and admission/recovery, while WorkerProcess owns the actual Sleep/Wake operation.

Focused Manager tests assert the explicit Sleep and Wake paths and verify they do not consult Scheduler policy. Existing API tests cover the HTTP entry points; existing Lifecycle/Worker tests cover retained Worker Sleep/Wake and recovery. User validation pending. See TOOLBOX/TOOLBOX_ARCHITECTURE.md#11-worker-owned-model-turn.


## Slice 90 implementation note: Sleep retained Workers on orderly exit

Lifecycle shutdown now uses the existing `sleep_before_unload` setting to Sleep every healthy, awake retained Worker before pool teardown, including CPU-only models. Already-asleep, stopped, and quarantined Workers are not sent Sleep; existing teardown handles them. A Sleep failure prevents teardown from proceeding, preserving retryable shutdown. When the setting is disabled, no shutdown Sleep is issued. Ordinary unload behavior is unchanged. Focused validation pending; see `TOOLBOX/TOOLBOX_ARCHITECTURE.md#11-worker-owned-model-turn`.


## Slice 94 implementation note: Scheduler-owned Sleep for normal inference

Verified that both native logical turns and ordinary non-native inference follow Scheduler's post-completion decision. Added Manager-level regression coverage proving a non-native Worker remains awake when another same-model request is queued, then Sleeps after the final request. Existing native-turn and parallel-request tests cover the corresponding native and sibling-work cases. No runtime change was needed. User validation passed: **3 Manager tests and 3 Scheduler tests**; `compileall` completed without errors. See `TOOLBOX/TOOLBOX_ARCHITECTURE.md#11-worker-owned-model-turn`.


## Slice 95 implementation note: Scheduler-to-Worker inference handoff

The Scheduler dispatch path now has focused regression coverage for the full production handoff order: Scheduler selects the model-owned Worker, Manager performs model admission/preparation, and that same Worker starts `run_model_turn()`. The test verifies request/turn correlation and confirms the fallback backend is not used for inference. No runtime change was needed. User validation passed: **1 Manager test and 2 Scheduler tests**, with `compileall` successful. Section B is now complete; end-to-end real-model acceptance remains in Section E. See `TOOLBOX/TOOLBOX_ARCHITECTURE.md#11-worker-owned-model-turn`.


## Slice 96 implementation note: CLI and WebUI submission enter Manager

Verified the two application entry paths for user chat messages. CLI `run` and interactive `chat` call `VRAMDManager.run()` with the message payload; Manager resolves the model, submits the request to Scheduler, and executes the request through its inference path. WebUI queued chat submits through `VRAMDManager.submit_request()`; the existing API regression test `test_streaming_chat_submits_to_scheduler_and_relays_worker_events` verifies Scheduler submission, request lifecycle events, and that the synchronous Manager `run()` path is not used. No runtime change was needed. Slice 96 adds explicit CLI regression assertions for both commands. User validation passed: **2 CLI tests and 1 API test**, plus `compileall`. See `TOOLBOX/TOOLBOX_ARCHITECTURE.md#11-worker-owned-model-turn`.


## Slice 97 implementation note: streaming remains client-rendered

Reviewed the CLI, API SSE, and WebUI stream-consumer paths. CLI `handle_run()` and `handle_chat()` pass event callbacks to Manager and render the received events through `InferenceStream`. The API serializes request progress, reasoning, answer, and Tool activity as SSE; the WebUI `streaming.js` parser forwards those events to the application client callbacks, while `app.js` owns the chat display. No inference or presentation responsibility needed to move. Existing coverage includes `test_cli_run_prints_incremental_output`, `test_cli_chat_prints_incremental_output_and_keeps_final_transcript`, `test_cli_chat_separates_model_emitted_reasoning_from_answer`, `test_streaming_completion_emits_sse_chunks`, `test_chat_completion_sse_keeps_reasoning_and_answer_deltas_separate`, and the `tests/test_streaming.js` SSE consumer suite. User validation pending. See `TOOLBOX/TOOLBOX_ARCHITECTURE.md#11-worker-owned-model-turn`.


## Slice 98 implementation note: API continuation loop is inactive for real-model chat

Re-reviewed the current API chat execution path rather than relying only on the Slice 78C description.

- Persistent queued real-model chat calls `_run_queued_stream()`, which dispatches the native Worker-owned logical turn.
- When that result contains Tool calls or a continuation snapshot, the real-model queued path deliberately does not invoke `_run_chat_tool_loop()`; the API only transports Worker events and Toolbox outcomes.
- The remaining `_run_chat_tool_loop()` invocation is gated to the built-in `bettervramd-demo` functional-test model. It simulates Tool round-trips without a loaded model or GPU inference.
- The ordinary non-queued `manager.run()` path does not enter the Tool loop. This corrects the older Slice 78C note that described a broader non-queued compatibility path.
- Existing integration tests cover the Demo-only loop and endpoint behavior. No runtime change is appropriate: deleting the Demo simulator would remove its dedicated functional-test path, not improve real-model ownership.

See `TOOLBOX/TOOLBOX_ARCHITECTURE.md#11-worker-owned-model-turn`.


## Slice 99 implementation note: live native Tool activity lifecycle

The native API transport now emits a `running` Tool activity before dispatching the Toolbox action, then updates the same activity ID with the approval-waiting or terminal state. This makes long-running Tool work visible immediately while preserving request, Worker turn, Tool-call, and durable Tool-event correlation. Focused user validation passed: **3 native API Tool-call/approval tests, 8 conversation Tool-event tests, and 64 WebUI interaction tests**; `compileall` succeeded. The conversation Tool-event schema test now expects database schema version **12**. See `TOOLBOX/TOOLBOX_ARCHITECTURE.md#11-worker-owned-model-turn`.


### Section E diagnostic instrumentation

The real-model acceptance path now has request-correlated debug tracing across the API Tool catalog, Manager → Worker handoff, Python → llama.cpp IPC, llama.cpp chat-completion rounds and rendered prompt, structured Tool-call parsing, Toolbox result delivery, and final Worker response. It uses the existing debug setting; debug-enabled Worker launches pass llama.cpp's `--verbose` flag and route its output to the terminal when console logging is enabled. This is diagnostic-only and does not change inference or Tool behavior. Implementation details and validation steps are maintained in `docs/P6_SECTION_E_TRACE_INSTRUMENTATION_TEMP.md`; live acceptance remains governed by the Section E plan/results files.
