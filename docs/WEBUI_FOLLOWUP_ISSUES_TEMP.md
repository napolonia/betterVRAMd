# WebUI Follow-up Issues (Temporary)

**Scope:** betterVRAMd WebUI  
**Branch:** `vmm-sleep-wake`  
**Status:** Queue-enabled chat submission is implemented and its focused automated regression suites pass; real-model browser acceptance remains pending because model loading is currently unavailable. Per-conversation drafts are implemented, automated tests pass, and browser acceptance is confirmed. Pinned chats are implemented and browser-validated. Per-chat queue activity indicators are implemented and focused automated tests pass (160 Python API tests and 31 Node tests); real scheduler-backed browser acceptance remains pending until a real model can be loaded. The built-in demo chat model is API-only and does not exercise scheduler lifecycle or queue indicators. The next active item is investigation of configured same-model parallel inference capacity.

This file records the requirements clarified after the WebUI redesign. Keep it as the source of truth while these items are investigated and implemented. Reconcile the permanent documentation and remove this temporary file when all five items are complete and validated.

## 1. Queue-enabled chat submission

**Priority:** First  
**Status:** Implementation complete; focused automated regression tests pass. Manual browser acceptance is pending.

### Problem

The application has an inference scheduler and queue, but the WebUI currently prevents users from making effective use of it:

- The composer and Send button are disabled while a response is running.
- The submit handler checks `/v1/queue` and rejects a new request if any request is running or queued, with a message that browser streaming chat requires an idle queue.
- New Chat is rejected while `chatRequestInProgress` is true.

This defeats the purpose of the queue. Users must be able to submit another prompt while inference is running, and start a new chat while another chat has a request in progress.

### Expected behaviour

- Keep the composer available during inference, so the user can prepare and submit another prompt.
- Permit submitting requests while other requests are running or queued.
- Permit creating and switching to a new chat while another chat has an in-flight request.
- Submit each request through the scheduler rather than rejecting it because the queue is non-empty.
- Preserve streaming output and route each response to the correct conversation/message, even if the user switches chats before it completes.
- Keep cancellation scoped to the correct request. Cancelling one stream must not accidentally cancel another request.
- Keep queue status accurate: running and queued counts must represent scheduler state.
- Preserve per-request model and generation settings, conversation ID, attachments and message ordering.
- Do not silently fall back to a synchronous path that bypasses the scheduler.

### Investigation before implementation

Trace the scheduler submission and worker lifecycle, the current chat completion API route, SSE/stream handling, request IDs, conversation persistence and cancellation path. Establish whether the existing scheduler can provide per-request streaming responses or whether the API needs a queue-aware streaming mechanism.

Do not solve this by merely removing disabled states or deleting the client-side idle-queue check. That would expose concurrency and response-routing bugs without actually integrating chat with the queue.

### Investigation findings and implementation progress

The current architecture has two inference paths:

- The API background queue worker calls `manager.execute_next()` and processes scheduler-owned requests.
- The streamed `/v1/chat/completions` handler previously called `manager.run()` directly. That path submitted and synchronously claimed its own request, and rejected admission whenever the scheduler already had queued or running work.

The queue worker therefore existed, but streamed WebUI chat was not using it.

Backend work completed in this branch:

