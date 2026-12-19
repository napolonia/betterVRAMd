# Installation Manager Implementation Slice 02 — State Store and Operation Journal

**Status:** Ready for implementation.
**Parent design:** [Accepted shared dependency design](TB_INSTALLATION_MANAGER_SLICE_01_SHARED_DEPENDENCY_DESIGN_TEMP.md), especially “Installation state persistence and crash recovery” and “Persistence and transaction boundary recommendation”.
**Permanent architecture:** [Toolbox Architecture, Section 17](TOOLBOX/TOOLBOX_ARCHITECTURE.md).
**Branch:** `vmm-sleep-wake`.

## 1. Objective

Introduce the durable, manager-owned state boundary required to record shared provider installations, consumer ownership, managed resource identities, retention intent, and recoverable mutating operations.

This slice establishes persistence and journal mechanics only. It does not resolve dependencies, download or provision artifacts, mutate package installations, start/stop Services, or migrate existing user state.

## 2. Scope

### In scope

- Audit the existing installed-package registry, IntegrationConfigStore, credential storage, Service/runtime state, and their JSON persistence conventions.
- Define and implement a dedicated, versioned Installation Manager state store using the repository's established strict JSON and atomic-write patterns.
- Persist provider installation records, provenance/verification metadata, consumer edges, resource identities, retention pins/user intent, and operation journal records.
- Add strict schema validation, bounded input/record counts, duplicate-key rejection, safe identity/path validation, and corruption/unsupported-version behavior.
- Add deterministic atomic writes under a store lock, same-directory temporary files, flush/fsync, atomic replacement, and best-effort directory fsync consistent with existing stores.
- Implement journal state transitions and recovery classification for interrupted operations, without performing provider/package/runtime side effects.
- Add focused round-trip, malformed/corrupt state, migration/version, atomic-write failure, journal transition, and restart-recovery tests.
- Keep secrets, package registry entries, Integration configuration/selections, and transient process health in their existing authoritative stores.

### Out of scope

- Provider candidate discovery, dependency graph resolution, version conflict decisions, or install/uninstall preview plans.
- Network access, artifact downloads, SHA-256 verification, cache management, wheel installation, or runtime provisioning.
- Package install/update/uninstall orchestration or cross-store transaction execution.
- Integration instance ownership/lease changes, Managed Service lifecycle changes, or Auto-start reconciliation.
- Automatic migration of existing package installations or Integration instance records.
- Web Search/SearXNG migration and changes to Integration Connections Slice 02.
- SQLite or a database migration. The first implementation should use a dedicated JSON store unless repository inspection reveals a concrete blocker and the user approves a scope change.

## 3. Authoritative state contract

The Installation Manager store is authoritative only for manager-owned shared dependency state.

### 3.1 Provider installation records

Persist the stable identity and lifecycle metadata needed to distinguish multiple installed provider instances, including:

- Provider ID and provider version.
- Stable installation ID.
- Provider kind and scope.
- Managed location identity, not an arbitrary executable path.
- Source/provenance and immutable artifact/lock reference.
- Verification status and lifecycle state.
- Creation/update metadata needed for deterministic reconciliation.

Do not store artifact bytes, wheel contents, credentials, or live process health.

### 3.2 Consumer edges

Persist committed relationships from a consuming component or configured instance to the selected provider installation/configured resource. Each edge must retain:

- Stable consumer identity.
- Requirement ID from the declaring component.
- Provider identity and selected installation/resource identity.
- Binding/relationship state sufficient to distinguish committed from staged or pending removal.

The state model must permit multiple consumers to reference one compatible provider installation. Do not infer consumers by scanning package directories at runtime.

### 3.3 Resource records and retention intent

Persist stable identities for manager-owned Service/runtime resources and their associated data/config locations, including retention policy, user retention pins, and pending-cleanup state.

Keep explicit user intent separate from derived desired state. Do not duplicate Integration configuration or credentials. Do not infer consent to delete persistent Service data from package uninstall.

