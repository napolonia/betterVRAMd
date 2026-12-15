# betterVRAMd P6 Implementation Slice 30: Structured Model Tool-Call Transport

**Status:** Implemented, pending user validation  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** Slice 29 Tool invocation event orchestration

## Goal

Extend the inference contract so a model can return structured Tool calls, rather than requiring the application to infer calls from ordinary assistant prose. This is the protocol foundation for model-driven invocation through the existing trusted dispatch path.

## Starting point

- The manifest already declares Tool actions with names, descriptions, and validated JSON input schemas.
- Slices 26–27 enforce action authorization and global/chat Tool availability.
- Slice 28 persists Tool activity events; Slice 29 connects trusted action dispatch to those events.
- `InferenceResult` currently contains text and reasoning only.
- The scheduler stores chat messages and generation settings, but no model-facing Tool definitions.
- The llama.cpp chat adapter sends OpenAI-compatible chat-completion requests and currently parses only reasoning/content deltas. Any `tool_calls` response fields are ignored.
- The streaming API persists and relays assistant text, but has no structured Tool-call result representation.

## Scope

1. Define a validated, bounded structured Tool-call result type in the common inference contract.
2. Allow trusted application code to pass a bounded list of OpenAI-compatible Tool definitions through scheduler admission and manager execution to chat backends.
3. Have the llama.cpp chat adapter include Tool definitions and automatic Tool selection only when a non-empty trusted Tool list is supplied.
4. Parse non-streaming `message.tool_calls` and streamed `delta.tool_calls`, including fragmented function names and JSON argument strings.
5. Validate call count, call identifiers, function names, argument payload size, JSON syntax, and top-level argument shape before returning structured calls.
6. Preserve ordinary assistant content, reasoning, finish reason, token usage, and existing behavior when no Tools are supplied.
7. Add focused tests for valid calls, fragmented streaming calls, malformed/oversized calls, multiple calls, and no-Tools compatibility.

## Protocol and safety constraints

- Tool definitions are assembled by trusted application code from installed manifests and effective chat availability. Client request payloads and model output cannot create or expand the available Tool set.
- The model-facing function name is an opaque application-generated identifier mapped back to one exact installed plugin/component/action identity. It is not treated as an authority-bearing identity by itself.
- Input schemas come from the validated installed manifest. The model's arguments remain untrusted and must be validated again by the existing runtime invocation path.
- Structured Tool calls are data, not permission. This slice does not execute calls, approve actions, or bypass Slices 26–29.
- Do not interpret text that merely resembles a Tool call as a structured call.
- Tool-call arguments must be valid JSON objects and remain within explicit size/depth/count limits.
- A backend that does not support structured Tool calls must fail closed when trusted Tool definitions are supplied; it must not silently pretend the model was given Tools.
- With no Tool definitions, the inference request and result behavior must remain backward compatible.

## Explicit non-goals

- No model-driven execution loop or invocation dispatch.
- No approval prompts, approval continuation, or denial handling.
- No public API field that lets callers supply arbitrary Tool definitions.
- No Tool activity or approval UI.
- No web-search Tool or file-access Tool implementation.
- No cancellation/Force Quit changes.
- No automatic retry or replay of historical Tool events.

## Implementation checklist

- [x] Add the common structured Tool-call result model and validation limits.
- [x] Thread trusted Tool definitions through scheduler requests and manager execution.
- [x] Add llama.cpp request serialization and non-streaming Tool-call parsing.
- [x] Add incremental streaming Tool-call assembly.
- [x] Add focused inference and scheduler tests. Manager execution wiring is covered through the shared scheduler request path.
- [ ] Reconcile the completed slice into `docs/P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`.

## Focused validation plan

Focused validation:

```bash
.venv/bin/python -m pytest tests/test_inference_tool_calls.py -q
.venv/bin/python -m compileall -q \
  vramd/inference/base.py \
  vramd/inference/llama_cpp.py \
  vramd/core/scheduler.py \
  vramd/core/manager.py
```

The slice is implemented and awaiting user-run validation. Do not run the full repository suite.

## Exit criteria

A chat backend can receive trusted Tool definitions and return validated structured Tool calls through the common inference result without executing them. Ordinary text-only inference remains unchanged. The subsequent orchestration slice will map calls to installed actions and route them through `BetterVRAMdAPI.invoke_plugin_action`.
