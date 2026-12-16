# betterVRAMd P6 Implementation Slice 38: Operational Plugin Toolbox

**Status:** Draft-chat Tool activation implemented; `--jinja` enabled; live model Tool-call validation still failing  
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

1. **Model-facing Tool behaviour:** The first reproduction used Qwen2.5-Coder 3B. It received Tool schemas and rendered a Qwen-style `<tool_call>` instruction, but returned Markdown-fenced JSON in ordinary assistant content and no structured `tool_calls`. The application correctly did not execute it. Qwen is a diagnostic sample, not a supported-model restriction or a model-specific design target.
2. **Worker launch configuration:** Root cause found: `LlamaCppBackend.build_command()` did not pass llama.cpp's `--jinja` flag. llama.cpp documents server-side native/generic function-calling support as requiring `--jinja`. The worker now starts with `--jinja`, enabling llama.cpp's template-aware Tool-call handling, but this flag alone does not make an incompatible or weak model/template emit structured calls. This is a general backend setting, not a Qwen-specific workaround.
3. **Model-agnostic compatibility:** Keep the plugin catalog, JSON Schema contract, authorization, approval, event history, sandbox dispatch, and Tool-result loop model-independent. Let the inference backend use the selected model's chat template and supported structured Tool-call format. Do not hardcode Qwen markers or assume every model family uses the same token/string protocol. Where llama.cpp supports a native handler, use it; where it provides a generic handler, use that only with a compatible template. Where neither is available, report structured Tool calling as unsupported for that model/runtime rather than pretending ordinary text is a call.
4. **Capability and diagnostics:** Inspect the running worker's actual `/props` data: `chat_template`, `chat_template_tool_use`, and `chat_template_caps`. In current llama.cpp, the capability map distinguishes `supports_tools` (the template can describe supplied Tools) from `supports_tool_calls` (the template/parser supports structured calls); `supports_parallel_tool_calls` is a separate capability. The betterVRAMd capability reader exposes `supports_tools`, `supports_tool_calls`, `supports_parallel_tool_calls`, and template-presence flags. Expose a clear capability state and enough diagnostic detail to distinguish missing Jinja/template support from a model that simply failed to emit a structured call. Do not infer capability solely from the model name or from the fact that schemas appeared in the rendered prompt.
5. **Tool-use policy and prompt integration:** Verify that greetings and ordinary capability questions do not trigger Tools, and that internal Tool names/IDs/schemas are not presented as user-facing content.
6. **Structured-call safety:** Never execute arbitrary assistant text, Markdown-fenced JSON, or a call name inferred from prose. Structured calls must be parsed by the selected backend protocol, validated against the exact request-owned catalog and schemas, then routed through the existing availability, authorization, approval, and event-recording path.
7. **End-to-end turn completion:** After a Tool action succeeds or fails, verify that follow-up inference produces a normal user-facing final answer and incomplete turns are reported accurately.

### Model-agnostic capability probe implementation

- `LlamaCppBackend.get_tool_capabilities()` now reads the already-supported sleep-safe `props` IPC operation and reports `supports_tools`, `supports_tool_calls`, and `supports_parallel_tool_calls` independently.
- It also reports whether the ordinary and Tool-use chat templates are present.
- Capability values are tri-state: `true`, `false`, or `null` when the installed llama.cpp build does not publish that field. Missing metadata is never silently treated as support or lack of support.
- This is model-family agnostic and does not change Tool schemas, dispatch, approvals, or sandboxing.
- Focused unit coverage was added for complete metadata, partial/invalid metadata, and absent metadata.
- The manager now refreshes this probe after model load and before inference, then exposes it in `GET /v1/models` as `tool_capabilities` plus a concise `tool_calling_status` (`supported`, `unsupported`, or `unknown`).
- These values are runtime-only and are deliberately not written into the model registry: they describe the currently loaded worker/template and can change with the llama.cpp build or worker configuration.
- Unregistered models discard their cached runtime capability entry. Missing or malformed probe data remains unknown and never blocks ordinary inference.
- Added focused manager tests for supported, unsupported, unknown, and non-persisted capability reporting.

