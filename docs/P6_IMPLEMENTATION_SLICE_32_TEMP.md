# betterVRAMd P6 Implementation Slice 32: Chat-Turn Tool Catalog Delivery

**Status:** Planned  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** Slice 31 Trusted Model Tool Catalog

## Goal

Connect the trusted per-chat model Tool catalog to the scheduler-backed chat inference path, so eligible models receive only the Tools available to that conversation. Preserve the exact catalog snapshot alongside the inference request so later orchestration can resolve returned function names safely.

## Scope

1. Build the catalog from the authoritative installed-plugin discovery service and effective availability service for the conversation being submitted.
2. Attach catalog definitions to the trusted scheduler request; never accept Tool definitions or action identity mappings from the HTTP client.
3. Preserve the catalog's private name-to-action mapping in application-owned request context for the full lifetime of the queued request, including queue delay, cancellation, failure, and retry handling.
4. Ensure retries rebuild or deliberately restore a valid catalog snapshot for the retrying chat, rather than reusing mappings across conversations or installations.
5. Keep non-chat completion, demo inference, and requests without a trusted conversation context free of Tools.
6. Preserve structured `InferenceResult.tool_calls` through the scheduler/API completion boundary without treating them as executable instructions.
7. Add focused tests for chat scoping, global/chat availability changes, queue snapshot ownership, retry isolation, non-chat exclusion, and structured result preservation.

## Security constraints

- The HTTP request cannot supply Tool definitions, model-facing function names, or plugin/component/action identities.
- Catalog construction uses the trusted installed registry and current conversation availability.
- Each queued request owns the exact catalog snapshot it was admitted with; mappings cannot be looked up from a different request or conversation.
- Model-returned calls remain untrusted data. This slice does not invoke them.
- Slice 33 must resolve calls against the request-owned catalog and route execution through `BetterVRAMdAPI.invoke_plugin_action`, which rechecks availability, authorization, and event recording.

## Explicit non-goals

- No model/tool multi-turn execution loop.
- No plugin action execution or approval continuation.
- No public dispatch endpoint.
- No approval/activity WebUI.
- No agent-scoped Tool catalogs.

## Focused validation

To be finalized after implementation. Keep validation limited to the new chat catalog delivery tests and directly affected API/scheduler tests.

## Exit criteria

A scheduler-backed chat request receives only the trusted definitions available to its conversation, and its exact private catalog snapshot remains bound to that request through completion. Structured model calls can be inspected by trusted orchestration but are not executed.
