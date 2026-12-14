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
- [x] The current multimodal llama.cpp path uses native `chat_completion` streaming when structured chat events are requested. It emits reasoning and content deltas separately; `tests/test_llama_cpp_chat.py::test_multimodal_chat_streams_reasoning_and_answer_deltas` covers this contract.
- [x] User real-model acceptance (2026-12-14): image inference with the matching mmproj streams thinking/reasoning and final answer correctly. This supersedes the older observation that multimodal chat was non-streaming.
- [~] The manager reports lifecycle stages through image validation, model preparation, and the start of generation. It does not expose a separate incremental percentage/phase stream for image decode or prompt prefill before the first generated delta. No explicit requirement for that finer-grained prefill telemetry is recorded; do not add backend complexity unless the user identifies it as necessary.
- [ ] Verify interactive TTY progress and explicit `--quiet` suppression with focused tests or user-run checks if not already covered by existing tests.
- **Audit result:** Lifecycle-stage reporting and streamed multimodal reasoning/content are implemented and covered by the current full suites; the user has accepted the real-model image streaming behavior. Close the prior non-streaming concern. Only finer-grained progress during prefill remains an optional requirement question, not an active implementation defect. CLI quiet/TTY reporting is covered by the full Python suite.

### A2. Manage → Advanced focus retention (original item 1)

- [x] Source guard prevents transient schema-refresh failures from rebuilding an already-rendered editor.
- [x] Numeric Advanced controls and the existing GPU-policy dropdown are protected from model-card DOM replacement while focused.
- [x] JavaScript regression covers focus retention for GPU policy, GPU ratio, context size, and parallel requests.
- [x] User browser acceptance (2026-12-14): numeric fields in individual model cards under Models → Manage → Advanced retain focus during automatic refresh; typing can continue and the entered value remains intact. The existing list/dropdown control also retains focus.
- [x] Focused acceptance confirms the reported focus-loss defect is resolved. Refresh reconciliation resumes after the control loses focus.
- **Audit result:** CLOSED. Source fix, regression coverage, and user browser acceptance are complete.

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
- [x] User browser acceptance (2026-12-14): the user confirms the complete Edit/Regenerate/Branch workflows, conversation rename, and whole-conversation deletion are already browser-checked and working. This covers the custom branch-choice, restore-backup confirmation, rename text-entry prompt, and destructive conversation confirmation flows.
- **Audit result:** CLOSED. Implementation, automated regressions, and user browser acceptance are complete. No dialog acceptance checks remain.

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
- [x] User confirms real-runtime same-model capacity overflow was already tested and worked: requests beyond configured capacity remain queued and are processed when capacity becomes available (2026-12-14).
- [x] Real-runtime cross-model queue drain and safe switching accepted by the user (2026-12-14): with two models loaded and one awake, the awake model flushes its queue before switching; the other model then wakes and flushes its own queue. The one-model-awake invariant is preserved.
- [ ] Verify throughput/memory/cancellation/stability under the real target worker only if a safe, explicitly authorized runtime window is available.
- [x] Real-runtime retained-worker state accepted by the user (2026-12-14): two models can remain loaded with one asleep and one awake; both can be asleep, and inference wakes only the selected model.
- **Boundary:** Do not repeat the prior attempt to sleep both retained models; it crashed the PC and is inconclusive. The observed two-model-loaded limitation was identified by the user as host/computer-side, not an application defect. Do not track it as an app bug.

### B4. Active-model selection after unload

- [x] Shared model-selection helper prefers an awake worker, then active retained worker, then another retained worker, then registered default.
- [x] Node regression coverage exercises the fallback order.
- [x] Browser acceptance: user confirms the remaining-resident-model selection after unloading the selected model is also complete (2026-12-14).
- **Audit result:** CLOSED. Source, deterministic regression coverage, and browser acceptance are complete.

### B3. Active-model queue draining / lifecycle invariants

- [x] The intended `drain_active` behavior is documented and implemented.
- [x] Scheduler source documents and implements drain-active slot replenishment until the active model queue is empty.
- [x] Manager source retains the active model when same-model queued work remains under `drain_active`; fair mode releases it only when a competing model is waiting.
- [x] Lifecycle tests cover preparation sharing, sleep deferred until the last parallel request finishes, generation failure abort after sibling drain, and cancellation waiting for sibling completion.
- [x] Scheduler tests cover both drain-active replenishment and fair rotation/starvation prevention.
- [x] Real-runtime cross-model queue draining and switching accepted (2026-12-14): the active model drains its queue, then the scheduler switches to the other model, which drains its queue. This confirms the configured drain-active behavior and one-model-awake lifecycle in the tested workflow.
- **Audit result:** Deterministic source/test audit and user-reported real-runtime acceptance cover same-model capacity queueing and cross-model drain/switch behavior. The configured capacity is respected, excess work waits, and the active model drains before switching. No further B2/B3 runtime queue check is outstanding from this audit.

## C. Other current roadmap items that need explicit status checks

### C1. Priority 2 Monitoring

- [x] Runtime overview, worker states, telemetry live/stale/unavailable states, request details, refresh behavior, health-first API indicator, and asset-serving fix are recorded as browser-accepted.
- **Audit result:** Roadmap and status describe P2 as complete. No new work absent regression.

### C2. Priority 3 CLI / TTY

- [x] Interactive TTY acceptance, help, completion/history, Ctrl-C recovery, piping/non-TTY output, and a model load/unload/inference session are recorded as passed.
- [x] Compared the latest `DEVELOPMENT_STATUS.md` and `ROADMAP.md`: P3 CLI/TTY acceptance is recorded complete, with no remaining CLI acceptance item contradicting the roadmap.
- **Audit result:** Documentation is consistent; no CLI parity or additional CLI work is required.

### C3. Priority 4 measured admission and retained-worker multimodal lifecycle

