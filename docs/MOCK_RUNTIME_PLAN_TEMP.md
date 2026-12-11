# Mock Runtime & Simulation Plan (TEMP)

**Status:** Approved as the immediate project priority for planning and implementation.
**Branch:** `vmm-sleep-wake`
**Purpose:** A disposable, reusable test environment for exercising betterVRAMd's real manager, lifecycle, scheduler, API and WebUI without loading real models or allocating GPU memory.

This is a working plan, not a permanent product specification. Reconcile accepted outcomes into `ROADMAP.md`, `DEVELOPMENT_STATUS.md` and `DEVELOPMENT_LOG.md`, then delete this file when the temporary plan has served its purpose.

## User decisions

- Build both automated and manual mock modes.
- Support multiple mock models, not a single mock model.
- The manual mode should be launchable with one terminal command.
- Simulate multiple registered and retained-loaded models, with awake/sleeping transitions respecting the application's one-awake-model policy.
- Simulate model-specific memory estimates/usage, load progress, inference, queue activity, cancellation, failures and recovery.
- Reuse the environment for suitable deferred software/browser tests, not only model-load demonstrations.
- The mock facility must be detachable and removable when testing is finished. It must not become a permanent alternate runtime or leave mock-only UI/configuration/routes in the production application.
- Preserve the existing Chat selector. Its committed visible label is **`Demo model (simulated, no loading)`** (the user referred to it as “Demo Model (Simulated not loaded)”), with sentinel value `bettervramd-demo`. Do not overwrite, duplicate, or silently repurpose it.

## Repository observations at planning time

- `VRAMDManager` owns the model registry, lifecycle controller, scheduler, system monitor and optional GPU monitor.
- `LifecycleController` currently constructs a `WorkerPool` whose factory creates `WorkerProcess(config)`; it also maintains a compatibility worker pointer. This is a key seam to investigate for substituting simulated workers.
- The lifecycle and registry paths currently expect real model metadata/files in several operations. Replacing only the inference backend is therefore unlikely to be enough for a useful multi-model simulation.
- The normal CLI entry point is `vramd/__main__.py` forwarding to `vramd.main.main`; the normal API entry point is `vramd/api/__main__.py`.
- The selector is present in the current `vmm-sleep-wake` branch. It was introduced by commit `d091bedbd0ec377b25412fa64df3ec675e99a559` (`feat: add demo model to chat picker`) in `vramd/web/app.js`. Its committed label is `Demo model (simulated, no loading)` and its value is `bettervramd-demo`. The earlier exact-label code search missed it because that search did not reliably cover this branch; the branch file and commit history confirm it is committed. Do not treat it as a local-only change.
- The existing production model pool supports per-model workers and retained sleeping workers. The simulation should test that existing policy rather than invent simultaneous-awake behavior.

## Reconnaissance findings (current branch)

The initial source trace confirms the following concrete contracts and constraints:

### Construction and injection points

- VRAMdManager.__init__ currently constructs the persistent ModelRegistry, RAMCacheManager, ModelMetadataInspector, LlamaCppMemoryEstimator, LifecycleController, SystemMonitor and optional NVML GPUMonitor directly.
- LifecycleController.__init__ directly creates a WorkerPool factory for WorkerProcess and an eagerly-created compatibility WorkerProcess. The pool factory is the narrowest worker substitution point, but it is not currently injectable.
- WorkerPool is already a useful generic abstraction: it owns one worker per model and serializes execution by default. It does not launch processes.
- The worker contract consumed by lifecycle code is broader than InferenceBackend: start(), stop(), sleep_model(), wake_model(), quarantine(), plus process, backend, is_running, is_asleep, is_quarantined and model_state properties. The mock worker must implement this contract without creating a subprocess.
- VRAMdManager owns the actual scheduler and admission coordination. BetterVRAMdAPI already accepts a manager instance, so a harness can start the real manager and real API without changing API routes or adding a mock API mode.

### Worker contract traced in lifecycle

The worker substitution contract is now traced through the actual lifecycle call sites:

