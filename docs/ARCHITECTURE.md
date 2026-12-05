# betterVRAMd architecture

**Scope:** Python application and its integration boundary with the custom llama.cpp worker.

For CUDA VMM internals and server-side context reconstruction, see the separate llama.cpp project documentation.

## 1. Responsibility boundaries

### betterVRAMd

betterVRAMd owns:

- Persistent model registration and default-model selection.
- Model metadata inspection and compatibility preflight.
- Initial RAM/VRAM placement estimates and GPU-layer selection.
- Resource monitoring and configured memory budgets/reserves.
- Request scheduling, queue state, priorities, retries, and cancellation policy.
- Worker creation, readiness, lifecycle state, process ownership, and shutdown.
- The decision to wake, sleep, switch, or fully unload a model.
- CLI, application HTTP API, and browser dashboard.

### Custom llama.cpp fork

The fork owns:

- Actual model loading and inference.
- CUDA VMM-backed model-weight buffers and their physical VRAM mapping.
- Pageable-RAM backup and restore of eligible model weights.
- Context, KV, compute, output, and server-slot teardown/recreation.
- MTMD projector/context lifecycle.
- The private IPC dispatcher and the native operations it exposes.

betterVRAMd does not manipulate CUDA VMM allocations directly. It requests worker operations and validates their results.

## 2. Main application components

- VRAMDManager is the application coordinator. It owns configuration, the registry, scheduler, lifecycle controller, estimator, monitors, and resource-budget calculator.
- ModelRegistry persists model metadata and the default model. Registration is independent of model loading.
- ModelMetadataInspector reads GGUF metadata without starting an inference worker.
- ModelMemoryEstimator estimates model weights, KV cache, supported recurrent state, and auxiliary projector file-size headroom. It is conservative and does not model every runtime allocation.
- LlamaCppMemoryEstimator invokes llama-fit-params in estimate-only mode for supplementary backend memory information, including optional aggregate MMProj rows.
- ResourceBudgetCalculator converts current RAM/VRAM measurements and configured limits/reserves into admission budgets.
- LifecycleController coordinates model placement, worker reuse, SLEEP/WAKE, worker-pool retention, and full unload/recovery.
- InferenceScheduler tracks queued/running/terminal requests and cancellation state.
- WorkerProcess owns the llama.cpp subprocess and its process group.
- LlamaCppBackend and WorkerIPCClient implement the private worker command protocol.
- The optional HTTP API delegates to VRAMDManager. It does not create or control llama-server processes directly.
- The browser dashboard uses the application API; it is not a separate inference backend.

## 3. Model and worker lifecycle

### Registration

Registration validates and persists a GGUF path and optional mmproj association. It does not load weights, create a worker, or reserve VRAM.

Projector discovery uses the matching mmproj filename convention in the model directory. Ambiguous matches require an explicit path. The registry persists projector association separately from the main model.

### Initial load and inference

1. Resolve the requested or default registered model.
2. If another model is awake, put it to sleep when eligible, or fully unload it when it cannot be retained.
3. Inspect metadata and perform RAM/VRAM admission.
4. Select a feasible GPU-layer placement.
5. Start the model's worker and wait for its private ready event.
6. Execute inference through the manager-owned lifecycle.
7. After successful request cleanup, request SLEEP 2.0 for eligible GPU placements.

The manager, not llama.cpp's automatic idle policy, decides when SLEEP and WAKE occur. The custom worker is launched with native idle sleep disabled.

### Switching and retained workers

The lifecycle controller supports one active awake model at a time and a configurable pool of retained sleeping workers. A model switch sleeps the previous eligible worker before measuring resources for the next model. A subsequent request can wake that model's existing worker instead of loading it from storage again.

Only confirmed, non-quarantined sleeping workers are eligible for least-recently-used retention eviction. Active, starting, failed, or ambiguous workers must not be selected for eviction. CPU-only placements have no VMM-backed GPU weights and are unloaded rather than retained through SLEEP 2.0.

