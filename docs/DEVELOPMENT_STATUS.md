# Development status

**Snapshot:** 2026-12-22

**Latest automated regression baseline (user-run 2026-12-14, after `4dab5b8`):** `.venv/bin/python -m pytest -q` passed **1,249 tests in 146.07s**; `node --test tests/*.js` passed **124/124 tests**; and `node --check vramd/web/app.js` passed. These are full-suite software regression results, not P4 calibration acceptance.

**Retained-worker startup cleanup-state fix (2026-12-14):** pooled-worker status now distinguishes a healthy retained worker from a worker that actually requires cleanup. The WebUI recovery action and cleanup warning use `worker_cleanup_required`, rather than treating any retained-but-not-currently-awake worker as a recovery case. The user restarted the app with two Auto-Init models and confirmed there was no false **Cleanup required** warning and no **Recover retained Worker** button; both workers initialized, entered SLEEP 2.0, and remained retained asleep. A stale static-WebUI test assertion was updated in commit `4dab5b8`. The complete Python and JavaScript suites and WebUI syntax check then passed at the counts above.

<!-- superseded historical baseline follows -->

**Historical regression baseline (2026-12-13, after commits `5879547` and `9d240b2`):** the complete Python suite passed **1,184 tests in 135.19s** and the complete JavaScript suite passed **107/107 tests**. The focused Python regression set covering the repaired CLI, dashboard, calibration, manager lifecycle, parallel inference, shared-worker abort, projector persistence, and sleep/wake paths passed **233/233 tests**; these are included in, not additional to, the 1,184 full-suite count. No failures were reported. These are software regression results, not managed multimodal or GPU acceptance.

**P4 measured-memory admission:** the 16-GPU-layer, 6,144-context JPEG/PNG calibration matrix completed **15/15 runs** (five cases × three repetitions) with **543 CUDA samples**. Global minimum CUDA free memory was **647,967,540 bytes (617.95 MiB)**, **105.95 MiB above** the 512 MiB reserve; no sample breached the reserve. Archive SHA-256: `a4247e368d2b11a148792f679985c51e506e9a42af1f4b3893edea584bf7c25d`. This is a passing workload-envelope measurement, not full P4 acceptance: the matrix used one request per process and did not validate repeated manager-owned SLEEP/WAKE on a retained worker. At the time of this P4 run, the per-model profile registry was empty. The later automatic setup implementation is tracked separately below; the P4 candidate itself remains unactivated.

**P4 retained-worker calibration:** the diagnostic/calibration implementation binds its one-use capability to the retained worker/model/PID, checks the worker's effective launch configuration and exact GPU-layer placement, reuses the same process, blocks conflicting lifecycle operations, and requires same-PID sleep restoration for a complete run. The focused software regression set and full Python suite now pass. P4's managed calibrated probe and diagnostic acceptance remain separate and pending. This is not a prerequisite for ordinary image inference.

**WebUI and CLI regression repairs:** the CLI lifecycle reporter is now constructed using its supported API and only shown for interactive chat; manager test fixtures initialize callback state consistently; sleep/wake and calibration fixtures match current resource and identity contracts; projector-persistence tests mock the current diagnostics inspection method; and the Advanced editor refresh guard preserves already-rendered controls across transient schema refresh failures. The full Python and JavaScript suites pass at the counts above. Browser acceptance of the Advanced focus-retention behavior remains a separate manual check.


## Per-model automatic multimodal calibration — IMPLEMENTED AND SOFTWARE-TESTED; P4 ACCEPTANCE DEFERRED

- Model registration now automatically attempts one bounded setup probe when the manager is running, idle, and has physical GPU/CUDA/NVML diagnostics available. Busy/unavailable conditions do not fail registration; the model remains pending or failed and Manage offers a Calibrate action.
- Setup generates deterministic 1,280 × 960 JPEG/PNG fixtures and runs one four-image request through the manager-owned retained worker. It requires complete CUDA phase diagnostics, matching NVML samples, a same-PID return to sleep, and observed free memory at or above the configured reserve.
- The saved per-model profile allows up to four JPEG/PNG images, 1,228,800 pixels per image, 4,915,200 aggregate pixels, and the normal 16 MiB aggregate byte limit. It applies a provisional 64 MiB additional admission reserve and is explicitly marked experimental; one probe is not a repeatability-certified envelope.
- Profiles and probe summaries are persisted in the existing model registry. Startup restores/revalidates them and recovers interrupted calibration states. **P4 profiles are isolated from ordinary inference:** normal image requests do not require or consult a validated P4 profile and do not calibrate per request. They continue through the existing standard lifecycle and resource-safety admission path.
- WebUI/API evidence-file import has been removed. The explicit CLI evidence capture/verify/run/activate commands remain diagnostic/recovery tools.
- Focused tests were added for fixture generation, registration-triggered setup, and the API Calibrate action. These focused tests are included in the user-run full Python suite of **1,249 passed** and full JavaScript suite of **124 passed** (2026-12-14). Browser acceptance of the explicit P4 Calibrate workflow and managed hardware probe remains pending.

**CUDA allocator separation:** P5 remains **PASS at compiled source-path and representative runtime level**. The recorded build has `GGML_CUDA_NO_POOL_VMM=ON` while model-weight VMM remains enabled with `GGML_CUDA_NO_VMM=OFF`. The three targeted VMM CTests passed 3/3; this is not a per-allocation runtime trace.

**Application acceptance:** P0, P1, P2, P3's established CLI/TTY scope, and P5 are closed. The latest full Python/JavaScript suites and WebUI syntax check pass. The user has accepted real-model text/image inference with a matching mmproj, idle sleep, and sleep-before-exit teardown. P4 as a whole is explicitly deferred by the user on 2026-12-14; do not schedule its Calibrate browser acceptance or managed hardware probe until the user reauthorizes it and has a suitable stable GPU/WSL window. P6 remains design-only; P7 Library/PDF browser acceptance remains deferred by user choice. The latest software regression run did not perform model loads, inference, GPU queries, builds, or hardware checks.

This document is the current status source. A feature is not considered verified merely because its source exists.

## P8.5 Context Budgeting and Request-Only Compaction — FOUNDATION CHECKPOINT VERIFIED (2026-12-22)

The initial managed Context foundation is implemented and user-verified. Managed Context budgeting runs at every persistent native model-turn inference stage, including Tool continuations, retries, edits, regenerations, and branches. This checkpoint demonstrates that the native measurement, validation and request-only historical-compaction path is working in the intended direction. It is not a claim that the broader Context Management behavior is complete; further design and implementation slices remain. It uses native model-position measurements and the effective per-slot capacity, reserves the stage output limit plus the configured safety margin, and removes oldest complete eligible historical exchanges from the request candidate only. Canonical Chat history and the pinned source snapshot remain unchanged.

The Worker owns the per-logical-turn Context session. Each revision removes one complete eligible historical exchange, including persisted Tool protocol owned by that assistant message, then re-enters the complete native route for fresh measurements. Current instructions, the current user request, and active-turn Tool-call/result additions remain protected. If protected content still cannot fit, the policy returns the typed `context_budget_exceeded` failure before native task submission.

**Approved defaults are now active in the shipped template:** managed mode, 5% effective per-slot safety margin, maximum history retention, and zero protected recent turns. Explicit `pass_through` remains available for compatibility; the Pydantic fallback remains `fail_closed` when no configured Context responder is selected. Context settings require a Worker restart.

### Automated verification (all user-run)

- `.venv/bin/python -m pytest -q tests/test_context_policy.py tests/test_context_session.py tests/test_worker_turn_dispatch.py tests/test_context_ipc_transport.py tests/test_worker_ipc.py` — **76 passed in 6.97s** after the native typed-error diagnostic-preservation correction.
- Native `test-server-ipc` — **1/1 passed in 3.59s** after the same correction.
- `.venv/bin/python -m pytest -q tests/test_manager_parallel_inference.py tests/test_llama_cpp_chat.py` — **79 passed in 0.86s**.
- `.venv/bin/python -m pytest -q tests/test_context_session.py tests/test_worker_turn_dispatch.py tests/test_manager_parallel_inference.py tests/test_config_persistence.py tests/test_llama_cpp_chat.py` — **114 passed**.
- `node --test tests/test_webui_chat_interactions.js` — **71 passed**; `node --check vramd/web/app.js` passed.
- Final cancellation regression: `.venv/bin/python -m pytest -q tests/test_manager_parallel_inference.py` — **30 passed in 1.06s**.
- `.venv/bin/python -m pytest -q tests/test_config_persistence.py -k context` — **2 passed, 13 deselected in 1.13s** (user-run after the closeout commit).

These are focused regression results, not a new full-suite run. The previously recorded full Python/JavaScript baseline predates P8.5. No tests, builds, model loads, or hardware checks were run by the assistant.

### User-run live verification

- **Small-context ordinary chat:** with 512 context capacity, 128 output reserve, and 5% margin, a 204-position initial prompt was accepted against a 358-position usable budget without revision. A later accumulated-history request compacted **2 historical turns / 4 canonical messages** over **2 revisions** and completed successfully. A subsequent 213-position request was accepted without compaction.
- **Tool-assisted turn:** a real Python-version Tool request completed through two native stages at 2,048 context capacity, with no compaction required for the active turn.
- **Completed Tool history compaction:** in a fresh conversation, the Tool-assisted Python-version turn completed successfully; the following ordinary-text joke request then compacted **2 historical turns / 4 canonical messages** over **2 revisions** and completed successfully at 210 final model positions. The user confirmed the canonical history remains present while the compaction call omits those messages from the request.
- **Expected active-turn limit:** a separate weather Tool request at 2,048 capacity compacted one historical turn / two canonical messages, but the protected active request and Tool context still measured 2,153 positions against a 1,762 usable budget. It correctly failed with `context_budget_exceeded`. The user confirmed this is expected because P8.5 implements history compaction, not active-turn summarization.

### Accepted scope boundary

The current foundation does not summarize or rewrite oversized active-turn Tool results. A large Tool return can therefore prevent llama.cpp from resuming inference even after all eligible historical turns have been compacted. Active Tool-call/result messages remain intact and paired; no arbitrary Tool payload is discarded. This is a known capability gap for the next Context Management design/implementation work, not something the current tests claim to have solved.

### Group H source/architecture review

Source review at application branch head `1265c814315ca46c7bb5dedc17ad270cba43dfae` confirmed:

- `context_policy.py` operates on the detached request candidate and provenance; it has no ConversationDatabase write path.
- `ManagedContextSessionStore` validates the exact stage/revision, pins the source and policy, removes one eligible complete exchange per revision, and fails closed when no removable history remains.
- `WorkerProcess.run_model_turn()` spans the complete logical turn, attaches content-free diagnostics, and releases the session in `finally`, including Tool pause/resume and terminal failures.
- Native IPC starts each Tool continuation as a new stage while retaining the same pinned source snapshot and adding ordered active-turn Tool messages.
- Manager's Tool-turn lease release asks `InferenceScheduler.should_sleep_model()` before forwarding the resulting Sleep decision to the Worker. No independent Manager sleep policy or Scheduler/Manager/Worker ownership drift was introduced.

The native stage-gate and Worker Context contract is documented in [worker-ipc.md](worker-ipc.md). The P8.5 slice record retains the detailed checkpoints and user-run evidence.

## Backend startup preparation — IMPLEMENTED, USER-VALIDATED (2026-12-11)

The reported multi-minute delay before Monitoring, Settings and Models became usable was traced to model/projector metadata work occurring in ordinary WebUI API requests. The browser requests model listing and model-directory discovery during its initial refresh; those manager operations previously performed GGUF inspections while holding the manager operation lock, delaying unrelated status/resource/config requests.

The implementation now moves that work into VRAMDManager.start() before the HTTP API is exposed:

- Start runtime monitoring services with normal INFO-level startup messages.
- Report registry size, registered-model metadata inspection progress, model-directory discovery, discovered projector-pair inspection, and final readiness.
- Prepare and cache compatibility results for registered models and discovered model/projector pairs. Metadata parsing continues to use the lifecycle file-signature cache.
- Keep discovery separate from registration. Newly discovered GGUF files appear in the prepared Models discovery list but are not silently added to the registry.
- Serve the configured model-directory discovery list and registered-model compatibility from prepared in-memory state. Ordinary model-list and discovery requests no longer parse GGUF metadata or repeat directory discovery.
- Explicit scans of a different directory remain on-demand. Explicit model inspection and projector preview remain available.

The backend is intentionally allowed to take longer during startup when there are many/large GGUF files. Progress is reported at normal INFO level; DEBUG access logging is not the user-facing progress mechanism. **User validation (2026-12-12): PASS for startup preparation and WebUI responsiveness.** The focused projector-persistence/startup-preparation suite passed **3 tests in 0.48s** at the earlier checkpoint. The user subsequently ran the metadata-persistence/projector regression suite with **115 passed**. A first real startup with 4 legacy registrations took approximately **5m16s** while metadata was inspected and persisted; readiness was announced only after preparation completed. The second startup with the same 4 registrations completed in approximately **1 second**, and a third startup after registering a fifth model also completed in approximately **1 second**. The user confirmed that the WebUI opens without delay. The original second/third logs used generic inspection wording and did not distinguish cache hits from actual GGUF reads. Source now emits explicit per-model cache-hit, hash-verified-metadata-reuse, and metadata-reinspection summaries, with per-file details at DEBUG. The logging change and deterministic temporary-file regression test are authored but unrun; no deliberate live model-file change or model load is requested during the current implementation phase.

**Persistent registered-model metadata: IMPLEMENTED; FOCUSED TESTS AND STARTUP CACHE REUSE USER-VALIDATED (2026-12-12).** Registration strictly inspects the main GGUF and any associated projector before saving; failed inspection rejects registration. The registry manifest persists inspected metadata, SHA-256, and independent resolved-path/size/mtime fingerprints for model and projector. Ordinary startup reuses unchanged records without hashing or parsing large files. A changed fingerprint triggers SHA-256: matching content refreshes the lightweight fingerprint; changed content is re-inspected and persisted. Legacy registrations without records are upgraded during startup. Projector reassociation reuses verified model metadata and inspects the new projector. Forced verification/reinspection is available through `manager.inspect_model(name, force=True)` and `GET /v1/models/{name}/inspect?force=true`. The local-app trade-off remains deliberate: content changes preserving both size and mtime can evade the default fast path; forced verification hashes regardless. Cached structural compatibility is not runtime proof, and discovered-but-unregistered candidates remain separate. Focused regression tests cover strict registration, persistence, unchanged cache hits, fingerprint-only changes, changed content, forced reinspection, and projector association. The user reports **115 passed** in the earlier focused regression run. The real first-start migration and fast subsequent starts were also observed. The newer diagnostic wording distinguishes cache hits, hash verification with metadata reuse, and actual reinspection in source. Its deterministic regression coverage is included in the user-run full Python suite (**1,184 passed**). A deliberate live model-file change is not required for software regression acceptance.

## Status vocabulary

- **Implemented:** source path exists and has been reviewed.
- **Mock-tested:** tests use controlled substitutes; no live backend/model is implied.
- **Build-verified:** the relevant target compiled at the recorded commit/configuration.
- **Runtime-verified:** the actual worker/model path completed under recorded conditions.
- **Partially accepted:** some hardware behavior was observed, but the complete user-visible requirement was not demonstrated.
- **Unverified / pending:** evidence is missing or the latest changes have not been tested.

## Detachable Mock Runtime — COMPLETE (2026-12-11)

The reusable multi-model Mock Runtime is implemented and accepted as disposable development/test infrastructure. It is not a second production runtime and does not change the active P0–P7 roadmap order.

- **Architecture:** `tools/mock_runtime/` supplies deterministic in-process workers, synthetic model/projector metadata, simulated RAM/VRAM telemetry, failure/recovery controls and paced streaming. It injects only hardware/process boundaries into the real `VRAMDManager`; the real registry, cache, lifecycle orchestration, scheduler, resource-budget calculator, API and WebUI remain in use.
- **Manual use:** `.venv/bin/python -m tools.mock_runtime --models 4`. Optional scenarios are `normal`, `constrained`, `failure`, and `recovery`; `--scheduler-policy drain_active|fair` selects a session-only scheduler policy. All mutable paths and placeholder fixtures are created under a temporary root. The API binds to loopback, and shutdown stops the API/manager and removes the temporary directory.
- **Automated acceptance:** the user ran the focused mock-runtime/dependency/lifecycle suite with **66 passed in 9.16s**. The user also ran `node --check vramd/web/app.js` successfully and `node --test tests/test_webui_chat_interactions.js` with **34 passed, 0 failed**.
- **Manual acceptance:** the user confirmed active-model preservation, visible model/generation transitions, streaming cancellation, multiple queued requests across model switches, and the `fair` scheduling policy. The user also confirmed projector status labels and distinct colours in Registry, Manage and Set Projector. The four UI states are No projector, Compatible (unverified), Incompatible, and Unverified.
- **Projector semantics:** metadata agreement is not runtime proof. `Compatible (unverified)` remains explicitly unverified until the exact real model/projector pair loads and completes real multimodal inference. Mock projector fixtures do not load weights or perform image inference.
- **Isolation/detachment audit:** the mock package is outside `vramd/`; normal runtime modules do not import it. Production retains only the generic `ManagerDependencies` injection seam and the generic projector-candidate preview/metadata path used by the regular projector UI. No mock-specific production config, API mode/route, persistent registry record, runtime dependency, or normal WebUI control was added. The existing Chat-only `Demo model (simulated, no loading)` remains unchanged and independent. Generic dependency-injection tests remain useful; the harness and dedicated `test_mock_runtime*` tests are disposable.
- **Validation boundary:** no real model weights, llama.cpp process, CUDA/NVML, physical VRAM allocation, or hardware timing were used. The mock suite does not replace live hardware acceptance or prove real multimodal compatibility.

