# Implementation Closeout Audit (Temporary)

**Purpose:** Reconstruct every actionable, deferred, or acceptance-limited item found in the current roadmap/status documents and the retired `WEBUI_FOLLOWUP_ISSUES_TEMP.md`. Audit source, tests, and recorded user acceptance before deciding what remains. This file is temporary and must be reconciled into the permanent docs only after the audit is complete.

**Branch:** `vmm-sleep-wake`  
**Audit started:** 2026-12-13  
**Rule:** A feature is not marked complete merely because a roadmap says "implemented". Record source and regression evidence; distinguish software tests, browser acceptance, live-runtime acceptance, and intentionally deferred work. Do not repeat broad suites or risky GPU tests just to recreate evidence already recorded.

## Status legend

- [x] Verified complete at the evidence level required by the item.
- [~] Implemented or software-tested, but a specific acceptance/evidence gap remains.
- [ ] Not implemented, or not yet verified by this audit.
- **Deferred** means intentionally not scheduled until the stated condition/authorization. It is not a forgotten task.

## A. Priority 1: WebUI functional follow-ups

### A1. File-bearing inference progress (original item 0)

- [x] Manager reports image validation/admission and generation lifecycle stages before the image-bearing backend call.
- [x] CLI one-shot `run --image` and interactive `chat /image` pass the manager progress callback through to `LifecycleReporter`.
- [x] Keep ordinary non-TTY text chat silent while enabling progress for non-TTY chats that contain image/document attachments; interactive TTY output remains enabled and explicit `--quiet` suppresses it.
- [x] User-run focused CLI validation: `.venv/bin/pytest tests/test_cli_inference.py tests/test_cli_inference_streaming.py -q` passed **31/31** on 2026-12-13. This includes the text-only non-TTY silence regression and the file-bearing progress callback regression.
- [x] WebUI file-bearing path traced: the WebUI submits chat over scheduler-backed SSE; the API stages image uploads, forwards manager progress events as SSE, the SSE parser recognizes them, and the chat UI updates the request's preparing/running status.
- [~] The CLI file-bearing regression uses a fake Manager to verify attachment construction and progress display. It does not prove a real model/backend emits progress during image processing.
- [~] The multimodal llama.cpp backend currently submits `chat_completion` with `stream: false`. The manager emits `generating` immediately before this blocking call; no incremental backend progress is emitted while image processing/generation is underway. The final content event arrives after the call returns.
- [ ] Decide from the original requirement whether lifecycle-stage visibility is sufficient, or whether P1.0 requires meaningful progress during the backend's blocking multimodal work. If the latter, design and implement a supported backend/worker diagnostic-progress path and test it end to end.
- [ ] Verify interactive TTY progress and explicit `--quiet` suppression with focused tests or user-run checks if not already covered by existing tests.
- **Audit result:** CLI lifecycle reporting is now regression-tested, and the WebUI/API/SSE progress path is present in source. P1.0 is not yet closed because current progress stops at the start of the blocking multimodal backend request; the exact acceptance threshold must be resolved before claiming completion.

### A2. Manage → Advanced focus retention (original item 1)

- [x] Source guard prevents transient schema-refresh failures from rebuilding an already-rendered editor.
- [x] JavaScript regression is included in the user-run 107/107 Node suite.
- [ ] Browser acceptance: keep an Advanced text input focused through a real automatic refresh; verify typing continues, caret/selection remains stable, and unsaved value is preserved.
- [ ] Verify ordinary refresh still updates model/runtime information.
- **Audit result:** Source/software-tested; browser acceptance remains open. This is a focused interaction check, not a redesign reopening.

### A3. Registered-model metadata cache diagnostics (original item 2)

- [x] Cache distinguishes unchanged model/projector hits.
- [x] Fingerprint change with matching SHA-256 reuses metadata and refreshes the lightweight fingerprint.
- [x] Changed content triggers metadata reinspection and persistence.
- [x] Temporary-file regression coverage is included in the user-run 1,184 Python suite.
- [x] Audit startup log wording: INFO summaries explicitly distinguish metadata cache hit, metadata reinspection, and hash-verified metadata reuse; DEBUG logs include per-file role/action/path.
- [x] Confirm software regression coverage for unchanged cache hits, fingerprint-only changes, changed content, forced reinspection, and projector association is recorded in `DEVELOPMENT_STATUS.md` and included in the documented 1,184-test suite.
- [x] Resolve live-file-mutation question: the later Development Status explicitly says a deliberate live model-file change is not required for software regression acceptance; deterministic temporary-file regression coverage is the acceptance evidence. Do not schedule a real model-file mutation unless a new defect requires it.
- **Audit result:** Source, diagnostics, and deterministic software coverage are implemented. The Roadmap's older remaining-work sentence is stale and should be reconciled to match Development Status.

