# Multimodal calibration runbook

## Normal user workflow

Multimodal calibration is per registered model and is stored in that model's existing registry entry. Users do not import evidence files as part of normal setup.

1. Register a GGUF model with its matching mmproj.
2. When the manager is running and idle, registration automatically attempts one bounded calibration probe.
3. The probe creates deterministic 1,280 × 960 JPEG/PNG fixtures, prepares the selected GPU placement with a provisional 64 MiB additional admission reserve, and submits one four-image request through the manager-owned scheduler/worker path.
4. CUDA phase diagnostics and matching NVML samples are collected. The probe must complete, return the same worker to sleep, and retain at least the greater of the configured minimum-free and runtime-overhead reserve.
5. On success, the profile and a diagnostic summary are saved in that model's registry entry. The profile is marked experimental because setup uses one probe, not the full repeatability matrix.
6. If the manager is busy, the worker cannot be prepared safely, diagnostics are unavailable, or the probe fails, registration still succeeds. The model remains pending/failed and Manage offers a **Calibrate** action for a later retry.

Existing valid profiles are preserved if a recalibration attempt fails. Interrupted calibration states are recovered on startup. A matching profile is restored and reused by ordinary CLI/WebUI image requests; calibration is not repeated per request or on every application start.

## Current automatic probe envelope

- Four images in one request: JPEG, PNG, high-quality JPEG, JPEG.
- 1,280 × 960 pixels per image; 4,915,200 aggregate pixels.
- JPEG and PNG only; WebP is not included in this setup probe.
- 16 MiB aggregate encoded-byte admission ceiling.
- 64 MiB additional admission headroom, applied to a copied resource budget.
- Probe must complete with complete CUDA phase diagnostics, matching NVML sample count, same worker PID, and final sleeping state.
- Pillow must be installed for fixture generation; if it is unavailable, registration succeeds and calibration remains pending.
- Minimum observed CUDA free memory must meet `max(minimum_free_vram_mb, runtime_overhead_reserve_mb)`.

This is a practical experimental setup profile, not a repeatability-certified production envelope. The 64 MiB headroom is a provisional admission cushion, not a value derived from a multi-run estimate-versus-measurement study. The profile record retains this qualification and the actual probe measurements.

## Diagnostic CLI

Evidence capture, verification, isolated diagnostic runs, and evidence activation remain available for troubleshooting and recovery. They are not required for normal registration or image inference.

```bash
.venv/bin/python -m vramd calibration capture MODEL_NAME \
  --gpu-layers GPU_LAYER_TARGET \
  --llama-source ~/llama.cpp \
  --build-manifest /path/to/bettervramd-build-manifest.json \
  --profile-spec /path/to/profile-spec.json \
  --output /path/to/evidence.json

.venv/bin/python -m vramd calibration verify /path/to/evidence.json \
  --gpu-layers GPU_LAYER_TARGET \
  --llama-source ~/llama.cpp \
  --build-manifest /path/to/bettervramd-build-manifest.json \
  --profile-spec /path/to/profile-spec.json
```

`calibration activate` is a diagnostic/recovery operation for a previously captured, sealed evidence record. It is not the normal model registration path. The WebUI/API deliberately do not expose evidence-file import.

## Existing P4 evidence

The 2026-12-13 P4 16-GPU-layer / 6,144-context JPEG/PNG matrix completed 15/15 runs and collected 543 CUDA samples. Its global minimum CUDA free memory was 617.95 MiB, above the 512 MiB reserve. The archive SHA-256 is `a4247e368d2b11a148792f679985c51e506e9a42af1f4b3893edea584bf7c25d`.

That matrix remains valid historical evidence for its exact model/projector/server/GPU/runtime identity. It was not rerun for the automatic setup implementation. It used isolated one-request-per-process runs and does not prove repeated retained-worker SLEEP/WAKE. The automatic setup performs a separate single managed probe and marks its profile experimental.

Do not repeat the 15-case P4 matrix merely to integrate registry persistence or automatic setup. Preserve the configured free-VRAM reserve and do not claim the P4 candidate's 1 MiB placeholder was a validated headroom margin.

## Failure and recovery

- `pending`: setup could not run yet, commonly because the manager was busy or telemetry was unavailable.
- `failed`: a probe was attempted but did not complete or satisfy the reserve/lifecycle checks.
- `stale`: a saved profile no longer matches the model, projector, server, GPU, driver, or runtime identity.
- `active`: a saved profile matches the current identity and is available to ordinary inference.

Use Manage → **Calibrate** to retry a pending or failed model, or **Recalibrate** to replace an active profile. The CLI equivalent is `.venv/bin/python -m vramd model calibrate MODEL_NAME`. A failed recalibration preserves an existing still-valid profile. If the worker was quarantined or the calibration reservation could not be released, restart the manager before retrying.

Ordinary image/document requests never start a calibration session. They use the saved per-model profile through the normal scheduler and lifecycle path.
