# P6 Implementation Slice 45 — ordinary chat Tool follow-up context

## Problem

Live testing on 2026-12-16 showed a native Qwen2.5-0.5B-Instruct Tool call being parsed and executed successfully, while the chat turn ended without a final answer. No follow-up inference request appeared in the scheduler logs.

## Root cause

The normal queued-chat endpoint only populated the Tool loop's persistent `conversation_context` when optional `context_client_message_ids` were supplied. Ordinary new-chat turns do not send that optional selection field. The Tool loop therefore executed the Tool, appended its result locally, then rejected the follow-up because it had no conversation ID.

## Implementation

- Always pass conversation scope for a normal persistent chat turn, independently of optional context selection.
- When no explicit context-message selection exists, seed the follow-up context list with the current user message ID.
- Preserve explicitly selected context and image-derived context when provided.
- Leave structured-call parsing, authorization, approval, runtime execution and sandbox behavior unchanged.

## Expected runtime sequence

1. llama.cpp returns a validated structured Tool call.
2. betterVRAMd dispatches it through the existing authorization and runtime path.
3. The Tool result is appended as a protocol Tool message.
4. A second scheduler request is submitted with the assistant Tool-call message and Tool result.
5. Follow-up tokens are streamed into the original chat response and the model produces its final answer.

## Validation

Implementation commit: `966d3cc276567bb2db1e995a0f64d67e98b8a52a`.

Pending focused automated tests and live validation with Qwen2.5-0.5B-Instruct and Qwen2.5-Coder.

## Scope guard

No changes to Tool authorization, approval scope, plugin sandboxing, model-family parser policy, or P4 calibration/inference behavior.