### A4. App-style confirmation dialogs (explicitly deferred)

- [x] Inventory all WebUI scripts referenced by the current page; no native `window.confirm` or `window.prompt` calls remain in those scripts.
- [x] Implement reusable centered application-styled confirmation/prompt dialog matching the Settings modal design (`confirmation-dialog.js`, shared markup and CSS).
- [x] Preserve explicit confirmation/cancellation semantics; destructive confirmation defaults focus to Cancel and only resolves true on explicit confirmation.
- [x] Cover keyboard operation (Escape, Tab/Shift+Tab focus trap), focus restoration, accessible dialog semantics, responsive layout, and reduced motion.
- [x] Add automated confirmation/cancellation/prompt regression tests; test asserts all 12 confirmation sites use the helper and no native `window.confirm` remains in `app.js`.
- [ ] User browser acceptance of representative destructive confirmation and text-entry prompt flows.
- **Audit result:** The old deferred item has since been implemented in source and regression-tested. It is no longer an unimplemented feature; only explicit browser acceptance is not located in the current acceptance record. Reclassify as implemented / browser check pending, not deferred-not-implemented.

### A5. Queue-enabled chat and transient queue-state visibility

- [x] Scheduler-backed streaming submission and request-scoped lifecycle/cancellation/message routing.
- [x] Composer is released after scheduler admission; multiple accepted requests can remain in flight independently.
- [x] New Chat and conversation switching work while admitted requests remain active.
- [x] Queue counters and per-chat queued/working indicators implemented and regression-tested.
- [x] User browser acceptance of submission, queue/activity feedback, navigation, cancellation, and error paths recorded.
- [~] Deliberately slowed/observable queue scenario was left as optional because transitions were often under one second. Re-run only if a concrete ambiguity/regression warrants it.
- **Audit result:** Accepted in normal browser workflow; intermediate-state inspection is a caveat, not a known defect.

### A11. Queue/wake navigation, request ownership, and attachment revision

- [x] Submission is not rejected solely because model load/WAKE is in progress; model/options are captured before scheduler admission.
- [x] Once conversation/request identity exists, an awaiting-admission request can detach from the shared composer so the user can navigate or start New Chat.
- [x] Composer release and draft cleanup are scoped to the owning conversation and submitted revision; a newer draft or attachment is not cleared by a delayed admission callback.
- [x] Attachment add/remove operations advance composer ownership revision.
- [x] Focused helper/SSE/WebUI regression coverage and user browser acceptance are recorded in the retired checklist.
- **Audit result:** Historical implementation and browser acceptance are recorded as complete. Preserve the brief initial-preparation navigation guard; it is intentional.

### A6. Current/Recent sidebar, pinning, favicon

- [x] Current contains pinned conversations; Recent contains unpinned conversations.
- [x] Selecting Recent does not promote or reorder; submission promotes only after scheduler admission.
- [x] New WebUI conversations start pinned.
- [x] Shared selected styling and pin/delete/rename affordances work in both groups.
- [x] Recent is counted/collapsible under History.
- [x] Favicon is visible after cache-busting URL.
- [x] User browser acceptance and focused regression evidence recorded.
- **Audit result:** Accepted. Reopen only on a reproducible regression.

### A7. History side preview

- [x] Preview remains on History; switching entries updates the preview; close preserves History scroll/search/filter state.
- [x] Preview is read-only and isolated from active chat/composer/draft; explicit send action navigates to the intended conversation.
- [x] Responsive and accessible behavior covered.
- [x] Focused Node/browser acceptance recorded (14/14 at final layout checkpoint).
- **Audit result:** Accepted. Reopen only on a reproducible regression.

### A8. Sidebar conversation rename and conversation-aware chat header

- [x] Rename works from Current, Recent, and History; does not alter recency/order.
- [x] Header follows saved conversation identity, New Chat, switching, rename, and navigation restoration.
- [x] Focused Python/Node and browser acceptance recorded.
- **Audit result:** Accepted. Reopen only on a reproducible regression.

