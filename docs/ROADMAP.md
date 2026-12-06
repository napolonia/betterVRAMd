# Roadmap

This is the active work list. Historical work belongs in DEVELOPMENT_LOG.md; speculative ideas belong in FUTURE_IDEAS.md.

## Completed — local Commander checkout synchronization

- The local `vmm-sleep-wake` branch was safely fast-forwarded to the documentation/archive history at `e29911b`, then to the current branch head `c82736d`.
- All eight pre-sync local modifications remain preserved in a named Git stash and in `/tmp/betterVRAMd-pre-sync-b14ebdd.patch`.
- The three local legacy-document edits were reconciled into canonical docs; the stale root-level copies were removed by the fast-forward and the archived files are present under `docs/legacy/`.
- The local `api.enabled = true` preference remains a local-only override. The committed default remains `false`.
- No tests, builds, model loads, inference, or GPU operations were run for synchronization.

## Priority 1 — Reconcile and validate the latest application feature slice

The current betterVRAMd branch contains:

- Text SSE streaming for the HTTP API and browser chat.
- Cooperative cancellation through the worker's independent IPC control channel; SSE disconnect cancellation is scoped to the originating request ID.
- Bounded API image input and local browser image attachments.
- Image-bearing conversations use non-streaming inference; text-only conversations use SSE.

The latest implementation slice has passed its focused and full mock-test suites and a headless-browser UI smoke test. The request-scoped SSE disconnect regression exercises the race where the client disconnects before the manager reports the request ID. Live model/GPU behavior remains separate.

Completed validation:
1. Focused API, media, manager, worker IPC, CLI streaming, and dashboard tests: 170 passed.
2. Full Python suite: 367 passed.
3. Node SSE parser tests and all 5 request-history tests passed; Python compileall and browser JavaScript syntax checks passed.
4. Headless Chrome verified asset delivery, Inspect/Estimate result panels, image preview/removal, mixed and image-only request payloads, and synthetic SSE streaming/cancellation. The streaming helper asset allowlist defect found during this check was fixed in `b0fe081`.

Remaining:
1. Keep live backend streaming, worker cancellation, model inference, and GPU image inference as separate approval-gated acceptance tests.

## Completed — supplementary MMProj estimate validation

- Safely fast-forwarded the custom llama.cpp checkout to `02a63f3`, built `llama-fit-params` with CUDA 12.6 / SM 6.1, and pushed the CPU-placement fix as `1c6ef85` (validation docs at `32d2944`).
- The fit-params tool now accepts `--no-kv-unified`, matching the managed worker's context arguments. CPU-backed MTMD memory entries (including null CPU compute-device keys) are normalized and aggregated as Host rather than dereferencing a null device.
- Estimate-only Qwen3.5 + BF16 mmproj invocations succeeded at 8 GPU layers and zero GPU layers. The Python estimator consumed both outputs.
- Zero GPU layers reports projector memory as Host (867 MiB) and projector VRAM as 0 MiB. Main-model model weights are Host-resident, but the estimate still includes 1,002 MiB CUDA compute memory; zero GPU layers must not be interpreted as zero total VRAM use.
- All 13 `tests/test_llama_estimator.py` tests passed, including missing projector rows remaining unknown rather than zero.
- No llama-server was started and no model tensor weights or inference were loaded.

## Priority 3 — Validate the optional CUDA pool VMM isolation build

GGML_CUDA_NO_POOL_VMM selects the legacy temporary CUDA pool while retaining custom model-weight VMM.

Next, after WSL GPU-PV recovery and explicit authorization:
1. Reconfigure/build the complete llama-server target with GGML_CUDA_NO_POOL_VMM=ON and GGML_CUDA_NO_VMM=OFF.
2. Run test-cuda-vmm and test-cuda-vmm-fault where the device/runtime permits.
3. Verify ordinary temporary allocations use the legacy pool while model-weight SLEEP/WAKE still releases/restores VRAM.
4. Do not use the broad GGML_CUDA_NO_VMM option as a substitute; it disables the custom weight VMM path too.

## Priority 4 — Complete multimodal SLEEP/WAKE hardware acceptance

The coordinated MTMD teardown/reconstruction implementation is present. A Qwen3.5 + mmproj test observed SLEEP VRAM reclamation and WAKE allocation restoration, but the first image response was empty and the post-WAKE image request did not complete. WSL GPU-PV/DXG then became unhealthy.

Next, only after environment recovery and explicit authorization:
1. Verify ordinary text inference and image inference without sleep.
2. Capture worker logs to files.
3. Run one controlled multimodal SLEEP/WAKE cycle.
4. Confirm image inference succeeds after WAKE.
5. Repeat cycles and test insufficient-VRAM projector reconstruction/quarantine.
6. Measure projector/MTMD release and reload separately from main-model VMM weight backup.

Do not call multimodal SLEEP/WAKE hardware-accepted until post-WAKE image inference succeeds.

## Priority 5 — Browser and dashboard acceptance

Completed browser smoke checks using headless Chrome 158 and the running API service, without loading model weights:

