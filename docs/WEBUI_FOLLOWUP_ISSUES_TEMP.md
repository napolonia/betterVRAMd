# WebUI Follow-up Issues (Temporary)

**Scope:** betterVRAMd WebUI  
**Branch:** `vmm-sleep-wake`  
**Status:** Queue-enabled chat, drafts, queue-panel Continue/Retry, general WebUI/resource checks, Sidebar Current/Recent behavior, favicon, History side preview, sidebar conversation rename, conversation-aware chat header, persisted message metadata, composer generation/loading indicator, selectable active-model scheduling policies, and app-style confirmation/text-entry dialogs are implemented and accepted. User-run validation and browser acceptance are recorded in the sections below. Real-runtime multi-model concurrency validation remains deferred: the earlier attempt to sleep both retained models crashed the PC and is inconclusive, not an app pass or app failure. The Settings/sidebar layout pass was accepted in-browser by the user (items 1–6); follow-up corrections for tab-scoped feedback, Registry registration feedback, Advanced disclosure visibility, and a model-directory-confined projector picker are implemented and await focused automated validation and browser acceptance.

This file records the requirements clarified after the WebUI redesign. Keep it as the source of truth while these items are investigated and implemented. Reconcile the permanent documentation and remove this temporary file when all tracked non-deferred implementation items are complete and validated.

## Remaining implementation order (reconciled 2026-12-10)

The next work is ordered as follows:

1. **Queue-panel Retry:** accepted. Continue restores and selects the linked conversation; Retry submits a new attempt, refreshes the still-open transcript on completion, and the queue drawer groups attempts by logical turn.
2. **Sidebar behaviour:** accepted. Current/Recent membership, stable selection/order, pin/delete affordances, selected green styling, and the counted collapsible Recent group are implemented, regression-tested, and confirmed in-browser. The browser-tab favicon is also confirmed visible. Preserve this accepted behavior unless a concrete regression appears.
3. **History side preview:** complete. The user confirmed the browser behavior and expanded layout, and reported the final focused regression suite passing 14/14. Preserve this accepted behavior unless a concrete regression appears.
4. **Sidebar conversation rename:** complete and accepted. Accessible Rename actions are available in Current and Recent, History/sidebar use shared handling, and title-only updates preserve conversation recency. Focused Python and Node tests and browser acceptance are confirmed.
5. **Conversation-aware chat header:** complete and accepted. Saved conversation titles, New Chat state, navigation/rename synchronization, accessible semantics, and responsive truncation are implemented and browser-confirmed; focused Node validation passed 17/17.
6. **Persisted per-message metadata:** complete and accepted. Schema v1 stores elapsed seconds, completion token count, and tokens/sec on completed assistant messages; live and restored rendering includes stats, durable message IDs, and separately labelled scheduler request IDs. Retry attempts retain per-message associations, and branch clones keep copied response metadata with fresh message IDs. User-run validation passed: 94/94 Python database/API tests, 30/30 Node streaming/WebUI tests, and both JavaScript syntax checks. The user confirmed the details appear in-browser and are saved.
7. **Selectable model scheduling policy:** implemented as `scheduler.model_selection_policy` (`drain_active` or `fair`), defaulting to `drain_active`. Drain mode retains the active model and replenishes its parallel slots until its queued work is exhausted. Fair mode yields after a batch when another model is waiting, including a competitor that arrives between batches; if no other model waits, it continues the active model. The manager releases retained residency if queued work is cancelled. Deterministic scheduler and manager tests cover these transitions. User-run validation passed on 2026-12-10: 75/75 tests across `tests/test_scheduler_parallel.py` and `tests/test_manager_module_lifecycle.py`, plus `.venv/bin/python -m vramd config validate`. Live multi-model stress remains separate and deferred.

App-style confirmation dialogs remain deferred until queue/wake, navigation, Current/Recent sidebar behavior, History side-preview, conversation rename, chat-header identity, and message-metadata restoration are complete and accepted. Do not combine that later UX work with the targeted sidebar fix.


## 1. Queue-enabled chat submission

**Priority:** First  
**Status:** Implementation complete; focused automated regression tests and user browser acceptance are complete. The user reports queueing, chat switching/New Chat, cancellation/error handling, and visible queue/activity feedback all worked. Fast transitions limited detailed inspection of intermediate states.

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
- [x] Focused automated regression validation passed (24/24 Node tests and 193/193 focused Python tests at the original implementation checkpoint).
- [x] Latest full-project validation: `.venv/bin/python -m pytest -q --tb=short` passed **929/929** tests in 114.06 seconds.

**Manual browser acceptance (user-confirmed, 2026-12-10)**

- [x] Submit another prompt while inference is active and observe its queued/working state.
- [x] Submit multiple prompts and observe queue/activity indicators.
- [x] Start New Chat and switch between conversations while requests are active; the user visually confirmed correct behavior.
- [x] Exercise cancellation and error handling paths; the user reports all scenarios completed successfully.
- [x] Verify queue counters and per-chat activity icons appear and settle. The transitions were often under one second, so the user could confirm the icons appeared but could not inspect every intermediate state in detail.
- [x] Refresh/reconnection and general UI behavior were included in the user's completed checks.
- [ ] Re-run a deliberately slowed or otherwise observable queue scenario if needed; current fast transitions make detailed visual inspection difficult.

**Manual-test status:** The user reports items 1 and 2 as checked OK, including the queue/navigation and cancellation/error scenarios. All expected activity icons were visible, even during very short transitions. The scheduler-backed browser paths have therefore passed practical visual acceptance, with the caveat that transient states were difficult to inspect because work completed quickly.

### Additional live browser findings and remaining questions (2026-12-10)

- The user confirmed two-model loading and the per-model behavior tested so far. Attempting to sleep both retained models crashed the PC. This is inconclusive: it may be a host/driver/resource limitation, but it must not be attributed to the PC or the application without logs. Avoid repeating this high-risk stress test until there is a safer diagnostic path.
- **Scheduler policy decision (clarified by the user, 2026-12-10): expose both model-selection policies as a configuration setting.** `drain_active` fills the active model's available same-model parallel capacity, then keeps admitting queued requests as slots become free; only when no queued or running work remains may the model sleep and another model start. `fair` yields after the active model's current parallel batch drains when another model is waiting, then rotates model turns. `drain_active` is the committed default because model-residency changes have meaningful overhead, while `fair` remains available for users who prefer lower cross-model waiting time.
- Implementation now selects the behavior from `scheduler.model_selection_policy`. The manager retains the active model across capacity waves in drain mode, and in fair mode only while no competing model is waiting. It rechecks for a competitor before starting another batch, rotates the late-arriving competitor ahead, and releases a retained model if its remaining queued work is cancelled. Focused deterministic tests cover both scheduler policies, manager finalization, and idle cleanup.
- [x] Audit the manager/queue-worker lifecycle to ensure the worker does not initiate sleep or model switching while same-model work remains queued or running. Deterministic scheduler and manager/lifecycle coverage now exercises multiple capacity waves, competing models, fair rotation, late-arriving competitors, cancelled queued work, and the idle-release boundary. User-run focused validation passed 75/75 tests on 2026-12-10, and configuration validation passed. This validates the deterministic policy/lifecycle behavior, not live multi-model runtime stress. Do not repeat the risky real-model test that slept both retained models after the PC crash without a safer diagnostic path.
- Earlier duplicated output and conversation-ID collision fixes remain regression scenarios, especially with multiple retained models. The user reports item 3 as checked OK in the latest browser session; retain the multi-model scenario as a regression check without reopening already accepted behavior unless new evidence appears.
- The user reports general WebUI/resource checks (item 4) as checked OK.
- **Open issue: Current chats row affordances.** A pinned chat, when selected, does not receive the same menu/hover treatment as a newly created chat or a selected unpinned chat. Inspect the row rendering and active-state/menu affordances for pinned rows; selection, hover controls, and pin state should behave consistently across Current and Recent.
- **Open issue: Current chat membership and ordering.** A newly created chat should remain in **Current** and appear at the top. The preferred behavior is to make a newly created conversation pinned by default (or provide an equivalent explicit Current state) so it stays there. Merely selecting an existing Recent chat must not promote it to Current or change its ordering; it should become Current only after the user sends a prompt in that conversation. Preserve selected styling without changing the list's recency order on click.
- **Open issue: Queue panel Retry.** Selecting Retry from the queue panel currently produces an error and does not resubmit the failed prompt. It is not yet clear whether Retry is intended to be fully implemented or is still a placeholder. Trace the UI action, API contract, request persistence/context reconstruction, and scheduler submission path. Define retry semantics before implementation: retry the original failed prompt once with its original conversation, model, and generation settings, without duplicating the user turn or reusing an idempotency key that conflicts with the original request. Capture the exact error and add an end-to-end regression test.
- Do not reopen already accepted queue/navigation/cancellation behavior without a concrete regression. The remaining work above is narrower than the original browser acceptance checklist.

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