### A9. Per-message generation statistics and durable IDs

- [x] Completed assistant messages persist elapsed time, completion tokens, and tokens/sec.
- [x] Durable message IDs and scheduler request IDs are separately rendered.
- [x] Restore, retry, branch, legacy, failed, cancelled, and incomplete cases are covered.
- [x] User-run database/API and Node tests plus browser acceptance recorded.
- **Audit result:** Accepted. Reopen only on a reproducible regression.

### A10. Composer generation/loading indicator

- [x] Composer indicator remains visible through submission, queueing, preparation, loading/waking, generation, and cancellation.
- [x] Indicator derives from active requests in the selected conversation; terminal requests clear it.
- [x] Focused Node and browser acceptance recorded.
- **Audit result:** Accepted. Reopen only on a reproducible regression.

### A12. WebUI startup performance and Registry workflow

- [x] Expensive model/projector metadata inspection and model-directory discovery moved into backend startup before HTTP readiness.
- [x] Startup emits visible INFO progress and ordinary model-list/discovery refreshes reuse prepared results.
- [x] User observed cold-start preparation once, then approximately one-second subsequent starts; user confirmed WebUI navigation no longer stalls.
- [x] Registry lists all registered models independently of the discovery directory.
- [x] Registration progress is visible in WebUI and CLI; unregister remains a Registry action, not a Manage runtime action.
- [x] Projector picker is model-specific and supports clear/cancel; projector association persistence is covered.
- **Audit result:** Current Development Status records these as closed and user-validated. Preserve as completed scope; no new work absent regression.

## B. Scheduling and same-model parallel inference

### B1. Selectable model scheduling policy

- [x] `scheduler.model_selection_policy` supports `drain_active` and `fair`; default is `drain_active`.
- [x] `drain_active` replenishes active-model parallel slots until queued work drains; `fair` yields at a parallel-batch boundary.
- [x] Verify deterministic scheduler policy tests exist: `test_scheduler_drain_active_policy_replenishes_slots_until_model_queue_is_empty` and `test_scheduler_yields_after_parallel_model_batch_to_prevent_starvation`.
- [x] Verify manager lifecycle tests cover fair rotation, retaining the model when no competitor waits, and keeping a drain-active model awake while same-model work remains queued.
- [x] These tests are in the current branch and are covered by the user's latest full Python suite run; the old temporary check marked pending is superseded.
- **Audit result:** Both policies and deterministic scheduler/manager coverage are implemented. Do not require multi-model hardware stress to close the software policy item.

### B2. Same-model concurrency and private worker IPC

- [x] Scheduler admits up to configured per-model capacity and leaves excess requests queued (model-free tests).
- [x] Different-model work cannot switch while active-model requests are running/cleaning up (model-free tests).
- [x] Per-request streaming, cancellation, errors, and conversation association are isolated in scheduler/IPC implementation.
- [x] API queue consumer capacity follows configured parallel capacity.
- [x] Custom llama.cpp fork built; targeted VMM tests passed 3/3.
- [x] Model-free private-IPC concurrency/cancellation and cancellation-before-dispatch tests passed.
- [x] Manager preparation/failure/cancellation/final-cleanup sibling-request regression tests are recorded as passing.
- [~] Real-runtime same-model concurrency was browser-tested at capacity 2: two simultaneous inferences succeeded.
- [ ] Exceed capacity with a third request and verify it remains queued without loss. Historical browser report said additional requests could not be submitted; subsequent wake/navigation fixes may have resolved this, so inspect current source/tests and decide whether a safe browser check is still needed.
- [ ] Verify a different model queued behind same-model active work drains only after safe switching.
- [ ] Verify throughput/memory/cancellation/stability under the real target worker only if a safe, explicitly authorized runtime window is available.
- **Boundary:** Do not repeat the prior attempt to sleep both retained models; it crashed the PC and is inconclusive. The observed two-model-loaded limitation was identified by the user as host/computer-side, not an application defect. Do not track it as an app bug.

### B4. Active-model selection after unload

- [x] Shared model-selection helper prefers an awake worker, then active retained worker, then another retained worker, then registered default.
- [x] Node regression coverage exercises the fallback order.
- [ ] Browser acceptance of New Chat selecting the remaining resident model after another model is unloaded is not separately located in the historical acceptance record.
- **Audit result:** Source and automated regression fix are recorded; keep only browser confirmation pending if that scenario is important to close.

