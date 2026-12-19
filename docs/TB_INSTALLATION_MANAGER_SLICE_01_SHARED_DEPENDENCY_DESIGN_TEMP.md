# Toolbox — Slice 03: Installation Manager and Shared Dependency Architecture (Temporary)

**Status:** Accepted design. Approved for staged implementation on 2026-12-19.
**Parent:** [Toolbox Architecture](TOOLBOX/TOOLBOX_ARCHITECTURE.md)
**Related work:** [Integration Connections](TB_INTEGRATION_CONNECTIONS_TEMP.md), [Slice 02 — Integration Subprocess Launch](TB_INTEGRATION_CONNECTIONS_SLICE_02_INTEGRATION_SUBPROCESS_LAUNCH_TEMP.md)
**Branch:** `vmm-sleep-wake`

## 1. Objective

Design the general Toolbox installation system before continuing the Web Search/SearXNG vertical integration.

The current package installer is primarily an archive validator, extractor, and atomic package publisher. That remains useful, but it is not sufficient for Tools whose operation depends on third-party runtimes, reusable Integrations, local backend Services, or shared libraries.

This slice defines an application-owned **Installation Manager** that can plan, provision, update, and remove package components and their dependencies. It must support multiple Tools sharing the same Integration implementation or configured Integration instance, and multiple Integrations sharing backend Services or runtime dependencies.

This is a design slice only. Do not implement the manager, change manifest schemas, or alter Slice 02 while this design is being developed.

## 2. Foundational decisions

The design must preserve these distinctions:

1. **Tool** — a model-facing capability made available to chat.
2. **Integration** — a reusable connection implementation, such as an MCP server or direct API adapter.
3. **Service** — a locally managed backend process or infrastructure dependency.
4. **Runtime dependency** — a library, language runtime, binary, source distribution/build output, or other prerequisite required by a component.
5. **Installation Manager** — the application-owned coordinator that plans and provisions the above.
6. **Package** — the distributable unit containing our authored code, manifests, configuration templates, and references to external dependencies.

A package is not required to contain third-party binaries, source trees, wheels, or other third-party payloads. It must contain enough declarative information to identify and provision the required external software reproducibly. Include actual files when they are authored/owned by us or are otherwise deliberately part of our distributable payload.

Third-party dependencies may be downloaded, installed, built, or configured during an explicit installation/update operation. Their provisioning must be performed by supported application-owned strategies, not by executing arbitrary package setup scripts.

The installer must manage shared dependencies centrally. A dependency declared by one package is not automatically private to that package. Multiple installed Tools may consume the same compatible Integration, Service, or runtime dependency.

## 3. Domain and ownership model to define

### 3.1 Package ownership versus runtime ownership

The package that provides an implementation and the Toolbox that owns its installed instance/lifecycle are different concepts.

- A package declares what it provides and what it requires.
- Toolbox resolves the provider, installs/provisions it, records its ownership and consumers, and manages its lifecycle.
- A consumer package must be able to reference an already-installed compatible provider rather than shipping another copy.
- Removing one consumer must not remove a provider still required by another consumer.

The design must state how provider identity, package identity, component identity, and installed-instance identity relate.

### 3.2 Shared provider and dependency identity

Dependencies must not be restricted to component IDs local to the same package.

Define stable identifiers for requirements and providers, with version/range constraints and enough type/capability information to resolve them. The design must cover:

- A dependency resolved to a component delivered by another package.
- A dependency resolved to an already-installed provider.
- A dependency that is available from more than one provider.
- Missing providers and incompatible versions.
- Multiple versions that may coexist versus dependencies that must be singleton.
- Explicit conflict reporting and resolution. Never silently replace or downgrade a provider that other consumers rely on.

Do not assume broad capability-based matching is required for the first implementation. Exact provider identities with version constraints may be the initial supported contract, provided the model does not prevent future capability aliases.

### 3.3 Shared implementation versus configured instance

An Integration implementation and an Integration instance are not the same object.

The design must distinguish:
- The reusable Integration provider/implementation.
- A configured instance containing endpoint, non-secret settings, and credential references.
- The consumer relationship between Tools and one or more eligible instances.

Several Tools may share one configured instance when its configuration and access semantics are compatible. Other Tools may require separate instances of the same implementation. The design must not force either a single global instance or a separate copy per Tool.

Apply the same distinction where useful to managed Services: one Service implementation may support one or multiple configured/runtime instances, depending on its contract.

### 3.4 Runtime dependency scope

Do not assume every dependency belongs in one global Python environment or that every component needs a private copy.

The design must compare and define supported scopes, including:
- Application-managed shared runtimes where compatible.
- Isolated component/provider environments where dependencies conflict or require isolation.
- Shared service processes consumed by multiple Integrations.
- Native libraries and binaries with platform-specific requirements.

Sharing is an explicit compatibility and ownership decision, not an accidental consequence of writing dependencies into a common directory. A component must not import arbitrary dependencies from another component's private environment.

## 4. Installation Manager responsibilities

Design the Installation Manager as a planner and orchestrator, separate from ZIP/archive extraction.

At minimum, define these operations:

1. **Inspect** — validate package metadata and declared dependency/provider requirements without installing anything.
2. **Resolve** — build a dependency graph across installed and proposed packages, identify providers, versions, conflicts, and required operations.
3. **Plan** — produce an understandable install/update/remove plan before mutating the system.
4. **Provision** — obtain and prepare dependencies using supported declarative strategies.
5. **Install** — stage package-owned files and provisioned dependencies, register providers/consumers, then publish the result.
6. **Verify** — check installed files, dependency compatibility, component initialization, and required Service readiness.
7. **Update** — plan impact across all consumers, provision the replacement, switch safely, and preserve the previous working state if the operation fails.
8. **Remove** — remove the requested package/component and release its dependency relationships; only remove shared resources when no remaining consumer or retention rule requires them.
9. **Repair/reconcile** — detect incomplete or orphaned installation state and provide a deterministic recovery path.

The design must define which operations are previewable, which require user confirmation, and how progress/failure is reported to the Toolbox UI.

## 5. Declarative provisioning strategies

Define a finite, extensible set of application-supported provisioning strategies. Candidate strategy families include:

- Python package requirements resolved and installed into a managed runtime.
- Pinned Python source repositories fetched and built using an explicitly supported build path.
- Native libraries or binaries obtained from supported platform sources.
- Managed local Services with generated configuration and application-owned lifecycle.
- Application-provided components or capabilities already present in betterVRAMd.

For each strategy, specify:
- Manifest declaration and stable strategy identifier.
- Source and version pinning requirements.
- Platform/interpreter compatibility.
- Installation target and isolation boundary.
- Build/install execution ownership.
- Integrity/provenance information available to the installer.
- Update and rollback behavior.
- Uninstall and shared-consumer behavior.
- Offline/cache behavior where applicable.

The design must not assume every third-party project can be installed with the same mechanism. It must also avoid turning the manifest into an unrestricted shell-script or arbitrary command execution format. If a dependency cannot be expressed through a supported strategy, installation should report that limitation rather than silently inventing an execution path.

## 6. Shared dependency graph and lifecycle

The dependency graph is global to Toolbox's installed state, not confined to one package archive.

The design must model at least:
- Provider nodes and installed provider instances.
- Consumer nodes and declared dependency edges.
- Version/compatibility constraints.
- Package/provider ownership.
- Configured Integration instances and Service instances where distinct from their implementation.
- Installation state and runtime state separately.
- Enabled consumers and active-use requirements.

Lifecycle rules to define:

- A compatible shared provider is installed once and can satisfy multiple consumers.
- A provider remains installed while any consumer, explicit user retention choice, or Toolbox-owned requirement needs it.
- A shared Service/Integration runtime starts when its enabled consumers and auto-start policy require it, and stops when no active consumer requires it.
- Runtime activity must account for active-use leases/operations, not just a count of enabled dependants.
- Disabling one consumer must not stop a provider still required by another enabled consumer.
- Removing one package releases only that package's dependency edges.
- Uninstalling an unused provider must be an explicit, planned consequence of removal/cleanup, not an accidental side effect.
- A failed provider must affect its dependants without making unrelated components unavailable.

Define how auto-start settings apply to shared resources. A consumer's auto-start preference must not override another consumer's explicit disablement or cause duplicate provider processes.


### 6.1 Uninstall semantics for shared resources

Uninstall must be dependency-aware and must distinguish removing a consumer from removing a provider.

- **Remove a consumer:** remove that package/component's dependency edges and its package-owned files/configuration according to retention rules. Do not recursively uninstall providers merely because this consumer is gone.
- **Reconcile released dependencies:** after removing the consumer edges, identify providers and runtime resources with no remaining consumers, no independent owner, no explicit retention, and no active-use lease. Present their removal as part of the uninstall plan; apply only the resources the plan explicitly identifies.
- **Remove a provider:** if any installed consumer still depends on it, block removal by default and identify the remaining consumers. Offer a plan to remove/reconfigure those consumers only as a separate, explicit user-approved operation. Never silently cascade an uninstall into unrelated packages.
- **Provider ownership:** distinguish the package that originally supplied/installed a provider from its current consumers. Removing the supplying package must not destroy a provider still required elsewhere. The design must define whether provider files are transferred to Toolbox-managed ownership, retained as an independently managed installation, or whether removal of the supplying package is blocked until ownership can be safely resolved.
- **Shared runtime dependencies:** apply the same rules below the component level. Removing one Integration or Service must not remove a library, binary, runtime environment, or shared Service dependency still required by another installed component.
- **Configured instances and processes:** remove only the requested configured instance. Stop a shared process only after its remaining enabled consumers and active-use leases no longer require it. Preserve credentials, user configuration, and persistent Service data according to explicit retention policy.
- **Preview and confirmation:** the uninstall plan must enumerate the requested target, dependency edges to be released, resources that will remain shared, resources eligible for removal, resources whose removal is blocked, and any user data that will be retained or deleted. Destructive removal of shared-provider ownership or persistent data requires explicit confirmation.
- **Failure and recovery:** if package removal succeeds but dependency cleanup fails, record the incomplete cleanup and reconcile it later without making still-shared resources unavailable. If a transaction cannot safely detach the consumer and preserve shared providers, abort before destructive mutation or restore the previous graph and package state.

