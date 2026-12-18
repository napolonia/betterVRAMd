# betterVRAMd P6 Implementation Slice 39: Connect Verified Model Tool Calls to the Application Toolbox Loop

**Status:** Closed; application orchestration user-validated (2026-12-16)  
**Branch:** `vmm-sleep-wake`  
**Predecessors:** Slices 30–37 and Slice 38's user-validated inference Tool-protocol contract  
**Design reference:** `docs/P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`, especially “Shared application-owned execution flow”, “Testing boundaries and acceptance layers”, “Model/Tool integration and residency acceptance tests”, and “Cross-layer Tool integration design”.

## Goal

Reconnect structured Tool calls returned by the verified inference adapter to the existing scheduler-backed, application-owned chat Tool loop. Prove the complete model-call → trusted Tool execution → correlated result → follow-up model response sequence using a deterministic fake model and the existing mock Tools.

This slice is about application orchestration integration, not the Toolbox visual implementation and not proving that a particular real model emits the protocol correctly. The deterministic mock model must emit structured calls through the same common inference result contract used by real adapters. Do not simulate calls by parsing assistant prose, fenced JSON, or arbitrary JSON-looking text.

## Non-negotiable boundaries

- Preserve the model-family-independent adapter contract from Slice 38. Do not add a Qwen-only path or infer compatibility from model names.
- The inference adapter translates protocol data only. It does not resolve plugin identities, authorize, approve, execute, persist events, or own conversation state.
- The application remains the sole owner of the request-scoped Tool catalogue, opaque function-name mapping, availability/readiness checks, authorization, approval, durable events, dispatch, continuation state, bounds, and cancellation.
- Resolve every returned function name only against the exact request-owned catalogue snapshot that was supplied for that inference request. Never accept plugin/component/action identity from model output or client input.
- Reuse the existing trusted invocation, approval resolution, durable event, scheduler, and continuation implementations. Fix demonstrated integration defects; do not reimplement those layers.
- Keep the existing bounded loop and all argument/result/round/call limits. Validate the complete call batch before dispatch according to existing semantics.
- Lightweight/non-VRAM Tools execute while the model remains awake. Only an explicitly declared and validated VRAM/resource requirement may trigger application-managed Sleep → execute/release → Wake coordination. Plugins never control model residency directly.
- New and existing chats use the same live eligibility/catalogue path. A newly installed or newly globally enabled Tool must become selectable in an already-open chat; per-chat activation remains explicit.
- The mock-test UI/routes remain isolated from the main Toolbox and chat surfaces. Mock tests must traverse the real authorization and sandbox/runtime path.

## Scope

### 1. Connect the verified inference result to scheduler-backed orchestration

- Trace the current scheduler-backed chat streaming path and Slice 38's selected adapter output.
- Ensure structured Tool calls reach the existing orchestration loop without lossy conversion or accidental treatment as ordinary assistant text.
- Preserve the original assistant Tool-call message and correlated Tool-result messages on every follow-up request through the selected adapter.
- Keep ordinary no-Tool chat unchanged and avoid unnecessary capability discovery when no Tools are selected.
- Ensure streaming and non-streaming completion paths expose equivalent structured call semantics where both are supported.

### 2. Deterministic fake model and mock Tool integration

- Use a deterministic fake inference backend/model that receives the request and its available Tool definitions and emits structured calls using the common inference contract. It must not depend on downloaded model weights or a live llama.cpp worker.
- Use the existing mock Echo Tool and controlled-failure mock action, or add the smallest missing mock fixture if the current fixture cannot express a required case.
- The mock model must be able to return a Tool call, receive the correlated Tool result on the follow-up request, and then return a deterministic final answer.
- Exercise the real request-owned catalogue, trusted dispatcher, authorization, approval, event persistence, runtime/sandbox path, and continuation. Do not create a mock-only bypass.
- Keep direct mock Tool tests distinct from fake-model-plus-mock-Tool orchestration tests.

### 3. Failure, approval, and lifecycle integration