### Next implementation order

1. Validate the `--jinja` worker launch change and inspect runtime template/tool-use diagnostics on the first reproduction model.
2. Validate at least one additional supported model/template family before treating compatibility as general.
3. Verify model → Tool → approval (when required) → Tool result → final answer as one chat turn.
4. Keep direct action runner as the model-independent runtime diagnostic path.

Do not mix this work with Slice 39's unrelated WebUI model residency/unload issue.

## Validation

Pending local validation of the Jinja launch change and browser/API acceptance. Run:

```bash
.venv/bin/python -m pytest tests/test_llama_cpp_command.py -q
.venv/bin/python -m pytest tests/test_llama_cpp_chat.py -q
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

Implementation committed to `vmm-sleep-wake`. The initial combined local JavaScript run passed 66/66 tests. Draft-chat activation is implemented; its focused browser validation remains pending. The Qwen2.5-Coder reproduction exposed a missing llama.cpp worker launch flag: `--jinja`. The flag is now included in worker startup, and `tests/test_llama_cpp_command.py` asserts it is present exactly once. Local pytest validation and a live model retest remain pending. This slice makes the existing backend operable from the WebUI but does not claim that startup component preparation or automatic process activation has been implemented.


## Full-suite compatibility follow-up (2026-12-16)

A full local pytest run reported 1,833 passed and six failures. Investigation separated stale UI assertions from genuine compatibility regressions:

- Retry code now treats `structured_messages` as optional and falls back to legacy `messages` in both `VRAMdManager.retry_request()` and streamed retry setup. This preserves compatibility with older request snapshots and lightweight callers.
- WebUI tests now assert the current Toolbox contract: `plugin-install-form`, `plugins-installed-list`, `plugins-tools-list`, `chat-tools-open-config`, the chat Tools list, and current async package-upload handling. They no longer require retired plugin permission-checkbox markup or old empty-state copy.
- The sandbox test now checks the actual multiline `apply_seccomp_policy(` bootstrap call rather than an obsolete single-line spelling.
- The Node Toolbox test checks the current controlled-failure action selector rather than looking for the old description string in application code.

Focused validation after these corrections is pending. The full suite should be rerun after the focused tests pass.


### Model capability UI

- Toolbox now fetches `GET /v1/models` alongside plugin/runtime data and lists each registered model's structured Tool-call status and Tool-use template availability.
- The chat Configure → Tools panel displays the selected model's capability status and refreshes it when the model selection changes.
- Unknown is explicitly informational and does not disable Tool activation. Global availability, per-chat activation, and per-action approval remain independent controls.
- Added a focused Node regression test for the compatibility summary and refresh wiring.


### Live model retest (2026-12-16)

The user retested `qwen2.5-coder-3b-instruct-q4_k_m` after restarting with `--jinja`. The worker received the active Tool schemas and `/apply-template` rendered a generic XML instruction asking for a `<tool_call>` block. The model instead returned Markdown-fenced JSON in assistant `content`, with `finish_reason='stop'`, `raw_tool_calls=[]`, and no parsed Tool calls. On a subsequent turn it repeated a stale Tool name from the prior fenced-JSON assistant message. No plugin action ran, which is the correct fail-closed behaviour.

The current capability summary was too optimistic: it treated `supports_tool_calls=true` as sufficient even when the template did not advertise native Tool descriptions. Status now distinguishes:
- `supported`: both `supports_tools` and `supports_tool_calls` are true;
- `limited`: the parser supports calls but the template does not natively describe supplied Tools, so llama.cpp fallback formatting is in use;
- `unsupported`: the structured-call parser explicitly reports false;
- `unknown`: required capability metadata is missing or incomplete.

The UI now displays both flags and the ordinary/dedicated Tool-use template-presence values. This is diagnostic only; it does not execute text or weaken action validation. The next step is to inspect the actual template/format selected by the user's llama.cpp build and validate another model/template combination. Do not claim the live chat Tool loop works until a structured call reaches the existing authorization path and a final answer completes.