The design must include concrete cases for: (1) removing one of two Tools sharing an Integration; (2) removing one of two Integrations sharing a Service; (3) removing the package that originally supplied a provider still used by another package; and (4) removing a consumer while a shared runtime has an active-use lease.

## 7. Transaction, update, and recovery model

The existing package installation/update code stages package files and publishes them atomically. Preserve and extend that behavior rather than replacing it without evidence.

The design must define a multi-resource operation model for cases where provisioning requires downloads, environment creation, source builds, configuration generation, or Service preparation before package publication.

Specify:
- Planning and preflight before mutation.
- Staging locations and ownership.
- A durable operation/transaction record sufficient to recover from interruption.
- Commit order for provider/runtime state, package files, registry, and consumer graph.
- Compensation/rollback for each supported provisioning strategy.
- Behavior when rollback itself fails.
- Preservation of user configuration, credentials, and explicitly persistent Service data.
- Update impact analysis when a provider has consumers outside the package being updated.
- Removal behavior when other packages still depend on the target.
- Orphan detection and cleanup without deleting shared or user-retained data.

A successful package archive extraction alone must not be reported as a successful installation if required dependencies are not provisioned and verified.

## 8. Web Search / SearXNG as the design validation case

Use the current Web Search package as a concrete design exercise, not as a reason to hard-code SearXNG behavior into the installer.

The intended dependency shape is:

```text
Web Search Tool
    └── SearXNG MCP Integration
            └── SearXNG Engine Service
                    └── Engine runtime dependencies
```

A second Tool may depend on the same SearXNG MCP Integration or engine Service. Toolbox should resolve the shared provider once when compatible, track both consumers, and preserve it when either Tool/package is removed.

The package should contain:
- Our Web Search Tool implementation.
- Our Integration/Service launch and configuration code.
- Manifest declarations and pinned third-party source/package references.
- Required configuration templates and licensing/reference metadata.

Third-party engine/wrapper source and runtime dependencies should be provisioned by the installer using the declared supported strategies. Do not solve package size or wheel-member issues by increasing archive limits to bundle third-party dependencies.

Use this case to expose gaps in the generic model: source pinning, Python version compatibility, build requirements, transitive dependency resolution, service configuration, endpoint discovery, readiness, and shared-consumer lifecycle.

## 9. Design deliverables

Before implementation begins, this slice must produce:

- [x] A reviewed domain model for package, provider, installed provider instance, component, configured Integration instance, Service instance, dependency, consumer, and runtime lease.
- [x] A manifest-level dependency/provider declaration proposal, including stable cross-package references and version constraints.
- [x] A provider-resolution and conflict policy, including whether/how multiple versions coexist.
- [x] A clear separation between shared implementation, configured instances, and running processes.
- [x] A runtime dependency scope/isolation policy.
- [x] A declarative provisioning strategy contract and initial supported strategy set.
- [x] An Installation Manager operation model and plan representation.
- [x] Shared dependency lifecycle, auto-start, active-use, update, removal, and retention rules.
- [x] Transaction, rollback, crash-recovery, and orphan-reconciliation design.
- [x] A worked Web Search/SearXNG dependency graph showing how a second consumer shares the same provider.
- [x] A list of decisions deferred from the first implementation, with explicit reasons.
- [x] A proposed implementation sequence split into small follow-on slices.

## 10. Explicit non-goals for this slice

- No changes to Slice 02 or its implementation checkpoints.
- No implementation of the Installation Manager or global dependency registry.
- No manifest/schema changes yet.
- No Web Search package rewrite or rebuild yet.
- No arbitrary package install hooks, shell scripts, or unconstrained command execution.
- No broad redesign of the existing plugin process sandbox.
- No automatic migration of existing installed packages until a migration plan is separately designed.
- No requirement to make every conceivable package ecosystem installable in the first version.


## 10.1 Existing implementation audit — checkpoint 1

The following findings are based on the current branch implementation. This is a baseline audit, not an instruction to replace working modules.

### Existing contracts that can be retained

- Manifest validation is strict and side-effect-free. Component dependencies currently use exact `plugin_id` + `component_id` references. This already permits references outside the declaring package at the data-contract level, but does not provide provider/version resolution.
- `ComponentRef` is the current stable installed-component identity. `resolve_components` builds a read-only readiness graph from installed manifests and enabled-component state. It handles missing, disabled, unready, and cyclic dependencies.
- Integration implementations and configured instances are already distinct. `IntegrationInstanceRef` identifies a component plus instance ID; `IntegrationConfigStore` persists non-secret configuration and selection references, while credentials remain in the credential store.
- `IntegrationUsageTracker` already provides active-operation leases and prevents removal of an Integration instance while an operation is using it. This is a useful existing primitive, but it tracks configured Integration instances only; it is not a global provider/dependency ownership graph.
- Managed Services have an application-owned process host and readiness state. The component catalog accepts a Service readiness snapshot, keeping runtime health separate from package installation and component enablement.
- Package install/update/uninstall already use staging or same-root quarantine, an operation lock, registry commit/rollback handling, and cleanup-pending outcomes. Preserve these transactional filesystem behaviors where possible.

### Current gaps relevant to the Installation Manager

- The installed-package registry records only package ID, version, install directory, and installation timestamp. It does not record provided provider identities, dependency edges, consumer references, installed shared resources, or retention/ownership state.
- Package install stages package files and component runtime payloads, then publishes the package directory. Registration is a separate operation; there is no global dependency-resolution/provisioning transaction spanning package files, shared providers, and consumer relationships.
- Update replaces one package and updates its registry version. It does not calculate impact on consumers outside that package or negotiate shared-provider version changes.
- Uninstall removes one package registry entry and quarantines/deletes its package directory. It does not inspect dependent components in other packages or release dependency edges because no persisted global edge graph exists. Configuration and credentials are handled by a separate explicit retain/delete data policy.
- Existing Integration instance leases protect active use of an instance, but there is not yet a unified lease/ownership contract for shared Services and runtime dependencies.
- Existing component dependency references are exact component identities without version ranges, provider selection, coexistence policy, or conflict reporting.

### Audit checkpoint 1 conclusion

Keep the current package filesystem transaction primitives, component readiness resolver, Integration instance/configuration model, credential separation, and Integration usage leases as reusable foundations. Do not mistake them for the Installation Manager: the missing layer is global provider identity/resolution, persisted consumer ownership, shared-resource lifecycle, and a coordinated plan/transaction across those resources.


### Cross-document compatibility review — checkpoint 8

The draft was compared against the permanent Toolbox Architecture and the Integration Connections parent design. The core domain model is compatible with the permanent architecture's component-level dependency graph, independent component lifecycle, Integration implementation/instance distinction, shared Integration use, Service readiness, and separated persistence ownership. Several older packaging/runtime decisions must be explicitly reconciled before implementation.

#### Confirmed compatible foundations

- Permanent Architecture §5 already allows cross-package component dependencies and explicitly says disabling/removing one consumer must not disable a shared Integration still used by another enabled Tool. The proposed persisted consumer graph makes that rule enforceable rather than changing its intent.
- Permanent Architecture §§5–6 already distinguish component enablement, readiness, runtime state, Integration implementation, configured Integration instances, and active-use leases. The proposed model preserves and extends these distinctions.
- Permanent Architecture §13 already separates package registry, package configuration, Integration instances/selections, credentials, and runtime state. The proposed manager state is an ownership/relationship layer, not a replacement for those stores.
- The existing package-level plugin process Start/Stop and per-Tool Auto-start behavior remain valid for plugin processes. The proposed aggregate desired-state logic applies to shared provider/Service resources and must not silently turn package Start/Stop into per-component process control.

#### Decisions that supersede older temporary packaging assumptions

- Integration Connections parent design §2 currently says the Web Search package carries third-party engine/wrapper source and pinned runtime wheel dependencies, with offline materialization from package contents. This predates the user-approved Installation Manager direction in which packages carry authored code, manifests, configuration templates, and pinned dependency references/declarations, while supported third-party dependencies may be obtained/provisioned by the application during explicit install/update.
- Integration Connections parent design §2 also describes package-local dependency directories and a self-contained .bvrplugin. Under the new model, shareable third-party provider/runtime installations are provisioned into Toolbox-managed provider locations, not duplicated into each consumer package. Provider isolation remains required; Toolbox-managed does not mean globally importable or shared Python site-packages.
- The permanent Architecture's local-file package workflow and deferred online distribution/signing remain valid for package acquisition itself. They do not yet define the source/provenance/integrity contract for third-party dependency acquisition. The new design must specify trusted source identifiers, immutable pins, hashes/signatures where available, cache behavior, and failure handling before any network provisioning strategy is implemented.
- Slice 02 contains active implementation work and must remain untouched during this design. Its current Web Search packaging assumptions are therefore recorded as a reconciliation item, not edited here. Once this design is accepted, Slice 02 and the Integration parent design must be updated or retired deliberately so they do not instruct future work to bundle third-party wheels by default.
- Permanent Architecture §4's package-as-data-container and no-arbitrary-hooks rules remain unchanged. Supported dependency provisioning is application-owned and strategy-driven; package code is never executed as an install hook.

