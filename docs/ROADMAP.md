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

Implemented source includes the persistent model registry, default-model selection, per-model workers, retained sleeping workers, manager-controlled SLEEP/WAKE, unload/reload recovery, resource admission with an opt-in GPU budget overcommit policy, queueing and cancellation, text SSE, capability-aware Thinking, multimodal image input, persistent conversations, managed image attachments, the local Library, explicit TXT/Markdown/PDF text Library attachments, persistent configuration overrides, schema-driven Settings, CLI configuration/per-load overrides, ASCII-oriented CLI output, and a permissioned but non-executable Tools/Plugins catalog.

Live Qwen3.5 + matching BF16 mmproj acceptance has demonstrated text and image inference after fresh load and repeated SLEEP/WAKE, Thinking separation, streaming, request cancellation, conversation restoration, and explicit unload. This does not imply every dashboard control or every failure path has live browser/hardware acceptance.

## Priority 0 — Chat completion safety and conversation recovery

**High priority; user-reported failure mode identified on 2026-12-07.** A conversation can become unusable when the model emits Thinking/reasoning but exhausts the available context/generation capacity before producing a final answer. A newly created conversation can still infer successfully, indicating that this is not necessarily a global worker or queue outage.

Source tracing on 2026-12-08 confirmed that the custom llama.cpp fork already derives reasoning start/end markers from the active chat template and accepts a request-level reasoning token budget. The first betterVRAMd implementation slice now calculates and forwards a bounded budget, records it on scheduler requests, and treats reasoning-only results as incomplete conversation turns. The 2026-12-08 non-GPU validation initially reported 713 passed and 37 failed; those failures were reconciled and the full suite now passes: **756 Python tests and 36 Node regression tests**. The repair included adding the missing chat-context static GET route and aligning test doubles/expectations with the current model-selection, feasibility, retry-option, and extracted chat-context contracts. Compileall, JavaScript syntax, CLI help, configuration validation, and git diff checks also pass. The local llama.cpp checkout was fast-forwarded to `ec3cab9ef`, its `llama-server` target was rebuilt, and `test-chat-template` passed with reasoning-budget capability assertions. No model/GPU validation was performed; capability reporting and forced transitions for the actual loaded model template remain to be confirmed.

Detailed design and fork-specific implementation notes are maintained in [CHAT_REASONING_BUDGET.md](CHAT_REASONING_BUDGET.md), including current implementation state, defaults, limitations, and the remaining acceptance sequence.

1. Source tracing is complete for the main request/stream path. Verify the precise stop/error behavior against the user's local server binary and model in the authorized acceptance session; keep context-prompt overflow distinct from generation stopping at the context limit.
2. Initial API persistence now classifies reasoning-only output as `incomplete` and retains its reasoning text. Verify durable turn reconciliation and request-history restoration for all terminal states.
3. The Chat UI now keeps the composer usable and restores incomplete turns with a clear status. Verify same-conversation follow-up after both live completion and page reload.
4. The browser excludes unanswered incomplete/interrupted pairs and failed/cancelled pairs with no partial answer from subsequent model context while keeping them visible in the transcript; useful failed/cancelled partial output remains available. The live streaming error/cancellation path now applies the same rule immediately, without requiring a page reload. It also retains context-omission accounting when a submitted request fails. Request-history restoration and saved-conversation restoration also treat whitespace-only failed output as unanswered. The persistent `/turns` API applies the same policy when rebuilding context from SQLite, preserving earlier complete exchanges. Interrupted-turn restoration now has distinct user-facing recovery text. Regression coverage in `tests/test_conversation_api.py` covers incomplete-turn follow-up, terminal-outcome context rules, and retry after a pre-queue submission failure; the full Python suite passes. Context trimming treats each completed user/assistant exchange atomically, and Node regression coverage includes image-byte-budget trimming plus preservation/exclusion of image and Library attachment content across failed turns; the full Node regression suite passes. Source inspection confirms saved-conversation restoration hydrates managed image references before rebuilding in-memory context. Full application browser acceptance of restore, attachment recovery, and follow-up behavior remains outstanding.
5. Initial budget calculation and native/multimodal llama.cpp request propagation are implemented. Defaults are 256 reasoning tokens, a 128-token minimum answer reserve, and an 8-token forced-transition reserve; the effective cap is `min(configured_cap, max_tokens - answer_reserve - transition_reserve)`, clamped at zero. Verify the sampler actually forces the template-specific transition and that final-answer generation continues within the unchanged total `max_tokens`.
6. The Chat UI displays the effective configured cap and answer reserve. The custom llama.cpp fork reports `supports_reasoning_budget` only when its active template parser supplies both start and end tags; betterVRAMd sends the cap only when that capability is true. The local fork now matches `ec3cab9ef`, the server target was rebuilt, and the template capability unit test passes. Confirm capability reporting and forced transitions for the actual loaded model template, and verify unsupported templates degrade safely.
7. Regression tests cover budget arithmetic, manager request assignment (`tests/test_manager_reasoning_budget.py`), llama.cpp native/multimodal payload forwarding, reasoning-only API results, and persistent API follow-up after an incomplete turn (`tests/test_conversation_api.py`). The full Python suite (756 tests) and Node regression suite (36 tests) pass. Exact local llama.cpp binary/model-template behavior and full application browser acceptance remain outstanding.

