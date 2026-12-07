# Roadmap

This is the active implementation and acceptance plan. Use `DEVELOPMENT_STATUS.md` for current implementation facts and evidence, `DEVELOPMENT_LOG.md` for dated changes, and `FUTURE_IDEAS.md` for speculative or not-yet-approved work.

Archived `docs/legacy/` material is historical only and is not an implementation specification.

## Architecture and scope

- Model registration is separate from loading model weights. Registered models remain unloaded until explicitly selected for inference.
- betterVRAMd owns scheduling, admission, worker supervision, and lifecycle policy. The custom llama.cpp worker owns model/context and backend operations used to implement SLEEP 2.0 / WAKE.
- The current worker contract permits one awake model at a time, with a configurable pool of retained sleeping workers. Multiple simultaneously awake inference models are not a missing requirement for this scope.
- Worker control uses private inherited-descriptor AF_UNIX IPC; cancellation uses an independent request-ID control channel.
- Model-weight VMM and ordinary CUDA temporary allocations are separate concerns. MMProj/MTMD is reconstructed from its configured file on WAKE and is not preserved by model-weight VMM.
- Do not use llama.cpp's built-in `/internal/sleep` as betterVRAMd's lifecycle policy.
- Plugin catalog entries are declarative metadata only. No plugin installation, external connection, executable plugin, or model-initiated tool invocation is currently authorized.

## Current implementation baseline

Implemented source includes the persistent model registry, default-model selection, per-model workers, retained sleeping workers, manager-controlled SLEEP/WAKE, unload/reload recovery, resource admission, queueing and cancellation, text SSE, capability-aware Thinking, multimodal image input, persistent conversations, managed image attachments, the local Library, explicit TXT/Markdown/PDF text Library attachments, persistent configuration overrides, schema-driven Settings, CLI configuration/per-load overrides, ASCII-oriented CLI output, and a permissioned but non-executable Tools/Plugins catalog.

Live Qwen3.5 + matching BF16 mmproj acceptance has demonstrated text and image inference after fresh load and repeated SLEEP/WAKE, Thinking separation, streaming, request cancellation, conversation restoration, and explicit unload. This does not imply every dashboard control or every failure path has live browser/hardware acceptance.

## Priority 1 — Consolidated validation and WebUI acceptance

**Implementation is substantially present; acceptance remains outstanding.** Keep all model/GPU-dependent checks for the user's planned collective validation session.

1. Browser-accept persistent conversations: create and submit multiple turns, refresh/reopen, switch conversations rapidly, rename/delete, and verify failed/cancelled turns remain recoverable.
2. Browser-accept managed image attachment upload, preview/removal, persisted restoration, and failure handling.
3. Browser-accept explicit Library TXT/Markdown/PDF attachment, document chips, extracted-text limits/errors, saved snapshots, and continuation after the source Library file is deleted.
4. Exercise dashboard Cancel against a live worker; API-level active and stream cancellation have already passed.
5. Exercise dashboard projector edits, model switching, and failed-recovery feedback against real lifecycle transitions.
6. Verify Settings session Apply versus persistent Save/reset, restart-required notices, token-file path metadata, and configuration inventory refresh.
7. Verify model load/unload and retained-worker recovery failure panels, including preserved registration and retry guidance.
8. Verify responsive navigation, keyboard accessibility, composer sizing, and model-load progress.
9. Keep browser/mock acceptance distinct from live model and hardware acceptance in all records.

## Priority 2 — Monitoring and operational visibility

1. Preserve selected request/queue diagnostic details while background polling refreshes the Monitoring workspace; avoid resetting expanded/selected request context when the underlying list is refreshed. (Implemented.)
2. Make request lifecycle transitions, worker/model state, and resource snapshots understandable without duplicating the global status bar.
3. Ensure empty, stale, unavailable, and failed telemetry states are distinguishable and recoverable. Independent endpoint refresh, stale-endpoint reporting, and manual refresh are implemented; browser acceptance remains pending.
4. Keep operational diagnostics separate from persistent conversation history.

Acceptance: polling does not collapse or replace the user's selected diagnostic context; changing requests or leaving the workspace behaves predictably; API errors use the shared actionable error contract.

## Priority 3 — CLI parity and terminal acceptance

The CLI has a substantial ASCII/JSON/quiet output foundation, shell history/completion, configuration editing, per-load GPU/context/thread overrides, and explicit unload-all behavior. Finish consistency rather than redesigning it.

