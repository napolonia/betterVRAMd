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
6. **Passed:** streaming and non-streaming responses separated reasoning from the final answer; reloading the dashboard and using Continue restored the conversation, reasoning, answer, and model. Cancellation during Thinking preserved partial reasoning.
7. **Passed:** Python full suite **419 passed**, Node request-history/SSE suites **11 passed**, compileall and JavaScript syntax checks passed.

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

**Still required:**

1. Trigger an actual projector reconstruction failure after WAKE and verify worker quarantine plus full-unload recovery after restoring the projector/budget.
2. Measure projector/MTMD release and reconstruction separately from main-model VMM weight backup.
3. Repeat under the optional CUDA temporary-pool configuration only after its separate Priority 3 build/runtime validation.

Observed on the tested GTX 1050 configuration: approximately 2,477 MiB device memory while the model/projector worker was awake with 15 GPU layers, approximately 45 MiB while retained sleeping, and 0 MiB after explicit unload. These are device-wide samples, not per-allocation accounting. Projector/MTMD allocations are destroyed and reconstructed from the mmproj file on WAKE; they are not preserved through custom VMM.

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

## Priority 5 — Local-first WebUI application experience

<badge color="warning">Approved; first shell slice implemented, validation pending</badge>

The current dashboard is an operational console with embedded chat. The approved product direction is a cohesive, local-first AI workspace with chat-oriented navigation, dedicated management views, and a compact global operational summary. This is a product/UI initiative; it does not imply that conversation persistence, a file library, or model tool execution already exists.

**Constraints:** single-user local application; no accounts or SaaS infrastructure. The browser remains a client of the betterVRAMd API/manager and must not own worker processes or bypass lifecycle/resource controls. Keep everyday chat uncluttered and expose advanced controls in dedicated views.

**Implementation sequence:**

1. **Application shell and navigation (first slice):** implemented the persistent navigation and separate Chat, Models, Monitoring, and Settings views; retained the existing global connection/model/queue summary; added responsive navigation styling and a focused regression test. The test and browser acceptance remain unrun. Next, validate the shell and refine layout without changing API or inference semantics.
2. **Conversation management:** explicit conversation identity and persistence, New chat, browsable/reopenable history, and reliable continuation. Keep conversation history distinct from scheduler/request diagnostics.
3. **Library foundation:** local file registration and browsing, attachment to conversations, explicit type/size limits, retention and deletion behavior. Retrieval/indexing is a separate capability and must not be implied by file upload.
4. **Tools/plugins foundation:** permissioned catalog and configuration, followed by a separately designed model-to-tool execution contract with resource scheduling, SLEEP/WAKE coordination, cancellation, timeouts, and provenance. Do not expose nonfunctional mock integrations as available tools.
5. **Polish:** accessible keyboard navigation, responsive behavior, and consistent loading/empty/error states.

**Acceptance for the first slice:** all existing dashboard functions remain available; navigation switches views without losing active chat/request state; global status remains accurate; no model is loaded and no inference semantics are changed by the UI shell.

## Deferred / explicitly out of current scope

- Image-bearing SSE. Keep image requests on the non-streaming path until image inference, cancellation, projector capability, and lifecycle behavior are accepted.
- Audio/video input and transcription; these need separate transport, model-capability, and resource-accounting design.
- Remote image URLs, tool/function calling, and full OpenAI API parity. Tool execution is a later approved WebUI phase, not part of the first shell/navigation slice.
- MTMD-native VMM backup/restore. The current correctness strategy destroys and reloads MTMD on WAKE.
- Simultaneous inference with multiple models awake. The current contract is one awake model with retained sleeping workers; revisit only as a separately scoped architectural feature.

Future exploratory concepts belong in FUTURE_IDEAS.md, not in the active implementation checklist.