Acceptance: a context/budget-exhausted reasoning turn is reported as incomplete and recoverable, its conversation remains open to new prompts, and the model has a supported path to produce a final answer within the overall generation/context limits. Genuine worker/runtime failures remain clearly distinguishable and retain their existing recovery behavior.

## Priority 1 — Consolidated validation and WebUI acceptance

**Implementation is substantially present.** The default-model live load/inference/SLEEP/WAKE/unload path passed on 2026-12-07. HTTP API/dashboard asset serving and real optional-pypdf parsing passed non-GPU acceptance on 2026-12-07. The user completed a manual browser pass on 2026-12-07: navigation, model listing, Library file management, Chat image attachment preview/removal, and normal-size layout were accepted. Composer editing is now implemented and its focused adapter/static-serving checks pass; interactive browser acceptance, deeper conversation/streaming workflows, multimodal/projector failure injection, and remaining dashboard/hardware scenarios are still outstanding.

1. Browser-accept persistent conversations: create and submit multiple turns, refresh/reopen, switch conversations rapidly, rename/delete, and verify failed/cancelled turns remain recoverable.
2. Browser-accept managed image attachment upload, preview/removal, persisted restoration, and failure handling.
3. Browser-accept explicit Library TXT/Markdown/PDF attachment, document chips, extracted-text limits/errors, saved snapshots, and continuation after the source Library file is deleted.
4. Exercise dashboard Cancel against a live worker; API-level active and stream cancellation have already passed.
5. Exercise dashboard projector edits, model switching, and failed-recovery feedback against real lifecycle transitions.
6. Verify Settings session Apply versus persistent Save/reset, restart-required notices, token-file path metadata, configuration inventory refresh, and the opt-in GPU budget overcommit switch. Confirm normal budget refusal remains the default; with overcommit enabled, confirm a full-layer request reaches CUDA while RAM and estimator safeguards still reject unsafe/unmodelled configurations.
7. Verify model load/unload and retained-worker recovery failure panels, including preserved registration and retry guidance.
8. User accepted navigation, model listing, Library file management, image attachment preview/removal, and current normal-size layout. Continue with conversation/streaming workflows, keyboard accessibility, responsive sizing, and model-load progress.
9. **Composer editor implemented; keyboard browser checks pass.** The MIT-licensed `@can3p/headless-mde` 0.0.5 is bundled locally with pinned dev-only dependencies and esbuild. The native textarea remains the editing surface and prompts remain plain Markdown text. Ordinary Enter submits; Shift+Enter delegates list continuation to the library and inserts a plain newline when no list rule handles it; Tab indents the current line and Shift+Tab outdents. The adapter preserves IME composition and selected text. The bundle is committed and loaded before `app.js`; the API serves it through the static-asset allowlist. The existing strict CSP remains unchanged. No runtime npm install or CDN dependency. Focused Node adapter tests and the API static-asset/security-header test pass. Headless Chrome 158 browser acceptance now passes 8/8 checks under a strict same-origin CSP meta policy: Enter submission, unordered and ordered Shift+Enter continuation, plain newline fallback, Tab indentation, Shift+Tab outdent, IME handling, and selected-text replacement. The reusable browser harness lives in `tests/browser/composer_editor.html` and `tests/browser/composer_editor.browser.js`. Remaining UI review is visual/accessibility acceptance in the full application and undo behavior. OverType was rejected because it injects style elements and inline styles, conflicting with CSP.
10. Chat transcript polish: removed repetitive visible YOU / ASSISTANT labels; user and assistant messages retain accessible group labels, and each message has an icon-only copy action. The copy action supports streamed assistant responses, plain-text Markdown copying, and user messages with text, Library document names and image attachment markers. Focused Node and API asset tests pass; full application browser acceptance remains outstanding.
11. **Completion statistics implemented.** Completed assistant messages now show end-to-end elapsed time from Send to response completion, the exact generated-token count when supplied by llama.cpp, and the backend-reported generation rate (predicted_per_second). Streaming chat requests ask llama.cpp for its final usage chunk; the backend parses usage and timing metadata and returns it through the API. Non-streaming and image requests use the same metadata path. Missing token/rate values are explicitly shown as unavailable, never estimated. Focused API/backend/SSE tests and the full non-GPU suites pass; live-model/browser acceptance remains outstanding.
12. **Conversation Edit/Regenerate implemented at source level; acceptance pending.** The user approved non-destructive branching on 2026-12-08. SQLite schema v3 stores ancestry and validated retry settings; atomic fork creation copies eligible history with fresh message IDs, preserves the source, and is idempotent by operation ID. Managed images are verified and cloned into branch-scoped storage. `POST /v1/conversations/{id}/branches` supports Edit and terminal-turn Regenerate. The browser now exposes Edit/Regenerate actions, confirmation, attachment-preserving prompt editing, generation-setting restoration, branch ancestry in history, and automatic resubmission only after branch creation succeeds. Python/Node tests are authored but not executed; local browser and failure-cleanup acceptance remain. See [CONVERSATION_EDIT_REGENERATE.md](CONVERSATION_EDIT_REGENERATE.md).
13. Keep browser/mock acceptance distinct from live model and hardware acceptance in all records.
14. **Advanced load options implemented with temporary per-load scope.** Each registered model retains its ordinary one-click Load action and has a collapsible Advanced section for GPU offload policy, context size, and parallel request slots. Blank fields inherit the global Settings defaults. Explicit values apply only to that load/worker lifetime; they do not mutate global Settings or persist in the model registry. The estimator validates the effective options before startup, and the same context/parallel values are passed to placement and the worker. Keep this temporary scope: do not add persistent per-model overrides unless the user separately approves that product change. Remaining work is full application browser acceptance and consolidated regression validation.
15. **WebUI Close Application implemented at source level.** The top-bar action confirms intent and calls `POST /v1/app/shutdown`. The standalone API entrypoint waits for that request, then API teardown closes admission, drains active handlers (including the initiating response), stops the queue consumer, and the entrypoint calls `manager.stop()` to release workers, mappings, and monitors. This is an orderly process exit, not a restart; Restart remains unavailable without a supervisor. Focused API and dashboard source regression coverage exists. Full browser acceptance and an end-to-end standalone-service shutdown check remain pending.

