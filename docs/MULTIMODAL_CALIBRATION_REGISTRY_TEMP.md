# Per-model multimodal calibration registry integration (Temporary)

**Status (2026-12-14):** Automatic per-model setup and retained-worker diagnostic implementation are committed and software-regression-tested. The user has deferred P4 as a whole; explicit Calibrate browser acceptance and managed retained-worker hardware acceptance are not scheduled until the user reauthorizes P4 and a suitable stable GPU/WSL window is available.  
**Branch:** `vmm-sleep-wake`  
**Started:** 2026-12-13  
**Purpose:** Preserve the agreed implementation scope so work resumes without drifting into a global calibration setting or per-request calibration workflow.

## User's required outcome

Calibration is performed per model when that model is registered with an mmproj. The resulting profile is saved with that model's existing registry/cached metadata. On application startup, betterVRAMd restores registered models and their saved calibration information, validates whether the profile still matches the current environment, and makes a valid profile available to ordinary image/document inference.

The user does **not** want to calibrate every time they submit an image or document.

## Non-negotiable design decisions

1. **Per-model persistence:** Store calibration state/profile/evidence reference in each model's existing registry entry. Do not introduce a separate global calibration profile setting or an unrelated database.
2. **Reuse the existing registry:** Extend `ModelInfo` and the existing atomic registry manifest save/load mechanism. The registry already persists model paths, mmproj association, inspection data and chat capabilities, and restores them on startup.
3. **Registration-time workflow:** When registering a model with an mmproj, identify the model/projector and check for matching calibration evidence. Calibrate at registration/setup when the required worker/runtime is available. If calibration cannot run at that moment, registration must still succeed and the model must be marked clearly as calibration-pending, with a way to complete/import calibration later.
4. **Startup restoration:** On app startup, load the saved per-model profile from the registry and check its identity. Do not load model weights just to restore or validate registry metadata.
5. **Normal inference:** Ordinary CLI and WebUI image/document requests must resolve and use that model's saved profile automatically. No calibration session, evidence capture, or user action should be required per image request.
6. **Staleness is per model:** Mark a profile stale if a relevant identity changes, including model file, mmproj file, llama-server executable/build, physical GPU/driver, or profile-relevant runtime settings. Do not invalidate unrelated models' profiles.
7. **Experimental use is allowed:** This is a personal local project, not a production/company deployment. Make the feature usable with the available calibration evidence even if the calibration is not perfect. Clearly label experimental/unverified limitations; do not pretend a placeholder is a validated safety margin. Do not impose an arbitrary production-only barrier that prevents the user from using their own profile.
8. **Keep diagnostics:** Retain explicit calibration/verification diagnostics as tools for setup and troubleshooting. They are not part of ordinary per-request inference.
9. **One shared implementation:** CLI and WebUI must use the same registry-backed profile and lifecycle resolution. Avoid separate CLI/API calibration state.

## Existing implementation facts

- `vramd/models/registry.py` defines `ModelInfo` and `ModelRegistry`. The registry manifest is version 1 and atomically saves/loads model entries, including `mmproj_path` and `inspection`.
- `vramd/core/lifecycle.py` currently defines a process-global empty `MULTIMODAL_ADMISSION_PROFILES` mapping. `resolve_multimodal_admission_profile()` currently reads from it and validates model/projector/GPU/server/runtime identity.
- `vramd/core/manager.py` resolves a profile for ordinary image requests but rejects the request if no matching profile exists. A separate private one-request `CalibrationSession` exists for diagnostics; it is not the ordinary inference path.
- `vramd/core/calibration.py` provides evidence reading/verification and immutable `CalibrationCandidate` handling.
- `vramd/cli/calibration.py` provides explicit calibration diagnostic commands. The API currently has no shared registry-backed calibration workflow.
- Registration already discovers a matching mmproj and persists its association. Startup already restores the registry without opening/mapping model weights.

## Implementation scope

### 1. Registry model

