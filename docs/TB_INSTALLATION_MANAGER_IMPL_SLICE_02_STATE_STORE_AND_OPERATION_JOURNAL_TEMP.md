# Installation Manager Implementation Slice 02 — State Store and Operation Journal

**Status:** Implementation in progress. Persistence schema and journal primitives are implemented; focused validation is pending.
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


## 3.5 Repository persistence audit and concrete schema

### Existing persistence conventions

The audit of `PluginRegistry` (`vramd/plugins/registry.py`) and `IntegrationConfigStore` (`vramd/plugins/integration_config.py`) establishes the implementation baseline:

- Both use a dedicated JSON file, explicit schema version, exact top-level fields, bounded file size, duplicate-key rejection, and rejection of non-standard JSON constants.
- Both reject symlinked/non-regular state files, inspect the opened descriptor, use `O_NOFOLLOW` where available, and validate the parent directory as a real directory.
- Both create private parent directories (POSIX `0700`), write private temporary files (POSIX `0600`), flush and fsync the file, atomically replace in the same directory, and best-effort fsync the parent directory.
- Both serialize operations with an instance-local `threading.RLock`. They do not provide cross-process locking. Slice 02 retains this established single-application-process convention; it must not imply multi-process writer safety.
- Their error types expose stable machine-readable `code` values. Corrupt and unsupported state raises an error rather than silently resetting the file.
- The package registry owns package installation facts only. IntegrationConfigStore owns Integration instances, non-secret configuration, credential references, and selections. The credential backend owns secret bytes. None of these authorities is to be copied into the new manager store.

The credential service confirms that secret values belong only in the native OS credential backend. The manager store must contain no credential values. The existing stores duplicate a small amount of persistence plumbing rather than sharing a generic storage framework; Slice 02 should follow their behavior without introducing a broad persistence refactor.

### Store location

Use `default_plugin_registry_path().parent / "installation_manager.json"`. This places manager metadata alongside the existing application-owned plugin registry and Integration settings, not inside package directories, provider runtime directories, or the artifact cache. Allow an explicit path in the store constructor for tests and controlled callers.

### Schema version 1

The exact top-level object is:

```json
{
  "schema_version": 1,
  "providers": [],
  "consumers": [],
  "resources": [],
  "user_intents": [],
  "operations": []
}
```

All collections are sorted deterministically before persistence. Initial bounds: 4 MiB encoded file size; 512 provider installations; 4096 consumer edges; 1024 resources; 1024 user-intent records; 256 journal operations; 256 KiB per operation plan snapshot; and 256 steps per operation. These are storage-integrity bounds, not package/runtime resource limits.

#### Provider installation record

Exact fields:

- `installation_id`: stable opaque manager ID.
- `provider_id`, `provider_version`, `kind`, `scope`, `coexistence`: validated against the manifest provider contract.
- `instances`: nullable; Integration and Service providers persist exact `cardinality` (`single|multiple`) and `sharing` (`shared|dedicated`) policy, while Python runtimes use null.
- `provisioning`: exact `strategy` and nullable `lockfile`; strategy must match provider kind (`package-payload`, `managed-service`, or `python-wheel-set`). Python runtime lock-file references must be safe package-relative JSON paths.
- `location_id`: safe manager-relative identity token, never an arbitrary filesystem path.
- `source`: exact object containing `source_type`, `canonical_source`, `artifact`, `sha256`, and `lock_reference`. Supported source types are `package-payload`, `python-index`, `upstream-release`, `source-archive`, and `application`. Upstream source types require a canonical source, artifact identity, and SHA-256. This store records provenance but does not download or verify artifacts.
- `verification_status`: `pending`, `verified`, `failed`, or `not_required`.
- `lifecycle_state`: `staged`, `installed`, `removing`, or `cleanup_pending`.
- `created_at`, `updated_at`: UTC ISO-8601 timestamps.

#### Consumer edge

Exact fields:

- `edge_id`: stable opaque manager ID.
- `consumer`: exact object containing `plugin_id`, `component_id`, and nullable `instance_id`.
- `requirement_id`, `provider_id`, `provider_installation_id`.
- `resource_id`: nullable stable reference to a configured/shared resource.
- `state`: `staged`, `committed`, or `pending_removal`.

The uniqueness key is the consumer identity plus requirement ID. Multiple distinct consumers may reference the same provider installation/resource. Store removal helpers refuse to remove a provider or resource while consumer edges or dependent records still reference it.

#### Managed resource record

Exact fields:

- `resource_id`, `kind`, nullable `provider_installation_id`.
- `location_id`, nullable `data_location_id`, nullable `config_location_id`: safe location identity tokens, not arbitrary paths.
- `retention_policy`: `retain`, `remove_with_provider`, or `user_choice`.
- `cleanup_state`: `none`, `pending`, or `blocked`.
- `created_at`, `updated_at`.

#### Explicit user intent

Exact fields:

- `resource_id`.
- `start_override`: `automatic`, `start`, or `stop`.
- `retain_data`: boolean.

Derived desired state is not persisted as user intent. A resource's retention policy and explicit user retention choice remain distinguishable.

