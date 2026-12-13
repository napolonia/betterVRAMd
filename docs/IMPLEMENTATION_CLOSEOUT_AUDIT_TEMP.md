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

- [x] Manager supports request-scoped progress callbacks.
- [x] Queued API/SSE forwards validated lifecycle stages.
- [x] WebUI maps progress to per-message/composer status.
- [x] Interactive CLI chat uses the lifecycle reporter.
- [x] User-run full Python/JavaScript regression evidence is recorded (2026-12-13: 1,184 Python, 107 Node).
- [x] No live model load is required for this source/regression item.
- **Audit result:** Documented as source-implemented and software-regression-tested. No further work unless a source regression is found.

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
- [ ] Audit actual startup log wording for cache hit, miss, fingerprint change, content match, and reinspection; confirm it is explicit and useful.
- [ ] Deliberate live model/projector file-change and reinspection test (only if safe and practical; no model load required).
- **Audit result:** Source/software-tested; roadmap still explicitly lists log wording and a live file-change/reinspection check. Keep these visible until evidence closes them.

### A4. App-style confirmation dialogs (explicitly deferred)

- [ ] Inventory every browser-native confirmation prompt still used by the WebUI.
- [ ] Implement a reusable centered application-styled confirmation dialog matching the Settings popup design.
- [ ] Preserve the original safety semantics: destructive action proceeds only after explicit confirmation; cancel leaves state unchanged.
- [ ] Cover keyboard operation, focus management, accessible naming/announcements, responsive layout, and reduced motion.
- [ ] Add automated confirmation and cancellation regression tests.
- [ ] User browser acceptance.
- **Status:** DEFERRED UX enhancement in the retired checklist; not implemented there. Keep deferred until the prerequisite queue/wake, navigation, sidebar, History preview, rename, header, and message-metadata work is complete and accepted. The prerequisite work is now recorded as accepted, so this is eligible to be reconsidered, but do not silently promote it into active work without prioritization.

### A5. Queue-enabled chat and transient queue-state visibility

- [x] Scheduler-backed streaming submission and request-scoped lifecycle/cancellation/message routing.
- [x] Composer is released after scheduler admission; multiple accepted requests can remain in flight independently.
- [x] New Chat and conversation switching work while admitted requests remain active.
- [x] Queue counters and per-chat queued/working indicators implemented and regression-tested.
- [x] User browser acceptance of submission, queue/activity feedback, navigation, cancellation, and error paths recorded.
- [~] Deliberately slowed/observable queue scenario was left as optional because transitions were often under one second. Re-run only if a concrete ambiguity/regression warrants it.
- **Audit result:** Accepted in normal browser workflow; intermediate-state inspection is a caveat, not a known defect.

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

## B. Scheduling and same-model parallel inference

### B1. Selectable model scheduling policy

- [x] `scheduler.model_selection_policy` supports `drain_active` and `fair`; default is `drain_active`.
- [x] `drain_active` replenishes active-model parallel slots until queued work drains; `fair` yields at a parallel-batch boundary.
- [ ] Verify the deterministic scheduler/manager policy tests are included in the latest user-run 1,184 Python suite (inspect test names/coverage and the commit chronology).
- [ ] Confirm the latest user-run full-suite result is post-policy implementation and covers both policies.
- **Status:** Source implementation and tests are described in the retired tracker; targeted validation was pending at that historical checkpoint. Current latest full-suite result may supersede it, but verify before closing.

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

### B3. Active-model queue draining / lifecycle invariants

- [x] The intended `drain_active` behavior is documented and implemented.
- [ ] Audit source and deterministic tests that queue draining fills newly available parallel slots before the worker sleeps or switches models.
- [ ] Verify lifecycle cleanup, abort, cancellation, and model-switch boundaries cannot sleep/switch while a sibling request is still using the worker.
- [ ] Confirm tests cover both `drain_active` and `fair` policy semantics and are included in the latest suite.
- **Status:** This was the explicit next technical audit in the retired tracker. Do not assume it was closed merely because two parallel requests succeeded.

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

## D. Permanent-document consistency checks

- [ ] Reconcile the Priority 1 heading/status with the remaining A2/A3 follow-ups; avoid saying all P1 work is complete while explicit acceptance tasks remain.
- [ ] Ensure original Priority 1 item 0 is retained and visible in the permanent roadmap/status.
- [ ] Ensure original Priority 1 item 2 cache diagnostics and its two remaining checks are not lost or described as fully closed.
- [ ] Restore app-style confirmation dialogs as an explicitly deferred item if they remain deferred; do not confuse them with the accepted "compact dialogs" scope.
- [ ] Reconcile B1/B2/B3 scheduling status with the latest code/tests and the current Priority 1/roadmap wording.
- [ ] Keep P4 hardware acceptance separate from P1 WebUI work and preserve the fail-closed/empty-profile boundary.
- [ ] Keep P7 browser acceptance deferred unless the user reauthorizes it.
- [ ] Preserve the historical distinction between software tests, browser acceptance, real-runtime acceptance, and hardware stress.

## E. Audit execution log

| Date | Area | Finding / evidence | Decision |
|---|---|---|---|
| 2026-12-13 | Initial reconstruction | Recovered the retired 783-line WebUI tracker from the parent of its deletion commit; compared its remaining-work sections with current `ROADMAP.md` and `DEVELOPMENT_STATUS.md`. | Checklist reconstructed; source/test audit still to be completed. |

**Do not delete this file until every active audit row is resolved and all durable deferred decisions and remaining tasks are reconciled into the permanent documentation.**
