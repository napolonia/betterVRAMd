# betterVRAMd P6 Implementation Slice 26: Action Authorization and Scoped Approvals

**Status:** Implemented and user-validated  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** Slice 25 bounded plugin action invocation

## Goal

Add the application-owned authorization layer that decides whether a declared Tool action may proceed, whether it requires a one-time user approval, or whether a remembered approval covers the current execution context.

Slice 25 provides a bounded invocation primitive. It does not authorize actions. This slice must put an explicit authorization decision between the trusted application caller and `PluginRuntimeService.invoke_action()`, without allowing plugins or model callers to grant themselves access.

## Agreed design constraints carried forward

- Global Tool availability and per-chat activation are separate gates from action authorization.
- Action permissions are declared per action, not granted automatically by enabling a Tool.
- Other Tool actions require user approval by default.
- Web search is the explicit exception: it may run automatically once enabled for the chat.
- A user may approve an action once or choose Always allow within the current chat or a specific configured agent.
- Remembered approvals never transfer between chats or agents.
- Resource scope is enforced independently. An approval for an action does not expand its filesystem, network, process, or other sandbox scope.
- Pending approvals do not survive application restart.
- The application owns the permission policy and enforcement. Plugin declarations are inputs to policy evaluation, not authority to expand access.

## Proposed scope

1. Define a normalized action-permission declaration and application-owned permission classification.
2. Implement an authorization decision service that evaluates:
   - plugin/component/action identity from the installed manifest;
   - global Tool availability and current chat/agent activation supplied by the caller;
   - action permission requirements;
   - the explicit web-search automatic-approval exception;
   - applicable one-time or remembered approval state.
3. Represent pending approval requests as bounded, non-persistent state. Restart invalidates pending requests.
4. Represent remembered Always allow decisions with an explicit scope: one chat or one configured agent. No global remembered approval.
5. Provide application-owned approve-once and remember-approval operations, plus review and revocation of remembered approvals.
6. Ensure authorization is checked immediately before action dispatch, against the current installed manifest and current context.
7. Make denial, missing approval, stale approval, unknown identity, and unavailable context distinct safe outcomes.
8. Add focused tests proving that approval cannot bypass independent resource/sandbox policy and cannot cross chat/agent boundaries.

## Explicit non-goals

- No model/chat Tool selection UI or approval prompt UI.
- No model-driven invocation or conversation event rendering.
- No agent creation/configuration implementation; agent scope support is limited to the agreed identity boundary and may be deferred if no configured-agent identity model exists yet.
- No Integration connection lifecycle or credential resolution changes.
- No changes to Slice 25 JSON-RPC action contract or sandbox policy grants.
- No global Always allow.
- No blanket approval of all actions belonging to a plugin or Tool.

## Decisions for this slice

1. **Permission vocabulary:** preserve the existing manifest permission identifiers as opaque declarations. They are not grants. The authorization core treats every ordinary action as approval-required by default, including actions with an empty permission list. Unknown identifiers fail closed rather than being silently ignored. A future application-owned permission catalogue can add finer classifications without changing manifest IDs.
2. **Remembered approval identity:** bind each grant to `(plugin_id, component_id, action_id, scope_type, scope_id)` and a SHA-256 fingerprint of the normalized permission declaration. A permission change invalidates the grant.
3. **Approval lifetime:** persist remembered approvals in a dedicated SQLite store. Pending approval requests and approve-once tokens are in-memory only, bounded, and expire. Restart therefore clears pending and one-time approvals but retains remembered grants.
4. **Resource scope:** Slice 26 does not add resource-scope selection. Existing sandbox policy remains independently enforced and cannot be widened by an approval.
5. **Agent scope:** support `chat` and `agent` scope identifiers in the approval data model. This does not implement agent lifecycle or allow an untrusted caller to choose an agent identity.
6. **Web search exception:** no manifest field can self-designate an action as automatically approved. Automatic actions are supplied through an application-owned allowlist/callback; the default is empty until the application explicitly registers its trusted web-search action.

The SQLite approval store is a dedicated file rather than an extension of the conversation database. This keeps security grants independent of conversation deletion/branching and avoids coupling plugin authorization to conversation-message schema migrations.

## Suggested implementation boundary

Keep this slice focused on the authorization core and persistence/API contract. The caller must provide a trusted execution context; the model and plugin must never be able to fabricate chat/agent identity or approval state. The runtime service should not accept a boolean such as `approved=true` as proof. It should receive an application-issued authorization result or be called only through a higher-level authorized invocation service.

Do not weaken the existing sandbox. An approval answers whether an action is authorized for the current context; the sandbox independently determines what the process can access.

## Implementation progress