#### Required reconciliation before implementation

1. Decide and document the third-party source/provenance/integrity contract for explicit dependency provisioning. A version pin without an immutable artifact/source identity and integrity verification is insufficient for reproducible installation.
2. Replace the old "all runtime wheels live inside the package archive" assumption with declarative dependency references and supported provisioning strategy inputs, while retaining package-contained authored entrypoints/configuration.
3. Clarify that package-supplied Service component definitions remain package metadata/code, while provisioned Service runtime dependencies and persistent Service instance data may be Toolbox-managed resources with independent lifecycle.
4. Preserve package-level plugin process controls and current Tool Auto-start preferences; add separate dependency-aware reconciliation for shared Services/provider installations.
5. Define how provider source removal, source package removal, and provenance retention interact without deleting provider files still used by consumers.
6. Reconcile documentation and active Slice 02 only after the user accepts this design. Do not edit Slice 02 as part of this design checkpoint.


### Installation state persistence and crash recovery — checkpoint 10

The repository already uses strict, versioned JSON stores with bounded input, duplicate-key rejection, private directories/files, atomic temporary-file replacement, and process-local locking for the installed-package registry and Integration configuration. The Installation Manager should follow those established conventions rather than introduce a database solely for this feature.

#### Authoritative manager state

Add one dedicated, versioned Installation Manager state store as the authoritative owner of:

- Provider installation records: provider ID/version, installation ID, scope, managed location identity, source/provenance, artifact lock reference, verification status, and lifecycle state.
- Consumer edges: consumer component/instance, requirement ID, selected provider installation or configured instance, and committed relationship state.
- Resource records: Service instance identity, data/config location identities, retention policy, user pin, and pending cleanup state.
- User intent that belongs to shared resources: explicit start/stop/retain overrides, kept separate from derived desired state.
- Operation journal: operation ID, plan snapshot/version, phase, staged resource identities, completed steps, commit marker, compensation information, and cleanup-pending work.

Do not duplicate package registry entries, Integration configuration/selections, credential values, or transient process health. Store stable references to those existing authorities and query them when planning/reconciling.

#### Storage format and safety

- Follow the existing strict JSON store pattern: explicit schema version, exact/known fields, duplicate-key rejection, non-standard constant rejection, bounded file size and record counts, and validation of every identity/path reference.
- Use a private application configuration/state directory and private file permissions where supported. Reject symlinked or non-regular state files and unsafe parent directories, following the existing registry/config-store approach.
- Serialize writes under a store lock and use a same-directory temporary file, flush/fsync, and atomic replacement. Directory fsync is best-effort after the replacement has committed, matching the existing registry behavior.
- Keep the durable state store separate from the artifact download cache and from provider runtime directories. Store only manager metadata and references, not wheel bytes or secrets.
- Use a schema migration path with backup and validation. An unknown future schema or corrupt state must stop mutating operations and surface a recoverable error; do not silently reset the graph.
- Keep the journal bounded by removing completed records only after their cleanup is complete and retaining a small, bounded history of final operation outcomes for diagnostics.

SQLite is not required for the first version. If later concurrency/scale makes a single atomic JSON state file unsuitable, that can be reconsidered with evidence; do not introduce a database pre-emptively.

#### Journal protocol and commit point

Every mutating operation follows a write-ahead journal protocol:

1. Persist an operation record in `planned` state with the immutable plan identity and the exact resources it may create/change/remove.
2. Before each external side effect, persist the intended step and its deterministic resource identity. After the side effect, persist the observed result/completion.
3. Keep newly provisioned provider directories and package staging paths in operation-owned staging locations. They are not visible as committed provider installations or consumer edges.
4. Prepare all package/provider/configuration changes and verification before changing the committed consumer graph.
5. Commit the new provider records and consumer edges together in one atomic Installation Manager state-store replacement, marking the operation `committed` in that same replacement. This is the graph's logical commit point.
6. Complete post-commit activation and cleanup idempotently. Persist `cleanup_pending` or `activation_pending` when those steps cannot finish immediately; never pretend the committed graph has rolled back.
7. Mark the operation `complete` only when all required activation and cleanup steps have either completed or are explicitly represented as pending work with a safe retry path.

The package registry and IntegrationConfigStore remain separate atomic stores, so the overall operation is not a single filesystem transaction. The journal coordinates them using explicit step records and idempotent compensation/reconciliation. The implementation must define the exact ordering for each operation and must not report success until all required stores agree with the committed manager graph.

#### Restart recovery rules

On application startup, before dependency auto-start:

- Read and validate the manager state and journal. If the state is corrupt or has an unsupported schema, disable manager mutations and dependency startup rather than guessing.
- Reconcile every non-terminal journal record against the package registry, IntegrationConfigStore, provider directories, Service data directories, and runtime hosts.
- For an operation that never reached the graph commit point, preserve the last committed graph and remove only staging resources whose ownership and exact paths are recorded in that operation. If safe compensation cannot be proven, retain the resource and mark the operation for manual/retry reconciliation.
- For an operation that reached the commit point, treat the new graph as authoritative and finish activation/cleanup idempotently. Do not roll back a committed graph merely because deleting an old quarantined directory failed.
- Recreate process-local leases as empty after restart; no live process lease survives application shutdown. Before stopping/deleting a resource, verify the committed consumer graph and inspect the runtime host state.
- Treat unknown directories, unregistered provider files, and cache entries without a matching verified artifact record as unowned. Never delete them merely because they look like stale runtime data.
- If an external store disagrees with the manager journal, use the operation's recorded step and compensation policy to reconcile. If the correct action is ambiguous or could delete user data/shared resources, stop and surface a repair-required state.

Recovery must be safe to run repeatedly. Each step is idempotent or has a recorded compensation, and a crash at any point must not cause a provider still referenced by a committed consumer to be removed.

#### Removal and retention data

Package code, provider runtime payloads, configured Integration instances, credentials, Service configuration, and Service persistent data have distinct owners and retention policies. The journal records which exact resource is being detached or deleted and why. Package uninstall confirmation does not imply consent to delete Integration configuration, credentials, Service data, or shared provider installations. Deletion of user data is a separate explicit plan action.


### Cross-document reconciliation map — checkpoint 11

This checkpoint compares the proposed Installation Manager model with the permanent Toolbox Architecture and the active Integration Connections documents. It records what can be retained and what must change if this design is accepted. It does not silently declare the design accepted or rewrite Slice 02.

#### Permanent Toolbox Architecture: retain

- Keep the package as a validated, non-executable `.bvrplugin` data container. Its authored Tool/Integration/Service code, manifests, configuration templates, and dependency lock declarations remain package content; third-party wheels/source trees are not the default delivery mechanism.
- Keep current manifest v1 component identity and exact `(plugin_id, component_id)` references as the legacy/current contract until a separately reviewed manifest migration is implemented. The proposed provider IDs, version ranges, installed provider identities, and cross-package consumer edges are a future contract, not behavior that exists today.
- Keep the existing component readiness resolver and its per-component failure isolation. The Installation Manager will coordinate provider resolution and provisioning around it; it does not replace component readiness.
- Keep package-level process Start/Stop and per-Tool Auto-start exactly as currently defined. Aggregate desired-state and lease rules apply to shared Integration/Service/provider resources, not as a replacement for package process lifecycle or Tool Auto-start.
- Keep Integration implementation versus configured Integration instance, IntegrationConfigStore selection precedence, native credential ownership, and current Integration usage leases. The manager adds cross-package ownership/consumer references and coordinated lifecycle; it must not duplicate configuration or secret stores.
- Keep ManagedServiceHost as the process lifecycle primitive. A manager-owned Service registry/instance layer will coordinate its use; it does not create a second generic process supervisor.
- Keep current package install/update/uninstall primitives and their staging/quarantine behavior as reusable operations within the larger coordinator. Do not claim they already provide a global provider transaction.
- Keep existing fail-closed package validation, no arbitrary setup hooks, no plugin access to manager state, and no secret values in manifests, locks, plans, or journals.

#### Permanent Toolbox Architecture: proposed additions after acceptance

1. Add provider definition, provider installation, configured instance, consumer edge, and runtime lease to the domain terminology. Distinguish provider provenance from current Toolbox ownership and consumer relationships.
2. Extend the package contract with declarative `provides`/`requires` references and version/coexistence/scope constraints. Preserve exact component refs as the compatibility path during migration; do not make capability aliases a first-version requirement.
3. Define a manager-owned global dependency graph and provider/resource state store. The existing PluginRegistry remains the package index; IntegrationConfigStore and credential storage remain authoritative for their existing data.
4. Add Installation Manager preview/plan/confirm/provision/update/remove/repair operations, with dependency-aware uninstall and no implicit cascade removal.
5. Add a narrow initial provisioning strategy: pinned Python wheel closure downloaded from its declared official upstream, SHA-256 verified, and installed into a provider-isolated runtime; reuse compatible installed providers. Add release-asset acquisition only when a concrete dependency requires it.
6. Add verified content-addressed download cache behavior, explicit install/update/repair network access, and no startup/inference downloads.
7. Add a versioned strict JSON manager state store and write-ahead operation journal with a documented graph commit point and restart reconciliation. SQLite is not a first-version requirement.
8. Define shared Service/Integration lifecycle as aggregate consumer intent plus active-use leases, without changing package process Start/Stop semantics.