- `VRAMDManager.execute_next()` exposes a request-start callback so the queue worker can associate streamed events with the request it claimed.
- Streamed completions handled by an API instance with its queue worker enabled are submitted through `manager.submit_request()`; per-request token/reasoning events are relayed from the queue worker to the matching SSE connection.
- Queued cancellation and disconnect handling are request-ID scoped. A queued persistent turn cancelled before execution is persisted as cancelled.
- Assistant outcomes are inserted after their originating user prompt, preserving transcript order when several prompts from one conversation are queued before earlier responses finish.
- A focused API regression test covers scheduler-backed SSE streaming and confirms the direct `manager.run()` path is not used for that execution mode. It now also checks that staged image files remain available while queued work executes and are cleaned up afterward.
- The WebUI now uses SSE for image chats when the browser supports streaming, allowing those requests to enter the scheduler-backed route rather than the non-streaming direct path.
- A queued request now carries the client message IDs for the context selected by the WebUI. When the scheduler claims that request, the API rebuilds its persistent conversation context from the database, so completed answers from earlier queued turns are included even if they were not available when the later prompt was submitted. Earlier turns that are still pending are not treated as completed context.
- Durable image attachments and saved Library document snapshots are resolved again when the queued request is prepared. Explicit system/developer messages from API clients are retained.
- `VRAMDManager.execute_next()` now has a preparation callback that runs after a request is claimed and before model setup. Preparation failures are recorded as request failures in the preparing phase rather than silently executing a stale prompt.
- Focused tests were added for ordered context selection, skipping unanswered earlier turns, and refreshing a queued request from persisted conversation data.
- The API now emits a request-submitted SSE event only after scheduler admission succeeds, and the WebUI SSE parser exposes that event to the chat layer. This gives the frontend a reliable point to re-enable the composer without mistaking an HTTP response start for successful queue admission.
- The WebUI now tracks each chat request independently, including its conversation ID, model, AbortController, assistant message nodes, stream buffers, scheduler request ID, and lifecycle status.
- The composer is locked only while the request is being prepared and admitted. It becomes available again as soon as the scheduler confirms submission, so another prompt can be entered while earlier work is queued or running.
- The idle-queue rejection was removed. Browser environments without Fetch streaming and AbortController now receive an explicit unsupported-browser error instead of silently falling back to the synchronous non-streaming route.
- Queue priority is included in each chat submission, alongside the model and generation settings captured for that request.
- A per-request Cancel control is attached to each in-flight assistant response. Cancelling one stream aborts only that request's connection; the API maps its disconnect to the matching scheduler request ID.
- The API now relays a scheduler-start SSE event as well as admission. The frontend distinguishes queued requests from requests actually claimed by the worker, so queued work does not make the top bar falsely report an awake model.
- New Chat and saved-conversation switching are permitted once the current submission has been accepted. Active stream message nodes are reattached to their owning conversation when it is opened again, using the persisted client message ID.
- Assistant outcomes are inserted into in-memory conversation history beside their originating user prompt, rather than appended when the response happens to finish. This preserves order when requests complete in a different order from submission.
- Regression coverage now includes assistant-outcome insertion, per-conversation request selection, independent cancellation of two request controllers, queued-versus-running cancellation state, scheduler-start SSE events, and static checks for request-scoped controls and conversation reattachment.

**Implementation status:** The request-scoped WebUI work described above has since been completed. The composer is held only during submission/admission, multiple accepted requests can remain in flight independently, and New Chat/conversation switching are supported while those requests continue. The WebUI uses the streaming route; non-streaming API chat remains a separate synchronous compatibility path. The automated checks are recorded in the acceptance checklist below. Manual browser acceptance is still pending.

### Acceptance checklist

**Implementation and automated validation**

- [x] Chat submissions use the scheduler-backed streaming path.
- [x] Each request has independent stream, cancellation, lifecycle, and message-routing state.
- [x] The composer becomes available after scheduler admission, without waiting for inference to finish.
- [x] New Chat and saved-conversation switching are supported while accepted requests remain in flight.
- [x] Assistant outcomes are routed beside their originating user turns.
- [x] Queue admission/start events distinguish queued work from running work.
- [x] Automated regression validation passed: 24/24 Node tests and 193/193 focused Python tests.

**Manual browser acceptance (pending)**

- [ ] Submit a second prompt while the first is generating. It is accepted and appears as queued.
- [ ] Submit multiple prompts while one is running. Queue counts increase and decrease as requests are processed.
- [ ] Start a new chat during an active request and submit a prompt there. Both conversations retain their own messages and receive the correct responses.
- [ ] Switch between conversations while responses are running. Streaming content remains attached to its originating conversation.
- [ ] Verify cancellation and error handling affect only the intended request.
- [ ] Verify the UI remains usable and queue counters settle at zero when all requests finish.
- [ ] Refresh during active requests and verify restoration/reconnection behaves correctly.

