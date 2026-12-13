# Controlled multimodal calibration runbook

## Purpose and safety boundary

This procedure is for a future, explicitly approved hardware window. It does not authorize a run by itself.

The multimodal profile registry is currently empty. Image-bearing requests must remain fail-closed, and no production admission profile may be added or enabled from this runbook. The existing 20/33-layer image observation reached **427.95 MiB CUDA free**, below the required **512 MiB reserve**; that target is already disqualified for the observed workload.

Preserve the current resource policy throughout calibration:

- Keep the configured **512 MiB CUDA free-VRAM reserve** unchanged.
- Keep the user's existing **4,000 MiB maximum** and **256 MiB minimum-free floor** unchanged.
- Do not change automatic budgeting, overcommit, GPU placement, context, parallelism, threads, or estimator safety settings mid-series.
- Do not repeat completed CUDA/NVML reconciliation or historical hardware measurements.
- Do not load a model or run inference until the user has an available, stable GPU session and explicitly approves that hardware window.

## Current execution blocker

The evidence CLI can capture and verify exact inputs, and `--profile-spec` records a proposed envelope only. It does **not** make that profile admissible. With the production profile registry empty, betterVRAMd correctly rejects image requests before generation.

Therefore, the hardware matrix below is a preparation checklist, not an instruction to bypass admission manually. Before running it, provide a separately reviewed calibration-only execution path that:

1. Uses the exact configured `llama-server` executable and the same model/projector, build, GPU, driver, and runtime settings being calibrated.
2. Allows only the explicitly bounded candidate workload for the duration of the calibration session.
3. Does not write to or temporarily populate the production profile registry.
4. Preserves normal request cleanup and manager accounting, and has an explicit teardown path.
5. Emits timestamped CUDA free-memory samples at MTMD encode and output-bearing decode phases, plus enough identity information to correlate them with NVML samples.
6. Cannot be enabled through ordinary configuration or exposed as a normal user-facing inference mode.

Until that path exists and is reviewed, do not edit the registry, relax admission, or use a direct unmanaged worker as a substitute for end-to-end manager acceptance.

## Source audit: calibration-only path design

The source audit confirms that this is a cross-layer change, not a missing CLI flag:

- **Manager admission:** `VRAMDManager.execute_next()` resolves a production profile before preparing an image request. It rechecks the profile before reusing an awake backend and verifies that the retained worker was started with the same profile ID, headroom and GPU-layer target. A calibration candidate must not be made visible through the ordinary profile resolver.
- **Lifecycle admission:** `LifecycleController.prepare_model_for_inference()` independently resolves and validates the production profile before applying additional headroom. It also binds the profile to the retained worker. A manager-only bypass would therefore be incomplete and unsafe.
- **Scheduler ownership:** image requests are normalized, queued, assigned request IDs, cancellation-tracked, and finalized through the regular scheduler. Calibration must use this path rather than call the backend or spawn a worker directly.
- **Worker telemetry:** the Python IPC client now accepts a strict, request-correlated `diagnostic` event alongside text `chunk` events, validates its phase/timestamps/CUDA byte counts/device UUID/PID, and requires an explicit diagnostic consumer. Mock-only IPC tests cover valid delivery, missing consumers and malformed samples. The current llama.cpp worker does not yet emit this event, and the backend/manager do not yet route a calibration collector. The backend's stream callback remains a content-token path, not a safe place to smuggle telemetry. The llama.cpp fork already has partial log-based hooks: the first successful MTMD batch encode is sampled once per server process, and output-bearing decode batches can be sampled when `GGML_CUDA_PHASE_STATS=1`. These synchronized device-wide samples are useful raw diagnostics, but they are not request-correlated, the encode sample is not repeated for each request, and they are not delivered as structured worker IPC events. A source trace of `tools/server/server-ipc.cpp` confirms that the IPC envelope's numeric `id` is already available when the completion handler is invoked, and streaming chunk events reuse it. However, `server_http_req` currently carries no IPC correlation field, and `server_task`/`server_slot` do not retain one. The next safe seam is explicit per-request context propagation from the IPC dispatcher through the HTTP request and scheduled task to phase callbacks. It must be copied to child tasks where applicable and must never be stored as a process-global current-request value. The existing generic backend `props.device_id` used by the log sampler is not yet proven to be a CUDA UUID, so it must not be relabelled as `device_uuid` without verifying its backend contract or obtaining the CUDA UUID directly. The llama.cpp fork now has the first request-context transport seam: the private IPC dispatcher accepts an opt-in `diagnostics: true` flag for completion commands, strips it before forwarding the inference JSON, and attaches the IPC request ID plus a diagnostic sink to `server_http_req`. `handle_completions_impl` copies that context into each scheduled task, and parallel child tasks inherit it. The sink writes a distinct `event: diagnostic` frame using the same IPC request ID as token chunks. This is transport/context plumbing only: the C++ worker now emits `output_decode_batch` samples only when all currently processing slots are diagnostic-enabled and share one IPC request ID; it synchronizes at the existing decode boundary and records CUDA free/total bytes, monotonic/wall-clock nanoseconds, PID and the CUDA backend's PCI bus ID. The Python receiver validates the explicit `device_pci_bus_id` field, and the backend has an internal opt-in `on_diagnostic` route that sets `diagnostics: true` and passes the typed callback to the IPC client; it is not yet exposed by ordinary inference APIs or wired to a calibration collector. The CUDA backend's `props.device_id` is the PCI bus ID, not a UUID, so the diagnostic schema still needs an explicit PCI-identity contract before the producer can emit accepted samples.
- **GPU monitor:** `GPUMonitor` supplies NVML device snapshots and physical identity. It does not provide CUDA allocator free-memory values or MTMD phase boundaries.

