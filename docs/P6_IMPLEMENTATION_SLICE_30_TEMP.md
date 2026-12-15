# betterVRAMd P6 Implementation Slice 30: Structured Model Tool-Call Transport

**Status:** Implemented and user-validated  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** Slice 29 Tool invocation event orchestration

## Goal

Extend the inference contract so a model can return structured Tool calls, rather than requiring the application to infer calls from ordinary assistant prose. This is the protocol foundation for model-driven invocation through the existing trusted dispatch path.

## Implemented

- Added `InferenceToolCall` and bounded `InferenceResult.tool_calls` to the common inference contract. Calls require a bounded ID, constrained function name, and valid JSON-object arguments capped at 256 KiB and depth 32. Results accept at most 16 calls.
- Added trusted Tool-definition storage to scheduler requests, with bounded JSON size/count and chat-only admission. The manager forwards definitions to the backend for queued chat inference.
- The llama.cpp adapter sends supplied function definitions with `tool_choice: auto`, includes them in context-template estimation, parses non-streaming calls, and incrementally assembles streamed function names and JSON argument fragments.
- Malformed, incomplete, oversized, unsupported, or unsolicited Tool calls are rejected. Backends using the common plain-text fallback fail closed when non-empty Tool definitions are supplied.
- The streaming-fragment regression found in the first validation run was fixed by normalizing accumulated calls into the standard nested function structure before parsing.

## Validation

User-run validation on 2026-12-15:

```text
tests/test_inference_tool_calls.py -q
7 passed in 0.18s
```

The focused test suite passed. No full repository suite was run.

## Boundaries

This slice does not assemble Tool definitions from the installed registry, expose them through public chat requests, execute model-returned calls, or add approval/activity UI. Structured model output remains untrusted and must be mapped and routed through the existing availability, authorization, and event-recording path by the next orchestration slice.

## Exit result

A chat backend can receive trusted Tool definitions and return validated structured Tool calls through the common inference result without executing them. Ordinary text-only inference remains backward compatible.
