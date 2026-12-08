# Conversation prompt editing and response regeneration

**Status:** Approved for implementation on 2026-12-08. The implementation uses non-destructive branching; the original conversation must never be edited in place.

## Goals

- Let a user correct a previously submitted prompt and submit the corrected version.
- Let a user regenerate an assistant response for an existing prompt.
- Preserve the original conversation and its attachments.
- Preserve the generation settings needed to make a retry meaningful.
- Keep the existing flat, ordered conversation model understandable and recoverable.

## Current implementation constraints

- Conversations are persisted as ordered messages with stable message IDs and optional scheduler request IDs.
- SQLite schema version 4 stores branch ancestry and validated per-user-message generation options.
- User messages can contain managed image attachment references and immutable Library document snapshots. Image attachment records are scoped to a conversation.
- New conversation turns persist the effective model, max tokens, temperature, top-p, and Thinking state when explicitly supplied. Legacy turns without saved options remain valid.
- The API already supports durable user-message submission, idempotent client message IDs, request linking, terminal assistant outcomes, and recovery of incomplete/failed turns.
- The inference context builder deliberately excludes unanswered incomplete/interrupted exchanges and failed/cancelled exchanges with no useful partial answer.

These constraints mean that changing a message in place or simply replaying its prompt would risk losing later history, attachment ownership, or the original generation settings.

## Recommended behavior: fork, do not overwrite

Editing or regenerating a prior turn should create a **new conversation branch**. The original conversation remains unchanged and available in the history list.

This is the recommended default because it avoids silently deleting later messages and avoids making an irreversible edit to the user's only saved copy.

### Edit prompt

1. The user chooses **Edit** on a saved user message.
2. The composer opens with that message's editable text and attachment summary.
3. On submit, the application creates a new conversation containing all eligible messages before the selected user message, followed by the edited user message.
4. The assistant response and all later turns from the original conversation are not copied.
5. Inference starts in the new conversation using the selected turn's saved generation settings, unless the user explicitly changes them before submission.

### Regenerate response

1. The user chooses **Regenerate** on an assistant response.
2. The application identifies the immediately preceding user message for that response.
3. It creates a new conversation containing the eligible prefix through that user message.
4. It does not copy the old assistant response or any later turns.
5. Inference runs again with the original user content and saved generation settings.

Regeneration should be available only after the associated request has reached a terminal state. An active request must be cancelled or completed first. It should be available for completed responses and recoverable incomplete/failed/cancelled turns, subject to the same attachment and context validation as a normal send.

### Branch identity and presentation

- Record the parent conversation ID and source user-message ID on the new conversation.
- Use a clear derived title such as `<original title> (edited)` or `<original title> (regenerated)`, truncated to the existing 200-character title limit. The user can rename it normally.
- Show a small “Based on …” relationship in conversation details/history so users can return to the original.
- The branch becomes the active conversation only after its creation succeeds.

## Persistence and API requirements

A schema migration is required before implementation:

- Add nullable `parent_conversation_id` and `forked_from_message_id` metadata to conversations, with a foreign key for the parent conversation and an index for ancestry lookup.
- Add a nullable validated `generation_options_json` field to user messages. Store only user-facing inference options needed for a faithful retry: model name, max tokens, temperature, top-p, and Thinking state when explicitly supported. Do not store credentials, transient UI state, or internal runtime objects.
- Old messages without saved options remain valid. Regeneration of an old turn must clearly use current defaults, rather than pretending the original settings are known.
- Add a server-side fork operation keyed by a client operation ID so retries are idempotent.
- Validate that the source conversation and source user message belong together and that the source message is a user message.
- Create the fork from a consistent database snapshot. If attachment cloning or message copying fails, remove the incomplete fork and any newly created attachment files/records before returning an error.
- Keep the existing message/request IDs and conversation IDs stable in the original conversation. New branch messages receive new message IDs and no copied scheduler request IDs.

## Attachment handling

- Managed images must be cloned server-side into the new conversation. Do not copy filesystem paths or make the new conversation point at attachment records owned by the original.
- Verify cloned bytes against the stored MIME type, size, and SHA-256 metadata.
- Library attachments are already stored as immutable extracted-text snapshots in message content. Copy the snapshot and provenance fields as-is; do not require the original Library file to still exist.
- Re-run the normal attachment count/byte limits and inference-content validation on the branch.

## Context and recovery rules