**Priority:** Second remaining implementation item, after queue-panel Retry  
**Status:** Core pin/unpin persistence and controls are implemented and previously passed browser/automated validation. New sidebar behavior gaps remain: selected pinned rows do not show consistent menu affordances, and Current membership/default pinning semantics need refinement.

### Sidebar hierarchy clarification (confirmed 2026-12-10)

- **Recent chats** should not be presented as a nested submenu.
- Place the Recent chats list under the existing **History** area/heading.
- Style the **Recent chats** heading to match **Current chats** in text size, weight, spacing, and overall visual prominence.
- Keep the existing conversation-row appearance and controls. This is a small information-hierarchy adjustment, not a row redesign.
- Preserve the Current chats section and its existing pinned/current semantics.

### Visual-preservation constraint (confirmed 2026-12-10)

The user likes the existing sidebar look and feel. Treat the remaining work as a narrow behaviour fix, not a redesign or simplification. Preserve the current layout, visual hierarchy, spacing, typography, colours, icons, hover transitions, action placement, and responsive treatment. Inspect the full row markup, relevant CSS, and event handling before editing. Do not remove, consolidate, or restyle existing affordances merely to make the implementation shorter. Keep changes limited to the specific Current/Recent membership and selected pinned-row interaction defects, with regression tests protecting the existing presentation.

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
- A newly created conversation should be kept in **Current** and appear at the top. The preferred implementation is to pin new conversations by default, unless the existing data model requires an equivalent explicit Current state.
- Selecting an existing conversation in **Recent** must not promote it to **Current** or reorder it. It becomes Current only after the user sends a prompt in that conversation; selection alone changes only the active visual treatment.
- Pinned rows must expose the same selected-row menu/hover affordances as unpinned Recent rows and the New Chat/current row. Pin state must not suppress or alter the row's action menu.
- Do not add message-level pinning as part of this feature.

### Sidebar Current/Recent implementation checklist

- [x] Current contains only explicitly pinned conversations; Recent contains all unpinned conversations, including the selected conversation.
- [x] Selecting an unpinned Recent conversation changes only its active styling and does not promote or reorder it.
- [x] A submitted prompt promotes the Recent conversation only after scheduler admission succeeds and persists the pin state.
- [x] Newly created WebUI conversations are created pinned and appear at the top of Current.
- [x] Current and Recent rows share the same selected-row styling and pin/delete controls, including keyboard-accessible labels and focus behavior.
- [x] Recent chats is placed under History rather than a nested submenu, with heading typography matching Current chats.
- [x] Conversation creation API/database accepts an explicit pinned state while retaining the unpinned default for callers that omit it.
- [x] Node and API regression tests cover Current/Recent membership, promotion timing, shared row affordances, Recent placement, and pinned creation.
- [x] User-run automated validation passes after the dataset-assertion correction and favicon addition.
- [x] User confirms the updated sidebar behavior in the browser.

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

### Additional requested behaviour: History side preview (2026-12-10)

**Status:** Implementation and browser acceptance complete. The user confirmed the preview behavior and the expanded desktop proportions. The final layout-specific automated assertion remains unverified because no test result was reported after the width adjustment.

When the user selects a conversation from the History page, open that conversation in a side preview panel while keeping the History page visible. The purpose is to let the user inspect several conversations in succession without navigating back and forth between History and the main chat page.

Expected behaviour:

- Selecting a history entry opens its conversation in a side panel; it must not navigate away from the History page or replace the main chat page.
- Selecting another history entry replaces the preview content in the same panel.
- Closing the preview returns to the unobstructed History page and preserves its scroll position and any active history filters/search.
- Do not provide an **Open in chat** action merely to inspect or preview a conversation. The preview is sufficient for browsing. Only when the user explicitly chooses to send a message should the UI take them to the main chat interface and activate that conversation; preview selection alone must never switch the main chat's active conversation.
- The preview is read-only: it must not submit prompts, alter conversation contents, change pin/current/recent membership, or otherwise mutate conversation state.
- Preserve the existing History page layout and visual language. Treat this as an additive inspection workflow, not a History redesign.
- Ensure the side panel works responsively, including an appropriate narrow-screen treatment, and has accessible open/close controls and keyboard behaviour.
- Inspect existing History rendering, conversation-loading/navigation code, and popup/panel conventions before implementation. Reuse existing message rendering where practical without coupling preview state to the active chat composer or request lifecycle.
- Add regression tests proving that previewing multiple conversations does not navigate away, mutate the active chat, or lose History scroll/filter state; test the explicit **Open in chat** action separately.

This is an additional feature request within the sidebar/History workstream. Keep it separate from the already agreed targeted Current/Recent sidebar corrections, and do not let it silently expand or redesign that task.

### History side-preview implementation checklist

- [x] Inspect the History page rendering, conversation retrieval APIs, existing message renderer, and popup/panel conventions.
- [x] Implement a side preview that opens from a History entry while leaving the History page visible.
- [x] Support replacing the preview by selecting another History entry, without leaving stale content or racing older loads.
- [x] Implement close behavior that preserves History scroll position, search, and filters.
- [x] Keep preview content read-only and isolated from the active chat composer, streaming requests, and conversation mutation paths.
- [x] Add an explicit action that takes the user to the main chat only when they choose to send a message; preview selection itself must never switch the active conversation.
- [x] Implement responsive narrow-screen behavior and accessible open/close, focus, and keyboard handling.
- [x] Add automated regression tests for preview switching, active-chat isolation, read-only behavior, History state preservation, and explicit send/navigation behavior.

### History side-preview implementation progress (2026-12-10)

- Implemented the first pass of the two-column History/preview layout, with a stacked narrow-screen layout.
- History row selection now opens a separate preview fetch/render path; it does not call `loadSavedConversation()` or update active chat state.
- Preview messages reuse the existing message renderer in a target container with read-only actions disabled. User image attachments are hydrated for preview display.
- Added a request sequence guard so switching entries or closing the panel discards stale asynchronous loads.
- Added close button and Escape handling, focus restoration, History scroll restoration, and a distinct **Send a message** action that opens the selected conversation in the main chat.
- Added focused static regression tests for these boundaries. They have not yet been run locally; the test checklist remains open until the user runs them.

### History side-preview automated validation (2026-12-10)

- [x] User ran `node --check vramd/web/app.js` successfully (no syntax errors reported).
- [x] User ran `node --test tests/test_webui_chat_interactions.js`: **14 passed, 0 failed**.
- [x] User confirmed the core preview interactions in the browser: History remains visible, preview switching works, closing preserves History state, active chat/draft remain unchanged, and the explicit send action activates the intended conversation.
- [x] User-run automated regression tests for the final width adjustment.
- [x] User confirms the expanded History/preview layout uses the available width comfortably while retaining the narrow-screen stacked layout.

### History side-preview acceptance checklist

- [x] Open a conversation preview from History and verify History remains visible.
- [x] Select several different entries and verify the same panel updates to the selected conversation.
- [x] Close the preview and verify History scroll position, search, and filters are preserved.
- [x] Verify previewing never changes the active chat or its composer/draft.
- [x] Verify previewing never changes conversation messages, pin state, or Current/Recent membership.
- [x] Verify the explicit send action navigates to the main chat and activates the intended conversation.
- [x] Verify keyboard operation, focus management, accessible labels, and narrow-screen layout.
- [x] Verify the expanded desktop layout uses available horizontal space without squeezing either column.
- [x] Run and pass the focused automated regression tests for the final layout.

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
- [x] Browser acceptance: a selected pinned chat shows the same row menu/hover affordances as a selected unpinned chat.
- [x] Browser acceptance: new conversations appear at the top of Current and remain there.
- [x] Browser acceptance: selecting a Recent chat does not promote or reorder it; sending the first prompt is what moves it into Current.
- [x] Browser acceptance: Recent chats appears under History with matching heading prominence.

## 4. Per-chat queue activity indicators

**Priority:** After pinned chats  
**Status:** Implementation and automated validation complete; user browser acceptance confirmed on 2026-12-10. The user saw the queued/working icons, although sub-second transitions made individual intermediate states difficult to inspect.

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
- Focused validation passed: `.venv/bin/python -m pytest tests/test_api_server.py -q` passed **160/160**; `node --test tests/test_chat_context.js tests/test_streaming.js` passed **31/31**; `node --check vramd/web/app.js` completed cleanly.
- The latest full-project run passed **929/929** tests in 114.06 seconds.
- The built-in `bettervramd-demo` chat model deliberately bypasses the scheduler, so it cannot produce genuine queued/working sidebar activity. Use scheduler-backed inference to validate those indicators; do not treat demo chat as an activity-indicator test.