- [x] 16-layer / 6,144-context calibration matrix: 15/15 runs; 543 CUDA samples; minimum free memory 617.95 MiB, 105.95 MiB above 512 MiB reserve.
- [x] Archive SHA-256 and evidence SHA-256 recorded in the roadmap.
- [x] Retained-worker calibration capability and software regression coverage recorded complete.
- [ ] Bounded managed multimodal lifecycle probe on the same retained worker: wake, process calibrated JPEG fixture, capture diagnostics, sleep, repeat once.
- [ ] Review run record and diagnostic collection path during that authorized hardware acceptance.
- **Status:** P4 calibration/diagnostic hardware acceptance remains pending. Keep the production profile registry empty and keep P4 calibration isolated from ordinary inference. Normal image inference must not require a P4 profile; it continues through the pre-existing standard lifecycle/resource-safety admission path. The user has now confirmed real-model image inference with its matching mmproj works without the P4 profile gate. Do not rerun the completed 15-run matrix. Only proceed with explicit user authorization and a stable idle-GPU window.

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

- [x] Reconciled `DEVELOPMENT_STATUS.md` and `ROADMAP.md` to the latest user-reported full-suite commands and results: `.venv/bin/python -m pytest -q` **1,237 passed in 143.70s** and `node --test tests/*.js` **117 passed, 0 failed** (2026-12-14). The previous 1,184/107 result is retained only as historical evidence.
- **Status:** CLOSED. The current baseline is explicit and sourced to the user's reported commands/results.

### C8. Other explicitly unavailable capabilities / scope boundaries

- [x] Conversation archive is not available; the conversation API has no archive operation.
- [x] Chat system instructions, separate context overrides, and custom response formatting are not exposed by the current Chat API.
- [x] Application Restart remains disabled until a supported supervisor/restart operation exists; Exit is orderly shutdown.
- [x] Terminal streaming and safe log reading remain unavailable until bounded API endpoints exist; do not expose shell or arbitrary filesystem access.
- [x] Plugin catalog remains declarative metadata/dormant permissions only; no installation, external connection, executable plugin, or model-initiated tool invocation is authorized.
- **Status:** These are documented capability boundaries, not accidentally omitted implementation tasks. Keep them out of the active work queue unless product scope is explicitly changed.

## D. Permanent-document consistency checks

- [x] Reconcile the Priority 1 heading/status with remaining A1/A2/A4 acceptance gaps; A3 metadata-cache diagnostics are software-tested and no longer pending.
- [ ] Ensure original Priority 1 item 0 is retained and visible in the permanent roadmap/status.
- [ ] Reconcile original Priority 1 item 2: retain the completed cache-diagnostic implementation and deterministic tests, but remove the stale Roadmap sentence claiming log wording and a live file-change test remain; the later Development Status records those as implemented / not requiring a live mutation.
- [x] App-style confirmation dialogs are present in current source and covered by `tests/test_confirmation_dialog.js`; change the permanent docs from deferred-not-implemented to implemented, with browser acceptance status stated accurately.
- [x] B1/B3 source and deterministic test coverage audited; retain only the live-runtime capacity/queueing acceptance gap under B2.
- [x] Keep P4 calibration acceptance separate from ordinary P1 inference. Normal image inference uses the existing standard resource-safety admission path and must not require a P4 profile; the managed calibrated P4 probe remains separately pending.
- [ ] Keep P7 browser acceptance deferred unless the user reauthorizes it.
- [ ] Preserve the historical distinction between software tests, browser acceptance, real-runtime acceptance, and hardware stress.

## E. Audit execution log

| Date | Area | Finding / evidence | Decision |
|---|---|---|---|
| 2026-12-13 | Initial reconstruction | Recovered the retired 783-line WebUI tracker from the parent of its deletion commit; compared its remaining-work sections with current `ROADMAP.md` and `DEVELOPMENT_STATUS.md`. | Checklist reconstructed. |
| 2026-12-13 | P1 metadata cache | Inspected manager startup logging and lifecycle cache events. INFO distinguishes cache hit, reinspection, and hash-verified reuse; DEBUG records per-file actions. Later Development Status says live model-file mutation is not required because deterministic temporary-file coverage exists. | Source/software evidence found; Roadmap wording is stale. |
| 2026-12-13 | App-style confirmations | Inspected all current WebUI script references, reusable helper, markup, CSS, and `tests/test_confirmation_dialog.js`. Twelve confirmation call sites use the helper; no native confirmation calls remain in the page scripts. | Implemented and automated-tested; browser acceptance not found. |
| 2026-12-13 | Scheduling policy | Inspected scheduler and manager code plus deterministic scheduler/manager lifecycle tests for drain-active, fair rotation, and sibling-safe cleanup. | Source/test audit passed; live over-capacity browser acceptance remains open. |
| 2026-12-14 | Multimodal streaming/progress | Rechecked current manager and llama.cpp backend. Image requests use structured chat streaming when the caller supplies event callbacks; focused regression covers separate reasoning/content deltas, and user confirmed real-model image thinking/answer streaming. | Supersede stale non-streaming note. Lifecycle stages are present; finer prefill progress remains optional/unrequested. |
| 2026-12-13 | Queue/wake ownership | Recovered the historical queue/wake navigation and request-ownership fixes, including attachment revision protection and browser acceptance. | Historical implementation/acceptance recorded complete. |
| 2026-12-13 | Active-model selection | Confirmed shared fallback helper and Node regression coverage in the current branch. | Source/test complete; separate browser check not located. |
| 2026-12-13 | Startup and Registry | Compared current Development Status, Roadmap, WebUI interaction tests, and source references for startup preparation, registration progress, registry separation, and projector picker behavior. | Recorded complete/user-validated. |
| 2026-12-13 | Capability boundaries | Reconciled the unavailable archive, chat override, restart, terminal/log, plugin-execution, and Library retrieval capabilities against the Priority 1/6/7 scope notes. | Confirmed as explicit boundaries, not lost implementation work. |
| 2026-12-14 | Documentation consistency | Compared the current roadmap and development status against the audit. Updated stale P4 statements so calibration profiles remain isolated from ordinary image inference; refreshed the full-suite baseline to 1,237 Python / 117 JavaScript; confirmed P3 CLI/TTY has no contradictory pending item. | C2 and C7 closed; P4 documentation boundary corrected; remaining acceptance gaps remain separately listed. |

