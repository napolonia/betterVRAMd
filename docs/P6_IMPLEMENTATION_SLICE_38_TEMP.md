# betterVRAMd P6 Implementation Slice 38: Model-Agnostic Inference Tool-Protocol Contract

**Status:** Inference contract and focused regression suites user-validated; real-model/backend acceptance remains outstanding  
**Branch:** `vmm-sleep-wake`  
**Predecessors:** Slices 30–37 and the approved P6 inference-protocol architecture baseline  
**Design reference:** `docs/P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`, especially “Reference implementation review — 2026-12-16”

## Goal

Establish and test a truthful, model-agnostic contract between betterVRAMd's common inference interface and the actual llama.cpp worker before reconnecting model-driven Tool calling to the chat loop.

This slice is a protocol/capability audit and contract foundation. It must not repeat the reverted Qwen-only prompt/parser experiment, and it must not change the trusted Toolbox execution, authorization, approval, event, or continuation architecture unless a specific contract defect is demonstrated by the audit.

## Non-negotiable model-agnostic requirement

- Tool calling is not specific to Qwen, Qwen2.5-Coder, or any other model family.
- Qwen2.5-Coder is only the initial real-model test fixture because it was used during earlier testing.
- Any model trained or configured to use Tools should be eligible to use the chat's selected Tools when its backend exposes a compatible structured Tool-call protocol and the selected model/template configuration supports that protocol.
- Do not use a model-family name as the adapter-selection mechanism or as proof of compatibility.
- Select adapters by verified protocol format and backend/template capability. One adapter may support multiple model families; one model family may need different adapters for different templates or backends.
- Model identity may be retained as diagnostic or compatibility-hint metadata, but never as the sole basis for enabling Tool calls.
- Model capability and Tool access are independent gates. The model must have a verified protocol path, and each Tool must separately be installed, globally available/enabled, dependency-ready, and explicitly selected for the current chat/agent context.
- This is not a promise that every model/template works automatically. Unsupported or unverified combinations must clearly run without Tools or fail closed; they must never fall back to interpreting prose, fenced JSON, or arbitrary JSON-looking text as calls.

## Scope

### 1. Audit the live inference path

Inspect the current branch implementation, not old slice drafts or assumptions. Trace:

- How the owned llama.cpp worker is configured and launched, including Jinja/template-related arguments.
- Which model/template metadata is available to the application and where it originates.
- How chat capabilities are currently discovered/reported.
- How Tool definitions enter the backend request.
- How non-streaming and streaming structured Tool calls are returned and normalized.
- How assistant Tool-call messages and correlated Tool results are represented on follow-up requests.
- Which code paths are actually invoked versus dormant/orphaned helpers.
- Whether ordinary text-only chat remains unchanged when no verified Tool protocol is selected.

Record concrete file/function evidence in the implementation notes. The dormant Qwen-specific `tool_protocols.py` helper was removed after the repository-wide source-reference audit found no consumers outside documentation. Do not restore or reactivate its filename-based detection or text-envelope parser. Generic `tool_call_protocol` metadata plumbing is distinct and remains subject to the verified capability contract.

### 2. Define a backend-independent adapter contract

The common inference layer must not depend on Qwen or llama.cpp-specific payload structures.

The adapter contract must express, at minimum:

- A stable protocol/adapter identifier based on protocol format, not model family.
- Verified capability information for the active backend/model/template combination.
- How trusted Tool definitions are supplied to inference.
- How structured Tool calls are extracted and normalized into the existing bounded common `InferenceToolCall` representation.
- How assistant Tool-call history and Tool results are encoded for continuation.
- Equivalent semantics for streaming and non-streaming responses.
- Explicit unsupported, malformed, incomplete, or mismatched protocol outcomes.

The adapter may be backend-specific where required, but application orchestration must consume only the common inference contract. Adapters must not authorize, resolve plugin identities, execute Tools, approve actions, or own conversation state.

### 3. Capability discovery and fail-closed behavior

- Distinguish “Jinja is enabled” from “the active template supports this Tool-call protocol.”
- Capability must be based on backend/template evidence or an explicit verified configuration tied to the active model/template; a guessed model name or filename is insufficient.
- Do not advertise Tool capability when the active combination is unknown or unsupported.
- A supported adapter must be selected deterministically from verified protocol capability, not a hardcoded model-family branch.
- If capability cannot be established, the request receives no model-facing Tool definitions and ordinary chat continues safely, or the request returns a clear unsupported-capability error where Tools were explicitly required.
- Malformed, incomplete, unsolicited, unknown, or protocol-mismatched structured calls fail closed.
- Never parse assistant prose, Markdown fences, or arbitrary JSON-looking text as a Tool call.

