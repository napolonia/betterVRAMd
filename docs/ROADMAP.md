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

**Latest full Python regression checkpoint (2026-12-08):** the user ran `.venv/bin/python -m pytest -q` after pulling the test-only corrections: **889 passed in 111.16s, 0 failed**. The focused dashboard/manager/multi-model/SLEEP-WAKE group immediately beforehand passed **175/175 in 1.71s**. This supersedes the earlier 880 passed / 9 failed checkpoint; those failures were resolved through test-only fixture/assertion corrections, with no production changes in that pass. The last separately recorded Node suite remains **43/43 passed**; it was not rerun in the 889-test command. These are automated regression results, not live browser, full TTY, or complete GPU/hardware acceptance. See Session 25 in [COMMANDER_VALIDATION_RUNBOOK.md](COMMANDER_VALIDATION_RUNBOOK.md).

Implemented source includes the persistent model registry, default-model selection, per-model workers, retained sleeping workers, manager-controlled SLEEP/WAKE, unload/reload recovery, resource admission with an opt-in GPU budget overcommit policy, queueing and cancellation, text SSE, capability-aware Thinking, multimodal image input, persistent conversations, managed image attachments, the local Library, explicit TXT/Markdown/PDF text Library attachments, persistent configuration overrides, schema-driven Settings, CLI configuration/per-load overrides, ASCII-oriented CLI output, and a permissioned but non-executable Tools/Plugins catalog.

Live Qwen3.5 + matching BF16 mmproj acceptance has demonstrated text and image inference after fresh load and repeated SLEEP/WAKE, Thinking separation, streaming, request cancellation, conversation restoration, and explicit unload. This does not imply every dashboard control or every failure path has live browser/hardware acceptance.

## Priority 0 — Chat completion safety and conversation recovery

**High priority; user-reported failure mode identified on 2026-12-07.** A conversation can become unusable when the model emits Thinking/reasoning but exhausts the available context/generation capacity before producing a final answer. A newly created conversation can still infer successfully, indicating that this is not necessarily a global worker or queue outage.

Source tracing on 2026-12-08 confirmed that the custom llama.cpp fork derives reasoning start/end markers from the active chat template and accepts a request-level reasoning token budget. betterVRAMd calculates and forwards a bounded budget, records it on scheduler requests, and treats chat results with no final answer as incomplete conversation turns, including empty results with no emitted reasoning. The subsequent Commander session verified the actual loaded Qwen3.5 worker's reasoning-channel, Thinking-toggle and reasoning-budget capabilities. Thinking ON produced a final answer with a 256-token reasoning budget; Thinking OFF produced a final-only answer. A deliberately oversized prompt returned a distinct context-overflow error, and a smaller follow-up in the same conversation succeeded. An interrupted SSE turn retained partial output and a same-conversation retry succeeded. The latest full Python automated checkpoint is **889 passed in 111.16s** (Session 25); the separately recorded Node checkpoint is **43/43 passed**. The 889-test run is Python-only and does not replace browser, full TTY, or hardware acceptance. Full application browser restoration and the broader interruption/retry matrix remain pending.

Detailed design and fork-specific implementation notes are maintained in [CHAT_REASONING_BUDGET.md](CHAT_REASONING_BUDGET.md), including current implementation state, defaults, limitations, and the remaining acceptance sequence.

1. Source tracing is complete for the main request/stream path. The backend rejects a prompt that still cannot fit after older-turn trimming with a specific context-window error. The API now preserves this as `context_overflow` in streaming and non-streaming Chat instead of collapsing it into a generic inference failure; generation ending at its token/context limit remains a completed-but-incomplete turn. Verify both behaviors against the user's local server binary and model in the authorized acceptance session.
2. API persistence now classifies any completed chat result without a non-empty final answer as `incomplete`, retaining available reasoning and partial output. This includes empty results with no reasoning, which previously could appear as a completed blank assistant message. Verify durable turn reconciliation and request-history restoration for all terminal states.
3. The Chat UI now keeps the composer usable and restores incomplete turns with a clear status. Verify same-conversation follow-up after both live completion and page reload.
4. The browser excludes unanswered incomplete/interrupted pairs and failed/cancelled pairs with no partial answer from subsequent model context while keeping them visible in the transcript; useful failed/cancelled partial output remains available. The live streaming error/cancellation path now applies the same rule immediately, without requiring a page reload. It also retains context-omission accounting when a submitted request fails. Request-history restoration and saved-conversation restoration also treat whitespace-only failed output and completed empty answers as unanswered. The persistent `/turns` API applies the same policy when rebuilding context from SQLite, preserving earlier complete exchanges. Interrupted-turn restoration now has distinct user-facing recovery text. Regression coverage in `tests/test_conversation_api.py` covers incomplete-turn follow-up, terminal-outcome context rules, and retry after a pre-queue submission failure; the full Python suite passes. Context trimming treats each completed user/assistant exchange atomically, and Node regression coverage includes image-byte-budget trimming plus preservation/exclusion of image and Library attachment content across failed turns; the full Node regression suite passes. Source inspection confirms saved-conversation restoration hydrates managed image references before rebuilding in-memory context. Full application browser acceptance of restore, attachment recovery, and follow-up behavior remains outstanding.
5. Initial budget calculation and native/multimodal llama.cpp request propagation are implemented. Defaults are 256 reasoning tokens, a 128-token minimum answer reserve, and an 8-token forced-transition reserve; the effective cap is `min(configured_cap, max_tokens - answer_reserve - transition_reserve)`, clamped at zero. Verify the sampler actually forces the template-specific transition and that final-answer generation continues within the unchanged total `max_tokens`.
6. The Chat UI displays the effective configured cap and answer reserve. The custom llama.cpp fork reports `supports_reasoning_budget` only when its active template parser supplies both start and end tags; betterVRAMd sends the cap only when that capability is true. The local fork now matches `ec3cab9ef`, the server target was rebuilt, and the template capability unit test passes. Confirm capability reporting and forced transitions for the actual loaded model template, and verify unsupported templates degrade safely.
7. Regression tests cover budget arithmetic, manager request assignment (`tests/test_manager_reasoning_budget.py`), llama.cpp native/multimodal payload forwarding, reasoning-only and empty-answer API results, distinct streaming/non-streaming context-overflow errors, streamed incomplete markers, and persistent API follow-up after an incomplete turn (`tests/test_conversation_api.py`). An earlier clean automated checkpoint passed **870 Python tests** and **22 Node tests** across the request-history/streaming/Markdown suites. This is historical evidence, superseded by the later 2026-12-08 collective checkpoint of **882 Python tests** and **43 Node tests** recorded above; the counts represent different runs and must not be combined or treated as equivalent. Both checkpoints predate the measured-memory admission patch. Exact local llama.cpp binary/model-template behavior and full application browser acceptance remained outstanding at the earlier checkpoint.