**Manual-test blocker:** These checks require working inference/model loading. The user currently cannot load models, so none of the manual browser checks should be marked complete until that issue is resolved and the scenarios are exercised.

## 2. Per-conversation unsent drafts

**Priority:** After queue-enabled chat  
**Status:** Implementation complete; focused automated tests pass; manual browser acceptance confirmed by the user.

### Current limitation

The WebUI already has a browser-persisted composer draft, but it uses one global draft key. It is not independently associated with each conversation.

### Expected behaviour

- Save the unsent composer text separately for each conversation.
- When switching away from a conversation, preserve its current unsent draft.
- When returning to that conversation, restore its draft.
- Give a new, not-yet-created conversation its own draft as well.
- Preserve drafts across page refreshes and browser restarts, subject to browser storage availability.
- Sending a message clears only the draft belonging to that conversation.
- Switching conversations must not overwrite one conversation's draft with another's.
- Preserve existing attachment-draft behaviour where feasible; do not silently claim image attachments are saved if browser storage cannot retain them.

### Implementation notes

Inspect and migrate the existing IndexedDB/localStorage draft mechanism rather than adding a second competing storage system. Use a stable conversation key, plus a distinct key for the unsaved New Chat composer. Handle asynchronous save/restore races when switching conversations quickly.

### Implementation progress

- Stable draft scopes were added for each saved conversation and a separate **New Chat** scope.
- The existing IndexedDB store and localStorage text fallback were reused, rather than introducing another storage system.
- The previous global IndexedDB/localStorage draft is migrated to New Chat. Legacy image data is retained unless the complete image-bearing draft is copied successfully.
- Draft saves capture their text/image snapshot and are serialized through one write queue, with storage operations scoped to the owning conversation.
- Switching to a saved conversation saves the outgoing draft and restores the destination draft after its transcript is loaded. Restore epochs and active-scope checks prevent a delayed restore from overwriting a newer conversation.
- New Chat saves the outgoing conversation draft and restores its own independent draft.
- Accepting a submitted request clears only the draft scope from which that request was submitted.
- If browser storage can persist only text and not image attachments, the UI explicitly discloses that limitation.
- Focused Node.js tests cover scope isolation, independent save/restore, per-scope clearing, legacy migration, and text-only fallback behavior.
- Local validation: `node --test tests/test_chat_context.js tests/test_streaming.js` passed **31/31** tests; `.venv/bin/python -m pytest tests/test_api_server.py -q` passed **154/154** tests.
- The user completed browser acceptance and confirmed that unsent drafts restore correctly, including the independent New Chat draft.

### Acceptance checklist

**Implementation and automated validation**

- [x] Draft storage is keyed independently by conversation, with a separate key for New Chat.
- [x] Switching conversations saves the outgoing draft and restores the incoming draft without async race corruption.
- [x] Existing IndexedDB/localStorage drafts are migrated safely without losing user content.
- [x] Text and supported image-attachment draft behavior is preserved and accurately reflects browser-storage limits.
- [x] Sending a prompt clears only the draft belonging to that conversation.
- [x] Focused automated tests cover draft isolation, switching, persistence, migration, and send/clear behavior.

**Manual browser acceptance**

- [x] Type an unsent draft in chat A, switch to chat B, then return to A. A's draft is restored.
- [x] Create drafts in A and B and verify they remain independent.
- [x] Type a draft in New Chat, navigate away and back, and verify it remains.
- [x] Refresh the page and verify drafts are restored to the matching conversations.
- [x] Send a prompt in A and verify only A's draft is cleared.

## 3. Pin chats in the sidebar