The temporary implementation plan has been reconciled into the canonical roadmap and development log and retired. The latest full-suite baseline is **1,030 Python / 96 Node**; the 66/34 results above are focused validation after the Mock Runtime and projector-visibility changes, not a full-suite result.

## Optional sleep-before-unload safeguard — IMPLEMENTED, HARDWARE-ACCEPTED (2026-12-11)

A persistent worker setting, `[worker].sleep_before_unload`, is now available and defaults to `false` to preserve existing behavior. When enabled, explicit unload/unregister and application shutdown first send SLEEP to an awake, healthy worker that has GPU-offloaded layers, then stop the worker process. Already-sleeping workers and CPU-only workers are stopped directly. The setting is exposed through the existing generated Advanced configuration editor and is runtime-editable while the application is fully unloaded and the queue is idle.

Safety behavior: if the pre-unload SLEEP operation fails, teardown is aborted and the worker/mapping remain tracked; the code does not proceed to process shutdown while GPU release is unconfirmed. Quarantined workers cannot be slept and retain the existing direct cleanup path. This is a user-requested hardware workaround based on observed behavior where stopping a VRAM-resident worker can hang the host, while sleeping first releases VRAM successfully.

Focused regression cases were added for ordering, CPU-only/already-sleeping skips, abort-on-sleep-failure, shutdown ordering, and config propagation. These focused tests have **not yet been run**; do not claim automated test acceptance.

**Live hardware acceptance (user-confirmed 2026-12-11): PASS for both UI unload entry points.** With the setting enabled, the user tested Models → Manage → Unload and the top-bar Unload action. API logs confirmed that each awake GPU worker received SLEEP 2.0, reported the sleeping state, and only then had its process group stopped. Both operations completed, and the user confirmed the PC did not crash or freeze. The setting remains opt-in (default `false`); browser/hardware acceptance of the two unload paths is complete, while the focused automated regression tests remain pending.

## Finalized WebUI experience

The temporary design specification has been reconciled into this status document. The implemented and user-reviewed interface follows these settled decisions:

- **Startup and navigation:** each fresh page load opens Chat. A persistent left sidebar keeps Chat, New Chat, History, Models, Monitoring, Tools / Plugins, Library, Settings, and System organized. Expandable groups start collapsed and use clear submenu indicators. Individual conversations live in History, not as permanent sidebar entries.
- **Chat workspace:** the transcript and composer are the visual center of the application. The composer follows the agreed reference in `docs/test_chatui.png`; technical manual copy does not occupy the main Chat page. New Chat creates a distinct conversation. The ambiguous Clear action is not part of the primary navigation.
- **Chat Configure:** one shared Configure action opens a panel organized as horizontal tabs: **Chat**, **Model**, **Tools**, and **Advanced**. Controls remain scoped to supported behavior. Global generation defaults are saved in browser-local storage and seed new conversations; reopening a conversation restores the last saved turn's generation options. Thinking preference remains per-model browser preference. Runtime state belongs in Monitoring.
- **Monitoring:** the top-bar Monitor action opens a contextual right-side drawer while keeping Chat visible. The full Monitoring destination remains the detailed operational workspace for resources, scheduler, workers, and requests. CPU utilization is disclosed as unavailable because the current telemetry API does not expose it; RAM and VRAM remain independent.
- **History:** a dedicated searchable conversation workspace groups records by Today, Yesterday, Previous 7 days, Earlier this month, Earlier this year, and older individual years. It supports rename, delete, and paginated loading (50 records). Archive is not exposed because the API has no archive operation.
- **Models:** Registry and Load are distinct destinations. Text-only registration records metadata without loading weights. Multimodal registration may temporarily prepare a worker for its one-time calibration probe and returns it to sleep; explicit Load remains separate.
- **Tools / Plugins:** Discover / Add, Registry, and Manage / Activate are separate destinations. The catalog is declarative metadata with dormant permission grants only. It is not an executable plugin or external-connection system.
- **Settings:** one large centered modal uses categories matching the actual configuration surface: **Resources & VRAM**, **Models & inference**, **Advanced configuration**, and **API & networking**. Runtime settings appear only in the relevant categories. Session Apply and persistent Save/reset remain distinct; saving runtime defaults is placed at the bottom of the Runtime settings form.
- **Library and recovery:** Library supports explicit file workflows, including supported image formats. Chat image attachments are stored in the Library for consistency. Unsent prompt text and supported image attachments can be recovered after refresh using browser-local persistence. Library content is attached explicitly; no automatic retrieval or prompt injection is introduced.
- **Application actions:** Monitor opens the drawer; Exit uses the existing orderly shutdown operation. Restart remains disabled because there is no supported restart operation.

The following are capability boundaries, not unfinished visual controls: conversation archive; Chat system instructions, separate context overrides, and custom response formatting; executable Tools/Plugins, external discovery/installation/connections, and model-initiated tool calls; Library search/indexing/retrieval; application restart; terminal streaming and safe log reading. These require separately designed backend/API and security work. Dedicated Library/PDF browser acceptance remains deferred by user choice.

## WebUI and conversation follow-up closeout — 2026-12-14

The functional WebUI follow-ups reconstructed in the temporary closeout audit are reconciled here and in [ROADMAP.md](ROADMAP.md). Priority 1 is closed: source, regression coverage, and the required user browser acceptance are complete. This includes file-bearing inference lifecycle progress and multimodal reasoning/answer streaming; Manage → Advanced focus/caret/value retention during automatic refresh (user browser-checked 2026-12-14); metadata-cache diagnostics; reusable confirmation/text-entry dialogs; queue/request ownership and conversation navigation; Current/Recent sidebar, History preview, rename/header identity, durable message statistics/IDs, and composer progress.

The additional conversation and startup follow-ups are also closed:
- Per-turn image context resolution, including explicit previous-image selection and ambiguity handling, was browser-accepted.
- Edit, Regenerate, Branch, backup/restore, and restart-safe Regenerate from persisted text/image inputs were browser-accepted, including saved conversations after application restart.
- The compact resident indicator, History bulk deletion, Current-only delete-all, and preservation of the per-model Thinking preference after Regenerate/sleep were browser-accepted.
- Per-model Auto-Init is configured in Manage, initializes selected models sequentially at startup, then sleeps and retains each worker within the configured retention limit. The user confirmed startup with two selected models: both initialized and entered SLEEP 2.0; neither a false **Cleanup required** warning nor **Recover retained Worker** button appeared.
- The retained-worker cleanup-state correction distinguishes healthy sleeping retained workers from workers that actually require cleanup. The WebUI recovery controls use `worker_cleanup_required`.

The startup/workspace loading delay is also closed: expensive metadata preparation runs before API readiness, subsequent starts reuse the prepared metadata cache, and the user confirmed the WebUI is responsive without the earlier workspace delay. Registry/discovery separation, registration progress, and projector picker behavior remain accepted.

The latest user-run full software baseline is **1,249 Python tests passed**, **124/124 JavaScript tests passed**, and `node --check vramd/web/app.js` passed (2026-12-14). These software results do not imply P4 hardware acceptance. Do not reopen accepted UI/conversation behavior without a reproducible regression.

## WebUI follow-up closeout — 2026-12-11

The WebUI redesign and the subsequent follow-up design/interaction work are complete and accepted by the user. This supersedes older pending wording in the historical entries and temporary checklists. The user reports a visually consistent interface and has confirmed the relevant browser checks.

The accepted follow-up scope includes:

- Queue-backed chat submission, per-conversation drafts, independent request activity, queue-panel Continue/Retry, retry transcript refresh, and latest-attempt grouping by logical turn.
- Current/Recent sidebar membership, pin/delete/rename actions, stable ordering, counted collapsible Recent group, History side preview, conversation-aware chat header, and persisted per-message generation statistics and IDs.
- Composer generation/loading progress, queued-versus-running indicators, model-selection preference for New Chat, and the configurable active-model scheduling policy.
- Reusable compact confirmation/text-entry dialogs; Settings tab-scoped feedback; persistent Registry registration/refresh feedback; readable Advanced disclosures; and compact projector selection.
- Registry removal/refresh behavior, per-model projector candidate filtering, quantization-independent projector matching, and model-specific projector action availability.
- Top-bar worker/queue status refresh, closeable Inspect/Resource Preflight panels during model operations, and model-row actions that distinguish resident from awake state.

At that earlier checkpoint, the user's automated regression run passed **968/968 Python tests** and **95/95 Node tests**. The user also confirmed the WebUI follow-up browser checks, including the projector picker behavior for the tested Qwen3.5, Qwen3-VL, and coder model cases. These are user-run results; no independent browser session was run during this documentation reconciliation.

The application lifecycle contract remains **at most one model awake at a time**, while retained sleeping workers are a separate state. The user clarified that the observed two-model-loaded limitation on their computer is a host/computer-side issue, not a betterVRAMd application defect; it is not tracked as an open WebUI defect. This does not claim that every possible real-hardware concurrency/stress scenario has been exercised.

Tools/Plugins execution and external integrations are not part of this completed UI work. The current Tools/Plugins catalog remains declarative metadata with dormant permission configuration; executable tools and connections are future work requiring separate design and security review. Library/PDF browser acceptance also remains deferred by user choice.

## CLI and WebUI presentation closeout — 2026-12-11

The user explicitly confirms that **both the CLI and WebUI are now visually clean, consistent, and appealing to the user**. Treat the visual/presentation work for both interfaces as complete and accepted. Do not reopen visual redesign or polish tasks without a concrete regression or a newly requested change.

The CLI's interactive TTY acceptance is also recorded as PASS, including command dispatch, help, Tab completion, Up-arrow history, history file/directory permissions, Ctrl-C recovery, and piped/non-TTY output. The WebUI redesign and its follow-up browser interactions are user-accepted, including the queue-backed chat, Continue/Retry, transcript refresh, History/sidebar behavior, Registry/projector selection, Settings feedback, and model-operation panels.

The user's latest full regression run on 2026-12-11 passed **1,030 Python tests in 132.56s** and **96 JavaScript tests with zero failures or skips**. This supersedes the earlier 990/95 result as the latest automated baseline. It does not imply live measured-memory admission, all GPU stress scenarios, or deferred Library/PDF browser acceptance have passed.

## Closed WebUI interaction and startup acceptance — 2026-12-14

Manage → Advanced focus retention is closed. The user browser-checked that numeric fields in individual model cards under Models → Manage → Advanced retain focus while automatic refresh occurs, typing continues, and entered values remain intact. The existing list/dropdown control also retains focus. The source regression is covered by the current JavaScript suite.

The earlier WebUI startup/workspace loading delay is closed. Model/projector metadata preparation and model-directory discovery run before HTTP readiness, and prepared metadata is reused by later refreshes. The user confirmed that the WebUI opens and navigation/workspaces remain responsive without the previous multi-minute delay. Do not reopen either item absent a reproducible regression.


## GPU budget overcommit

The WebUI now exposes a session-only **Allow GPU budget overcommit** switch, off by default. When enabled and GPU telemetry is present, model placement may exceed betterVRAMd's effective VRAM budget, including the configured VRAM cap and free-memory reserves. RAM admission and KV/recurrent-state estimation safeguards remain enforced. The reported estimate and effective budget are not falsified; the estimate carries a warning that CUDA allocation may fail if physical free VRAM is insufficient. Source and regression coverage are implemented, but this change has not been tested, browser-accepted or exercised on hardware.

## Measured-memory admission (Priority 4) — SOFTWARE IMPLEMENTATION TESTED; ENTIRE PRIORITY DEFERRED

P4 remains **not closed**. The user explicitly chose to leave P4 as a whole for another day (2026-12-14). No further P4 browser, calibration, diagnostic, model-load, or hardware acceptance work is scheduled until the user reauthorizes it and a suitable stable GPU/WSL window is available. The controlled 16-layer / 6,144-context JPEG/PNG matrix passed its reserve criterion, but it ran one request per process and did not validate the candidate through an existing manager-retained worker across SLEEP/WAKE. The specific P4 candidate remains unactivated. Software implementation and regression coverage are recorded separately from all P4 acceptance.

### Implemented and validated

- Image workload metadata is payload-free at the manager boundary and includes count, encoded bytes, MIME types, per-image dimensions, maximum pixels per image, and aggregate pixels. PNG/JPEG/WebP headers are inspected without pixel decoding; animated PNG/WebP are rejected.
- Image requests are checked before model preparation/backend generation and again at worker reuse/lifecycle boundaries. Missing, stale, mismatched, or out-of-envelope profiles fail closed. Text-only behavior is unchanged.
- Profile identity includes model/projector and helper/server file fingerprints, effective runtime/admission settings, exact GPU-layer target, logical device index, physical NVML GPU UUID/PCI/name/VRAM, and NVIDIA driver version. Physical identity and driver version are mandatory; missing identity never falls back to device index.
- Profile headroom is applied to a copied resource budget. It does not alter the original budget, configured minimum-free floor, RAM budget, or the configured **512 MiB runtime free-VRAM reserve**.
- Successful worker start records the selected profile; SLEEP/WAKE retains it; confirmed unload/shutdown clears it.
- User-run software regression: focused Python set **233/233 passed**, complete Python suite **1,184/1,184 passed in 135.19s**, and complete JavaScript suite **107/107 passed** (2026-12-13). The focused set is included in the full Python count. This validates software regressions only, not managed multimodal hardware lifecycle.

### Hardware evidence and disposition

- Historical CUDA/NVML accounting reconciliation for this GTX 1050 / WSL setup remains valid: the stable approximately **639.92 MiB used-memory offset** is explained by ordinary CUDA MTMD projector tensor allocations. CUDA and NVML readings are not interchangeable.
- Historical 20/33-layer text-only inference reached **595.95 MiB CUDA free**; historical 20/33-layer image inference reached **427.95 MiB**, breaching the reserve by **84.05 MiB**. These measurements disqualify that placement for the observed workload and must not be repeated.
- The separate 16-layer / 6,144-context candidate matrix completed **15/15 runs** across JPEG single, PNG single, high-byte JPEG single, four-JPEG, and mixed-four cases, each with three repetitions.
- Across **543 CUDA samples**, the global minimum was **647,967,540 bytes (617.95 MiB)**. No sample fell below 512 MiB; the observed minimum retained **105.95 MiB above reserve**. All run records completed with no request or cleanup errors.
- Archive: `/home/hramos/bettervramd-calibration/session-20261213-132932/p4-calibration-results.tar.gz`; SHA-256: `a4247e368d2b11a148792f679985c51e506e9a42af1f4b3893edea584bf7c25d`.
- Candidate evidence SHA-256: `9cba7022cc750eb8a867154e14a429557605b0b8c59edf3cc7b8ff7d46de24ad`. Candidate scope: JPEG/PNG; max 4 images; max 1,228,800 pixels/image; max 4,915,200 total pixels; max 4,053,930 total encoded bytes; exact placement 16 GPU layers; context 6,144.
- This matrix was run as one request per process. It is not evidence of repeated manager-owned SLEEP/WAKE on one retained worker. A separate text-only manager lifecycle test passed, including explicit CLI sleep, inference wake, and automatic re-sleep. It does not substitute for managed multimodal lifecycle acceptance.

### Software validation — COMPLETE (2026-12-13)

- The retained-worker calibration path now verifies evidence against the worker's effective launch configuration and exact GPU-layer placement, binds the one-use capability to the model and worker PID, reuses the existing process without unload/replacement, blocks conflicting lifecycle operations, and requires same-PID sleep restoration for a complete run.
- The focused Python regression set covering calibration CLI/evidence, manager lifecycle, parallel inference, shared-worker abort, projector persistence, sleep/wake, and related CLI/dashboard regressions passed **233/233 tests**. The user's complete Python suite then passed **1,184/1,184** and the complete JavaScript suite passed **107/107**. The focused set is included in the full Python count.
- The full software suites validate source-level and mock/CLI behavior only. They do not prove a managed image request, persistent-worker multimodal SLEEP/WAKE, or production profile safety under live hardware conditions.
- No model load, inference, GPU query, build, or hardware operation was performed during this software regression validation.

### P4 follow-up — deferred by user decision (2026-12-14)

Do not schedule or perform P4 work for now. If the user later reopens P4 and has a suitable idle-GPU window, perform only the bounded managed multimodal lifecycle probe using the existing persistent shell worker. Do **not** repeat the completed 15-run calibration matrix. The probe must wake the retained worker, process the calibrated JPEG fixture, capture complete diagnostics, return to sleep, and repeat once to demonstrate a second wake. Preserve the existing 512 MiB reserve and all admission/configuration/build/model identities.

Do not treat the one-probe automatic setup profile as production-validated. The P4 15-case repeatability matrix and retained-worker hardware acceptance remain separate evidence. Image-bearing requests without a matching active per-model profile remain fail-closed.

## Chat follow-up and reasoning completion safety

**Priority 0: COMPLETE (2026-12-11).** The user has confirmed real inference testing has already been performed; exact behaviour is model/template-dependent and is not expected to be identical across all models. No further live model or GPU test is required for P0 closure.

The implementation calculates and records a bounded per-request reasoning cap without increasing total max_tokens; native and multimodal Chat forward it only when the active server reports supports_reasoning_budget. Unsupported capability profiles safely receive no guessed reasoning budget, and a model with no reasoning channel follows the final-only path.

Completed recovery behaviour covers empty and reasoning-only completions, whitespace-only failed output, useful partial output, cancellation/interruption, context overflow, retry, browser restoration, and persistent SQLite /turns reconstruction. Incomplete unanswered exchanges remain visible but are excluded from subsequent model context; earlier complete exchanges are retained.

