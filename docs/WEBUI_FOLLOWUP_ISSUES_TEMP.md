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

- [x] WebUI visibly communicates registration stages and hash progress while the asynchronous operation runs.
- [x] Keep in-progress registration feedback inline in Registry rather than the top notification bar; show the hash percentage only once.
- [x] Give inline registration progress a high-contrast panel and visible progress bar, with the percentage displayed separately.
- [x] CLI reports the same lifecycle stages and hash progress on stderr, preserving JSON stdout.
- [x] Provide clear completion and failure feedback; reject duplicate submissions while a registration is active.
- [x] Reuse lifecycle progress events across the CLI and API; keep the UI concise and responsive.
- [ ] Acceptance: locally register a sufficiently large model and verify progress, completion, and useful failure feedback in both interfaces. Confirm no success is reported before registry persistence succeeds.

Implementation commits for shared registration progress: `7c1ce49` (lifecycle stages and hash progress), `708e6b9` (manager callback), `a49adf6` (CLI), `54ee187` (pollable API), `bf529b1` (WebUI), `dbd0f08` (API shutdown coordination), `6d4712d` (only report 100% after registry persistence), with focused regression tests in `c92e622`, `4caa649`, `13f26c5`, `d5cd082`, `ab8d955`, `0b87be9`, `4943092`, and `8e17540`. Local validation remains pending.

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

## 4. Restore prompt focus when returning to the app

- [x] If the chat composer had focus when the browser window lost focus, restore it when the window becomes active again.
- [x] Only restore focus while the Chat view is visible and the composer is editable; do not steal focus if the user had another control selected.
- [x] Add a focused regression check for the blur/focus behavior.
- [x] Browser acceptance: Alt+Tab away from the focused composer and return; typing resumes immediately.

Implementation commit: `261fa37`; regression test: `5fdd397`.

## 5. Green selection highlight in Chat

- [x] Selected transcript text and selected prompt text use the shared green accent.
- [x] Focusing the prompt highlights the surrounding composer border, not transcript or message borders.
- [x] Selection styling does not add borders to output messages or the transcript container.
- [x] Add focused regression coverage for selection styling.
- [x] Browser acceptance confirmed.

Implementation and regression coverage are recorded in the branch history; the feature is complete.

## 6. Make CLI model registration easier to discover

- [x] Allow `vramd model register` without a path to show unregistered GGUF files discovered in the configured model directory.
- [x] In an interactive terminal, let the user choose a model by number; allow cancellation.
- [x] In non-interactive use, print available filenames and paths, then explain that an explicit path is required.
- [x] Preserve explicit file paths, including models outside the configured discovery directory, and preserve the optional `--mmproj` argument.
- [x] Accept a directory argument and recursively discover unregistered GGUF models in nested folders, including LM Studio workspace layouts.
- [x] Exclude projector GGUF files from directory model candidates and skip paths already registered.
- [x] Keep shell Tab completion for model paths and projector paths in the interactive `vramd shell`.
- [x] Parse readline completion relative to the current word, normalize an optional `vramd` prefix, and keep `/` inside path tokens so `~/` and nested paths complete in the correct command context.
- [ ] Run focused CLI registration, unregister, and shell-completion tests locally; manually verify chooser, cancellation, recursive discovery, and path completion.

Shell completion correction: `816d22b` and `0dde317`; readline regression coverage: `2567194` and `d1ce57f`. Local and interactive validation remains pending.

## 7. Make CLI model unregistration easier to discover

- [x] Allow `vramd model unregister` without a name to show registered models.
- [x] In an interactive terminal, choose a registered model by number; allow cancellation.
- [x] In non-interactive use, print available models and explain that an explicit name is required.
- [x] Preserve explicit model-name unregistration.
- [ ] Run focused CLI tests locally and manually verify chooser and cancellation.

Implementation: `a17e383` and `f2fc8ce`; regression tests: `b59eed4`. Local validation remains pending.



## 8. Treat interactive chooser cancellation as a successful CLI outcome

- [x] Add one shared `CommandCancelled` outcome handled by CLI execution.
- [x] Return exit status `0` and print a neutral `Cancelled.` message when a user selects `0` or reaches EOF in a chooser.
- [x] Apply the shared outcome to model registration, ambiguous model selection, model unregistration, and queue request cancellation.
- [x] Preserve non-zero status for genuine command errors and status `130` for Ctrl+C.
- [x] Add focused regression tests for shared cancellation handling, real errors, and queue chooser state preservation.
- [ ] Run focused CLI tests locally, including model chooser and queue cancellation paths.

Implementation commits: `ebd5ff3` (shared handling), `59c2b72` (model choosers), `2fbca7f` (queue chooser). Regression coverage is in `tests/test_cli_execution.py`, `tests/test_cli_model_register.py`, and `tests/test_cli_queue.py`.