- [x] Add a per-model calibration record to `ModelInfo` (status, profile, evidence provenance, experimental marker, timestamps).
- [x] Validate registry-loaded calibration record shape/status; preserve backward compatibility with version-1 manifests that have no calibration field.
- [x] Persist calibration data through the existing atomic registry save/load; old manifests without the field remain compatible.
- [x] Unregister removes the model entry and its calibration data with it.
- [x] Projector reassociation marks only that model's existing profile stale and preserves it for review/recalibration; removing the projector also preserves stale history.

### 2. Registration/setup workflow

- [x] On registration with an mmproj, create an explicit calibration state (pending/calibrating/active/stale/failed).
- [~] Existing matching active profiles are reused by ordinary inference; automatic registration calibration currently runs a fresh bounded setup probe rather than discovering external evidence archives.
- [x] Registration automatically attempts one bounded calibration probe when the manager is idle and the CUDA/NVML diagnostics path is available.
- [x] Registration succeeds if calibration cannot run; pending/failed state is visible and Manage exposes a Calibrate action. Manual evidence import has been removed from the WebUI/API.
- [ ] Do not run calibration again on every application start if the saved profile still matches.

### 3. Startup and identity validation

- [x] Registry startup restores each model's calibration record.
- [x] Manager startup revalidates active profile identity after runtime monitors start, without loading model weights. When a retained worker exists, resolution uses that worker's effective runtime config.
- [x] Matching profiles remain available; an identity mismatch marks only that model stale and preserves its profile.
- [ ] Do not silently discard saved evidence/profile information when stale.

### 4. Ordinary inference path

- [x] Ordinary profile resolution reads the per-model registry record. A compatibility fallback remains only for lightweight legacy integrations that do not expose the new ModelInfo field.
- [x] Manager setup builds the same model/GPU/server/runtime identity consumed by lifecycle admission.
- [x] Ordinary CLI and WebUI image requests use the saved registry profile through the shared manager/lifecycle path.
- [x] Calibration capability remains setup-only; ordinary image/document requests use normal scheduler admission.
- [ ] Preserve request validation (image count, byte/pixel limits, MIME types) and normal scheduler/worker lifecycle.

### 5. CLI and WebUI

- [x] Expose per-model calibration status/details in CLI model info/list and WebUI Manage model rows.
- [x] WebUI exposes Calibrate/Recalibrate and CLI exposes `model calibrate`; both call the shared manager workflow. Registration attempts calibration automatically; API/WebUI evidence import has been removed. CLI evidence activation remains an explicit diagnostic/recovery tool.
- [x] Explicit diagnostic reruns remain separate from normal inference.
- [ ] Avoid a global calibration page/setting that loses model association.

### 6. Tests and documentation

- [~] Added focused registry persistence/projector-reassociation, lifecycle stale-identity, generated-fixture, registration-trigger, and API action tests; execution is still pending.
- [~] Added lifecycle coverage proving a registry-backed profile resolves without the global profile map and becomes stale on identity change; ordinary manager image-request coverage is still pending.
- [~] Added CLI diagnostic activation parser coverage and API calibration-action test. WebUI source is updated; browser acceptance is still pending.
- [ ] Reconcile `CALIBRATION_EVIDENCE.md`, `CALIBRATION_RUNBOOK.md`, `P4_CALIBRATION_RESULTS.md`, `DEVELOPMENT_STATUS.md`, and `ROADMAP.md` after implementation. Remove obsolete instructions that say the profile registry must remain permanently empty or that all ordinary image requests must remain fail-closed once this new user-approved workflow is implemented.

## Existing P4 evidence to reuse

The 2026-12-13 16-GPU-layer / 6,144-context matrix is complete: 15/15 runs, 543 CUDA samples, minimum CUDA free memory 647,967,540 bytes (617.95 MiB). Do not rerun this matrix merely to integrate registry persistence.

