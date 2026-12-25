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

- Make the existing Restart button actually restart the app.
- Inspect current runtime ownership and startup/shutdown paths first; ensure restart is real, not just a page reload, and handle active operations and feedback appropriately.
- Validate the app comes back and the UI reconnects.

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

<badge>UI SAVE BEHAVIOUR · IMPLEMENTED</badge>

- Resource & VRAM and Models & Inference controls remain editable while a model is loaded.
- Persistent global defaults can be saved independently of applying changes to the current session. The current-session Apply action remains disabled when runtime state makes it unsafe.
- Validation: `node --check vramd/web/app.js` and `node --test tests/test_webui_chat_interactions.js` passed **78/78 tests**.
- Remaining follow-up: classify each setting by when it takes effect (immediately, next model load, or application restart), based on actual runtime mutability.

## 8. Models → Manage search

<badge>IMPLEMENTED · CLOSED</badge>

- Added a search field above the Registered models list.
- Empty query shows every registered model. Typing filters the existing registered list by model name, model path and projector path.
- Existing registration and unregister actions remain attached to the filtered rows.
- Validation: `node --check vramd/web/app.js` and `node --test tests/test_webui_chat_interactions.js` passed **78/78 tests**.
