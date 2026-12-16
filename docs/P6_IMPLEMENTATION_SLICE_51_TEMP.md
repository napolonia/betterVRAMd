# P6 Implementation Slice 51: shared Tool orchestration and GPU-free Demo Model

**Status:** Implemented; focused user validation pending.  
**Date:** 2026-12-16  
**Branch:** `vmm-sleep-wake`

## Goal

Make the built-in Demo Model a GPU-free participant in the real application-owned Tool orchestration path, and preserve a real inference model's awake residency across the full structured Tool-call round-trip.

## Implementation

- The Demo Model creates actual `InferenceToolCall` objects from the request's supplied Tool catalogue. It derives required argument values from each function schema, supports deterministic same-round multi-call, multi-round, and controlled-failure scenarios, and produces its follow-up answer from returned Tool-result messages.
- Demo requests use synthetic request identities and the same stream registration, private catalogue/context snapshots, dispatch function, durable Tool-event recording, and chat Tool loop as queued model requests. The Demo Model itself never calls the inference manager or loads a backend.
- The Demo catalogue is built for persistent chats even when queue workers are disabled. The Demo request and each follow-up are submitted through the shared stream boundary, not a Demo-only shortcut around Tool orchestration.
- Added model-turn leases. A lease is acquired before the first queued inference can be claimed, prevents the manager's idle cleanup from sleeping the model between Tool execution and follow-up inference, and is released when the outer chat turn finishes. Normal model cleanup resumes after release.
- Corrected the follow-up submission callback parameter name so the shared stream boundary can call custom follow-up submitters through its `on_progress` keyword.
- Added concise logs when structured Tool-call results reach the chat handler and when a batch is dispatched, to pinpoint any remaining real-model hand-off gap.
- No new security gates or sandbox-policy changes are introduced in this slice. Security-hardening work is deferred until the functional Tool workflow is proven.

## Focused tests

- `tests/test_demo_model_tools.py`: structured call generation, multiple supplied Tools, Tool-result follow-up, and unchanged no-Tool behavior.
- `tests/test_manager_parallel_inference.py`: a turn lease prevents idle Sleep between inference requests and returns the model to Sleep after release.
- `tests/test_plugin_chat_tool_loop_integration.py`: drives the Demo Model through the installed mock Tool runtime, checks the durable Tool event, and verifies that no inference-manager request or model Sleep was used.

## Acceptance

- Demo Model Tool calls appear as structured calls, never fenced JSON or ordinary assistant text.
- Demo requests do not load, wake, or sleep any registered inference model.
- The shared Tool loop executes the selected Tool, persists its event, returns the result to the Demo Model, and produces a final answer.
- A real model remains awake from initial structured Tool call through Tool execution and resumed inference; Sleep is allowed after the complete turn ends.

Implementation commits: `dbd7f8f`, `2670735`, `0aab1d8`, `5354081`, `610f8af`, `20dc34a`, `00c95ec`, `22ca3a1`, `83845a5`, `5e3bff8`, `41f127d`, `8054123`, `b370770`, `37fcffe`, `384c04d`, `3ae6801`.

Real-model/backend acceptance remains a separate user test after the GPU-free application path passes.
