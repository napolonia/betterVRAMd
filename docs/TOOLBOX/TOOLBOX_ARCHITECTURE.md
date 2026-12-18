# Toolbox Architecture

**Status:** Structure only. Content will be reconciled one section at a time from the temporary P6 design, architecture addendum, implementation slices, and acceptance records. Those sources remain authoritative until each section is reconciled.

This is the single permanent architecture document for the Toolbox subsystem and its plugin/Tool execution architecture. It includes the Worker-owned model-turn boundary because that design is an integration contract of Toolbox, not a separate P6 architecture document. Toolbox remains application-owned and is not part of the model Worker.

## 1. Purpose, scope, and product boundary

### Purpose

Toolbox is the application feature and subsystem through which users discover, add, configure, and manage installable plugins and the capabilities those packages provide. It combines a user-facing workspace with application-owned services for package management, component lifecycle, Integration configuration, credentials, and global availability.

A plugin is an installable package that may provide **Tools**, **Integrations**, or both. A Tool is an executable capability that can be made available to a model during a conversation. An Integration provides a connection to, or capability from, an external service. These are component types within a package, not mutually exclusive plugin categories.

Toolbox exists to make those capabilities manageable and safely usable by the application. It is not simply a renamed Tools menu, nor is it synonymous with the plugin process/runtime that hosts executable components.

### Scope

The Toolbox subsystem and its architecture cover:

- Discovering, adding, validating, installing, updating, and removing plugin packages.
- Describing and managing the Tools and Integrations declared by each package.
- Managing component-level enablement, dependencies, readiness, lifecycle, and global availability.
- Managing Integration instances, non-secret configuration, and securely scoped credential references.
- Providing the Manage and Settings workspace for package and component administration.
- Providing the application-side execution boundary used when an eligible Tool is invoked, including interaction with the separately defined authorization, approval, and audit flow.
- Exposing globally available Tools to the chat layer, where each conversation explicitly selects which eligible Tools it may use.

Tool and Integration dependencies are declared and resolved at component level. Dependencies may exist in either direction; the architecture must not assume that Integrations only support Tools or that every component in a package shares the same dependencies. Components remain independently identifiable and manageable even when one depends on another.

### Product and system boundaries

Toolbox is application-owned and runs separately from the model Worker. It does not own model loading, inference, the logical model turn, or model-result continuation. The Worker owns inference rounds and remains in the same logical turn while Tool results are pending or being returned. The Scheduler owns queue dispatch and the decision about when a Worker should Sleep or receive more work; the Worker performs the instructed model lifecycle operation.

The surrounding application has distinct responsibilities that must not be collapsed into the Toolbox UI or plugin runtime:

- The **inference protocol layer** adapts a supported backend/model/template Tool-call format to the application's common structured Tool-call contract. It does not authorize or execute actions.
- The **application orchestration layer** creates the request-scoped Tool catalogue, validates model-returned calls, enforces current availability and policy, coordinates approvals, records Tool events, dispatches execution, and manages the bounded model/Tool continuation contract. For native inference, the Worker owns the logical turn and the application/API transports Tool requests, outcomes, and approval decisions.
- The **client layer** lets users select Tools for a conversation and presents activity and approval state. It does not parse model output or execute Tools.

Global availability is separate from per-chat activation, and both are separate from action authorization. A Tool must be installed, globally enabled, dependency-ready, permitted by current policy, and explicitly selected for the conversation before it can be offered for use. Selection does not itself authorize every action that Tool exposes. Conversation-specific choices and approvals must not silently change global settings or grant access to other conversations.

### Milestone boundary

The P6 first milestone is centered on user-managed, permissioned Tool use in chat through the complete package-to-execution-to-model-result path. It includes the plugin foundation, Toolbox Manage and Settings, the Worker-owned model-turn integration, and the initial useful Tool/Integration capabilities and acceptance needed to prove that path. The current repository has implemented and user-accepted the tested native Worker path and core Manage/Settings foundation, but the broader first-milestone scope is not yet complete. In particular, Integration/MCP connection infrastructure, the initial Web Search and workspace-restricted read-only Files capabilities, persistent sandbox controls and platform enforcement acceptance, operation cancellation/Force Quit, full CLI interaction parity, and VRAM-intensive Tool resource coordination remain open.

