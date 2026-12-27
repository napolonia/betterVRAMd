# Tool-result Summarisation — Slice Plan (TEMP)

**Branch:** `vmm-sleep-wake`  
**Status:** Slices 0, 1, 2, and independent Slice 2.a are complete and user-validated. Independent History UI work is recorded as Slice 2.b.

## Goal

Resume the existing Tool-result summarisation work. The summarisation path was previously developed in part, then deliberately disabled while text-first/context work and other priorities were completed. Reuse and verify that work rather than creating a parallel pipeline.

The feature must allow each Tool to opt into Tool-call/result summarisation, with the effective preference controlled through Toolbox settings. When enabled, the Tool exchange must participate in each applicable existing Context summary strategy according to that strategy's own trigger and eligibility rules. This is broader than the active overflow-reduction path alone, but does not mean every Tool exchange is summarised unconditionally. Generated summaries must be available through the existing summary persistence/retrieval experience, including the Chat Summaries popup where applicable.

## Decisions and requirements

- A Tool may declare the boolean `summary_enabled` setting in its manifest.
- If a Tool's manifest does not declare `summary_enabled`, its Toolbox default is **disabled**.
- A manifest declaration supplies the Tool's default; Toolbox must allow the user to override it per Tool.
- The setting belongs in **Menu → Toolbox → Settings → the list of Tools → that Tool's settings**. It is not a global setting and must not be placed in Chat Configure.
- Keep this preference distinct from Tool enabled/disabled state, auto-start preferences, and ordinary Tool configuration.
- Preserve the original Tool call and result in canonical conversation history. A summary is derived data and must never overwrite or replace the canonical source.
- When summarisation is disabled for a Tool, do not generate or substitute a summary for its results.
- Reuse the existing active Tool-result summary machinery where it is correct. Verify its contracts and current dormant/disabled state before activating it.
- Keep Tool-result summarisation separate from final assistant-response summarisation (Dedicated Summary / Strategy 3).
- Toolbox owns the per-Tool preference and exposes its effective value. The Worker/Context Management owns deciding when and how to summarise a result. Toolbox does not prepare model context.
- Do not silently drop or truncate protected Tool exchanges to make a request fit.

## Tasklist and implementation slices

### Slice 0 — Reconcile existing work (inspection only)

- [x] Inspect the current branch implementation, tests, and documentation for the previously built active Tool-result summarisation path.
- [x] Identify exactly what was implemented before it was disabled, why it is disabled, and which paths are currently production-wired.
- [x] Trace how a completed Tool result reaches the Worker and how Context Management rebuilds the next inference candidate after a Tool result.
- [x] Verify existing source identity/fingerprint, summary artifact validation, persistence/cache behaviour, and candidate provenance.
- [x] Identify the existing Toolbox per-Tool settings persistence and Settings UI extension points.
- [x] Record reusable code, gaps, stale tests, and any design conflicts. Do not change code in this slice.

### Slice 1 — Manifest default and per-Tool Toolbox setting

- [x] Add optional boolean `summary_enabled` to Tool component manifest validation and normalized manifest data.
- [x] Treat an omitted field as `false`; reject invalid non-boolean values.
- [x] Surface the manifest default and effective value through the Toolbox Tool data/API contract.
- [x] Add a per-Tool setting under **Menu → Toolbox → Settings → [Tool] settings**.
- [x] Persist the user's override per plugin/component identity, separately from Tool activation, auto-start, and ordinary Tool configuration.
- [x] Define and test precedence: explicit user override wins; otherwise use the manifest value; if the manifest field is absent, use `false`.
- [x] Ensure existing Tools without the field remain disabled by default and existing Toolbox preferences migrate/continue safely.
- [x] Add focused manifest, persistence/API, and UI tests.
- [x] Review and verify Slice 1 before authorising Slice 2.

### Slice 1 implementation record

