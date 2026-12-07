

This is the active implementation and acceptance plan. Current implementation facts and evidence belong in DEVELOPMENT_STATUS.md; dated milestones belong in DEVELOPMENT_LOG.md; speculative ideas belong in FUTURE_IDEAS.md.

Deprecated legacy project files are excluded from roadmap reviews and summary events. Do not use archived `docs/legacy/` material as an implementation specification.

## Current architecture boundary

- Model registration and persistent registry are separate from loading model weights.
- betterVRAMd manages per-model workers, with one model awake at a time and a configurable pool of retained sleeping workers.
- The manager owns scheduling and lifecycle policy. SLEEP 2.0 / WAKE is coordinated through the custom llama.cpp worker.
- Managed workers communicate over private inherited-descriptor AF_UNIX IPC. Cancellation uses an independent request-ID control channel.
- The current worker-pool design is implemented. Simultaneous inference with multiple models awake is not part of the current single-awake-model contract and should not be treated as a missing prerequisite for completing the present scope.
- betterVRAMd's initial VRAM estimate is conservative. The supplementary `llama-fit-params` MMProj estimate adds useful placement information but is not runtime memory accounting.

## Completed implementation and validation

The following work is implemented and has recorded validation:

1. Persistent model registry, default-model selection, per-model worker management, retained sleeping workers, and LRU eviction restricted to confirmed sleeping workers.
2. Manager-controlled SLEEP 2.0 / WAKE, full-unload recovery for unsafe transitions, private worker IPC, and independent cancellation control.
3. Text SSE streaming, request-scoped disconnect cancellation, bounded JPEG/PNG/WebP API image input, and browser/CLI image attachment paths. Image-bearing chat remains non-streaming.
4. Conservative model/resource estimation and supplementary `llama-fit-params` MMProj per-device estimates. The Qwen3.5 + BF16 mmproj estimate-only runs completed at 8 and zero GPU layers; all 13 estimator tests passed.
5. Capability-aware Thinking implementation: llama.cpp reports explicit reasoning-channel and real prompt-switch capabilities; betterVRAMd persists capabilities per model, validates and propagates the per-request mode, and preserves reasoning separately from the final answer.
6. Automated Thinking validation: full Python suite **410 passed** at the recorded validation baseline; Node request-history/SSE suites **11 passed**; Python compileall and dashboard JavaScript syntax checks passed; custom CUDA llama-server built; `test-chat-template` passed switchable, fixed-reasoning and non-reasoning cases.
7. Headless Chrome Thinking acceptance against a mock API: capability gating, default-off behavior, per-model preference isolation and reload persistence, request propagation, and separate reasoning/final rendering verified. No model was loaded.
8. Headless Chrome dashboard acceptance against a stateful mock API: projector association set/clear/cancel, cached-mapping and worker-state guards, load/unload control transitions, and request-history pagination across 50 + 5 records verified. Pagination ordering is deterministic by descending `created_at`, then descending `request_id`.
9. Live acceptance on the Qwen3.5-4B model and matching BF16 mmproj: managed text inference, SSE/browser incremental rendering, queued/active/request-scoped cancellation, Thinking separation and history restoration, fresh-load and post-WAKE image inference, repeated multimodal SLEEP/WAKE, and explicit unload were exercised. The latest full Python suite passed **419 tests**; Node request-history/SSE suites passed **11 tests**.

These checks include source, mock, build, estimate, live text, live Thinking, live queue/cancellation, live browser rendering, and controlled multimodal hardware evidence. Priority 2 remains partially accepted only for insufficient-VRAM projector recovery/quarantine and separate MTMD memory accounting.

## Priority 1 — Live inference acceptance: streaming, cancellation, and Thinking

<badge color="success">Accepted for the live switchable Qwen3.5 template</badge>

The real worker/model path has been exercised on Qwen3.5-4B-Uncensored-HauhauCS-Aggressive Q4_K_M with its matching BF16 mmproj. Live switchable Thinking, streaming, cancellation, history restoration, and browser incremental rendering passed. The fixed-reasoning template remains covered by the llama.cpp chat-template component test, not a separate live-model run.

1. **Passed:** managed text inference returned the expected answer.
2. **Passed:** live SSE completed and headless Chrome observed four incremental answer updates.
3. **Passed:** a queued request was accepted while another request was running; queued cancellation left the active request untouched. Active generation cancellation stopped only its request and retained the worker.
4. **Passed:** closing an SSE client cancelled only the stream-owned request after the active worker operation completed.
5. **Passed:** the Qwen3.5 switchable template produced separate reasoning/final channels with Thinking on; Thinking off produced the ordinary answer path. The browser rendered both separately.
6. **Passed:** streaming and non-streaming responses separated reasoning from the final answer; reloading the dashboard and using Continue restored the conversation, reasoning, answer, and model. Streaming cancellation during Thinking preserved partial reasoning.
7. **Passed:** reasoning-capable non-streaming chat collects internal worker deltas without changing the caller's non-streaming response contract, so cancellation retains partial reasoning/answer text. User executed `test_cancelled_mid_thinking_retains_reasoning_without_final_answer`: **1 passed, 52 deselected in 0.33s** on 2026-12-06. This is manager/backend mock coverage, not live-model cancellation evidence.
8. **Passed at the recorded baseline:** Python full suite **419 passed**, Node request-history/SSE suites **11 passed**, compileall and JavaScript syntax checks passed.

Do not expose hidden/internal reasoning; display only the explicit model-emitted reasoning channel.

## Priority 2 — Multimodal inference and SLEEP/WAKE acceptance

<badge color="warning">Partially accepted; projector quarantine and MTMD accounting pending</badge>

The earlier post-WAKE image failure has now been superseded by successful live acceptance on the same Qwen3.5-4B Q4_K_M + BF16 mmproj pair. Image inference succeeded both after a fresh model load and on repeated requests after SLEEP 2.0 / WAKE. The worker/server log records MTMD reload from the configured mmproj path.

**Completed:**

1. Image inference after explicit unload and fresh model load returned the expected image description.
2. Worker/server output was captured in the configured log files.
3. Controlled multimodal SLEEP 2.0 / WAKE cycles completed.
4. Image inference after WAKE returned correct answers on repeated cycles.
5. Explicit unload stopped the worker and returned reported GPU memory to 0 MiB.
6. A controlled low-budget image request was rejected with HTTP 409 before worker startup; GPU use remained 0 MiB. Restoring the runtime budget allowed the same image request to succeed. This verifies admission-level fail-closed behavior and recovery, not quarantine during projector reconstruction.

**Source-level regression coverage added and executed (mock-only):**

- A retained worker whose WAKE fails during the projector/MTMD reconstruction phase is quarantined. After replacement placement passes resource admission, the lifecycle now explicitly unloads that quarantined worker before starting a replacement. This closes a pool-managed recovery gap: the previous fallback only recognized workers still marked sleeping, while a failed WAKE changes the worker state to failed/quarantined.
- `test_mmproj_wake_reconstruction_failure_quarantines_and_reloads_pool_worker` covers quarantine, process cleanup, pool removal, mapping release, and replacement-load handoff.
- `test_mmproj_wake_cleanup_failure_keeps_quarantined_worker_and_mapping` verifies fail-closed behavior when process shutdown cannot be confirmed: worker ownership and the model mapping remain tracked, and replacement loading is blocked.
- Both focused tests were executed on 2026-12-06: **2 passed, 38 deselected in 3.04s**. This confirms the manager-side quarantine, cleanup, mapping ownership, and replacement gating logic under controlled mocks. It does not substitute for injecting a real llama.cpp MTMD reconstruction failure on hardware.

**Still required:**

1. Trigger an actual projector reconstruction failure after WAKE and verify worker quarantine plus full-unload recovery after restoring the projector/budget.
2. **Instrumentation implemented; hardware measurement pending:** llama-server now logs device-wide free/used/total VRAM snapshots before and after MTMD release, after main-context release, after main-model VMM unmap, after main-model/context restoration, and after MTMD reconstruction. It also logs MTMD teardown/reconstruction duration. These samples distinguish lifecycle phases but are not allocation-level attribution; validate on hardware and record deltas with other GPU activity controlled.
3. Repeat under the optional CUDA temporary-pool configuration only after its separate Priority 3 build/runtime validation.

Observed on the tested GTX 1050 configuration: approximately 2,477 MiB device memory while the model/projector worker was awake with 15 GPU layers, approximately 45 MiB while retained sleeping, and 0 MiB after explicit unload. These are device-wide samples, not per-allocation accounting. Projector/MTMD allocations are destroyed and reconstructed from the mmproj file on WAKE; they are not preserved through custom VMM.

## Priority 3 — Validate optional CUDA temporary-pool isolation

<badge color="warning">Build and component tests passed; runtime allocation validation pending</badge>

`GGML_CUDA_NO_POOL_VMM` selects the legacy temporary CUDA pool while retaining custom model-weight VMM. It must not be confused with `GGML_CUDA_NO_VMM`, which disables the model-weight VMM path.

**Build and component-test validation completed on 2026-12-06** in the isolated `build-cuda-no-pool-vmm` directory using CUDA 12.6, GCC 13, and `CMAKE_CUDA_ARCHITECTURES=61`, with `GGML_CUDA=ON`, `GGML_CUDA_NO_POOL_VMM=ON`, `GGML_CUDA_NO_VMM=OFF`, and `LLAMA_BUILD_TESTS=ON`. The complete `llama-server` target and the three relevant tests built successfully; `test-model-vmm-transaction`, `test-cuda-vmm`, and `test-cuda-vmm-fault` all passed.

**Still required:**

1. Verify during runtime that ordinary temporary allocations use the legacy pool while model-weight SLEEP/WAKE still releases/restores VRAM.
2. Record runtime allocation behaviour under controlled conditions. No inference/runtime allocation pass is claimed.

## Priority 4 — Finish remaining dashboard and operational acceptance

<badge color="warning">Mock and live chat/queue checks passed; lifecycle UI polish remains</badge>

Completed:

