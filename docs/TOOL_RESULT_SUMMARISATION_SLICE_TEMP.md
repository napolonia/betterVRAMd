# Tool-result Summarisation — Slice Plan (TEMP)

**Branch:** `vmm-sleep-wake`  
**Status:** Slices 0, 1, 2, 2.a, 2.b, 3, and 3.b are complete and user-validated. Slice 4.A implementation changes are committed; user validation is pending.

## Goal

Persist Tool-call JSON summaries, but remove Tool-result summary persistence entirely. Tool-result summarisation is a transient Context Management operation used only when the original result cannot fit in the available model context and the originating Tool has `summary_enabled` enabled.

The flow below is the authoritative design and supersedes the earlier Slice 3 design wherever it describes saving, displaying, looking up, reusing, or aggregating Tool-result summaries. Earlier implementation notes remain historical records, not requirements to preserve the old behaviour.

## Intended flow

1. **Inference → Tool call:** The model generates a Tool call.
2. **Save Tool-call JSON summary:** Persist the Tool-call JSON as a summary associated with the owning chat. This is the persisted Tool summary.
3. **Tool execution → Result:** The Tool executes and returns its result. Preserve the original result in canonical conversation history.
4. **Context decision:**
   - If the original result fits the available context, send the original result to the model unchanged.
   - If it does not fit, check the originating Tool's effective `summary_enabled` setting.
   - If enabled, generate a summary of the result and send that summary to the model for the current inference flow only.
   - If disabled, follow the existing non-summary fallback behaviour.
5. **Do not save Tool-result summaries.** They are transient Context Management output. Do not persist, publish, display as saved summaries, look up, reuse across turns, or include them in historical summary aggregation.

**Persisted vs transient:**
- **Tool-call JSON summary:** persisted and associated with the chat.
- **Tool-result summary:** generated only when needed and enabled; used in the current inference flow; never persisted.

If the model does not make a Tool call, there is no Tool-call JSON summary to save or display. The UI must not show an empty/missing Tool-call JSON summary state for a chat with no Tool-call event.

## Decisions and requirements

- A Tool may declare the boolean `summary_enabled` setting in its manifest.
- If a Tool's manifest does not declare `summary_enabled`, its Toolbox default is **disabled**.
- A manifest declaration supplies the Tool's default; Toolbox must allow the user to override it per Tool.
- The setting belongs in **Menu → Toolbox → Settings → the list of Tools → that Tool's settings**. It is not a global setting and must not be placed in Chat Configure.
- Keep this preference distinct from Tool enabled/disabled state, auto-start preferences, and ordinary Tool configuration.
- Preserve the original Tool call and result in canonical conversation history. A summary is derived data and must never overwrite or replace the canonical source.
- The Tool-call JSON summary is saved for a model-generated Tool call and belongs to the owning chat; it is independent of `summary_enabled`.
- Do not create a Tool-call JSON summary when the model did not make a Tool call. Do not show a missing/empty Tool-call JSON summary state when no Tool-call event exists.
- Send the original Tool result when it fits the available context.
- Only when the original result does not fit, use the originating Tool's effective `summary_enabled` setting to decide whether to generate a transient result summary for the current inference flow.
- Never persist, publish, display as a saved record, look up, reuse across turns, or aggregate Tool-result summaries.
- If result summarisation is disabled, preserve the existing non-summary fallback behaviour.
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
- If Dedicated IPC is enabled, Tool-result summary generation uses the dedicated summary IPC command. Otherwise, it uses the existing normal chat-completion summary route. The Dedicated IPC rename itself remains Slice 3.b.

**Implementation updates made:**

- [x] Persist a Tool-call JSON summary when the durable Tool event is created for a model-dispatched call.
- [x] Keep the call JSON summary independent of the per-Tool `summary_enabled` setting.
- [x] Generate the optional result summary from result content only, while retaining call arguments in the exact source identity.
- [x] Persist the result summary separately against the same Tool event and call ID.
- [x] Expose Tool-call JSON summaries and Tool-result summaries separately through the Summary Catalog API and popup.
- [x] Include both kinds of Tool summary in the existing historical message-summary aggregation when that strategy runs.
- [x] Route Tool-result summary generation through the dedicated summary IPC command when Dedicated IPC is enabled; retain normal chat-completion fallback when disabled.
- [x] Add regression coverage for call-time persistence, result-summary association, catalog API/UI, aggregation, and IPC routing.

**Remaining verification checklist:**

