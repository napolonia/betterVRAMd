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

> [Placeholder: plugin packages, Tools, Integrations, components, actions, dependencies, instances, availability, and chat activation.]

## 3. System boundaries and ownership

> [Placeholder: application, Toolbox, plugin runtime, Manager, Scheduler, Worker, API, WebUI, CLI, external services, and persistence.]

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