- Inspect/Estimate progress and result panels.
- Image preview/removal and synthetic image request construction.
- Synthetic SSE rendering and cancellation UI.
- Projector association set, clear-to-null, and prompt cancellation.
- Projector editing disabled for loaded, retained-worker, and cached-mapping states.
- Load/unload mock transitions and projector-control re-enablement after unload.
- Request-history pagination, stable ordering, no duplicates, and final-page behavior.
- Thinking capability gating, per-model preference persistence, request propagation, and separate reasoning/final rendering.
- Live dashboard chat streaming, Thinking display, and Continue/history restoration against the real API and model.
- Live queue diagnostics for queued/running/cancelled/completed requests.

Remaining:

1. Validate projector association edits and persistence through the dashboard against a real registered model.
2. Validate model-switch and failed-recovery confirmations/state labels against real lifecycle transitions.
3. Exercise the dashboard Cancel control against a live worker; API-level active and stream cancellation have passed.
4. Keep the final full-suite and Node evidence current as subsequent dashboard changes land.
5. Settings form lock synchronized with backend lifecycle guards; focused local validation passed on 2026-12-06 (`tests/test_dashboard_feedback.py`: 11 passed; `node --check vramd/web/app.js` passed). Browser acceptance remains part of the broader WebUI validation.

## Priority 5 — Chat-first local WebUI workspace

<badge color="warning">Source and focused automated tests passed; browser acceptance pending</badge>

The WebUI is a local-first, single-user AI workspace centred on Chat. Chat is the default and primary surface; Models, Monitoring, Tools/Plugins, Library, and Settings temporarily occupy the main workspace area when selected from a persistent sidebar. The design is not a dashboard with several equally prominent destinations.

**Global application shell:**
- A persistent left sidebar provides chat creation/history navigation and workspace destinations.
- A compact, persistent top bar contains the betterVRAMd brand and the tagline **“Model Operations, without the guesswork.”**
- The same top bar presents API connectivity, application running state, active model/lifecycle state, and queue summary. These are concise status indicators, not a second monitoring dashboard.
- The main workspace uses the remaining width. Chat is the initial/default destination and receives the available space.
- On narrow screens, the sidebar may collapse into an accessible drawer or compact navigation surface without changing the information architecture.

**Sidebar information architecture:**
1. **New chat** — starts a fresh in-memory conversation using the existing chat reset behavior.
2. **History** — reserved for saved conversations; the current implementation must not mislabel scheduler/request diagnostics as conversation history. Until persistent conversation storage exists, show an honest empty/coming-soon state.
3. **Current conversation** — identify the active chat when the conversation-management layer supports stable conversation identity.
4. **Workspace:** Models, Monitoring, Tools / Plugins, Library, Settings.
5. Future destinations may be added when their user-facing capability and backend contract are approved.

**Main workspace destinations:**
- **Chat:** existing model selection, generation controls, streaming, cancellation, and supported image attachments. Keep everyday chat uncluttered; place advanced generation options behind progressive disclosure.
- **Models:** registration, inspection/estimation, projector association, load/unload, and recovery controls.
- **Monitoring:** detailed system RAM/VRAM, GPU telemetry, worker state, and scheduler/request diagnostics.
- **Settings:** application/inference configuration and API access.
- **Tools / Plugins:** a future permissioned catalog and configuration surface. Do not present nonfunctional integrations as executable.
- **Library:** a future local file registration/browsing and attachment surface with explicit type, size, retention, and deletion policy.

**Implementation sequence:**
1. **Chat-first application shell — source implemented and focused automated tests passed:** replaced horizontal navigation with a persistent left sidebar; moved the tagline and concise API/app/model/queue status into the top bar; made Chat the default primary workspace; retained Models, Monitoring, and Settings as workspace destinations; added clearly labelled future-state Tools/Plugins and Library placeholders; wired New chat to the guarded in-memory reset; added desktop collapse and a mobile drawer. On 2026-12-06, `tests/test_dashboard_feedback.py`, `tests/test_model_registry_persistence.py`, and `tests/test_api_server.py` passed together: **137 passed in 50.77s**; `node --check vramd/web/app.js` also passed. Browser acceptance remains pending. Preserve existing controls and API/inference semantics.
2. **Persistent conversation management — backend and browser integration implemented; automated backend validation passed, browser acceptance pending:** SQLite conversation and managed-image storage, CRUD, idempotent turns, startup reconciliation, managed attachment upload/read/delete, multimodal attachment resolution across current and prior turns, and persistent chat-completions integration are implemented. The browser lazily creates conversations, persists streamed text and non-streaming image turns, restores saved text and managed images, and supports sidebar selection, rename, and deletion. User messages are stored before inference; assistant completion/failure/cancellation outcomes are persisted; duplicate client message IDs are rejected to prevent replay. On 2026-12-07, the user ran `tests/test_conversation_api.py`, `tests/test_api_server.py`, and `tests/test_conversation_attachments.py`: **158 passed in 78.41s**; `node --check vramd/web/app.js` passed. The preceding run also passed `compileall` and Node streaming (**3**), Markdown renderer (**2**), and request-history (**9**) tests. An upload-response field mismatch was found and corrected in both the test and browser composer (`attachment_id`). Remaining: browser-level acceptance of new/multi-turn conversations, refresh/reopen, rename/delete, image upload/restore, and failed/cancelled turns. Conversation history remains independent of scheduler/request diagnostics.
3. **Library foundation:** local file registration/browsing, attachment to conversations, explicit type/size limits, retention and deletion behavior. Retrieval/indexing is a separate capability and must not be implied by file upload.
4. **Tools/plugins foundation:** permissioned catalog and configuration, followed by a separately designed model-to-tool execution contract with resource scheduling, SLEEP/WAKE coordination, cancellation, timeouts, and provenance.
5. **Polish:** accessible keyboard navigation, responsive sidebar behavior, and consistent loading/empty/error states.

**Acceptance for phase 1:** Chat opens by default and occupies the primary workspace; sidebar navigation replaces only the main workspace content; the top bar consistently displays the tagline and live API/app/model/queue status; New chat safely resets the current in-memory chat; no request diagnostics are presented as saved conversations; existing model, monitoring, settings, chat, queue, and cancellation controls remain available; navigation does not discard in-progress DOM/request state; no model is loaded and no inference semantics are changed by the UI shell.




### Chat composer controls, settings clarity, and model discovery refinement

This approved UX slice refines the chat-first shell without changing inference semantics. Source implementation is committed; the focused dashboard, registry, and API test suites passed together (137 passed on 2026-12-06), and the dashboard JavaScript syntax check passed. Browser acceptance remains pending:

- Move the model-capability-aware Thinking toggle into a compact composer control row beside the prompt. It remains hidden/disabled when the selected model does not advertise per-request thinking-toggle support.
- Add a compact Tools menu in the composer for tool availability and opt-in selection. Until a permissioned tool execution backend exists, this must be an honest non-executable/empty state; do not imply that model tool calling works.
- Rework Settings into vertically stacked, clearly separated rows. Each setting has a human-readable name, a concise description of its purpose/effect, and its control. Group related settings, retain the current runtime validation/locking rules, and make session-only scope explicit.
- Make the configured `model_directory` the default model-discovery location. The Models view should scan it and present discovered main GGUF files as selectable entries for registration, excluding projector files from the main-model list and showing associated projectors where discoverable.
- Allow the user to enter or add another directory and scan it explicitly, showing discovered files and allowing selection/registration. Keep manual full-path registration as an advanced fallback.
- Directory discovery is a backend operation: the browser sends a user-selected directory to the local API; the backend validates that it exists and is a directory, enumerates supported GGUF files safely, and returns metadata only.
- Discovery is recursive beneath the selected root to support repository/model-folder layouts; projector files remain excluded at every depth, and resolved symlink targets must remain inside the selected root. It must not load a model, register files automatically, or expose arbitrary filesystem browsing.
- Persisting additional search directories and changing the configured default model directory require an explicit configuration persistence design. Do not silently write configuration files from a session-only settings API.

**Acceptance:** Thinking appears in the composer and respects model capability; Tools menu accurately reports that executable tools are not yet available; settings are readable as explanatory rows without losing existing controls or validation; configured default model directory can be scanned; alternate explicitly entered directories can be scanned; model selection registers only the chosen GGUF; projector files are not offered as standalone models; manual path entry remains available; no scan loads a model or consumes GPU resources.

## Post-core usability — centralized errors and complete configuration management

These are deliberate follow-up tasks after the current core lifecycle, inference, and dashboard acceptance work. They are not prerequisites for recursive model discovery.

### Dashboard operation feedback

Inspect and Estimate now replace the previous detail panel immediately with an operation-specific progress state before the API request starts. The panel then renders the new result or an error. The regression test `test_dashboard_inspect_and_estimate_actions_show_progress_and_inline_errors` passed as part of the 2026-12-06 focused dashboard/API/registry run (**137 passed in 50.77s**); `node --check vramd/web/app.js` also passed.

### Centralized, actionable error messages

Replace generic browser/network messages such as `Failed to fetch` with a consistent error contract and reusable message catalogue.

**Backend contract, operation-specific codes, shared frontend formatter, and request correlation implemented; browser offline acceptance remains pending:**

- HTTP error responses now include a stable broad `error.code` alongside the existing `error.message`, preserving the existing message field for compatibility.
- Initial backend status categories include `invalid_request`, `unauthorized`, `forbidden`, `not_found`, `method_not_allowed`, `conflict`, `not_implemented`, `internal_error`, and the generic `api_error` fallback. `ApiRequestError` accepts explicit codes for future domain-specific failures.
- A shared browser formatter now maps known codes to a concise title and recovery instruction, and classifies network-unavailable, timeout, malformed-response, and interrupted-stream failures.
- The regular JSON API wrapper and direct streaming chat request use the shared formatter. The SSE parser uses the same error contract for HTTP errors, error events, malformed events, and missing completion markers.
- Inspect/Estimate inline error panels show the formatter's title, server message, and recovery guidance.
- Dashboard operation notices and model-discovery feedback now use the same formatter, including recovery guidance. Chat interruption text also includes the formatted explanation.
- API response-body read failures are normalized as transport errors in both JSON and streaming request paths.
- Local validation on 2026-12-06: `tests/test_api_server.py` **122 passed in 60.76s** after the non-streaming default-model resolution fix. The Node streaming suite passed **3 tests**; syntax checks passed for streaming.js and app.js; Python compileall passed at the preceding checkpoint. These checks did not load a model or use GPU inference.

