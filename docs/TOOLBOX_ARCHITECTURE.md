# Toolbox Architecture

**Status:** Structure created. This document will become the permanent architectural authority for Toolbox as an independent application subsystem.

Toolbox is the user-facing workspace and application subsystem for discovering, installing, configuring, and managing plugin packages and their Tools and Integrations. It is not synonymous with the plugin runtime and is not owned by the model Worker.

## 1. Purpose, scope, and product boundary

> [Placeholder: Toolbox responsibilities, non-responsibilities, and relationship to the wider application.]

## 2. Domain model

> [Placeholder: packages, Tools, Integrations, components, dependencies, instances, availability, and chat activation.]

## 3. Subsystem boundaries and ownership

> [Placeholder: Toolbox services, plugin runtime, Manager, Scheduler, Worker, API, WebUI, CLI, and persistence.]

## 4. User and application workflows

> [Placeholder: discovery, add/install, configure, enable/disable, start/stop, update, uninstall, and recovery.]

## 5. Manage subsystem

> [Placeholder: package-level lifecycle and component-level visibility/readiness.]

## 6. Settings subsystem

> [Placeholder: global settings, per-Tool settings, auto-start, availability, and persistence.]

## 7. Startup orchestration and runtime readiness

> [Placeholder: startup policy, component auto-start, dependency readiness, isolation, and failure handling.]

## 8. Chat integration boundary

> [Placeholder: global Tool availability versus per-conversation activation, configuration, approvals, and activity.]

## 9. API and persistence contracts

> [Placeholder: Toolbox endpoints, authoritative stores, schemas, migrations, and event records.]

## 10. Security and lifecycle constraints

> [Placeholder: package trust, permissions, credential boundaries, process isolation, cancellation, and shutdown.]

## 11. Current implementation and deferred capabilities

> [Placeholder: distinguish implemented, accepted, incomplete, and deferred behavior.]

## 12. Related documents

- [P6 Architecture](P6_ARCHITECTURE.md)
- [P6 Architecture Addendum](P6_ARCHITECTURE_ADDENDUM.md)
- [Toolbox Design](TOOLBOX_DESIGN.md)
- [Toolbox Implementation](TOOLBOX_IMPLEMENTATION.md)
- [Roadmap](ROADMAP.md)