### B3. Active-model queue draining / lifecycle invariants

- [x] The intended `drain_active` behavior is documented and implemented.
- [x] Scheduler source documents and implements drain-active slot replenishment until the active model queue is empty.
- [x] Manager source retains the active model when same-model queued work remains under `drain_active`; fair mode releases it only when a competing model is waiting.
- [x] Lifecycle tests cover preparation sharing, sleep deferred until the last parallel request finishes, generation failure abort after sibling drain, and cancellation waiting for sibling completion.
- [x] Scheduler tests cover both drain-active replenishment and fair rotation/starvation prevention.
- **Audit result:** Deterministic source/test audit passes. Real-runtime queueing beyond capacity and cross-model switching remain separate runtime acceptance checks, not missing scheduler implementation.

## C. Other current roadmap items that need explicit status checks

### C1. Priority 2 Monitoring

- [x] Runtime overview, worker states, telemetry live/stale/unavailable states, request details, refresh behavior, health-first API indicator, and asset-serving fix are recorded as browser-accepted.
- **Audit result:** Roadmap and status describe P2 as complete. No new work absent regression.

### C2. Priority 3 CLI / TTY

- [x] Interactive TTY acceptance, help, completion/history, Ctrl-C recovery, piping/non-TTY output, and a model load/unload/inference session are recorded as passed.
- [ ] Check the latest `DEVELOPMENT_STATUS.md` does not retain stale pending CLI items that conflict with P3 complete in the roadmap.
- **Audit result:** Roadmap says no separate CLI acceptance remains open; this is a documentation consistency check only.

### C3. Priority 4 measured admission and retained-worker multimodal lifecycle

- [x] 16-layer / 6,144-context calibration matrix: 15/15 runs; 543 CUDA samples; minimum free memory 617.95 MiB, 105.95 MiB above 512 MiB reserve.
- [x] Archive SHA-256 and evidence SHA-256 recorded in the roadmap.
- [x] Retained-worker calibration capability and software regression coverage recorded complete.
- [ ] Bounded managed multimodal lifecycle probe on the same retained worker: wake, process calibrated JPEG fixture, capture diagnostics, sleep, repeat once.
- [ ] Review run record and diagnostic collection path during that authorized hardware acceptance.
- **Status:** HARDWARE ACCEPTANCE PENDING. Production profile registry must remain empty; image-bearing requests remain fail-closed. Do not rerun the completed 15-run matrix. Only proceed with explicit user authorization and a stable idle-GPU window.

### C4. Priority 5 CUDA allocator separation

- [x] Build configuration confirms `GGML_CUDA_NO_POOL_VMM=ON`, `GGML_CUDA_NO_VMM=OFF`.
- [x] Source-path and representative runtime evidence recorded.
- [x] Targeted VMM CTests passed 3/3.
- **Audit result:** P5 pass at compiled source-path and representative runtime level; no per-allocation trace is claimed. No further task for this build.

### C5. Priority 6 Tools/Plugins design

- [ ] Decide supported integration types/protocols for first release.
- [ ] Specify declarative manifest, identity/versioning/compatibility/provenance/permissions/integrity.
- [ ] Define discovery, registration, installation, and removal as distinct user workflows.
- [ ] Define credential storage/redaction/rotation and per-plugin access boundaries.
- [ ] Security-review constrained execution, audit/provenance, timeout/cancellation, resource admission, and worker lifecycle coordination before execution is implemented.
- **Status:** DESIGN ONLY. Catalog/allowlist/API/UI/storage are implemented but dormant; no code execution or external connections are authorized.

### C6. Priority 7 Library and PDF browser acceptance

- [x] TXT/Markdown/PDF storage, bounded extraction, attachment snapshots, local Add files flow, and parser regression evidence are described as implemented.
- [ ] Dedicated Library/PDF browser acceptance for page/text limits, scanned-file feedback, API snapshots, and follow-up after source deletion.
- [ ] Browser acceptance for Add files, PDF extraction feedback, text-budget accounting, saved conversation restoration, and confirmation uploads remain in Library.
- [ ] Stronger hostile-PDF isolation in a resource-limited subprocess only if required before broadening exposure.
- [ ] Search/indexing/retrieval requires separate design; do not silently inject Library content into prompts.
- **Status:** Browser acceptance explicitly deferred by user choice. Do not schedule until reauthorized. Search/indexing/retrieval remains separate future design.