- The Library workspace now has operation-specific failure codes for listing, reading, uploading and deletion, with shared recovery guidance. Storage exception details remain server-side; regression coverage checks the API envelopes and formatter catalogue. Local validation is pending.

- Added targeted recovery guidance for `conversation_submission_failed`: the UI explains that the user message was saved and instructs the caller to retry with the same client message ID to avoid duplicate turns. Node regression coverage added; local validation remains pending.

**Remaining:**

- The route-level fallback now sanitizes all unexpected exceptions, while expected validation remains explicit; default-model lookup has its own diagnostic code across queued, non-streaming, and streaming paths. Continue auditing for any uncovered operation-specific error paths. Queue-worker execution failures expose a stable diagnostic code and actionable dashboard recovery guidance; detailed exception text remains in server logs and is sanitized in the public queue response; discovery, registration/listing, load/unload, model lookup/inspection/estimation, default-model, projector, request submit/cancel/retry/lookup/history, configuration read/update, manager status, resource monitoring/budget, and scheduler status have operation-specific codes. Passive status/resource/scheduler/config/list snapshots treat unexpected internal exceptions, including RuntimeError, as HTTP 500; expected RuntimeError lifecycle conflicts on mutating operations remain HTTP 409. Non-streaming and streaming inference failures return safe messages while logging details with request IDs. The API suite most recently passed **124 tests in 61.78s** on 2026-12-06, including the latest streaming default-model validation guard. The manager-level non-streaming partial-reasoning cancellation regression passed: **1 passed, 52 deselected in 0.33s** on 2026-12-06.
- Add browser-level offline/server-unavailable checks and verify recovery guidance against real API failures.
- API requests accept a constrained caller-supplied `X-Request-ID` or generate a UUID-style identifier; JSON/SSE responses return it, error payloads preserve it, and dashboard error guidance displays it. Unexpected SSE inference exceptions are logged with the ID and returned as safe messages rather than raw exception text. Invalid caller values are replaced rather than echoed.

Acceptance: users can tell what failed, why it likely failed, and what action to take; technical details remain available for diagnosis without exposing internals unnecessarily.

### Complete configuration workspace

**Initial inventory implementation committed; local validation pending.**

- The runtime-editable Settings allowlist is now defined centrally in the config
  module and consumed by the manager.
- Added a safe `GET /v1/config/schema` inventory for every non-secret field,
  grouped by TOML section and classified as session-only, restart-required, or
  internal. It includes literal and factory-backed defaults, JSON-safe path
  values, and validation constraints; the API key file path is excluded.
- Regression coverage checks the `supported_formats` factory default, a path
  default and a nullable default.
- Settings now renders non-editable values in a collapsed, read-only advanced
  section. The inventory is fetched once and cached in the page; no extra
  polling requests are added.
- The existing session-only PATCH allowlist and lifecycle guards are unchanged.
- The advanced inventory is loaded separately from the dashboard's critical
  status/resource/model/request refresh. An unavailable or malformed schema
  response degrades only the advanced panel rather than marking the API offline.
- Added API coverage for complete field coverage, editability classification,
  secret-path exclusion and defaults, plus WebUI source regression tests.
- Remaining: local automated validation, browser verification, and a separate
  design for persistent configuration editing. This implementation does not
  write TOML files.


Consolidate the supported configuration surface in Settings so routine configuration does not require manually editing the TOML file.

- Audit every supported key in the active configuration schema and account for each in Settings: expose it with a suitable control, mark it as advanced/internal, or explicitly document why it is not user-editable.
- Each setting needs a human-readable label, concise description, valid range/options, default/current value, and clear restart/runtime applicability.
- Group settings by subsystem (API/security, model paths and registry, GPU/memory policy, system memory, inference/context, workers/lifecycle, logging/diagnostics).
- Treat credentials and secrets separately: never return or render secret values in plaintext; support safe replacement/clear semantics if editable.
- Separate session-only runtime overrides from persistent configuration. Provide explicit Apply/Save and validation feedback for persistent changes; do not make a session-only API silently write TOML.
- Persistent updates must be schema-validated and atomic, preserve comments/unknown supported fields where practical, and clearly identify settings that require restart.
- Keep TOML editing as an advanced/manual escape hatch, not the normal configuration workflow.

Acceptance: every active config key has an intentional Settings disposition; users can inspect and change supported settings safely, understand whether changes are temporary or persistent, and know when a restart is required.

## Deferred / explicitly out of current scope

- Image-bearing SSE. Keep image requests on the non-streaming path until image inference, cancellation, projector capability, and lifecycle behavior are accepted.
- Audio/video input and transcription; these need separate transport, model-capability, and resource-accounting design.
- Remote image URLs, tool/function calling, and full OpenAI API parity. Tool execution is a later approved WebUI phase, not part of the first shell/navigation slice.
- MTMD-native VMM backup/restore. The current correctness strategy destroys and reloads MTMD on WAKE.
- Simultaneous inference with multiple models awake. The current contract is one awake model with retained sleeping workers; revisit only as a separately scoped architectural feature.

Future exploratory concepts belong in FUTURE_IDEAS.md, not in the active implementation checklist.

## Priority 6 — WebUI usability feedback and operational controls

<badge color="warning">Settings and model-load API verified; Monitoring state preservation implemented; browser acceptance pending</badge>

This priority captures the latest hands-on WebUI feedback. These are approved UX requirements, not claims about existing implementation. Preserve the current chat-first information architecture and backend lifecycle/API contracts.

### Settings and resource policy

Source implementation completed; focused local validation and browser acceptance pending:

- The estimator safety multiplier is now a validated runtime setting (default 1.15, minimum 1.0) and is propagated to the shared estimator used for model placement. 1.0 removes only the estimator multiplier; it does not remove real runtime allocations.
- VRAM Settings now explain the live budget formula and display its current inputs/effective result. The configured cap, minimum-free reserve, and shared runtime-overhead reserve remain independently user-controlled; no physical/device/driver/allocator or model-placement safeguards are bypassed.
- GPU placement failures and automatic CPU fallbacks now report the estimated RAM/VRAM requirement against the effective budget when a measurable resource limit is the reason for rejection.
- Numeric input steps now match the schema's actual integer/ratio precision instead of imposing arbitrary increments. Apply feedback distinguishes pending, applying, applied, and failed states and explicitly identifies the runtime-session-only scope.

- Audit numeric Settings controls against the actual configuration schema, API validation, and technical/runtime constraints. Do not silently impose arbitrary preferred-value restrictions. If a value is invalid, show the real permitted range or available choices before or alongside editing, and explain why it is invalid.
- Where a setting represents a policy choice rather than a hard technical limit, leave that choice to the local user. In particular, expose VRAM headroom/reserve policy as a user-controlled setting; do not make an application-preferred reserve an unchangeable cap.
- For a local configuration that requests maximum GPU use, allow placement to use the maximum technically available VRAM for the selected model, subject to actual device capacity, driver/allocator requirements, model placement constraints, and unavoidable runtime overhead. Clearly report the effective budget and the specific reason when placement cannot use more VRAM. Do not remove genuine admission checks or misrepresent estimates as runtime measurements.
- Treat estimator safety margins as an explicit user policy rather than an immutable application preference. Expose the configured estimate multiplier/headroom, document its effect and limitations, and permit a user-selected 1.0 multiplier when they deliberately prefer an uninflated estimate. Continue to explain that runtime buffers and graph/workspace allocations may still exceed the estimate; do not imply that disabling the estimate margin removes those real allocations.
- Settings Apply must provide explicit Applying, Applied, or actionable failure feedback and identify whether the change is session-only, persisted, or restart-required.

### Models and lifecycle feedback

- Split model actions into clearly distinct **Register** and **Load** destinations/actions. Register discovers/selects and adds a model to the registry without loading weights; Load selects a registered model and starts its worker/load lifecycle.
- Loading feedback must reflect actual backend lifecycle state, including queued/starting worker/loading model/preparing GPU/ready/failure. Do not invent percentage progress when the backend cannot report it. Failures must include the shared actionable explanation and recovery guidance.
- Keep existing explicit unload semantics and model registration separate from loading.

### Monitoring

- Polling must not dismiss, replace, or reset an open request-detail view. Preserve the selected request identity and keep its detail readable while background refresh updates the surrounding monitoring data. Close only when the user closes it or selects another request.

### Chat composer

- Place model selection in the bottom composer toolbar beside Tools.
- Keep the Thinking control in a stable visible position for every selected model. When the model does not support per-request Thinking control, render it disabled and show a short separator/explanation above or adjacent to it; do not hide the control. Enable it when switching to a model that advertises support. Continue to honor the model's actual capability.
- Enter sends; Shift+Enter inserts a newline.
- Auto-grow the prompt editor as text is entered, capped at a readable maximum height with internal scrolling beyond that point. Keep Send compact, fixed-size, and top-aligned so it never stretches with the editor.

### Assistant response rendering

- Render assistant output as structured browser content, not as plain text with Markdown/ASCII approximations. A Markdown table must become a semantic HTML table with readable cells and responsive horizontal overflow where needed; headings, paragraphs, ordered/unordered lists, emphasis, links, blockquotes, inline code, and fenced code blocks must also render correctly.
- **Selected and implemented:** locally vendored markdown-it 14.3.1 (MIT) plus DOMPurify 3.4.17 (Apache-2.0 / MPL-2.0). Keep both pinned and served from the local API; do not introduce CDN/runtime network dependencies.
- Configure markdown-it with raw HTML and Markdown images disabled. Sanitize generated HTML with an explicit tag/attribute allowlist before inserting a DOM fragment; reject unsafe URL schemes and isolate external links. If parsing or sanitization is unavailable, fall back to literal text.
- Keep Markdown rendering isolated in `vramd/web/markdown-renderer.js`; do not introduce a frontend framework. Preserve raw Markdown in chat history and API requests. Coalesce streaming DOM updates and flush final, cancelled, and interrupted content.
- Apply the same rendering path to completed messages, restored conversation/history content, and incrementally streamed assistant output. Streaming must remain readable while Markdown constructs are incomplete and settle into the correct final structure when generation completes.
- Preserve the original Markdown text in chat history and API requests; rendering must not rewrite the model output or user-authored prompt text. Keep user messages and multimodal image attachments correct.
- Browser acceptance must include a known Markdown fixture containing a table, headings, lists, emphasis, a link, inline/fenced code, and blockquote; verify semantic DOM elements, readable table layout, streaming completion, history restoration, and rejection/neutralization of unsafe HTML/URLs. Include a plain-text/ASCII table case to ensure it is not falsely treated as a Markdown table.
### Global top bar controls