**Priority:** After per-conversation drafts  
**Status:** Complete; exact Lucide `Pin` SVG artwork and green active-state treatment are implemented. The user confirmed browser validation and reported the latest terminal run passed **156 tests** in 78.94 seconds.

### Clarification

Pins apply to **chats/conversations**, not individual messages.

The sidebar currently separates chats into **Current** and **Recent** submenus. Pinning a chat should move it into Current. The user should be able to pin or unpin a chat from its hover controls, with the pin action displayed alongside the existing delete action.

### Expected behaviour

- Each conversation can be pinned or unpinned.
- Pinning a conversation places it in the **Current** submenu.
- Unpinned conversations remain in **Recent**.
- Show a pin/unpin control when hovering a conversation row, alongside the delete control.
- The pin control should also be keyboard accessible and have an accessible label/title.
- Pinning or unpinning must not delete, duplicate, or otherwise alter the conversation or its messages.
- Pinned state must persist across refreshes and application restarts.
- Preserve the existing conversation selection and navigation behaviour.
- Do not add message-level pinning as part of this feature.

### Investigation findings and implementation progress

- Conversation metadata is already persisted in SQLite. The database schema was advanced to version 5 with a durable `pinned` boolean, defaulting to false for existing conversations through a migration.
- Pin state is included in conversation metadata and conversation-list responses. Pinned conversations sort ahead of unpinned conversations in the API result so they remain available to the sidebar even when history is paginated.
- Added a conversation `PATCH` update for `pinned`, while retaining the existing title-rename behavior. Pinning does not modify messages or conversation identity, and the pin toggle does not rewrite the chat's activity timestamp.
- The sidebar's **Current chat** shortcut was expanded into a **Current chats** group. It retains the active-chat shortcut and lists other pinned conversations there without duplicating the active conversation.
- Unpinned conversations remain in **Recent chats**. Pin/unpin controls appear beside Delete on sidebar rows, with accessible labels, titles, pressed state, and keyboard focus visibility.
- The pin control uses the exact SVG path data from Lucide's `Pin` icon (`icons/pin.svg`), rather than a hand-drawn approximation. The pinned state uses the requested green colour; the unpinned state remains neutral.
- Added database tests for persistence, ordering, unchanged message content/recency, invalid values, missing conversations, and schema migration.
- Added API tests for pin/unpin persistence and invalid input, plus a static sidebar accessibility/grouping regression test.
- Earlier focused database/API validation passed 187 tests. After the exact Lucide icon correction, the user confirmed browser validation and reported the latest focused terminal suite passed **156 tests in 78.94s**. The user confirmed all browser and terminal checks passed.

### Acceptance checklist

**Implementation and automated validation**

- [x] Pinned state is persisted durably with conversation metadata.
- [x] Pinning moves a conversation from Recent to Current; unpinning moves it back.
- [x] Pin/unpin controls are keyboard accessible and have accessible labels.
- [x] Pinning does not alter conversation identity or messages; controls are separate from conversation selection.
- [x] Focused automated database/API tests pass (187 tests).

**Manual browser acceptance (confirmed by the user)**

- [x] Pin a chat from its hover control. It moves from Recent to Current without changing its conversation ID or contents.
- [x] Unpin it. It returns to Recent.
- [x] Pinned state survives refresh.
- [x] Pin/unpin controls work with keyboard navigation and do not trigger conversation selection or deletion accidentally.
- [x] Deleting a chat continues to behave exactly as before.

## 4. Per-chat queue activity indicators

**Priority:** After pinned chats  
**Status:** Implementation committed; focused automated validation passes; real-model browser acceptance pending.

### Problem

The scheduler now accepts multiple requests across chats, but the sidebar does not show whether a conversation has work waiting or actively generating. With several chats in flight, users need a quick way to see which chats are queued and which one is currently using the inference worker.

### Expected behaviour