Acceptance: a context/budget-exhausted reasoning turn is reported as incomplete and recoverable, its conversation remains open to new prompts, and the model has a supported path to produce a final answer within the overall generation/context limits. Genuine worker/runtime failures remain clearly distinguishable and retain their existing recovery behavior.

Priority 0 diagnostic follow-through: Monitoring request details now label empty-answer results as incomplete whether or not Thinking was emitted; reasoning-only results retain their more specific explanation. Source regression coverage is committed and awaits collective validation.

## Priority 1 — Consolidated validation and WebUI acceptance

**Implementation is substantially present.** The default-model live load/inference/SLEEP/WAKE/unload path passed on 2026-12-07. HTTP API/dashboard asset serving and real optional-pypdf parsing passed non-GPU acceptance on 2026-12-07. The user completed a manual browser pass on 2026-12-07: navigation, model listing, Library file management, Chat image attachment preview/removal, and normal-size layout were accepted. Composer editing is now implemented and its focused adapter/static-serving checks pass; interactive browser acceptance, deeper conversation/streaming workflows, multimodal/projector failure injection, and remaining dashboard/hardware scenarios are still outstanding.

1. Browser-accept persistent conversations: create and submit multiple turns, refresh/reopen, switch conversations rapidly, rename/delete, and verify failed/cancelled turns remain recoverable. Conversation-history refreshes now use a latest-request sequence guard so a slower earlier list response or error cannot overwrite a newer refresh; full browser acceptance remains pending. The post-completion Edit/Regenerate metadata refresh also verifies the active conversation, chat-load sequence, and history snapshot before attaching persisted message IDs, preventing a late response from a previous chat from contaminating the newly opened transcript.
2. Browser-accept managed image attachment upload, preview/removal, persisted restoration, and failure handling.
3. Browser-accept explicit Library TXT/Markdown/PDF attachment, document chips, extracted-text limits/errors, saved snapshots, and continuation after the source Library file is deleted.
4. Dashboard request lists now expose Cancel for both queued requests and running requests (with cooperative-cancellation guidance); API-level active and stream cancellation have already passed. Exercise the running-request action against a live worker.
5. Exercise dashboard projector edits, model switching, and failed-recovery feedback against real lifecycle transitions.
6. Verify Settings session Apply versus persistent Save/reset, restart-required notices, token-file path metadata, configuration inventory refresh, and the opt-in GPU budget overcommit switch. Confirm normal budget refusal remains the default; with overcommit enabled, confirm a full-layer request reaches CUDA while RAM and estimator safeguards still reject unsafe/unmodelled configurations.
7. Verify model load/unload and retained-worker recovery failure panels, including preserved registration and retry guidance.
8. User accepted navigation, model listing, Library file management, image attachment preview/removal, and current normal-size layout. Continue with conversation/streaming workflows, keyboard accessibility, responsive sizing, and model-load progress. Model-load lifecycle messages now use polite live announcements for progress and assertive alerts for failures; assistive-technology/browser acceptance remains pending.
9. **Composer editor implemented; keyboard browser checks pass.** The MIT-licensed `@can3p/headless-mde` 0.0.5 is bundled locally with pinned dev-only dependencies and esbuild. The native textarea remains the editing surface and prompts remain plain Markdown text. Ordinary Enter submits; Shift+Enter delegates list continuation to the library and inserts a plain newline when no list rule handles it; Tab indents the current line and Shift+Tab outdents. The adapter preserves IME composition and selected text. The bundle is committed and loaded before `app.js`; the API serves it through the static-asset allowlist. The existing strict CSP remains unchanged. No runtime npm install or CDN dependency. Focused Node adapter tests and the API static-asset/security-header test pass. Headless Chrome 158 browser acceptance now passes 8/8 checks under a strict same-origin CSP meta policy: Enter submission, unordered and ordered Shift+Enter continuation, plain newline fallback, Tab indentation, Shift+Tab outdent, IME handling, and selected-text replacement. The reusable browser harness lives in `tests/browser/composer_editor.html` and `tests/browser/composer_editor.browser.js`. Remaining UI review is visual/accessibility acceptance in the full application and undo behavior. OverType was rejected because it injects style elements and inline styles, conflicting with CSP.
10. Chat transcript polish: removed repetitive visible YOU / ASSISTANT labels; user and assistant messages retain accessible group labels, and each message has an icon-only copy action. The copy action supports streamed assistant responses, plain-text Markdown copying, and user messages with text, Library document names and image attachment markers. Focused Node and API asset tests pass; full application browser acceptance remains outstanding.
11. **Completion statistics implemented.** Completed assistant messages now show end-to-end elapsed time from Send to response completion, the exact generated-token count when supplied by llama.cpp, and the backend-reported generation rate (predicted_per_second). Streaming chat requests ask llama.cpp for its final usage chunk; the backend parses usage and timing metadata and returns it through the API. Non-streaming and image requests use the same metadata path. Missing token/rate values are explicitly shown as unavailable, never estimated. Focused API/backend/SSE tests and the full non-GPU suites pass; live-model/browser acceptance remains outstanding.
12. **Conversation Edit/Regenerate implemented at source level; acceptance pending.** The user approved non-destructive branching on 2026-12-08. SQLite schema v3 stores ancestry and validated retry settings; atomic fork creation copies eligible history with fresh message IDs, preserves the source, and is idempotent by operation ID. Managed images are verified and cloned into branch-scoped storage. `POST /v1/conversations/{id}/branches` supports Edit and terminal-turn Regenerate. The browser now exposes Edit/Regenerate actions, confirmation, attachment-preserving prompt editing, generation-setting restoration, branch ancestry in history, and automatic resubmission only after branch creation succeeds. If branch creation succeeds but opening the new branch fails, the UI now reports that the branch exists and remains in history instead of misreporting a creation failure. Edit/Regenerate also reuses its operation ID when retrying the same intent after an uncertain API response, preventing duplicate branches if the server committed but the response was lost; changing the prompt/settings starts a new operation. The server now stores a SHA-256 request fingerprint in SQLite schema v4 and rejects reuse of that key with changed content or generation settings (HTTP 409), including concurrent retries. New database and HTTP regression coverage passed in the user's combined 109-test run on 2026-12-08. A further dashboard source regression now verifies that a saved-but-unsubmitted branch prompt survives page reload and is resubmitted with its original client message ID and attachment references; it awaits the next collective run. Cancelling an edit of a saved-but-unsubmitted branch prompt now restores the composer to read-only mode, preserving the persisted prompt as the authoritative pending turn; a focused regression test has been added after the latest collective run and awaits the next run. Additional submit-path regressions now verify that pre-persistence failures restore the pending prompt and attachments, while durable submission clears the pending marker and attachment queue; these tests await collective validation. Existing regression coverage is included in the 870-Python/22-Node checkpoint; the newly added sidebar-mutation and reset guards await the next collective run; local browser and failure-cleanup acceptance remain. Conversation-history opening, renaming, and deletion are now all blocked while branch creation is in progress, closing a source-delete race; the new guard has a regression test awaiting collective validation. New Chat/Clear Chat also refuses to discard an unsaved saved-prompt edit, requiring explicit cancellation first; this has its own regression test awaiting collective validation. Chat and branch creation now serialize against model load/unload/recovery, and model lifecycle actions are blocked during branch creation; a regression test covers both directions and awaits collective validation. See [CONVERSATION_EDIT_REGENERATE.md](CONVERSATION_EDIT_REGENERATE.md).
13. Keep browser/mock acceptance distinct from live model and hardware acceptance in all records.
14. **Advanced load options implemented with temporary per-load scope.** Each registered model retains its ordinary one-click Load action and has a collapsible Advanced section for GPU offload policy, context size, and parallel request slots. Blank fields inherit the global Settings defaults. Explicit values apply only to that load/worker lifetime; they do not mutate global Settings or persist in the model registry. The estimator validates the effective options before startup, and the same context/parallel values are passed to placement and the worker. Keep this temporary scope: do not add persistent per-model overrides unless the user separately approves that product change. Remaining work is full application browser acceptance and consolidated regression validation.
15. **WebUI Close Application implemented at source level.** The top-bar action confirms intent and calls `POST /v1/app/shutdown`. The standalone API entrypoint waits for that request, then API teardown closes admission, drains active handlers (including the initiating response), stops the queue consumer, and the entrypoint calls `manager.stop()` to release workers, mappings, and monitors. This is an orderly process exit, not a restart; Restart remains unavailable without a supervisor. Focused API and dashboard source regression coverage exists. Full browser acceptance and an end-to-end standalone-service shutdown check remain pending.