### 3.4 Operation journal

Each mutating operation record must be able to represent:

- Stable operation ID and operation type.
- Immutable plan identity/version or canonical plan snapshot reference.
- Current phase and intended next step.
- Deterministic staged resource identities.
- Completed/observed steps and compensation metadata.
- Logical commit marker.
- Activation/cleanup-pending work and final outcome.

The journal must be durable before any future slice performs an external side effect. In this slice, exercise journal transitions with synthetic operations only.

## 4. Persistence and recovery rules

- Use an explicit schema version and exact/known fields.
- Reject duplicate JSON keys, non-standard constants, malformed identities, unsafe paths, oversized files, and excessive record counts.
- Reject symlinked/non-regular state files and unsafe parent directories, following existing store conventions.
- Serialize writes under a store lock.
- Write a same-directory temporary file, flush/fsync, and atomically replace the state file. Directory fsync is best-effort after replacement.
- Keep manager state separate from artifact cache and provider runtime directories.
- Unknown future schemas or corrupt state must prevent mutating operations and surface a recoverable error. Never silently reset or reconstruct an empty graph.
- Provide an explicit, validated migration path with backup if a prior manager schema exists. No automatic migration of unrelated package/Integration stores in this slice.
- Bound journal growth. Completed records may be pruned only after cleanup is complete; retain a small bounded history of final outcomes.
- On restart, classify journal entries as safe to resume, safe to compensate, committed-but-needs-activation/cleanup, or blocked for manual/recovery handling. Do not delete an unrecorded directory or infer that an unrecorded resource is owned by the manager.

## 5. Journal protocol

The store must support the following durable protocol for later transaction slices:

1. Persist an operation in `planned` state with its immutable plan identity and the exact resources it may change.
2. Before each external side effect, persist the intended step and deterministic resource identity.
3. After the side effect, persist the observed result/completion.
4. Keep newly created resources staged and invisible to the committed provider graph.
5. Commit provider records and consumer edges together in one atomic state-store replacement, marking the operation committed in that same replacement.
6. Perform activation and cleanup idempotently after commit; persist pending work when it cannot complete.
7. Mark complete only when required work has completed or is explicitly represented as safely retryable pending work.

This slice implements the data model, persistence operations, transition validation, and recovery classification. It must not pretend that multiple independent stores share one atomic transaction.

## 6. Implementation approach

1. Inspect and compare existing persistence implementations before designing new abstractions. Reuse conventions where appropriate; do not blindly copy unrelated domain models.
2. Identify the existing application state/config directory resolution and test fixtures used by current stores.
3. Propose the minimal state schema and journal transition table in this document before coding.
4. Implement the store with strict parse/validate and atomic save semantics.
5. Implement journal transition helpers that reject invalid state changes and preserve deterministic operation history.
6. Implement restart recovery classification as a pure/read-only operation. No automatic cleanup or provider/package mutation in this slice.
7. Add focused tests and run only the relevant store/journal test modules.
8. Record changed files, test commands/results, and any schema decisions in the completion checkpoint.

## 7. Acceptance criteria

- [ ] Existing package registry, IntegrationConfigStore, credential, and runtime state authorities remain unchanged.
- [ ] Provider installations, consumer edges, resource identities/retention intent, and journal entries round-trip through the new store.
- [ ] Strict validation rejects malformed, duplicate, unsafe, oversized, corrupt, and unsupported-version state without silently resetting it.
- [ ] Writes are serialized and atomically replace the state file using established repository conventions.
- [ ] Journal transitions enforce the planned/step/commit/cleanup/complete protocol.
- [ ] Recovery classification is deterministic, read-only, and never deletes unrecorded resources.
- [ ] Focused tests pass and no resolver, provisioning, package transaction, Service lifecycle, or Slice 02 behavior is changed.

## 8. Checkpoint record

Implementation and user validation results will be recorded here.