The user-run full regression on 2026-12-11 passed **1,030 Python tests in 132.56s** and **96/96 Node tests**. New deterministic Mock Runtime manager/API coverage verifies supported, unsupported, and absent reasoning-budget capability profiles, plus persistence of a reasoning-only generation-limit completion as an incomplete turn.

The Mock Runtime validates orchestration and fallback policy, not llama.cpp's actual token sampler or every model template. Template-specific behaviour remains model-dependent. Do not reopen P0 without a reproducible regression or newly identified model/template defect. Live measured-memory admission remains a separate P4 issue. See [CHAT_REASONING_BUDGET.md](CHAT_REASONING_BUDGET.md) and [ROADMAP.md](ROADMAP.md#priority-0--chat-completion-safety-and-conversation-recovery).

## betterVRAMd application

| Area | Current status | Evidence / limitation |
| --- | --- | --- |
| Persistent conversations and image attachments | Backend and browser integration implemented; browser acceptance confirmed; latest full regression passed | Versioned SQLite schema v4 stores stable conversations, ordered messages and conversation-scoped attachment metadata. The manager lazily owns the database and bounded image attachment store under ~/.local/share/vramd/. CRUD, managed JPEG/PNG/WebP upload/read/delete, multimodal turn resolution across current and prior messages, queue-backed turn submission, startup reconciliation, and persistent chat-completions integration are implemented. The browser lazily creates conversations, persists streamed text and non-streaming image turns, restores saved text and managed images, and supports sidebar selection, rename and deletion. The API stores user messages before inference and assistant completion/failure/cancellation outcomes afterward; duplicate client message IDs are rejected. On 2026-12-07, the user ran the focused conversation/API/attachment suite: **158 passed in 78.41s**. On the subsequent UI hardening commit, `node --check vramd/web/app.js` and the Node streaming (3), Markdown renderer (2), and request-history (9) suites all passed (14 Node tests total). A mismatch between upload response `attachment_id` and the browser's expected `id` was corrected in both the composer and regression test. Failed/cancelled submitted turns now remain in the in-memory user context so a follow-up prompt does not omit the preceding user message. Saved-conversation restoration now hydrates all managed images before replacing the visible transcript, discards stale asynchronous loads when a newer conversation is selected, and blocks chat submission until restoration completes; New chat invalidates pending restores. A focused source regression test was added. On 2026-12-07, the user ran `tests/test_dashboard_feedback.py`, `tests/test_conversation_api.py`, and `tests/test_conversation_attachments.py`: **56 passed in 12.78s**; Python `compileall`, `node --check vramd/web/app.js`, and all 14 Node request-history/streaming/Markdown-renderer tests passed. The user subsequently confirmed the conversation, draft, History, sidebar, Continue/Retry, and transcript-restoration workflows in the browser. The latest full regression run passed 1,030 Python and 96 Node tests. Hardware/model stress remains a separate validation category. |
| Local document Library and explicit chat attachments | Storage and explicit TXT/Markdown/PDF attachment implemented; automated and real parser evidence recorded; browser acceptance deferred | Separate lazy-managed SQLite metadata store and private file storage; TXT, Markdown and PDF upload/list/metadata/content/delete API; browser upload/list/preview/download/delete and paginated browsing. The chat composer explicitly supports TXT/Markdown and text-based PDFs from the Library, and now also exposes a local **Add files** picker alongside image attachment. Local document selections are saved into the Library and attached immediately, reusing the existing verified text/PDF extraction and conversation snapshot path. The picker enforces the existing four-document, 128 KiB extracted-text and 10 MiB source limits. Focused source regression coverage is present; the broad Python regression suite passed 889 tests. Dedicated browser acceptance remains deferred. PDF extraction uses optional `pypdf`, a 10 MiB source-file cap, 100-page limit and 128 KiB extracted UTF-8 text limit; encrypted, malformed, empty and scanned/image-only PDFs are rejected, with no OCR. The API verifies Library metadata, stores server-generated extracted-text snapshots and a separate digest, and supports follow-up turns after the original PDF is deleted. Client-supplied snapshots remain rejected. The parser runs in-process, so input/page/output bounds are not a hard CPU/memory sandbox for malicious PDFs. Optional dependency: `pip install -r requirements-pdf.txt`. Existing Library evidence: user ran `tests/test_library.py`: **20 passed in 4.37s** before PDF changes. The consolidated local run on 2026-12-07 included the Library PDF unit/API/conversation coverage and passed as part of the full 687-test Python suite. The optional pypdf package is not part of the base environment. On 2026-12-07, pypdf 6.21.4 was installed into a temporary directory (not the project venv) and exercised against generated valid, encrypted, and malformed PDFs; real text extraction and encrypted/malformed rejection passed. Browser attachment acceptance remains pending. No automatic indexing or retrieval is implemented. The dedicated Library/PDF browser acceptance was explicitly deferred and remains outstanding; no existing Library content was modified during validation. |
| WebUI application experience | Redesign and follow-up design/interaction work complete and user-accepted; latest full regression passed | Chat-first shell, History and Current/Recent navigation, queue-backed chat, drafts, Continue/Retry, History preview, rename, conversation-aware header, persisted generation metadata, composer activity, Settings/Registry refinements, compact dialogs, projector picker/matching, top-bar status, Inspect/Estimate close behavior, and resident-versus-awake model actions. User-run full regression at that earlier checkpoint: 968 Python and 95 Node tests passed; the later full-suite baseline is recorded above. The user confirmed the browser follow-up checks. Tools/Plugins execution, external integrations, and Library/PDF browser acceptance remain separate deferred scope. |
| CLI interface | ASCII/JSON/quiet output, shell history/completion, configuration editing and per-load overrides implemented; latest full regression (1,030 Python / 96 Node) passed; full TTY acceptance passed; live model lifecycle exercised | Added shared panel/table rendering and normalization for mappings, dataclasses, enums and paths. Status, model, resource, queue, config, cache, and version commands use structured output where applicable and expose `--json`; leaf commands accept `--no-color` (plain output is the current default). `run`/`chat` render concise Reasoning/Response/Assistant channel labels without large separators; model load reports actual backend lifecycle stages to stderr; the interactive shell opens with a structured command panel that lists every in-shell command (including version, run, chat, and cache); a regression test was added for command discovery and included in the broad Python regression baseline. The model-load callback signature was checked against the manager implementation and is supported. Table rendering now shortens oversized cells to fit a detected TTY width while preserving complete values for redirected output; a narrow-terminal regression test was added. Optional standard-library `readline` integration now provides persistent shell history and argparse-derived command/subcommand/option completion on interactive terminals; non-TTY and no-readline environments retain the plain input fallback. History uses the XDG state directory (or `~/.local/state/bettervramd`); the directory is mode 0700 and the history file is created/restricted to mode 0600 before readline reads it. Regression coverage for path selection, fallback, completion candidates, and permission hardening passed in the consolidated 687-test Python run. TTY-aware model-load stage reporting now updates one stderr line on interactive terminals and emits plain stage lines when redirected. Chat separates explicit model-emitted reasoning from the final Assistant answer; Ctrl-C requests cooperative cancellation and returns status 130, while acknowledged cancellation is reported clearly. Regression coverage now targets typed stream separation, TTY/non-TTY lifecycle output, cancellation, and interruption. These tests passed in the consolidated 687-test Python run. RAM cache status/clear now use shared ASCII rendering and support `--json`, matching the other management command groups. The human-readable model list is intentionally limited to name, size, state and default status; detailed registry metadata remains available through `model info` and `--json`. The CLI now supports `model load --estimate` without starting or waking a worker, using the same GPU, context, parallel-slot and thread options as a real load. Existing focused coverage asserts that every override reaches the estimator without loading. New cases additionally assert that the configured default is used when the name is omitted and that `--force --estimate` is rejected before model lookup, estimate, or load/wake. These regression cases are included in the broad Python regression baseline (**889 passed**). `resource estimate` accepts those same worker options and reports the resolved settings used by the estimate. Run help now explicitly demonstrates the required quoted positional prompt; model load/resource estimate show common option examples, and run/chat document active-then-default model resolution. Parser-help regression coverage is included in the broad Python regression baseline (**889 passed**). New recursive parser-tree coverage asserts that every leaf command exposes --debug, --no-debug, --no-color and --quiet, and checks the model-load estimate and required positional run-prompt guidance. Human-readable `config list` now renders grouped, wrapped setting records instead of a horizontally compressed metadata table; JSON output remains unchanged. These focused regression tests are included in the broad Python regression baseline (**889 passed**). Chat/run output uses concise channel labels without large separators, and interactive inference suppresses console lifecycle INFO logs while retaining file diagnostics. Leaf commands now accept `--quiet`: it suppresses request/shell banners, model-load lifecycle progress, and console lifecycle logs while preserving file diagnostics, generated answers (with concise Reasoning/Response labels), command results, JSON and stderr errors. Quiet output is newline-terminated. Regression tests cover quiet stream formatting, lifecycle suppression, and parser acceptance. The consolidated Commander validation on 2026-12-07 passed the full Python suite (687 passed in 88.88s), compileall, node --check for app.js and all three browser helper modules, and all 14 Node request-history/streaming/Markdown-renderer tests. CLI smoke checks passed for top-level/model/queue help, plain and JSON version output, and JSON configuration validation. The manager-level all-resources unload path was made explicit (unload_all_models / lifecycle all_models=True) so model unload all no longer relies on the default active-model unload semantics. Interactive shell syntax/command diagnostics now use stderr, recoverable shell command failures affect the eventual process exit status, and Ctrl-C/command cancellation preserves status 130; chat prompt Ctrl-C now also returns 130 (EOF remains a normal exit), with focused regression coverage included in the broad Python regression baseline (**889 passed**). Strict JSON serialization now rejects NaN/Infinity, model-load JSON mode suppresses console lifecycle logs and progress, and non-TTY shell and chat sessions omit interactive banners, prompts, and chat-only notices. New regression cases cover strict JSON, full redirected table values, and piped shell output; these are included in the broad Python regression baseline (**889 passed**). At that earlier checkpoint, interactive terminal acceptance remained pending and no model was loaded in that specific smoke session. Subsequent full TTY acceptance passed, and the later live runtime acceptance is recorded below. On 2026-12-07, live hardware acceptance verified default-model `chat` without `-m`, explicit model load/unload, repeated inference, SLEEP/WAKE with worker reuse, and multiple retained sleeping workers. See the Live hardware acceptance section below and ROADMAP.md Priority 1. The full TTY acceptance passed command dispatch, Tab completion, Up-arrow history, history permissions, command-specific help, Ctrl-C recovery, and piped/non-TTY output. Session 31 also exercised explicit model load/unload in the persistent shell. |
| Plugin catalog and permission configuration | Catalog, API, UI, dormant permission grants and storage hardening implemented; consolidated validation pending; execution unavailable by design | Persistent local descriptor catalog and API; entries default disabled; grants are constrained to a fixed permission allowlist and to permissions requested by each descriptor. The UI can add, enable/disable, grant/revoke, and remove descriptors. Catalog entries are metadata only; API reports `execution_available: false`; no plugin code is imported, installed, or executed. |
| Model registry and default model | Existing lifecycle/UI runtime-verified; persistent inspection metadata implementation committed, local validation pending | Persistent manifest and independent registration/load. Manager registration now requires successful GGUF inspection and persists model/projector metadata, SHA-256 identities, and lightweight fingerprints; unchanged records are reused at startup, and changed content is re-inspected. The focused metadata persistence tests are authored but not yet run. Explicit Load starts or wakes the managed worker. Earlier user-run API/dashboard/lifecycle coverage (**199 passed**) and browser acceptance remain valid for the pre-existing Registry/Load behavior. The registered Qwen3.5 model's persisted BF16 mmproj path was used by the real worker; explicit API unload stopped the process group and released device memory. |
| Model inspection and projector preflight | Implemented | Metadata-only inspection distinguishes definite mismatch from unknown/unverified compatibility. | 
| Dashboard Inspect/Estimate feedback | Browser smoke-tested | Headless Chrome verified Inspect and Estimate actions, progress labels, populated result panels, and API connection without loading model weights. |
| Initial resource estimate | Implemented; conservative | Accounts for weights, supported KV layouts, Qwen3.5 recurrent state, and auxiliary projector file-size headroom. Auxiliary RAM/VRAM headroom is now exposed as a separate estimate component; it is a file-size upper bound, not measured MTMD runtime usage. Runtime overhead remains incomplete. |
| llama.cpp supplementary estimate | Build- and estimate-verified; mock-tested | `llama-fit-params` built from the current custom fork and completed Qwen3.5 + mmproj no-allocation estimates. The Python helper reports main-model and aggregate MTMD/projector totals separately; the dashboard now labels aggregate MTMD rows correctly instead of displaying model-only fields. Zero GPU layers moves projector weights to Host, although the main-model compute estimate still includes CUDA compute memory. |
| Lifecycle and worker pool | Runtime-verified | One awake model at a time; retained sleeping worker reused across text and multimodal requests; explicit unload confirmed process-group exit. |
| SLEEP 2.0 / WAKE orchestration | Runtime-verified for text and multimodal Qwen3.5 paths; quarantine recovery mock-tested | Repeated text and image requests completed after WAKE; MTMD projector reloaded from mmproj; SLEEP returned device-wide VRAM to approximately 45 MiB. Low-budget preflight rejection and recovery passed. Both targeted projector-reconstruction quarantine/cleanup regression tests passed (2 passed); actual llama.cpp MTMD failure injection on hardware remains pending. |
| Private worker IPC | Implemented and runtime-smoke-tested | Inherited AF_UNIX command channel plus independent cancellation channel; protocol v1. |
| CLI multimodal image input | Source implemented | Repeated --image for run; /image for the next interactive chat turn. No audio/video input. |
| HTTP API text streaming | Runtime-verified | Live SSE completion, request-scoped disconnect cancellation, active generation cancellation, and cancellation during Thinking passed against the managed Qwen3.5 worker. |
| Browser text streaming and cancellation | Live streaming verified; UI cancel remains mock-tested | Headless Chrome received real model SSE and observed four incremental answer updates. API-level active cancellation and request-scoped disconnect passed; the dashboard Cancel button itself has not yet been clicked against a live worker. |
| HTTP API image input | Runtime-verified | Synthetic PNG data-URL chat requests returned correct visual descriptions both after fresh model load and after SLEEP 2.0 / WAKE. Image-bearing chat remains non-streaming. |
| Browser image attachments | Browser UI-tested with synthetic transport | Headless Chrome verified PNG selection, preview/removal, mixed text-plus-image ordering, image-only turns, and non-streaming request selection. Live API image inference is verified; live browser file attachment submission remains unverified. Image-bearing history is not restored after page reload. |
| Request queue/history | Runtime-verified; browser pagination mock-tested | New requests are accepted while another inference owns the lifecycle lock. Live queued cancellation left the active request untouched; active and stream cancellation passed; request-history Continue restored the real conversation, model, reasoning, and answer after page reload. |
| Session configuration | Implemented | Allowlisted settings, full config validation, no active worker/model or queued/running requests; not persisted to config file. |
| Model-provided reasoning channel and Thinking toggle | Runtime-verified for the switchable Qwen3.5 template; non-streaming cancellation enhancement implemented; focused regression included in the passing API suite | Live streaming and non-streaming responses returned separate reasoning/final fields; headless Chrome rendered both separately and restored them from request history. Streaming cancellation preserved partial reasoning. The manager now captures internal reasoning deltas for reasoning-capable non-streaming chat so acknowledged cancellation can retain partial output; focused mock regression test is authored but not yet run. Fixed-reasoning and non-reasoning template capability cases remain covered by llama.cpp `test-chat-template`, not a separate live-model run. |
| Audio/video, remote image URLs, tool calls | Not implemented | Deferred. |

## llama.cpp memory/VMM project

| Area | Current status | Evidence / limitation |
| --- | --- | --- |
| Per-buffer CUDA VMM weight allocation | Implemented | Separate from the ordinary CUDA allocator pool; reserves VA and maps physical backing. |
| Pageable-RAM weight backup | Implemented | Logical buffer contents are backed up; mapped physical VRAM backing is released on sleep. |
| Transactional sleep/wake | Implemented; component tests recorded | Prepare/commit/rollback, bounded retry classification, partial-state reconciliation, and cleanup bookkeeping. |
| Orphaned VMM cleanup | Implemented | Failed destruction retains the resource record; later allocations retry cleanup and fail closed while cleanup remains incomplete. |
| Context teardown/recreation | Implemented | Main context and server slot/batch state are rebuilt before reporting awake. |
| Multimodal MTMD sleep/wake | Implemented in source; partial hardware evidence | MTMD state/projector allocations are destroyed on sleep and reloaded from the mmproj file on wake; projector weights are not VMM-backed. |
| Private IPC dispatcher | Implemented and built | Managed worker mode uses inherited descriptors and does not expose a worker TCP listener. |
| Stream events and cancellation | Implemented in protocol | Correlated chunk events share the single-flight command channel; cancellation uses an independent control channel. |
| GGML_CUDA_NO_POOL_VMM | PASS at compiled source-path and representative runtime level | The tested CUDA backend was compiled with `GGML_CUDA_NO_POOL_VMM=ON` and `GGML_CUDA_NO_VMM=OFF`. The exact compile command contains `-DGGML_CUDA_NO_POOL_VMM`; source-path inspection confirms ordinary temporary allocations route through `ggml_cuda_pool_leg` while model-weight VMM remains enabled. The same linked llama-server performed representative text and multimodal inference with model-weight SLEEP/WAKE. `test-model-vmm-transaction`, `test-cuda-vmm`, and `test-cuda-vmm-fault` passed 3/3. No per-allocation runtime trace was available.
| llama-fit-params MMProj estimate | Build- and estimate-verified; mock-tested | `llama-fit-params` built and completed Qwen3.5 + mmproj no-allocation estimates at 8 and zero GPU layers; all 13 Python estimator tests passed. This does not replace runtime memory accounting. |