### 4. Protocol fixtures and model-family independence

Add contract fixtures that exercise the same common adapter interface with at least two distinct protocol-format fixtures, representing different model-native Tool-call encodings. Where practical, include multiple model-family labels using the same protocol fixture to prove that family identity does not control adapter selection.

- Qwen2.5-Coder may remain the first real-model fixture, not the only fixture and not a special-case implementation.
- Additional fixture(s) must prove that a different model family can use the same adapter when it emits the same protocol format.
- A distinct protocol fixture must prove that another adapter can normalize a different native format without changing the common inference contract.
- Fixtures must be deterministic and must not require downloading large model weights.
- Real-model/backend acceptance is recorded separately from protocol-fixture tests. Do not claim universal real-model support based only on fixtures.

### 5. Preserve the existing application-owned Tool flow

The slice must preserve and contract-test the existing boundaries:

- The request-owned Tool catalogue remains the only source of model-facing Tool definitions and opaque action-name mappings.
- The model's returned call is untrusted data.
- The exact request-owned catalogue is still required to resolve calls.
- Availability, dependency readiness, authorization, approval, event recording, bounded execution, and continuation remain application-owned.
- The adapter only translates protocol data.
- No plugin execution or authorization moves into llama.cpp or the adapter.
- The model remains awake during ordinary lightweight Tool execution; no automatic Sleep/Wake behavior is introduced by this slice.

## Explicit non-goals

- Do not connect this inference adapter to the scheduler-backed application Tool-dispatch loop in this slice. The selected adapter is now wired only inside the llama.cpp inference boundary; application dispatch remains a separate next slice after this contract is verified.
- Do not change Toolbox UI, chat Tool selection UI, approval UI, or Tool event rendering.
- Do not redesign plugin packages, runtime sandboxing, action authorization, approval scope, or durable event lifecycle.
- Do not add a text/JSON prompt-parsing fallback.
- Do not make Qwen the default, mandatory, or only supported model family.
- Do not claim that `--jinja` alone proves Tool support.
- Do not implement the previous Slice 39 model-state refresh/debug scope as part of this protocol slice.

## Implementation progress — 2026-12-16

### Initial capability-gate implementation

Committed changes:

- `2cfba401`: llama.cpp Tool capability discovery no longer reports `"native"` unconditionally. It reports the protocol identifier `openai_chat_completions_v1` only when the worker explicitly reports `supports_tools=True`, an active chat-template string is present, and no explicit `supports_tool_calls=False` contradicts that capability. Missing/unknown metadata remains unsupported.
- `2593f0ec`: manager capability validation accepts the protocol-format identifier rather than Qwen/model-family adapter names.
- `ce530109`: tests cover positive capability evidence and missing, false, contradictory, or incomplete metadata.
- `c440ee34`: live llama.cpp chat requests now fail closed before rendering/sending Tool definitions unless the active worker reports the verified protocol. The detected protocol is carried through both text and image-bearing chat completion paths. This does not change application-side Tool authorization or execution.
- `69b1b872`: tests cover refusal without verified capability and successful Tool-definition delivery when the template explicitly advertises Tool support.

This is an initial safety gate, not the completed adapter architecture. The live llama.cpp wire format is still OpenAI-compatible structured `tool_calls`; generic adapter registration, a second protocol-format fixture, adapter-owned continuation encoding, and the full streaming/non-streaming contract remain outstanding.

**User validation update — 2026-12-16:** `tests/test_inference_tool_calls.py` passed (15 tests). `tests/test_llama_cpp_chat.py` initially had 40 passes and one failure: the assistant Tool-call continuation test used a backend fixture with no IPC client, so the new capability check attempted a real `props` request. The test fixture now mocks worker properties with an explicit active template and `supports_tools=True` (`aa3fa6c7`). This preserves the production fail-closed gate while making the test exercise continuation-message preservation. The focused llama.cpp suite must be rerun before this increment is accepted. Do not mark Slice 38 complete until focused tests and subsequent contract work pass.

### Generic adapter contract increment

Committed after the focused capability-gate tests passed:

- `2e766df9`: adds `vramd/inference/tool_adapters.py` with a backend-independent `ToolProtocolAdapter` contract, explicit verified `ToolProtocolCapability`, and deterministic registry keyed by protocol identifier. The contract is bidirectional: structured response normalization and continuation encoding are both required. It contains no model-family selector and has no authorization or execution responsibilities.
- `25fe82fd`: adds deterministic contract tests for two protocol formats (OpenAI Chat Completions and Anthropic-style `tool_use` blocks), same-protocol selection across different template identities, common `InferenceToolCall` equivalence, backend/protocol mismatch, duplicate registration, and incomplete capability identity.

These are fixture adapters proving the registry contract, not production support for Anthropic or another backend. The new registry is not yet connected to the live llama.cpp path, as required by the slice non-goal. The dormant `tool_protocols.py` Qwen helper was removed after its repository-wide references were audited.

**User validation — 2026-12-16:** `tests/test_tool_protocol_adapters.py` — initial generic-registry suite **6 passed**, then production-adapter suite **13 passed** after two assertion/diagnostic corrections; `tests/test_inference_tool_calls.py` — **15 passed**; `tests/test_llama_cpp_chat.py` — **41 passed**. The production adapter, continuation-history checks, and adversarial-payload regression cases are now user-validated. Latest focused results: adapter contract **19/19**, llama.cpp chat **43/43**, common inference Tool calls **15/15**.

## Initial source-audit findings — 2026-12-16

The initial pass against the published branch confirmed why a replacement slice was necessary. The first two findings below describe the pre-Slice-38 baseline; the implementation updates that followed are recorded in the progress section.

- `vramd/inference/llama_cpp.py` starts the owned worker with `--jinja`, but that is only template/Jinja enablement, not proof that the active model template supports structured Tool calls.
- Before `2cfba401`, `LlamaCppBackend.get_tool_capabilities()` labelled the protocol `"native"` whenever metadata keys were present, without identifying a verified protocol format or proving sufficient support. This has since been replaced by the explicit capability gate described above.
- Before `c440ee34`, the backend accepted only `None` or `"native"` as the protocol selector and sent OpenAI-compatible structured Tool fields without first verifying active-template support. This has since been replaced by the fail-closed gate described above.
- The existing structured call parser and streaming-fragment assembler are useful common-boundary building blocks, but the live path does not yet demonstrate that the active template emits that format. It also needs an explicit capability gate before sending definitions.
- `vramd/inference/tool_protocols.py` is dormant in the inspected `llama_cpp.py` path. Its `detect_tool_call_protocol()` guesses from the model filename, maps most models to `"native"`, and includes a Qwen2.5-Coder text-envelope prompt/parser. That is precisely the family-name/text-parsing design this slice must not reactivate.
- The common `InferenceToolCall` contract in `vramd/inference/base.py` already provides a useful bounded, backend-independent call representation. The current llama.cpp message normalization also accepts assistant Tool-call history and correlated Tool-result messages, but this needs contract tests for the active adapter and continuation path.

These findings are an audit baseline, not a claim that the current branch has verified Tool support for any particular model/template. The implementation must now replace the unconditional `native` label with truthful capability/protocol selection and cover the request, response, and continuation directions with protocol fixtures.

### First user validation feedback and corrective patch

- User validation returned 11 passing adapter tests and two failures. The failures exposed assertion/diagnostic mismatches, not failures in protocol extraction or continuation encoding.
- Prose or JSON-looking content without a structured `tool_calls` field is now explicitly tested as producing zero calls. It is ignored rather than treated as malformed Tool-call data; no text parsing fallback is introduced.
- Continuation validation now distinguishes missing results from duplicate results, while still rejecting uncorrelated/unsolicited result IDs. This gives precise fail-closed diagnostics.
- Corrective commits: `89aaea6` and `ed46744`. Re-run focused adapter tests before marking this increment validated.

### Continuation-history and adversarial-payload hardening — user-validated

- Follow-up user validation exposed two defects in the newly added hardening tests: the history gate only activated for assistant Tool-call messages (so orphan `role=tool` entries bypassed it), and oversized arguments were rejected by a generic incomplete/oversized diagnostic before reaching the bounded-JSON parser.
- Fixed the history detector to activate for either assistant Tool-call batches or Tool-result messages, ensuring orphan results are rejected by the existing ordered-history validator before inference.
- Split oversized argument-size validation from the generic field validation and now report the specific oversized-arguments diagnostic.
- Updated the corresponding regression expectations. Commits: `b7cf0f0`, `5dfb22c`, `288745c`.
- User validation on 2026-12-16: `tests/test_tool_protocol_adapters.py` **19 passed in 0.05s**; `tests/test_llama_cpp_chat.py` **43 passed in 0.18s**. `tests/test_inference_tool_calls.py` had already passed **15/15** in the preceding validation round.