- Creation: factory returns one worker for a model; lifecycle assigns its per-model config before startup.
- Startup: start(model_path, gpu_layers, mmproj_path, progress_callback) returns an InferenceBackend and must leave is_running true.
- Retention: lifecycle reads backend, model_state, is_asleep, is_quarantined and process.
- Switching: sleep_model() retains the worker; wake_model() restores its backend.
- Failure: quarantine(reason) marks a worker unusable; lifecycle then calls stop() and removes it.
- Cleanup: stop() must clear process tracking; lifecycle refuses to release a cache mapping while process is still tracked.
- Diagnostics: list/status paths read process.pid when present, as well as running/tracked/sleeping/quarantined flags.

A mock worker therefore needs a harmless in-process process sentinel while loaded, with no subprocess, no PID claim and no OS process handle. Its process property should be None only after stop/unload. A small structural Protocol is preferable to requiring inheritance from WorkerProcess, because the simulator must not import or invoke process-launch behavior.

### First implementation slice

**Status: generic injection seam and in-process mock primitives validated by the user; real-manager multi-model integration also passes.** No manual launcher or API/WebUI mode has been added yet.

Implemented changes:
1. Added `ManagerDependencies` in `vramd/core/dependencies.py`, an optional generic bundle for worker factory, metadata inspector, llama.cpp estimator, and system/GPU monitor implementations.
2. Added optional `dependencies=` to `VRAMdManager`. The real manager still constructs its registry, RAM cache, model estimator, layer selector, scheduler and resource budget calculator. Only the listed boundaries can be supplied.
3. Added optional `worker_factory=` to `LifecycleController`. When supplied, it is the only worker-construction path and no eager `WorkerProcess` is created. Without it, the existing eager/default `WorkerProcess` path remains intact.
4. Generalized `WorkerPool` annotations to accept structural worker implementations without importing the concrete subprocess worker.
5. Added `tests/test_manager_dependencies.py` for manager dependency pass-through, multi-worker factory use, fail-closed avoidance of the real worker constructor, and default-path compatibility.

Implemented after the seam validation:
- Added `tools/mock_runtime/runtime.py` with deterministic in-process `SimulatedWorker`, `SimulatedInferenceBackend`, model profiles and a multi-profile worker factory.
- Added `tests/test_mock_runtime.py` for worker lifecycle, streamed content/reasoning and independent per-model worker creation.
- The simulated worker uses an in-process sentinel with `pid=None`; it never creates an OS process, reads model weights, or touches CUDA/NVML.

Manager-level integration implemented and user-validated:
- `tests/test_mock_runtime_manager.py` constructs the real `VRAMDManager` with fully isolated temporary paths, tiny placeholder GGUF fixtures, deterministic synthetic GGUF metadata and telemetry, and two independent mock profiles.
- The test covers registration, resource-budget calculation, real layer selection/admission, load, active-model switching, retained SLEEP/WAKE, real scheduler execution against the simulated backend, per-model unload and final cleanup.
- The real scheduler and resource-budget calculator remain active; the llama.cpp measurement boundary returns an explicit unavailable result, so no binary is invoked.
- User-run focused validation passed: **40 passed** across the mock runtime, manager dependency, worker pool and multi-model lifecycle suites.

Reusable provider slice implemented and user-validated: **43 passed** across mock runtime, providers, real-manager integration, dependency injection, worker pool and multi-model lifecycle suites.
- Added `tools/mock_runtime/providers.py` with reusable synthetic GGUF metadata, deterministic system/GPU telemetry and an explicit no-llama.cpp estimator.
- Metadata is generated from each `MockModelProfile`; placeholder files are only stat'ed and never parsed as GGUF.
- Refactored the real-manager integration test to use these shared providers instead of test-local stubs.
- Added provider tests for model-specific synthetic tensor metadata, constrained RAM/VRAM snapshots and the disabled llama.cpp estimator.
- `MockResourceTelemetry` can now express low free RAM/VRAM for later admission and Monitoring scenarios.
- Added one-shot deterministic failure controls to mock profiles for worker startup, wake and inference, plus regression tests for retry/recovery and quarantine behavior.
- Focused failure tests are now ready for user validation.
- Do not add a CLI command, API/WebUI launcher, or broad deferred-test migration until this failure slice passes.