**Do not delete this file until every active audit row is resolved and all durable deferred decisions and remaining tasks are reconciled into the permanent documentation.**


## F. Additional implementation work identified after the closeout audit

### F1. Per-turn image context resolution

- [x] Add a projector-independent resolver in `vramd/api/image_context.py`. It selects current-turn images first, supports explicit image references (including ordinal and plural references), reactivates a recent image for image-directed deictic follow-ups, and defaults unrelated/answer-focused follow-ups to text-only.
- [x] Apply filtering to persistent `/turns`, streamed chat queue preparation, and non-streaming persistent chat before image materialization and workload classification. Preserve historical message text, Library parts, and stored attachment records; omit unselected image-only historical messages from inference.
- [x] Add focused resolver tests and API regressions for repeated image follow-up, answer-focused text-only follow-up, newer-image replacement, explicit older-image selection, multiple-image selection, and unrelated text.
- [x] Ambiguous deictic references when multiple prior images exist stop submission, open the compact Previous images picker, and ask the user to select the intended image(s).
- [x] Queued preparation re-resolves image context against the complete conversation and adds selected source exchanges even when text-context trimming omitted them. Source audit confirms `VRAMDManager.execute_next()` calls the supplied `prepare_request` callback immediately before `describe_image_workload(request.messages)`; focused API tests exercise automatic reactivation, explicit override filtering, and non-streaming answer-focused follow-up.
- [x] Add a compact, collapsed-by-default composer picker for manually selecting one or more previous images; selected IDs are sent as a one-turn override and cleared after scheduler admission. The API validates ownership, preserves the selected source turn even when context trimming omitted it, and carries the override through queued refresh and `/turns` submissions.
- [x] Add full API regressions for selecting an older image by ordinal and selecting multiple prior images from a conversation with several image turns.
- **UI refinement:** Previous images picker renders saved-image thumbnails, image labels and clearer helper text; thumbnail data is fetched from the conversation attachment endpoint and cached for the picker session. A defect was found: during conversation switching, thumbnail metadata captured the old `activeConversationId` because the new ID is assigned only after transcript hydration. The picker now receives the target `conversationId` explicitly. A focused Node regression asserts this lookup; user has confirmed browser behaviour is now OK.
- **Status:** CLOSED FOR CURRENT ACCEPTANCE. Backend, manual override, ambiguity prompt, picker, and thumbnail loading are implemented; the user manually confirmed the core image-context sequence and has now confirmed the thumbnail check is OK.
- **Validation follow-up:** First local run reported 3 Python failures and 1 Node failure. Fixed ordinal/plural reference gating (`second one`, `both of them`), corrected the Advanced settings render guard, and aligned the ordinal API assertion with the selected image turn's paired assistant context. User reported the focused Node suite passes **47/47** before the latest thumbnail lookup fix, then confirmed the thumbnail browser check is OK. A subsequent full Python run on 2026-12-13 reported **1,183 passed, 37 failed** in 147.68s. The failures are recorded below for separate triage; they do not invalidate the user's direct browser acceptance of F1.

| Date | Area | Finding / evidence | Decision |
|---|---|---|---|
| 2026-12-13 | Per-turn image context | Traced persistent conversation reconstruction in `vramd/api/server.py`: prior user messages are reconstructed with image attachments, and `describe_image_workload()` scans the full reconstructed message history. This explains why a later text-only turn can still invoke multimodal processing. | Record a new implementation item: preserve textual history and stored attachments, but resolve only the image context relevant to each turn. |



### F1 validation follow-up: full Python suite failures (2026-12-13)

User-reported command: `.venv/bin/python -m pytest -q`.

- **Initial result:** 1,183 passed, 37 failed, 147.68s.
- **After focused manager lifecycle fixture corrections:** the user reran the full suite and reported **1,208 passed, 12 failed, 138.45s**. The dedicated `tests/test_manager_module_lifecycle.py` rerun is clean: **64 passed, 0 failed in 4.19s** (commits `6e158e7`, `47a5c27`; audit closure `274ca2c`).
- **Remaining failures (12):**
  - API calibration endpoint: `test_model_calibration_endpoint_invokes_shared_manager_workflow` returns 404.
  - Dashboard: `test_background_refresh_does_not_rebuild_settings_editors` expects the literal Advanced-editor render guard; verify behaviour/source contract rather than blindly adding a string.
  - llama.cpp IPC: image native `chat_completion` receives an invalid worker result.
  - Automatic calibration: registration and projector assignment tests observe no calibration attempt.
  - Image admission: manager completes an image request without a validated profile instead of failing before model preparation. This is a fail-closed safety invariant and must be fixed in production logic, not by weakening the test.
  - Multi-model retained worker: invalid `parallel_requests` configuration reaches lifecycle admission.
  - Sleep/wake calibration: three tests pass `calibration_candidate` to a lifecycle method that does not accept it; one passes multimodal admission/headroom keywords that the method also does not accept. Force/projector mismatch metadata expectation differs from current behaviour.
- **Source findings confirmed:** `LifecycleController.prepare_model_for_inference()` currently accepts only force/context/parallel/threads/progress options, while `VRAMdManager.calibrate_model()` supplies `calibration_candidate`; the retained-wake tests also exercise `multimodal_admission_profile_id`, `additional_vram_headroom_mb`, and `multimodal_admission_gpu_layers`. `VRAMDManager.register_model()` documents automatic multimodal setup but currently returns after registration without invoking `calibrate_model()`. The POST route dispatcher has no matching calibration endpoint branch, explaining the 404. These are source-level gaps to correct, not assumptions about test staleness.
- **Triage status:** OPEN. Next implement and test the shared lifecycle/calibration contract and restore fail-closed image admission. Then address automatic calibration and its API route, IPC worker chat-completion response, dashboard guard, and force/projector expectation. Keep all checks mock/software-only; no live GPU calibration or model load without explicit user authorization.