The implementation should therefore be split into two independently reviewable parts:

1. **Request-scoped calibration capability (Python):** an explicit calibration CLI operation creates an immutable candidate from verified evidence and binds it to exactly one manager-owned calibration session/request. The candidate is passed through a private, typed request field, never through ordinary configuration, API input, registry mutation, or a process-global resolver override. The manager must reject unrelated submissions while the calibration session owns the worker, or otherwise prove that no ordinary request can inherit the candidate. Lifecycle preparation must validate the candidate against the current exact identity and record it on that worker. The session must always revoke the capability in a `finally` path; on ambiguous completion or cleanup, quarantine/unload the worker and fail the run rather than leave a candidate-authorized worker reusable.
2. **Typed phase telemetry (worker + Python IPC):** add a versioned diagnostic event distinct from token chunks, correlated to the scheduler request tag and carrying monotonic and wall-clock timestamps, CUDA free/total bytes, phase name, CUDA device identity, and worker PID. Emit at MTMD encode and output-bearing decode boundaries, plus request boundaries. The Python IPC reader must validate the event schema and route it only to a calibration collector. Missing, malformed, out-of-order, or identity-mismatched samples make the case inconclusive. NVML remains a separate synchronized series.

Do not implement the Python capability by adding a temporary entry to the production profile registry or by making `resolve_multimodal_admission_profile()` accept a global override. Do not treat text chunks, one-second polling, or before/after NVML snapshots as phase telemetry. Do not weaken the existing 512 MiB reserve, max-VRAM, minimum-free, or estimator policy to make a candidate fit.

**Implementation order:** first add tests for candidate scoping, isolation from ordinary submissions, cancellation/failure cleanup, worker profile binding, and capability revocation using injected workers. Then implement the typed worker diagnostic protocol and its validation tests. Only after both pieces are reviewed should the explicit calibration execution command be added. No hardware run is authorized by implementation or test completion.

## Stage 1: read-only preflight

Record the date/time, host/WSL session, and whether the machine has recently resumed from sleep. Do not infer CUDA health from NVML visibility alone.

Capture the physical GPU and driver identity with the existing read-only monitor/CLI. Record:

- NVML UUID and PCI bus ID
- device name and total VRAM
- exact NVIDIA driver version
- CUDA device identity where available, keeping its logical index separate from the physical NVML identity

Stop if identity is missing, changes during the series, or cannot be correlated to the CUDA device used by the worker.

Confirm that the configured resource policy matches the values above. Do not change it to make a candidate pass.

## Stage 2: capture exact calibration evidence

Use the explicit evidence workflow before the workload run. The build manifest must describe the exact build that produced the configured server executable; do not infer values from the branch name or copy them from another build.

Example:

```bash
.venv/bin/python -m vramd calibration capture MODEL_NAME \
  --gpu-layers GPU_LAYER_TARGET \
  --llama-source ~/llama.cpp \
  --build-manifest ~/llama.cpp/build-cuda/bettervramd-build-manifest.json \
  --output ~/bettervramd-calibration/MODEL_NAME-evidence.json
```

If a candidate envelope has been prepared, add `--profile-spec PATH`. This records candidate limits as evidence context only; it does not enable them.