## Chat response rendering — implementation and browser acceptance complete

- Added pinned, locally served browser distributions of markdown-it 14.3.1 (MIT) and DOMPurify 3.4.17 (Apache-2.0 / MPL-2.0). The dashboard has no CDN or runtime network dependency for Markdown rendering.
- Added a dedicated renderer module. Raw HTML parsing is disabled, Markdown image syntax is disabled to prevent unsolicited remote image loads, generated markup is sanitized with an explicit element/attribute allowlist, and the sanitized DOM fragment is inserted only after sanitization. If either dependency is unavailable or rendering fails, the assistant output falls back to literal text.
- Assistant completed/restored messages and streamed output now share the renderer. Streaming updates are coalesced with requestAnimationFrame and flushed on completion, cancellation, and interruption. The original Markdown string remains the chat-history/API value.
- User messages and the existing validated image-attachment path remain separate from assistant Markdown rendering.
- Added Node parser fixtures and a standalone browser acceptance fixture covering semantic Markdown, raw HTML, unsafe URLs, remote image suppression, external-link isolation, and stream finalization.
- The user ran the standalone fixture in headless system Chrome on 2026-12-06; all **17 checks passed**. The DOM verified semantic Markdown structures, responsive table wrapper, safe links, raw-HTML neutralization, remote-image suppression, and stream finalization. The renderer remains local-only with literal-text fallback if dependencies or rendering fail.
## API error response contract — implemented; browser offline acceptance pending

- The HTTP API returns stable broad and operation-specific `error.code` values alongside safe `error.message` text. Existing clients that read only `message` remain compatible.
- Explicit request validation remains represented by `ApiRequestError`; expected errors on mutating/lifecycle operations retain their intended 400/403/404/409 mappings.
- Unexpected failures escaping route handlers are logged with the request correlation ID and returned as sanitized 500 responses. Passive status/resource/scheduler/configuration/list snapshots use strict internal-error classification, including `RuntimeError`, so internal faults are not misreported as client conflicts or missing resources.
- Domain-specific codes cover model operations, request submission/cancellation/retry, configuration reads/updates, status/resource/scheduler snapshots, default-model lookup, and inference failures. Queue-worker diagnostics retain a safe message, stable code, and timestamp while detailed exceptions remain in server logs.
- The shared browser formatter supplies titles and recovery guidance for known API codes and classifies network-unavailable, timeout, malformed-response, and interrupted-stream failures. JSON requests, direct streaming requests, SSE parsing, dashboard notices, and Inspect/Estimate feedback use the shared formatter.
- Local validation on 2026-12-06: `tests/test_api_server.py` **121 passed**; `node --test tests/test_streaming.js` **3 passed**; `node --check vramd/web/streaming.js` passed. The API run includes sanitized read-only `RuntimeError` failures, preserved lifecycle-conflict mappings, default-model lookup failures, inference sanitization, and queue diagnostic sanitization.
- Remaining: browser-level offline/server-unavailable acceptance and broader browser verification of recovery guidance across operation panels.

## Latest Monitoring refinement

The dashboard refreshes status, resource telemetry, resource budget, model inventory, queue, request history, and configuration independently. A failed endpoint no longer discards successful responses from the same refresh cycle. Failed sections retain their last known values, the connection indicator distinguishes partial availability, and Monitoring reports stale endpoint names with a manual refresh action. Source regression coverage is committed; browser and automated validation remain pending.

## Verification evidence

### betterVRAMd Python and browser tooling

- On betterVRAMd branch `fix/concurrent-queue-submission`, source baseline `bb2d8bc`: full Python suite **419 passed in 53.78s**.
- Node request-history and SSE parser suites: **11 passed** with `node --test tests/test_request_history.js tests/test_streaming.js`.
- `.venv/bin/python -m compileall -q vramd tests`, `node --check vramd/web/app.js`, `node --check vramd/web/request-history.js`, `node --check vramd/web/streaming.js`, and `git diff --check` passed.
- New queue-admission regression tests verify submission does not block behind the active operation lock, stopped managers reject new submissions, and synchronous `run` claims its own request despite a higher-priority concurrent queue item.
- Headless Chrome 158 exercised the actual dashboard against the live API and Qwen3.5 worker. It observed four incremental answer updates and the exact answer `BROWSER_STREAM_OK`.
- A second live headless Chrome run enabled Thinking and verified separate reasoning/final DOM updates (113 reasoning updates), then reloaded the page and used Continue to restore the original model, user message, reasoning, and final answer.
- The runtime API session used `max_vram_mb=3000` and `memory_reserve_mb=512` for the tested Qwen3.5 + BF16 mmproj placement. This was an in-memory session update only; no config file was changed.
- No persistent dashboard preference/configuration was changed by the acceptance scripts.

### Private IPC and text inference

- Custom CUDA llama-server build succeeded with CUDA 12.6 and compute capability 6.1 at the recorded verification commit.
- The full Python suite passed 161 tests at the earlier IPC integration milestone.
- A Qwen2.5-0.5B-Instruct Q4_K_M smoke test through the actual VRAMDManager exercised structured chat formatting, tokenization, completion, SLEEP 2.0, same-process WAKE, a second completion, another SLEEP, and graceful shutdown.
- The worker PID was retained across sleep/wake. Worker logs confirmed VMM backup/unmap and context reconstruction. After manager shutdown, no worker remained and reported GPU memory returned to 0 MiB.
- This is a controlled text-model smoke test, not a benchmark or stress test.

### VMM and server component tests

- Low-level CUDA VMM and model-transaction tests have recorded passing runs, including fault-injection coverage for allocation, mapping, backup, restore, rollback, and destruction paths.
- The coordinated MTMD lifecycle change compiled; test-server-component passed at the recorded commit.
- Under GGML_CUDA_NO_POOL_VMM=ON and GGML_CUDA_NO_VMM=OFF, the ordinary CUDA allocator source and custom VMM weight source compiled, and test-cuda-vmm-fault linked. Its execution blocked in uninterruptible WSL DXG I/O; no test pass is claimed for that configuration.
- The full llama-server relink with that option and live validation remain pending.

### Supplementary llama.cpp estimate

- Built `llama-fit-params` from custom fork commit `1c6ef85` with CUDA 12.6 / SM 6.1; the full server target was not rebuilt.
- Qwen3.5-4B Q4_K_M + matching BF16 mmproj estimate-only invocation succeeded with 8 GPU layers and with zero GPU layers. The Python estimator consumed both outputs.
- At 8 GPU layers: main model 1,489 MiB CUDA0 + 2,226 MiB Host; MMProj 867 MiB CUDA0 + 24 MiB Host.
- At zero GPU layers: main model weights 2,571 MiB Host, while 1,002 MiB of compute memory remained on CUDA0; MMProj was 867 MiB Host and 0 MiB VRAM. This distinguishes no GPU-resident model weights from the remaining CUDA compute reservation.
- CPU-only MMProj estimation initially exposed a null-device assertion in the fit-params output loop. The fork now maps null/CPU/host-backed entries to Host and aggregates them. `--no-kv-unified` is also accepted by fit-params so the estimate can match the worker's context setting.
- `tests/test_llama_estimator.py`: 13 passed, including CPU-only projector placement and missing projector rows remaining unknown rather than zero.
- These are no-allocation estimates; no server, model tensor weights, or inference were started. Backend initialization can still create a small driver/device context.

### Multimodal hardware acceptance — 2026-12-06

Tested model pair: `Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M.gguf` plus `mmproj-Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-BF16.gguf`, GTX 1050 4 GiB under WSL2. betterVRAMd source branch `fix/concurrent-queue-submission` at `bb2d8bc`; custom llama.cpp checkout `bettervramd-vmm` at `cab85e9`.

Observed:
- Explicit API unload stopped the retained sleeping worker; manager status became unloaded and `nvidia-smi` reported 0 MiB used.
- A fresh model load then completed image inference and returned `red circle, blue square`.
- The worker automatically completed SLEEP 2.0 after inference. Subsequent requests woke the retained worker, reloaded the matching mmproj, and completed image inference again; observed answers were `red circle, blue square` and `square`.
- Repeated SLEEP 2.0 / WAKE cycles completed without worker exit or quarantine. Worker logs explicitly recorded loading the BF16 mmproj during WAKE.
- With 15 GPU layers, device-wide memory was approximately 2,477 MiB while awake and approximately 45 MiB while retained sleeping. After explicit unload it returned to 0 MiB. These are device-wide samples, not per-allocation measurements.
- The initial/default runtime budget (1,800 MiB max VRAM, 2,048 MiB RAM reserve) rejected the image request with HTTP 409 before worker startup; status remained unloaded and GPU use stayed at 0 MiB. Restoring 3,000 MiB max VRAM and 512 MiB RAM reserve allowed the same image request to succeed. This validates preflight fail-closed behavior and recovery after a budget rejection, not projector reconstruction failure or quarantine.
- The 3,000/512 runtime budget was session-only and was not persisted to config files.

Still pending:
- Controlled insufficient-VRAM projector reconstruction failure, quarantine, and recovery after restoring the budget.
- Separate measurement of projector/MTMD allocation release/reload versus main-model VMM backup/unmap.
- Optional CUDA temporary-pool configuration runtime validation remains a separate Priority 3 task.

The previous 2026-12-05 failure record is superseded for the tested model/build/configuration by these successful fresh-load and post-WAKE image runs; it remains useful historical evidence of the earlier failure mode.

### Chat-first WebUI focused regression validation — 2026-12-06

- `tests/test_dashboard_feedback.py`, `tests/test_model_registry_persistence.py`, and `tests/test_api_server.py`: **137 passed in 50.77s**.
- `node --check vramd/web/app.js` passed with no syntax errors.
- This validates the current dashboard source contracts, model discovery/registry persistence, and API test coverage. It does not prove browser-level navigation state preservation or responsive sidebar behaviour; those remain pending.
- No model was loaded and no GPU inference was run.

### Projector controls and request-history acceptance — 2026-12-06

- Headless system Chrome exercised the real dashboard HTML and JavaScript against a stateful mock API.
- Verified projector association set, clear-to-null, prompt cancellation, and the disabled-state guard for cached mappings/retained workers.
- Verified request history loads 50 initial records and 5 older records, requests offset 50, preserves descending order without duplicates, and hides Load older after the final page. API ordering uses descending `created_at`, then descending `request_id` for timestamp ties.
- Verified mock Load and Unload transitions, including projector controls disabling while loaded and re-enabling after unload. These checks do not validate real worker startup, WAKE, switching, recovery, or inference.
- Targeted dashboard/API/projector Python suite: 104 passed; API-server module: 97 passed; dashboard feedback suite: 4 passed; Node request-history suite: 9 passed. No full-suite rerun on the latest source baseline is claimed.
- No model was loaded, no inference was run, and no GPU operation was performed.

### Thinking capability and reasoning-channel validation — 2026-12-06

- The custom CUDA llama-server at llama.cpp `cab85e9` retained the earlier `test-chat-template` pass for switchable, fixed-reasoning, and non-reasoning templates.
- Live Qwen3.5 Thinking-on streaming returned separate reasoning and final-answer channels; Thinking-off returned ordinary answer content without a reasoning channel.
- Live non-streaming Thinking returned final answer `4` and a separate 446-character reasoning field.
- Headless Chrome against the real API/model rendered reasoning separately from the final answer, observed 113 incremental reasoning updates, and restored both fields after page reload via request-history Continue.
- Cancelling a live Thinking stream after 25 reasoning chunks produced a cancelled request with 82 characters of partial reasoning retained and no final answer; the worker remained alive and sleeping.
- A separate non-streaming queued-request cancellation did not retain partial reasoning. This path does not stream internal deltas to the manager and remains a known limitation distinct from the browser's streaming chat path.

## Local checkout reconciliation

- The queue-admission fix, scheduler request-ID claim, and regression tests were consolidated into the authorized `vmm-sleep-wake` branch by squash merge `84cde6a`. Future implementation continues directly on `vmm-sleep-wake`; no additional working branch is needed.
- The custom llama.cpp checkout remained on `bettervramd-vmm` at `cab85e9`; no llama.cpp source was changed in this task.
- The local `config/default.toml` preference `api.enabled = true` remains a local-only override; the committed default remains `false`. The live memory-budget adjustment was session-only.
- The original pre-sync stash and `/tmp/betterVRAMd-pre-sync-b14ebdd.patch` backup remain preserved. No destructive reset, clean, or rebase was used.

## Current limitations

1. Multimodal image inference after fresh load and repeated SLEEP 2.0 / WAKE is runtime-verified for the tested Qwen3.5 + BF16 mmproj pair. Admission-level insufficient-budget rejection and recovery are verified; source-level projector reconstruction quarantine/cleanup tests are recorded, while real hardware failure injection and phase-separated MTMD memory diagnostics remain pending.
2. Streaming chat cancellation during Thinking is runtime-verified. Non-streaming reasoning-capable chat now captures internal deltas for partial-result retention; focused mock test execution is pending.
3. The supplementary MMProj estimate is build- and estimate-verified; no-allocation output does not replace runtime accounting.
4. The optional ordinary-pool VMM switch needs a complete server relink and CUDA validation after WSL GPU-PV recovery.
5. The Python initial-placement estimate remains conservative and does not fully predict compute/graph/runtime overhead; the tested Qwen3.5 pair required a session-only budget adjustment.
6. Live Thinking and fixed-template component tests pass. A separate live model using a fixed-reasoning (non-switchable) template has not been exercised.
7. Projector controls and model-specific projector selection have since been browser-accepted, including quantization-independent matching for the tested model filenames. Real hardware failure-injection and phase-separated MTMD memory diagnostics remain separate runtime-validation items.
8. The dashboard Cancel button itself remains mock-tested; API-level active and stream cancellation passed against the real worker.
9. Audio/video, remote image URLs, image streaming, and full OpenAI API parity remain out of scope. The Tools/Plugins catalog is implemented as metadata and dormant permission configuration only; executable tools and external connections remain unavailable.


### Shared actionable dashboard error feedback — 2026-12-06

- Local validation of the backend error contract and shared frontend formatter: Node streaming tests **3 passed**; JavaScript syntax checks passed for streaming.js and app.js; tests/test_api_server.py **100 passed in 50.40s**.
- Extended the shared formatter to dashboard notices and model-discovery feedback, including title, original technical message, and recovery guidance. Chat interruption text now uses the same formatted explanation.
- Normalized response-body read failures in both JSON and streaming requests, not only initial fetch() failures.
- Added a dashboard source-contract regression test for shared error feedback. Its execution is pending.
- Browser-level offline/server-unavailable acceptance remains pending. No model was loaded and no inference/GPU operation was performed.


### Domain-specific API error codes — 2026-12-06

- Added a manager-operation wrapper that preserves HTTP status semantics while attaching stable operation-specific codes. It maps expected permission, missing-file, validation, and lifecycle-conflict exceptions to 403/404/400/409; unexpected failures are logged and returned as a safe 500 message with the operation code.
- Applied operation codes to model discovery, registration, lookup, inspection, resource estimation, load/unload, default-model changes, unregistration, projector changes, request submission/cancellation/retry, and session configuration updates.
- Added matching frontend recovery guidance for these codes.
- Added API regression tests for discovery, registration, and model-load failures. Local execution is pending.
- Latest confirmed local checks: dashboard feedback **10 passed**; streaming tests **3 passed**; both frontend JavaScript syntax checks passed; API suite before these domain-code changes **100 passed**.


### Domain-specific API error codes — 2026-12-06

- Added operation-specific API error codes for model discovery/registration/lookup/inspection, resource estimation, load/unload, default-model changes, unregistration, projector changes, request submission/cancellation/retry, and configuration updates.
- The API wrapper preserves expected HTTP status classes (permission 403, missing resource 404, invalid data 400, lifecycle conflict 409); unexpected operation exceptions are logged and returned as a safe 500 message with the operation code.
- Streaming cancellation and inference-failure SSE events now include stable codes; the frontend catalogue provides corresponding recovery guidance.
- Added API regression coverage for discovery, registration, and load errors, and updated SSE cancellation/failure assertions. These latest tests still need local execution.
- Most recent confirmed local tests: dashboard feedback **10 passed**; streaming formatter tests **3 passed**; API baseline **100 passed** before this domain-code slice. No model was loaded or inference/GPU operation performed.


### Operational status and resource-budget error codes — 2026-12-06

- Extended the operation-specific API error contract to manager status, passive resource monitoring, resource-budget calculation, and scheduler status endpoints.
- Added matching frontend recovery guidance and parametrized API regression coverage for all four endpoint failures.
- Local validation of this latest slice is pending. The immediately preceding API/dashboard validation passed 113 tests; streaming formatter tests passed 3 tests.


### Operational snapshot error classification — 2026-12-06

- Reviewed the generic manager-operation exception mapping and identified that read-only status/resource/scheduler endpoints could misreport internal `ValueError`, `TypeError`, or `KeyError` faults as client errors or missing resources.
- These four operational snapshot endpoints now disable that expected-input classification: lifecycle `RuntimeError` remains HTTP 409, while other unexpected snapshot faults are logged and returned as safe HTTP 500 responses with their operation-specific error code.
- Added regression coverage for resource-monitor `ValueError`, resource-budget `KeyError`, scheduler `TypeError`, and manager-status `KeyError`.
- Previous checkpoint on commit `1f27399`: `tests/test_api_server.py` **107 passed**; `node --test tests/test_streaming.js` **3 passed**; syntax checks for `streaming.js` and `app.js` passed. The new strict-classification regression tests have not yet been run locally.