## Priority 2 — Monitoring and operational visibility

1. Preserve selected request/queue diagnostic details while background polling refreshes the Monitoring workspace; avoid resetting expanded/selected request context when the underlying list is refreshed. (Implemented.)
2. Make request lifecycle transitions, worker/model state, and resource snapshots understandable without duplicating the global status bar. A dedicated Monitoring runtime overview now surfaces manager state, active/default model, retained/awake/sleeping/quarantined worker counts, the configured sleeping-worker retention limit, per-worker state/process diagnostics, and lifecycle errors separately from memory meters and request history; browser acceptance remains pending.
3. Ensure empty, stale, unavailable, and failed telemetry states are distinguishable and recoverable. Independent endpoint refresh, stale-endpoint reporting, and manual refresh are implemented. The RAM/VRAM cards reject missing or incomplete measurements instead of presenting them as zero usage. Each card now distinguishes live, stale last-known readings, and unavailable/incomplete telemetry; stale readings retain their last-success timestamp and explain the failed refresh. Source changes and focused regression coverage are included in the user's latest 870-test full Python pass. Browser acceptance remains pending.
4. Keep operational diagnostics separate from persistent conversation history. The Monitoring refresh control now announces manual refresh activity, disables duplicate refreshes, and exposes workspace busy state to assistive technology; background polling avoids repeatedly announcing successful refreshes and only announces a recovery after an error; focused regression coverage is authored and awaits the next local run. Request details also expose the scheduler's effective Thinking budget, backend finish reason, prompt/generated-token usage with missing counts shown as unavailable rather than zero, and an explicit incomplete label when reasoning exists without a final answer, making reasoning-budget outcomes diagnosable without opening persistent conversation history; focused regression coverage is authored and awaits the next local run.