The persistent top bar should retain two clearly separated status/control columns, each with its own label, current value, and action beneath it. The intended structure is:

| Application | Active mode |
| --- | --- |
| Running | Current model/mode name |
| Application action button | Active-mode action button |

Place **Restart Application** under the Application column and **Unload** under the Active mode column when a model is loaded. Restart must confirm intent and safely handle active work; Unload must use the existing lifecycle API and reflect the real transition. Keep status text and controls visually associated with their respective columns.

**Implementation note:** the top-bar two-column layout and guarded Unload action are implemented. Unload is hidden without an active model and disabled while requests are queued/running. Restart is deliberately disabled: the current application exposes no process-supervisor/restart contract, and reloading the browser or restarting only the manager would falsely claim to restart the application. A safe process-level restart requires an explicit supervisor contract and lifecycle design.

### Queue workspace

**Completed and browser-accepted.** The user confirmed the drawer's appearance and behavior; local validation passed `node --check vramd/web/app.js` and the focused dashboard/API suite (**144 passed**).

- The top-bar Queue control opens a right-side pane with a backdrop, close button, Escape handling, and responsive sizing.
- The pane reuses the existing polled request snapshots and request renderer. It prioritizes all queued/running requests, then shows the 10 most recent terminal requests; full paginated history remains in Monitoring.
- Cancel, Retry, and Continue reuse the same request-list handlers and existing /v1/requests/{id} APIs. No second queue, local request state, or new backend endpoint was introduced.
- The drawer is refreshed from the same /v1/requests and /v1/queue polling cycle as Monitoring and the top-bar counts.

### Implementation order and acceptance

1. **Completed:** inspected the active configuration schema, backend validation, memory-budget calculation, estimator, and GPU placement path; documented the effective constraints in CONFIGURATION.md.
2. **Verified:** correct Settings ranges/options, expose the estimate multiplier and effective VRAM budget, and provide explicit session-only Apply feedback. The complete local Python suite passed **472 tests** on commit `0957b5a`; this result predates the model-load progress changes below.
3. **Verified by focused tests; terminal-state visual fix implemented:** Register remains metadata-only and Load remains the explicit worker lifecycle action. Backend-derived queued, resource preparation, worker start, model readiness wait, retained-worker wake, ready, and failure stages are exposed through a lock-independent pollable API snapshot. The dashboard now removes the animated processing indicator for completed/ready and failed terminal states while retaining it for active stages. The user previously ran the focused API/dashboard/lifecycle suite: **199 passed in 63.46s** on commit `6dc47f8`; the latest Monitoring/API focused run passed **140 tests**. Terminal-state fix commits `402cfe9` and `43db9d4`; local validation of this fix is pending. Browser acceptance remains pending; no model was loaded as part of this source change.
4. **Implemented; local validation pending:** model action feedback now scrolls into view. Load, inspect, and estimate focus the model-details message panel; successful/failed model actions that use the global notice also scroll that message into view. This is smooth scrolling rather than forced keyboard focus, and will remain useful when model actions move into submenus. Regression coverage added.
5. **Source implemented; automated validation pending:** preserve the selected Monitoring request-detail identity and expanded native `<details>` panel across background request-list refreshes. The UI now retains the selected request ID, restores only that panel after rendering, and closes it only when the user closes it or selects another request. A focused regression test was added.
6. **Completed and browser-accepted:** safe structured Markdown rendering for assistant output, including streaming and restored history. The standalone headless Chrome fixture passed all **17 checks**, including semantic tables, Markdown elements, stream completion, and unsafe HTML/URL handling. Preserve the local-only vendored dependencies and sanitizer policy.
7. **Partially browser-accepted; composer sizing refinement added:** the model selector sits in the bottom composer toolbar beside Tools; Thinking remains visible and is disabled with an explanation when unsupported; Enter submits and Shift+Enter inserts a newline. Browser checks confirmed these behaviours. User feedback identified that the prompt did not auto-grow and Send stretched with manual resizing; the follow-up now auto-grows the prompt to a capped height and keeps Send compact and fixed-size. Focused validation and a second browser check are pending.
8. **Partially implemented; local validation pending:** two-column top-bar status/control layout and guarded active-model Unload action are implemented. Restart remains disabled pending an application-supervisor contract; see the implementation note above.
9. **Source implemented; local validation pending:** add the right-side Queue pane using the existing request polling, renderer, and Cancel/Retry/Continue API actions.

Acceptance requires focused automated tests and JavaScript syntax checks, followed by browser acceptance for state transitions, polling, keyboard behavior, responsive layout, and failure paths. Hardware/model-load validation is separate and must not be inferred from mock/source tests. Model-load progress API tests use mocks; no model load or GPU inference is required.



## Priority 7 — Persistent conversations and chat history

**Approved architecture:** conversation persistence is a separate application service under `vramd/db/`, backed by the Python standard-library SQLite module. Runtime data remains outside the source tree at `~/.local/share/vramd/` by default. The database path is configurable independently of the model registry.

The conversation store owns stable conversation IDs, titles, timestamps, ordered messages and optional scheduler request associations. Scheduler request history remains temporary execution/diagnostic state and must never be the source of truth for chat history.

**SQLite conversation storage, managed image storage/transport, conversation CRUD, multimodal turn submission, and startup reconciliation are implemented; the API-focused changes have local test evidence:**

- Added a versioned SQLite schema for stable conversations, ordered messages, managed attachment metadata, transactional writes, foreign-key cleanup, WAL journaling, and schema migration.
- Added conversation create/list/read/rename/delete, ordered message append, scheduler request association, and client-message idempotency.
- Added bounded JPEG/PNG/WebP attachment upload, read, and deletion routes. Stored message content uses conversation-scoped attachment references; binary data and inline base64 are not stored in SQLite.
- Added multimodal turn submission that validates attachment ownership and stored metadata, resolves durable image files into the inference message format, and restores prior image references in later turns.
- Added startup reconciliation for queued/running, terminal, and orphaned turns. The manager skips reconciliation when a lightweight API integration has no conversation database.
- Persistent turn submission atomically claims the user-message row before scheduler submission, preventing concurrent requests with the same client message ID from launching duplicate inference. A claim interrupted before scheduler linkage is reconciled as an interrupted turn; an SSE client disconnect before inference starts is persisted as cancelled.
- Added focused tests for restart persistence, ordering, idempotency, CRUD, attachment integrity/ownership, HTTP transport, multimodal history resolution, turn outcomes, and startup reconciliation.
- On 2026-12-07, the user locally validated the conversation/API/attachment suites: **158 passed in 78.41s**. The user subsequently pulled the failed/cancelled-turn context fix and passed `node --check vramd/web/app.js` plus the Node streaming (**3**), Markdown renderer (**2**), and request-history (**9**) suites (**14 Node tests total**). On 2026-12-07, after race-safe conversation restoration landed, the user ran `tests/test_dashboard_feedback.py`, `tests/test_conversation_api.py`, and `tests/test_conversation_attachments.py`: **56 passed in 12.78s**; Python `compileall`, `node --check vramd/web/app.js`, and all 14 Node tests (request history, streaming, Markdown renderer) passed. On 2026-12-07, after race-safe conversation restoration landed, the user ran `tests/test_dashboard_feedback.py`, `tests/test_conversation_api.py`, and `tests/test_conversation_attachments.py`: **56 passed in 12.78s**; Python `compileall`, `node --check vramd/web/app.js`, and all 14 Node tests (request history, streaming, Markdown renderer) passed.

**Current implementation: browser persistence bridge and sidebar history are committed; local acceptance is pending.**

- The existing `/v1/chat/completions` path now accepts persistent conversation metadata for both SSE text turns and non-streaming multimodal turns. The API stores the user message before inference, associates the manager request ID when available, and stores the assistant result or failure/cancellation outcome. Replayed client message IDs are rejected to avoid accidental duplicate inference.
- The Chat composer now creates conversations lazily, uploads selected images to managed attachment storage, and sends durable attachment references alongside the existing inference payload. Text-only turns continue to use SSE; image-bearing turns retain the existing non-streaming multimodal path.
- The sidebar now loads saved conversations, restores text and managed images, and supports rename and deletion. Deleting a conversation also removes its managed attachments through the existing API.

**Remaining acceptance and hardening stages:**

1. Run the focused API, conversation, JavaScript syntax, and compile checks for this integration; correct any regressions before treating the UI work as validated.
2. Exercise browser workflows for new chat, multi-turn continuation, refresh/reopen, rename/delete, image upload/restore, failed/cancelled turns, and retry behavior.
3. Add automated browser-level coverage for the persistent composer/sidebar flows where the existing test infrastructure permits.
4. Verify interrupted, failed and cancelled turns remain intelligible, and retries do not duplicate user messages.
5. Harden saved-conversation restoration against overlapping selections and image-hydration failures: stage the complete transcript before replacing the visible chat, ignore stale loads, and prevent sends during restoration. Source regression coverage is added; local validation is pending. The composer now retains a submitted user message in memory after a failed/cancelled turn so the next prompt context stays aligned with the saved transcript; the UI regression is syntax-checked, but browser behavior remains unverified.

Do not merge scheduler history into the conversation database or remove existing Monitoring request diagnostics. No model load or GPU inference is required for this priority.


## Priority 8 — Local document Library foundation

**Core implementation committed; focused store/API validation passed; frontend hardening validation and browser acceptance pending.**

- Added a lazy-managed local Library store with private filesystem permissions,
  a separate SQLite metadata database, generated opaque storage keys, bounded
  uploads, supported-type validation, and SHA-256 verification on read.
- Initial formats: UTF-8 TXT/Markdown and PDF, maximum 10 MiB per file.
- Added API operations to upload, list, inspect metadata, retrieve verified
  original bytes, and delete documents.
- Added a browser workspace for upload, listing, TXT/Markdown preview,
  download and deletion.