### Queue worker execution diagnostics — 2026-12-06

- Queue-worker exceptions now carry the stable diagnostic code `queue_worker_execution_failed` in the queue-status payload, alongside the existing error text and timestamp.
- The worker clears the code together with the error text/timestamp after a successful scheduler poll, including an empty poll.
- The dashboard now renders the shared title and recovery guidance for this worker error instead of showing only a raw error string.
- Regression assertions cover code publication, locked diagnostic snapshots, and clearing the code after recovery. User validation on 2026-12-06: API suite **111 passed**; Node streaming suite **3 passed**; syntax checks for `streaming.js` and `app.js` passed.
- No worker/model was started by these source changes; validation used API tests and JavaScript checks only.


### API request correlation identifiers — 2026-12-06

- Each API request now receives a correlation identifier. A single caller-supplied `X-Request-ID` is accepted only when it matches the restricted 1–64 character ASCII token format; otherwise the server generates a UUID-style hexadecimal identifier.
- JSON and static responses return the identifier in the `X-Request-ID` response header. JSON error envelopes include `error.request_id`; SSE responses return the header and streaming cancellation/failure events include `request_id`.
- Unhandled JSON and streaming failures include the identifier in server logs. The frontend formatter preserves identifiers from API error envelopes, and dashboard notices display them for support/debugging.
- Added API coverage for caller-supplied IDs, invalid-ID replacement, JSON error propagation, and SSE response headers; Node coverage verifies JSON/SSE error propagation.
- User validation on 2026-12-06: `tests/test_api_server.py` **112 passed** after the request-ID cancellation assertion was corrected. The preceding Node streaming suite passed **3 tests**; `node --check` passed for `streaming.js` and `app.js`; `compileall -q vramd` passed. No model load or inference/GPU activity was required.


### SSE inference error sanitization — 2026-12-06

- Unexpected streaming inference exceptions are logged with the request correlation ID but no longer returned verbatim to the client. The SSE error retains the stable `inference_failed` code and request ID, with a safe instruction to check application logs. Cancellation events also use a fixed safe message rather than forwarding arbitrary exception text.
- The API regression tests verify that internal generation and cancellation exception text is absent from SSE responses, and that event request IDs match their response headers.
- Local validation is pending.


### API read-path diagnostics and non-streaming error sanitization — 2026-12-06

- Added operation-specific error codes for model listing, request-history listing, request lookup, and configuration reads. Passive list/config snapshots classify malformed internal data as HTTP 500; missing request lookup remains HTTP 404.
- Added matching frontend recovery guidance for these read operations.
- Non-streaming chat/text inference now logs unexpected backend exceptions with the request correlation ID and returns a safe `inference_failed` response instead of exposing exception text. Request parsing and validation remain outside this inference wrapper.
- Added API regression coverage for all four read operations and sanitized non-streaming inference failures.
- Local validation is pending; no model load or GPU inference is required.

### Queue-worker API diagnostic sanitization — 2026-12-06

- The queue worker retains the original unexpected exception in private process state and logs its traceback for diagnosis.
- The `/v1/queue` response now replaces that internal exception text with the stable message: `Queue worker encountered an unexpected error. Check the application logs.`
- The operation code (`queue_worker_execution_failed`) and failure timestamp remain available to the dashboard, preserving actionable status without exposing backend paths or exception details.
- The API regression test injects private scheduler/traceback text and verifies it is absent from the response while the diagnostic code and timestamp remain intact.
- Local validation pending.

### API fallback exception sanitization — 2026-12-06

- The HTTP route dispatcher now treats every exception that escapes an explicit `ApiRequestError` or manager-operation wrapper as an internal server failure. It logs the traceback with the request correlation ID and returns only the stable `internal_error` response; raw `ValueError`, `TypeError`, lookup, and runtime exception messages are no longer echoed as client errors.
- Expected request validation remains explicit through `ApiRequestError`, preserving intentional 400/404/405/413/408/501 messages.
- Default-model lookup for queued requests and completion response metadata now uses the manager-operation boundary with `default_model_lookup_failed` and safe 500 handling.
- Regression tests inject private default-model registry details and an unexpected queue snapshot `TypeError`, asserting neither leaks into the API response.
- Local validation pending.

### Streaming default-model lookup sanitization — 2026-12-06

- Streaming chat and text completions now route an omitted-model lookup through the same `default_model_lookup_failed` manager-operation boundary as non-streaming requests.
- A regression test verifies that a private registry exception returns a safe HTTP 500 JSON error before SSE headers are sent, with no inference started and no internal details exposed.
- Local validation pending.

### Read-only API runtime-error classification — 2026-12-06

- Read-only manager operations with `classify_expected_errors=False` now classify unexpected `RuntimeError` exceptions as sanitized HTTP 500 responses, matching the existing treatment of unexpected type, value, permission, and lookup failures.
- Lifecycle and mutating operations retain the existing expected `RuntimeError` to HTTP 409 conflict mapping.
- Added a regression case for a failing manager status snapshot. Local validation pending.


### API error contract validation update — 2026-12-06

- The latest API test run on commit `20a5ed5` passed: **121 passed in 60.28s**.
- This closes the earlier pending local-validation entries for API fallback sanitization, streaming/non-streaming default-model lookup sanitization, read-path domain codes, queue-worker diagnostic sanitization, and strict operational snapshot classification.
- The first run exposed four stale assertions expecting HTTP 409 for unexpected `RuntimeError` failures on passive snapshot endpoints. Those expectations were corrected to HTTP 500 with the safe operation-failure message; the rerun passed all 121 tests.
- Expected `RuntimeError` conflicts on mutating lifecycle operations remain HTTP 409. No model was loaded and no GPU/inference activity was required.


### Non-streaming completion default-model resolution — 2026-12-06

- Non-streaming chat/text completions now resolve an omitted model through the sanitized `default_model_lookup_failed` boundary before calling inference, then use that same resolved model for both execution and response metadata.
- This prevents a completion from running successfully and then returning HTTP 500 because a second, post-inference default-model lookup failed. It also avoids starting inference when the initial default-model lookup fails.
- Added a regression test asserting a failed lookup returns a sanitized 500 and leaves the manager inference call list empty.
- Source and regression test are committed; local API-suite validation passed on 2026-12-06: `tests/test_api_server.py` **122 passed in 60.76s**. No model load or GPU activity was required.


### Non-streaming completion default-model resolution validation — 2026-12-06

- User pulled commit `6294b49` and ran `tests/test_api_server.py`: **122 passed in 60.76s**.
- This validates the regression case proving that a failed default-model lookup returns a sanitized 500 before any inference call, alongside the full API-server test module.
- No model was loaded and no GPU/inference activity was performed.


### Streaming completion default-model reuse — 2026-12-06

- Streaming completions now pass the model resolved before SSE headers are sent into `manager.run()`, rather than passing `None` and triggering a second default-model lookup.
- The streaming completion regression test asserts that the model passed to inference exactly matches the model reported in the first SSE chunk.
- Implementation commit `6b8af3c`; regression assertion commit `46d114a`. User validation passed on 2026-12-06: `tests/test_api_server.py` **122 passed in 61.66s**.
- No model load or GPU activity was required.
- No model load or GPU activity is required for validation.


### Streaming completion default-model reuse validation — 2026-12-06

- User pulled through `daf8c36` and reran `tests/test_api_server.py`: **122 passed in 61.66s**.
- Confirms the resolved default model is reused for streaming inference and response metadata; no second manager-side default lookup is requested by the API.


### Streaming default-model validation guard — 2026-12-06

- Streaming completions now validate the resolved model name as a non-empty string before sending SSE headers, matching the non-streaming path.
- Added regression coverage for both `None` and an empty default-model value; each must return a normal HTTP 400 response without starting inference.
- Implementation commit `4c5be22`; tests commit `ecdd329`. Local API-suite validation is pending.
- No model load or GPU activity is required for validation.


### Streaming default-model validation guard — local validation — 2026-12-06

- User pulled through `97f8c74` and ran `tests/test_api_server.py`: **124 passed in 61.78s**.
- Confirms that streaming completions reject both a missing (`None`) and empty default-model value with a safe HTTP 400 before SSE headers are sent, without starting inference.
- This run also retains coverage for the previously validated API error contract and default-model resolution/reuse paths. No model was loaded and no GPU/inference activity was performed.


### Non-streaming Thinking cancellation — focused local validation — 2026-12-06

- User pulled through `5f44dea` and ran `tests/test_manager_module_lifecycle.py -k cancelled_mid_thinking`: **1 passed, 52 deselected in 0.33s**.
- Confirms that non-streaming reasoning-capable chat retains partial model-emitted reasoning when cancellation occurs before a final answer. The test uses mocked manager/backend components; no model was loaded and no GPU activity occurred.


### Dashboard runtime-settings lifecycle lock — local validation — 2026-12-06

- The Settings form disables runtime configuration edits when the API reports a tracked worker, retained sleeping workers, or cached model mappings, in addition to the existing active-worker/model/queue checks.
- This mirrors `VRAMDManager.update_config()` lifecycle guards and prevents the UI from advertising an edit as available when the backend must reject it.
- User validation on 2026-12-06: `tests/test_dashboard_feedback.py` **11 passed in 0.08s**; `node --check vramd/web/app.js` passed.
- This is source-contract and JavaScript syntax validation; it does not replace browser acceptance. No model was loaded and no GPU/inference activity was performed.

### WebUI feedback requirements — 2026-12-06

- The latest user feedback clarified the intended two-column top-bar structure (Application status/action and Active mode status/action), with Restart Application and conditional Unload controls beneath their respective columns.
- Thinking must remain visible for every model; unsupported models show a disabled control with an explanatory separator/message, while capable models enable it.
- VRAM policy must not impose an arbitrary, non-configurable application reserve. The user must be able to choose the desired headroom policy, including maximum technically feasible VRAM use; hardware, driver, allocator, model, and unavoidable runtime constraints remain real limits.
- Additional WebUI requirements are recorded in Priority 6 of ROADMAP.md: accurate Settings ranges and Apply feedback, distinct Register/Load flows with backend-derived lifecycle progress, persistent Monitoring request details across polling, composer layout/keyboard refinements, safe top-bar restart/unload, and a right-side queue pane reusing the existing scheduler/request APIs.
- These are requirements only. They are not implemented or browser-accepted by this entry. The next step is source-level investigation of configuration validation and the effective GPU placement budget before changing resource policy. No model load or GPU inference was performed.

### VRAM budget source audit — 2026-12-06

- The active default configuration sets `max_vram_mb = 1800`, `minimum_free_vram_mb = 512`, and `runtime_overhead_reserve_mb = 512` on the tested GTX 1050 profile.
- `ResourceBudgetCalculator` computes the GPU budget as `max(0, min(max_vram_mb, free_vram_mb - minimum_free_vram_mb) - runtime_overhead_reserve_mb)`. Therefore, when at least 2,312 MiB is free, the default cap is 1,288 MiB, not the available capacity of a nominal 4 GiB device. The shared runtime-overhead reserve is subtracted from both RAM and VRAM budgets.
- The model estimator then applies a further 1.15 multiplier to estimated weight/KV/recurrent/auxiliary memory. This is an estimate margin, not an actual runtime allocation measurement; the estimator separately warns that compute buffers, graph/workspace and other runtime allocations are not included.
- The manager always obtains the calculated budget before model selection/loading. The current budget calculation does not use `automatic_budget` to bypass or change these caps. The model selector's `auto` policy searches from maximum GPU layers downward; `max` requests full offload and fails if the estimate exceeds the effective budget.
- For the VRAM numeric controls specifically, the current HTML inputs have a lower bound of zero but no hard-coded upper bound; the Pydantic schema likewise validates these fields as non-negative integers. The restrictive behaviour is primarily caused by conservative default budget values and the budget formula, rather than a UI maximum-value validator.
- This is a source audit only. No configuration was changed, no model was loaded, and no GPU/inference operation was performed. Before changing policy, separately validate the intended meaning and independent configurability of the minimum-free reserve, VRAM cap, and runtime-overhead reserve, and retain genuine runtime admission safeguards.



### Model-load terminal progress indicator — implementation — 2026-12-06

- The load-status endpoint marks a successful operation as `status="completed"` and `stage="ready"`, with the message “The model worker is ready.”
- The dashboard was rendering every load-stage message with the shared `.chat-progress` class. Its CSS pseudo-element always animates a spinner, including after the backend had reported the terminal ready state. This was a presentation-state bug, not evidence that the worker was still loading.
- Updated the dashboard to render completed/ready as a static result and failed as a static error; only queued/preparing/starting/loading/waking states retain the processing spinner.
- Commits: `402cfe9` (UI fix), `43db9d4` (source regression test). Local test and browser verification are pending. No model was loaded and no inference/GPU operation was performed.


### Model action feedback scrolling — implementation — 2026-12-06

- Added a shared smooth-scroll helper for visible action feedback.
- Load, inspect, and estimate scroll to the model-details message panel; default/projector/unload/unregister outcomes scroll to the global status notice after the action completes.
- This is viewport navigation, not forced keyboard focus, and does not depend on the current Models layout. It remains applicable when actions move into submenus.
- Commits: `d28d6e4` (UI) and `6461234` (regression test). Local validation and browser acceptance are pending.


### Chat composer refinement — implementation — 2026-12-06

- Moved model selection from the top of the Chat panel into the bottom composer toolbar beside Thinking and Tools.
- Kept Thinking visible for every model. It is enabled only when the selected/default model advertises both reasoning-channel and per-request toggle support; otherwise it is disabled with a concise explanation. Per-model preference persistence is unchanged.
- Enter submits the form; Shift+Enter remains a newline. IME composition is respected so Enter used to confirm composed text does not submit prematurely.
- Expanded the prompt editor height range and retained a flexible input column with a fixed-width Send control. Composer controls wrap on narrow screens.
- Added source regression coverage. Local tests, JavaScript syntax, and browser acceptance are pending; no model load or inference is required.


### Global top-bar lifecycle controls

- Added separate Application and Active mode control columns, retaining API and queue status.
- Added a top-bar Unload action using the existing `POST /v1/models/unload` API. It confirms intent, preserves model registration, is hidden when no model is active, and is disabled while requests are queued/running or another model action is in progress.
- Restart Application is visibly disabled with an explanation. The current process architecture exposes no supervisor/restart contract; browser reload or manager-only restart would not be a truthful application restart and could disrupt active work.
- Focused tests and browser acceptance are pending. No model was loaded, no inference was run, and no GPU operation was performed.


## Queue workspace

**Completed and browser-accepted.** Local validation passed `node --check vramd/web/app.js` and the focused dashboard/API suite (**144 passed**).

- A top-bar Queue control opens a responsive right-side drawer with backdrop, explicit close control, Escape dismissal, and focus return to the opener.
- The drawer consumes the same polled request snapshots as Monitoring and the top-bar queue summary. It displays every queued/running request followed by up to 10 recent terminal requests.
- Cancel, Retry, and Continue use the same renderer and delegated handlers as Monitoring, backed by the existing request lookup, cancellation, and retry endpoints.
- No second queue, duplicate request state, or new backend endpoint was introduced.
- Automated regression coverage was added. No local test execution, browser acceptance, model load, or inference has yet been performed for this change.


### Conversation database foundation — implementation — 2026-12-06

- Added `vramd/db/database.py` and package exports for the SQLite conversation store.
- The initial versioned schema stores stable conversation IDs, titles, timestamps, ordered message records, structured JSON content, optional scheduler request IDs and optional client message idempotency keys.
- Added transactional conversation/message operations, foreign-key cascade deletion, WAL journaling, a 10-second busy timeout, full synchronous commits, and protection against opening a database created by a newer schema version.
- Structured messages reject image URLs and filesystem paths unless represented by managed attachment references. Actual binary attachment management remains a separate next step.
- Added `conversation_database_file` to `VRAMdConfig` and `config/default.toml`, defaulting to `~/.local/share/vramd/conversations.sqlite3`. Documented the path and the separation between database implementation and runtime data.
- Exposed the store through a lazy `VRAMdManager.conversation_database` property, so manager construction and unrelated tests do not create the database until it is used.
- Added `tests/test_conversation_database.py` covering schema creation/versioning, restart persistence, structured content, message ordering, idempotency, request correlation, pagination, rename/delete, validation, and lazy manager ownership.
- Local tests and compile checks have not yet been run. This foundation does not yet include binary attachment file management, conversation API endpoints, or WebUI integration. No model was loaded and no GPU/inference operation was performed.


### Local document Library foundation — implementation — 2026-12-07

- Added a separate lazy-managed Library store under the configurable
  `paths.library_directory`, defaulting to `~/.local/share/vramd/library`.
  It keeps document metadata in SQLite and file bytes in a private local
  directory outside the source checkout.
- The first supported formats are UTF-8 TXT/Markdown and PDF, with a 10 MiB
  per-file limit, extension/MIME agreement, PDF signature validation, generated
  storage IDs, SHA-256 integrity verification, and safe generated storage paths.
- Added authenticated API routes to upload, list, inspect metadata, retrieve
  verified original bytes, and delete Library files. Uploads accept data rather
  than arbitrary server filesystem paths.
- Replaced the Library placeholder with a browser workspace for upload, listing,
  text/Markdown preview, download and deletion.
- Documents remain opaque stored files: no extraction, indexing, embeddings,
  retrieval or automatic inference context is implemented. Those capabilities
  require a later explicit design.
- The browser Library list now pages through the API in batches of 50 rather than
  silently showing only the first 200 documents. The Load more control follows the
  API's total/has-more metadata; manual refresh, upload and deletion restart at page one.