Cover at least:
- successful single Tool call and final model answer;
- multiple calls and multiple bounded rounds, preserving order and call/result correlation;
- controlled Tool failure returned safely to the model, followed by a final answer;
- approval-required action pauses without executing, then Allow once/Remember resumes the exact pending action and same turn;
- Deny cancels the pending action and never resumes execution;
- malformed, duplicate, unknown, unsolicited, or foreign-catalogue calls fail closed before side effects;
- unavailable/disabled Tool or missing dependency is rejected by the current availability gate;
- disconnect/cancellation, request expiry, continuation replay, and round/call/payload limits;
- durable event states and restart behavior remain truthful, with no automatic re-execution;
- ordinary prose, fenced JSON, and arbitrary JSON-looking content never become executable calls.

### 4. Residency/resource behavior

- Verify the mock Echo Tool executes while the model remains awake and causes no Sleep/Wake operation.
- Verify a resource-requiring mock action, if supported by the existing resource contract, follows application-managed Sleep → execute/release → Wake before model continuation.
- Verify resource-acquisition failure prevents Tool execution and leaves model residency safe.
- Verify Tool failure, cancellation, and shutdown release acquired resources and do not leave stale residency state.
- Do not expand this slice into a redesign of model management or resource policy.

## Explicit non-goals

- Do not implement or redesign the Toolbox Manage, Settings, or Mock-test visual pages in this slice.
- Do not change the agreed Toolbox information architecture or chat Tools/Configure interaction rules.
- Do not implement CLI integration in this slice.
- Do not add a second client-specific Tool loop or client-side model-output parser.
- Do not make real-model/backend acceptance a prerequisite for deterministic application-orchestration tests. Slice 38's real-model/backend acceptance remains a separately tracked compatibility task.
- Do not broaden model-family support claims based only on fake-model fixtures.
- Do not alter plugin package formats, sandbox policy, approval scope, durable event schema, or adapter protocol semantics unless a concrete defect blocks this integration.

## Required tests

1. Fake model receives only the definitions from the current request-owned catalogue.
2. Structured calls resolve only against that exact catalogue snapshot; stale, foreign, unknown, or client-injected identities are rejected.
3. Full fake-model → mock Echo → correlated Tool result → fake-model follow-up → final answer succeeds.
4. Controlled mock Tool failure is safely returned to the fake model and the turn completes without leaking unsafe runtime details.
5. Multiple calls/rounds preserve call IDs, ordering, results, and bounded continuation semantics.
6. Approval pauses before execution; Allow once/Remember resumes the exact event and turn; Deny never executes or resumes.
7. Malformed, duplicate, unsolicited, oversized, and non-structured text payloads fail closed.
8. Availability, dependency readiness, authorization, and approval are rechecked through existing trusted paths.
9. Cancellation, disconnect, expiry, replay, restart, and limits leave durable events and runtime state correct.
10. Non-VRAM mock Tool execution does not Sleep/Wake the model; resource-requiring mock behavior uses the existing application-owned coordinator if present.
11. Ordinary no-Tool chat remains unchanged.
12. The WebUI-facing chat request path and any existing client transport consume the same server-owned orchestration contract; no CLI work is included.
13. Existing focused tests for the affected scheduler, chat Tool loop, dispatch, approval, event, adapter, and llama.cpp paths remain green.

## Exit criteria

- The verified Slice 38 structured inference result is connected to the existing scheduler-backed application Tool loop.
- The full deterministic fake-model + mock-Tool round trip is covered and passes.
- Approval, durable event, authorization, availability, cancellation, bounds, and continuation behavior reuse existing trusted implementations and are regression-tested.
- Lightweight Tool execution preserves model residency; resource coordination remains application-owned.
- Ordinary no-Tool chat behavior remains unchanged.
- Test results distinguish application orchestration from real inference adapter compatibility.
- The implementation record documents any remaining real-model/backend acceptance gap without treating it as proof of failure or universal support.

## Handoff after Slice 39: Toolbox WebUI design and implementation

**The next implementation milestone after Slice 39 is the Toolbox WebUI, before any CLI integration.** The architecture and interaction baseline is already agreed in the main P6 design document; this is not a request to reopen those decisions.

The next slice should turn that agreed baseline into a detailed visual/interaction specification and then implement it:

1. Rename the existing Tools/Plugins navigation entry to **Toolbox**.
2. Implement the three isolated Toolbox subpages:
   - **Manage:** package install/inspect/uninstall; installed plugin and component inventory; enablement, dependency, initialization, runtime, readiness and failure states; configuration entry points.
   - **Settings:** global Toolbox settings and global Tool defaults/configuration, with global availability kept distinct from per-chat activation.
   - **Mock-test:** isolated mock model/Tool test surface that exercises the real trusted authorization and sandbox/runtime path and can later be removed without disturbing Manage, Settings, or chat.
3. Implement the chat **Tools** selector and **Configure** panel. Both new and existing chats must see the current eligible Tool catalogue; users explicitly tick Tools per chat; chat overrides remain separate from global settings.
4. Render durable Tool activity and approval prompts in conversations, including multiple calls/rounds, collapsed raw arguments/results, Allow once, scoped Always allow, Deny, progress/status, errors, cancellation, Force Quit, and interrupted states where supported.
5. Implement the agreed startup preflight/initialization/readiness reporting and component-level failure isolation in the UI. Do not conflate installed, globally enabled, initialized, process-running, dependency-ready, and chat-eligible states.
6. Preserve the agreed popover focus/dismissal behavior and `--debug` diagnostic boundary.
7. Validate the complete Toolbox workflow through the WebUI, including new and existing chats, install/availability changes, mock tests, approvals, failures, and durable activity.

Pixel-level layouts and detailed visual states are explicitly open in the main design document. Resolve those as part of the next WebUI slice, without changing the agreed information architecture or interaction rules.

**CLI is deliberately deferred until after the Toolbox WebUI is implemented and validated.** Only then should a later slice connect CLI to the same already-validated application-owned orchestration path, with its own terminal interaction/approval decisions. Real-model/backend acceptance for each supported inference adapter remains a separate compatibility acceptance task and must not be confused with the fake-model orchestration or WebUI validation gates.

## Implementation record

### 2026-12-16: Retry compatibility regression found by focused validation

- User validation of the current Slice 39 test batch reported 96 passed and one failure: a legacy `SimpleNamespace` retry fixture did not define the newer optional `structured_messages` attribute.
- Fixed `VRAMdManager.retry_request` to treat `structured_messages` as optional via `getattr`, retaining the existing fallback to legacy `messages`. This is a compatibility correction, not a change to Tool snapshot replacement semantics.
- **Validation status:** fix committed; targeted rerun pending.

### 2026-12-16: Repair the live scheduler-to-backend Tool-definition handoff

- Source audit found a concrete blocker in `VRAMdManager.execute_next`: the scheduler persisted validated `request.tools`, but the manager explicitly omitted them from backend `generate_messages` options. This meant a real scheduled chat could never deliver the application-owned Tool definitions to the Slice 38 adapter.
- Fixed the manager to pass a detached copy of the scheduler-owned Tool snapshot to `generate_messages` when the request contains Tools. Backend protocol capability remains authoritative: llama.cpp performs its verified template/protocol gate, while the base backend rejects structured Tool calls when unsupported. No model-family-specific routing was added.
- Added manager regressions proving Tool definitions reach the chat backend unchanged, backend mutation cannot alter the scheduler-owned request snapshot, and ordinary no-Tool chat receives no additional `tools` option.
- **Validation status:** code and tests committed; user-run validation pending.

### 2026-12-16: First fake-model + real mock-runtime integration fixture

- Added `tests/test_plugin_chat_tool_loop_integration.py`.
- The deterministic fake model submits structured `InferenceResult.tool_calls` through the API's queued-stream submission boundary, then inspects the assistant Tool-call and correlated Tool-result messages on follow-up and returns a deterministic final answer. It does not parse assistant text or JSON-looking prose.
- The test builds the request-owned model Tool catalogue from the test-only `mock-test-tool` package fixture in `tests/fixtures/mock_test_tool` and exercises the existing `_run_queued_stream`, `_run_chat_tool_loop`, `dispatch_model_tool_calls`, `invoke_plugin_action`, durable conversation Tool-event recording, availability service, action authorization, and real `PluginRuntimeService` sandbox/JSON-RPC host.
- Parameterized scenarios cover the mock Echo success path and controlled-failure path. The fixture establishes a remembered approval scoped to the test conversation so these scenarios can focus on execution/result round trips. A separate integration scenario exercises approval pause, Allow once, execution of the exact pending event, single-use continuation claim, correlated Tool-result follow-up, and final turn completion.
- The test is Linux-only and skips when the real sandbox prerequisites are unavailable. The fake manager simulates deterministic inference at the manager submission boundary; this is application-orchestration coverage, not a test of the actual scheduler worker or a real model/backend protocol.
- **Validation status:** implementation committed; user-run test result pending.