Acceptance: polling does not collapse or replace the user's selected diagnostic context; changing requests or leaving the workspace behaves predictably; API errors use the shared actionable error contract.

## Priority 3 — CLI parity and terminal acceptance

The CLI has a substantial ASCII/JSON/quiet output foundation, shell history/completion, configuration editing, per-load GPU/context/parallel-slot/thread overrides, a no-load `model load --estimate` path, expanded `resource estimate` options, readable grouped `config list` output, manager-independent persistent `config set --persist` and `config reset` recovery paths, and explicit `cache clear` success/current-status output, and explicit unload-all behavior. The full Python regression suite and CLI smoke checks passed on 2026-12-07; a persistent shell successfully loaded the default model, ran inference, exercised automatic SLEEP/WAKE, and unloaded all resources. Finish remaining terminal acceptance rather than redesigning it.

1. Audit command help, argument names, defaults, and error guidance across model, resource, queue, config, cache, run, and chat commands. The interactive shell's Tab completion now includes its built-in help, exit, and quit commands as well as argparse commands/options; Queue history/cancellation descriptions are aligned with lifecycle behavior; human-readable queue history uses a compact operational summary with the actionable `req_id` field matching `queue cancel`, while JSON retains the full `request_id` metadata. Shared GPU policy validation is used by model load and resource estimate. Model load resolves unique case-insensitive registered-name prefixes (including exact names) consistently in interactive, JSON, and non-interactive use; ambiguous prefixes offer a numbered interactive choice and remain prompt-free errors in JSON/non-interactive use; focused regression coverage now explicitly checks the non-TTY no-prompt path. Run now documents the required positional prompt with copyable quoted examples. Both `run --predict` and `chat --predict` reject zero and negative token limits at argument parsing, `queue cancel` rejects non-positive request identifiers, and model-load/resource-estimate context, parallel-slot and thread overrides are range-checked before manager startup; positive-limit parser regression cases are authored but not run; model load and resource estimate include common option examples, and run/chat model defaults are described as active model followed by default model. Focused help-output regression coverage is authored but not run. Model registration help now labels the GGUF path, explains that registration does not load weights, and documents the optional projector plus the subsequent load step; resource estimates label their model argument, and queue cancellation identifies the request ID source. New help assertions cover these explanations and normalize wrapped terminal output before matching phrases. Model info, inspect, default, unload, and unregister now identify their MODEL argument and explain the active-model/all-resources distinction for unload. New parser-tree coverage checks that every leaf command exposes the same --debug/--no-debug/--no-color/--quiet switches, and verifies the model-load estimate and required run-prompt help text. Existing `model load --estimate` coverage verifies that GPU/context/parallel-slot/thread overrides reach the estimator; new cases additionally verify that omitted model names resolve through the configured default and that invalid `--force --estimate` is rejected before model lookup, estimate, or load/wake.
2. Confirm default-model chat works without `-m`; explicit load/unload and `model unload all` retain their documented semantics. The CLI continues to pass an omitted model through to the manager, which resolves active model first and persisted default second; focused regression coverage now checks that contract and the chat help documents `/file` and `/image`.
3. Ensure JSON output is stable and contains no progress/banner text; quiet mode preserves answers, results, JSON, and errors. Set-valued fields are serialized in deterministic sorted order, and strict JSON now rejects NaN/Infinity rather than emitting non-standard numeric tokens. Model-load JSON mode suppresses console lifecycle logs and lifecycle progress so stdout contains only the JSON result.
4. Ensure redirected/non-TTY output has no terminal control sequences and preserves complete values; interactive TTY progress remains concise. Redirected table and lifecycle output have regression coverage that checks actual carriage-return and ANSI escape characters; the management shell and interactive chat now omit banners, prompts, and chat-only notices when stdin is not a TTY so piped output stays clean.
5. Complete shell completion/history/permissions, cancellation exit-code, and piping/redirection acceptance. Readline completion now includes root shell built-ins and filesystem paths for `model register PATH`, `model register ... --mmproj PATH`, and the optional GGUF path accepted by `model load`, including when load options precede the path; tilde-prefixed home paths are preserved in returned candidates. File suggestions are restricted to `.gguf` entries while directories remain navigable. Focused regression coverage checks path filtering and avoids suggesting a second positional model path. Non-TTY shell/chat decoration suppression and redirected-output/strict-JSON regression cases are authored but remain unrun. Queue help now accurately describes all request states and cooperative running-request cancellation. Interactive-shell syntax errors, unknown/incomplete commands, disallowed commands, argparse failures, and non-zero command results now go to stderr; recoverable command failures remain inside the shell but set its eventual process exit status to non-zero. Cancellation status 130 is preserved when a command is interrupted or Ctrl-C is pressed at the shell prompt, including when application shutdown subsequently reports an error; Ctrl-C at the chat prompt now also returns 130, while EOF remains a normal exit. Shell history now opens existing files without following symlinks, verifies the opened object is a regular file, restricts it to mode 0600, and saves through a private temporary file plus atomic replacement; regression coverage includes pre-existing and swapped symlinks. The unique case-insensitive prefix resolver now passes the canonical registered name to the manager. Focused regression coverage is authored but not run.

