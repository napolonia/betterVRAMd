# betterVRAMd P6 Implementation Slice 38: Operational Plugin Toolbox

**Status:** Direct plugin invocation verified; Toolbox UX and model-driven integration remain incomplete  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** Slice 37, Chat Tool Activity and Approval UI

## Goal

Replace the retired descriptor-only Tools / Plugins placeholder with a usable WebUI for the installed-plugin backend, and make the harmless `mock-test-tool` fixture operable both through normal chat dispatch and a direct manual action test.

Slice 37 already provides chat activity rendering, approval controls, and continuation. Slice 38 connects Toolbox management to the installed-plugin/runtime/availability APIs so that the fixture can be installed, started, enabled and tested without relying on manual API calls.

## Scope

- Show installed plugin packages from `GET /v1/plugins`, including manifest identity, discovery status, declared components and Tool actions.
- Show application plugin runtime readiness from `GET /v1/plugins/runtime`.
- Start and stop installed plugin processes through the existing per-plugin runtime endpoints.
- Install a validated `.bvrplugin` package through the existing `POST /v1/plugins/install` endpoint.
- Uninstall through the existing safe uninstall endpoint, retaining plugin configuration by default.
- Show global Tool availability separately from chat activation.
- Manage global Tool availability through `POST /v1/plugins/tools/availability`.
- Manage per-chat activation through the same endpoint with a conversation ID.
- Provide the existing mock fixture installer and a direct manual action test that bypasses model inference.
- Direct tests use the current saved chat, its global/per-chat Tool availability, durable Tool-event recording, and the same action authorization and approval service as model-initiated calls.
- Keep action approvals independent. The UI must not invoke plugin actions through an untrusted or approval-bypassing route.

## Explicit non-goals

- No automatic plugin process start or restart at application startup.
- No unsandboxed fallback or direct browser-to-plugin communication.
- No direct browser-to-plugin communication or action invocation that bypasses server-side authorization, approval, schema validation, or sandboxed runtime dispatch.
- No online plugin catalogue, MCP server UI, Integration connection editor, or broad Toolbox redesign beyond the installed-plugin workflow.
- No changes to the still-open lifecycle policy questions in `P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`.

## Implementation

- Replaced descriptor-only HTML with an operational Toolbox: runtime status, package installation, installed plugin cards, global Tool availability and mock fixture instructions.
- Replaced the old descriptor renderer and catalog API calls with installed-plugin discovery, runtime status and Tool availability calls.
- Added explicit Start / Stop and safe Uninstall controls.
- Added per-chat Tool activation controls in Configure → Tools.
- Added `POST /v1/plugins/actions/invoke` for explicit direct action calls scoped to an existing conversation. The endpoint delegates to `BetterVRAMdAPI.invoke_plugin_action`, so availability, approval, schema validation, sandbox runtime and durable Tool events remain enforced.
- Added a Toolbox action form that reads declared plugin/component/action identities from installed manifests, accepts JSON arguments, and supports Allow once / Remember / Deny when approval is required.
- Added package upload using the existing bounded `.bvrplugin` installation endpoint.
- Updated the mock fixture README to use the WebUI as the primary manual test path, with the existing CLI helper retained as an optional fallback.
- Added focused static contract tests in `tests/test_webui_toolbox.js`.
- Follow-up correction: replaced stale three-view Toolbox navigation IDs with the current anchored Install / Installed plugins / Tool availability sections. Added a regression test for the submenu targets.

## Files

- `vramd/web/index.html`
- `vramd/web/app.js`
- `vramd/web/style.css`
- `examples/mock_test_tool/README.md`
- `tests/test_webui_toolbox.js`

## Verified behaviour and remaining problems

### Verified

- The mock plugin package installs and its sandboxed process can be started.
- The Toolbox direct action runner successfully invoked the fixture's Echo action without model inference. The returned structured result was displayed with a durable Tool event ID.
- The controlled-failure action returned the expected structured failure and durable Tool event ID.
- These checks establish that the plugin runtime and direct server-side invocation path work. They do not establish that the model-driven chat integration works.

### Remaining problems

1. **Draft chat activation:** Configure → Tools currently refuses to show/activate Tools until a conversation has been saved. This is an unnecessary restriction. A new unsaved chat must be able to hold draft Tool selections, then persist them against its conversation ID when the chat is first saved. Draft selections must not change global Tool availability.
2. **Model-facing Tool behaviour:** The model-driven path is not reliable. In the observed Qwen2.5-Coder 3B run, the model was given Tool schemas and the GGUF's embedded Qwen Tool instructions, but returned ordinary Markdown-fenced JSON in assistant text rather than a structured `tool_calls` response. The application correctly did not execute that text. In another observed response, the model exposed internal Tool function IDs to the user instead of answering naturally.
3. **Tool-use policy and prompt integration:** The application needs a clear model-facing policy for when Tools should and should not be used. Greetings and ordinary capability questions should not trigger Tools, and internal Tool names/IDs/schemas should not be presented as user-facing content.
4. **Structured-call compatibility:** Investigate the exact Qwen template/output contract and llama.cpp response format. Do not execute arbitrary assistant text or generic fenced JSON. Any compatibility handling must be narrowly tied to the supported native format, validate against the exact request-owned catalog and schemas, and reuse the existing authorization/approval/runtime dispatch path.
5. **End-to-end turn completion:** After a Tool action succeeds or fails, verify that the follow-up inference produces a normal user-facing final answer and that incomplete turns are reported accurately.

### Next implementation order

1. Fix draft-chat Tool selection and persistence.
2. Diagnose and correct model-facing Tool-use policy and structured Tool-call interoperability.
3. Verify model → Tool → approval (when required) → Tool result → final answer as one chat turn.
4. Keep direct action runner as the model-independent runtime diagnostic path.

Do not mix this work with Slice 39's unrelated WebUI model residency/unload issue.

## Validation

Pending remaining local/browser validation. Run:

```bash
node --check vramd/web/app.js
node --test tests/test_webui_toolbox.js tests/test_webui_chat_interactions.js
```

Then manually verify:
1. Install the fixture with `.venv/bin/python scripts/install_mock_test_tool.py`.
2. Refresh Toolbox and confirm the installed package and declared actions appear.
3. Start and stop its process from the Installed plugins card.
4. Enable Test Tool globally.
5. Activate Test Tool in a saved chat.
6. In Toolbox, choose `mock-test-tool` → `Test Tool` → `Echo test input`, keep the prefilled JSON arguments, and run it. This call bypasses model inference.
7. Approve the action when prompted and confirm the result appears in Toolbox and as a durable Tool event in the chat.
8. Run `Return a controlled test failure` and confirm the failure is shown without a model follow-up.
9. Confirm a fresh application start does not resume or repeat interrupted Tool operations.

## Lifecycle boundary

The Toolbox exposes explicit process Start / Stop controls. It does not infer that global Tool availability means a plugin process should automatically start, and it does not add process auto-restart. The broader startup/component lifecycle questions remain governed by the plugin design document and are not silently resolved by this UI slice.

## Status

Implementation committed to `vmm-sleep-wake`. The initial combined local JavaScript run passed 66/66 tests; a subsequent navigation regression fix and its new test require a focused rerun. This slice makes the existing backend operable from the WebUI but does not claim that startup component preparation or automatic process activation has been implemented.