- [x] Add dedicated SQLite persistence for remembered action approvals, separate from conversation records.
- [x] Add trusted chat/agent execution context and validate Tool availability before authorization.
- [x] Resolve action identity and permission declarations from the authoritative installed manifest callback.
- [x] Require approval by default, including actions with an empty permission list.
- [x] Bind grants and one-time tokens to exact action, scope, and permission fingerprint.
- [x] Add bounded, expiring, in-memory approval requests and one-time tokens.
- [x] Add approve-once, remember, list, and revoke operations.
- [x] Add trusted application auto-approval callback; plugins cannot self-designate auto-approved actions.
- [x] Add an authorized invocation wrapper that rejects calls before runtime dispatch unless remembered, application-auto-approved, or carrying a matching one-time token.
- [x] Export the authorization contracts from vramd.plugins.
- [x] Compose a persistent approval store and authorization service in the application API, resolving manifests from the installed registry on each authorization check.
- [x] Add a trusted application invocation entrypoint that always routes through authorization and returns a structured pending approval request without dispatching the plugin action.
- [x] Add chat-scoped approval review, approve-once, remember, and exact-action revocation API operations. The API verifies that the chat exists; agent approval review remains unavailable until agent identity/configuration exists.
- [x] Preserve the low-level runtime invocation as an internal primitive; no unauthenticated model-facing action-dispatch route is exposed.
- [x] Focused authorization core tests and syntax compilation passed: 13 passed in 1.17s; compileall completed without errors.
- [x] User-run API integration validation.

## Focused validation plan

Core validation already completed:

```bash
.venv/bin/python -m pytest tests/test_plugin_action_authorization.py -q
# 13 passed in 1.17s
.venv/bin/python -m compileall -q vramd/plugins/action_authorization.py vramd/plugins/__init__.py
# completed without errors
```

Application/API integration validation:

```bash
.venv/bin/python -m pytest tests/test_api_server.py -k plugin -q
.venv/bin/python -m compileall -q vramd/api/server.py vramd/plugins/action_authorization.py
```

Coverage added for default approval, empty permission lists, approve-once binding and replay prevention, chat/agent scope isolation, persistent remembered grants, permission-fingerprint invalidation, immediate revocation, Tool availability gating, trusted auto-approval, plugin self-designation rejection, pending expiry, invalid permission declarations, and rejection before runtime dispatch.

- [x] User-run focused tests and syntax compilation pass. User validation on 2026-12-15: `tests/test_plugin_action_authorization.py` — **14 passed in 1.20s**; `tests/test_api_server.py -k plugin` — **17 passed, 173 deselected in 13.46s**; `compileall` completed without errors.

## Exit criteria

A trusted application caller cannot dispatch a protected action without a current authorization decision. One-time and remembered approvals are constrained to their agreed execution scope, reviewable and revocable, and remain independent from sandbox/resource enforcement.


### Implementation notes and current boundary

The authorization core lives in `vramd/plugins/action_authorization.py`. The API composes it with a dedicated SQLite store at `plugin_data_directory/action-approvals.sqlite3` and resolves manifests from the installed plugin registry. `BetterVRAMdAPI.invoke_plugin_action` is the trusted application entrypoint and always delegates through `ActionAuthorizationService.invoke`; when approval is required it returns the pending request details to its trusted caller without dispatching the action. The HTTP API exposes chat-scoped remembered-approval review at `GET /v1/plugins/approvals?scope_type=chat&scope_id=...`, approve-once and remember operations at `POST /v1/plugins/approvals/approve-once` and `POST /v1/plugins/approvals/remember`, and exact-action revocation at `POST /v1/plugins/approvals/revoke`. The chat must exist before its approvals can be reviewed. Agent review endpoints are intentionally not exposed until the application has a trusted configured-agent identity source. The low-level `PluginRuntimeService.invoke_action` remains a trusted internal primitive and no direct model-facing dispatch route is exposed. The default automatic-action policy is empty; web search must be registered by trusted application code when that action exists. The approval store uses a dedicated SQLite file so deleting or branching a conversation does not silently erase or transfer a remembered approval.
\n\n### Final user validation\n\nThe initial API test run exposed that chat UUIDs beginning with a digit were incorrectly validated using the plugin/action identifier pattern. Slice 26 was corrected by introducing a separate bounded scope-identifier validator for chat and agent scope IDs, retaining the stricter lowercase identifier rule for plugin/component/action IDs. A regression test covers UUID-shaped scope IDs. Final user-run validation on 2026-12-15: **14 authorization tests passed in 1.20s; 17 plugin API tests passed (173 deselected) in 13.46s; compileall completed without errors.** The API approval-review regression is resolved.\n