### Acceptance checklist

**Implementation and automated validation**

- [x] Sidebar rows derive queued/working/idle state from authoritative request lifecycle data.
- [x] Working takes precedence over queued when a conversation has both running and waiting requests.
- [x] State updates on admission, start, completion, failure, and cancellation through the 2-second authoritative snapshot poll.
- [x] Initial state is restored after page load/refresh from the durable pending-turn association and scheduler snapshot.
- [x] Indicators are accessible and respect reduced-motion preferences.
- [x] Automated tests cover multiple requests, multiple conversations, and lifecycle transitions. Local validation: `.venv/bin/python -m pytest tests/test_api_server.py -q` passed **160/160**; `node --test tests/test_chat_context.js tests/test_streaming.js` passed **31/31**; `node --check vramd/web/app.js` completed cleanly.

**Manual browser acceptance (confirmed by the user)**

- [x] Submit a request and verify its chat shows the queued indicator before execution starts.
- [x] Verify the indicator changes to working when inference begins.
- [x] Queue another request for the same chat and verify working remains visible while one request runs.
- [x] Queue requests in different chats and verify each row shows its own state.
- [x] Verify indicators disappear after completion, failure, and cancellation.
- [x] Switch chats and refresh during queued/running work; indicators remain accurate.

**Observation:** The user confirmed that all expected icons appeared. Some transitions completed in under one second, so the intermediate queued/working states were difficult to inspect closely.

### Additional live browser finding: Retry action

**Status:** Backend retry submission is committed and the user confirmed the JSON-body issue is fixed. Follow-up UI/API fixes are now committed; focused local regression validation and browser acceptance are pending.

- The user selected Retry in the queue panel, received an error, and the original prompt was not resubmitted.
- The queue panel already called the retry API; this was not a placeholder. The missing integration was on the backend.
- The retry API previously re-enqueued a scheduler request without restoring the durable conversation association. The new request therefore could not be matched to the original user turn for queued-context reconstruction and assistant-outcome persistence.
- VRAMDManager.retry_request() now accepts the same pre-claim persistence hook as normal submission. The API uses it to relink the existing user message to the fresh scheduler request ID before a worker can claim the retry. If persistence fails, scheduler admission is cancelled.
- The original selected conversation context is now retained in a bounded request-context cache after execution and copied to the retry. Queued retries rebuild their selected context from the database at execution time, including durable attachment resolution, rather than relying on stale temporary image paths.
- The /v1/conversations/{id}/turns submission path now records the selected message IDs too, so its requests can also be retried with their original context.
- A retried turn reuses the original user message rather than appending a duplicate. Schema version 6 adds a durable request-to-user-message association table, allowing every attempt to remain linked to the same turn across repeated retries and application restarts. Assistant outcomes from repeated attempts are kept in chronological order immediately after that user turn and before the next user prompt.
- Generation settings, model, prompt/messages, priority, stop sequences, timeout, thinking mode, reasoning budget, and force flag continue to be copied from the original scheduler request.
- A browser follow-up exposed three UI gaps after the retry API began working: Continue restored a detached transcript rather than selecting the saved conversation; Retry refreshed queue/request data but not the open transcript; and the queue drawer showed each retry as an unrelated row.
- The API now includes the durable conversation ID and user-message ID in request lookup/history snapshots, and returns the conversation ID when accepting a retry. Continue loads the saved conversation when that association exists, preserving sidebar selection. Retry watches the new attempt and reloads the same conversation after a terminal outcome, but only if the user is still viewing that conversation.
- The queue drawer now displays only the latest attempt for a logical conversation turn. Full Request History retains every attempt and labels attempts sharing the same user-message association, preserving auditability without presenting duplicate logical queue entries.
- Commits for this follow-up: `26e62ce` (request/conversation link metadata), `c58f301` (Continue and retry transcript refresh), `c08036f` (retry response conversation link), `a1d21bc` (queue attempt grouping), `01d99cf` and `1314a6a` (regression tests).
- Regression tests were added for pre-claim retry persistence, rollback when the persistence hook fails, conversation relinking/context transfer, and chronological storage of multiple assistant outcomes. The user must run these locally; no test result is claimed yet.
- The exact browser error has not yet been captured. After local tests pass, reproduce Retry in the browser and inspect the API response/log if any error remains.

**Acceptance checklist**

- [x] Retry resubmits the failed prompt through the scheduler.
- [x] The retry retains the original conversation, model, and generation settings.
- [x] The original user turn is not duplicated and the retry uses fresh request/message identity where required.
- [x] The queue panel reflects the new queued/running lifecycle and final outcome.
- [x] Automated tests cover retry success and failure; user confirms the browser behavior.

---

## 5. Use configured parallel capacity for same-model inference

**Priority:** Third remaining implementation item, after Retry and sidebar behaviour  
**Status:** <badge>Implementation committed</badge> The coordinated implementation is committed across betterVRAMd and the custom llama.cpp fork. The complete betterVRAMd Python suite previously passed **929/929** tests. The custom llama.cpp fork at `ce06d7441` was successfully built, and the targeted VMM regression tests passed **3/3**. Simultaneous real-model WebUI inference and broader runtime stress acceptance remain to be validated.

### Original constraints confirmed

- The llama.cpp worker is launched with `--parallel` from `worker_max_parallel_requests`, and the estimator accepts a `parallel_requests` input for context/KV sizing.
- The C++ server's normal task queue and slot scheduler support multiple in-flight tasks.
- The private betterVRAMd IPC bridge and Python client previously serialized requests, so those slots were not reachable concurrently.
- The manager previously held its operation lock through generation and slept the model after every request.
- The API queue previously had one consumer, and manager cancellation state represented only one active request.
- `max_workers` controls the number of retained worker processes; it is distinct from the per-worker llama.cpp parallel slot count.
- `threads` configures CPU threading, not simultaneous inference count.

### Implementation completed and committed

- Scheduler admission supports a configured maximum number of running requests and limits claims to the currently active model. It fills that model's capacity, then drains it before switching to another model. Queued models rotate fairly, with priority preserved within each model.
- Manager execution reserves active-model capacity, serializes preparation and model switching, releases the operation lock during generation, and tracks active requests per model.
- Sleep and abort cleanup are deferred until the final request for that model has left generation. A shared-worker failure prevents new requests from being admitted while existing active requests drain.
- Explicit load, sleep, unload, projector, cache, and unregister operations wait for active inference to drain before changing lifecycle state.
- Cancellation callbacks are tracked per scheduler request. The llama.cpp backend tags its corresponding IPC request so one concurrent request can be cancelled without interrupting another.
- Python worker IPC uses a dedicated response reader, correlated request IDs, serialized frame writes, and independent pending-request state.
- The custom llama.cpp private IPC dispatcher handles ordinary requests on independent dispatch threads, serializes response frames, and tracks cancellation IDs independently.
- The API queue starts a configured group of consumers and wakes them when requests arrive or capacity is freed. Consumer capacity expands when an explicitly loaded model has a higher per-model parallel capacity than the application default; scheduler admission still enforces the loaded model's actual limit.
- Lifecycle exposes the active worker's configured parallel capacity so the manager can respect per-model worker settings.
- Queue wakeups cover streamed submissions, ordinary requests, retries, and capacity changes. A deterministic regression test covers cancellation before worker registration.

**Scope boundary:** This same-model concurrency path applies to scheduler-backed streamed WebUI chat. Non-streaming API compatibility calls and CLI `run` remain single-flight; this work does not claim to make those paths concurrent.

### Automated validation

- [x] Focused and full betterVRAMd Python regression suite: `.venv/bin/python -m pytest -q --tb=short` passed **929/929** tests in 114.06 seconds, including the IPC socket-close race regression fix.
- [x] Build the custom llama.cpp fork at `ce06d7441` successfully (`build-cuda`, Release, CUDA architecture 61; `llama-server` built).
- [x] Run targeted custom llama.cpp VMM regression tests against that build: `test-model-vmm-transaction`, `test-cuda-vmm`, and `test-cuda-vmm-fault` passed **3/3**.
- [x] Build and run the new model-free llama.cpp `test-server-ipc` regression target. It exercises concurrent streamed route dispatch, two simultaneous request-scoped cancellations while a third stream continues, active-dispatcher draining on shutdown, and active-dispatcher cleanup after client disconnect. User validation on the CUDA 12.6 / architecture 61 build: `test-server-ipc` passed (1/1, 2.89s). This test uses controlled fake route handlers: it validates the private IPC dispatcher and cancellation plumbing, but does not replace real-model scheduler/slot validation.
- [x] Build and run the extended `test-server-ipc` regression target with deterministic cancellation-before-dispatch coverage. The test orders cancellation frames on the independent cancellation socket and uses a later cancelled request as a synchronization barrier before submitting the pre-cancelled request. User validation on the CUDA 12.6 / architecture 61 build at llama.cpp commit `30d5b6897`: target built successfully and passed **1/1** in 2.60 seconds.
- [ ] Run real-model private-IPC concurrency/cancellation stress under simultaneous streaming load, including the llama.cpp task queue and slot scheduler.

