# WebUI follow-up issues (temporary)

Opened: 2026-12-12  
Branch: `vmm-sleep-wake`

These are functional follow-ups following the accepted WebUI redesign. They do not reopen the visual redesign.

## 1. Registry must show every registered model

- [x] Models → Registry shows every registered model, including GGUF files outside the configured discovery directory, using the registered-model API list.
- [x] Registry membership comes from the persistent model registry, not the current discovery scan.
- [x] Directory discovery remains separate and shows unregistered candidates only.
- [x] Registry owns registration and unregistration, with confirmation and without deleting model/projector files.
- [x] Manage was not changed; it remains runtime controls only (load, sleep, wake, unload, inspect, estimate, projector controls, etc.).
- [ ] Acceptance: locally verify registration from a different directory appears in Registry without scanning that directory, then unregister it from Registry. Confirm Manage remains unchanged and runtime-only.

Implementation commits for Registry separation: `0b8e98c` (view), `5168541` (UI behavior), `d61ed02` (exact-path discovery membership), `738e6ae` and `c4ab55e` (focused regressions). Local browser/API validation remains pending.

## 2. Registration must report progress in both interfaces

- [ ] WebUI visibly communicates that registration is in progress during metadata inspection and hashing.
- [ ] CLI reports meaningful registration stages/progress.
- [ ] Provide clear completion and failure feedback; prevent duplicate submissions while the same registration is active.
- [ ] Reuse shared operation/progress reporting where practical; keep the UI concise and responsive.
- [ ] Acceptance: register a sufficiently large model and verify progress, completion, and useful failure feedback in both interfaces. Do not report success before registry persistence succeeds.

## 3. Persist and reuse registered-model inspection metadata

**Complete**

- [x] Persist inspected model/projector metadata and file identity in the registry.
- [x] On ordinary startup, reuse metadata when path, size, and nanosecond mtime match; avoid repeated hashing/parsing.
- [x] If the fingerprint changes, verify SHA-256. Reuse parsed metadata when content hash matches; re-inspect and persist when content differs.
- [x] Provide forced verification through the inspect operation.
- [x] Log cache hits as `Startup: using cached metadata (X/Y): model-name`.
- [x] Log actual parsing as `Startup: inspecting registered model metadata (X/Y): model-name`.
- [x] Keep API readiness behind required startup preparation.
- [x] Add focused regression coverage for cached versus re-inspected metadata.
- [x] Live validation with a real GGUF: unchanged restart was a cache hit; changing the file content triggered reinspection only for that model; the following restart returned it to a cache hit.
- [x] Temporary validation registration was unregistered and its copied model file removed.

Validation notes (2026-12-12):
- Focused metadata tests: 10 passed.
- User-reported broader focused suite: 115 passed.
- Live real-file validation completed successfully, including cache hit, content mutation, selective reinspection, and subsequent cache hit.
- The accepted fast-path trade-off remains: a file changed while preserving both size and mtime can evade ordinary startup verification; forced verification is available.

