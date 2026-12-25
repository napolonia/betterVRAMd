# TODO now

## Handover for the next session

- Work in `napolonia/betterVRAMd`, branch `vmm-sleep-wake`. Use the GitHub connector to inspect and implement changes directly in Git. Check the current branch head and relevant code before editing; do not assume existing behavior is correct.
- No Desktop Commander needed. The user will run local tests and browser checks. Provide small, targeted test commands for the changed slice, wrapped in `{ ...; } | wl-copy` for easy pasting. Do not claim tests passed without results.
- Work through the remaining items below in small, independently verifiable slices. Keep changes scoped; avoid unrelated refactors. Update documentation after validation and reconcile this temporary file when complete.
- Read `docs/ARCHITECTURE.md` and `docs/ROADMAP.md` for core ownership and project direction; `docs/TOOLBOX/` for permanent Toolbox architecture, design and implementation; `docs/Context/` for context-management design; `docs/DEVELOPMENT_STATUS.md` for current implementation status; and `docs/FUTURE_IDEAS.md` for deferred or closed ideas. Check the relevant documents and actual code for each slice.
- Preserve scheduler-owned automatic model sleep/wake, per-chat state isolation, and existing operation lifecycle behavior. For restart, inspect runtime ownership before changing it.


Temporary next-session checklist. Implement remaining items in small slices, validate, then reconcile or remove this file.

## 1. Chat model configuration

<badge>IMPLEMENTED · CLOSED</badge>

- Generation settings are stored separately by conversation and selected model in browser storage. New chats receive independent temporary settings; no global generation-default controls remain. The only action is Reset this chat and model.
- Maximum response tokens uses the selected retained Worker's actual configured context size from status first, then that model's startup context setting. The application-wide context is only the fallback when the selected model has no model-specific context value.
- Thinking-budget limits continue to respect the answer and transition reserves. Temperature, top-p and top-k remain numeric controls with their supported ranges.
- Dynamic output budgeting is runtime-validated: requested output is clamped to the actual parallel-slot capacity after measured prompt positions and the safety margin. Requested and effective limits are both retained in diagnostics. Summary generation uses the per-slot context budget and a bounded output allowance.
- Validation: 145 focused tests passed. Runtime check with context 4096, parallelism 2, prompt positions 11 and requested max_tokens 4095 completed successfully with effective_output_token_limit 1934; assistant summary was generated and the retained worker returned to sleep.

## 2. Advanced configuration navigation

<badge>IMPLEMENTED · CLOSED</badge>

- Settings > Advanced configuration now has a nested menu containing one submenu entry for each declared specialist configuration group.
- Selecting a group shows only that group's settings in the content area. The previous single-page list of collapsible groups was the wrong interaction and has been replaced.
- Existing setting editors, save/reset behavior, and selected-group retention across inventory refreshes are preserved.
- Added regression coverage for submenu navigation and the single-group view. User ran the complete WebUI interaction file: 78/78 passed, including this navigation, global settings persistence while workers are loaded, and the registered-model search filter.

## 3. Restart application

<badge>IMPLEMENTED · CLOSED</badge>

- Enabled the top-bar Restart action and added a dedicated `POST /v1/app/restart` endpoint.
- Restart closes new API admission, waits briefly for already-admitted API handlers to finish, and refuses the restart without changing runtime state if inference remains queued/running or model registration is still active.
- On acceptance, the standalone entrypoint stops the API and Manager, then re-executes the original Python invocation with the same interpreter, arguments, working directory and environment. Cleanup failures prevent re-execution.
- The browser keeps its current page, shows restart progress, polls `/health` until the new process is available, then refreshes application and top-bar state. A 90-second reconnect failure is surfaced without pretending restart succeeded.
- Added API, entrypoint and WebUI regression tests. User confirmed the restart/reconnection behaviour works, including the button icon being retained after reconnect.
- Follow-up fix: restore the default `SIGINT` disposition immediately before `execv`. `SIG_IGN` survives process replacement, so without this the restarted process ignored terminal Ctrl+C. User ran `tests/test_api_entrypoint.py`: 5/5 passed.
- Added a startup banner printed before runtime initialization. User ran `tests/test_api_entrypoint.py` again after the banner change: 5/5 passed. Restart is complete and verified.

## 4. Cooperative chat auto-scroll

<badge>IMPLEMENTED · CLOSED</badge>