### Remaining technical validation

- [ ] Verify concurrent private-IPC route handlers safely use llama.cpp's task queue and slot scheduler under streaming load.
- [ ] Verify cancellation arriving just before dispatch, simultaneous cancellations, client disconnects, and shutdown while requests are active against the rebuilt worker.
- [ ] Verify manager preparation, failure, cancellation, and last-request cleanup races never sleep or switch a model while another request is using it. The deterministic same-model parallel-preparation/final-cleanup regression test passed locally (1/1). The parallel generation-failure regression test passed locally (1/1), confirming that worker abort is deferred until its sibling request drains. The parallel-cancellation regression test also passed locally (1/1), confirming that cancellation does not abort or sleep the shared worker while its sibling continues, and that sleep occurs after the sibling drains.
- [ ] Verify the memory estimator and admission path account for the configured number of parallel contexts/slots under realistic memory pressure. The model-free estimator regression test for per-slot context padding and per-slot recurrent-state memory passed locally as part of `tests/test_scheduler_parallel.py` and `tests/test_model_memory_estimator.py` (**47/47** combined). This validates estimator arithmetic, not live VRAM admission under pressure.
- [x] Verify scheduler priority ordering within fair model turns using a model-free regression test. The combined scheduler and estimator test run passed locally: **47/47**.
- [x] Verify the worker IPC cancellation response remains observable when the peer closes immediately afterward. The focused `completion`/`chat_completion` regression passed **10 consecutive runs** (2 parametrized cases per run), and the subsequent full suite passed **929/929**.

### Acceptance checklist

**Implementation committed**

- [x] Scheduler admits same-model requests up to the configured per-model capacity and leaves excess requests queued.
- [x] Requests for other models cannot trigger a model switch while requests for the active model are running or cleaning up.
- [x] Model switching and lifecycle mutations wait until active requests for the current model have drained.
- [x] Per-request streaming, cancellation, errors, and conversation association are isolated in the scheduler/IPC implementation.
- [x] API queue consumer capacity follows the loaded model's configured parallel capacity, while scheduler admission enforces the actual limit.

**Automated and runtime acceptance**

- [x] Full betterVRAMd Python regression suite passes: **929/929**.
- [x] Custom llama.cpp fork at `ce06d7441` builds successfully; `llama-server` compiled in `build-cuda`.
- [x] Targeted custom llama.cpp VMM regression tests pass against that build: **3/3**.
- [x] Model-free private-IPC concurrency/cancellation regression test passes (1/1), including cancellation-before-dispatch coverage (1/1; 2.60s).
- [ ] Live resource admission is validated under parallel context/compute memory requirements and realistic VRAM pressure. The model-free estimator arithmetic regression passed (included in the **47/47** scheduler/estimator run), but live admission under pressure remains untested.
- [ ] Run multiple chats against one model and verify simultaneous inference up to the configured capacity.
- [ ] Exceed the configured capacity and verify additional requests wait without being lost.
- [ ] Queue a different model while same-model requests are active and verify it waits until safe switching is possible.
- [ ] Verify VRAM/model state never shows two models awake simultaneously.
- [ ] Verify throughput, memory use, cancellation, and stability with the target llama.cpp worker build.

### Live browser observations and follow-up fixes (2026-12-10)

- The user loaded two different models as retained workers. The first model was explicitly put to sleep before the second was loaded. Logs confirmed each model was later woken for inference, returned to the sleeping state, and its llama.cpp process remained retained. The workers were subsequently unloaded separately. This confirms multi-model retention and per-worker Sleep/Wake lifecycle, but it does not validate simultaneous same-model inference.
- The top-bar status updates were confirmed correct.
- The user's normal streaming checks (item 3 of the live checklist) passed again.
- One inference produced a conversation-persistence error: `Client message ID was already used for different content`. The scheduler's request counter restarted at zero for each application process, while assistant message idempotency keys were derived from that reusable request ID. Scheduler IDs now use a random per-process namespace with a JSON-safe integer range; a database regression test covers two scheduler instances writing separate turns into one conversation.
- The same inference displayed duplicated text (for example, `YesYes,, I I am am!!`). The regression was traced to chat content being forwarded through both `on_token` and `on_event`: the llama.cpp chat backend emitted content to both, and the queue relay forwarded both streams. The manager now routes chat content through the richer event callback only, falling back to the token callback only when no event callback was supplied. Focused regression tests were added.
- After unloading one model, New Chat did not automatically select the remaining resident model. The WebUI preserved the previous registered selection and New Chat did not resolve it against resident-worker state. A shared model-selection helper now prefers an awake worker, then the active retained worker, then another retained worker, and finally the registered default. Node tests cover these fallbacks.
- The three fixes and their focused regression tests are committed on `vmm-sleep-wake`. The user pulled the changes and confirmed local validation: JavaScript syntax checks passed, `tests/test_model_selection.js` passed **5/5**, and the focused Python regression group (`test_manager_module_lifecycle.py`, `test_scheduler_parallel.py`, and `test_conversation_database.py`) passed **97/97**.
- Follow-up live browser acceptance: same-model concurrency successfully ran **2 simultaneous inferences with a configured capacity of 2**. However, the user could not submit additional requests beyond those two, so queueing beyond the running capacity is not yet demonstrated and appears not to work as intended.
- During model wake-up, the WebUI blocks both message submission/queueing and switching to another chat. This prevents users from naturally building a queue while a worker wakes and undermines the intended queue/concurrency workflow. Investigate the frontend submission/preparation lock and chat-navigation state separately; do not weaken scheduler admission or allow duplicate submissions as a superficial fix.
- The user also observed that the **Current chats** menu reorders the active conversation to the top whenever a different conversation is selected. This causes the list to move under the pointer. Keep the active conversation selectable, but do not automatically move it to the top; preserve a stable list order while selection changes.
- The answers displayed correctly in the latest run. The earlier duplicated-text symptom was not reproduced as a general issue; the user reports it appeared when two models were loaded. Keep this condition in mind during regression testing, but do not assume the callback fix alone conclusively explains the model-count correlation.
- Checklist item 6 was reported **OK**. Item 5 could not be meaningfully exercised because queueing and chat switching are blocked during wake-up, making cancellation/concurrency timing difficult to control. Do not mark the blocked queue/cancellation scenarios as accepted.
- The user will continue testing items 4, 5, and 6 after the wake-up interaction blocker and queueing behavior are addressed.

## 6. App-style confirmation dialogs

**Priority:** Active implementation  
**Status:** Reusable dialog implemented on `vmm-sleep-wake`; automated validation and browser acceptance are pending.

### User request

Replace the browser-native `OK` / `Cancel` confirmation dialogs used throughout the WebUI with an application-styled confirmation dialog. The dialog should appear centered in the viewport and visually match the existing centered Settings popups, so confirmations feel like part of the application rather than browser chrome.

### Expected behaviour

- Provide one reusable confirmation-dialog component/pattern for actions that currently require browser-native verification/confirmation.
- Display it centered in the viewport, using the same visual language, spacing, backdrop, layering, and responsive behavior as the existing Settings popups.
- Present clear action-specific text and explicit confirm/cancel controls. Preserve the meaning and safety of each existing confirmation.
- Do not silently convert confirmations into one-click actions or change which operations require confirmation.
- Support keyboard operation, sensible initial focus, Escape/cancel behavior where appropriate, focus containment, and returning focus to the invoking control.
- Use accessible dialog semantics and labels; ensure it works at narrow viewport sizes and with reduced-motion preferences.
- Audit all native confirmation prompts in the WebUI so the experience is consistent, rather than replacing only the first one encountered.

### Investigation notes