### C7. Latest regression-count consistency

- [ ] Reconcile the current documentation baseline of 1,184 Python / 107 Node with the latest user-reported full Python result of 1,156 passed in 132.92s (2026-12-13); the separate context-trimming Node tests also passed, but the latest full Node count is not confirmed by the current conversation evidence. Confirm exact command, commit, and whether the 1,184/107 documentation baseline is stale before changing the permanent baseline.
- **Status:** Documentation/result-count discrepancy identified. Do not silently choose one count.

### C8. Other explicitly unavailable capabilities / scope boundaries

- [x] Conversation archive is not available; the conversation API has no archive operation.
- [x] Chat system instructions, separate context overrides, and custom response formatting are not exposed by the current Chat API.
- [x] Application Restart remains disabled until a supported supervisor/restart operation exists; Exit is orderly shutdown.
- [x] Terminal streaming and safe log reading remain unavailable until bounded API endpoints exist; do not expose shell or arbitrary filesystem access.
- [x] Plugin catalog remains declarative metadata/dormant permissions only; no installation, external connection, executable plugin, or model-initiated tool invocation is authorized.
- **Status:** These are documented capability boundaries, not accidentally omitted implementation tasks. Keep them out of the active work queue unless product scope is explicitly changed.

## D. Permanent-document consistency checks

- [ ] Reconcile the Priority 1 heading/status with the remaining A2/A3 follow-ups; avoid saying all P1 work is complete while explicit acceptance tasks remain.
- [ ] Ensure original Priority 1 item 0 is retained and visible in the permanent roadmap/status.
- [ ] Reconcile original Priority 1 item 2: retain the completed cache-diagnostic implementation and deterministic tests, but remove the stale Roadmap sentence claiming log wording and a live file-change test remain; the later Development Status records those as implemented / not requiring a live mutation.
- [x] App-style confirmation dialogs are present in current source and covered by `tests/test_confirmation_dialog.js`; change the permanent docs from deferred-not-implemented to implemented, with browser acceptance status stated accurately.
- [x] B1/B3 source and deterministic test coverage audited; retain only the live-runtime capacity/queueing acceptance gap under B2.
- [ ] Keep P4 hardware acceptance separate from P1 WebUI work and preserve the fail-closed/empty-profile boundary.
- [ ] Keep P7 browser acceptance deferred unless the user reauthorizes it.
- [ ] Preserve the historical distinction between software tests, browser acceptance, real-runtime acceptance, and hardware stress.

## E. Audit execution log

| Date | Area | Finding / evidence | Decision |
|---|---|---|---|
| 2026-12-13 | Initial reconstruction | Recovered the retired 783-line WebUI tracker from the parent of its deletion commit; compared its remaining-work sections with current `ROADMAP.md` and `DEVELOPMENT_STATUS.md`. | Checklist reconstructed. |
| 2026-12-13 | P1 metadata cache | Inspected manager startup logging and lifecycle cache events. INFO distinguishes cache hit, reinspection, and hash-verified reuse; DEBUG records per-file actions. Later Development Status says live model-file mutation is not required because deterministic temporary-file coverage exists. | Source/software evidence found; Roadmap wording is stale. |
| 2026-12-13 | App-style confirmations | Inspected all current WebUI script references, reusable helper, markup, CSS, and `tests/test_confirmation_dialog.js`. Twelve confirmation call sites use the helper; no native confirmation calls remain in the page scripts. | Implemented and automated-tested; browser acceptance not found. |
| 2026-12-13 | Scheduling policy | Inspected scheduler and manager code plus deterministic scheduler/manager lifecycle tests for drain-active, fair rotation, and sibling-safe cleanup. | Source/test audit passed; live over-capacity browser acceptance remains open. |
| 2026-12-13 | Queue/wake ownership | Recovered the historical queue/wake navigation and request-ownership fixes, including attachment revision protection and browser acceptance. | Historical implementation/acceptance recorded complete. |
| 2026-12-13 | Active-model selection | Confirmed shared fallback helper and Node regression coverage in the current branch. | Source/test complete; separate browser check not located. |
| 2026-12-13 | Startup and Registry | Compared current Development Status, Roadmap, WebUI interaction tests, and source references for startup preparation, registration progress, registry separation, and projector picker behavior. | Recorded complete/user-validated. |
| 2026-12-13 | Capability boundaries | Reconciled the unavailable archive, chat override, restart, terminal/log, plugin-execution, and Library retrieval capabilities against the Priority 1/6/7 scope notes. | Confirmed as explicit boundaries, not lost implementation work. |