- Documents are not parsed, indexed, embedded, retrieved or sent to inference.
  These remain separate future capabilities with their own permission and
  context-management design.
- The browser list loads 50 documents per page and supports Load more. Batch
  uploads validate the full selection before starting, continue independently
  after individual failures, clear the input after attempts, and report files
  that need retrying. Concurrent list requests are guarded so stale responses
  cannot overwrite a newer refresh; duplicate Load more requests are blocked.
- The user validated the batch-upload and subsequent list-request concurrency
  changes with `tests/test_library.py` (**20 passed in 4.37s**), `compileall`,
  and `node --check vramd/web/app.js`. Browser acceptance remains pending.

**Backend and automated validation passed on 2026-12-07:** the consolidated Library, conversation, attachment, API and entrypoint suites passed **195 tests**; compileall, config validation, JavaScript syntax and all 14 Node tests passed. The next acceptance batch is browser verification of upload, refresh, TXT/Markdown preview, PDF download, deletion, invalid-file handling, and responsive/accessibility behavior. No model or GPU activity is required.

This is the active implementation and acceptance plan. Current implementation facts and evidence belong in DEVELOPMENT_STATUS.md; dated milestones belong in DEVELOPMENT_LOG.md; speculative ideas belong in FUTURE_IDEAS.md.

Deprecated legacy project files are excluded from roadmap reviews and summary events. Do not use archived `docs/legacy/` material as an implementation specification.

## Current architecture boundary

- Model registration and persistent registry are separate from loading model weights.
- betterVRAMd manages per-model workers, with one model awake at a time and a configurable pool of retained sleeping workers.
- The manager owns scheduling and lifecycle policy. SLEEP 2.0 / WAKE is coordinated through the custom llama.cpp worker.
- Managed workers communicate over private inherited-descriptor AF_UNIX IPC. Cancellation uses an independent request-ID control channel.
- The current worker-pool design is implemented. Simultaneous inference with multiple models awake is not part of the current single-awake-model contract and should not be treated as a missing prerequisite for completing the present scope.
- betterVRAMd's initial VRAM estimate is conservative. The supplementary `llama-fit-params` MMProj estimate adds useful placement information but is not runtime memory accounting.

## Completed implementation and validation

The following work is implemented and has recorded validation:

1. Persistent model registry, default-model selection, per-model worker management, retained sleeping workers, and LRU eviction restricted to confirmed sleeping workers.
2. Manager-controlled SLEEP 2.0 / WAKE, full-unload recovery for unsafe transitions, private worker IPC, and independent cancellation control.
3. Text SSE streaming, request-scoped disconnect cancellation, bounded JPEG/PNG/WebP API image input, and browser/CLI image attachment paths. Image-bearing chat remains non-streaming.
4. Conservative model/resource estimation and supplementary `llama-fit-params` MMProj per-device estimates. The Qwen3.5 + BF16 mmproj estimate-only runs completed at 8 and zero GPU layers; all 13 estimator tests passed.
5. Capability-aware Thinking implementation: llama.cpp reports explicit reasoning-channel and real prompt-switch capabilities; betterVRAMd persists capabilities per model, validates and propagates the per-request mode, and preserves reasoning separately from the final answer.
6. Automated Thinking validation: full Python suite **410 passed** at the recorded validation baseline; Node request-history/SSE suites **11 passed**; Python compileall and dashboard JavaScript syntax checks passed; custom CUDA llama-server built; `test-chat-template` passed switchable, fixed-reasoning and non-reasoning cases.
7. Headless Chrome Thinking acceptance against a mock API: capability gating, default-off behavior, per-model preference isolation and reload persistence, request propagation, and separate reasoning/final rendering verified. No model was loaded.
8. Headless Chrome dashboard acceptance against a stateful mock API: projector association set/clear/cancel, cached-mapping and worker-state guards, load/unload control transitions, and request-history pagination across 50 + 5 records verified. Pagination ordering is deterministic by descending `created_at`, then descending `request_id`.
9. Live acceptance on the Qwen3.5-4B model and matching BF16 mmproj: managed text inference, SSE/browser incremental rendering, queued/active/request-scoped cancellation, Thinking separation and history restoration, fresh-load and post-WAKE image inference, repeated multimodal SLEEP/WAKE, and explicit unload were exercised. The latest full Python suite passed **419 tests**; Node request-history/SSE suites passed **11 tests**.

These checks include source, mock, build, estimate, live text, live Thinking, live queue/cancellation, live browser rendering, and controlled multimodal hardware evidence. Priority 2 remains partially accepted only for insufficient-VRAM projector recovery/quarantine and separate MTMD memory accounting.

## Priority 1 — Live inference acceptance: streaming, cancellation, and Thinking

<badge color="success">Accepted for the live switchable Qwen3.5 template</badge>

The real worker/model path has been exercised on Qwen3.5-4B-Uncensored-HauhauCS-Aggressive Q4_K_M with its matching BF16 mmproj. Live switchable Thinking, streaming, cancellation, history restoration, and browser incremental rendering passed. The fixed-reasoning template remains covered by the llama.cpp chat-template component test, not a separate live-model run.

1. **Passed:** managed text inference returned the expected answer.
2. **Passed:** live SSE completed and headless Chrome observed four incremental answer updates.
3. **Passed:** a queued request was accepted while another request was running; queued cancellation left the active request untouched. Active generation cancellation stopped only its request and retained the worker.
4. **Passed:** closing an SSE client cancelled only the stream-owned request after the active worker operation completed.
5. **Passed:** the Qwen3.5 switchable template produced separate reasoning/final channels with Thinking on; Thinking off produced the ordinary answer path. The browser rendered both separately.
6. **Passed:** streaming and non-streaming responses separated reasoning from the final answer; reloading the dashboard and using Continue restored the conversation, reasoning, answer, and model. Streaming cancellation during Thinking preserved partial reasoning.
7. **Passed:** reasoning-capable non-streaming chat collects internal worker deltas without changing the caller's non-streaming response contract, so cancellation retains partial reasoning/answer text. User executed `test_cancelled_mid_thinking_retains_reasoning_without_final_answer`: **1 passed, 52 deselected in 0.33s** on 2026-12-06. This is manager/backend mock coverage, not live-model cancellation evidence.
8. **Passed at the recorded baseline:** Python full suite **419 passed**, Node request-history/SSE suites **11 passed**, compileall and JavaScript syntax checks passed.

Do not expose hidden/internal reasoning; display only the explicit model-emitted reasoning channel.

## Priority 2 — Multimodal inference and SLEEP/WAKE acceptance

<badge color="warning">Partially accepted; projector quarantine and MTMD accounting pending</badge>

The earlier post-WAKE image failure has now been superseded by successful live acceptance on the same Qwen3.5-4B Q4_K_M + BF16 mmproj pair. Image inference succeeded both after a fresh model load and on repeated requests after SLEEP 2.0 / WAKE. The worker/server log records MTMD reload from the configured mmproj path.

**Completed:**

1. Image inference after explicit unload and fresh model load returned the expected image description.
2. Worker/server output was captured in the configured log files.
3. Controlled multimodal SLEEP 2.0 / WAKE cycles completed.
4. Image inference after WAKE returned correct answers on repeated cycles.
5. Explicit unload stopped the worker and returned reported GPU memory to 0 MiB.
6. A controlled low-budget image request was rejected with HTTP 409 before worker startup; GPU use remained 0 MiB. Restoring the runtime budget allowed the same image request to succeed. This verifies admission-level fail-closed behavior and recovery, not quarantine during projector reconstruction.

**Source-level regression coverage added and executed (mock-only):**

- A retained worker whose WAKE fails during the projector/MTMD reconstruction phase is quarantined. After replacement placement passes resource admission, the lifecycle now explicitly unloads that quarantined worker before starting a replacement. This closes a pool-managed recovery gap: the previous fallback only recognized workers still marked sleeping, while a failed WAKE changes the worker state to failed/quarantined.
- `test_mmproj_wake_reconstruction_failure_quarantines_and_reloads_pool_worker` covers quarantine, process cleanup, pool removal, mapping release, and replacement-load handoff.
- `test_mmproj_wake_cleanup_failure_keeps_quarantined_worker_and_mapping` verifies fail-closed behavior when process shutdown cannot be confirmed: worker ownership and the model mapping remain tracked, and replacement loading is blocked.
- Both focused tests were executed on 2026-12-06: **2 passed, 38 deselected in 3.04s**. This confirms the manager-side quarantine, cleanup, mapping ownership, and replacement gating logic under controlled mocks. It does not substitute for injecting a real llama.cpp MTMD reconstruction failure on hardware.

**Still required:**

1. Trigger an actual projector reconstruction failure after WAKE and verify worker quarantine plus full-unload recovery after restoring the projector/budget.
2. **Instrumentation implemented; hardware measurement pending:** llama-server now logs device-wide free/used/total VRAM snapshots before and after MTMD release, after main-context release, after main-model VMM unmap, after main-model/context restoration, and after MTMD reconstruction. It also logs MTMD teardown/reconstruction duration. These samples distinguish lifecycle phases but are not allocation-level attribution; validate on hardware and record deltas with other GPU activity controlled.
3. Repeat under the optional CUDA temporary-pool configuration only after its separate Priority 3 build/runtime validation.

Observed on the tested GTX 1050 configuration: approximately 2,477 MiB device memory while the model/projector worker was awake with 15 GPU layers, approximately 45 MiB while retained sleeping, and 0 MiB after explicit unload. These are device-wide samples, not per-allocation accounting. Projector/MTMD allocations are destroyed and reconstructed from the mmproj file on WAKE; they are not preserved through custom VMM.

## Priority 3 — Validate optional CUDA temporary-pool isolation

<badge color="warning">Build and component tests passed; runtime allocation validation pending</badge>

`GGML_CUDA_NO_POOL_VMM` selects the legacy temporary CUDA pool while retaining custom model-weight VMM. It must not be confused with `GGML_CUDA_NO_VMM`, which disables the model-weight VMM path.