- Archive: `/home/hramos/bettervramd-calibration/session-20261213-132932/p4-calibration-results.tar.gz`
- Archive SHA-256: `a4247e368d2b11a148792f679985c51e506e9a42af1f4b3893edea584bf7c25d`
- Evidence SHA-256: `9cba7022cc750eb8a867154e14a429557605b0b8c59edf3cc7b8ff7d46de24ad`
- Model: `Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M`
- Projector: matching BF16 mmproj.
- Candidate envelope: JPEG/PNG; max 4 images; max 1,228,800 pixels/image; max 4,915,200 aggregate pixels; max 4,053,930 aggregate encoded bytes.
- `additional_vram_headroom_mb=1` in the temporary candidate is a placeholder, not a validated safety margin. Preserve that qualification if the candidate is imported/activated.

The matrix used isolated calibration processes; it did not itself prove repeated persistent-worker SLEEP/WAKE behavior. Do not conflate that limitation with the new registry-persistence task or demand rerunning the completed matrix. Any additional live hardware acceptance must be narrowly scoped and explicitly agreed with the user.

## Explicit exclusions / anti-drift rules

- Do not create a global calibration setting/file as the primary source of truth.
- Do not calibrate on every image/document request.
- Do not force the user to repeat the completed 15-case P4 matrix.
- Do not make registration fail merely because calibration cannot run immediately.
- Do not silently enable a profile against a changed model/projector/GPU/runtime identity.
- Do not silently drop stale profile/evidence records.
- Do not claim the 1 MiB placeholder is a proven safety reserve.
- Do not treat this task as permission for broad GPU stress testing or unrelated P4 rework.
- Do not change unrelated UI, scheduler, model-loading, VRAM reserve, or llama.cpp behavior unless a concrete dependency requires it.

## Progress log

| Date | Progress |
|---|---|
| 2026-12-13 | User confirmed per-model calibration at registration, saved in the existing model registry/cached metadata, restored and checked at application startup, then reused automatically for ordinary inference. This document records the agreed task before implementation. |


## Implementation progress — 2026-12-13

- Registry now persists per-model multimodal calibration state in the existing atomic manifest. Registration with an mmproj starts at `pending`; manifests predating the field still load.
- Projector reassociation marks only that model's saved profile `stale` and preserves it; removing the projector also retains stale history.
- Lifecycle profile resolution now uses the saved model record. Startup restores and identity-checks active profiles after monitors start; changed identities become `stale` while retaining the profile for review.
- Added `vramd calibration activate EVIDENCE --build-manifest ...`, which fully verifies evidence against current artifacts/GPU/runtime before storing the profile.
- Added API evidence import endpoint `POST /v1/models/{model}/calibration` and WebUI per-model status/import action. Imported WebUI profiles are marked experimental and must match the current runtime identity.
- Added registry persistence/projector reassociation tests and CLI activation parser test. These have not yet been executed.
- Remaining: add/execute focused tests; verify the API import endpoint's artifact checks; ensure status rendering and import interaction work in browser; decide whether registration should offer a one-click calibration capture/run workflow (registration remains non-blocking and marks pending when no saved profile exists).

- Follow-up commits through `7742cfc` added registry record validation, exact artifact checks for WebUI imports, CLI list status, and retained-worker runtime matching. No tests or browser checks have been executed from this editing session; do not mark acceptance complete until the user runs the focused validation.
- CLI and WebUI both now expose per-model profile activation/import; normal image admission resolves the persisted profile, not a calibration session.
- Startup/runtime follow-up: if a profile is marked stale only because the current runtime configuration does not match (for example, before a model-specific retained worker is awake), the resolver can reactivate it when the exact saved identity becomes current again. The profile remains preserved throughout.
- Registration completion now explicitly reports whether multimodal calibration is pending, so the setup state is visible immediately rather than implying calibration already happened.

- Latest source checkpoint: `2d76939` (2026-12-13). Focused tests added but not executed; no browser acceptance has been claimed.
- Focused validation when pulling this branch: `.venv/bin/pytest tests/test_model_registry_persistence.py tests/test_multimodal_admission.py tests/test_calibration_cli.py tests/test_api_server.py -q` and `node --check vramd/web/app.js`.