- **Follow-up: shadowed duplicate lifecycle tests (2026-12-13):** Three failing assertions in `tests/test_sleep_wake_lifecycle.py` were in the final definitions of test functions that appeared multiple times in the same module. Earlier definitions already had the corrected expectations, but Python's later definitions replaced them during module execution. Updated the final effective definitions for retained-wake fallback, force/projector preflight, and MMProj wake reconstruction. Commits: `727a445`, `89fb2d4`. Awaiting the user's focused rerun; no test pass is claimed yet.
- **Final assertion follow-up (2026-12-13):** The focused rerun reached 60 passed / 1 failed. The remaining force/projector test expected the replacement configuration without `parallel_requests`, while the implementation correctly inherited `parallel_requests=1`. Updated the final effective assertion accordingly in commit `0990a28`; awaiting rerun.
### F1 validation follow-up: retained-wake lifecycle (2026-12-13)

Focused run of `tests/test_sleep_wake_lifecycle.py`: **56 passed, 5 failed**. The failures exposed three implementation/test-contract issues:

- Calibration-candidate wake failures must quarantine the retained worker and raise without unloading or starting a replacement. Enforced in `5ae0812`.
- When a calibration candidate requires a different GPU-layer target, the replacement load now receives validated `exact_gpu_layers`. Enforced in `5ae0812`.
- Retained worker runtime settings inherit `parallel_requests` from the configured worker limit when the retained worker config omits it. Fallback reload and force-preflight assertions now reflect this in `01c782e`.

Status: awaiting user rerun of the focused lifecycle module. No GPU/model-load validation performed.

### F1 lifecycle rerun follow-up (2026-12-13)

After pulling `6e01c26`, the focused lifecycle suite reported **58 passed, 3 failed**. The remaining failures were stale assertions in `tests/test_sleep_wake_lifecycle.py`, not new lifecycle implementation failures:
- Legacy single-worker recovery now consistently passes inherited `parallel_requests=1`.
- Pooled-worker recovery does the same.
- The force/preflight retained-worker expectation must reflect the configured parallel-request fallback and must not expect an `exact_gpu_layers` argument when no validated multimodal admission profile exists.

Updated those three expectations in commit `fd92ee6`. Awaiting a focused rerun; no real GPU/model-load validation performed.

### F2. Regenerate / Edit semantics versus conversation branching

- [x] **Regenerate stays in the same conversation:** Regenerate creates another attempt for the same logical user turn. Multiple persisted assistant outcomes are shown through a compact numbered selector at the bottom of the answer; the newest attempt is selected by default.
- [x] **Retry is distinct in wording, not storage semantics:** Failed/cancelled answers expose **Retry**; completed answers expose **Regenerate**. Both submit another attempt for the same user turn and preserve each attempt's scheduler request ID and result metadata.
- [x] **Edit latest user message stays in the same conversation:** The prompt is updated in place, prior assistant outcome rows are removed from the active transcript, and the edited prompt is submitted again. No branch or backup is created.
- [x] **Earlier-message edit requires an explicit choice:** The existing custom WebUI dialog offers **Branch conversation** or **Clear following messages**. Cancel leaves the conversation unchanged.
- [x] **Branch conversation preserves the original:** It uses the existing explicit branch API and History ancestry. It does not show a backup marker.
- [x] **Removed regenerate-as-branch:** The legacy branch API operation and WebUI path for Regenerate-as-branch are removed. The branch API now creates branches only for an explicitly selected earlier-message edit.
- [x] **Clear following messages preserves one recoverable backup:** The original selected user message and all following messages remain durable but are excluded from the active transcript/context. Managed attachment records and original message/request/attempt metadata remain intact.
- [x] **Backup marker appears only for clear:** A compact **Restore backup** marker is rendered immediately before the edited message.
- [x] **Restore replaces the active continuation:** The existing custom confirmation dialog warns that the edited continuation will be cleared. Confirm restores the preserved pre-edit messages; Cancel changes nothing. The replaced continuation is not backed up.
- [x] **No nested or accumulating backups:** One unrestored backup is allowed per conversation. A second earlier-message clear is unavailable until the existing backup is restored; explicit branching remains available. Editing the latest message does not create another backup.
- [x] **Archived request retry is guarded:** Requests belonging to hidden backup messages cannot be retried until the backup is restored.
- [x] **Persistence/API/UI implementation and focused regressions authored:** SQLite schema v9 (including the assistant-branch operation migration), active/backup message filtering, edit/restore endpoints, custom three-way dialog, same-conversation retry/regenerate, attempt selector, and focused database/API/Node tests are in source.
- [x] Focused Python and Node validation: current full suites pass **1,237 Python tests** and **117 JavaScript tests** (2026-12-14).
- [x] Real-model browser acceptance: latest-message Edit, earlier-message Clear with one backup marker, inference on the edited continuation, Regenerate, and Restore backup all confirmed by the user (2026-12-14).
- [x] Real-model answer attempt selection and Regenerate workflow confirmed by the user's text and image inference checks.
- [x] User browser acceptance (2026-12-14): the user confirms the complete Edit/Regenerate/Branch workflows are already checked and working, including the distinct Branch path. This closes both earlier-edit Branch and assistant-answer Branch browser acceptance.
- **Status:** CLOSED. Implementation, focused software validation, real-model Edit/Regenerate acceptance, and browser acceptance of the full Branch workflows are complete. No GPU calibration is required for these conversation semantics.

| Date | Area | Finding / evidence | Decision |
|---|---|---|---|
| 2026-12-13 | Regenerate/Edit vs branching | Replaced the previous branch-everything behavior with same-conversation Regenerate/Retry, same-conversation latest-message Edit, explicit earlier-message Branch/Clear choice, and a single recoverable backup only for Clear. | Approved behavior implemented in source; focused tests and browser acceptance remain pending. |

### F1 focused manager calibration and image-admission follow-up (2026-12-13)

