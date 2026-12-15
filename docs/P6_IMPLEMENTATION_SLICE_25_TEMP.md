# betterVRAMd P6 Implementation Slice 25: Plugin Action Invocation Contract

**Status:** Planning baseline created after Slice 24 reconciliation  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** Slice 24 application plugin runtime integration

## Goal

Add the first controlled path for invoking a declared plugin Tool action through an already-running, application-supervised plugin process.

Slice 24 can start, initialize, inspect, and stop plugin processes. It does not yet expose an application-owned action invocation API. Slice 25 closes that gap without connecting the model or chat UI to plugin execution yet.

## Starting point

- Plugin manifests already declare Tool components and named actions, including each action's permission declarations.
- The process protocol is JSON-RPC 2.0 over bounded newline-delimited stdio.
- `PluginProcessHost` negotiates protocol version 1 and owns process lifecycle, but has no public action-call method.
- The application runtime service owns one process host per plugin and resolves the authoritative installed manifest.
- Runtime execution remains disabled by default and has no unsandboxed fallback.
- Integration configuration already uses Draft 2020-12 JSON Schema validation; reuse should be evaluated rather than introducing a second schema implementation.

## Scope

1. Define the plugin action invocation request/response contract and its relationship to the existing JSON-RPC transport.
2. Extend manifest action declarations with a bounded input-argument schema, if the existing manifest versioning and compatibility rules permit it.
3. Validate action arguments in the application before sending them to a plugin. Plugin-provided schemas are data, not executable code.
4. Resolve plugin, Tool component, and action identifiers only from the current authoritative installed manifest.
5. Add a host/service invocation method that can call only a declared action on an already-running plugin.
6. Validate and bound plugin results and errors before returning them to the application.
7. Define per-call timeout, maximum input/output sizes, and behavior when a plugin exits or the request times out.
8. Add focused tests for valid calls, unknown IDs, invalid arguments, malformed responses, oversized payloads, timeout, and process exit during a call.

## Explicit non-goals

- No model-driven or chat-driven invocation.
- No chat Tool availability or activation UI.
- No user approval prompts or remembered approvals.
- No MCP adapter or external Integration connection lifecycle.
- No Windows process sandbox implementation.
- No automatic plugin restart or retry after failure.
- No arbitrary command, method, or JSON-RPC method supplied by API callers.
- No weakening of the Slice 23/24 sandbox or lifecycle boundaries.

## Contract decisions to settle before implementation

These are proposed defaults for Slice 25, not yet approved design decisions:

1. **Invocation identity:** application calls identify `plugin_id`, `component_id`, and `action_id`. The plugin receives a stable action identifier and a JSON object of arguments; it does not choose its own permission boundary.
2. **Manifest argument schema:** each action declares an `input_schema` using JSON Schema Draft 2020-12. The schema is bounded in size/depth and validated when the manifest is parsed. If omitted for compatibility, arguments default to an empty object only when the action explicitly declares no inputs; otherwise require an explicit schema.
3. **Protocol method:** use one fixed JSON-RPC method (proposed: `tools/call`) with params containing the component ID, action ID, and validated arguments. Do not expose arbitrary plugin RPC methods through the application API.
4. **Success result:** plugin returns a JSON object with a bounded structured content/result payload. The exact envelope should be agreed before code is written.
5. **Failure result:** distinguish a valid plugin-declared action failure from transport/protocol failure, timeout, process exit, and invalid plugin output. Do not return raw tracebacks or credential material to the model/UI.
6. **Bounds:** enforce a maximum argument size and result size independently of the transport's existing 8 MiB framing ceiling. Choose concrete limits and a default action timeout before implementation.
7. **Concurrency:** start with serialized action calls per plugin process unless the process protocol explicitly negotiates safe concurrent requests. Do not infer concurrency safety from JSON-RPC request IDs alone.
8. **Cancellation:** cancellation and Force Quit are deferred to a separate operation-lifecycle slice unless the current host/connection architecture supports a safe, bounded cancellation mechanism without compromising framing.

## Security and lifecycle invariants

- The application, not the plugin, chooses which action is callable.
- Only a registered, currently installed plugin and a declared Tool/action pair may be invoked.
- A plugin must already be running; invocation never implicitly starts or restarts it.
- Arguments are validated against the installed manifest immediately before dispatch.
- The application never accepts a caller-supplied JSON-RPC method, command, executable, path, environment, or sandbox policy.
- Request and response framing remains bounded; malformed, duplicate-key, non-finite, oversized, or invalid UTF-8 JSON is rejected by the existing RPC layer.
- Timeouts and process exits must not leave the host believing an invocation succeeded.
- Plugin errors and output are treated as untrusted data and are not allowed to leak secrets or internal filesystem paths.
- The existing process sandbox remains the independent resource/access boundary; action permissions are not a substitute for sandbox policy.

## Implementation sequence

1. Inspect current manifest versioning, schema validator availability, RPC connection concurrency behavior, and runtime service/API ownership.
2. Confirm the contract decisions above against the P6 design before changing manifest compatibility.
3. Implement bounded action input-schema validation and manifest normalization.
4. Add a fixed action-call method to the process host/connection with timeout and serialized dispatch.
5. Add runtime-service resolution and invocation, deriving all metadata from the authoritative manifest.
6. Add focused tests at manifest, RPC/host, and service layers.
7. Record the exact user-run validation results and reconcile the completed slice into `docs/P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`.

## Focused validation plan

Expected commands will be finalized once implementation files are selected. Keep validation focused; do not rerun the entire repository suite without a reason.

- [ ] Manifest action schema validation and compatibility tests.
- [ ] Action argument validation rejects malformed and out-of-schema inputs.
- [ ] Host dispatch accepts only the fixed action-call protocol method.
- [ ] Per-plugin call serialization and timeout behavior are covered.
- [ ] Unknown plugin/component/action IDs are rejected before process dispatch.
- [ ] Invalid, oversized, or malformed plugin results are rejected.
- [ ] Process exit during invocation is surfaced safely and does not trigger restart.
- [ ] Runtime remains disabled by default; no caller-controlled execution inputs are introduced.
- [ ] User-run focused tests pass.

## Exit criteria

Slice 25 is complete when a trusted application caller can invoke a declared action on an already-running plugin through a fixed, validated, bounded protocol, and the application receives a validated success/failure result. Chat/model integration, approvals, and UI remain separate work.
