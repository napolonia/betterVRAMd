# Roadmap

This is the active work list. Historical work belongs in DEVELOPMENT_LOG.md; speculative ideas belong in FUTURE_IDEAS.md.

## Completed — local Commander checkout synchronization

- The local `vmm-sleep-wake` branch was safely fast-forwarded to the remote documentation/archive history at `e29911b`.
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

The implementation and mock tests exist, but the latest feature slice has no recorded test pass or browser validation.

Next:
1. Run the focused API, media, manager, worker IPC, and browser parser tests when testing is authorized, including the new request-scoped disconnect-cancellation regression.
2. Run the full Python suite and Node mock tests.
3. Validate browser text streaming, cancellation, image attachment validation, image-only turns, and mixed text/image ordering.
4. Keep model/GPU image inference as a separate approval-gated test.

## Priority 2 — Complete the supplementary MMProj estimate validation

The llama-fit-params estimate-only output and Python parser are implemented on both branches. The main-model breakdown and aggregate MMProj per-device totals must remain distinct. Python mock coverage now includes normal parsing, CPU-only placement, unknown/missing projector rows, unavailable inputs/helper, timeout, process-start failure, nonzero exit, and the estimate-only argument contract. These tests are authored but not executed.

Next:
1. Run the authored Python mock tests.
2. Build llama-fit-params on the current llama.cpp branch.
3. Run an estimate-only Qwen3.5 + mmproj invocation; do not start a server or load weights.
4. Verify CPU-only placement parity and that missing projector rows remain unknown, not zero.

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