### Production OpenAI protocol adapter increment — implementation committed and user-validated

- Added `OpenAIChatCompletionsAdapter` for the verified `openai_chat_completions_v1` format on the `llama.cpp` backend. It normalizes only structured `tool_calls` fields into `InferenceToolCall`; prose and JSON-looking content are not parsed.
- Added a production default registry containing only implemented adapters. The live llama.cpp path now constructs a verified capability record from backend identity, protocol identifier, and a SHA-256 identity of the active chat-template text, then selects the adapter through the registry. Model-family identity is not consulted.
- Added protocol-owned streaming fragment assembly with bounded indices and argument payloads. The llama.cpp SSE path delegates fragment assembly and final structured-call normalization to the selected adapter.
- Added bidirectional continuation encoding. Existing assistant Tool-call history and following correlated Tool-result messages are validated, normalized, and re-encoded by the selected adapter before being sent to the worker. Result messages are ordered by original call order; missing, duplicate, unsolicited, or mismatched results fail closed.
- The adapter remains a protocol translation component only. It has no plugin identity resolution, authorization, approval, execution, or conversation-state access. The trusted application Tool loop is not changed by this increment.
- Added tests for native response normalization, malformed/duplicate calls, streaming/non-streaming equivalence, fragment rejection, continuation correlation, and production registry selection. These new tests and the affected llama.cpp suite are awaiting user execution.

### Ordinary no-Tool chat regression guard — user-validated

- Strengthened `test_generate_messages_uses_native_template_and_counts_special_tokens` to assert that a normal chat request with no Tool definitions does not call worker capability discovery (`/props`) at all.
- The existing assertions continue to verify that the original messages are sent unchanged to `/apply-template` and that ordinary generation uses the same token-counting and generation path.
- Implementation commit: `f7d098d`. User validation: `tests/test_llama_cpp_chat.py` **43 passed in 0.19s**, including the new assertion.

## Required tests

1. Adapter registration/selection is based on verified protocol and backend/template capability, not model-family identity.
2. Two model-family identities using the same protocol select the same adapter and produce equivalent common calls.
3. A different protocol fixture selects a different adapter while preserving the same common inference contract.
4. Tool definitions are passed only when the active combination is verified as compatible.
5. Jinja enabled without verified Tool-template support does not advertise Tool capability.
6. Unsupported or missing template/protocol metadata fails closed.
7. Structured non-streaming Tool calls normalize correctly.
8. Structured streaming fragments normalize to the same result as non-streaming output.
9. Assistant Tool-call history and correlated Tool results are encoded correctly for follow-up inference.
10. Malformed, incomplete, oversized, duplicate, unsolicited, or protocol-mismatched calls are rejected.
11. Ordinary assistant prose, fenced JSON, and arbitrary JSON-looking text never become Tool calls.
12. No-Tool ordinary chat behavior remains unchanged.
13. Adapter code cannot dispatch actions, authorize calls, or bypass the request-owned catalogue.
14. Existing common inference and llama.cpp command tests remain green.

## Exit criteria

- The live llama.cpp inference path has been audited and the dormant helper is confirmed absent from the live backend import path. A complete repository-wide reference audit is still required before deleting the helper.
- A backend-independent adapter contract exists and is covered by deterministic protocol fixtures.
- Adapter selection is model-family agnostic and capability-driven.
- Both call extraction and continuation-history/result encoding are covered.
- Streaming and non-streaming paths have equivalent structured semantics.
- Unsupported combinations fail closed without text parsing or false capability claims.
- The ordinary no-Tool chat path remains intact.
- Focused tests pass and implementation notes identify any remaining real-model acceptance gap.

## Handoff to Slice 39

Only after Slice 38's contract and tests are accepted should Slice 39 reconnect the selected verified adapter to the existing scheduler-backed chat Tool loop. Slice 39 must reuse the existing request-owned catalogue, trusted dispatch, authorization, durable events, approval pause/resume, and bounded continuation. It must not reimplement those layers or introduce a Qwen-only path.


### Dormant legacy helper retirement — 2026-12-16

The user ran a repository-wide `rg` search excluding the helper file itself. The only matches were historical documentation references in this Slice 38 record and the main P6 design document; there were no source or test consumers. Accordingly, `vramd/inference/tool_protocols.py` was deleted. The live llama.cpp path continues to use the verified, model-family-independent adapter contract. This cleanup does not claim real-model acceptance, which remains outstanding.
