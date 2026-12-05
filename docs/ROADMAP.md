# Roadmap

This is the active work list. Historical work belongs in DEVELOPMENT_LOG.md; speculative ideas belong in FUTURE_IDEAS.md.

## Priority 0 — Reconcile the local checkout and finish legacy migration

The Commander checkout is on local HEAD b14ebdd and contains uncommitted documentation, configuration, lifecycle, worker, and dashboard changes. The reviewed GitHub source baseline is 43b9628.

Next:
1. Preserve and inspect all local diffs; do not reset or overwrite them.
2. Reconcile the local dashboard/projector/logging changes and the local API-enabled default with the remote branch, explicitly deciding whether the API default should remain opt-in.
3. Reconcile the local additions to PROJECT_DEV, PROJECT_ROADMAP, and PROJECT_MEMORY_FUTURE into DEVELOPMENT_LOG, ROADMAP, FUTURE_IDEAS, and DEVELOPMENT_STATUS.
4. Only after that reconciliation, move every root-level PROJECT_*.txt file intact into docs/legacy/ and remove the root-level copies.
5. Update README and docs/README.md to identify docs/legacy as historical archive only.

Do not archive dirty local files before their unique changes have been preserved.

## Priority 1 — Reconcile and validate the latest application feature slice

The current betterVRAMd branch contains:

- Text SSE streaming for the HTTP API and browser chat.
- Cooperative cancellation through the worker's independent IPC control channel.
- Bounded API image input and local browser image attachments.
- Image-bearing conversations use non-streaming inference; text-only conversations use SSE.

The implementation and mock tests exist, but the latest feature slice has no recorded test pass or browser validation.

Next:
1. Run the focused API, media, manager, worker IPC, and browser parser tests when testing is authorized.
2. Run the full Python suite and Node mock tests.
3. Validate browser text streaming, cancellation, image attachment validation, image-only turns, and mixed text/image ordering.
4. Keep model/GPU image inference as a separate approval-gated test.

## Priority 2 — Complete the supplementary MMProj estimate validation

The llama-fit-params estimate-only output and Python parser are implemented on both branches. The main-model breakdown and aggregate MMProj per-device totals must remain distinct.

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
- Inspect/Estimate in-button progress, inline errors, and result-panel scrolling.
- Projector path visibility and worker launch logging of model/mmproj paths.
- Request history pagination and queue diagnostics.
- Text streaming cancellation and local image attachment controls.

No model needs to be loaded for purely static UI validation. Keep live inference checks separate.

## Deferred

- Image-bearing SSE: wait until the non-streaming image path, cancellation, projector capability, and lifecycle behavior are tested.
- Audio/video input and transcription: require separate transport, model-capability, and resource-accounting design.
- Remote image URLs, tool/function calling, and full OpenAI API parity.
- MTMD-native VMM backup/restore: current correctness strategy destroys and reloads MTMD on wake.
