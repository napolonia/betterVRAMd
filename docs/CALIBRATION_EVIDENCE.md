# Multimodal calibration evidence

The calibration evidence workflow binds one proposed image-admission envelope to the exact local model, projector, llama-server executable, llama.cpp source/build, CUDA environment, physical GPU, driver and runtime settings.

It is deliberately separate from inference. It is not called by model loading or request admission.

## Commands

Capture an evidence record:

```bash
.venv/bin/python -m vramd calibration capture MODEL_NAME \
  --gpu-layers 20 \
  --llama-source ~/llama.cpp \
  --build-manifest ~/llama.cpp/build-cuda/bettervramd-build-manifest.json \
  --output ~/bettervramd-calibration/MODEL_NAME-evidence.json
```

If a candidate profile envelope has already been defined, add `--profile-spec PATH`. The candidate is recorded for comparison only. Capturing evidence never registers or enables a profile.

Verify the same evidence later:

```bash
.venv/bin/python -m vramd calibration verify \
  ~/bettervramd-calibration/MODEL_NAME-evidence.json \
  --gpu-layers 20 \
  --llama-source ~/llama.cpp \
  --build-manifest ~/llama.cpp/build-cuda/bettervramd-build-manifest.json
```

Pass the same `--profile-spec` path to verification if one was supplied during capture. The source and manifest paths are explicit on both commands so verification does not trust paths supplied only by the evidence file.

## What capture and verification do

- Resolve and SHA-256 hash the exact configured `llama-server`, recording its path, size, `mtime_ns`, and its own `--version` output. The executable is run only for this explicit version query.
- Hash the registered model and projector and compare those hashes with their persisted registration inspection records. A stale record, including a same-size replacement that preserved `mtime_ns`, fails closed.
- Record the optional configured fit-parameter helper file identity.
- Record llama.cpp source root, commit, tracked dirty diff digest, untracked source paths and content digest, and submodule status. The source state and untracked content are sampled again after hashing; capture fails if the tree changes during that window.
- Hash and validate the supplied build manifest, its CMake cache, optional `compile_commands.json`, and any linked CUDA library files whose paths and SHA-256 values are supplied.
- Record NVML physical GPU UUID, PCI bus ID, name, VRAM capacity, and exact NVIDIA driver version.
- Record the effective context, parallelism, threads, GPU policy/device, VRAM limits/reserves, overcommit/budget flags, estimator multiplier, and exact GPU-layer target.
- Optionally record a proposed profile envelope and its file identity.

No model worker is loaded, no inference is run, no llama.cpp build is started, and no VRAM reserve or admission setting is changed. The CLI starts the normal manager/monitor lifecycle to obtain the existing NVML identity provider.

SHA-256 work on large model/projector files happens only during explicit capture/verification. It is never added to the per-request admission path.

## Worker launch overrides and effective runtime identity

Evidence capture currently records the manager's effective configuration object. Per-load options such as `model load --context 6144` are applied to the worker launch and do not necessarily mutate the manager's global `context_size` setting. Therefore, a worker can legitimately be running with context 6,144 while `config show --json` reports the manager default of 2,048.

The calibration verifier must not treat those two values as interchangeable. The retained-worker implementation now reads the effective configuration from the existing worker for `calibration run`, verifies its actual GPU-layer placement, and binds the one-use capability to the worker PID. It refuses to replace the retained worker, blocks concurrent manager lifecycle operations, returns the same worker to sleep after success, and quarantines/preserves it if wake or cleanup is uncertain. The run record requires matching before/after PID and a sleeping final state.

These changes are source-implemented but have not been software-tested. The previous shell attempt failed before image inference because it compared manager-global context 2,048 with worker-effective context 6,144. No managed image inference has yet occurred. Do not retry until focused software validation is later authorized.

The 2026-12-13 P4 candidate matrix used 16 GPU layers and context 6,144. Its evidence SHA-256 is `9cba7022cc750eb8a867154e14a429557605b0b8c59edf3cc7b8ff7d46de24ad`; the corresponding 15-run matrix is documented in [P4_CALIBRATION_RESULTS.md](P4_CALIBRATION_RESULTS.md). This evidence describes that calibration identity, but it does not prove that a later worker was launched with matching effective settings. The retained-worker verifier now checks that match at run time without weakening identity checks.

