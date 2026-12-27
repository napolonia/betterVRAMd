# Tool-result Summarisation — Slice Plan (TEMP)

**Branch:** `vmm-sleep-wake`  
**Status:** Slices 0, 1, 2, 2.a, 2.b, and 3 are complete and user-validated. Slice 3.b is the next planned implementation slice for the Dedicated IPC rename.

## Goal

Resume the existing Tool-result summarisation work. Reuse the existing Context summary and persistence paths rather than creating a parallel pipeline.

Every dispatched model Tool call is saved as its own compact JSON summary when the durable Tool event is created. This call-JSON record is saved regardless of the Tool's `summary_enabled` preference. After the Tool executes, the effective per-Tool `summary_enabled` preference controls whether a completed result is summarised. The result summary is generated from the Tool result, saved separately against the same Tool call/event, and shown beside the call JSON in the existing Summary Catalog.

When the existing message-summary aggregation strategy runs, its aggregation must include the saved Tool-call JSON and any saved Tool-result summaries alongside the existing historical message summaries. Do not change that strategy's trigger or ordering. The existing active Tool-result overflow-reduction path remains separate.

## Decisions and requirements

- A Tool may declare the boolean `summary_enabled` setting in its manifest.
- If a Tool's manifest does not declare `summary_enabled`, its Toolbox default is **disabled**.
- A manifest declaration supplies the Tool's default; Toolbox must allow the user to override it per Tool.
- The setting belongs in **Menu → Toolbox → Settings → the list of Tools → that Tool's settings**. It is not a global setting and must not be placed in Chat Configure.
- Keep this preference distinct from Tool enabled/disabled state, auto-start preferences, and ordinary Tool configuration.
- Preserve the original Tool call and result in canonical conversation history. A summary is derived data and must never overwrite or replace the canonical source.
- The Tool-call JSON summary is always saved for a dispatched model Tool call, independently of `summary_enabled`.
- When `summary_enabled` is disabled for a Tool, do not generate or substitute a summary for its result.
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
- [x] Verify the overflow candidate path regenerates from the pinned original exchange; the separate proactive saved-summary path reuses only an exact source-identity match.
- [x] User ran the focused Context/Worker tests: **61 passed**. User also ran the focused API preference tests: **5 passed, 248 deselected**. Slice 2 is validated and closed; Slice 3 remains a separate slice requiring review/authorisation.

Implementation record:
- `vramd/api/server.py` resolves the model-facing function name through the request's private Tool catalog, then reads the effective preference from the installed Tool manifest and dedicated override store. Lookup failures fail closed to disabled.
- The live-turn registry carries the preference through immediate results and stores it with pending approvals so approval-resumed results retain the original dispatch-time setting.
- `WorkerProcess` keeps the preference in an ephemeral `(turn_id, tool_call_id)` map. It strips this application-only field before sending the existing native Tool-result IPC payload, then enriches the next managed `context_prepare` event from that trusted map. The map is cleared when the logical turn ends.
- `ManagedContextSessionStore` records the preference in derived Tool-result provenance and only considers explicitly enabled completed results. Active Tool summarisation has an independent production gate; historical-chat summarisation remains disabled.
- Active Tool summaries are generated from the pinned original Tool call and result. Their source identity includes the exact call-arguments fingerprint and result hash; the proactive persisted-summary path reuses only an exact match, while overflow candidate generation remains independent.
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

### Slice 3 — Save Tool-call JSON and Tool-result summaries

**Status:** Implemented, regression-tested, and user-validated; closed.

**Required flow:**

1. A model Tool call is resolved and its durable Tool event is created.
2. Save the Tool-call JSON as a separate summary-catalog record immediately, before the Tool executes. This happens regardless of the Tool's `summary_enabled` preference.
3. The Tool executes and returns its result.
4. Check the effective per-Tool `summary_enabled` preference.
   - Disabled: do not generate a Tool-result summary.
   - Enabled and completed: summarise the result content, then save that result summary against the same Tool call and durable Tool event.
   - Failed, denied, cancelled, or otherwise incomplete: do not generate a Tool-result summary.
5. The Summary Catalog displays the Tool-call JSON and, when available, its Tool-result summary as separate derived records associated with the same Tool call.
6. When the existing message-summary aggregation strategy runs, include Tool-call JSON summaries and available Tool-result summaries in the aggregate alongside the existing historical message summaries, in conversation order.

**Source and preservation rules:**