The capture operation hashes the registered model/projector, exact server executable, source provenance, build manifest and supplied linked libraries, and records the physical GPU, driver and effective runtime settings. It does not load a model or run inference.

Before any workload, inspect the evidence JSON and confirm that the model, projector, executable, source/build, GPU UUID/PCI ID, driver, GPU-layer target and effective settings are the intended ones.

## Stage 3: controlled workload matrix

Only run this stage after the calibration-only execution path in **Current execution blocker** is implemented and explicitly approved.

Hold the complete runtime identity and exact GPU-layer target constant for the entire series. Define a narrow candidate envelope before testing; do not start from the API's maximum upload limits and assume they are calibrated limits.

Cover each proposed boundary independently and in combination:

| Dimension | Cases |
| --- | --- |
| Format | Static JPEG, PNG and WebP separately; animated PNG/WebP remain rejected |
| Per-image pixels | One image at the proposed `max_pixels_per_image` |
| Aggregate pixels | Multiple images reaching the proposed `max_total_pixels` |
| Count | One image and the proposed `max_images` |
| Encoded bytes | A high-byte representative case and the proposed aggregate byte ceiling |
| Mixed workload | Supported formats and dimensions combined in one request |
| Lifecycle | Repeated requests, including manager-controlled SLEEP then WAKE |

For every case, record the exact input files and SHA-256 digests, MIME types, encoded byte sizes, dimensions, image count, aggregate pixels, admission estimate, actual GPU-layer placement, and all warnings/errors.

## Stage 4: synchronized measurements

For each request, retain raw timestamped evidence rather than only a peak summary:

- CUDA free/total memory samples from the worker at MTMD encode, decode-batch/output-bearing phases, and immediately before/after the request.
- NVML device and process memory samples with timestamps, PID, UUID/PCI identity and driver version where available.
- betterVRAMd admission estimate, selected profile/candidate identity, actual GPU-layer placement and worker lifecycle state.
- Request start/end, image descriptor, response completion, and any CUDA/NVML/worker errors.
- Minimum observed CUDA free memory and the nearest time-correlated NVML readings.

CUDA and NVML readings are separate telemetry sources. Do not subtract or merge them as if they were interchangeable; compare them only as timestamp-correlated observations and preserve each raw series. A device-wide NVML reading alone cannot establish the CUDA free-memory reserve.

If the worker does not emit phase-level CUDA samples, the run is **inconclusive**. Do not substitute sparse before/after snapshots for the missing peak.

## Stage 5: acceptance and profile derivation

A candidate passes only when all of the following hold:

1. Every successful boundary case retains at least **512 MiB CUDA free VRAM** at every observed peak.
2. Each boundary case completes at least three successful repetitions. If peaks vary materially, collect more repetitions; never average away the maximum.
3. The same exact model/projector, executable/build/libraries, physical GPU, driver, runtime settings and GPU-layer target remain in force.
4. The manager-controlled SLEEP/WAKE path succeeds, and request/active-inference accounting returns to idle after each case.
5. No warning, allocation failure, cleanup uncertainty, worker quarantine or unexplained telemetry gap remains.

Any reserve breach fails the candidate. A missing phase sample, identity mismatch, or non-repeatable result is inconclusive and cannot be treated as a pass.

Derive additional admission headroom from the worst observed difference between the existing admission estimate and the synchronized measured peak across the complete supported envelope, plus a separately justified repeatability margin. Do not use the historical text/image plateau difference as a universal image cost.

Set profile count, byte, pixel and MIME ceilings no wider than the cases actually validated. Keep the profile registry empty if any condition fails or remains inconclusive. Evidence capture and verification are prerequisites, not approval to activate a profile.

## Stage 6: verify evidence and close out

After the series, verify the same evidence record against the current inputs:

```bash
.venv/bin/python -m vramd calibration verify \
  ~/bettervramd-calibration/MODEL_NAME-evidence.json \
  --gpu-layers GPU_LAYER_TARGET \
  --llama-source ~/llama.cpp \
  --build-manifest ~/llama.cpp/build-cuda/bettervramd-build-manifest.json
```

Pass the same `--profile-spec` used during capture, if one was supplied. A verification failure invalidates the run's identity binding.

Archive the raw CUDA and NVML samples, server/manager logs, input hashes, evidence JSON, candidate envelope, per-case results and a concise disposition. Record any source/build/config change as a new calibration identity and start a new series rather than combining measurements.

A successful run produces evidence for a narrowly bounded candidate. It does not automatically register or enable that candidate. Profile activation remains a separate reviewed decision.