- Inventory completed: 11 native confirmation sites were found across Library deletion, plugin descriptor removal, conversation branching/deletion, worker recovery, model unload/switch/unregister, and application shutdown. Two native text-entry prompts were also found: conversation rename and projector path selection.
- The reusable asynchronous API lives in `confirmation-dialog.js`, separate from Settings; callers await the result and retain their existing early-return safety checks. It now supports both boolean confirmations and text-entry prompts, with `null` representing cancellation for prompts.
- The dialog reuses the centered Settings overlay conventions, uses action-specific button labels, focuses Cancel initially, traps Tab navigation, supports Escape/backdrop cancellation, and restores focus to the invoking control.
- The confirmation overlay is layered above existing application popups and does not touch chat request or scheduler state. Browser acceptance should specifically check coexistence with open drawers and Settings.
- Focused Node tests cover confirmation, cancellation, keyboard dismissal, focus behavior, text-entry submission/cancellation, and the 11-site confirmation audit. The test also asserts that no native `window.prompt()` remains in the WebUI.
- Integration issue found during the first browser check: the API server's static asset mapping and unauthenticated GET allowlist did not include `/assets/confirmation-dialog.js`, so the browser could not load the helper. Both server routing points are now fixed, and `tests/test_api_server.py` verifies the helper asset is served and referenced by the page. User-run validation and browser acceptance remain pending.
- Browser spot checks now confirm that chat deletion from the menu, registered-model removal, and Library deletion use the custom confirmation dialog correctly. Conversation rename and projector selection have now also been moved off native browser prompts; their text-entry dialog behavior still needs browser acceptance.

### Acceptance checklist

- [x] Inventory all 11 browser-native confirmation prompts in the WebUI.
- [x] Implement a reusable centered app-style confirmation dialog, matching the Settings popup design.
- [x] Replace all 11 native confirmation prompts while preserving action-specific confirm/cancel semantics.
- [x] Replace both native text-entry prompts (conversation rename and projector selection) with the reusable app-style dialog.
- [x] Add keyboard dismissal, focus containment/restoration, accessible dialog labels, responsive styling, and reduced-motion handling.
- [x] User-run automated tests cover confirmation and cancellation paths, including the new text-entry mode (6 Node tests passed; `tests/test_api_server.py`: 165 passed, 2026-12-10).
- [x] User confirms the confirmation and text-entry dialogs look and behave correctly in the browser, including rename, projector, delete, and other actions (2026-12-10).

---

### Queue/wake-up and navigation fixes (2026-12-10)

**Implementation committed; local automated validation passed and browser acceptance reported OK on 2026-12-10, subject to the new sidebar and retry issues recorded above.**

- Chat submission is no longer rejected solely because a model load/wake lifecycle operation is in progress. The selected model and request options are captured before submission, and the request can be admitted to the scheduler while model execution is temporarily unavailable.
- A submission that has already acquired its conversation and request identity can now detach from the shared composer. This lets the user switch to another saved conversation or start New Chat while that request is still awaiting scheduler admission. Navigation remains blocked during the brief initial preparation window before the request has an owning conversation.
- Composer release is request-owner scoped. When a detached request is admitted, it cannot clear or unlock a different conversation's composer. Draft cleanup checks that the stored draft still matches the submitted snapshot, so a newer draft is not erased.
- The Current chats list now keeps pinned chats and the selected unpinned chat in stable recency order. Selecting a chat changes its active styling without promoting it to the first row.
- Added focused helper tests for safe submission detachment, composer ownership by conversation/revision, and preserving newer drafts. Added an SSE parser regression test for the scheduler-submitted event, plus WebUI source-level regression tests for wake-up submission/navigation and stable sidebar ordering.
- Added a scheduler regression test proving that a third same-model request remains queued while both configured slots are occupied, then becomes claimable when one slot is released. This validates scheduler admission, not the live WebUI queue path.
- Composer ownership revision tracking also advances when image or Library attachments are added/removed. This prevents a delayed admission callback from clearing attachments added to the active composer after navigation.
- The user has now completed browser acceptance for queue submission/navigation and cancellation/error scenarios and reports them OK. Activity icons appeared correctly, although sub-second transitions made intermediate states difficult to inspect.
- A separate scheduler invariant remains to be verified: once a model wakes, same-model queued requests should be drained across available parallel slots before the worker sleeps or the scheduler switches to another model. The user believes this is likely already happening, but wants a code audit and deterministic regression coverage because real-model testing is difficult and sleeping both retained models crashed the PC.
- The app-style confirmation dialog feature remains deferred until the current queue/wake and navigation acceptance is complete.


## Newly clarified conversation UX and history metadata (2026-12-10)

These follow-ups were added after the user accepted the Current/Recent sidebar and favicon behavior. They are separate from the History side-preview feature and must not regress its read-only isolation requirements.

### Sidebar conversation rename

**Status: Complete and accepted (2026-12-10).** Sidebar and History rename use shared handling. Renaming updates the title without changing updated_at, so the conversation remains in its existing Current/Recent/History position. The active chat header synchronization remains part of the separate conversation-aware header task.

**Implementation checklist**
- [x] Inspect and reuse the existing History rename flow and conversation PATCH title contract.
- [x] Add an explicit, accessible pencil-icon Rename action to every saved conversation row in both Current and Recent.
- [x] Ensure the rename control is a separate delegated action and does not invoke row selection, pinning, or deletion.
- [x] Use shared validation, cancel, error, and refresh handling for sidebar and History rename.
- [x] Ensure a title-only rename does not modify the conversation's updated_at timestamp or change its Current/Recent/History ordering; database and API regression tests added.
- [x] Update the sidebar label and History entry after a successful rename without disturbing selection or pin state. Active chat header synchronization is intentionally part of the following conversation-aware header task.
- [x] Add focused automated regression tests for shared Current/Recent and History rename controls, validation, cancellation, PATCH, refresh behavior, and recency preservation. Active-header synchronization remains part of the separate header task.

**Acceptance checklist**
- [x] Rename a conversation from Current and verify its title updates immediately.
- [x] Rename a conversation from Recent and verify it remains in Recent.
- [x] Rename the active conversation and verify the chat header updates too. This is covered by the separately completed and browser-accepted conversation-aware chat header task.
- [x] Cancel a rename and verify the original title remains unchanged.
- [x] Verify rename controls are keyboard accessible and do not open/select the row accidentally.
- [x] Verify the title persists after refresh and is consistent on the History page.
- [x] Run and pass the focused automated regression tests: 84/84 Python tests and 16/16 Node interaction tests; `node --check vramd/web/app.js` passed (user-run, 2026-12-10).
- [x] User confirms the behavior in the browser, including that renaming does not move the conversation in the list (2026-12-10).

### Conversation-aware chat header

**Status: Complete and accepted (2026-12-10).** User confirmed all browser checks. `node --check vramd/web/app.js` passed and the focused interaction suite passed 17/17.

**Implementation checklist**
- [x] Inspect the chat header markup, navigation state, conversation metadata cache, and New Chat/reset paths.
- [x] Add a breadcrumb/context line such as Workspace / [conversation title] for an active saved conversation; New Chat is the explicit unsaved-state heading.
- [x] Display an explicit New Chat label when no saved conversation is active.
- [x] Synchronize the header after opening/switching conversations, New Chat/reset, rename, and navigation restore.
- [x] Keep heading semantics, responsive truncation, and accessible naming correct.
- [x] Add automated regression tests for saved chat, New Chat, switching, rename, and refresh/navigation restoration.

**Acceptance checklist**
- [x] Open a saved conversation and verify its correct title appears in the header.
- [x] Switch between two conversations and verify the header follows the active one.
- [x] Start New Chat and verify the previous conversation title is not left behind.
- [x] Rename the active conversation and verify the header updates without a reload.
- [x] Verify a fresh page load shows the existing startup state (New Chat), and browser Back/Forward restores the saved conversation title correctly.
- [x] Verify long titles and narrow-screen layout remain usable and accessible.
- [x] Run and pass focused automated regression tests: `node --check vramd/web/app.js` and 17/17 Node interaction tests (user-run, 2026-12-10).
- [x] User confirms all browser behavior checks (2026-12-10).

### Per-message generation statistics and ID tags

**Status: Complete and accepted.** User-run database/API and Node streaming/WebUI tests passed, and the user confirmed generation statistics and IDs appear in the browser and are saved. The acceptance checklist below is complete.

Generation metadata schema v1 is stored separately on assistant messages as `generation_metadata`: `elapsed_seconds`, `completion_tokens`, and `tokens_per_second`. Only completed assistant outcomes receive metrics. Elapsed time uses backend-reported duration when available, otherwise the scheduler request's start/finish interval (or the streamed endpoint's measured fallback). Legacy, failed, cancelled, and incomplete messages retain null metadata. Each retry remains a distinct assistant message with its own durable message ID, scheduler request ID, and metrics. Branch clones receive new message IDs while retaining the copied assistant response's original request ID and metrics.

