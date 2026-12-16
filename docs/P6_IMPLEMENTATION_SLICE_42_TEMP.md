# betterVRAMd P6 Implementation Slice 42: Live Per-Chat Tool Selector

**Status:** Implemented and user-validated  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** Slice 41, legacy catalog placeholder removal  
**Design reference:** `docs/P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`

## Goal

Turn the existing chat Tools control into a live, conversation-scoped selector backed by the installed Tool inventory and availability APIs. The selector must work for new chats and previously saved conversations.

## Behavior

- Read the current installed Tool inventory from `GET /v1/plugins/tools`.
- For saved chats, request `GET /v1/plugins/tools?conversation_id=<id>` and reflect the server's effective `available` state.
- For a new unsaved chat, use global availability and dependency readiness as the inherited default. The user can deactivate a Tool before the conversation exists.
- Persist saved-chat changes through `POST /v1/plugins/tools/availability` with `conversation_id` and `active`.
- Queue new-chat deactivations locally until the first message creates the conversation, then persist them against that new conversation before submitting the request.
- Globally disabled or dependency-unready Tools are visible but disabled, with the reason shown.
- Refresh on application startup, New Chat, and saved-conversation navigation. Ignore stale inventory responses when the active conversation changes.
- Render the same state in the composer Tools popover and Configure summary.

## Scope boundaries

- This slice implements per-chat selection only. Global Tool enable/disable controls belong to Toolbox Settings/Manage and are not represented as working controls here.
- The backend availability service and API contract are reused without changing their authorization semantics.
- A Tool is never made globally available by a chat-level toggle.
- Per-action approval and the actual model Tool execution path remain unchanged.

## Acceptance criteria

- The chat Tools control is populated from real installed Tool inventory, not static placeholders.
- New chats can deactivate globally enabled Tools before their first message; that override is persisted once the conversation is created.
- Existing chats load and update their own isolated state.
- Changes in one conversation do not mutate another conversation's selection.
- Globally disabled and dependency-unready Tools cannot be enabled from chat.
- Selector refreshes safely across chat navigation and app startup.
- Focused frontend tests and JavaScript syntax validation pass.

## Implementation record

- Added live inventory loading and per-chat state rendering to the composer Tools popover and Configure summary.
- Added chat-scoped availability updates and local pending overrides for unsaved New Chat drafts.
- Applying pending overrides is part of conversation creation, before the chat request continues.
- No backend availability semantics or execution authorization checks were weakened.

## Validation

User-run validation completed:

```text
node --test tests/test_toolbox_navigation.js: 5 passed, 0 failed
node --check vramd/web/app.js: clean
```