User-reported focused run: `.venv/bin/python -m pytest -q tests/test_manager_calibration_session.py tests/test_manager_parallel_inference.py` produced **25 passed, 2 failed**.

- Automatic registration calibration now forwards the original `progress_callback` to `calibrate_model()`, preserving progress reporting through the automatic setup path.
- Image requests without a validated profile were already rejected before model preparation. Standardized the error text to `Image inference has no validated multimodal VRAM profile.`, retaining fail-closed admission.
- Changes committed in the manager update immediately preceding this audit entry. Awaiting the same focused test command; no pass is claimed yet.


### F1 WebUI Advanced-editor regression follow-up (2026-12-13)

User-reported `node --test tests/*.js`: **110 passed, 1 failed**. The failing regression exposed a real render-guard issue: the condition also entered when the schema inventory was unavailable, then reset `advancedConfigRendered` to false after an earlier successful render. A later successful refresh could rebuild the user-owned Advanced editors. Changed the guard so rendering is retried only until the first successful render; transient schema failures thereafter leave the existing editors and their state intact. Commit: `f063ac7`. Awaiting the full Node rerun; no pass is claimed yet.


### F1 retained-worker test fixture follow-up (2026-12-13)

User-reported focused run of `tests/test_multi_model_lifecycle.py`: **28 passed, 1 failed**. The failing retained-worker context/thread test used the shared bare `Mock` layer selector without configuring its estimator. Its `safety_margin` therefore resolved to a Mock, causing `ModelMemoryEstimator` validation to fail before the retained-worker guard under test. Added a valid estimator configuration and deterministic selector result locally to that test only; production validation remains unchanged. Commit: `8c624c1`. Awaiting the focused rerun; no pass is claimed yet.


### F1 retained-worker runtime-change guard (2026-12-13)

The follow-up run of `tests/test_multi_model_lifecycle.py` still failed the retained-worker context/thread test, now later in the path: the sleeping worker was allowed to fall through to replacement loading instead of rejecting an explicit runtime change. This is a production lifecycle contract gap, not just a fixture issue. Added an early guard in `LifecycleController.prepare_model_for_inference()` that rejects explicit context-size or thread changes when a retained worker process exists, before resource estimation, cache operations, or replacement loading. This preserves the retained process and produces the expected retained-setting error. Commit: `bd25441`. Awaiting focused rerun; no pass is claimed yet.


### F1 dashboard Python regression expectation alignment (2026-12-13)

User-reported full Python suite: **1,219 passed, 1 failed**. The sole failure was `test_background_refresh_does_not_rebuild_settings_editors`, whose source-string assertions still required the old guard (`if (!advancedConfigRendered || configFieldInventoryUnavailable)` and `advancedConfigRendered = !configFieldInventoryUnavailable;`). Those assertions directly contradicted the corrected production guard and the Node regression, which require a one-time successful render and preservation of existing editor state through transient schema failures. Updated the Python regression to assert the current intended contract instead; no production code changed. Commit: `ba1a3fe`. Awaiting focused and full-suite reruns; no pass is claimed yet.


### F1 validation closeout: full software suites green (2026-12-13)

User-reported final validation on the current branch:

- `.venv/bin/python -m pytest -q`: **1,220 passed, 0 failed** in 136.52s.
- `node --test tests/*.js`: **111 passed, 0 failed** in 1.25s.

This closes the previously recorded Python regression triage, including the final dashboard assertion alignment, and confirms the complete current Python and JavaScript test suites are green. No live GPU calibration, model load, or hardware acceptance is implied by these software suites. The separately recorded P4 managed multimodal hardware acceptance and other explicitly identified browser/runtime checks remain governed by their own status above.

| Date | Area | Finding / evidence | Decision |
|---|---|---|---|
| 2026-12-13 | F1 full-suite validation | User reported the complete Python suite at 1,220/1,220 and the complete Node suite at 111/111 after the final regression fixes. | Close the F1 software regression triage as green. Preserve hardware, browser, and real-runtime acceptance gaps as separate items; do not infer they passed from unit/software suites. |


### F2 focused validation and assistant-answer branch follow-up (2026-12-14)

User-reported focused validation after the schema-v9 migration and assistant-answer branch test fixes:

```
.venv/bin/python -m pytest -q tests/test_conversation_branching.py tests/test_conversation_database.py tests/test_conversation_api.py
124 passed in 34.89s
```

- [x] Assistant-answer branch database/API behavior passes focused regression coverage.
- [x] Schema-v9 migration permits the explicit `assistant` branch operation while preserving existing operation records and request fingerprints.
- [x] Focused conversation branching, database, and API suites: **124 passed, 0 failed**.
- [~] Browser acceptance of assistant-answer Branch, confirming the source conversation remains unchanged and the new conversation opens at the selected answer, remains unconfirmed.
- **Status:** Focused Python validation and current full Python/JavaScript suites GREEN. Other real-model conversation actions are accepted separately; do not infer assistant-answer Branch acceptance from them.

| Date | Area | Finding / evidence | Decision |
|---|---|---|---|
| 2026-12-14 | Assistant-answer branching | User reported 124/124 focused conversation tests passing after schema-v9 migration and test-fixture alignment. | Close the focused software-validation item; retain browser acceptance as a separate check. |

### F3. Real-model Regenerate must use the normal streaming inference lifecycle

**Observed user acceptance failure (2026-12-13):** Real-model Regenerate/Retry queues another scheduler request and persists an alternative assistant attempt in the same conversation, but its WebUI behavior differs from normal chat submission:
- The top bar does not switch/update to the model being awakened or used.
- Queue status changes to running, but the regenerated answer appears all at once rather than streaming.
- Thinking/reasoning and final-answer channels do not stream separately as they do during normal chat.
- Demo-mode Regenerate is explicitly out of scope. The user only wants the real-model path addressed.