- Show a compact **queued** indicator (for example, a clock) beside a conversation when it has one or more requests accepted by the scheduler but not yet claimed for execution.
- Show a distinct **working** indicator (for example, an animated spinner) when that conversation has a request actively executing.
- Keep idle conversations visually clean, with no activity indicator.
- Apply indicators consistently to the Current chats group (including pinned chats) and Recent chats.
- If a conversation has multiple outstanding requests, show **working** when at least one request is running; otherwise show **queued** while one or more requests remain queued.
- Update indicators as requests are admitted, claimed by the worker, completed, failed, or cancelled. Do not rely only on whether a browser SSE connection is open.
- Keep the indicators correct when the user switches conversations, starts New Chat, or reloads the WebUI.
- Keep accessibility in mind: indicators need meaningful accessible labels, and animation must respect reduced-motion preferences.

### Investigation notes

- Reuse authoritative scheduler/request lifecycle state and the existing request-submitted/request-started/completion/failure/cancellation events wherever possible. Avoid creating a second independent activity-state tracker that can drift from scheduler state.
- Determine how the sidebar can obtain an initial snapshot of outstanding requests and receive subsequent changes. Consider page reloads, disconnected streams, and multiple requests belonging to one conversation.
- Keep the presentation scoped to conversation rows; do not confuse queued activity with the global model-awake indicator.

### Investigation findings (current branch)

- The scheduler is the authoritative source for request lifecycle state. `InferenceScheduler.list_requests()` returns snapshots containing `request_id`, `status`, and `phase`; `queued` and `running` are explicit statuses. The request dataclass itself does not contain a conversation ID.
- Persistent conversation association already exists in SQLite: each submitted user message is linked to its scheduler request ID, and `ConversationDatabase.list_pending_turns()` returns submitted user turns that do not yet have a persisted assistant outcome. Each row includes the owning `conversation_id` and `request_id`.
- The existing `GET /v1/requests` endpoint is paginated request history (default 50, maximum 200), so it is not a reliable sidebar activity snapshot. It also does not join scheduler requests to their conversation IDs.
- The API already exposes global queue counts at `GET /v1/queue`. The WebUI polls that endpoint every 2 seconds in `refreshTopbar()`, while the broader monitoring refresh runs every 5 seconds.
- Per-request SSE events (`request_submitted` and `request_started`) are delivered to the submitting browser connection. They are not a broadcast channel for all sidebar rows, and therefore cannot alone restore state after switching chats or refreshing the page.
- Proposed approach: add a small conversation-activity snapshot endpoint that joins the durable pending-turn rows to the scheduler's current request snapshots, returning per-conversation queued/running counts. Poll it alongside the existing 2-second queue refresh, then render the sidebar state from that snapshot. This keeps the scheduler authoritative, supports reloads and disconnected streams, and avoids a second mutable activity tracker.
- Derivation rule: for each conversation, show **working** if one or more linked requests are running; otherwise show **queued** if one or more are queued; otherwise show no indicator. This naturally handles multiple outstanding requests and gives working precedence.
- Terminal requests should not display activity. Their pending database turn is expected to be persisted into an assistant outcome and disappear from `list_pending_turns()`; if a request is missing from the runtime snapshot, do not invent a status for it.


### Implementation progress

- Added `GET /v1/conversations/activity`, which joins durable pending user turns (conversation ID plus scheduler request ID) to live scheduler request snapshots. It returns per-conversation queued/running counts and a derived status; terminal or unresolvable requests do not create an activity indicator.
- The endpoint intentionally does not rely on the paginated `/v1/requests` history endpoint, and it does not add a second mutable activity-state store.
- The WebUI polls the activity snapshot alongside the existing 2-second queue refresh. Sidebar rows in both Current and Recent render a clock for queued work and a spinner for running work; working takes precedence when a chat has both.
- Indicators expose accessible labels and titles. Spinner animation is disabled under `prefers-reduced-motion: reduce`.
- Added API coverage for multiple requests in one conversation, multiple conversations, working-over-queued precedence, and ignoring terminal requests, plus static accessibility/reduced-motion checks.
- Code is committed, but no local test or browser result is claimed yet. The user should run the focused test suite and inspect the sidebar before the checklist is accepted.
- The built-in `bettervramd-demo` chat model deliberately bypasses the scheduler, so it cannot produce genuine queued/working sidebar activity. Use scheduler-backed inference to validate those indicators; do not treat demo chat as an activity-indicator test.

