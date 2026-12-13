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


## Session 2026-12-13 13:03 UTC — context-limited multi-image attempt

- Session: `/home/hramos/bettervramd-calibration/session-20261213-130351`
- Archive SHA-256: `9f3cbca5aa4b488f147074c5a794b4539e4c2b286bb5b4fe6e2e346156fd152e`
- Model: `Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M`
- GPU layers: 16
- Captured context: 2,048 tokens
- Reserve: 512 MiB CUDA free VRAM
- Post-run evidence verification: passed.

| Case | Repetitions | Result | Minimum CUDA free |
|---|---:|---|---:|
| JPEG single | 3/3 | Passed | 695.95 MiB |
| PNG single | 3/3 | Passed | 695.95 MiB |
| High-byte JPEG single | 3/3 | Passed | 695.95 MiB |
| Four JPEG images | 0/3 | Failed before image processing | 863.95 MiB at request start only |

The four-image request contained an estimated 4,826 input tokens and was rejected because it exceeded the captured 2,048-token context. Its request-start CUDA sample is not a peak measurement. This is a context-capacity failure, not a VRAM-reserve breach.

A separate no-allocation estimate at context 6,144 reported feasible automatic placement at 19/33 GPU layers, estimated VRAM 3,179 MiB, and estimated RAM 1,559 MiB. This automatic placement is not the calibration target. The next controlled run must preserve the exact 16-layer candidate while setting context to 6,144.

### Context identity requirement

Context size is part of the sealed calibration runtime identity. Therefore the nine successful 2,048-context single-image runs cannot be combined as same-identity evidence with a 6,144-context multi-image run. To validate one coherent candidate at context 6,144, repeat the complete five-case matrix at that context and exact 16 GPU layers. The previous 2,048-context results remain useful historical evidence, but do not qualify the 6,144-context candidate.

Runner update: commit `5ececd6aa5b0833b1163a2f4fef88a2f897fbf34` sets process-local `VRAMD_CONTEXT_SIZE=6144` by default (overridable with `P4_CONTEXT_SIZE`), captures that context in evidence, and records it in the summary. It does not edit TOML or persistent user overrides. The existing per-run idle-GPU confirmation remains required.

- Candidate: not accepted.
- Production profile registry: empty.
- Image-bearing admission: fail-closed.
- 512 MiB reserve: unchanged.


## Session 2026-12-13 13:29 UTC — 6,144-context matrix completed

- Session: `/home/hramos/bettervramd-calibration/session-20261213-132932`
- Archive: `/home/hramos/bettervramd-calibration/session-20261213-132932/p4-calibration-results.tar.gz`
- Archive SHA-256: `a4247e368d2b11a148792f679985c51e506e9a42af1f4b3893edea584bf7c25d`
- Model: `Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M`
- Exact placement: 16 GPU layers
- Captured context: 6,144 tokens
- Reserve: 512 MiB CUDA free VRAM
- User reported: **Matrix complete.**
- Runner reported: evidence only; no production profile was registered or enabled.
- Fixture images were excluded from the archive; run records retain fixture hashes and dimensions.

The archive completion message alone does not expose per-case repetitions, CUDA minima, or any failure details. Those measurements must be extracted from the archived run records before deciding whether the candidate meets the 512 MiB reserve acceptance criterion. Do not mark the candidate accepted based only on the matrix-complete message.

### Lifecycle coverage caveat

This matrix was executed by the temporary runner's one-request-per-process workflow, not through a single persistent betterVRAMd shell-managed worker. Consequently, it is evidence for the captured per-run calibration workload and must not be represented as validation of repeated managed SLEEP/WAKE across the matrix. The ordinary text-only lifecycle test documented separately did validate load, inference, user-confirmed sleep/wake, unload, and manager shutdown.

For a follow-up managed multimodal lifecycle validation, prefer one persistent `vramd shell` manager/worker and exercise sleep/wake between requests, with a single final unload. Preserve the completed archive and its evidence; do not rerun this matrix merely to change orchestration unless the extracted measurements reveal a specific gap requiring it.

- Candidate acceptance: pending inspection of archived run records.
- Production profile registry: remains empty.
- Image-bearing admission: remains fail-closed pending full P4 acceptance.
- 512 MiB reserve: unchanged.
