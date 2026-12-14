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

_No decisions recorded yet._

## Open design topics

### 1. Goals and scope

- What problem should P6 solve for the user?
- Is the first goal connecting betterVRAMd to external services, giving models local capabilities, or both?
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

- Where do integrations come from?
- Is there a trusted catalog, user-supplied manifest, local configuration, or some combination?
- What do add, enable, disable, update, remove, and uninstall mean?
- How are versions, compatibility, dependencies, and failures represented?
- Should integrations be available immediately or require an application restart?

**Status:** Open

### 6. User experience

- What belongs in Discover / Add, Registry, and Manage / Activate?
- How are connection status, permissions, credentials, and errors shown?
- How does a user inspect and approve a model-requested tool call?
- How are tool calls and results represented in chat and history?
- What configuration belongs in Settings versus the Tools / Plugins workspace?

**Status:** Open

### 7. API, configuration, and persistence

- Which entities need persistent records?
- What API operations are required?
- How are credentials kept separate from ordinary configuration and logs?
- What happens to conversations and history if an integration is removed?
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

Use this format for each agreed decision:

| Date | Topic | Decision | Reason / consequence |
|---|---|---|---|
| — | — | No decisions recorded | — |

## Change history

- 2026-12-14: Created as a temporary working document for P6 design discussions.
