# TODO now

## Handover for the next session

- Work in `napolonia/betterVRAMd`, branch `vmm-sleep-wake`. Use the GitHub connector to inspect and implement changes directly in Git. Check the current branch head and relevant code before editing; do not assume existing behavior is correct.
- No Desktop Commander needed. The user will run local tests and browser checks. Provide small, targeted test commands for the changed slice, wrapped in `{ ...; } | wl-copy` for easy pasting. Do not claim tests passed without results.
- Work through the four items below in small, independently verifiable slices. Keep changes scoped; avoid unrelated refactors. Update documentation after validation and reconcile this temporary file when complete.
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

<badge>IMPLEMENTED · VALIDATION PENDING</badge>

- Settings > Advanced configuration now has a nested menu containing one submenu entry for each declared specialist configuration group.
- Selecting a group shows only that group's settings in the content area. The previous single-page list of collapsible groups was the wrong interaction and has been replaced.
- Existing setting editors, save/reset behavior, and selected-group retention across inventory refreshes are preserved.
- Added a focused regression test for the submenu navigation and single-group view. Awaiting the user's local test and browser check.

## 3. Restart application

<badge>IMPLEMENTED · VALIDATION PENDING</badge>

- Enabled the top-bar Restart action and added a dedicated `POST /v1/app/restart` endpoint.
- Restart closes new API admission, waits briefly for already-admitted API handlers to finish, and refuses the restart without changing runtime state if inference remains queued/running or model registration is still active.
- On acceptance, the standalone entrypoint stops the API and Manager, then re-executes the original Python invocation with the same interpreter, arguments, working directory and environment. Cleanup failures prevent re-execution.
- The browser keeps its current page, shows restart progress, polls `/health` until the new process is available, then refreshes application and top-bar state. A 90-second reconnect failure is surfaced without pretending restart succeeded.
- Added API, entrypoint and WebUI regression tests. User confirmed the restart/reconnection behaviour works.
- Follow-up fix: restore the default `SIGINT` disposition immediately before `execv`. `SIG_IGN` survives process replacement, so without this the restarted process ignored terminal Ctrl+C. A regression assertion now checks the signal-handler sequence; this follow-up awaits the focused local entrypoint test.

## 4. Cooperative chat auto-scroll

- Initially focus/scroll to a new assistant message or Tool call.
- After initial focus, allow the user to scroll back freely. Streaming chunks, progress and Tool updates must not repeatedly steal scroll position.
- New tool calls should focus again on that new tool call if they need Approval from user.
- Resume following when the user returns to the bottom, or explicitly requests it; verify new messages and Tool calls do not override an intentional scroll-back.
- Test streaming, Tool calls, manual scroll up/down and normal follow-at-bottom behavior.

## 5. Summary
- When summary is being done, should be reflected on the working knowledge, It only says Finalizing.

## 6. Requests
- In Monitoring -> Requests -> first every time it auto-refreshes, selected text will unselect its annoying. Also each request should have a button for copy, this copy should include #id - model complete/fail phase ... information aswell as request details.


## 7. Settings while models are loaded

- Resource & VRAM and Models & Inference global settings must remain editable and saveable even while a model is loaded.
- Distinguish saving persistent defaults from applying values to the current session. Persistent saves should always be allowed; current-session apply may remain unavailable when runtime state makes it unsafe.
- Classify settings by when they take effect: immediately, on the next model load, or after application restart. Do not blanket-lock the settings form just because a worker is loaded.

## 8. Models → Manage search

- Add a search field above the Registered models list.
- With an empty query, show every registered model. As the user types, filter the existing registered list by model name and useful identifying path fields.
- Keep the existing registration and unregister actions attached to the filtered rows; this is a view filter, not a separate registration workflow.