#### Operation journal record

Exact fields:

- `operation_id`, `operation_type`, `phase`, `plan_version`, `plan_digest`, `plan_snapshot`.
- `steps`: ordered records with exact fields `step_id`, `action`, `resource_ids`, `status`, `result`, and `compensation`.
- `commit_marker`: boolean.
- `pending_work`: records identifying retryable activation/cleanup work.
- `outcome`: nullable bounded diagnostic outcome code.
- `created_at`, `updated_at`.

The plan snapshot is bounded JSON data, not executable instructions. It must reject non-JSON values, non-finite numbers, excessive nesting/size, and secret-bearing field names. Step result/compensation data is similarly bounded and non-secret.

Supported phases: `planned`, `applying`, `compensating`, `committed`, `activation_pending`, `cleanup_pending`, `complete`, `failed`, and `blocked`. The commit marker is false through pre-commit phases and true from `committed` onward (a blocked record may be either pre- or post-commit). Terminal `complete`, `failed`, and `blocked` records are retained only within the bounded journal history; pruning is allowed only for completed operations with no pending work. The plan digest is SHA-256 over canonical UTF-8 JSON (`sort_keys=True`, compact separators, non-ASCII preserved).

### Journal transition table

- `planned -> applying | blocked | failed`
- `applying -> applying | compensating | committed | blocked | failed`
- `compensating -> compensating | failed | blocked`
- `committed -> activation_pending | cleanup_pending | complete | blocked`
- `activation_pending -> activation_pending | cleanup_pending | complete | blocked`
- `cleanup_pending -> cleanup_pending | complete | blocked`
- `complete`, `failed`, and `blocked` are terminal.

A commit transition must atomically set `commit_marker=true` and publish the provider/consumer/resource mutations supplied in the same store update. No API in this slice performs external side effects. Journal helper methods only persist and validate state transitions.

### Recovery classification

Recovery is a pure read of validated journal records:

- `planned`: `safe_to_resume` because no side-effect step has been started.
- `applying`: `safe_to_compensate`; inspect the persisted step intents/results in a later transaction slice before any compensation is attempted.
- `compensating`: `resume_compensation`.
- `committed`, `activation_pending`, or `cleanup_pending`: `committed_needs_follow_up`.
- `complete`: `complete`.
- `failed` or `blocked`: `manual_or_terminal`.

Classification never executes a step, deletes a path, resumes a process, or mutates a record.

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

1. [x] Inspect and compare existing persistence implementations. The package registry and IntegrationConfigStore conventions are summarized in §3.5.
2. [x] Confirm the application config path. The manager store will live beside the existing plugin registry at `default_plugin_registry_path().parent / installation_manager.json`.
3. [x] Define the schema, record bounds, journal phases, and read-only recovery classification in §3.5.
4. [x] Implement the strict JSON store, record validation, graph-reference integrity, atomic persistence, journal transitions, and read-only recovery classification.
5. [x] Add incremental graph record writes/removal guards; shared provider/resource records cannot be removed while references remain.
6. Add focused tests and run only the relevant store/journal test modules.
7. Record changed files, test commands/results, and any schema decisions in the completion checkpoint.

## 7. Acceptance criteria

- [ ] Existing package registry, IntegrationConfigStore, credential, and runtime state authorities remain unchanged.
- [ ] Provider installations, consumer edges, resource identities/retention intent, and journal entries round-trip through the new store.
- [ ] Strict validation rejects malformed, duplicate, unsafe, oversized, corrupt, and unsupported-version state without silently resetting it.
- [ ] Writes are serialized and atomically replace the state file using established repository conventions.
- [ ] Journal transitions enforce the planned/step/commit/cleanup/complete protocol.
- [ ] Recovery classification is deterministic, read-only, and never deletes unrecorded resources.
- [ ] Focused tests pass and no resolver, provisioning, package transaction, Service lifecycle, or Slice 02 behavior is changed.

## 8. Checkpoint record

### Implementation checkpoint — 2026-12-19

Implemented and committed the persistence layer and focused tests:

- `vramd/plugins/installation_manager_state.py`: versioned strict JSON store, provider/consumer/resource/user-intent records, reference-integrity validation, atomic writes, journal creation/transitions, atomic graph+commit publication, recovery classification, completed-operation pruning, and reference-safe provider/resource removal.
- `vramd/plugins/__init__.py`: exports the new store, error, and default path.
- `tests/test_plugin_installation_manager_state.py`: focused round-trip, validation, corruption, permissions, symlink, atomic-write, shared-reference, journal, commit, and recovery coverage.

Implementation commits include `17294aa` (initial store), `ddde43f` (focused tests), `f616b88` (public exports), and subsequent validation/guard fixes through `77daaa6`.

**User test execution is pending.** Run:

```bash
.venv/bin/python -m pytest -q \
  tests/test_plugin_installation_manager_state.py \
  tests/test_plugin_registry.py \
  tests/test_plugin_integration_config.py
```

No provider resolution, network access, artifact verification/download, runtime provisioning, package transaction, Service lifecycle, or Integration Connections Slice 02 behavior has been added or changed.
