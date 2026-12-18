# Worker Readiness Gate

**Status:** Implemented; awaiting user validation  
**Branch:** `vmm-sleep-wake`  
**Date:** 2026-12-18

## Goal

Do not dispatch inference to a Worker merely because its process object exists or its logical model state says awake. The Worker must be demonstrably alive, awake, healthy, and connected to a ready backend.

## Changes

- Added `WorkerProcess.is_ready_for_inference()`. It requires a tracked live process, running state, non-quarantined Worker, awake model state, and a backend that reports ready.
- Added a final manager-side readiness gate after model preparation and Worker refresh. An unready Worker blocks dispatch.
- Lifecycle preparation now treats a retained Worker with a missing or unready backend as unhealthy. It skips the normal awake/CPU-only wake reuse paths and sends the Worker through existing replacement logic.
- Replacement still uses `WorkerProcess.start()`, which waits for the private IPC ready handshake before returning the backend.
- Native model-turn dispatch also uses the explicit Worker readiness check.

## Validation

Added focused tests for:
- Healthy live/awake Worker with ready backend.
- Sleeping Worker rejection.
- Backend-not-ready rejection.
- Quarantined Worker rejection.
- Exited process rejection, even if a stale backend reports ready.

**User validation pending.** No claim of passing tests until run in the user's WSL environment.

## Scope

This is a readiness guarantee, not a CPU-only worker recreation investigation. It applies to CPU-only and GPU-backed models through the shared Worker lifecycle and inference dispatch boundary.