- Added HTTP regression coverage for offset/limit pagination metadata and invalid bounds.
- Batch upload now validates the complete selection before sending any files, then
  attempts each valid file independently. One server/read failure no longer prevents
  later files from uploading; the selection is cleared after the attempt and failed
  filenames are reported so retrying cannot accidentally duplicate successful uploads.
- The user validated the batch-upload change with `tests/test_library.py` (**20 passed in 4.36s**), `compileall`, and `node --check vramd/web/app.js`. A subsequent request-sequence guard prevents stale overlapping refresh/page responses from overwriting newer Library state, blocks duplicate concurrent Load more requests, and keeps the pagination control disabled until all list requests settle; local validation of that follow-up is pending. No model load, inference or GPU operation is involved.


### Configuration inventory default handling — 2026-12-07

- The read-only configuration inventory now includes Pydantic factory-backed
  defaults (for example, the default supported model formats), not only literal
  schema defaults. Filesystem-path defaults are serialized as strings so the
  API response remains JSON-safe.
- API regression assertions cover factory-backed, path and nullable defaults.
  Automated local and browser validation remain pending.


### Advanced configuration inventory fallback — 2026-12-07

- The optional `/v1/config/schema` request no longer participates in the
  dashboard's critical status/resource/model/request refresh.
- If the schema endpoint fails or returns an invalid shape, the advanced
  configuration panel reports that it is unavailable while ordinary dashboard
  and Settings controls continue to render.
- Added a source regression test. Local validation remains pending.


### Persistent conversation submission race guard — 2026-12-07

- Persistent chat turn creation now atomically claims its durable user message
  before scheduler submission. Concurrent requests reusing the same client
  message ID cannot both proceed to inference; the losing request receives
  HTTP 409.
- The claim is replaced by the real scheduler request ID after submission.
  Startup reconciliation can identify a process interrupted before that link
  and persist an interrupted outcome.
- Added SQLite claim/link tests and a concurrent API regression test. An SSE
  disconnect before inference starts now also closes the pending claim with a
  persisted cancelled outcome. Local validation remains pending.


## Persistent configuration

**Implemented; local validation pending.** The configuration loader now supports
a private user-level JSON override file under `~/.config/bettervramd/`
(or `XDG_CONFIG_HOME`). Overrides apply after the base TOML file and before
`VRAMD_*` environment variables. Explicit alternate TOML files remain isolated
from the default user's overrides. `POST /v1/config/persist` validates and
atomically saves user-managed settings with owner-only permissions; it does not
modify `config/default.toml`. The existing `PATCH /v1/config` remains
session-only. Internal identity fields and the hidden API key-file path are
excluded. The advanced Settings panel now exposes a separate persistent-save action
for the current runtime-editable settings, distinct from session Apply.
Focused core/API/UI regression tests passed in the consolidated 687-test Python suite.


### Individual persistent configuration reset — 2026-12-07

- Added `reset_user_config_overrides`, which validates selected field names,
  removes only the requested overrides, preserves all unrelated settings, and
  removes the override file when its final entry is reset.
- The API exposes `POST /v1/config/persist/reset`; the operation does not edit
  the base TOML file or change the current process configuration. It reports
  that a restart is required when an override was actually removed.
- Advanced Settings now offers a **Reset override** action only for fields
  that currently have a saved override, including session-editable settings
  explicitly saved for future launches. The action explains the fallback to
  base TOML values after restart.
- Added core reset, API reset, and dashboard source regression tests.
- **Local validation and browser acceptance pending.** No model load or GPU
  inference is required.


### Permissioned plugin catalog foundation — implementation — 2026-12-07

- Added a persistent local descriptor catalog at
  `~/.config/bettervramd/plugins.json` (or `XDG_CONFIG_HOME`) with atomic
  writes and owner-only file permissions.
- Catalog entries declare an identifier, display name, description, and
  requested permissions. Entries default disabled; grants must be drawn from
  a fixed permission allowlist and remain a subset of the descriptor's request.
- Added authenticated API routes to list, add, update, and remove descriptors.
  Catalog reads explicitly return `execution_available: false`.
- Replaced the Tools/Plugins placeholder with catalog management UI for adding
  descriptors, enabling/disabling entries, reviewing permission requests,
  granting/revoking permissions, and removing entries. The composer Tools menu
  remains an honest non-executable state.
- This does not install/import code, connect to external services, expose
  credentials, or execute tools. Model-initiated tool calls and resource-aware
  orchestration remain unapproved and require a separate design.
- Added unit and API regression tests; they passed in the consolidated 687-test Python suite. No model loading, inference, or GPU operation is involved.



### CLI model unload-all behavior — 2026-12-07

- Added `model unload all` as an explicit CLI alias for the lifecycle
  controller's existing all-resource shutdown path. It stops retained workers
  and releases model mappings without unregistering models.
- Updated command help and added a JSON-mode regression test.
- The focused CLI/lifecycle regression coverage passed in the consolidated 687-test Python suite.


### Manager-level projector persistence integration — 2026-12-07

- Added an end-to-end manager/registry regression using temporary placeholder
  GGUF files. It registers a model, changes its projector through the public
  manager API, constructs a fresh manager against the same registry, and checks
  that the association is restored while the model remains unloaded.
- The test disables GPU monitoring and does not start manager components,
  workers, model loading, or inference. Execution is deferred to the
  consolidated validation session.


### Interactive shell history permissions — 2026-12-07

- The shell now creates a missing history file with mode 0600 and enforces
  private permissions on an existing history file before reading it. The
  containing state directory remains mode 0700.
- Added regression coverage for new and pre-existing history files.
- The regression coverage passed in the consolidated 687-test Python suite.


- Added a lifecycle-level regression confirming the all-resources path stops
  every retained worker, clears all RAM mappings, and leaves model registry
  entries intact. This complements the CLI argument/dispatch test.


### Plugin catalog storage hardening — implementation — 2026-12-07

- The catalog now rejects symlinked storage directories/files and non-regular files on read,
  and rechecks the opened file descriptor before parsing bounded content.
- On POSIX, catalog writes secure the containing directory to mode 0700,
  retain mode 0600 for the catalog file, and fsync the directory after atomic
  replacement for rename durability.
- Added regression coverage for symlinked file/directory rejection and directory permissions.
  Tests and compilation passed in the consolidated validation session. No plugin code is imported or executed, and no external service, model, or GPU is used.


### Interactive CLI configuration and per-load GPU policy — implementation — 2026-12-07

- Added `config list` to show current values, saved-override status, and
  whether each setting is session-editable or restart-required.
- Added `config set NAME VALUE` for validated session-only settings,
  `config set NAME VALUE --persist` for future-launch overrides,
  `config save NAME...` to persist current values, and
  `config reset NAME...` to remove saved overrides.
- Added `model load NAME --gpu auto|off|max|RATIO --context N --threads N`
  for per-worker placement, context and CPU thread settings. Numeric GPU ratios
  are parsed as numbers and validated by the placement selector.
- Context overrides are included in resource estimation and worker launch
  configuration. Retained workers preserve their original GPU policy,
  context and thread settings across inference/wake cycles, and reject
  incompatible context/thread overrides until unloaded.
- Added CLI and lifecycle regression tests; they passed in the consolidated 687-test Python suite, and compileall passed. No GPU or model operations were performed.



### Schema-driven advanced configuration editor — implementation — 2026-12-07

- Replaced the read-only advanced configuration inventory with schema-driven editors for every non-secret, non-internal configuration field.
- Controls are selected from the current JSON-safe value and inventory constraints: booleans use checkboxes, numeric values use number inputs with schema bounds, enum fields use selects, arrays use JSON textareas, and paths/strings use text inputs. gpu_offload accepts its documented keywords or a numeric ratio.
- Each field displays its current value, schema default, constraints/options, and session-editable versus restart-required scope.
- Each field can be independently validated and saved through the existing atomic user-override API; existing overrides can be reset individually. Session Apply remains a separate idle-lifecycle operation and does not silently persist.
- The API key-file path is exposed as ordinary path metadata with safe clear semantics; token contents are never returned or rendered. Internal identity fields remain read-only. No credentials are rendered.
- Added source regression coverage. Python regression coverage, compilation, and JavaScript syntax checks passed in the consolidated validation session. Browser acceptance remains pending; no model or GPU operations were performed.



### Model-switch confirmation accuracy — implementation — 2026-12-07

- Corrected the WebUI model-switch confirmation: the previous active GPU model is normally put to sleep and may remain in the retained worker pool; CPU-only placement, unsafe transitions, or pool/resource policy may instead require worker unload.
- The previous confirmation incorrectly promised a full unload on every switch, contradicting the implemented sleep/retention lifecycle.
- Success feedback now states that the previous model was transitioned out of active use according to lifecycle policy. A source regression test covers the wording against the lifecycle implementation.
- The Python regression passed in the consolidated 687-test suite. Browser acceptance remains pending; no model or GPU operations were performed.



### Persistent Settings inventory synchronization — implementation — 2026-12-07

- Successful per-field save, reset, and Save settings above operations now refresh the configuration inventory and update its in-memory cache, so saved override values and reset state remain visible across later polling refreshes.
- A failed inventory refresh is reported separately from the already-successful persistence operation; it no longer falsely tells the user that a saved override failed. Failed inventory reads remain retryable on subsequent refreshes.
- Added source regression assertions. The source regression passed in the consolidated 687-test Python suite; browser acceptance remains pending.



### API token-file path in Settings — implementation — 2026-12-07

- Exposed the configured API bearer-token file path in the advanced Settings inventory. The path is configuration metadata, not the credential; the token contents remain outside the API configuration response and are never rendered.
- The path can be saved as a validated persistent override or cleared with an empty value. This makes the authentication toggle configurable without requiring manual TOML edits for the path.
- Updated API/schema and persistence regression coverage. The regression coverage passed in the consolidated 687-test Python suite.


### CLI output determinism refinement

Set-valued fields are now serialized in sorted order by the shared CLI output layer, so JSON and human-readable output do not depend on hash iteration order. A focused regression test is committed; execution passed in the consolidated 687-test Python suite.


### Queue CLI help accuracy

Queue command help now documents that request listing spans all lifecycle states and that cancellation supports queued cancellation or cooperative cancellation of a running request. Parser regression coverage passed in the consolidated 687-test Python suite.


### Shared CLI GPU policy validation

Model loading and resource estimation now use the same GPU policy parser and validation rules. Regression coverage checks invalid ratios across both command groups and passed in the consolidated 687-test Python suite.


### CLI model-name resolution — implementation — 2026-12-07

Model loading accepts a unique case-insensitive prefix of a registered model name. Ambiguous prefixes are rejected with the matching registrations listed; unknown names show the available registrations and the `model list` guidance, while an empty registry explains how to register a model. Exact-name precedence and GGUF path loading are preserved. Focused regression tests are committed; execution passed in the consolidated 687-test Python suite.


### Interactive CLI model selection — implementation — 2026-12-07

Ambiguous model prefixes in an interactive terminal now show a numbered list of matching registered models. The user selects one or cancels before any load begins. JSON and non-interactive invocations remain prompt-free and report ambiguity normally. Focused source regression tests are committed; execution passed in the consolidated 687-test Python suite.


### WebUI lifecycle failure feedback — implementation — 2026-12-07

Model load, unload, and retained-worker recovery failures now render operation-specific detail panels containing normalized errors and actionable next steps. Registration-preservation and post-failure worker-state checks are made explicit. Successful unload/recovery clears stale failure details. Source regression coverage is committed; browser validation remains pending.


### CLI queue history readability — implementation — 2026-12-07

Human-readable `queue list` now shows only request ID, model, status, phase, priority, and creation time instead of expanding every scheduler field into a very wide, truncated table. `queue list --json` retains the full request metadata. Regression coverage is committed; execution passed in the consolidated 687-test Python suite.


## Consolidated local validation — 2026-12-07

Desktop Commander validated the current local vmm-sleep-wake checkout. The full Python suite passed 687 tests in 88.88s. Python compileall, git diff --check, JavaScript syntax checks for app.js, request-history.js, streaming.js, and markdown-renderer.js, and all 14 Node helper tests passed. CLI smoke checks passed for root/model/queue help, plain and JSON version output, and JSON config validation.

The validation pass corrected stale regression fixtures/assertions to match current names, typed event callbacks, JSON-mode usage, ASCII alignment, help rendering, and current WebUI helper call sites. It also exposed and fixed a real unload-all semantic gap: omitting a model name continues to unload only the active model, while model unload all now uses an explicit manager/lifecycle all-resources operation. Regression coverage verifies that every retained worker and RAM mapping is released while model registrations remain.

During the code-only test phase, no model was loaded and the GTX 1050 remained at approximately 17 MiB used / 0% utilization. The optional pypdf dependency is absent; PDF parser tests used a controlled test double. The subsequent live default-model lifecycle acceptance is documented below. Live PDF parsing and browser acceptance remain outstanding.


## Live hardware acceptance — 2026-12-07

Desktop Commander completed the first live lifecycle acceptance run on the GTX 1050 using the registered default model qwen2.5-coder-3b-instruct-q4_k_m.

- A one-shot model load invocation reported the worker ready, then correctly stopped it when that CLI manager exited. Sustained lifecycle acceptance was therefore performed in the persistent management shell.
- Persistent-shell loading succeeded with context size 2048 and 19 GPU layers. The worker remained tracked and awake; measured device memory was approximately 1256 MiB.
- The first inference returned the requested exact response OK.
- After inference, betterVRAMd initiated SLEEP 2.0. llama.cpp logs confirmed context release and CUDA VMM weight unmapping completed while the worker process remained alive. Device memory fell to approximately 78 MiB.
- A subsequent inference caused an explicit WAKE transition. Logs confirmed WAKE completed, model/context restoration and successful request completion. Automatic SLEEP completed again afterward.
- model unload all returned Resources Released: Yes. The final manager status showed no active model, no worker, no retained workers, and no cached models. Both model registrations and the selected default remained intact.
- After graceful shell exit, no llama-server process remained and GPU memory returned to the 33 MiB baseline (0% utilization).

The first inference response matched exactly. Two later deliberately constrained prompts produced repeated or truncated text despite successful request completion; treat this as model-output quality/token-budget behavior, not a lifecycle failure. Browser-based acceptance remains outstanding; live optional-pypdf parsing is now verified as recorded in the Non-GPU API and PDF acceptance section.


## Non-GPU API and PDF acceptance — 2026-12-07

Desktop Commander performed an additional non-GPU acceptance pass using an isolated temporary manager configuration (GPU monitoring/offload disabled, temporary database/storage paths, and an ephemeral loopback port). No model worker was started and no GPU workload was run.

- HTTP liveness, status, resources, resource budget, models, queue, paginated requests, configuration, dashboard HTML, and all dashboard JavaScript/CSS assets returned HTTP 200 with non-empty bodies.
- An invalid queue request returned HTTP 400 with the structured API error envelope.
- The served dashboard entry point and `app.js`, `style.css`, `markdown-renderer.js`, `request-history.js`, `chat-context.js`, `streaming.js`, and `composer-editor.bundle.js` assets were fetched successfully. This verifies HTTP serving and asset availability, not interactive browser behavior.
- A focused regression run covering PDF extraction, conversation database/attachments/API, API server, and dashboard feedback passed: **237 passed in 83.39s**.
- The optional `pypdf` 6.21.4 dependency was installed only under `/tmp/bettervramd-pypdf`; the project `.venv` and dependency files were not changed. A generated text PDF was parsed by the real library and returned the expected text. Real encrypted-PDF rejection and malformed-PDF rejection also passed.
- Browser-based interaction remains unverified: Desktop Commander exposes terminal/file operations but no browser-control interface in this session. A user-driven browser pass is still needed for navigation, composer behavior, persisted conversation restoration, attachment picker behavior, and responsive/keyboard accessibility.

The temporary API server was stopped after the checks. No persistent user data, configuration, model registry, or GPU state was changed by this acceptance pass.


## User browser acceptance — 2026-12-07

The user completed a manual browser pass against the isolated GPU-disabled dashboard instance. Navigation/workspace switching, registered-model listing, Library TXT/Markdown upload/preview/download/delete, and Chat image attachment selection/preview/removal all passed. The user reported the overall layout was usable at their normal browser size. No model was loaded, no inference was submitted, and no persistent Settings changes were made. The temporary server was stopped after the check.

Two product-design observations were recorded for follow-up:

- **Chat composer editing:** the composer is currently a native `<textarea>` with Enter-to-submit and Shift+Enter for a newline. `markdown-it` is used to render Markdown in messages; it is not an editing widget and does not provide automatic ordered/unordered list continuation. The user expects editor behavior such as continuing `1. item` as `2. ` on the next line. Treat this as a composer usability enhancement; evaluate a lightweight editor/keyboard enhancement before introducing a large dependency. Preserve plain-text prompt submission, keyboard accessibility, paste behavior, and existing Enter/Shift+Enter semantics deliberately.
- **Tools/Plugins user onboarding:** the current Tools/Plugins view manages declarative catalog descriptors and dormant permission grants only. It does not install or execute code, connect external services, or make tools available to models. The user has not yet defined how end users should discover, register, add, authenticate, or update integrations, nor which integration types should be supported. Keep execution disabled while the manifest, discovery/registration workflow, supported adapter types, credentials, permissions and trust boundaries are designed.


## Settings editor stability — 2026-12-07

The WebUI continues polling live operational data every five seconds. The advanced Settings editor is now rendered only on its initial successful load and explicit configuration save/reset refreshes, rather than being rebuilt on every background poll. This prevents unsaved advanced-setting edits from being discarded by routine monitoring refreshes. A source regression test has been added; it has not yet been run, and browser confirmation is pending.


## Chat reasoning budget and incomplete-turn recovery — 2026-12-08

