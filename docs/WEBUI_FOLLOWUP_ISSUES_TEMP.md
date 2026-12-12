# WebUI follow-up issues (temporary)

Opened: 2026-12-12  
Branch: `vmm-sleep-wake`

These are newly reported functional issues following the accepted WebUI redesign. They do not reopen the visual redesign.

## 1. Registry must show every registered model

- [ ] The Models → Registry list currently appears limited to models located in the configured model directory.
- [ ] Show **all registered models**, including registrations whose GGUF files live in other directories.
- [ ] This must work even when the user has not scanned/discovered the configured model directory.
- [ ] Keep directory discovery separate: scanning a directory populates discovery candidates, not the definition of registry membership.
- [ ] The Manage view already shows all registered models, so align Registry membership with that complete registry rather than the discovery result.
- [ ] Add an unregister action to Manage; currently all registered models appear there, but the user cannot unregister from that view.
- [ ] Acceptance: register a model from a different directory, do not scan that directory, and confirm it appears in Registry and Manage. Confirm it can be unregistered from Manage with the normal confirmation/safety behavior.

## 2. Registration must report progress in both interfaces

- [ ] Registration now performs potentially expensive GGUF metadata inspection and SHA-256 preparation before the registry entry is saved.
- [ ] The WebUI must visibly communicate that registration is in progress, rather than appearing idle while the operation runs.
- [ ] The CLI must also report meaningful registration stages/progress.
- [ ] Provide clear completion and failure feedback; prevent duplicate submissions while the same registration is active.
- [ ] Use the existing operation/progress feedback patterns where possible; avoid adding noisy explanatory copy.
- [ ] Acceptance: register a sufficiently large model and verify that both WebUI and CLI show that work is happening, then report success or a useful failure. The UI remains responsive and does not imply registration completed before persistence succeeds.

## 3. Make cached metadata visible in startup logs

- [x] When a registered model's persisted metadata is reused, log `Startup: using cached metadata (X/Y): model-name`.
- [x] Keep `Startup: inspecting registered model metadata (X/Y): model-name` for actual inspection (legacy/missing metadata or invalidated records).
- [x] Use the same clear distinction consistently for every registered model; do not build a separate diagnostics framework.
- [x] Preserve the existing readiness boundary: API readiness must follow all required preparation.
- [ ] Separately retain the real-file fingerprint/content-change validation: confirm a changed file triggers the expected SHA verification and selective reinspection, while unchanged registrations remain cache hits.
- [ ] Acceptance: unchanged model/projector records visibly report cache reuse; only actual inspections use the inspection message.

## Validation notes

- 2026-12-12: First startup with 4 legacy registered models took approximately 5m16s while metadata was inspected and persisted.
- 2026-12-12: Second startup with the same 4 registrations completed in approximately 1s.
- 2026-12-12: Third startup after registering a fifth model completed in approximately 1s.
- API readiness was logged after preparation in all three runs. WebUI opening was reported fast.
- The second and third runs still printed the word `inspecting` for every registered model despite completing in approximately one second. Add the simple `using cached metadata` message for cache hits; retain `inspecting registered model metadata` only for actual inspections.
- User-reported focused regression suite: 115 passed.

- 2026-12-12: Added a lifecycle status result so startup can distinguish true metadata reuse from any actual GGUF parse; startup now emits the cache-hit or inspection message accordingly. Added focused regression coverage. Live startup and real-file invalidation validation remain pending.