The current milestone focuses on chat-based Tool use. Agent-specific availability and permissions are not part of this scope; an agent created from a chat must not exceed the capabilities and permissions granted by that parent chat. Future third-party plugins must remain possible in the architecture, but that does not imply that an unrestricted third-party ecosystem or every future distribution mechanism is already delivered.

This section defines the product and subsystem boundary. Detailed package, execution, authorization, Worker, Scheduler, security, and implementation contracts are specified in the following sections.

## 2. Terminology and domain model

The terms in this section describe distinct domain objects and states. They must not be used interchangeably: in particular, a plugin is a package, a Tool or Integration is a component provided by that package, an action is an operation exposed by a Tool, and an Integration instance is a configured use of an Integration component.

### Plugin package

A **plugin** is an installable, versioned package managed by Toolbox. Its package metadata identifies the plugin and declares the components it provides. A package may provide Tools, Integrations, or both. The package is the unit of distribution and installation; it is not itself a Tool, Integration, or running process.

The architecture must allow packages from trusted built-in sources and, in a future supported distribution model, third parties. That extensibility does not imply that arbitrary third-party packages are currently supported or trusted.

### Component

A **component** is an independently identifiable capability declared by a plugin package. The two component types are **Tool** and **Integration**. Components have their own identity, enablement, dependency requirements, readiness, and lifecycle state, even when they are distributed together in one package.

A package's components must not be treated as one indivisible enablement or dependency unit. A component may have no dependencies or may depend on one or more other components, including components of the other type. The package declares these relationships; users do not manually construct the functional dependency graph.

### Tool

A **Tool** is a component that exposes executable capabilities to the application and, when eligible and selected, to a model during a conversation. A Tool is the model-facing capability boundary, not the package that contains it and not necessarily the process that executes it.

A Tool defines one or more **actions**. The application exposes only the eligible Tool definitions in the trusted catalogue for a particular inference request. The model can request an action through the supported structured Tool-call protocol, but the request is untrusted and does not itself grant permission to execute it.

### Action

An **action** is a named operation exposed by a Tool. Each action has a defined input contract and result/error contract, with validation and applicable execution limits. Authorization and approval are evaluated at the action level, rather than assuming that enabling or selecting a Tool automatically authorizes everything it can do.

A Tool may expose actions with materially different effects and risk. For example, a Files Tool could expose separate read, write, and delete actions, each subject to its own policy. The model-facing function name and arguments identify a requested operation; they are not executable authority and must be resolved against the trusted catalogue belonging to the current request.

### Integration

An **Integration** is a component that provides a connection to, or capability from, an external service or system. It may supply functionality used by a Tool, or depend on another component itself. The architecture must not impose a one-way rule that Integrations can only be dependencies of Tools.

An Integration component describes the integration capability and its requirements. It is distinct from any particular configured account, endpoint, workspace, or connection.

### Integration instance

An **Integration instance** is a configured, identifiable use of an Integration component. An instance holds the non-secret configuration and securely scoped references to credentials needed for that configured connection. Secret values are managed through the credential boundary and must not be treated as ordinary configuration.

A component may support multiple instances where its contract permits them. Instance configuration and lifecycle must remain distinguishable from the package's installation state and the component's global enablement. Exact instance cardinality and configuration schemas belong to the Integration contract, not to this glossary.

### Dependency

A **dependency** is a declared requirement from one component to another component or supported runtime capability. Dependencies are declared per component by the plugin package, can point between either component type, and are evaluated independently for each dependent component.

A dependency affects whether its dependent component can become ready and available. It does not automatically disable unrelated components in the same package. A Tool with a missing, disabled, or unready required Integration is unavailable; another Tool in that package with no such dependency can remain usable.

