# P6 Implementation Slice 40: Model-Agnostic Tool-Call Protocol Boundary

**Status:** Code implemented; focused user validation pending  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** Slice 38, Operational Plugin Toolbox  
**Related:** Slice 30 structured model Tool-call transport; Slices 31–33 trusted catalog and dispatch; Slices 35–37 approval, continuation and activity UI.

## Goal

Make model Tool calling portable across inference backends without moving model-format parsing into the plugin or API authorization layers. Use the strongest applicable ideas from LM Studio and vLLM while preserving betterVRAMd's existing fail-closed security boundary.

## Findings from reference implementations

### LM Studio

The public `lmstudio-js` `act()` implementation receives structured Tool-call lifecycle events from its inference layer. It keeps generation, Tool request parsing, argument validation, guard/approval, execution, Tool-result insertion and follow-up generation as distinct stages. Raw model text is not treated as an executable request.

Useful design points:
- A normalized Tool-call request is the boundary between inference and application orchestration.
- Tool-call generation has explicit start/name/argument/end/failure events.
- Tool lookup and argument validation happen before execution.
- A denied or failed call becomes a Tool result where the conversation can safely continue.
- The model receives Tool results in a subsequent generation round.

### vLLM

vLLM makes model-format handling explicit through registered Tool parsers. The selected parser handles both complete responses and streaming deltas. Parser choice is separate from the OpenAI-compatible Tool schema and from execution. Where supported, structured decoding can constrain the Tool-call envelope and argument schema independently.

Useful design points:
- Different model families require different parsers and sometimes a matching chat template.
- Parser availability is not inferred merely because Tool schemas were inserted into a prompt.
- Streaming and non-streaming parsing must produce the same normalized Tool-call representation.
- Structured decoding is an optional backend capability, not a universal assumption.
- Unsupported or incompatible parser/template combinations must be reported honestly.

### Difference from betterVRAMd

betterVRAMd currently uses llama.cpp's server-side Jinja/chat-template handling and consumes its OpenAI-compatible structured `tool_calls` response. This differs from vLLM's explicit `--tool-call-parser` selection: llama.cpp chooses its parser from the active model/template implementation, while vLLM exposes a parser registry and operator-selected parser.

LM Studio's lifecycle pattern is already reflected in betterVRAMd's normalized `InferenceToolCall`, trusted request-owned catalog, dispatch, authorization, approval, durable events and continuation loop. Do not duplicate those layers or add a second text parser in the API.

## Design decisions

1. **Inference backend owns model-format parsing.** Each backend must convert its native structured Tool-call output into the common `InferenceToolCall` contract. The API and plugin runtime never parse model-family-specific markers.
2. **No arbitrary text fallback.** Markdown-fenced JSON, plain JSON, XML-looking text, prose, or guessed function names are ordinary assistant content unless the selected backend explicitly recognizes them as structured Tool calls.
3. **One normalized lifecycle.** Backend-specific streaming/non-streaming protocols map to the same bounded call structure. The application validates every call against the exact scheduler-request-owned catalog before dispatch.
4. **Parser/template compatibility is explicit.** A backend may expose its parser/template mode and structured-decoding support when it can report them reliably. Missing metadata remains unknown. Prompt rendering alone is not proof of parser support.
5. **Capabilities are tri-state.** `true`, `false`, and `null` remain distinct. Template presence is reported independently from Tool-call parser capability; missing/null metadata must not be collapsed into a false claim.
6. **Structured decoding is optional.** Use it only when the selected backend explicitly supports it and can preserve the model's required Tool-call format. Do not force a generic JSON envelope onto native XML, Pythonic, or other formats.
7. **Security remains model-independent.** Availability, exact catalog resolution, argument schema validation, authorization, approval, event persistence, sandbox invocation and result limits remain application-owned and mandatory for every backend.
8. **No model-name heuristics.** Do not select parser modes from model names, quantization names, or prompt appearance. A future backend-specific parser setting must be explicit, validated, and tied to the worker configuration.

## Implementation scope

- Correct llama.cpp capability reporting so Tool flags and template-presence flags are independently tri-state.
- Preserve unknown capability values when `/props` returns null or omits metadata.
- Add regression tests for absent, null, partial and populated template/capability metadata.
- Record the backend contract and reference comparison here and in the P6 design log.
- Do not add a generic text/JSON parser, model-name matching, or vLLM-specific flags to the llama.cpp worker.
- Do not alter plugin dispatch, approvals, event lifecycle, or the existing Tool continuation loop in this slice.

## Acceptance criteria

- [ ] The common inference result remains the only model-to-application Tool-call boundary.
- [ ] llama.cpp reports template presence independently from `chat_template_caps`.
- [ ] Missing or null metadata is shown as unknown, not unsupported.
- [ ] Explicit false capability values remain false.
- [ ] Streaming and non-streaming llama.cpp responses continue to produce the same normalized call contract.
- [ ] Fenced JSON or ordinary assistant text never becomes an executable Tool call.
- [ ] All normalized calls still pass through the request-owned catalog and trusted dispatch path.
- [ ] No backend-specific format parsing is added to the API/plugin layers.

## Focused validation

- `.venv/bin/python -m pytest tests/test_llama_cpp_chat.py -q`
- `.venv/bin/python -m pytest tests/test_manager_tool_capabilities.py -q`
- `.venv/bin/python -m compileall -q vramd/inference/llama_cpp.py vramd/core/manager.py`

## Completion record

- `LlamaCppBackend.get_tool_capabilities()` now evaluates capability flags independently from template-presence fields.
- Capability flags and template-presence values are tri-state. Missing or explicit-null values remain `None`; empty template strings are `False`; non-empty template strings are `True`.
- Partial `/props` responses can still report template presence when `chat_template_caps` is absent or null.
- A response with none of the relevant metadata keys still returns `None`, preserving compatibility with older server builds.
- Regression coverage now includes partial metadata, explicit nulls, invalid capability values, and entirely absent metadata.
- This does not repair the custom worker's all-null `/props` response. It prevents the application from collapsing unknown into false.

Code is committed; user-run focused validation is pending. The all-null custom llama.cpp `/props` report remains a separate diagnostic finding.