**Implementation checklist**
- [x] Trace the complete metadata path from inference result and SSE completion through persistent turn finalization, database storage, conversation API serialization, and WebUI history restoration.
- [x] Define and persist a versioned/validated metadata shape for elapsed generation time, completion token count, and predicted tokens/sec.
- [x] Preserve the metadata on completed assistant messages and keep unsuccessful/incomplete outcomes distinguishable without inventing completed-generation metrics.
- [x] Return the persisted metadata through conversation retrieval and ensure branch/retry behavior preserves the correct association.
- [x] Pass durable message IDs and associated scheduler request IDs into the message renderer as separate fields.
- [x] Render generation statistics consistently for live and restored assistant messages.
- [x] Render a compact, clearly labelled message ID tag and, where available, a separately labelled request ID.
- [x] Handle legacy messages with absent metadata without fabricated values or broken layouts.
- [x] Add database/API round-trip tests and WebUI tests for restored, legacy, failed, retried, and branched messages.

**Acceptance checklist**
- [x] Complete an inference and verify elapsed time, generated-token count, and tokens/sec appear below the assistant response.
- [x] Reload the page and reopen the conversation; verify the same statistics are restored.
- [x] Restart the application and verify persisted statistics remain available.
- [x] Verify the message ID shown matches the durable ID returned by the conversation API.
- [x] Verify the request ID is separately labelled and matches the linked scheduler request when one exists.
- [x] Verify older messages without stored metrics remain readable and do not show invented values.
- [x] Verify failed, cancelled, and incomplete turns do not display misleading successful-generation statistics.
- [x] Verify retry and branch messages show metadata belonging to the correct attempt/message.
- [x] Run and pass the focused database, API, and WebUI regression tests. User-run validation (2026-12-10): 94/94 Python database/API tests and 30/30 Node streaming/WebUI tests passed; both `node --check` checks passed.
- [x] User confirms the details appear correctly for both live and reopened conversations; the user reports the details appear in-browser and are saved.


## Implementation and documentation discipline

- Implement and validate the remaining work in the explicit order recorded at the top of this document. Keep deferred confirmation-dialog work separate.
- Inspect existing architecture and tests before editing. Do not make superficial UI-only changes to queue submission.
- Add regression tests for the underlying behaviour, not only static source-text assertions.
- Keep CLI/API lifecycle and WebUI feedback consistent.
- The user performs local compilation, test execution and visual acceptance; report clearly which checks have and have not been run.
- Once all non-deferred implementation items are complete and accepted, including the History side preview, reconcile the permanent project documentation and delete this temporary file.

### Latest Retry and queue-panel acceptance (2026-12-10)

**Status: Queue-panel Continue and Retry are implemented, regression-tested, and confirmed working in the browser.** This entry supersedes the earlier Retry-pending wording in the implementation order and the older Retry issue/acceptance notes in this document.

- **Continue:** Clicking Continue from the in-browser queue panel opens the linked saved conversation and selects it in the sidebar. It no longer leaves the sidebar selection on New Chat.
- **Retry:** Clicking Retry successfully submits a new attempt for the original logical conversation turn. The queue panel monitors the new attempt, and when it reaches a terminal outcome the still-open original conversation transcript is refreshed.
- **Attempt grouping:** The queue drawer shows only the latest retry attempt for a logical conversation turn, avoiding duplicate queue rows. Request History continues to retain the individual attempts.
- **Browser acceptance:** The user explicitly confirmed both in-browser queue buttons, Continue and Retry, as working.
- **Focused automated validation (user-run, 2026-12-10):**
  - `node --check vramd/web/app.js` passed.
  - `node --test tests/test_webui_chat_interactions.js` passed **6/6** tests, covering submission during load/wake, detaching navigation after conversation ownership, stable Current-chat ordering on selection, Continue loading the linked conversation, Retry monitoring and refreshing the open conversation, and latest-attempt-only queue grouping.
  - `.venv/bin/python -m pytest tests/test_api_server.py -q --tb=short` passed **164/164** tests.
- No further Retry implementation or browser acceptance work is currently outstanding. Do not reopen these behaviors unless a concrete regression is observed.

**Next work remains:** sidebar Current/Recent membership and pinned-row affordances, followed by deterministic audit/tests for active-model queue draining. App-style confirmation dialogs remain deferred.



### Sidebar Current/Recent implementation checkpoint (2026-12-10)

**Status: Implementation committed; focused Node and conversation API validation passed. The favicon route had one failing static-serving test and has been corrected in commit `004d849`; rerun the focused API test to confirm. Browser acceptance is pending.** This entry supersedes the earlier open-issue description above once the user validates the new behavior.

- Current chats now contains only explicitly pinned conversations. Selecting an unpinned Recent conversation changes its selected styling but leaves it in Recent and does not change either list's ordering.
- Recent chats includes the selected unpinned conversation and remains sorted by conversation recency, with the existing five-row sidebar limit.
- New conversations created by the WebUI are created as pinned, so they enter Current immediately and remain there across refresh/restart.
- When a user submits a prompt in an existing unpinned Recent conversation, the WebUI promotes it to Current only after the scheduler confirms request admission, updates its local recency position, and persists the pinned state through the existing conversation PATCH endpoint.
- Current and Recent saved-conversation rows now use the same row-button class and expose the same keyboard-accessible pin/unpin and delete controls. Selected-state styling is shared between pinned and unpinned rows.
- Recent chats has been moved beneath the existing History destination. Its heading keeps the existing sidebar typography and spacing, while the chat list is no longer rendered as a nested navigation submenu. Current chats remains independently collapsible.
- The API and conversation database now support creating a conversation with an explicit pinned state. The default remains unpinned for non-WebUI/API callers that do not request pinning.
- Added Node regression coverage for selection/membership/order, promotion only after submission admission, shared row affordances, and Recent-under-History structure. Added API coverage for pinned creation and invalid pinned values.
- Changed files: `vramd/web/app.js`, `vramd/web/index.html`, `vramd/web/style.css`, `vramd/api/server.py`, `vramd/db/database.py`, `tests/test_webui_chat_interactions.js`, and `tests/test_conversation_api.py`.
- Branch head at the latest documentation update: pending final verification.
- User-run validation so far: `node --check vramd/web/app.js` passed; `tests/test_conversation_api.py` passed **50/50**. `tests/test_webui_chat_interactions.js` passed **8/9**; the sole failure was a test assertion searching for an HTML `data-*` attribute name even though the DOM code correctly sets the corresponding `dataset` property. The assertion has now been corrected. The favicon static-serving regression has also been added and is awaiting local validation. The user should run the focused commands and then visually check that selecting a Recent chat does not move it, sending a prompt moves it to Current, pin/unpin survives refresh, pinned rows show the same hover/keyboard controls as Recent rows, and Recent chats sits under History with matching heading prominence.

**Next:** after these checks pass, continue to the deterministic active-model queue-draining audit/tests. Do not reopen accepted queue-panel Retry behavior.

### Browser tab icon (2026-12-10)

- Added a browser-tab favicon using the existing brand-mark concept: a green rounded square with a dark **V**, matching the WebUI's current accent treatment.
- The SVG is served at `/assets/favicon.svg`; both static-serving allowlists include it, and the response uses `Cache-Control: no-store`.
- The user reports that the tab icon still does not visibly change, even after refreshing or opening a new tab. To address browser favicon-cache persistence, the page now references the same SVG with a versioned URL, `/assets/favicon.svg?v=2`. The API test requests that exact versioned URL to verify query-string routing, response MIME type, and SVG contents.
- Browser confirmation remains pending after the versioned URL is pulled.


### Sidebar visual regression reported by the user (2026-12-10)

The user reports three browser-visible regressions after the Current/Recent change: hover no longer reveals pin/delete controls; all Current rows appear selected while selecting a Recent row no longer receives the selected treatment; and Recent chats is no longer a collapsible list with its count.

**Diagnosis from the current source:**
- Saved pinned rows were given the broad `sidebar-nav-item` and `sidebar-current-chat-entry` classes. The latter applies the green Current-entry treatment to every pinned row, while the former gives the row button full navigation-item sizing and interferes with the compact row/action layout.
- The Recent heading had become a non-interactive `div`, so it had no collapse control or chevron despite retaining its count.
- The generic `data-nav-group-toggle` handler already supports the required collapse behavior.

**Targeted correction committed:**
- Saved conversations in both groups now use the same compact `sidebar-recent-item` row-button class. Active styling is driven only by the matching `is-active` state; the special green Current-entry class remains limited to the unsaved New Chat entry.
- Recent chats is restored as a counted `data-nav-group-toggle` button controlling the Recent list, with the shared chevron and collapse behavior.
- Regression tests assert the shared row class, hover action selectors, and Recent group toggle/count/list relationship.

