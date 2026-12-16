# P6 Implementation Slice 41: Runtime-Verified Tool-Call Support

**Status:** Implemented; focused user validation pending  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** Slice 40, Model-Agnostic Tool-Call Protocol Boundary

## Goal

Separate static template declarations from evidence that the actual loaded model and worker successfully produced a structured Tool call. This prevents a model with missing `/props` metadata from remaining indistinguishably unknown after it has demonstrably completed a real Tool call.

## Implementation

- `VRAMDManager` records a runtime-only positive observation when an `InferenceResult` contains one or more validated structured `tool_calls`.
- `list_models()` reports `tool_calling_observed` and changes the status to `verified` when such an observation exists.
- Static metadata fields remain unchanged and tri-state. Runtime evidence does not fabricate `supports_tools`, `supports_tool_calls`, or template-presence values.
- The observation is removed when the model is unregistered and is never persisted to the registry.
- Toolbox and Configure → Tools distinguish `verified` from template-declared `supported`, and display whether a structured call has been observed.
- Ordinary text, fenced JSON, missing calls, and failed requests do not create a positive observation. The inference backend remains the sole parser boundary.

## Security and compatibility

This does not make an instruction-following model emit Tool calls if it was not trained or prompted to do so. It gives accurate evidence when the loaded model does succeed, including cases where static metadata is absent. No arbitrary text parser, model-name heuristic, or alternate dispatch route is introduced. Every call still passes through the existing request-owned catalog and authorization/approval path.

## Focused validation

- `.venv/bin/python -m pytest tests/test_manager_tool_capabilities.py -q`
- `node --check vramd/web/app.js`
- `node --test tests/test_webui_toolbox.js`

## Acceptance criteria

- [x] A successful structured Tool call records positive runtime evidence.
- [x] Static unknown metadata remains unknown rather than being overwritten.
- [x] The model list exposes a distinct `verified` status.
- [x] Unregister removes the observation.
- [x] The UI distinguishes verified from declared support.
- [ ] User validates the focused suites and a real Tool call on a previously unknown model.