**Slice 39 closeout (2026-12-16):** the user validated the final integration file at **7 passed in 20.39s**, and the manager/delivery regression tests at **10 passed**. The final integration coverage includes success, controlled failure, approval resume, denial, single-use continuation replay rejection, ordinary no-Tool behavior, same-round multi-call execution, and separate multi-round execution. The remaining VRAM/resource-coordinator gap is explicitly outside the validated non-VRAM scope and remains a prerequisite before supporting VRAM-requiring Tools.


### 2026-12-16: Manager handoff regression confirmed; approval denial coverage added

- User reran `tests/test_plugin_chat_tool_delivery.py` and `tests/test_manager_parallel_inference.py`: **10 passed**. This confirms the retry compatibility fix and scheduler-to-backend Tool-definition handoff regressions.
- Added a real mock-runtime integration scenario for denying a pending chat Tool approval. It asserts the durable event becomes cancelled with `user_denied`, the pending continuation binding is discarded, no follow-up inference is submitted, and a second attempt to allow the same event is rejected.
- **Validation status:** the 10 manager/delivery tests are user-confirmed green. The new denial integration scenario and the broader fake-model/mock-runtime integration file still require user execution.


### 2026-12-16: Fake-model + real mock-runtime integration validated

- User ran `tests/test_plugin_chat_tool_loop_integration.py`: **4 passed**. This validates Echo success, controlled failure, approval pause/resume of the same turn, and denial/cancellation through the actual mock plugin runtime and durable event path.
- Added a single-use continuation replay assertion to the approval-resume scenario. After the opaque handle is successfully claimed, a second claim must raise `ChatContinuationError`; durable completion of the Tool event does not make the continuation replayable.
- **Validation pending:** rerun the integration test after this additional assertion. The preceding 4-pass result applies to the prior test revision.


### 2026-12-16: Single-use continuation replay check validated

- User reran `tests/test_plugin_chat_tool_loop_integration.py` after the replay assertion was added: **4 passed**.
- The approval-resume integration now confirms the continuation handle can be claimed once and a second claim raises `ChatContinuationError`, while the underlying Tool event remains durably completed.
- **Validation status:** the current integration test revision is user-confirmed green.


### 2026-12-16: Ordinary no-Tool integration regression added

- Extended the deterministic fake manager to return an ordinary final answer when the request contains no Tool definitions.
- Added an integrated no-selected-Tools scenario through `_run_queued_stream` and `_run_chat_tool_loop`. It asserts one model request, no Tool rounds/events, no Tool definitions, no Sleep/Wake, and no mock runtime invocation.
- **Validation pending:** user should run the focused integration file; this test has not yet been executed.


### 2026-12-16: Corrected no-Tool integration expectation

- User ran the expanded integration file: **4 passed, 1 failed**. The only failure was the new test expecting `_run_chat_tool_loop` to return status `completed` for a response with no Tool calls.
- Source inspection confirms the loop intentionally initializes `loop_status` to `None` and only assigns a status when Tool orchestration actually occurs. Ordinary completion remains owned by the normal chat response path.
- Corrected the test to assert `status is None`; no production behavior was changed.
- **Validation pending:** rerun the integration file after commit `6a29a0a`.

- User reran `tests/test_plugin_chat_tool_loop_integration.py` after the expectation correction: **5 passed**. The ordinary no-Tool integration path is now user-validated; it confirms no Tool rounds/events/definitions and no Sleep/Wake.


### 2026-12-16: Multi-call real mock-runtime integration added

