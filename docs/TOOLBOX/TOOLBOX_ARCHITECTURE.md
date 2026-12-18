# Toolbox Architecture

**Status:** Structure only. Content will be reconciled one section at a time from the temporary P6 design, architecture addendum, implementation slices, and acceptance records. Those sources remain authoritative until each section is reconciled.

This is the single permanent architecture document for the Toolbox subsystem and its plugin/Tool execution architecture. It includes the Worker-owned model-turn boundary because that design is an integration contract of Toolbox, not a separate P6 architecture document. Toolbox remains application-owned and is not part of the model Worker.

## 1. Purpose, scope, and product boundary

> [Placeholder: Toolbox responsibilities, non-responsibilities, P6 scope, goals, non-goals, and milestone boundaries.]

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
