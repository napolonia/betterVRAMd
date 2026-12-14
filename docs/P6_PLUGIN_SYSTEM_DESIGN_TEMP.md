# P6 — Toolbox Design (Temporary)

**Status:** Discussion in progress  
**Branch:** `vmm-sleep-wake`  
**Created:** 2026-12-14

> This is a working decision log, not an approved specification. Record a decision only after it has been discussed and explicitly agreed. Keep unresolved questions open; do not silently turn suggestions into requirements.

## Purpose

Define the scope, architecture, security model, user experience, and implementation boundaries for the P6 Toolbox before implementation begins.

## Existing foundation

The current application has a Tools / Plugins UI and a declarative catalog with dormant permission configuration. It does **not** currently provide executable tools, external connections, package installation, or model-initiated tool execution.

P6 design must account for the existing foundation rather than assume a blank slate.

## Agreed decisions

### Toolbox, packages, and components

- **Toolbox** is the name of the application feature/workspace where users discover, add, configure, and manage plugins.
- A **plugin** is an installable package that can provide **Tools**, **Integrations**, or both.
- **Tools** are executable capabilities the model can use.
- **Integrations** provide connections to or capabilities from external services.
- Tools and Integrations are distinct component types, not mutually exclusive plugin categories.
- Dependencies may exist between Tools and Integrations in either direction. The architecture must not assume that integrations only support tools or impose a one-way dependency hierarchy.
- Components should be independently identifiable and manageable even when one depends on another.
- Dependencies are declared at the component level, not automatically applied to every component in the same plugin.
- A component may have no dependencies, or may depend on one or more other components.
- The plugin itself declares its components' dependencies. Users do not manually define the functional dependency graph.
- Example: Tool A may require Integration C, while Tool B in the same plugin has no dependency on C. Tool A requires C to be enabled and ready; Tool B remains usable if C is disabled.
- Third-party plugins may be supported in the future. The system should not be designed on the assumption that all plugins must be developed in-house.

**Reason / consequence:** Toolbox is the user-facing management area; plugins are the packages users add there; Tools and Integrations are the technical components those packages provide.

### Global management and per-chat activation

- In the **Toolbox page**, users can add/download plugins and access their global settings.
- Global settings include whether a plugin/component is enabled for chat use and whether it is available for agent use.
- The chat already has a **Tools** button. That is the per-chat control for activating or deactivating available tools for that conversation.
- Global availability and chat activation are separate layers: a tool must be globally enabled/allowed before it can be activated in a chat.
- Adding a plugin does not automatically make its capabilities active in every chat.
- The exact relationship between the global chat-use and agent-use settings, and the per-chat Tools control, remains to be specified in detail.

**Reason / consequence:** Users configure and manage plugins once globally, then choose which available capabilities a particular conversation can use from the existing chat Tools control.

### Agent behavior

- The model's agent-like behavior is not a separate plugin or tool: the model plans and acts by using the Tools made available to it.
- Agent use is a global availability setting managed in Toolbox; the exact execution and approval behavior remains open.

**Reason / consequence:** Keep the focus on capabilities the model can use rather than introducing a redundant agent component.

### Desired capability examples

These are illustrative examples, not a first-release commitment:

- Web search.
- ComfyUI integration and workflow execution.
- File access and project operations.
- Compile/build and test operations.
- Desktop automation, including mouse and keyboard control.
- Additional capabilities as needed.

### Component dependencies

- Dependencies are declared per component by the plugin.
- Example: Tool A may require Integration C, while Tool B does not. Tool A requires C to be enabled and ready; Tool B remains usable if C is disabled.
- Users do not manually define the functional dependency graph.

**Reason / consequence:** The plugin knows and declares its components' functional requirements; betterVRAMd evaluates those requirements per component, avoiding plugin-wide dependency coupling and manual guesswork.

### Disabling a component that is in use

- A component must not be normally disabled while another component is actively using it for an execution.
- The normal disable action should be blocked until the active use finishes.
- The user may explicitly choose a **force shutdown** when they need to stop it immediately.
- Force shutdown may terminate the dependent operation(s) using that component, after which the component can be shut down.
- The exact UI wording, confirmation, and cleanup/error behavior for force shutdown remain open.

**Reason / consequence:** Normal lifecycle changes should not interrupt work unexpectedly. An explicit force action gives the user an override when immediate shutdown is necessary.

## Open design topics

### 1. Goals and scope

- Which capabilities are explicitly in scope for the first version, and which should wait?
- What is the smallest useful Toolbox experience?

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
- What should a plugin package or manifest contain?

**Status:** Open

### 3. Tool execution and model interaction

- Can the user invoke tools manually as well as make them available to the model?
- Can the model request tool execution during a conversation?
- What does the global agent-use setting enable or restrict?
- Who approves an invocation: per call, per tool, per session, or through a configurable policy?
- How are arguments validated, results returned, and failures handled?
- What limits apply to execution time, output size, retries, and concurrency?

**Status:** Open

### 4. Permissions and security boundaries

- How are permissions declared, granted, reviewed, and revoked?
- Are permissions scoped to an integration, individual tools, conversations, or sessions?
- How are secrets and credentials stored and exposed to integrations?
- What filesystem, network, process, and environment access is allowed?
- What isolation is required for first-party and third-party code?
- How are untrusted tool descriptions and results handled?

**Status:** Open

### 5. Discovery, installation, and lifecycle

- Where do plugins come from?
- Is there a built-in catalog, user-supplied package, local configuration, third-party source, or some combination?
- What do add/download, enable, disable, update, and remove mean at the global level?
- How are versions, compatibility, dependencies, and failures represented?
- Should components be available immediately or require an application restart?

**Status:** Open

### 6. User experience

- How does the user browse and add/download plugins in Toolbox?
- What global settings are exposed for each plugin and its components?
- How are global chat-use and agent-use settings represented?
- How does the existing chat Tools button show and activate/deactivate tools for the current conversation?
- Does chat activation expose all eligible tools in a plugin, or can the user select individual Tools?
- How are component status, connection status, dependencies, permissions, credentials, and errors shown?
- How does a user inspect and approve a model-requested tool call?
- How are tool calls and results represented in chat and history?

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
| 2026-12-14 | Terminology and packaging | **Toolbox** is the application page/workspace. A **plugin** is an installable package containing Tools, Integrations, or both. | Give the feature a clear user-facing name while retaining a useful name for the package unit. |
| 2026-12-14 | Global management | Users add/download plugins and manage their global settings in Toolbox, including whether they are enabled for chat use and agent use. | Configure plugin availability centrally rather than separately in every conversation. |
| 2026-12-14 | Per-chat activation | The existing chat **Tools** button is the control for activating/deactivating tools in that specific chat. | Keep conversation-level tool selection in the chat interface. |
| 2026-12-14 | Agent behavior | The model's agent-like behavior is the model planning and using available Tools, not a separate agent plugin/tool. | Keep the focus on capabilities the model can use rather than introducing a redundant agent component. |
| 2026-12-14 | Third-party support | Third-party plugins may be supported in the future; the design should allow for them. | Keep the architecture open to external contributions without requiring them for the initial implementation. |

## Change history

- 2026-12-14: Created as a temporary working document for P6 design discussions.
- 2026-12-14: Recorded the agreed plugin/component model and bidirectional dependency principle.
- 2026-12-14: Recorded per-component dependencies and the normal-disable / force-shutdown behavior.
- 2026-12-14: Recorded that the plugin declares component dependencies.
- 2026-12-14: Adopted Toolbox as the user-facing workspace name, with plugins as installable packages; recorded global settings and per-chat activation via the existing Tools button.
