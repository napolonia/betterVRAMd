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

The evidence CLI can capture and verify exact inputs, and `--profile-spec` records a proposed envelope only. It does **not** make that profile admissible. With the production profile registry empty, ordinary betterVRAMd image requests correctly remain rejected.

A private `calibration run` workflow has now been added. It re-verifies the sealed evidence, constructs the candidate only in memory, reserves an idle manager for one image request, routes CUDA phase events to the request-scoped collector, samples NVML at each phase callback, and tears down the worker before revoking the session. It writes a separate run record and never mutates the production profile registry. The implementation and new tests still require a local full-suite review; no hardware run has been performed or authorized by this code change.

The hardware matrix below remains a preparation checklist, not permission to run it. The calibration-only path must continue to satisfy these constraints:

1. Uses the exact configured `llama-server` executable and the same model/projector, build, GPU, driver, and runtime settings being calibrated.
2. Allows only the explicitly bounded candidate workload for the duration of the calibration session.
3. Does not write to or temporarily populate the production profile registry.
4. Preserves normal request cleanup and manager accounting, and has an explicit teardown path.
5. Emits timestamped CUDA free-memory samples at MTMD encode and output-bearing decode phases, plus enough identity information to correlate them with NVML samples.
6. Cannot be enabled through ordinary configuration or exposed as a normal user-facing inference mode.

Until the new workflow has passed local software validation and you explicitly approve a hardware window, do not edit the registry, relax admission, or use a direct unmanaged worker as a substitute for end-to-end manager acceptance.

## Source audit: calibration-only path design

The source audit confirms that this is a cross-layer change, not a missing CLI flag:

- **Manager admission:** `VRAMDManager.execute_next()` resolves a production profile before preparing an image request. It rechecks the profile before reusing an awake backend and verifies that the retained worker was started with the same profile ID, headroom and GPU-layer target. A calibration candidate must not be made visible through the ordinary profile resolver.
- **Lifecycle admission:** `LifecycleController.prepare_model_for_inference()` independently resolves and validates the production profile before applying additional headroom. It also binds the profile to the retained worker. A manager-only bypass would therefore be incomplete and unsafe.
- **Scheduler ownership:** image requests are normalized, queued, assigned request IDs, cancellation-tracked, and finalized through the regular scheduler. Calibration must use this path rather than call the backend or spawn a worker directly.
- **Worker telemetry:** the Python IPC client accepts a strict, request-correlated `diagnostic` event alongside text `chunk` events, validates phase/timestamps/CUDA byte counts/PCI bus identity/PID, and requires an explicit diagnostic consumer. Mock-only IPC tests cover valid delivery, missing consumers and malformed samples. The llama.cpp fork now propagates the private IPC request ID and diagnostic sink from the IPC dispatcher through the HTTP request, scheduled task and child tasks; the opt-in flag is stripped before inference JSON is forwarded. The worker emits `output_decode_batch` only when every currently processing slot is diagnostic-enabled and all share the same nonzero IPC request ID. It samples at the already-synchronized decode boundary and reports CUDA free/total bytes, monotonic/wall-clock nanoseconds, PID and PCI bus ID. The CUDA backend's `props.device_id` is a PCI bus ID, not a UUID, and both producer and Python receiver use the explicit `device_pci_bus_id` field. The worker now emits versioned `request_start`, `mtmd_encode`, `output_decode_batch`, and `request_end` samples for the opt-in diagnostic request path. The Python IPC reader routes those samples to the manager-owned, request-scoped collector, which rejects incomplete, misordered, timestamp-regressing, PID-changing, or PCI-mismatched series. The backend stream callback remains a content-token path and must not be used to carry telemetry.

The separate `calibration capture` and `calibration verify` CLI commands now seal and re-check exact evidence inputs, including SHA-256 hashes, server version, llama.cpp Git revision and tracked diff, build-manifest contents and declared linked libraries, physical GPU identity, runtime settings, GPU-layer target, and an optional candidate profile. This is read-only provenance capture; it does not execute the calibration workload. The manager-owned calibration execution workflow and synchronized NVML sampling are still required before any hardware run.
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

Only run this stage after the calibration-only execution path in **Current execution blocker** has passed local software validation and you explicitly approve the hardware window.

Example single-request probe using the evidence file captured in Stage 2:

```bash
.venv/bin/python -m vramd calibration run \
  ~/bettervramd-calibration/MODEL_NAME-evidence.json \
  ~/temp-image/29052010.jpg \
  --llama-source ~/llama.cpp \
  --build-manifest ~/llama.cpp/build-cuda/bettervramd-build-manifest.json \
  --output ~/bettervramd-calibration/MODEL_NAME-run-01.json
```

If capture used `--profile-spec PATH`, pass the same `--profile-spec PATH` to `run`. The command accepts one image and executes one bounded request. Its output keeps raw CUDA and NVML samples separate, records the image hash/dimensions and request disposition, and marks the run incomplete unless the request, CUDA series and teardown all complete. It does not repeat the workload or derive/activate a production profile.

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