These additions must be labeled as planned architecture until the design is accepted and implementation is delivered. Existing implementation status must not be rewritten as though these capabilities already exist.

#### Integration Connections documents: known incompatibilities

- The Integration Connections parent document and Slice 02 currently describe offline, package-carried wheel/source payloads. That delivery assumption conflicts with this proposed upstream acquisition model. Do not edit Slice 02 as part of this design checkpoint; reconcile its packaging assumptions only after the Installation Manager design is accepted and the active Slice 02 work is safely closed or explicitly re-scoped.
- The current Web Search `prepare.py`, generated wheel/source directories, and manifest shape reflect the older package-carried runtime approach. Preserve authored launch/adapter code. Rework or retire only the preparation/artifact-generation path after the accepted provider/lock contract is translated into a concrete Web Search migration slice.
- Existing MCP subprocess, Integration instance, lease, and ManagedServiceHost work remains useful and is not invalidated by the new acquisition model.
- The Integration Connections parent document's original slice sequence remains historical implementation sequencing. Do not renumber or merge those slices into this Installation Manager sequence; a later migration slice should explicitly connect the two plans.

#### Backlog reconciliation

The active task backlog must no longer instruct future work to bundle third-party wheels into `.bvrplugin` archives or to increase archive limits to fit them. Until this design is accepted, the existing wheel materializer remains current code and must not be removed casually. Its future replacement is a planned Installation Manager provisioning strategy, not an already completed behavior.

#### Acceptance boundary

**Accepted by the user on 2026-12-19.** The provider/consumer domain, source and SHA-256 acquisition contract, verified cache policy, manager-owned state/journal model, shared-resource lifecycle, uninstall/retention semantics, and migration boundaries in this document are approved as the target architecture.

The permanent Toolbox Architecture and active task backlog have been reconciled. Implementation proceeds through small follow-on slices. This acceptance does not authorize changing Slice 02, rewriting Web Search, or claiming any not-yet-implemented provider resolution, download, state-store, or shared lifecycle behavior. Those changes require their own scoped implementation slices and user validation.


### Remaining audit checkpoints

- [x] Trace application-level orchestration that sequences package install, registry registration, update, and uninstall.
- [x] Trace Service host ownership, startup/shutdown orchestration, and how Service instances are identified and shared.
- [x] Trace Integration configuration removal and instance lifecycle during package/component removal.
- [x] Inspect auto-start/enablement persistence and determine how shared consumers currently influence it.
- [x] Record the complete current-state/gap matrix before finalizing the proposed domain model.


### Existing implementation audit — checkpoint 2: orchestration and lifecycle

#### Application/API orchestration

- `BetterVRAMdAPI` constructs the installed-package registry, package configuration store, and one `PluginRuntimeService`.
- The API exposes package update and uninstall endpoints. Update is wrapped in `PluginRuntimeService.mutation_guard(plugin_id, stop_if_active=True)`; uninstall uses the same guard without requesting a stop. The runtime lock therefore serializes package mutation against process start/stop for that package.
- Package installation is implemented as a lower-level `install_package` operation, but the inspected API orchestration does not show a corresponding install/register workflow. The current install primitive publishes package files; registry registration is a separate concern. This separation must be considered when designing a coordinated Installation Manager transaction.
- There is no application-level Installation Manager or global dependency transaction in the inspected API path. The API currently coordinates package-local operations directly.

#### Plugin process runtime and auto-start

- `PluginRuntimeService` owns one supervised process host per plugin ID, not per component or provider. Its mutation guard protects only that plugin's host.
- Toolbox auto-start is registered as a Manager component. On application startup, the API reads the global auto-start master switch, discovers installed packages, reads per-Tool preferences from package configuration, and starts the owning plugin process when at least one Tool in that package is enabled for auto-start.
- Auto-start preferences are currently package-local Tool preferences. Starting one Tool starts the plugin package process; the current model does not resolve shared dependency consumers or start shared provider resources.
- The API shutdown path must be treated separately from package uninstall: package process hosts are stopped by the runtime service's application shutdown lifecycle. This is not a shared Service lifecycle manager.

#### Integration instance and credential lifecycle

- Configured Integration instances are persisted separately from package manifests in `integrations.json`. Global and chat-specific selections are stored as references to configured instances.
- `IntegrationUsageTracker` protects active Integration operations. Credential resolution acquires an instance lease and releases it when the resolved credential bundle closes.
- `IntegrationConfigStore.remove_instance` atomically removes the instance and any global/chat selections referencing it, while holding the usage-tracker lock. This prevents a new lease racing with removal.
- This is a strong instance-level lifecycle primitive. However, the inspected package uninstall endpoint does not invoke Integration instance removal, nor does it calculate whether other Tools still consume the Integration component. Package configuration/credential cleanup is separate and keyed by the removed package ID.
- The new design must explicitly coordinate package/component removal with Integration instance/configuration cleanup, preserving shared configured instances where other consumers remain.

#### Managed Service lifecycle

- `ManagedServiceHost` provides process startup, dynamic loopback endpoint allocation, HTTP readiness, failure observation, stop/reap, and state reporting for one Service process.
- It is currently a standalone host abstraction. The inspected API construction and orchestration do not instantiate or register Managed Service hosts, and the plugin runtime service owns plugin processes only. Therefore shared Service ownership, Service auto-start, and Service shutdown-on-last-consumer are not yet wired into application orchestration.
- Do not conflate a Service process with an Integration subprocess or a plugin package process. The Installation Manager design needs an explicit runtime owner/registry for Service instances and a shared-consumer policy.

#### Checkpoint 2 conclusion

Reusable foundations: API-level package mutation guards; package-local process supervision; global and per-Tool auto-start preferences; persistent Integration instance selections; active Integration usage leases; and a standalone Managed Service host.

Current gaps: no central orchestration for install/register/uninstall; no persisted cross-package consumer graph; no shared provider ownership; no package-uninstall coordination with Integration instances; and no application-level Service host registry or shared Service lifecycle policy. The Installation Manager must add this coordination without replacing the existing package process host or Integration instance lease mechanisms unnecessarily.

#### Remaining audit checkpoints

- [x] Inspect auto-start/enablement persistence and UI/API operations in detail, including behavior when a package contains multiple Tools.
- [x] Trace component dependency readiness against package enablement and runtime process state.
- [x] Review package config/credential cleanup and persistent Service data ownership/retention.
- [x] Record the complete current-state/gap matrix before finalizing the proposed domain model.


### Existing implementation audit — checkpoint 3: enablement, readiness, and data cleanup

#### Tool auto-start and enablement

- The global Toolbox Auto-start master switch is persisted separately from per-package Tool preferences.
- Per-Tool Auto-start preferences are stored in the package configuration under `bettervramd_auto_start_tools`. At startup, the API groups eligible Tools by package and starts the package process once if at least one Tool preference is true.
- Tool availability has a separate global enabled state and conversation-scoped active override. These are not the same as Auto-start: Auto-start controls process startup at application launch; availability controls whether a Tool can be selected/used.
- Current Auto-start does not evaluate component dependency graphs before starting the package process. It also does not start required Integration or Service providers. The Installation Manager/runtime orchestration must not infer that a package process being active means its dependencies are ready.
- For shared providers, Auto-start intent must be aggregated across enabled consumers. A provider should be started only when policy says at least one eligible consumer requires it; stopping or disabling one consumer must not stop a provider still required by another.

#### Component readiness

- `resolve_components` is a pure snapshot calculation over installed manifests, explicitly enabled component references, and a supplied ready-Service snapshot.
- A component is ready only when enabled and all declared component dependencies resolve to ready components. Missing, disabled, unready, and cyclic dependencies block dependants. A Service additionally requires its own reference to appear in the ready-Service snapshot.
- The resolver neither starts processes nor persists ownership. It is suitable as the readiness layer beneath an Installation Manager, but must be fed by the future shared-provider/runtime orchestration.
- Dependencies currently reference exact `plugin_id` + `component_id` identities. The resolver can represent cross-package edges, but it does not resolve provider capabilities, version constraints, provider ownership, or multiple candidate providers.

#### Configuration, credentials, and retained data

- Package configuration is stored outside the installed package directory and keyed by package ID. Uninstall supports `data_policy=retain|delete`; configuration cleanup is performed separately from package-directory removal and reports pending/failed cleanup.
- Credentials are stored in an approved native OS credential backend, keyed by package ID and opaque credential reference. Bulk credential deletion is an after-uninstall operation and is only requested for the explicit delete data policy.
- Integration configuration is stored separately in `integrations.json`, including configured instance records, non-secret config, enabled state, credential bindings, and global/chat selection references. Removing an Integration instance also removes selections that point to it, and is protected by its active-use lease.
- The current package uninstall path does not yet coordinate removal of Integration instances owned by the package. This leaves an orchestration gap to resolve: detach/remove only instances belonging to the removed provider/component when no consumer needs them, while preserving any shared instance and its selections where valid.
- Managed Service persistent data has no fully wired application-level ownership/retention path in the inspected orchestration. The design must define its owner, data directory identity, and retain/delete behavior independently from package files and credentials.

#### Checkpoint 3 conclusion

The existing system has distinct state dimensions that must remain distinct: package installation, component enablement, Tool availability, Auto-start preference, component readiness, configured Integration instance enablement, and runtime process health. The Installation Manager must coordinate these dimensions through a dependency/consumer graph without collapsing them into one generic enabled flag.

The current data stores also establish useful boundaries: package config and credentials are package-scoped; Integration instances/selections are separately persisted and lease-protected; Service runtime state is separate from the component catalog. Uninstall planning must account for each store explicitly and report retained/deleted/pending cleanup.