- Added optional Tool manifest field `summary_enabled`. Validation accepts only an actual JSON boolean and normalizes omission to `false`.
- Added `ToolSummaryPreferenceStore` in its own SQLite database (`tool-summary-preferences.sqlite3`), keyed by `(plugin_id, component_id)`. A stored boolean is an explicit user override; deleting the row (`null`) restores the current manifest default.
- Existing plugin `config.json`, ordinary Tool settings, global availability, chat selection, and Auto-start storage/behaviour are unchanged. No migration of those existing preferences is required because the new preference is isolated.
- `GET /v1/plugins/tools` now returns `summary_enabled_default`, `summary_enabled_override`, and effective `summary_enabled`. `POST /v1/plugins/tools/summary-preference` validates the installed Tool identity and sets or clears its override.
- Toolbox Settings now exposes a per-Tool checkbox and a **Use manifest default** reset control. The UI explains that the setting is used only when Context Management needs to reduce an oversized inference context.
- Added manifest validation tests, dedicated preference-store tests, API tests for default/override/reset and Tool-list values, and Toolbox UI contract tests.
- No Worker or Context Management code was changed. No summary generation was enabled by this slice.
- User validation: `.venv/bin/python -m pytest tests/test_plugin_manifest.py tests/test_tool_summary_preferences.py tests/test_api_server.py` → **388 passed**; `node --test tests/test_toolbox_navigation.js` → **19 passed**. User also confirmed the Toolbox UI review.
### Slice 2 — Worker effective-setting integration

**Status:** Implemented and committed; awaiting user validation. This slice is independent of Slice 2.a.

- [x] Resolve the effective per-Tool `summary_enabled` preference from the trusted request catalog, manifest default, and Toolbox override; carry it through immediate and approval-resumed Worker outcomes.
- [x] Pass the preference into the Worker and Context Management path for each completed Tool call without changing the native Tool-result IPC payload.
- [x] Gate active Tool-result summary generation per originating Tool, independently of historical-chat summarisation.
- [x] Ensure disabled Tools never trigger summary generation or summary substitution; absent manifest declarations remain disabled unless explicitly overridden.
- [x] Ensure enabled Tools can use the existing overflow-only active Tool-result summary path.
- [x] Preserve call IDs, Tool names, exact source identity, original result content, canonical history, and candidate provenance.
- [x] Add focused tests for enabled, disabled, absent-manifest-setting, and mixed enabled/disabled Tools in one turn, plus Worker and approval handoff.
- [x] Verify there is no active Tool-result summary cache to reuse: each generation uses the pinned original result and its exact SHA-256 source identity, so cross-result cache reuse is not possible.
- [x] User ran the focused Context/Worker tests: **61 passed**. User also ran the focused API preference tests: **5 passed, 248 deselected**. Slice 2 is validated and closed; Slice 3 remains a separate slice requiring review/authorisation.

Implementation record:
- `vramd/api/server.py` resolves the model-facing function name through the request's private Tool catalog, then reads the effective preference from the installed Tool manifest and dedicated override store. Lookup failures fail closed to disabled.
- The live-turn registry carries the preference through immediate results and stores it with pending approvals so approval-resumed results retain the original dispatch-time setting.
- `WorkerProcess` keeps the preference in an ephemeral `(turn_id, tool_call_id)` map. It strips this application-only field before sending the existing native Tool-result IPC payload, then enriches the next managed `context_prepare` event from that trusted map. The map is cleared when the logical turn ends.
- `ManagedContextSessionStore` records the preference in derived Tool-result provenance and only considers explicitly enabled completed results. Active Tool summarisation has an independent production gate; historical-chat summarisation remains disabled.
- Active Tool-result summaries are still generated from the pinned original result. Their existing source identity includes the exact result hash; no active Tool-result summary cache exists.
- Focused tests were added/updated in `tests/test_context_session.py`, `tests/test_worker_process_integration.py`, `tests/test_worker_turn_registry.py`, and `tests/test_api_server.py`. Tests have **not** been run by the assistant; the user performs verification. User validation: `tests/test_context_session.py`, `tests/test_worker_process_integration.py`, and `tests/test_worker_turn_registry.py` → **61 passed in 2.25s**; focused `tests/test_api_server.py` preference selection → **5 passed, 248 deselected in 10.91s**.