- Dashboard connected successfully; both registered models and runtime/resource panels rendered.
- Inspect and Estimate actions showed progress labels and populated the model-details panel. The Estimate action completed the initial resource estimate and supplementary llama-fit-params no-allocation estimate.
- Local image selection produced a preview; removal cleared the attachment state.
- Synthetic chat transport verified mixed text-plus-image ordering and image-only payloads both use the non-streaming request path.
- Synthetic SSE transport verified incremental text rendering, visible cancellation control, partial output preservation, and restoration of controls after cancellation.
- All dashboard CSS/JavaScript assets returned HTTP 200. This uncovered a missing `/assets/streaming.js` entry in the public static GET allowlist; the route and regression test were added in commit `b0fe081`.

Remaining:

- Headless Chrome mock-API acceptance verified projector association set/clear and prompt cancellation; cached-only mappings keep projector editing disabled; request-history pagination across 50 + 5 records preserves stable ordering. A separate mock load/unload transition check verified projector controls disable while loaded and re-enable after unload.
- Validate projector association persistence and compatibility against a real mmproj association.
- Validate wake, switch, and recover confirmations/state labels, plus queue diagnostics. Mock load/unload controls are covered; real lifecycle behavior remains subject to live acceptance.
- Live backend streaming, actual worker cancellation, and image inference remain separate model/runtime acceptance tests.

No model was loaded for the browser checks. The synthetic transport checks exercise browser behavior, not actual inference completion.

## Deferred

- Image-bearing SSE: wait until the non-streaming image path, cancellation, projector capability, and lifecycle behavior are tested.
- Audio/video input and transcription: require separate transport, model-capability, and resource-accounting design.
- Remote image URLs, tool/function calling, and full OpenAI API parity.
- MTMD-native VMM backup/restore: current correctness strategy destroys and reloads MTMD on wake.


## Priority 6 — Separate model-provided thinking from the final answer

<badge color="success">Automated validation passed; live acceptance pending</badge>

The implementation now covers the full source path for explicit model-emitted reasoning channels and a capability-aware per-request Thinking toggle.

### Implemented

- Custom llama.cpp detects and reports two independent capabilities: whether the chat template/parser can emit a distinct reasoning channel, and whether enable_thinking genuinely changes the rendered prompt.
- Capabilities are cached at worker initialization and exposed through /props and private worker IPC. Reading them while sleeping does not wake the model.
- betterVRAMd persists capabilities per registered model and exposes them through model listings. The manager refreshes them after worker readiness.
- Explicit thinking=true/false is validated against the selected model's toggle capability and passed through scheduler, manager, backend, and llama.cpp chat_template_kwargs.enable_thinking. Context estimation uses the same template setting.
- A reasoning-capable but non-switchable template still has its explicit reasoning channel separated, but the UI does not show a toggle.
- HTTP streaming uses separate delta.reasoning_content and delta.content events. Non-streaming chat responses expose message.reasoning_content.
- Browser chat has a per-model saved preference, defaults to Thinking off, and displays only explicitly emitted reasoning in a collapsible section.
- Request results preserve reasoning and final text separately. Partial output is retained on cancellation/failure and can be restored from request history. Unsupported toggle requests are rejected before loading when capability metadata is known; if discovered after worker startup, the healthy worker is safely returned to sleep.

### Automated validation completed — 2026-12-06

- Full betterVRAMd Python suite: **410 passed**, including capability parsing/persistence, manager validation/propagation, request option validation, retries, cancellation snapshots, and API exposure.
- Node request-history and SSE parser suites: **11 passed**, including separate reasoning/answer deltas, interrupted reasoning restoration, and partial failed output restoration.
- Python compileall and dashboard JavaScript syntax checks passed.
- Custom llama-server built successfully with CUDA 12.6 / SM 6.1.
- `test-chat-template` built and passed switchable, fixed-mode, and non-reasoning capability detection cases. Test templates explicitly render `reasoning_content`, matching the parser-discovery contract.
- No model was loaded and no inference or live browser/GPU acceptance was performed.

### Browser UI acceptance completed — 2026-12-06

- Ran the real dashboard JavaScript in headless system Chrome against a mock API, without loading a model.
- Verified that switchable templates show the toggle while fixed-reasoning and non-reasoning templates hide it.
- Verified Thinking defaults off, preferences are isolated per model, and saved preferences survive a page reload.
- Submitted a mock chat request and verified the selected `thinking: true` value, separate rendering of explicit reasoning and final answer, and zero model-load API calls.
- This validates browser behavior and request construction only; it does not demonstrate a real template changing its prompt or actual model reasoning output.

### Remaining acceptance

1. With a genuinely switchable model/template, verify Thinking off/on changes actual prompt behavior and model-emitted reasoning is separated from final output.
2. Verify live streaming/non-streaming output, history restoration, and cancellation mid-thinking.
3. Keep live model/GPU acceptance separate from automated tests; no model was loaded or inference performed during this validation pass.

Only an explicit reasoning channel emitted by the selected model/template is displayed. Hidden internal reasoning is not exposed.