### Current-state audit summary

| Capability | Existing foundation | Missing for shared Installation Manager |
|---|---|---|
| Package identity | Registry package ID/version/install directory | Provider ownership and shared resource records |
| Component dependency | Exact component references and readiness graph | Provider resolution, version constraints, persisted consumer edges |
| Package process | One supervised process per package | Shared dependency orchestration beyond package process |
| Integration instances | Separate configured instances and selections | Consumer-aware detach/removal during package uninstall |
| Integration active use | Per-instance leases | Unified provider/service/runtime leases |
| Managed Service | Standalone process host and readiness | Application registry, shared ownership, auto-start/stop policy |
| Auto-start | Global master + per-Tool preferences | Dependency-aware aggregation and provider startup |
| Package data | External config and credentials with retain/delete policy | Coordinated plan across package, provider, instance, and Service data |
| Transactions | Package-local stage/quarantine/rollback | Cross-resource dependency transaction and recovery journal |

The audit supports an additive design: introduce an Installation Manager/coordinator and persistent dependency ownership layer, then adapt existing package transactions, component readiness, Integration leases/configuration, and Service hosts behind it. Avoid replacing those foundations wholesale.


### Proposed domain model — checkpoint 4

This is the proposed first-version model. It is intentionally identity-first: the manager can later add capability aliases and richer provider discovery without changing the distinction between definitions, installations, instances, and processes.

#### Identity layers

| Record | Stable identity | Meaning |
|---|---|---|
| Package | `package_id` | A distributable authored package. |
| Component definition | `ComponentRef(package_id, component_id)` | A Tool, Integration, or Service declared by a package. |
| Provider definition | `provider_id` | A versioned implementation contract exposed by a component. |
| Requirement definition | `ComponentRef + requirement_id` | One named dependency requirement declared by a consumer component. |
| Provider installation | `installation_id` | One Toolbox-managed provisioned copy of a provider version and its runtime payload. |
| Configured Integration instance | Existing `IntegrationInstanceRef` | One user-configured instance of an Integration implementation. |
| Service instance | `service_instance_id` | One configured/managed instance of a Service implementation, with its own data/configuration identity. |
| Runtime process | Runtime-owned process identity | A transient running process serving an installed provider or configured instance. |
| Dependency edge | `consumer_ref + requirement_id + target_ref` | The persisted relationship from a consumer to the provider installation/instance satisfying it. |
| Runtime lease | `lease_id + resource_ref` | A temporary claim that prevents a required shared resource from being stopped or removed while in use. |

A provider definition is not itself an installed copy. For example, the same SearXNG engine provider/version could be installed once and consumed by several Integration instances. If isolation or incompatible versions require two copies, they have separate installation IDs even though they implement the same provider definition.

A configured instance is not a process. A Service instance may be stopped and restarted without changing its identity or persistent data. An Integration instance may connect to a Service instance without owning the Service implementation or process.

#### Provider declaration and requirement resolution

- A component may expose zero or more named provider definitions. Each definition has a stable, reverse-domain-style provider ID, a provider version, and a provider kind (component implementation, runtime package set, native artifact, or managed Service).
- A requirement has a stable local ID, an exact provider ID, an accepted version range, an expected provider kind, and an optional scope/isolation constraint.
- The first implementation should resolve exact provider IDs only. Capability aliases, automatic substitution between different provider IDs, and heuristic matching are deferred.
- Provider resolution considers installed compatible providers first, then providers proposed by the package being installed, then supported provisioning sources. It must not choose an incompatible candidate merely because it is already present.
- If multiple compatible candidates exist, resolution is deterministic: prefer an explicitly pinned provider installation; otherwise prefer a compatible Toolbox-managed installation already serving consumers; otherwise use the candidate selected in the reviewed plan. Ambiguity is surfaced in the plan rather than silently selecting by discovery order.
- A provider version change is an update to a shared resource. It is not an incidental side effect of installing another consumer.
- Provider definitions must declare whether versions can coexist and the scope in which they are isolated. The default should be side-by-side installations for isolated runtime scopes; singleton resources must explicitly declare singleton identity/scope. A singleton version conflict blocks the plan unless all consumers can accept the selected version or the user explicitly approves a coordinated migration.
- Version constraints use a defined semantic-version range grammar. Invalid or unsupported ranges fail manifest validation; no shell or package-manager expression is interpreted as a version constraint.

#### Ownership and consumer edges

The manager persists three different relationships:

1. **Supplied by:** the package/component that originally supplied the provider definition or provisioning recipe.
2. **Owned by Toolbox:** the manager's responsibility for the installed provider copy, its files, and its lifecycle.
3. **Consumed by:** the installed component or configured instance that requires the provider installation/instance.

The supplying package is provenance, not permanent filesystem ownership. Once a provider is provisioned into a Toolbox-managed installation location and registered, its lifecycle belongs to Toolbox. Removing the original package therefore removes its authored component files but does not delete a provider installation still referenced by other consumers. The provider installation remains registered with its original source recorded as provenance; it can be updated or removed only through a manager plan. If the manager cannot safely detach the provider from package-owned files, the supplying package removal is blocked until a safe transfer/re-provisioning plan exists.

A consumer edge is persisted only after the selected target has been provisioned and verified. During an operation, proposed edges live in the transaction's staged graph and are not visible as committed relationships until the operation commits. Removing a consumer releases its own edges; it never recursively removes other consumers' edges.

A configured Integration instance can itself be a consumer of a Service/runtime provider. A Tool may consume an Integration instance through an explicit binding/selection relationship. This makes the graph capable of representing both implementation dependency and user configuration without treating the Integration implementation and its instances as interchangeable.

#### Runtime scope and sharing policy

Use explicit scopes rather than a single global dependency directory:

- **Application-shared:** application-owned dependency used only when compatibility is proven across all consumers and the application explicitly supports that runtime.
- **Provider-isolated:** dependencies installed into a private environment owned by one provider installation. This is the default for Python package sets and avoids cross-component imports.
- **Service-instance:** a managed Service instance with its own configuration, data directory, endpoint, process, and dependency installation reference.
- **Component-private:** a dependency installation that is intentionally not shareable and is removed with its owning component installation.

The first implementation should support provider-isolated Python runtimes and Service-instance scope, reusing existing constrained Python launch and Managed Service primitives where they fit. Application-shared native libraries, arbitrary source builds, and cross-provider environment sharing should remain unavailable until their compatibility and rollback contracts are specified. A shared provider installation may be consumed by many components, but consumers do not gain arbitrary import access to its private environment; access occurs through the provider's declared interface (for example, MCP/HTTP or an application API).

#### Configured Integration and Service instances

- Integration implementation identity is the provider definition/component; configured instance identity remains the existing `IntegrationInstanceRef` in the first migration-compatible design.
- An Integration instance can be shared by multiple Tools only when the instance's declared sharing/access policy allows it. Consumer-to-instance bindings are explicit and separately persisted from global/chat user selections.
- If an Integration requires a private configuration, credentials, or authorization boundary, it receives a separate configured instance even when it uses the same implementation installation.
- Credential ownership remains with the declaring Integration package/component in the current credential store model. Sharing an Integration instance shares its credential bindings through that instance; it does not expose credential values to consumers. Credential transfer between owners is not implicit.
- A Service implementation may have one or multiple Service instances. Its manifest/provider contract must declare whether it is singleton or supports multiple instances. Each instance has independent config/data/endpoint/process state.
- Service instance persistent data is owned by Toolbox under a stable instance ID, not by the supplying package's install directory. Retain is the safe default when an instance is explicitly retained or still referenced. Delete requires an explicit plan confirmation and no consumers/leases. Removing an Integration consumer does not delete a Service instance still consumed by another Integration.

#### Enabled state, Auto-start, readiness, and leases

These are separate state dimensions and must remain separate in the model:

- **Installed:** package/provider files and registry state exist and pass verification.
- **Enabled:** a component is eligible to participate in dependency resolution/use.
- **Available:** a Tool is allowed by the existing global or conversation-scoped availability controls.
- **Auto-start requested:** a Tool's persisted preference asks for startup when the application launches.
- **Ready:** its dependencies and any required runtime/Service health checks currently pass.
- **Running:** a process is currently alive. Running does not imply ready, and ready does not imply a process must remain running.
- **Leased:** one or more active operations currently require a resource to remain available.

For a shared resource, desired startup is aggregated from enabled consumers whose own policy requires startup. One consumer's Auto-start preference is not a command to disable another consumer's resource. The manager computes the provider's desired state from all committed consumer edges and preferences, starts it once, and stops it only when no enabled consumer requires it and no active lease remains. Explicit user start/stop/retain actions are recorded as separate user intent and surfaced as conflicts when they contradict dependent consumers; the manager must not silently break those consumers.

Leases are acquired against the narrowest resource actually used (Integration instance, Service instance, or provider runtime). Leases are released on normal completion and all failure/close paths. A lease prevents stop/removal, but does not itself create a permanent consumer edge. Startup and shutdown are serialized by the runtime owner so simultaneous consumers cannot launch duplicate processes or stop a resource between lease acquisition and use.

#### Uninstall and provider ownership decision

Adopt Toolbox-managed ownership transfer as the normal rule: once third-party dependencies have been provisioned into a manager-owned installation, removing the package that originally declared them does not remove a shared installation. The provider installation retains provenance metadata and remains eligible for cleanup only when its consumer set and leases are empty and no retention/user pin exists.