### Slice 2.a — Preserve expanded Toolbox Tool settings after refresh (independent UI fix)

- [x] Capture the currently expanded per-Tool Settings panels before the list is rebuilt.
- [x] Restore expansion state by stable `(plugin_id, component_id)` identity after refresh.
- [x] Add a focused WebUI regression contract for capture-before-rebuild and identity-based restoration.
- [x] User-reported JavaScript regression suite: **20 passed, 0 failed, 0 skipped**.
- [x] User confirmed live in the WebUI that changing a Tool setting leaves that Tool's settings panel open.

Implementation record:
- `renderToolboxSettings` now captures open Tool disclosure keys before `list.replaceChildren()` and restores each panel's `open` state when its Tool row is recreated.
- The fix is isolated from Worker/Context Management integration and does not change any Tool setting or refresh semantics.
- User validation: JavaScript regression suite **20 passed, 0 failed, 0 skipped**; user also confirmed the behaviour live in the WebUI. Slice 2.a is closed.
### Slice 2.b — History page delete progress and recency-group selection (independent UI fix)

**Status:** Implemented, tested, and user-validated; closed. This is unrelated to Tool-result summarisation and remains a separate UI slice.

**Grouping decision:** Keep the existing recency buckets (Today, Yesterday, Previous 7 days, Earlier this month, Earlier this year, and year groups). Each displayed group gets its own Select all control. This does not change grouping to individual calendar dates; a more detailed History filtering/grouping system can be considered separately in the future.

- [x] In **History menu → History page**, update the existing operation popup progressively while a delete action is running, rather than showing the user an update only when deletion finishes.
- [x] Reuse the progress-feedback behaviour already implemented for **Current chats** bulk deletion, including per-conversation progress and completion/failure feedback.
- [x] Add a **Select all** checkbox/control for each currently displayed History recency group.
- [x] Selecting a group's control selects only the history entries belonging to that displayed group; it must not select entries from other groups.
- [x] Keep each group's selection state accurate when individual entries are selected/deselected, when a group is fully selected, and when only some entries are selected.
- [x] Preserve existing delete confirmation, selection, and deletion semantics; this slice changes progress feedback and group-level selection only.
- [x] Add focused WebUI regression coverage for group selection state and progressive bulk-delete feedback.
- [x] User ran `node --test tests/test_webui_chat_interactions.js`: **84 passed, 0 failed**. User also confirmed both behaviours work in the live WebUI.

Implementation record:
- `renderConversationHistory` retains the existing recency buckets and adds a Select all checkbox to each group heading. Each checkbox selects only the rows rendered in its own group; checked and indeterminate states are recalculated from the shared selected-ID set after every render.
- The existing top-level Select all remains scoped to the current filtered results and continues to work alongside group-level and individual selection.
- `deleteSelectedHistoryConversations` now starts the established operation popup after confirmation, updates progress for each conversation, and reports completion or partial failure through the same feedback mechanism used by Current chats deletion. Existing confirmation, active-chat/preview handling, and successful-ID cleanup are preserved.
- User validation: `node --test tests/test_webui_chat_interactions.js` → **84 passed, 0 failed**. User confirmed the live WebUI behaviour. The assistant did not run tests.

### Slice 3 — Complete Tool-result summary lifecycle

**Status:** Implementation in progress; reopened after the previous overflow-only closure was found incomplete.

**Corrected scope:** Complete the Tool-result summary lifecycle. This is a Tool-specific derived summary path, not an expansion of ordinary user/assistant per-message summaries or Dedicated Summary. The existing per-message and aggregation strategies retain their current eligibility and triggers.

**Decisions carried forward from TODO section 14:**

