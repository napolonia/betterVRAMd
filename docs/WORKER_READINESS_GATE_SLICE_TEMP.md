# Worker Readiness Gate

**Status:** Corrected; awaiting user validation  
**Branch:** `vmm-sleep-wake`  
**Date:** 2026-12-18

## Goal

Do not dispatch inference to a Worker merely because its process object exists or its logical model state says awake. The Worker must be demonstrably alive, awake, healthy, and connected to a ready backend.

## Changes

- Added `WorkerProcess.is_ready_for_inference()`. It requires a tracked live process, running state, non-quarantined Worker, awake model state, and a backend that reports ready.
- Added a final manager-side readiness gate after model preparation and Worker refresh. An unready Worker blocks dispatch.
- Native model-turn dispatch also uses the explicit Worker readiness check.
- **Corrected retained-worker wake ordering:** do not probe IPC readiness while a Worker is asleep. Sleep 2.0 can leave the backend readiness probe unavailable until WAKE is issued. The previous check incorrectly marked the sleeping Worker unhealthy, unloaded it, and started a replacement before attempting WAKE. Sleeping Workers now enter the normal wake path first; the final manager readiness gate validates the awake Worker before inference.
- **Corrected Tool-turn Sleep acknowledgement:** `WorkerProcess.sleep_model()` signals success through its state transition and returns `None`. The Manager previously treated that return value as failure and emitted a false warning even though the Worker had entered `sleeping`. The Manager now verifies the resulting Worker state.

 - **Corrected GPU-backed retained wake selection:** the previous path re-ran GPU-layer selection against the post-sleep resource snapshot and only sent WAKE if the new estimate reproduced the original layer count. If the estimate differed or became infeasible, control fell through to the unload path and a fresh worker was started. This violated the retained Sleep/Wake contract. When runtime settings and GPU policy still match, the retained worker's launch-time layer placement is now authoritative and the lifecycle sends WAKE directly. Replacement remains a recovery path only when WAKE itself fails. A multimodal admission profile still verifies the retained layer count against its validated profile.

## Regression coverage added

- A sleeping retained Worker whose backend readiness probe returns false is woken without probing readiness first or replacing the process.
- A successful Tool-turn lease release that leaves the Worker asleep does not emit the false "Could not sleep model" warning.

- **Corrected retained-limit enforcement during lease release:** `LifecycleController._enforce_retained_worker_limit()` takes no model-name argument. The Manager now calls it with the correct bound-method signature after confirming Sleep 2.0 completed. The lease-release regression test supplies the same no-argument contract and asserts enforcement runs exactly once.

## Validation

User WSL validation is pending. No claim of passing tests until run in that environment.

## Scope

The readiness guarantee applies to CPU-only and GPU-backed models through the shared Worker lifecycle and inference dispatch boundary. This correction preserves the retained process across Sleep/Wake; it does not change model placement or Sleep 2.0 memory behaviour.

## Retained CPU-only worker reuse with automatic inference policy

A retained worker launched with explicit GPU policy `off` and zero GPU layers is a valid placement for an inference request using policy `auto`. The automatic request policy is permissive and must wake the already-admitted worker rather than replacing it. Explicit non-`auto` policy changes remain strict and may rebuild the worker. Regression coverage: `test_auto_policy_wakes_retained_cpu_only_worker`.

## Chat inference uses retained model launch settings

When Chat prepares a registered model that already has a healthy retained Worker, inference preparation now uses that Worker's launch configuration (GPU offload policy, context size, parallel request capacity, and threads). Application-wide configuration remains the fallback when no healthy retained Worker exists. This prevents selecting a model in Chat from overriding its Manage Advanced launch settings. Regression coverage: `test_inference_preparation_uses_retained_model_launch_settings`.
