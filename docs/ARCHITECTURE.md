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
- InferenceScheduler tracks queued/running/terminal requests and cancellation state. Request admission is synchronized separately from the long-held lifecycle/operation lock, so requests can enter the queue during active inference. The synchronous `run` path claims its own submitted request by ID, preventing concurrent higher-priority queue entries from stealing its execution slot.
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

See [worker-ipc.md](Context/IPC.md) for the protocol contract.

## 6. Multimodal model lifecycle

A main GGUF and its associated mmproj form one logical model.

The current llama.cpp retained-sleep strategy is coordinated teardown/reconstruction:

- Before sleep, slot-local multimodal batches, TTS/audio/realtime state, and the MTMD context are destroyed while their owning contexts are valid.
- Main-model eligible CUDA weights use the VMM backup/unmap transaction.
- On wake, the main model/context is restored first, then MTMD is reinitialized from the original mmproj path.
- The worker is not reported awake until both the main context and MTMD state are reconstructed.

Projector and MTMD auxiliary weights are released on sleep and reloaded from the projector file on wake. They are not currently backed up through the custom VMM weight-buffer mechanism. Live post-WAKE image inference has been demonstrated for the tested Qwen3.5 + BF16 mmproj pair. The llama-server now emits phase-labelled, device-wide memory snapshots around MTMD release, main-context release, main-model VMM unmap, main-model/context restoration, and MTMD reconstruction, plus MTMD teardown/reconstruction timings. These samples are diagnostic deltas, not allocation-level attribution; hardware validation under controlled GPU activity remains pending.

## 7. API and browser boundaries

The optional application API provides model/resource inspection, registration, projector association, load/unload, configuration, queue/history, retry/cancellation, synchronous completions, text SSE streaming, and bounded non-streaming image input.

Browser chat supports incremental SSE for text-only conversations. Image-bearing conversations use the non-streaming chat route. Local JPEG/PNG/WebP attachments are previewed in the page and sent as bounded base64 data URLs; the API validates and stages them as temporary files. Raw image bytes are not retained in scheduler history. Image-bearing history cannot be restored after a page reload because the payload bytes are intentionally not persisted.

Remote image URLs, image streaming, and audio/video input are not part of the current application API slice. Permissioned Tool/function calling is supported through Toolbox for the tested native llama.cpp model/template path; the application validates structured calls through its trusted catalogue, and the model Worker owns the complete logical turn. This support is model/template-specific, not a claim of universal backend compatibility. See [Toolbox Architecture](TOOLBOX/TOOLBOX_ARCHITECTURE.md) and [Toolbox Implementation](TOOLBOX/TOOLBOX_IMPLEMENTATION.md).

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


## 9. System architecture and request flow

The application follows an observe → decide → execute separation:

- **Observe:** SystemMonitor and GPUMonitor collect passive measurements. They do not load models or make lifecycle decisions.
- **Decide:** VRAMDManager combines measurements, configured limits/reserves, GGUF metadata, the model estimator, projector compatibility information, and ModelLayerSelector output.
- **Execute:** LifecycleController selects or creates the model's worker, WorkerProcess owns the subprocess, and LlamaCppBackend/WorkerIPCClient communicate with it.

The high-level request path is:

~~~text
CLI / Browser Dashboard / Optional Application HTTP API
                         |
                         v
                    VRAMDManager
                         |
        +----------------+----------------+
        |                |                |
        v                v                v
   Monitoring       ModelRegistry    InferenceScheduler
        |                |                |
        +-------- ResourceBudget --------+
                         |
                         v
                LifecycleController
                         |
                +--------+---------+
                |                  |
                v                  v
          WorkerPool          Model metadata,
                |             estimator, selector,
                v             mmap manager
          WorkerProcess
                |
                v
       Private AF_UNIX IPC
                |
                v
       Custom llama.cpp worker
                |
                v
       llama_model / context / CUDA VMM
~~~

The optional public application HTTP API and the private worker IPC are different interfaces. The public API delegates to VRAMDManager; the private IPC is only the manager-to-worker control/data channel.

