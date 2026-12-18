# P6 Architecture Addendum — Worker-Owned Model Turn

**Status:** Structure created. The approved Worker-owned turn design and implementation evidence will be migrated section by section from the temporary addendum and slice records.

This addendum records the model-turn ownership architecture that extends the core P6 plugin and Tool execution architecture. It does not redefine the Toolbox as part of the Worker: Toolbox remains a separate application-owned execution service.

## 1. Purpose and relationship to P6 Architecture

> [Placeholder: define the addendum's scope and relationship to the core architecture.]

## 2. Core decision: Worker-owned logical model turn

> [Placeholder: consolidate the accepted ownership decision and rationale.]

## 3. Component responsibilities

### Manager

> [Placeholder.]

### Scheduler

> [Placeholder.]

### Worker

> [Placeholder.]

### Toolbox

> [Placeholder: cross-reference Toolbox architecture; describe only the Worker-facing execution boundary.]

### API and client boundary

> [Placeholder.]

## 4. End-to-end request and Tool flow

> [Placeholder: request dispatch, inference rounds, Tool calls, approvals, results, continuation, and completion.]

## 5. IPC and event contracts

> [Placeholder: correlated Worker-to-application events and commands.]

## 6. Sleep/Wake and queue ownership

> [Placeholder: Scheduler decisions, Worker execution, readiness, queue draining, and shutdown.]

## 7. Error, approval, and interruption semantics

> [Placeholder.]

## 8. Validation and acceptance evidence

> [Placeholder: migrate the Section E plan/results into durable, concise acceptance evidence.]

## 9. Known compatibility limits and deferred work

> [Placeholder.]

## 10. Related documents

- [P6 Architecture](P6_ARCHITECTURE.md)
- [Toolbox Architecture](TOOLBOX_ARCHITECTURE.md)
- [Toolbox Implementation](TOOLBOX_IMPLEMENTATION.md)
- [Roadmap](ROADMAP.md)