- [x] Verify a Tool-call JSON summary is saved before execution, including calls awaiting approval.
- [x] Verify call JSON is saved even when `summary_enabled` is false or absent.
- [x] Verify only completed results from opted-in Tools generate result summaries.
- [x] Verify result summaries contain result-derived content and remain bound to the exact original call arguments and result.
- [x] Verify the catalog shows call JSON and result summaries separately, linked by Tool event and call ID.
- [x] Verify aggregation includes both records in the correct conversation order without changing its existing trigger.
- [x] Verify Dedicated IPC is used for Tool-result summaries when Dedicated IPC is enabled and normal chat IPC is used otherwise.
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

### Slice 3.b — Rename the existing setting to Dedicated IPC

**Status:** Implementation complete, reviewed, and closed by user.

**Goal:** Rename the already-implemented legacy feature name and setting to **Dedicated IPC** consistently across the project. The Dedicated IPC route, eligibility rules, Tool-result integration, normal chat-completion fallback, multimodal handling, prompt ownership, output adaptation, validation, persistence, metrics, and failure handling were implemented and verified in the preceding slices. Slice 3.b changes their naming and configuration identifier only. It must not reimplement or alter that behaviour.

- [x] Audit the active implementation/configuration references in Worker, config model/TOML mapping, generated API/settings inventory, progress messages, diagnostics, and focused tests. Legacy identifiers remain only in explicit backward-compatibility aliases and migration tests.
- [x] Rename the configuration setting to `context.dedicated_ipc_enabled`, updating the config model, TOML key, default, persistence allow-list, generated API/settings inventory, and Worker reader.
- [x] Rename the Worker flag and focused test names/descriptions to Dedicated IPC.
- [x] Use **Dedicated IPC** in configuration descriptions, Worker progress messages, and diagnostics. The old name remains only in compatibility handling and tests proving it.
- [x] Preserve the existing dedicated llama.cpp `summary` IPC command and wire contract unchanged.
- [x] Tool-exchange summary generation already uses the existing Dedicated IPC selection when enabled and eligible, with the established normal chat-completion fallback when disabled or ineligible. Slice 3.b only renames the setting and references; preserve this implementation unchanged.
- [x] Preserve existing user configuration values: legacy TOML key, persisted JSON override key, and legacy environment variable are accepted and mapped to the new field. New saves use only the canonical Dedicated IPC field name.
- [x] Update the Context architecture and configuration documentation. The IPC protocol document required no change because the command name and wire contract are unchanged.
- [x] Update the existing Worker routing regression tests to use the renamed setting and progress text without changing their tested routing behaviour. Add configuration tests for the new field, inventory description, and legacy-key compatibility.
- [x] Complete the final audit of the active configuration, Worker, documentation, and focused-test references. The remaining legacy identifiers are intentional: TOML/JSON/environment compatibility aliases and the migration tests that prove they remain readable.
- [x] User reviewed the rename and ran the full test set. The only reported failures are being handled under Slice 4.A; the remaining test suite was green. Slice 3.b is closed.

**Boundaries:**

- Do not change the dedicated `summary` IPC command name, request/response fields, native prompt, token accounting, or completion semantics.
- Preserve the existing Dedicated IPC eligibility rules and normal chat-completion fallback for unsupported or disabled cases.
- Tool-exchange summaries retain their existing source identity, artifact purpose, persistence, lifecycle, and already-implemented Dedicated IPC routing. Do not change these behaviours in this rename slice.
- Do not change Strategy 1 per-message summary lifecycle, Strategy 3 aggregation, Strategy 0 trimming, or Tool summary persistence.
- Do not treat this rename as permission for unrelated summary architecture changes.

### Slice 4.A — Correct Tool-result summary lifecycle

**Status:** Implemented, fully regression-tested, and user-validated; closed.

- [x] Remove Tool-result summary persistence entirely, including database publication/storage, saved-summary lookup/reuse, Summary Catalog API/UI records, and historical summary aggregation inputs. Keep Tool-call JSON summary persistence.
- [x] Preserve the intended inference flow:
  1. Inference generates a Tool call.
  2. Persist the Tool-call JSON summary against the owning chat.
  3. Execute the Tool and receive its result.
  4. If the original result fits the available context, send it to the model unchanged.
  5. If it does not fit, check the originating Tool's effective summary_enabled setting. If enabled, generate a result summary and send it to the model for this inference flow only. If disabled, retain the existing non-summary fallback behaviour.
  6. Never save the Tool-result summary.
- [x] Ensure a chat with no model-generated Tool call does not save a Tool-call JSON summary and does not display an empty/missing Tool-call JSON summary state in the UI.
- [x] Preserve canonical Tool-call messages, Tool-result messages, and durable Tool events unchanged.
- [x] Add/update focused regression coverage for the transient result-summary flow, absence of result-summary persistence, and the no-Tool-call UI state.
- [x] User ran the full Python suite (**403 passed**) and JavaScript suite (**176 passed**), then confirmed the corrected flow works in live testing.