## Automatic setup implementation — 2026-12-13

- Registering a model with an mmproj now attempts calibration automatically when the manager is running, the inference queue is idle, no different model is active, and physical GPU/CUDA/NVML diagnostics are available.
- Setup generates deterministic 1,280 × 960 JPEG/PNG fixtures and runs one bounded four-image request through the manager-owned retained worker. The request is diagnostic-only, uses the existing one-request calibration capability, and must return the same worker to sleep.
- The provisional profile admits up to four JPEG/PNG images, 1,228,800 pixels per image, 4,915,200 aggregate pixels, and the normal 16 MiB aggregate request-byte limit. It reserves an additional 64 MiB in admission and rejects a probe whose minimum CUDA free memory falls below the greater of the configured minimum-free and runtime-overhead reserve.
- Successful profiles are stored directly in the model registry with fixture hashes, measured minimum CUDA free memory, sample counts, worker PID, and an explicit experimental marker. This is a one-probe setup profile, not a repeatability-certified production envelope.
- If the manager is busy, the worker cannot safely be prepared, telemetry is unavailable, or the probe fails, registration remains successful and the profile stays pending/failed. Manage provides a Calibrate action to retry; an existing valid profile is preserved if a recalibration attempt fails.
- An interrupted calibrating state is recovered on startup. A previous active/stale profile is preserved and revalidated; otherwise the model returns to pending.
- The WebUI/API manual evidence-import flow has been removed. Sealed evidence capture/verify/run/activate remains in the CLI for explicit diagnostics and recovery.
- The P4 15-case matrix was not rerun. The new one-probe setup is separate and does not claim the same repeatability evidence.
- Tests added for fixture generation, automatic registration trigger, and API Calibrate route. None have been executed in this editing session; browser acceptance is also pending.

- The CLI model registration help now explains that multimodal registration may temporarily prepare the model for its probe and returns the worker to sleep; the new `model calibrate MODEL` command retries the same manager workflow.
- Lifecycle follow-up: calibration now restores the previously selected active-model pointer after a successful probe, so registering a new multimodal model does not silently change the user's chat model selection. An unhealthy retained worker is not replaced as a side effect of calibration; the model stays pending for recovery/retry.
- The CLI exposes `model calibrate MODEL_NAME` for the same shared manager workflow used by Manage → Calibrate/Recalibrate.

- Registry follow-up: stale calibration records are now permitted even when the projector is removed, so a projector change never silently destroys the previous profile. Added regression coverage for reassociation and projector removal.

- Assigning or changing an mmproj on an already registered model now triggers the same automatic calibration attempt when the manager is idle. Removing the projector preserves the prior profile as stale history and does not attempt calibration.


## Current implementation boundary and deferral (2026-12-14)

This document preserves the P4-specific design history and implementation handover. Some original design wording above was superseded during implementation:

- Per-model experimental P4 profiles and the managed calibration workflow are isolated from ordinary image inference. Normal image requests do **not** require or consult a P4 profile; they continue through the standard lifecycle and resource-safety admission path. Do not restore a per-request or ordinary-inference P4 calibration gate.
- The 15-run 16-layer / 6,144-context JPEG/PNG matrix is complete and must not be repeated. Its recorded minimum was 617.95 MiB free, 105.95 MiB above the 512 MiB reserve.
- The retained-worker calibration implementation and its software regressions are present. Software tests do not establish managed multimodal SLEEP/WAKE acceptance or production profile safety.
- The user explicitly deferred P4 as a whole on 2026-12-14. Do not schedule the explicit Calibrate browser check, managed retained-worker probe, diagnostic review, or any GPU/hardware operation until the user reauthorizes P4 and a suitable stable GPU/WSL window is available.

See [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md) and [ROADMAP.md](ROADMAP.md#priority-4--multimodal-resource-accounting-and-recovery) for the current authoritative status.