**Build and component-test validation completed on 2026-12-06** in the isolated `build-cuda-no-pool-vmm` directory using CUDA 12.6, GCC 13, and `CMAKE_CUDA_ARCHITECTURES=61`, with `GGML_CUDA=ON`, `GGML_CUDA_NO_POOL_VMM=ON`, `GGML_CUDA_NO_VMM=OFF`, and `LLAMA_BUILD_TESTS=ON`. The complete `llama-server` target and the three relevant tests built successfully; `test-model-vmm-transaction`, `test-cuda-vmm`, and `test-cuda-vmm-fault` all passed.

**Still required:**

1. Verify during runtime that ordinary temporary allocations use the legacy pool while model-weight SLEEP/WAKE still releases/restores VRAM.
2. Record runtime allocation behaviour under controlled conditions. No inference/runtime allocation pass is claimed.

## Priority 4 — Finish remaining dashboard and operational acceptance

<badge color="warning">Mock and live chat/queue checks passed; lifecycle UI polish remains</badge>

Completed:

- Inspect/Estimate progress and result panels.
- Image preview/removal and synthetic image request construction.
- Synthetic SSE rendering and cancellation UI.
- Projector association set, clear-to-null, and prompt cancellation.
- Projector editing disabled for loaded, retained-worker, and cached-mapping states.
- Load/unload mock transitions and projector-control re-enablement after unload.
- Request-history pagination, stable ordering, no duplicates, and final-page behavior.
- Thinking capability gating, per-model preference persistence, request propagation, and separate reasoning/final rendering.
- Live dashboard chat streaming, Thinking display, and Continue/history restoration against the real API and model.
- Live queue diagnostics for queued/running/cancelled/completed requests.

Remaining:

1. Validate projector association edits and persistence through the dashboard against a real registered model.
2. Validate model-switch and failed-recovery confirmations/state labels against real lifecycle transitions.
3. Exercise the dashboard Cancel control against a live worker; API-level active and stream cancellation have passed.
4. Keep the final full-suite and Node evidence current as subsequent dashboard changes land.
5. Settings form lock synchronized with backend lifecycle guards; focused local validation passed on 2026-12-06 (`tests/test_dashboard_feedback.py`: 11 passed; `node --check vramd/web/app.js` passed). Browser acceptance remains part of the broader WebUI validation.

## Priority 5 — Chat-first local WebUI workspace

<badge color="warning">Source and focused automated tests passed; browser acceptance pending</badge>

The WebUI is a local-first, single-user AI workspace centred on Chat. Chat is the default and primary surface; Models, Monitoring, Tools/Plugins, Library, and Settings temporarily occupy the main workspace area when selected from a persistent sidebar. The design is not a dashboard with several equally prominent destinations.

**Global application shell:**
- A persistent left sidebar provides chat creation/history navigation and workspace destinations.
- A compact, persistent top bar contains the betterVRAMd brand and the tagline **“Model Operations, without the guesswork.”**
- The same top bar presents API connectivity, application running state, active model/lifecycle state, and queue summary. These are concise status indicators, not a second monitoring dashboard.
- The main workspace uses the remaining width. Chat is the initial/default destination and receives the available space.
- On narrow screens, the sidebar may collapse into an accessible drawer or compact navigation surface without changing the information architecture.

**Sidebar information architecture:**
1. **New chat** — starts a fresh in-memory conversation using the existing chat reset behavior.
2. **History** — reserved for saved conversations; the current implementation must not mislabel scheduler/request diagnostics as conversation history. Until persistent conversation storage exists, show an honest empty/coming-soon state.
3. **Current conversation** — identify the active chat when the conversation-management layer supports stable conversation identity.
4. **Workspace:** Models, Monitoring, Tools / Plugins, Library, Settings.
5. Future destinations may be added when their user-facing capability and backend contract are approved.

**Main workspace destinations:**
- **Chat:** existing model selection, generation controls, streaming, cancellation, and supported image attachments. Keep everyday chat uncluttered; place advanced generation options behind progressive disclosure.
- **Models:** registration, inspection/estimation, projector association, load/unload, and recovery controls.
- **Monitoring:** detailed system RAM/VRAM, GPU telemetry, worker state, and scheduler/request diagnostics.
- **Settings:** application/inference configuration and API access.
- **Tools / Plugins:** a future permissioned catalog and configuration surface. Do not present nonfunctional integrations as executable.
- **Library:** a future local file registration/browsing and attachment surface with explicit type, size, retention, and deletion policy.

**Implementation sequence:**
1. **Chat-first application shell — source implemented and focused automated tests passed:** replaced horizontal navigation with a persistent left sidebar; moved the tagline and concise API/app/model/queue status into the top bar; made Chat the default primary workspace; retained Models, Monitoring, and Settings as workspace destinations; added clearly labelled future-state Tools/Plugins and Library placeholders; wired New chat to the guarded in-memory reset; added desktop collapse and a mobile drawer. On 2026-12-06, `tests/test_dashboard_feedback.py`, `tests/test_model_registry_persistence.py`, and `tests/test_api_server.py` passed together: **137 passed in 50.77s**; `node --check vramd/web/app.js` also passed. Browser acceptance remains pending. Preserve existing controls and API/inference semantics.
2. **Persistent conversation management — backend and browser integration implemented; automated backend validation passed, browser acceptance pending:** SQLite conversation and managed-image storage, CRUD, idempotent turns, startup reconciliation, managed attachment upload/read/delete, multimodal attachment resolution across current and prior turns, and persistent chat-completions integration are implemented. The browser lazily creates conversations, persists streamed text and non-streaming image turns, restores saved text and managed images, and supports sidebar selection, rename, and deletion. User messages are stored before inference; assistant completion/failure/cancellation outcomes are persisted; duplicate client message IDs are rejected to prevent replay. On 2026-12-07, the user ran `tests/test_conversation_api.py`, `tests/test_api_server.py`, and `tests/test_conversation_attachments.py`: **158 passed in 78.41s**; `node --check vramd/web/app.js` passed. The preceding run also passed `compileall` and Node streaming (**3**), Markdown renderer (**2**), and request-history (**9**) tests. An upload-response field mismatch was found and corrected in both the test and browser composer (`attachment_id`). Remaining: browser-level acceptance of new/multi-turn conversations, refresh/reopen, rename/delete, image upload/restore, and failed/cancelled turns. Conversation history remains independent of scheduler/request diagnostics.
3. **Library foundation:** local file registration/browsing, attachment to conversations, explicit type/size limits, retention and deletion behavior. Retrieval/indexing is a separate capability and must not be implied by file upload.
4. **Tools/plugins foundation:** permissioned catalog and configuration, followed by a separately designed model-to-tool execution contract with resource scheduling, SLEEP/WAKE coordination, cancellation, timeouts, and provenance.
5. **Polish:** accessible keyboard navigation, responsive sidebar behavior, and consistent loading/empty/error states.

**Acceptance for phase 1:** Chat opens by default and occupies the primary workspace; sidebar navigation replaces only the main workspace content; the top bar consistently displays the tagline and live API/app/model/queue status; New chat safely resets the current in-memory chat; no request diagnostics are presented as saved conversations; existing model, monitoring, settings, chat, queue, and cancellation controls remain available; navigation does not discard in-progress DOM/request state; no model is loaded and no inference semantics are changed by the UI shell.




### Chat composer controls, settings clarity, and model discovery refinement

This approved UX slice refines the chat-first shell without changing inference semantics. Source implementation is committed; the focused dashboard, registry, and API test suites passed together (137 passed on 2026-12-06), and the dashboard JavaScript syntax check passed. Browser acceptance remains pending:

- Move the model-capability-aware Thinking toggle into a compact composer control row beside the prompt. It remains hidden/disabled when the selected model does not advertise per-request thinking-toggle support.
- Add a compact Tools menu in the composer for tool availability and opt-in selection. Until a permissioned tool execution backend exists, this must be an honest non-executable/empty state; do not imply that model tool calling works.
- Rework Settings into vertically stacked, clearly separated rows. Each setting has a human-readable name, a concise description of its purpose/effect, and its control. Group related settings, retain the current runtime validation/locking rules, and make session-only scope explicit.
- Make the configured `model_directory` the default model-discovery location. The Models view should scan it and present discovered main GGUF files as selectable entries for registration, excluding projector files from the main-model list and showing associated projectors where discoverable.
- Allow the user to enter or add another directory and scan it explicitly, showing discovered files and allowing selection/registration. Keep manual full-path registration as an advanced fallback.
- Directory discovery is a backend operation: the browser sends a user-selected directory to the local API; the backend validates that it exists and is a directory, enumerates supported GGUF files safely, and returns metadata only.
- Discovery is recursive beneath the selected root to support repository/model-folder layouts; projector files remain excluded at every depth, and resolved symlink targets must remain inside the selected root. It must not load a model, register files automatically, or expose arbitrary filesystem browsing.
- Persisting additional search directories and changing the configured default model directory require an explicit configuration persistence design. Do not silently write configuration files from a session-only settings API.

**Acceptance:** Thinking appears in the composer and respects model capability; Tools menu accurately reports that executable tools are not yet available; settings are readable as explanatory rows without losing existing controls or validation; configured default model directory can be scanned; alternate explicitly entered directories can be scanned; model selection registers only the chosen GGUF; projector files are not offered as standalone models; manual path entry remains available; no scan loads a model or consumes GPU resources.

## Post-core usability — centralized errors and complete configuration management

These are deliberate follow-up tasks after the current core lifecycle, inference, and dashboard acceptance work. They are not prerequisites for recursive model discovery.

### Dashboard operation feedback

Inspect and Estimate now replace the previous detail panel immediately with an operation-specific progress state before the API request starts. The panel then renders the new result or an error. The regression test `test_dashboard_inspect_and_estimate_actions_show_progress_and_inline_errors` passed as part of the 2026-12-06 focused dashboard/API/registry run (**137 passed in 50.77s**); `node --check vramd/web/app.js` also passed.

### Centralized, actionable error messages

Replace generic browser/network messages such as `Failed to fetch` with a consistent error contract and reusable message catalogue.

**Backend contract, operation-specific codes, shared frontend formatter, and request correlation implemented; browser offline acceptance remains pending:**

