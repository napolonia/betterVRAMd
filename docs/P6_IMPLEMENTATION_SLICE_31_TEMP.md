# betterVRAMd P6 Implementation Slice 31: Trusted Model Tool Catalog

**Status:** Implemented and user-validated  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** Slice 30 Structured Model Tool-Call Transport

## Goal

Create a trusted, per-chat snapshot of model-facing Tool definitions from currently installed plugin manifests and effective chat availability. Each model-facing function name maps through an application-owned, ephemeral binding to exactly one installed plugin/component/action identity.

## Implementation

- Added `vramd/plugins/model_tool_catalog.py`.
- Catalog construction consumes read-only installed-plugin discovery records and the existing application-owned availability service.
- Only registered installations with discovery status `installed`, matching validated manifest identity, available Tool components, and declared actions are included. Broken/unregistered entries, unavailable Tools, Integration components, and malformed entries are omitted.
- Each action receives an ephemeral opaque `tool_<random>` name. The catalog privately maps that exact name to the installed `(plugin_id, component_id, action_id)` tuple. Model names are never parsed as identities; unknown names do not resolve.
- Model-facing function definitions contain only manifest action descriptions and validated `input_schema` values.
- The catalog is bounded to the scheduler's 128-definition limit and follows deterministic discovery/component/action ordering apart from random function names.
- Availability is checked at catalog construction and remains subject to a second check in `BetterVRAMdAPI.invoke_plugin_action` before dispatch.

## Focused validation

User-run validation on 2026-12-15:

```text
tests/test_plugin_model_tool_catalog.py -q
6 passed in 0.69s
```

The focused test suite passed. The compileall command was not included in the reported result; no full repository suite was run.

## Boundaries

This slice does not wire the catalog into public chat requests, execute returned calls, implement the model/tool multi-turn loop, start plugin runtimes, or add approval/activity UI. Catalog entries are definitions and temporary identity mappings only; they grant no authority.

## Exit criteria

Trusted code can build a bounded model-facing Tool catalog for one conversation and resolve only names present in that exact snapshot to exact installed action identities. No model output is executed by this slice.