6. Interactive CLI chat now accepts `/file PATH` for local TXT, Markdown and text-based PDF documents, alongside `/image PATH`. Attachments are included in the next user turn and retained in chat history; `/clear` removes pending attachments and history. The same four-document / 128 KiB combined extracted-text budget applies across the conversation, with a 10 MiB source-file cap and the existing 100-page PDF/no-OCR behavior. Focused regression tests are authored but have not been run.

Acceptance: all CLI commands are discoverable from help, output remains readable in a basic terminal, and script-facing output is deterministic.

## Priority 4 — Multimodal resource accounting and recovery

**Deterministic MTMD recovery/cleanup tests pass; conservative measured admission remains blocked.** The source review corrected helper path resolution, explicit CUDA device selection, and thread-option propagation through manager estimation, fresh load and retained-worker WAKE admission. Automatic reduction uses a copied budget and successful results report the original allocatable limits. Positional `ModelMemoryEstimate` compatibility is preserved. The focused estimator/admission regression group passed (19 tests) and Python compileall passed. Session 7 showed the no-allocation estimate at 3438 MiB against 3478.63 MiB allocatable, but actual device-wide use reached 3771.92 MiB during MTMD initialization. Session 8 independently passed retained-worker lifecycle validation: fresh load, inference, manager-controlled SLEEP, retained-worker WAKE with MTMD reconstruction, inference resumption, second SLEEP, explicit unload and clean VRAM/process release. The Session 7 estimate-versus-peak discrepancy remains unresolved; deterministic MTMD failure/quarantine and cleanup-failure coverage also remain open.

1. Investigate the Session 7 estimate-versus-runtime discrepancy before declaring measured admission accepted. The focused regression group passed (**19 passed**) and compileall passed. On the GTX 1050, llama.cpp's no-allocation estimate rejected 33/33 layers at 4059 MiB and automatic placement selected 24/33; the estimate was 3438 MiB against 3478.63 MiB allocatable. The actual model/context/projector load reached worker-ready state but device-wide VRAM usage reached 3771.92 MiB (323.95 MiB free), approximately 293.29 MiB above the allocatable budget. Determine which runtime allocations are missing from the helper measurement and establish a conservative admission margin. Do not silently relax the configured reserve or alter the user's local config. llama.cpp logged `n_gpu_layers already set by user to 24, abort` from its fit-params path but continued loading; clarify whether this is expected with explicit selected placement. A repeat live admission test should only follow a reviewed explanation and safe test plan.
2. Deterministic mocked MTMD/projector reconstruction-failure recovery is now validated. In Commander Session 11, the two stale estimate fixtures were corrected by adding `gpu_layers=4` only; both previously blocked tests then passed. The recovery test verified quarantine, worker cleanup, mapping release and replacement-load recovery. The cleanup-failure test verified the quarantined worker and mapping remain retained and no replacement load starts when process stop fails. No production source was changed. Actual llama.cpp failure injection on hardware remains untested.
3. Additional fail-closed cleanup coverage passed in Sessions 9 and 11: startup cleanup-timeout, shutdown mapping preservation, and the MTMD-specific stop-failure path all passed. The complete lifecycle test module still has four unrelated stale fixture/assertion failures (38 passed, 4 failed); do not conflate these with the targeted recovery results.
4. Revisit initial VRAM estimates only with measured runtime evidence; keep file-size MMProj headroom distinct from actual MTMD allocations.
5. The 2026-12-08 Commander session did successfully load Qwen3.5 with its matching BF16 mmproj, complete image inference after fresh load, then complete another image inference after manager-controlled SLEEP/WAKE and MTMD reconstruction. Logs showed projector release before main-model VMM unmap. Device-wide VRAM observations were approximately 0 MiB free at peak MTMD initialization, 594 MiB free after projector release, and 3,362 MiB free after main-model VMM unmap. These are device-wide observations, not allocation-level attribution; the worker remained tracked and sleeping.

## Priority 5 — Optional CUDA temporary-pool runtime validation

**Partial validation.** Commander Session 10 confirmed the exact `build-cuda` cache: `GGML_CUDA=ON`, `GGML_CUDA_NO_POOL_VMM=ON`, `GGML_CUDA_NO_VMM=OFF`. Both `test-cuda-vmm` and `test-cuda-vmm-fault` passed. Session 8's live betterVRAMd model-weight SLEEP/WAKE run used this same `llama-server` binary and confirmed VMM weight unmap/restore. Direct allocator-level evidence that ordinary temporary allocations use the legacy pool under representative inference is still outstanding; do not mark P5 complete.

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

### 2026-12-08 validation follow-up

The user's collective Python run reported 826 passed and 15 failed. Implementation fixes and stale test-fixture/assertion updates have been committed for the identified failures. The user's next collective full Python regression run passed: **849 passed in 112.46s** after the model-management help assertion was made insensitive to argparse line wrapping. This closes that validation loop. Remaining Priority 3 work is terminal acceptance of interactive TTY behavior, shell completion/history in a real terminal, help/error guidance review, and piping/redirection checks. No builds, model loads, inference, or GPU operations were performed during this repair pass.

## 2026-12-08 — Final two validation fixture corrections

- The next user-run full suite reported 843 passed and 2 failed.
- Updated the config-list test manager to provide the current value for `worker_max_parallel_requests`, which the human-readable renderer correctly displays when present.
- Updated the lifecycle controller fixture so its cache mock returns an empty cached-model inventory by default. This matches the real cache interface used by unload cleanup.
- These are fixture corrections only; production behavior was not changed in this pass.
- No tests, builds, model loads, or GPU operations were run. Awaiting the user's next collective validation run.