**Implementation record:**

- Removed proactive Tool-result summary generation from the Tool-continuation preparation path. Result summarisation now runs only when Context Management reaches the existing overflow-reduction stage.
- Removed result-summary loading, reuse, and publication from the Context Management path. Generated result summaries remain in the active Context session only, are derived from the pinned original Tool result, and are used only as inference-candidate substitutions.
- Kept the effective per-Tool summary_enabled preference and Dedicated IPC routing for transient generation. The preference map is still needed to decide whether an oversized completed result may be summarised.
- Removed Tool-result summary records from the Summary Catalog API and UI. The Tool-call JSON section is rendered only when the conversation actually has Tool-call summary records; no empty Tool-call summary card or missing state is rendered when there are none.
- Removed Tool-result summaries from historical message-summary aggregation. Tool-call JSON summaries remain eligible for aggregation.
- Bumped the conversation database schema to version 18. The migration first preserves/backfills Tool-call JSON summaries from legacy version-16/17 result-summary records, then drops conversation_tool_result_summaries. Canonical Tool events and their original arguments/results are unchanged.
- Updated focused Context, database, API, Worker, and WebUI regression tests. User validation: full Python suite **403 passed**, JavaScript suite **176 passed**, and live behaviour confirmed.

### Follow-up — Chronological placement of Tool-call summaries

**Status:** UI implementation corrected and regression coverage updated; awaiting user test validation.

- [x] Resolve the persisted assistant message position associated with each Tool event's request ID.
- [x] Render each Tool-call JSON summary immediately after the assistant message that issued it in the Summary Catalog, rather than grouping all Tool-call summaries in a separate section after all message summaries.
- [x] Preserve Tool-event creation-time ordering when multiple Tool calls belong to the same assistant message.
- [x] Retain the user request position only as a fallback for incomplete turns that have no persisted assistant outcome.
- [x] Add database and Context aggregation regression coverage for the assistant-message association and inline ordering.
- [x] Keep each Tool-call summary attached to its originating assistant message during history trimming, so removing that message also removes its Tool-call entry.
- [ ] User validates the rendered Summary Catalog order and trimming behaviour after the UI correction.

Implementation record:
- `ConversationDatabase.list_tool_call_summaries` returns both the originating user request position and the associated assistant message position.
- The Summary Catalog renderer now groups Tool-call summaries by `assistant_position`, falling back to `request_position` only when there is no persisted assistant outcome.
- Each Tool-call card is rendered directly after its associated message-summary card in the same chronological list. The separate trailing **Tool-call JSON summaries** section has been removed.
- The API returns Tool calls in event creation-time order; grouping preserves that order when multiple calls belong to the same assistant message.
- The regression contract now checks that the renderer uses assistant position first, request position as fallback, and appends Tool-call cards immediately after the associated message card.
- User validation on 2026-12-28 showed message summaries #1 through #4 followed by the separate Tool-call JSON summaries section. The Tool-call summary for event `4cf5a46de002401da22176a335a423fd` belongs immediately after assistant message #2, which issued it. The UI correction addresses that observed defect.
- The Tool event's original request ID, call ID, event identity, and timestamp ordering remain unchanged.
- Each Tool-call summary carries its originating assistant message ID. Context history trimming removes that Tool-call entry together with the assistant message, preventing orphaned Tool-call history.

### Slice 4 — End-to-end verification and documentation

**Status:** Revisit against the corrected intended flow above. The former requirement to persist Tool-result summaries is withdrawn.

- [ ] Verify a model-generated Tool call saves its JSON summary against the owning chat before Tool execution, independently of `summary_enabled`.
- [ ] Verify chats with no model-generated Tool call neither save a Tool-call JSON summary nor show an empty/missing Tool-call summary state in the UI.
- [ ] Verify the original Tool result is sent unchanged when it fits the available context.
- [ ] Verify an oversized result is summarised only when the originating Tool's effective `summary_enabled` is true, and that the generated summary is sent to the model transiently.
- [ ] Verify disabled summarisation retains the existing non-summary fallback behaviour.
- [ ] Verify no Tool-result summary is persisted, exposed as a saved Summary Catalog record, looked up, reused across turns, or included in historical summary aggregation.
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
- The summary generator is bound to the owning native model-turn request through `_summary_generator_for_session`, preserving request correlation. Tool-summary generation already selects Dedicated IPC when enabled and eligible, with normal chat-completion fallback otherwise. Slice 3.b renames the setting consumed by this existing path; do not alter its routing.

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