For authored provider code physically located inside the supplying package, do not pretend ownership can transfer by changing a registry field. Either stage/copy the required provider payload into the manager-owned provider installation before committing package removal, or block package removal with an actionable explanation. The first implementation should provision shareable runtime dependencies into manager-owned locations and keep package-authored component code package-local; if another package needs that component implementation, the package supplying it remains installed unless a separately designed component extraction mechanism exists.

#### Concrete lifecycle outcomes

| Scenario | Required outcome |
|---|---|
| Two Tools consume one Integration instance; one Tool is removed | Remove only that Tool's edge. Keep the instance, its credentials, and provider installation for the remaining consumer. |
| Two Integration instances consume one Service instance; one Integration is removed | Remove the selected Integration instance only if no Tool or other consumer still references it. Keep the Service and its data for the remaining Integration. |
| Original package supplying a runtime provider is removed while another package consumes it | Keep the Toolbox-managed provider installation and its provenance record. Remove only the original package-owned files that are no longer required. |
| Consumer is removed while a provider/Service has an active lease | Release the consumer edge, mark the resource eligible for later cleanup, but defer stop/removal until the lease is released. |
| Shared singleton provider update would violate one consumer's version range | Block the update and show the affected consumers; do not silently replace/downgrade. |
| One consumer is disabled while another remains enabled | Recompute aggregate desired state; retain/start the provider if the remaining consumer requires it. |


### Manifest and provider-resolution proposal — checkpoint 5

This section proposes a future manifest contract only. It does not change the current manifest version or validator. The current schema's `dependencies` entries are exact `plugin_id`/`component_id` references; they remain valid as the legacy/local component-reference mechanism during a separately designed migration.

#### Proposed component contract

Each component may declare:
- `provides`: zero or more versioned provider definitions implemented by that component.
- `requires`: zero or more named requirements resolved by the Installation Manager.
- `instances`: optional policy metadata for components that support configured instances (Integration and Service).
- Existing component fields such as `runtime`, `integration_type`, and `config_schema` remain component implementation details. They are not replaced by provider identity.

Illustrative future manifest fragment:

```json
{
  "components": [
    {
      "id": "searxng-mcp",
      "type": "integration",
      "name": "SearXNG MCP",
      "integration_type": "mcp.stdio",
      "dependencies": [],
      "provides": [
        {
          "id": "org.bettervramd.integration.searxng-mcp",
          "version": "1.0.0",
          "kind": "integration",
          "instances": {
            "mode": "multiple",
            "sharing": "explicit"
          }
        }
      ],
      "requires": [
        {
          "id": "searxng-engine",
          "provider": "org.bettervramd.service.searxng-engine",
          "version": "^1.0.0",
          "kind": "service",
          "scope": "service-instance",
          "selection": "managed"
        }
      ]
    }
  ]
}
```

This example is intentionally illustrative, not an accepted schema. The exact field names and nesting must be settled alongside manifest validation and migration design.

#### Provider definition fields

The first-version provider definition should be limited to fields the manager can enforce:

- `id`: stable globally namespaced provider identity, independent of package/component IDs.
- `version`: version of the provider contract/implementation, not necessarily the package version.
- `kind`: finite manager-recognized kind.
- `coexistence`: whether multiple versions may be installed side-by-side or the provider is singleton within a declared scope.
- `scope`: supported isolation/ownership boundary.
- `instances`: for Integration/Service providers, whether the implementation supports one or multiple configured instances and whether instance sharing is allowed.
- `provisioning`: a reference to a finite application-supported provisioning strategy and its declarative inputs, not commands or scripts.

Provider ID remains stable when a package version changes without changing the provider contract. Provider version changes when compatibility or behavior exposed to consumers changes. Package version continues to version the distributable package. These three versions must not be conflated.

#### Requirement fields

A requirement should contain:

- `id`: stable identifier unique within the declaring component.
- `provider`: exact provider ID required.
- `version`: supported semantic-version range.
- `kind`: expected provider kind, used as a consistency check.
- `scope`: allowed runtime/instance scope or a bounded set of allowed scopes.
- `selection`: whether the manager may select an existing compatible installation, must create a dedicated instance, or must use an explicitly user-selected instance.
- Optional `optional`: true only when the component can operate correctly without the dependency. Required is the default.

Do not put secrets, endpoints, user-specific credentials, arbitrary paths, shell commands, or executable hook names in dependency declarations. Those belong in configured instance data, supported provisioning inputs, or application-owned runtime configuration.

#### Resolution rules

1. Validate all declarations structurally and reject unknown strategy/kind/scope values.
2. Build the proposed graph from installed provider records plus providers declared by the package under inspection.
3. Match exact provider IDs and enforce provider kind, version range, platform, interpreter, and scope compatibility.
4. Prefer a compatible existing Toolbox-managed installation when it satisfies the requested scope and sharing policy.
5. If no compatible installation exists, choose a supported provisioning recipe declared by the package/provider and show its source, pins, and actions in the plan.
6. If more than one candidate remains and no explicit pin or deterministic policy distinguishes them, report an ambiguity requiring resolution.
7. Reject cycles that cannot be satisfied by the supported staged provisioning model. Do not start a component before all required dependencies are verified and ready.
8. Persist the selected provider installation/instance on the committed dependency edge. Do not re-resolve an existing edge opportunistically on every startup.
9. Re-resolve only during explicit install/update/repair or when the selected provider becomes unavailable and the user approves an alternate plan.

The current exact component dependency references can be translated to a provider requirement only when the referenced package/component declares a matching provider definition. Until that migration is designed, legacy references continue through the existing component readiness resolver and are not silently reinterpreted.

#### Initial version/coexistence policy

- Isolated provider installations may coexist at different versions when their storage/runtime scopes are separate.
- A singleton provider has one active version per declared singleton scope. A request incompatible with that version is a conflict, not permission to replace it.
- The manager does not automatically upgrade a shared provider because a new consumer requests a newer version.
- A coordinated provider update must evaluate every consumer's range, stage the replacement, verify it, and switch all affected edges atomically. If any consumer would be broken, block the update or require a separately planned consumer migration.
- Downgrade is never an implicit resolution action. It requires an explicit plan and the same consumer-impact checks as an upgrade.



### Installation Manager operations and plan model — checkpoint 6

The Installation Manager should expose a small set of explicit operations over a common plan/transaction engine. Archive inspection/extraction remains a lower-level package primitive; it is not itself an installation operation.

#### Operation contract

| Operation | Planning result | Commit behavior |
|---|---|---|
| Inspect package | Manifest validity, package identity/version, declared providers/requirements, platform support, provenance and unsupported features | No mutation |
| Resolve/preview install | Selected provider candidates, new resources to provision, reused resources, conflicts, disk/network requirements, affected consumers | No mutation |
| Install | Complete staged package, provider installations, configured resources requested by package defaults, and proposed consumer edges | Publish package and commit provider/edge state only after verification |
| Enable/disable component | Dependency readiness impact, provider desired-state impact, Tool availability impact | Commit enabled state, then reconcile runtime desired state |
| Start/stop resource | Consumers affected, active leases, dependent readiness impact | Explicit user intent is committed separately from automatic desired state |
| Update package/provider | Full consumer impact, version compatibility, replacement resources, data/config migration, rollback plan | Switch package/provider and all affected edges at one commit point |
| Remove component/package | Released edges, retained shared resources, eligible cleanup, blocked resources, data retention/deletion | Detach target and perform only planned cleanup |
| Repair/reconcile | Drift, missing resources, orphan candidates, unfinished transactions, safe actions | Apply only deterministic actions with recorded ownership |
| Create/remove configured instance | Provider implementation, instance configuration/credential requirements, consumer bindings and lease state | Mutate instance store and dependency graph as one coordinated operation |

A package install is successful only when every required provider is provisioned, the package is published and registered, dependency edges are committed, and required verification passes. Optional dependencies may be absent only when the component contract explicitly says the feature remains usable without them.

#### Plan representation

Every mutating operation produces an immutable, reviewable plan before execution. The plan should include:

- Operation ID, operation type, requested target, and plan format version.
- Package/component/provider identities and exact versions involved.
- Selected provider installations/instances and the reason each candidate was selected.
- New provider/runtime/service resources to create and existing resources to reuse.
- Consumer edges to add, change, or release.
- Components/consumers affected by the operation.
- Provisioning actions, source references, integrity pins, platform requirements, and expected resource sizes where known.
- Configuration/data migration actions and retain/delete outcomes.
- Active leases, runtime stops/restarts, and readiness checks required.
- Conflicts, unsupported operations, warnings, and explicit user confirmations required.
- Staging resources, rollback/compensation actions, and cleanup-pending possibilities.

The plan is bound to the state snapshot used to create it. Before execution, the manager revalidates that the relevant package/provider/consumer versions and leases have not changed. If they have, it invalidates the plan and requires a fresh preview rather than applying stale decisions.

The plan is serializable for UI display and audit, but must not contain secret values. It may contain opaque credential reference identifiers only where needed to explain which configured instance is affected.

#### User confirmation policy

- No confirmation for read-only inspection or preview.
- Explicit confirmation for installing new third-party software, downloading/building pinned dependencies, changing a shared provider version, removing a shared provider installation, deleting persistent Service data, deleting package configuration/credentials, or changing/removing configured instances used by other consumers.
- A normal consumer removal may proceed without a second confirmation when it only releases its own edge and retains shared resources, but the preview must still show those retained resources.
- Block rather than request confirmation when the requested operation would violate a remaining consumer's version constraint, active lease, or ownership boundary.
- Never interpret confirmation of package removal as consent to cascade-remove unrelated packages or consumers.

#### Transaction phases