The dependency bundle remains an optional generic construction dependency, not a mock-runtime switch. No mock config keys, production routes, normal-UI controls or persistent mock model records are introduced.

### Model and resource boundaries

- ModelRegistry.register() requires a real, non-empty .gguf file and persists registrations. The manual harness can use tiny placeholder .gguf files under its isolated temporary model directory, with a temporary registry manifest. These are test fixtures only, not model weights.
- RAMCacheManager memory-maps registered files. For tiny placeholders this remains a real, bounded file-mapping path and does not allocate GPU memory. Its temporary directory and registry must be owned by the harness.
- ModelMetadataInspector.inspect() parses actual GGUF metadata. The harness must inject deterministic synthetic metadata rather than pass placeholder files to the real parser.
- ModelLayerSelector and ModelMemoryEstimator can still exercise the real estimate/admission calculations when supplied with controlled synthetic metadata and simulated ResourceBudget snapshots.
- LlamaCppMemoryEstimator is a hardware/runtime-specific boundary. The harness must replace it with a deterministic no-process estimator response; it must never invoke llama.cpp's measurement binary.
- ResourceBudgetCalculator is generic and should remain real. A simulated GPU monitor can provide deterministic device-wide telemetry; a simulated system monitor can provide controlled RAM snapshots. This exercises the actual reserve calculations without NVML or host-memory dependence.
- The registry, conversation database, attachment store, Library, cache, logs and runtime paths all derive from VRAMdConfig. The manual launcher must construct a fully isolated temporary config before creating the manager.

### Recommended minimum production seam

Use a small, generic dependency-injection object accepted by the real manager/application factory. It should permit supplying:
- a worker factory for LifecycleController;
- metadata inspector and llama.cpp admission-estimator implementations;
- system and optional GPU monitor implementations.

Keep the real ModelRegistry, RAMCacheManager, ModelLayerSelector, ResourceBudgetCalculator, InferenceScheduler, manager lifecycle, and API real. The harness supplies temporary paths and placeholder model files, not a parallel registry or scheduler.

The worker factory should be passed through to LifecycleController and used by its WorkerPool; avoid an eagerly-created real WorkerProcess when a factory is supplied. Preserve the existing default construction path exactly for normal users. The dependency object must be generic and must not contain a mock_mode flag, mock-specific config fields, or production UI/API behavior.

This is the preferred design direction, not yet an implementation decision. Before coding, define the dependency object's exact shape and worker protocol against the lifecycle call sites, then add a fail-closed test proving the injected worker factory is the only worker construction path.

## Intended architecture

### Disposable boundary

Prefer a separate development/test harness package or directory (for example, `tools/mock_runtime/` or an equivalent isolated module) containing:
- mock worker/backend implementations;
- deterministic scenario definitions and simulated telemetry;
- automated test fixtures/helpers;
- a manual launcher that starts the normal API/WebUI against an injected mock runtime;
- cleanup of its temporary state and child processes.

Keep production changes limited to generic dependency-injection seams that are independently useful and do not mention mock mode, add mock routes, or expose mock controls in the normal UI. Do not add mock models to a real user's persistent registry or model directory.

The exact package boundary must be confirmed after tracing manager, lifecycle, worker-pool, registry, API startup and monitoring construction. Do not assume that swapping only `InferenceBackend` is sufficient.

### Shared execution paths

Both modes must exercise the real:
- `VRAMDManager` coordination and admission logic where applicable;
- `LifecycleController` and per-model worker-pool contract;
- scheduler, request state transitions and cancellation;
- API endpoints and SSE streaming;
- WebUI model list, chat, queue, worker state and Monitoring views.

Only hardware/model-dependent boundaries should be substituted. Do not create a parallel fake manager, fake scheduler, or UI-only model list.

### Multi-model simulation

