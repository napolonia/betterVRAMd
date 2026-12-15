# betterVRAMd P6 Implementation Slice 26: Action Authorization and Scoped Approvals

**Status:** Implementation in progress  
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

## Validation plan

- [ ] Manifest permission declarations normalize to a stable application-owned representation.
- [ ] Missing/unknown permission declarations fail closed.
- [ ] Ordinary actions require explicit approval by default.
- [ ] The web-search exception applies only to the designated web-search action and only when enabled for the chat.
- [ ] Approve-once authorizes only the matching pending request.
- [ ] Remembered approval applies only to its exact chat or agent scope.
- [ ] Chat approvals never authorize another chat; agent approvals never authorize a chat or another agent.
- [ ] Revocation takes effect before the next invocation.
- [ ] Stale grants are invalidated when their action permission contract changes, if that identity rule is selected.
- [ ] Restart clears pending requests but preserves remembered approvals, if persistence is selected.
- [ ] Authorization never expands sandbox/resource access.
- [ ] Unauthorized calls are rejected before Slice 25 dispatch.
- [ ] Focused tests cover concurrent/replayed approval requests and stale context.

## Exit criteria

A trusted application caller cannot dispatch a protected action without a current authorization decision. One-time and remembered approvals are constrained to their agreed execution scope, reviewable and revocable, and remain independent from sandbox/resource enforcement.
