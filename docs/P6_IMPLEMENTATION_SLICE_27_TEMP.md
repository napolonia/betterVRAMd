# betterVRAMd P6 Implementation Slice 27: Global Tool Availability and Chat Activation

**Status:** Implementation complete, pending user validation  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** Slice 26 action authorization and scoped approvals

## Goal

Implement the application-owned backend state that controls whether each installed Tool is globally available for chat use and whether it is active in an individual conversation.

This is the capability-availability layer described in `P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`. It is deliberately separate from action authorization (Slice 26) and sandbox/resource enforcement (Slices 20–24).

## Agreed design constraints

- Global availability and per-chat activation are separate gates.
- A Tool must be globally enabled before a chat can activate it.
- Adding/installing a plugin does not automatically activate its Tools in chats.
- Global settings provide defaults; a chat may override availability for itself.
- Chat overrides never mutate global settings or affect other conversations.
- A Tool unavailable in a chat cannot be invoked, even if an action has a remembered approval.
- Action approval does not enable a Tool; Tool activation does not approve its actions.
- Tool dependencies are component-level. A Tool whose required Integration/component is unavailable or not ready must not be reported as effectively available.
- The model and plugin cannot write global or chat activation state.
- Agent-use availability is out of scope until the trusted agent identity/configuration model exists.

## Scope

1. Define persistent application-owned storage for global Tool availability and chat-specific overrides.
2. Resolve Tool identity from the authoritative installed-plugin registry, not caller-supplied display metadata.
3. Validate that a requested component is an installed Tool component.
4. Provide deterministic effective-state resolution:
   - explicit chat override, when present;
   - otherwise global Tool setting;
   - otherwise the agreed safe default (disabled).
5. Reject chat activation when the Tool is globally unavailable, unless the agreed override semantics explicitly permit a chat override. The current design says global enablement is a prerequisite, so chat overrides may deactivate but must not elevate a globally disabled Tool.
6. Ensure uninstall/removal cannot leave an installed Tool falsely available. Stale persisted settings may be retained or pruned only through an explicit safe policy; they must never resolve to an installed Tool without registry confirmation.
7. Add narrow API operations for reviewing and changing global availability and chat activation.
8. Verify conversation existence for chat-scoped operations using the application conversation database.
9. Expose a single application-owned effective-availability check that future invocation code must call before Slice 26 authorization and runtime dispatch.
10. Add focused tests for isolation, defaults, global disable, chat override, unknown/uninstalled components, and independent action-approval behavior.

## Explicit non-goals

- No Toolbox or chat Tools-button UI.
- No model-driven tool selection or invocation loop.
- No action approval prompt UI or changes to Slice 26 approval semantics.
- No Integration connection lifecycle implementation.
- No agent availability or agent-scoped overrides.
- No sandbox policy changes.
- No Tool event persistence or conversation rendering.

## Security and ordering requirements

The eventual shared invocation path must enforce gates in this order:

1. Resolve the installed Tool and its declared dependencies from trusted application state.
2. Confirm global availability.
3. Confirm chat activation/effective availability.
4. Confirm required dependencies are enabled and ready.
5. Construct trusted execution context from the server-owned conversation identity and effective Tool state.
6. Run Slice 26 action authorization.
7. Dispatch through the bounded Slice 25 runtime invocation primitive.
8. Preserve independent OS sandbox/resource enforcement.

No caller-provided boolean, model argument, plugin response, or manifest field may bypass these checks.

## Implementation progress

- [x] Define and implement persistent global Tool availability.
- [x] Define and implement persistent chat Tool overrides.
- [x] Implement authoritative installed-Tool identity resolution.
- [x] Implement effective availability resolution and safe defaults.
- [x] Add narrow review/update API routes with conversation existence checks.
- [x] Add an invocation-facing availability gate (`require_available`) for shared dispatch integration.
- [x] Add focused unit and API tests.
- [x] User-run validation.

## Implementation notes

- Added `vramd/plugins/tool_availability.py` with private SQLite persistence for global Tool enablement and per-conversation overrides.
- Availability defaults to disabled. A chat may deactivate a globally enabled Tool, but cannot activate a globally disabled Tool. Clearing an override returns the chat to the global setting.
- State is namespaced by the registry installation timestamp, so uninstall/reinstall does not inherit the previous installation's enabled state or chat overrides.
- Added `GET /v1/plugins/tools` with optional `conversation_id`, and `POST /v1/plugins/tools/availability` for global or chat-scoped updates. Chat operations verify that the conversation exists.
- Tool identity is resolved against the installed manifest. Unknown, uninstalled, broken, or non-Tool components fail closed.
- The service exposes `require_available`, and `BetterVRAMdAPI.invoke_plugin_action` enforces it before Slice 26 action authorization and runtime dispatch. No model-driven invocation loop is added.
- Dependency-bearing Tools fail closed by default until the application supplies an Integration readiness provider. Tools without dependencies can become available when enabled.
- Tool availability and Slice 26 action approvals remain separate stores and separate decisions.

## Validation result

User-run validation completed successfully:
- `.venv/bin/python -m pytest tests/test_plugin_tool_availability.py -q`: **13 passed**.
- `.venv/bin/python -m pytest tests/test_api_server.py -k "plugin_tool_availability or plugin_action_dispatch_checks_tool_availability" -q`: **3 passed, 190 deselected**.
- `compileall` was included in the validation run; no error output was reported.

**Slice 27 status: validated and closed.**

## Focused validation plan

The implementation should provide focused commands for the new store/service and API coverage. At minimum, tests must prove:

- Tools default to unavailable unless global settings explicitly enable them.
- A chat cannot activate a globally disabled Tool.
- A chat can deactivate a globally enabled Tool without changing the global setting.
- Chat A overrides do not affect Chat B.
- Unknown, non-Tool, broken, or uninstalled components fail closed.
- Uninstall/reinstall or registry drift cannot accidentally inherit an unsafe active state.
- Availability is checked independently of remembered action approval.
- Model/plugin-supplied identity or availability flags cannot establish trusted context.

## Exit criteria

Global Tool availability and per-chat activation are persisted, reviewable, isolated, and enforced by an application-owned gate. The effective state is derived from the installed registry and current conversation state, and cannot be bypassed by action approvals or plugin/model input.