The package and file-level structure is maintained in [PROJECT_STRUCTURE.md](PROJECT_STRUCTURE.md). Current defaults and environment overrides are maintained in [CONFIGURATION.md](CONFIGURATION.md).

## 10. Memory and storage model

These memory domains must not be conflated:

1. **Permanent model storage:** original GGUF and mmproj files on SSD/HDD.
2. **OS filesystem page cache:** operating-system-managed cached file pages. The application cannot guarantee their residency or retention.
3. **Application mmap mapping:** a read-only file mapping tracked by RAMCacheManager. A mapping does not imply that every page is resident.
4. **Active host allocations:** runtime allocations owned by the worker, including context-side buffers.
5. **SLEEP 2.0 VMM backup:** explicit pageable-RAM copies of eligible GPU model-weight buffer contents. These are application/backend-owned backups, not OS page-cache pages.
6. **Active VRAM allocations:** mapped CUDA VMM model weights, context/KV/compute allocations, projector/MTMD allocations, and CUDA runtime overhead.

The custom VMM backup is what allows eligible GPU model weights to survive while physical VRAM backing is released. It is not a permanent second model repository: the original GGUF remains the source of truth, and a full worker unload destroys retained VMM backups.

The application must not indiscriminately pin model pages, clear useful page cache, or claim that closing an mmap mapping evicts the corresponding cached pages.

## 11. Canonical SLEEP 2.0 / WAKE lifecycle

SLEEP 2.0 is the custom betterVRAMd/llama.cpp VMM lifecycle. It is **not** llama.cpp's built-in HTTP \`/internal/sleep\` idle-sleep mechanism. betterVRAMd decides when to request the transition; the worker owns and executes all model/context/CUDA operations.

### 11.1 Eligibility and policy

- Only a running, healthy worker with eligible CUDA VMM model-weight buffers can use retained SLEEP 2.0.
- CPU-only placements have no VMM-backed GPU weights and are fully unloaded instead.
- A successful completion, or an acknowledged cancellation after generation has stopped, is followed by manager-controlled SLEEP 2.0.
- An inference failure, timeout, unacknowledged cancellation, or uncertain worker state does not proceed to SLEEP. The worker is quarantined and fully unloaded because inference may still be running or cancelling.
- A model switch first sleeps the previous eligible model (or unloads it if CPU-only/unsupported/failed), then obtains a fresh resource snapshot for the target model.
- The worker pool may retain a bounded number of confirmed sleeping workers. Only confirmed, healthy sleepers are LRU-eviction candidates.

### 11.2 SLEEP sequence

