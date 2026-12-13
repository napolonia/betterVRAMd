# P4 VRAM audit — working investigation notes

> Temporary handoff / investigation ledger. This file preserves detailed historical evidence and source investigation; it is not the canonical project status. The **Current handover snapshot** below is authoritative and supersedes older chronological notes where their status differs. Durable status is mirrored in `DEVELOPMENT_STATUS.md` and `ROADMAP.md`. Retire this file only when P4 is closed.

## Current handover snapshot — 2026-12-13

### State at handover

- betterVRAMd branch: `vmm-sleep-wake`
- betterVRAMd source HEAD at evidence capture: `80d668346fa4e7f96f27ce0d946081bcbb7c48eb`
- Matching llama.cpp source branch captured in the evidence: `bettervramd-vmm`, HEAD `fa48a80860d5d36bbae717d0b886114eaa9679aa`
- P4 source implementation and the historical hardware investigation are complete. **P4 is not closed** because no calibrated multimodal admission profile is enabled.
- The multimodal profile registry remains empty. Image-bearing requests fail closed. Text-only admission remains unchanged.
- The configured **512 MiB CUDA free-VRAM reserve** and all admission policy/configuration remain unchanged.

### Implemented source and identity boundary

- Image workload descriptors include count, encoded bytes, MIME types, per-image dimensions, maximum pixels per image, and aggregate pixels. PNG/JPEG/WebP headers are parsed without pixel decoding; animated PNG/WebP are rejected.
- Manager admission checks image-bearing requests before model preparation/backend generation and rechecks at worker reuse/lifecycle boundaries. Missing, stale, mismatched, or out-of-envelope profiles fail closed.
- Profile headroom is applied to a copied resource budget. It does not alter the original budget, RAM, minimum-free floor, or configured reserve.
- Worker start records the selected profile; SLEEP/WAKE retains it; confirmed unload/shutdown clears it.
- Profile identity includes model/projector and llama-server/optional fit-helper stat fingerprints; effective runtime/admission settings; exact GPU-layer target; logical device index; physical NVML GPU UUID, PCI bus ID, device name and VRAM capacity; and exact NVIDIA driver version. Physical identity and driver version are mandatory. No fallback to logical device index is permitted.
- Runtime file identity remains stat-based (resolved path, size, `mtime_ns`). Model/projector SHA-256 values are available from persisted registration inspection metadata. A same-size replacement preserving `mtime_ns` is a documented limitation; do not hash multi-gigabyte artifacts on every request.

### Validation checkpoint

- User-reported full suites after pixel-aware admission and compatibility cleanup: **1,082 Python + 104 JavaScript passed** (1,186 total).
- User-reported focused physical-GPU/profile tests: **7 passed**.
- After strict driver-version identity was added, the user reran the focused NVML/profile tests: **8 passed in 0.49s**.
- The full Python/JavaScript suites have **not** been rerun after the final physical-GPU/driver identity commits. The latest 8-test focused run validates the driver identity slice.
- No local build, model load, inference, GPU query, or Desktop Commander action was performed for the physical-GPU/driver identity source changes.

### Ordinary text-only model lifecycle validation — 2026-12-13

A separate, bounded hardware validation was completed on the user's GTX 1050. This validates the ordinary text-only model lifecycle; it is **not** multimodal P4 calibration and does not change P4 acceptance.

- Model: `qwen2.5-coder-3b-instruct-q4_k_m`; context 2048; parallel slots 1.
- Pre-load estimate: GPU placement, 37/37 GPU layers, estimated VRAM 2,220 MiB, estimated RAM 184 MiB, feasible. The estimate explicitly excludes some runtime/backend overhead and is not a measured allocation.
- Actual load: worker reached READY; manager status showed the worker tracked and the model awake.
- Live resource sample after load: GTX 1050 total 4,096 MiB, used 2,161.73 MiB, free **1,934.27 MiB**. This is 1,422.27 MiB above the configured 512 MiB reserve.
- Text inference returned the exact requested output: `betterVRAMd text inference OK`.
- SLEEP/WAKE: user confirmed the transition succeeded. It produced no terminal output, so this is recorded as user-confirmed rather than supported by captured transition logs.
- Unload: reported `Resources Released Yes`; manager status showed no active model, no running/tracked worker, zero retained models, and no last error.
- Shell exit returned normally.
- No config, model files, reserve settings, or llama.cpp build were changed during this validation.

This checkpoint closes the ordinary text-only load/inference/sleep-wake/unload validation for this session. It does **not** establish multimodal reserve compliance, enable a profile, or close P4. Image-bearing admission remains fail-closed and the multimodal profile registry remains empty.

### Temporary P4 calibration runner prepared — 2026-12-13

- Added `scripts/p4_calibration_temp.py` (betterVRAMd commit `4d645975cb06cef757f3edca1cea386118ceeb34`).
- The runner checks the local source/build, offers an explicit fast-forward to the current `fork/bettervramd-vmm` branch, and asks separately before rebuilding the existing `build-cuda` `llama-server` target.
- It generates a build manifest from the actual CMake cache and linked libraries, prepares JPEG/PNG/WebP plus a high-byte JPEG fixture from the existing `~/temp-image/29052010.jpg`, captures and verifies sealed evidence, and proposes a private candidate at **16 GPU layers**. This is a conservative test target after the known 20-layer reserve breach, not a pre-judged passing target.
- The initial candidate covers up to four images, all three supported static formats, the fixture's per-image pixel dimensions, and the combined fixture byte/pixel envelope. The 1 MiB candidate headroom is a diagnostic placeholder only, not a production recommendation.
- If the user confirms an idle GPU window, it runs six workload cases (JPEG, PNG, WebP, high-byte JPEG, four-image count boundary, and mixed formats), with three repetitions per case. It stops at the first incomplete run or any CUDA free-memory sample below **512 MiB**.
- CUDA phase and pool/matmul path diagnostics are enabled only in the calibration subprocess environment. Raw run records, logs, manifest, evidence, and summary are archived; fixture images are excluded from the archive.
- The script does not change configuration, reserve values, model files, or the production profile registry. It does not activate a profile. Its one-request-per-process matrix does not itself exercise SLEEP/WAKE; existing managed multimodal lifecycle evidence remains separate.
- Follow-up hardening after the first preflight attempt: runner commit `e978071ac78422f9ef2584568f1f21ebaef07e03` now reuses an existing `llama-server` by default (asks before rebuilding) and creates PNG/WebP/high-byte JPEG fixtures with ImageMagick or ffmpeg when Pillow is unavailable. The first attempt stopped at fixture preparation because Pillow was absent; no image inference occurred.
- Environment check on 2026-12-13 found no Pillow, ImageMagick, ffmpeg, vips, or Node image packages; only shared libjpeg/libpng/libwebp runtime libraries are present. To avoid installing dependencies or adding a fragile native binding, runner commit `6b5d5373f3869c5ff54695cbce2dcaa78cd01905` now performs dependency-free JPEG-header dimension inspection and a JPEG-only image-count matrix (1/2/3/4 images, 3 repetitions each). The temporary profile spec advertises only `image/jpeg`. PNG and WebP are explicitly out of scope and remain uncalibrated.
- User confirmed WSL is a disposable test environment and is comfortable installing dependencies. Runner commit `5a1a30a6be7100134a410c7588331703dffa2c6e` restores the full JPEG/PNG/WebP/high-byte JPEG matrix and explicitly requires Pillow in the project virtual environment. Install with `.venv/bin/python -m pip install Pillow`; no system Python or production environment changes are needed.

- The script has not been run through a complete calibration matrix. A separate idle-GPU confirmation is required before image inference.

### Hardware evidence: do not repeat

- The CUDA/NVML accounting offset for this GTX 1050 / WSL / driver setup was reconciled to ordinary CUDA MTMD projector tensor allocations. The stable used-memory offset was approximately **639.92 MiB**; paired free-memory values differed by **552.05 MiB**. These telemetry sources are not interchangeable.
- Controlled 20/33-layer text-only inference reached **595.95 MiB CUDA free**, 83.95 MiB above reserve. Two exact-output prompts returned OK.
- Controlled 20/33-layer image inference with the matching BF16 mmproj reached **427.95 MiB CUDA free**, breaching reserve by **84.05 MiB**. This was independently reproduced. An earlier 22/33 image run reached **411.95 MiB free**, 100.05 MiB below reserve.
- Managed inference, MTMD reconstruction, SLEEP/WAKE and clean worker shutdown were demonstrated. These lifecycle successes do not establish reserve compliance.
- The separate historical exact-text period symptom did not reproduce in the later two exact-output text runs. No raw anomalous SSE payload was captured; root cause remains unknown and separate from VRAM accounting.
- Do not repeat projector-size measurement, CUDA/NVML reconciliation, clean-shutdown checks, or the completed text/image runs absent a specific contradictory observation.

### Calibration evidence implementation — 2026-12-13

The evidence capture and verification implementation is present on `vmm-sleep-wake`.

- `vramd/core/calibration.py` captures the resolved llama-server path/stat/SHA-256 and its own `--version` output; rehashes the registered model/projector against persisted inspection records; and records the optional fit-helper identity.
- llama.cpp source provenance includes commit, tracked dirty diff digest, untracked source paths/content digest, and submodule status. The capture now rechecks Git state and rehashes untracked files after the initial pass, rejecting detected source-tree changes during capture; a tracked-mutation regression test was added but is pending execution.
- The build manifest binds the exact existing build: Ninja/Release, CUDA 12.6, SM 6.1, GCC 13.4.0, `GGML_CUDA_NO_VMM=OFF`, `GGML_CUDA_NO_POOL_VMM=ON`, CMakeCache digest, and linked CUDA library identities/hashes. No rebuild was performed.
- The configured executable resolves to the inspected `build-cuda/bin/llama-server`, SHA-256 `ecf81d8ab8d05851cc7775c931b17ddd1936552721d8baf0d6bdf54e9f90d9d4`.
- Focused calibration evidence/CLI tests passed: **14 passed in 0.86s**.
- After capture and verification, the user ran the complete Python suite: **1,099 passed in 138.32s (2:18)**, zero failures. This does not imply a new JavaScript run or GPU/image workload.
- Capture succeeded for `Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M` at **20 GPU layers**. Local evidence path: `docs/P4_CALIBRATION_EVIDENCE_TEMP.json`. Evidence SHA-256: `c69c8ed587efc1383f5fc8301e8e173947f41220048e75d8402d868ea00005e0`.
- Verification returned `verified: true` with the same evidence checksum, executable SHA-256 above, GPU UUID `GPU-46d17b4f-6c07-73d1-19f4-acf151a89737`, and GPU-layer target 20. The manager started/stopped normally; no model was loaded and no inference was run.
- The evidence checksum is an integrity checksum/stable identifier, not a digital signature. Runtime profile resolution remains stat-based; no per-request hashing was added and no profile is automatically registered or enabled.

### Next work

1. Evidence implementation, focused tests, exact build-manifest inspection, capture, and verification are complete.
2. Next is repeatable image-workload calibration in a separate, explicitly approved idle-GPU window. Do not load a model or run inference while the user is gaming.
3. Keep image-bearing admission fail-closed and the profile registry empty until every supported boundary case retains at least 512 MiB CUDA free at every observed peak. Do not infer a generic image cost from the historical 168 MiB plateau difference.

### Guardrails and acceptance

- Preserve the 512 MiB reserve, existing admission policy, local config, model files and llama.cpp build.
- Do not build, load a model, run inference, query GPU state, or use Desktop Commander unless separately and explicitly authorized.
- Do not enable a profile until a deliberately bounded image workload envelope has repeatable measurements retaining at least 512 MiB CUDA free at every observed peak.
- Keep the existing calibration matrix and repeatability criteria below as the planning basis. Do not infer a generic image cost from the historical 168 MiB plateau difference.
- The evidence-record stage is complete. Resume with calibration planning and, only in an explicitly approved idle-GPU window, the bounded image workload measurements.

---


**Repositories / refs**
- betterVRAMd: `napolonia/betterVRAMd`, branch `vmm-sleep-wake`
- llama.cpp fork: `napolonia/llama.cpp`, branch `bettervramd-vmm`
- Hardware under test: NVIDIA GTX 1050, 4 GiB, Pascal / SM 6.1, under WSL.
- Current date of this ledger: 2026-12-13.

**Matching llama.cpp source revision rechecked:** branch `bettervramd-vmm` points to `8b9a6b72fff7423fefe560546509c08be8a82f83`. Earlier findings remain tied to their noted revisions; the new diagnostic/logging findings below were checked against this current head.

## 1. P4 objective and acceptance boundary

P4 is to make measured VRAM admission and runtime accounting credible for text and multimodal workloads, including the matching MTMD projector. It is **not accepted** yet.

Hard constraints:
- Preserve the configured **512 MiB runtime free-VRAM reserve**. Do not reduce it, bypass it, or change admission policy to make a test pass.
- Do not adjust local `config/default.toml` or session budgets without explicit user approval.
- Do not launch a model, run inference, build llama.cpp, or perform GPU diagnostics without an explicit user-approved validation window. Source inspection and documentation work are safe to continue.
- Distinguish model-weight VMM from CUDA temporary-pool allocation. `GGML_CUDA_NO_POOL_VMM` and `GGML_CUDA_NO_VMM` are different switches.
- Do not infer allocator use/non-use solely from missing pool-stat output.

## 2. Live evidence already collected (do not repeat without a reason)

The live Qwen3.5 4B + matching BF16 mmproj run:
- Loaded at automatic placement of **22/33 GPU layers**.
- Completed multimodal image inference after manager-controlled SLEEP/WAKE and MTMD projector reconstruction.
- Returned to sleep and unloaded cleanly.
- Device-wide CUDA phase telemetry reached **3683.92 MiB used / 411.95 MiB free**, crossing the 512 MiB reserve by **100.05 MiB**.
- The external one-second NVML sampler reported a materially lower peak (approximately **3082 MiB used / 926 MiB free**).
- An earlier CUDA peak of **3771.92 MiB used / 323.95 MiB free** was also recorded and remains unexplained.
- Two exact-text smoke requests returned `.` instead of expected `OK`, despite scheduler/backend completion. This is a separate correctness symptom that must not be conflated with VRAM accounting.

P4 therefore remains blocked on repeatable, trustworthy measured admission and the unexplained telemetry discrepancy. The successful multimodal inference proves the lifecycle path, not reserve compliance.

## 3. Prior source investigation already completed

### 3.1 llama_context / fit-estimator accounting

Earlier source audit examined the llama.cpp context reservation path:
- `llama_context::output_reserve()`
- `model.create_memory()`
- `sched_reserve()`

Findings:
- Ordinary completion uses defaults **n_batch=2048** and **n_ubatch=512** in both the worker and the no-allocation fit helper.
- Optional layer-input and next-token device buffers are disabled in the ordinary completion context.
- The context output buffer is host-backed, not ordinary VRAM.
- Main active VRAM categories identified were model-weight VMM mappings, KV/recurrent context state, scheduler compute buffers, and MTMD projector weights/shared compute buffers.
- The fit estimator uses a **1.15×** multiplier over its represented weights/KV/recurrent/auxiliary GGUF requirements. It does not fully represent runtime compute-buffer, CUDA graph, workspace, allocator-retention, and driver/library overhead. Treat estimates as estimates, not measured allocations.
- MTMD projector allocations must be accounted for separately from main-model weights. The projector is reconstructed from its configured file on WAKE and is not preserved by model-weight VMM.

These paths and categories have already been reviewed. Re-open them only to answer a specific new question or verify a changed source revision.

### 3.2 CUDA temporary pool behavior

With the recorded build configuration `GGML_CUDA_NO_POOL_VMM=ON`, ordinary CUDA temporary allocations use `ggml_cuda_pool_leg`; model-weight VMM remains enabled because `GGML_CUDA_NO_VMM=OFF`.

Previously established allocator behavior:
- Fresh temporary-pool allocations request **105%** of requested bytes, rounded to a 256-byte boundary.
- Freed blocks can remain cached for reuse; the legacy pool cache is bounded to **256 entries**.
- The llama_context memory breakdown reports active scheduler buffer sizes. It does not directly expose temporary-pool allocation look-ahead or retained cached capacity.
- This is a plausible contributor to an accounting gap, **not a proven explanation** for the 100.05 MiB reserve breach or the larger NVML/CUDA discrepancy.

P5 separately passed at compiled source-path and representative runtime level:
- Build used Release, CUDA 12.6, SM 6.1, `GGML_CUDA_NO_POOL_VMM=ON`, `GGML_CUDA_NO_VMM=OFF`.
- The three targeted VMM CTests passed 3/3: `test-model-vmm-transaction`, `test-cuda-vmm`, `test-cuda-vmm-fault`.
- Do not reopen P5 unless a new source/runtime observation specifically requires it.

### 3.3 Instrumentation already added and attempted

Matching llama.cpp fork commits:
- `c65489de1b82a4035b04d75f58cbac4c739895e9`: opt-in `GGML_CUDA_POOL_STATS=1` counters for the legacy CUDA temporary pool (requested/fresh/reused/retained accounting).
- `eb8aa951d36f92e96a35959eb912ff96b0f4d62e`: synchronize active llama contexts before timestamped CUDA/backend phase samples and add a first-successful-MTMD-encode sample.

Runtime attempt already performed:
- `GGML_CUDA_POOL_STATS=1` was set and inherited by the worker.
- The loaded library contained the instrumentation.
- The worker's mapped library matched the built library on disk.
- A real text inference was attempted.
- **No pool-stat lines appeared.**

This was not enough to conclude that no temporary-pool allocations occurred. Do not repeat this same environment-variable run unchanged.

## 4. New source audit findings (2026-12-12)

The following was inspected in `napolonia/llama.cpp` branch `bettervramd-vmm`:

### 4.1 The pool stats are not device-wide allocation telemetry

- `ggml_cuda_pool_leg::log_stats()` reports only allocations, reuse, and frees that pass through that particular pool object.
- `new_pool_for_device()` selects among the debug pool (`GGML_CUDA_POOL_DEBUG`), the temporary VMM pool when compiled/enabled, and the legacy pool.
- The recorded `GGML_CUDA_NO_POOL_VMM` build flag excludes the temporary VMM-pool branch. It does **not** disable the separate model-weight VMM buffer type.
- Therefore direct CUDA backend allocations, model-weight VMM mappings, cuBLAS workspaces, and CUDA/driver internals are outside legacy pool stats.

### 4.2 Direct allocations outside temporary-pool stats

- `ggml_backend_cuda_buffer_type_alloc_buffer()` routes ordinary CUDA backend buffer allocation through `ggml_cuda_device_malloc()`, except when the separate VMM buffer type is selected.
- `ggml_backend_cuda_context::cublas_handle()` allocates its cuBLAS workspace directly with `cudaMalloc` and registers it using `cublasSetWorkspace`.
- On the recorded GTX 1050 / Pascal configuration, the configured cuBLAS workspace size is **4 MiB per initialized stream handle**.
- Pinned host allocations use `cudaMallocHost`; these are host memory and must not be counted as device VRAM.

### 4.3 Temporary-pool use still expected in quantized matmul

- Quantized MMVQ and MMQ code paths explicitly allocate temporary activation/quantization scratch with `ggml_cuda_pool_alloc`.
- The MMVQ path includes a pooled Q8_1 scratch allocation.
- `ggml_cuda_should_use_mmvq()` allows small batches up to `MMVQ_MAX_BATCH_SIZE` (8), subject to type/architecture-specific thresholds.
- Therefore the direct-allocation findings explain why pool statistics cannot account for total device usage, but do **not** explain why no pool-stat lines appeared during the earlier quantized-model inference.

### 4.4 Continued source findings (2026-12-12)

- Rechecked the fork branch: `bettervramd-vmm` now points to `8b9a6b72fff7423fefe560546509c08be8a82f83`. Earlier pool and dispatch conclusions were established at `eb8aa951d36f92e`; the new diagnostic/logging audit below is against the current head.
- `ggml_cuda_pool_leg::log_stats()` is called synchronously on fresh allocations, reuse, and frees. It is not dependent on pool destruction. The only destructor-adjacent event is `cache-flush`, and that is emitted only if cached bytes are actually flushed. Therefore a missing shutdown event cannot explain the absence of all earlier pool-stat lines if this legacy pool was used.
- `GGML_CUDA_POOL_STATS` is read into a function-local static the first time `log_stats()` is called. It must be set before the first logged pool event. The previous run recorded that it was inherited by the worker; no evidence indicates it was changed late.
- `GGML_CUDA_POOL_DEBUG` is also read once. If true, `new_pool_for_device()` selects `ggml_cuda_pool_debug` before considering the temporary VMM pool or legacy pool. The debug pool calls direct `cudaMalloc`/`cudaFree` and has no pool stats.
- betterVRAMd's `vramd/worker/process.py` constructs the worker environment using `os.environ.copy()` and then adds worker-specific `VRAMD_*` values. Thus `GGML_CUDA_POOL_DEBUG` propagates from the API process if it was set there. The previous API/worker value is not recorded.
- The recorded build configuration `GGML_CUDA_NO_POOL_VMM=ON` excludes the temporary VMM pool branch; it does not disable model-weight VMM. Consequently, for that build, the temporary pool selector distinction is debug pool versus legacy pool.
- On SM 6.1, the NVIDIA MMQ-few route is unavailable because its implementation requires Ampere MMA. For supported quantized small-batch matmuls, `ggml_cuda_mul_mat()` checks MMVQ after early cuBLAS fallback guards and MMVQ can allocate Q8_1 scratch through `ggml_cuda_pool_alloc`. The dispatcher can still select cuBLAS for unsupported src1/dst types, unsafe padding/view cases, or when MMVQ/MMQ predicates do not match. Exact route in the prior Qwen run is not recoverable from static source alone.
- The current source's pool stats provide pool-local event/capacity totals only. They do not account for direct backend allocations, model-weight VMM mappings, cuBLAS workspaces, or driver/library allocations.

### 4.5 Exact loaded build metadata: limitation

The GitHub branch confirms source revision, not the exact runtime binary or its CMake cache. The previous test recorded that the mapped worker library matched the built file on disk, but the ledger does not preserve the binary hash/path or the effective compile definitions from that run. We cannot retroactively establish those facts from repository source. At the next approved local diagnostic, inspect the existing build's `CMakeCache.txt` and the mapped worker library identity without rebuilding or loading a model. In particular record `GGML_CUDA_NO_POOL_VMM`, `GGML_CUDA_NO_VMM`, `GGML_CUDA_FORCE_CUBLAS`, `GGML_CUDA_FORCE_MMQ`, CUDA architecture, library path, and SHA-256.

### 4.6 Opt-in pool and matmul path diagnostics

Implemented in `napolonia/llama.cpp`, branch `bettervramd-vmm`, head `8b9a6b72fff7423fefe560546509c08be8a82f83`:
- `GGML_CUDA_PATH_STATS=1` logs selected pool implementation at `ggml_backend_cuda_context::new_pool_for_device()` and first-use records for each central `ggml_cuda_mul_mat()` route per logical CUDA device.
- Pool records include logical/physical device, stream, selected implementation, compute capability, and relevant build/runtime switches. Matmul records include route, tensor types/dimensions, and early cuBLAS fallback reason.
- The flag is disabled by default, cached on first use, and does not change allocation, VMM, admission, reserve, or synchronization behaviour.
- Source-only review; not built or run. Compilation/runtime verification still needs separate approval.

### 4.7 Google-suggested allocator and logging checks

Inspected the current fork at `8b9a6b72fff7423fefe560546509c08be8a82f83`:
- `DEBUG_CUDA_MALLOC` exists in `ggml/src/ggml-cuda/ggml-cuda.cu` around the legacy `ggml_cuda_pool_leg::alloc()` implementation. The nearby `// #define DEBUG_CUDA_MALLOC` is commented out; the blocks are compile-time guarded.
- In the legacy pool, the guarded log runs only after a fresh allocation. `nnz` counts currently cached/free pool entries, `max_size` is the largest cached/free block, `pool_size` is the pool's currently retained allocation capacity, and `requested` is the current request. It is not a high-water mark, does not report every allocation/reuse/free, and does not provide total device VRAM attribution.
- The VMM-pool implementation has separate `printf` allocation/free messages under the same macro, but the recorded `GGML_CUDA_NO_POOL_VMM=ON` build excludes that temporary VMM pool. Model-weight VMM remains a separate path.
- `DEBUG_CUDA_MALLOC` is compiled into a `.cu` translation unit. The reliable way to enable it is a CUDA-target compile definition (for example `add_compile_definitions(DEBUG_CUDA_MALLOC)` in `ggml/src/ggml-cuda/CMakeLists.txt`) or a CUDA compiler definition. Do not assume putting it only in `CMAKE_CXX_FLAGS` enables the CUDA preprocessor guard. No build was performed to test this.
- `GGML_BACKEND_LOG_LEVEL` does not appear in the inspected fork sources. The common llama.cpp logger instead exposes `-lv` / `--log-verbosity` (also `LLAMA_ARG_LOG_VERBOSITY`) with debug level 5. Backend `GGML_LOG_DEBUG` messages flow through the configured GGML logger callback and may be filtered by the common logger threshold.
- Verbose backend logging can expose selected diagnostics, scheduler graph/node details, and some pool allocation-failure/cache-flush messages. It is not a complete allocation ledger, does not report all CUDA allocator requests, and does not establish a device-wide peak. Treat it as supplementary, not a substitute for `GGML_CUDA_PATH_STATS` or synchronized CUDA/NVML samples.
- Source locations checked: `ggml/src/ggml-cuda/ggml-cuda.cu` (around lines 529-720 and VMM pool blocks), `ggml/src/ggml-cuda/common.cuh`, `ggml/src/ggml-cuda/CMakeLists.txt` (CUDA compile definitions/options), `ggml/src/ggml-backend.cpp` (scheduler graph debug output), `common/log.cpp`, `common/log.h`, `common/arg.cpp` (verbosity option/env), and `common/common.cpp` (logger initialization/verbosity reporting).
- No build, model load, inference, or GPU diagnostics were performed.
## 5. Source map: already inspected

llama.cpp branch: `bettervramd-vmm`.

| Area | Source file / symbol | What was established |
|---|---|---|
| Context reservations | `src/llama-context.cpp` (or current equivalent): `output_reserve()`, `sched_reserve()` | Context output, scheduler reservation and fit-estimator coverage |
| CUDA pool selection | `ggml/src/ggml-cuda/common.cuh`: `new_pool_for_device()`, `ggml_cuda_pool_leg` | Pool selection and pool-local stats/cache behavior |
| CUDA backend buffers | `ggml/src/ggml-cuda/ggml-cuda.cu`: `ggml_backend_cuda_buffer_type_alloc_buffer()` | Ordinary device allocation path |
| cuBLAS workspace | `ggml/src/ggml-cuda/common.cuh`: `ggml_backend_cuda_context::cublas_handle()` | Direct workspace allocation outside pool stats |
| Matmul dispatch | `ggml/src/ggml-cuda/ggml-cuda.cu`: `ggml_cuda_mul_mat()` | Selects MMVQ/MMQ/MMQ-few or cuBLAS fallback |
| MMVQ selection/scratch | `ggml/src/ggml-cuda/mmvq.cu`: `ggml_cuda_should_use_mmvq()`, `ggml_cuda_op_mul_mat_vec_q()` | Batch/type/architecture selection and pooled Q8_1 scratch |
| MMQ-few selection/scratch | `ggml/src/ggml-cuda/mmq-few.cu`: `ggml_cuda_should_use_mmq_few()` and pool allocations | Alternate quantized path and temporary scratch |
| Build definitions | `ggml/src/ggml-cuda/CMakeLists.txt` | `GGML_CUDA_NO_POOL_VMM`, graph-related compile definitions |
| Model-weight VMM | `ggml/src/ggml-cuda/ggml-cuda-vmm.cu` | Separate VMM mapping implementation |

Repository links:
- [CUDA backend](https://github.com/napolonia/llama.cpp/blob/bettervramd-vmm/ggml/src/ggml-cuda/ggml-cuda.cu)
- [CUDA common/pool implementation](https://github.com/napolonia/llama.cpp/blob/bettervramd-vmm/ggml/src/ggml-cuda/common.cuh)
- [MMVQ implementation](https://github.com/napolonia/llama.cpp/blob/bettervramd-vmm/ggml/src/ggml-cuda/mmvq.cu)
- [MMQ-few implementation](https://github.com/napolonia/llama.cpp/blob/bettervramd-vmm/ggml/src/ggml-cuda/mmq-few.cu)
- [CUDA build configuration](https://github.com/napolonia/llama.cpp/blob/bettervramd-vmm/ggml/src/ggml-cuda/CMakeLists.txt)
- [CUDA VMM implementation](https://github.com/napolonia/llama.cpp/blob/bettervramd-vmm/ggml/src/ggml-cuda/ggml-cuda-vmm.cu)

## 6. Investigation ledger / next actions

### Completed
- [x] Record P4 live reserve breach and CUDA-vs-NVML discrepancy.
- [x] Audit context output, scheduler reservations, fit helper, and principal memory categories.
- [x] Identify the temporary pool's 105% fresh-allocation behavior and bounded retained cache.
- [x] Add pool stats and synchronized CUDA phase instrumentation in the matching fork.
- [x] Attempt `GGML_CUDA_POOL_STATS=1` during real inference; no lines observed.
- [x] Verify worker inherited the setting, loaded library contained instrumentation, and mapped library matched the built file.
- [x] Confirm P5 compile-time temporary-pool selection and model-weight VMM separation.
- [x] Identify direct backend-buffer and cuBLAS workspace allocations outside temporary-pool counters.
- [x] Confirm quantized MMVQ/MMQ code contains explicit temporary-pool allocations.

### Next source-only tasks
- [x] Inspect `ggml_cuda_pool_leg::log_stats()` and its call sites. Stats are emitted on fresh allocation, reuse, and free events; pool destruction is not required.
- [x] Inspect `GGML_CUDA_POOL_DEBUG` handling and worker environment construction. A nonzero value selects the direct-allocation debug pool, which emits no pool stats; the worker inherits the API environment. Whether it was set in the prior API/worker remains unknown.
- [x] Recheck the llama.cpp branch/source SHA. Exact runtime binary metadata cannot be established from GitHub; record it during the next approved local diagnostic without rebuilding.
- [x] Trace source dispatch conditions for SM 6.1. MMQ-few is unavailable; quantized small-batch decode can select MMVQ and its pooled Q8_1 scratch. Exact per-tensor dispatch for the prior run remains unproven without runtime dimensions/type evidence.
- [x] Implement opt-in pool-selector and central matmul-route diagnostics in `ggml/src/ggml-cuda/ggml-cuda.cu`; current llama.cpp fork head: `8b9a6b72fff7423fefe560546509c08be8a82f83`. `GGML_CUDA_PATH_STATS=1` enables one pool-selection record per pool construction and first-use records for each matmul route per logical CUDA device. Records include physical/logical device, stream, selected pool, relevant compile-time switches, compute capability, route, tensor types and dimensions. Disabled by default. Source-only review; not built or run.
- [x] Inspect `DEBUG_CUDA_MALLOC` and its compile guards. Confirmed it provides limited legacy-pool cache/request diagnostics, not a peak or complete allocation trace; a CUDA-target compile definition is the reliable enablement route.
- [x] Inspect backend logging controls. `GGML_BACKEND_LOG_LEVEL` is absent from the inspected source set; common llama.cpp verbosity is controlled through `-lv` / `--log-verbosity` or `LLAMA_ARG_LOG_VERBOSITY`, with debug level 5. Backend debug logs are supplementary, not a VRAM ledger.
- [x] Implement and source-review correlated output-bearing decode-batch snapshots in `napolonia/llama.cpp` commit `940bebbef6f68fd72a09e43a61ce63c1a58dcd5d`: opt-in `GGML_CUDA_PHASE_STATS=1`, no redundant synchronization, monotonic + Unix timestamps, and PCI device identity. Not built or run.
- [ ] Reconcile synchronized CUDA `cudaMemGetInfo` phase samples with timestamp-correlated NVML samples and betterVRAMd admission estimates. Compare idle baseline, post-CUDA-context initialization, post-model/projector load, post-inference, post-sleep, and post-unload. Record device identity, timestamps, total/free/used memory, and process-level usage where available. Do not assume CUDA context overhead alone explains the prior direction of discrepancy: CUDA showed about 514 MiB less free memory than the one-second NVML sample.

- [ ] Close the separate exact-text smoke investigation only after the raw llama.cpp SSE payload from a reproduction is inspected. Source trace completed through the delivery path (2026-12-12):
  - In `napolonia/llama.cpp` branch `bettervramd-vmm`, `tools/server/server-ipc.cpp` streams each `http_response->next(chunk)` chunk as the IPC event `data` string. It does not parse or rewrite the SSE payload.
  - `vramd/worker/ipc.py` dispatches the IPC `data` string directly to the registered callback. `vramd/inference/llama_cpp.py::_request()` passes it directly to `consume_sse()`.
  - `_generate_chat_completion()` parses each SSE `data:` JSON event and appends a non-empty string `choices[0].delta.content` verbatim to `state["text"]`; the corresponding content callback receives the same string. The non-streaming path returns `choices[0].message.content` verbatim.
  - `vramd/api/server.py::_stream_completion()` forwards content callback strings into the API SSE `delta.content` field without punctuation normalization. Conversation persistence stores `result.text` unchanged. `_is_incomplete_chat_result()` treats only empty/whitespace text as incomplete, so a literal `.` is accepted as a completed answer.
  - No punctuation insertion or substitution was found in the inspected IPC, inference, API streaming, or persistence path. If the symptom reproduces as a streamed chat completion, the period must already be present in a parsed upstream `delta.content` (or arise before that boundary, e.g. model/template/prompt behavior); this remains unproven until the raw event is captured.
  - Separate framing defect/risk: `consume_sse()` processes only events terminated by `\n\n` and does not flush a final non-empty `state["buffer"]` after IPC completion. This can drop a final unterminated SSE event (including terminal metadata), but cannot manufacture the already observed `.`. The same final-buffer pattern exists in the legacy completion parser; focus the symptom investigation on chat.
  - Next source-only action: inspect existing parser tests and add/adjust a synthetic unit test for final unterminated SSE handling only if a code change is requested. Do not infer the original raw SSE content from the persisted result. A real raw-event capture requires a separately approved inference window.  - Keep this correctness thread separate from VRAM accounting.- [x] Present the proposed diagnostic to the user and obtain approval before implementation. User approved source-only implementation; hardware validation remains separately unauthorized.

### Hardware validation (not authorized yet)
- [ ] User approval and idle-GPU window before any build, model load, inference, or GPU diagnostic.
- [ ] Repeat controlled test with unchanged 512 MiB reserve and unchanged admission policy.
- [ ] Capture synchronized CUDA and NVML samples at comparable phases, including after MTMD encode and during inference.
- [ ] Capture allocator/pool category totals and actual selected matmul path.
- [ ] Demonstrate repeatable reserve compliance before closing P4.

## 7. Session handoff rules

At the start of every P4 session:
1. Read this file first.
2. Check the current llama.cpp branch/commit against the source revision referenced by these notes.
3. Review only the unchecked items in section 6.
4. Update this ledger immediately after each investigation, including negative findings and exact source paths/symbols inspected.
5. Do not redo checked work unless the source revision changed or a specific new observation invalidates a prior conclusion.
6. Keep permanent docs concise: only promote stable findings, decisions, acceptance status, and remaining blockers to the roadmap/status/log.


## 8. CUDA/NVML comparison refinement and implemented diagnostics

Google's explanation is useful as a checklist of layers, but the PyTorch-specific distinction between `memory_allocated()` and `memory_reserved()` does not directly apply to llama.cpp. The relevant comparison here is CUDA runtime device-wide free/total memory versus NVML device/process memory, plus llama.cpp's own tracked buffer and pool categories.

The prior direction matters: CUDA phase telemetry showed approximately 3,683.92 MiB used / 411.95 MiB free, while the one-second NVML sampler showed approximately 3,082 MiB used / 926 MiB free. CUDA therefore reported roughly 514 MiB less free memory. Generic CUDA-context overhead does not by itself explain that direction, because context/driver allocations ordinarily reduce device-wide free memory as seen by CUDA as well. Potential causes still include non-synchronous sampling, different sampling times, process/device scope, allocations that changed between samples, and reporting semantics. Treat the discrepancy as unresolved.

### Phase-snapshot synchronization and correlation audit (source review, 2026-12-12)

Inspected the exact local llama.cpp revision recorded in section 9 (`eb8aa951d36f92e96a35959eb912ff96b0f4d62e`), including `tools/server/server-context.cpp`, `tools/mtmd/mtmd.cpp`, `tools/mtmd/mtmd-subcontext.cpp`, `ggml/src/ggml-backend.cpp`, `ggml/src/ggml.c`, and `ggml/src/ggml-cuda/ggml-cuda.cu`.

- Correction to the initial concern about MTMD synchronization: `encode_mtmd_chunk()` calls `mtmd_batch_encode()` before its first-encode snapshot. MTMD's `mtmd_subcontext::encode()` executes `ggml_backend_sched_graph_compute()`, and that function calls `ggml_backend_sched_graph_compute_async()` followed by `ggml_backend_sched_synchronize()` across all scheduler backends. Therefore, for this synchronous MTMD batch-encode path, the projector graph is complete before `mtmd_batch_encode()` returns; `server_log_device_memory_snapshot()` then additionally synchronizes the main llama context. The first-successful-MTMD-encode sample is consequently a post-encode sample, not an unsynchronized projector sample.
- `ggml_time_us()` is a monotonic clock: POSIX uses `clock_gettime(CLOCK_MONOTONIC)`; Windows uses elapsed `QueryPerformanceCounter` from its initialized start. It is not wall-clock time. An external NVML collector running in the same WSL/Linux clock domain can use `time.monotonic_ns()` for direct monotonic correlation; a Windows-side collector has a different clock domain and needs wall-clock correlation or an explicit clock mapping.
- `server_log_device_memory_snapshot()` records only `ggml_backend_dev_name(device)`, not the CUDA PCI bus ID. The CUDA backend internally stores `pci_bus_id` in its device context, but this generic snapshot does not emit it. Device name alone is insufficient to disambiguate identical devices or map a CUDA logical device to an NVML physical handle robustly.
- `ggml_backend_cuda_get_device_memory()` calls `cudaMemGetInfo()` and divides both free and total by `physical_share_count` for virtual devices sharing a physical GPU. This is a per-logical-device share, not the raw physical-device total. The recorded GTX 1050 configuration appears to be a single logical CUDA device, so the division should be by one; verify the runtime device count/share in the next approved diagnostic rather than assuming.
- Cold-start coverage gap: the first-load path calls `common_init_from_params(params_base)` and only then emits `load-after-main-model-and-context-create`; there is no corresponding pre-load CUDA-context baseline on initial worker startup. The `wake-before-main-model-restore` phase exists for sleep/wake cycles, but it is not a substitute for a first-start baseline. The current post-load sample also combines main model weights and context creation, so it cannot split their individual contributions. There is likewise no per-request post-text-inference phase sample; the one-time MTMD sample covers only the first successful multimodal encode per process.
- Snapshot call sites in `tools/server/server-context.cpp`: after the first successful MTMD batch encode (once per process due to a function-local static atomic); before/after MTMD release during sleep; after main context release; after model VMM unmap; before model restore; after main model/context restore; and after MTMD initialization/reconstruction. There is no generic post-text-inference snapshot at every request. The first-MTMD snapshot is intentionally one-time per process, so later multimodal requests will not generate another such phase record.
- The memory snapshot is device-wide CUDA/backend free/total accounting, not allocation attribution. It has no NVML process attribution and no wall-clock timestamp. Preserve the existing samples, but pair them with external NVML device/process inventory, monotonic timestamps in the same clock domain, wall-clock timestamps, and PCI bus identity.
- No source change or build was made. These findings refine the next approved validation plan; they do not resolve the historical ~514 MiB CUDA/NVML free-memory discrepancy.

### Opt-in llama.cpp diagnostics

Implemented in `napolonia/llama.cpp`, branch `bettervramd-vmm`, head `8b9a6b72fff7423fefe560546509c08be8a82f83`:
- `GGML_CUDA_PATH_STATS=1` logs selected temporary pool at each `new_pool_for_device()` construction, including logical/physical device, stream, pool implementation, compute capability, and relevant build/runtime switches.
- The same flag logs the first occurrence of each central `ggml_cuda_mul_mat()` route per logical device: FWHT prepass, early cuBLAS fallback, MMVF, transposed MMVF, MMF, MMVQ, MMQ-few, MMQ, FP8, and final cuBLAS. Records include source/destination tensor types and dimensions, plus early-fallback reason.
- Existing `GGML_CUDA_POOL_STATS` remains separate and pool-local. `GGML_CUDA_PATH_STATS` does not imply pool stats and does not change allocator selection.
- No per-operation synchronization, allocation policy, model placement, VMM behavior, or 512 MiB reserve changes were made.
- Source-only implementation and inspection only. The path-stats enable flag is cached on first use to avoid repeated environment lookups in the matmul hot path. GitHub compare against the pre-diagnostic source shows four commits changing only `ggml/src/ggml-cuda/ggml-cuda.cu` (103 additions, 9 deletions). No build, model load, inference, or GPU diagnostics performed. Compilation/runtime verification remains pending explicit validation approval.

### Current betterVRAMd NVML monitor limitations (source review, 2026-12-12)

Inspected `vramd/monitor/gpu.py` on `vmm-sleep-wake`: 
- `GPUMonitor.get_snapshot()` calls `nvmlDeviceGetMemoryInfo()` for device-wide total/used/free memory, plus optional utilization, temperature, and power state.
- `GPUMemorySnapshot` contains no wall-clock or monotonic timestamp, PCI bus/device identity, per-process memory usage, or sampling sequence number. It records the device name and configured NVML device index only.
- The in-app snapshot therefore cannot by itself support the required phase-aligned CUDA/NVML reconciliation or attribute memory to the worker process. Any previous one-second external NVML sampler is supplementary evidence unless its timestamp, PCI identity, and process inventory were independently captured.
- Do not change runtime admission based on this monitor output. For the next approved validation, add an external timestamped NVML collector or extend diagnostics in a separately reviewed change; collect process usage where NVML/WSL exposes it, and correlate using PCI identity plus wall/monotonic timestamps.

### Controlled comparison sequence for the next approved hardware window

1. Before worker start: timestamped NVML device and process inventory; CUDA reading is not available until a CUDA context exists.
2. After worker CUDA initialization, before model load: synchronized `cudaMemGetInfo` and NVML device/process readings.
3. After model weights and projector load.
4. After synchronized inference phases, including first successful MTMD encode where applicable.
5. After manager-controlled sleep.
6. After unload and worker shutdown.

At each comparable phase record monotonic and wall-clock timestamps, CUDA device identity/PCI bus identity, NVML device/process usage, CUDA total/free memory, and relevant betterVRAMd admission estimates. Capture the existing CMake cache and mapped worker-library path/hash before interpreting compile-time switches. Keep the 512 MiB reserve unchanged. A one-second NVML sampler may miss short peaks, so retain phase-aligned samples and use the external sampler as supplementary evidence rather than the sole comparator.

## 9. Local build/process preflight (2026-12-12)

User ran the requested read-only checks in WSL. This is recorded to prevent asking for the same baseline again.

### Existing `~/llama.cpp/build-cuda` state

- Local branch: `bettervramd-vmm`.
- Local HEAD: `eb8aa951d36f92e96a35959eb912ff96b0f4d62e` (`Synchronize CUDA phase memory snapshots`).
- Recent local history also includes:
  - `c65489de1` — `Correct CUDA pool stats formatting and cache count`
  - `0ef71a6b9` — `Add opt-in CUDA temporary pool accounting`
  - `30d5b6897` — cancellation test change
- CMake cache values:
  - `GGML_CUDA=ON`
  - `CMAKE_CUDA_ARCHITECTURES=61`
  - `GGML_CUDA_NO_POOL_VMM=ON`
  - `GGML_CUDA_NO_VMM=OFF`
  - `GGML_CUDA_FORCE_CUBLAS=OFF`
  - `GGML_CUDA_FORCE_MMQ=OFF`
  - `CMAKE_CXX_FLAGS=` (empty)
  - `CMAKE_CUDA_FLAGS=` (empty)
- Thus this local build enables CUDA for SM 6.1, disables the temporary CUDA pool VMM path, but leaves model-weight VMM enabled. Neither cuBLAS nor MMQ is globally forced.
- The build directory contains two library generations:
  - Active symlink targets, dated Dec 11: `libllama.so.1.1.0`, `libggml-cuda.so.1.1.1`, `libggml-base.so.1.1.1`.
  - Older unreferenced files, dated Nov 25: `libllama.so.1.0.0`, `libggml-cuda.so.1.0.0`, `libggml-base.so.1.0.0`.
- Active symlinks are `libllama.so -> libllama.so.1 -> libllama.so.1.1.0`, and correspondingly for ggml-cuda and ggml-base. Therefore the Dec 11 generation is the current default library set in this build directory.
- SHA-256 hashes recorded for reproducibility:
  - `libllama.so.1.0.0`: `f23d4c5c3207dede44e2c55613bc7891684280e8678a32931f160d3e419d2aad`
  - `libggml-cuda.so.1.0.0`: `6063cf9aa3f3ec67cf49f5a8897b73da159e66eb584a5080a62db7cb2e7f2218`
  - `libggml-base.so.1.0.0`: `e1bafb338936a77b1b2b16048af08882b809acab6e0251151beb3ff2a69ed050`
  - `libggml-cuda.so.1.1.1`: `cdf908502678e4118a5e832ecde8749f05f1f1e391fb02262651e7a914734052`
  - `libllama.so.1.1.0`: `ae81d4be284cf7ed0b52815fd012b63556e14e31ab7fb190829100b3c167edc8`
  - `libggml-base.so.1.1.1`: `2547196bdab8a7ab0fe9cf9f60d90312e0501754163ac2719b4626c4d816c596`

### Instrumentation and process state

- Source grep in the local checkout found `DEBUG_CUDA_MALLOC` and its guarded blocks in `ggml/src/ggml-cuda/ggml-cuda.cu` (around lines 529-884).
- The same grep did **not** find `GGML_CUDA_PATH_STATS`, pool-selection logging, or matmul-route logging. This is consistent with the local checkout being at `eb8aa951`, older than the later source-audited diagnostic head `8b9a6b72`. Do not assume the newer path diagnostics are present in this local checkout.
- No `vramd.api`, worker, `llama-server`, or `llama-cli` process was running during the check.
- The interactive shell had none of the checked variables set: `GGML_CUDA_POOL_DEBUG`, `GGML_CUDA_POOL_STATS`, `GGML_CUDA_PATH_STATS`, `GGML_BACKEND_LOG_LEVEL`, or `LLAMA_ARG_LOG_VERBOSITY`.
- Because no API/worker was running, the effective environment of the prior test was not inspected. An empty interactive-shell environment does not establish what the API or worker inherited at test time.
- No worker-mapped library path was available to inspect. The symlink listing establishes the build directory's current default targets, but does not retroactively prove which exact library file the earlier worker mapped.
- No build, model load, inference, or GPU diagnostics were performed during this preflight.

### Avoid repeating this preflight

The local branch/HEAD, CMake cache switches, library generations/symlink targets, all six library hashes, source instrumentation grep, running-process check, and current-shell environment check have now been collected. Do not ask the user to repeat these same commands unless the build/source state changes or a new runtime process needs its mapped-library identity/environment inspected.

**Remaining distinction:** the source-audited diagnostic implementation at `8b9a6b72` is not present in the user's currently reported local checkout at `eb8aa951`. Before any approved hardware validation, decide whether to update the local fork to the diagnostic source and build it in the approved window. Do not rebuild or run anything as part of this source-only preflight.

### Text-inference snapshot placement audit (2026-12-12)

Inspected `tools/server/server-context.cpp` in `napolonia/llama.cpp`, branch `bettervramd-vmm`, current source revision used for this audit:
- `server_context_impl::decode()` computes `has_output` for the current batch, calls `llama_process(...DECODE...)`, and, on successful decode when `has_output` is true, calls `llama_synchronize(ctx_tgt)` before returning. This is the clearest already-synchronized observation point for ordinary text-generation decode work.
- The following `post_decode()` samples tokens and performs completion/stop processing. The sampling path also synchronizes the context. There is no phase snapshot in either path today.
- A diagnostic snapshot immediately after the existing successful-output synchronization in `decode()` could record one sample per output-bearing decode batch without introducing a new synchronization. It would be a batch-level sample, not a per-request final sample; concurrent slots may contribute to the same batch, and it may record intermediate generation rather than only completed responses. It should therefore be explicitly labelled (for example, `inference-after-output-decode-batch`) and gated/rate-limited if log volume is a concern.
- Calling the existing `server_log_device_memory_snapshot(phase, ctx_tgt)` at that point would perform a second `llama_synchronize()`. A no-extra-sync variant or an explicit already-synchronized parameter would avoid redundant synchronization. Do not add a snapshot call blindly without accounting for this.
- `send_final_response()` is not a clean universal insertion point: its four current call sites include ordinary completion stop paths, audio end-of-stream, and an empty-prompt response. It can also be reached from different lifecycle paths. Any completion-only final sample would need a type/validity guard and a guarantee that the context is synchronized, rather than assuming every call represents completed text inference.
- The initial-load sample is emitted only after `common_init_from_params(params_base)` has created the model and context. There is no existing pre-model-load sample. A proposed pre-load sample must be reviewed carefully because querying CUDA backend memory may itself initialize or touch the CUDA runtime/context; it should not be described as a passive pre-existing-context baseline unless that behaviour is verified. External NVML inventory before worker/CUDA initialization remains the clean physical-device baseline.
- Existing synchronized MTMD encode sampling remains valid: the projector encode path completes its scheduler graph and synchronizes backend work before the phase sample, which additionally synchronizes the main llama context.
- No source change, build, model load, inference, or GPU diagnostic was performed. This is a placement/design audit only.

**Recommended diagnostic design for review (not implemented):**
1. Keep the existing synchronized MTMD sample.
2. Add an opt-in, clearly labelled output-decode-batch sample after the synchronization already performed in `decode()`; do not add another sync.
3. If a distinct final-request sample is needed, instrument the completion lifecycle with an explicit completion-type and synchronized-state contract rather than placing an unconditional snapshot in `send_final_response()`.
4. Add both wall-clock and monotonic timestamps, and expose CUDA PCI identity in the diagnostic record so external NVML samples can be correlated. Keep the existing 512 MiB reserve and all admission decisions unchanged.
5. Treat the first-load baseline as an external NVML-before-start measurement unless a non-perturbing CUDA-context baseline can be demonstrated.

### CUDA PCI identity exposure audit (2026-12-12)

Follow-up source inspection found that PCI identity is already exposed through the generic ggml backend device-properties API; a CUDA-specific accessor should not be necessary:
- `ggml_backend_dev_props` in `ggml/include/ggml-backend.h` includes `device_id`, and `ggml_backend_dev_get_props()` fills the structure.
- The CUDA backend stores `pci_bus_id` in `ggml_backend_cuda_device_context`, populates it with `cudaDeviceGetPCIBusId()`, and assigns it to `props->device_id` in `ggml_backend_cuda_device_get_props()`.
- The server snapshot can therefore obtain the PCI identity through the generic device-properties API and log `props.device_id` alongside the backend device name, without reaching into CUDA-private structures.
- Important side effect: the CUDA implementation of `ggml_backend_dev_get_props()` also calls `ggml_backend_cuda_device_get_memory()`, which selects the CUDA device and calls `cudaMemGetInfo()` (then applies virtual-device share division). Fetching properties is therefore not a metadata-only/passive operation; it performs the same memory query and CUDA runtime touch already used by the current snapshot.
- The PCI identifier may include a `-vN` suffix for virtual devices sharing one physical GPU. Preserve the full logical identifier in logs, and retain the physical PCI portion separately if matching NVML physical handles. Record logical device index/share count as well; do not compare a divided logical-device memory figure directly to raw physical NVML memory without accounting for the share.
- No source change or build was made.

### Follow-up: snapshot helper and decode-batch semantics (2026-12-12)

Inspected the exact helper and decode call sites in `tools/server/server-context.cpp`:
- `server_log_device_memory_snapshot()` currently performs `llama_synchronize(ctx)` whenever a context is supplied, then samples each GPU/iGPU backend device. Calling it after the successful-output synchronization in `decode()` would therefore synchronize twice unless the helper gains an explicit already-synchronized mode or a separate no-sync implementation.
- `decode()` synchronizes after successful `llama_process(...DECODE...)` only when `has_output` is true. That flag is computed from `batch.tokens[i].output`; it does not, by itself, prove that the batch represents generated text or a completed user request. The server loop also uses this decode path for non-chat task types, with embedding/rerank/decision handling in `post_decode()`.
- Consequently, the safe generic label is an output-bearing decode-batch phase, not `text-inference-complete`. It is a shared device-wide sample and can include work from multiple concurrent slots. A text-only diagnostic would require filtering task/slot participation and still would not make a batch sample equivalent to a final per-request measurement.
- The current helper captures `ggml_time_us()` after its optional synchronization, so its monotonic timestamp denotes the sample point. To correlate with wall-clock NVML logs, add a system-clock timestamp captured adjacent to it. Keep monotonic time as the primary same-WSL-clock correlation field.
- `ggml_backend_dev_memory()` already calls the backend memory query. Fetching `ggml_backend_dev_props()` for `device_id` also invokes the CUDA device memory query in this backend, so avoid requesting both properties and memory separately if a single properties call can supply memory and PCI identity. Confirm the generic API's exact property fields and semantics before changing the helper.
- The least ambiguous opt-in implementation is a helper parameter describing whether the context is already synchronized, plus a clearly named output-bearing-batch phase emitted only after `ret == 0 && has_output`. The helper must still document that other CUDA streams/processes may be active and that the measurement is device-wide, not attributable to the batch.
- No code change or build was made. This corrects the earlier shorthand: the existing `has_output` gate is not sufficient to call the sample a text-inference-only measurement.

### Text-task and multimodal batch filtering audit (2026-12-12)

Inspected `server_task`, `server_slot`, and `common_batch` in `tools/server/server-task.h` and `tools/server/server-context.cpp` at the audited `bettervramd-vmm` source:
- `common_batch::render()` preserves each token's `id_slot` and `output` flag in the rendered view. The original `batch.tokens` also carries `id_slot`, so the decode sub-batch can be inspected to identify every slot contributing tokens.
- The server task enum distinguishes `COMPLETION`, `INFILL`, `EMBEDDING`, `RERANK`, `DECISION`, `TRANSCRIBE_RT`, `REALTIME`, and `TTS` (plus control/management tasks). `need_sampling()` is true for completion, infill, TTS, and realtime transcription; therefore `need_sampling()` is not a suitable text-only filter.
- `REALTIME` conversations drive a separate decode path. `TRANSCRIBE_RT` has its own audio-stream state and can enter the shared decode machinery. `TTS` also uses the shared decode machinery but is a distinct audio-generation task. Exclude all three from a text-generation-only sample.
- `EMBEDDING`, `RERANK`, and `DECISION` can also mark output-bearing prompt positions. Thus `has_output` alone cannot distinguish text generation. Their explicit task types make them excludable.
- Ordinary text generation is represented by `SERVER_TASK_TYPE_COMPLETION` and `SERVER_TASK_TYPE_INFILL`. However, these task types can still carry multimodal prompt content: a slot has an `mbatch` for MTMD prompt chunks, and the batch renderer can include those embeddings. A strict text-only diagnostic must exclude a completion/infill slot while its MTMD batch is present, and should also exclude any slot with an active audio stream or realtime state.
- A conservative candidate filter for a genuinely text-only output-bearing decode sub-batch is: at least one output-bearing token; every distinct `id_slot` represented in that sub-batch resolves to an active slot whose task type is completion or infill; and none of those slots has an MTMD batch, audio stream, or realtime state. If any token maps to an invalid/released slot, or any task/state is unknown, skip the sample rather than guessing.
- This filter still produces a shared device-wide sample, not per-request attribution. It only establishes that all server slots represented in that sub-batch are ordinary text completion/infill work; unrelated CUDA work, other server threads, and other processes may still affect the device-wide memory reading.
- For better auditability, log the distinct participating slot IDs/task types and the sub-batch token count with the phase record. Avoid logging prompt content, user text, or generated output.
- `slot.mbatch` is reset with the slot and is populated during MTMD chunk preparation; `slot.audio_stream` and `slot.rt` explicitly identify audio/realtime modes. This provides concrete state markers for the conservative exclusion rule.
- No source change, build, model load, inference, or GPU diagnostics were performed.

**Recommendation:** implement the opt-in generic output-bearing decode-batch snapshot first, then optionally add a stricter `text-completion-decode-batch` subtype using the conservative all-participants filter above. Keep the generic record even when the stricter filter rejects a mixed/multimodal batch. Do not treat either record as allocation attribution or a completed-request peak.


### Source-only follow-up: correlated output-decode snapshots (2026-12-12)

Implemented in `napolonia/llama.cpp`, branch `bettervramd-vmm`:

- Commit: [`940bebbef6f68fd72a09e43a61ce63c1a58dcd5d`](https://github.com/napolonia/llama.cpp/commit/940bebbef6f68fd72a09e43a61ce63c1a58dcd5d) — `server: add correlated opt-in CUDA phase snapshots`.
- `server_log_device_memory_snapshot()` now accepts an explicit `context_already_synchronized` argument. Existing call sites retain their prior synchronization behavior; the new decode-batch call skips a second synchronization because `decode()` already synchronizes after successful output-bearing `llama_process(...DECODE...)`.
- Snapshot records now include:
  - `timestamp_us`: existing monotonic `ggml_time_us()` timestamp.
  - `timestamp_unix_us`: Unix wall-clock timestamp in microseconds, captured adjacent to the monotonic timestamp.
  - `device_index`, backend device name, and `device_id` (PCI identity when supplied by the backend).
  - Free, used, and total backend memory.
- The helper now uses one `ggml_backend_dev_get_props()` call to obtain PCI identity and the memory fields together. For CUDA this still performs the CUDA memory query; it is not a passive metadata-only call. The PCI identity can carry the virtual-device suffix, so preserve the full string when correlating with NVML.
- Added opt-in `GGML_CUDA_PHASE_STATS=1` (also accepts `true`) for the phase named `inference-after-output-decode-batch`. It emits only after a successful output-bearing decode batch. It is a shared device-wide batch sample, not a per-request completion sample or allocation attribution. It can include multiple slots and is not text-only; multimodal/audio/task filtering remains deliberately out of this first implementation.
- No new synchronization, allocation policy, model placement, VMM behavior, admission change, or reserve change was introduced.
- Source-only implementation and GitHub diff inspection completed. **Not built, compiled, or run.** No model load, inference, or GPU diagnostics performed. Runtime/compile verification still requires the user's separate approval for a hardware validation window.
- The user's previously recorded local `~/llama.cpp` checkout/build remains at `eb8aa951d36f92e96a35959eb912ff96b0f4d62e`; this new source commit is not present in that local checkout unless explicitly pulled. Do not assume its diagnostic code is in the existing binary.

**Next source-only review:** inspect whether the new helper's backend-properties call preserves the prior memory-query semantics for every supported GPU backend, then review the diff for project formatting/API compatibility. Do not build as part of this review. Hardware validation remains unauthorized.


### Follow-up review of the correlated snapshot API (2026-12-12)

Reviewed the new call against `ggml/include/ggml-backend.h`, `ggml/src/ggml-backend.cpp`, and the CUDA backend implementation:
- `ggml_backend_dev_props` defines `memory_free`, `memory_total`, `type`, and nullable `device_id`; the documented PCI format is lower-case `domain:bus:device.function` when known.
- `ggml_backend_dev_get_props()` zero-initializes the complete properties structure before dispatching to the backend's `get_props` callback. This makes the new nullable `device_id` fallback safe.- The CUDA `get_props` callback fills `device_id` from its stored PCI bus ID and obtains `memory_free/memory_total` through the same CUDA device-memory function used by the prior `ggml_backend_dev_memory()` call. Therefore the CUDA memory-query semantics are preserved, including virtual-device share handling.
- The new helper obtains memory and PCI identity in one properties call rather than querying memory and then querying properties separately. No duplicate CUDA memory query is introduced.- Source/API review found no issue requiring a follow-up source edit. This is not a compile or runtime verification; hardware/build validation remains pending explicit approval.


### Local source update and build identity check (2026-12-12)

The user updated the existing WSL checkout manually. This supersedes the earlier local-HEAD note above; it does not mean the build was rebuilt.

**Git checkout**
- Working directory: `~/llama.cpp`.
- Branch: `bettervramd-vmm`, tracking `fork/bettervramd-vmm`.
- The configured remote used for the fork is named `fork`, not `origin`. The attempted `git pull origin bettervramd-vmm` failed with `fatal: couldn't find remote ref bettervramd-vmm`; the correct successful command was `git pull --ff-only fork bettervramd-vmm`.
- Updated local HEAD: `940bebbef6f68fd72a09e43a61ce63c1a58dcd5d`, matching the correlated snapshot source commit.
- Pull was a clean fast-forward from `eb8aa951d` to `940bebbef`; changed `ggml/src/ggml-cuda/ggml-cuda.cu` and `tools/server/server-context.cpp` (141 insertions, 16 deletions).
- `git status --short --branch` after update showed a clean worktree: `## bettervramd-vmm...fork/bettervramd-vmm`.

**Existing `build-cuda` configuration, rechecked after source update**
- `CMAKE_BUILD_TYPE=Release`
- `GGML_CUDA=ON`
- `CMAKE_CUDA_ARCHITECTURES=61` (cache type `UNINITIALIZED`, value `61`)
- `CMAKE_CUDA_COMPILER=/usr/local/cuda-12.6/bin/nvcc`
- `CMAKE_CXX_COMPILER=/usr/bin/g++-13`
- `CMAKE_CXX_COMPILER_AR=/usr/bin/gcc-ar-13`
- `CMAKE_CXX_COMPILER_RANLIB=/usr/bin/gcc-ranlib-13`
- `CMAKE_GENERATOR=Ninja`
- The earlier recorded settings remain the last observed values for `GGML_CUDA_NO_POOL_VMM=ON`, `GGML_CUDA_NO_VMM=OFF`, `GGML_CUDA_FORCE_CUBLAS=OFF`, `GGML_CUDA_FORCE_MMQ=OFF`, and empty `CMAKE_CXX_FLAGS` / `CMAKE_CUDA_FLAGS`. These were not reprinted in the latest command output, so treat them as previously recorded, not newly re-verified.

**Existing server executable and dynamic dependencies**
- `build-cuda/bin/llama-server` exists; size 30,864 bytes.
- ELF 64-bit x86-64 PIE, dynamically linked, not stripped.
- Build ID: `c311a6abe31dfda9e62a73a9dcb7a76117807db9`.
- Resolved executable path: `/home/hramos/llama.cpp/build-cuda/bin/llama-server`.
- `ldd` resolves project libraries from `/home/hramos/llama.cpp/build-cuda/bin/`, including `libllama-server-impl.so`, `libllama-common.so.1`, `libmtmd.so.1`, `libllama.so.1`, `libggml.so.1`, `libggml-base.so.1`, `libggml-cuda.so.1`, and `libggml-cpu.so.1`.
- CUDA runtime dependencies resolve from the WSL CUDA installation: `libcudart.so.12`, `libcublas.so.12`, and `libcublasLt.so.12`; `libcuda.so.1` resolves to `/usr/lib/wsl/lib/libcuda.so.1`.
- The executable's timestamp was not printed in this check. Earlier listing showed the server binary dated Dec 11; this remains an older existing binary relative to the newly pulled source until a rebuild occurs.
- No build, server launch, model load, inference, or GPU diagnostics were performed during this check.

**Avoid repeating work / next local step**
- The prior preflight already recorded the full CMake cache switches, both library generations, symlink targets, six SHA-256 hashes, instrumentation grep, process check, and shell environment check. Do not ask the user to repeat those checks without a specific reason.
- The latest check adds compiler paths, Ninja generator, exact existing server ELF Build ID, and resolved dynamic dependency paths.
- The source checkout is now current at `940bebbef`, but the existing executable and libraries have not been rebuilt from it. The next step, after confirming the existing build configuration is sufficient, is an incremental build of the existing `build-cuda` directory. Do not configure a new build directory or change compile options without need.
- Hardware validation remains subject to the user's explicit approval and an idle GPU window. Preserve the 512 MiB reserve and all admission settings.


### Incremental server rebuild after source update (2026-12-12)

User ran `cmake --build build-cuda --target llama-server -j2` in `~/llama.cpp`.

Observed result:
- Build triggered CMake regeneration (`[0/1] Re-running CMake`) and completed successfully through `[24/25] Linking CXX executable bin/llama-server`; command returned to the shell without an error.
- Regenerated configuration reports llama.cpp `1.1.0-dev`, ggml `1.1.1`, source commit `940bebbef`, Release, CUDA enabled, CUDA architecture `61` / `61-real`, CUDA host compiler GNU 13.4.0, CUDA toolkit found, and build directory `/home/hramos/llama.cpp/build-cuda`.
- NCCL was not found. The build emitted the standard warning that multi-CUDA-GPU performance may be suboptimal; this is not relevant to the single-GTX-1050 validation.
- ccache was not found; this is a build-speed advisory only.
- UI assets were unchanged and their embedding was skipped.
- No model was loaded, no server was launched, no inference was run, and no GPU diagnostics were performed.

**Status:** source revision `940bebbef` has now been incrementally built into the existing `build-cuda` tree for the `llama-server` target. The output executable/library identities have not yet been rechecked after linking. Next perform read-only post-build verification (binary Build ID/hash and required instrumentation strings/symbols, plus linked project library paths) before any server launch or GPU validation.


### Post-build binary and dependency verification (2026-12-12)

After the successful incremental rebuild, the user ran read-only verification in `~/llama.cpp`.

**Rebuilt executable identity**
- ELF Build ID: `11e399e1fae06ca356026257a394cc726f5a349f`.
- SHA-256: `ecf81d8ab8d05851cc7775c931b17ddd1936552721d8baf0d6bdf54e9f90d9d4`.
- This is the post-rebuild identity; it supersedes the earlier pre-build Build ID `c311a6abe31dfda9e62a73a9dcb7a76117807db9`.

**Instrumentation present in inspected source**
- `tools/server/server-context.cpp` contains the wall-clock timestamp field (`timestamp_unix_us`), opt-in `GGML_CUDA_PHASE_STATS` environment check, and `inference-after-output-decode-batch` snapshot call (reported source lines 65, 92, 111, and 5051).
- `ggml/src/ggml-cuda/ggml-cuda.cu` contains `GGML_CUDA_PATH_STATS` checks (reported source lines 931 and 2580).
- These grep results confirm the expected instrumentation source is present in the checkout. The rebuilt Build ID/hash confirms a new executable was linked after the successful build.

**Resolved runtime dependencies**
All listed project libraries resolve from `/home/hramos/llama.cpp/build-cuda/bin/`:
- `libllama-server-impl.so`
- `libllama-common.so.1`
- `libmtmd.so.1`
- `libllama.so.1`
- `libggml.so.1`
- `libggml-base.so.1`
- `libggml-cuda.so.1`
- `libggml-cpu.so.1`

CUDA dependencies resolve to the expected WSL installation:
- `libcudart.so.12`, `libcublas.so.12`, and `libcublasLt.so.12` from `/usr/local/cuda/targets/x86_64-linux/lib/`.
- `libcuda.so.1` from `/usr/lib/wsl/lib/libcuda.so.1`.

**Assessment and boundary**
- Post-build binary identity, expected instrumentation presence, and dynamic dependency resolution are verified.
- No missing project-library resolution or unexpected CUDA library location appeared in the supplied `ldd` output.
- This remains a read-only binary/dependency verification, not runtime proof that either opt-in diagnostic emits records or that the measured reserve is respected.
- No server launch, model load, inference, or GPU diagnostics were performed in this step.
- Next step remains a separately controlled runtime validation window. Before launching anything, check only the current relevant process state and coordinate an idle GPU window. Keep `GGML_CUDA_PHASE_STATS=1` and `GGML_CUDA_PATH_STATS=1` opt-in for the diagnostic run; do not change the 512 MiB reserve, admission settings, or model placement policy.


### Idle process and physical-GPU baseline before runtime validation (2026-12-12)

The user confirmed the betterVRAMd app is not running. The supplied process checks returned no matching entries for:
- betterVRAMd / vramd processes
- llama-server / llama-cli / llama-mtmd processes
- CUDA-related process names matched by the check

The user then ran a read-only physical GPU query:

```text
name, pci.bus_id, memory.total [MiB], memory.used [MiB], memory.free [MiB], temperature.gpu, utilization.gpu [%]
NVIDIA GeForce GTX 1050, 00000000:01:00.0, 4096 MiB, 33 MiB, 3975 MiB, 65, 0 %
```

Recorded idle baseline:
- Physical GPU: NVIDIA GeForce GTX 1050
- PCI bus ID: `00000000:01:00.0`
- Total VRAM: 4096 MiB
- Used VRAM: 33 MiB
- Free VRAM: 3975 MiB
- Temperature: 65 °C
- GPU utilization: 0%

This is a clean low-occupancy baseline at the time of sampling. The process grep is limited to the specified process-name patterns; it does not prove that no unrelated Windows/WSL process can use the physical GPU. The NVML query identifies the physical GPU and gives the baseline against which subsequent CUDA backend phase samples can be correlated.

No server was launched, no model was loaded, no inference was run, and no admission/reserve settings were changed. Preserve the 512 MiB reserve and all existing admission settings.

**Next step:** confirm that the host GPU is still available for the controlled validation window, then proceed with the minimal runtime diagnostic sequence. Do not launch the server or load a model until the user explicitly confirms the validation window.


### Active GPU budget explains the CPU-only `--gpu auto` run (2026-12-12)

The user clarified that the earlier automatic-placement failure was caused by restrictive settings previously recommended during this work. The user had already needed to relax the limits to **Max VRAM = 4000 MiB** and **Minimum Free VRAM = 256 MiB** to load this model. The current active configuration shown after the failed automatic-placement run had reverted/remained at the following restrictive values:

| Setting | Active value at this run |
|---|---:|
| GPU Enabled | Yes |
| Device Index | 0 |
| Max VRAM Mb | 1800 |
| Automatic Budget | No |
| Minimum Free VRAM Mb | 512 |
| Allow GPU Overcommit | No |
| Max RAM Mb | 4096 |
| Memory Reserve Mb | 2048 |
| Runtime Overhead Reserve Mb | 512 |
| Estimate Safety Multiplier | 1.0 |
| Default GPU Layers | 10 |
| GPU Offload | auto |
| Context Size | 2048 |

**Interpretation:** this is a policy/budget-constrained placement result, not evidence that CUDA is unavailable or that the model inherently falls back to CPU. In particular, the 1800 MiB Max VRAM cap and 512 MiB minimum-free constraint are materially tighter than the user's previously required 4000 MiB / 256 MiB settings. The `--gpu auto` request is evaluated within these active constraints; it did not override them. The latest load log corroborates this: on physical CUDA device `0000:01:00.0`, usage was 829.92 MiB before main-model/context creation and remained 829.92 MiB after MTMD initialization (3265.95 MiB free at both samples), consistent with no model/projector GPU allocations in that attempt.

This explains the latest CPU-only run. It does **not** justify changing the settings unilaterally. Do not reduce the 512 MiB reserve target, enable overcommit, or alter any budget without explicit agreement. The user's previously stated 4000 MiB maximum and 256 MiB minimum are recorded as the values they found necessary for loading this model; confirm the intended complete configuration before applying any persistent changes. Keep the P4 acceptance requirement distinct: later measured runs must still establish whether the configured 512 MiB runtime free-VRAM reserve is respected, and the historical reserve-breach/NVML discrepancy remains unresolved.

**Latest runtime evidence:** the user ran `model load Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M --gpu auto` with `GGML_CUDA_PHASE_STATS=1 GGML_CUDA_PATH_STATS=1`. The worker reported ready, but the CLI shut the manager/worker down at command completion. No inference was run in this attempt. The worker log grep returned the two latest phase samples above and no CUDA layer/offload lines in the supplied tail. Do not treat the CLI `ready` state as proof of GPU placement.

**Next step:** after the user confirms the complete relaxed settings, apply only those agreed settings, verify the active configuration, then repeat a controlled load-only run with the instrumentation flags and the existing NVML sampler. Do not run inference until separately approved. Preserve the user's explicit constraints and document measured free VRAM rather than assuming that a 256 MiB minimum means the 512 MiB P4 acceptance target has passed.

### Relaxed-budget controlled GPU load-only run and NVML correlation (2026-12-12)

The user restored the previously agreed active GPU budget values through betterVRAMd's persistent CLI overrides and verified the active configuration:

| Setting | Active value |
|---|---:|
| Max VRAM Mb | 4000 |
| Minimum Free VRAM Mb | 256 |
| Allow GPU Overcommit | No |
| Runtime Overhead Reserve Mb | 512 |

Other settings were left unchanged. The 256 MiB admission floor is not the P4 acceptance reserve; retain **512 MiB free VRAM** as the runtime acceptance target.

The user then ran a controlled **load-only** operation with both opt-in diagnostics enabled:

```bash
GGML_CUDA_PHASE_STATS=1 GGML_CUDA_PATH_STATS=1 \
  .venv/bin/python -m vramd.cli.main model load \
  Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M --gpu auto
```

The worker reached ready state. The CLI then exercised the configured sleep-before-unload path: the worker confirmed SLEEP 2.0, MTMD resources were released, the main context was released, model VMM mappings were unmapped, and the owned worker process exited. **No inference was run.**

**Synchronized CUDA phase samples from this run**

All samples identify logical device CUDA0 and physical PCI device `0000:01:00.0`:

| Phase | Used | Free |
|---|---:|---:|
| Main model + context created | 2629.92 MiB | 1465.95 MiB |
| MTMD initialization completed | 3499.92 MiB | 595.95 MiB |
| Before MTMD release during sleep | 3499.92 MiB | 595.95 MiB |
| After MTMD release | 2629.92 MiB | 1465.95 MiB |
| After main context release | 2459.92 MiB | 1635.95 MiB |
| After main model VMM unmap | 733.92 MiB | 3361.95 MiB |

The lowest synchronized phase sample was **595.95 MiB free**, which is **83.95 MiB above** the 512 MiB acceptance target. This is a narrow positive margin at the sampled phases, not a broad safety margin. The staged reduction in usage during sleep is consistent with MTMD release, main-context release, and model VMM unmap occurring in sequence.

**Independent physical NVML sampler correlation**

The user sampled physical GPU `00000000:01:00.0` at one-second intervals. During the main-model/context allocation window, NVML recorded **2620 MiB used / 1388 MiB free**. This independently corroborates the CUDA phase sample of **2629.92 MiB used** after main-model/context creation to within approximately 10 MiB on the used-memory figure.

The sampler did **not** capture the MTMD peak. The CUDA phase sample for MTMD initialization corresponds to approximately 13:22:06 UTC; the NVML sample at 13:22:06.796 already showed 1804 MiB used / 2204 MiB free, consistent with the brief MTMD allocation having been released during the immediate sleep path. The one-second sampling interval is too coarse to independently validate that short-lived peak or its reserve margin.

The NVML samples also show the main model allocation rising rapidly from the idle baseline (33 MiB used) to 2620 MiB used, then dropping after the sleep sequence. This is independent evidence that the load was genuinely GPU-backed, not CPU-only.

**Path diagnostic limitation**
The supplied `GGML_CUDA_PATH_STATS` grep returned only CUDA and CUDA_Host compute-buffer size expectation warnings. It did not include pool-selection or matmul-route records. Because this was load-only and no inference was run, no matmul route was exercised/confirmed by this run. Do not infer MMVQ, MMQ, or cuBLAS selection from these warnings.

**Assessment**

- [x] Relaxed active budget verified: max VRAM 4000 MiB, minimum-free admission floor 256 MiB, overcommit disabled, runtime overhead reserve 512 MiB.
- [x] Main-model GPU placement confirmed by synchronized CUDA telemetry and independently corroborated by physical NVML.
- [x] Load-only lifecycle reached ready and completed managed sleep/release/unload.
- [x] Lowest synchronized phase sample during this run remained above the 512 MiB reserve: 595.95 MiB free.
- [ ] Independent NVML capture of the brief MTMD peak remains outstanding; one-second sampling missed it.
- [ ] Matmul route and temporary-pool selection remain unconfirmed; no inference was run and no path records appeared in the supplied grep.
- [ ] P4 is **not closed**. A single load-only run with a narrow sampled margin does not establish repeatable reserve compliance under inference, MTMD encode, allocator retention, and other relevant runtime phases. Historical synchronized phase samples below 512 MiB and the earlier larger CUDA/NVML discrepancy remain part of the unresolved evidence.

**Next boundary:** do not change budgets, reserve, placement policy, or overcommit. Do not run inference without separate approval. The next useful runtime step, if approved, is a controlled inference/MTMD validation with the same instrumentation and a tighter/continuous NVML capture, while preserving the 512 MiB target. No inference is authorized by this load-only result.


### Controlled text-only and multimodal inference with NVML sampling (2026-12-12)

The user approved two separate one-shot inference runs using the existing betterVRAMd CLI and the same model:

- Model: `Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M`
- Matching projector: `mmproj-Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-BF16.gguf`
- Active settings remained unchanged: max VRAM 4000 MiB, minimum-free admission floor 256 MiB, overcommit disabled, runtime overhead reserve 512 MiB.
- Both runs used `GGML_CUDA_PHASE_STATS=1 GGML_CUDA_PATH_STATS=1`.
- Both used the managed `vramd run` path, not a direct llama.cpp worker invocation.

#### Text-only inference

Prompt requested a concise explanation of GPU virtual memory, with a 64-token output limit.

Observed:
- Inference completed and returned a response.
- Manager requested SLEEP 2.0 after completion; worker confirmed sleeping and the owned process group stopped cleanly.
- One-second NVML sampling recorded a minimum of **1148 MiB free** (peak sampled use **2860 MiB**).
- Relative to the 512 MiB acceptance reserve, the minimum sampled free-memory margin was **636 MiB**.
- This is sampled physical-GPU telemetry; a one-second interval can miss brief peaks.

#### Multimodal image inference

The user supplied `~/temp-image/29052010.jpg`. The command used the same model, matching BF16 projector, 64-token output limit, and a one-sentence image-description prompt.

Observed:
- Worker PID 7584 started with both model and projector, reached ready state, and returned an image-specific description.
- Manager requested SLEEP 2.0; the worker confirmed sleeping, then the owned worker process group stopped cleanly and the manager stopped.
- The user independently checked `ps aux`; no llama.cpp worker remained. The NVML sampler was still running at that point and was stopped separately.
- CSV was parsed using Python's standard CSV parser because `nvidia-smi` formats thousands separators inside memory fields.
- Corrected one-second NVML results: **3028 MiB peak sampled use**, **980 MiB minimum sampled free**, **325 samples**.
- Relative to the 512 MiB acceptance reserve, the minimum sampled free-memory margin was **468 MiB**.
- The one-second sampling interval may miss short-lived peaks. These results do not replace synchronized CUDA phase telemetry.

The lifecycle warning reported model/projector compatibility as `structurally_compatible_unverified`: metadata does not establish runtime compatibility. The successful image-specific response is positive runtime evidence for this tested model/projector/image combination, but does not establish general compatibility.

#### Combined inference assessment

| Run | Peak sampled use | Minimum sampled free | Margin above 512 MiB |
|---|---:|---:|---:|
| Text-only | 2860 MiB | 1148 MiB | 636 MiB |
| Image / MTMD | 3028 MiB | 980 MiB | 468 MiB |

- [x] Managed text-only inference completed.
- [x] Managed image inference completed using the matching projector.
- [x] Both runs completed the managed sleep and worker cleanup path.
- [x] Both one-second NVML samples remained above 512 MiB free.
- [ ] The actual CUDA matmul route and temporary-pool selection remain unverified. The supplied path-log tail contained no MMVQ/MMQ/matmul/pool-selection records; repeated sleep/VMM-unmap records were not evidence of a matmul route.
- [ ] Synchronized CUDA phase samples for the inference and MTMD encode peaks have not yet been correlated with these NVML runs. Do not treat the sampled NVML minimum as proof that no sub-second reserve breach occurred.
- [ ] P4 remains open. Earlier synchronized CUDA phase telemetry recorded a reserve breach, and the CUDA/NVML peak discrepancy remains unresolved. The new sampled inference runs are positive evidence, not sufficient to close the audit.

#### Separate WebUI follow-up observation

During the image run, the CLI provided no visible incremental progress while the non-streaming multimodal request was being processed. The user had to infer whether work was continuing. This is a user-facing observability issue, separate from VRAM accounting; the existing WebUI follow-up tracking should cover multimodal request progress / image-bearing SSE streaming. Do not create a duplicate P4 issue or treat this as a VRAM test failure. The runtime request itself completed successfully.

**Next P4 work:** correlate synchronized CUDA phase records for inference/MTMD with NVML, and obtain runtime pool-selection/matmul-route diagnostics from the rebuilt llama.cpp instrumentation. Preserve the existing reserve and admission settings. Do not repeat the successful inference runs without a specific diagnostic reason.


### Host NVIDIA / Optimus stability observations (2026-12-12)

The user identified three host-level failure patterns from experience with NVIDIA-accelerated applications on this system (GTX 1050 4 GiB under Windows/WSL, with Optimus/display hand-off in the path):

1. **Unclean GPU-process exit can leave a kernel-side hang.** An application that uses NVIDIA graphics/VRAM and exits without fully cleaning up may hang in the kernel. This has occurred both on normal exit and when forcibly terminated externally; the suspected failure is a thread remaining blocked in a kernel/driver path.
2. **Display/focus transitions while VRAM is active can trigger a hang.** Loading/using VRAM while switching windows or changing focus appears to create friction in the Optimus hand-off. The user suspects timing between integrated-graphics/system-memory and discrete-GPU/VRAM activity may contribute; this mechanism is not proven.
3. **VRAM OOM may present as a silent hang rather than a clean error.** The user has observed or suspects that an allocation or internal GPU-processing OOM can stall rather than return a useful OOM error. This remains a hypothesis about the failure mechanism, not a confirmed CUDA/driver diagnosis.

**Mitigation observed:** with betterVRAMd's current **Sleep-before-exit** cleanup policy, the system is presently running reliably. The managed worker is asked to sleep and release its GPU-backed resources before process exit; recent controlled inference runs also showed SLEEP 2.0 confirmation followed by clean worker-process-group shutdown.

**Audit implications / constraints:**
- Treat these as host/driver/Optimus stability observations and validation hazards, not automatically as betterVRAMd defects.
- Preserve Sleep-before-exit. Do not replace it with immediate worker termination or bypass the sleep/release sequence.
- Avoid focus/window switching during a controlled GPU validation window unless that transition is the explicit subject of a separately approved test.
- A silent hang must not be interpreted as proof of VRAM OOM. Capture the last visible phase, CUDA phase telemetry, NVML samples, and worker log before drawing that conclusion.
- Do not deliberately induce OOM or force-kill a GPU worker as part of routine P4 validation on this host.
- These observations do not change the P4 reserve target or the current measured results. They explain why validation should remain short, controlled, and cleanup-first.

### Controlled text inference: CUDA pool selection and matmul routes (2026-12-12)

The user repeated the managed text-only inference with llama.cpp common logger verbosity raised to TRACE so that GGML INFO diagnostics were not filtered:

```bash
LLAMA_ARG_LOG_VERBOSITY=4 \
GGML_CUDA_PATH_STATS=1 \
GGML_CUDA_PHASE_STATS=1 \
GGML_CUDA_POOL_STATS=1 \
.venv/bin/python -m vramd.cli.main run \
  -m Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M \
  -n 64 \
  "Reply with a concise explanation of what GPU virtual memory does."
```

The inference completed successfully. The worker entered the managed SLEEP 2.0 state, confirmed sleep, and its owned process group then stopped cleanly. The model/projector compatibility warning remained `structurally_compatible_unverified`; successful text inference is runtime evidence for this tested configuration, not a general metadata-compatibility guarantee.

**Runtime pool selection**

The emitted path record confirms:

- Logical/physical device: CUDA device 0.
- Compute capability: `610` (Pascal / SM 6.1).
- Selected temporary-allocation pool: `legacy`.
- `build_vmm=1`, `no_pool_vmm=1`, `no_model_vmm=0`.
- `force_cublas=0`, `force_mmq=0`, `pool_debug=0`, `pool_stats=1`.

This directly confirms the build uses model-weight VMM while selecting the legacy pool for CUDA temporary allocations. The debug pool was not selected.

**Runtime matmul routes**

The path diagnostics recorded both quantized routes for Q5_K:

| Route | src1 shape | Interpretation |
|---|---|---|
| MMVQ | `f32[2560,2,1,1]` | Small-batch vector/matrix path |
| MMQ | `f32[2560,18,1,1]` | Quantized matrix/matrix path |

The records show MMVQ for batch dimension 2 and MMQ for batch dimension 18. Both were exercised in this same text-only inference. Neither route was forced by the recorded build flags.

**Pool accounting at the end of inference**

The final cumulative pool event reported:

- Allocation requests: **9,146**.
- Fresh allocations: **6**.
- Reuses: **9,140**.
- Frees: **9,146**.
- Cached pool capacity before flush: **1,339,392 bytes** (approximately 1.28 MiB).
- Checked-out bytes: **0** at the final free event.
- A subsequent `cache-flush` event reduced `pool_bytes` and `cached_bytes` to **0**, flushing **1,339,392 bytes**.

These are pool-local cumulative counters and retained-cache figures, not total CUDA allocations, device-wide VRAM usage, or a peak measurement. Direct backend allocations, model-weight VMM mappings, cuBLAS workspaces, and driver/library allocations remain outside this pool accounting.

**Logging and phase-sample limitation**

The key to obtaining the path records was `LLAMA_ARG_LOG_VERBOSITY=4`. The common llama.cpp logger maps `GGML_LOG_LEVEL_INFO` to TRACE, which is filtered by the default INFO threshold. betterVRAMd's own `--debug` option is not required for these worker diagnostics.

Although `GGML_CUDA_PHASE_STATS=1` was set for this run, the user's supplied targeted log extraction contained pool and matmul path records but **no CUDA phase-stat records**. Therefore this run does not yet provide synchronized inference-phase VRAM readings or a CUDA/NVML peak correlation. Do not infer a VRAM peak from the pool counters.

**Assessment**

- [x] Runtime pool selection confirmed: legacy temporary pool, model-weight VMM retained.
- [x] Runtime matmul dispatch confirmed: both MMVQ and MMQ exercised.
- [x] Pool statistics confirmed substantial reuse and a clean final cache flush.
- [x] Managed inference completed and Sleep-before-exit cleanup completed cleanly.
- [ ] Synchronized CUDA phase samples for this inference were not present in the supplied log extraction; investigate the phase-stat emission/grep path before repeating inference.
- [ ] Correlate any future synchronized CUDA phase records with physical NVML sampling; one-second NVML samples may miss short-lived peaks.
- [ ] P4 remains open. The historical synchronized reserve breach and unexplained CUDA/NVML discrepancy remain unresolved. No admission budget, reserve, or overcommit setting was changed.

**Next step:** source-audit the current phase-stat emission path and its exact log format on GitHub, then use a read-only targeted log query if that can recover existing records. Do not repeat the successful inference run until a specific reason is identified. Preserve the 512 MiB reserve and Sleep-before-exit policy.

### Correction: phase-snapshot log prefix (2026-12-12)

A follow-up GitHub source check of `napolonia/llama.cpp`, branch `bettervramd-vmm`, found that the synchronized phase-snapshot helper does **not** emit a `CUDA phase-stats` prefix. Its records begin with:

```text
[betterVRAMd-memory]
```

The record includes `timestamp_us`, `timestamp_unix_us`, `phase`, device index/name, PCI `device_id`, and synchronized free/used/total memory. The opt-in decode-batch phase is named `inference-after-output-decode-batch`; the first successful MTMD encode has its own phase record.

Therefore, the earlier statement that the supplied log extraction contained no phase-stat records is provisional: the user's grep searched for `CUDA phase-stats`, which does not match the actual emitted prefix. The next step is a read-only grep for `[betterVRAMd-memory]` in the existing worker log. Do not repeat inference unless the existing log genuinely lacks the relevant records.

### Recovered synchronized text-inference phase samples (2026-12-12)

The user queried the existing worker log using the actual phase-snapshot prefix, `[betterVRAMd-memory]`. This recovered synchronized CUDA/backend samples from the same controlled text-only inference that confirmed the legacy pool and MMVQ/MMQ routes. **No additional inference run was needed.**

All records identify CUDA0 / physical device `0000:01:00.0`, total **4095.88 MiB**.

**Inference decode phase**

The supplied tail contained 20 consecutive `inference-after-output-decode-batch` records at approximately 111 ms intervals. Every one reported:

- Used: **3433.92 MiB**
- Free: **661.95 MiB**
- Margin above the 512 MiB P4 reserve: **149.95 MiB**

The same values were reported immediately at `sleep-before-mtmd-release`. This indicates a sustained sampled decode-phase plateau in this run, rather than a single isolated low-free sample. The samples are synchronized context/device-wide snapshots at the decode synchronization boundary, not allocation-level accounting or a guarantee that no shorter unsampled peak occurred.

**Sleep-before-exit release sequence**

| Phase | Used | Free | Free-memory increase |
|---|---:|---:|---:|
| Sleep before MTMD release | 3433.92 MiB | 661.95 MiB | — |
| After MTMD release | 2563.92 MiB | 1531.95 MiB | +870.00 MiB |
| After main context release | 2395.92 MiB | 1699.95 MiB | +168.00 MiB |
| After main model VMM unmap | 733.92 MiB | 3361.95 MiB | +1662.00 MiB |

MTMD release completed in **15.80 ms**. The ordered samples directly demonstrate the staged release behavior and the effectiveness of the existing Sleep-before-exit lifecycle for this run.

**Updated assessment**

- [x] Synchronized decode-phase VRAM samples recovered from the existing log.
- [x] Lowest supplied synchronized sample during decode: **661.95 MiB free**, **149.95 MiB above** the 512 MiB reserve.
- [x] Sleep sequence recorded MTMD, context, and model VMM release as separate measurable stages.
- [x] This same run confirms legacy temporary pool selection, MMVQ and MMQ dispatch, and pool cache flush.
- [ ] The margin above reserve during decode is relatively narrow; this single run does not establish repeatability across workloads or host conditions.
- [ ] Earlier historical synchronized phase telemetry below the 512 MiB target and the earlier CUDA/NVML discrepancy remain unresolved. The current synchronized values should not be retroactively substituted for samples from other runs.
- [ ] P4 remains open pending reconciliation of historical evidence and a deliberate decision on whether the present run's 149.95 MiB measured margin is adequate for acceptance. No configuration or reserve setting was changed.

The text-only inference and cleanup sequence is complete. Do not repeat it solely to obtain more samples: the existing run has now supplied the missing phase records.

### Reconciliation boundary: historical CUDA/NVML discrepancy versus latest inference (2026-12-12)

The recovered `661.95 MiB free` decode-phase samples belong to the later TRACE-verbosity diagnostic text-inference run that also emitted pool-selection, MMVQ/MMQ, and pool-stat records. **No concurrent external NVML sampler output was supplied for that run.**

Do not compare its `3433.92 MiB used` value directly with the earlier text-only NVML peak of `2860 MiB used`: those measurements came from separate runs. The difference between them is not a measured CUDA/NVML discrepancy.

The original historical discrepancy remains a separate event:
- Synchronized CUDA/backend sample: **3683.92 MiB used / 411.95 MiB free**.
- External one-second NVML sample: approximately **3082 MiB used / 926 MiB free**.
- Difference in reported free memory: approximately **514.05 MiB**.
- The historical phase helper revision did not yet record both a wall-clock timestamp and PCI device identity in the sample. The external sampler's exact phase-aligned timestamp and process inventory are not present in the current audit evidence.

The later instrumentation now records Unix and monotonic timestamps plus PCI identity, but it was not paired with NVML during the latest diagnostic inference. It therefore improves the next comparison but cannot retroactively reconcile the earlier one.

**What is reconciled now**
- The latest diagnostic inference's synchronized decode plateau is **661.95 MiB free**, 149.95 MiB above the 512 MiB reserve.
- Its ordered sleep samples show MTMD, context, and model VMM release.
- The same run confirms legacy temporary-pool selection, MMVQ and MMQ execution, and a final pool-cache flush.
- These results do not invalidate the historical 411.95 MiB free sample. Both observations remain valid for their respective runs.

**What remains unresolved**
- Whether the historical 3683.92 MiB CUDA sample and 3082 MiB NVML peak were truly phase-aligned on the same physical device and under the same concurrent-process conditions.
- Whether the historical 411.95 MiB free sample represents a genuine reserve breach for that workload/run. Until contradicted by valid evidence from that same event, retain it as a recorded breach.
- Whether current decode-phase reserve margin is repeatable across relevant workloads. One run at 661.95 MiB free does not establish a stable 149.95 MiB safety margin.

**Next lowest-risk action:** if the original NVML CSV/log from the historical breach still exists, inspect its timestamps and process/device fields against the original CUDA log before any further GPU activity. If it does not exist or lacks phase-aligned metadata, mark the old discrepancy as irrecoverable from existing evidence and plan any new paired CUDA/NVML collection only for a separately approved, controlled validation window. Do not repeat inference merely to recreate the old event. Keep the 512 MiB reserve, admission settings, and Sleep-before-exit policy unchanged.

### Final historical CSV/log correlation finding (2026-12-12)

The original sampler files were confirmed to exist. The multimodal CSV `/tmp/p4-nvml-multimodal.csv` contains 325 samples on physical GPU PCI ID `00000000:01:00.0`, spanning approximately 13:32:45–13:38:10 UTC.

Its highest sampled use was **3028 MiB / 980 MiB free**, sustained across consecutive samples at 13:34:07–13:34:14. The sampler then recorded **1820 MiB used / 2188 MiB free** at 13:34:15.876 and 13:34:16.878, consistent in time with the manager's 13:34:15 SLEEP request and 13:34:17 sleep confirmation for worker PID 7584.

The manager log independently identifies PID 7584 as the December 12 Qwen3.5-4B + matching BF16 projector multimodal worker:
- 13:33:16: worker start.
- 13:33:59: worker ready and inference begins.
- 13:34:15: manager requests SLEEP 2.0.
- 13:34:17: sleep confirmed; worker process group stops cleanly.

**Important correction to the earlier correlation attempt:** the CUDA phase record at cumulative worker-log line 3656 reports elapsed process time `2.43.322.825` and **3683.92 MiB used / 411.95 MiB free** at `sleep-before-mtmd-release`. The last explicit `===== llama-server launch` header before that line is dated **2026-12-04 20:22:11** (line 600). The elapsed timestamp also cannot fit within PID 7584's December 12 manager timeline: that worker ran from 13:33:16 to approximately 13:34:18, whereas 2m43s after its start would be approximately 13:35:59.

Therefore:
- The December 12 CSV and manager records are reliably attributable to PID 7584.
- The 411.95 MiB CUDA record is present in the cumulative llama-server log, but **cannot be attributed to PID 7584** from the available launch/session evidence.
- The NVML drop at 13:34:15 aligns with the manager's sleep transition, but it does not establish that the 411.95 MiB CUDA sample was taken during that transition.
- The earlier apparent CUDA/NVML discrepancy is **not proven to be a same-run discrepancy**. Retain the 411.95 MiB sample as historical telemetry, but mark its run identity and correlation with the December 12 NVML CSV as unknown. Do not use the December 12 CSV to validate or refute that CUDA sample.

No further local sampler/log files have yet been established as capable of resolving the missing worker-session boundary. Treat the historical correlation as unrecoverable from the evidence currently collected unless another independently timestamped worker log is found.

**P4 decision remains unchanged:** latest synchronized text decode sample was 661.95 MiB free (149.95 MiB above the 512 MiB reserve), while the historical 411.95 MiB sample remains a recorded reserve breach of unknown run identity. P4 stays open; no reserve, admission, overcommit, or cleanup policy changes are justified by this correlation investigation.

### December 12 multimodal worker: exact synchronized SLEEP 2.0 release sequence (2026-12-12)

The user supplied the surrounding raw worker-log excerpt for the December 12 multimodal worker. This resolves the phase sequence for the CUDA sample at cumulative log line 6686 and confirms that it belongs to the December 12 session, rather than the older December 4 worker record previously discussed.

**Worker/session identity**
- Manager log: Qwen3.5-4B + matching BF16 mmproj worker started at 13:33:16 UTC, became ready at 13:33:59, and entered managed sleep after inference at 13:34:15.
- Worker-log elapsed time at the pre-MTMD sample: approximately 58.124 seconds.
- Physical GPU: PCI ID `0000:01:00.0`, CUDA0, total **4095.88 MiB**.
- This is distinct from the older cumulative-log record at line 3656 (**411.95 MiB free**) whose launch/session identity was not established.

**Exact CUDA phase sequence**

| Phase | UTC timestamp | Used | Free |
|---|---|---:|---:|
| `sleep-before-mtmd-release` | 13:34:15.211045 | 3667.92 MiB | **427.95 MiB** |
| `sleep-after-mtmd-release` | 13:34:15.234893 | 2661.92 MiB | 1433.95 MiB |
| `sleep-after-main-context-release` | 13:34:15.253085 | 2459.92 MiB | 1635.95 MiB |
| `sleep-after-main-model-vmm-unmap` | 13:34:17.803880 | 733.92 MiB | 3361.95 MiB |

All samples are synchronized context/device-wide snapshots, not allocation-level accounting.

**Measured release deltas**
- Before MTMD release to after MTMD release: **+1006.00 MiB free**.
- After MTMD release to after main-context release: **+202.00 MiB free**.
- After main-context release to after main-model VMM unmap: **+1726.00 MiB free**.
- Overall pre-release to fully asleep: **+2934.00 MiB free**.
- The worker log reports MTMD release completed in **19.08 ms**. The wall-clock sample timestamps are 23.848 ms apart; preserve the logger's duration as reported and do not equate it with the entire sample-to-sample interval.

**Reserve finding**
- The pre-MTMD sample had **427.95 MiB free**, which is **84.05 MiB below** the configured 512 MiB reserve.
- This is a confirmed reserve breach in the December 12 multimodal inference run. It is not the older 411.95 MiB sample.
- The CUDA snapshot immediately before MTMD release is timestamped 13:34:15.211045. The external one-second NVML CSV's adjacent samples were 13:34:14.874 (980 MiB free) and 13:34:15.876 (2188 MiB free). The latter occurs about 642 ms after the CUDA after-main-context snapshot at 13:34:15.253085, so it is not phase-aligned.
- The NVML rise from 980 to 2188 MiB free is consistent in time with the SLEEP transition and resource release, but the one-second sampler does not locate the exact MTMD/context release boundaries. Do not compare its samples as if simultaneous with the CUDA snapshots or use them to calculate a same-instant discrepancy.
- The CUDA sequence independently establishes staged release: MTMD release first, main inference-context release second, and model-weight VMM unmap last.

**Updated assessment**
- [x] Attribute the 427.95 MiB free pre-MTMD CUDA sample to the December 12 multimodal worker.
- [x] Confirm a December 12 P4 reserve breach of **84.05 MiB**.
- [x] Recover all four synchronized sleep-phase snapshots and quantify the staged release.
- [x] Correlate the NVML sampler's post-sleep rise at coarse one-second resolution without claiming phase alignment.
- [ ] The reason for the pre-MTMD reserve breach remains to be determined. Do not assume the release sequence itself explains the allocation peak.
- [ ] The old 411.95 MiB free sample remains a separate historical record with unknown session identity; do not merge it with this December 12 event.
- [ ] P4 remains open. Preserve the 512 MiB reserve, current admission policy, and Sleep-before-exit cleanup. Do not repeat inference merely to recreate this already captured sequence.

**Next lowest-risk step:** source-audit measured-admission accounting against the confirmed multimodal peak and its separately released MTMD/context allocations. Any new GPU validation requires a separately approved window; first use existing logs/source evidence where possible.




### betterVRAMd measured-admission source audit (2026-12-12, source-only)

User cannot currently load models because of the present host/GPU situation. Continue P4 through GitHub source inspection, static reasoning, and documentation only. Do not request or initiate model loads, inference, server launches, builds, or GPU diagnostics while this restriction remains.

Reviewed current `vmm-sleep-wake` source:
- `vramd/core/budget.py`
- `vramd/models/estimator.py`
- `vramd/models/llama_estimator.py`
- `vramd/core/lifecycle.py`
- `vramd/core/manager.py`

#### Admission sequence confirmed

1. `ModelManager.load_model()` first sleeps the previous active model (when switching), then obtains a fresh resource budget, then calls the lifecycle load path.
2. `ResourceBudgetCalculator.calculate()` computes allocatable VRAM as:
   `max(0, min(max_vram_mb, free_vram_mb - minimum_free_vram_mb) - runtime_overhead_reserve_mb)`.
   The minimum-free floor and runtime-overhead reserve are cumulative, distinct deductions. This is intentional in current source; do not treat them as duplicate settings without reviewing their separate policy meanings.
3. `LifecycleController.select_model_configuration()` inspects/reuses model metadata and, when an mmproj is configured, sets `auxiliary_weight_bytes` to the projector GGUF file size.
4. `ModelMemoryEstimator` estimates GPU weights, attention KV, supported recurrent state, and auxiliary GGUF file-size headroom. It applies `safety_margin` (default 1.15) to those represented categories. It explicitly warns that computation buffers, graph/workspace allocations, and other inference runtime overhead are not included.
5. `LlamaCppMemoryEstimator` invokes `llama-fit-params` in no-allocation mode. It parses per-device model rows (model + context + compute) and optional aggregate MTMD projector rows. It does not allocate model/projector tensor weights. Its own warning explicitly says later execution-path allocations are not included.
6. `LifecycleController._apply_llama_cpp_admission()` takes the maximum of the primary estimate and the no-allocation fit estimate per RAM/VRAM, not their sum. This avoids double-counting overlapping weights/context categories. For automatic GPU placement, an over-budget fit result can cause progressively lower GPU-layer selection, with up to four attempts.

#### Confirmed limitations / potential admission gaps

**A. Supplementary fit estimate unavailable is not fail-closed.**
If the fit helper is missing, times out, exits unsuccessfully, or returns unparsable output, `_apply_llama_cpp_admission()` appends a warning and returns the original primary estimate unchanged. If that primary estimate is feasible, the load may proceed. This is a real policy choice in current code, not just a theoretical concern. It leaves the primary estimate plus configured reserve as the only protection when the supplementary estimate cannot run.

**B. The 1.15 safety multiplier is not applied to the supplementary fit result.**
The primary estimate applies its configured multiplier to weights/KV/recurrent/projector-file allowance. The parsed `llama-fit-params` values are consumed as returned, without another multiplier. This may be correct if the fit output is already a sufficiently conservative upper estimate for the categories it reports; source alone does not establish that. Do not automatically multiply it again, because that could double-pad the same represented categories. First determine the fit helper's rounding/estimation semantics and compare its output with runtime phase evidence.

**C. Projector accounting has a deliberate fallback, but needs careful interpretation.**
The primary estimator counts the full mmproj GGUF file size as auxiliary headroom, applies the primary safety multiplier, and places it on GPU when GPU layers are requested. The fit helper separately parses aggregate `MMProj <device> <total>` rows. If no projector row is returned, the fit result remains marked available but warns that the primary file-size allowance is retained. The lifecycle then compares the aggregate fit estimate with the primary estimate using `max()`. This avoids silently dropping the projector entirely, but a file-size allowance is not a measurement of MTMD's actual runtime projector and shared compute allocations.

**D. Fit-estimator output is not a complete runtime footprint.**
The helper's model rows include model/context/compute fields and MTMD may report projector plus its compute buffers as aggregate per-device totals. Its own warning says later execution-path allocations are excluded. The earlier llama.cpp audit separately identified scheduler/graph execution, temporary allocator behaviour, direct backend allocations, cuBLAS workspaces, and driver/library overhead as categories not fully represented by a no-allocation fit. Do not describe this helper as a runtime measurement or treat its output as a complete allocation ledger.

**E. Reserve semantics remain independent of model estimates.**
The 512 MiB runtime free-VRAM reserve remains outside the estimated workload budget through `runtime_overhead_reserve_mb`; the minimum-free admission floor is another separate deduction. No source change or setting change is justified merely by the December 12 runtime breach. The breach demonstrates that the current combination did not guarantee the target for that run; it does not by itself identify which estimate category was missing.

#### Corrected terminology

The class name `LlamaCppMemoryEstimator` and the current source comments use “no-allocation measurement”, but its returned values are still estimates from a fit helper, not observed runtime allocation measurements. In P4 notes and user-facing status, call this the **llama.cpp no-allocation fit estimate** or **supplementary fit estimate**. Reserve “measured runtime usage” for CUDA/NVML telemetry.

#### Audit status

- [x] Read the P4 ledger before continuing; use this ledger as the source of truth for previous runtime evidence and completed investigations.
- [x] Trace budget arithmetic and confirm the two reserve deductions are cumulative.
- [x] Trace the primary estimator categories and the 1.15 multiplier.
- [x] Trace the supplementary fit helper's command, row parsing, projector handling, and no-allocation limitations.
- [x] Trace how the lifecycle combines the estimates and reduces automatic GPU placement.
- [x] Record that supplementary-fit unavailability currently falls back to the primary estimate rather than rejecting admission.
- [x] Record that the fit estimate is not multiplied by 1.15 in the lifecycle.
- [ ] Inspect and document exact fit-helper source semantics for model/context/compute row values and MTMD projector aggregate rows in the matching llama.cpp fork; avoid re-auditing already completed context/scheduler paths unless needed for this specific comparison.
- [ ] Inspect existing betterVRAMd tests for unavailable fit-helper behaviour, missing projector rows, fit estimate greater than primary, and automatic GPU-layer reduction. Identify coverage gaps before proposing code changes.
- [ ] Decide whether unavailable supplementary fit should be warning-only or fail-closed, with explicit trade-offs and tests. Do not change policy without user agreement.
- [ ] Compare fit-helper categories against the historical 1,006 MiB MTMD release and synchronized phase telemetry. Source-only comparison cannot prove runtime peak coverage.
- [ ] Keep P4 open pending source decisions and later authorized runtime validation.

**Current operating boundary:** source and test inspection through GitHub is permitted. The user currently cannot load models; no model/GPU action is requested or required. Preserve the 512 MiB reserve, existing admission settings, and Sleep-before-exit behaviour. Do not ask the user to repeat previously recorded local preflight or telemetry collection.



#### Matching llama.cpp fit-helper source audit (2026-12-12, source-only)

Inspected the matching fork branch `napolonia/llama.cpp:bettervramd-vmm`:
- `common/fit.cpp`: `common_get_device_memory_data_impl()` and `common_fit_print()`.
- `tools/fit-params/fit-params.cpp`: estimate-only entry point and projector reporting.
- `tools/mtmd/mtmd.cpp`: `mtmd_get_memory_usage()`.

**Main-model rows**
- `common_get_device_memory_data_impl()` copies the model parameters, sets `no_alloc=true` and `load_mode=LLAMA_LOAD_MODE_NONE`, then creates a no-allocation model and a llama context.
- It obtains `llama_get_memory_breakdown(ctx)` and aggregates backend-buffer categories into per-device `model`, `context`, and `compute` byte totals, with host-backed buffers combined into the Host row.
- `common_fit_print()` prints those three categories per backend device and Host. Each category is converted to integer MiB using integer division by 1024 twice. The betterVRAMd parser therefore receives truncated whole-MiB values, not byte-precise values; small per-category rounding losses are possible.
- This is a no-allocation model/context construction and buffer-size estimate. It is not a sample of actual runtime allocations or peak device usage.

**MTMD projector rows**
- `tools/fit-params/fit-params.cpp::print_mmproj_memory()` creates default MTMD context parameters and copies the requested projector placement/device, thread count, flash-attention type, warmup setting, image token limits, and MTMD batch-token limit.
- It calls `mtmd_get_memory_usage()`. That function constructs an MTMD context in estimate-only mode, obtains shared backend compute-buffer totals via `ctx->backends->get_mem_compute()`, then adds the weights for the vision/audio/generation-audio models. The result is aggregated per backend device.
- The helper emits one `MMProj <device> <total_mb>` row per device. It does not split projector weights from MTMD compute buffers. Host-backed CPU/iGPU/accelerator allocations are normalized to `Host`.
- If MTMD cannot produce any backend memory rows, the helper logs a warning and omits projector rows. betterVRAMd detects this and preserves the primary projector file-size allowance, but still considers the main fit result available.
- The source confirms this estimate includes MTMD projector model weights plus shared MTMD compute buffers. It does not establish that it includes transient per-image encode allocations or the complete runtime peak. The function is an estimate-only context construction, not image encoding or runtime measurement.

**Important distinction**
The main fit rows and MTMD projector rows are complementary categories. betterVRAMd's parser sums model/context/compute rows across devices, then adds the separate MMProj totals across devices. The MTMD aggregate is not double-counted inside the main-model rows because the helper constructs/reports it separately. The lifecycle then compares this fit aggregate with the primary estimate using `max()`, not addition.

#### Existing test coverage review

Reviewed:
- `tests/test_llama_estimator.py`
- `tests/test_sleep_wake_lifecycle.py`
- `tests/test_llama_memory_estimator.py`
- `tests/test_model_memory_estimator.py`
- `tests/test_resource_budget.py`
- `tests/test_model_selector.py`

Coverage already present:
- [x] Main-model rows and separate MMProj row parsing.
- [x] Summing model/context/compute fields and projector totals.
- [x] Correct command arguments for context, GPU layers, parallel slots, threads, F16 KV cache, device, and estimate-only output.
- [x] Missing projector file, missing projector rows, projector-only rows, and CPU-only projector placement.
- [x] Missing helper executable, missing model, timeout, process-start error, and nonzero helper exit all return an unavailable result at the estimator unit-test layer.
- [x] Automatic GPU placement reduces GPU layers when the fit estimate exceeds the higher placement budget.
- [x] Explicit GPU placement is rejected when an available fit estimate exceeds budget.
- [x] Primary estimator applies its configurable safety multiplier to represented categories and fails closed for unsupported/unmodelled KV or recurrent layouts.
- [x] Budget tests cover cumulative minimum-free and runtime-overhead reserve deductions.

**Orchestration coverage gap identified**
The reviewed estimator tests prove that helper failures become `available=False`, but the lifecycle orchestration path has no corresponding test proving what happens when `_apply_llama_cpp_admission()` receives that unavailable result. The current source returns the primary estimate unchanged with a warning. Thus there is no direct test documenting that a feasible primary estimate can still pass admission when the supplementary fit helper is unavailable.

Additional useful lifecycle tests would cover:
- [ ] Fit helper unavailable + primary estimate feasible: assert current warning-only fallback behaviour (or the agreed replacement policy).
- [ ] Fit helper available but projector row omitted: assert the primary projector file-size allowance remains effective.
- [ ] Fit helper available and estimate <= primary: assert no accidental summation/double-counting.
- [ ] Fit helper available and estimate > primary: assert max() accounting and automatic layer reduction.
- [ ] Whole-MiB truncation / row aggregation: document or bound expected rounding loss.

No tests were executed. This was GitHub source/test inspection only. No code or policy changes were made.

**Next source-only action:** inspect the exact lifecycle test fixture and add focused tests only after the user agrees on the intended unavailable-fit policy. Do not silently convert warning-only fallback to fail-closed, and do not apply a second 1.15 multiplier to the fit rows without evidence. Hardware validation remains separate and is not required for this source/test audit.


#### Lifecycle admission orchestration: exact control flow (2026-12-12, source-only)

Re-read `vramd/core/lifecycle.py` around `select_model_configuration()` and `_apply_llama_cpp_admission()` (current branch source; no runtime execution).

**Call sequence**
1. `select_model_configuration()` verifies the registered model/projector metadata and adds the configured projector GGUF file size as `auxiliary_weight_bytes` before primary layer selection.
2. It temporarily adjusts the primary estimator for the requested context/parallelism, calls `selector.select(...)`, then passes that primary estimate to `_apply_llama_cpp_admission()`. A `finally` block restores the selector's original estimator even if admission raises.
3. If there is no supplementary estimator or no model path, the primary estimate is returned without supplementary admission.
4. Otherwise, the helper is invoked using the currently selected GPU-layer count and the requested context, parallelism, thread count, and optional projector path.

**Unavailable helper path**
- The lifecycle stores the unavailable result in `current.llama_cpp`, appends a warning, and immediately returns the current primary estimate.
- It does not mark the primary estimate infeasible, reduce GPU layers, retry the helper, or reject an otherwise feasible primary estimate.
- This confirms warning-only fallback as the exact current policy. It remains a policy decision requiring user agreement before changing; the source audit does not establish whether fail-closed is preferable.

**Available helper path**
- RAM and VRAM requirements are independently combined using `max(primary, fit)`, then compared with the allocatable budget.
- If both fit, the estimate is marked feasible and the combined values are stored. A warning is added only when the supplementary estimate exceeds the corresponding primary estimate.
- If the requirements do not fit and the requested GPU mode is explicit (anything other than `"auto"`) or the selected placement has zero GPU layers, lifecycle raises immediately.
- For automatic GPU placement, it derives only the positive excess of fit over primary, subtracts that excess from a copied budget, and asks the selector for a lower placement. If the selector does not reduce GPU layers, lifecycle raises rather than looping on the same placement.
- The loop permits at most four helper/placement evaluations. This means the initial placement plus up to three subsequent placements can be checked; after the fourth failed evaluation, the method raises.
- When GPU overcommit is enabled, a VRAM over-budget result may still be accepted if RAM fits and GPU layers are in use. This is an explicit exception in the current condition, not an accidental bypass. Preserve it unless the user changes the overcommit policy.

**Terminology issue in lifecycle source**
The method docstring and warning strings call these values a `measurement` (and one error mentions runtime overhead), despite the helper constructing no-allocation estimates. The audit's corrected term remains **llama.cpp no-allocation fit estimate**. A later source cleanup should rename the user-facing warning/error wording and docstring without changing behavior; keep that separate from the admission-policy decision.

**Test-file verification boundary**
- `tests/test_llama_estimator.py` directly covers helper parsing and unavailable-result conditions.
- `tests/test_model_selector.py` covers selector placement behaviour, but it does not exercise the lifecycle's supplementary-fit orchestration.
- `tests/test_sleep_wake_lifecycle.py` is a mock-only retained-worker sleep/wake suite; it is not the appropriate home for fit-admission tests.
- The earlier orchestration-coverage gap therefore remains. Before adding tests, locate the lifecycle admission test module/fixture and use a focused fake estimator plus a concrete `ModelMemoryEstimate` and `ResourceBudget`. Do not add these tests to the sleep/wake-only suite just because its name contains lifecycle.

No tests were executed. No source code or admission policy was changed. The user's current inability to load models remains the operating boundary: continue with GitHub source/test review and documentation only.


#### Focused lifecycle admission regression coverage added (2026-12-12)

The correct home for supplementary fit-admission orchestration tests is `tests/test_sleep_wake_lifecycle.py`. Despite the filename, this module already contains the `select_model_configuration()` projector/admission tests alongside retained-worker lifecycle tests. The earlier note suggesting this was a sleep/wake-only suite was too narrow; source inspection of lines around the existing fit tests confirmed it is already the established location.

Added two mock-only tests in commit `f74560c4a30fd6e4b16d966d51ad86b414943651`:
- `test_model_configuration_keeps_primary_admission_when_fit_estimate_unavailable`: verifies current warning-only fallback, preservation of a feasible primary estimate and its resource totals, and retention of the unavailable helper result/warning.
- `test_model_configuration_uses_max_not_sum_when_fit_estimate_is_lower`: verifies a lower available fit estimate does not get added to the primary estimate; primary totals remain unchanged and no unnecessary warning is emitted.

These tests document current behavior only. They do not decide or alter whether helper unavailability should eventually fail closed. Existing tests already cover available fit estimates that exceed the primary estimate, automatic GPU-layer reduction, and explicit-placement rejection.

**Validation status:** tests were added through GitHub source editing but were not executed. No local test run, build, server launch, model load, inference, or GPU operation was performed. Next safe source-only step is review the exact diff and inspect adjacent admission edge cases (including projector-row omission and automatic-placement retry bounds); run the focused CPU-only tests only when the user requests or the local test environment is available.

#### Projector-row omission and automatic-placement retry review (2026-12-12)

Rechecked current `vramd/core/lifecycle.py` and `tests/test_sleep_wake_lifecycle.py` on `vmm-sleep-wake`.

**Projector-row omission**
- The primary selector receives `auxiliary_weight_bytes` equal to the configured mmproj GGUF file size before it creates the primary estimate.
- The fit estimator can still return `available=True` when the main-model rows are valid but no `MMProj` row is present. It marks `projector_included=False` and includes an explicit warning that the primary file-size allowance is retained.
- Lifecycle combines the overall fit and primary estimates with `max()`. It does not replace the primary estimate with the lower fit estimate, nor does it discard the primary auxiliary allowance.
- Added `test_model_configuration_retains_primary_projector_allowance_when_fit_row_missing` in commit `e00c61847ec347152c8369fd6d7d591065e81cb3`. It uses a fake available fit result without projector rows and asserts that the primary RAM/VRAM totals and auxiliary projector estimate remain effective, the projector path is supplied to the helper, and the warning is retained.
- This is mock-only regression coverage. It was not executed.

**Automatic-placement retry bound**
- `_apply_llama_cpp_admission()` evaluates the fit helper in `for attempt in range(4)`: no more than four fit-helper evaluations can occur.
- On each failed automatic placement, it derives only the positive fit-over-primary excess, subtracts that from a copied budget, and asks the selector for a lower GPU-layer placement.
- If the selector returns the same or a higher GPU-layer count, lifecycle raises immediately, preventing a no-progress loop.
- If the fourth fit evaluation still fails, the loop exits and raises the bounded-retry error. The implementation currently performs a final selector reduction after that fourth failed evaluation even though no fifth fit evaluation will follow. This is a small inefficiency, not an unbounded retry or admission bypass; avoid changing it unless a focused test or refactor is justified.
- Existing lifecycle source therefore confirms the four-evaluation ceiling and no-progress guard. No new retry test was added in this pass because the source behaviour is explicit and the user requested source-led progress without broad testing.

**Validation boundary**
- GitHub-only source and test edits. No tests were run, no local files/configuration were touched, and no server, build, model load, inference, or GPU diagnostics were performed.
- Current test commit: `e00c61847ec347152c8369fd6d7d591065e81cb3`.
- P4 remains open. The 512 MiB reserve and all admission policy remain unchanged.

#### No-allocation fit-estimate terminology cleanup (2026-12-12)

Applied wording-only cleanup across `vramd/core/lifecycle.py`, `vramd/models/llama_estimator.py`, and `tests/test_sleep_wake_lifecycle.py`.

- Lifecycle docstrings, local variable names, warnings, and rejection messages now call the supplementary result a **llama.cpp no-allocation fit estimate**, not a measurement.
- The estimator's result `source` label and method docstring use the same terminology.
- Two lifecycle test names were updated to refer to a fit estimate rather than a measurement.
- Replaced the misleading phrase `runtime overhead` in the automatic-placement error with `additional estimated footprint`.
- No calculations, helper arguments, fallback behaviour, GPU placement rules, or reserve values changed. In particular, warning-only fallback when the fit helper is unavailable remains unchanged.

**Commits:** `a1b67e5` (lifecycle wording), `72ab460` (test names), `0522770` (estimator wording).

**Verification:** Re-fetched the three changed files from GitHub and searched for remaining `measurement` / `measured` / `runtime overhead` terminology. No misleading measurement terminology remains in lifecycle control flow, result labels, or test names. The estimator intentionally retains the accurate disclaimer `This is a no-allocation estimate, not measured runtime usage.` No tests were run. No model loads, builds, server launches, inference, or GPU diagnostics were performed.

#### Fit-helper row aggregation and MiB truncation audit (2026-12-12)

Inspected `napolonia/llama.cpp` branch `bettervramd-vmm`, current files `tools/fit-params/fit-params.cpp` and `common/fit.cpp`, plus betterVRAMd's `LlamaCppMemoryEstimator._parse_rows()` and `estimate()`.

**Main-model output**
- `common_fit_print()` emits one row per model device plus one `Host` row. Each row contains three independent integer-MiB fields: model, context, and compute.
- Each byte category is converted using integer division by `1024 * 1024` before printing. The betterVRAMd parser then adds those already-truncated integer fields to form each row's total and sums rows by host versus non-host device.
- Aggregation is structurally correct: categories are not double-counted, host is separated from device memory, and multiple non-host device rows are summed. However, flooring occurs three times per row before the sum.
- Therefore the fit output can understate the raw main-model breakdown by strictly less than 3 MiB per row (one loss below 1 MiB for each of model/context/compute). For a single GPU, that is less than 3 MiB of VRAM and less than 3 MiB of host RAM. With multiple devices, the device-side bound is less than 3 MiB per emitted device row; the Host row has its own less-than-3-MiB bound.

**Projector output**
- `print_mmproj_memory()` first aggregates MTMD byte counts by normalized device name, then emits one integer-MiB total per device using floor division.
- The estimator sums those projector rows by host/non-host category. Thus projector truncation is less than 1 MiB per emitted projector device row, rather than one loss for each of several subcategories.
- Host-backed CPU/iGPU/accelerator projector allocations are normalized to `Host`; non-host backend devices retain their device name.

**Implication**
- This is a small, known downward rounding bias in the supplementary fit estimate, not a row-aggregation bug and not evidence explaining the much larger runtime telemetry discrepancy.
- Do not add a compensating arbitrary MiB margin or alter the admission policy based on this finding. If exactness becomes important, a future protocol change could emit bytes (or fractional MiB) and update the parser/tests together. That is a separate change and should be weighed against compatibility.

**Validation boundary:** GitHub source inspection only. No code changed in the llama.cpp fork or betterVRAMd for this finding; no tests, builds, model loads, inference, or GPU diagnostics were performed. The source revision checked is the `bettervramd-vmm` branch as fetched during this audit.

**Device-class assumption checked alongside the row audit**
- The fit helper command is built with `--device CUDA{device_index}`. In llama.cpp, `--device` parses the explicit comma-separated device list used for offloading; the current betterVRAMd path therefore asks the helper to report the selected CUDA device rather than an arbitrary accelerator set.
- `common_fit_print()` labels rows with backend device names, while betterVRAMd currently classifies every row other than `Host` as VRAM. This is appropriate for the current explicit CUDA-only helper invocation. It would not be generally correct if the helper were later configured to include an iGPU or another host-memory-backed accelerator with a non-`Host` device name.
- Treat this as a documented constraint on the current invocation, not a present GTX 1050 accounting defect. If multi-device or iGPU estimation is introduced, the output protocol should carry an explicit memory class/device type rather than infer VRAM from the row name.


#### Primary safety multiplier versus supplementary fit estimate (2026-12-12)

Inspected the current betterVRAMd source:
- `vramd/models/estimator.py`: `ModelMemoryEstimator.estimate()`, safety multiplier application.
- `vramd/models/llama_estimator.py`: fit-row aggregation and result construction.
- `vramd/core/lifecycle.py`: `select_model_configuration()` and `_apply_llama_cpp_admission()`.
- `vramd/core/budget.py` and `vramd/core/config.py`: fixed resource reserves and their configuration.

**Primary estimate multiplier**
- The primary estimator's configurable `safety_margin` (default 1.15; configured through `estimate_safety_multiplier`) is applied to its represented RAM and VRAM totals: model weights, attention KV, supported recurrent state, and auxiliary projector GGUF file-size headroom.
- The primary estimate explicitly excludes computation buffers, graph/workspace allocations, and other inference runtime overhead.
- The multiplier is also reflected in the primary estimate's KV, recurrent, and auxiliary component fields. It is not a general multiplier applied later to every admission input.

**Supplementary fit estimate**
- llama.cpp's main-model fit rows report model, context, and compute-buffer totals. The MTMD row, when present, aggregates projector weights and shared MTMD compute buffers.
- These fit-helper values are returned as raw integer-MiB totals. The betterVRAMd parser does not apply `estimate_safety_multiplier` to them.
- Lifecycle combines primary and fit totals independently for RAM and VRAM using `max(primary, fit)`. It does not sum them, which prevents the overlapping model/context/projector accounting from being added twice.
- Consequence: where the fit estimate is lower than the primary estimate, the primary's 1.15 multiplier remains effective. Where the fit estimate exceeds the primary estimate, the combined admission value becomes the raw fit total. The excess supplied by fit-only categories (notably compute buffers) therefore does not receive an additional 1.15 multiplier.

**Fixed runtime reserve**
- `ResourceBudgetCalculator` deducts `runtime_overhead_reserve_mb` from the RAM and VRAM allocation budgets after applying the other configured limits/reserves. VRAM also has the separate `minimum_free_vram_mb` deduction.
- This is a fixed budget exclusion, not a per-category multiplier and not a measurement of compute/workspace/driver allocations. The source does not dynamically size this reserve from the fit estimate or from observed runtime overhead.
- The reserve provides headroom in the admission budget, but source inspection alone cannot establish that the configured amount covers all omitted runtime allocations or peak transients.

**Audit conclusion**
- The current design deliberately combines overlapping primary and fit totals with `max()`, rather than adding them. That is structurally sensible for avoiding double-counting, but it means the primary 1.15 multiplier is not guaranteed to protect the supplementary fit-only excess.
- This is an estimation-policy limitation / open calibration question, not proof of an immediate code defect. The fit helper does not expose a clean split between overlapping categories and fit-only compute overhead in the current parsed aggregate, so blindly multiplying its whole total would also inflate already-covered categories.
- Do not change the multiplier, fit aggregation, or the configured 512 MiB runtime reserve as part of this source audit. A better future protocol would expose separable categories (at minimum model, context, compute, projector weights, and projector compute) so the overlapping categories can retain the primary safety treatment while runtime-only categories receive an explicit, justified margin.
- The fixed reserve must remain distinct from the estimator margin. Neither should be described as measured coverage of a specific allocation class.

**Validation boundary:** GitHub source inspection only. No tests, builds, model loads, inference, server launches, local configuration changes, or GPU diagnostics were performed.


#### llama.cpp fit-output category coverage (2026-12-12)

Inspected the matching llama.cpp fork, branch `bettervramd-vmm`:
- `common/fit.cpp`: `common_get_device_memory_data_impl()`, `common_memory_breakdown_rows()`, and `common_fit_print()`.
- `common/fit.h`: `common_memory_breakdown_row` documents DEVICE, HOST, and BUFFER_TYPE rows, each with model/context/compute byte categories.
- `tools/fit-params/fit-params.cpp`: main-model and MTMD print paths.
- `tools/mtmd/mtmd.cpp`: `mtmd_get_memory_usage()`.

**Main-model category reporting**
- `common_get_device_memory_data_impl()` obtains `llama_get_memory_breakdown(ctx)`, then aggregates model/context/compute into Host when `ggml_backend_buft_is_host()`, or into a model device when the buffer's device pointer matches one of `llama_model_get_device()`.
- `common_fit_print()` emits exactly three integer-MiB columns per model device and one Host row: model, context, compute. This is the protocol consumed by betterVRAMd's `_MEMORY_ROW` parser.
- The separate `common_memory_breakdown_rows()` path explicitly retains otherwise-unmatched buffer types as `BUFFER_TYPE` rows. The no-allocation fit print path does not emit those rows: its aggregation loop only accounts for Host and matched model devices. Thus the current fit-print protocol does not expose every possible buffer-type entry in the lower-level breakdown.
- Whether any material allocation on this particular CUDA/GTX 1050 build lands in such an unmatched buffer type is not established by source inspection. Treat this as a coverage limitation to validate with a future detailed memory-breakdown capture, not as evidence of a current missing allocation.

**MTMD projector reporting**
- `tools/fit-params/fit-params.cpp::print_mmproj_memory()` calls `mtmd_get_memory_usage()`, combines values by normalized device name, and emits one `MMProj <device> <MiB>` row per device.
- `mtmd_get_memory_usage()` adds `ctx->backends->get_mem_compute()` (shared MTMD compute buffers) to the per-model `mem_weights` totals. It therefore intentionally emits an aggregate rather than separate projector-weight and projector-compute columns.
- The MTMD path normalizes CPU, iGPU, and accelerator host-backed devices to the Host row; GPU-like devices retain their device name. The betterVRAMd parser then sums all non-Host rows as VRAM, consistent with the currently configured CUDA-only main-model fit invocation, but not a general memory-class protocol for future mixed-device configurations.
- The MTMD no-allocation path initializes the MTMD context with `no_alloc=true`; this provides model-weight metadata and shared compute-buffer sizing. It does not execute actual media encoding. Per-image/per-audio preprocessing and transient execution peaks are therefore not established by this estimate.

**Implication for betterVRAMd's next design step**
- The main-model fit output already exposes separable model/context/compute values, but betterVRAMd currently parses and stores only their sum per row. Extending the parser/result schema to retain those columns is a relatively narrow change.
- However, the current primary estimator's categories do not map one-to-one onto fit's model/context/compute categories: primary model weights overlap fit model; primary KV/recurrent state overlap fit context; fit compute is largely supplementary; projector output is aggregated across weights and shared compute.
- A future combination should therefore not simply apply 1.15 to the full fit total. At minimum, preserve raw per-category values and device/memory class first; then define explicit overlap and safety treatment. MTMD would need a separate schema change if projector weights and projector compute are to be independently margined.
- No parser, protocol, estimate policy, or code was changed during this audit.

**Validation boundary:** source inspection on GitHub only. No tests, builds, model loads, inference, server launches, local configuration changes, or GPU diagnostics were performed.


#### Clarification: parsed fit categories are already retained (2026-12-12)

A follow-up inspection of the current betterVRAMd parser, estimate dataclass, and serializer refines the preceding “next design step” note.

- `LlamaCppMemoryEstimator._parse_rows()` already stores `model_mb`, `context_mb`, and `compute_mb` separately for every main-model device row, alongside `device`, `component="model"`, and `total_mb`.
- MTMD rows retain `device`, `component="mmproj"`, and `total_mb`. The source protocol itself does not provide a separate projector-weight versus projector-compute split, so that limitation remains.
- `ModelMemoryEstimate.llama_cpp` stores the complete estimator result dictionary. `ModelMemoryEstimator.to_dict()` uses `dataclasses.asdict()`, so the nested `llama_cpp.devices` rows, including their separate main-model category fields, are preserved in the serialized estimate rather than being reduced to only the combined totals.
- Lifecycle admission currently consumes only `estimated_ram_mb` and `estimated_vram_mb` for the max(primary, fit) decision. It does not mutate or rebuild the nested device rows.

**Corrected conclusion:** the proposed parser/schema enhancement to preserve main-model categories and device identity is not needed; that information already survives end-to-end in the estimate object and its normal dataclass serialization. What remains absent is a convenient top-level aggregate by category/memory class, but no current admission decision consumes such an aggregate. Do not add a redundant schema layer without a concrete consumer.

**Small test-coverage gap:** `tests/test_llama_estimator.py::test_parse_rows_separates_main_model_and_projector_components` checks row identity and combined totals, but does not assert the three individual main-model category values. A narrow assertion-only test improvement would lock in the existing behavior; it does not require production-code changes. The test suite also does not currently establish serialization of the nested `llama_cpp.devices` rows through `ModelMemoryEstimator.to_dict()`. Add focused coverage only if this representation becomes part of the intended API contract.

**Validation boundary:** GitHub source inspection only. No code or test files changed in this clarification; no tests, builds, model loads, inference, server launches, local configuration changes, or GPU diagnostics were performed.


### Runtime memory telemetry sampling audit (2026-12-12)

Source reviewed on llama.cpp branch `bettervramd-vmm`: `tools/server/server-context.cpp`, `common/common.cpp`, `ggml/src/ggml-cuda/ggml-cuda.cu`, `src/llama-context.cpp`, plus betterVRAMd's `vramd/monitor/gpu.py`.

#### Snapshot implementation

- `server_log_device_memory_snapshot()` optionally calls `llama_synchronize(ctx)` before sampling when a context is supplied and the caller has not already synchronized it.
- It iterates backend devices whose type is GPU or iGPU, calls `ggml_backend_dev_get_props()`, and logs `memory_free`, `memory_total`, and derived `used = total - free`. It explicitly labels this as a synchronized context/device-wide sample, not allocation-level accounting.
- On CUDA, `ggml_backend_cuda_device_get_props()` calls `ggml_backend_cuda_device_get_memory()`, which calls `cudaMemGetInfo()`. Therefore each snapshot performs a live CUDA memory query.
- CUDA backend memory reporting divides free and total by the physical device's `physical_share_count` to apportion memory across logical virtual devices. The snapshot logs logical backend device index/name/PCI identity, not a separately queried NVML physical-device record. For a single logical CUDA device this divisor is one; for shared virtual devices the logged values are apportioned and should not be compared directly to whole-physical-device NVML values.
- On Linux CUDA builds, the backend may replace the free-memory value with system available-memory information for UMA devices or when unified memory is enabled. That path is not the expected discrete GTX 1050 configuration, but means the generic log label is not universally synonymous with NVML free VRAM.
- betterVRAMd's `GPUMonitor.get_snapshot()` uses NVML `nvmlDeviceGetMemoryInfo()` and reports whole NVML device total/used/free, converted to MiB and rounded to two decimals. It does not divide values by GGML virtual-device share count.

#### Synchronization boundaries in the server lifecycle

- `sleep-before-mtmd-release`: passes `ctx_tgt`, so the helper synchronizes the main llama inference context before querying device-wide memory. It does not explicitly synchronize a separately enumerated list of every process/context on the physical GPU.
- MTMD teardown calls `mtmd_free(mctx)`; the following `sleep-after-mtmd-release` snapshot still passes and synchronizes `ctx_tgt`. The source inspected here does not establish that the main-context synchronization itself synchronizes every MTMD-owned backend stream. Teardown/destructor internals may perform their own cleanup; treat cross-context synchronization as not proven by this call site.
- `sleep-after-main-context-release` and `sleep-after-main-model-vmm-unmap` pass no context. The snapshot helper therefore performs no explicit `llama_synchronize()` at those points. `free_context()` measures context/compute memory breakdown, detaches thread pools and destroys the context; VMM prepare/commit functions are then invoked. Their own synchronization guarantees require separate inspection before asserting that all CUDA work is complete at the subsequent sample.
- The optional `inference-after-output-decode-batch` sample passes `context_already_synchronized=true`; its call site says `llama_process()` was synchronized earlier when output is present, avoiding a second synchronization.
- The first multimodal-encode sample passes `slot.ctx_tgt`, so it synchronizes that context after the first successful MTMD batch encode. This is a one-time process-wide sample, not a per-request/per-image peak trace.

#### Interpretation and limits

1. A synchronized context/device-wide sample means the supplied inference context has reached its synchronization boundary before the memory query. It does **not** mean all processes or all independent backend contexts using the physical GPU have been globally synchronized.
2. The sampled used value is derived from backend-reported total minus free. It is not model-owned bytes and cannot identify which allocation changed.
3. NVML and CUDA backend readings are both device-memory telemetry, but they are not guaranteed to match exactly. The backend may apply logical-device apportionment or UMA free-memory substitution; NVML reports its device view. On the expected single discrete CUDA device, virtual-device apportionment should be one, but runtime/driver accounting can still differ.
4. A difference between before/after snapshots is useful evidence of net device-wide memory becoming available or occupied at those boundaries. It cannot by itself attribute the delta to MTMD, context/KV/compute, VMM weights, another process, or allocator/driver pools.
5. The current logging sequence has no explicit per-phase CUDA global synchronization after the context has been destroyed. Do not label the post-context/post-VMM samples “globally synchronized” without verifying the VMM operations and destruction paths.

**Audit status:** the sample helper and CUDA property path are understood. Remaining source check: inspect CUDA VMM prepare/commit and context/backend destruction synchronization, then compare the exact phase sequence against the user's external NVML log. No code change is proposed from this source review alone.

**Validation boundary:** GitHub source inspection only. No local builds, tests, model loads, inference, server launches, GPU diagnostics or configuration changes were performed.


### CUDA VMM prepare/commit synchronization audit (2026-12-12)

Source reviewed on llama.cpp branch `bettervramd-vmm`: `ggml/src/ggml-cuda/ggml-cuda-vmm.cu`, `src/llama-model.cpp`, `src/llama-model-vmm.h`, `common/common.cpp`, and the server sleep sequence in `tools/server/server-context.cpp`.

#### VMM prepare phase

- `common_init_result::prepare_model_sleep()` delegates to `llama_model_prepare_sleep()`, which delegates to `llama_model::prepare_sleep()`.
- Model prepare collects all VMM-backed model weight buffers, checks total backup bytes and retained host model memory, and preflights host-memory headroom before starting backups.
- For each buffer, `ggml_cuda_vmm_buffer_prepare_sleep()` selects the physical CUDA device and calls `cudaDeviceSynchronize()` before allocating the pageable host backup and copying device weights to host.
- It uses synchronous `cudaMemcpy(..., cudaMemcpyDeviceToHost)` and, on successful copy, calls `cudaDeviceSynchronize()` again before marking the buffer prepared.
- Therefore each successful VMM buffer prepare has an explicit device-wide CUDA synchronization before the copy and another after it. Since the model prepare loop prepares every buffer before returning success, successful completion establishes that the VMM weight backup work has completed.
- The prepare operation is transactional across buffers: if a buffer prepare fails, `prepare_all()` attempts rollback across the buffer list. A failed prepare does not proceed to commit in the server lifecycle.

#### VMM commit phase

- `llama_model::commit_sleep()` calls `commit_all()`, which invokes `ggml_cuda_vmm_buffer_commit_sleep()` for each buffer and rolls back if any commit fails.
- Per-buffer commit selects the CUDA device and calls driver API `cuMemUnmap()`; on success it marks the buffer unmapped/sleeping. There is no explicit `cudaDeviceSynchronize()` or `cudaStreamSynchronize()` in the commit function itself.
- Commit follows successful prepare, whose device synchronization and synchronous backup copy already completed. This makes the post-unmap snapshot substantially better bounded than the absence of a sync call inside commit alone might suggest.
- Do not claim that `cuMemUnmap()` itself is a device synchronization primitive based on this source. The relevant guarantee comes from the earlier successful prepare phase and the fact that the lifecycle performs no new model inference between prepare and commit.
- If commit fails, `commit_all()` attempts rollback and the server quarantines the lifecycle rather than reporting successful sleep.

#### Context release and phase ordering

The observed sleep order is:

1. Synchronize main llama context and log `sleep-before-mtmd-release`.
2. Destroy MTMD context; synchronize main llama context again and log `sleep-after-mtmd-release`.
3. Capture context/compute memory breakdown, detach thread pool, destroy main context; log `sleep-after-main-context-release` with no context supplied to the snapshot helper.
4. Run VMM prepare, which explicitly synchronizes the CUDA device before/after each weight backup copy.
5. Run VMM commit/unmap; log `sleep-after-main-model-vmm-unmap`.

Implications:
- The `sleep-after-main-context-release` snapshot is taken before the explicit VMM prepare device synchronization. The preceding `sleep-after-mtmd-release` snapshot synchronizes the main llama context, but source inspection has not proven that this synchronizes every MTMD-owned backend stream. Therefore the context-release snapshot is not established as a device-global quiescent sample.
- The successful VMM prepare phase does provide a device-wide synchronization boundary before the commit/unmap phase. The post-unmap sample therefore follows a completed backup phase, not merely an unsynchronized context destructor.
- No explicit synchronization occurs inside `cuMemUnmap()` itself. Treat post-unmap sample confidence as based on prepare's device synchronization plus the no-inference-between-phases lifecycle ordering, not on an assumed property of the driver unmap call.
- CUDA device synchronization is device-wide for the selected physical CUDA device, unlike the snapshot helper's context-only synchronization. This closes the earlier uncertainty about whether independent streams on that same CUDA device are waited on before successful VMM backup/commit. It does not synchronize other physical GPUs.

#### Updated conclusion

- `sleep-after-main-context-release`: device-global synchronization is **not proven at the exact sample point**.
- `sleep-after-main-model-vmm-unmap`: successful VMM preparation has already executed device-wide synchronization and completed synchronous backups; this is a **strongly bounded post-work sample**, though the unmap API itself is not a synchronization call.
- MTMD stream completion at the earlier context-release sample remains not independently established by the inspected call sites. Successful VMM prepare later synchronizes the CUDA device before commit, so any still-pending work on that physical device should be complete by the time VMM prepare succeeds.

**Remaining source check:** inspect MTMD destruction and backend/context destruction paths for their own synchronization and resource release semantics. Then compare exact phase deltas with the user's NVML log. No production change is proposed from this source review alone.

**Validation boundary:** GitHub source inspection only. No local builds, tests, model loads, inference, server launches, GPU diagnostics or configuration changes were performed.


### MTMD teardown and scheduler synchronization follow-up (2026-12-12)

Additional source reviewed on llama.cpp branch `bettervramd-vmm`: `tools/mtmd/mtmd.cpp`, `tools/mtmd/mtmd-subcontext.cpp`, `tools/mtmd/mtmd-subcontext.h`, and `ggml/src/ggml-backend.cpp`.

- `mtmd_free(ctx)` is a direct `delete ctx`. The MTMD context has no explicit custom destructor in the inspected definition; its owned subcontexts, models, backend scheduler and backend objects are released through C++ member destruction.
- `mtmd_backends::~mtmd_backends()` destroys the scheduler first (`sched.reset()`), then frees the GPU backend and CPU backend. It does not explicitly call `ggml_backend_sched_synchronize()`.
- `ggml_backend_sched_free()` frees events, allocator, graph/context bookkeeping and scheduler storage; it does not explicitly synchronize backends.
- However, MTMD's actual compute path uses `ggml_backend_sched_graph_compute()`, and the generic implementation of that function calls `ggml_backend_sched_graph_compute_async()` followed by `ggml_backend_sched_synchronize()`. The scheduler synchronization iterates every backend in the scheduler and calls `ggml_backend_synchronize()`.
- The vision/audio subcontext graph execution paths inspected call `ggml_backend_sched_graph_compute()` before returning successful encode/compute results. Thus completed MTMD graph calls have a scheduler-wide backend synchronization boundary.
- The server's sleep request is run through its idle queue, and the server clears slots before releasing MTMD. This supports the expectation that no active request is still executing an MTMD graph when teardown begins. The scheduler destructor itself is not a synchronization mechanism; the synchronization guarantee comes from completed graph execution plus the idle lifecycle boundary.
- There are MTMD-owned auxiliary llama models/contexts in some model families. The inspected MTMD context definition includes such optional members (e.g. auxiliary generation models); the exact synchronization/destruction behavior for every specialized model path has not been exhaustively audited. The standard vision/audio scheduler path is synchronized as above.

**Refined interpretation:** the earlier uncertainty about the standard MTMD encoder scheduler streams is substantially reduced. Normal MTMD graph execution is synchronous at the public graph-compute boundary and waits for all backends in its scheduler. The main llama context is separately synchronized by the server snapshot helper. Given idle-queue sleep and slot clearing, the standard path should have completed before MTMD destruction. The generic `mtmd_free` / scheduler destructor alone does not prove that; correctness depends on the request/idle boundary and the synchronous graph-compute path.

**Remaining caveat:** specialized MTMD paths using separately owned llama contexts/models should be checked if the user's model exercises them. For the Qwen vision/audio projector path under audit, the shared MTMD backend scheduler path is the relevant one; still distinguish source-based expectation from runtime proof.

**Validation boundary:** GitHub source inspection only. No local builds, tests, model loads, inference, server launches, GPU diagnostics or configuration changes were performed.


### MTMD CUDA backend synchronization scope refinement (2026-12-12)

Inspected `ggml/src/ggml-cuda/ggml-cuda.cu` implementation of `ggml_backend_cuda_synchronize()`.

- The CUDA backend's synchronize callback calls `cudaStreamSynchronize(cuda_ctx->stream())` for that backend's own stream. It is not a `cudaDeviceSynchronize()`.
- `ggml_backend_sched_synchronize()` iterates the scheduler's backend list and calls each backend's synchronize callback. For MTMD's standard shared scheduler, this waits for the CUDA backend stream and CPU backend, but it does not by itself establish synchronization of every CUDA stream on the physical device.
- Thus the earlier statement “scheduler-wide backend synchronization” means all scheduler backend objects are synchronized; for CUDA, the primitive is stream-scoped. It should not be described as device-global.
- The server's idle-queue boundary and completed synchronous MTMD graph calls still provide a strong basis for expecting the standard encoder work to have finished before teardown. But the scheduler sync callback alone does not prove unrelated CUDA streams or separate llama contexts have completed.
- The VMM prepare phase remains the first explicit `cudaDeviceSynchronize()` in the later sleep sequence, and provides the device-wide boundary before successful backup/commit.

#### Relevance to the Qwen vision path under audit

- The Qwen3 vision MTMD implementation uses the normal MTMD vision subcontext/shared backend scheduler path. It does not create one of the special auxiliary llama contexts shown in `mtmd_context` for Yue2, VoxCPM2, or Tiny-Voca generation.
- Those auxiliary contexts/models are conditional specialized audio-generation paths, not part of the ordinary Qwen vision encoder path.
- Therefore the relevant MTMD guarantee for the Qwen vision path is: completed graph calls synchronize the MTMD CUDA backend stream, and the server idle/slot-clear sequence precedes teardown. Device-wide completion is later guaranteed by VMM prepare, not by the MTMD scheduler callback itself.

**Corrected confidence labels:**
- `sleep-after-mtmd-release`: main llama context synchronized by the snapshot helper; standard MTMD scheduler CUDA stream synchronized at completed graph execution; no device-global sync established at this exact snapshot point.
- `sleep-after-main-context-release`: still no explicit context/device synchronization in the snapshot helper at this point.
- `sleep-after-main-model-vmm-unmap`: successful VMM prepare has executed device-wide synchronization and completed synchronous backups before commit/unmap.

No code or policy change indicated. Source-only review; no local validation or GPU activity.


## CUDA VMM buffer rollback, wake and destruction audit

Source reviewed on llama.cpp branch `bettervramd-vmm`:
- `ggml/src/ggml-cuda/ggml-cuda-vmm.cu`
- `ggml/src/ggml-cuda/ggml-cuda-vmm.cuh`
- `src/llama-model-vmm.h`
- `src/llama-model.cpp`

### Per-buffer state and prepare/commit rollback

- A VMM buffer tracks its physical CUDA device, original virtual address, logical/mapped sizes, allocation handle validity, mapped/sleeping/prepared/failed flags, and optional pageable host backup.
- Prepare leaves the original VRAM mapping intact. It synchronizes the physical CUDA device before the device-to-host backup copy and again after a successful copy. Only after copy and synchronization succeed does it publish the backup and set `prepared=true`.
- If prepare fails before publishing the backup, the temporary host allocation is freed and the original mapping remains. Model-level `prepare_all()` then calls rollback across the entire buffer list. Already prepared buffers that remain mapped simply free their backup and clear `prepared`; untouched mapped buffers are accepted as already rolled back.
- Commit unmaps the allocation but retains the backup, then sets `sleeping=true`. If a later buffer commit fails, model-level `commit_all()` invokes rollback across all buffers. Already committed sleeping buffers are restored from backup; buffers not yet committed discard their uncommitted backup.
- The model operations are therefore transactional by attempted reconciliation, not an unconditional atomic transaction. The helpers aggregate rollback success and report failure when any buffer cannot be reconciled. A failed rollback is logged by `llama_model::prepare_sleep()` / `commit_sleep()`.

### Restore and wake

- Restore remaps a new physical allocation at the buffer's original reserved virtual address, copies the retained host backup to device memory, and calls `cudaDeviceSynchronize()` after a successful copy.
- Only after copy plus device synchronization and successful release of the temporary allocation handle does restore free the host backup and clear sleeping/prepared state.
- If the copy or synchronization fails, restore attempts to unmap the new mapping and release its handle. If cleanup succeeds, the buffer remains sleeping with its backup retained, and `ggml_cuda_vmm_buffer_wake_retryable()` can identify this state for a retry. If cleanup itself fails, the buffer is marked failed and is no longer retryable through that predicate.
- A failure to release the allocation handle after a successful copy also marks the buffer failed and retains the backup; the code does not report a successful wake.
- Model-level `wake_all()` records buffers already awakened. If a later buffer fails, it preflights enough host RAM to back up the awakened buffers, prepares and commits them back to sleep, and reports a reconciliation failure if this rollback fails. Thus wake can return failure with a mixed buffer state; the code explicitly logs that possibility and makes the failure non-retryable.
- After all buffers restore successfully, `llama_model::wake()` performs a second host-memory preflight for context/compute recreation. If that check fails, weights remain awake; the source comment says the caller may retry once and must unload if it fails again. This is a deliberate post-restore state, not an automatic rollback.

### Destruction and orphan cleanup

- Destruction activates the buffer's physical CUDA context, unmaps any still-mapped allocation, releases its allocation handle only after no mapping remains, and frees the reserved virtual address only after both mapping and handle are gone.
- If unmap, handle release, address free, or CUDA cleanup-context activation fails, the buffer bookkeeping object is retained on a process-global orphan list. It is not deleted while it may still describe a live CUDA resource.
- Orphan cleanup is retried when a later VMM buffer is created. If any orphan still cannot be cleaned, creation is refused rather than accumulating new VMM resources without resolving the old ones.
- Destruction frees any host backup even if CUDA resource cleanup fails. This is consistent with destruction/unload semantics: the model buffer is being discarded, so its weight backup is no longer intended as a wake source. The orphan record retains CUDA resource bookkeeping, not a recoverable model image.
- The cleanup-context pop/release path logs failures. If popping the context fails, it deliberately avoids releasing a primary-context reference that may still be current.

### Synchronization and safety conclusions

- Prepare backup: explicit device-wide synchronization before and after the synchronous device-to-host copy.
- Restore backup: explicit device-wide synchronization after the synchronous host-to-device copy.
- Commit unmap and destruction unmap: no explicit synchronization call in those individual functions. Their correctness relies on the lifecycle ordering and completed prepare/restore work; do not describe `cuMemUnmap()` itself as a synchronization primitive.
- Partial prepare/commit failures are handled by per-buffer state-aware rollback. The model-level helpers do not guarantee recovery if a CUDA operation fails during rollback; they surface that failure instead of silently claiming success.
- A failed cleanup can retain an orphaned CUDA allocation/address record for a later retry. This is intentional resource bookkeeping, not proof that every failure is automatically recoverable.
- No source evidence found here of a backup being freed after a successful sleeping-state commit or before a successful restore. The backup remains available throughout sleep and is released only after successful restore, explicit rollback of an uncommitted prepare, or buffer destruction.
- No production change proposed from source inspection alone. No build, tests, GPU diagnostics, server launch or model load performed.


### Existing llama.cpp VMM fault-injection and transaction test coverage

Inspected test sources on `napolonia/llama.cpp`, branch `bettervramd-vmm`:
- `tests/test-cuda-vmm-fault.cpp`
- `tests/test-model-vmm-transaction.cpp`
- `tests/test-cuda-vmm.cpp`

Coverage found by source inspection:

- CUDA VMM fault-injection test covers capability/VRAM preflight, staged creation failures, backup allocation, pre-copy synchronization and device-to-host copy failures, commit unmap failure, restore mapping/copy/synchronization failures, handle-release failure, compensating-unmap failure, primary-context retain/push/pop/release failures, VA-free failure, orphan bookkeeping and retry before a later allocation.
- The fault test checks buffer state flags, retryability, retained backup, original buffer contents, and whether failed destruction leaves a reachable orphan record.
- Model transaction test covers prepare failure with rollback of all buffers, commit failure with reconciliation of committed and prepared buffers, a later wake failure that re-sleeps earlier restored buffers, backup-preflight failure, re-backup prepare/commit failures, rollback failure reporting, backup-size overflow and reconciliation failure disabling retry.
- The basic CUDA VMM test checks contents/address preservation through prepared rollback, committed rollback and wake, plus destruction of prepared and sleeping buffers.
- These tests materially cover the failure-state claims above. This audit inspected test source only; none of these tests were executed in this session. The user currently cannot load models, so no GPU test/build/run was attempted.
- No obvious missing major transaction scenario was identified from the reviewed test cases. Test source presence is not a pass result; runtime validation remains pending.


### VMM test build and CTest registration audit

Inspected llama.cpp `tests/CMakeLists.txt` and `ggml/src/ggml-cuda/CMakeLists.txt` on `bettervramd-vmm`.

- `test-model-vmm-transaction.cpp` is built and registered through `llama_build_and_test` without a CUDA hardware dependency. Its CMake comment explicitly identifies fake-buffer transaction orchestration as independent of CUDA hardware and model loading.
- `test-cuda-vmm.cpp` is built only when `GGML_CUDA` and target `ggml-cuda` are available. It is registered as a behavior test and uses CTest skip return code 77.
- `test-cuda-vmm-fault` is built in the CUDA backend CMake scope only when `LLAMA_BUILD_TESTS` is enabled and `GGML_CUDA_NO_VMM` is false. It compiles `ggml-cuda-vmm.cu` a second time into an isolated executable with `GGML_CUDA_VMM_TESTING`, rather than linking the production `ggml-cuda` copy. This keeps test-only fault-injection controls out of the production backend.
- The fault-injection executable is registered with CTest when its target exists and is also configured with skip return code 77.
- `test-cuda-vmm-kernel` is explicitly described as an opt-in diagnostic and is deliberately not registered with CTest.
- This confirms that the model transaction test can be built/run without a model or CUDA device, while the actual VMM fault and smoke tests require a functioning CUDA/VMM environment (or their explicit skip path). No CMake configure/build or test execution was performed during this audit.


## Server-level sleep/wake failure and quarantine audit

Source reviewed on llama.cpp branch `bettervramd-vmm`:
- `tools/server/server-context.cpp`
- `tools/server/server-queue.cpp`

### Sleep failure handling

- `sleep_model()` schedules the transition through `queue_tasks.run_when_idle()`; the lifecycle operation runs after in-flight work has drained.
- Unsupported sleep configurations, active slot/session state, context release failure, VMM prepare failure, and VMM commit failure all enter the same quarantine lambda.
- Quarantine sets `model_asleep=true`, `model_lifecycle_failed=true`, and `queue_tasks.set_lifecycle_asleep(true)`, then returns failure.
- An exception during sleep also sets the same flags and queue state before rethrowing.
- This includes failures after the main inference context has already been released. The server does not attempt to reconstruct a potentially inconsistent context as an automatic sleep rollback.
- Sleep API returns HTTP 409 with instruction to unload the worker before retrying.

### Wake failure handling

- Wake is also serialized through `run_when_idle()`.
- If lifecycle is quarantined, wake is rejected immediately.
- A normal wake calls `load_model(params_base, true)`, requiring the retained initializer/model rather than allowing full reload fallback.
- `load_model()` uses `wake_and_recreate_context()`; the retained initializer owns the one safe internal retry. If that still fails, `require_retained` makes load fail instead of destroying retained state and silently reloading the model.
- Any wake failure sets `model_lifecycle_failed=true`; queue remains asleep and `model_asleep` remains true. Exceptions explicitly set both flags and preserve queue asleep state.
- Wake API returns HTTP 503 and states inference remains blocked until worker unload.
- If context recreation succeeds but a later load stage fails (for example MTMD reconstruction or slot/speculative setup), the partial objects remain owned by server/initializer state until worker teardown. They are not exposed to inference because wake did not clear the lifecycle barrier.

### Queue enforcement

- `server_queue::run_when_idle()` waits for the queue to be started and for any prior lifecycle transition to finish; it serializes lifecycle operations and waits for in-flight work to drain before executing the operation.
- `set_lifecycle_asleep(true)` updates the queue-protected lifecycle flag and notifies waiters.
- Request admission waits until both `lifecycle_transition == false` and `lifecycle_asleep == false`, or until queue termination. Thus requests cannot enter inference while the model is quarantined.
- The worker loop suppresses normal slot updates while lifecycle-asleep and waits for a new lifecycle transition or shutdown. It does not continue normal inference scheduling.
- This is stronger than a display/status flag: the queue enforces the block at request admission.

### Unload and ownership

- `server_context_impl::destroy()` clears slots, batch and prompt state, releases MTMD, speculative state, nulls context/model pointers, and resets `llama_init`. Resetting the retained initializer delegates model/VMM resource destruction to its owned objects.
- `destroy()` clears the quarantine flags, but it is teardown/reset logic, not a recovery path exposed by the sleep/wake endpoints. The API explicitly directs the owner to unload the worker after a failed transition.
- VMM buffer destruction itself retains failed CUDA resource bookkeeping in the process-global orphan list, and later VMM allocation attempts retry cleanup before creating more buffers. Worker process termination remains the final boundary if cleanup cannot be completed.

### Assessment

- Server policy is deliberately fail-closed: uncertain VMM/model state is never returned to inference.
- Partial rollback failure, mixed wake state, context recreation failure and later reconstruction failure all remain blocked behind the lifecycle queue barrier.
- No automatic fallback reload is attempted for the explicit retained-model wake path. This avoids hiding a failed VMM restore behind a potentially different model allocation state.
- No production change proposed from source inspection alone. No build, tests, GPU diagnostics, server launch or model load performed.


## Final unload and VMM resource ownership audit

Source reviewed on llama.cpp branch `bettervramd-vmm`:
- `tools/server/server-context.cpp`
- `common/common.h`
- `common/common.cpp`
- `src/llama-model.cpp`
- `src/llama-model.h`
- `ggml/src/ggml-cuda/ggml-cuda.cu`
- `ggml/src/ggml-cuda/ggml-cuda-vmm.cu`

### Ownership chain

- Server `destroy()` resets `llama_init` after clearing server slots, MTMD and speculative state.
- `llama_init` is a `unique_ptr<common_init_result>`. Its destructor is defaulted; its implementation owns `llama_model_ptr model` and `llama_context_ptr context`.
- `common_init_result::impl` member declaration order is intentional: context is destroyed before model, and model before threadpool owner. The comment explicitly notes bottom-to-top member destruction order.
- `llama_model::impl` owns model tensor contexts and their backend buffers in `ctxs_bufs`, as `ggml_backend_buffer_ptr` entries.
- Destroying those backend buffers calls `ggml_backend_cuda_buffer_free_buffer()`, which deletes `ggml_backend_cuda_buffer_context`.
- A VMM-backed CUDA buffer context destructor calls `ggml_cuda_vmm_buffer_destroy(vmm)`. Thus model destruction reaches the VMM cleanup implementation through normal RAII ownership; there is no separate server-side VMM free call required.

### Cleanup result and orphan handling

- VMM destroy attempts to activate the device primary context, unmap any live mapping, release the allocation handle only after unmap, and free the reserved virtual address only after mapping and handle are gone.
- If any required cleanup step fails, the VMM bookkeeping object is retained on the process-global orphan list. The CUDA backend buffer wrapper logs that resources could not be fully released, but its wrapper/context object is still destroyed; the orphan list retains the lower-level VMM resource record.
- Orphan retry is triggered when a later VMM buffer is created. If cleanup remains incomplete, the new VMM allocation is refused. This is a runtime retry policy, not a shutdown-time cleanup loop.
- The process-global orphan list has no inspected explicit shutdown/finalizer that retries every orphan at process exit. Therefore source review establishes safe bookkeeping retention during process lifetime, but does not establish a successful explicit CUDA unmap/release for every orphan during worker shutdown.
- Once the worker process exits, CUDA driver/runtime process teardown is the final resource-lifetime boundary. This audit does not claim the application explicitly cleans each orphan before exit, nor that it can recover the retained model after process termination.
- The pageable host weight backup is freed during VMM buffer destruction even when CUDA resource cleanup fails. This is appropriate for final model unload: the backup is no longer a wake image. The orphan record retains CUDA resource identifiers/state, not the model contents.

### Context and model destruction ordering

- `common_init_result::impl` declares model before context; reverse member destruction therefore destroys context before model.
- Server sleep explicitly releases MTMD before main context, and VMM model weights are retained in the initializer while sleeping.
- Server destroy releases MTMD, speculative state, nulls borrowed context/model pointers, then resets the initializer. The initializer owns the actual model/context lifetimes.
- `llama_model::~llama_model()` deletes LoRA objects; its `pimpl` subsequently destroys `ctxs_bufs`, which frees backend buffers and invokes VMM cleanup.
- No `cudaDeviceReset()` is called as part of this ownership chain. Cleanup is scoped to the VMM allocation/context resources and normal CUDA backend objects; it does not reset the entire CUDA device.

### Assessment

- Normal unload reliably reaches the VMM buffer destructor through RAII ownership.
- Cleanup failures do not silently discard the low-level VMM bookkeeping record while the process remains alive; records are retained for later allocation-triggered retry.
- There is no explicit process-shutdown orphan-drain pass in the inspected code. A worker process exit is therefore the final containment boundary for unrecoverable orphan cleanup, not a verified application-level cleanup success.
- No production change proposed from source inspection alone. No build, tests, GPU diagnostics, server launch or model load performed.


### Server object shutdown hook

- `server_context_impl::~server_context_impl()` calls `destroy()` whenever the server is not in the separate native `sleeping` state.
- The destructor comment says native sleep already called `destroy()`, so it avoids a second destruction pass.
- The custom retained-model sleep state (`model_asleep`) is distinct from native server `sleeping`; the destructor's `!sleeping` condition therefore still calls `destroy()` for a worker shutting down while its model is custom-asleep or quarantined.
- This closes the ownership chain for normal server object teardown: the server destructor reaches `destroy()`, which resets `llama_init`, which destroys the model and its backend buffers, which invokes VMM buffer cleanup.
- If VMM cleanup still fails, the orphan record remains in the process-global list until a later VMM allocation retry or process termination. No explicit orphan-drain hook was found in the server destructor.


## betterVRAMd worker unload and application shutdown integration audit

Source reviewed on betterVRAMd branch `vmm-sleep-wake`:
- `vramd/core/lifecycle.py`
- `vramd/core/manager.py`
- `vramd/worker/process.py`
- `vramd/worker/pool.py`
- `vramd/api/server.py`
- `vramd/api/__main__.py`

### Per-model unload path

- API `POST /v1/models/unload` delegates to manager `unload_model()` or `unload_all_models()`.
- Lifecycle `_unload_model()` holds its lock, verifies the registered model, optionally performs configured sleep-before-unload, then calls `worker.stop()`.
- The worker is removed from `WorkerPool` only after stop succeeds. Pool removal itself rejects a still-tracked process.
- Model cache/mapping unload and lifecycle bookkeeping cleanup happen after worker stop. If stop raises, the path does not remove the worker or unload its mapping.
- Optional sleep-before-unload is conservative: if SLEEP fails, teardown aborts rather than proceeding while the worker may still own resident GPU allocations. This option is separate from the unconditional process-stop path.
- Quarantined workers skip optional sleep-before-unload and proceed to process stop, since the sleep path is already known unsafe.

### Worker process stop guarantees

- Worker stop first requests graceful shutdown over private IPC when the backend is ready, then closes the IPC channel.
- It waits for the entire process group, not just the direct child.
- On timeout it sends SIGTERM and waits again. If configured, it may then send SIGKILL and wait for the process group to exit.
- If the process group still has not exited, stop raises `WorkerShutdownError` and leaves the process tracked; it does not clear ownership state or pretend the worker is unloaded.
- Only after process-group exit and successful child wait does `_clear_state()` clear process/backend references and set model state to unloaded.
- Therefore successful betterVRAMd unload means the llama.cpp worker process has exited. This is stronger than merely closing its HTTP/IPC channel or receiving a shutdown response.

### Pool-wide shutdown

- `WorkerPool.shutdown_all()` attempts to stop every retained worker and collects errors. Workers whose stop fails remain in the pool.
- It raises if any worker failed to stop. Lifecycle shutdown does not remove pool entries or clear the model cache after that failure.
- On full success, lifecycle removes stopped workers and clears model cache only after all worker processes have stopped.
- In the single-worker fallback, lifecycle likewise calls stop before clearing active worker state and cache.
- Shutdown's optional sleep-before-unload loop runs before pool shutdown. If that optional sleep raises, the subsequent stop pass is not reached for that shutdown invocation. This is deliberate fail-safe behavior in current source; it may leave the process tracked for a later explicit cleanup attempt rather than forcing teardown after a failed sleep.

### API and manager shutdown ordering

- `POST /v1/app/shutdown` sets the API shutdown-request event. It does not itself stop workers inside the request handler.
- Standalone API entrypoint waits for that event, then in `finally` calls `api.stop()` followed by `manager.stop()`, even if API teardown raises.
- API stop closes request admission, stops the HTTP server, waits for active handlers, and joins queue-consumer and registration threads. It does not own model worker shutdown.
- Manager stop closes inference admission, waits for active inference and lifecycle transitions to drain, stops started components, then calls lifecycle shutdown.
- If component or lifecycle shutdown fails, manager enters FAILED state and reports the error rather than claiming a clean stop. Failed components remain tracked for retry.
- The standalone entrypoint's nested `finally` ensures manager stop is attempted even if API stop fails.
- `KeyboardInterrupt` also enters the same finally cleanup path.

### Assessment

- Per-model unload and application shutdown both route through the worker's verified process-group stop before cache/mapping release.
- A successful worker stop ends the llama.cpp process, so its process-owned CUDA resources are then subject to CUDA driver process teardown. This complements, rather than replaces, the in-process VMM buffer destructor/orphan cleanup path.
- Failed stop remains visible and prevents worker removal/cache clearing; failed lifecycle shutdown prevents manager from reporting STOPPED.
- API shutdown endpoint's response says shutdown is requested; actual cleanup is asynchronous through the standalone entrypoint's wait/finally sequence. It should not be interpreted as proof cleanup has already completed when the HTTP response is returned.
- No production change proposed from source inspection alone. No build, tests, GPU diagnostics, server launch or model load performed.


## Worker background threads, queued work, and process-group exit audit

Source reviewed on betterVRAMd branch `vmm-sleep-wake`:
- `vramd/worker/process.py`
- `vramd/worker/pool.py`
- llama.cpp `tools/server/server.cpp`
- `tools/server/server-http.cpp`
- `tools/server/server-context.cpp`
- `tools/server/server-queue.cpp`
- `tools/server/server-ipc.cpp`

### betterVRAMd process containment

- Worker launch uses `subprocess.Popen(..., start_new_session=True)`, placing the llama.cpp worker in a new POSIX session/process group. The worker's inherited control/cancellation descriptors are explicitly passed; parent-side child descriptor copies are closed immediately after launch.
- Stop sends graceful shutdown over IPC when ready, closes the IPC backend, then polls both the direct child and process-group existence. It escalates to SIGTERM and optionally SIGKILL, each followed by a process-group exit wait.
- A successful stop reaps the direct child and only then clears worker process/backend state. If any process-group member remains after configured timeouts, stop raises and leaves the worker tracked.
- This protects against ordinary forked descendants that remain in the worker's process group, not only the direct llama-server child.
- Process-group containment has a boundary: a descendant that deliberately creates a new session/process group (for example via `setsid()`) would no longer be found by `killpg(worker_pid, 0)` or signalled by `killpg(worker_pid, signal)`. The inspected normal llama.cpp server/IPC path did not reveal a model-serving subprocess that daemonizes this way, but the process-group strategy is not a universal descendant-tree/container boundary. Treat this as a general containment limitation, not evidence of an observed escaped process.

### llama.cpp queue and inference thread

- The main server task loop runs on the thread calling `server_context::start_loop()`. It processes tasks, slot updates, and lifecycle operations.
- The queue also owns a dedicated worker thread for `yield_to_queue()`. On loop termination, `worker_stop()` sets its stop flag, notifies it, and joins it. The loop does not return while that worker thread remains joinable/running.
- Lifecycle operations execute only after `n_inflight == 0` and the normal, deferred, and unhandled task queues are empty. Request admission tracks in-flight work and blocks new requests during lifecycle transitions/asleep quarantine.
- Queue termination sets `running=false` and `terminated=true`, wakes waiters, and fails any lifecycle operation that had not started. The main loop then exits and joins its queue worker thread.
- Pending queue entries are not individually drained as completed inference during termination; termination stops task processing. This is safe for process teardown because response readers are separately terminated/woken and the process is exiting, but it is not a promise that every queued request receives a normal completion response.

### IPC dispatcher threads (important)

- The betterVRAMd IPC server owns a reader thread and a cancellation-control thread; `server_ipc_context::join()` joins both and closes inherited descriptors.
- Ordinary IPC requests are dispatched using detached per-request threads. They increment `active_requests` before launch and decrement it on completion, including thread-creation failure handling.
- On IPC shutdown, the reader handles the shutdown request inline, exits its read loop, sets stopping, and calls `ctx_server.terminate()` when readiness was announced.
- Crucially, before the IPC reader returns, it waits on `active_condition` until `active_requests == 0`. The source comment explicitly says this keeps the IPC context alive until detached dispatchers release their route/queue references. Queue/result termination wakes response readers, allowing pending dispatchers to finish or unwind.
- Application cleanup calls IPC stop, terminates the server queue, then joins IPC threads. The IPC context destructor also calls stop and join as a fallback. Thus detached dispatchers are not simply abandoned when the reader thread exits; the reader has an explicit completion barrier.
- The normal inference dispatch path can wait on queue results, so the important dependency is queue termination waking those readers before IPC join waits for the detached dispatchers. The inspected cleanup order does this.

### HTTP and other server-owned threads

- In non-IPC mode, HTTP listener threads are stopped and joined. The shared cpp-httplib thread pool is shut down and destroyed only after listener threads have joined; source comment notes queued requests still refer to their servers until workers finish.
- In the betterVRAMd worker's IPC mode, the HTTP server is not started. The relevant background threads are therefore the IPC reader/control threads, detached IPC dispatchers, and server queue worker.
- The managed/router monitor thread, when present in the separate managed-server mode, is joined after cleanup. The IPC worker mode audited here does not create that monitor thread.
- The server's session-GC manager is stopped first during cleanup; SSE clients are marked stopping; MCP manager is shut down; the queue and IPC paths are then terminated/joined before normal process return. No detached model-serving thread was identified outside the explicitly counted IPC dispatcher threads in the reviewed worker mode.

### Assessment

- For the betterVRAMd IPC worker path, source shows explicit shutdown barriers for all identified server-owned background work: queue worker join, IPC reader/control thread joins, and an active-dispatcher count reaching zero. HTTP thread-pool shutdown/join is present for standalone HTTP mode but is not part of the managed IPC worker path.
- A successful betterVRAMd worker stop additionally waits for the worker process group to disappear and reaps the direct child before clearing ownership. This makes normal worker exit a strong boundary for process-owned CUDA resources.
- The process-group check cannot detect descendants that intentionally escape into another session/process group. No such model-serving subprocess was identified in the inspected normal IPC worker code. This remains a containment caveat rather than a demonstrated leak.
- No production change proposed from source inspection alone. No build, tests, GPU diagnostics, server launch or model load performed.


## P4 source-audit checkpoint (2026-12-12)

The additional lifecycle audit has now covered the worker's process-group stop, llama.cpp's queue thread, IPC reader/control threads, detached IPC request dispatchers, and the standalone HTTP thread pool.

**Source-level result:** no unjoined model-serving background thread or ordinary in-group child process was identified in the betterVRAMd IPC worker path. The detached IPC dispatchers are explicitly counted and drained before the IPC reader exits; the queue worker is joined; betterVRAMd does not clear worker ownership until the process group is gone and the direct child is reaped. The remaining process-containment caveat is a descendant that deliberately escapes into a different session/process group. No such process was found in the inspected normal worker path.

**This does not close P4.** The acceptance blocker remains the memory-accounting evidence:
- The earlier live multimodal run crossed the preserved 512 MiB free-VRAM reserve by about 100 MiB according to synchronized CUDA phase telemetry.
- The one-second NVML sampler reported materially more free memory at the apparent peak; the discrepancy remains unexplained.
- Existing pool counters did not emit records in the prior run, and source review shows they are not a complete device-wide allocation ledger.
- The opt-in pool/matmul-path and correlated phase diagnostics have been implemented in the llama.cpp fork but have not been built or exercised in the current validation window.
- The separate exact-text period symptom remains a correctness investigation and must not be used as evidence for or against VRAM accounting.

**Remaining P4 acceptance work requires an explicitly approved hardware window.** Keep the 512 MiB reserve and current admission policy unchanged; capture timestamp-correlated CUDA/NVML samples, actual pool/matmul path diagnostics, and repeatable load/inference/sleep/unload measurements. Do not rebuild, launch a model, infer, or run GPU diagnostics before approval.

No production code or admission-policy change is justified by this source-only lifecycle review.


### Diagnostic instrumentation semantics refinement (2026-12-12)

Rechecked the current llama.cpp fork source for `GGML_CUDA_PATH_STATS` and `GGML_CUDA_PHASE_STATS`:

- Pool-selection records are emitted when `new_pool_for_device()` constructs a temporary CUDA pool. They identify the selected implementation and stream/device/build flags; they are not one record per allocation and do not quantify pool bytes or allocation frequency.
- Matmul-route records are deliberately **first occurrence per route per logical CUDA device**. They prove that a route was exercised and preserve the first tensor shape/type seen for that route, but do not report invocation counts, relative frequency, later shapes, or which route dominated total inference work. Treat them as route-presence evidence, not a workload profile.
- The route logger caches the `GGML_CUDA_PATH_STATS` enable flag on its first call. Pool-selection logging reads the flag at pool construction. In normal worker operation the environment is established before process startup, so both see the configured value; do not toggle the variable after CUDA work has begun and expect consistent coverage.
- The decode-batch memory snapshot is emitted only after a successful output-bearing decode batch and only when `GGML_CUDA_PHASE_STATS=1`. It is a synchronized device-wide sample at that boundary, not a continuous peak sampler, not per-request attribution, and not a substitute for MTMD phase samples or an external NVML trace.
- Each phase record takes its monotonic and Unix timestamps immediately before iterating backend GPU devices and querying their properties/memory. The timestamp identifies the beginning of the sampling pass; multi-device samples are sequential rather than simultaneous. For the single logical CUDA device currently under test, this is a small but explicit timing detail.
- The CUDA memory sample still uses backend `cudaMemGetInfo()` semantics and may represent a logical-device share when virtual devices share one physical GPU. Correlation must use PCI identity and account for any share divisor before comparing against physical NVML totals.

**Implication for the next approved validation:** collect all path-stat records from worker startup through inference, but interpret them as a set of routes/pool choices observed, not route counts. Pair every phase record with external timestamped NVML device/process samples. If a later question requires route prevalence or per-route memory peaks, that needs a separately designed counter/timestamp instrumentation change; it is not supplied by the current opt-in diagnostics. No code change made from this review.


### CUDA graph and cuBLAS workspace allocation follow-up (2026-12-12)

Reviewed the CUDA backend allocation and graph paths in `ggml/src/ggml-cuda/ggml-cuda.cu` and `ggml/src/ggml-cuda/common.cuh`.

- CUDA graph executable instances are created with `cudaGraphInstantiate()` when graph capture is enabled and compatible. The backend explicitly disables CUDA graphs when compute capability is below Volta (`GGML_CUDA_CC_VOLTA`, SM 7.0).
- The GTX 1050 is Pascal / SM 6.1, so this backend path disables CUDA graph execution for the target GPU. Driver-managed CUDA graph executable memory is therefore not a plausible explanation for the observed GTX 1050 VRAM discrepancy on this build. This conclusion is specific to the CUDA graph path and target architecture; it does not exclude other CUDA driver/runtime overhead.
- cuBLAS handles allocate a separate workspace with direct `cudaMalloc()` when the supported cuBLAS version path initializes a handle. Workspace size is 4 MiB for non-Hopper CUDA devices and 32 MiB for Hopper-or-newer devices. The allocation is associated with each initialized device/stream handle and released in `ggml_backend_cuda_context` destruction.
- Therefore 4 MiB is a per-initialized-handle amount, not necessarily a single fixed 4 MiB per physical GPU. The actual count depends on which stream handles are initialized. Source alone does not establish how many were initialized in the historical Qwen run.
- These cuBLAS workspace allocations bypass the legacy temporary-pool counters and are not represented as a named model/context category in the fit-helper output. They should be treated as known direct CUDA backend overhead, while avoiding an assumed aggregate until runtime handle count is captured.
- Other direct CUDA allocations remain outside temporary-pool stats, including ordinary backend buffers allocated through `ggml_cuda_device_malloc()`. This source review does not provide a complete inventory of all CUDA runtime/driver internal allocations.

No code change proposed. No build, test, model load, inference, or GPU diagnostic performed.


### CUDA temporary allocator: missing pool-stat explanation (2026-12-12)

Inspected the complete `new_pool_for_device()` selection logic and both CUDA temporary pool implementations in llama.cpp `ggml/src/ggml-cuda/ggml-cuda.cu`.

- With a VMM-enabled build, unless `GGML_CUDA_NO_POOL_VMM` is defined, and when the logical CUDA device reports VMM support, the default temporary allocator is `temporary-vmm`. The debug allocator overrides this; otherwise the legacy allocator is selected.
- `GGML_CUDA_PATH_STATS=1` emits a pool-selection record with `selected=temporary-vmm|legacy|debug` and compile/runtime flags. This is the definitive source-level diagnostic for which temporary pool was selected for each device/stream.
- The detailed `GGML_CUDA_POOL_STATS` counters (`allocs`, `fresh`, `reuse`, `pool_bytes`, `checked_out_bytes`, `cached_bytes`, flush counts, etc.) are implemented only in `ggml_cuda_pool_leg`. The `ggml_cuda_pool_vmm` implementation has no corresponding stats or allocation event logging.
- Therefore, if the prior run selected `temporary-vmm`, absence of `pool-stats` records is expected and does **not** show that no temporary allocations occurred. It is not evidence of a failed environment flag. The historical allocator choice still needs confirmation from the captured `path-stats pool` records or build flags.
- The VMM temporary pool reserves a large virtual address range (up to 32 GiB, shrinking only if VA reservation fails); this is address-space reservation, not 32 GiB of physical VRAM. Physical device memory is committed incrementally in allocation-granularity chunks through `cuMemCreate()` + `cuMemMap()`. `pool_size` tracks mapped physical bytes, while `pool_used` tracks the active stack-like suballocations.
- A VMM-pool free only reduces `pool_used`; it does not unmap/release the physical chunks. The pool retains its mapped physical backing until pool destruction. Thus a low current `pool_used` value would not imply low VRAM occupancy, and there is no existing runtime log exposing `pool_size` or `pool_used` for this pool.
- The legacy pool has a related retention behaviour: freed allocations are cached and remain in `pool_size` until cache flush or pool destruction. Its counters distinguish checked-out from cached bytes, but those counters are absent from the VMM pool.
- This is a material observability gap for the likely VMM-pool path. The current path-selection log can identify the allocator, but cannot quantify mapped physical pool backing or current suballocation use. A narrowly scoped follow-up instrumentation change could log VMM pool growth, active bytes, and retained mapped bytes at allocation/free boundaries; do not infer those values from legacy counters.
- Separate model-weight VMM allocations remain a different mechanism from this temporary CUDA pool. Do not combine their sizes or label the temporary pool as model weights.

**P4 implication:** on the next approved hardware run, first establish the actual selected pool using `GGML_CUDA_PATH_STATS`. If it is `temporary-vmm`, the existing legacy pool counters cannot answer the missing-allocation question. The next diagnostic should expose `pool_size` and `pool_used` for that implementation, ideally alongside timestamped CUDA/NVML samples. No production code change made in this source-only step.


### Per-stream CUDA pool and cuBLAS workspace multiplicity (2026-12-12)

Follow-up inspection of `common.cuh` confirms the CUDA backend stores pools, streams, cuBLAS handles, and cuBLAS workspace pointers in arrays indexed by device and stream.

- `GGML_CUDA_MAX_STREAMS` is 8. This is a capacity, not proof that all eight streams/handles/pools are initialized for the GTX 1050 workload.
- CUDA streams are created lazily by `stream(device, stream)`; cuBLAS handles and their workspace allocations are also created lazily by `cublas_handle()`.
- For the current Pascal GPU, each initialized cuBLAS handle on the supported CUDA/cuBLAS version path allocates a 4 MiB workspace. The structural upper bound is therefore 8 × 4 MiB = 32 MiB per CUDA backend context/device if all eight stream handles are initialized. Actual count must be established from runtime instrumentation; do not assume the maximum.
- Temporary CUDA pools are likewise held in a per-device/per-stream array and created lazily. Consequently, multiple stream slots can own separate temporary pools. For the VMM pool, each such instance can retain its own mapped physical backing until backend-context destruction. The prior pool-selection log identifies device and stream, so repeated records with different stream indices indicate distinct pool instances.
- This makes per-stream multiplicity important when reconciling memory: count each distinct pool instance and cuBLAS workspace once, but do not multiply by eight unless all slots are shown active.
- The 4 MiB workspace is an explicit CUDA allocation and is outside temporary-pool allocation counters. VMM pool mapped backing is also outside the legacy-only pool stats. Both categories can contribute to device-wide VRAM usage while being absent from the model/context/compute fit-helper rows.

No change to the 4 MiB workspace size or admission policy proposed. Runtime count and mapped pool-size instrumentation remain validation tasks.


### Direct CUDA allocations and pinned host-memory classification (2026-12-12)

Reviewed `ggml_cuda_device_malloc()`, CUDA backend context destruction, CUDA buffer ownership, and CUDA host-buffer allocation in `ggml/src/ggml-cuda/ggml-cuda.cu` plus backend context declarations in `common.cuh`.

**Direct device allocation paths**
- `ggml_cuda_device_malloc()` selects `cudaMallocManaged()` only when unified memory is explicitly enabled; otherwise it calls `cudaMalloc()`. The HIP-only unsupported-managed fallback is not relevant to the NVIDIA GTX 1050 build.
- In the inspected CUDA backend source, this helper backs the legacy temporary pool's fresh allocations and debug-pool allocations. The VMM temporary pool instead uses driver VMM `cuMemCreate()` + `cuMemMap()`. Model-weight VMM is a separate allocation/ownership path already audited.
- cuBLAS workspace allocation is a separate direct `cudaMalloc()` call in lazy `cublas_handle()` initialization. It is not allocated through the temporary pool and therefore is not counted by its pool counters.
- CUDA backend buffer contexts own either a normal `dev_ptr` (released with `cudaFree()`) or a VMM buffer record (released through VMM destroy). These are persistent backend buffer allocations, not temporary-pool suballocations. Fit-helper model/context/compute categories are intended to describe model/context memory, but source-only review does not prove every backend buffer is represented exactly once in those categories. Avoid adding these again without allocation identity evidence.
- The backend context destructor releases initialized streams, cuBLAS handles, cuBLAS workspaces, and cuBLASLt handles. The workspace pointer is explicitly freed with `cudaFree()`. This confirms the workspace is context-lifetime device memory, not a permanent driver reservation.
- Stream/event/handle objects are created lazily. CUDA stream creation, event creation, cuBLAS/cuBLASLt handle creation and CUDA driver bookkeeping may carry implementation-dependent overhead, but this code does not report their VRAM byte cost. Do not assign a speculative fixed VRAM amount to them.
- No CUDA graph executable memory is expected on GTX 1050 SM 6.1 because the backend disables CUDA graph execution below Volta, as recorded above.

**Pinned host memory (system RAM, not model VRAM)**
- CUDA host buffer allocation uses `cudaMallocHost()` and frees with `cudaFreeHost()`. On failure, it falls back to an ordinary CPU backend buffer.
- `ggml_backend_cuda_register_host_buffer()` can pin an existing host allocation using `cudaHostRegister()`; unregister uses `cudaHostUnregister()`. Registration pins existing pages rather than allocating a second copy of the buffer.
- These paths consume or constrain host physical memory/page-locking resources, not an additional device VRAM allocation. They should be investigated separately if host RAM pressure or paging becomes relevant, but must not be added to the VRAM budget.
- The CUDA host-buffer type reports a maximum allocation size of 4 GiB, with a source comment noting very large pinned allocations can fail and fall back to pageable CPU memory. This is a maximum accepted buffer size, not evidence that 4 GiB is allocated.
- VMM sleep's pageable host weight backups are also host RAM, not VRAM; they are already covered in the separate VMM backup lifecycle audit.

**Accounting boundaries**
- Explicit, source-visible device memory outside the legacy temporary-pool counters includes per-stream cuBLAS workspaces, VMM temporary-pool mapped backing, and normal CUDA backend buffers. The latter may overlap model/context/compute estimates, so do not sum them blindly.
- CUDA runtime/driver internal allocations and metadata for streams/events/handles are not individually sized by these source paths. Device-wide CUDA/NVML samples include their net effect, but cannot attribute it.
- Pinned host buffers and pageable VMM sleep backups belong in host-RAM accounting, not VRAM accounting.
- No additional fixed VRAM reserve is justified from this source inspection. The approved hardware run should correlate path selection, VMM pool mapped/active byte instrumentation, workspace handle count, and device-wide CUDA/NVML samples before deciding whether any new estimator category is needed.

No production code, estimator, or admission-policy change proposed.


### Fit-helper category boundary versus actual CUDA backend buffers (2026-12-12)

Inspected the full memory-breakdown data path in llama.cpp `src/llama-model.cpp`, `src/llama-context.cpp`, `common/fit.cpp`, and the CUDA backend buffer allocator.

**What the fit categories actually contain**
- `llama_model::memory_breakdown()` sums model backend-buffer sizes by buffer type. In the helper's `no_alloc=true` path, it uses `ggml_backend_alloc_ctx_tensors_from_buft_size()` to estimate model tensor-buffer sizes without allocating their backing storage.
- `llama_context::memory_breakdown()` adds:
  - model buffer sizes as `model`;
  - context/KV memory-manager buffer sizes and MoE cache as `context`;
  - the context-owned output buffer as `context`;
  - scheduler backend compute-buffer size (or its precomputed expansion size in no-allocation mode) as `compute`.
- Thus model/context/compute rows describe the memory represented by model tensor buffers, context memory and scheduler compute buffers, grouped by their GGML backend buffer type. The CUDA backend's ordinary and VMM persistent backend buffers are represented when they are part of these tracked model/context/scheduler buffers.
- The no-allocation fit helper creates model/context metadata and scheduler sizing but does not execute inference. It therefore does not instantiate the runtime temporary CUDA pool through ordinary kernel temporary allocations, and does not lazily initialize cuBLAS handles/workspaces through GEMM execution.
- Consequently, temporary CUDA pool mapped backing and cuBLAS workspaces are outside the fit helper's model/context/compute categories. The fixed runtime reserve is separate headroom, not a measured or dynamically calculated representation of these allocations.

**Important fit-print omission**
- `common_get_device_memory_data_impl()`, used by `common_fit_print()`, folds only host buffer types and buffer types whose reported backend device exactly matches one of the model's listed devices. Other buffer types are skipped in this fit-print aggregation.
- The separate `common_memory_breakdown_rows()` diagnostic preserves unrecognized buffer types as `BUFFER_TYPE` rows, but `common_fit_print()` does not use that richer row list. It prints only per-model-device rows and Host.
- Therefore an unmatched non-host buffer type can be visible in the general memory-breakdown diagnostic but absent from the compact fit-helper output. Source inspection does not establish that the current GTX 1050 configuration creates a material unmatched CUDA buffer type; treat this as a protocol coverage limitation, not evidence of an actual missing allocation in the prior run.
- This is distinct from the temporary VMM pool and cuBLAS workspace omission: those are not model/context/scheduler buffer categories in the no-allocation fit model in the first place.

**Accounting consequence**
- Do not add persistent model/context/scheduler buffer sizes again to fit totals; they are already represented by those categories.
- Do not assume fit totals include temporary VMM pool backing or lazy cuBLAS workspace. These are separate runtime allocations and should be observed independently.
- For a complete future diagnostic, retain both the compact fit estimate and a richer breakdown of all buffer types, plus runtime telemetry for temporary pool backing/usage and cuBLAS workspace handles. Do not silently fold unmatched buffer rows into VRAM until their backend memory class/device mapping is explicit.
- No production code, estimator formula, or admission-policy change proposed.


### Diagnostic instrumentation placement and semantics (2026-12-12)

Inspected the exact temporary-pool and cuBLAS lazy-allocation methods in `ggml-cuda.cu` and the backend context arrays in `common.cuh`.

**Temporary VMM pool**
- Best minimal instrumentation point for physical backing growth is immediately after successful `pool_size += reserve_size` in `ggml_cuda_pool_vmm::alloc()`. At this point `cuMemCreate`, map, release of allocation handle, access setup and pool bookkeeping have all succeeded. Emit one structured event per growth with logical device, physical device, stream index, growth bytes, new mapped `pool_size`, current `pool_used`, granularity and maximum reserved virtual range.
- Best current-use instrumentation point is after `pool_used += size` in `alloc()` and after `pool_used -= size` in `free()`. Per-allocation events could be extremely noisy; prefer counters/high-water marks plus phase-boundary snapshots. Maintain `peak_pool_used` per pool instance if workload peak is required. `pool_size` is retained mapped physical backing, while `pool_used` is live stack-like suballocation bytes; the difference is retained but currently unused backing, not released VRAM.
- Emit a final pool-destroy event before unmap/free, with last `pool_size` and `pool_used`. This makes retention duration and release boundary observable. Do not claim physical memory is released until unmap completes successfully.
- Pool object is stored in `ggml_backend_cuda_context::pools[device][curr_stream_no]`, created lazily by `pool(device)`. Therefore each record needs logical device, physical device, stream index and backend-context instance identity. Device+stream alone may collide if multiple CUDA backend contexts exist in one process. A monotonically assigned context ID is safer than logging a raw pointer as a durable identity.
- Existing `GGML_CUDA_PATH_STATS` pool-selection record is emitted at pool creation and already reports device, physical device, stream and selected allocator. Extend that event or pair it with the pool growth/snapshot records; don't mistake selection for allocation evidence.

**cuBLAS workspace**
- Best instrumentation point is directly after successful `cudaMalloc(&cublas_workspaces[device][curr_stream_no], cublas_workspace_sizes[device])` and successful `cublasSetWorkspace()` in `ggml_backend_cuda_context::cublas_handle()`. Emit one event per newly initialized handle/workspace, including logical device, stream index, workspace bytes, backend-context ID and CUDA/cuBLAS version/build capability context if useful.
- Count actual non-null workspace pointers, and sum their configured sizes, rather than multiplying a theoretical stream maximum. The workspace size is indexed by device but each stream slot has its own pointer. On GTX 1050 supported CUDA/cuBLAS path uses 4 MiB per initialized stream handle.
- If `cublasSetWorkspace()` fails after allocation, the event should not report successful usable workspace; error path/cleanup should be considered if instrumentation is changed. Existing destructor frees every non-null workspace pointer. Emit a summary before destruction if a per-context total is desired; don't add both per-allocation and summary totals together.
- cuBLASLt handle creation has no explicit workspace allocation in the inspected method; don't attribute a 4 MiB workspace to cuBLASLt without separate source evidence.

**Low-noise reporting recommendation**
- Keep existing per-pool allocator selection and per-route first-occurrence diagnostics.
- Add VMM pool growth events (rare, directly useful), plus one snapshot per CUDA phase boundary containing each live pool's `pool_size`, `pool_used`, and peak use. Snapshot must iterate the actual per-device/per-stream pool slots and include context ID; dynamic-cast or explicit virtual stats interface should avoid assuming every pool is VMM.
- Add one cuBLAS workspace allocation event per successful workspace creation and a per-context count/byte summary at teardown. No need for per-kernel or per-GEMM workspace logging.
- Use the existing phase-stat enable switch or a dedicated opt-in switch consistently, with environment read before CUDA work begins. Keep instrumentation observational and avoid CUDA synchronization solely to log counters.
- Pool counters are host-side bookkeeping and can be sampled without device synchronization, but label them as allocator state at the sample boundary. They are not guaranteed to be an atomic snapshot relative to concurrent stream allocations unless access is protected or sampling occurs at a known idle/phase boundary. Existing lifecycle phase samples occur after specific synchronization/idle boundaries; still distinguish host counter snapshot from device-wide CUDA memory telemetry.
- A phase record should include both allocator state and CUDA device-wide free/total sample with the same monotonic/Unix timestamp convention, but retain separate fields and semantics. CUDA memory sample is not attributable to the pool; pool counters identify known suballocation backing only.
- No production code change made. This is a proposed minimal instrumentation design for a future approved diagnostic patch, not a request to change admission policy.


### Phase-stat integration feasibility and concurrency boundary (2026-12-12)

Compared the server phase sampler with the CUDA backend pool/context ownership and graph stream-selection code.

**Existing server sampler boundary**
- `server_log_device_memory_snapshot()` is a server-layer helper. It can synchronize a supplied llama inference context, then query backend device properties and emit device-wide memory telemetry.
- It has no reference to `ggml_backend_cuda_context` objects, their per-stream pool arrays, or cuBLAS workspace pointer arrays. Extending only this helper cannot obtain allocator counters.
- The backend pool objects are owned by `ggml_backend_cuda_context::pools[device][stream]`; cuBLAS workspace pointers are owned by the same context. These are internal CUDA backend implementation details.
- A generic backend memory-statistics API could bridge the layers, but that is a larger API/design change than adding fields to the existing server log helper. Do not couple server code directly to CUDA-private structs.

**Counter concurrency and safe sampling**
- VMM pool `pool_used` and `pool_size` are ordinary `size_t` fields with no internal mutex or atomic operations in the inspected implementation. Pool creation and lazy cuBLAS workspace initialization also mutate ordinary per-context arrays.
- CUDA graph evaluation changes `curr_stream_no` while walking graph nodes and launching work across selected streams. The host-side graph traversal is sequential in this path, but the existence of multiple CUDA streams does not make the pool bookkeeping itself an atomic multi-stream snapshot.
- Do not iterate pool arrays or read mutable counters from an arbitrary monitoring thread while graph evaluation may be creating/using pools. A safe implementation needs either a documented backend-idle/synchronized sampling contract or explicit locking/atomic snapshot support. Do not add a mutex around hot allocation/free paths without measuring its cost.
- Existing server phase samples at queue-idle lifecycle boundaries are more suitable than arbitrary periodic sampling. Decode-batch samples follow a completed/synchronized processing boundary, but a dedicated backend stats API would still need to guarantee that host-side graph evaluation has returned before reading pool/context arrays.
- A CUDA stream synchronization alone is not a host-side ownership lock. The snapshot contract must cover both completed GPU work and no concurrent host mutation of the allocator/context structures.

**Minimal implementation options**
1. **Lowest-risk first patch:** emit structured VMM pool growth events at the successful `pool_size += reserve_size` point, and maintain per-pool `peak_pool_used` during the existing `pool_used += size` update. Emit pool destruction summary before teardown. This avoids cross-layer access and extra locks; it provides retained backing growth and peak live suballocation without per-allocation log spam.
2. Emit cuBLAS workspace creation records immediately after successful `cublasSetWorkspace()`, and optionally a context teardown summary by counting non-null workspace pointers. This uses the existing owner and avoids querying it externally.
3. If exact per-phase current `pool_used` and `pool_size` snapshots are still required, add a backend-owned snapshot method with explicit synchronization/idle contract and a stable context ID. Expose it through a generic backend diagnostic API or have the backend emit the records itself at a controlled boundary. Avoid direct server access to CUDA-private structures.
4. Keep CUDA device-wide memory samples in the server layer. Correlate by timestamp, physical PCI identity and context/device/stream identity; do not merge allocator counters into the CUDA/NVML free/used values as if they were an independent additive ledger.

**Semantics**
- `pool_size`: physical VMM backing currently mapped by this pool instance and retained until pool destruction; growth events directly quantify committed backing.
- `pool_used`: current stack-like suballocation watermark. Because frees are LIFO and simply decrement the cursor, a phase-boundary value may be zero even though the pool retains all of `pool_size`. A high-water mark is more useful for peak temporary demand.
- `peak_pool_used`: should be monotonic for the pool lifetime and reset only with a new pool instance. It is not equivalent to peak physical backing because granularity rounding and retained capacity make `pool_size` a separate quantity.
- Workspace records should report actual successful workspace pointer allocations, not theoretical stream capacity. Do not infer the number of initialized handles from `curr_stream_no` or maximum stream count.
- None of these diagnostics require a new CUDA synchronization call. The allocation events occur after successful allocation/bookkeeping; device-wide telemetry remains a separate sample.

**Recommendation**
- Start with option 1 plus option 2: allocator-local growth/peak/workspace events and teardown summaries. This is the narrowest patch with the highest diagnostic value and no server/backend API redesign.
- Add a phase snapshot API only if the approved hardware run shows that growth events, peak-use counters and workspace totals are insufficient to explain the discrepancy.
- No production code change made; no build or runtime test performed.


### Diagnostic build-flag and logging-convention compatibility (2026-12-12)

Inspected CUDA backend environment parsing, existing path/pool diagnostic gates, VMM compile guards, cuBLAS workspace initialization, and CUDA backend CMake definitions.

**Build-time versus runtime gates**
- Temporary VMM pool implementation is compiled only under `GGML_USE_VMM && !GGML_CUDA_NO_POOL_VMM`; runtime pool selection additionally requires the logical device's VMM capability. Otherwise the legacy pool is selected.
- `GGML_CUDA_NO_POOL_VMM` is a CMake/build definition (the CUDA CMake file adds the compile definition when the corresponding option is enabled), not a runtime environment switch. `GGML_CUDA_NO_VMM` separately disables model-weight VMM and does not by itself mean temporary pool VMM is disabled.
- Existing `GGML_CUDA_PATH_STATS` and `GGML_CUDA_POOL_STATS` are runtime environment flags. The CUDA backend has a shared `ggml_cuda_env_flag()` parser. `GGML_CUDA_PATH_STATS` already emits pool selection and first-occurrence matmul route records; `GGML_CUDA_POOL_STATS` gates legacy-pool counters only.
- Existing server phase snapshots are separately gated by `GGML_CUDA_PHASE_STATS` in server code. These switches are independent; enabling phase snapshots does not currently enable CUDA allocator records.
- There is no separate CMake option required for opt-in log records. A narrowly scoped allocator diagnostic can remain compiled into the CUDA backend and emit nothing unless its runtime flag is enabled, matching existing project convention.

**Logging conventions and recommended gate**
- CUDA backend diagnostics use `GGML_LOG_INFO` for opt-in structured records and include the `GGML_CUDA_NAME` prefix. Existing path-stat records use stable key/value fields and identify device/stream/selection.
- Reuse `GGML_CUDA_PATH_STATS` for VMM pool growth/peak/destroy and cuBLAS workspace records rather than introduce another environment variable. This keeps the hardware-validation launch configuration compact and ensures path selection and actual allocation events are captured together.
- Add a dedicated helper for allocation records if needed, but be aware that `ggml_cuda_env_flag()` itself simply parses the current environment; call sites such as matmul route logger cache the result in a function-local static, while pool selection reads it when each pool is created. For consistent startup-only behavior, evaluate the diagnostic flag once in a function-local static helper and document that it must be set before CUDA work begins.
- Logging should be event-based and low volume: VMM pool growth, VMM pool destruction summary, cuBLAS workspace successful initialization, and backend-context workspace summary. Peak-use tracking is a counter update only when the flag is enabled; no per-allocation output.
- Existing VMM pool constructor currently receives only logical device; adding stream/context identity to its diagnostic metadata requires passing those values from `new_pool_for_device(ctx, device, stream_no)`. Do not rely on a raw object pointer as a stable context ID. If IDs are introduced, assign monotonically using a process-wide atomic counter in backend-context construction.
- The cuBLAS workspace allocation and successful `cublasSetWorkspace()` are adjacent in `ggml_backend_cuda_context::cublas_handle()`. Emit the success record only after both operations succeed. Workspace pointers are per device/stream; teardown already iterates and frees every non-null pointer, providing a natural place for a single context summary.
- Avoid emitting an extra CUDA memory query or synchronization for these events. The log describes allocator bookkeeping; the existing server phase sampler remains the separate source of device-wide memory telemetry.

**Caveats**
- If the VMM pool is compiled out or a device does not support VMM, no VMM growth records should be expected. The existing pool-selection record identifies this.
- If cuBLAS path is not exercised, no workspace record should be expected. A route diagnostic alone does not prove a cuBLAS handle was initialized; the workspace event is the direct evidence.
- The CUDA build's architecture flags and VMM compile definitions remain part of the validation record; changing runtime logging must not change allocator selection or memory policy.
- No production code change, build, or runtime test performed.


### Minimal allocator-diagnostic implementation checklist (2026-12-12)

This is the proposed first implementation scope for the llama.cpp `bettervramd-vmm` fork. It is architecture-neutral and capability-gated; Pascal is the current validation target, not a design constraint.

**Required records and counters**

1. **VMM pool identity**
   - Pass `stream_no` from `ggml_backend_cuda_context::new_pool_for_device()` into the VMM pool constructor.
   - Retain logical device, physical device, stream index, and a monotonically assigned backend-context ID.
   - Keep existing pool-selection record unchanged in meaning. It proves which allocator was selected, not that it allocated physical backing.
2. **VMM backing growth**
   - At the successful end of the VMM growth block, immediately after `pool_size += reserve_size`, emit one event with context ID, logical/physical device, stream, `growth_bytes`, new `pool_size`, `pool_used`, granularity and maximum VA reservation.
   - Emit only after mapping, handle release and access setup have all succeeded and bookkeeping has been updated.
3. **VMM peak live use**
   - Add `peak_pool_used`, update it after `pool_used += size`, and only when diagnostics are enabled.
   - Do not emit per-allocation/free log lines. The high-water mark is sufficient for the first hardware comparison.
   - Report current `pool_used` and `peak_pool_used` in the pool teardown summary. Current use may be zero while backing remains mapped.
4. **VMM teardown**
   - Emit a `destroy_begin` record before unmapping, containing last `pool_size`, current `pool_used`, peak use and identity. Label this as backing about to be released, not as already freed.
   - Emit `destroy_complete` only after unmap and virtual-address release have both succeeded. If cleanup fails, do not report successful release.
   - Preserve existing cleanup/error behaviour; diagnostics must not hide or alter CUDA cleanup failures.
5. **cuBLAS workspace**
   - In `ggml_backend_cuda_context::cublas_handle()`, emit a workspace allocation record only after both `cudaMalloc()` and `cublasSetWorkspace()` succeed.
   - Include context ID, logical device, stream index and actual workspace bytes. Do not infer allocation count from maximum streams.
   - At context destruction, count non-null workspace pointers and sum their configured sizes; emit one summary before freeing them. This is a count/byte total, not a separate allocation to add again to event totals.

**Gate and compatibility**
- Gate all new records and peak-counter work with the existing `GGML_CUDA_PATH_STATS` startup diagnostic flag.
- Use the existing structured `GGML_LOG_INFO` style and stable key/value fields. No new CMake option or environment variable is required.
- The VMM-specific code remains inside its existing `GGML_USE_VMM && !GGML_CUDA_NO_POOL_VMM` compile guard. If the device selects the legacy pool, no VMM growth/peak events are expected.
- Workspace records are emitted only on CUDA/cuBLAS builds and only when a workspace is actually allocated. Build/library capability can mean no workspace record on some configurations.
- Record device and stream identities; do not hardcode SM version, workspace size, stream count, VMM support, or CUDA graph support.

**Explicitly defer**
- No periodic per-phase traversal of pool arrays. It introduces a synchronization/locking and ownership contract not needed for the first diagnostic.
- No new generic backend memory-statistics API and no direct server-layer access to CUDA-private structures.
- No per-allocation event stream, allocation IDs, per-kernel correlation or per-route counters.
- No legacy-pool counter redesign. Existing legacy statistics remain useful when legacy allocator is selected; they do not describe VMM pool backing.
- No attempt to combine pool bytes or cuBLAS workspaces into fit-helper totals or the fixed runtime reserve. First collect evidence and avoid double-counting.
- No allocator selection, pool retention, workspace size, model admission, reserve, or sleep/wake policy changes.

**Implementation review checklist**
- [ ] Context IDs are unique for the process lifetime and assigned without relying on pointer values.
- [ ] VMM pool identity includes stream index passed at construction.
- [ ] Growth event occurs only after successful mapping/access setup and `pool_size` update.
- [ ] Peak counter is monotonic for one pool lifetime and does not add hot-path logging.
- [ ] Teardown distinguishes begin from successful completion; failure never looks like a release.
- [ ] Workspace event follows successful `cublasSetWorkspace()`.
- [ ] Workspace summary counts actual non-null pointers and sums their actual configured sizes.
- [ ] All new diagnostics are silent when `GGML_CUDA_PATH_STATS` is disabled.
- [ ] Legacy pool, debug pool, non-VMM builds and non-CUDA builds retain existing behaviour.
- [ ] No extra CUDA synchronization, memory query, allocator lock or admission-policy change is introduced.

**Validation boundary**
- First validation can be source/build-only with diagnostics disabled and enabled; do not launch a model until the user explicitly approves a hardware window.
- Hardware acceptance later must verify both VMM and legacy selection cases where available, multiple stream instances if the workload creates them, workspace event count, retained backing versus peak use, and correlation with CUDA/NVML samples.
- This checklist is a proposed patch specification, not a claim that the diagnostics have been implemented or tested.


### First CUDA allocator diagnostic patch applied (2026-12-12)

Implemented source changes in `napolonia/llama.cpp`, branch `bettervramd-vmm`:

- `6c7ea3f` — add backend-context diagnostic identity and emit a cuBLAS workspace allocation event after successful `cudaMalloc()` and `cublasSetWorkspace()`.
- `ce6982b` — add VMM temporary-pool identity (context/device/stream), backing-growth events, peak live-use tracking, and destroy-begin/destroy-complete records.
- `e9b0740` — cache `GGML_CUDA_PATH_STATS` on backend-context creation and use that cached flag for workspace events.
- `cd191ca` — emit one backend-context teardown summary with actual non-null workspace count and total configured workspace bytes.
- `b57a529` — pass the context's cached startup diagnostic flag into VMM pools so pool and workspace diagnostics share the same gate.

**Current source behaviour**
- Context IDs use a process-wide atomic counter; VMM records include context ID, logical device, physical device and stream.
- VMM growth event is after successful map/access setup and `pool_size` bookkeeping.
- `peak_pool_used` is updated only when path diagnostics are enabled; no per-allocation log events or new synchronization.
- Pool teardown distinguishes `destroy_begin` from `destroy_complete`; the latter is emitted only after the existing unmap/address-free calls return successfully.
- Workspace allocation event follows successful workspace setup. Context teardown summary counts non-null workspace pointers and sums the per-device configured workspace sizes.
- Diagnostics are gated by the backend context's startup-cached `GGML_CUDA_PATH_STATS` value. VMM pool selection remains subject to existing compile-time and device-capability conditions.

**Review status / remaining**
- Source-level spot-check completed after edits. No local build, compiler check, unit test, CUDA run or model load has been performed.
- The patch still needs a full diff review, especially header include/type portability and HIP/MUSA conditional compilation paths, followed by build-only validation when appropriate.
- No allocator selection, allocation strategy, admission estimate, reserve, or sleep/wake policy was changed.
- Hardware validation remains explicitly deferred until the user approves a hardware window.


### First allocator-diagnostic source review (2026-12-12)

Reviewed the changed CUDA backend and shared CUDA context header after the initial instrumentation commits.

**Portability and type checks**
- `ggml-cuda.cu` already includes `<atomic>`; the new process-wide `std::atomic<uint64_t>` context ID counter has the required standard header.
- `common.cuh` already includes `<cstdint>`; the new `uint64_t` field needs no additional include.
- The backend context field declaration order matches constructor initialization order: device, diagnostic ID, cached path-stats flag, name, then stream context.
- VMM pool instrumentation remains entirely inside the existing `GGML_USE_VMM && !GGML_CUDA_NO_POOL_VMM` block. HIP's existing per-mapping unmap path is retained; the new logs do not alter it.
- cuBLAS workspace allocation logging is placed inside the same existing compile-time block as workspace allocation. HIP uses its existing workspace-size branch; NVIDIA uses runtime compute capability; MUSA's existing code does not create these cuBLAS workspaces.
- Context teardown summary iterates the existing workspace pointer arrays and sums the corresponding configured per-device sizes. It reports actual non-null workspace pointers, not maximum stream capacity.
- No new CUDA API calls, synchronization, allocation, locks, or allocator policy changes were introduced by the instrumentation.

**Event ordering and failure semantics**
- VMM growth event follows successful physical allocation, mapping, handle release, access setup and `pool_size` increment.
- Peak usage is updated after `pool_used` increment and is monotonic for the pool lifetime. No per-allocation log line is emitted.
- VMM destroy-begin is emitted before unmapping. Destroy-complete follows the existing `CU_CHECK` unmap and virtual-address-free operations. Those checks abort on failure, so the success event is not emitted after a failed cleanup operation.
- Workspace allocation event follows both successful `cudaMalloc()` and successful `cublasSetWorkspace()`.
- Context teardown summary is emitted before existing handle/workspace destruction, after the existing CUDA graph capture lock wait.

**Gate nuance**
- New VMM pool and workspace events use the backend context's startup-cached `GGML_CUDA_PATH_STATS` flag, passed into each VMM pool.
- The pre-existing pool-selection record in `new_pool_for_device()` still evaluates the environment flag when a pool is created. This preserves its prior behaviour. In normal worker operation the environment is established before CUDA work begins, so both gates agree. Do not toggle this environment variable after backend contexts or pools have been created.

**Review outcome**
- No source-level portability or event-ordering defect identified in the inspected changes.
- This is not compiler validation. CUDA, HIP and MUSA builds have not been compiled; no unit tests or hardware runs have been executed.
- Remaining validation is a build-only matrix appropriate to available toolchains, followed by focused source/test review of any compiler-specific failures. Hardware/model validation remains deferred until explicit approval.


### Focused build-only validation plan for allocator diagnostics (2026-12-12)

No build or runtime command has been executed. This section defines the narrow validation sequence while preserving the existing `~/llama.cpp/build-cuda` configuration.

**1. Read-only build-cache preflight**
- Inspect the existing build cache before changing anything:
  - `CMAKE_CUDA_COMPILER`, `CMAKE_CUDA_COMPILER_VERSION`, `CMAKE_CXX_COMPILER`
  - `CMAKE_CUDA_ARCHITECTURES` (expected target includes `61` for the GTX 1050 build)
  - `GGML_CUDA`, `GGML_CUDA_NO_POOL_VMM`, `GGML_CUDA_NO_VMM`
  - `LLAMA_BUILD_TESTS`
- Confirm source checkout is on `bettervramd-vmm` and contains the allocator diagnostic commits.
- Do not reconfigure the existing build directory or overwrite its cache as part of preflight.

**2. Primary compile target**
- Build only `ggml-cuda` first. This compiles the changed CUDA backend and catches C++/CUDA type, include, conditional-compilation and logging-format errors without launching a model or running inference.
- Use the existing configured build directory and its existing CUDA toolkit/compiler. Do not change architecture or compiler flags merely to make the first result pass; record the actual cache values.

**3. Focused test-target compilation**
- If `LLAMA_BUILD_TESTS=ON` and the target exists, compile `test-cuda-vmm-fault` but do not execute it. Its isolated source build verifies the existing VMM fault-test compilation path; it does not directly test the new log records.
- Compile `test-model-vmm-transaction` if it is available. It is a host-side orchestration test and does not require model loading or a functioning GPU.
- Do not run `test-cuda-vmm`, `test-cuda-vmm-fault`, backend tests, or any inference executable in this phase.

**4. Diagnostic-disabled/enabled compile check**
- The instrumentation is runtime-gated, not conditionally compiled by `GGML_CUDA_PATH_STATS`; one successful compile covers both runtime settings.
- Verify by source inspection that the gate is cached at backend-context creation and no CUDA allocator selection changes when it is disabled.
- Runtime verification of silent/active logs belongs to a later explicitly approved hardware window.

**5. Cross-backend portability**
- CUDA SM 6.1 build is the immediate required compile target for the user's current GTX 1050 configuration.
- HIP and MUSA builds are separate optional compile checks only if their respective toolchains are installed. They must not be simulated by toggling preprocessor flags on the CUDA build.
- The VMM pool instrumentation is within the existing VMM compile guard; workspace records are within the existing cuBLAS workspace guard. A real backend build is still needed to validate those conditional paths.

**6. Acceptance record**
Record exact compiler/toolkit versions, architecture, build options, target names, exit status and any warnings. A successful `ggml-cuda` compile is source/build validation only; it does not establish runtime VMM capability, selected allocator, pool growth, workspace count, or correctness of memory telemetry.

**Explicit exclusions**
- No model load, inference, multimodal request, sleep/wake, GPU memory query, or CUDA test execution.
- No edits to build cache, CUDA architecture, VMM flags, allocator behaviour, fit estimate, reserve, or admission policy without a separately justified change.
- Hardware acceptance remains pending until the user explicitly approves it.


**Concrete read-only preflight and targeted build commands (for the later build window)**

From `~/llama.cpp`:

```bash
git status --short --branch
git log -5 --oneline
grep -E '^(CMAKE_CUDA_COMPILER:|CMAKE_CUDA_COMPILER_VERSION:|CMAKE_CUDA_ARCHITECTURES:|GGML_CUDA:|GGML_CUDA_NO_POOL_VMM:|GGML_CUDA_NO_VMM:|LLAMA_BUILD_TESTS:)' build-cuda/CMakeCache.txt
```

If the cache confirms the expected CUDA configuration and the diagnostic commits are present, the compile-only sequence is:

```bash
cmake --build build-cuda --target ggml-cuda -j2
cmake --build build-cuda --target test-cuda-vmm-fault test-model-vmm-transaction -j2
```

The second command is conditional on both test targets existing in the configured build. If either target is absent, do not reconfigure automatically; record the missing target and decide whether a separate test-enabled build directory is warranted. These commands compile only. Do not run the resulting executables in this validation phase.


### First build-only compile result and correction (2026-12-12)

User pulled llama.cpp fork through `b57a5290f` and ran the planned build-only sequence using CUDA 12.6, GNU 13.4.0, architecture 61, tests enabled.

**Observed configuration**
- `GGML_CUDA=ON`
- `GGML_CUDA_NO_POOL_VMM=ON`
- `GGML_CUDA_NO_VMM=OFF`
- `LLAMA_BUILD_TESTS=ON`
- CMake reconfigured the existing `build-cuda` directory and selected CUDA architecture 61.
- NCCL was not found; this is an optional multi-GPU performance warning, not the reported compile failure.

**Compile failure**
- CUDA compilation stopped in `ggml/src/ggml-cuda/common.cuh` at the inline `cublas_handle()` workspace diagnostic.
- The diagnostic called `ggml_cuda_get_physical_device(device)`, but that helper is a `static` function defined in `ggml-cuda.cu` and is not declared/visible to translation units compiling the shared inline header.
- Multiple CUDA translation units failed on the same undefined identifier. This is a genuine source compile defect in the instrumentation, not a toolchain or GPU-runtime failure.
- The second requested build command was also attempted by the shell after the first command failed; it encountered the same compilation failure. No test executable was run.

**Source correction committed**
- Added a `physical_device` field to `ggml_backend_cuda_context`.
- Initialized it in the out-of-line constructor in `ggml-cuda.cu`, where the static helper is visible.
- Changed the inline workspace diagnostic to read the cached field rather than call the unavailable helper.
- Constructor initialization order follows field declaration order: logical device, physical device, diagnostic ID, cached path-stats flag, name, stream context.
- This adds no CUDA query at workspace allocation time and preserves the intended logical/physical device identity in the event.
- Commits: `f221dec` (header) and `fa48a80` (constructor).

**Configuration implication**
- `GGML_CUDA_NO_POOL_VMM=ON` means this build does not compile/select the temporary VMM pool instrumentation. Model-weight VMM remains enabled because `GGML_CUDA_NO_VMM=OFF`.
- Preserve this existing configuration for the immediate compile retry. A separate temporary-pool VMM build would be a later, deliberate configuration change, not part of this fix.

**Next action**
- Pull the two correction commits, then rerun only `cmake --build build-cuda --target ggml-cuda -j2` first. Do not start the test-target build until the backend target compiles successfully.
- No model load, inference, CUDA test execution or GPU diagnostics were performed.


### CUDA backend and focused VMM test-target build checkpoint (2026-12-12)

After pulling the correction commits `f221dec` and `fa48a80`, the user reran the CUDA backend build:

```text
cmake --build build-cuda --target ggml-cuda -j2
...
-- Using CMAKE_CUDA_ARCHITECTURES=61 CMAKE_CUDA_ARCHITECTURES_NATIVE=61-real
-- CUDA host compiler is GNU 13.4.0
-- Including CUDA backend
-- ggml version: 1.1.1
-- ggml commit: fa48a8086
-- Could NOT find NCCL (missing: NCCL_LIBRARY NCCL_INCLUDE_DIR)
...
Build files have been written to: /home/hramos/llama.cpp/build-cuda

Build complete.
```

**Result:** `ggml-cuda` compiled successfully after CMake reconfiguration. NCCL absence remains an optional multi-GPU performance warning and did not prevent the build.

The user then ran the focused test-target build:

```text
cmake --build build-cuda --target test-cuda-vmm-fault test-model-vmm-transaction -j2
[14/14] Linking CXX executable bin/test-cuda-vmm-fault
```

**Result:** the combined build command returned successfully. The visible final Ninja action linked `bin/test-cuda-vmm-fault`; the command also requested `test-model-vmm-transaction`. No test executable was run. Record this as successful build-target validation, not test execution or runtime validation.

**Configuration boundary retained from the preceding checkpoint**
- `GGML_CUDA_NO_POOL_VMM=ON`
- `GGML_CUDA_NO_VMM=OFF`
- CUDA architecture 61
- CUDA 12.6 toolchain / GNU 13.4.0
- `LLAMA_BUILD_TESTS=ON`

The current build therefore exercises the CUDA backend with model-weight VMM enabled, but compiles out the temporary VMM pool implementation. It does not validate the new temporary-VMM-pool growth/peak/destroy diagnostics. Do not interpret these successful builds as evidence that the temporary VMM pool instrumentation has compiled or run.

**Validation status**
- [x] CUDA backend target `ggml-cuda` builds after the header/constructor correction.
- [x] Focused targets `test-cuda-vmm-fault` and `test-model-vmm-transaction` build successfully.
- [ ] Execute focused tests (requires a separately approved test-execution step; CUDA fault test may require a suitable runtime/device).
- [ ] Deliberately configure a separate build with temporary pool VMM enabled, then compile and review its allocator diagnostics.
- [ ] Approved hardware run with correlated CUDA/NVML telemetry, allocator events, and the unchanged 512 MiB reserve.

No tests were executed, no model was loaded, no inference was run, no GPU diagnostics were collected, and no admission/reserve policy was changed in this checkpoint.


### Temporary CUDA VMM pool instrumentation: source review (2026-12-12)

Reviewed the allocator implementation on `napolonia/llama.cpp`, branch `bettervramd-vmm`, at the current source containing the successful `fa48a8086` CUDA backend build.

**Implementation locations**
- `ggml/src/ggml-cuda/ggml-cuda.cu`: `ggml_cuda_pool_vmm`, pool lifecycle diagnostics, and `ggml_backend_cuda_context::new_pool_for_device()`.
- `ggml/src/ggml-cuda/CMakeLists.txt`: compile-definition wiring for `GGML_CUDA_NO_POOL_VMM` and `GGML_CUDA_NO_VMM`.

**Observed allocator-selection behavior**
1. `new_pool_for_device()` checks `ggml_cuda_pool_debug_enabled()` first. If enabled, it selects the debug allocator and does not select temporary VMM for that pool.
2. Otherwise, temporary VMM selection is compiled only under `#if defined(GGML_USE_VMM) && !defined(GGML_CUDA_NO_POOL_VMM)`.
3. Within that guard, a device with `ggml_cuda_info().devices[device].vmm` selects `temporary-vmm`; otherwise the legacy pool is selected.
4. With the current build's `GGML_CUDA_NO_POOL_VMM=ON`, the temporary pool implementation and its selection branch are compiled out. `GGML_CUDA_NO_VMM=OFF` leaves model-weight VMM enabled; it does not re-enable the temporary pool.
5. When `GGML_CUDA_PATH_STATS=1`, the pool-selection record reports selected allocator, device and physical device, compute capability, `build_vmm`, `no_pool_vmm`, `no_model_vmm`, debug-pool state and pool-stats state.

**Observed lifecycle and accounting behavior**
- Temporary VMM pool growth rounds the required additional mapping to the device VMM granularity, creates/maps physical backing, configures access, increments `pool_size`, then emits a `vmm-pool event=growth` record.
- The growth record includes growth bytes, mapped pool size, current pool usage, granularity and maximum virtual reservation.
- Each successful pool allocation increments `pool_used`; when path statistics are enabled, `peak_pool_used` is updated after that increment.
- Free decrements `pool_used` and asserts LIFO deallocation by checking that the freed pointer is the current pool tail.
- If the pool has a nonzero mapped address at destruction, `destroy_begin` is logged before unmapping and address release; `destroy_complete` is logged after those operations return successfully.
- Peak usage is diagnostic state only and does not participate in allocation sizing or admission.

**Review caveats**
- `peak_pool_used` is updated only when `GGML_CUDA_PATH_STATS` is enabled. This is consistent with the diagnostic-only design.
- The destroy events are absent when no VMM pool address was reserved/mapped; absence of a destroy event alone is not proof of a leak.
- A `growth` event is emitted only after the mapping and access setup succeeds. A failure earlier in that sequence will not produce a successful-growth event.
- Pool debug mode takes precedence over temporary VMM pool selection and must be recorded when interpreting a run.
- These source findings do not establish which pool the user's current runtime actually selects.

**Current build interpretation**
The just-validated build has `GGML_CUDA_NO_POOL_VMM=ON`. Therefore the successful `ggml-cuda` and test-target builds did not compile the temporary VMM pool implementation reviewed above. They validate the backend and focused test targets under the current no-temporary-pool configuration only.

**Next step: read-only local state confirmation**
Before creating or configuring any separate build, capture the actual local fork state and existing build switches. From `~/llama.cpp`, run:

```bash
git status --short --branch
git log -5 --oneline
grep -E '^(CMAKE_CUDA_COMPILER:|CMAKE_CUDA_COMPILER_VERSION:|CMAKE_CUDA_ARCHITECTURES:|GGML_CUDA:|GGML_CUDA_NO_POOL_VMM:|GGML_CUDA_NO_VMM:|LLAMA_BUILD_TESTS:)' build-cuda/CMakeCache.txt
```

This is read-only. Do not change the existing `build-cuda` configuration, do not start a worker, and do not run inference or GPU diagnostics as part of this step. Use the output to decide whether a separate build directory with temporary pool VMM enabled is justified for compile-only validation. The 512 MiB reserve and admission policy remain unchanged.

No local runtime selection, allocator activity, GPU telemetry, model load, inference, or test execution was performed during this source review.


### Local llama.cpp preflight confirmation (2026-12-12)

User supplied read-only local output from `~/llama.cpp`.

**Git state**
- Branch: `bettervramd-vmm`
- Tracking: `fork/bettervramd-vmm`; status output showed no modified/untracked files.
- HEAD: `fa48a8086` (`ggml-cuda: initialize physical device for diagnostics`)
- Previous commits: `f221deca6`, `b57a5290f`, `cd191cab6`, `e9b0740b1`.
- This matches the source checkpoint used for the preceding review; the working tree is clean.

**Existing `build-cuda` cache**
- `CMAKE_CUDA_COMPILER=/usr/local/cuda-12.6/bin/nvcc`
- `CMAKE_CUDA_ARCHITECTURES=61`
- `GGML_CUDA=ON`
- `GGML_CUDA_NO_POOL_VMM=ON`
- `GGML_CUDA_NO_VMM=OFF`
- `LLAMA_BUILD_TESTS=ON`
- The requested `CMAKE_CUDA_COMPILER_VERSION` cache key was not present in the grep output; compiler version remains the previously observed configure output (CUDA 12.6), not a newly confirmed cache entry.

**Decision**
The source and cache agree with the documented checkpoint. The existing `build-cuda` directory must remain unchanged because it is the already validated model-weight-VMM / no-temporary-pool build. If compile validation of the temporary VMM pool is pursued, it should use a separate build directory with `GGML_CUDA_NO_POOL_VMM=OFF`, retaining `GGML_CUDA=ON`, `GGML_CUDA_NO_VMM=OFF`, architecture 61, and the same CUDA compiler. Before configuring that directory, inspect the existing cache's remaining CUDA/llama build options so the separate build does not accidentally omit relevant configuration. No new build directory has been configured yet.


### Full existing build-option preflight and isolated pool-build plan (2026-12-12)

User supplied the remaining read-only build-cuda/CMakeCache.txt options.

**Compiler/build configuration confirmed**
- CMAKE_BUILD_TYPE=Release
- CMAKE_CXX_COMPILER=/usr/bin/g++-13
- CMAKE_CUDA_HOST_COMPILER=/usr/bin/g++-13
- CMAKE_CUDA_FLAGS is empty.
- CUDA compiler remains /usr/local/cuda-12.6/bin/nvcc; architecture is 61.
- GGML_NATIVE=ON, GGML_OPENMP=ON, GGML_VULKAN=OFF.
- CUDA options: GGML_CUDA_FA=ON, GGML_CUDA_GRAPHS=ON, GGML_CUDA_NCCL=ON, GGML_CUDA_FORCE_CUBLAS=OFF, GGML_CUDA_FORCE_MMQ=OFF, GGML_CUDA_NO_PEER_COPY=OFF, GGML_CUDA_COMPRESSION_MODE=size.
- GGML_CUDA_NO_POOL_VMM=ON and GGML_CUDA_NO_VMM=OFF remain the important distinction for the existing build.
- llama.cpp build options include LLAMA_BUILD_APP=ON, LLAMA_BUILD_COMMON=ON, LLAMA_BUILD_EXAMPLES=ON, LLAMA_BUILD_IS_DEV=ON, LLAMA_BUILD_SERVER=ON, LLAMA_BUILD_TESTS=ON, LLAMA_BUILD_TOOLS=ON; UI is disabled. LLAMA_OPENSSL=ON, sanitizers are disabled, and LLAMA_USE_SYSTEM_GGML=OFF.
- CUDA host compiler and C++ compiler both use GCC 13.4.0 as reported by the prior successful configure output. CMAKE_CUDA_FLAGS is empty.

**Isolated compile-only validation plan**
Do not reconfigure or reuse build-cuda. The next validation, if approved by the user, will use a new build-cuda-pool-vmm directory. It will mirror the existing Release/CUDA 12.6/GCC 13/SM 6.1 and relevant GGML/llama.cpp switches, changing only GGML_CUDA_NO_POOL_VMM=OFF so the temporary VMM pool implementation is compiled. Keep GGML_CUDA=ON and GGML_CUDA_NO_VMM=OFF; do not enable debug-pool mode or alter admission/reserve policy.

This is a compile-time check only. It does not establish that the GTX 1050 runtime supports/selects the temporary VMM allocator, and it does not exercise allocator lifecycle diagnostics. No configure/build command has been run for the isolated directory at this checkpoint. No tests, model loads, inference, or GPU runtime diagnostics were performed.


### Isolated temporary-pool VMM configuration verified (2026-12-12)

User supplied the read-only grep output from build-cuda-pool-vmm/CMakeCache.txt after configuring the separate build directory.

**Verified cache values**
- CMAKE_BUILD_TYPE=Release
- CMAKE_CXX_COMPILER=/usr/bin/g++-13
- CMAKE_CUDA_COMPILER=/usr/local/cuda-12.6/bin/nvcc
- CMAKE_CUDA_HOST_COMPILER=/usr/bin/g++-13
- CMAKE_CUDA_ARCHITECTURES=61
- GGML_CUDA=ON
- GGML_CUDA_NO_POOL_VMM=OFF (temporary VMM pool implementation is no longer compiled out by this option)
- GGML_CUDA_NO_VMM=OFF (model-weight VMM remains enabled)
- GGML_CUDA_FA=ON, GGML_CUDA_GRAPHS=ON, GGML_CUDA_NCCL=ON
- GGML_NATIVE=ON, GGML_OPENMP=ON, LLAMA_BUILD_TESTS=ON

**Assessment and next action**
The isolated build cache has the intended key settings and is separate from the previously validated build-cuda directory. Proceed with compile-only validation of the ggml-cuda target in build-cuda-pool-vmm. Do not run tests, model loads, inference, or GPU runtime diagnostics at this stage. A successful compile will establish compilation of the temporary-pool code path, not runtime allocator selection or successful VMM operation on the GTX 1050.


### Isolated temporary-pool VMM CUDA backend build succeeded (2026-12-12)

User ran the compile-only command in ~/llama.cpp:

```bash
cmake --build build-cuda-pool-vmm --target ggml-cuda -j2
```

The reported final output was `[100%] Built target ggml-cuda`.

**Result**
- [x] Separate build configured with GGML_CUDA_NO_POOL_VMM=OFF and GGML_CUDA_NO_VMM=OFF.
- [x] CUDA backend target ggml-cuda compiled successfully in that separate build, so the temporary VMM pool implementation guarded by GGML_CUDA_NO_POOL_VMM was included in this compile.
- [ ] Build focused VMM test targets in this same configuration (compile/link only; do not execute).
- [ ] Run focused tests only after explicit approval and suitable runtime preflight.
- [ ] Hardware/runtime audit of allocator selection, pool lifecycle, and correlated device-wide telemetry remains outstanding.

This confirms compilation only. It does not confirm that the GTX 1050 runtime advertises/selects VMM for temporary pools, that pool growth/allocation/free/destruction works at runtime, or that the 512 MiB reserve is respected under load. No tests were executed, no model was loaded, no inference was run, and no GPU runtime diagnostics were collected in this step.


### Isolated temporary-pool VMM focused test-target build completed (2026-12-12)

User ran the compile/link-only command in ~/llama.cpp:

```bash
cmake --build build-cuda-pool-vmm --target test-cuda-vmm-fault test-model-vmm-transaction -j2
```

The command returned to the shell and the reported final output was `[100%] Built target test-model-vmm-transaction`.

**Result**
- [x] The combined CMake build command completed successfully for the requested focused targets; the final reported target was test-model-vmm-transaction.
- [x] No test executable was run as part of this command.
- [ ] Verify the two expected test executables exist in the isolated build output directory before considering any execution step.
- [ ] Execute tests only after a separate runtime/device preflight and explicit approval.
- [ ] Hardware/runtime audit of allocator selection, pool lifecycle, and correlated device-wide telemetry remains outstanding.

Together with the preceding ggml-cuda target build, this provides compile/link evidence for the temporary-pool VMM configuration. It does not establish runtime allocator selection, successful runtime VMM operations, or compliance with the 512 MiB reserve under load. No model was loaded, no inference was run, and no test was executed in this step.


### Focused VMM test executables verified in isolated build (2026-12-12)

User ran a read-only file check and confirmed both expected executable files exist:
- build-cuda-pool-vmm/bin/test-cuda-vmm-fault (127 KiB)
- build-cuda-pool-vmm/bin/test-model-vmm-transaction (22 KiB)

This confirms the expected binaries are present after the successful combined target build. It does not confirm test behavior because neither executable has been run. Before execution, inspect the test source and runtime requirements separately: the CUDA fault test may require CUDA device/runtime activity, while the model VMM transaction test's actual device requirements must be established from its implementation. No test execution, model load, inference, or GPU diagnostics occurred in this checkpoint.


### Focused VMM test source review and execution classification (2026-12-12)

Reviewed the test implementations on napolonia/llama.cpp branch bettervramd-vmm at the current audited source checkpoint.

**test-model-vmm-transaction** (tests/test-model-vmm-transaction.cpp)
- Uses an in-memory fake_buffer structure and callback functions to simulate mapped/sleeping/prepared/failed states.
- Exercises multi-buffer prepare/commit rollback, wake failure and re-sleep behavior, backup preflight, re-backup failure reconciliation, rollback failure, backup-size overflow, and retryability classification.
- The reviewed test main does not initialize CUDA, select a device, allocate device memory, or call CUDA APIs. It is suitable to execute as a host-side logic test without intentionally touching the GPU.

**test-cuda-vmm-fault** (tests/test-cuda-vmm-fault.cpp)
- Includes CUDA runtime headers and calls ggml_cuda_vmm_is_supported(0), cudaSetDevice(0), cudaMemcpy, cudaDeviceSynchronize, and actual VMM buffer create/sleep/wake/destroy paths.
- Exercises injected failures around CUDA driver/runtime operations and resource cleanup. It requires a working CUDA device/runtime and intentionally performs GPU memory/context operations. It is not a host-only test and must remain unexecuted until a separate GPU/runtime preflight and explicit approval.

**Next safe validation step**
Run only the host-side transaction test executable first:

```bash
./build-cuda-pool-vmm/bin/test-model-vmm-transaction
```

Do not run test-cuda-vmm-fault yet. No test executable was run during this source review; no CUDA runtime or GPU activity was initiated. The hardware/runtime audit and unchanged 512 MiB reserve validation remain outstanding.


### Host-only model VMM transaction test passed (2026-12-12)

User executed:

```bash
./build-cuda-pool-vmm/bin/test-model-vmm-transaction
```

Output:

```text
PASS: multi-buffer VMM model transaction scenarios
```

**Result**
- [x] Host-side multi-buffer model VMM transaction scenarios passed in the temporary-pool-enabled build directory.
- [ ] CUDA VMM fault-injection test remains unexecuted; it requires actual CUDA device/runtime operations and a separate runtime preflight.
- [ ] Hardware audit of temporary pool allocator selection, growth/peak/destroy events, correlated device-wide telemetry, and 512 MiB reserve remains outstanding.

This test validates the host-side transaction logic using fake buffers and callbacks. It does not validate CUDA driver/runtime behavior, temporary VMM pool selection or lifecycle, actual GPU memory use, or reserve compliance. No CUDA runtime was initialized by this test source path; no model was loaded and no inference was run.


### Read-only GPU runtime preflight (2026-12-12)

User ran:

```bash
nvidia-smi --query-gpu=name,memory.total,memory.used,memory.free,temperature.gpu --format=csv
```

Reported output:

```text
NVIDIA GeForce GTX 1050, 4096 MiB, 33 MiB, 3975 MiB, 71
```

**Interpretation**
- The NVIDIA management query currently sees the GTX 1050 and reports 4096 MiB total, 33 MiB used, and 3975 MiB free.
- Reported GPU temperature is 71 C. This is a snapshot from the query, not a temperature trend or evidence of thermal throttling. Avoid a prolonged stress/load test; the next CUDA fault test uses a small 64 KiB VMM buffer but exercises real CUDA context, mapping, copies, synchronization, injected failures, and cleanup.
- This NVML query does not prove that the CUDA runtime/driver API calls required by the fault test will succeed, nor does it establish temporary-pool allocator selection.

**Next controlled step**
If proceeding, run only the focused test-cuda-vmm-fault executable in the isolated build. It may return 77 with a SKIP message if device 0 does not support VMM. Stop and capture the full output on any failure; do not retry repeatedly or launch a model/server. No CUDA fault test, model load, or inference has been run at this checkpoint.


### CUDA VMM fault-injection runtime attempt (2026-12-12)

User ran the isolated executable:

```bash
./build-cuda-pool-vmm/bin/test-cuda-vmm-fault
```

The executable ended with:

```text
PASS: CUDA VMM injected failures preserve state and cleanup bookkeeping
```

However, the run emitted repeated CUDA error 999 (`unknown error`) across the VMM wake preflight (`cudaMemGetInfo`), VMM allocation/mapping/access (`cuMemCreate`, `cuMemMap`, `cuMemSetAccess`), synchronization and backup copies, sleep unmap, restore, primary-context release, and destruction cleanup. Some cleanup paths explicitly reported that the CUDA device could not be activated and that a primary-context reference was retained.

**Result classification: test assertions PASS under injected/failing CUDA operations; real CUDA VMM runtime behavior NOT VALIDATED.** The output does not demonstrate a successful VMM create/map/sleep/wake/restore/destroy lifecycle. The repeated error 999 indicates the CUDA runtime/driver path was unhealthy during this run, despite the preceding NVML query reporting the GPU visible with 3975 MiB free. NVML visibility/free memory is not proof that CUDA runtime operations are healthy.

**Stop condition:** Do not repeat this executable, run additional CUDA tests, start llama-server, load a model, or infer temporary-pool runtime selection from this result. Preserve the full terminal output as evidence. Investigate the WSL/NVIDIA CUDA runtime/driver health separately before any further GPU activity. No allocator-policy or reserve changes are justified by this result.


### Correction: interpretation of CUDA error 999 lines in fault-injection test

After the runtime attempt, the test source `tests/test-cuda-vmm-fault.cpp` on llama.cpp branch `bettervramd-vmm` was inspected. The preceding entry's inference that repeated error 999 indicated an unhealthy CUDA runtime was too strong and is superseded by this correction.

The test explicitly calls `ggml_cuda_vmm_test_fail_next(...)` before each expected-failure case. The emitted error 999 diagnostics align with those deliberately injected failures: VRAM preflight, each VMM creation stage, host backup allocation/synchronization/copy, sleep unmap, restore mapping/copy/synchronization, and cleanup/context-release paths. The test then asserts that state flags, retryability, original virtual address, contents, and orphan cleanup bookkeeping remain correct.

The executable reaches its final `PASS` only after successful-path operations as well: it creates a real CUDA VMM buffer, initializes it with `cudaMemcpy` and `cudaDeviceSynchronize`, successfully prepares/commits sleep, retries wake after injected failures, verifies restored contents, and performs subsequent cleanup scenarios. Therefore this run demonstrates that the CUDA VMM runtime path was operational for the test's successful cases, while the error 999 messages represent intentionally injected failure cases. The earlier recommendation to treat the run as a generally unhealthy CUDA runtime and stop all GPU validation is withdrawn.

**Correct result classification:** `test-cuda-vmm-fault` PASS. Real CUDA VMM create/map, copy, sleep, wake/retry, content-preservation, and cleanup paths exercised successfully alongside the injected failures. This does not validate the temporary VMM pool allocator selection or its growth/usage/destruction behavior; those remain separate pending runtime validation. No model-load or full llama-server inference validation is implied.


### Correction: isolated build source checkpoint includes path diagnostics (2026-12-12)

The local read-only check reported llama.cpp HEAD `fa48a8086`, clean working tree, and `build-cuda-pool-vmm` configured with `GGML_CUDA=ON`, `GGML_CUDA_NO_POOL_VMM=OFF`, and `GGML_CUDA_NO_VMM=OFF`. The built CUDA library SHA-256 was `3a988c7a8edce5cd83f72dc5c241c84d9e93e96320c3a8c8446cb3bce06d61af`.

A GitHub compare check established that `8b9a6b72fff7423fefe560546509c08be8a82f83` is an ancestor of `fa48a8086`, not a later commit. The previous assistant conclusion that the local `fa48a8086` checkout predates the path diagnostics was incorrect.

Source `ggml/src/ggml-cuda/ggml-cuda.cu` at `fa48a8086` was checked directly and contains all relevant `GGML_CUDA_PATH_STATS` diagnostic strings and code paths:
- Pool selection record with `selected=temporary-vmm|legacy|debug` and compile/runtime flags.
- Central matmul route record with tensor types and dimensions.
- Temporary VMM pool `growth`, `destroy_begin`, and `destroy_complete` records, plus peak usage tracking.

Thus the source revision used for the isolated build does contain the diagnostic implementation. The successful `ggml-cuda` build at this same HEAD, together with the configured `GGML_CUDA_NO_POOL_VMM=OFF`, supports that the instrumented temporary-pool code was compiled. The existing binary's embedded diagnostic strings have not yet been verified directly; perform a read-only `strings` check against the recorded library before any runtime workload. No rebuild is currently indicated by the Git/source evidence. No model or GPU workload was run during this check.


### Isolated temporary-VMM binary diagnostic strings confirmed (2026-12-12)

User ran `strings build-cuda-pool-vmm/bin/libggml-cuda.so | grep -E 'path-stats (pool|matmul|vmm-pool)'`. The binary contains all five expected format strings:
- `CUDA path-stats pool ... selected=...`
- `CUDA path-stats matmul ... route=...`
- `CUDA path-stats vmm-pool event=growth ...`
- `CUDA path-stats vmm-pool event=destroy_begin ...`
- `CUDA path-stats vmm-pool event=destroy_complete ...`

This confirms the isolated CUDA library includes the pool-selection, matmul-route, VMM growth, and VMM destruction diagnostic strings. Combined with the recorded clean source HEAD `fa48a8086`, successful `ggml-cuda` target build, and `GGML_CUDA_NO_POOL_VMM=OFF` / `GGML_CUDA_NO_VMM=OFF`, the isolated build is ready for a carefully controlled runtime validation. This is a binary-string check only: it does not prove the allocator is selected at runtime, that pool allocations occur, or that destruction completes. No GPU workload was run during this check.


## Session pause: controlled runtime validation deferred

- The instrumented CUDA library in `build-cuda-pool-vmm` was confirmed to contain all five `GGML_CUDA_PATH_STATS` diagnostic format strings. This confirms the diagnostic strings are embedded in the isolated library; it does not establish runtime allocator selection or pool activity.
- The next proposed step is a deliberately small, text-only CUDA runtime validation using the isolated build, a small Qwen2.5 0.5B model, one GPU-offloaded layer, a small context, and one short generation request, followed by clean worker shutdown.
- **Status: not started.** The user said they may continue after dinner. No approval to start a GPU workload has been given yet.
- Before any model workload, verify that the test server executable is linked to the isolated `build-cuda-pool-vmm` CUDA library. Building only the `ggml-cuda` target is not sufficient proof.
- Keep the 512 MiB runtime free-VRAM reserve unchanged. Do not force admission, reduce the reserve, run multimodal inference, use a large context, or run concurrent workers for this validation.
- Once the user explicitly approves the GPU validation window, first verify server linkage and current GPU availability, then run only the bounded text-only test. If approval is not explicit, do not start the workload.


### Isolated llama-server built and linkage verified (2026-12-12)

- The isolated target `cmake --build build-cuda-pool-vmm --target llama-server -j2` completed successfully: `[100%] Built target llama-server`.
- Executable: `/home/hramos/llama.cpp/build-cuda-pool-vmm/bin/llama-server`.
- `ldd` resolves `libggml-base.so.1`, `libggml-cuda.so.1`, and `libggml-cpu.so.1` from `/home/hramos/llama.cpp/build-cuda-pool-vmm/bin/`.
- ELF `RUNPATH` is `/home/hramos/llama.cpp/build-cuda-pool-vmm/bin:`.
- **Conclusion:** the isolated server executable is linked to the isolated instrumented CUDA library, not the original `build-cuda` library.
- This was a build/linkage check only. No model was loaded and no GPU runtime workload was started. Controlled text-only runtime validation remains pending explicit user approval.


### Bounded text-only runtime attempt: inference succeeded, path diagnostics absent (2026-12-12)

- Started the isolated `build-cuda-pool-vmm/bin/llama-server` with `GGML_CUDA_PATH_STATS=1`, `GGML_CUDA_POOL_DEBUG` unset, Qwen2.5 0.5B Q4_K_M, `-ngl 1`, `-c 512`, `-b 128`, `-ub 64`, `-n 8`, bound to `127.0.0.1:8081`.
- Server loaded the model and reported `model loaded`, then listened on `127.0.0.1:8081`.
- Synchronized CUDA device-wide sample after main model/context creation: 881.92 MiB used, 3213.95 MiB free, 4095.88 MiB total.
- One chat completion succeeded: 35 prompt tokens, 8 generated tokens, 681.03 ms total reported inference time (524.78 ms prompt evaluation + 156.25 ms generation). The output was a short greeting.
- The user cleanly interrupted the server with Ctrl+C. A subsequent grep of the captured log for `path-stats`, `CUDA.*error`, and `error.*CUDA` returned no matches.
- **Conclusion:** text-only model load and inference succeeded with the isolated server and low GPU offload. No CUDA error was visible in the supplied log. However, the expected path-stat records were absent, so this run does not establish runtime temporary-VMM allocator selection, pool growth/usage, matmul route, or pool destruction. Do not mark temporary-pool runtime validation complete.
- Source at llama.cpp `fa48a8086` confirms the pool-selection record is emitted with `GGML_LOG_INFO` when `GGML_CUDA_PATH_STATS` is enabled and a CUDA pool is constructed. The missing records require diagnosis before repeating the workload; do not assume verbosity alone is the cause. No second GPU run has been started.


### Follow-up: path-stat environment verified in test shell (2026-12-12)

- User confirmed the shell still reports `GGML_CUDA_PATH_STATS=1` and `GGML_CUDA_POOL_DEBUG=unset` after the test. The first value was exported in the same shell that launched the server through `tee`, so it was inherited by the server; the debug-pool override was not set.
- Captured server output still contains no `path-stats` records. The visible log has only a small subset of expected backend/startup diagnostics, despite successful CUDA memory sampling and inference.
- The source confirms pool selection is logged via `GGML_LOG_INFO` when `GGML_CUDA_PATH_STATS` is enabled and a CUDA pool is constructed. Missing output is therefore unresolved; do not conclude that the temporary VMM pool was or was not selected.
- Next diagnostic candidate: repeat only the same bounded text-only test with llama-server verbosity explicitly raised using `-lv 5`, keeping `GGML_CUDA_PATH_STATS=1`, `GGML_CUDA_POOL_DEBUG` unset, one GPU layer, context 512, small batch sizes, and one short request. Capture the full startup, inference, and shutdown output. This is a diagnostic rerun, not a change to reserve/admission policy. No rerun has started yet.


### Bounded text-only runtime validation: temporary VMM selected and exercised (2026-12-12)

- Second run used the same isolated `build-cuda-pool-vmm/bin/llama-server`, Qwen2.5 0.5B Q4_K_M, `-ngl 1`, context 512, batch 128, ubatch 64, one request limited to 8 generated tokens, and `GGML_CUDA_PATH_STATS=1`; `GGML_CUDA_POOL_DEBUG` was unset. Server verbosity was raised to `-lv 5`.
- Path-stat records now appeared. Pool record: `device=0 physical_device=0 stream=0 selected=temporary-vmm cc=610 build_vmm=1 no_pool_vmm=0 no_model_vmm=0 force_cublas=0 force_mmq=0 pool_debug=0 pool_stats=0`.
- A real temporary VMM pool growth record appeared: `growth_bytes=2097152`, `pool_size_bytes=2097152`, `pool_used_bytes=0` at the instant of growth, `granularity_bytes=2097152`, `max_virtual_bytes=34359738368`.
- Matmul route diagnostics observed: `mmvq` with `src0=q8_0[896,151936,1,1]`, `src1=f32[896,1,1,1]`, and `mmq` with `src0=q5_0[896,896,1,1]`, `src1=f32[896,35,1,1]`. Thus the CUDA inference exercised both logged routes on SM 6.1.
- Model log reports offloaded 1/25 layers; CUDA0 VMM model buffer 137.95 MiB, CUDA0 compute buffer 6.11 MiB, CUDA-host output buffer 2.32 MiB. Synchronized device-wide sample after model/context creation: 881.92 MiB used, 3213.95 MiB free, 4095.88 MiB total.
- User's prior request succeeded (35 prompt tokens, 8 generated tokens). The supplied filtered log showed no CUDA errors.
- **Confirmed:** runtime selected `temporary-vmm`, created/growed its mapped pool by 2 MiB, and exercised `mmvq` and `mmq` routes during successful text inference.
- **Not yet confirmed:** pool allocation high-water usage and successful pool destruction. The supplied path-stat list contains no `destroy_begin` or `destroy_complete` record. `pool_used_bytes=0` in the growth record is only the value at growth time, not evidence that the pool remained unused. `pool_stats=0`, so no separate per-pool stats were enabled. The pasted shutdown tail ends at task completion and does not itself demonstrate process exit or pool destructor completion.
- Next, verify whether the server process has exited and inspect the complete log specifically for `vmm-pool event=destroy_begin` and `event=destroy_complete`. Do not repeat the GPU run yet.


### Follow-up: server exit without temporary-pool destructor diagnostics (2026-12-12)

- User confirmed `pgrep -af 'llama-server'` returned no process after the run.
- Full `vmm-pool event=` grep still contains only the 2 MiB `growth` event; no `destroy_begin` or `destroy_complete` records.
- Source review at llama.cpp `bettervramd-vmm`: `ggml_cuda_pool_vmm::~ggml_cuda_pool_vmm()` emits both destroy records inside `if (pool_addr != 0)`, around the `cuMemUnmap(pool_addr, pool_size)` and `cuMemAddressFree(pool_addr, max_size)` calls. Since growth occurred, `pool_addr` should have been reserved and mapped; normal destructor execution with `path_stats=true` should therefore log both events.
- Pool ownership is a `std::unique_ptr<ggml_cuda_pool>` in `ggml_backend_cuda_context::pools[device][stream]` (declared in `ggml/src/ggml-cuda/common.cuh`). The backend context owns the pool. Its destructor body logs `cublas-workspace event=context_destroy` before C++ member destruction subsequently destroys the pool unique_ptr.
- The observed pool was created with diagnostic context ID 2. The previously noted cuBLAS `context_destroy context=1` is for a different backend context and does not establish teardown of context 2. The supplied output has no corresponding `context_destroy context=2` record.
- **Conclusion:** the server process exited, but the available log does not show normal C++ destruction of the backend context that owns this pool. This is not proof of a persistent GPU leak: process termination causes the OS/driver to reclaim process resources, and no post-exit device-wide memory sample was supplied. It does mean graceful backend-context/pool destructor cleanup is not yet demonstrated. Do not claim `destroy_complete` or clean pool teardown.
- Next useful investigation is the server shutdown/worker lifecycle and backend-context ownership for diagnostic context 2, using source/log review before another GPU run. No further GPU inference is requested at this point.


### Follow-up source trace: diagnostic context IDs and server shutdown (2026-12-12)

- Further source review confirms `ggml_backend_cuda_context` assigns `diagnostic_id` from a process-local atomic counter in its constructor. The pool constructor copies the owning backend context's ID. Therefore pool `context=2` identifies the second CUDA backend context created in that process; it is not a pool-specific sequence number.
- `ggml_backend_cuda_context` owns `pools[device][stream]` as `std::unique_ptr<ggml_cuda_pool>`. The pool array is a member of the backend context. The backend's `ggml_backend_cuda_free()` deletes the context, which invokes its destructor and then destroys its members. The pool destructor should consequently emit `destroy_begin` and `destroy_complete` if the mapped pool remains present and path stats are enabled.
- The log's `cublas-workspace event=context_destroy context=1` is therefore evidence that backend context 1 was destroyed. It says nothing about context 2. Context 1's destruction occurred earlier in the log (before the context=2 pool creation), so it may be a short-lived setup/measurement backend; exact role is not established by these records alone.
- `tools/server/server.cpp` defines `clean_up()` to stop the stream-session manager, call `models.unload_all()`, shut down MCP, then call `llama_backend_free()`. `server_models::unload_all()` requests stop for running model instances and waits on its condition variable until all running/download child instances have exited (or measurement activity has ended). This is the intended graceful parent-server shutdown sequence.
- `server_models::on_child_exit()` updates a model instance to `UNLOADED` after the monitored child exits. This confirms process-level child exit/status handling, but does not independently prove that the child's CUDA backend destructor ran before exit; the exit code and shutdown logs matter.
- **Working hypothesis only:** context 2 is the model-inference backend context and its absence of destructor records may mean the worker process exited without normal backend teardown, or the relevant log segment is incomplete/records were not captured. The available evidence does not distinguish these. Do not label it a CUDA leak.
- Next log-only check: inspect the complete v5 log for `cleaning up before exit`, `stopping model instance`, `UNLOADED`, `context_destroy`, `destroy_begin`, `destroy_complete`, and process exit/termination messages. Also check the model worker's recorded exit code if present. No GPU rerun is needed for this check.


### Existing v5 log review: no shutdown tail captured (2026-12-12)

- User searched the full captured v5 log for cleanup, child exit, unload, context destruction, VMM destruction, signal, and termination markers. Only one match was present: `CUDA path-stats cublas-workspace event=context_destroy context=1`.
- The final 100 lines end immediately after the successful 8-token completion, slot release, and `srv stop: all tasks already finished, no need to cancel`. No server cleanup, model unload, worker exit, signal, or backend destruction messages are present.
- `pgrep` had already confirmed no `llama-server` process remained. The user had stopped the server with Ctrl+C, but the log does not capture how shutdown propagated to the model worker or whether worker-side buffered logs were flushed.
- **Conclusion:** v5 log is truncated at the application/request lifecycle boundary for purposes of teardown analysis. It cannot establish graceful worker exit or abnormal termination. Context 2's destructor status remains unknown. No leak conclusion is justified.
- Avoid another inference run solely to reproduce this. If further teardown evidence is needed, use a future explicitly approved controlled run with separate parent-server and worker logs and graceful shutdown captured before process exit; inspect child exit code and post-exit device memory only if safe. No change to admission/reserve policy.


### Source trace: Ctrl+C shutdown path for the v5 runtime (2026-12-12)

Reviewed `tools/server/server.cpp`, `tools/server/server-models.cpp`, `tools/server/server-common.cpp`, and `tools/server/server-context.cpp` on `napolonia/llama.cpp` branch `bettervramd-vmm`.

- `server_role_detect()` selects `SERVER_ROLE_INSTANCE` when a model path/URL/HF/Docker repo is supplied and the process is not already marked as router-managed (`server.cpp`). The v5 command directly launched `llama-server` with an explicit local model path, so this is the standalone instance path, absent an inherited router-role environment.
- In this path, after model load, `server_install_signal_handlers()` installs SIGINT/SIGTERM handling. The first interrupt invokes the registered `shutdown_handler`; for an instance this sets the SSE stopping flag, shuts down MCP, and calls `ctx_server.terminate()` to terminate the task/result queues and unblock `start_loop()`.
- When `start_loop()` returns, `server_run_instance()` calls `clean_up()`. Its first action logs `cleaning up before exit...`; it then stops the stream-session manager, marks SSE stopping, stops IPC if present, stops HTTP in non-IPC mode, calls `ctx_server.terminate()`, joins IPC if present, shuts down MCP, and calls `llama_backend_free()`. It then joins HTTP and the managed-role monitor thread if applicable, prints the memory breakdown, and returns.
- `server_context::~server_context()` is defaulted and owns its implementation through `impl`; the stack `ctx_server` is destroyed as `server_run_instance()` returns. Thus the server source provides an expected normal cleanup/destruction route after first Ctrl+C. `terminate()` itself only terminates task/result queues; it is not the CUDA backend destructor.
- The separate router-managed path is different: router cleanup calls `server_models::unload_all()`, which sends `CMD_ROUTER_TO_CHILD_EXIT` to each running child, waits for children to exit, and the monitor force-kills a child only after its configured stop timeout. A child listens on stdin; receiving the exit command invokes its shutdown handler, while stdin EOF calls `exit(1)` immediately. This router path is not the expected path for the direct explicit-model v5 command unless it was launched as a managed child.

**Audit correction:** The earlier possibility that this v5 run was a router parent with a separate worker is not supported by the direct command shape. Treat context IDs 1 and 2 as contexts within the same standalone server process unless contrary launch-environment evidence appears. The v5 log's complete tail contains no `cleaning up before exit...` line, although the normal first-Ctrl+C path should emit it before backend teardown. Since the process was later absent, the log does not reveal why this expected cleanup record is missing. Possibilities include incomplete/captured log output or shutdown bypassing the normal handler; source alone cannot choose between them. The absence of context-2 pool destructor records remains unexplained, but is not proof of a persistent VRAM leak.

- No GPU rerun requested or performed. Next useful evidence, if ever approved, would be a shutdown-focused capture that preserves stderr through Ctrl+C and confirms whether the cleanup banner appears; do not repeat inference merely to gather this.


### Follow-up: exact instance cleanup and backend-owner destruction order (2026-12-12)

Further source review of `tools/server/server.cpp` and `tools/server/server-context.cpp` on `napolonia/llama.cpp:bettervramd-vmm` establishes the following:

- `server_role::is_managed_by_router()` is determined by the `LLAMA_SERVER_ROUTER_PORT` environment variable. With no router-management environment, an explicit model path selects `SERVER_ROLE_INSTANCE`. `VRAMD_CONTROL_FD`/`VRAMD_CANCEL_FD` are a separate betterVRAMd IPC mode; the instance path still installs the same SIGINT/SIGTERM handler unless the caller disables signal installation.
- The instance shutdown handler sets the SSE stopping flag, shuts down MCP, and calls `ctx_server.terminate()` to unblock `start_loop()`. The first SIGINT calls this handler. A second interrupt deliberately calls `exit(1)` immediately, bypassing normal cleanup; this is explicitly documented in `signal_handler()` as an emergency force-exit behavior.
- After `start_loop()` returns, `server_run_instance()` calls `clean_up()`. This logs `cleaning up before exit...`, stops sessions/HTTP or IPC, terminates the task queues, shuts down MCP, and calls `llama_backend_free()`.
- Important lifetime ordering: `ctx_server` is a stack object in `server_run_instance()`. Its destructor runs only as that function returns, after the explicit `clean_up()` call and subsequent joins/memory-breakdown code. `server_context::~server_context()` is defaulted; it deletes `server_context_impl`. `server_context_impl::~server_context_impl()` calls `destroy()` unless the model is already sleeping. `destroy()` clears slot/batch/cache state, releases MTMD, nulls model/context pointers, and calls `llama_init.reset()`. This is the owner-lifetime path expected to release model contexts and their backend objects, including the CUDA backend context whose pool owns the temporary VMM pool.
- Consequently, absence of `vmm-pool event=destroy_begin/destroy_complete` in the captured log cannot be explained merely by the fact that `clean_up()` calls `llama_backend_free()` before the `server_context` destructor: the latter is expected to run on normal function return and is the relevant object teardown stage. The expected `cleaning up before exit...` banner is earlier still.
- The first interrupt should therefore produce (at minimum) the cleanup banner in the same captured stderr stream. A second Ctrl+C, direct `exit()`/termination, incomplete log capture, or another abnormal exit route could bypass or obscure these records. The existing log cannot distinguish these possibilities. Do not infer that the first Ctrl+C actually reached this handler just because the process later disappeared.

**Current conclusion:** normal first-interrupt cleanup is well-defined in source and should proceed through `server_context_impl::destroy()` and `llama_init.reset()`. The v5 log does not show evidence that this path ran. The teardown gap is real in the captured evidence, but its cause and any VRAM-retention consequence remain unknown. No GPU rerun or policy change.


### New shutdown hypothesis: Ctrl+C on the `tee` pipeline may interrupt cleanup (2026-12-12)

The exact user-provided v5 launch command was:

`cd ~/llama.cpp; export GGML_CUDA_PATH_STATS=1; unset GGML_CUDA_POOL_DEBUG; build-cuda-pool-vmm/bin/llama-server -m "$HOME/models-tmp/qwen2.5-0.5b-instruct-q4_k_m.gguf" -ngl 1 -c 512 -b 128 -ub 64 -n 8 --host 127.0.0.1 --port 8081 -lv 5 2>&1 | tee /tmp/bettervramd-p4-pool-runtime-v5.log`

No `env`, `LLAMA_SERVER_*`, or `VRAMD_*` overrides were shown. User reports Ctrl+C (`^C`) was used.

- In an interactive terminal, Ctrl+C sends SIGINT to the foreground process group, which includes both pipeline processes (`llama-server` and `tee`).
- llama-server's source handler catches the first SIGINT and calls the instance shutdown handler, which unblocks the server loop. `tee` also receives SIGINT and may exit.
- Since `2>&1` sends server stdout/stderr into the pipe consumed by `tee`, if `tee` exits first, the server may subsequently write cleanup logs to a pipe with no reader. A write to that pipe can raise SIGPIPE (default action is process termination unless ignored/handled). The inspected `server_install_signal_handlers()` installs SIGINT/SIGTERM handlers but does not install a SIGPIPE handler. This could interrupt cleanup before the `cleaning up before exit...` banner or later destruction diagnostics, depending on timing and logger output.
- This is a **plausible, source-consistent hypothesis, not proven cause**. We have not established whether SIGPIPE is ignored elsewhere in the process/runtime, nor the exact ordering of `tee` and server signal handling. The absence of cleanup records still cannot prove a CUDA leak.

**Safer future capture if a shutdown-only check is approved:** redirect directly to a file rather than piping through `tee`, e.g. append `> /tmp/bettervramd-p4-shutdown-check.log 2>&1` to the launch command. Then Ctrl+C targets the server process without a `tee` process in the foreground pipeline, and logs remain captured. This should be a shutdown-focused check; no need to repeat inference beyond the minimum needed to initialize the CUDA pool, and do not run without the user's explicit approval. An alternative is to keep `tee` alive and send SIGINT only to the server PID, but direct redirection is simpler.


### Confirmed graceful shutdown with SIGINT sent directly to server PID (2026-12-12)

Repeated the bounded text-only runtime using the same isolated `build-cuda-pool-vmm/bin/llama-server` and Qwen2.5 0.5B Q4_K_M model, but redirected stdout/stderr directly to a log file (no `tee` pipeline):

`GGML_CUDA_PATH_STATS=1 env -u GGML_CUDA_POOL_DEBUG build-cuda-pool-vmm/bin/llama-server -m "$HOME/models-tmp/qwen2.5-0.5b-instruct-q4_k_m.gguf" -ngl 1 -c 512 -b 128 -ub 64 -n 8 --host 127.0.0.1 --port 8081 -lv 5 > /tmp/bettervramd-p4-pool-runtime-sigint.log 2>&1`

Pre-run GPU sample: GTX 1050, 4096 MiB total, 34 MiB used, 3974 MiB free, 0% utilization. No existing llama-server process. Server became healthy on port 8081. Runtime again selected `temporary-vmm`, emitted 2 MiB pool growth (2 MiB granularity), and completed one chat request successfully: 36 prompt tokens, 8 generated tokens, 391.23 ms total (182.12 prompt tokens/s; 36.16 generation tokens/s).

Actual server PID was 20733. Sent SIGINT specifically with `kill -INT 20733` from a separate shell process. No Ctrl+C was used on the server terminal and no `tee` process was involved. Server exited within the 15-second polling window.

**Shutdown evidence in the captured log:**
- `cleaning up before exit...` at `0.17.988.949`
- `context_destroy context=2` at `0.17.996.557`
- `vmm-pool event=destroy_begin context=2 ... pool_size_bytes=2097152 pool_used_bytes=0 peak_pool_used_bytes=213504` at `0.17.996.618`
- `vmm-pool event=destroy_complete context=2 ... pool_size_bytes=2097152 peak_pool_used_bytes=213504` at `0.17.997.735`

Post-exit GPU sample: GTX 1050, 4096 MiB total, 34 MiB used, 3974 MiB free, 0% utilization. No CUDA error or second-interrupt message in the relevant shutdown output.

**Conclusion:** Normal SIGINT shutdown does execute server cleanup, destroy backend context 2, and run the temporary VMM pool destructor through `destroy_begin` and `destroy_complete`. The pool's observed peak usage was 213,504 bytes (about 208.5 KiB); its 2 MiB reservation was destroyed. The earlier v5 log's missing cleanup/destructor records are consistent with the earlier pipeline shutdown/capture path, but this rerun does not prove that `tee`/SIGPIPE was the cause. It does establish a clean direct-SIGINT shutdown path and removes the need to infer a persistent pool leak from the earlier incomplete log.

No admission policy, reserve, or CUDA implementation was changed.


### Admission policy decision: supplementary fit-helper failure remains warning-only (2026-12-12)

User explicitly confirmed the intended policy: an unavailable llama.cpp no-allocation fit helper must **not block model use**. The goal is to help users understand resource requirements and use available hardware, not make the supplementary helper a mandatory gate.

- Keep primary estimator admission authoritative when the supplementary fit helper is unavailable.
- Preserve the primary estimate's existing safety margin and budget checks.
- Retain the helper's unavailable status and warning details in the estimate/result so the limitation is visible.
- Do not fail closed solely because the helper timed out, failed, or returned unavailable.
- Do not weaken the existing effective VRAM reserve or other primary admission checks.

This confirms the existing `test_model_configuration_keeps_primary_admission_when_fit_estimate_unavailable` expectation. No implementation change is required for this decision; future changes should preserve the warning-only fallback.


### Exact December 12 multimodal CUDA/NVML correlation recovered (2026-12-12)

The original local files were re-read directly:
- `/home/hramos/.local/share/vramd/logs/vramd.log`
- `/home/hramos/.local/share/vramd/logs/llama-server.log`
- `/tmp/p4-nvml-multimodal.csv`

This resolves the prior session-identity uncertainty for the December 12 multimodal run. The manager log at lines 44806-44820 records the Qwen3.5-4B + matching BF16 mmproj worker launch at 13:33:16, PID 7584 ready at 13:33:59, SLEEP requested at 13:34:15, confirmed at 13:34:17, then worker stop. The llama-server log has an exact matching session header at line 6620: `===== llama.cpp worker launch 2026-12-12 13:33:16 =====`. Its CUDA samples carry Unix microsecond timestamps and PCI identity `0000:01:00.0`; the NVML CSV uses `00000000:01:00.0`, the same physical GPU in the two formats.

**Important correction to the previous reconciliation:** the old `411.95 MiB free` record is still from an unidentified older session and must not be attributed to this worker. However, this exact December 12 worker has its own synchronized `427.95 MiB free / 3667.92 MiB used` CUDA samples. These are timestamp-correlated with the December 12 NVML CSV and do show a same-run discrepancy.

| CUDA phase (UTC) | CUDA free / used (MiB) | Nearby NVML sample (UTC) | NVML free / used (MiB) | Observation |
|---|---:|---|---:|---|
| `load-after-main-model-and-context-create` 13:33:50.600 | 1465.95 / 2629.92 | 13:33:50.824 | 1372 / 2636 | Used values agree within 6.08 MiB; total-reported capacity differs. |
| `load-after-mtmd-initialization` 13:33:59.020 | 595.95 / 3499.92 | 13:33:58.840 (before), then 13:33:59.842 and 13:34:00.844 | 1372 / 2636, then 1148 / 2860, then 1012 / 2996 | NVML samples are in the MTMD allocation ramp; no exact simultaneous sample. |
| `inference-after-first-mtmd-batch-encode` 13:34:05.694 | 459.95 / 3635.92 | 13:34:05.853, 13:34:06.859, then 13:34:07 onward | 1006 / 3002, 982 / 3026, then 980 / 3028 | CUDA reports 633.92-639.92 MiB more used than nearby NVML samples. |
| `inference-after-output-decode-batch` 13:34:11.498 (repeated through inference end) | 427.95 / 3667.92 | 13:34:11.869 | 980 / 3028 | 0.371 s apart; 552.05 MiB free-memory difference and 639.92 MiB used-memory difference. NVML remains at 3028 used / 980 free through 13:34:14.874. |
| `sleep-before-mtmd-release` 13:34:15.211 | 427.95 / 3667.92 | 13:34:14.874 | 980 / 3028 | 0.337 s apart; same 552.05 MiB free and 639.92 MiB used differences. |
| `sleep-after-main-model-vmm-unmap` 13:34:17.803 | 3361.95 / 733.92 | 13:34:17.879 | 3914 / 94 | 0.075 s apart; same 552.05 MiB free and 639.92 MiB used differences after the sleep release. |

The sleep transition also reveals a sampling/visibility delay in the external NVML series: samples at 13:34:14.874, 13:34:15.876 and 13:34:16.878 remain at 3028 MiB used / 980 MiB free, while the CUDA samples already show MTMD and context release at 13:34:15.234 and 13:34:15.253. NVML then records 94 MiB used / 3914 MiB free at 13:34:17.879, closely matching the post-VMM CUDA sample 76 ms earlier in time after accounting for the stable offset. It records 50 MiB used / 3958 MiB free at 13:34:18.881 after worker exit.

**Capacity and discrepancy interpretation:** NVML's reported used+free total is consistently 4008 MiB in this CSV, while CUDA reports 4095.88 MiB. The 87.88 MiB total-capacity difference must be kept separate from the allocation discrepancy. At the decode peak and post-VMM sample, CUDA reports 639.92 MiB more used, while its reported free memory is 552.05 MiB lower. The same offset at both points, with the expected large sleep-release delta visible in both telemetry streams after the NVML delay, suggests a stable accounting/scope difference during the worker lifetime rather than a transient decode-only allocation. The available CSV has no per-process NVML inventory, so this evidence does not identify which allocation or accounting layer explains the offset.

**Corrected conclusion:** the December 12 multimodal run is now a confirmed same-worker, same-physical-device, timestamp-correlated CUDA/NVML discrepancy. The old 411.95 MiB sample remains a separate unattributed historical record. The current run's synchronized CUDA samples genuinely fall below the 512 MiB reserve (427.95 MiB, a 84.05 MiB shortfall), while the NVML sampler reports a substantially larger free amount. Do not substitute NVML values for the synchronized CUDA phase samples or claim the reserve was respected. Preserve both raw telemetry series and investigate the 639.92 MiB used-memory accounting offset before P4 closure. No code, admission, reserve, or configuration changes were made; this was read-only correlation of existing files.


### CUDA/NVML source-path audit and reserve implications (2026-12-12)

Read-only source inspection on the local checkouts traced both telemetry paths.

**CUDA path in the llama.cpp fork:** `tools/server/server-context.cpp::server_log_device_memory_snapshot()` calls `ggml_backend_dev_get_props()` for each GPU backend and logs `props.memory_free` / `props.memory_total`. In `ggml/src/ggml-cuda/ggml-cuda.cu::ggml_backend_cuda_device_get_memory()`, the backend selects its CUDA device with `ggml_cuda_set_device(ctx->device)`, calls `cudaMemGetInfo(free,total)`, and divides both values by the physical-device share count used for emulated virtual devices. The December 12 worker log says `found 1 CUDA devices (Total VRAM: 4095 MiB)`, so the share count is one and no virtual-device division explains the discrepancy. The server snapshot is synchronized with its llama context before the query, but the memory query itself is device-wide and not allocation-level.

**NVML path in betterVRAMd:** `vramd/monitor/gpu.py::GPUMonitor.get_snapshot()` calls `pynvml.nvmlDeviceGetMemoryInfo(self.handle)` on the NVML handle selected by `nvmlDeviceGetHandleByIndex(device_index)`. It converts `memory.total`, `memory.used`, and `memory.free` from bytes to MiB and rounds to two decimal places. `vramd/core/budget.py` consumes the resulting `free_vram_mb` for resource budgeting. Thus the 512 MiB minimum-free admission floor currently uses NVML free memory, not the CUDA `cudaMemGetInfo` value written by the diagnostic server log. The historical CSV is nvidia-smi-style device telemetry with integer-MiB values and PCI bus ID; its exact capture command/process was not recovered, so do not equate that CSV collector with the in-process GPUMonitor implementation.

**Same-run deltas sharpen the diagnosis:**
- Before MTMD initialization, CUDA reports 2629.92 MiB used and NVML 2636 MiB, effectively aligned (6.08 MiB difference).
- After MTMD initialization, CUDA reports 3499.92 MiB used. The NVML series rises from 2636 MiB at 13:33:58.840 to 2860 MiB at 13:33:59.842, then 2996 MiB at 13:34:00.844 and 3028 MiB by 13:34:07.861. The telemetry offset appears during/after MTMD setup, not at initial main-model/context creation.
- At the decode plateau, CUDA reports 3667.92 MiB used; NVML reports 3028 MiB. Difference: 639.92 MiB.
- After sleep/VMM unmap, CUDA reports 733.92 MiB used; NVML reports 94 MiB. Difference remains exactly 639.92 MiB. Both series show the same 2934 MiB reduction from their respective pre-sleep plateaus (CUDA 3667.92 to 733.92; NVML 3028 to 94), which is strong evidence of a stable additive accounting offset during the worker lifetime, not a 640 MiB transient that remained allocated after the sleep transition.
- NVML samples at 13:34:15.876 and 13:34:16.878 are 1820 MiB used / 2188 MiB free, not 3028/980. This is the intermediate sleep-release step; the sample at 13:34:17.879 then falls to 94/3914. The earlier paragraph in this audit that said these two intermediate samples remained at 3028/980 was incorrect and is superseded by this correction.

**Interpretation and safety consequence:** the source paths query the same physical GPU but use different APIs and expose different accounting results during this WSL session. The source inspection does not prove whether the 639.92 MiB offset is due to CUDA/NVML driver accounting semantics, WSL's NVIDIA virtualization layer, or an allocation class that one interface does not report equivalently. It also does not identify a specific leaked allocation. The initial agreement, stable offset through inference and sleep, and matching 2934 MiB release delta are evidence for a persistent API/accounting-scope difference, but not proof of its root cause.

This discrepancy is directly relevant to admission: the current budget calculator consumes NVML free memory. For the multimodal peak, that path saw 980 MiB free, whereas CUDA's synchronized device-wide query saw 427.95 MiB free. Against the configured 512 MiB floor, NVML suggests 468 MiB of headroom above the floor, while CUDA is 84.05 MiB below it. Therefore P4 cannot claim that the existing reserve is reliably enforced against actual CUDA-visible free memory on this WSL/driver setup. Do not silently change the reserve or substitute CUDA diagnostics into admission based on this one run; the discrepancy needs a deliberate design decision and preferably a controlled paired measurement on another supported driver/environment.

No production code, admission logic, reserve, or configuration was changed. This is a source and historical-telemetry audit only.


### MTMD CUDA context, scheduler and release lifecycle audit (2026-12-12)

Read-only source trace followed the Qwen3.5 multimodal context from construction through sleep teardown. This identifies the main owners and allocation lifecycle, but does not yet explain the CUDA/NVML accounting offset.

**Construction and ownership (`tools/mtmd/mtmd.cpp`):**
- `mtmd_init_from_file()` constructs one `mtmd_context` around the mmproj file and the already-loaded text model.
- The context owns the loaded projector model(s), an `mtmd_backends` instance, vision/audio subcontexts, preprocessors and any model-specific auxiliary model instances.
- For the normal GPU path, `mtmd_select_device()` selects a GPU backend device. `mtmd_backends` initializes a CUDA backend via `ggml_backend_dev_init(device, nullptr)`, also initializes CPU, and creates a shared `ggml_backend_sched` using those backends.
- The scheduler is shared by the MTMD subcontexts. This is a separate backend context from the main llama inference context, even though both target CUDA0.
- Qwen3.5 vision follows the ordinary vision subcontext path. The extra llama contexts for Yue2, VoxCPM2 and Tiny-Voca are conditional on those projector types and are not the Qwen3.5 vision path.

**Persistent compute allocation (`tools/mtmd/mtmd-subcontext.cpp`):**
- Each subcontext builds a dummy warmup batch. Vision uses the model's configured warmup image size; the December 12 server log identifies the actual warmup image as 1472 x 1472.
- With warmup enabled, `mtmd_subcontext::warmup()` calls `reserve_compute_meta()`. That builds the graph and calls `ggml_backend_sched_reserve()`.
- Scheduler reserve synchronizes its backends and asks the graph allocator to reserve the graph's backend buffers. This is a real reservation/allocation, not merely a calculated estimate. The MTMD context logs the resulting scheduler compute-buffer sizes.
- Actual MTMD graph execution uses `ggml_backend_sched_graph_compute()`, which runs the graph and then synchronizes the scheduler's backends before returning.
- Therefore MTMD has persistent GPU projector weights plus a reserved GPU compute buffer, in addition to temporary graph execution and preprocessing allocations. The fit helper's aggregate MTMD row is not a full accounting of every runtime allocation class.

**Release ordering:**
- betterVRAMd's server sleep path first checks that slots/sessions are idle, clears slot-dependent state and then calls `release_multimodal_context()` before freeing the main text context.
- `release_multimodal_context()` calls `mtmd_free()`, which deletes the owning `mtmd_context`.
- C++ member destruction releases the MTMD subcontexts and their preprocessors, then the shared `mtmd_backends`, then the projector models. The `mtmd_backends` destructor explicitly destroys the scheduler before freeing the CUDA backend and CPU backend. Scheduler free releases its graph allocator and scheduler-owned graph/context bookkeeping.
- The CUDA backend free callback deletes its `ggml_backend_cuda_context`. That destructor waits for any in-progress CUDA graph capture lock users, destroys its event and streams, destroys cuBLAS/cuBLASLt handles, and calls `cudaFree()` on each allocated cuBLAS workspace. The MTMD scheduler's normal graph compute path already synchronizes all participating backends before returning; the server also only begins sleep after its slots are idle.
- The server's `sleep-after-mtmd-release` snapshot is taken after `mtmd_free()` returns. The next step frees the main llama context; only after that does the VMM model-weight backup/unmap sequence run.

**What the December 12 run establishes:**
- The exact worker session's CUDA samples move from 2629.92 MiB used after main model/context creation to 3499.92 MiB after MTMD initialization, an 870 MiB increase visible to CUDA.
- During sleep, CUDA usage falls from 3667.92 MiB before MTMD release to 2661.92 MiB after MTMD release: a 1006 MiB drop. The next main-context release drops another 202 MiB, and the later VMM unmap drops another 1726 MiB.
- MTMD release therefore demonstrably releases a substantial amount of CUDA-visible memory in the correct lifecycle stage. The source also confirms that its warmup graph reserves real backend compute buffers.
- The exact worker log does not include an MTMD compute-buffer-size line at its normal verbosity, so the 1006 MiB release cannot be decomposed from this log into projector weights, reserved compute buffers, CUDA backend resources, and other MTMD-owned allocations.
- The 639.92 MiB CUDA/NVML used-memory offset is already present before sleep and remains after MTMD, main-context and VMM teardown. MTMD ownership explains a large, expected part of the worker's CUDA allocations and their release, but it does not by itself explain the persistent offset. It would be incorrect to label the offset as an MTMD leak or as the size of the MTMD compute buffer.

**Audit status:** MTMD lifecycle ownership and release ordering are source-traced. The specific 639.92 MiB CUDA/NVML offset remains unexplained. No source changes, configuration changes, builds, or GPU workloads were performed for this trace.


### Inventory and cross-correlation of all `/tmp/p4-*.csv` captures (2026-12-12)

A fresh read-only inventory of `/tmp` found three telemetry captures, all for PCI bus `00000000:01:00.0`:

| File | Samples | Capture window (UTC) | Used range |
|---|---:|---|---:|
| `p4-nvml.csv` | 874 | 13:11:01.550–13:25:36.140 | 0–2620 MiB |
| `p4-nvml-text-inference.csv` | 118 | 13:26:47.463–13:28:44.713 | 0–2860 MiB |
| `p4-nvml-multimodal.csv` | 325 | 13:32:45.632–13:38:10.836 | 0–3028 MiB |

All three CSVs use the same nvidia-smi-style columns: timestamp, PCI bus ID, integer-MiB memory used/free, GPU temperature and utilization. The files are now all identified; previously only the multimodal capture had been fully correlated with the December 12 worker log.

**`p4-nvml-text-inference.csv` is not a text-only-model capture.** Its corresponding llama-server launch is 13:27:13 and loads Qwen3.5-4B plus the matching BF16 mmproj. It is a text-prompt inference run using the multimodal model. At CUDA's `load-after-mtmd-initialization` sample (13:27:56.586), CUDA reports 3499.92 MiB used / 595.95 MiB free. The nearest NVML sample is 13:27:56.632, only 45.5 ms later, and reports 2860 MiB used / 1148 MiB free. This independently reproduces the 639.92 MiB used-memory difference at the post-MTMD plateau. The CUDA log then remains at 3499.92 MiB through text inference. NVML reports 1820 MiB used / 2188 MiB free at 13:28:05.646 during the sleep transition, and 49 MiB used / 3959 MiB free at 13:28:07.649, after the CUDA log's VMM-unmap completion at 13:28:07.214. Because those latter NVML samples straddle multiple teardown steps, they do not isolate the MTMD or main-context release deltas as cleanly as the 13:33 capture.

**`p4-nvml.csv` contains at least two Qwen3.5 worker launches:** 13:14:21 and 13:21:23. The 13:14:21 worker's CUDA samples are 829.92 MiB used both after main model/context creation and after MTMD initialization; the CSV shows NVML around 50–190 MiB during that launch. This run therefore does not show the same MTMD CUDA allocation pattern and should not be pooled with the later successful GPU-resident MTMD runs without recovering its launch configuration and worker outcome. The 13:21:23 worker reports CUDA 2629.92 MiB used after main model/context creation and 3499.92 MiB after MTMD initialization, but it enters sleep almost immediately after MTMD initialization. NVML has a 2620 MiB sample at 13:21:57.780 before the MTMD completion sample, then samples 1804 MiB at 13:22:06.796 and 33 MiB at 13:22:09.800 during/after teardown. The one-second sampling cadence misses the exact pre-release NVML plateau, so this run is insufficient to calculate a reliable paired peak offset.

**Updated confidence:** the 639.92 MiB offset is independently reproduced in two separate, timestamp-correlated Qwen3.5 multimodal worker sessions: the 13:27:13 text-prompt run and the 13:33:16 multimodal run. The earlier 13:21:23 launch is inconclusive due to its short lifetime and sparse sampling around MTMD initialization/teardown; the 13:14:21 launch has a materially different CUDA allocation profile and needs configuration/worker-outcome context before interpretation. Do not treat all three CSVs as one continuous run or assume every launch had the same GPU placement. No files were modified, no GPU workload was run, and no production code or configuration changed during this inventory/correlation.


### Follow-up: resolve the early 13:14 and 13:21 worker profiles (2026-12-12)

The earlier description of the 13:14 launch as a materially different CUDA allocation profile is now grounded with its lifecycle outcome. It is not a completed inference run:

- betterVRAMd log: worker PID 6929 launched at 13:14:21 and became ready at 13:15:04. The manager stopped the worker at 13:15:07. There is no inference request, no SLEEP command, and no generated response in this session.
- llama-server log: `load-after-main-model-and-context-create` and `load-after-mtmd-initialization` both report exactly 829.92 MiB CUDA-used / 3265.95 MiB free. MTMD initialization takes 8862.53 ms, but the CUDA-visible value does not change.
- NVML capture during the worker's lifetime reports 90 MiB used from 13:14:18.932 through 13:14:54.003, then 190 MiB from 13:14:56.006 through 13:15:07.026. After the worker stops, it returns to 50 MiB at 13:15:08.028.
- This session therefore represents worker startup/readiness without inference. It is not comparable to the post-MTMD inference plateaus in the two runs that reproduce the 639.92 MiB offset. It also demonstrates that CUDA/NVML differences are not a universal fixed offset across every lifecycle state: during this no-inference startup, CUDA reports substantially more use than NVML.

The 13:21:23 session is also a no-inference lifecycle run, but with a different allocation outcome:

- Worker PID 7092 becomes ready at 13:22:06. The manager immediately requests SLEEP-before-unload; the server's own log shows the sleep transition beginning directly after readiness, without an inference request.
- CUDA reports 2629.92 MiB used after main model/context creation, then 3499.92 MiB after MTMD initialization. During sleep it reports the expected MTMD release to 2629.92 MiB, main-context release to 2459.92 MiB, and VMM unmap to 733.92 MiB.
- NVML's one-second samples show 2620 MiB at 13:21:57.780, 1804 MiB at 13:22:06.796 and 33 MiB at 13:22:09.800. The first is before the post-MTMD CUDA sample; the next straddles the release transition; the last is after worker shutdown. Sampling does not isolate a paired NVML post-MTMD plateau, so this run cannot establish the 639.92 MiB offset.

**Revised interpretation of all three captures:**
- 13:14:21: worker ready, no inference, MTMD init produces no CUDA-visible increase; NVML stays low. Not evidence of an MTMD allocation leak or a counterexample to the active-inference offset.
- 13:21:23: worker ready then immediate sleep, no inference; MTMD does produce an 870 MiB CUDA-visible increase, but NVML sampling misses the matching plateau.
- 13:27:13 and 13:33:16: separate successful inference sessions; both show the same 639.92 MiB CUDA-minus-NVML used-memory difference at closely paired post-MTMD/inference samples.

This makes the discrepancy state-dependent rather than a universal constant. The remaining question is what allocation/driver accounting state differs between worker startup, MTMD initialization, and active inference. No new GPU workload or production change was made.


### Correction: exact timestamp alignment changes the 13:14 / 13:21 interpretation (2026-12-12)

The immediately preceding follow-up incorrectly described the 13:14 run as showing CUDA use substantially above NVML without accounting for sample alignment, and treated the 13:21 run's NVML samples as if they were sufficient to compare the MTMD peak. Exact pairing against the original CSV timestamps gives a more precise result:

| Worker phase | CUDA sample (UTC) | CUDA used | Nearest NVML sample (UTC) | NVML used | CUDA minus NVML |
|---|---|---:|---|---:|---:|
| 13:14 main model/context | 13:14:55.611 | 829.92 MiB | 13:14:56.006 (+395 ms) | 190 MiB | +639.92 MiB |
| 13:14 after MTMD init | 13:15:04.474 | 829.92 MiB | 13:15:04.020 (-454 ms) | 190 MiB | +639.92 MiB |
| 13:21 main model/context | 13:21:57.600 | 2629.92 MiB | 13:21:57.780 (+180 ms) | 2620 MiB | +9.92 MiB |
| 13:21 after MTMD init | 13:22:06.152 | 3499.92 MiB | 13:22:05.794 (-358 ms) | 2620 MiB | +879.92 MiB |

The 13:14 launch therefore also has the numerical 639.92 MiB offset at both CUDA sample phases, even though its CUDA reading does not increase during MTMD initialization. It is a no-inference worker that becomes ready and is then stopped. This is not a third reproduction of an MTMD-induced offset: the offset is already present before MTMD initialization in that run, and the CUDA value is unchanged by MTMD init. The run's selected GPU placement / allocation behavior is not established by the available logs.

The 13:21 post-MTMD comparison is not a valid paired peak measurement. NVML's last sample before the CUDA post-MTMD snapshot is 358 ms earlier and still reads 2620 MiB; the next sample is 644 ms after the CUDA snapshot, by which time the server has already begun releasing MTMD and NVML reads 1804 MiB. The apparent +879.92 MiB is a missed NVML sampling window, not a measured steady-state discrepancy. This session also had no inference and entered sleep immediately after worker readiness.

**The two cleanest matched inference sessions localize the offset to MTMD initialization:**
- 13:27 run: before MTMD, CUDA reports 2629.92 MiB used at 13:27:48.081 and NVML reports 2636 MiB at 13:27:48.619 (+538 ms), a -6.08 MiB difference. After MTMD, CUDA reports 3499.92 MiB at 13:27:56.586 and NVML reports 2860 MiB at 13:27:56.632 (+46 ms), a +639.92 MiB difference. CUDA's MTMD-init increase is 870 MiB; NVML's increase between the nearest pre/post plateaus is 224 MiB.
- 13:33 run: before MTMD, CUDA reports 2629.92 MiB at 13:33:50.600 and NVML reports 2636 MiB at 13:33:50.824 (+224 ms), a -6.08 MiB difference. After MTMD, CUDA reports 3499.92 MiB at 13:33:59.020 and NVML reports 2860 MiB at 13:33:59.842 (+822 ms), a +639.92 MiB difference. NVML subsequently rises to 2996 MiB during the following seconds and 3028 MiB during MTMD encode/inference, while CUDA reaches 3635.92 then 3667.92 MiB. The offset remains approximately 640 MiB.

**Revised conclusion:** the strongest evidence is not simply that CUDA and NVML disagree during inference. In two separate runs, they agree closely before MTMD initialization, then diverge by approximately 640 MiB immediately after MTMD initialization. CUDA reports an 870 MiB MTMD-init increase while NVML initially reports only 224 MiB in the same interval. The 13:14 no-inference launch shows the same numeric offset under a different, currently unexplained GPU-placement/allocation state; the 13:21 run is inconclusive at the MTMD peak due to sampling cadence. This focuses the next source investigation on MTMD's CUDA allocation types and how the WSL/NVML layer accounts for them, while keeping the 13:14 configuration difference open. Do not characterize this as a proven leak or as an inference-only phenomenon.


### MTMD allocation-path comparison and mmproj-size correlation (2026-12-12)

Further read-only source inspection now identifies a concrete allocation class whose size closely matches the ~640 MiB CUDA/NVML divergence.

**The mmproj file itself is 675,568,768 bytes = 644.27 MiB.** The stable post-MTMD CUDA-minus-NVML used-memory gap is 639.92 MiB, only 4.35 MiB smaller than the on-disk mmproj file. This is a strong size correlation, not yet proof that the entire file is resident or that NVML omits that allocation.

**MTMD projector model allocation path (`tools/mtmd/mtmd.cpp`):**
- `mtmd_context` selects a GPU device with `mtmd_select_device()` when GPU use is enabled.
- It obtains the projector model buffer type with `ggml_backend_dev_buffer_type(device)` and passes it to `mtmd_model_load()`.
- The CUDA device's `get_buffer_type` implementation returns `ggml_backend_cuda_buffer_type(device)`, the ordinary CUDA buffer type, not the explicit `_VMM` buffer type.
- In this source revision, ordinary CUDA buffer-type context has `use_vmm = false`. Its `alloc_buffer` path therefore calls `ggml_cuda_device_malloc()`, which calls `cudaMalloc()` (unless unified memory is explicitly enabled). Its buffer destructor later calls `cudaFree()`.
- The MTMD shared scheduler also uses the CUDA backend's default buffer type (`ggml_backend_get_default_buffer_type(backend)`). `reserve_compute_meta()` calls `ggml_backend_sched_reserve()`, which reserves actual compute graph buffers using that scheduler buffer type.

Thus MTMD projector weights and its reserved compute buffers use the ordinary CUDA backend allocation path in this source, while the main text model's separately audited weight path uses the project's model VMM mechanisms. The CUDA memory sampler's `cudaMemGetInfo()` sees the aggregate device free-memory reduction, but NVML's `nvmlDeviceGetMemoryInfo()` reports a smaller reduction in the two matched runs. The source path alone does not establish why NVML reports less for this allocation class.

**The two matched inference runs provide a useful decomposition:**
- Before MTMD init, CUDA/NVML used values agree within about 6 MiB.
- MTMD init changes CUDA used by +870 MiB.
- At the first stable post-init NVML sample, NVML used has changed by +224 MiB.
- The remaining difference is about 646 MiB in the deltas; the resulting absolute used-memory offset is 639.92 MiB because the capacity totals reported by CUDA and NVML differ by 87.88 MiB.
- The 644.27 MiB mmproj file size is close to this missing-accounting magnitude. The remaining ~224 MiB of the MTMD-init increase is close to the NVML-visible increase, which may include scheduler compute buffers and/or other initialization allocations. No log records the exact MTMD buffer sizes for these sessions, so that component assignment remains a hypothesis.

**13:14 no-inference launch caveat:** its CUDA/NVML used gap is also 639.92 MiB at both matched phases, but CUDA used does not increase at all during MTMD init. The launch's actual GPU layer placement and allocation path are not recoverable from the current INFO-level logs. This shows that the numerical gap can exist in another worker state, but it does not confirm that the mmproj weights caused it in that run.

**Next discriminating check:** obtain one high-verbosity, non-production diagnostic run (only with explicit user approval) that records the MTMD projector model's CUDA buffer allocation size and `mtmd_backends::get_mem_compute()` / scheduler compute-buffer sizes, while sampling CUDA and NVML immediately before and after each allocation stage. Until then, treat the mmproj-size match as a strong lead, not a proven root cause. No build, source change, configuration change, or GPU workload was performed for this source trace.


### Confirmed contrast: main-model weights use VMM; MTMD projector uses default CUDA buffer type (2026-12-12)

A final source comparison makes the allocation-path distinction concrete:

- `src/llama-model.cpp` explicitly replaces the ordinary CUDA buffer type with `ggml_backend_cuda_buffer_type_vmm(device)` for real main-model weight allocations (`!ml.no_alloc`). This is the project's independent CUDA VMM weight path.
- `tools/mtmd/mtmd.cpp` loads the mmproj through `ggml_backend_dev_buffer_type(device)` and passes that ordinary device buffer type to `mtmd_model_load()`. It does not apply the main-model VMM substitution.
- `ggml_backend_cuda_device_get_buffer_type()` returns `ggml_backend_cuda_buffer_type(device)`. That buffer type has `use_vmm=false`; its allocator calls `cudaMalloc()` and its destructor calls `cudaFree()`.
- MTMD scheduler buffers also use the default CUDA backend buffer type and are allocated during `ggml_backend_sched_reserve()`.

This means the two large model components use different physical allocation APIs: main text-model weights are backed by explicit CUDA VMM (`cuMemCreate`/`cuMemMap`), while MTMD projector weights and its reserved compute buffers use ordinary CUDA backend buffers (`cudaMalloc`). In the two matched sessions, NVML and CUDA agree before the projector is loaded, then diverge by approximately 640 MiB after MTMD initialization. The on-disk BF16 mmproj size is 644.27 MiB, and the difference between the two APIs' measured MTMD-init increases is 646 MiB. The combination of timing, magnitude and distinct allocation paths makes the ordinary MTMD CUDA buffer allocation the leading hypothesis for the NVML undercount on this WSL driver.

This is not yet a proven NVML defect: the exact MTMD projector tensor-buffer allocation size and scheduler compute-buffer size were not logged, and no controlled allocation-type experiment has been run. The next diagnostic should measure these two MTMD buffer sizes separately and sample both APIs around each allocation. The no-inference 13:14 run remains a separate unexplained case because its CUDA reading is unchanged by MTMD init and the historical GPU-layer placement is not logged. Do not generalize the 640 MiB discrepancy to every worker state.


### Controlled MTMD allocation measurement: Qwen3.5-4B load only (2026-12-12)

User approved one controlled model-load diagnostic. It was run on the GTX 1050 with the existing isolated `build-cuda-pool-vmm/bin/llama-server`; no production code, build, model, or config was changed.

**Run configuration and safety:**
- Initial GPU state: 33 MiB used / 3975 MiB free, 0% utilization; no existing llama-server; port 8081 unused.
- Model: `Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M.gguf` with matching `mmproj-Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-BF16.gguf`.
- 20/33 GPU layers, context 2048, 4 threads, one parallel slot, mmproj GPU offload enabled.
- `GGML_CUDA_PATH_STATS=1`, `-lv 5`, direct log redirection (no tee), NVML sampled every 100 ms using `nvidia-smi`.
- Server reached healthy `/health` state. No user prompt or inference request was sent. The normal startup empty-run warmup occurred, as llama.cpp enables it by default; MTMD also performed its normal 1472x1472 image warmup to reserve its graph.

**Actual allocation sizes from this run:**
- MTMD loader logged all 298 projector tensors. Summing the `tensor_size` values in the loader log gives 675,551,232 bytes = **644.25586 MiB** of tensor payload.
- The mmproj file is 675,568,768 bytes = 644.27258 MiB. Tensor payload is within 17,536 bytes of the entire file size.
- MTMD explicitly logged `CUDA0 compute buffer size = 223.30 MiB` and `CPU compute buffer size = 24.93 MiB`.
- CUDA path stats recorded a 2 MiB temporary VMM pool reservation; it is not the source of the ~644 MiB difference.
- Main model logs show `CUDA0_VMM model buffer size = 1724.04 MiB`, CUDA KV buffer 40.00 MiB, recurrent-state buffer 29.31 MiB, and main scheduler CUDA compute buffer 96.67 MiB.

**Paired memory samples:**
- Before MTMD, CUDA `load-after-main-model-and-context-create` at 21:01:42.366895 UTC: 2629.92 MiB used / 1465.95 MiB free. NVML's first sample after the allocation update, 21:01:42.463 UTC (+96.1 ms), reads 2620 MiB used / 1388 MiB free. The sample immediately before it is stale (1974 MiB), showing the NVML poll can lag a memory change by one 100 ms interval. Use the post-update sample for comparison: CUDA minus NVML = +9.92 MiB.
- After MTMD, CUDA `load-after-mtmd-initialization` at 21:01:51.269570 UTC: 3499.92 MiB used / 595.95 MiB free. NVML's first sample after the allocation update, 21:01:51.345 UTC (+75.4 ms), reads 2844 MiB used / 1164 MiB free. The sample 25.6 ms before is stale (2620 MiB). Use the post-update sample: CUDA minus NVML = +655.92 MiB.
- Across MTMD initialization, CUDA used increases by **870.00 MiB**; NVML used increases by **224 MiB**. Difference between the increases = **646.00 MiB**.
- The observed 646.00 MiB delta difference is within 1.75 MiB of the exact 644.25586 MiB projector tensor payload. CUDA's 870 MiB increase is within 2.45 MiB of projector tensor payload + MTMD CUDA compute buffer (644.25586 + 223.30 = 867.55586 MiB). NVML's 224 MiB increase is within 0.70 MiB of the MTMD compute buffer alone (223.30 MiB).

**Interpretation:** this is the strongest evidence so far for the missing ~640 MiB being the projector tensor payload. The time-aligned memory deltas decompose almost exactly as follows: CUDA sees projector weights (~644.26 MiB) plus MTMD compute buffer (~223.30 MiB); NVML sees approximately the compute buffer (~224 MiB) but not the projector tensor payload. The main model's VMM-backed weights were already visible to NVML before MTMD initialization. This is a highly specific empirical correlation, supported by exact tensor-size accounting and the MTMD source path using ordinary CUDA backend buffers for projector weights. It still does not prove a general NVML bug or explain the 13:14 worker's different allocation behavior; it demonstrates this behavior for the controlled 20-layer Qwen3.5 load on the current WSL/driver setup.

**Shutdown and cleanup:**
- Sent SIGINT directly to the llama-server PID after confirming health and collecting stable idle samples; no prompt was sent.
- Server exited cleanly. Log shows cleanup, context destruction, VMM pool destroy_begin and destroy_complete. Temporary pool peak use was 165,120 bytes; 2 MiB reservation was released.
- NVML returned to 33 MiB used / 3975 MiB free after shutdown. No persistent VRAM allocation was observed.
- NVML sampler was stopped. Logs retained at `/tmp/p4-mtmd-stage-load.log` and `/tmp/p4-mtmd-stage-nvml.csv`.

No production admission policy or 512 MiB reserve was changed. Do not treat this one controlled run as proof that all WSL/NVML versions omit this allocation class; it is a reproducible local finding and a strong root-cause candidate.


### Status correction after controlled MTMD load-only capture (2026-12-12)

This entry supersedes earlier statements in sections 1, 2, 6, and 8 that describe the CUDA/NVML discrepancy as wholly unresolved or the controlled allocation-size comparison as still pending. Those entries are retained as historical investigation notes; this is the current status.

**CUDA/NVML discrepancy: closed for the tested environment.** The approved load-only run measured 298 projector tensors totaling 644.25586 MiB and an MTMD CUDA compute buffer of 223.30 MiB. Across MTMD initialization, CUDA used memory increased by 870 MiB while NVML increased by 224 MiB; the 646 MiB delta difference matches the projector tensor payload within 1.75 MiB. Before MTMD, CUDA and NVML agreed within 9.92 MiB after accounting for NVML's one-poll update lag. The evidence strongly supports this allocation/accounting explanation on the tested GTX 1050 / WSL / driver setup. No additional cross-system validation is possible or required for this user's environment. Do not reopen this investigation absent new contradictory evidence.

**P4 acceptance is still open for a different reason: measured reserve compliance.** The earlier successful 22/33-layer multimodal inference reached 411.95 MiB CUDA free, which is 100.05 MiB below the configured 512 MiB runtime reserve. The new controlled load-only run used 20/33 GPU layers and reached 595.95 MiB CUDA free after MTMD initialization, only 83.95 MiB above reserve; it did not send a prompt or measure inference-time minimum. These are different placement/workload runs and must not be conflated. The load-only result does not overturn the earlier inference-time reserve breach. Preserve the 512 MiB reserve and existing admission policy; do not lower the reserve, change config/budgets, or introduce a new margin to make acceptance pass.

**Other outstanding audit item:** the separate exact-text smoke symptom (`.` instead of expected `OK`) remains unclosed. The source trace found no punctuation mutation in IPC, SSE parsing, API streaming, or persistence. Only inspection of the raw upstream llama.cpp SSE event during a reproduction can establish whether the period originates upstream. This requires a separately approved inference window; no inference was performed in the controlled load-only run.

**Current next steps:**
1. Source-only: inspect existing `consume_sse()` parser tests and document whether final unterminated SSE events are covered. Do not change parser behavior without a requested implementation decision; the known final-buffer issue is separate from the `.` symptom.
2. Hardware: any further inference/reproduction requires explicit approval for that specific validation window. If approved, capture synchronized CUDA/NVML during the actual output-bearing decode and record the minimum free VRAM against the unchanged 512 MiB reserve. Capture raw upstream SSE event data for the `.` symptom only if that symptom is also being reproduced.
3. Do not repeat the already completed MTMD projector-size measurement or clean-shutdown test.

**Checklist correction:** mark the section 6 item “Reconcile synchronized CUDA `cudaMemGetInfo` phase samples with timestamp-correlated NVML samples and betterVRAMd admission estimates” complete for the tested environment; append the controlled-run evidence above as its closure. P4 itself remains not accepted until inference-time reserve compliance and the separately tracked exact-text smoke symptom are resolved or explicitly dispositioned.


### Source-only review: SSE parser test coverage (2026-12-12)

Reviewed `vramd/inference/llama_cpp.py` and the existing chat tests `tests/test_llama_cpp_chat.py` on `vmm-sleep-wake`.

- Native chat streaming parser: `LlamaCppBackend.generate_messages()` defines `consume_sse()` around lines 569-650. It appends each IPC chunk to `state["buffer"]`, normalizes CRLF, and processes events only while `\n\n` is present. Each parsed `choices[0].delta.content` string is appended verbatim to `state["text"]` and emitted verbatim through the content callback.
- The streaming `_request()` returns before `generate_messages()` reads `state["text"]`; there is no final parser flush after `_request()` returns. Any trailing event bytes without the terminating blank line remain unprocessed. This can drop a final unterminated SSE event, but cannot create or transform a period that was already parsed from a complete event.
- The legacy completion parser at lines 947-971 has the same delimiter-only loop and no final-buffer flush. This is a separate framing edge case shared by both streaming paths.
- Existing chat tests cover multiple complete SSE events, split JSON across IPC chunks, reasoning/content separation, usage/timing events, malformed complete events, and exact verbatim answer strings. They do not cover a final event whose JSON is complete but whose trailing `\n\n` delimiter is absent when `_request()` returns. The test file contains no direct `consume_sse` helper tests because the parser is nested in `generate_messages()`; tests exercise it through a mocked `_request()` callback.
- No test demonstrates punctuation insertion or mutation. The implementation path continues to support the earlier source-trace conclusion: if a complete upstream event contains `delta.content="."`, the application will preserve that period; if the final event is unterminated, it may be dropped instead.

**Disposition:** document the final-buffer flush as a real parser robustness gap, separate from the reported `.` symptom. No parser code or tests changed because the user has not requested this implementation and the symptom's origin still requires raw upstream SSE capture during a separately approved inference reproduction. No tests were run; this was source and existing-test inspection only.


### Manager-controlled multimodal inference and decode-phase reserve capture (2026-12-12)

**Run status: completed successfully.** This was performed through `vramd run`, so betterVRAMd made the admission decision, started its owned worker over private IPC, executed the prompt, requested SLEEP 2.0, and stopped the worker. It was not a standalone llama-server invocation.

Configuration and placement:
- Registered model: `Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M`, matching BF16 mmproj.
- Context 2048, parallel slots 1, threads 4, automatic GPU placement.
- `vramd model load ... --estimate --json` selected 20/33 GPU layers and reported 3165 MiB estimated VRAM, feasible=true. Supplementary llama.cpp no-allocation rows: CUDA0 main model 2298 MiB (model 1724, context 69, compute 505); Host main model 1417 MiB; CUDA0 mmproj 867 MiB; Host mmproj 24 MiB. These are estimates, not runtime measurements.
- Config files and persistent overrides remained unchanged during the run. Effective values returned by `load_config()` were `max_vram_mb=4000`, `minimum_free_vram_mb=256`, `runtime_overhead_reserve_mb=512`, `automatic_budget=false`, and `allow_gpu_overcommit=false`. The 512 MiB runtime-overhead reserve remained active; the separate minimum-free floor was 256 MiB. The local TOML values (`max_vram_mb=1800`, `minimum_free_vram_mb=512`, `automatic_budget=true`) are superseded by `~/.config/bettervramd/config-overrides.json`. That override file's mtime was 2026-12-12 13:20:29 UTC, before both the 13:33 historical image run and the 21:13 controlled text run. The working tree also had pre-existing local TOML changes to `debug`, `sleep_before_unload`, and `api.enabled`; this audit did not edit or revert them.

Inference:
- Two consecutive manager-controlled runs used the prompt `Reply with exactly OK and no punctuation.` and both returned `OK` without a trailing period. The instrumented run exited 0. The previously reported `.` symptom did not reproduce.
- The first run did not enable decode-phase snapshots. The second run set `GGML_CUDA_PHASE_STATS=1`, which enables the existing optional synchronized decode-batch snapshot. No production source changes were made.
- Four `inference-after-output-decode-batch` CUDA snapshots were captured during the second run. Each reported 595.95 MiB free / 3499.92 MiB used / 4095.88 MiB total. This is the lowest synchronized CUDA free-memory value captured during the run, leaving **83.95 MiB above** the unchanged 512 MiB reserve.
- Other CUDA phases: after main model/context creation 1465.95 MiB free; after MTMD initialization 595.95 MiB free; before MTMD release 595.95 MiB free; after MTMD release 1465.95 MiB free; after main context release 1635.95 MiB free; after main-model VMM unmap 3361.95 MiB free.

Synchronized NVML correlation (118 samples, 100 ms polling, PCI `00000000:01:00.0`):
- Minimum NVML free: 1148 MiB; maximum NVML used: 2860 MiB. Both occurred during the stable post-MTMD / decode plateau.
- At the MTMD-init CUDA snapshot (21:13:19.480 UTC), the paired NVML sample 34 ms later reported 1148 MiB free / 2860 MiB used. At the decode CUDA snapshot (21:13:20.823 UTC), the paired NVML sample 6 ms later reported the same. The stable used-memory offset is 639.92 MiB. CUDA free was 595.95 MiB while NVML free was 1148 MiB, a 552.05 MiB difference. The NVML CSV reports 4096 MiB total, but its integer used/free fields sum to 4008 MiB, leaving 88 MiB outside those two fields; do not infer the free-memory delta from total-capacity rounding. This reproduces the already-closed local CUDA/NVML accounting behavior; it is not evidence of an additional runtime allocation.
- At the post-VMM-unmap CUDA sample (3361.95 MiB free / 733.92 MiB used), the NVML sample 38 ms later was 3914 MiB free / 94 MiB used, retaining the same 639.92 MiB used offset.

Cleanup and retained evidence:
- Manager confirmed SLEEP 2.0, worker entered sleeping state, then the owned worker process group stopped and manager exited successfully.
- GPU returned to 50 MiB used / 3958 MiB free / 0% utilization. No llama-server, vramd run, or NVML sampler remained active.
- Logs: `/tmp/p4-manager-inference.log`, `/tmp/p4-manager-inference-nvml.csv`, `/tmp/p4-manager-inference-phase-stats.log`, `/tmp/p4-manager-inference-phase-stats-nvml.csv`; worker output appended to `~/.local/share/vramd/logs/llama-server.log` under launch header `2026-12-12 21:13:16`.

**Disposition and workload distinction:** the two new runs were **text-only** requests against a multimodal-capable model with its mmproj loaded; neither supplied an image. Their four synchronized decode samples stayed at 595.95 MiB free, 83.95 MiB above reserve, so they establish reserve compliance only for this short text request at 20/33 layers. They do not establish image-inference compliance.

Historical worker logs establish two separate multimodal reserve breaches:
- **2026-12-09 09:40:12 worker:** `common_fit_params` explicitly records `n_gpu_layers already set by user to 22`. The `sleep-before-mtmd-release` sample at cumulative line 3656 was 411.95 MiB free / 3683.92 MiB used, 100.05 MiB below reserve. This is the 22/33-layer observation.
- **2026-12-12 13:33:16 manager-controlled worker (PID 7584):** `common_fit_params` explicitly records `n_gpu_layers already set by user to 20`. This was an actual image-bearing request: the worker logged `inference-after-first-mtmd-batch-encode` at 459.95 MiB free, then repeated `inference-after-output-decode-batch` samples at 427.95 MiB free / 3667.92 MiB used. Prompt evaluation processed 1223 tokens and generation produced 34 tokens. This is an independent 20/33-layer image-inference breach of 84.05 MiB below reserve.

Therefore, automatic placement at 20/33 is not sufficient to guarantee the 512 MiB reserve for actual image input: the short text-only run passed, while the historical 20-layer image request breached. Preserve the reserve and do not change placement or admission policy without approval. No image fixture was present in the checked attachments, Library, project test tree, or model directory, so no new image run was attempted. The `.` symptom was not reproduced by the two text prompts; no raw SSE event was captured because no anomalous output occurred. Keep the final-buffer SSE parser gap separate and unchanged. No model, registry, config, production code, build, or admission policy was changed by these runs.


### Source trace: image input is not part of model admission (2026-12-12)

The 20/33-layer image-run reserve breach is consistent with the current request/admission ordering. Read-only inspection of the current `vmm-sleep-wake` source found:

- `vramd/core/manager.py::_process_request()` prepares the model before generation. Its `prepare_options` contain only model name, current resource budget, force flag, and optional progress callback (`manager.py` around lines 1288-1301). The queued `request.messages` are not passed into admission.
- `vramd/core/lifecycle.py::prepare_model_for_inference()` accepts model name, budget, GPU policy, force, context, parallelism, threads, and progress callback. It has no request-message or image metadata argument (`lifecycle.py` around lines 1092-1104).
- Only after the worker is ready does `manager.py` call `backend.generate_messages()` with the request messages. `LlamaCppBackend.generate_messages()` detects image-bearing content and dispatches to `_generate_multimodal_messages()` (`llama_cpp.py` around lines 350-370). That path loads/validates the image and converts it to a data URL (`llama_cpp.py` around lines 752-792).
- `LlamaCppMemoryEstimator.estimate()` is keyed by model file, mmproj file, context, GPU layers, parallel requests, threads, and device index (`models/llama_estimator.py` around lines 106-129). It has no per-request image count, dimensions, or payload input. The primary estimator receives the mmproj file size as auxiliary weight headroom, not the actual image workload.

**Conclusion:** current admission is model/config-level, not request-aware. It can admit a 20-layer model based on model/context/projector estimates, then encounter additional MTMD image-encode and decode allocations only after inference starts. This explains why the short text-only 20-layer runs remained at 595.95 MiB free while the historical image-bearing 20-layer run fell to 427.95 MiB. The exact allocation breakdown of that 168 MiB additional image-path peak is not established by this source trace.

**Potential design boundary, not an approved change:** if the 512 MiB reserve must be maintained for image-bearing requests, admission needs either request-aware multimodal workload estimation before model load, or a conservative multimodal-specific headroom/layer policy. No reserve, estimator, layer-selection, or admission code was changed. Do not implement either approach without explicit user approval.

### Current authoritative P4 status (2026-12-12)

| Area | Current status |
|---|---|
| Local CUDA/NVML accounting discrepancy | Closed for this GTX 1050 / WSL / driver setup; controlled projector-size measurement strongly supports the ordinary-CUDA MTMD allocation explanation. |
| Allocator and matmul route | Runtime legacy temporary pool, main-model VMM, MMVQ and MMQ paths previously confirmed. |
| Default 20/33-layer short text request | Two manager-controlled runs returned exact `OK`; lowest synchronized decode free was 595.95 MiB. |
| 20/33-layer image-bearing request | Reproduced on 2026-12-12 with the user's exact `~/temp-image/29052010.jpg`: 427.95 MiB synchronized CUDA free; reserve breach 84.05 MiB. |
| 22/33-layer historical run | December 9 worker launch explicitly selected 22 layers and reached 411.95 MiB free; reserve breach 100.05 MiB. |
| Exact-text `.` symptom | Not reproduced in the two new text prompts; raw SSE payload not captured; retain as not reproduced, not root-caused. |
| SSE final-buffer flush | Separate parser robustness gap documented; no implementation requested or made. |
| P4 acceptance | **Open.** Image-bearing inference has breached the unchanged 512 MiB reserve at the current automatic 20-layer placement. No policy adjustment is authorized. |

Older chronological checklist entries above are retained as investigation history. This current status table and the subsequent source trace supersede stale statements that the CUDA/NVML discrepancy, matmul route, or phase correlation remain uninvestigated. The old 411.95 MiB sample's worker identity is now recovered: launch header `2026-12-09 09:40:12`, with `n_gpu_layers=22`; it is not the December 12 13:33 image run's 427.95 MiB sample.


### Effective configuration precedence correction (2026-12-12)

A runtime configuration check exposed a significant distinction between the local TOML file and the settings actually used by the manager. `vramd/core/config.py::load_config()` loads `config/default.toml`, then applies `~/.config/bettervramd/config-overrides.json`, then applies `VRAMD_*` environment variables. There were no relevant `VRAMD_*` environment overrides in the shell.

The persistent override file was last modified at **2026-12-12 13:20:29 UTC**, before the December 12 13:33 image-bearing run and the 21:13 text-only runs. It sets:
- `max_vram_mb = 4000`
- `minimum_free_vram_mb = 256`
- `runtime_overhead_reserve_mb = 512`
- `automatic_budget = false`
- `allow_gpu_overcommit = false`

This explains the 21:13 estimate's `available_vram_mb=3189.98`: the budget formula applies `min(4000, free_vram - 256) - 512`, using the live NVML free sample. The 512 MiB reserve is the runtime-overhead reserve; it must not be conflated with the separate 256 MiB minimum-free floor. The TOML file's local values of 1800 / 512 / true were not the effective runtime settings. No override or TOML setting was changed during this audit.

This correction also applies to the December 12 13:33 image run because the persistent override file predates it. Therefore the confirmed 20/33-layer image-run reserve breach occurred with the same effective 512 MiB runtime reserve and 256 MiB minimum-free floor as the 21:13 manager runs. The difference between the two workload outcomes is the request path: image-bearing MTMD encode/decode versus short text-only inference, not a change to the reserve settings.


### Repeat image inference with the user's original fixture (2026-12-12 21:21 UTC)

The user supplied the exact image used in their earlier test: `~/temp-image/29052010.jpg` (JPEG, 1280x960, 462 KiB). Repeated the workload through `vramd run` with `--image`, preserving the same registered Qwen3.5-4B model, matching BF16 mmproj, context 2048, 1 parallel slot, 4 threads, automatic 20/33 GPU-layer placement, and effective runtime settings (`minimum_free_vram_mb=256`, `runtime_overhead_reserve_mb=512`). `GGML_CUDA_PHASE_STATS=1` enabled synchronized CUDA phase samples; NVML was sampled every 100 ms. No config, registry, model, build, source, or admission policy was changed.

**Inference and output:**
- Manager request began 21:21:40 UTC. Owned worker PID 22758 became ready at 21:22:35 UTC. Image-bearing prompt was `Describe the image in one short sentence.` with an 8-token generation limit.
- The backend processed 1,216 prompt tokens (1,220 prompt-eval tokens in timing output) and generated 8 tokens. The captured CLI response begins `A box of Belga Bol`; it was cut by the deliberately small 8-token limit, so do not treat it as a complete description or assess answer quality from this run.
- MTMD image encode phase was explicitly logged, confirming that the JPEG was actually passed through the image path. This was not another text-only request.

**CUDA/NVML measurements:**
- After main model/context creation, CUDA reported 2629.92 MiB used / 1465.95 MiB free at 21:22:26.581 UTC. NVML's first updated sample 55 ms later reported 2636 MiB used / 1372 MiB free; used values agree within 6.08 MiB.
- After MTMD initialization, CUDA reported 3499.92 MiB used / 595.95 MiB free at 21:22:35.767. NVML remained at 2636 MiB through 21:22:35.750, then reported 2860 MiB / 1148 MiB free at 21:22:35.851. This is the familiar stable 639.92 MiB used-memory offset after the NVML update.
- After the first MTMD image batch encode, CUDA reported 3635.92 MiB used / 459.95 MiB free at 21:22:43.009. NVML was 2996 MiB used / 1012 MiB free at 21:22:42.972; it then rose during image processing and reached 3028 MiB used / 980 MiB free. This confirms image processing increased device-wide memory use beyond the projector-loaded plateau.
- During output decode, CUDA repeatedly reported **3667.92 MiB used / 427.95 MiB free**. Nine decode snapshots were captured. Paired NVML samples within 38 ms consistently reported 3028 MiB used / 980 MiB free. The used-memory offset was 639.92 MiB. The synchronized CUDA sample was **84.05 MiB below** the unchanged 512 MiB runtime reserve.
- `sleep-before-mtmd-release` retained the 427.95 MiB CUDA free reading. After MTMD release, CUDA free rose to 1433.95 MiB; after main context release, 1635.95 MiB; after main-model VMM unmap, 3361.95 MiB. NVML returned to 94 MiB used / 3914 MiB free after unmap, then 49 MiB used / 3959 MiB free.

**Lifecycle and cleanup:**
- Manager confirmed SLEEP 2.0, worker entered sleeping state, then the owned worker process group stopped. The manager exited successfully.
- NVML capture contained 755 samples. Peak NVML used was 3028 MiB / minimum free 980 MiB during the image/decode plateau.
- Post-run GPU state: 49 MiB used / 3959 MiB free / 0% utilization. No vramd run, llama-server, or NVML sampler remained active.
- Logs: `/tmp/p4-manager-image-inference.log`, `/tmp/p4-manager-image-inference-nvml.csv`; worker log segment begins at `~/.local/share/vramd/logs/llama-server.log` header `2026-12-12 21:21:48`.

**Conclusion:** the historical 20/33-layer image-bearing reserve breach has now been independently reproduced using the user's exact original JPEG and the current manager-controlled path. The synchronized CUDA minimum is again 427.95 MiB, exactly matching the earlier 13:33 image run's reported phase values. This closes uncertainty about whether the earlier image fixture or workload can be recovered: it can, and the same reserve breach occurs. It does not by itself identify the precise allocation responsible for the additional image-path peak. Preserve the 512 MiB reserve; request-aware multimodal admission remains the open design issue. The separate CUDA/NVML accounting offset remains concluded for this local environment.


## Proposed design: request-aware multimodal admission (review only, 2026-12-12)

**Status: proposal only. No production behavior, estimator, reserve, configuration, or tests changed.** This proposal follows the repeated image-bearing reserve breach using `~/temp-image/29052010.jpg`. The current manager prepares/adopts the model before passing `request.messages` to `backend.generate_messages()`; the lifecycle admission interface has no image-workload input. The backend then loads and validates image data in `_generate_multimodal_messages()`, after the worker is ready. Therefore the current admission decision cannot distinguish text-only from image-bearing requests.

### Goals and invariants

1. Preserve the effective **512 MiB runtime overhead reserve** unchanged. Image execution headroom must be budgeted in addition to that reserve, never carved out of it.
2. Keep the primary betterVRAMd estimator and its existing safety margin authoritative. Keep `llama-fit-params` supplementary and warning-only when unavailable, per the existing policy.
3. Do not treat the measured 168 MiB increase from projector-initialized plateau (595.95 MiB free) to image decode plateau (427.95 MiB free) as a universal image cost. It is an observed peak for this Qwen3.5 model, this single 1280x960 JPEG, this one-slot/context-2048 configuration and this runtime.
4. Preserve current text-only admission behavior unless there is separate evidence that it needs changing.
5. A request that cannot be admitted safely must fail before model loading or inference, with a clear explanation. Never silently run an image request after admitting only the text workload.
6. No reserve reduction, automatic overcommit change, fixed GPU-layer reduction, or forced bypass.

### Recommended flow

**A. Request preflight, before model switching/loading**

- Inspect the structured request messages before `sleep_active_model_for_switch()` and before `prepare_model_for_inference()`.
- Reuse the existing image-input validation and canonical image-loading logic rather than create a second parser with different acceptance rules. Validate paths, content identity/hash, MIME type, dimensions, image count, combined byte limit and supported formats. Keep the existing backend revalidation to catch a file changed after preflight.
- Produce a small immutable workload descriptor, not image bytes or data URLs: `has_images`, image count, per-image width/height, aggregate pixel count, aggregate encoded bytes, and any model-specific preprocessing/crop/patch metadata that can be derived reliably.
- Invalid images fail at this stage without sleeping the current model or allocating a worker. Do not log image contents or data URLs.

**B. Workload-aware admission**

- Thread the descriptor through the manager into `prepare_model_for_inference()` and the lifecycle's admission calculation.
- For text-only requests, use the existing budget and selection path unchanged.
- For image requests, calculate a separate multimodal execution-headroom requirement from a model-specific policy/calibration. Apply it as an additional deduction from allocatable VRAM (or an explicitly named equivalent budget field) before primary-estimator placement and supplementary fit checks. This keeps the 512 MiB runtime reserve distinct and visible.
- Automatic GPU placement should select fewer GPU layers when the image headroom is required, using the existing placement-selection machinery. The existing primary estimate and llama.cpp fit estimate continue to be combined using the current max-not-sum rule.
- The headroom must be tied to the model/projector/runtime configuration and the supported workload envelope. Do not derive a universal bytes-per-pixel formula from this one observation. Image count, dimensions, aspect ratio, crop/patch behavior, projector architecture, context, parallel slots and backend version may affect peaks.
- If the model has no validated image-workload policy, the safe initial behavior should be explicit and conservative: either reject image-bearing admission with a clear “no validated multimodal VRAM profile” error, or use a deliberately conservative configured ceiling that has been validated against the maximum supported input envelope. Do not silently fall back to text-only admission.

**C. Retained-worker capability**

- Record the workload envelope for which each worker's GPU-layer placement was admitted (at minimum text-only vs multimodal, plus the calibrated image envelope/policy version).
- Before using an already-running or sleeping retained worker for an image request, compare the new request descriptor with that worker's admitted envelope.
- If it exceeds the admitted envelope, do not use that worker as-is. Re-admit by unloading/recreating it with a lower GPU-layer placement, or reject with an actionable explanation if safe re-placement is unavailable. Sleeping/waking a worker does not itself change its GPU-layer placement.
- A text-only worker should not automatically be assumed safe for an image request merely because its model and projector are already loaded.

**D. Observability**

- Log the workload class, image count/dimensions, selected policy identifier/version, reserved multimodal headroom, original allocatable VRAM, adjusted allocatable VRAM, selected GPU layers and final admission result.
- Keep image paths and payload contents out of normal logs. Use a request ID to correlate preflight, admission, encode/decode phase telemetry and cleanup.
- At runtime, retain existing synchronized CUDA phase samples and NVML correlation. If observed image peak exceeds the admitted headroom, emit a specific admission-calibration warning and mark the profile as insufficient; do not silently adjust the global reserve.

### Calibration required before enabling a policy

The current repeatable fixture provides a baseline, not a complete calibration matrix. Before enabling automatic image-aware placement for a model, collect controlled measurements for the supported image envelope: at least single-image low/medium/high resolutions, multiple images up to the accepted request limit, differing aspect ratios, and relevant context/parallel configurations. Record CUDA synchronized peaks, NVML samples, model/projector hashes, llama.cpp build identity, selected GPU layers, image dimensions, and actual MTMD preprocessing behavior. Repeat boundary cases to establish a defensible upper bound plus a margin.

The current fixture's image path reached 427.95 MiB CUDA free at 20/33 layers, 84.05 MiB below the 512 MiB reserve. A headroom policy must therefore cause placement/admission to leave at least the measured additional image peak plus a separately justified margin **above** the reserve. The 168 MiB observed increment is a lower bound for this tested case, not a recommended universal setting.

### Rollout options

| Option | Behavior | Assessment |
|---|---|---|
| 1. Reject unprofiled image requests | Only allow image inference after a model/runtime profile has been calibrated. | Safest initial guard; reduces multimodal availability until calibration is complete. |
| 2. Conservative fixed per-model multimodal headroom | Apply a validated headroom for every image request on that model, regardless of image dimensions. | Simpler first implementation, but must be validated against the maximum accepted image envelope. |
| 3. Descriptor-based headroom tiers | Select calibrated headroom by image count, resolution/pixel bands, aspect ratio or model-specific patch count. | Better utilization, but requires a larger calibration matrix and more policy complexity. |

**Recommendation for review:** implement the plumbing in two stages. First, add side-effect-free request preflight and an explicit per-model multimodal admission profile. Initially keep image inference disabled for models without a validated profile (Option 1). Then calibrate the maximum supported envelope for this Qwen3.5 model and enable a conservative per-model headroom (Option 2). Only move to descriptor-based tiers if measurements show meaningful VRAM savings. This avoids inventing a formula from one JPEG while establishing the correct admission boundary.

### Decisions required before implementation

- Confirm whether the initial safe behavior may reject image requests for any model without a validated profile, rather than allowing text-only admission.
- Confirm whether first rollout should use a conservative fixed per-model headroom after calibration, leaving dimension-based tiers for later.
- Confirm whether retained workers may be unloaded/recreated automatically at lower GPU-layer placement when an image request exceeds their previously admitted workload envelope, or whether the request should be rejected and require an explicit reload.

Until these choices are approved and the calibration envelope is measured, **P4 remains open and no admission code should change**.


### Source-review refinement: actual image representation and already-running workers

A follow-up source inspection of `vramd/inference/media.py`, `vramd/core/scheduler.py` and the manager execution path refines the preflight design above:

- Scheduler normalization uses `normalize_message_content()`. Image parts are the private `image_file` representation containing a local path, MIME type, byte size and SHA-256. Scheduler history stores this path-only representation, not the image byte payload.
- The current media helper accepts JPEG, PNG and WebP, validates file signatures, requires regular local files, and enforces an 8 MiB per-image limit, four images per request and 16 MiB combined. `load_image()` reads the bounded file bytes and `ImageInput` retains those bytes; `image_to_data_url()` then creates a base64 representation.
- `ImageInput` currently exposes byte size and SHA-256 but no decoded width/height or pixel count. No existing dimensions-based workload descriptor can be populated from the current media abstraction without adding a safe metadata inspection capability or decoder dependency. Do not assume dimensions are already available.
- The backend currently calls `load_image()`, verifies MIME/size/SHA against the scheduler metadata, converts the bytes to a data URL, and only then submits the multimodal request. This revalidation must remain even if an earlier preflight is added.
- The manager only calls `prepare_model_for_inference()` when the requested model differs from the active model or its backend is not ready. When the same model is already running, the request reuses the backend and proceeds directly to generation. Consequently, a check performed only inside model preparation would leave the exact unsafe reuse path open.

**Required design correction:** put a per-request multimodal capability/admission check in the manager's common request execution path, after the queued request is claimed but before any model switch/load and before the backend can receive image-bearing messages. It must run whether the backend is already ready or needs preparation. Model preparation must also receive the same workload descriptor when a worker must be loaded or recreated, so layer placement is chosen against the image workload. A ready worker whose recorded admission envelope does not cover the request must not be used as-is.

**Preflight implementation caution:** the current `load_image()` reads the full bounded image into host memory. A preflight can reuse this trusted validation path and discard the payload before admission, but that implies reading the file again during backend generation. Alternatively, introduce a bounded metadata-only inspection helper that validates the file and extracts dimensions without retaining the full image payload. Either approach must preserve the backend's final hash/size/MIME revalidation to catch replacement between preflight and generation. Do not put image bytes or base64 data URLs into scheduler history or long-lived worker state.

**Safer first rollout refinement:** because dimensions are not currently exposed and no calibration matrix exists, begin with a fixed, calibrated per-model workload envelope, not dimension-based tiers. The envelope must state its maximum image count and accepted formats/byte bounds; if a request falls outside it, reject before model preparation/inference. Dimension-based tiers can be a later enhancement once safe metadata extraction and model-specific calibration exist. For models with no validated profile, reject image-bearing requests rather than silently treating them as text-only. Text-only requests retain the existing path.


### Source-review refinement: parallel same-model requests

The existing manager intentionally allows same-model requests to execute concurrently (covered by `test_manager_runs_same_model_requests_concurrently_and_sleeps_after_last` in `tests/test_manager_parallel_inference.py`). The first request prepares the worker; sibling requests reuse the same ready backend, and a different model remains queued until the active model batch drains.

This has an important consequence for automatic lower-layer re-placement:

- A per-request image policy check can run for every request, including siblings, but it must not unload, sleep, wake or recreate the worker while another request is using that backend.
- If an image request arrives while a text-only request is already executing on a worker whose admitted envelope is insufficient, the manager cannot safely repair placement in the middle of the active batch.
- The scheduler/manager needs a clear model-turn transition rule: either image requests are only admitted when the currently active worker already covers their envelope, or an incompatible request waits until the current same-model batch drains, then triggers safe worker recreation before it is dispatched. Do not start a parallel image request on an insufficient worker.
- A conservative first implementation can reject an incompatible image request with a clear message rather than introduce dynamic placement transitions into the parallel scheduler. Automatic re-placement can follow as a separately tested feature.
- Add tests for a text request and image request queued for the same model, image arriving during active text generation, two concurrent image requests covered by one profile, and a different-model request waiting behind the active batch. Assert that no worker transition occurs while an inference is active.

This makes the earlier “automatically recreate at safer GPU placement” recommendation conditional: **not during an active same-model inference batch**. It must wait for a safe model-turn boundary or reject the request.


## Minimal implementation map (source-only review, no code changes)

The smallest defensible first implementation can avoid a new image decoder, image-dimension parser, or payload read during preflight. Existing scheduler-normalized image parts already provide enough metadata for a **fixed, calibrated envelope**: local path, validated MIME value, byte size and SHA-256. The backend still performs the authoritative file read and fingerprint check immediately before data-URL conversion.

### Proposed change surface

| File | Minimal responsibility | Avoid in first pass |
|---|---|---|
| `vramd/inference/media.py` | Add a pure helper that scans already-normalized message content and returns an immutable workload descriptor: image count, aggregate/per-image byte sizes, MIME set, and text-only/image-bearing classification. It must not read files or retain payload bytes. | Dimension extraction, image decoding, new dependency, data URLs in scheduler state. |
| `vramd/core/manager.py` | In `execute_next()`, derive the descriptor from the claimed request before model switch/load or backend generation. Apply a per-request policy check on **every** request, including requests reusing an already-ready backend. | Putting the only guard inside lifecycle preparation, which is skipped for a ready active model. |
| `vramd/core/lifecycle.py` | Add an optional additional multimodal headroom input to `prepare_model_for_inference()`. Apply it to a copied `ResourceBudget.allocatable_vram_mb` before every retained-wake feasibility check and new-placement selection, so both primary and supplementary fit admission see the same reduced budget. Do not alter the configured runtime reserve. | Mutating the manager's shared budget object, changing global reserve config, changing the fit-helper warning-only fallback. |
| `tests/test_media.py` | Unit-test descriptor extraction, text-only no-op, mixed part ordering, MIME/count/byte aggregation and malformed normalized input handling. | GPU/runtime assertions. |
| `tests/test_manager_parallel_inference.py` | Test that every image request is checked, a ready text-only worker is not reused for an image, compatible parallel image requests can share one worker, and an incompatible request never triggers worker transition while another inference is active. | Automatic in-flight worker replacement. |
| `tests/test_sleep_wake_lifecycle.py` / lifecycle admission tests | Verify additional headroom is applied both to retained wake feasibility and fresh layer selection, while the 512 MiB reserve remains separate and unchanged. | Hardware-dependent memory assumptions. |

### First-pass policy and state model

- A small model-keyed profile registry supplies a validated fixed headroom and workload ceiling (maximum image count, aggregate bytes and allowed MIME types) for each model/runtime identity. Until a profile exists, image requests fail closed with an actionable “multimodal VRAM profile not validated” message. Text-only requests are unchanged.
- The manager computes the descriptor from normalized scheduler content. This is cheap and does not touch the filesystem. The backend's existing `load_image()` and MIME/size/SHA comparison remains the final integrity check, so a file changed after submission is still rejected.
- When no worker exists, pass the profile's headroom into lifecycle preparation. A copied budget with `allocatable_vram_mb = max(0, original_allocatable_vram_mb - multimodal_headroom_mb)` is used for both retained-wake feasibility and fresh placement. The configured 512 MiB reserve has already been deducted by `ResourceBudgetCalculator`; this extra deduction is additive and does not rewrite that setting.
- When a worker already exists, compare its recorded admission profile/envelope against this request before generation. If it is insufficient, reject the request in the first implementation. Do not call `prepare_model_for_inference()` to replace it while the active batch may contain other parallel requests. Even a sleeping retained worker should be treated as having its original GPU-layer placement and admission envelope until it is explicitly unloaded/re-admitted.
- Record the profile identity/version and envelope alongside the worker's selected GPU-layer placement when it is created. Clear/update that record only after confirmed worker unload/replacement, not on SLEEP/WAKE.
- The first implementation should not auto-reconfigure an existing incompatible worker. A later feature can add a safe model-turn barrier that drains all same-model inferences, transitions the worker, and then dispatches the waiting image request. That scheduler change is not required to close the immediate unsafe path if incompatible requests are rejected.

### Important concurrency detail

`execute_next()` claims the request and increments `_active_inference_count` before entering its main `try` block. The descriptor/policy check belongs inside that protected execution/failure-cleanup path, before acquiring the lifecycle operation lock for model preparation and before `generate_messages()`. A rejection must follow the normal scheduler failure/finally accounting so the active count, active model marker, and queue state are released correctly. Do not add a new early return after claim that bypasses the existing cleanup path.

### Remaining design choice

The policy profile can initially be a small internal model-keyed table (not user-editable config) to avoid expanding public configuration before calibration. It should key at least on model and projector file identity plus llama.cpp build/runtime identity; a profile must not silently carry over to a changed model, projector, or backend build. Whether the profile table should later become user-editable configuration is a separate product decision.

**Conclusion:** the smallest safe first implementation is a pure descriptor helper, a manager-level per-request guard, and an additive lifecycle budget adjustment for new worker preparation. Existing-worker incompatibility is rejected, not dynamically repaired. This closes the unsafe ready-worker reuse gap without changing scheduler concurrency semantics or touching the GPU reserve. No production code or tests have been changed.


### Final worker-state integration check

Source review confirms the existing lifecycle already tracks per-model placement in `_model_gpu_layers` and `_model_gpu_policy`, and clears both in `_unload_model()`. A multimodal admission profile can follow this established lifecycle pattern:

- Add a per-model `_model_multimodal_admission` record beside the existing GPU-layer/policy maps. Store the profile identity/version, calibrated headroom and supported workload ceiling that were actually used for that worker's successful load.
- Populate the record only after `worker.start()` succeeds and the worker is confirmed running, in the same success block that records selected GPU layers and policy. Do not mark an admission profile before a successful worker start.
- Preserve the record across SLEEP/WAKE. SLEEP releases resident weights but does not change the process's configured GPU-layer placement or its admission assumptions.
- Clear the record in `_unload_model()` alongside `_model_gpu_layers` and `_model_gpu_policy`. A failed stop must not clear it prematurely, because the process may still own the old model mapping.
- Expose a read-only lifecycle accessor for the manager to compare the active worker's recorded profile with each request descriptor. Avoid having the manager inspect private lifecycle dictionaries directly.
- On a ready active worker, the manager guard must compare against the recorded worker profile. On a sleeping retained worker, lifecycle wake feasibility must use the same additional headroom as the original profile; if the currently configured profile identity no longer matches, do not wake it as-is.

### Request-claim and cleanup placement

`execute_next()` increments `_active_inference_count` as soon as the scheduler returns a request, before the main `try/finally`. The per-request policy check should therefore occur inside the existing protected execution block, after request-start notification and before any model switch, lifecycle preparation, or backend generation. A policy rejection should be raised as a normal preparation-phase request error so the existing cleanup path decrements the active count, preserves queue bookkeeping, and does not mark a worker as failed or abort the model.

A policy rejection is not an inference failure. In particular, do not set `_active_model_abort_reason`, quarantine the worker, or trigger `abort_model()` merely because the request exceeds the worker's admitted multimodal envelope. The guard must distinguish its own pre-generation rejection from a genuine backend/generation failure.

### Locking and model-turn boundary

The manager's `_exclusive_inference_operation()` already waits for all active requests to drain before exclusive lifecycle operations, and the final-request cleanup establishes `_inference_transition` before sleeping/releasing the model. The first rollout does not need to use this transition to re-place workers: reject an incompatible request and leave the current batch untouched. A future automatic-replacement feature can use the existing exclusive transition mechanism, but must be designed around queued-request fairness and rechecking the descriptor after the drain.

### Implementation scope estimate

The proposed first pass remains limited to three production modules, but the lifecycle part is slightly more specific than the earlier map:

1. Media descriptor helper (pure, no file reads).
2. Manager per-request guard plus read-only lifecycle profile query.
3. Lifecycle profile persistence across successful start/SLEEP/WAKE, clearing on confirmed unload, and additive headroom passed through both fresh placement and retained-WAKE feasibility.

Focused tests should cover worker profile lifecycle (start success, failed start, SLEEP/WAKE retention, unload clearing), request rejection without model abort, and parallel active-request count cleanup. No broad test suite or runtime test is required to review this design.

**No code changed.** The current repository behavior and all P4 findings remain unchanged; image-aware admission is still a proposal awaiting explicit approval.


### Additive headroom plumbing check

The exact implementation point is now confirmed in `vramd/core/lifecycle.py`:

- `ResourceBudget` is defined in `vramd/core/budget.py` and is a mutable dataclass with separate `allocatable_vram_mb` and `allocatable_ram_mb` fields.
- `LifecycleController` already imports `dataclasses.replace`, and the existing supplementary llama.cpp admission path already uses copied budgets. The image-specific path can therefore use `replace(budget, allocatable_vram_mb=max(0, budget.allocatable_vram_mb - headroom))` without mutating the manager's shared snapshot or changing the configured runtime reserve.
- `prepare_model_for_inference()` uses the supplied budget for both retained-worker WAKE feasibility and fresh `select_model_configuration()`; the fresh path then passes that budget through `_load_with_recovery()` to `_load_model()` and its admission selector. Applying the copied budget once at the start of this method, after validating the headroom argument and before either branch, covers both paths consistently.
- A ready, already-running worker returns before the wake/fresh-placement selection. That is why the manager's per-request worker-profile guard remains mandatory; lifecycle headroom alone cannot protect ready-worker reuse.
- This proposed deduction is VRAM-only. Do not subtract it from RAM or from `available_vram_mb`, and do not alter `minimum_free_vram_mb` or `runtime_overhead_reserve_mb`. Keep the original telemetry fields and configured 512 MiB reserve intact; only the copied `allocatable_vram_mb` admission ceiling is reduced.
- The current `select_model_configuration()` and supplementary fit helper both consume the supplied `ResourceBudget`, so the same adjusted ceiling is applied to primary layer selection and supplementary fit admission. The existing fit-helper-unavailable warning-only behavior remains unchanged.

This closes the source-level question about fresh placement versus retained wake: one copied budget at the inference-preparation boundary can cover both. It does not resolve calibration of the headroom amount or authorize enabling a profile. No code or tests changed.


## First-pass image-aware admission implementation

**Approved implementation completed on `vmm-sleep-wake`.** The change is deliberately fail-closed because the current runtime evidence validates one 1280x960 JPEG fixture, not the full existing image acceptance envelope. No unvalidated image profile has been enabled.

### Production changes

- `vramd/inference/media.py`: added `ImageWorkloadDescriptor` and `describe_image_workload()`. It reads only the already-normalized scheduler metadata (count, aggregate byte size, MIME types), accepts the scheduler's normalized `(role, content)` tuple representation, and never opens, decodes or base64-encodes image payloads. It enforces the existing media count/byte/MIME limits.
- `vramd/core/lifecycle.py`: added a model-keyed multimodal profile registry, intentionally empty by default. A profile resolves only when model, non-null projector and configured llama-server file fingerprints match. Profile schema requires a versioned ID, image count/byte/MIME envelope and positive additional VRAM headroom.
- Lifecycle now accepts optional profile ID/headroom. It applies headroom using a copied `ResourceBudget` and reduces only `allocatable_vram_mb`; the original budget, `available_vram_mb`, RAM allowance, minimum-free floor and configured runtime-overhead reserve remain unchanged. The same adjusted budget flows through retained-worker WAKE feasibility and fresh placement/recovery.
- A running retained worker can only be reused for image requests when its recorded profile ID/headroom match. Successful fresh start records the profile; SLEEP/WAKE retains it; confirmed unload and shutdown clear it.
- `vramd/core/manager.py`: checks every image-bearing request before model preparation or backend generation, including ready-worker reuse. It rejects missing/stale profiles and workloads outside the validated envelope. Rejection follows normal preparation-failure cleanup and does not abort/quarantine a worker or bypass active-request accounting.
- Text-only requests continue through the existing path without an added headroom deduction.

### Deliberate current behavior

`MULTIMODAL_ADMISSION_PROFILES` is empty. Therefore **all image-bearing inference requests currently fail closed**, with an actionable explanation, until a profile is calibrated and added for the exact model/projector/server identity and supported image envelope. This is intentional; the 168 MiB observed image-path peak is not treated as a universal guarantee. No headroom value has been selected or activated from that single fixture. This also avoids silently changing existing text-only admission.

### Focused tests added (not executed here)

- `tests/test_media.py`: payload-free descriptor extraction, text-only no-op, mixed MIME/count/byte summary and malformed metadata.
- `tests/test_manager_parallel_inference.py`: an unprofiled image request fails in the preparing phase before model preparation; active-request count is restored and no model abort is requested.
- `tests/test_multimodal_admission.py`: copied VRAM-budget adjustment preserves all other budget fields, clamps at zero, rejects invalid headroom, and rejects a profile when the server binary identity changes.

No Desktop Commander, local runtime, GPU test, or local build was used. Tests have been authored but not executed in this session. A focused validation run is still required before treating the implementation as verified. The image profile registry remains empty until a separately approved calibration establishes a defensible workload envelope and headroom.


### Profile identity hardening

The implementation now binds each future profile to more than the model files:

- Model file, non-null mmproj file and llama-server binary fingerprints.
- Runtime context size, parallel slot count, thread count, GPU-offload policy and device index.
- An exact expected GPU-layer count. The lifecycle rejects a fresh/recovered placement that differs from the profile and only wakes a retained worker when the existing layer count still matches.
- Worker records retain profile ID, additional headroom and the exact GPU-layer count. The manager checks all three before ready-worker reuse.

A retained-WAKE test was added to verify that the copied budget is reduced before feasibility selection and that the original budget and worker profile record remain unchanged.

Latest implementation commits include `5ea9314` (runtime/layer binding), `c024da2` and `e473571` (recovery/load placement verification), `d6f5cf6` (ready-worker profile check), `9a02152` (profile identity tests), and `fe15452` (retained-WAKE headroom test). These are source/test changes only; none have been run locally in this session.


### Final profile-scope hardening

Profile identity also includes the effective resource policy: maximum VRAM, minimum-free floor, runtime-overhead reserve, automatic-budget/overcommit flags, GPU enablement, device index, GPU-offload policy, context size, parallel slots and threads. The profile must declare an exact GPU-layer target; both fresh/recovered placement and retained WAKE are checked against it. This prevents a calibrated image envelope from silently carrying across a materially different memory policy or placement.

The manager's image error now identifies the llama-server binary identity rather than implying that only the server executable captures every linked runtime dependency. The registry remains empty, so this is validation infrastructure only, not a newly enabled image profile.

Latest source/test commits after the initial implementation include `9b39f25` (effective VRAM policy identity), `97e4012` (identity test coverage), and the previous exact-layer / retained-WAKE commits. Tests remain authored but unexecuted; no local machine calls were made.


Profile validation was tightened once more: the identity also includes the configured fit-helper binary (when present) and estimator safety multiplier. The lifecycle independently revalidates the profile at its preparation boundary, and the manager revalidates it again immediately before reusing an already-ready worker. This closes the gap between the initial request check and the actual worker operation.

## Follow-up: post-validation checkpoint and admission source review (2026-12-12)

### Validation checkpoint

- User pulled betterVRAMd commit `bc731c3ed7f4d0b3ec8b54df112bdd67b103038a`.
- Focused validation completed after that pull:
  `tests/test_media.py`,
  `tests/test_multimodal_admission.py`,
  `tests/test_manager_parallel_inference.py`,
  `tests/test_sleep_wake_lifecycle.py`: **69 passed in 0.59s**.
- The commit also corrects fit-helper warning propagation: successful estimates now retain fit-helper diagnostics without duplicating warnings from the unavailable-estimate path.
- This supersedes the earlier implementation notes above that say the focused tests were authored but not executed. No broad suite, build, Commander call, GPU run or inference run was part of this checkpoint.

### Source-level admission review

Reviewed current `vmm-sleep-wake` source for `vramd/inference/media.py`, `vramd/core/manager.py`, `vramd/core/lifecycle.py`, and the focused multimodal-admission tests.

- `VRAMDManager.execute_next()`: image descriptor/profile checks occur inside the claimed request's protected execution block, before acquiring the model-operation lock for model preparation or reaching backend generation. Missing/stale profiles and workloads outside the profile envelope fail as preparation errors. The existing `finally` path releases request cancellation state and decrements active inference accounting. These pre-generation failures do not set the model abort reason; worker abort/quarantine is reserved for failures after generation has begun or unsafe cleanup.
- Ready-worker reuse is guarded separately: the manager re-resolves the profile and compares its ID, headroom and GPU-layer target, then checks the lifecycle's recorded worker profile. A worker started without the matching profile is rejected for image use.
- `LifecycleController.prepare_model_for_inference()`: validates the profile again at the lifecycle boundary, applies headroom to a copied `ResourceBudget`, and checks the exact GPU-layer target. The adjusted budget is used for retained-worker WAKE feasibility and fresh/recovery placement. The original budget, RAM allowance, available-VRAM telemetry, configured minimum-free floor and configured runtime reserve are not modified.
- Successful worker start records the profile; SLEEP/WAKE retains it; confirmed unload and successful shutdown clear it. A failed stop does not clear the record before worker teardown is confirmed.
- `vramd/inference/llama_cpp.py`: image payload loading rechecks size, MIME type and SHA-256 against normalized scheduler metadata before passing the image onward.
- Focused tests cover copied-budget behavior, profile identity invalidation, retained-WAKE headroom, worker/profile lifecycle and request rejection/accounting. The 69-test checkpoint above passed.

### Identity-fingerprint qualification

`LifecycleController._file_fingerprint()` currently identifies files by resolved path, size and `mtime_ns`. This is an efficient stat-based change detector, not a cryptographic content identity: a same-size replacement with preserved modification time could evade it. This is a qualification to the strength of the profile identity guarantee, not an observed admission bypass in the reviewed workflow. Do not add full multi-gigabyte model hashing to every request. If stronger identity is required, use a cached verified digest or an immutable/versioned artifact identity and define its invalidation lifecycle.

### Disposition and remaining work

- No functional admission-ordering, worker-reuse, request-accounting or SLEEP/WAKE lifecycle defect was identified in this source review.
- The multimodal profile registry remains empty by design. All image-bearing inference remains fail-closed until a supported workload envelope and headroom are calibrated and explicitly approved.
- Keep the configured 512 MiB runtime reserve and all admission policy unchanged.
- Hardware validation and CUDA/NVML reconciliation remain complete for the tested GTX 1050 / WSL / driver setup; do not repeat those measurements absent new contradictory evidence.
- The exact-text `.` symptom remains not reproduced in the two later exact-output runs and has no captured anomalous raw SSE payload. Keep it separate from VRAM admission; disposition it explicitly rather than claiming a root cause.
- Next substantive work: decide whether the stat-based profile fingerprint is acceptable for the initial fail-closed calibration workflow; then define a calibration matrix for the supported image envelope. No profile should be enabled from the single 1280x960 JPEG observation.


## Follow-up: image workload metadata and calibration boundary (2026-12-12)

### Source trace

Reviewed the image ingestion paths in `vramd/api/server.py` and the shared representation in `vramd/inference/media.py`.

- Inline image messages are base64-decoded, staged to a bounded local file, passed through `load_image()`, and converted to the path-only message part before the request reaches the manager.
- Conversation attachment uploads are decoded by `_decode_attachment_data_url()` and constructed directly as an `ImageInput`; they do not pass through `load_image()`.
- Both paths produce an `ImageInput`, whose `to_message_part()` currently carries only path, MIME type, byte size and SHA-256. The manager's descriptor consequently has no pixel dimensions.
- This identifies a common metadata boundary: dimensions could be derived once when an `ImageInput` is validated/constructed, then included in its normalized message metadata. The manager could continue to read only metadata and would not need to open, decode or base64-encode the image during admission.
- Any dimension parser must correctly handle JPEG, PNG and all accepted WebP variants, reject malformed or ambiguous headers, account for orientation where relevant, and remain bounded by the existing per-image byte limit. A superficial signature-only or single-WebP-variant parser would not be sufficient. The backend's existing size/MIME/SHA-256 integrity check should remain authoritative for payload identity.

### Calibration disposition

- The only hardware image observation remains one 1280x960 JPEG fixture (462 KiB), at the tested model/runtime identity and 20/33 GPU layers. It does not characterize different pixel dimensions, formats, multiple images, or the full 16 MiB request envelope.
- Byte size and MIME type alone are not a safe proxy for decoded image dimensions. A profile bounded only by those fields could admit a much larger pixel workload with a similar compressed size.
- Do not add a profile or choose a generic headroom value from the single observation. Keep the profile registry empty and image requests fail-closed.
- Before a calibration profile can be defined, the workload descriptor needs a trustworthy pixel-dimension bound (or equivalent validated decoded-pixel ceiling), and the profile schema/guard must enforce that bound. Calibration can then be explicitly scoped to a narrow supported envelope rather than claiming support for every currently accepted image.
- This was a source/documentation investigation only. No application code, tests, GPU settings, reserve, admission policy, or profile registry changed.


## Follow-up: pixel-aware image admission metadata (2026-12-12)

### Implementation

The shared image representation now extracts encoded pixel dimensions at ingestion:

- `ImageInput` captures `width` and `height` for PNG (IHDR), JPEG (SOF frame headers), and WebP (VP8X, VP8L, and VP8 frame headers), without decoding pixel data.
- `to_message_part()` carries dimensions with the existing path, MIME type, byte size and SHA-256 metadata. Both inline chat uploads and conversation attachment uploads converge on this representation.
- Normalized message validation and `describe_image_workload()` require valid positive dimensions. The descriptor reports the largest per-image pixel count and aggregate pixels while remaining payload-free.
- The backend rechecks width and height alongside MIME type, byte size and SHA-256 before encoding the image for llama.cpp.
- Multimodal profiles now require positive `max_pixels_per_image` and `max_total_pixels` ceilings. The manager rejects a request that exceeds either ceiling, as well as the existing count, byte and MIME constraints.

### Validation status and qualifications

- Focused tests were updated/added for PNG, JPEG and WebP dimension extraction, metadata propagation, payload-free pixel aggregation, and rejection of profiles without pixel ceilings. The unprofiled-manager fixture now includes valid dimensions so it continues to exercise the intended missing-profile rejection.
- Tests have **not** been run in this session. No local environment, build, Commander, GPU, or inference activity was used. The user should run the focused media/admission/manager/lifecycle tests after pulling.
- The format readers inspect bounded headers only. They do not decode images. JPEG dimensions are the encoded frame dimensions; orientation metadata does not change pixel count. WebP extended/lossless/lossy headers are handled.
- This is not a calibration result and does not establish a safe pixel ceiling or VRAM headroom. The profile registry remains empty; image inference remains fail-closed. No 512 MiB reserve or other admission policy was changed.


### Additional conservative format boundary

The dimension metadata reader also detects APNG animation-control chunks and the WebP extended-header animation flag. Animated PNG and WebP inputs are rejected at ingestion rather than being represented by a single canvas dimension that could understate frame-related work. Static PNG, JPEG, and static WebP remain eligible for a future explicitly calibrated profile. This is a conservative input-validation restriction, not evidence that animated formats caused the earlier VRAM peak.


## Follow-up: pixel-aware admission validation and WebUI test count correction (2026-12-12)

- User-reported focused Python validation: **294 passed in 113.57s** across media, multimodal admission, manager parallel inference, sleep/wake lifecycle, API server, and conversation API tests.
- User-reported full JavaScript run: **103 passed, 1 failed, 104 total**. The sole failure was `tests/test_confirmation_dialog.js`: the reusable-dialog source audit expected 11 call sites but found 12.
- Source inspection confirmed 12 actual `betterVRAMdConfirmation.confirm()` call sites in `vramd/web/app.js` (Library deletion, plugin removal, conversation branching, two conversation deletion handlers, worker recovery, unload-all, application close, model unregister, model switch, model unload, and model removal). No native `window.confirm()` call was found by the test.
- Corrected the stale test description and both expected call-site counts from 11 to 12. This changes only the source-audit expectation; no WebUI behavior changed.
- The JavaScript suite has **not yet been rerun** after this correction. Await the user's next `node --test tests/*.js` result.
- No GPU, inference, build, Commander, config, profile registry, reserve, or admission-policy changes were made. The multimodal profile registry remains empty; no calibrated image headroom is enabled.


## Follow-up: full Python suite compatibility cleanup (2026-12-12)

- User-reported full Python suite before cleanup: **1,067 passed, 15 failed in 135.89s**.
- Failure classification:
  - Two CLI help assertions expected more explicit wording. Updated registration help to state that registration does not load model weights, and clarified the unregister positional argument.
  - Six attachment tests used a synthetic PNG fixture with no IHDR chunk length or dimensions. Repaired the fixture to encode a valid 1×1 IHDR for the new dimension parser.
  - Two manager delegation tests exposed an avoidable API-call compatibility regression: `VRAMDManager.register_model()` always forwarded optional `mmproj_path=None` and `progress_callback=None`. It now forwards only options explicitly supplied, preserving the previous lifecycle call signature when defaults are used.
  - One startup metadata test patched `inspect_model`, while startup now deliberately calls `inspect_model_with_status` to distinguish persisted metadata reuse. Updated the test to patch the active startup hook.
  - Two mock-runtime projector tests assumed the pre-startup-inspection behavior. Updated the removal expectation to the explicit `none` compatibility state, and changed the cache test to assert that list refreshes perform no new inspection after startup preparation.
  - One projector lifecycle unit fixture supplied `object()` instead of a metadata inspector, although projector reassociation now verifies model metadata. Supplied a minimal inspector stub.
  - One scheduler snapshot fixture omitted the now-required image width and height. Added valid 1×1 dimensions.
- The CLI wording and manager optional-argument forwarding were implementation changes. The remaining changes above update test fixtures or expectations to the current metadata/startup contracts.
- These corrections have **not yet been validated by a rerun**. Await the user's next full Python suite result.
- No GPU, inference, build, Commander, config, model profile, VRAM reserve, or admission-policy changes were made. The multimodal profile registry remains empty.


## Follow-up: full-suite green and initial calibration design (2026-12-12)

### Validation checkpoint

User pulled betterVRAMd through `ab77d191f6604dc0ada1ef02dfb96c992d6fc8c4` and reported the complete suites:

- Python: **1,082 passed in 134.56s**.
- JavaScript: **104 passed, 0 failed** in 1.35s.
- Combined: **1,186 passed, 0 failed**.

This validates the pixel-aware metadata implementation and the compatibility/test corrections in the pulled tree. It does not validate a hardware reserve margin or calibrate an image profile. No GPU, build, model-load, inference, or Desktop Commander activity was part of this checkpoint.

### Profile fingerprint disposition

Reviewed `LifecycleController.resolve_multimodal_admission_profile()` alongside the persisted registration inspection flow:

- Runtime profile resolution currently compares resolved path, file size, and `mtime_ns` for the model, projector, llama-server, and optional fit-helper. This is a fast stat-based change detector, not cryptographic content identity.
- Model registration already computes and persists SHA-256 values for the model and projector. The verified-inspection flow reuses persisted records when their stat signature remains unchanged, and hashes again when the stat signature changes.
- A same-size replacement with a preserved modification time could evade both stat comparisons. This is a narrow filesystem-integrity limitation, not an observed admission bypass.
- Do not hash multi-gigabyte model files on every inference request. For the initial local calibration workflow, retain the stat-based runtime fingerprint and record the verified model/projector SHA-256 values, paths, sizes, and modification times in the calibration evidence. Verify those hashes when preparing/approving the calibration record, not on every request.
- This is an operational qualification, not a claim that the current runtime resolver enforces the hashes. If profiles later need to be portable across less-trusted or mutable storage, add an explicit cached/immutable artifact identity and invalidation lifecycle before relying on content identity as a security boundary.

### Proposed calibration matrix

The current profile registry remains empty. Calibration must be scoped to a deliberately narrow envelope and the exact runtime identity; it must not be extrapolated from the single existing JPEG observation.

**Identity held constant for one calibration series**

- Exact model GGUF and matching mmproj GGUF, including verified SHA-256 and file fingerprints.
- Exact llama-server and optional fit-helper binaries.
- Effective context size, parallel slots, threads, GPU-offload policy, device index, GPU enablement, estimator safety multiplier, and all effective VRAM policy values.
- Exact GPU-layer target. A change to any identity input invalidates the profile.
- Record the actual build/library identity and compile-time CUDA switches from the approved validation environment. Do not infer the runtime binary from the Git branch alone.

**Workload dimensions to cover**

| Dimension | Required boundary coverage |
|---|---|
| Format | Static JPEG, PNG, and WebP separately; animated PNG/WebP remain rejected |
| Pixel dimensions | One image at the proposed per-image pixel ceiling |
| Aggregate pixels | Multiple images whose combined pixels reach the proposed total-pixel ceiling |
| Count | One image and the proposed maximum image count |
| Encoded bytes | A representative high-byte case and the proposed aggregate byte ceiling |
| Mixed workload | Mixed supported formats and dimensions in one request |
| Repetition | Repeated requests at the same envelope, including the manager-controlled SLEEP/WAKE path |

The existing API limits (4 images, 8 MiB per image, 16 MiB combined) are input limits, not automatically supported calibration limits. The profile may declare smaller count, byte, or pixel ceilings. Pixel count and compressed byte size must be treated as independent dimensions; do not substitute a generic bytes-per-pixel formula.

**Measurement and acceptance for each boundary case**

1. Use the same model/runtime identity and exact GPU-layer target throughout the series.
2. Capture synchronized CUDA phase samples, including MTMD encode and output-bearing decode batches, with timestamped NVML device/process samples and PCI identity for correlation.
3. Record the admission estimate, actual GPU-layer placement, image descriptor, minimum observed CUDA free memory, corresponding NVML readings, and any warnings/errors.
4. Require every successful run to retain at least the configured **512 MiB CUDA free-VRAM reserve** at the observed peak. A run that falls below the reserve fails that candidate profile, even if NVML's separate device-wide reading appears to retain more free memory.
5. Repeat boundary cases sufficiently to establish a stable peak; use at least three successful repetitions as the initial repeatability check. If peaks vary materially, expand the sample rather than averaging away the maximum.
6. Confirm the manager-controlled SLEEP/WAKE path still works and that request admission/accounting returns to idle after each case.

**Profile derivation**

- First choose a GPU-layer target that can satisfy the reserve for the proposed worst-case image envelope. The already measured 20/33 image run reached 427.95 MiB CUDA free, so 20/33 is not an acceptable image-profile target under the unchanged 512 MiB reserve.
- Derive the profile's additional admission headroom from the worst observed gap between the existing admission estimate and the synchronized measured peak across the complete supported envelope, then add a separately justified repeatability margin. Do not use the 168 MiB difference between the observed text and image plateaus as a universal image cost.
- Set `max_images`, `max_total_bytes`, `max_pixels_per_image`, `max_total_pixels`, and `mime_types` no wider than the cases actually validated.
- Keep the profile disabled if any supported boundary case breaches the reserve, if the peak is not repeatable, or if the exact runtime identity cannot be established.

### Current disposition

- Full Python and JavaScript suites are green.
- Stat-based identity is acceptable as a documented operational fingerprint for the initial local, fail-closed calibration workflow; it is not cryptographic identity enforcement.
- Calibration matrix is defined as a proposal. No new calibration run has been performed or authorized by this documentation.
- The multimodal profile registry remains empty; image-bearing inference remains fail-closed.
- The 512 MiB reserve, existing admission policy, local configuration, model files, and llama.cpp build remain unchanged.


### Additional calibration identity gap: physical GPU

A further identity check found that the current multimodal profile binds `device_index` and effective VRAM policy, but does **not** bind the physical GPU identity. The existing `GPUMemorySnapshot` exposes device name and total VRAM, but not NVML UUID or PCI bus ID. Device index alone is not sufficient: a different GPU can occupy the same index, and a calibration must not silently transfer to it.

Before enabling any profile, extend the profile identity and its tests to include a stable physical-device identity obtained from NVML, preferably UUID plus PCI bus ID, with device name and total VRAM as corroborating fields. Keep the configured logical device index as a separate field. Where the CUDA backend exposes a virtual-device suffix, preserve the logical CUDA identity separately and correlate its physical PCI identity to NVML. A missing or unavailable identity must make the profile unresolved (fail-closed), not fall back to device index alone.

Also record the NVIDIA driver version and the CUDA/llama.cpp build identity in the calibration evidence. Decide whether driver version is a strict profile identity input or a documented compatibility boundary before profile activation. No hardware query or source change was performed for this finding.


## Follow-up: physical GPU identity binding for multimodal profiles (2026-12-12)

### Implementation

- `GPUMonitor.get_device_identity()` now obtains the physical GPU UUID, PCI bus ID, device name, and total VRAM bytes from the already-initialized NVML handle. UUID and PCI bus ID are mandatory; missing or malformed identity raises rather than silently degrading to a device index.
- NVML byte strings are decoded and trailing NUL terminators removed. Device name and total memory are included as corroborating identity fields.
- `VRAMDManager` supplies the same GPU monitor identity provider to its `LifecycleController` after monitor construction. This binds profile resolution to the physical device used for memory budgeting, not to an independently selected NVML handle.
- `LifecycleController.resolve_multimodal_admission_profile()` now requires a callable provider and a complete identity containing UUID, PCI bus ID, device name, and positive total VRAM bytes. The exact physical identity is part of the profile identity alongside the existing logical `device_index` runtime setting.
- Missing provider, unavailable NVML identity, invalid fields, or a different physical GPU causes profile resolution to return `None`. There is no fallback to device index alone. This affects image-profile eligibility only; text-only admission is unchanged.

### Focused test coverage added

- `tests/test_gpu_monitor.py`: NVML identity fields are normalized and returned; unavailable UUID raises instead of returning a partial identity.
- `tests/test_multimodal_admission.py`: matching physical identity resolves; a different UUID/PCI/device/capacity does not; a missing provider fails closed.
- User-reported focused physical-GPU/profile validation: **7 passed**. The later driver-version addition has its own 8-test checkpoint below. The source changes themselves were made through GitHub updates; no local GPU query, model load, inference, build, or Desktop Commander call was performed.

### Remaining identity qualification

- Logical device index and physical UUID/PCI bus ID are now both represented. Device name and total VRAM are corroborating fields, not substitutes for UUID/PCI.
- NVIDIA driver version and exact CUDA/llama.cpp build/library identity remain calibration-evidence requirements. Driver-version strictness has not yet been decided; no profile is enabled.
- The multimodal profile registry remains empty, image-bearing inference remains fail-closed, and the configured 512 MiB reserve and all admission policy remain unchanged.


## Follow-up: NVIDIA driver version as strict calibration identity (2026-12-12)

### Decision

The NVIDIA driver version is now a **strict profile identity input**, not merely supporting evidence. Driver changes can alter CUDA behavior, memory allocation, and runtime compatibility; a profile calibrated under one driver must not silently carry over to another. This is intentionally conservative for the initial local profile.

### Implementation

- `GPUMonitor.get_device_identity()` now also reads `nvmlSystemGetDriverVersion()` and returns the normalized driver version.
- Driver version is mandatory alongside GPU UUID, PCI bus ID, device name, and total VRAM. NVML failure or an empty driver string raises, so profile resolution fails closed.
- Lifecycle profile identity now includes the exact driver version. A different driver version invalidates the profile even when the physical GPU is unchanged.
- Focused tests cover driver version extraction, rejection of a profile under a different driver, and fail-closed behavior when the driver-version query is unavailable.
- Driver version is obtained from the same initialized NVML context as physical GPU identity. No shell command, GPU load, or inference is needed.

### llama.cpp/CUDA build identity decision

The exact inference executable build must also be treated as a strict calibration identity, not inferred from a branch name or a human-readable version string alone:

- Calibration evidence must record the resolved `llama-server` executable path, SHA-256, file size, and `mtime_ns`.
- Capture the executable's own version/build output during the controlled calibration preparation step, together with the llama.cpp commit, CUDA toolkit/build version, CUDA architectures enabled, compiler/toolchain, and linked CUDA runtime/library identity where available.
- The executable SHA-256 is the authoritative build-artifact identity. Version output and build configuration are corroborating provenance because version strings can be reused or omit local patches.
- Runtime profile resolution currently binds the executable using resolved path, size, and `mtime_ns`, not a per-request SHA-256. Do not hash the binary on every image request. Before any profile is enabled, the calibration record's SHA-256 must be verified against the exact executable used for the run, and the executable must remain controlled/immutable for that profile. A future general-purpose profile store should add a cached verified artifact digest with explicit invalidation on executable replacement/restart.
- The llama.cpp commit alone is insufficient: local patches, compiler flags, CUDA architecture targets, and linked libraries can change behavior without changing the commit.

### Current state

- User-reported focused NVML/profile validation after this change: **8 passed in 0.49s**.
- NVIDIA driver version is now a strict profile identity input.
- llama.cpp/CUDA build provenance and executable SHA-256 are mandatory calibration evidence; current runtime resolver still uses the documented stat-based executable fingerprint, so the profile must not be activated unless the calibration artifact has been independently verified and the binary remains unchanged.
- No CUDA build identity has been queried and no executable was run.
- Multimodal profile registry remains empty; image-bearing inference remains fail-closed. The configured 512 MiB reserve and all admission policy remain unchanged.

### Calibration capture CLI output fix — 2026-12-13

- The first full-format runner preflight prepared all four fixture files and the build manifest, then stopped during evidence capture with `KeyError: 'gpu'`.
- Root cause: `handle_capture` wrote the evidence successfully, then attempted to print the GPU UUID from a nonexistent top-level `evidence["gpu"]`. The sealed evidence schema stores this at `evidence["identity"]["gpu"]`.
- Fixed the output lookup in `vramd/cli/calibration.py` (commit `288913e95fc3e16157b61704be8b8aa10c9fed1d`) and added a regression test in `tests/test_calibration_cli.py` (commit `9f52ced7997753670f31e26a2df9d178ed3d7456`).
- The capture writes the evidence file before the faulty print statement, so the prior session's evidence file may already exist and be valid. It was not verified because the command exited before the separate verify step. Preserve that session directory; the next runner invocation creates a new timestamped session and will recapture and verify.
- A second occurrence of the same stale schema assumption existed in `handle_run` when constructing the CUDA diagnostic collector. It now reads `evidence["identity"]["gpu"]["pci_bus_id"]`; the run-test fixture was corrected to match the actual sealed evidence shape (source commit `81d5fc8d09382c628c47720d622b52179c1c7e26`, test commit `61688100a661a7a148730bb21f854f387dad9660`). Both capture reporting and the subsequent image-run path are now aligned with the evidence schema.
- This was a CLI evidence-schema lookup bug, not a CUDA, model, projector, Pillow, or image-format failure. No model was loaded, no image inference ran, and no production profile or 512 MiB reserve setting changed.
- Regression test has been added but has not yet been executed locally. Do not treat the CLI fix as test-verified until the focused calibration tests run.
- The first focused test run after the code fix reported 13 passed and 2 failed. Inspection showed both failures were incomplete test fixtures: the run fixture omitted `identity.gpu.pci_bus_id`, and the capture fixture omitted runtime settings consumed by `_runtime_inputs`. The implementation's nested PCI lookup matches the evidence schema. Both fixtures are corrected in test commit `6d03f53903463d39b82d70d6b97bd801ec833b12`; rerun focused tests before resuming the calibration runner.
- A follow-up focused run still had 1 failure (14 passed): the prior fixture correction matched the capture test's identity, not the separate run test's `profile["identity"]`. The run fixture now explicitly includes `identity.gpu.pci_bus_id` (`2bc8592462f4d0042dd9321f0720e74da4fe44fc`). This is test data only; no production code changed in this correction.

### Calibration runner placement correction

- The first 16-layer JPEG calibration attempt stopped before model load and before any CUDA/NVML samples. The runtime rejected it because calibration supplied the candidate's exact `gpu_layers`, but lifecycle admission still asked the automatic selector to choose a placement; the independently selected layer count did not match the candidate.
- `LifecycleController.select_model_configuration` now accepts an internal exact-layer target. For calibration candidates it estimates that exact placement directly, applies the same RAM/VRAM and llama.cpp admission checks, and rejects it if infeasible. The exact target is carried through normal load and recovery paths, including retained-worker wake checks. GPU-unavailable conditions remain fail-closed.
- This does not bypass the 512 MiB reserve, alter the production profile registry, or change ordinary `auto`/ `max`/ ratio selection when no exact target is supplied.
- Added a focused unit test proving an exact 16-layer candidate bypasses automatic placement selection.
- Code commits: `e27ed5a`, `c9ed3c6`; test commit: `54a23d4`.
- Next step: run the focused multimodal-admission and lifecycle tests before retrying the image matrix. No GPU inference should be retried until those tests pass.
- Follow-up review found the exact target also needed to be forwarded into the normal `_load_with_recovery` call (not only the legacy wake-failure recovery path). That propagation is now fixed in `c9f722e`. The focused test estimator fixture was completed with its context/parallel/safety settings in `c7c2df7`.
