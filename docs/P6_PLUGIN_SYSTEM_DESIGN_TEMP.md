# P6 — Tools / Plugins Design (Temporary)

**Status:** Discussion in progress  
**Branch:** `vmm-sleep-wake`  
**Created:** 2026-12-14

> This is a working decision log, not an approved specification. Record a decision only after it has been discussed and explicitly agreed. Keep unresolved questions open; do not silently turn suggestions into requirements.

## Purpose

Define the scope, architecture, security model, user experience, and implementation boundaries for P6 (Tools / Plugins) before implementation begins.

## Existing foundation

The current application has a Tools / Plugins UI and a declarative catalog with dormant permission configuration. It does **not** currently provide executable plugins, external connections, plugin installation, or model-initiated tool execution.

P6 design must account for the existing foundation rather than assume a blank slate.

## Agreed decisions

### Component model

- **Plugins** are the packaging/distribution unit.
- A plugin may provide **Tools**, **Integrations**, or both.
- **Tools** are executable capabilities.
- **Integrations** provide connections to or capabilities from external services.
- Tools and Integrations are distinct component types, not mutually exclusive plugin categories.
- Dependencies may exist between Tools and Integrations in either direction. The architecture must not assume that integrations only support tools or impose a one-way hierarchy.
- Components should be independently identifiable and manageable even when one depends on another.
- Dependencies are declared at the component level, not automatically applied to every component in the same plugin.
- A component may have no dependencies, or may depend on one or more other components.
- The plugin itself declares its components' dependencies. Users do not manually define the functional dependency graph.
- Example: Tool A may require Integration C, while Tool B in the same plugin has no dependency on C. Tool A requires C to be enabled and ready; Tool B remains usable if C is disabled.
- Enabling a plugin does not automatically mean enabling every component it contains.

**Reason / consequence:** This allows a plugin to bundle related capabilities while preserving separate lifecycle, availability, and dependency handling for each component. The plugin declares what each component requires; betterVRAMd evaluates those requirements per component.

### Disabling a component that is in use

- A component must not be normally disabled while another component is actively using it for an execution.
- The normal disable action should be blocked until the active use finishes.
- The user may explicitly choose a **force shutdown** when they need to stop it immediately.
- Force shutdown may terminate the dependent operation(s) using that component, after which the component can be shut down.
- The exact UI wording, confirmation, and cleanup/error behavior for force shutdown remain open.

**Reason / consequence:** Normal lifecycle changes should not interrupt work unexpectedly. An explicit force action gives the user an override when immediate shutdown is necessary.

## Open design topics

### 1. Goals and scope

- What problem should P6 solve for the user?
- Which capabilities are explicitly out of scope for the first version?

**Status:** Open

### 2. Integration model

Possible approaches to discuss (not decisions):

- Built-in integrations maintained by betterVRAMd.
- User-configured HTTP/API integrations.
- MCP-compatible servers.
- A combination, introduced in stages.

Questions:
- Which integration types should the first version support?
- Should integrations run locally, remotely, or either?
- What should a plugin/integration package or manifest contain?

**Status:** Open

### 3. Tool execution and model interaction

- Can the user invoke tools manually?
- Can the model request tool execution during a conversation?
- Who approves an invocation: per call, per tool, per session, or through a configurable policy?
- How are arguments validated, results returned, and failures handled?
- What limits apply to execution time, output size, retries, and concurrency?

**Status:** Open

### 4. Permissions and security boundaries

- How are permissions declared, granted, reviewed, and revoked?
- Are permissions scoped to an integration, individual tools, conversations, or sessions?
- How are secrets and credentials stored and exposed to integrations?
- What filesystem, network, process, and environment access is allowed?
- What isolation is required for third-party code?
- How are untrusted tool descriptions and results handled?

**Status:** Open

### 5. Discovery, installation, and lifecycle

- Where do plugins come from?
- Is there a trusted catalog, user-supplied package, local configuration, or some combination?
- What do add, enable, disable, update, remove, and uninstall mean?
- How are versions, compatibility, dependencies, and failures represented?
- Should components be available immediately or require an application restart?

**Status:** Open

### 6. User experience

- What belongs in Discover / Add, Registry, and Manage / Activate?
- How are component status, connection status, dependencies, permissions, credentials, and errors shown?
- How does a user inspect and approve a model-requested tool call?
- How are tool calls and results represented in chat and history?
- What configuration belongs in Settings versus the Tools / Plugins workspace?

**Status:** Open

### 7. API, configuration, and persistence

- Which entities need persistent records?
- What API operations are required?
- How are credentials kept separate from ordinary configuration and logs?
- What happens to conversations and history if a component is removed?
- How are interrupted or in-progress tool calls recovered?

**Status:** Open

### 8. Implementation stages and acceptance

- What is the smallest useful first milestone?
- Which foundations can be implemented without enabling arbitrary code execution?
- What automated, security, and browser acceptance is required at each stage?
- What must be demonstrated before model-initiated tool execution is enabled?

**Status:** Open

## Non-goals and guardrails

_To be agreed during discussion._

- Do not implement executable integrations before the execution and security boundaries are designed.
- Do not treat the current declarative catalog or dormant permission grants as proof that an execution system already exists.
- Do not assume that supporting MCP, arbitrary scripts, or remote APIs is required; decide scope explicitly.
- Keep implementation proposals separate from accepted decisions.

## Decision record

| Date | Topic | Decision | Reason / consequence |
|---|---|---|---|
| 2026-12-14 | Component model | A plugin may provide Tools, Integrations, or both. Dependencies may exist between the two component types in either direction. | Keep components distinct and independently manageable without imposing a one-way dependency hierarchy. |
| 2026-12-14 | Component dependencies | Dependencies are declared per component by the plugin. Tool A may require Integration C while Tool B does not; disabling C makes A unavailable but does not affect B. | The plugin knows and declares its components' functional requirements; avoid plugin-wide dependency coupling and manual guesswork. |
| 2026-12-14 | In-use shutdown | Normal disable is blocked while a component is actively being used. The user can explicitly force shutdown, which terminates dependent active work before shutdown. | Avoid unexpected interruption while preserving a deliberate emergency override. |

## Change history

- 2026-12-14: Created as a temporary working document for P6 design discussions.
- 2026-12-14: Recorded the agreed plugin/component model and bidirectional dependency principle.
- 2026-12-14: Recorded per-component dependencies and the normal-disable / force-shutdown behavior.
- 2026-12-14: Recorded that the plugin declares component dependencies.