- Preserve every assistant Tool-call message exactly as emitted, including structured call JSON, name, arguments, call ID, and protocol relationship. Tool calls themselves are not rewritten or summarised.
- A Tool's effective `summary_enabled` preference controls whether its successful completed result is summarised. Manifest omission defaults to disabled; an explicit Toolbox override takes precedence.
- Generate the Tool-result summary after successful completion, before the resumed inference proceeds, whether or not the current context is near its budget limit.
- Persist the derived summary against the durable Tool event and exact source identity. It is additional data, never a replacement for the canonical Tool result.
- Keep the original Tool result in the inference candidate when it fits. If the existing Context fallback sequence reaches active Tool-result reduction, substitute the already-generated/reused summary at that existing position. Do not change Strategy 1/3/0 ordering or triggers.
- Expose persisted Tool-result summaries in the Chat **Summaries** popup, linked to the Tool name, call ID, and durable Tool event.
- Keep final assistant-response summarisation independent. Do not require the final assistant summary to repeat Tool details already represented by a Tool-result summary.

**Implementation checklist:**

- [ ] Carry durable Tool-event identity through immediate and approval-resumed Worker handoffs into trusted Context provenance.
- [ ] Generate a bounded summary for each opted-in successful completed Tool result before resumed inference, regardless of context pressure. Fail open: summary failure must not block the chat or alter the original result.
- [ ] Persist and validate the summary against the durable Tool event and exact source identity; reuse only a matching artifact.
- [ ] Use the saved artifact for active inference-candidate substitution only when the existing overflow fallback reaches the active Tool-result path. Preserve the existing fallback position and source-pinned candidate-only replacement.
- [ ] Keep Tool calls, Tool arguments, canonical Tool results, and canonical conversation history unchanged.
- [ ] Extend the existing conversation Summaries API and popup with a separate Tool-result summaries section.
- [ ] Add content-free diagnostics for generated, reused, skipped, failed, and substituted Tool-result summaries, including reason, stage, call/event identity, and source hash.
- [ ] Add focused regression coverage for immediate and approval-resumed identity handoff, proactive generation when context fits, disabled/default/override behaviour, persistence and source mismatch, reuse, overflow substitution, popup rendering, and canonical source preservation.
- [ ] Review the complete lifecycle and test results with the user before closing Slice 3.

**Explicitly unchanged:** ordinary user/assistant Strategy 1 eligibility, Strategy 3 deterministic aggregation, Strategy 0 ordering, Dedicated Summary, Tool execution/approval semantics, and canonical Tool-call/result history.

**Partial work already present before this correction:** per-Tool effective-setting resolution, original Tool-result pinning, source identity validation, candidate-only substitution, and the previous overflow fallback path. The earlier implementation generated only when that fallback reached the Tool result and did not persist the summary; those limitations are what this slice completes.

### Slice 3.a — Library page search and preview fix (independent WebUI work)

**Status:** Implemented, regression-tested, and live-verified by the user; closed. This remains an independent UI slice, unrelated to Tool-result summarisation and Context Management.

**Scope and implementation:**

- [x] Add a search field to the **Library** page that filters the currently loaded image/document rows by name and type.
- [x] Make matching case-insensitive and update the visible list as the user types.
- [x] Search the filename, extension, MIME type, and derived `image`/`document` category without changing the underlying `libraryRows` data.
- [x] Preserve the existing empty-library state and provide a distinct no-matches state.
- [x] Inspect the Library preview URL lifecycle and both server Content Security Policy declarations.
- [x] Allow `blob:` in `img-src` while keeping the other CSP directives unchanged.
- [x] Guard overlapping preview requests with a sequence ID. Track the displayed file separately from a pending preview request so deleting either invalidates the relevant preview safely.
- [x] Release image object URLs after detaching the image source when closing the preview, switching to a text preview, deleting the previewed/requested file, navigating away from Library, or leaving the page. When replacing an image preview, assign the new URL before revoking the previous URL so the displayed image is not invalidated.
- [x] Add focused WebUI regression contracts for search and preview lifecycle, plus an API static-asset test for the CSP directive.
- [x] User ran the focused regression tests: `node --test tests/test_webui_chat_interactions.js` (86 passed) and `.venv/bin/python -m pytest tests/test_api_server.py -k static_web_assets_are_served_with_security_headers` (1 passed, 252 deselected).
- [x] User confirmed Library search and image previews work in the running WebUI.

**Implementation record:**

