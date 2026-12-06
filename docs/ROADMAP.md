# Roadmap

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
9. The latest recorded targeted validation after the dashboard/API changes includes 104 passing targeted dashboard/API/projector tests, 97 passing API-server tests, 4 dashboard-feedback tests, and 9 Node request-history tests. These targeted results do not replace a full-suite rerun on the latest source commit.

These checks establish source, mock, browser, build, and estimate behavior only where explicitly stated. They do not imply live Thinking behavior, live SSE completion, live image inference, or complete multimodal SLEEP/WAKE acceptance.

## Priority 1 — Live inference acceptance: streaming, cancellation, and Thinking

<badge color="warning">Pending live-model validation</badge>

The source path and automated/browser mock coverage are implemented. Validate the real worker/model path when the local environment is available and the user has authorized model/GPU testing.

1. Run a normal text chat through the managed worker and confirm the final answer is returned.
2. Verify live text SSE completion and browser incremental rendering against the real inference backend.
3. Cancel a queued request and an active generation. Confirm the active request is cancelled through its request ID without killing the worker or unloading the model.
4. Disconnect an SSE client and confirm only the request owned by that stream is cancelled.
5. With a genuinely switchable chat template, verify Thinking off/on changes the rendered prompt and model behavior; verify a fixed-reasoning template exposes reasoning without a non-functional toggle.
6. Verify reasoning and final-answer separation for streaming and non-streaming responses, history restoration, and cancellation during reasoning.
7. Record model, template, build, configuration, and observed results. Do not expose hidden/internal reasoning; display only an explicit model-emitted reasoning channel.

## Priority 2 — Multimodal inference and SLEEP/WAKE acceptance

<badge color="warning">Partially accepted; recovery validation pending</badge>

The coordinated MTMD teardown/reconstruction implementation exists. A Qwen3.5 + mmproj run observed SLEEP VRAM reclamation and WAKE allocation restoration, but image inference did not complete successfully after WAKE. The WSL GPU-PV/DXG interface subsequently became unhealthy.

After environment recovery and explicit authorization:

1. Verify image inference without a SLEEP/WAKE transition.
2. Capture worker/server logs to files.
3. Run one controlled multimodal SLEEP/WAKE cycle.
4. Confirm a valid image response after WAKE.
5. Repeat cycles and test insufficient-VRAM projector reconstruction, quarantine, and recovery.
6. Measure projector/MTMD release and reload separately from main-model VMM weight backup.

Do not mark multimodal SLEEP/WAKE accepted until post-WAKE image inference succeeds. Projector/MTMD allocations are currently destroyed and reconstructed from the mmproj file; they are not preserved through custom VMM.

## Priority 3 — Validate optional CUDA temporary-pool isolation

<badge color="warning">Source compiled; full validation pending</badge>

`GGML_CUDA_NO_POOL_VMM` selects the legacy temporary CUDA pool while retaining custom model-weight VMM. It must not be confused with `GGML_CUDA_NO_VMM`, which disables the model-weight VMM path.

After WSL GPU-PV/DXG recovery and explicit authorization:

1. Reconfigure and build the complete llama-server target with `GGML_CUDA_NO_POOL_VMM=ON` and `GGML_CUDA_NO_VMM=OFF`.
2. Run `test-cuda-vmm` and `test-cuda-vmm-fault` where the device/runtime permits.
3. Verify ordinary temporary allocations use the legacy pool while model-weight SLEEP/WAKE still releases/restores VRAM.
4. Record the exact CMake configuration, build result, and runtime evidence.

The production CUDA objects previously compiled and the fault test linked under this option, but the test execution blocked in uninterruptible WSL DXG I/O. No runtime pass is claimed.

## Priority 4 — Finish remaining dashboard and operational acceptance

<badge color="warning">Mock acceptance mostly complete</badge>

Completed in headless Chrome with a mock API:

- Inspect/Estimate progress and result panels.
- Image preview/removal and synthetic image request construction.
- Synthetic SSE rendering and cancellation UI.
- Projector association set, clear-to-null, and prompt cancellation.
- Projector editing disabled for loaded, retained-worker, and cached-mapping states.
- Load/unload mock transitions and projector-control re-enablement after unload.
- Request-history pagination, stable ordering, no duplicates, and final-page behavior.
- Thinking capability gating, per-model preference persistence, request propagation, and separate reasoning/final rendering.

Remaining:

1. Validate projector association persistence and compatibility against an actual mmproj registration.
2. Validate wake, switch, and recover confirmations/state labels against the real API and worker lifecycle.
3. Validate queue diagnostics and status refresh under real queued/running requests.
4. Re-run the complete Python and Node suites after the latest dashboard/API changes; the 410-pass full-suite result predates the final projector/pagination commits.

No model/GPU activity is required for the remaining mock-only checks. Keep real lifecycle and inference acceptance separate.

## Deferred / explicitly out of current scope

- Image-bearing SSE. Keep image requests on the non-streaming path until image inference, cancellation, projector capability, and lifecycle behavior are accepted.
- Audio/video input and transcription; these need separate transport, model-capability, and resource-accounting design.
- Remote image URLs, tool/function calling, and full OpenAI API parity.
- MTMD-native VMM backup/restore. The current correctness strategy destroys and reloads MTMD on WAKE.
- Simultaneous inference with multiple models awake. The current contract is one awake model with retained sleeping workers; revisit only as a separately scoped architectural feature.

Future exploratory concepts belong in FUTURE_IDEAS.md, not in the active implementation checklist.