Provide several clearly identified mock models, configurable by count and scenario. Each mock model should have deterministic metadata/configuration, an independent simulated worker lifecycle and distinct resource profile. Support:
- registered but unloaded;
- loaded and sleeping;
- awake/active;
- loading/waking/sleeping/unloading transitions and progress;
- load, wake, inference and unload failures;
- model-specific simulated VRAM/RAM footprint and admission pressure;
- deterministic text and reasoning responses, streamed chunks and configurable latency;
- queued requests for different models, cancellation and terminal outcomes;
- restart/crash/recovery cases;
- multimodal/projector compatibility paths where these can be represented safely without pretending to perform real image inference.

Respect the current one-awake-model policy. Multiple models may be retained loaded/sleeping; do not simulate multiple awake workers unless the real product contract changes separately.

### Scenario profiles

Start with a small deterministic set, not an elaborate scenario language:
- `normal`: healthy operation and ordinary transitions;
- `constrained`: configurable low simulated RAM/VRAM and admission pressure;
- `failure`: selected load/wake/inference/worker failures;
- `recovery`: worker/API interruption, incomplete turns and restart recovery;
- `multimodal`: simulated projector metadata and compatibility outcomes.

Scenarios must be repeatable and seedable where randomness is later justified. Prefer explicit scripted events over nondeterministic timing.

## Launch and isolation expectations

Provide concise one-line commands once the interface is implemented:
- automated: one focused pytest invocation for the mock-runtime suite;
- manual: one command that launches API + WebUI in isolated mock mode, with an optional model-count/scenario argument.

These are design targets, not existing commands. Do not document them as runnable until implemented and tested.

Manual mode must:
- use isolated temporary config, registry, database, attachment, Library, cache, log and runtime paths;
- avoid reading or modifying the user's normal model registry/config/data;
- avoid starting a real llama.cpp worker or touching CUDA;
- label the environment and mock models unmistakably in the UI;
- provide a predictable shutdown and cleanup path, including child-process cleanup after Ctrl+C;
- fail closed if mock injection is incomplete, rather than silently falling back to a real worker.

## Existing Chat demo selector

This control has now been traced in the committed branch and must remain independent from the new Mock Runtime:

- HTML control: `#chat-model` in `vramd/web/index.html`.
- Option label: `Demo model (simulated, no loading)`; sentinel model value: `bettervramd-demo`.
- UI registration: `vramd/web/app.js` adds the option to the Chat model picker and marks reasoning/thinking capabilities unsupported.
- API implementation: `vramd/api/server.py` defines `_DEMO_MODEL_NAME` and `_demo_inference_result()`.
- Semantics: this is a lightweight Chat-only demo response. The API recognizes the sentinel, bypasses the scheduler, emits a deterministic simulated response as streamed chunks, and does not load a GGUF model or run GPU inference. Non-chat completions are rejected. Image attachments are acknowledged but not analysed.
- It does **not** exercise the real manager, lifecycle, worker pool, scheduler, resource admission or multi-model residency. That is the gap the detachable Mock Runtime is intended to cover.

Preservation requirements:
1. Keep the existing selector, sentinel, API behaviour and no-load/no-GPU guarantee unchanged.
2. Add or retain regression coverage around its Chat-only response and streaming behaviour when making adjacent changes.
3. Keep this selector conceptually separate from Mock Runtime activation. Selecting the demo must never activate the simulated application runtime, and the manual Mock Runtime must not require changing ordinary Chat controls.

## Candidate deferred tests to migrate into simulation

Prioritize only cases that genuinely benefit from deterministic software simulation:
- multi-model register/load/sleep/wake/unload and one-awake enforcement;
- queue ordering, cross-model requests, cancellation and worker transitions;
- resource admission/reserve boundaries using simulated telemetry;
- Monitoring healthy, constrained, stale and unavailable telemetry;
- worker startup/wake/inference/unload failure and recovery;
- streamed inference, reasoning/final separation, partial output and interrupted requests;
- conversation persistence/restart reconciliation and retry;
- API/SSE disconnect and recovery;
- simulated multimodal projector presence/compatibility/error paths.

Do not claim simulation validates actual CUDA allocation, driver behavior, physical VRAM telemetry, real GGUF metadata parsing, model quality, real multimodal inference or hardware timing. Keep those explicitly classified as hardware/runtime validation.