- The first implementation introduced a `.chat-messages-wrap` around the transcript for the floating “↓ Latest” control but did not make that wrapper participate in the chat panel's flex layout. The transcript therefore stopped owning the available scroll height and could extend behind the composer during inference.
- Corrective CSS makes the wrapper the flexible, min-height-zero column containing the independently scrollable transcript. The composer remains a separate fixed-height flex item below it.
- After a successful Tool approval decision, blur the now-disabled approval button so keyboard focus is not stranded on it while the answer resumes streaming.
- New assistant messages and new Tool activity initially bring the chat to the latest content.
- Streaming follows the latest content only while the user is already following. Scrolling upward disables automatic following, so token, Thinking and Tool activity updates do not pull the user away from earlier content.
- A new Tool approval transition deliberately brings its decision controls into view once. Repeated updates to the same approval do not repeatedly steal scroll position.
- Returning to the bottom automatically resumes following. Added a visible “↓ Latest” control while scrolled away, allowing the user to explicitly resume following.
- Added regression coverage for follow-state detection, manual-scroll pause, explicit resume, live Tool updates, one-time approval focus, and the transcript wrapper's flex/scroll layout. User confirmed scrolling works as intended, including after Tool approval clicks; the floating “↓ Latest” control is also confirmed as a useful addition.

## 5. Summary

<badge>IMPLEMENTED · CLOSED</badge>

- Progress forwarding is implemented for the optional per-message summary strategy. The Worker passes llama.cpp's existing `on_progress` stages through its native turn event channel, and Manager relays them into the parent request's progress stream.
- Events are emitted only when the strategy actually invokes summary generation: disabled strategy, absent source, existing persisted-summary cache hit, or skipped assistant summary produce no false generation activity. Summary aggregation/compaction remains a separate strategy and does not claim model-generation progress.
- Backend stages include preparing, measuring, measured budget, model generation and completed model response. No summary content is written to logs or progress events.
- Validation: targeted Worker/Manager tests passed (68/68); the user confirmed the Working Knowledge UI shows the expected progress sequence and stays silent when summary generation is disabled or skipped.

## 6. Monitoring → Requests

<badge>IMPLEMENTED · CLOSED</badge>

- Auto-refresh does not replace a request list while the user has an active text selection inside it, preventing selected text from being cleared. Refreshed request data is still merged; the list renders again on the next refresh after the selection is cleared.
- Every request has a copy control. Copied text includes request ID, model, status, phase/failure phase, submission time, runtime, retry-attempt label, input, generation options, thinking budget, finish reason, token usage, Context diagnostics, thinking, output, errors, and phase/finish timestamps.
- Existing theme-styled clipboard behavior is reused. Validation: `node --check vramd/web/app.js` and the targeted JavaScript suites passed (94/94). User confirmed in the browser that selection remains intact during auto-refresh and copied content includes the expected request details.

## 7. Settings while models are loaded

<badge>IMPLEMENTED · CLOSED</badge>

- Resource & VRAM and Models & Inference global settings remain editable and saveable even while a model is loaded. Saving persistent defaults is distinct from applying values to the current session.

## 8. Models → Manage search

<badge color="success">IMPLEMENTED · CLOSED</badge>

- The search field is in Models → Manage, directly above the operational model table. Empty query shows every registered model; typing filters the runtime-management rows by model name, filename, model path or projector path.
- Filtering only changes the visible Manage rows. The full registered-model set remains available to the Chat model picker and model capability lookup. Existing row actions, lifecycle controls, Auto-Init settings and Advanced controls remain attached to each visible model.
- Models → Registry retains its separate search field for the registration list. That is an additional feature, not the completion of this Manage item.
- Validation: user ran both focused Python regressions (2/2 passed) and the complete WebUI interaction file (80/80 passed).

## 9. Menu current chat delete

<badge>IMPLEMENTED · CLOSED</badge>

- Individual chat deletion from the sidebar's Current and Recent lists now starts the shared custom operation popup after confirmation. It displays which conversation is being deleted and that saved image attachments are included.
- The popup reports success when the DELETE request completes and reports the error if deletion fails. Existing active-chat, attachment-read, edit, request and branch-operation guards remain unchanged.
- Added a focused WebUI source regression test for operation start, success, failure and preservation of the existing deletion flow. `node --check vramd/web/app.js` and the targeted WebUI interaction suite passed (83/83). User confirmed in the browser that the popup displays progress and completion as intended.

## 10. Dedicated summary IPC

- Add a dedicated summary-generation command to the custom llama.cpp IPC protocol, separate from the generic `chat_completion` command.
- Wire betterVRAMd's `LlamaCppBackend.generate_summary()` to this summary-only IPC operation. Keep the existing summary-specific input/context budgeting, progress reporting, cancellation and result/error handling.
- Preserve the current IPC transport and normal chat path. Do not introduce an HTTP network call or change ordinary chat generation as part of this slice.
- Inspect the existing llama.cpp IPC dispatcher and summary-related changes first; define and test the command contract on both sides before switching the backend over.
