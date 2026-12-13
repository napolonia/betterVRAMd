# Conversation prompt editing and response regeneration

**Status:** Approved product behavior; implementation and focused validation in progress.  
**Updated:** 2026-12-13

This document supersedes the earlier 2026-12-08 branch-everything proposal. Editing and regenerating do not create branches by default.

## Approved behavior

### Regenerate and retry

- Regenerate creates another assistant answer attempt for the same logical user turn in the same conversation.
- Each attempt keeps its own scheduler request ID, result, and generation metadata/metrics.
- A compact numbered attempt selector appears at the bottom of the assistant answer when multiple attempts exist. The newest attempt is selected by default.
- Failed or cancelled attempts use the action label **Retry**. Completed attempts use **Regenerate**. Both create another attempt for the same turn.
- Neither action creates a new conversation branch.

### Edit the latest user message

- Editing the latest user message replaces the prompt and removes its previous assistant answer(s) from the active transcript.
- The edited prompt is submitted again in the same conversation.
- This is not a branch and does not create a backup.

### Edit an earlier user message

When later turns exist, a custom application dialog offers:

1. **Branch conversation:** create a separate continuation from the edited prompt. The original conversation remains intact and available in History. No backup marker is shown.
2. **Clear following messages:** continue in the same conversation after clearing the selected message's old continuation and all later turns. Preserve the pre-edit continuation as one recoverable backup.

Cancel leaves the conversation unchanged.

### One-level backup and restore

- The backup contains the original selected user message and everything after it, including assistant attempts and later turns.
- The active transcript contains the edited prompt and its new continuation.
- A compact **Restore backup** marker appears immediately before the edited prompt.
- Selecting it opens the existing custom confirmation dialog. The warning explains that restoring replaces the current continuation and clears its messages.
- Confirm removes the current continuation and restores the preserved pre-edit continuation. Cancel changes nothing.
- This is deliberately one-level recovery, not version history. Do not back up the backup or retain the continuation being replaced by Restore.
- Only one unrestored backup is allowed per conversation. If one already exists, another earlier-message clear is unavailable until it is restored. Branching remains available. Editing the latest message does not create another backup.

## Persistence and API behavior

- SQLite schema v8 adds an is_backup flag to message rows and a one-per-conversation backup marker containing the original start position and position offset.
- Backup messages remain durable in the same conversation database and retain their original message IDs, request IDs, attempt records, generation metadata, and attachment references. They are excluded from the active transcript, active context, pending-turn recovery, and active request-to-message lookup.
- Backup restore deletes the edited continuation, returns the archived rows to their original positions, and removes the backup marker. It does not create another backup.
- Managed image and Library attachment records remain conversation-owned. Editing within the same conversation reuses the saved references and snapshots; no attachment cloning is needed for the clear/restore operation.
- Explicit branch creation continues to use the existing branch API, eligible-prefix rules, attachment cloning, and branch ancestry metadata. The branch API accepts edited prompts only; Regenerate has no branch operation.
- Request retries for attempts hidden in a backup are rejected until the backup is restored.

## Implementation and validation status

Implemented in source:
- Database schema/migration and single-level backup archive/restore operations.
- Same-conversation edit API and backup-restore API.
- Earlier-edit branch/clear choice using the existing custom confirmation dialog.
- Restore marker and destructive confirmation.
- Same-conversation Regenerate/Retry request submission.
- Numbered answer-attempt selector for multiple persisted assistant outcomes.
- Focused database, API, confirmation-dialog, and WebUI regression tests.

Still required:
- Run focused Python tests for conversation database, branching, and API behavior.
- Run focused Node tests for confirmation dialog and WebUI interactions.
- Inspect and fix any failures before broad validation.
- Browser acceptance for latest-message edit, earlier-message branch/clear, restore warning/cancel/confirm, multiple answer attempts, and retry after failure/cancellation.
- Verify image and Library attachment preservation through edit, clear, and restore.
- No live model or GPU testing is required for these software paths.