### Installation, enablement, readiness, and runtime state

These are separate lifecycle concepts:

- **Installed** means the package is present and registered with Toolbox.
- **Enabled** means the relevant package or component is permitted by global configuration to participate in its configured role. Component-level enablement is authoritative for component availability.
- **Initialized** means application startup/preflight and component initialization have completed sufficiently to establish its operational state.
- **Running** means a required managed runtime process is currently active. Not every component requires a separate process.
- **Dependency-ready** means all declared requirements for that component are currently satisfied.
- **Ready** means the component has passed the applicable initialization and operational checks and can perform its role.
- **Available** means the component is currently eligible for the relevant use after considering installation, enablement, readiness, dependencies, and applicable policy.

A running process alone does not make a Tool available. These states must be represented and reported distinctly; a failure in one component must not make unrelated ready components unavailable.

### Global availability and chat activation

**Global availability** is the application-wide eligibility boundary. It determines which installed Tools may be offered for use, subject to current readiness, dependencies, and policy. Installing or globally enabling a Tool makes it eligible for selection in new and existing chats; it does not automatically activate it in any conversation.

**Chat activation** is the explicit per-conversation selection of one or more globally available Tools through that chat's Tools control. Each conversation maintains its own selection. This selection is evaluated against the current live catalogue, not a frozen inventory from the time the conversation was created. Newly installed or enabled Tools can therefore become selectable in existing chats, while globally disabled, removed, unavailable, or prohibited Tools cannot remain executable merely because they were previously selected.

Per-chat settings may override supported global defaults for that conversation only. Changing a chat selection or override must not change global Toolbox settings or another conversation.

### Authorization and approval

**Authorization** determines whether a particular action may execute in its current context. It is separate from global Tool availability and chat activation: a Tool can be available and selected while a requested action still requires authorization or user approval.

An **approval** is a user decision for a specific requested action, with an explicit scope such as one invocation or a remembered grant limited to the current chat (or, when supported in a separately configured agent context, that agent). Approval is not global by default and must not spread to other conversations. Remembered approvals must be reviewable and revocable.

### Request-scoped Tool catalogue

A **request-scoped Tool catalogue** is the trusted set of Tool and action definitions constructed by the application for one inference request. It contains only Tools selected for that chat and currently eligible under global availability, dependency readiness, and policy. The client cannot supply or replace these executable definitions.

The catalogue is the resolution boundary for structured model Tool calls. A returned call must be validated and resolved against the exact catalogue snapshot used for that request; ordinary assistant text or JSON-looking content is not a Tool call. The inference adapter translates protocol formats, while application orchestration remains responsible for authorization and dispatch.

These definitions establish the domain vocabulary. Package schemas, component manifests, dependency resolution, Integration instance contracts, action schemas, lifecycle transitions, and authorization mechanics are specified in their respective sections.

## 3. System boundaries and ownership

The architecture separates package and component management, model inference, request orchestration, execution, transport, and presentation. These responsibilities cooperate through explicit contracts; none of the client, model, or plugin runtime boundaries may silently assume another layer's authority.

### Application boundary

The **betterVRAMd application** is the coordinating authority. It receives user requests, manages model Workers and scheduling, owns Toolbox configuration and package/component lifecycle, constructs trusted Tool catalogues, enforces availability and action policy, coordinates approvals, persists conversation and Tool activity, and exposes the supported API/client interfaces.

Application ownership does not mean every responsibility belongs in one Manager or API module. The boundaries below are logical contracts and should remain distinct even if implementation modules are reorganized.

### Toolbox and plugin runtime

**Toolbox** is the application-owned subsystem for package discovery and lifecycle, component inventory and lifecycle, Integration instances, configuration and credential references, global availability, and trusted Tool execution dispatch.

The **plugin runtime/host** is the controlled execution environment for plugin-provided code or processes. It starts, communicates with, monitors, and stops managed plugin components according to application policy. It is not the Toolbox itself and does not own application policy, model state, conversation state, or user approvals.