## Detachability and removal acceptance

The mock facility is finished and removable only when:
- all mock-only implementation, fixtures, scenarios and launcher code are isolated in the agreed disposable boundary;
- no mock-only config defaults, production API routes, persistent registry entries, normal WebUI controls or runtime dependencies remain;
- production startup and real model lifecycle work without importing or discovering the mock package;
- deleting the mock harness and its dedicated tests leaves production imports, normal CLI/API startup and existing real-runtime tests intact;
- manual mode cleans up its temporary directories and child processes;
- mock-specific test coverage is either retained as test fixtures or deliberately removed according to the final testing decision, without shipping a runtime simulator.

The goal is removable runtime tooling, not deletion of useful generic dependency-injection seams or unrelated regression tests.

## Implementation sequence

1. **Reconnaissance:** inspect the current checkout, especially the user's existing Chat selector; trace manager/lifecycle/worker-pool/registry/monitor/API construction and existing deferred test gaps.
2. **Boundary design:** document the minimum generic injection seams and prove the mock harness cannot fall through to real workers/GPU.
3. **Automated foundation:** implement deterministic multi-mock worker/runtime fixtures and focused tests against real manager/lifecycle/scheduler paths.
4. **Manual launcher:** add a one-command isolated API/WebUI mode using the same mock runtime.
5. **Scenario coverage:** add only the deferred software tests that the harness can faithfully exercise.
6. **User validation cycle:** implement -> user runs focused pytest/JS checks -> fix -> repeat. No live model loading, multi-model GPU loading, GPU stress or hardware tests are requested.
7. **Closeout:** reconcile durable outcomes and remaining hardware-only limitations into canonical docs, then delete this temporary plan.

## Explicit non-goals

- No actual model weights, llama.cpp server or CUDA allocations in mock mode.
- No change to the one-awake-model product policy.
- No permanent mock feature exposed in normal production operation.
- No wholesale manager/scheduler rewrite to accommodate mocks.
- No replacement or repurposing of the existing `Demo model (simulated, no loading)` Chat selector or its `bettervramd-demo` API sentinel.
- No claim that simulated resource telemetry proves P4's real measured-memory admission.
- No expansion into self-contained packaging or Windows portability; that remains separate long-term future work.


### Queue and cancellation slice (ready for user validation)

The simulated backend now implements the production cooperative-cancellation contract:
- `cancel_active()` accepts cancellation for the active simulated generation.
- Generation checks the cancellation flag between deterministic chunks and raises the normal `InferenceCancelledError`.
- The real manager therefore handles cancellation, preserves partial output and finalizes the scheduler request through its existing path.
- No sleeps, timing races, subprocesses or external runtime are needed.

Added real-manager integration coverage in `tests/test_mock_runtime_manager.py`:
1. Cancel a queued request while preserving other queued work, then dispatch a request for a different model through the real manager and worker lifecycle.
2. Cancel an active chat deterministically from the first content-chunk callback; verify terminal cancelled state and preservation of the emitted partial answer.

This slice is implemented but **not yet user-validated**. The intended focused command is:

```bash
.venv/bin/python -m pytest \
  tests/test_mock_runtime.py \
  tests/test_mock_runtime_failures.py \
  tests/test_mock_runtime_providers.py \
  tests/test_mock_runtime_manager.py \
  tests/test_manager_dependencies.py \
  tests/test_worker_pool.py \
  tests/test_multi_model_lifecycle.py -q
```


### Monitoring and resource-budget slice (ready for user validation)

Added a manager-level test using the real `VRAMDManager`, `get_resource_status()` and `ResourceBudgetCalculator` with replaceable deterministic telemetry:
- Healthy snapshot checks RAM/swap, GPU identity, VRAM, utilization and temperature.
- The provider snapshot is then changed to a constrained state.
- The real manager immediately reports the changed values, and the real budget calculator denies safe RAM/VRAM allocation with its normal warnings.
- No host telemetry, NVML, CUDA or hardware state is queried.