- Search is client-side over the rows currently loaded in the Library list. Rows loaded through **Load more** are included as they are appended. Matching checks filename, extension, MIME type, and the derived image/document category; it does not mutate the source rows or affect Library storage.
- The empty Library message remains tied to there being no stored rows. A non-empty Library with zero visible matches displays **No Library files match this search.**
- Both HTML/static and JSON responses now send `img-src 'self' data: blob:`; scripts, styles, connections, objects, base URI, and frame ancestor restrictions are unchanged.
- Preview request sequencing prevents a slower earlier fetch from replacing a newer preview. Object URLs are revoked only after the image is detached or a replacement URL is assigned.
- Regression coverage was added to `tests/test_webui_chat_interactions.js` and `tests/test_api_server.py`. The assistant has not run tests.

**Explicitly out of scope:** changes to Library storage/API semantics, document parsing/rendering redesign, unrelated Library UI changes, and all Tool-result summarisation or Context Management behaviour.

**Acceptance:** Users can find loaded images and documents by name or type, and selecting Preview displays the actual image without a CSP violation.

### Slice 4 — End-to-end verification and documentation

**Status:** Blocked until corrected Slice 3 is complete and reviewed.

- [ ] Exercise complete chat turns covering each applicable Tool-call/result summary strategy and its actual trigger.
- [ ] Exercise a Tool with no manifest declaration and verify it remains disabled by default.
- [ ] Exercise a user override in Toolbox Settings and verify it survives restart.
- [ ] Verify generated/reused Tool-call/result summaries appear in the Summaries popup with correct call/result identity.
- [ ] Verify the original Tool call/result remain unchanged in persisted canonical history.
- [ ] Verify each strategy runs only when its own trigger and effective Tool preference permit it; verify skip reasons when it does not run.
- [ ] Verify final assistant-response summarisation remains independent.
- [ ] Run targeted tests first, then the agreed broader test set.
- [ ] Reconcile permanent architecture/design documentation and remove this temporary slice document only when its decisions and results have been transferred.

## Slice 0 findings - inspection complete

### Existing active Tool-result path

- `vramd/worker/context_session.py` captures completed active-turn Tool results in `_collect_active_tool_result_sources`. It links each result to the assistant Tool-call name, Tool-call ID, turn ID, completion status, original message, and provenance.
- Tool continuation is accepted as the next managed Context stage. `_extend_active_turn_provenance` derives trusted provenance for newly appended assistant Tool-call and Tool-result messages from active Tool outcome metadata; caller-supplied descriptors for those new rows are provisional.
- The session pins the original Tool result separately in `active_tool_result_sources`. Candidate substitution changes only the inference candidate message and provenance. The pinned original remains available for later stages, and a later summary is generated from that original rather than from a prior summary.
- Active Tool-result summarisation is an overflow-only reduction path. It runs after earlier Context reduction paths have been attempted, and only completed Tool results are eligible. Failed/denied Tool outcomes are not summarised.
- `vramd/worker/process.py` constructs the production `ManagedContextSessionStore` with historical `summarization_enabled=False` and `active_tool_summarization_enabled=True`. The active Tool-result strategy therefore has its own production gate and is independently enabled; historical-chat summarisation remains separately gated.
- The summary generator is bound to the owning native model-turn request through `_summary_generator_for_session`, preserving request correlation for summary IPC.

### Source identity, validation, persistence, and provenance

- `active_tool_result_source_identity` binds a summary to the logical turn ID, Tool-call ID, Tool name, completed status, and SHA-256 of canonical JSON containing the exact result content.
- `active_tool_result_source_material` serializes the Tool name and exact result content as summary input. The summarizer prompt treats source material as untrusted data.
- The shared `ContextSummarizer` and `validate_summary_artifact` support the `active_tool_result` source type and validate generated/persisted artifact shape, purpose, source type, and exact source identity.
- The current active Tool-result path does **not** persist or cache active-result summary artifacts. It generates summaries in the active Worker session and records source hash and summary request ID in candidate provenance. The existing `ContextSummaryPersistenceAdapter`/summary persistence flow is for historical canonical-chat summaries, not active Tool-result summaries.
- Candidate provenance changes from `native_tool_result` to `native_tool_result_summary`, retaining Tool-call correlation and completed status and adding Tool name, source SHA-256, and summary request ID. The canonical Tool result is not overwritten by this candidate substitution.
- Existing tests cover exact-source preservation, repeat summarisation from the original source, multiple Tool results, oversized results reduced in stages, generation failure preserving the original, and exclusion of failed Tool results. Relevant tests are in `tests/test_context_session.py`; shared identity/artifact tests are in `tests/test_context_summarization.py`.

