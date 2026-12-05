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

The latest implementation slice has passed its focused and full mock-test suites. The request-scoped SSE disconnect regression exercises the race where the client disconnects before the manager reports the request ID. Browser acceptance and live model/GPU behavior remain separate.

Completed validation:
1. Focused API, media, manager, worker IPC, CLI streaming, and dashboard tests: 169 passed.
2. Full Python suite: 366 passed.
3. Node SSE parser tests and all 5 request-history tests passed; Python compileall and browser JavaScript syntax checks passed.

Remaining:
1. Validate browser text streaming, cancellation, image attachment validation, image-only turns, and mixed text/image ordering.
2. Keep model/GPU image inference and live CUDA cancellation as separate approval-gated tests.

## Completed — supplementary MMProj estimate validation

- Safely fast-forwarded the custom llama.cpp checkout to `02a63f3`, built `llama-fit-params` with CUDA 12.6 / SM 6.1, and pushed the CPU-placement fix as `1c6ef85`.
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

Validate the latest dashboard changes in the user's browser, including:

- Inspect and Estimate progress/error feedback.
- Projector association visibility and editing.
- Load, wake, switch, recover, and unload confirmations/state labels.
- Inspect/Estimate in-button progress, inline errors, and result-panel scrolling are implemented; validate them in the browser.
- Projector path visibility and worker launch logging of model/mmproj paths are implemented; validate the displayed paths and logs.
- Request history pagination and queue diagnostics.
- Text streaming cancellation and local image attachment controls.

No model needs to be loaded for purely static UI validation. Keep live inference checks separate.

## Deferred

- Image-bearing SSE: wait until the non-streaming image path, cancellation, projector capability, and lifecycle behavior are tested.
- Audio/video input and transcription: require separate transport, model-capability, and resource-accounting design.
- Remote image URLs, tool/function calling, and full OpenAI API parity.
- MTMD-native VMM backup/restore: current correctness strategy destroys and reloads MTMD on wake.


## Priority 6 — Separate model-provided thinking from the final answer

Add explicit support for models that emit a distinct reasoning/thinking channel, so users can distinguish a model's intermediate, model-provided thinking output from its user-facing answer. Include a user-controlled Thinking toggle for models whose reasoning mode can be enabled or disabled.

Requirements:
1. Inspect the custom llama.cpp server's supported reasoning formats and streaming representation for the target model families; do not assume every model emits a thinking channel.
2. Detect and expose model/template capability to use a distinct thinking channel and, separately, whether that mode can be switched on/off per request.
3. Provide a chat-level **Thinking** toggle for models that support switching modes. When enabled, request the model's supported thinking/reasoning mode; when disabled, request its ordinary non-thinking mode.
4. The toggle must be capability-aware: hide or disable it when the selected model/template cannot switch modes. Do not present a UI-only hide/show control as though it changes model behavior.
5. Define and document the default toggle state, persist the user's preference appropriately, and ensure the selected mode is actually passed through the API, manager, worker IPC, and llama.cpp request/template configuration.
6. Preserve channel/type metadata through worker IPC, manager callbacks, SSE events, and browser chat rather than flattening all generated text into one string.
7. Render thinking separately from the final answer in chat, preferably in a collapsible section with clear labels and independent streaming updates.
8. With Thinking disabled, do not request or display a reasoning channel; retain ordinary output behavior. With Thinking enabled, display only reasoning explicitly emitted by the selected model/template.
9. For models or templates without an explicit thinking channel, keep ordinary output unchanged and show no fabricated thinking section or non-functional toggle.
10. Persist and restore thinking and final-answer segments separately in conversation history, while keeping API compatibility and a deliberate policy for whether reasoning content is exposed to API clients.
11. Ensure cancellation applies to the whole inference request, including while thinking is being emitted, and that partial thinking/final content is handled consistently on cancellation or failure.
12. Add mock/parser tests for thinking-only, answer-only, thinking-then-answer, chunk boundaries across channel transitions, malformed/unclosed markers, cancellation mid-thinking, no reasoning support, toggle enabled/disabled request mapping, unsupported-toggle behavior, and preference persistence.

This feature means displaying only content explicitly emitted by the selected model/template as its reasoning channel. It does not expose hidden internal reasoning that the model/backend does not provide.