1. **Snapshot:** read package registry, provider graph, component catalog, configuration/instance references, runtime health, leases, and user intent.
2. **Plan:** resolve providers and produce the immutable plan. No filesystem, network, process, or store mutation.
3. **Revalidate:** immediately before execution, verify the plan's relevant state has not changed.
4. **Acquire operation locks:** lock affected package/provider/instance identities in deterministic order to avoid deadlocks and serialize lifecycle changes.
5. **Stage:** download/cache and verify declared artifacts, create isolated environments, prepare Service configuration/data, stage package files, and stage proposed graph mutations.
6. **Provision and verify:** perform supported strategy actions; verify artifact integrity, runtime import/launch, provider health, and required Service readiness. Do not publish consumer edges yet.
7. **Prepare commit:** persist the operation journal and all staged identifiers; stop/switch runtime resources only where the plan requires it and leases permit it.
8. **Commit:** atomically publish the new package/provider/consumer graph state at one logical commit point. Existing package filesystem rename/registry primitives remain reusable within this coordinated operation.
9. **Activate:** start/restart resources according to aggregate desired state and verify post-commit readiness. If activation is a required install condition and fails, compensate to the prior committed state.
10. **Cleanup:** remove quarantined old files and unreferenced staging artifacts. Cleanup failure becomes a durable cleanup-pending record, not a false report of full cleanup.
11. **Report:** return operation ID, final state, resource/component readiness, retained resources, and any cleanup/recovery work.

The precise commit ordering between package registry, provider state, and graph state must be implemented as a recoverable journaled protocol because these stores do not currently share one atomic transaction. The design must not claim cross-filesystem atomicity that the platform cannot provide.

#### Initial provisioning strategy set

For the first usable Installation Manager, keep the strategy surface intentionally narrow:

1. **Existing package payload:** validate and publish files already inside a `.bvrplugin`; no code execution during extraction.
2. **Pinned Python wheel set:** install a fully resolved, hash-pinned wheel closure into a provider-isolated environment using the application-owned Python installer path. The manifest declares exact artifacts/constraints; it does not invoke arbitrary pip commands or setup scripts.
3. **Managed Service:** provision a Service from a supported provider-isolated Python runtime, generate configuration through application-owned code, then launch through the Managed Service host and verify readiness.
4. **Already-installed provider:** reuse an existing compatible provider installation after integrity/readiness checks.
5. **Application capability:** bind a requirement to a built-in betterVRAMd capability explicitly registered by the application.

Defer source repository builds, native package managers, system-wide libraries, arbitrary binaries, and general-purpose language runtimes. They require separate provenance, sandboxing, platform, rollback, and uninstall contracts. A future strategy may add them without changing the common provider/consumer/plan model.

For Python dependencies, package preparation/build tooling may resolve a complete pinned closure before installation. At runtime, provisioning must use the declared finite strategy and integrity data; it must not execute a package-authored preparation script or perform unconstrained online dependency resolution.



### Dependency source, pinning, and SHA-256 contract — checkpoint 9

Keep dependency acquisition deliberately simple. The Installation Manager does not need its own package repository, publisher identity system, signing authority, or trust federation. It needs a declared upstream source, an immutable artifact identity, and a known SHA-256 digest.

#### Source declaration

A provisionable dependency declaration records:

- **Source type:** a finite supported source such as a Python package index artifact, an official upstream release asset, or an immutable source archive.
- **Canonical upstream:** the actual project/publisher distribution location, not an unrelated mirror chosen by the installer. For Python packages, use the configured/declared package index; for project-specific binaries/source, use the project's documented release/download location.
- **Exact artifact:** package name and exact version plus wheel filename/platform tags, or an exact release asset/source archive URL and immutable revision.
- **SHA-256:** the expected digest of the exact downloaded artifact bytes.
- **Compatibility metadata:** Python version/ABI/platform constraints when relevant.

Do not accept a version-only declaration that leaves the installer free to choose a different artifact later. A pinned Git commit identifies source revision, but the downloaded archive still receives a SHA-256 check before extraction/build. Prefer upstream release assets with published digests when available; otherwise the package's lock metadata records the expected digest generated during dependency preparation.

#### Where the expected hash comes from

The expected hash is part of the package's reviewed dependency lock/declaration, not a value learned from the download being verified.

For example:
- A Python wheel lock entry records the exact package/version, wheel filename, source index, and SHA-256.
- A GitHub release dependency records the official repository/release asset, immutable release or commit identity, exact asset filename, and SHA-256.
- A source archive dependency records the canonical upstream URL, immutable commit/tag identity, and SHA-256 of the archive bytes.

The package author or dependency-preparation workflow resolves these values before publishing/building the `.bvrplugin`. The Installation Manager displays the source and pinned version in its plan, downloads the exact artifact, calculates SHA-256 locally, and compares it before the artifact is extracted, installed, or executed. It does not silently fetch a replacement version or update a missing hash.

SHA-256 verifies that downloaded bytes match the expected bytes. It does not independently prove who published those bytes. The trust decision is therefore explicit and proportionate: the user chooses to install the package, the package declares the upstream source and expected artifact digest, and the manager enforces that declaration. Do not claim that a matching hash is a digital publisher signature.

#### Download and cache behavior

1. Download only during an explicit install, update, or repair operation. Never download dependencies during application startup or ordinary Tool invocation.
2. Use HTTPS for network sources. Reject insecure HTTP URLs, redirects to insecure locations, unsupported URL schemes, and credentials embedded in URLs.
3. Restrict redirects to HTTPS and show the final upstream host in the plan/result. Do not silently redirect an official-source declaration to an unrelated host.
4. Stream downloads to a temporary file with bounded size; do not extract or install directly from the network stream.
5. Calculate SHA-256 over the completed file and compare it with the declared digest before any use.
6. Cache only verified artifacts. Cache identity includes source/artifact identity and digest; a filename alone is never a cache key.
7. Re-verify cached bytes against the expected digest before reuse. A corrupt cache entry is discarded and fetched again from the declared source.
8. Keep the cache separate from installed provider ownership. Cache eviction must never remove an installed runtime or Service resource.
9. A source outage, missing asset, incompatible artifact, or digest mismatch fails the operation clearly. Preserve the last committed installation and do not fall back to a different source/version without a new reviewed plan.

The first version does not need a sophisticated cache policy. A simple content-addressed cache keyed by SHA-256, with bounded storage and safe eviction of unreferenced entries, is sufficient.

#### Source-specific rules for the initial strategy

- **Python wheels:** resolve a complete wheel closure during package preparation; record every exact wheel filename, version, compatible tags, canonical index/source, and SHA-256. At install time, download and verify each wheel, then install the verified closure into the provider-isolated environment. Do not perform unconstrained online resolution during installation.
- **GitHub release assets:** use an exact repository and immutable release/commit reference plus exact asset name and SHA-256. Do not download from a moving branch or a generic `latest` URL.
- **Source archives:** defer actual source-build provisioning in the first version. If later supported, require immutable source revision, archive SHA-256, bounded extraction, a separately specified build environment, and no package-authored install hooks.
- **Application-provided components:** no network artifact is needed; the application version/build owns their identity and integrity.

The first implementation should support pinned Python wheel closures and already-installed provider reuse. Official release assets can be added when a concrete dependency requires them. This avoids implementing multiple acquisition backends before the Web Search use case proves the need.

#### Manifest/lock representation

Keep the component manifest declarative and compact. A provider can reference a named dependency lock rather than repeating dozens of wheel records inline. The lock is data, not executable configuration.

Illustrative lock entry (field names are proposed, not current schema):

```json
{
  "lock_version": 1,
  "artifacts": [
    {
      "kind": "python-wheel",
      "name": "example-library",
      "version": "2.4.1",
      "filename": "example_library-2.4.1-py3-none-any.whl",
      "source": "https://files.pythonhosted.org/packages/.../example_library-2.4.1-py3-none-any.whl",
      "sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
      "requires_python": ">=3.11",
      "tags": ["py3-none-any"]
    }
  ]
}
```

The example URL and digest are placeholders, not a real dependency. The final schema should avoid requiring a full URL for every wheel when the official package index plus exact filename/artifact identity can resolve it deterministically; whichever representation is selected must still bind the download to one exact artifact and expected digest.

A lock file is versioned independently from the package manifest. The package builder validates its structure, required pins, digest format, and package-relative references, but does not download dependencies or execute preparation scripts. A dedicated preparation tool may resolve and write lock data before package build; it must report the upstream sources and resulting hashes for review.

#### Failure and update semantics

- Missing or malformed digest: reject the dependency declaration before network access.
- Digest mismatch: discard the temporary download, fail the operation, and leave the installed provider/package unchanged.
- Upstream artifact removed: fail with the exact missing source/artifact; require a new package/lock update rather than guessing another asset.
- New dependency version: produce a changed lock entry and new plan; do not mutate the existing lock or installed provider in place.
- Same version but changed artifact bytes: treat it as a different artifact identity and require an explicit lock/package update. Never overwrite the cached or installed artifact silently.
- Cache hit: verify the cached bytes against the same digest and proceed without network access.
- Offline install: proceed only if every required artifact is already available in the verified cache or included as an explicitly supported package payload.


### Web Search / SearXNG worked graph — checkpoint 7

The current Web Search package is the validation example for the generic model. The names below describe intended provider contracts, not finalized manifest fields.

#### First installation

