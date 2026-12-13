# P4 calibration results — 2026-12-13

This is the durable result record for the 16-GPU-layer, 6,144-context JPEG/PNG calibration matrix on the GTX 1050 / WSL environment. It records the measured candidate envelope only. It does **not** close P4 or authorize a production admission profile.

**Historical snapshot:** statements below that the profile registry was empty describe the state at the time of this P4 run. The later automatic per-model setup workflow creates separate experimental profiles from a bounded managed probe; it does not activate this P4 candidate or rerun the 15-case matrix.

## Session and immutable artifacts

- Session: `/home/hramos/bettervramd-calibration/session-20261213-132932`
- Archive: `/home/hramos/bettervramd-calibration/session-20261213-132932/p4-calibration-results.tar.gz`
- Archive SHA-256: `a4247e368d2b11a148792f679985c51e506e9a42af1f4b3893edea584bf7c25d`
- Evidence file: `Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M-gpu16-evidence.json`
- Evidence SHA-256: `9cba7022cc750eb8a867154e14a429557605b0b8c59edf3cc7b8ff7d46de24ad`
- Model: `Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M`
- Projector: matching `mmproj-Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-BF16.gguf`
- GPU: NVIDIA GeForce GTX 1050, 4,096 MiB, physical UUID `GPU-46d17b4f-6c07-73d1-19f4-acf151a89737`
- NVIDIA driver: `551.86`
- llama.cpp source branch/revision and exact server/build/library identity are sealed in the evidence and build manifest inside the archive.
- Exact placement: **16 GPU layers**
- Context: **6,144 tokens**
- Parallel requests: **1**
- Threads: **4**
- Configured CUDA free-VRAM reserve: **512 MiB**
- Runtime overhead reserve: **512 MiB**
- Automatic budget: disabled; GPU overcommit: disabled
- Production profile registry: empty; no profile was registered or enabled.

## Candidate envelope measured

- MIME types: static JPEG and PNG only.
- Maximum images per request: 4.
- Maximum pixels per image: 1,228,800 (1,280 × 960).
- Maximum aggregate pixels: 4,915,200.
- Maximum aggregate encoded bytes: 4,053,930.
- Proposed profile ID in evidence: `p4-temp-16gpu-1280x960`.
- Proposed additional headroom: 1 MiB. This was a calibration placeholder, **not** a derived production recommendation.

WebP is excluded from this candidate because the tested llama.cpp build rejected the WebP fixture before image processing. This is a scope limitation for this build/configuration, not a universal claim that WebP cannot be supported.

## Matrix result

Five cases were run three times each. All 15 run records report complete status, return code 0, completed request status, no run error, and no cleanup error.

| Case | Repetitions | Result |
|---|---:|---|
| JPEG single | 3/3 | Complete |
| PNG single | 3/3 | Complete |
| High-byte JPEG single | 3/3 | Complete |
| Four JPEG images | 3/3 | Complete |
| Mixed four images (JPEG/PNG/high-byte JPEG/JPEG) | 3/3 | Complete |

Aggregate evidence:

- Run records: **15**
- CUDA samples: **543**
- Global minimum CUDA free memory: **647,967,540 bytes**
- Global minimum in MiB: **617.95 MiB**
- Samples below the 512 MiB reserve: **0**
- Margin above reserve at the observed minimum: **105.95 MiB**
- Aggregation reported no problems.

The raw sample series shows the lowest observed free memory at the MTMD encode phase and stable subsequent samples through output decode. The raw CUDA samples and corresponding NVML observations remain separate; NVML is not substituted for CUDA free-memory acceptance.

## Scope and lifecycle caveat

The matrix runner used a **one-request-per-process** workflow. It measured the candidate image workload envelope and repeatability, but it did not prove repeated manager-owned SLEEP/WAKE on one persistent betterVRAMd worker.

A separate ordinary text-only manager lifecycle test succeeded: a retained worker was explicitly put to sleep, an inference request woke it, and the manager automatically returned it to sleep. The CLI `model sleep` command was also tested against the retained worker. This is text-only lifecycle evidence, not multimodal lifecycle evidence.

A subsequent attempt to use `calibration run` from the persistent shell failed evidence verification before image inference. The manager configuration showed `context_size=2048`, while the retained worker had been launched with `--context 6144`. No managed image inference occurred in that attempt. At that time, candidate setup could also unload an already-retained worker. Both source issues have since been corrected on `vmm-sleep-wake`: verification uses the retained worker's effective configuration, and the one-use calibration path preserves the worker/PID and returns it to sleep. The focused Python regression set passed **233/233**, the complete Python suite passed **1,184/1,184**, and the complete JavaScript suite passed **107/107** (user-run 2026-12-13). This is software validation of the implementation and regression paths, not hardware validation of managed image inference or repeated multimodal SLEEP/WAKE.

## Disposition

- **Workload envelope measurement:** PASS for the exact identity and candidate envelope above.
- **Repeated managed multimodal SLEEP/WAKE:** NOT VALIDATED.
- **Production profile:** NOT ACCEPTED / NOT ENABLED.
- **Image-bearing admission:** remains fail-closed.
- **512 MiB reserve:** unchanged.
- **Matrix rerun:** not required and must not be repeated merely to change orchestration.

The source implementation and software regression phase are complete. The remaining work is hardware acceptance only: when the GPU/WSL environment is stable and the user explicitly approves an idle-GPU window, run a bounded managed lifecycle probe against the already-measured JPEG fixture using the existing retained worker. Verify the same PID returns to sleep and preserve complete diagnostics. Do not repeat the 15-run matrix. See [ROADMAP.md](ROADMAP.md), [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md), and [CALIBRATION_RUNBOOK.md](CALIBRATION_RUNBOOK.md).