1. **Request boundary:** VRAMDManager completes request bookkeeping and asks LifecycleController to sleep the model.
2. **Eligibility check:** LifecycleController verifies the model's placement and worker state. A CPU-only model is unloaded rather than sent to VMM sleep.
3. **Private IPC:** WorkerProcess sends the versioned \`sleep\` command over the command channel. The worker remains the sole owner of its model and device resources.
4. **Idle/server coordination:** llama.cpp serializes the transition at an idle server boundary. Slot-local state, batches and prompt-cache state are cleared before their owning contexts are destroyed.
5. **Multimodal teardown:** if an mmproj/MTMD context is configured, its slot-local audio/TTS/realtime state and MTMD-owned projector/auxiliary resources are released in the safe ownership order. Projector weights are not currently custom-VMM-backed.
6. **Context teardown:** the main inference context and its KV/compute allocations are destroyed while the main llama_model remains alive.
7. **VMM prepare phase:** the custom VMM layer discovers eligible CUDA model WEIGHTS buffers, checks aggregate host-memory capacity, synchronizes them, allocates pageable-RAM backups, and copies their logical contents.
8. **VMM commit phase:** only after preparation succeeds does it unmap and release the physical VRAM backing for the eligible buffers. Reserved virtual addresses and model/VMM objects remain.
9. **Transaction outcome:** if any prepare/commit step fails, the worker attempts rollback/reconciliation. If the full model cannot be restored to a known safe state, the operation fails and the worker is quarantined.
10. **Sleeping confirmation:** only after all required teardown and VMM operations succeed does the worker report SLEEP success. The process and main model object remain alive; eligible model-weight contents reside in pageable RAM backups, and physical VRAM backing/context allocations have been released.

### 11.3 WAKE sequence

1. **Request boundary:** a later request resolves the same registered model. LifecycleController recognizes its retained sleeping worker.
2. **Manager admission:** betterVRAMd takes current resource measurements and checks the retained placement against the current RAM/VRAM budgets and configured reserves. It does not assume the previous request's resource snapshot is still valid.
3. **Private IPC:** WorkerProcess sends the versioned \`wake\` command over the command channel.
4. **Worker-side preflight:** llama.cpp performs authoritative checks using the retained model/context requirements, configured caps/reserves, and actual host/device availability. A manager estimate is advisory and cannot guarantee later allocations.
5. **VMM restore:** the worker allocates/maps physical backing at the original reserved virtual addresses and copies the pageable-RAM backups back into the GPU buffers. Backups are released only after successful restoration.
6. **Context reconstruction:** the main inference context and dependent server resources (including slots, KV/compute allocations and server state) are recreated.
7. **Multimodal reconstruction:** when an mmproj is configured, MTMD is reinitialized from the original projector path and its capabilities/slots are rebuilt. Projector/auxiliary weights are reloaded from disk rather than restored through custom VMM.
8. **Awake confirmation:** the worker reports success only after the main model, context, server state and configured MTMD resources are ready. The manager then permits inference.
9. **Failure recovery:** llama.cpp may perform one bounded retry only when the failed state is explicitly known to be safe and reconciliation succeeded. Otherwise it reports failure; betterVRAMd quarantines and fully unloads the worker before attempting a normal load/reload under a fresh resource budget. No inference is allowed against uncertain state.

### 11.4 Full unload and shutdown

Full unload is different from SLEEP 2.0:

- Stop the entire worker process group and confirm it has exited.
- Only after process-group exit is confirmed, release the worker's backend/IPC ownership and the application's mmap mapping.
- Destroy any remaining VMM backups and auxiliary resources as part of worker teardown.
- Keep the model registered unless the user explicitly unregisters it.
- Treat process termination and observed GPU memory reclamation as separate facts.

Full unload is required for explicit unload, model switching when retention is not appropriate, application shutdown, CPU-only placements, and failed/uncertain sleep or wake transitions. If process shutdown cannot be confirmed, retain process/model ownership and block unsafe reuse.

### 11.5 State summary

| State | Worker process | Main model object | Main context/KV/compute | Eligible GPU weight backing |
| --- | --- | --- | --- | --- |
| Registered | absent | absent | absent | absent |
| Loading | starting | being created | being created | being mapped |
| Awake | running | retained | active | mapped in VRAM |
| Sleeping | running | retained | destroyed | unmapped; backup in pageable RAM |
| Quarantined | tracked until stopped | state uncertain | state uncertain | do not reuse |
| Unloaded | exited | destroyed | destroyed | destroyed |

The low-level CUDA VMM transaction, server/context ownership, MTMD details, and private dispatcher implementation are documented separately in the [llama.cpp VMM architecture](https://github.com/napolonia/llama.cpp/blob/bettervramd-vmm/docs/bettervramd-vmm/ARCHITECTURE.md).

## 12. Startup and shutdown behavior

Application startup may initialize configuration, registry, monitoring, scheduler and API/dashboard components. It must not load a model, start an inference worker, or allocate GPU model memory merely because the application starts.

Model registration persists independently of inference. The first inference request performs resource admission and starts the worker only when required.

Application shutdown asks all retained/active workers to stop, verifies process-group exit, and only then clears model mappings. A shutdown error must remain visible; the manager must not discard ownership references to a process that may still be alive.


## 13. WebUI application shell and navigation

The browser UI is a client of the betterVRAMd application API and manager. Its approved product direction is a local-first, single-user AI workspace centred on Chat, not a dashboard with equally prominent sections.

### Global shell

- A persistent left sidebar provides New chat, conversation-history navigation, and workspace destinations.
- The top bar retains the product tagline **“Model Operations, without the guesswork.”** alongside compact API connection, application running, active-model/lifecycle, and queue indicators.
- Chat is the default destination and owns the primary workspace area.
- Selecting Models, Monitoring, Toolbox, Library, or Settings temporarily replaces the main workspace content; the application shell and global status remain present.
- The sidebar must adapt to narrow viewports through an accessible collapsed/drawer treatment.

### Navigation and feature boundaries

- **New chat** starts a fresh conversation. Before persistent conversation management is implemented, this is limited to the existing in-memory chat reset.
- **History** is reserved for actual saved conversations. Scheduler/request diagnostics are operational records and must never be presented as conversation history.
- **Models** owns registration, inspection/estimation, projector association, load/unload, and recovery controls.
- **Monitoring** owns detailed resource telemetry, worker state, and scheduler/request diagnostics.
- **Settings** owns application/inference configuration and API access.
- **Library** is implemented for local file management and explicit bounded TXT/Markdown chat attachments; automatic retrieval/indexing is not implemented. **Toolbox** is an implemented workspace with Manage and Settings surfaces, package/component lifecycle controls, and chat Tool integration. Its subsystem architecture and product behavior are documented in [Toolbox Architecture](TOOLBOX/TOOLBOX_ARCHITECTURE.md), [Toolbox Design](TOOLBOX/TOOLBOX_DESIGN.md), and [Toolbox Implementation](TOOLBOX/TOOLBOX_IMPLEMENTATION.md).

The first shell implementation must preserve existing controls and DOM/request state while switching workspace destinations. The browser remains a client of the API and must not launch workers or bypass manager-owned lifecycle, scheduling, resource admission, or cancellation.

Conversation persistence and automated Library retrieval remain separate capabilities. Permissioned Tool execution is implemented for the tested native Worker path; see [Toolbox Architecture](TOOLBOX/TOOLBOX_ARCHITECTURE.md) and its [Worker-Owned Model Turn section](TOOLBOX/TOOLBOX_ARCHITECTURE.md#11-worker-owned-model-turn). Remaining P6 scope is tracked in [ROADMAP.md](ROADMAP.md#priority-6--toolbox-and-plugin-system).


## 14. Composer controls, settings presentation, and model discovery

- Thinking is a compact composer-level control, shown only when the selected model's capability metadata permits the per-request toggle.
- Tools are presented in a composer menu and must reflect actual backend availability and per-chat activation. The client presents selection and activity; trusted catalogue resolution, authorization, execution, and model-turn continuation remain application/Worker responsibilities. See the [Toolbox Design](TOOLBOX/TOOLBOX_DESIGN.md) and [Toolbox Architecture](TOOLBOX/TOOLBOX_ARCHITECTURE.md).
- Settings use vertically stacked rows with a setting name, concise explanatory copy, and its control. Existing runtime-only scope, request/worker locks, validation, and API boundaries remain authoritative.
- The configured `model_directory` is the default source for GGUF discovery. The Models view can request a scan and show selectable main GGUF files; associated `mmproj` files are metadata/associations, not independent models.
- Users may explicitly enter another directory and request a scan. The API validates the directory and returns only supported model-file metadata. Discovery never registers or loads a model by itself; the user explicitly selects a discovered file to register.
- Keep manual full-path registration as an advanced fallback.
- A session-only API update must not silently persist path settings. Changing the default model directory or retaining additional discovery directories requires an explicit persistent-configuration contract.

The browser remains a local API client and never receives unrestricted filesystem access. Directory scanning is performed by the backend only for an explicitly supplied/configured directory.


## Future configuration and error presentation

The current Settings API applies allowlisted runtime overrides to the running manager and does not persist them to TOML. A future complete configuration workspace must audit the active schema, classify every key as user-editable, advanced/internal, secret, or restart-only, and introduce an explicit validated persistent-save contract separate from session overrides. Secrets must never be returned in plaintext. Persistent writes must be atomic and must not silently occur through the session API.

The current browser API wrapper surfaces backend error messages where available, but network failures can still collapse to generic browser messages such as `Failed to fetch`. A future shared error contract should use stable error codes and a reusable frontend catalogue containing a user-facing explanation and recovery guidance. Technical exception details belong in logs/diagnostics, not in generic user-facing responses. Network-unavailable, timeout, malformed-response, HTTP, and stream failures should remain distinguishable.