The test is implemented but **not yet user-validated**. Run the same focused mock-runtime suite:

```bash
.venv/bin/python -m pytest \
  tests/test_mock_runtime.py \
  tests/test_mock_runtime_failures.py \
  tests/test_mock_runtime_providers.py \
  tests/test_mock_runtime_manager.py \
  tests/test_manager_dependencies.py \
  tests/test_worker_pool.py \
  tests/test_multi_model_lifecycle.py -q
```


### Real API integration slice (ready for user validation)

Added an integration test in `tests/test_mock_runtime_manager.py` that starts:
- the real manager with isolated temporary paths and two placeholder model fixtures;
- the real `BetterVRAMdAPI` on an ephemeral `127.0.0.1` port, including its normal queue-consumer thread;
- no mock-specific API routes, flags, or production endpoints.

The test reads the same endpoints used by the WebUI:
- `GET /v1/models` (both mock models visible);
- `GET /v1/status` (real manager state and registration count);
- `GET /v1/resources` (simulated telemetry through the normal monitoring API);
- `GET /v1/resource-budget` (real calculated safe budget);
- `GET /v1/queue` (real scheduler and API queue-worker status).

The API is bound to loopback and an OS-assigned ephemeral port, then shut down in a `finally` block. This slice is implemented but **not yet user-validated**. Browser/manual WebUI acceptance and the one-command launcher remain outstanding.

Run the focused mock-runtime suite:

```bash
.venv/bin/python -m pytest \
  tests/test_mock_runtime.py \
  tests/test_mock_runtime_failures.py \
  tests/test_mock_runtime_providers.py \
  tests/test_mock_runtime_manager.py \
  tests/test_manager_dependencies.py \
  tests/test_worker_pool.py \
  tests/test_multi_model_lifecycle.py -q
```


### Manual WebUI launcher slice (ready for user validation)

Added a disposable launcher at `tools/mock_runtime/launcher.py`, invoked with:

```bash
.venv/bin/python -m tools.mock_runtime --models 3
```

The launcher:
- Creates a temporary root and places model placeholders, registry, cache, logs, runtime state, conversation DB, attachments and Library beneath it.
- Builds the real `VRAMdManager` with only worker, metadata, llama.cpp estimator and telemetry boundaries injected.
- Registers multiple mock models and selects the first as default.
- Starts the real `BetterVRAMdAPI`, which also serves the normal WebUI static assets, on loopback only. Port 0 selects an available port.
- Prints the WebUI URL and blocks until shutdown or Ctrl+C; shutdown stops API and manager before the temporary directory is removed.
- Never starts llama.cpp, CUDA, NVML or a real worker process.

Initial scenarios:
- `normal`: healthy simulated resource telemetry and deterministic model responses.
- `constrained`: low simulated free RAM/VRAM to exercise admission and Monitoring.
- `failure`: one deterministic inference failure per model, followed by recovery.
- `recovery`: one-shot worker startup, wake and inference failures.

The existing Chat demo selector remains unchanged and is not required to use this harness. Mock models are ordinary registered models returned by the real API, so the existing WebUI can display and operate them without a mock-specific UI mode.

The worker factory now resolves the profile from the actual fixture filename when a worker starts, so loading models in a different order from registration still selects the correct model profile.

Added launcher tests for path isolation, the real WebUI/API, out-of-order model loading, constrained budgets and scenario setup. This slice is implemented but **not yet user-validated**. Multimodal simulation and additional scripted monitoring states remain later extensions, not part of this initial launcher.

Run:

```bash
.venv/bin/python -m pytest \
  tests/test_mock_runtime.py \
  tests/test_mock_runtime_failures.py \
  tests/test_mock_runtime_providers.py \
  tests/test_mock_runtime_manager.py \
  tests/test_mock_runtime_launcher.py \
  tests/test_manager_dependencies.py \
  tests/test_worker_pool.py \
  tests/test_multi_model_lifecycle.py -q
```


### Manual WebUI acceptance (user-validated)

The follow-up manual WebUI session passed all three previously outstanding checks:

1. **Active model selection:** starting a new chat retains the currently active/resident model when the first message is submitted; it does not silently fall back to the registry default.
2. **Visible lifecycle updates:** paced mock inference makes the top bar visibly reflect generation and model switching during the request.
3. **Cancellation:** a response can be cancelled while it is still streaming.

The user also exercised additional queue and multi-model sequences:

- Multiple messages targeting M1 with `threads=1`: one inference runs at a time; queued messages are handled successfully.
- Multiple M1 messages followed by multiple M3 messages: both groups complete successfully.
- Multiple M1 messages, then multiple M3 messages, followed by one more request for M1 and one for M3: the queue drains the M1 work, switches to M3, and drains the M3 work. This confirms the observed per-model queue-drain/switching behaviour.
- The `drain_active` setting could not be changed during the manual mock session. The above checks therefore validate the observed configured behaviour, not live mutation of that setting.

The user explicitly confirmed the three follow-up checks and all listed queue sequences as passing. The manual WebUI acceptance follow-up is therefore **user-validated**.

The pacing implementation remains:
- configurable per-profile `chunk_delay_seconds`;
- 120 ms per chunk in manual launcher profiles, with longer deterministic reasoning/answer text;
- interruptible waits, so cancellation does not wait for the full chunk delay;
- measured elapsed generation duration and token rate;
- zero delay by default in automated tests, keeping ordinary tests fast.

No real model inference, CUDA, NVML, or hardware timing is involved. The existing `Demo model (simulated, no loading)` selector remains independent and unchanged.


## Newly agreed mock-runtime extensions (next implementation slice)

### Simulated projector / mmproj support

Add first-class projector fixtures to the mock runtime so the real application projector-handling paths can be exercised without actual multimodal weights or CUDA:
- Give projector-capable mock profiles a matching isolated placeholder `mmproj-*.gguf` fixture and deterministic synthetic projector metadata.
- Associate the projector through the existing real model registration and metadata/compatibility path; do not add a parallel mock registry or mock-only production endpoint.
- Exercise compatible, incompatible and unverified metadata outcomes, plus attach/change/remove flows and the existing unloaded-state safety rules for projector changes.
- Pass the associated projector path through the real lifecycle to the simulated worker on load/wake, and verify it is associated with the correct mock model regardless of model load order.
- Keep at least one projector-free profile for text-only coverage.
- Clearly label these as placeholder fixtures. Do not claim real GGUF parsing, projector weight loading, image encoding or multimodal inference is simulated.

### Session-only scheduler policy selection

The manual mock launcher must expose the existing scheduler policy choices, `drain_active` and `fair`, as a launch-time session option. The selected value is applied to the isolated mock session's normal scheduler configuration.

Scope boundary:
- Do not add a production Settings control, API setting, live-edit path, or persistent configuration change.
- Choose the policy when launching the mock session; changing policy means stopping and relaunching with the other choice.
- Preserve the production default and normal application behaviour unchanged.
- Add launcher/automated coverage for both policy selections and queue-ordering semantics, then manually exercise both policies in separate mock sessions where useful.

These two extensions are part of the detachable mock-runtime priority only.


### Projector fixtures and session scheduler policy (implementation added; awaiting user validation)

The manual mock launcher now assigns deterministic projector profiles:
- mock-model-01: synthetic Qwen3VL metadata with matching projector dimensions, classified as structurally_compatible_unverified.
- mock-model-02: no projector, retained as the text-only profile.
- mock-model-03: synthetic Qwen3VL projector dimension mismatch, classified as definite_mismatch.
- mock-model-04: generic/unknown projector metadata, classified as unverified.

Each projector-capable profile receives a same-directory mmproj-<model-name>.gguf placeholder. The normal registry auto-discovery associates it during registration. The real lifecycle metadata inspection and compatibility preflight are used. The simulated worker records the exact projector path passed by the real lifecycle on load; it does not load projector weights or perform image inference.

Automated coverage now checks:
- automatic projector association and the three compatibility outcomes;
- a projector path reaches the correct simulated worker;
- attach, change and remove operations use the existing lifecycle method;
- changing a projector is rejected while its model is active;
- a text-only model can have a placeholder projector attached and later removed.

