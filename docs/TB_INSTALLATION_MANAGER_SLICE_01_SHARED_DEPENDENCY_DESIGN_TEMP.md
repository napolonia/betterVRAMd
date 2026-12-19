# Toolbox — Slice 03: Installation Manager and Shared Dependency Architecture (Temporary)

**Status:** Design first. No implementation is authorized until this design is reviewed and accepted.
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

- [ ] A reviewed domain model for package, provider, installed provider instance, component, configured Integration instance, Service instance, dependency, consumer, and runtime lease.
- [ ] A manifest-level dependency/provider declaration proposal, including stable cross-package references and version constraints.
- [ ] A provider-resolution and conflict policy, including whether/how multiple versions coexist.
- [ ] A clear separation between shared implementation, configured instances, and running processes.
- [ ] A runtime dependency scope/isolation policy.
- [ ] A declarative provisioning strategy contract and initial supported strategy set.
- [ ] An Installation Manager operation model and plan representation.
- [ ] Shared dependency lifecycle, auto-start, active-use, update, removal, and retention rules.
- [ ] Transaction, rollback, crash-recovery, and orphan-reconciliation design.
- [ ] A worked Web Search/SearXNG dependency graph showing how a second consumer shares the same provider.
- [ ] A list of decisions deferred from the first implementation, with explicit reasons.
- [ ] A proposed implementation sequence split into small follow-on slices.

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

### Remaining audit checkpoints

- [ ] Trace application-level orchestration that sequences package install, registry registration, update, and uninstall.
- [ ] Trace Service host ownership, startup/shutdown orchestration, and how Service instances are identified and shared.
- [ ] Trace Integration configuration removal and instance lifecycle during package/component removal.
- [ ] Inspect auto-start/enablement persistence and determine how shared consumers currently influence it.
- [ ] Record the complete current-state/gap matrix before finalizing the proposed domain model.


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

- [ ] Inspect auto-start/enablement persistence and UI/API operations in detail, including behavior when a package contains multiple Tools.
- [ ] Trace component dependency readiness against package enablement and runtime process state.
- [ ] Review package config/credential cleanup and persistent Service data ownership/retention.
- [ ] Record the complete current-state/gap matrix before finalizing the proposed domain model.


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

### Remaining audit checkpoints

- [x] Trace application-level orchestration that sequences package install, registry registration, update, and uninstall.
- [x] Trace Service host ownership, startup/shutdown orchestration, and how Service instances are identified and shared.
- [x] Trace Integration configuration removal and instance lifecycle during package/component removal.
- [x] Inspect auto-start/enablement persistence and determine how shared consumers currently influence it.
- [x] Record the complete current-state/gap matrix before finalizing the proposed domain model.


## 11. Progress

- [x] Create a separate design-first slice so Slice 02 remains focused on Integration subprocess launch.
- [ ] Audit current package manifest, registry, install/update, component dependency, Integration instance, and Service lifecycle contracts against this design.
- [ ] Complete the domain/provider/consumer model.
- [ ] Complete the declarative provisioning and runtime-isolation design.
- [ ] Complete shared lifecycle and transactional operation design.
- [ ] Work through the Web Search/SearXNG example and a second shared consumer.
- [ ] Reconcile accepted architectural decisions into the permanent Toolbox Architecture document.
- [ ] Produce small implementation slices from the accepted design.
- [ ] Mark this design slice accepted before starting implementation.

## 12. References

- [Permanent Toolbox Architecture](TOOLBOX/TOOLBOX_ARCHITECTURE.md)
- [Toolbox active task backlog](TOOLBOX_NEXT_TASKS_TEMP.md)
- [Integration Connections parent design](TB_INTEGRATION_CONNECTIONS_TEMP.md)
- [Integration Connections Slice 02](TB_INTEGRATION_CONNECTIONS_SLICE_02_INTEGRATION_SUBPROCESS_LAUNCH_TEMP.md)