### CLI model-load progress visibility

Interactive lifecycle progress now uses a bold bright-cyan status line with a visible marker, while continuing to update in place. Redirected output remains plain and line-oriented. `--no-color`, `NO_COLOR`, and dumb terminals disable ANSI styling.


### Interactive shell help syntax

The shell's root help now shows prompt-level syntax (`vramd> <command> ...`) instead of executable invocation syntax. Inside the shell, commands may be entered with or without the optional `vramd` prefix. `-h COMMAND` and `--help COMMAND` are normalized to `COMMAND --help`, avoiding argparse's root-help precedence. The executable's own root usage remains unchanged.


## 2026-12-08 collective regression confirmation

- The user's full local Python suite passed: **859 passed in 111.95s**. This confirms the recent CLI help, cache feedback, tilde path-completion, and shell-help assertion corrections alongside the existing regression suite.
- This is Python-suite evidence only; it does not replace pending browser, interactive TTY, live-model, or GPU acceptance. No remote tests or hardware operations were performed.


### 2026-12-08 — Accept all SSE line-ending forms

The browser SSE consumer now recognizes LF, CRLF, and CR event separators, including CRLF pairs split across network chunks. This follows the EventSource framing rules and prevents otherwise valid streams from being reported as interrupted when an intermediary or server uses CR-only line endings. Streamed and non-streamed response-body paths share the same normalization behavior. Regression tests cover chunked CR-only streams and the non-readable-stream fallback. Tests have not been run; include them in the next collective Node/Python validation. No browser, model, or GPU checks were performed.


### 2026-12-08 — Finish SSE streams promptly and validate framing fixtures

The stream reader now cancels its underlying response body as soon as the `[DONE]` event is received, rather than waiting for the server to close the connection. This prevents a completed answer from remaining pending when an upstream stream keeps the connection open. Regression coverage verifies cancellation on `[DONE]`, CR-only separators, CRLF split across chunks, and the response-text fallback. The CR-only fixtures were also corrected to contain actual carriage-return characters. Tests have not been run; include the Node streaming suite in the next collective validation.


### 2026-12-08 — Conversation reset and deletion race guards

New Chat now invalidates an in-progress conversation restore only after all conditions that can reject the reset have passed. Deleting the active conversation is blocked while a chat request, conversation restore, or attachment read is active, preventing destructive history changes from racing active work. Focused source regression coverage has been added; validation and browser acceptance remain pending.
The active-conversation deletion guard also covers saved-prompt edit mode, preventing a successful delete followed by a rejected reset.


### 2026-12-08 — Reconcile stale full-suite assertions

The user's full Python suite reported **875 passed and 3 failed**. All three failures were stale test expectations: one static-asset assertion referenced the former combined model-action guard, and two database assertions expected schema version 3 rather than the current schema version 4. The assertions were updated to match the current guarded click handler and schema. The user reran the three affected tests and all **3 passed in 4.19s**. A full-suite rerun after these corrections remains pending; this does not change the earlier 870-Python/22-Node clean checkpoint or constitute browser/hardware acceptance.


## 2026-12-08 Commander validation update

The first collective Commander session recorded **882 Python tests passed** and **43 Node tests passed**, plus compileall, CLI root/model/resource help and configuration validation. These automated results predate the measured-memory admission changes described under Priority 4.

Live acceptance during this session:
- P0: actual local Qwen3.5 capability reporting, Thinking ON/OFF behavior, bounded reasoning budget, context-overflow error and same-conversation follow-up, and interrupted SSE partial-output/retry behavior passed.
- P1/P2: API conversation CRUD, Edit/Regenerate branch idempotency, image attachment API, status/resource polling, explicit model load/unload and retained-worker SLEEP passed. Full browser UI/accessibility acceptance was blocked because no browser runtime was available to Commander.
- P3: help/config output, JSON estimates, no-load estimate behavior, and piped default-model chat without `-m` passed. Full interactive TTY/shell acceptance remains open.
- P4: fresh image inference and image inference after manager-controlled SLEEP/WAKE with MTMD reconstruction passed. The measured-admission follow-up's focused regression group subsequently passed (**19 passed**) and `compileall` passed in Commander Session 6. This is not hardware/runtime admission evidence. P4 remains open pending a separate live measured-memory admission test; deterministic reconstruction-failure/quarantine testing also remains open.
- P7: TXT Library upload/content/delete passed. PDF upload returned the expected optional-`pypdf`-dependency feedback; PDF extraction and browser acceptance remain open in the current base environment.

The complete per-step evidence and remaining work are in [COMMANDER_VALIDATION_RUNBOOK.md](COMMANDER_VALIDATION_RUNBOOK.md). The user's local `config/default.toml` modification was preserved. The final graceful API shutdown attempt stopped returning Commander results; no force-kill was issued, and API process exit was not confirmed.


### 2026-12-08 — P4 focused measured-memory admission retest

Commander Session 6 passed the focused estimator/admission regression group (**19 passed in 0.31s**) and Python `compileall`. The local `config/default.toml` user modification was preserved. This closes the focused source-regression retest only; it does not validate measured-memory admission against the live GTX 1050 runtime. Next, plan one bounded live P4 admission test. MTMD/projector reconstruction-failure and recovery/quarantine injection remains a separate later P4 objective. See [COMMANDER_VALIDATION_RUNBOOK.md](COMMANDER_VALIDATION_RUNBOOK.md).