A failed sleep or wake is not treated as a successful transition. The worker is quarantined and the lifecycle falls back to full worker unload/reload. A failed process shutdown must retain process and model-mapping ownership until exit is confirmed.

## 4. Memory policy

The Python estimator is an admission aid, not a prediction of exact runtime allocation.

It currently accounts for:

- GGUF tensor placement and selected GPU layers.
- F16 KV-cache estimates using the supported metadata layouts.
- Supported Qwen3.5 recurrent-state estimates.
- A conservative auxiliary projector file-size allowance.
- Configured RAM/VRAM limits, minimum-free VRAM, and system RAM reserve.

The estimator explicitly warns that compute buffers, graph/workspace allocations, and other runtime overhead are not fully represented.

The optional llama-fit-params estimate is supplementary. It reports the main-model breakdown and aggregate MMProj per-device totals when available. It must not replace the primary conservative admission estimate or runtime checks. Missing projector rows are unknown, not zero.

The llama.cpp worker performs authoritative runtime allocation checks during retained wake. A preflight cannot guarantee that memory will remain available until allocation.

## 5. Private worker boundary

The worker is a separately owned process. betterVRAMd creates connected AF_UNIX stream socketpairs and passes the child descriptors to the worker. One channel carries framed command/response messages and stream events; an independent control channel carries request-ID cancellation signals.

The worker does not need a TCP listener for managed operation. This private channel is separate from the optional public betterVRAMd HTTP API.

The command channel is single-flight: one command is outstanding at a time. Text completion can stream correlated chunks. Cancellation does not close the inference channel; it uses the independent control channel. A protocol/transport timeout makes worker state uncertain and triggers quarantine/full cleanup.

See [worker-ipc.md](worker-ipc.md) for the protocol contract.

## 6. Multimodal model lifecycle

A main GGUF and its associated mmproj form one logical model.

The current llama.cpp retained-sleep strategy is coordinated teardown/reconstruction:

- Before sleep, slot-local multimodal batches, TTS/audio/realtime state, and the MTMD context are destroyed while their owning contexts are valid.
- Main-model eligible CUDA weights use the VMM backup/unmap transaction.
- On wake, the main model/context is restored first, then MTMD is reinitialized from the original mmproj path.
- The worker is not reported awake until both the main context and MTMD state are reconstructed.

Projector and MTMD auxiliary weights are released on sleep and reloaded from the projector file on wake. They are not currently backed up through the custom VMM weight-buffer mechanism. This implementation has partial hardware evidence but is not yet accepted end-to-end: post-WAKE image inference has not been successfully demonstrated.

## 7. API and browser boundaries

The optional application API provides model/resource inspection, registration, projector association, load/unload, configuration, queue/history, retry/cancellation, synchronous completions, text SSE streaming, and bounded non-streaming image input.

Browser chat supports incremental SSE for text-only conversations. Image-bearing conversations use the non-streaming chat route. Local JPEG/PNG/WebP attachments are previewed in the page and sent as bounded base64 data URLs; the API validates and stages them as temporary files. Raw image bytes are not retained in scheduler history. Image-bearing history cannot be restored after a page reload because the payload bytes are intentionally not persisted.

Remote image URLs, image streaming, audio/video input, and tool/function calling are not part of the current application API slice.

## 8. Safety invariants

- Registration never implies loading.
- A worker is the sole owner of its model/context/CUDA resources.
- Do not release a RAM model mapping while its worker process group may still be alive.
- Do not clear worker/model ownership after an unconfirmed shutdown.
- Never mark a worker awake before all required restoration and context reconstruction succeeds.
- Do not bypass resource budgets or reserves with a compatibility force option.
- Do not silently drop unsupported image content or claim a text-only fallback succeeded.
- Treat uncertain sleep/wake state as quarantined; recover through full worker teardown.
- Distinguish source implementation, mock verification, build verification, runtime verification, and hardware acceptance.