### Toolbox settings extension points

- At the Slice 0 inspection point, manifest validation did not accept or surface `summary_enabled`. Slice 1 has now added it to the Tool allow-list and normalized manifest data.
- The component catalog in `vramd/plugins/components.py` still does not carry this preference. The Toolbox Tool-list API reads the validated manifest directly, so extending the general component catalog was not necessary for Slice 1.
- Toolbox exposes installed Tool rows through `GET /v1/plugins/tools`, ordinary per-plugin configuration through `GET/POST /v1/plugins/{plugin_id}/config`, and the separate global Auto-start master through `/v1/plugins/settings`.
- Ordinary Tool settings are persisted by `PluginConfigStore` in a per-plugin `config.json`. Current ordinary settings are component-declared, but values are read/written in the plugin-wide configuration object. Auto-start preferences use the separate `bettervramd_auto_start_tools` key in that same plugin configuration object.
- The Settings UI is in `vramd/web/app.js`, in `renderToolboxSettings`, `refreshToolboxSettings`, and related save handlers. It already renders a list of Tool rows with global availability and per-Tool Auto-start controls, making this the correct UI location to extend. Ordinary manifest `config_schema` controls are rendered separately from those preference controls.
- Existing focused coverage is in `tests/test_plugin_manifest.py`, `tests/test_plugin_config_schema.py`, `tests/test_plugin_configuration.py`, and `tests/test_toolbox_navigation.js`.

### Slice 0 gaps and design points - reconciled by Slice 1

- The missing manifest field, normalized Tool property, Toolbox API values, dedicated user override, and per-Tool Settings control identified in Slice 0 have been implemented in Slice 1.
- The existing active Tool-result summary machinery still has no per-Tool eligibility input. Its current gate remains the session-wide `summarization_enabled` boolean; per-Tool Worker integration is intentionally deferred to Slice 2.
- Active Tool-result summary artifacts have no persistence/cache path. The current implementation regenerates from the pinned original source when a later stage needs another reduction. This is existing behaviour, not a requirement to add a cache in Slice 1.
- Slice 1 implements the separate stable `(plugin_id, component_id)` override in `tool-summary-preferences.sqlite3`, without coupling it to ordinary Tool settings, Tool availability, or Auto-start.
- Existing active Tool-result tests still validate the dormant summarisation mechanism. Slice 1 adds preference persistence/API/UI tests; per-Tool opt-in/opt-out and mixed-Tool inference-path tests belong to Slice 2.
- No implementation files were changed during Slice 0.
## Explicit non-goals

- Do not change Tool execution, approval, activation, or auto-start semantics.
- Do not move context preparation or summarisation responsibility into Toolbox.
- Do not replace canonical Tool results with summaries in conversation storage.
- Do not couple this feature to final assistant-response summarisation.
- Do not introduce unconditional summarisation of every Tool result without a separate decision.
- Do not implement any slice before its scope and acceptance criteria have been discussed and agreed.

## Current implementation note

The branch review found dormant active Tool-result summarisation infrastructure in `vramd/worker/context_session.py` and `vramd/context/summarization.py`. In particular, active Tool-result source identity/material helpers and candidate-generation flow already exist, while the production session store is currently constructed with summarisation disabled. Slice 0 must verify the complete current call path and tests before deciding what can be reused. This note is an inspection lead, not an assertion that the existing implementation is complete or correct.

## Working rule

Discuss and agree on one slice at a time. This document is a task plan, not implementation authorisation.