**Source trace and implementation:**
- Normal chat submission uses `streamChatCompletion()` against scheduler-backed `/v1/chat/completions` SSE, with token and channel-event callbacks and normal active-request tracking.
- Message-level Regenerate/Retry now uses `/v1/requests/{request_id}/retry/stream`; the original JSON `/retry` endpoint remains intact for the queue drawer.
- The retry-aware SSE route reuses the existing completion SSE serializer and queue relay. It calls `VRAMDManager.retry_request()` rather than submitting a new chat turn.
- `VRAMDManager.retry_request()` now forwards an optional progress callback. The queue relay accepts a retry submission operation, registers the request-scoped event subscriber, links the new request ID to the original durable user message, and restores the original queued conversation context inside the submission hook before queue workers are woken.
- The retry is still a separate scheduler request and persisted assistant attempt attached to the original user message. The worker remains responsible for terminal persistence; the stream route does not create another user message or duplicate assistant persistence.
- The WebUI reuses `streamChatCompletion()` and its existing SSE consumer with a retry endpoint override. It creates a new assistant attempt node, registers it in `activeChatRequests`, streams final content and reasoning separately, exposes cancellation/status, refreshes runtime status during lifecycle progress, and reloads the durable conversation when the attempt ends.
- The polling helper `monitorRetriedConversationRequest()` has been removed from the message-level Regenerate/Retry flow. Demo-mode Regenerate remains out of scope.

**Required implementation contract:**
- [x] Keep Regenerate and Retry attached to the same logical user turn and conversation; preserve separate attempt request IDs, persisted results/metadata, and the attempt selector.
- [x] Reuse the normal SSE consumer and active-request lifecycle for streamed retry output, including progress, incremental final content, separate reasoning, cancellation, terminal handling, and refresh/persistence.
- [x] Preserve the existing queue drawer JSON retry endpoint; message-level streaming retry registers its subscriber and original-turn association before queue-worker wake.
- [x] Add focused API and Node regressions for streamed retry events, subscriber/request linking, and WebUI streaming wiring.
- [x] Focused Python API/manager and Node interaction tests: user-reported **254 passed** in the Python focused suites and **51 passed, 0 failed** in `tests/test_webui_chat_interactions.js` (2026-12-14).
- [x] User browser acceptance with a real model: user tested the retry streaming path and confirmed it works, including the normal model/status and streamed answer behavior (2026-12-14).
- **Status:** CLOSED. Implementation, focused software validation, and real-model browser acceptance are complete; demo mode remains excluded.

| Date | Area | Finding / evidence | Decision |
|---|---|---|---|
| 2026-12-14 | Real-model Regenerate | Polling-based retry monitor bypassed normal SSE streaming and active-request tracking. | Added retry-aware SSE streaming while retaining the original scheduler retry, same-turn persistence, and queue drawer JSON route. User reported focused Python validation at 254 passed and Node interaction validation at 51 passed; subsequent real-model browser acceptance and current full-suite results are recorded in the 2026-12-14 acceptance update below. |

### F4. CLI parity for Regenerate, Edit, and Branch

The conversation actions should not be WebUI-only. The CLI should expose its own user-appropriate Regenerate, Edit, and Branch operations where those concepts apply to the CLI conversation workflow.

- [x] Inspect the current CLI command tree and interactive chat workflow for existing Regenerate, Edit, and Branch support.
- [x] Confirmed the current CLI does **not** expose these operations. The standalone `run` command is one-shot. Interactive `chat` keeps a local in-memory `history` list and currently supports `/clear`, `/image`, `/file`, and exit commands only.
- [x] Confirmed the shared persistence layer and API already implement the durable conversation operations, but the CLI does not use them.
- [x] **Scope decision:** No CLI parity work is required. Interactive CLI chat remains ephemeral; persistent conversations and Regenerate/Edit/Branch remain WebUI-only. Do not add CLI persistence, conversation selection, or new commands for these features.
- **Status:** CLOSED, NOT REQUIRED. The CLI was checked, no equivalent operations existed, and no implementation is needed.

### 2026-12-14 real-model acceptance and full-suite closeout

The user clarified that the recent end-to-end checks were performed with an actual model and its matching mmproj, not a mock backend or CPU-only substitute. The user reports the workflow behaves as intended:

- [x] Real text inference, followed by Regenerate twice, works.
- [x] Real image inference with the matching mmproj, followed by Regenerate, works.
- [x] Editing the latest user message and running inference works.
- [x] Editing an earlier user message creates the single recoverable backup; inference on the edited continuation and Regenerate work.
- [x] Restore backup works.
- [x] Thinking/reasoning and final-answer streaming are correctly separated and both work for text and image inference.
- [x] Model Manage action sequence is correct: Load → Sleep → Awake → Sleep.
- [x] Idle sleep occurs when no inference is active.
- [x] During application exit, sleep occurs before teardown; the user confirms this no longer freezes the host system.
- [x] Ordinary image inference works with the real model and mmproj without a validated P4 calibration profile. P4 remains isolated from ordinary inference until its own calibration/diagnostic workflow is correct. Existing normal resource-safety admission remains in force.
- [x] Full user-run JavaScript suite: `node --test tests/*.js`: **117 passed, 0 failed**.
- [x] Full user-run Python suite: `.venv/bin/python -m pytest -q`: **1,237 passed, 0 failed** in 143.70s.

**Acceptance boundary:** These results establish real-model inference, matching-mmproj image handling, sleep/wake, exit teardown, conversation editing/recovery, streaming, and the complete Edit/Regenerate/Branch browser workflows. P4's separate managed calibration/diagnostic hardware acceptance remains pending.

| Date | Area | Finding / evidence | Decision |
|---|---|---|---|
| 2026-12-14 | Real-model lifecycle and conversation acceptance | User confirmed actual-model + matching-mmproj text/image inference, Regenerate, Edit, backup/restore, separate thinking/answer streaming, idle sleep, and sleep-before-exit teardown. Host no longer freezes during teardown. Full suites green at 1,237 Python and 117 JavaScript tests. | Record real-model acceptance as complete for the listed workflows. Keep P4 calibration acceptance separate. |
| 2026-12-14 | Edit/Regenerate/Branch and dialog browser acceptance | User explicitly confirmed the complete Edit/Regenerate/Branch workflows, rename, and whole-conversation deletion have all been browser-checked and are working. | Close A4 and F2 browser acceptance. No repeat checks requested. |