**Latest follow-up (2026-12-10):** The user reports that all other sidebar behavior is now correct, but the selected saved conversation lost the green treatment previously shared with New Chat. The selected saved row now receives the same green border/background and accent dot, without applying that treatment to every pinned row. Focused CSS assertions cover the active-row treatment.

**Validation still required:** user-run Node syntax and focused interaction tests, then browser checks confirming the selected green treatment works in both Current and Recent, hover/focus pin/delete controls remain available in both groups, and Recent collapse/expand still works with its count visible. The versioned favicon URL also needs browser confirmation.


### Sidebar Current/Recent and browser-tab favicon acceptance (2026-12-10)

**Status: Accepted by the user.** This closes the sidebar behavior item in the implementation order and the favicon follow-up.

- The user confirmed the favicon is now visible in the Chrome tab, including after the cache-busting URL change.
- The user confirmed the sidebar is working as intended in-browser:
  - Current and Recent membership behave correctly; selecting a Recent conversation does not promote or reorder it.
  - The selected saved conversation receives the green selected treatment, matching the New Chat visual, in either group.
  - Pin/delete controls and compact row layout work as intended.
  - Recent chats remains a counted, collapsible group beneath History.
- User-run Node interaction suite: **11/11 passed**.
- User-run Python test run: **164/164 passed** in 82.54 seconds. The command was not included in the report, so this is recorded as the reported test result without assuming it was the entire project suite.
- The favicon static-serving test also now exercises `/assets/favicon.svg?v=2` and verifies SVG MIME type, cache policy, and asset contents.
- No further sidebar or favicon work is outstanding. Do not reopen these items without a concrete regression.

**Next implementation item:** Conversation-aware chat header. History side preview and sidebar conversation rename are complete and accepted. After the header and persisted message metadata work, perform the deterministic active-model queue-draining audit/tests. App-style confirmation dialogs remain deferred.


### Composer generation/loading indicator regression (2026-12-10)

**Status: Complete and browser-accepted.** User-run Node syntax checks passed, the focused streaming/WebUI suite passed (31/31 at the indicator-specific checkpoint), and the user confirmed the animated indicator reappears in-browser.

The user reported that the animated progress indicator previously shown above the chat composer (for generating, awakening, and loading) no longer appeared when submitting a message. The indicator element remains in index.html as #chat-status, and its .chat-progress CSS still supplies the animated spinner. The regression was in lifecycle wiring, not removal of the UI or CSS:

- setChatRequestComposerReady() hid and cleared the shared indicator as soon as scheduler admission succeeded. At that point the request was only queued, not finished.
- releasePendingChatSubmissionForNavigation() and the submit handler's finally path also hid the shared element directly, without considering other active requests.
- Per-assistant status labels remained, but they are separate from the original prominent composer-level indicator.

**Correction:**

- The composer-level indicator is now derived from active requests belonging to the currently selected conversation, so switching chats does not show another conversation's activity.
- It remains visible through submission, queue admission, model preparation, and generation, and clears only when that conversation has no active request.
- The status text distinguishes **Submitting**, **Queued**, **Preparing model**, **Loading model**, **Awakening model**, **Generating**, and **Cancelling**. Loading/awakening labels are selected only from the latest backend model_state when it corresponds to the request's model; otherwise the fallback is Preparing model.
- The per-message status and cancel controls remain intact. Terminal requests are excluded from the composer activity summary.
- Added a focused Node regression test for the composer indicator's lifecycle mapping and retained spinner CSS.

**Validation checkpoint:** Before this targeted change, the user ran `.venv/bin/python -m pytest tests/test_conversation_database.py tests/test_conversation_api.py -q` (**94 passed in 30.97s**), `node --check vramd/web/app.js`, `node --check vramd/web/streaming.js`, and `node --test tests/test_streaming.js tests/test_webui_chat_interactions.js` (**30 passed**). The user confirmed the conversation appears and saves correctly in-browser. These are baseline results before the indicator correction, not validation of the new code. Rerun the focused commands below and visually confirm the indicator remains visible from submission through queue/wake/load/generation, then disappears on completion or failure.


### Opening-session implementation and validation checkpoint (2026-12-10)

This checkpoint records the validation and implementation information supplied at the start of the 2026-12-10 continuation. These results predate the later per-message metadata and composer-indicator follow-ups; do not treat them as validation of those later changes.

**User-run automated validation (2026-12-10):**

- Focused manager/lifecycle, llama.cpp chat, dashboard feedback, conversation attachment, and conversation branching tests:
  `.venv/bin/python -m pytest -q --tb=short tests/test_manager_module_lifecycle.py tests/test_llama_cpp_chat.py tests/test_dashboard_feedback.py tests/test_conversation_attachments.py tests/test_conversation_branching.py`
  - **173 passed in 1.46s.**
- Full Python test suite:
  `.venv/bin/python -m pytest -q`
  - **924 passed in 117.51s (0:01:57).**

**Implementation status captured at this checkpoint:**

- Queue-enabled chat submission and queue/activity feedback had automated validation; real-model browser acceptance was still pending at that point.
- Per-conversation unsent drafts were implemented, covered by automated checks, and manually accepted in the browser.
- Pinned-chat / Current-Recent behavior was implemented, covered by automated checks, and manually accepted in the browser.
- Same-model parallel inference was initially described as planned, but that status was corrected after reviewing the committed implementation: scheduler concurrency, lifecycle/deferred cleanup, per-request cancellation, correlated Python/C++ IPC, multiple queue consumers and per-model capacity, wakeups, and recovery had been implemented across **56 betterVRAMd commits and 8 custom llama.cpp commits** (implementation checkpoint commit `7f6f042`). The remaining validation was to rebuild the custom llama.cpp fork and exercise simultaneous same-model inference with the real runtime. The 924-test Python result does not substitute for that runtime validation.

**Documentation correction:** The opening-session test results and the distinction between committed same-model concurrency support and still-pending real-runtime validation are now recorded here. Later checkpoints in this file supersede earlier status statements where explicitly noted.


## Settings and sidebar visual consistency pass (2026-12-11)

**Status: Initial layout pass accepted in-browser; follow-up corrections implemented and awaiting validation.**

### Initial layout pass

The user confirmed all six requested browser checks as OK:

- [x] Settings remains anchored at the bottom of the sidebar while the navigation list scrolls.
- [x] Navigation scrollbar is subdued until hover/focus.
- [x] Recent chats starts collapsed and expands normally.
- [x] Manage appears before Registry.
- [x] Settings dialog frame remains stable while switching categories.
- [x] Advanced configuration group headings have stronger hierarchy.

### Follow-up corrections requested (2026-12-11)

- [x] Settings success/information feedback clears when the user changes Settings category. It remains visible while the user stays on the tab where the action occurred.
- [x] Replace vague status fragments with useful explanations. The worker/queue editability note is restored, session Apply explains that the settings are active but not persistent, and removing an Advanced override explains that the base value takes effect after restart.
- [x] Registry registration feedback is now shown in the persistent model-operation feedback panel after the data refresh and discovery rescan, rather than in the transient notice that disappears during refresh.
- [x] Increase the per-model Manage > Advanced disclosure text to 14px, with stronger contrast and weight.
- [x] Replace the projector path-only prompt with a custom Set projector dialog containing an editable path and a Browse button. Browse lists GGUF files and folders on the machine running betterVRAMd; selecting a file fills the path. Clear association and Cancel remain explicit actions.
- [x] Projector browsing is scoped server-side to the registered model's directory and subfolders. Directory symlinks are not followed and file symlinks are not listed. The projector update path still validates that the target exists, is a GGUF file, differs from the model file, and can only be changed when lifecycle checks permit it. The user-facing copy accurately distinguishes file validation from later compatibility inspection.
- [x] Update the stale rename test that still expected native `window.prompt()`; the implementation correctly uses the custom accessible prompt.

### User-reported validation checkpoint

- [x] User confirmed the initial layout browser checks 1–6.
- [x] User ran `node --check vramd/web/app.js` successfully.
- [ ] User's first focused Node run reported 23 passed / 1 failed. The only failure was the stale rename assertion expecting `window.prompt()`; that assertion has since been updated to expect `window.betterVRAMdConfirmation.prompt()`.
- [ ] Re-run focused Node tests after the test correction and all follow-up UI changes.
- [ ] Run focused API and manager tests for the new model-scoped projector file browser.
- [ ] Browser: verify Registry success feedback remains visible after refresh/rescan.
- [ ] Browser: verify Settings feedback clears on category change but remains readable on the current category.
- [ ] Browser: verify Manage > Advanced is now comfortably readable.
- [ ] Browser: open Set projector, type a path or Browse to a GGUF file, navigate folders without escaping the registered model directory, save, clear, and cancel. Confirm invalid/non-GGUF/missing/same-model paths are rejected by the server.