## Priority 2 — Monitoring and operational visibility

1. Preserve selected request/queue diagnostic details while background polling refreshes the Monitoring workspace; avoid resetting expanded/selected request context when the underlying list is refreshed. (Implemented.)
2. Make request lifecycle transitions, worker/model state, and resource snapshots understandable without duplicating the global status bar. A dedicated Monitoring runtime overview now surfaces manager state, active/default model, retained/awake/sleeping/quarantined worker counts, the configured sleeping-worker retention limit, per-worker state/process diagnostics, and lifecycle errors separately from memory meters and request history; browser acceptance remains pending.
3. Ensure empty, stale, unavailable, and failed telemetry states are distinguishable and recoverable. Independent endpoint refresh, stale-endpoint reporting, and manual refresh are implemented. The RAM/VRAM cards reject missing or incomplete measurements instead of presenting them as zero usage. Each card now distinguishes live, stale last-known readings, and unavailable/incomplete telemetry; stale readings retain their last-success timestamp and explain the failed refresh. Source changes and focused regression coverage are authored but not yet tested or browser-accepted.
4. Keep operational diagnostics separate from persistent conversation history.

Acceptance: polling does not collapse or replace the user's selected diagnostic context; changing requests or leaving the workspace behaves predictably; API errors use the shared actionable error contract.

## Priority 3 — CLI parity and terminal acceptance

The CLI has a substantial ASCII/JSON/quiet output foundation, shell history/completion, configuration editing, per-load GPU/context/parallel-slot/thread overrides, a no-load `model load --estimate` path, expanded `resource estimate` options, readable grouped `config list` output, and explicit unload-all behavior. The full Python regression suite and CLI smoke checks passed on 2026-12-07; a persistent shell successfully loaded the default model, ran inference, exercised automatic SLEEP/WAKE, and unloaded all resources. Finish remaining terminal acceptance rather than redesigning it.