### F3. Compact resident indicator in the Manage model list

- [x] Show a small green resident indicator beside model names for workers in the running or sleeping state.
- [x] Use the same compact indicator for awake and sleeping workers; expose the precise state through its accessible label and hover title.
- [x] Keep the indicator in a fixed-width slot so it does not consume variable model-name space. Truncate only the displayed name with an ellipsis and preserve the full name in its title.
- [x] Exclude quarantined workers from the healthy resident indicator.
- [x] Add a Node regression covering running/sleeping state selection, accessibility labels, fixed indicator width, and model-name truncation.
- [x] User browser acceptance (2026-12-14): F3 tested and confirmed working by the user.
- **Status:** Implementation, automated regression, and user browser acceptance complete.



### F5. Restart-safe Regenerate from persisted conversation inputs (2026-12-14)

**Observed failure:** A saved assistant answer remains visible after application restart, but message-level Regenerate fails because its original scheduler request and the request-scoped context cache are in memory only. The existing streaming retry endpoint looked up the old request with `manager.get_request()`, then delegated to `manager.retry_request()`. Neither operation can recover a request after scheduler history is recreated.

**Durable data gap:** User messages already store model, max tokens, temperature, top-p, and thinking settings, plus links to every assistant attempt. They did not store the original selected context-message IDs or explicit image-context attachment IDs. The full scheduler request also carried stop, timeout, and force settings that were not all represented in the conversation record.

**Implementation added to source:**
- [x] SQLite schema v10 adds `messages.retry_context_json`, preserving the exact selected user-turn IDs and optional explicit image attachment IDs on the originating user message.
- [x] Persist the complete generation settings needed for replay: model, max tokens, temperature, top-p, thinking, stop, timeout, and force.
- [x] Preserve the original in-session path: when the scheduler still has the request, Regenerate continues to use `manager.retry_request()`.
- [x] Add a durable fallback to the message-level streaming retry endpoint: when the scheduler request is absent, recover the user turn, settings, and selected context from SQLite, then submit a fresh scheduler request linked to the same user message.
- [x] Reuse the existing queue-worker context preparation so managed attachments and image filtering are rebuilt from durable conversation records before inference. The replay is limited to the stored selected context; later conversation messages are not implicitly added.
- [x] Link the fresh scheduler request as another attempt on the original user message. The normal worker terminal-persistence path inserts its assistant result after earlier attempts, leaving later conversation messages intact.
- [x] Add focused database persistence/migration coverage and API regressions for stored replay inputs and scheduler-restart regeneration with a selected earlier context and later messages present.
- [x] User browser acceptance (2026-12-14): Regenerate now succeeds for conversations created before an application restart; the user confirmed previous chats can be regenerated after reopening the app.
- [x] User browser acceptance (2026-12-14): image-bearing Regenerate works in both a newly created conversation and a saved History conversation, including after the restart-safe path.
- [x] Full Python suite user-verified (2026-12-14): 1,240 passed.
- [x] Full JavaScript suite user-verified (2026-12-14): 123 passed, 0 failed.
- [x] JavaScript syntax check user-verified: `node --check vramd/web/app.js` passed.

**Compatibility boundary:** Existing conversations migrate safely, but turns created before retry-context persistence have no trustworthy record of their original context selection. Regenerate must reject those turns with a clear conflict response rather than guessing by replaying the entire conversation. Newly submitted turns persist the information required for restart-safe regeneration.

**Status:** Implementation, text and image browser acceptance, and full Python/JavaScript validation are complete. This item does not reopen the already accepted F3 streaming behavior.

### F6. Per-model startup auto-load followed by sleep

**Requested behavior (2026-12-14):** Allow the user to designate one or more registered models for an automatic startup sequence: initialize each selected model when betterVRAMd starts, then put it to sleep while retaining its worker for later explicit wake or inference.

**Implementation decisions:**
- [x] Store `startup_initialize` as a per-model boolean in the existing model registry manifest. Older registry entries default to false; no manifest-version bump is required.
- [x] Add a compact, color-coded **Auto-Init** toggle in Manage; keep the Registered models list free of this control.
- [x] Add a manager/API operation to update the preference and expose it in model-list responses.
- [x] Run selected models sequentially after runtime services and startup metadata preparation are complete. Manager admission is enabled for this startup phase, and each model uses the normal resource-budgeted `load_model` path followed by the normal `sleep_model` path.
- [x] Keep each successfully initialized worker resident and asleep. Do not unload it as part of this feature.
- [x] Respect `max_retained_sleeping_workers` before starting: models beyond the configured retained-worker limit are explicitly marked skipped instead of being initialized and then evicted.
- [x] Record per-model queued/loading/ready/failed/skipped status in manager status and model-list responses; log progress and failures. A failure for one model does not prevent later selected models from being attempted.
- [x] Add focused registry, manager, API and WebUI source regressions.
- [ ] Execute focused Python and JavaScript regressions, then the full suites if focused checks pass.
- [ ] User browser acceptance and a safe startup smoke test.

**Scope distinction:** This is not ordinary auto-load-and-leave-awake behavior, and it is not unload-after-startup. The requested outcome is a model worker that has been initialized during application startup and is then left resident but asleep, with its VRAM released according to the existing VMM sleep lifecycle.

**Status:** Startup lifecycle implementation is in place. The preference control is exposed only in Manage as a compact color-coded **Auto-Init** toggle; focused regressions and user acceptance remain pending.


### F7. Bulk conversation deletion from History selection

**Requested behavior (2026-12-14):** In History, allow the user to select individual conversations in the list using checkboxes, or select all conversations, then delete the selected set with a Delete action.

