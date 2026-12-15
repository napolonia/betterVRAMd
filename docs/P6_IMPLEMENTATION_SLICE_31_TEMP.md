# betterVRAMd P6 Implementation Slice 31: Trusted Model Tool Catalog

**Status:** Planned  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** Slice 30 Structured Model Tool-Call Transport

## Goal

Create a trusted, per-chat snapshot of model-facing Tool definitions from currently installed plugin manifests and effective chat availability. Each model-facing function name maps through an application-owned, ephemeral binding to exactly one installed plugin/component/action identity.

## Scope

1. Discover only registered installations whose manifests validate and whose discovery status is `installed`.
2. Include only Tool components that pass the existing global/chat availability and dependency-readiness gate for the target conversation.
3. Build one OpenAI-compatible function definition per declared action, using its validated manifest description and `input_schema`.
4. Generate opaque per-snapshot function names and retain a private mapping to exact `(plugin_id, component_id, action_id)` identities.
5. Reject unknown model-returned function names; never parse model names as plugin, component, or action identifiers.
6. Bound the catalog to the scheduler's 128-definition limit and preserve deterministic manifest/action ordering.
7. Add focused tests for installed/broken discovery entries, disabled/unavailable Tools, opaque identity mapping, schema preservation, unknown names, and catalog limits.

## Security constraints

- The installed registry and validated manifest are the sole source of Tool identity, descriptions, and schemas.
- Client request data and model output cannot add, replace, or expand catalog entries.
- The model-facing name is a temporary lookup key only. It grants no authority.
- Availability is checked while building the snapshot and must still be rechecked by `invoke_plugin_action` immediately before dispatch.
- Action argument validation, approval, runtime readiness, event recording, and execution remain in the existing trusted invocation path.
- The catalog is rebuilt for each chat inference turn; no persistent or cross-chat name mapping is introduced.

## Explicit non-goals

- No chat API request wiring or client-supplied Tool definitions.
- No execution of returned model Tool calls or multi-turn agent loop.
- No approval UI or continuation UX.
- No plugin autostart or runtime lifecycle changes.
- No WebUI activity rendering.

## Focused validation

```bash
.venv/bin/python -m pytest tests/test_plugin_model_tool_catalog.py -q
.venv/bin/python -m compileall -q vramd/plugins/model_tool_catalog.py
```

## Exit criteria

Trusted code can build a bounded model-facing Tool catalog for one conversation and resolve only names present in that exact snapshot to exact installed action identities. No model output is executed by this slice.
