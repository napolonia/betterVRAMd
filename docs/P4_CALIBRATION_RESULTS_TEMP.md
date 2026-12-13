# P4 calibration checkpoint — 2026-12-13

Temporary evidence note for the GTX 1050 / WSL calibration session. This does not close P4 or authorize a production profile.

## Session

- Session: `/home/hramos/bettervramd-calibration/session-20261213-122817`
- Archive: `p4-calibration-results.tar.gz`
- Archive SHA-256: `ced09c8373fd1ae43367ae808b7bf2433cb25b6476e5b1671361186ee92d2ee3`
- Model: `Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M`
- Exact placement: 16 GPU layers
- Reserve: 512 MiB CUDA free VRAM
- Post-run evidence verification: passed
- No production profile was registered or enabled.

## Results

| Case | Repetitions | Result | Minimum CUDA free |
|---|---:|---|---:|
| JPEG single | 3/3 | Passed | 695.95 MiB |
| PNG single | 3/3 | Passed | 695.95 MiB |
| WebP single | 0/3 | Failed to load input on first repetition | 863.95 MiB at request start only |

JPEG and PNG completed all three repetitions and retained 183.95 MiB above the configured reserve. The equal minimum values are the recorded minima, not an averaged estimate.

The WebP run failed with `Failed to load image or audio file` immediately after the worker became ready. Its record contains only a `request_start` CUDA sample and no completed MTMD/image-processing workload, so 863.95 MiB is not a valid WebP peak measurement. Cleanup succeeded: the worker confirmed SLEEP and the process group stopped.

NVML reported 1431 MiB free at the WebP request-start sample while CUDA reported 863.95 MiB. These telemetry sources are not interchangeable on this WSL/GTX 1050 setup; CUDA remains the acceptance source.

## Scope correction

The current tested llama.cpp build did not decode the generated WebP fixture. The temporary calibration runner was therefore narrowed in commit `9c2f3148db878e69f0e1527f695802cb52588cac`:

- Candidate MIME scope is now JPEG and PNG only.
- The WebP fixture and WebP-only case are removed from the next run.
- The mixed four-image case uses JPEG, PNG, high-byte JPEG, and JPEG again.
- Remaining cases are JPEG single, PNG single, high-byte JPEG single, four JPEG images, and mixed four images, each with three repetitions.
- This is a calibration-scope decision for the current tested build, not a claim that WebP can never be supported by another llama.cpp build or decoder configuration.

The next run will produce a new session directory and must receive a fresh explicit idle-GPU confirmation before inference. Do not reuse the previous session's summary as evidence for the remaining cases.

## Current disposition

- JPEG single and PNG single: repeatability checkpoint passed at 16 GPU layers.
- WebP: excluded from the current candidate format scope due to input decode failure before image processing.
- High-byte JPEG and multi-image count/mixed cases: not yet tested.
- Candidate: not accepted.
- Production profile registry: remains empty.
- Image-bearing admission: remains fail-closed.
- 512 MiB reserve and user configuration: unchanged.


## Runner envelope follow-up

A code review of the narrowed mixed-format matrix found that its aggregate byte ceiling must count duplicate inputs in the actual four-image request, not just the unique fixture files. The runner now computes the maximum payload across the four-JPEG case and the mixed case (two JPEGs, one PNG, one high-byte JPEG), and records that value as `max_total_bytes`. The unique fixture total is retained separately as `fixture_bytes`.

Follow-up runner commit: `21db3dcd74c624a26f28a4046216935e7da086ec`. This is a preflight-envelope correction; no new calibration run or hardware inference has occurred.