### Acceptance checklist

**Implementation and automated validation**

- [x] Sidebar rows derive queued/working/idle state from authoritative request lifecycle data.
- [x] Working takes precedence over queued when a conversation has both running and waiting requests.
- [x] State updates on admission, start, completion, failure, and cancellation through the 2-second authoritative snapshot poll.
- [x] Initial state is restored after page load/refresh from the durable pending-turn association and scheduler snapshot.
- [x] Indicators are accessible and respect reduced-motion preferences.
- [x] Automated tests cover multiple requests, multiple conversations, and lifecycle transitions. Local validation: `.venv/bin/python -m pytest tests/test_api_server.py -q` passed **160/160**; `node --test tests/test_chat_context.js tests/test_streaming.js` passed **31/31**; `node --check vramd/web/app.js` completed cleanly.

**Manual browser acceptance (pending real-model validation)**

The API-only demo model bypasses the scheduler and does not exercise real queued/working lifecycle transitions. Its composer-clearing timing is not representative of the scheduler-backed path. The following checks require a real model and remain pending.

- [ ] Submit a request and verify its chat shows the queued indicator before execution starts.
- [ ] Verify the indicator changes to working when inference begins.
- [ ] Queue another request for the same chat and verify working remains visible while one request runs.
- [ ] Queue requests in different chats and verify each row shows its own state.
- [ ] Verify indicators disappear after completion, failure, and cancellation.
- [ ] Switch chats and refresh during queued/running work; indicators remain accurate.

## 5. Use configured parallel capacity for same-model inference

**Priority:** After per-chat activity indicators  
**Status:** Investigation required; no scheduler concurrency changes started.

### Current behaviour confirmed from the implementation

- `InferenceScheduler.next_request()` explicitly refuses to claim another request whenever any request is already in `RUNNING` state. This enforces one running request globally, not merely one awake model.
- The API queue worker is a single consumer and calls `manager.execute_next()` serially.
- `VRAMDManager.execute_next()` holds the manager-wide `_operation_lock` across preparation, generation, and cleanup, so concurrent calls cannot currently progress in parallel even if the scheduler began claiming multiple requests.
- The manager tracks only one active cancellation request/callback, which is incompatible with independently cancelling multiple concurrent generations.
- `WorkerPool.execution()` is a pool-wide serialization gate. The configuration also constrains `max_workers` to exactly one; this is distinct from llama.cpp's per-server `--parallel` slot count.
- The model worker configuration already includes `worker_max_parallel_requests`, and model admission estimates accept a `parallel_requests` value. The worker launch command passes this value to llama.cpp as `--parallel`, and the estimator has a parallel-request input for context/KV sizing. However, the current scheduler/queue-worker execution path does not use that capacity to run multiple requests concurrently.
- `threads` configures worker CPU threading; it is not itself a count of simultaneous inference requests.
- `VRAMDManager.execute_next()` switches/prepares the requested model before inference and currently requests model sleep during each request's cleanup. The current serial scheduler avoids concurrent model switches by allowing only one running request and makes that per-request sleep safe.

### Intended behaviour to investigate and implement

Retain the **one-model-awake** constraint while allowing concurrent requests against that one active model, up to a safe configured parallel capacity.

