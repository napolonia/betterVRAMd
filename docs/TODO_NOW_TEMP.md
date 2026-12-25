# TODO now

## Handover for the next session

- Work in `napolonia/betterVRAMd`, branch `vmm-sleep-wake`. Use the GitHub connector to inspect and implement changes directly in Git. Check the current branch head and relevant code before editing; do not assume existing behavior is correct.
- No Desktop Commander needed. The user will run local tests and browser checks. Provide small, targeted test commands for the changed slice, wrapped in `{ ...; } | wl-copy` for easy pasting. Do not claim tests passed without results.
- Work through the four items below in small, independently verifiable slices. Keep changes scoped; avoid unrelated refactors. Update documentation after validation and reconcile this temporary file when complete.
- Read `docs/ARCHITECTURE.md` and `docs/ROADMAP.md` for core ownership and project direction; `docs/TOOLBOX/` for permanent Toolbox architecture, design and implementation; `docs/Context/` for context-management design; `docs/DEVELOPMENT_STATUS.md` for current implementation status; and `docs/FUTURE_IDEAS.md` for deferred or closed ideas. Check the relevant documents and actual code for each slice.
- Preserve scheduler-owned automatic model sleep/wake, per-chat state isolation, and existing operation lifecycle behavior. For restart, inspect runtime ownership before changing it.


Temporary next-session checklist. Implement in small slices, validate, then reconcile or remove this file. No implementation requested yet.

## 1. Chat model configuration

- Chat page > Configure > Model: present values as percentages where appropriate, with sliders (0–100%).
- For maximum output tokens and thinking budget, show both the percentage and actual token count, calculated from the selected model's context size. Check existing budget semantics and reserved answer capacity before changing conversions.
- Temperature and top-p: verify supported ranges and existing backend semantics before choosing slider bounds. User suggested 0–1 if appropriate. Add missing top-k control; verify its range and whether integer/disabled values need special handling rather than assuming it is 0–1.
- Review confusing “Use global defaults” and “Save as global defaults” buttons. Settings must apply to the currently selected chat, not globally. Clarify explicit reset-to-default and any deliberate global-default action; do not silently change other chats or global settings.
- Verify persistence and switching between chats, model changes, and token/percentage conversions.

## 2. Advanced configuration grouping

- Settings menu > Advanced configuration: split the long flat list into meaningful subgroups, potentially collapsible.
- Inspect actual settings before choosing groups. “Application / Paths” was illustrative, not a required taxonomy.
- Preserve existing setting behavior and save/reset semantics.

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