**Next checkpoint:** run the focused local commands below and report results before marking this follow-up accepted:

```bash
node --check vramd/web/app.js
node --test tests/test_webui_chat_interactions.js
.venv/bin/python -m pytest tests/test_api_server.py tests/test_manager_model_resolution.py -q
```

Browser acceptance for the new follow-up behavior remains separate from automated validation.

### Compact dialogs and Registry Advanced disclosure (2026-12-11)

**Status: UI correction implemented; focused automated validation and browser acceptance pending.**

User feedback after the Settings/Registry follow-up validation:

- The user confirmed the model-scoped projector Browse flow works correctly.
- Registry registration feedback was confirmed correct in-browser.
- Settings feedback behavior was confirmed correct: the green feedback bar remains visible on its current category and clears when switching to another category.
- The user reported that the reusable action popups (delete and similar confirmations) and the Set projector dialog had become unnecessarily large.
- The user also noted that Models → Registry → Advanced (manual registration by full file path) was less visible than Models → Manage → Advanced.

User-run validation immediately before these visual corrections:

- node --test tests/test_webui_chat_interactions.js: **28/28 passed**.
- .venv/bin/python -m pytest tests/test_api_server.py tests/test_manager_model_resolution.py -q: **174 passed in 86.17s**.
- Projector Browse, Registry feedback, and Settings feedback/category-switching were visually accepted by the user.

**Corrections committed:**

- Reusable confirmation dialogs now use a compact, content-sized layout (380px maximum width, automatic height, tighter padding/spacing and smaller heading/body text). Mobile action buttons remain compact and side-by-side rather than being forced into a full-width vertical stack.
- The Set projector dialog now uses a 480px maximum width, automatic height and a bounded 78dvh/640px maximum height. The file list remains within the dialog's scrollable content area; the separate model-directory browser is unchanged.
- Registry's Advanced: register by full file path disclosure now matches the Manage per-model Advanced summary treatment: 14px text, stronger contrast and 750 weight, plus hover and keyboard-focus visibility.
- Added focused Node regression assertions for compact confirmation/projector dialog sizing and Registry Advanced disclosure styling.

**Next validation:**

- [ ] node --check vramd/web/app.js
- [ ] node --test tests/test_webui_chat_interactions.js (now includes two additional visual-regression tests)
- [ ] Browser: verify delete/other confirmation popups are compact and content-sized.
- [ ] Browser: verify Set projector opens as a compact dialog, Browse still works, and a long file listing scrolls inside the dialog.
- [ ] Browser: verify Registry → Advanced has the same readable hierarchy as Manage → Advanced.
- [ ] Confirm no regression to the accepted Settings feedback or Registry registration feedback behavior.

No backend behavior or projector path-validation/security rules were changed.



### Registry refresh, removal, and projector selection correction (2026-12-11)

**Status: Implemented; local automated and browser validation pending.**

User-reported issues:
- Registry → Remove successfully unregistered a model, but the discovered-model list did not update.
- The Models → Refresh data button appeared to do nothing.
- Set projector still exposed manual path entry and a separate Browse workflow. The user clarified that a projector must be selected from the same directory as its model, so folder navigation and arbitrary path entry are unnecessary.
- An API log showed `BrokenPipeError` while writing a response after the client disconnected.

**Corrections committed:**
- Model removal now refreshes the application/model snapshots and rescans the currently selected Registry directory (falling back to the configured model directory). This updates the discovered row immediately after unregistering. Registry scans are serialized, so a rescan requested during an existing scan runs afterward instead of being silently dropped.
- The dashboard refresh now shares an in-flight refresh promise instead of silently dropping a click while the periodic poll is running.
- Models → Refresh data now shows a busy state, awaits the complete dashboard refresh, rescans the Registry directory, and reports completion or an error in the model-operation feedback area.
- Set projector is now a single same-directory selection list. It loads automatically when opened, lists only GGUF files beside the model, excludes the model file itself, and retains explicit Save association, Clear association, and Cancel actions. Manual path entry, Browse, folder navigation, and subfolder traversal have been removed from this popup. The registry now also enforces the same-directory rule for both explicit registration and later projector changes, so API/CLI callers cannot bypass the UI restriction.
- API response writing now treats BrokenPipeError, ConnectionResetError, and TimeoutError as a disconnected client, logging at DEBUG rather than reporting an unhandled API request failure. The server still performs the operation; this only handles failed response delivery.

**Files changed:** `vramd/web/app.js`, `vramd/web/index.html`, `vramd/web/style.css`, `vramd/api/server.py`, `vramd/models/registry.py`, `tests/test_webui_chat_interactions.js`, and `tests/test_model_registry_persistence.py`.

**Next validation:**
- [ ] `node --check vramd/web/app.js`
- [ ] `node --test tests/test_webui_chat_interactions.js`
- [ ] `.venv/bin/python -m pytest tests/test_model_registry_persistence.py tests/test_api_server.py -q` to validate same-directory projector enforcement and API behavior.
- [ ] Browser: remove a registered model and confirm its discovered row immediately changes to Register.
- [ ] Browser: click Refresh data during normal polling and confirm the button visibly refreshes, the discovered list is rescanned, and completion feedback appears.
- [ ] Browser: Set projector lists only GGUF files in the model's own directory, selects one, saves, and supports Clear association and Cancel. Confirm no Browse control or manual path field remains.
- [ ] Confirm API client disconnects no longer emit an unhandled BrokenPipeError traceback.

The previous 30/30 Node result predates these changes and is not validation of this checkpoint.


### Model-specific projector candidates (2026-12-11)

**Status: Implemented; local automated and browser validation pending.**

Browser feedback confirmed the picker was still too broad: it listed every GGUF file beside the selected model, including unrelated models and projectors. For models with no projector, the picker could therefore offer unrelated files.

**Correction:**
- Projector candidates now use the same exact model-stem naming convention as registry auto-detection: `mmproj-{model filename stem}*.gguf`, with the existing separator rules.
- The picker no longer lists arbitrary GGUF files, unrelated projectors, or neighboring model files.
- A model with no matching projector now gets an empty list and a clear “No projector matching this model” message.
- An already-associated projector in the same model directory remains selectable even if it uses a custom filename, so existing associations can still be changed or cleared.
- Projector selection is no longer a directory browser. The API returns the model-matched list directly.
- Added manager coverage for three models sharing one directory: Qwen3.5 and Qwen3-VL each see only their own projector; qwen2.5-coder sees none.
- Corrected a stale static-test boundary: `refresh` is now a non-async wrapper, so the test previously included the rest of the script when checking `refreshTopbar`.

**Files changed:** `vramd/models/registry.py`, `vramd/core/manager.py`, `vramd/web/app.js`, `vramd/web/index.html`, `tests/test_manager_projector_persistence.py`, `tests/test_webui_chat_interactions.js`, and `tests/test_api_server.py`.

**Next validation:**
- [ ] `node --check vramd/web/app.js`
- [ ] `node --test tests/test_webui_chat_interactions.js`
- [ ] `.venv/bin/python -m pytest tests/test_manager_projector_persistence.py tests/test_model_registry_persistence.py tests/test_api_server.py -q`
- [ ] Browser: Qwen3.5 lists only its matching projector.
- [ ] Browser: Qwen3-VL lists only its matching projector.
- [ ] Browser: qwen2.5-coder lists no projector candidates.
- [ ] Existing explicit/custom projector association remains visible and can be changed or cleared.

The previously reported 31/31 Node pass is from before this filtering change. The earlier API test failure was a stale static-test slice boundary, now corrected; the suite must be rerun to confirm.


## Projector picker follow-up correction (2026-12-11)

- Corrected the Set/Change projector action so it is blocked by the selected model's own residency, not by another model being active or globally tracked.
- Reduced the picker to a short status line and the file list; removed repeated explanatory/manual text.
- Added the same plug icon to the chat composer Tools control as the sidebar Tools / Plugins navigation item.
- Added focused static UI regression checks. Local browser and test validation remain pending.


## Quantization-independent projector matching (2026-12-11)

- The exact model-stem filter was too strict: the Qwen3.5 companion projector omits the model's `-Q4_K_M` quantization suffix.
- Projector discovery now strips a recognized terminal GGUF quantization suffix from the model stem before matching `mmproj-{model}*.gguf`.
- Focused manager coverage now uses quantized model filenames with companion projectors that omit the quant suffix, including dot- and hyphen-separated model quantization.
- Local tests and browser confirmation remain pending.