**Intended behavior and implementation:**
- [x] Add a selection checkbox to each conversation row in the History list.
- [x] Add **Select all loaded**; its scope is the currently loaded History rows matching the active title search. Older pages must be loaded before they can be included.
- [x] Show a Delete selected action with the selected count; delete only selected conversation IDs.
- [x] Use the existing application-styled confirmation popup, warning how many conversations and their saved image attachments will be deleted, with explicit OK / Cancel actions.
- [x] Cancel performs no deletion. Confirmed deletion refreshes History and clears successful selections; partial API failure reports how many were deleted and leaves remaining selections available for retry.
- [x] Keep selection independent from preview/open actions; checkbox changes do not navigate, and keyboard focus is restored after selection updates.
- [x] Preserve the active-conversation safety guard and block deletion when any selected conversation still owns an in-flight chat request.
- [x] Add a focused Node source regression for the selection controls, selected-ID tracking, confirmation, and delete requests.
- [x] Focused Node regression executed as part of the full JavaScript suite (2026-12-14): passed.
- [x] User browser acceptance (2026-12-14): F7 tested and confirmed working by the user.

**Status:** Implementation, focused automated regression, and user browser acceptance complete.

### F8. Delete all conversations in the Current chats sidebar group

**Requested behavior (2026-12-14):** Add a delete-all affordance to the Current chats menu/group in the sidebar. It deletes all conversations belonging to that Current list, not the Recent group.

**Intended behavior and implementation:**
- [x] Add a clearly identifiable delete icon/action beside the Current chats group toggle.
- [x] Scope deletion strictly to saved conversations with `pinned === true`, which are the conversations in Current. Recent/unpinned conversations are never included.
- [x] Use the existing application-styled confirmation popup, explicitly warning that Recent chats will not be affected, with a destructive **Delete all** action and Cancel.
- [x] Cancel performs no deletion; successful confirmation deletes the scoped conversations and refreshes Current membership/counts.
- [x] Disable the action when Current contains no saved conversations; the unsaved New Chat entry is not treated as a saved conversation.
- [x] Preserve safety guards for in-flight requests and active conversation operations; close the History preview if its conversation is deleted.
- [x] Add a focused Node source regression for pinned-only scope, confirmation, and delete requests.
- [x] Focused Node regression executed as part of the full JavaScript suite (2026-12-14): passed.
- [x] User browser acceptance (2026-12-14): F8 tested and confirmed working by the user.

**Status:** Implementation, focused automated regression, and user browser acceptance complete.


### F9. Preserve the Thinking preference after Regenerate and model sleep

**Observed user browser issue (2026-12-14):** The user starts with Thinking off, generates an answer, enables Thinking, and Regenerates. The regenerated answer correctly uses Thinking, but after inference completes and the model sleeps, the Chat Thinking checkbox becomes unticked.

**Expected behavior:** Regenerate must use the current Chat Thinking selection, and that selection must remain unchanged after the request completes, model sleep/wake, status refresh, and conversation transcript refresh. The checkbox is a per-model user preference, not a value that should be reset from the historical settings of the original user turn.

- [x] Trace found the cause in `restoreMessageGenerationOptions()`: restoring a saved turn copied its historical `thinking` value into `thinkingPreferences`, overwriting the user's current per-model preference during transcript refresh.
- [x] Keep persisted generation settings available for Edit/replay, but stop restoring historical `thinking` values into the current per-model preference. The Thinking checkbox now continues to derive from the user's saved per-model preference.
- [x] Add a focused Node source regression asserting that saved-turn restoration cannot write the Thinking preference, while the user toggle and Regenerate still use the current selection.
- [x] Focused Node regression executed as part of the full JavaScript suite (2026-12-14): passed.
- [x] User browser acceptance (2026-12-14): the reported inference → enable Thinking → Regenerate → model sleeps sequence now preserves the selected Thinking preference.

**Status:** Source fix, automated regression, and user browser acceptance complete.


### F10. Reconcile full-suite regression expectations (2026-12-14)

**Initial user-reported run:** 1,233 passed, 7 failed. The first corrections resolved five of those failures. A follow-up user run reported 1,238 passed, 2 failed:

- Static asset test prohibited the top-bar `/v1/status` refresh, although that refresh now updates model residency indicators.
- Three conversation API tests covering normalized chat-turn persistence expected only the original four generation fields, while persisted requests include default `stop`, `timeout`, and `force` values.
- Two migration fixtures downgraded `PRAGMA user_version` without removing the schema-v10 `retry_context_json` column, so the simulated old database was internally inconsistent. Schema version assertions also still expected 9.
- The two remaining tests cover a retry after initial scheduler submission failure and Edit-branch creation. Those paths intentionally preserve the caller-supplied partial generation-options dictionary; they must not expect the normalized defaults used by ordinary chat-turn persistence.

**Changes committed:**
- Updated the top-bar test to assert the status refresh and residency-indicator update.
- Updated conversation API expectations for complete normalized generation-options records on ordinary chat-turn persistence.
- Corrected the two remaining expectations to retain only the explicitly supplied options on submission-retry and Edit-branch paths. No production behavior changed.
- Updated database schema expectations to version 10 and corrected the old-schema fixtures to remove `retry_context_json` before simulating schema 4 or 9. Renamed the v10 migration test accordingly.

- [x] User reran the two previously failing Python tests after the expectation correction; both passed as part of the full suite.
- [x] Full Python suite user-verified (2026-12-14): `1,240 passed`.
- [x] Full JavaScript suite user-verified (2026-12-14): `123 passed, 0 failed`.
- [x] JavaScript syntax check user-verified: `node --check vramd/web/app.js` passed.

**JavaScript validation history:** The first run reported 122 passed and 1 failed because the reusable-confirmation-dialog test expected 14 call sites while the application contained 16. Both expected counts were corrected; the subsequent complete run passed all 123 tests.

**Status:** Regression expectations and migration fixtures reconciled. Full Python and JavaScript suites, plus the WebUI JavaScript syntax check, are user-verified clean on `vmm-sleep-wake`.