- Allow up to the active model's configured parallel request/slot capacity to execute concurrently, subject to resource admission and backend support.
- Requests beyond the available slots for that same model remain queued.
- Requests for a different model remain queued while the current model has active requests.
- Do not switch or unload the active model until all its running requests have completed or been safely cancelled and cleaned up.
- Once the active model has no running requests, allow the scheduler to select the next model and switch safely.
- Preserve per-request streaming, cancellation, failure isolation, conversation ordering, and queue priority semantics.
- Ensure model-specific parallel capacity is respected when requests for different models are interleaved in the global queue. Avoid starving other models indefinitely.
- Validate actual llama.cpp/worker slot behaviour instead of assuming that setting `worker_max_parallel_requests` automatically provides safe concurrency.
- Keep CPU `threads` and parallel request slots as distinct settings with clearly documented meanings.

### Investigation findings: additional concurrency boundaries

The Python worker IPC client is explicitly single-flight: one lock owns the request/response stream, and it tracks only one active request ID/command. The C++ private IPC dispatcher is also single-threaded and calls each HTTP route handler inline, waiting for its full response (including streamed completion) before reading the next IPC command. Its cancellation channel stores one atomic cancellation request ID. Therefore, although the llama.cpp server is launched with `--parallel` and its internal task/slot scheduler supports multiple slots, the current private IPC bridge serializes requests before those slots can be used concurrently.

The C++ server's normal task queue and slot scheduler are already designed around multiple in-flight tasks, so the backend may provide the execution capability. That is not yet sufficient evidence that the custom private IPC route, streaming response framing, cancellation, and lifecycle transitions support concurrent use. The IPC transport would need request multiplexing: concurrent dispatch, response-frame serialization, per-request correlation, and independently addressable cancellation, with explicit shutdown/error semantics.

The manager also sleeps the model in each request's cleanup. Under concurrency, one request finishing must not sleep or unload the shared model while another request is still generating. Model cleanup therefore needs to become an active-model/request-count transition, not a per-request action. Model switching must wait for every request using the current model to leave generation and cleanup safely.

### Investigation required before implementation

Trace the worker process protocol and backend's parallel slot support, `worker_max_parallel_requests` configuration, model memory estimator/admission calculations, scheduler locking, request cancellation/cleanup, and model-switch lifecycle. Determine whether one worker can safely serve multiple simultaneous requests and what additional memory/context costs each parallel slot introduces. Design concurrency around the one-awake-model invariant rather than simply removing the scheduler's single-running-request guard or starting multiple queue workers. The investigation has confirmed several required changes across the scheduler, manager, Python IPC client, C++ IPC dispatcher/cancellation channel, and lifecycle cleanup. No concurrency implementation has started.

### Acceptance checklist

**Implementation and automated validation**

- [ ] Same-model requests can execute concurrently up to the validated configured capacity.
- [ ] Requests above that capacity remain queued and are admitted as slots become free.
- [ ] Requests for other models cannot trigger a model switch while any request for the active model is running or cleaning up.
- [ ] Model switching occurs only after all active requests for the current model are safely finished.
- [ ] Per-request streaming, cancellation, errors, and conversation association remain isolated under concurrency.
- [ ] Resource admission accounts for parallel context/compute memory requirements.
- [ ] Tests cover capacity limits, mixed-model queues, completion/cancellation races, and safe model switching.

**Manual/runtime acceptance**

- [ ] Run multiple chats against one model and verify simultaneous inference up to the configured capacity.
- [ ] Exceed the configured capacity and verify additional requests wait without being lost.
- [ ] Queue a different model while same-model requests are active and verify it waits until safe switching is possible.
- [ ] Verify VRAM/model state never shows two models awake simultaneously.
- [ ] Verify throughput, memory use, and stability with the target llama.cpp worker build.

## Implementation and documentation discipline

- Implement and validate these as five distinct changes, in the priority order above.
- Inspect existing architecture and tests before editing. Do not make superficial UI-only changes to queue submission.
- Add regression tests for the underlying behaviour, not only static source-text assertions.
- Keep CLI/API lifecycle and WebUI feedback consistent.
- The user performs local compilation, test execution and visual acceptance; report clearly which checks have and have not been run.
- Once all five items are complete, reconcile the permanent project documentation and delete this temporary file.
