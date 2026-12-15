# betterVRAMd P6 Implementation Slice 25: Plugin Action Invocation Contract

**Status:** Implementation complete; focused user validation passed  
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

The implementation now uses the following Slice 25 contract decisions:

1. **Invocation identity:** application calls identify `plugin_id`, `component_id`, and `action_id`. The plugin receives a stable action identifier and a JSON object of arguments; it does not choose its own permission boundary.
2. **Manifest argument schema:** optional `input_schema` on each action, using the existing JSON Schema Draft 2020-12 validator and its local-reference-only, size, and depth restrictions. Omission normalizes to an object schema with no properties and `additionalProperties: false`, preserving existing manifest v1 packages while allowing them no arguments.
3. **Protocol method:** the host sends only the fixed JSON-RPC method `tools/call`, with `componentId`, `actionId`, and `arguments`. No caller-supplied method is accepted.
4. **Result envelope:** plugin returns exactly one of `{ "ok": true, "result": <JSON value> }` or `{ "ok": false, "error": { "code": <stable identifier>, "message": <text> } }`. Application returns success payloads unchanged; plugin-declared error messages are replaced with a fixed safe message while preserving the code.
5. **Failure result:** plugin-declared action failure is the `ok: false` envelope. Transport/protocol failure, timeout, process exit, and invalid plugin output are application errors with stable codes. Raw tracebacks and plugin error text are not returned.
6. **Bounds:** arguments are limited to 256 KiB; results to 1 MiB; JSON nesting to 32 levels; default timeout is 30 seconds with a hard maximum of 120 seconds. These are stricter than the transport's 8 MiB framing ceiling.
7. **Concurrency:** calls are serialized by the host and by the existing RPC connection's one-outstanding-request lock. The runtime service lock also serializes invocation against lifecycle and package mutation.
8. **Cancellation:** no in-band cancellation is introduced. On timeout, the connection is discarded by stopping/escalating the plugin process, preventing a late response from being mistaken for a later request.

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

## Implementation progress

- [x] Reuse the existing Draft 2020-12 validator for optional action input schemas.
- [x] Normalize omitted schemas to a no-arguments object schema without changing manifest version 1.
- [x] Preserve the authoritative installed manifest in the Linux launch context.
- [x] Add fixed `tools/call` dispatch to the process host.
- [x] Add runtime-service manifest resolution, argument validation, bounds, and safe result/error handling.
- [x] Serialize invocation against runtime lifecycle operations.
- [x] Discard the process connection after invocation timeout; no retry or automatic restart.
- [x] User-run focused tests passed: **98 passed in 0.94s**.

Focused command:

```bash
.venv/bin/python -m pytest \\
  tests/test_plugin_manifest.py \\
  tests/test_plugin_host.py \\
  tests/test_plugin_runtime_service.py -q
```

Also run syntax compilation for the changed runtime modules:

```bash
.venv/bin/python -m compileall -q \\
  vramd/plugins/validation.py \\
  vramd/plugins/linux_sandbox_launcher.py \\
  vramd/plugins/host.py \\
  vramd/plugins/runtime_service.py
```
- [x] Reconcile the completed slice into `docs/P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`.

## Focused validation plan

- [x] Manifest action schema validation and v1 compatibility tests.
- [x] Action argument validation rejects out-of-schema and non-JSON inputs.
- [x] Host dispatch uses only the fixed `tools/call` protocol method.
- [x] Calls are serialized by the host and the existing one-request RPC connection; timeout cleanup is tested.
- [x] Unknown component/action IDs are rejected before process dispatch; plugin IDs are validated before lookup.
- [x] Invalid, oversized, malformed, and non-JSON plugin results are rejected.
- [x] Process exit during invocation is surfaced as failure and does not trigger restart.
- [x] Runtime remains disabled by default; invocation accepts no command, executable, path, environment, or sandbox policy from the caller.
- [x] User-run focused tests pass: **98 passed in 0.94s**. The requested focused test command completed without failures.

## Exit criteria

Slice 25 is complete. User-run focused validation on 2026-12-15: `.venv/bin/python -m pytest tests/test_plugin_manifest.py tests/test_plugin_host.py tests/test_plugin_runtime_service.py -q` completed with **98 passed in 0.94s**. A trusted application caller can invoke a declared action on an already-running plugin through a fixed, validated, bounded protocol and receive a validated success/failure result. Chat/model integration, approvals, and UI remain separate work.