- HTTP error responses now include a stable broad `error.code` alongside the existing `error.message`, preserving the existing message field for compatibility.
- Initial backend status categories include `invalid_request`, `unauthorized`, `forbidden`, `not_found`, `method_not_allowed`, `conflict`, `not_implemented`, `internal_error`, and the generic `api_error` fallback. `ApiRequestError` accepts explicit codes for future domain-specific failures.
- A shared browser formatter now maps known codes to a concise title and recovery instruction, and classifies network-unavailable, timeout, malformed-response, and interrupted-stream failures.
- The regular JSON API wrapper and direct streaming chat request use the shared formatter. The SSE parser uses the same error contract for HTTP errors, error events, malformed events, and missing completion markers.
- Inspect/Estimate inline error panels show the formatter's title, server message, and recovery guidance.
- Dashboard operation notices and model-discovery feedback now use the same formatter, including recovery guidance. Chat interruption text also includes the formatted explanation.
- API response-body read failures are normalized as transport errors in both JSON and streaming request paths.
- Local validation on 2026-12-06: `tests/test_api_server.py` **122 passed in 60.76s** after the non-streaming default-model resolution fix. The Node streaming suite passed **3 tests**; syntax checks passed for streaming.js and app.js; Python compileall passed at the preceding checkpoint. These checks did not load a model or use GPU inference.

**Remaining:**

- The route-level fallback now sanitizes all unexpected exceptions, while expected validation remains explicit; default-model lookup has its own diagnostic code across queued, non-streaming, and streaming paths. Continue auditing for any uncovered operation-specific error paths. Queue-worker execution failures expose a stable diagnostic code and actionable dashboard recovery guidance; detailed exception text remains in server logs and is sanitized in the public queue response; discovery, registration/listing, load/unload, model lookup/inspection/estimation, default-model, projector, request submit/cancel/retry/lookup/history, configuration read/update, manager status, resource monitoring/budget, and scheduler status have operation-specific codes. Passive status/resource/scheduler/config/list snapshots treat unexpected internal exceptions, including RuntimeError, as HTTP 500; expected RuntimeError lifecycle conflicts on mutating operations remain HTTP 409. Non-streaming and streaming inference failures return safe messages while logging details with request IDs. The API suite most recently passed **124 tests in 61.78s** on 2026-12-06, including the latest streaming default-model validation guard. The manager-level non-streaming partial-reasoning cancellation regression passed: **1 passed, 52 deselected in 0.33s** on 2026-12-06.
- Add browser-level offline/server-unavailable checks and verify recovery guidance against real API failures.
- API requests accept a constrained caller-supplied `X-Request-ID` or generate a UUID-style identifier; JSON/SSE responses return it, error payloads preserve it, and dashboard error guidance displays it. Unexpected SSE inference exceptions are logged with the ID and returned as safe messages rather than raw exception text. Invalid caller values are replaced rather than echoed.

Acceptance: users can tell what failed, why it likely failed, and what action to take; technical details remain available for diagnosis without exposing internals unnecessarily.

### Complete configuration workspace

Consolidate the supported configuration surface in Settings so routine configuration does not require manually editing the TOML file.

- Audit every supported key in the active configuration schema and account for each in Settings: expose it with a suitable control, mark it as advanced/internal, or explicitly document why it is not user-editable.
- Each setting needs a human-readable label, concise description, valid range/options, default/current value, and clear restart/runtime applicability.
- Group settings by subsystem (API/security, model paths and registry, GPU/memory policy, system memory, inference/context, workers/lifecycle, logging/diagnostics).
- Treat credentials and secrets separately: never return or render secret values in plaintext; support safe replacement/clear semantics if editable.
- Separate session-only runtime overrides from persistent configuration. Provide explicit Apply/Save and validation feedback for persistent changes; do not make a session-only API silently write TOML.
- Persistent updates must be schema-validated and atomic, preserve comments/unknown supported fields where practical, and clearly identify settings that require restart.
- Keep TOML editing as an advanced/manual escape hatch, not the normal configuration workflow.

Acceptance: every active config key has an intentional Settings disposition; users can inspect and change supported settings safely, understand whether changes are temporary or persistent, and know when a restart is required.

## Deferred / explicitly out of current scope

- Image-bearing SSE. Keep image requests on the non-streaming path until image inference, cancellation, projector capability, and lifecycle behavior are accepted.
- Audio/video input and transcription; these need separate transport, model-capability, and resource-accounting design.
- Remote image URLs, tool/function calling, and full OpenAI API parity. Tool execution is a later approved WebUI phase, not part of the first shell/navigation slice.
- MTMD-native VMM backup/restore. The current correctness strategy destroys and reloads MTMD on WAKE.
- Simultaneous inference with multiple models awake. The current contract is one awake model with retained sleeping workers; revisit only as a separately scoped architectural feature.

Future exploratory concepts belong in FUTURE_IDEAS.md, not in the active implementation checklist.

## Priority 6 — WebUI usability feedback and operational controls

<badge color="warning">Settings and model-load API verified; Monitoring state preservation implemented; browser acceptance pending</badge>

This priority captures the latest hands-on WebUI feedback. These are approved UX requirements, not claims about existing implementation. Preserve the current chat-first information architecture and backend lifecycle/API contracts.

### Settings and resource policy

Source implementation completed; focused local validation and browser acceptance pending:

- The estimator safety multiplier is now a validated runtime setting (default 1.15, minimum 1.0) and is propagated to the shared estimator used for model placement. 1.0 removes only the estimator multiplier; it does not remove real runtime allocations.
- VRAM Settings now explain the live budget formula and display its current inputs/effective result. The configured cap, minimum-free reserve, and shared runtime-overhead reserve remain independently user-controlled; no physical/device/driver/allocator or model-placement safeguards are bypassed.
- GPU placement failures and automatic CPU fallbacks now report the estimated RAM/VRAM requirement against the effective budget when a measurable resource limit is the reason for rejection.
- Numeric input steps now match the schema's actual integer/ratio precision instead of imposing arbitrary increments. Apply feedback distinguishes pending, applying, applied, and failed states and explicitly identifies the runtime-session-only scope.

- Audit numeric Settings controls against the actual configuration schema, API validation, and technical/runtime constraints. Do not silently impose arbitrary preferred-value restrictions. If a value is invalid, show the real permitted range or available choices before or alongside editing, and explain why it is invalid.
- Where a setting represents a policy choice rather than a hard technical limit, leave that choice to the local user. In particular, expose VRAM headroom/reserve policy as a user-controlled setting; do not make an application-preferred reserve an unchangeable cap.
- For a local configuration that requests maximum GPU use, allow placement to use the maximum technically available VRAM for the selected model, subject to actual device capacity, driver/allocator requirements, model placement constraints, and unavoidable runtime overhead. Clearly report the effective budget and the specific reason when placement cannot use more VRAM. Do not remove genuine admission checks or misrepresent estimates as runtime measurements.
- Treat estimator safety margins as an explicit user policy rather than an immutable application preference. Expose the configured estimate multiplier/headroom, document its effect and limitations, and permit a user-selected 1.0 multiplier when they deliberately prefer an uninflated estimate. Continue to explain that runtime buffers and graph/workspace allocations may still exceed the estimate; do not imply that disabling the estimate margin removes those real allocations.
- Settings Apply must provide explicit Applying, Applied, or actionable failure feedback and identify whether the change is session-only, persisted, or restart-required.

### Models and lifecycle feedback

- Split model actions into clearly distinct **Register** and **Load** destinations/actions. Register discovers/selects and adds a model to the registry without loading weights; Load selects a registered model and starts its worker/load lifecycle.
- Loading feedback must reflect actual backend lifecycle state, including queued/starting worker/loading model/preparing GPU/ready/failure. Do not invent percentage progress when the backend cannot report it. Failures must include the shared actionable explanation and recovery guidance.
- Keep existing explicit unload semantics and model registration separate from loading.

### Monitoring

- Polling must not dismiss, replace, or reset an open request-detail view. Preserve the selected request identity and keep its detail readable while background refresh updates the surrounding monitoring data. Close only when the user closes it or selects another request.

### Chat composer

- Place model selection in the bottom composer toolbar beside Tools.
- Keep the Thinking control in a stable visible position for every selected model. When the model does not support per-request Thinking control, render it disabled and show a short separator/explanation above or adjacent to it; do not hide the control. Enable it when switching to a model that advertises support. Continue to honor the model's actual capability.
- Enter sends; Shift+Enter inserts a newline.
- Auto-grow the prompt editor as text is entered, capped at a readable maximum height with internal scrolling beyond that point. Keep Send compact, fixed-size, and top-aligned so it never stretches with the editor.

### Assistant response rendering

- Render assistant output as structured browser content, not as plain text with Markdown/ASCII approximations. A Markdown table must become a semantic HTML table with readable cells and responsive horizontal overflow where needed; headings, paragraphs, ordered/unordered lists, emphasis, links, blockquotes, inline code, and fenced code blocks must also render correctly.
- **Selected and implemented:** locally vendored markdown-it 14.3.1 (MIT) plus DOMPurify 3.4.17 (Apache-2.0 / MPL-2.0). Keep both pinned and served from the local API; do not introduce CDN/runtime network dependencies.
- Configure markdown-it with raw HTML and Markdown images disabled. Sanitize generated HTML with an explicit tag/attribute allowlist before inserting a DOM fragment; reject unsafe URL schemes and isolate external links. If parsing or sanitization is unavailable, fall back to literal text.
- Keep Markdown rendering isolated in `vramd/web/markdown-renderer.js`; do not introduce a frontend framework. Preserve raw Markdown in chat history and API requests. Coalesce streaming DOM updates and flush final, cancelled, and interrupted content.
- Apply the same rendering path to completed messages, restored conversation/history content, and incrementally streamed assistant output. Streaming must remain readable while Markdown constructs are incomplete and settle into the correct final structure when generation completes.
- Preserve the original Markdown text in chat history and API requests; rendering must not rewrite the model output or user-authored prompt text. Keep user messages and multimodal image attachments correct.
- Browser acceptance must include a known Markdown fixture containing a table, headings, lists, emphasis, a link, inline/fenced code, and blockquote; verify semantic DOM elements, readable table layout, streaming completion, history restoration, and rejection/neutralization of unsafe HTML/URLs. Include a plain-text/ASCII table case to ensure it is not falsely treated as a Markdown table.
### Global top bar controls