1. The Web Search Tool declares a requirement for the SearXNG MCP Integration provider.
2. The MCP Integration implementation declares a requirement for the SearXNG Engine Service provider.
3. The Service provider declares a requirement for its pinned Python runtime dependency set.
4. The Installation Manager resolves or provisions the Service runtime first, then provisions/verifies the Service, then makes the Integration implementation available, and finally publishes the Tool's committed dependency edges.
5. The Service instance owns its generated settings, persistent data directory, endpoint, and process identity. The Integration instance connects to that Service endpoint. The Tool consumes the Integration instance through an explicit binding.

Graph:

```text
Web Search Tool (consumer)
  └─requires→ SearXNG MCP Integration provider installation
                 └─instance→ SearXNG MCP configured instance
                                └─requires→ SearXNG Engine Service instance
                                               └─uses→ isolated Python runtime installation
```

The graph distinguishes the Integration implementation installation from its configured instance, and the Service implementation from its configured/running instance. The runtime process is not itself a provider definition or dependency edge.

#### Second Tool sharing the Integration instance

If a second Tool is compatible with the same configured Integration instance and the user explicitly permits sharing, the manager adds a second consumer binding/edge to that instance. It does not install another Integration implementation, create another Service, or launch another process.

```text
Tool A ──┐
         ├─consumes→ same SearXNG MCP instance
Tool B ──┘                    └─uses→ same SearXNG Service instance
```

Removing Tool A releases only Tool A's edge. Tool B's edge keeps the Integration instance and Service instance required. Their process and runtime remain managed according to Tool B's enablement/Auto-start intent and any active leases.

If Tool B requires different credentials, endpoint settings, or an isolation boundary, it receives a separate configured Integration instance. That second instance may still use the same Integration implementation installation and, if its contract allows it, the same Service instance. Sharing is therefore selected at the instance layer, not inferred merely because two Tools name the same provider.

#### Second Integration sharing the Service

A second Integration implementation may independently require the same SearXNG Engine Service provider. If its version/scope requirements are compatible and the Service provider supports multi-consumer use, the manager adds another consumer edge to the existing Service instance. Removing either Integration does not stop or delete the Service while the other Integration remains a consumer.

If the Service contract is singleton, only one compatible instance is selected in that scope. If it declares per-instance isolation, the manager may create a second Service instance when configuration or data isolation requires it.

#### Removing the original supplying package

The manager first determines which resources are physically package-owned and which have already been provisioned into Toolbox-managed locations.

- The package's Tool and Integration authored files are removed only if no remaining installed component needs those exact files.
- A Python runtime installation and Service instance provisioned into Toolbox-managed locations remain when another consumer edge or retention pin references them.
- The provider record retains provenance pointing to the original package/version/recipe, but the original package is not required to remain installed merely to keep the independently provisioned runtime payload alive.
- If another consumer depends on the original package-authored Integration component itself, removal is blocked unless that component's implementation has first been safely re-provisioned as a manager-owned provider installation. The first implementation should not add that extraction feature implicitly.

#### Active-use lease

If Tool A is removed while an in-flight call holds a lease on the shared Integration or Service instance, its consumer edge can be detached in the committed graph, but the resource enters a pending-stop/pending-cleanup state. The runtime owner waits for the lease to release before stopping the process or deleting data. A crash/restart invalidates process-local leases, but the journal and resource registry must still reconcile the resource against the committed consumer graph before cleanup.

### Deferred decisions for the first implementation

The following are intentionally deferred, not forgotten:

- **Capability aliases and automatic provider substitution:** begin with exact provider IDs; aliases require a trust and compatibility model.
- **General native package managers and system-wide dependencies:** platform-specific ownership and rollback risks need separate design.
- **Arbitrary source builds and build backends:** first version accepts pre-resolved, pinned wheel closures only.
- **Cross-provider shared Python environments:** default to provider isolation; sharing an environment requires a complete conflict and compatibility solver.
- **Automatic provider migration between implementations:** require explicit user-reviewed plans.
- **Automatic deletion of retained Service data:** never infer consent from package uninstall.
- **Unrestricted dependency downloads at startup:** startup only reconciles already-declared installed state; network provisioning belongs to explicit install/update/repair.
- **General-purpose package scripts/hooks:** unsupported; finite strategies only.
- **Automatic migration of existing package installations and current Integration instance records:** design a separate migration with backup, dry-run, and rollback before enabling the new manager against existing user state.
- **Multiple package indexes/repositories and publisher trust federation:** use declared official upstream sources and SHA-256 pins in the first version; a central publisher identity/signing federation is not required.
- **Cross-platform native artifact strategy:** Python wheel platform tags can be validated for the active interpreter/platform; broader OS package support is deferred.

### Accepted implementation sequence

Each follow-on slice is independently reviewable and has focused acceptance criteria. Sequence may be refined only through an explicit scope decision; keep Slice 02 separate.

1. **Slice A — Provider/requirement manifest contract:** define schema/version migration, strict validation, provider IDs, version ranges, supported kinds/scopes, and legacy dependency compatibility. No runtime provisioning.
2. **Slice B — Installation state store:** persist provider installations, provenance, consumer edges, retention pins, resource identities, and journal records. Add round-trip, corruption, and recovery tests.
3. **Slice C — Resolver and preview plans:** resolve exact provider IDs, version ranges, coexistence, conflicts, deterministic selection, and uninstall impact. Pure planning only.
4. **Slice D — Provider-isolated Python provisioning:** implement the first finite provisioning strategy using pinned/hash-verified wheel closures, safe staging, verification, rollback, and cache policy.
5. **Slice E — Installation Manager package transaction:** coordinate existing package staging/registry operations with provider state and consumer-edge commit/recovery.
6. **Slice F — Integration instance ownership and leases:** add consumer bindings, shared-instance policy, coordinated instance removal, and lease-aware lifecycle while retaining existing IntegrationConfigStore semantics.
7. **Slice G — Managed Service registry/lifecycle:** own Service instances, persistent data identity/retention, aggregate startup/stop, readiness, and leases using the existing ManagedServiceHost.
8. **Slice H — Enablement and Auto-start reconciliation:** aggregate consumer intent, preserve current global/per-Tool settings, and reconcile dependencies without duplicating package processes.
9. **Slice I — Update/remove/repair workflows:** shared-provider impact analysis, transactional provider updates, uninstall previews, cleanup-pending recovery, and orphan reconciliation.
10. **Slice J — Web Search/SearXNG integration:** migrate its package declaration to the accepted contract, provision the pinned runtime through the manager, and verify sharing with a second consumer fixture.

Keep each slice's task list small. A later slice may be split further if a checkpoint would otherwise require a broad code change or a long test run.


#### Persistence and transaction boundary recommendation

The dependency graph, provider installation records, resource ownership/provenance, user retention pins, and durable operation journal must be committed as one coherent manager state. Do not scatter authoritative ownership across package manifests, Integration config, and runtime process state.

The existing package registry remains the package-installation index; IntegrationConfigStore remains authoritative for configured Integration settings/selections; the credential backend remains authoritative for secrets; runtime hosts remain authoritative for live process health. The manager maintains references to these stores and coordinates mutations through a durable operation record. It must not duplicate secret values or make transient process state durable.

For the first implementation, use a dedicated versioned Installation Manager state store with atomic writes and a durable journal. The exact storage backend and migration mechanics are a separate implementation decision to validate against the repository's existing persistence conventions before coding. A transaction records its planned mutations, staged resource IDs, completed steps, commit point, and cleanup-pending work. On restart, reconciliation inspects the journal and actual package/provider/runtime state, then either completes safe cleanup or restores the last committed graph. It must never infer that an unrecorded directory is safe to delete.


### Remaining audit checkpoints

- [x] Trace application-level orchestration that sequences package install, registry registration, update, and uninstall.
- [x] Trace Service host ownership, startup/shutdown orchestration, and how Service instances are identified and shared.
- [x] Trace Integration configuration removal and instance lifecycle during package/component removal.
- [x] Inspect auto-start/enablement persistence and determine how shared consumers currently influence it.
- [x] Record the complete current-state/gap matrix before finalizing the proposed domain model.


## 11. Progress

- [x] Create a separate design-first slice so Slice 02 remains focused on Integration subprocess launch.
- [x] Audit current package manifest, registry, install/update, component dependency, Integration instance, and Service lifecycle contracts against this design.
- [x] Draft the domain/provider/consumer model for review.
- [x] Draft the declarative provisioning and runtime-isolation design for review.
- [x] Draft shared lifecycle and transactional operation design for review.
- [x] Work through the Web Search/SearXNG example and a second shared consumer.
- [x] Define upstream dependency source, exact artifact pinning, SHA-256 verification, and verified cache behavior.
- [x] Define Installation Manager state ownership, write-ahead journal, commit point, and restart recovery rules.
- [x] Audit compatibility with permanent Toolbox Architecture, Integration Connections parent/Slice 02, and active task backlog without changing those documents.
- [x] Remove obsolete package-carried-wheel provisioning instructions from the active task backlog while preserving the existing materializer as interim code.
- [x] Obtain user acceptance of the Installation Manager design and migration boundaries.
- [x] Reconcile accepted architectural decisions into the permanent Toolbox Architecture document.
- [x] Produce small implementation slices from the accepted design.
- [x] Mark this design slice accepted before starting implementation.

## 12. References

- [Permanent Toolbox Architecture](TOOLBOX/TOOLBOX_ARCHITECTURE.md)
- [Toolbox active task backlog](TOOLBOX_NEXT_TASKS_TEMP.md)
- [Integration Connections parent design](TB_INTEGRATION_CONNECTIONS_TEMP.md)
- [Integration Connections Slice 02](TB_INTEGRATION_CONNECTIONS_SLICE_02_INTEGRATION_SUBPROCESS_LAUNCH_TEMP.md)
