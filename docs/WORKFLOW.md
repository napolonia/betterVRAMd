# Development workflow

This is the required workflow for work in both betterVRAMd and the custom llama.cpp fork.

## 1. Re-establish the real project state first

At the start of a session:

1. Read this file, ARCHITECTURE.md, CONFIGURATION.md, PROJECT_STRUCTURE.md, DEVELOPMENT_STATUS.md, and ROADMAP.md.
2. Check the live GitHub head of each working branch. Do not assume the local origin-tracking ref is current.
3. Inspect the local branch, status, uncommitted diff, and recent commits when Commander is available.
4. Identify which changes are committed remotely and which exist only in the local working tree.
5. Preserve every user/local modification. Never reset, clean, force-checkout, or overwrite dirty files to make the workspace match GitHub.
6. Treat the current source implementation as evidence of what exists; treat tests as evidence only for the cases they actually exercise.

Working repositories and branches:

- betterVRAMd: napolonia/betterVRAMd, branch vmm-sleep-wake.
- llama.cpp: napolonia/llama.cpp, branch bettervramd-vmm.

For betterVRAMd, continue directly on the existing authorized `vmm-sleep-wake` branch. Do not create additional working branches unless the user explicitly requests them. After a temporary branch has been merged, delete it when the available GitHub tooling permits; keep the branch list minimal. Never modify main directly.

## 2. Keep repository responsibilities separate

Use the betterVRAMd repository for:

- Python manager, lifecycle policy, scheduler, resource accounting, model registry, CLI, public HTTP API, dashboard, worker supervision, and cross-project roadmap/future ideas.

Use the llama.cpp fork for:

- CUDA VMM buffers, model-weight transactions, server/context/slot lifecycle, MTMD lifecycle, private IPC dispatcher, and llama-fit-params implementation.

Do not duplicate the low-level VMM architecture in betterVRAMd documentation. betterVRAMd architecture should document the integration contract and point to the llama.cpp VMM documentation.

The shared FUTURE_IDEAS.md remains in betterVRAMd and must label each idea as betterVRAMd, llama.cpp, or cross-project.

## 3. Research before implementation

For each task:

1. Identify the owning repository and source modules.
2. Read the relevant architecture and status sections.
3. Trace the full call path across the repository boundary where needed.
4. Inspect the tests that cover the behavior and identify missing cases.
5. Check whether a similar implementation or test already exists.
6. State the task boundary and important non-goals before making broad changes.

Do not infer behavior from filenames, comments, old chat summaries, or stale documentation alone.

## 4. Implementation rules

- Work on the authorized feature branches only.
- Prefer direct GitHub source edits/commits for remote implementation. Use Commander for local inspection, builds, and tests when it is available and appropriate.
- Do not use Aider.
- Implement coherent task slices; avoid unrelated edits and unnecessary refactors.
- Add focused mock/unit tests with source changes when practical.
- Preserve established ownership, lifecycle, resource-budget, and fail-closed invariants.
- Do not silently substitute unsupported behavior or report a successful transition when state is uncertain.
- Review the complete diff before considering a task complete.
- Never force-push or rewrite shared history.
- Do not commit unrelated local modifications. If local dirty changes overlap the task, stop and reconcile them safely.

## 5. Testing and runtime permissions

Keep verification levels distinct:

1. Static source review.
2. Mock/unit tests authored.
3. Mock/unit tests executed.
4. Python/JavaScript syntax and compile checks.
5. C++ target build.
6. C++ component/fault tests.
7. Real worker/model inference.
8. Hardware sleep/wake and memory acceptance.

A pass at one level does not imply a pass at a later level.

Default restrictions:

- Do not run tests or builds when the user has said to defer testing.
- Do not load models, run inference, benchmark, or perform GPU/CUDA acceptance unless the user explicitly authorizes that activity.
- A request to continue implementation is not permission to load a model.
- When tests are deferred, add mock tests where useful and record them as authored but unrun.
- If Commander is unavailable, continue only with source/docs work that does not require the local runtime.
- If WSL GPU-PV/DXG is unhealthy, do not repeat CUDA acceptance attempts until the environment is recovered and the user authorizes the test.

## 6. Resource and lifecycle safety

- betterVRAMd initiates sleep/wake; do not substitute llama.cpp's native idle-sleep policy.
- A worker owns its model/context/CUDA resources. Do not release the RAM mapping until process-group exit is confirmed.
- Keep failed or ambiguous workers tracked/quarantined.
- Never report awake before model weights, context, slots, and configured MTMD state are ready.
- Resource preflight and runtime allocation checks are mandatory. A compatibility force option cannot bypass RAM/VRAM budgets or reserves.
- CPU-only workers are unloaded rather than treated as CUDA VMM sleeping workers.
- Only confirmed sleeping workers may be selected for retention eviction.

## 7. Documentation updates are part of the task

Update the canonical document that owns the information:

| Change | Update |
| --- | --- |
| Stable responsibility or lifecycle contract | ARCHITECTURE.md in the owning repository |
| Configuration key/default/override change | CONFIGURATION.md and config/default.toml |
| Source file/package added, removed, or reorganized | PROJECT_STRUCTURE.md |
| Feature maturity or validation evidence | DEVELOPMENT_STATUS.md |
| Significant implementation/test milestone | Append to DEVELOPMENT_LOG.md |
| Next task or changed priority | ROADMAP.md |
| New exploratory concept | FUTURE_IDEAS.md in betterVRAMd |
| Public endpoint/schema change | docs/http-api.md |
| Worker command/framing/cancellation change | docs/worker-ipc.md |
| llama.cpp VMM/server internals | llama.cpp docs/bettervramd-vmm/ |

Do not append every small code edit to the development log. Record meaningful milestones, decisions, test outcomes, and failures.

For every verification entry, record:

- Exact repository and commit/branch.
- Exact command or acceptance scenario.
- Result and limitations.
- Whether a model was loaded or GPU activity occurred.
- Whether the result was user-reported or directly observed.

Never claim a test passed unless there is a recorded successful execution.

## 8. Git and handover

- Make one meaningful commit per coherent task in the owning repository.
- Keep cross-repository changes in separate commits.
- Push only to the authorized feature branch.
- Do not force-push or rewrite shared history.
- Report exact branch and commit SHA for each repository changed.
- State what changed, what was verified, what remains unverified, and whether the user needs to run anything.
- Before ending a session, update status and roadmap so the next session can continue without reconstructing the conversation.
- Treat documentation maintenance as a completion requirement, not an optional follow-up. A code/config change is not a finished task until its owning canonical document is reconciled or the reason for deferral is recorded.
- Keep architecture stable and descriptive; keep verification evidence in DEVELOPMENT_STATUS.md; keep dated milestones in DEVELOPMENT_LOG.md; keep only active next work in ROADMAP.md; keep unapproved concepts in FUTURE_IDEAS.md.
- When migrating old documents, preserve their full historical contents under docs/legacy/ after unique facts and any local uncommitted edits have been reconciled. Never delete or overwrite a dirty local document merely because the remote copy has been migrated.