1. Audit command help, argument names, defaults, and error guidance across model, resource, queue, config, cache, run, and chat commands. Queue history/cancellation descriptions are aligned with lifecycle behavior; human-readable queue history uses a compact operational summary while JSON retains full request metadata. Shared GPU policy validation is used by model load and resource estimate. Model load also accepts unique case-insensitive registered-name prefixes; ambiguous prefixes now offer a numbered interactive choice in a terminal and remain explicit errors in JSON/non-interactive use.
2. Confirm default-model chat works without `-m`; explicit load/unload and `model unload all` retain their documented semantics.
3. Ensure JSON output is stable and contains no progress/banner text; quiet mode preserves answers, results, JSON, and errors. Set-valued fields are now serialized in deterministic sorted order.
4. Ensure redirected/non-TTY output has no terminal control sequences and preserves complete values; interactive TTY progress remains concise.
5. Complete shell completion/history/permissions, cancellation exit-code, and piping/redirection acceptance. Queue help now accurately describes all request states and cooperative running-request cancellation.

Acceptance: all CLI commands are discoverable from help, output remains readable in a basic terminal, and script-facing output is deterministic.

## Priority 4 — Multimodal resource accounting and recovery

**Partially accepted; source-level recovery coverage exists, but hardware attribution is not complete.**

1. In the collective hardware session, inject or reproduce an actual MTMD/projector reconstruction failure during WAKE and verify quarantine, process cleanup, mapping ownership, and replacement-load recovery.
2. Validate the new phase-labelled device-wide VRAM snapshots around MTMD release/reconstruction and main-model VMM unmap/restore. Record GPU activity and test conditions; do not describe device-wide deltas as allocation-level attribution.
3. Validate fail-closed behavior when quarantined-worker cleanup cannot be confirmed.
4. Revisit initial VRAM estimates only with measured runtime evidence; keep file-size MMProj headroom distinct from actual MTMD allocations.

## Priority 5 — Optional CUDA temporary-pool runtime validation

Build and component tests for `GGML_CUDA_NO_POOL_VMM` are recorded as passed. Runtime allocation validation remains pending.

1. Verify ordinary temporary allocations use the legacy pool while model-weight SLEEP/WAKE still releases/restores model weights.
2. Record runtime behavior under controlled GPU conditions.
3. Keep this option distinct from `GGML_CUDA_NO_VMM`, which disables model-weight VMM.

## Priority 6 — Tools/Plugins: design before execution

The local catalog, permission allowlist, dormant grants, API, UI, and hardened storage are implemented. They do not execute code or connect to services.

1. Specify and review a declarative manifest format, including stable identity, versioning, compatibility, publisher/source provenance, requested permissions, and install/update integrity.
2. Define discovery and installation as a separate user-authorized workflow; catalog registration must not imply installation or execution.
3. Define credential storage, redaction, rotation, and per-plugin access boundaries before any external connection is implemented.
4. Only after explicit design approval, specify a constrained execution boundary, audit/provenance, timeout/cancellation, resource admission, and worker lifecycle coordination.

No model-initiated tool execution or automatic permission grants should be added as part of this roadmap slice.

## Priority 7 — Library document capabilities

The Library stores and manages TXT, Markdown, and PDF files. Explicit chat attachment supports bounded TXT/Markdown text and text-based PDF extraction, with verified durable snapshots in conversation history. PDF extraction is opt-in per attachment and uses the optional pypdf dependency, a 10 MiB source cap, 100-page limit and 128 KiB extracted-text cap. The parser is in-process and does not provide hard CPU/memory isolation.

1. Consolidated-validate PDF parsing, page/text limits, encrypted/malformed/scanned-file errors, API snapshots and follow-up after source deletion.
2. Browser-accept PDF selection, extraction feedback, text-budget accounting, and saved conversation restoration.
3. If stronger protection against hostile PDFs is required, isolate parsing in a resource-limited subprocess before broadening exposure.
4. Design indexing/search/retrieval separately from explicit attachment. Do not silently inject Library content into prompts.
5. Preserve provenance, source identity, integrity metadata, and bounded context when retrieval is eventually introduced.

## Deferred / out of current scope

- Audio/video input, remote image URLs, image streaming, and full OpenAI API parity.
- Simultaneous awake inference workers.
- Automatic Library retrieval or background prompt injection.
- Executable plugins, arbitrary plugin code loading, external service connections, and model-initiated tool calls until separately designed and approved.
- Any return to llama.cpp's built-in sleep endpoint as the primary lifecycle controller.

## Validation policy for this implementation phase

The user is collecting tests, browser acceptance, builds, and hardware checks into one consolidated session. During implementation, add focused regression coverage and keep documentation accurate, but do not run tests, compile, load models, or use the GPU unless the user explicitly authorizes that validation session.
