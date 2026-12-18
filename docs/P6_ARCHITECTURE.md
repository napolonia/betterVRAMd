# P6 Architecture — Plugin and Tool Execution System

**Status:** Structure created. Sections are intentionally placeholders pending the section-by-section documentation reconciliation.

This document owns the architecture of the application plugin system and the trusted execution path. It defines package, component, runtime, Integration, authorization, sandbox, and model-facing Tool boundaries. User-facing Toolbox behavior is documented separately.

## 1. Purpose and scope

> [Placeholder: consolidate the approved P6 scope, goals, non-goals, and milestone boundaries.]

## 2. Terminology and domain model

> [Placeholder: plugin packages, Tools, Integrations, components, actions, dependencies, and instances.]

## 3. System boundaries and ownership

> [Placeholder: application, plugin runtime, Worker, Scheduler, API, WebUI/CLI, and external services.]

## 4. Package and manifest architecture

> [Placeholder: package format, manifest contract, validation, identity, versioning, installation, update, and removal.]

## 5. Component and dependency model

> [Placeholder: component inventory, dependency resolution, readiness, lifecycle, and shared dependencies.]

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

## 11. Model residency and resource coordination

> [Placeholder: current non-VRAM Tool behavior, one-awake-worker invariant, and deferred VRAM-intensive Tool coordination.]

## 12. Configuration and persistence

> [Placeholder: authoritative stores, schema/versioning, migrations, secrets, and policy persistence.]

## 13. Failure handling and shutdown

> [Placeholder: isolation, readiness failures, cancellation, force termination, recovery, and application shutdown.]

## 14. Security and non-goals

> [Placeholder: explicit trust boundaries, prohibited authority, deferred safeguards, and threat assumptions.]

## 15. Implementation status and open scope

> [Placeholder: reconcile completed capabilities, accepted limitations, deferred work, and outstanding acceptance.]

## 16. Related documents

- [P6 Architecture Addendum](P6_ARCHITECTURE_ADDENDUM.md)
- [Toolbox Architecture](TOOLBOX_ARCHITECTURE.md)
- [Toolbox Design](TOOLBOX_DESIGN.md)
- [Toolbox Implementation](TOOLBOX_IMPLEMENTATION.md)
- [Roadmap](ROADMAP.md)