The plugin runtime receives only the operation and bounded context authorized for that invocation. It returns a bounded result or a defined failure. It cannot alter the trusted catalogue, grant itself permissions, make global availability decisions, approve its own actions, or directly control model loading and Sleep/Wake. External services are reached through configured Integration boundaries and their credential/policy controls, not through an implicit grant of unrestricted application authority.

### Manager

The **Manager** is the application-facing entry point for work and explicit model-management coordination. It receives user messages from WebUI, CLI, or another supported interface, applies application-level coordination, and submits inference work to the Scheduler.

The Manager does not own the iterative inference/Tool-call loop and does not independently decide when a Worker should Sleep after ordinary queued work. Explicit user-directed model Sleep/Wake, application shutdown coordination, and failure/recovery coordination remain Manager/application responsibilities; the model-owning Worker performs the actual model lifecycle operation.

### Scheduler

The **Scheduler** owns request queueing, admission/dispatch decisions, Worker selection, and sequencing of work for each Worker. It tracks logical-turn completion and determines whether more work remains for that Worker.

After a complete logical turn, the Scheduler checks queued and active work. It dispatches subsequent work when work remains and requests Sleep only when the Worker is drained. A Tool call, Tool execution, or pending approval is an intermediate state within the same logical turn, not a reason to mark the turn complete or automatically Sleep the Worker.

The Scheduler owns the automatic post-work Sleep decision. It does not execute the model lifecycle operation itself; the Worker does.

### Model Worker

The **Worker** is the process that owns a loaded model and its inference lifecycle. It owns the complete logical model turn: inference rounds, streaming, structured Tool-call handoff, waiting for approval outcomes, receiving Tool results or failures, and continuing inference until a final answer or another defined terminal state.

The Worker requests Tool execution through the separate application-owned Toolbox boundary. It does not execute plugin code itself, authorize actions, or let model output bypass application validation and policy. The Worker reports logical-turn completion to the Scheduler and performs actual model Sleep/Wake operations when instructed by the Scheduler or coordinated application management.

A Tool result, including a Tool-level failure or denial outcome, is returned to the Worker for the model to process. A Tool failure does not by itself mean the inference turn has failed.

### Inference protocol adapter

The **inference protocol layer** is the adapter boundary between a backend/model/template's native structured Tool-call format and betterVRAMd's common internal Tool-call representation. It handles protocol-specific formatting, extraction, correlation, and Tool-result continuation representation.

The adapter does not own the trusted Tool catalogue, package/component lifecycle, authorization, approval, execution, or conversation policy. It must not infer executable calls from ordinary prose, fenced code, or JSON-looking assistant text. A backend/model/template combination without a verified supported protocol must fail clearly or run without Tool support.

### API and transport boundary

The **API/transport layer** carries user submissions, Worker streaming events, Tool activity, approval requests and decisions, and Tool outcomes between application services and clients. It provides correlation and delivery but does not become the owner of the logical model turn or implement a second Tool orchestration loop.

For native Worker inference, the API transports the Worker-owned turn's Tool requests and outcomes through the application execution/approval path. It must preserve event and request identity so the Worker can resume the correct pending operation.

### WebUI and CLI clients

The **WebUI** and **CLI** are presentation and interaction clients. They submit user messages, expose per-chat Tool selection and supported configuration, display streaming output and durable Tool activity, and relay user approval or operation-control decisions.

Clients do not define or replace trusted Tool schemas, parse model output into executable calls, resolve plugin identities, authorize actions, or dispatch plugin execution. Both clients use the same application-owned catalogue, orchestration, authorization, persistence, and invocation path. Differences in presentation or interaction capabilities do not create different security or execution semantics.

Full CLI Tool approval/activity interaction parity remains open implementation scope; the shared application boundary is nevertheless the architectural requirement.

### External services and persistence

**External services** are systems reached through configured Integrations. They remain outside the application's trust boundary. Network access, credentials, endpoint selection, and returned data are mediated by the Integration and application policy; a service response is untrusted input and does not acquire application authority.