- Extended the deterministic fake model to emit a two-call structured batch: Echo followed by the controlled-failure action.
- Added an integration test that executes both through the real request-owned catalogue, authorization, dispatcher, mock runtime and durable event path, then checks assistant call order, per-call Tool-result correlation, result order/status, durable event order/status, and no Sleep/Wake.
- Existing focused unit coverage already verifies multi-round request/catalog refresh, duplicate/unknown-name batch rejection, and the bounded four-round/call/result limits. This new scenario specifically closes the real-runtime multi-call batch gap.
- **Validation pending:** user should run the integration file; the new batch scenario has not yet been executed.

- User reran `tests/test_plugin_chat_tool_loop_integration.py` after adding the multi-call batch scenario: **6 passed**. The real mock-runtime batch now confirms ordered Echo/failure execution, exact call/result correlation, durable event order/status, and no Sleep/Wake.


### 2026-12-16: Multi-call integration validated and remaining-boundary audit

- User reran `tests/test_plugin_chat_tool_loop_integration.py` after adding the multi-call batch scenario: **6 passed**. The real mock-runtime batch confirms ordered Echo/failure execution, exact call/result correlation, durable event order/status, and no Sleep/Wake.
- Audited the existing focused tests before adding further cases. Existing coverage includes: exact request-owned catalogue resolution and fail-closed unknown/foreign names; complete-batch rejection for duplicate/unknown calls; availability and dependency readiness; authorization and approval expiry/revocation; continuation single-use, expiry, scope isolation and concurrent claims; durable Tool-event restart recovery without re-execution; disconnect/cancellation and bounded Tool rounds/results.
- Resource-residency audit: the main design describes an application-owned VRAM/resource request and acquisition/release contract, but the current plugin manifest/invocation path and chat orchestration do not expose such a contract or coordinator. The non-VRAM path is validated to leave model residency unchanged. Do not fabricate a VRAM Tool test or allow plugins to call model Sleep/Wake directly. Track implementation of the validated application-owned resource contract as a remaining prerequisite before claiming the VRAM-requiring Tool residency acceptance tests complete.
- **Remaining Slice 39 work:** complete the integration-boundary audit for multi-round continuation and malformed/foreign request snapshots where existing unit tests do not fully prove the live boundary; inspect cancellation/restart behavior in the assembled path; then record a precise closeout and hand off to Toolbox WebUI. Resource coordinator implementation may need to be scoped as a separate prerequisite if it cannot be added without expanding this slice.


### 2026-12-16: Multi-round mock-runtime integration added

- Added a deterministic two-round scenario through the real mock runtime: Echo executes in the first round, its correlated result is returned to the fake model, the fake model requests the controlled-failure action in a fresh round, and the final correlated failure result is returned for the final answer.
- The test checks both assistant Tool-call turns, both Tool-result correlations, three model submissions, durable event order/status, and unchanged residency for non-VRAM Tools.
- Existing unit coverage already verifies fresh request IDs/catalogues and the four-round cap; this integration test extends that behavior through actual runtime dispatch and durable events.
- **Validation pending:** user should rerun the integration file after this addition.


### 2026-12-16: Multi-round fixture control-flow correction

- User ran the expanded integration file: **6 passed, 1 failed**. The new multi-round scenario exposed a fixture-only UnboundLocalError: after constructing the second-round structured Tool-call result, the fake manager fell through and attempted to construct a final text result using an unset local variable.
- Corrected the fake manager so the second-round Tool-call response and the final text response are mutually exclusive branches. No production code or orchestration behavior changed.
- **Validation pending:** rerun the integration file after commit `6c4559d`.


### 2026-12-16: Multi-round fixture history assertion correction

- User reran the integration file after the first fixture fix: **6 passed, 1 failed**. The multi-round fake manager compared every Tool-result message in the accumulated conversation history against only the latest assistant Tool-call turn. That assumption is valid for one round but invalid once prior turns are retained.
- Updated the fake manager to flatten all assistant Tool-call turns in conversation order and compare them with all Tool-result messages in conversation order. This preserves strict call/result correlation across rounds and batches. Production code unchanged.
- **Validation pending:** rerun the integration file after commit `ecf231a`.


### 2026-12-16: Multi-round final-response fixture correction