- Keep the assistant Tool-call message and Tool-result message unchanged.
- Keep the durable Tool event's original arguments and result unchanged.
- The Tool-call JSON summary is a compact JSON representation of the model Tool call; it is not generated by an LLM and is not gated by `summary_enabled`.
- Generate the optional Tool-result summary from the Tool result content, not by summarising the Tool-call arguments again. Its source identity must still bind the logical turn, Tool-call ID, Tool name, original call-arguments fingerprint, completed status, and exact result content.
- Save the Tool-result summary against the same durable Tool event and Tool-call ID. Reuse only when the original arguments and result still match.
- Summary generation or persistence failure must not change the original Tool records or fail the chat.
- Canonical conversation history is not rewritten or replaced by either summary.
- The existing active Tool-result overflow-reduction path remains a separate inference optimisation. It may substitute a generated result summary only when its existing overflow trigger is reached; it must continue to derive from the pinned original result.
- Do not change existing summary/compaction strategy triggers, ordering, or eligibility just to include Tool summaries in the aggregation.
- If overflow trimming removes a Tool from the aggregate, remove its call JSON and optional result summary together so the aggregate never retains an orphaned half of that Tool exchange.
- If Strategy 4 is enabled, Tool-result summary generation uses the dedicated summary IPC command. Otherwise, it uses the existing normal chat-completion summary route. The Strategy 4 rename itself remains Slice 3.b.

**Implementation updates made:**

- [x] Persist a Tool-call JSON summary when the durable Tool event is created for a model-dispatched call.
- [x] Keep the call JSON summary independent of the per-Tool `summary_enabled` setting.
- [x] Generate the optional result summary from result content only, while retaining call arguments in the exact source identity.
- [x] Persist the result summary separately against the same Tool event and call ID.
- [x] Expose Tool-call JSON summaries and Tool-result summaries separately through the Summary Catalog API and popup.
- [x] Include both kinds of Tool summary in the existing historical message-summary aggregation when that strategy runs.
- [x] Route Tool-result summary generation through the dedicated summary IPC command when Strategy 4 is enabled; retain normal chat-completion fallback when disabled.
- [x] Add regression coverage for call-time persistence, result-summary association, catalog API/UI, aggregation, and IPC routing.

**Remaining verification checklist:**

- [x] Verify a Tool-call JSON summary is saved before execution, including calls awaiting approval.
- [x] Verify call JSON is saved even when `summary_enabled` is false or absent.
- [x] Verify only completed results from opted-in Tools generate result summaries.
- [x] Verify result summaries contain result-derived content and remain bound to the exact original call arguments and result.
- [x] Verify the catalog shows call JSON and result summaries separately, linked by Tool event and call ID.
- [x] Verify aggregation includes both records in the correct conversation order without changing its existing trigger.
- [x] Verify Dedicated IPC is used for Tool-result summaries when Strategy 4 is enabled and normal chat IPC is used otherwise.
- [x] Verify canonical Tool-call messages, Tool-result messages, and durable Tool events remain unchanged.
- [x] User ran the agreed focused regression command (392 passed) and reviewed the result; Slice 3 is closed.

**User validation record:**

```bash
.venv/bin/python -m pytest \
  tests/test_conversation_tool_events.py \
  tests/test_context_session.py \
  tests/test_worker_process_integration.py \
  tests/test_api_server.py \
  tests/test_conversation_database.py
```

Result: **392 passed in 160.30s**. The previously reported 8 failures are resolved. The user also reports the JavaScript regression suite passed **86/86** in the preceding validation run. The assistant did not execute tests.

### Slice 3.b — Rename Strategy 4 to Dedicated IPC everywhere

**Status:** Planned; implementation not started.

**Goal:** Replace the Strategy 4 name with **Dedicated IPC** consistently across the project, and make Tool-exchange summary generation honour that setting. When Dedicated IPC is enabled and the Tool-summary source meets its eligibility requirements, generate the Tool summary through llama.cpp's dedicated `summary` IPC command instead of the normal chat-completion IPC route. When Dedicated IPC is disabled or the source is ineligible (including unsupported multimodal input), retain the normal chat-completion summary route as the fallback. This must use the existing Dedicated IPC implementation and contract, not create a parallel Tool-specific IPC mechanism.

- [ ] Audit every Strategy 4 reference across application code, configuration/defaults/schema, API and settings surfaces, WebUI labels/help text, progress events, diagnostics/logging, tests/fixtures, comments, and all permanent and temporary documentation.
- [ ] Rename the configuration setting from the Strategy 4-specific name to a clear Dedicated IPC name (proposed: `context.dedicated_ipc_enabled`), updating every reader, writer, default, validation rule, API representation, and UI control consistently.
- [ ] Rename internal variables, constants, helper names, and test descriptions that encode the old Strategy 4 name, where doing so improves clarity and does not obscure historical context.
- [ ] Use **Dedicated IPC** as the consistent human-readable name. Remove user-facing references to “Strategy 4”.
- [ ] Preserve the existing dedicated llama.cpp `summary` IPC command and its wire contract. This slice renames the application feature/setting, not the underlying IPC command or protocol.
- [ ] Integrate Tool-exchange summary generation with the Dedicated IPC selection: enabled + eligible uses the dedicated `summary` IPC command; disabled or ineligible uses normal chat-completion IPC. Preserve text-only eligibility and multimodal fallback, prompt ownership, output adaptation, validation, persistence, metrics, and failure handling.
- [ ] Preserve existing user configuration values when the setting is renamed. Define and test compatibility/migration from the old key so an existing enabled or disabled preference is not silently reset; remove the compatibility path only if the project has no persisted user configuration to preserve.
- [ ] Update architecture, IPC, configuration, implementation, and relevant feature documentation so the new name is authoritative and no stale active reference remains. Historical records may retain the old term only where explicitly labelled as historical.
- [ ] Add focused regression coverage for renamed configuration loading/saving, defaults, API/UI exposure, progress/diagnostic naming, and Tool-summary routing: Dedicated IPC when enabled and eligible, normal chat-completion fallback when disabled or ineligible.
- [ ] Search the repository again for the old Strategy 4 identifier and wording; review every remaining match and explain any intentionally retained historical reference.
- [ ] Review the complete rename and targeted test results with the user before closing Slice 3.b.