The first source implementation slice for Priority 0 is implemented and has passed the full non-GPU regression suite (751 Python tests and 36 Node tests). Compile, syntax, CLI, configuration, and diff checks also pass. It has not yet been accepted against the exact local llama.cpp binary/model templates or through live model/GPU inference.

### Reasoning-budget plumbing

- Added inference configuration fields:
  - `reasoning_budget_tokens = 256`: maximum reasoning tokens before the model should transition to its final-answer phase.
  - `reasoning_answer_reserve_tokens = 128`: minimum portion of the request's generation allowance reserved for the final answer.
  - `reasoning_transition_reserve_tokens = 8`: margin for the forced end-marker/transition sequence.
- Both fields are in the Inference configuration group, runtime-editable, and persistable through the existing configuration mechanism.
- Added a pure budget calculation. For each chat request, the effective cap is `min(configured_reasoning_cap, max_tokens - answer_reserve - transition_reserve)`, clamped to zero. The calculation never increases `max_tokens`.
- The scheduler request retains the calculated budget, including through request retry snapshots.
- The manager forwards the budget only for chat requests with a supported reasoning channel and when Thinking is not explicitly disabled.
- The llama.cpp backend includes `reasoning_budget_tokens` in native and multimodal chat-completion payloads.
- The custom llama.cpp fork was inspected on branch `bettervramd-vmm`. Its chat parser derives the actual start/end tags from the active template and only installs the reasoning-budget sampler when end tags are available. This avoids hard-coded `<think>` assumptions, but does not yet provide betterVRAMd with a confirmed per-model “sampler active” capability signal.

### Incomplete-turn recovery

- API handling now recognizes a result with reasoning content but no final answer as incomplete rather than a successful completed answer.
- Persistent conversation content retains the partial reasoning and records `status: incomplete`.
- Streaming and non-streaming Chat responses expose an incomplete marker.
- The WebUI displays an explanatory status, keeps the conversation/composer available, and restores incomplete turns.
- The unanswered user message and incomplete assistant turn remain visible in the transcript but are excluded from the next model prompt, preventing a reasoning-only turn from being replayed as if it were a completed exchange.

### Regression coverage and non-GPU validation

- Reasoning-budget arithmetic, including small `max_tokens` values and zero reasoning budget.
- Manager assignment and answer-reserve behavior.
- llama.cpp native and multimodal request payload forwarding and invalid-value rejection.
- Custom llama.cpp chat-template capability detection for reasoning start/end markers, with positive and negative template fixtures.
- API streaming/non-streaming incomplete markers and persistent incomplete-turn storage.
- Full non-GPU validation: 751 Python tests and 36 Node tests passed; compileall, JavaScript syntax, CLI help, configuration validation, and diff checks passed.

### Remaining work before acceptance

1. Focused same-conversation follow-up, terminal-state context, retry, context trimming, and attachment regression tests are present and pass. Complete full-application browser acceptance of follow-up and reload/restore behavior.
2. Chat now displays the effective configured cap for the current Max tokens value and the answer reserve. The custom fork reports `supports_reasoning_budget` only when the active template yields both start and end markers, and betterVRAMd fails closed when that signal is absent. Verify the signal against the user's local server binary and model templates.
3. Verify that the exact local llama.cpp branch and compiled server binary contain the request-level budget parser/sampler implementation.
4. Verify the supported model templates expose reasoning end tags and that forced transition produces a final answer while staying within the original total `max_tokens`.
5. The new and related non-GPU regression tests pass. Perform full-application browser acceptance next. Reserve model/GPU acceptance for an explicitly authorized idle-GPU session.

Defaults of 256 reasoning tokens, 128 answer-reserve tokens, and an 8-token transition reserve are initial policy values, not model- or hardware-validated optima. See [CHAT_REASONING_BUDGET.md](CHAT_REASONING_BUDGET.md) for the implementation reference and acceptance plan.


## Chat composer editing library evaluation — 2026-12-08

- The attempted custom list-continuation helper was removed. It incorrectly intercepted Enter, which must submit the prompt.
- During evaluation, the native textarea contract was retained until the library integration was packaged: Enter submits; Shift+Enter inserts a newline; IME composition is respected.
- Evaluated OverType from its upstream source. Although it exposes smart-list and explicit list-continuation APIs, its runtime injects a `<style>` element and uses inline style attributes for layout and sizing. Both conflict with the current strict CSP. Do not relax the CSP; OverType is rejected for this application.
- Evaluated `@can3p/headless-mde` 0.0.5. Its MIT-licensed headless entry point operates on a plain textarea, does not import React, and has no runtime dependencies. It provides Markdown list continuation and Tab/Shift+Tab indentation.
- The agreed keyboard contract can be preserved with a small adapter: ordinary Enter is intercepted and submits; Shift+Enter is forwarded as a synthetic ordinary Enter for the library's existing list handler, with a plain-newline fallback when no list rule handles it. IME composition must be left untouched.
- The package is published as ESM source with extensionless relative imports, not a directly usable browser bundle. The user approved a small development-only bundling tool; the implementation below records the resulting pinned esbuild pipeline and committed local asset. No CDN, runtime npm installation, or CSP relaxation.
- This section records the library-selection decision; implementation and validation state is recorded below.

## Chat composer editing — first implementation slice — 2026-12-08

- Added `scripts/frontend/package.json` with exact development pins for `@can3p/headless-mde` 0.0.5 and esbuild 0.28.2. The package is isolated under `scripts/frontend/` so it does not change the Python package or alter Node's module interpretation for existing CommonJS tests.
- Added an esbuild entry point/build script and generated the 16 KB minified local browser bundle at `vramd/web/composer-editor.bundle.js`. The exact npm dependency tree is locked in `scripts/frontend/package-lock.json`.
- Added `vramd/web/composer-editor.mjs`, a small adapter around the library. It intercepts ordinary Enter for form submission, forwards Shift+Enter to the library's existing list handler, and dispatches the newline/input sequence required by the library's production browser path when the library does not prevent the synthetic event. The library remains responsible for list semantics and Tab/Shift+Tab indentation.
- IME composition and keyCode 229 are left untouched. Collapsed-caret Tab/Shift+Tab temporarily selects the current line so the library indents/outdents the whole Markdown item, then restores the caret. Existing text selections are left to the library. The adapter disables unrelated library extensions (link paste, em-dash conversion, ordered-list autocorrection, and custom backspace behavior) to keep the scope narrow.
- The existing app.js Enter-to-submit fallback now ignores the adapter's marked synthetic Enter event, preventing Shift+Enter list continuation from accidentally submitting the form once the bundle is wired.
- Added `tests/test_composer_editor.mjs` coverage for Enter submission, unordered and ordered Shift+Enter list continuation, plain-newline fallback, selected-range replacement, Tab/Shift+Tab indentation, IME handling, and disposal.
- Wired the bundle into `index.html` before `app.js`, added it to the API static-asset allowlist, and kept the strict `script-src 'self'; style-src 'self'` CSP unchanged. The app.js submit fallback ignores the adapter's marked synthetic Enter event.
- Validation performed with Desktop Commander: `npm install` completed; `npm run build:composer` generated the bundle; all 10 `tests/test_composer_editor.mjs` tests passed; `tests/test_api_server.py::test_static_web_assets_are_served_with_security_headers` passed; `python3 -m compileall -q vramd` and `git diff --check` passed. A first targeted API run exposed stale assertions that expected chat-context helper code inside app.js; those assertions were updated to check the extracted helper and its call site.
- Repeatable local browser fixture: from the repository root, run `python3 -m http.server 8765 --bind 127.0.0.1 --directory .`, then launch `/mnt/c/Program Files (x86)/Google/Chrome/Application/chrome.exe --headless --no-sandbox --disable-gpu --screenshot=/mnt/c/Users/HRamo/composer-browser-result.png http://127.0.0.1:8765/tests/browser/composer_editor.html`. The screenshot shows each check and the final pass count. Stop the static server after the check.
- Browser keyboard acceptance was then run in the installed Windows Chrome 158 headless binary via WSL. The reusable `tests/browser/composer_editor.html` harness loads the committed bundle under a strict same-origin CSP meta policy and reports 8/8 passing checks: Enter submission, unordered and ordered Shift+Enter list continuation, plain-newline fallback, Tab indentation, Shift+Tab outdent, IME composition, and selected-text replacement. The harness is a standalone browser fixture rather than a full application visual/accessibility review; full-page styling/accessibility and undo behavior remain for the broader UI acceptance pass. No model load, inference, or GPU operation was performed.

## Consolidated non-GPU validation attempt — 2026-12-08

A consolidated validation run was performed after the composer editor and first reasoning-budget/recovery implementation slices. Results:

- Full Python suite: **713 passed, 37 failed** in 97.42s. The initial collection blocker was a capitalization typo in the new VRAMdManager test import; corrected before the completed run.
- Focused reasoning-budget arithmetic, manager assignment, and incomplete-result tests: **24 passed**.
- Node regression suite: **36 passed**, including chat-context trimming, request-history restoration, streaming, Markdown rendering, and composer adapter coverage. A stale request-history expectation for a reasoning-only cancelled turn was corrected to assert the current incomplete-turn contract.
- Frontend npm ci and npm run build:composer: passed.
- Python compileall, JavaScript syntax checks, CLI help checks, configuration validation, and git diff --check: passed.
- No model was loaded, no inference was run, and no GPU/CUDA operation was performed.

The Python failures are not accepted as harmless. They cluster around test doubles and expectations that no longer match current interfaces/behavior (conversation API fakes missing active/default model lookup, lifecycle estimator mocks missing feasibility results, changed request metadata, and stale dashboard/source assertions), plus a static chat-context asset-serving assertion. These need individual reconciliation and focused reruns before the full suite can be called green. No live model/server compatibility or browser acceptance of the full Chat recovery workflow is claimed. The previously recorded 8/8 headless Chrome composer keyboard acceptance remains valid for its standalone fixture.


## Consolidated validation repair and rerun — 2026-12-08

The earlier 37-failure Python run has been reconciled and the complete non-GPU suite is now green.

- Full Python suite: **750 passed in 94.69s**.
- Node regression suite: **36 passed**.
- Python compileall: passed.
- JavaScript syntax checks for app.js, chat-context.js, request-history.js, and streaming.js: passed.
- CLI root/model help checks: passed.
- Configuration validation: passed.
- `git diff --check`: passed.
- The composer npm dependency install/build and 8/8 standalone Chrome 158 keyboard acceptance remain as recorded in the earlier composer section; they were not repeated during this rerun.
- No model was loaded, no inference was run, and no GPU/CUDA operation was performed.

Corrections made during reconciliation:

- Added `/assets/chat-context.js` to the unauthenticated static GET dispatch set. The file was already in the static asset map, but the dispatch gate returned 404 before it could be served.
- Updated the conversation API test manager double to implement the current `get_inference_model()` contract.
- Completed lifecycle estimator test doubles with explicit feasibility values, including an infeasible result for the retained-worker memory-pressure rejection case.
- Updated retry expectations for the current `reasoning_budget_tokens` request option.
- Updated the reasoning recovery source assertion to inspect `chat-context.js`, where incomplete exchange filtering is implemented, rather than expecting that logic in `app.js`.

The earlier 713-pass/37-failure entry is retained as validation history; it is superseded by this successful rerun. Live llama.cpp/model-template behavior and GPU-backed inference compatibility remain unverified and are not implied by these mock/unit tests.


## Local llama.cpp reasoning-budget integration — 2026-12-08

- The local `~/llama.cpp` checkout was two commits behind `fork/bettervramd-vmm`. The remote already contained the template-level `supports_reasoning_budget` capability implementation and its regression assertions; the local checkout had not yet received them.
- Fast-forwarded the local checkout to `ec3cab9ef7902a0f9dea320bcfec418ba2d317a7` (`fork/bettervramd-vmm`).
- Rebuilt `build-cuda/bin/llama-server` and `test-chat-template` from that commit. The binary reports build 394 / commit `ec3cab9ef`.
- `ctest --test-dir build-cuda -R '^test-chat-template$' --output-on-failure`: **1/1 passed**. The capability regression covers templates with a reasoning channel and both markers, fixed-thinking templates, and plain templates without reasoning support.
- No model was loaded and no GPU/CUDA runtime validation was performed. The next acceptance step is to query the actual loaded model's `/props` capability and verify a natural and budget-forced transition to a final answer.


## Chat transcript copy controls — 2026-12-08

- Removed visible YOU / ASSISTANT labels from transcript bubbles. Each message is now an accessible role="group" with a role-specific accessible name, while existing user/assistant styling and alignment distinguish the speakers visually.
- Added a compact icon-only copy control to each message. Assistant copy text tracks streamed response text and remains disabled until there is content. User message copying preserves typed text and identifies attached Library documents and images without attempting to copy binary attachment data.
- Added a small local message-actions.js helper with Clipboard API support and a document.execCommand("copy") fallback, accessible button naming, disabled-state refresh, and copy error handling. It is served as a same-origin static asset under the existing CSP.
- Added tests/test_message_actions.js coverage for message text extraction, icon/accessibility labels, empty-state disabling, clipboard success/failure, and fallback copying. Added tests/browser/message_actions.html and message_actions.js for real-browser interaction acceptance.
- Validation after this slice: **751 Python tests passed**; all **36 Node regression tests** passed, plus the new message-actions helper test. The static web asset/security-header test and message-actions asset route test pass. Python compileall, JavaScript syntax checks, CLI help, configuration validation, and composer bundle rebuild pass. The Chrome headless invocation in this session returned no DOM output, so browser acceptance is not claimed. No model or GPU was used.


## Chat completion statistics — 2026-12-08

- Completed assistant messages now show end-to-end elapsed time from the user's Send action through the completed API response. This includes request admission/preflight and inference, and is labelled as total elapsed time rather than backend-only generation time.
- Exact completion-token usage and predicted_per_second timing are carried from the custom llama.cpp server. Streaming native chat requests now send stream_options.include_usage=true; the backend reads the final usage/timings chunk. Non-streaming native chat and multimodal requests parse the same metadata, and the legacy completion path retains its server-reported rate.
- InferenceResult now has an optional validated generation_tokens_per_second field. The API exposes it in timings.predicted_per_second for both JSON and SSE completions.
- If token usage or generation rate is absent, the UI explicitly shows “Tokens unavailable” or “Speed unavailable”; it does not estimate tokens from characters or divide by end-to-end time.
- Tests cover streamed usage/timings parsing, non-streaming and multimodal metadata, legacy completion timing, API JSON/SSE propagation, SSE final-payload retention, and invalid rate rejection.
- Validation after this slice: **756 Python tests passed**; all **36 Node regression tests** passed, plus the standalone message-actions helper test. Compileall, JavaScript syntax, CLI/config smoke checks, and composer bundle rebuild pass. No model or GPU was used. Full application browser acceptance remains outstanding.


## Standalone API orderly shutdown