The persistent top bar should retain two clearly separated status/control columns, each with its own label, current value, and action beneath it. The intended structure is:

| Application | Active mode |
| --- | --- |
| Running | Current model/mode name |
| Application action button | Active-mode action button |

Place **Restart Application** under the Application column and **Unload** under the Active mode column when a model is loaded. Restart must confirm intent and safely handle active work; Unload must use the existing lifecycle API and reflect the real transition. Keep status text and controls visually associated with their respective columns.

**Implementation note:** the top-bar two-column layout and guarded Unload action are implemented. Unload is hidden without an active model and disabled while requests are queued/running. Restart is deliberately disabled: the current application exposes no process-supervisor/restart contract, and reloading the browser or restarting only the manager would falsely claim to restart the application. A safe process-level restart requires an explicit supervisor contract and lifecycle design.

### Queue workspace

**Completed and browser-accepted.** The user confirmed the drawer's appearance and behavior; local validation passed `node --check vramd/web/app.js` and the focused dashboard/API suite (**144 passed**).

- The top-bar Queue control opens a right-side pane with a backdrop, close button, Escape handling, and responsive sizing.
- The pane reuses the existing polled request snapshots and request renderer. It prioritizes all queued/running requests, then shows the 10 most recent terminal requests; full paginated history remains in Monitoring.
- Cancel, Retry, and Continue reuse the same request-list handlers and existing /v1/requests/{id} APIs. No second queue, local request state, or new backend endpoint was introduced.
- The drawer is refreshed from the same /v1/requests and /v1/queue polling cycle as Monitoring and the top-bar counts.

### Implementation order and acceptance

1. **Completed:** inspected the active configuration schema, backend validation, memory-budget calculation, estimator, and GPU placement path; documented the effective constraints in CONFIGURATION.md.
2. **Verified:** correct Settings ranges/options, expose the estimate multiplier and effective VRAM budget, and provide explicit session-only Apply feedback. The complete local Python suite passed **472 tests** on commit `0957b5a`; this result predates the model-load progress changes below.
3. **Verified by focused tests; terminal-state visual fix implemented:** Register remains metadata-only and Load remains the explicit worker lifecycle action. Backend-derived queued, resource preparation, worker start, model readiness wait, retained-worker wake, ready, and failure stages are exposed through a lock-independent pollable API snapshot. The dashboard now removes the animated processing indicator for completed/ready and failed terminal states while retaining it for active stages. The user previously ran the focused API/dashboard/lifecycle suite: **199 passed in 63.46s** on commit `6dc47f8`; the latest Monitoring/API focused run passed **140 tests**. Terminal-state fix commits `402cfe9` and `43db9d4`; local validation of this fix is pending. Browser acceptance remains pending; no model was loaded as part of this source change.
4. **Implemented; local validation pending:** model action feedback now scrolls into view. Load, inspect, and estimate focus the model-details message panel; successful/failed model actions that use the global notice also scroll that message into view. This is smooth scrolling rather than forced keyboard focus, and will remain useful when model actions move into submenus. Regression coverage added.
5. **Source implemented; automated validation pending:** preserve the selected Monitoring request-detail identity and expanded native `<details>` panel across background request-list refreshes. The UI now retains the selected request ID, restores only that panel after rendering, and closes it only when the user closes it or selects another request. A focused regression test was added.
6. **Completed and browser-accepted:** safe structured Markdown rendering for assistant output, including streaming and restored history. The standalone headless Chrome fixture passed all **17 checks**, including semantic tables, Markdown elements, stream completion, and unsafe HTML/URL handling. Preserve the local-only vendored dependencies and sanitizer policy.
7. **Partially browser-accepted; composer sizing refinement added:** the model selector sits in the bottom composer toolbar beside Tools; Thinking remains visible and is disabled with an explanation when unsupported; Enter submits and Shift+Enter inserts a newline. Browser checks confirmed these behaviours. User feedback identified that the prompt did not auto-grow and Send stretched with manual resizing; the follow-up now auto-grows the prompt to a capped height and keeps Send compact and fixed-size. Focused validation and a second browser check are pending.
8. **Partially implemented; local validation pending:** two-column top-bar status/control layout and guarded active-model Unload action are implemented. Restart remains disabled pending an application-supervisor contract; see the implementation note above.
9. **Source implemented; local validation pending:** add the right-side Queue pane using the existing request polling, renderer, and Cancel/Retry/Continue API actions.

Acceptance requires focused automated tests and JavaScript syntax checks, followed by browser acceptance for state transitions, polling, keyboard behavior, responsive layout, and failure paths. Hardware/model-load validation is separate and must not be inferred from mock/source tests. Model-load progress API tests use mocks; no model load or GPU inference is required.



## Priority 7 — Persistent conversations and chat history

**Approved architecture:** conversation persistence is a separate application service under `vramd/db/`, backed by the Python standard-library SQLite module. Runtime data remains outside the source tree at `~/.local/share/vramd/` by default. The database path is configurable independently of the model registry.

The conversation store owns stable conversation IDs, titles, timestamps, ordered messages and optional scheduler request associations. Scheduler request history remains temporary execution/diagnostic state and must never be the source of truth for chat history.

**SQLite conversation storage, managed image storage/transport, conversation CRUD, multimodal turn submission, and startup reconciliation are implemented; the API-focused changes have local test evidence:**

- Added a versioned SQLite schema for stable conversations, ordered messages, managed attachment metadata, transactional writes, foreign-key cleanup, WAL journaling, and schema migration.
- Added conversation create/list/read/rename/delete, ordered message append, scheduler request association, and client-message idempotency.
- Added bounded JPEG/PNG/WebP attachment upload, read, and deletion routes. Stored message content uses conversation-scoped attachment references; binary data and inline base64 are not stored in SQLite.
- Added multimodal turn submission that validates attachment ownership and stored metadata, resolves durable image files into the inference message format, and restores prior image references in later turns.
- Added startup reconciliation for queued/running, terminal, and orphaned turns. The manager skips reconciliation when a lightweight API integration has no conversation database.
- Added focused tests for restart persistence, ordering, idempotency, CRUD, attachment integrity/ownership, HTTP transport, multimodal history resolution, turn outcomes, and startup reconciliation.
- On 2026-12-07, the user locally validated the conversation/API/attachment suites: **158 passed in 78.41s**. The user subsequently pulled the failed/cancelled-turn context fix and passed `node --check vramd/web/app.js` plus the Node streaming (**3**), Markdown renderer (**2**), and request-history (**9**) suites (**14 Node tests total**).

**Current implementation: browser persistence bridge and sidebar history are committed; local acceptance is pending.**

- The existing `/v1/chat/completions` path now accepts persistent conversation metadata for both SSE text turns and non-streaming multimodal turns. The API stores the user message before inference, associates the manager request ID when available, and stores the assistant result or failure/cancellation outcome. Replayed client message IDs are rejected to avoid accidental duplicate inference.
- The Chat composer now creates conversations lazily, uploads selected images to managed attachment storage, and sends durable attachment references alongside the existing inference payload. Text-only turns continue to use SSE; image-bearing turns retain the existing non-streaming multimodal path.
- The sidebar now loads saved conversations, restores text and managed images, and supports rename and deletion. Deleting a conversation also removes its managed attachments through the existing API.

**Remaining acceptance and hardening stages:**

1. Run the focused API, conversation, JavaScript syntax, and compile checks for this integration; correct any regressions before treating the UI work as validated.
2. Exercise browser workflows for new chat, multi-turn continuation, refresh/reopen, rename/delete, image upload/restore, failed/cancelled turns, and retry behavior.
3. Add automated browser-level coverage for the persistent composer/sidebar flows where the existing test infrastructure permits.
4. Verify interrupted, failed and cancelled turns remain intelligible, and retries do not duplicate user messages. The composer now retains a submitted user message in memory after a failed/cancelled turn so the next prompt context stays aligned with the saved transcript. Restoration is staged and race-safe, with a source regression test and focused local validation; browser behavior remains unverified.

Do not merge scheduler history into the conversation database or remove existing Monitoring request diagnostics. No model load or GPU inference is required for this priority.


## Priority 8 — Local document Library foundation

**Implemented; focused local validation passed; browser acceptance pending.**

- Added a lazy-managed local Library store with private filesystem permissions,
  a separate SQLite metadata database, generated opaque storage keys, bounded
  uploads, supported-type validation, and SHA-256 verification on read.
- Initial formats: UTF-8 TXT/Markdown and PDF, maximum 10 MiB per file.
- Added API operations to upload, list, inspect metadata, retrieve verified
  original bytes, and delete documents.
- Added a browser workspace for upload, listing, TXT/Markdown preview,
  download and deletion.
- Documents are not parsed, indexed, embedded, retrieved or sent to inference.
  These remain separate future capabilities with their own permission and
  context-management design.

**Next acceptance batch:** validate the latest frontend concurrency guard with
`tests/test_library.py`, `compileall`, and `node --check vramd/web/app.js`, then
include the broader conversation/API regression suites and configuration
validation in the consolidated non-model test run. Browser acceptance should
cover multi-file partial failure/retry, refresh during Load more, upload, preview,
download, delete, rejected file types/oversized files, pagination beyond 50
files, and authenticated access. No model loading or GPU inference is needed.


### Persistent configuration management

- **Backend foundation implemented; local validation pending:** a user-level
  override file is loaded after the base TOML configuration and before
  environment overrides. An explicit API endpoint saves validated settings
  atomically without changing the repository's `config/default.toml`.
- The existing runtime PATCH remains session-only. Persistent saves explicitly
  require an application restart and exclude internal identity and secret
  credential-path fields.
- **Implemented:** the advanced Settings panel now separates session Apply
  from Save for future launches and reports that restart is required.
- **Implemented:** per-setting reset removes only the selected user override,
  preserves unrelated overrides, and deletes the private override file when its
  final entry is removed. The reset endpoint validates field names, reports
  whether a restart is required, and falls back to the base TOML values without
  editing the TOML file. Advanced Settings exposes a reset action only beside
  fields that currently have a saved override, including session-editable fields
  that were explicitly saved for future launches.
- **Remaining acceptance:** run the focused core/API/dashboard tests, verify
  persistent save/reset across an application restart, and exercise the
  Settings controls in the browser. Local validation is pending.