**Persistence** is application-owned. It stores the authoritative package/registry and component configuration, Integration instance configuration and credential references, global and per-chat Tool settings, scoped authorization decisions, conversation state, and durable Tool lifecycle events as applicable. Secret material is handled by the dedicated credential mechanism rather than ordinary configuration or conversation records. Plugin processes and clients are not authoritative stores and cannot rewrite persisted policy or event history.

### Ownership invariants

- Toolbox and the plugin runtime are separate from the model Worker.
- The Worker owns the full logical inference turn; a Tool round-trip does not transfer turn ownership to the API or client.
- The Scheduler owns queue dispatch and automatic post-turn Sleep decisions; the Worker performs Sleep/Wake.
- The application owns Tool catalogue construction, authorization, approval coordination, invocation policy, and durable event records.
- The inference adapter owns protocol translation only; it neither authorizes nor executes.
- WebUI and CLI share the same trusted application path and cannot elevate access through client-supplied definitions or state.
- Plugins, external services, and model-generated Tool requests are untrusted with respect to application authority.

## 4. Package and manifest architecture

> [Placeholder: package format, manifest contract, validation, identity, versioning, installation, update, and removal.]

## 5. Components, dependencies, and lifecycle

> [Placeholder: component inventory, dependency resolution, readiness, lifecycle, shared dependencies, and failure isolation.]

## 6. Integration architecture

> [Placeholder: built-in, direct HTTP/API, and MCP adapter boundaries; Integration instances, configuration, credentials, and lifecycle.]

## 7. Tool definition and invocation contract

> [Placeholder: trusted Tool catalogue, action schemas, arguments/results, invocation bounds, and error semantics.]

## 8. Authorization, approvals, and audit events

> [Placeholder: global availability, chat activation, scoped grants, approval flow, durable events, and correlation.]

## 9. Plugin process and sandbox architecture

> [Placeholder: process protocol, host lifecycle, platform enforcement, filesystem/network/resource policy, and credential isolation.]

## 10. Model-facing Tool protocol

> [Placeholder: structured Tool calls, catalogue delivery, parsing boundary, validation, dispatch, and continuation.]

## 11. Worker-owned model turn

> [Placeholder: accepted ownership decision, turn lifecycle, inference rounds, Tool calls, approvals, results, continuation, and completion.]

### 11.1 Manager responsibilities

> [Placeholder.]

### 11.2 Scheduler responsibilities

> [Placeholder: queue ownership, admission, Sleep/Wake decisions, readiness, and request sequencing.]

### 11.3 Worker responsibilities

> [Placeholder: logical-turn execution, inference state, correlated events, and Worker/application protocol.]

### 11.4 Toolbox responsibilities during a model turn

> [Placeholder: independent Tool execution service and Worker-facing boundary.]

### 11.5 API and client transport

> [Placeholder: event and approval transport without taking ownership of the logical turn.]

## 12. Sleep/Wake, model residency, and resource coordination

> [Placeholder: one-awake-worker invariant, retained workers, readiness gates, and deferred VRAM-intensive Tool coordination.]

## 13. Configuration, credentials, and persistence

> [Placeholder: authoritative stores, schema/versioning, migrations, secrets, and policy persistence.]

## 14. Failure handling, interruption, cancellation, and shutdown

> [Placeholder: isolation, readiness failures, approval interruption, cancellation, force termination, recovery, and application shutdown.]

## 15. Security and non-goals

> [Placeholder: trust boundaries, prohibited authority, platform limitations, deferred safeguards, and threat assumptions.]

## 16. Current implementation status and open scope

> [Placeholder: distinguish implemented, accepted, incomplete, deferred, and not-yet-validated behavior.]

## 17. Related documents

- [Toolbox Design](TOOLBOX_DESIGN.md)
- [Toolbox Implementation](TOOLBOX_IMPLEMENTATION.md)
- [Main application architecture](../ARCHITECTURE.md)
- [Roadmap](../ROADMAP.md)