- The WebUI top bar exposes **Close Application**, confirms the action, and calls `POST /v1/app/shutdown`.
- The standalone API entrypoint waits for the shutdown signal. Its `finally` path stops the API and then calls `manager.stop()` even if API teardown raises, ensuring manager-owned workers, mappings, and monitors receive cleanup.
- API teardown closes request admission, stops accepting new connections, drains active handlers (including the shutdown request's response), then stops and joins the queue consumer. A still-running consumer remains owned and prevents an overlapping replacement on restart.
- The shutdown endpoint rejects request options. Focused API tests cover the signal, invalid options, admission closure, stalled-request timeout, and stop/restart synchronization; dashboard source regression coverage checks the button and API action.
- Source review confirms the intended ordering. Full browser acceptance and an end-to-end standalone-service shutdown run remain pending. No tests were run as part of this source review.


## Conversation Edit/Regenerate branching

The user approved non-destructive branching on 2026-12-08. The original conversation remains unchanged; Edit and Regenerate create a separate branch.

Implemented at source level:
- SQLite schema version 4 stores nullable parent/source-message ancestry, a fork-operation idempotency table, and validated per-user-message generation options. Legacy messages without saved options remain supported.
- Both streamed browser chat and non-streamed/API queue turns persist the effective model, max tokens, temperature, top-p, and explicitly supplied Thinking state.
- ConversationDatabase.create_conversation_branch creates the branch and copies its eligible message prefix in one SQLite transaction. New messages receive new IDs and do not inherit scheduler request IDs. Repeated operation IDs return the existing branch and cannot be reused for a different source/action.
- Branch prefix filtering excludes incomplete/unanswered exchanges and retains useful partial text from failed/cancelled/interrupted outcomes.
- Managed images are integrity-checked and staged as independent files; the branch transaction registers new conversation-scoped attachment metadata and rewrites references. Staged files are cleaned if the transaction fails or returns an idempotent duplicate. Validated Library snapshots, including materialized snapshots for legacy messages, are copied without changing the source. Idempotent retries are resolved before touching source files.
- POST /v1/conversations/{id}/branches supports Edit and Regenerate. Regeneration requires a persisted terminal assistant outcome and rejects in-progress or unknown states. The selected prompt is copied with a branch-scoped client message ID; the browser reuses that message through the existing streaming endpoint, preserving cloned image IDs and Library snapshots without duplicate messages. Optional prefix-only mode remains available for other clients.
- The browser exposes Edit on saved user messages and Regenerate on saved assistant responses. Edit restores the original prompt and attachments in the composer; the API merges only replacement text into trusted stored content, clones managed images and retains immutable Library snapshots. Regenerate confirms, branches, restores the selected turn's generation settings and resubmits it. Both reuse the persisted branch prompt through the existing streaming endpoint. If an unsubmitted branch is reopened, its prompt is restored for retry. Conversation history and notices identify the parent relationship.
- Legacy turns without saved generation settings explicitly use current defaults. The original conversation and later messages are never modified.

Regression tests have been authored for schema-v2 migration, database branching, source immutability, prefix filtering, idempotency, API actions, managed-image cloning and failure cleanup, legacy Library snapshot materialization, saved generation settings, and prompt text replacement with trusted attachment preservation. They have not been executed. Remaining acceptance: Python/Node suites, browser interactions and forced cleanup failure checks. No live model or GPU is required for these checks.

## CLI chat local document attachments

- Interactive CLI chat accepts `/file PATH` for TXT, Markdown and text-based PDF files, alongside the existing `/image PATH` command.
- Attached documents are bounded, extracted to text, included with the next user message, and retained in the in-memory conversation history. `/clear` resets both pending attachments and conversation context.
- Limits match the WebUI chat attachment policy: four documents and 128 KiB combined extracted text across the conversation, with a 10 MiB source-file cap and the existing 100-page PDF limit. Scanned/image-only PDFs remain unsupported without OCR.
- Focused CLI regression tests have been added. Tests, syntax checks and terminal acceptance have not been run; validation remains queued for the collective session.

## CLI shell history and model selection hardening

- Interactive shell history now opens history files with `O_NOFOLLOW` where supported, verifies the opened descriptor is a regular file, and enforces mode `0600`. An existing symlink is rejected without changing its target.
- History saves use a private temporary file in the protected state directory and atomic replacement, so a symlink swapped in after startup is replaced rather than followed.
- Model load's unique case-insensitive prefix resolver now returns the canonical registered model name in interactive, non-TTY, and JSON modes, including for case-insensitive exact-name input. Ambiguous prefixes retain the interactive numbered selection and remain prompt-free in JSON/non-TTY use.
- Regression tests cover existing and swapped history symlinks and canonical-name resolution. No tests or builds were run; collective CLI validation remains pending.

## CLI default-model chat acceptance coverage

- Added a focused chat regression ensuring an omitted `-m` remains omitted when calling the manager, allowing the manager to select the active model first and the persisted default second.
- Added chat-help coverage for the local `/file PATH` and `/image PATH` attachment commands and the documented implicit model-selection order.
- This is source-level/mock coverage only. No tests, builds, or live model inference were run; collective validation remains pending.


## CLI cancellation status during shutdown

- Preserved exit status 130 when Ctrl-C interrupts a command or the interactive shell, even if application shutdown subsequently raises an error. The shutdown error is still reported to stderr.
- Applied the same rule to normal one-shot CLI execution and the interactive management shell.
- Added regression coverage for both shutdown paths. Tests and builds were not run; collective validation remains pending.


## Redirected CLI output control-character assertion

- Corrected the redirected-table regression test to reject actual carriage-return and ANSI escape characters rather than literal backslash sequences.
- No runtime behaviour changed. The test remains unrun for collective validation.


## CLI inference argument validation

The `run --predict` and `chat --predict` options now require a strictly positive integer, and `queue cancel` requires a positive request identifier. Invalid zero/negative limits fail during argument parsing rather than reaching inference execution. Model-load and resource-estimate overrides also validate the 512-token minimum context size and positive parallel-slot/thread counts before manager startup. Focused parser regression cases cover inference limits, queue IDs, invalid worker overrides, and accepted minimum boundaries; these additions have not been run and remain queued for collective validation.


## Configuration recovery commands

`config set NAME VALUE --persist` and `config reset NAME...` now run without constructing the application manager. This allows persistent overrides to be repaired or removed even when the current saved configuration prevents normal manager startup. Session-only `config set` continues to use the manager and its runtime validation/worker-safety checks. Focused regression cases assert the persistent paths do not call `run_with_manager`; tests have not been run and remain queued for collective validation.


## Cache clear feedback

`cache clear` now reports an explicit `cleared: true` result together with the post-clear cache status, rather than passing the manager's `None` return value to the output renderer. Help clarifies that the command clears all cached model mappings from RAM. Plain/JSON regression cases are authored but not run; collective validation remains pending.

## 2026-12-08 collective validation repair

The user's full Python suite reported **826 passed, 15 failed**. The failures were traced to a mixture of outdated test expectations/fixtures and one real validation gap: persisted conversation temperature accepted values above the supported maximum. Temperature is now constrained to the finite range 0–2. The CLI entry point now converts argparse help/error exits into integer return codes for in-process callers while preserving the same command-line status. Tests were aligned with the current schema version, non-TTY chat behavior, model-selection interface, WebUI conversation/progress wiring, lifecycle defaults, and shell diagnostics. These changes have not been tested locally; a fresh full-suite run is still required.

## 2026-12-08 — Final two validation fixture corrections

- The next user-run full suite reported 843 passed and 2 failed.
- Updated the config-list test manager to provide the current value for `worker_max_parallel_requests`, which the human-readable renderer correctly displays when present.
- Updated the lifecycle controller fixture so its cache mock returns an empty cached-model inventory by default. This matches the real cache interface used by unload cleanup.
- These are fixture corrections only; production behavior was not changed in this pass.
- No tests, builds, model loads, or GPU operations were run. Awaiting the user's next collective validation run.


## 2026-12-08 — CLI regression suite clean

The user's collective full Python regression run passed: **845 passed in 114.88s**. This includes the latest Priority 3 CLI changes and the final two focused corrections. Python regression coverage is green; this does not replace the remaining real-terminal acceptance for TTY interaction, shell completion/history, command help/error guidance, and piping/redirection. No local tests, builds, model loads, inference, or GPU operations were run by the assistant.


## 2026-12-08 — CLI help audit checkpoint

The user's latest collective full Python regression run passed: **849 passed in 112.46s**. Subsequent help-only changes clarify config persistence/value arguments, cache-clear scope, and run/chat model/token arguments. Focused regression tests for this new slice are committed but await the next collective run. Real-terminal acceptance remains outstanding.


## 2026-12-08 — Shell path completion edge cases

Model-path completion now preserves tilde-prefixed home paths and recognizes positional GGUF paths after model-load options. Focused tests cover these cases and registration's optional projector argument; validation awaits the next collective test run.


## CLI progress visibility and usage clarification

Interactive model-load progress now stands out with a bold bright-cyan marker while retaining the single-line updating behavior. Redirected output stays plain; `--no-color`, `NO_COLOR`, and `TERM=dumb` disable styling. Root usage keeps argparse's correct `vramd [-h] <command> ...` ordering, while subcommand help is invoked after the command. Regression tests were added but have not yet been run.


## Interactive shell help correction

Shell-level `help` now displays prompt syntax (`vramd> <command> ...`). The shell accepts an optional `vramd` prefix and command-first help shorthand (`-h status` becomes `status --help`). Standalone executable usage remains conventional. Focused tests are authored and awaiting collective validation.



## 2026-12-08 — Monitoring request diagnostics

Request detail panels now show the effective scheduler Thinking budget, backend finish reason, prompt/generated-token usage when those fields are supplied, and explicitly label reasoning-only results as incomplete when no final answer exists. Optional fields are omitted when unavailable rather than displayed as zero. Focused source regression coverage has been added; the 859-test full-suite result predates this slice, and browser acceptance remains pending.


## Monitoring token-usage display correction

Request detail usage now formats prompt and generated-token counts independently. If one count is missing, it is shown as unavailable rather than being coerced to zero by the numeric display helper. Focused source regression coverage has been added; validation remains pending.


## Monitoring background-poll announcement refinement

The Monitoring refresh status now announces an in-progress/successful refresh only for an explicit manual refresh. Routine five-second polling updates the visible status only when an error occurs or recovers, and repeated identical errors do not retrigger the live region. This prevents screen-reader announcements from repeating on every successful poll while preserving failure/recovery feedback. Focused source regression coverage has been added; validation remains pending.


## 2026-12-08 — Recover completed chat turns with no answer text

- Completed chat results with an empty or whitespace-only final text are now classified as incomplete even when the model emitted no separate Thinking/reasoning text. This closes a gap where an empty assistant response could be stored as an ordinary completed turn.
- The same classification is applied to synchronous and queued persistence paths. Non-streaming and streaming API completion metadata identify the missing final answer; the Chat notice now distinguishes an empty response from one that ended after Thinking.
- Request-history restoration marks the unanswered user/assistant pair incomplete, and persistent `/turns` context reconstruction excludes it while preserving earlier completed exchanges.
- Added Python API coverage for persistence, response metadata, and same-conversation follow-up, plus Node restoration coverage. Tests and browser checks have not been run; this slice is queued for collective validation.


## 2026-12-08 — Distinguish prompt context overflow from generation limits

- The llama.cpp backend already fails before generation when the system prompt plus latest user message cannot fit after older-turn trimming. The API previously flattened this into a generic inference failure.
- Added a narrow classifier for that explicit backend error. Streaming and non-streaming Chat now return the distinct `context_overflow` code with actionable guidance, and persistent turn outcomes retain the same explanation. Generation that actually starts and ends without a final answer remains an incomplete turn instead.
- Added API coverage for both response modes and persisted failure details, plus shared Chat error-guidance coverage. Tests and live model acceptance have not been run; collective validation remains pending.


## 2026-12-08 — Show empty-answer outcomes in request diagnostics

- Monitoring request details now identify completed chat results with no final answer text as incomplete even when the model emitted no Thinking/reasoning text. The existing reasoning-only wording remains for results that contain Thinking but no answer.
- Added source regression coverage for both diagnostic messages. No tests or browser checks were run; this change is queued for collective validation.

## Conversation history refresh ordering

Conversation-history list refreshes now use a monotonically increasing request sequence. Only the newest response may replace the visible conversation list or report a refresh error, preventing slower overlapping requests from restoring stale history after a newer refresh has completed. A focused source regression test is authored; browser acceptance and the next collective test run remain pending.

## Conversation refresh race protection

Conversation-history list refreshes now reject stale overlapping responses and errors. The post-completion Edit/Regenerate metadata fetch also checks that the active conversation, chat-load sequence, and in-memory history snapshot still match before attaching persisted message IDs or adding actions to the transcript. Focused source regression coverage is authored; browser acceptance and the next collective test run remain pending.

## 2026-12-08 focused dashboard validation

The user-run `tests/test_dashboard_feedback.py` suite passed **43 tests in 0.60s** after correcting the two stale assertions for incomplete-chat classification and unavailable token usage. Two subsequent conversation-refresh race guards and their regression tests have since been added and are not included in that 43-test result; validate them in the next collective run.


## SSE parser line-ending compatibility

The browser stream consumer now handles all EventSource line-ending forms (LF, CRLF and CR), including CRLF split across arbitrary network chunks and the response-text fallback. Focused Node regression tests cover CR-only framing in both paths. Source implementation and tests are committed; validation remains pending.


## SSE completion and framing

The SSE consumer now cancels the response reader immediately after `[DONE]`, so completion does not depend on the server closing the connection. Regression tests cover prompt reader cancellation, actual CR-only separators, CRLF split across chunks, and the response-text fallback. The fixtures were reviewed and corrected to use real CR characters. Validation remains pending.


## Conversation reset and deletion race guards

New Chat now validates all blocking conditions before invalidating an in-progress conversation restore. This preserves the restore if a chat response or attachment read causes the reset to be rejected. Deleting the active conversation is likewise blocked while chat submission, conversation restoration, or attachment reading is active. Source regression tests cover both orderings and await the next collective run. No browser acceptance was performed.
The active-conversation deletion guard also covers an open saved-prompt edit, so the subsequent reset cannot be rejected after the conversation has already been deleted.


## Consolidated acceptance campaign — 2026-12-09

The temporary session runbook has been retired. This section retains the durable outcomes; detailed command transcripts and intermediate checkpoints are intentionally not maintained as a separate permanent checklist.

### Automated and CLI validation

- Full Python regression: **889 passed in 111.80s**.
- Node regression: **43 passed, 0 failed, 0 skipped**.
- Python `compileall -q vramd`: passed.
- Root CLI help and all ten command-group help entry points: passed.
- `config validate`: passed.
- Read-only model/resource/queue/cache JSON commands: passed; no model was loaded by these checks.
- Focused measured-admission/estimator tests: **19 passed**.
- Focused SLEEP/WAKE lifecycle module: **42 passed**.
- Deterministic MTMD recovery/lifecycle groups: **121 passed**.
- Interactive CLI/TTY acceptance: **PASS** for command dispatch, help, Tab completion, Up-arrow history, history file/directory permissions, command-specific help, Ctrl-C recovery, and piped/non-TTY output. A separate model load/unload workflow is covered by the live runtime acceptance below.

### P4 live runtime and hardware acceptance

- Automatic Qwen3.5 4B + matching BF16 mmproj placement selected **22/33 GPU layers** and reached worker-ready state.
- The retained worker completed text requests, manager-controlled SLEEP/WAKE, MTMD reconstruction, and a multimodal image request after WAKE. The same worker remained alive across transitions.
- llama.cpp device-wide phase telemetry reported **3635.92 MiB used / 459.95 MiB free** after initial MTMD initialization, **3633.92 MiB / 461.95 MiB free** after WAKE reconstruction, and **3683.92 MiB / 411.95 MiB free** during image inference. This crossed the configured 512 MiB runtime reserve by up to **100.05 MiB**.
- The one-second external sampler reported only 3082 MiB maximum use / 926 MiB minimum free. The discrepancy between telemetry sources remains unresolved; Session 7's earlier 3771.92 MiB / 323.95 MiB-free peak is also unexplained.
- Both exact-text smoke requests returned `.` rather than `OK`, despite backend/scheduler completion. Image inference returned a description and completed after WAKE.
- Explicit unload released resources; final device use returned to **17 MiB**, with no remaining betterVRAMd/llama-server/sampler processes.
- **Outcome:** lifecycle and multimodal SLEEP/WAKE passed; text-response correctness failed; conservative measured admission remains **NOT ACCEPTED / BLOCKED**.

### P5 CUDA allocator separation

- The tested llama.cpp build used Release, CUDA architecture 61, `GGML_CUDA_NO_POOL_VMM=ON`, and `GGML_CUDA_NO_VMM=OFF`.
- The exact CUDA compile command contained `-DGGML_CUDA_NO_POOL_VMM`. Source-path inspection confirmed that the VMM temporary-pool branch is excluded and `new_pool_for_device()` selects `ggml_cuda_pool_leg` for ordinary temporary allocations.
- The same linked `llama-server` performed representative text and multimodal inference while model-weight VMM SLEEP/WAKE remained operational.
- `test-model-vmm-transaction`, `test-cuda-vmm`, and `test-cuda-vmm-fault` passed **3/3**.
- **Outcome: PASS at compiled source-path and representative runtime level.** No per-allocation runtime trace was available; this is not a dynamic log of every temporary allocation.

### Historical pre-redesign browser findings and Library acceptance

- **Historical pre-redesign result (2026-12-09):** the earlier UI did not reliably create distinct conversations through New Chat/History, and unsent prompt text plus a selected image attachment were lost on refresh. These findings were carried into the redesign and are no longer listed as current redesign defects. The user reports completing the redesigned UI's visual/interaction review and necessary tests in the dedicated 2026-12-09 session; see the current status summary above.
- The exact manual browser test matrix and individual outcomes were not supplied during this documentation reconciliation. Do not invent detailed test counts or attribute the earlier automated baseline to the final redesign.
- Library/PDF browser acceptance remains **DEFERRED** by user choice. Existing automated and real parser evidence does not substitute for the deferred browser workflow.

### Preserved environment

The user's local `config/default.toml` changes were preserved throughout: `max_vram_mb = 4000`, `automatic_budget = false`, `minimum_free_vram_mb = 0`, and `api.enabled = true`. The P4 live run ended with normal unload and process cleanup. No production source changes were made during these acceptance sessions.


## Monitoring and live lifecycle acceptance — 2026-12-11

The user completed a real-runtime browser check of the operational telemetry and model lifecycle:

- Initial hardware telemetry eventually updated after a delay; RAM and VRAM readings became live.
- Loading the real model updated telemetry as expected.
- SLEEP moved the reported allocation from VRAM to RAM; WAKE moved it back from RAM to VRAM.
- Explicit unload was exercised. The host froze during teardown, which the user identifies as a longstanding Windows/driver/Optimus issue on this machine. By explicit user decision this is accepted as an environment limitation, not a betterVRAMd application defect, and is not an open app issue.
- CPU utilization showing unavailable is expected: the current API does not expose CPU utilization.

The user also reported the focused WebUI JavaScript suite passed **37 tests, 0 failures**, including the Monitoring worker summary's shared awake-model source, refresh on Monitoring entry, and refresh behavior independent of request-history pagination. The Workers summary now uses the same no-awake-model state as the global top bar.

**Priority 2 result: COMPLETE (2026-12-11).** The user browser-accepted the runtime summary and per-worker lifecycle diagnostics across startup, awake, sleeping, multiple retained workers, and fully unloaded states. Real RAM/VRAM telemetry updated after startup, model load, SLEEP (VRAM to RAM), WAKE (RAM to VRAM), and unload. Manual refresh and card timestamps were accepted. When the local API was stopped, last-known readings remained visible and refresh did not falsely succeed; after API restart, a browser reload restored the connection. The user explicitly accepted this local-app behavior because the browser tab is not expected to remain in use after intentional application shutdown. The lightweight startup `/health` check now turns the API indicator green promptly, independently of the slower full monitoring refresh. The user also confirmed the missing `/assets/model-selection.js` dispatch route is fixed and both related Chrome console errors are gone. Request details remained readable and persisted across refreshed entries, including completed mock requests and actionable failed preflight diagnostics. Focused validation: dashboard feedback **60/60**, Monitoring/chat interaction suite **37/37**, and new source regressions for health-first connection status and asset serving. The unload host freeze remains explicitly excluded as a host/driver environment limitation, not an application defect. No further Monitoring work is scheduled without a reproducible regression.