### 2026-12-08 — P4 live admission runtime discrepancy (Commander Session 7)

The no-allocation estimator reduced placement from 33/33 to 24/33 GPU layers and reported 3438 MiB VRAM against 3478.63 MiB allocatable. The actual Qwen3.5 + BF16 mmproj load reached worker-ready state, but MTMD initialization observed 3771.92 MiB device-wide VRAM used (323.95 MiB free), approximately 293 MiB above the allocatable budget. The worker was then stopped normally when the one-shot CLI manager exited. This is a successful physical load but a failed conservative-budget prediction; P4 measured admission remains blocked. Next investigate the unaccounted runtime footprint and llama.cpp fit warning before another live test. The local user config was preserved. See [COMMANDER_VALIDATION_RUNBOOK.md](COMMANDER_VALIDATION_RUNBOOK.md).



### 2026-12-08 — P4 retained-worker SLEEP/WAKE validation (Commander Session 8)

A persistent manager loaded Qwen3.5 4B with its BF16 projector and retained the worker after inference-triggered SLEEP. A subsequent inference woke the same worker; llama.cpp logged MTMD reconstruction and `WAKE completed`, then recorded inference timing. A second SLEEP completed. Explicit unload released resources, both registrations remained intact, the manager exited cleanly, no llama-server remained, and GPU usage returned to 67 MiB used / 3941 MiB free. This passes retained-worker lifecycle validation only. The Session 7 measured-admission peak discrepancy remains open, as do deterministic MTMD failure/quarantine and cleanup-failure tests. See [COMMANDER_VALIDATION_RUNBOOK.md](COMMANDER_VALIDATION_RUNBOOK.md).


### 2026-12-08 — P4 deterministic recovery-test checkpoint (Commander Session 9)

The focused four-test group reported 2 passed and 2 failed. The startup cleanup-timeout and lifecycle shutdown-failure tests passed. Both MTMD WAKE failure-injection tests failed at the retained-WAKE admission precondition because their mocked estimate omits `gpu_layers`; they never reached the injected MTMD reconstruction failure. Treat these as incomplete/stale fixtures, not a production recovery failure. No code or fixture changes were made. An idle WSL-side GPU sample showed 33 MiB used / 3975 MiB free and no compute-process rows; this cannot attribute Windows desktop usage. Host-versus-WSL VRAM accounting remains an unmeasured follow-up. See [COMMANDER_VALIDATION_RUNBOOK.md](COMMANDER_VALIDATION_RUNBOOK.md).


### 2026-12-08 — P5 CUDA temporary-pool checkpoint (Commander Session 10)

Confirmed `GGML_CUDA_NO_POOL_VMM=ON` and `GGML_CUDA_NO_VMM=OFF` in the exact `build-cuda` cache. `test-cuda-vmm` and `test-cuda-vmm-fault` both passed. The same binary was used in Session 8's live model-weight SLEEP/WAKE validation. This is partial validation only; temporary allocations were not directly instrumented to prove legacy-pool usage. See [COMMANDER_VALIDATION_RUNBOOK.md](COMMANDER_VALIDATION_RUNBOOK.md).


### 2026-12-08 — P4 deterministic recovery checkpoint (Commander Session 11)

The two authorized MTMD test fixtures were corrected to return `gpu_layers=4`. The focused recovery/cleanup group passed **4/4**. Both injected WAKE reconstruction-failure paths now execute: successful quarantine/cleanup/replacement recovery and fail-closed retention when worker stop fails. The full lifecycle test module reported **38 passed, 4 failed** due to separate stale fixtures/assertions, left untouched. P4 overall remains partial because live measured admission still has the Session 7 peak-VRAM discrepancy. See Session 11 in [COMMANDER_VALIDATION_RUNBOOK.md](COMMANDER_VALIDATION_RUNBOOK.md).


### 2026-12-08 — Full Python regression checkpoint (Commander Session 12)

The full Python suite on `vmm-sleep-wake` commit `79bcf6e` reported **880 passed, 9 failed in 116.76s**. The failures comprise one brittle dashboard source-text assertion, one manager retained-worker test whose fake worker lacks shutdown configuration, three multi-model tests with stale worker/config doubles or outdated call expectations, and four lifecycle tests already detailed in Session 11. No fixtures or production files were changed. Treat these as unresolved test-contract failures pending scoped test-only triage and runtime reproduction where needed, not as confirmed production defects. The targeted MTMD recovery/cleanup tests remain passed (4/4). P4 is still blocked by measured-admission peak VRAM discrepancy. See Session 12 in [COMMANDER_VALIDATION_RUNBOOK.md](COMMANDER_VALIDATION_RUNBOOK.md).


### 2026-12-08 — Full Node regression checkpoint (Commander Session 13)

The current Node regression suite passed **43/43** using `node --test tests/test_*.js tests/test_*.mjs`. Chat context, composer keyboard/IME, Markdown, message actions, request history, and SSE behavior are covered. This is automated Node regression evidence only; full application browser/accessibility acceptance remains open. See Session 13 in [COMMANDER_VALIDATION_RUNBOOK.md](COMMANDER_VALIDATION_RUNBOOK.md).


### 2026-12-08 — Interactive CLI smoke acceptance (Commander Session 14)

A persistent CLI shell passed basic TTY command dispatch for `help`, `version`, `status`, `model list`, and `resource budget`, and exited cleanly. No model load or inference was performed. Tab completion/history, cancellation, shell redirection/piping, and explicit load/unload workflows remain outstanding. See Session 14 in [COMMANDER_VALIDATION_RUNBOOK.md](COMMANDER_VALIDATION_RUNBOOK.md).


