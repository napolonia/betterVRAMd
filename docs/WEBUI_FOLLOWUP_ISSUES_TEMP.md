# WebUI follow-up issues (temporary)

Opened: 2026-12-12  
Branch: `vmm-sleep-wake`

These are functional follow-ups following the accepted WebUI redesign. They do not reopen the visual redesign.

## 1. Registry must show every registered model

- [ ] Models → Registry must show every registered model, including GGUF files outside the configured discovery directory.
- [ ] Registry membership must come from the persistent model registry, not the current discovery scan.
- [ ] Keep directory discovery separate: scanning a directory populates unregistered candidates only.
- [ ] Registry owns registration and unregistration. Add/retain unregister here, with existing confirmation and safety behavior.
- [ ] Do not add registration or unregistration controls to Manage; Manage remains runtime controls only (load, sleep, wake, unload, inspect, estimate, projector controls, etc.).
- [ ] Acceptance: register a model from a different directory without scanning that directory; confirm it appears in Registry and Manage, then unregister it from Registry. Confirm Manage has no registration controls and retains its runtime-only controls.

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