## Build manifest

Create a JSON manifest from the exact build directory used to produce the configured executable. Do not copy values from a different build or infer them from the branch name. At minimum it must contain:

```json
{
  "schema_version": 1,
  "build_directory": "/absolute/path/to/llama.cpp/build-cuda",
  "cmake_generator": "Unix Makefiles",
  "cmake_build_type": "Release",
  "cmake_cache_path": "/absolute/path/to/llama.cpp/build-cuda/CMakeCache.txt",
  "cmake_cache_sha256": "REPLACE_WITH_SHA256_OF_CMAKECACHE",
  "cuda_toolkit_version": "12.6",
  "cuda_runtime": "libcudart.so.12",
  "linked_cuda_libraries": [
    {
      "name": "libcublas.so.12",
      "path": "/absolute/path/to/libcublas.so.12",
      "version": "12.x",
      "sha256": "REPLACE_WITH_SHA256_OF_LIBRARY"
    }
  ],
  "cuda_architectures": ["61"],
  "compiler": "/usr/bin/g++-13",
  "compiler_version": "13.x",
  "compile_definitions": {
    "GGML_CUDA_NO_VMM": "OFF",
    "GGML_CUDA_NO_POOL_VMM": "OFF"
  },
  "compile_commands_path": "/absolute/path/to/llama.cpp/build-cuda/compile_commands.json"
}
```

Replace every example value with the actual build's value. The `CMakeCache.txt` digest is mandatory and checked against the file. The two CUDA VMM/pool switches must both be stated explicitly. `compile_commands_path` is optional when that file was not generated.

For linked CUDA libraries, prefer objects containing `name`, absolute `path`, `version` where known, and `sha256`. Each supplied library path and digest is checked. A plain string library entry is accepted only when a file identity is unavailable; it records the name but cannot independently verify the library binary.

The manifest itself is hashed and embedded in the evidence. It is a build-provenance input supplied by the operator, not something the application guesses from the executable.

## Optional profile candidate

A profile-spec JSON file contains a proposed admission envelope. All limits must be positive, and `gpu_layers` must match the capture command. The candidate is evidence context only; capturing or verifying evidence does not itself activate a profile.

## Integrity and diagnostic activation boundary

The evidence file includes an `evidence_sha256` checksum over its canonical JSON content. This detects accidental corruption and provides a stable record identifier; it is **not a digital signature** and does not authenticate who created or approved the file.

The verification command re-hashes the current executable, model, projector, fit helper, CMake cache, supplied linked libraries and manifest, then compares source, GPU, driver and runtime inputs. A successful verification means the current inputs match that captured record at verification time.

Evidence capture/verify/run/activate remains a diagnostic and recovery workflow. `calibration activate` can explicitly verify and store a previously captured profile in a model's registry entry, but normal registration does not require evidence-file import and the WebUI/API do not expose an import action.

Normal model setup is handled by the shared manager workflow: registration attempts one bounded managed image probe when the manager is idle and the physical GPU/CUDA/NVML diagnostics are available. The resulting experimental profile and probe summary are stored directly in that model's existing registry entry. If setup cannot run, the model remains pending/failed and Manage offers a Calibrate action. Ordinary image requests reuse the saved profile; they do not capture evidence or recalibrate per request.

The runtime multimodal profile resolver remains stat-based for fast request handling. It checks the saved profile against the current model/projector/server/GPU/driver/runtime identity without hashing large artifacts on every request. An identity mismatch marks only that model stale and preserves its saved profile.

The 2026-12-13 16-layer / 6,144-context P4 workload matrix retained at least 512 MiB CUDA free in all 543 observed samples. That matrix remains historical evidence for its exact identity and was not rerun for automatic setup. The current automatic setup performs a separate single managed probe and marks its profile experimental; it does not claim the P4 matrix's repeatability.