### 2026-12-08 — CLI Tab/history acceptance attempt (Commander Session 15)

Commander could not forward raw Tab or Up-arrow key events; its interactive input submitted each payload as a complete command line. The resulting invalid-command responses do not establish an application defect. Tab completion/history remain unvalidated and require a real terminal interaction path. See Session 15 in [COMMANDER_VALIDATION_RUNBOOK.md](COMMANDER_VALIDATION_RUNBOOK.md).


### 2026-12-08 — CLI help entry points and compile check (Commander Session 16)

Root and all ten command-group `--help` entry points returned successfully, and Python `compileall` passed. This verifies parser/help execution and syntax compilation, not detailed help-text correctness. Interactive Tab/history still require a raw-key terminal path. See Session 16 in [COMMANDER_VALIDATION_RUNBOOK.md](COMMANDER_VALIDATION_RUNBOOK.md).


### 2026-12-08 — Configuration and read-only JSON CLI acceptance (Commander Session 17)

Configuration validation passed. Read-only `model list --json` and `resource budget --json` returned structured, consistent model/resource data, and their managers shut down cleanly. No model was loaded or inference submitted. See Session 17 in [COMMANDER_VALIDATION_RUNBOOK.md](COMMANDER_VALIDATION_RUNBOOK.md).


### 2026-12-08 — Queue/cache read-only JSON acceptance (Commander Session 18)

Queue status/list and cache status JSON paths passed; the scheduler and cache were empty, and each manager-backed command shut down cleanly. Destructive cancel/clear operations were not exercised. See Session 18 in [COMMANDER_VALIDATION_RUNBOOK.md](COMMANDER_VALIDATION_RUNBOOK.md).


### 2026-12-08 — CLI invalid argument rejection (Commander Session 19)

Parser-level validation rejected zero token limits, zero queue request ID, zero worker threads, and a 511-token context with exit code 2 and actionable minimum-value messages. No manager or model operation was started. See Session 19 in [COMMANDER_VALIDATION_RUNBOOK.md](COMMANDER_VALIDATION_RUNBOOK.md).


### 2026-12-08 — Multimodal estimate-only CLI validation (Commander Session 20)

The Qwen3.5 4B + BF16 projector estimate-only load returned 24/33 GPU layers and 3438 MiB estimated VRAM against 3462.09 MiB available, including llama.cpp's no-allocation model/context/compute/projector breakdown. Follow-up status confirmed no model or worker was loaded. This validates the no-load estimate path only; the live MTMD peak discrepancy remains unresolved. See Session 20 in [COMMANDER_VALIDATION_RUNBOOK.md](COMMANDER_VALIDATION_RUNBOOK.md).


### 2026-12-08 — llama.cpp model VMM transaction regression (Commander Session 21)

`test-model-vmm-transaction` passed **1/1** in the existing CUDA build tree. This adds transaction-level VMM regression evidence; it does not replace the missing allocator-level proof for ordinary temporary allocations, so P5 remains partial. See Session 21 in [COMMANDER_VALIDATION_RUNBOOK.md](COMMANDER_VALIDATION_RUNBOOK.md).


### 2026-12-08 — Consolidated VMM CTest group (Commander Session 22)

The existing CUDA build tree passed `test-model-vmm-transaction`, `test-cuda-vmm`, and `test-cuda-vmm-fault` (**3/3**). This consolidates targeted VMM regression evidence; allocator-level proof for ordinary temporary allocations remains outstanding, so P5 is still partial. See Session 22 in [COMMANDER_VALIDATION_RUNBOOK.md](COMMANDER_VALIDATION_RUNBOOK.md).


### 2026-12-08 — Explicit full-GPU placement rejection (Commander Session 23)

The Qwen3.5 4B explicit `--gpu max` estimate was rejected before allocation because llama.cpp measured 4059 MiB VRAM against 3462.09 MiB allocatable; post-check confirmed no worker/model was loaded. This validates fail-closed explicit placement preflight, not conservative automatic live admission. See Session 23 in [COMMANDER_VALIDATION_RUNBOOK.md](COMMANDER_VALIDATION_RUNBOOK.md).


### 2026-12-08 — P4 automatic measured-admission repeatability (Commander Session 24)

The Qwen3.5 4B + BF16 mmproj automatic load reached ready and unloaded cleanly. During 408 `nvidia-smi` samples over 67.157 seconds, maximum reported use was 3133 MiB / minimum free 875 MiB; betterVRAMd reported 3221.6 MiB used after readiness. This did not reproduce Session 7's 3771.92 MiB peak. The earlier peak and an approximately 88.6 MiB difference in used-memory counters remain unexplained, so conservative measured admission is still not accepted. See Session 24 in [COMMANDER_VALIDATION_RUNBOOK.md](COMMANDER_VALIDATION_RUNBOOK.md).

### 2026-12-08 — Full Python regression checkpoint

The complete local Python suite passed **889/889 in 111.16s** after the authorized test-only corrections. The focused dashboard/manager/multi-model/SLEEP-WAKE group passed **175/175 in 1.71s** immediately beforehand. This supersedes the 880 passed / 9 failed checkpoint; the nine failures were stale test contracts corrected in test files only. No production source, configuration, or build changes were made in that correction pass. The last separate Node result remains 43/43; Node was not included in this Python run. Browser, TTY, and P4/P5 hardware acceptance remain separate work. See Session 25 in [COMMANDER_VALIDATION_RUNBOOK.md](COMMANDER_VALIDATION_RUNBOOK.md).