- User reran the integration file after the history-correlation correction: **6 passed, 1 failed**. The multi-round fake manager correctly retained prior Tool calls/results in history, but its final-response branch treated the two accumulated outcomes as a same-round batch. The production loop correctly supplied the full history; the fake-model expectation was wrong.
- Updated the fake manager so the multi-round scenario emits its second structured call after round one, then bases its final text answer on the latest round's outcome. The separate same-round batch scenario retains its batch summary behavior. Production code unchanged.
- **Validation pending:** rerun the integration file after commit `6cf4116`.


### 2026-12-16: User validation of multi-round mock-runtime integration

- User reran `tests/test_plugin_chat_tool_loop_integration.py` after commit `6cf4116`: **7 passed in 20.39s**.
- This validates the assembled fake-model application Tool loop across separate rounds: first-round Echo execution, second-round controlled failure, retained/correlated ordered history, fresh dispatch requests, durable event ordering, and the final response. This remains deterministic fake-model + actual mock plugin runtime coverage, not real-model/backend compatibility evidence.

## Slice 39 closeout and handoff (2026-12-16)

### User-validated result

- `tests/test_plugin_chat_tool_loop_integration.py`: **7 passed in 20.39s**, user-reported after commit `6cf4116`.
- `tests/test_plugin_chat_tool_delivery.py` and `tests/test_manager_parallel_inference.py`: **10 passed**, user-reported earlier in this slice.
- Integrated coverage uses deterministic structured fake-model outputs and the test-only `mock-test-tool` fixture under `tests/fixtures/mock_test_tool` through the actual Linux Bubblewrap sandbox, JSON-RPC runtime host, request-owned catalogue, trusted dispatcher, authorization/approval, durable Tool events, and continuation path. It covers Echo success, controlled failure, approval Allow once/resume, Deny, single-use continuation replay rejection, ordinary no-Tool chat, same-round multi-call execution, and separate multi-round execution.
- Non-VRAM Tool paths leave model residency unchanged and do not call Sleep/Wake.

### Boundary audit

The remaining focused test suites already cover important adversarial and recovery boundaries, so Slice 39 did not duplicate them:

- `tests/test_plugin_model_tool_dispatch.py`: exact request-owned name resolution, whole-batch rejection for unknown names and duplicate call IDs, approval stopping later calls, and missing request snapshot fail-closed behavior.
- `tests/test_plugin_model_tool_catalog.py`: opaque names, exact bindings, invalid/duplicate manifest entries, unavailable tools, and definition limits.
- `tests/test_plugin_chat_tool_loop.py`: fresh request IDs/catalogues per round, bounded four-round execution, oversized results, failed outcomes, approval pause, and disconnect preventing follow-up submission.
- `tests/test_plugin_chat_continuations.py`: single-use, scope isolation, expiry, concurrency, capacity/size bounds, event binding, no re-execution on claim, and resumed-loop budgets/history.
- `tests/test_conversation_tool_events.py`: durable lifecycle, terminal replay rejection, failure/cancellation, restart recovery marking pending/running events interrupted, payload bounds, identity/transition validation, and cleanup.
- `tests/test_plugin_action_authorization.py`: exact action/scope approvals, remembered approval isolation, revocation, availability-before-approval, expiry, and fail-closed permission validation.

### Explicit limitation

The design's application-owned VRAM/resource acquisition and release contract is **not implemented** in the current plugin invocation/chat orchestration path. Slice 39 validates that non-VRAM Tools do not disturb model residency; it does not claim support for VRAM-intensive Tools. Plugins must not call model Sleep/Wake directly. A validated application-owned resource coordinator remains a prerequisite before any VRAM-requiring Tool can be supported safely.

### Handoff

Slice 39's fake-model application orchestration and real mock-runtime acceptance objective is complete. Next: define and implement the Toolbox WebUI interaction layer (Manage, Settings, Mock-test), chat Tools selection/configuration for both new and existing chats, and durable activity/approval UX. Keep CLI integration deferred until the Toolbox WebUI workflow is implemented and user-validated. Real-model/backend acceptance remains a separate compatibility task; this slice's deterministic fake-model tests do not establish it.