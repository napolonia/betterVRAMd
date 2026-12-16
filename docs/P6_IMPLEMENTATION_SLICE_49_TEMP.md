# betterVRAMd P6 Implementation Slice 49: Clarify New-chat Tool Use and Saved Approval Review

**Status:** Implemented; focused user validation pending  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** Slice 48, Chat Approval Review and Revocation  
**Design authority:** `docs/P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`

## Problem

The Slice 48 unsaved-chat state displayed:

> Save this conversation to review remembered approvals.

Although technically intended only for the remembered-approval review panel, this wording appeared inside Chat Configure → Tools and could reasonably be read as a requirement to save a conversation before Tools could be used. That contradicts the approved requirement that every new and existing chat can select and use currently eligible Tools.

## Required distinction

- **Tool inventory and selection:** Available in New Chat before a conversation exists. The selector loads the current globally enabled and dependency-ready Tool inventory without a `conversation_id`.
- **New-chat overrides:** A user can deactivate a Tool before the first message. The selection is held locally in `pendingNewChatToolOverrides`.
- **First message:** Normal chat creation establishes the conversation ID, applies pending per-chat Tool overrides, and then dispatches the chat turn through the shared application-owned Tool orchestration path.
- **Remembered approval review:** Listing and revoking approvals remembered for a particular chat requires that chat's persisted conversation ID. This is only a limitation of that review/revocation panel.
- **Execution and authorization:** A new chat does not bypass global availability, dependency readiness, action authorization, or required approval. The normal trusted execution pipeline remains unchanged.

## Implementation

- Reworded the unsaved-chat remembered-approval status in `vramd/web/index.html` and `vramd/web/app.js`:
  - “Tool use does not require a saved conversation. Save this chat only to review or revoke remembered approvals.”
- Updated the frontend contract test to reject the ambiguous old wording and require the explicit distinction.
- Added a focused regression test proving the New Chat selector:
  - Loads the Tool inventory without a conversation ID.
  - Defaults to globally enabled and dependency-ready Tools.
  - Retains local deactivation overrides before the first message.
  - Does not route unsaved-chat selection through the saved-chat availability endpoint.
- Updated the main P6 design document to state explicitly that saved conversation identity is never a prerequisite for Tool inventory, selection, first-message submission, or model-driven execution.

## Non-goals

- No changes to backend availability, authorization, approval, durable event, or dispatch semantics.
- No changes to the standalone Mock-test internal event scope.
- No weakening of global availability, dependency, action authorization, or approval requirements.
- No change to how remembered approvals are scoped or revoked.

## Follow-up regression-test correction

The first user run exposed an incorrect regular expression in the new test: it expected the query-string ternary to have a different source layout than the actual implementation. The application code was correct; the assertion now matches the actual `? "?conversation_id=" + encodeURIComponent(conversationId) : ""` expression. Commit: `e262c42eb06f2f3549cea553887a222d8b73cafc`.

## Focused validation

Run after pulling:

```bash
{
  node --test tests/test_toolbox_navigation.js
  node --check vramd/web/app.js
} | wl-copy
```

Interactive acceptance:

1. Open New Chat and open Configure → Tools.
2. Confirm the status explicitly says that Tool use does not require a saved conversation.
3. Confirm globally enabled and dependency-ready Tools appear in the selector.
4. Deactivate one Tool before sending the first message.
5. Send a message that invokes an enabled Tool and verify the normal Tool event/approval/result flow completes.
6. Confirm the saved conversation retains the pre-message Tool selection.
7. Open an existing conversation and confirm its Tool selection remains independent.
8. Confirm remembered approval review/revocation remains available after the conversation is saved.