**Boundaries:**

- Do not change the dedicated `summary` IPC command name, request/response fields, native prompt, token accounting, or completion semantics.
- Preserve the existing Dedicated IPC eligibility rules and normal chat-completion fallback for unsupported or disabled cases.
- Tool-exchange summaries retain their own source identity, artifact purpose, persistence, and lifecycle, but their summary-generation transport must honour the shared Dedicated IPC setting.
- Do not change Strategy 1 per-message summary lifecycle, Strategy 3 aggregation, Strategy 0 trimming, or Tool summary persistence.
- Do not treat this rename as permission for unrelated summary architecture changes.

### Slice 4 — End-to-end verification and documentation

**Status:** Blocked until Slice 3 and Slice 3.b are complete and reviewed.

- [ ] Verify the original Tool call and Tool result are saved unchanged.
- [ ] Verify opted-in completed Tool results have a separate saved summary linked to the correct Tool event.
- [ ] Verify default-disabled and explicit Toolbox override behaviour.
- [ ] Verify saved summaries appear in the Chat Summaries popup with the correct Tool identity.
- [ ] Run the agreed targeted tests.
- [ ] Reconcile permanent documentation and remove this temporary slice document only when its decisions and results have been transferred.

### Existing active Tool-result path

- `vramd/worker/context_session.py` captures completed active-turn Tool results in `_collect_active_tool_result_sources`. It links each result to the assistant Tool-call name, Tool-call ID, turn ID, completion status, original message, and provenance.
- Tool continuation is accepted as the next managed Context stage. `_extend_active_turn_provenance` derives trusted provenance for newly appended assistant Tool-call and Tool-result messages from active Tool outcome metadata; caller-supplied descriptors for those new rows are provisional.
- The session pins the original Tool result separately in `active_tool_result_sources`. Candidate substitution changes only the inference candidate message and provenance. The pinned original remains available for later stages, and a later summary is generated from that original rather than from a prior summary.
- The original active Tool-result implementation was an overflow-only reduction path. It generated a compact candidate representation only when Context pressure reached that fallback; that is the earlier work, not the new Slice 3 requirement.
- Slice 3 adds a separate proactive summary lifecycle: when enabled for the Tool, a completed exchange is summarised from the original call arguments and result, and the derived artifact is saved against its durable Tool event even when the inference candidate already fits. The original Tool call and result remain unchanged.
- The existing overflow candidate substitution remains a separate Context-reduction behavior. Slice 3 does not change its trigger, ordering, or require other Context strategies to consume the saved summary.
- `vramd/worker/process.py` constructs the production `ManagedContextSessionStore` with historical `summarization_enabled=False` and `active_tool_summarization_enabled=True`. The active Tool-result strategy therefore has its own production gate and is independently enabled; historical-chat summarisation remains separately gated.
- The summary generator is bound to the owning native model-turn request through `_summary_generator_for_session`, preserving request correlation. Slice 3.b must route this Tool-summary generation through the shared Dedicated IPC dispatcher when enabled and eligible, rather than always using normal chat-completion IPC.

### Source identity, validation, persistence, and provenance

- `active_tool_result_source_identity` binds a summary to the logical turn ID, Tool-call ID, Tool name, completed status, a canonical call-arguments fingerprint, and a SHA-256 of canonical JSON containing both the exact call arguments and result content.
- `active_tool_result_source_material` serializes the Tool name, original call arguments, and exact result content as summary input. The summarizer prompt treats source material as untrusted data.
- The shared `ContextSummarizer` and `validate_summary_artifact` support the `active_tool_result` source type and validate generated/persisted artifact shape, purpose, source type, and exact source identity.
- The proactive active Tool-exchange path persists a separate summary against the durable Tool event and loads it only when the exact source identity matches. The independent overflow candidate path remains session-local and records source hash and summary request ID in candidate provenance.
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
- The original overflow-only active Tool-result path had no persistence/cache path. Slice 3 adds persistence for the separate proactive UI summary; overflow candidate generation still regenerates from the pinned original exchange when a later stage needs another reduction.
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