**Do not delete this file until every active audit row is resolved and all durable deferred decisions and remaining tasks are reconciled into the permanent documentation.**


## F. Additional implementation work identified after the closeout audit

### F1. Per-turn image context resolution

- [x] Add a projector-independent resolver in `vramd/api/image_context.py`. It selects current-turn images first, supports explicit image references (including ordinal and plural references), reactivates a recent image for image-directed deictic follow-ups, and defaults unrelated/answer-focused follow-ups to text-only.
- [x] Apply filtering to persistent conversation turn submission and queued-context refresh before image materialization and workload classification. Preserve historical message text, Library parts, and stored attachment records; omit unselected image-only historical messages from inference.
- [x] Add focused resolver tests and API regressions for repeated image follow-up, answer-focused text-only follow-up, newer-image replacement, older-image ordinal selection, multiple-image selection, and unrelated text.
- [~] The resolver is heuristic and currently defaults ambiguous references to text-only rather than prompting for clarification. Add a user-facing clarification path and compact manual image-context override.
- [ ] Verify the queued worker path re-resolves the selected images immediately before dispatch and that unselected historical images never reach `describe_image_workload()`.
- [ ] Add end-to-end UI support for manual reactivation/selection of prior images.
- [ ] Add a focused full API regression for selecting an older image and multiple images from a conversation with several image turns.
- **Status:** BACKEND BASELINE IMPLEMENTED; focused local tests still need to be run. Clarification UX, manual override, and queued-worker integration acceptance remain open.

- [ ] Replace unconditional historical-image replay with per-turn image-context selection. The current conversation reconstruction resolves image attachments from prior user messages, and workload classification scans the reconstructed history. Consequently, a text-only follow-up can be classified as multimodal and resend an earlier image even when the user is discussing the previous answer rather than the image.
- [ ] Preserve the full textual conversation history and retain uploaded images in their original message/attachment records. Do not solve this by deleting old attachments or globally dropping image history.
- [ ] Introduce an explicit active-image-context resolution step before multimodal workload classification and inference preparation. Only selected images for the current turn should be materialized into the inference messages and passed to `describe_image_workload()`.
- [ ] Apply these intended behaviours:
  - A newly attached image takes priority; do not automatically include unrelated images from earlier turns.
  - A follow-up that clearly asks another question about a previously discussed image can reactivate that image.
  - A follow-up about the previous assistant answer or its subject, without referring back to the image, should remain text-only.
  - A user can explicitly refer back to an older image; resolve and include that particular image.
  - When the user explicitly refers to multiple images, include only those images.
  - When the reference is genuinely ambiguous, ask the user which image they mean rather than silently sending every historical image.
- [ ] Provide a user-controlled fallback/override to include a previous image when automatic context resolution does not select the intended image. Keep the interaction compact and consistent with the existing composer.
- [ ] Keep the resolver independent of the vision/mmproj path: it must not load or invoke the projector merely to decide which images are relevant. Use conversation text and attachment/message metadata for the decision.
- [ ] Add focused regression coverage for: repeated questions about one image; text-only discussion of an assistant answer after an image turn; a second new image replacing the first as active context; explicit reference to an older image; explicit reference to multiple images; ambiguous references; and ensuring unrelated historical images are not sent.
- [ ] Verify that a turn with no selected image follows the ordinary text-only inference path, even when the conversation contains older image attachments.
- **Status:** DESIGN AGREED; NOT IMPLEMENTED. The user confirmed that real conversations include these distinct patterns and approved adding this work to the implementation closeout tracker. Do not treat the current historical-image replay behaviour as the desired final behaviour.

| Date | Area | Finding / evidence | Decision |
|---|---|---|---|
| 2026-12-13 | Per-turn image context | Traced persistent conversation reconstruction in `vramd/api/server.py`: prior user messages are reconstructed with image attachments, and `describe_image_workload()` scans the full reconstructed message history. This explains why a later text-only turn can still invoke multimodal processing. | Record a new implementation item: preserve textual history and stored attachments, but resolve only the image context relevant to each turn. |
