# betterVRAMd P6 Implementation Slice 48: Chat Approval Review and Revocation

**Status:** Implemented; focused user validation pending  
**Branch:** `vmm-sleep-wake`  
**Predecessors:** Slices 26–29 (authorization and durable Tool events), 35–36 (approval resolution and chat continuation), 42 (chat Tools selector), 46 (standalone Mock-test scope)  
**Design authority:** `docs/P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`

## Objective

Complete the user-facing management of remembered action approvals for a conversation. The backend already exposes chat-scoped approval listing and exact-scope revocation. The chat UI already renders Tool event cards and pending approval decisions, but did not expose a way to review and revoke remembered approvals.

## Implementation

- Added a remembered-approval section to Chat Configure → Tools.
- Saved chats load approvals from `GET /v1/plugins/approvals?scope_type=chat&scope_id=<conversation_id>`.
- Each entry displays the action, plugin/component identity, and an explicit chat-only scope label.
- Revoke submits the exact plugin/component/action identity with `scope_type=chat` and the active conversation ID to the existing revoke API.
- The list refreshes after revocation and handles loading, empty, and error states.
- Unsaved New Chat displays an explanation and does not create a conversation just to hold approvals.
- The UI is tied to the active conversation. A response for a chat that is no longer selected is discarded.
- No backend authorization semantics or approval-store behavior changed. The standalone Mock-test scope is not included in this chat-scoped listing.

## Files changed

- `vramd/web/index.html`: remembered approval review surface in Chat Configure → Tools.
- `vramd/web/app.js`: chat-scoped approval loading, rendering, and exact-scope revocation.
- `vramd/web/style.css`: compact approval review list styling.
- `tests/test_toolbox_navigation.js`: focused source-contract coverage for the review surface, chat scope, revoke endpoint, and unsaved-chat state.

## Implementation commits

- HTML: `7983486bdd6307130c7090bbe39c289638744a4c`
- JS: `8d017a3fd2d0cb49fc983c202bbcf62848f8936e`
- CSS: `152d6c3fdaf0a62808b4293d4427f80f8f0a4f4f`
- Frontend test: `b3a44645deb5df5a03c9af096ffc26de44667ab0`

## Validation

Automated and interactive user validation pending.

Focused commands:

```bash
{
  git pull
  node --test tests/test_toolbox_navigation.js
  node --check vramd/web/app.js
} | wl-copy
```

Interactive acceptance:
1. In a saved chat, open Configure → Tools.
2. Confirm remembered approvals for that chat are listed with a chat-only scope label.
3. Revoke one approval and confirm it disappears.
4. Switch to another chat and confirm its approvals are unchanged.
5. In a chat with no remembered approvals, confirm the empty state.
6. In New Chat, confirm the review section explains that a saved conversation is required.
7. Confirm Mock-test approvals do not appear in chat approval review.
8. Confirm Tool event cards and Allow once / Always allow in this chat / Deny continuation behavior remain unchanged.

## Explicit non-goals

- No global approvals or Toolbox-wide approval settings.
- No agent approval UI.
- No changes to permission fingerprints, authorization semantics, Tool dispatch, model continuation, or Mock-test behavior.
- No broad visual redesign.