The mock launcher also accepts a session-only scheduler option:

```bash
.venv/bin/python -m tools.mock_runtime --models 4 --scheduler-policy drain_active
.venv/bin/python -m tools.mock_runtime --models 4 --scheduler-policy fair
```

The option is validated and passed into the isolated session's VRAMDConfig, from which the real InferenceScheduler reads its policy. The production Settings UI/API and default configuration are unchanged. Changing policy requires stopping and relaunching the mock session.

Automated tests cover both launcher policy selections and the real scheduler's cross-model turn ordering for drain_active and fair. This implementation slice is awaiting the user's focused test run and manual comparison of the two launch policies.


Focused validation for this slice:

```bash
.venv/bin/python -m pytest \
  tests/test_mock_runtime.py \
  tests/test_mock_runtime_failures.py \
  tests/test_mock_runtime_providers.py \
  tests/test_mock_runtime_manager.py \
  tests/test_mock_runtime_launcher.py \
  tests/test_mock_runtime_scheduler.py \
  tests/test_manager_dependencies.py \
  tests/test_worker_pool.py \
  tests/test_multi_model_lifecycle.py -q
```

Manual policy comparison:

```bash
.venv/bin/python -m tools.mock_runtime --models 4 --scheduler-policy drain_active
.venv/bin/python -m tools.mock_runtime --models 4 --scheduler-policy fair
```

For projector UI checks, use mock-model-01 for structurally compatible-but-unverified metadata, mock-model-02 for no projector, mock-model-03 for a definite mismatch (normal load must be blocked unless force is used), and mock-model-04 for unverified metadata. The projector fixtures are placeholders only. Do not attempt image inference with them.


### User validation checkpoint: projector and scheduler extension tests PASS

User ran the documented focused suite after pulling the implementation:

- Result: **66 passed in 9.16s**.
- This accepts the automated coverage for projector fixture registration/association, compatibility preflight outcomes, worker projector-path propagation, attach/change/remove safety, and session-only scheduler policy configuration and queue-order semantics.
- Remaining acceptance is manual WebUI inspection of projector UI flows and separate `drain_active` / `fair` sessions. No live model or CUDA tests are required or requested.


### Projector compatibility visibility (implementation added; awaiting user validation)

The projector UI follow-up is now implemented across Registry, Manage and the Set Projector popup.

- Registry discovery results display projector presence and the compatibility result.
- Manage rows display the associated projector path and the same compatibility status.
- The Set Projector popup labels every candidate with its own compatibility result. Selecting a candidate also shows the detailed compatibility reasons before saving.
- The popup displays an explicit **No projector** state when no association is currently set.
- Status colors are consistent: green for **Compatible (unverified)**, red for **Incompatible**, amber for **Unverified**, and neutral grey for **No projector**.
- `structurally_compatible_unverified` is deliberately not presented as fully runtime-compatible. Metadata structure matches, but runtime compatibility remains unproven.
- The real metadata inspection and compatibility assessment are reused. Lifecycle metadata is cached by resolved path, file size and modification timestamp, so the five-second model-list refresh does not repeatedly parse unchanged GGUF files. A changed file signature or projector association causes the appropriate metadata to be inspected.
- Added a constrained projector-preview API operation. It accepts only candidate files exposed by the existing model-directory browser, in the model's own directory, as listed by the existing model-directory browser. It does not load a worker or modify the association.
- Automated coverage now checks compatibility in `/v1/models` and discovery results, the preview API, and metadata-cache reuse.

Focused validation for this UI/backend slice:

```bash
.venv/bin/python -m pytest \
  tests/test_mock_runtime_launcher.py \
  tests/test_mock_runtime_manager.py \
  tests/test_manager_dependencies.py \
  tests/test_multi_model_lifecycle.py -q
node --check vramd/web/app.js
node --test tests/test_webui_chat_interactions.js
```

This implementation is awaiting the user's focused test run and manual inspection of Registry, Manage and Set Projector. No real model loading or CUDA validation is required.