1. Audit command help, argument names, defaults, and error guidance across model, resource, queue, config, cache, run, and chat commands. Queue history/cancellation descriptions are aligned with lifecycle behavior; human-readable queue history uses a compact operational summary while JSON retains full request metadata. Shared GPU policy validation is used by model load and resource estimate. Model load also accepts unique case-insensitive registered-name prefixes; ambiguous prefixes now offer a numbered interactive choice in a terminal and remain explicit errors in JSON/non-interactive use. Run now documents the required positional prompt with copyable quoted examples; model load and resource estimate include common option examples, and run/chat model defaults are described as active model followed by default model. Focused help-output regression coverage is authored but not run.
2. Confirm default-model chat works without `-m`; explicit load/unload and `model unload all` retain their documented semantics.
3. Ensure JSON output is stable and contains no progress/banner text; quiet mode preserves answers, results, JSON, and errors. Set-valued fields are serialized in deterministic sorted order, and strict JSON now rejects NaN/Infinity rather than emitting non-standard numeric tokens. Model-load JSON mode suppresses console lifecycle logs and lifecycle progress so stdout contains only the JSON result.
4. Ensure redirected/non-TTY output has no terminal control sequences and preserves complete values; interactive TTY progress remains concise. Redirected table and lifecycle output have regression coverage; the management shell and interactive chat now omit banners, prompts, and chat-only notices when stdin is not a TTY so piped output stays clean.
5. Complete shell completion/history/permissions, cancellation exit-code, and piping/redirection acceptance. Non-TTY shell/chat decoration suppression and redirected-output/strict-JSON regression cases are authored but remain unrun. Queue help now accurately describes all request states and cooperative running-request cancellation. Interactive-shell syntax errors, unknown/incomplete commands, disallowed commands, argparse failures, and non-zero command results now go to stderr; recoverable command failures remain inside the shell but set its eventual process exit status to non-zero. Cancellation status 130 is preserved when a command is interrupted or Ctrl-C is pressed at the shell prompt. Focused regression coverage is authored but not run.

6. Interactive CLI chat now accepts `/file PATH` for local TXT, Markdown and text-based PDF documents, alongside `/image PATH`. Attachments are included in the next user turn and retained in chat history; `/clear` removes pending attachments and history. The same four-document / 128 KiB combined extracted-text budget applies across the conversation, with a 10 MiB source-file cap and the existing 100-page PDF/no-OCR behavior. Focused regression tests are authored but have not been run.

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

The local catalog, permission allowlist, dormant grants, API, UI, and hardened storage are implemented. They do not execute code or connect to services. The user has not yet defined the end-user discovery/registration/addition workflow or which integration types should be supported.

1. First compare viable integration types and protocols (for example, built-in adapters, user-supplied HTTP/API integrations, and MCP-compatible servers); decide what users can actually add and what should be supported in the first release.
2. Specify and review a declarative manifest format, including stable identity, versioning, compatibility, publisher/source provenance, requested permissions, and install/update integrity.
3. Define user-facing discovery, registration, installation and removal as separate, explicit workflows; catalog registration must not imply installation or execution.
4. Define credential storage, redaction, rotation, and per-plugin access boundaries before any external connection is implemented.
5. Only after explicit design approval, specify a constrained execution boundary, audit/provenance, timeout/cancellation, resource admission, and worker lifecycle coordination.

No model-initiated tool execution or automatic permission grants should be added as part of this roadmap slice.

## Priority 7 — Library document capabilities

The Library stores and manages TXT, Markdown, and PDF files. The chat composer now has a local **Add files** picker alongside image attachment and Attach from Library. Selected TXT/Markdown/PDF files are saved into the Library and attached immediately; text-based PDFs use the existing bounded extraction path. Attachments retain verified durable snapshots in conversation history. The local picker supports up to 4 documents and 128 KiB of extracted text combined, with a 10 MiB source-file cap. PDF extraction is opt-in per attachment and uses the optional pypdf dependency, a 10 MiB source cap, 100-page limit and 128 KiB extracted-text cap. The parser is in-process and does not provide hard CPU/memory isolation.

1. Real pypdf parsing plus encrypted/malformed rejection and the 237-test PDF/conversation/API regression group passed on 2026-12-07. Complete browser acceptance for page/text limits, scanned-file feedback, API snapshots and follow-up after source deletion.
2. Browser-accept the new local Add files flow, PDF selection/extraction feedback, text-budget accounting, saved conversation restoration, and confirmation that local uploads are also retained in the Library.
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

During implementation, add focused regression coverage and keep documentation accurate. Run local tests/build checks only when the user explicitly authorizes the validation session; reserve model loading, inference, and GPU-dependent checks for explicit user approval and a suitable idle-GPU window.

**2026-12-07 Commander validation:** the current checkout passed the full Python suite (**687 passed**), Python compileall, JavaScript syntax checks, all 14 Node helper tests, CLI help/version/config smoke checks, and git diff --check. A separate live GTX 1050 run loaded the registered default model, completed inference, verified automatic SLEEP/WAKE through llama.cpp logs, and confirmed explicit unload-all returned VRAM to baseline while preserving registrations. HTTP API/dashboard asset serving and real optional-pypdf parsing passed non-GPU acceptance. The user manually accepted navigation, model listing, Library file management, image attachment preview/removal, and current layout; deeper conversation and composer workflows remain outstanding. See DEVELOPMENT_STATUS.md for details. See DEVELOPMENT_STATUS.md for evidence and limitations.