- Build the branch prefix using the same eligibility rules as normal inference. Do not replay unanswered incomplete/interrupted turns or failed/cancelled turns with no useful partial answer.
- Preserve complete prior exchanges in order.
- Do not copy assistant messages after the selected user message.
- Preserve the original conversation's transcript and terminal outcomes even when the branch is later deleted.
- If the selected prompt itself is malformed or references an unavailable managed attachment, fail the branch operation with actionable recovery guidance; do not silently drop content.

## UI behavior

- Place **Edit** on user messages and **Regenerate** on assistant messages.
- Keep both actions disabled while a request, conversation restore, image read, or Library read is in progress.
- Show a confirmation that a new conversation will be created and the original will remain unchanged.
- For edits, preserve supported image and Library attachments. Do not silently discard attachments when the user edits only the text.
- On success, switch to the new branch and show a notice identifying the source conversation.
- On failure, leave the original transcript and current active conversation untouched.
- Use accessible names and keyboard-operable controls; do not rely on hover-only actions.

## Required regression coverage

- Schema migration from version 2 and opening databases with existing conversations.
- Forking before a selected user message preserves the exact eligible prefix and leaves the original byte-for-byte unchanged at the logical message level.
- Editing replaces only the selected prompt in the branch; regeneration preserves it exactly.
- Assistant and later messages are excluded from the branch.
- Managed images are cloned with new conversation-scoped IDs and verified metadata.
- Library text snapshots remain usable after the source Library file is deleted.
- Saved generation options are restored; legacy messages without options use explicit current-default behavior.
- Failed clone/copy operations clean up the partial branch and attachment storage.
- Idempotent retries do not create duplicate branches.
- Incomplete/failed/cancelled turns obey the existing context-eligibility rules.
- Browser tests cover action availability, confirmation, attachment preservation, failure recovery, branch switching, and keyboard accessibility.

## Approved product decision

On 2026-12-08 the user approved non-destructive branching for both Edit and Regenerate. The original conversation and its later turns remain intact. Each operation creates a separate conversation, and a failed operation must leave the original and the currently active conversation untouched.

## Implementation status

Implemented:
- SQLite schema v3 branch ancestry, fork-operation idempotency, and validated per-user-message generation options.
- Effective model and sampling/Thinking settings are persisted for both streamed browser chat and non-streamed/API queue turns. Pending branch settings can be updated until the first submission is claimed.
- Atomic branch creation with fresh message IDs, no inherited scheduler request IDs, eligible-prefix filtering, source/action/payload-bound idempotency, and a branch-scoped client message ID for safe streaming resubmission. Schema v4 stores a SHA-256 fingerprint of the original branch request so reusing an operation ID with changed edited text or generation settings returns HTTP 409 instead of silently replaying a different intent.
- Managed images are integrity-verified and cloned into independent branch-owned files/records. Staged files are cleaned on transaction failure or duplicate idempotent retry.
- POST /v1/conversations/{id}/branches supports Edit and Regenerate. The selected user message is copied with a branch-scoped client message ID and cloned attachments. The browser reuses that persisted message through the existing streaming endpoint, so it does not duplicate the prompt or re-upload its images. The optional prefix-only mode remains available to other clients. Regenerate explicitly rejects in-progress or unknown assistant outcomes while allowing persisted completed, failed, cancelled, incomplete and interrupted outcomes to be retried.
- Browser Edit and Regenerate controls are available on persisted messages. Edit opens the composer with saved attachments preserved; the API merges only replacement text into trusted stored content, then clones images and retains immutable Library snapshots. Regenerate confirms, creates a branch and resubmits the original prompt. Both reuse the persisted branch prompt through the existing streaming endpoint. The source remains untouched, and history/toasts identify branch ancestry.
- Legacy turns without saved generation settings explicitly use current defaults. An unsubmitted branch prompt is restored to the composer when its conversation is reopened.

Remaining:
- Execute Python and Node regression suites, including schema-v2 migration and staged-image cleanup, and inspect any failures.
- Run browser acceptance for editing, regeneration, attachment preservation, failure recovery, keyboard operation, and switching only after successful branch creation.
- Confirm the new terminal-outcome guard with the local API regression suite; no live model or GPU is needed.
- Verify cleanup under forced filesystem/database failures and test restart persistence on the local application.

Tests have been authored but not executed. No live model or GPU testing is required for this feature.
