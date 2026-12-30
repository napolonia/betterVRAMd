# Toolbox Architecture

**Status:** Architecture definition for the Toolbox subsystem. This document describes the implemented system boundaries, ownership, runtime contracts, and enforced behavior.

This is the single permanent architecture document for the Toolbox subsystem and its plugin/Tool execution architecture. It includes the Worker-owned model-turn boundary because that design is an integration contract of Toolbox, not a separate P6 architecture document. Toolbox remains application-owned and is not part of the model Worker.

## 1. Purpose, scope, and product boundary

### Purpose

Toolbox is the application feature and subsystem through which users discover, add, configure, and manage installable plugins and the capabilities those packages provide. It combines a user-facing workspace with application-owned services for package management, component lifecycle, Integration configuration, credentials, and global availability.

A plugin is an installable package that may provide **Tools**, **Integrations**, and package-managed **Services**. A Tool is an executable capability that can be made available to a model during a conversation. An Integration provides a connection to, or capability from, an external service. A Service is a local runtime dependency managed by Toolbox. These are component types within a package, not mutually exclusive plugin categories.

Toolbox exists to make those capabilities manageable and safely usable by the application. It is not simply a renamed Tools menu, nor is it synonymous with the plugin process/runtime that hosts executable components.

### Scope

The Toolbox subsystem and its architecture cover:

- Discovering, adding, validating, installing, updating, and removing plugin packages.
- Describing and managing the Tools, Integrations, and package-managed Services declared by each package.
- Managing component-level enablement, dependencies, readiness, lifecycle, and global availability.
- Managing Integration instances, non-secret configuration, and securely scoped credential references.
- Providing the Manage and Settings workspace for package and component administration.
- Providing the application-side execution boundary used when an eligible Tool is invoked, including interaction with the separately defined authorization, approval, and audit flow.
- Exposing globally available Tools to the chat layer, where each conversation explicitly selects which eligible Tools it may use.

Component dependencies are declared and resolved at component level. Dependencies may connect any component types; the architecture must not assume that Integrations only support Tools or that every component in a package shares the same dependencies. Components remain independently identifiable and manageable even when one depends on another.

### Product and system boundaries

Toolbox is application-owned and runs separately from the model Worker. It does not own model loading, inference, the logical model turn, or model-result continuation. The Worker owns inference rounds and remains in the same logical turn while Tool results are pending or being returned. The Scheduler owns queue dispatch and the decision about when a Worker should Sleep or receive more work; the Worker performs the instructed model lifecycle operation.

The surrounding application has distinct responsibilities that must not be collapsed into the Toolbox UI or plugin runtime:

- The **inference protocol layer** adapts a supported backend/model/template Tool-call format to the application's common structured Tool-call contract. It does not authorize or execute actions.
- The **application orchestration layer** creates the request-scoped Tool catalogue, validates model-returned calls, enforces current availability and policy, coordinates approvals, records Tool events, dispatches execution, and manages the bounded model/Tool continuation contract. For native inference, the Worker owns the logical turn and the application/API transports Tool requests, outcomes, and approval decisions.
- The **client layer** lets users select Tools for a conversation and presents activity and approval state. It does not parse model output or execute Tools.

Global availability is separate from per-chat activation, and both are separate from action authorization. A Tool must be installed, globally enabled, dependency-ready, permitted by current policy, and explicitly selected for the conversation before it can be offered for use. Selection does not itself authorize every action that Tool exposes. Conversation-specific choices and approvals must not silently change global settings or grant access to other conversations.

### Milestone boundary

The P6 first milestone is centered on user-managed, permissioned Tool use in chat through the complete package-to-execution-to-model-result path. It includes the plugin foundation, Toolbox Manage and Settings, the Worker-owned model-turn integration, and the initial useful Tool/Integration capabilities and acceptance needed to prove that path. The repository has implemented and user-accepted the tested native Worker path and core Manage/Settings foundation, but the broader first-milestone scope is not complete. P6 work was paused while Context Management limitations affected the intended Tool workflows. P8 Context Management is now complete and P6 has resumed. Global and per-chat Integration instance selection and chat-specific configuration-value overlays are implemented. The generic built-in/direct HTTP/API adapter declarations and registry foundation are now in place, while executable handlers and operation contracts remain open. Operation-level Cancel and Force Quit for native package-runtime and MCP Integration Tool actions are implemented and user-accepted. The workspace-restricted read-only Files Tool, platform enforcement acceptance, component Force Shutdown, P6's own CLI Tool interaction parity, and VRAM-intensive Tool resource coordination remain open as tracked in the Toolbox backlog. Native MCP STDIO connection management, authorized Tool dispatch, and the installed Web Search chat path have already been implemented and accepted for their tested paths; they must not be listed as unfinished infrastructure.

The current milestone focuses on chat-based Tool use. Agent-specific availability and permissions are not part of this scope; an agent created from a chat must not exceed the capabilities and permissions granted by that parent chat. Persistent global sandbox defaults and per-plugin overrides for package-level plugin runtimes are now implemented with Toolbox Settings controls; Integration and Managed Service processes retain their separate policy paths. Future third-party plugins must remain possible in the architecture, but that does not imply that an unrestricted third-party ecosystem or every future distribution mechanism is already delivered.

This section defines the product and subsystem boundary. Detailed package, execution, authorization, Worker, Scheduler, security, and implementation contracts are specified in the following sections.

## 2. Terminology and domain model

The terms in this section describe distinct domain objects and states. They must not be used interchangeably: in particular, a plugin is a package, a Tool, Integration, or Service is a component provided by that package, an action is an operation exposed by a Tool, and an Integration instance is a configured use of an Integration component.

### Plugin package

A **plugin** is an installable, versioned package managed by Toolbox. Its package metadata identifies the plugin and declares the components it provides. A package may provide Tools, Integrations, and package-managed Services. The package is the unit of distribution and installation; it is not itself a Tool, Integration, or running process.

The architecture must allow packages from trusted built-in sources and, in a future supported distribution model, third parties. That extensibility does not imply that arbitrary third-party packages are currently supported or trusted.

### Component

A **component** is an independently identifiable capability declared by a plugin package. The component types are **Tool**, **Integration**, and **Service**. Components have their own identity, enablement, dependency requirements, readiness, and lifecycle state, even when they are distributed together in one package.

A package's components must not be treated as one indivisible enablement or dependency unit. A component may have no dependencies or may depend on one or more other components, including components of the other types. The package declares these relationships; users do not manually construct the functional dependency graph.

### Tool

A **Tool** is a component that exposes executable capabilities to the application and, when eligible and selected, to a model during a conversation. A Tool is the model-facing capability boundary, not the package that contains it and not necessarily the process that executes it.

A Tool defines one or more **actions**. The application exposes only the eligible Tool definitions in the trusted catalogue for a particular inference request. The model can request an action through the supported structured Tool-call protocol, but the request is untrusted and does not itself grant permission to execute it.

### Action

An **action** is a named operation exposed by a Tool. Each action has a defined input contract and result/error contract, with validation and applicable execution limits. Authorization and approval are evaluated at the action level, rather than assuming that enabling or selecting a Tool automatically authorizes everything it can do.

A Tool may expose actions with materially different effects and risk. For example, a Files Tool could expose separate read, write, and delete actions, each subject to its own policy. The model-facing function name and arguments identify a requested operation; they are not executable authority and must be resolved against the trusted catalogue belonging to the current request.

### Integration

An **Integration** is a component that provides a connection to, or capability from, an external service or system. It may supply functionality used by a Tool, or depend on another component itself. The architecture must not impose a one-way rule that Integrations can only be dependencies of Tools.

An Integration component describes the integration capability and its requirements. It is distinct from any particular configured account, endpoint, workspace, or connection.

### Managed Service

A **Service** is a package-owned runtime component that provides a local process or endpoint required by another component. It is not model-facing, is not an Integration instance, and does not expose actions to the model. A Service declares a constrained application-managed runtime and may be a dependency of an Integration or Tool. Its dependency-ready state requires an application-reported healthy/running runtime, not merely global enablement. Toolbox owns its provisioning, startup/readiness, shutdown, and removal; package metadata does not supply arbitrary shell commands or install hooks.

A Service is distinct from the external system reached by an Integration. For example, a package may contain a local search-engine Service and an MCP Integration that connects to that engine. The Integration depends on the Service, so dependency readiness can prevent the Integration from starting before its engine is ready.

### Integration instance

An **Integration instance** is a configured, identifiable use of an Integration component. An instance holds the non-secret configuration and securely scoped references to credentials needed for that configured connection. Secret values are managed through the credential boundary and must not be treated as ordinary configuration.

A component may support multiple instances where its contract permits them. Instance configuration and lifecycle must remain distinguishable from the package's installation state and the component's global enablement. Exact instance cardinality and configuration schemas belong to the Integration contract, not to this glossary.

### Dependency

A **dependency** is a declared requirement from one component to another component or supported runtime capability. Dependencies are declared per component by the plugin package, can point between any component types, and are evaluated independently for each dependent component.

A dependency affects whether its dependent component can become ready and available. It does not automatically disable unrelated components in the same package. A component with a missing, disabled, or unready dependency is unavailable; another component in that package with no such dependency can remain usable.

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

### Package format and contents

A plugin is distributed as a local **.bvrplugin** package. The container is a platform-neutral ZIP archive; the extension is a naming convention, not proof of file type or validity. The archive contains exactly one authoritative **manifest.json** at its root and zero or more payload files at normalized relative paths.

The package is a data container. Inspection and installation do not run setup scripts, hooks, install-time commands, or executable entrypoints. Payload files are implementation resources whose runtime use is governed by the separately defined plugin host and component contracts. Nested files named manifest.json are ordinary payload; only the root manifest declares the package.

The initial package workflow is local-file based. Online package catalog/distribution, package signing, publisher identity verification, and package-signature/provenance infrastructure remain deferred. Runtime dependency acquisition is a separate Installation Manager responsibility: Section 17 accepts explicit upstream artifact acquisition with pinned SHA-256 integrity metadata. A local package is still untrusted input and local origin is not a trust grant.

### Manifest contract

Each plugin package has one versioned, machine-readable UTF-8 JSON manifest. The initial contract uses **manifest_version: 1** and contains:

- **Plugin metadata:** a stable plugin identifier, display name, semantic version, and optional description and publisher/author metadata.
- **Component inventory:** one root **components** array describing every Tool, Integration, and package-managed Service supplied by the package.
- **Component identity:** a stable component identifier unique within the plugin, a component type (**tool**, **integration**, or **service**), human-readable name and non-empty description, and an explicit dependency array.
- **Tool declarations:** a model-facing Tool identity and one or more individually identified actions. Each action declares its stable identifier, name, description, and permission/policy requirement identifiers.
- **Integration declarations:** an implementation-neutral **integration_type** capability identifier and a separate **adapter_type** implementation-strategy selector. The manifest does not make MCP a component type or require an Integration to use MCP. Supported adapter types are `builtin`, `http.api`, and `mcp.stdio`.
- **Dependencies:** explicit references containing both **plugin_id** and **component_id**. Dependencies belong to individual components and may connect Tools, Integrations, and Services.

A component with no dependencies declares an empty dependency array. References to components in the same plugin must resolve within the manifest. References to another plugin remain explicit external references for package-level dependency resolution; they must not be silently treated as local or discarded.

The manifest is declarative metadata, not executable authority. Permission identifiers describe requirements for later application policy evaluation; they do not grant permissions, create remembered approvals, or override resource scopes. The package cannot define the application's authorization decision.

### Manifest parsing and validation

Manifest parsing and validation are a deterministic, side-effect-free contract boundary. It validates supported schema version, required fields and types, identifier syntax and uniqueness, semantic-version syntax, component types and type-specific structure, action declarations, permission requirement declarations, dependency reference shape and consistency, and rejection of unknown or malformed security-sensitive fields.

The parser rejects duplicate JSON object keys and non-standard JSON constants. Validation enforces bounded input size and nesting depth (initially 256 KiB and depth 32), field/identifier constraints, and actionable errors identifying the affected field or component. It does not import or execute plugin code, access credentials, connect to services, modify the registry, or perform cross-plugin runtime resolution.

Action argument schemas and final invocation/result schemas, Integration configuration schemas, and runtime selection of multiple Integration instances were deliberately deferred from manifest v1 to their respective contracts. They must not be inferred from permission identifiers or invented as manifest behavior.

### Package inspection

Before installation, Toolbox inspects the complete archive read-only and returns a validated manifest plus a deterministic inventory of regular payload files. Each inventory entry records a normalized archive-relative POSIX path, uncompressed size, and CRC-32. Archive-controlled paths are descriptive metadata, never trusted destination filesystem paths.

Inspection rejects invalid or corrupt ZIP data, encrypted members, unsupported compression, duplicate member names, unsafe or platform-ambiguous paths, symbolic links and special file types, file/directory conflicts, missing or misplaced root manifests, and resource-exhaustion conditions. It reads every regular member in bounded chunks to verify decompression and CRC integrity without extracting the archive or executing its contents.

Initial centralized limits are 256 archive entries, 64 MiB compressed archive size, 16 MiB per regular file, 64 MiB total uncompressed payload, 256 KiB manifest size, a maximum 100:1 compression ratio, 1,024 characters per normalized path, and 255 characters per path segment. ZIP_STORED and ZIP_DEFLATED are the supported initial compression methods. Paths use forward slashes, are normalized to Unicode NFC, and are checked for duplicates using Unicode case-folding. Empty directories are not part of the installed file inventory.

### Installation and managed storage

Installation is a user-approved application operation. The caller obtains user confirmation before invoking the installer; the installer itself does not display UI or assume approval. It reopens the selected source package once, validates and materializes from that same open handle, and derives plugin identity and version only from the validated manifest. The original source package remains untouched.

The validated regular-file inventory is written beneath an application-controlled managed plugin root using a private staging directory. Destination paths are independently checked for containment. Files are created exclusively, unsafe links/reparse points are rejected, archive ownership/permissions/timestamps/executable bits are not preserved, and written sizes/CRC values are checked. A per-managed-root exclusive lock serializes cooperating installers. The completed staging directory is committed by same-volume directory rename.

The managed layout is:

```text
<managed-plugin-root>/
  <plugin-id>/
    manifest.json
    <payload files...>
```

The platform defaults are **%LOCALAPPDATA%/betterVRAMd/plugins** on Windows and **$XDG_DATA_HOME/bettervramd/plugins** on Linux, falling back to **~/.local/share/bettervramd/plugins**. The managed root is application-owned and restricted to the current user where supported.

### Registry and source of truth

The installed-plugin registry records which packages are registered as managed installations and where their directories reside. It is not a second editable copy of manifest metadata, an authorization database, or a runtime-state store.

The registry is an application-owned JSON file, separate from plugin payloads and the managed plugin directory: **%APPDATA%/betterVRAMd/installed_plugins.json** on Windows, or **$XDG_CONFIG_HOME/bettervramd/installed_plugins.json** on Linux, falling back to **~/.config/bettervramd/installed_plugins.json**. Its initial independent schema version is **1**; each record stores plugin ID, installed package version, validated relative installation directory, and UTC installation timestamp. Records are unique by plugin ID and written in deterministic order using strict parsing and atomic persistence.

The installed manifest is authoritative for plugin display metadata and component declarations. The registry is authoritative for whether an installation is registered and managed. Discovery revalidates the installed manifest and checks it against the registry record. A registered entry with a missing or invalid directory/manifest is reported as broken; an installed directory without a registry entry is an orphan and must not be automatically adopted or executed. Registry paths are relative and checked for containment and unsafe filesystem objects.

### Transactional install, update, and removal

A user-facing install is one application-level transaction: inspect and validate the source, reject an already registered/installed plugin ID, materialize the package, then register the committed installation. Success is reported only after both filesystem installation and registry persistence succeed. If registration fails, rollback removes only the exact installation directory created by that transaction. Existing installations, registry records, unrelated files, and the original source are never overwritten or removed.

There is no claim of a single portable atomic transaction across the plugin filesystem and registry file. A crash between filesystem commit and registry commit can leave a detectable orphan; a registry record without a valid installation is detectable as broken. Discovery reports these states without silently deleting, adopting, or repairing them.

Updates are package-level operations. They validate the replacement package and preserve existing plugin configuration and credentials automatically, unless a future explicitly designed migration requires user input. An update must not expose a partially written installation or lose the prior valid package on failure. Uninstall is also package-level and offers an explicit choice to retain or delete associated configuration and credentials. Component Start/Stop and per-Tool Auto-start preferences are not package installation operations.

### Explicitly deferred package concerns

Package signing/provenance, online package catalog and package download distribution, and automatic recovery of package-extraction staging/orphans remain deferred. Package-declared Python entrypoints are supported for Tool, Integration, and Service components, but the application selects the interpreter, arguments, environment, working directory, and sandbox policy. Runtime wheel/source artifacts are declared with pinned integrity metadata and acquired by the Installation Manager; package code and setup hooks are not executed during installation. These are distinct from hashes for files carried inside the package archive and the Installation Manager operation-journal recovery defined in Section 17. Cross-platform filesystem behavior and supported-platform enforcement require their own validation; the package contract must not imply acceptance beyond the environments actually tested.

## 5. Components, dependencies, and lifecycle

### Component identity and independent management

A plugin package declares one or more independently identifiable **components**. The component types are **Tool**, **Integration**, and **Service**. A plugin may provide any combination of these types; none is a subtype of another, and the architecture does not impose a one-way dependency hierarchy.

A component is identified by the pair `(plugin_id, component_id)`. Its declared dependencies belong to that component, not to the plugin as a whole. Components without dependencies declare an empty dependency list. Users manage package installation and package runtime controls in Toolbox Manage, while component availability and supported component settings are managed independently where appropriate.

The package-level runtime boundary is intentional: a plugin's Start/Stop control starts or stops the complete runtime for that package. Its declared components are shown within the package's collapsed **Advanced** disclosure. Each Tool component has its own Auto-start preference; that preference does not turn package Start/Stop into a per-component process control.

### Dependency declarations and resolution

Dependencies are declared by the plugin manifest at component level. Each dependency identifies an exact target using both `plugin_id` and `component_id`. Dependencies may connect Tool, Integration, and Service components. A component may depend on zero, one, or multiple other components.

The application builds a deterministic component catalogue from installed packages with validated manifests and resolves dependency readiness against an explicit enabled-component state. An enabled component is dependency-ready only when every declared dependency is present, enabled, and itself ready. Missing, disabled, unavailable, or otherwise blocked dependencies make the dependent component unavailable. Dependency cycles are identified explicitly; cycle members are marked as cyclic and their dependants are blocked through normal readiness propagation.

Resolution is per component, not per plugin. For example, if Tool A depends on Integration C while Tool B has no dependency on C, disabling C makes A unavailable but does not prevent B from being used. The application must not disable unrelated components merely because another component in the same package has an unresolved dependency.

A Tool may depend on an Integration shared with Tools from other plugins. Disabling or removing one plugin must not disable a shared Integration while another enabled Tool still depends on it. The application owns the shared dependency lifecycle and keeps each dependent Tool's readiness accurate.

Where a Tool depends on an Integration component that has multiple enabled instances, instance selection is explicit: a chat-specific selection takes precedence over the global default; absent either, the application may select automatically only when exactly one enabled instance is eligible. Multiple enabled instances without a configured selection remain unresolved and require user selection. An invalid explicit selection fails closed; the application must not guess or silently fall back. Under manifest v1, the dependency names the exact Integration component, not a general capability matched across different Integration components.

### Distinct lifecycle and availability states

The following states are related but must not be collapsed into a single enabled/running flag:

- **Installed:** the package is registered and its manifest and package identity have passed discovery validation.
- **Globally enabled:** the component is permitted to be considered for use under global Toolbox settings.
- **Initialized:** application startup/preflight and component initialization have completed for that component.
- **Runtime state:** the package runtime is stopped, starting, running, stopping, or in a reported failure state, as applicable.
- **Dependency-ready:** all declared component dependencies are present, enabled, and ready, including any required Integration instance selection.
- **Effectively available:** the Tool is currently eligible for a chat or other supported context after global settings, runtime/readiness, dependency, and security-policy checks.
- **Per-chat activated:** the user explicitly selected the eligible Tool for that conversation. This does not change global availability or authorize every action.

A running plugin process alone does not make every Tool in the package available. Likewise, installing or globally enabling a Tool makes it eligible for selection in existing and new chats but does not silently activate it in any chat. Per-chat selection is evaluated against the live catalogue and cannot override global disablement, unresolved dependencies, failed readiness, or security restrictions.

### Startup preflight and Auto-start

Application startup performs a pre-initialization pass over installed packages: discover and validate packages and manifests, build the component inventory, resolve declared dependencies, and check required host/runtime and sandbox prerequisites. Initialization failures are reported against the affected plugin or component and isolated; they must not prevent the main application from starting or make unrelated ready components unavailable.

Auto-start is controlled by two separate settings:

1. A global Auto-start master switch, disabled by default.
2. An independent Auto-start preference for each Tool component.

When the master switch is disabled, startup does not start Tool runtimes for Auto-start. When enabled, API startup considers only validated installed packages and their host-managed Tool Auto-start preferences, after installation-operation recovery and dependency-graph bootstrap have completed and before the API begins serving requests. A package runtime is started once when at least one of its declared Tool components has an exact boolean `true` Auto-start preference. The application starts the required Service dependencies and resolves, connects, and initializes the globally selected Integration instance for each opted-in Tool before reporting that Tool package as running. Only opted-in Tool components are activated by Auto-start, even when a package declares additional Tools. A missing, disabled, ambiguous, invalid, or failed Integration selection is reported as a startup failure and must not leave the Tool marked running. Auto-start failure isolation is per Tool component: one failed Tool must not prevent other opted-in Tools in the same package or other packages from starting. Manual package Start/Stop remains available independently of Auto-start preferences.

Auto-start preference, global Tool availability, global Auto-start master state, and actual runtime state remain separate. A Tool may be globally available without being configured for Auto-start, and Auto-start does not itself select the Tool in any chat.

Startup reporting should expose clear preflight and initialization stages, per-plugin/component progress, failures, and the final Toolbox readiness result. Installed but globally disabled Tools remain installed and discoverable but are not automatically started for chat use.

### Start, stop, disable, and in-use behavior

Toolbox Manage provides package-level Start/Stop controls. Starting a package starts the runtime components belonging to that package together; stopping it stops that package runtime. These controls are distinct from package installation, update, and uninstall operations, and from each Tool's Auto-start preference.

A component must not be normally disabled or shut down while another component is actively using it for an execution. The normal action is blocked until active use completes. The user may explicitly choose **Force Shutdown** to terminate dependent active operation(s) before shutting down the component. The exact confirmation and cleanup/error presentation remains a user-facing implementation concern; the architectural requirement is that interruption is explicit and the affected operations receive accurate terminal outcomes.

Component Force Shutdown is not the same as cancelling or force-quitting an individual Tool operation. Operation cancellation and Force Quit are separate controls and lifecycle paths. Neither a component shutdown nor an operation-control request may silently retry work.

### Failure isolation and recovery

Readiness and runtime failures are reported at the narrowest affected component or package boundary. A broken package, failed component initialization, unavailable dependency, or failed runtime must not silently become available and must not disable unrelated components. The application preserves actionable status/error information and recomputes dependent readiness when component state changes.

The application owns startup, dependency resolution, package runtime orchestration, and shutdown. Plugin code cannot rewrite the dependency graph, mark itself ready, or grant itself availability. A component becomes eligible only through application-validated package metadata, current managed state, dependency resolution, runtime/readiness checks, and applicable policy.

## 6. Integration architecture

### Integration implementation strategies

The betterVRAMd Integration model is independent of any one connection protocol. A Tool depends on an Integration component through the declared component dependency contract; the application resolves the appropriate configured Integration instance and supplies the capability through the trusted Tool invocation path.

The architecture supports three implementation strategies that may coexist. The manifest's `adapter_type` selects one of these strategies; `integration_type` remains the capability identity and is never used as a transport selector.

- **`builtin` Integrations:** maintained by betterVRAMd for capabilities whose implementation and lifecycle should be controlled directly by the application.
- **`http.api` Integrations:** connect to external services where a direct protocol is appropriate or no suitable MCP server exists.
- **`mcp.stdio` Integrations:** use betterVRAMd's native MCP adapter and server-connection subsystem to connect to MCP-compatible servers.

The application-owned adapter registry currently recognizes all three types. MCP STDIO is connected to its existing executable implementation. Built-in and direct HTTP/API are registered as adapter choices but do not yet have operation handlers; dispatch through either type fails closed. Legacy manifests that predate `adapter_type` retain the existing MCP behavior through a compatibility default. New non-MCP Integration declarations must state their adapter type explicitly.

MCP is a native betterVRAMd capability, not a requirement imposed on plugins and not an installable plugin users must add to obtain MCP support. The MCP subsystem may be internally modular or plugin-like, but it is not thereby a user-installed plugin package. First-party and third-party plugins use the same betterVRAMd plugin contract; neither is required to implement or expose an MCP server.

The application and plugin/Integration runtime are local. An Integration may connect to a remote service when that is its purpose; the remote endpoint is the service being accessed, not a separately hosted betterVRAMd Integration runtime.

### Stable Tool interface and MCP adaptation

Tools must not depend on the implementation strategy behind an Integration. For example, a Web Search Tool can present the same betterVRAMd Tool/action contract whether its service access is implemented by a built-in adapter, a direct provider API, or an MCP server.

MCP server capabilities are not exposed directly to the model as an uncontrolled collection of remote operations. The adapter maps discovered MCP capabilities into betterVRAMd's Integration and Tool model. The application wraps or maps operations through its own Tool definitions, so model-facing schemas, action invocation, availability, authorization, approval, and event handling remain governed by the same trusted application path used by built-in and direct-API-backed Tools.

The MCP adapter is a connection and capability-translation boundary. It is not the plugin execution authority, Tool authorization service, or model-facing protocol. The model receives only the eligible betterVRAMd Tool definitions selected for its current chat, not raw server capabilities or Integration ownership details.

The application-owned Integration adapter registry exposes a protocol-neutral invocation contract. Each registration declares whether it is application-hosted or uses a managed process. Its current MCP registration wraps the existing MCP connection manager without changing process identity, configuration fingerprinting, leases, credential delivery, or shutdown. The generic `builtin` and `http.api` registrations are application-hosted choices and intentionally have no executor yet; merely declaring or configuring an unused instance starts no process and makes no network request. The existing manifest action mapping that names a remote MCP `tool` remains MCP-specific; a future non-MCP Tool must define an explicit bounded operation contract before an executor is added. In particular, `http.api` must not become an arbitrary method/URL/header/body request surface, and network-target/SSRF policy must be defined before HTTP execution is implemented.

The first milestone includes backend MCP adapter and server-connection support, including mapping MCP capabilities into the betterVRAMd Integration/Tool model. The complete Toolbox UI for adding and managing MCP servers may follow later. Built-in and direct HTTP/API adapter options are part of the extensible Integration architecture, but no product Tool needs to consume them yet; their executable handlers and operation contracts are deferred until a concrete Tool requires them. Additional connection mechanisms may be added without redesigning the Tool interface.

### Integration components and instances

An Integration component is the manifest-declared capability boundary and may have multiple configured **Integration instances**. Each instance has a stable instance ID scoped to its exact Integration component reference, together with enabled state, non-secret configuration, and credential bindings. Multiple instances of the same component may coexist when different contexts require separate service endpoints, configuration, or credentials.

A Tool declares its dependency on an exact Integration component reference under manifest v1. The application resolves the Tool's instance selection using this precedence:

1. A valid per-chat instance-selection override.
2. A valid global default selection.
3. Automatic selection only when exactly one enabled, dependency-ready instance exists.

If no enabled instance exists, the dependency is unavailable. If multiple eligible instances exist and neither a chat override nor global default selects one, the dependency remains unresolved and requires an explicit selection. An invalid, disabled, stale, or otherwise unavailable explicit selection fails closed; the application must not silently choose another instance. Capability-based matching across different Integration components is deferred beyond manifest v1.

An Integration may be shared by Tools from different plugins. The application owns the shared connection and instance lifecycle. Disabling or removing one plugin must not make an Integration unavailable while another enabled Tool still depends on it. The shared instance remains in use until its final active operation releases its usage lease. Normal removal is blocked while active-use leases remain; forced interruption or shutdown is a separate explicit lifecycle operation.

### Configuration, defaults, and schema evolution

Integration instance configuration is application-owned, JSON-compatible, and separate from Tool component settings. A component may declare an optional JSON Schema Draft 2020-12 `config_schema` describing each Integration instance's non-secret configuration. Schema declarations are bounded and validated; remote schema references are rejected and local references must resolve. A component without a schema remains valid.

Configuration is validated against the current declared schema before it is persisted or selected. Declared defaults may be applied explicitly to a copy of the candidate configuration; defaults are not silently injected during reads and must not overwrite existing values. A later schema change that invalidates saved values does not rewrite or discard them. Such a configuration is marked invalid or requiring migration and cannot be selected until the user or application performs an explicit, successful migration. Migration is not run from plugin-supplied code and is not automatic. Failed migration leaves the original saved configuration intact.

Global Integration instance configuration and chat-specific configuration-value overlays are separate scopes. A chat inherits the saved instance configuration for fields it has not overridden; its sparse overlay is merged recursively and validated against the declared schema. Effective configuration and its deterministic fingerprint are resolved before connection lookup. A process is immutable for one `(plugin_id, component_id, instance_id, effective_config_fingerprint)` identity: different chat-effective configurations use isolated processes/connections, while identical effective configurations may reuse one. Overlay writes never mutate the saved instance configuration or another conversation. This is distinct from chat-specific Integration *instance selection*, which chooses which instance is used.

### Credentials and private delivery

Credentials are configured as part of adding or configuring the plugin/Integration that requires them. The Tool does not collect duplicate credentials of its own; it consumes the Integration capability configured for its dependency. A plugin may request additional credentials when a newly added or enabled Integration requires them, and that Integration remains unavailable until the user supplies them.

The application stores secrets in the native credential store and persists only opaque, versioned credential references in Integration configuration. References are scoped to the owning plugin and checked for ownership during binding and resolution. Ordinary configuration values, logs, API responses, and JSON-RPC messages must not contain secret material. Removing an Integration instance removes its bindings but does not implicitly delete the underlying credential; credential retention/removal is an explicit lifecycle decision.

Resolved credentials are short-lived and held in a scoped bundle associated with the Integration usage lease. Secret material is delivered only through a dedicated private binary channel bound to the owning plugin and exact child process. It must never be passed through plugin stdio/JSON-RPC, command-line arguments, environment variables, ordinary files, or logs. Temporary buffers are cleared and leases/channels are released on every success and failure path.

The credential store, Integration credential binding/resolution, and Linux private delivery path are implemented. The Integration launcher creates the socket pair, passes only the child endpoint into Bubblewrap, waits for the trusted bootstrap handshake, authenticates the actual sandbox sender with kernel peer credentials, and delivers a bounded frame bound to the selected Integration component and instance.

### Current implementation boundary

The current foundation includes Integration component identity, dependency resolution, instance identity and deterministic selection, active-use leases, application-owned persistence, schema validation/default application, explicit schema migration, credential references, native credential storage, and authenticated Linux credential delivery to the exact Integration sandbox process. The application also exposes an Integration instance management API for listing, creating, inspecting, replacing, and removing configured instances. The API derives Integration type and cardinality from the installed manifest, enforces single-instance cardinality atomically in the store, redacts credential-binding references from responses, and blocks mutation while an instance is in active use.

The application has a separate Linux Integration subprocess path. It resolves an installed component entrypoint and provider-isolated Python environment, starts committed Service dependencies first, and injects their loopback endpoints through the generic `BETTER_VRAMD_SERVICE_ENDPOINTS` environment contract. The Integration process owns its Service references until it exits or is stopped; package update/removal stops the Integration before mutating its package. The native MCP STDIO client is wired through the persistent Integration connection manager and authorized Tool invocation path. Integration instance selection, chat-specific effective configuration, and active-use leases cover real dispatch, and the installed Web Search Tool → MCP Integration → managed SearXNG Service chat path has been user-verified. The Toolbox Integrations subview manages named instances using each component's declared configuration schema; it respects single/multiple cardinality and exposes independent per-instance enablement. Chat Configure provides sparse configuration overlays with inherited values and reset actions. Package/provider update, uninstall, shared-resource retention, journal recovery, and startup/shutdown ordering have focused lifecycle test coverage.

## 7. Tool definition and invocation contract

This section defines the contract between a model-facing Tool catalogue, structured inference calls, and the application-owned invocation path. A Tool definition describes what the model may request; it is not an executable capability or an authorization grant. The application constructs and retains the trusted definitions for each request, validates every returned call, and dispatches only through the application-owned Toolbox boundary.

### Tool and action definitions

A Tool is a component that exposes one or more named actions. Each action is an independently identifiable operation with its own human-readable name and description, input contract, and declared permission requirements. The plugin manifest declares the Tool and its actions, but the manifest remains descriptive metadata:

- Action identifiers and model-facing function names are stable references, not authority.
- Declared permission identifiers describe requirements for application policy evaluation; they do not grant those permissions.
- An action may declare an empty permission list when no action permission is required. Resource scope and execution policy remain independently enforced.
- Actions within one Tool may have different effects and risk. The application must not treat Tool selection or global enablement as blanket authorization for every action.
- The model-facing input schema describes the JSON object accepted for that action. It is used to validate arguments before dispatch; it does not replace policy checks or resource validation.
- Tool and action descriptions should be concise and useful to the model. The application must not accept model-supplied definitions, schemas, permission declarations, or implementation references as replacements for installed, validated metadata.

The package manifest is the source of declared Tool/action identity and descriptive metadata. Runtime availability, current policy, Integration selection, authorization, and execution are resolved by betterVRAMd at invocation time.

### Trusted request-scoped catalogue

For each inference request, application orchestration builds a private, request-scoped catalogue from the live application state. The catalogue contains only Tools that are:

1. Installed and registered from a validated package.
2. Globally enabled and operationally ready.
3. Satisfied in their declared component dependencies.
4. Eligible under current application policy.
5. Explicitly selected for the conversation.

The catalogue contains the model-facing Tool/action definitions and the trusted internal mapping from each exposed function name to its installed plugin, component, and action identity. That mapping is held by the application and is never supplied by the client or inferred from model arguments.

The catalogue is tied to the originating inference request and its logical turn. A returned call must resolve against that exact catalogue snapshot. The application must not resolve a name against a newer or unrelated catalogue, accept a client-provided replacement, or allow a stale chat selection to preserve execution authority after a Tool becomes unavailable. Current availability and policy are checked again immediately before dispatch.

Only the selected eligible definitions are sent to the model. A Tool not present in the request catalogue cannot be invoked in that request, even if the model knows its name or emits a syntactically valid call for it.

### Structured model-call contract

Tool use is accepted only through a supported backend/model/template structured Tool-call protocol. The inference adapter translates that native protocol into a backend-independent representation. The common representation distinguishes ordinary assistant text and reasoning from zero or more structured Tool calls. Each call contains:

- A bounded call identifier used to correlate the request and its eventual outcome.
- The opaque model-facing function name supplied by the trusted request catalogue.
- A JSON-object argument value.

The adapter owns native protocol parsing and the reverse formatting needed to return Tool-call history and results to the model. It does not own the catalogue, authorization, approval, or execution. The model's call is an untrusted request, not authority.

Ordinary prose, JSON-looking assistant text, fenced code, or text heuristically resembling a function call is never executable. A backend/model/template combination without a verified structured-call adapter must fail clearly or operate without Tool support; betterVRAMd must not invent a prompt/parser fallback or silently interpret assistant text as a call. Supplying Tool definitions also does not require the model to invoke one: an ordinary assistant response remains a valid outcome.

The application validates call identifiers, function names, argument shape, and the complete returned call batch against the exact request catalogue before dispatch. Unknown names, malformed calls, invalid arguments, duplicate/corrupt correlations, or calls outside the request's allowed set fail closed before side effects. Where a response contains multiple calls, validate the complete batch before starting any of them so a malformed later call cannot leave an unintended partial dispatch.

### Invocation and execution boundary

After structural and schema validation, each call is resolved to the trusted installed action and passed through the shared application-owned invocation path. The application, not the client, model, or plugin, is responsible for:

- Rechecking current package/component availability and dependency readiness.
- Resolving the action's declared requirements against application policy and the current conversation context.
- Enforcing resource scope independently of action permissions.
- Obtaining any required user approval under the scoped authorization model.
- Selecting the configured Integration instance required by the component dependency.
- Applying execution, concurrency, argument, result, and resource bounds.
- Recording the durable Tool event lifecycle and correlating it with the originating call and logical turn.
- Dispatching the action to the managed plugin runtime or appropriate built-in/direct/MCP-backed implementation.
- Returning a defined outcome to the model-owning Worker.

WebUI and CLI use this same invocation contract. Neither client parses model output, resolves plugin identities, authorizes actions, executes plugin code, nor implements a separate Tool loop. A user-directed request to use a Tool and a model-initiated request use the same trusted path and checks.

The plugin runtime receives only the specific action invocation and bounded context authorized for it. It cannot change the catalogue, expand its permissions, approve its own request, select arbitrary credentials, or control model residency. A plugin returns a bounded result or a defined execution failure; the application remains responsible for validating and recording that response.

### Arguments, results, and errors

Arguments are JSON objects validated against the action's trusted input contract before any side effect. Missing required fields, wrong types, additional fields prohibited by the schema, invalid identifiers, or values outside declared constraints are rejected as invalid input. Validation must be deterministic and performed by the application boundary, not delegated solely to plugin code.

A completed action returns a structured outcome correlated to the original call identifier. The outcome distinguishes successful completion from a Tool-level failure or denial and carries only the bounded result or safe error information intended for the model. Results are not executable instructions and cannot alter the trusted catalogue or policy. Secrets, credential material, and internal host details must not be copied into model context, conversation history, or ordinary logs.

Errors must preserve the boundary that failed. At minimum, the application distinguishes malformed/unknown calls, invalid arguments, unavailable components or dependencies, authorization/approval outcomes, dispatch/runtime failures, execution-limit failures, and result/transport failures. A Tool-level failure is returned to the Worker as that call's outcome so the model can interpret it and decide what to do next; it does not automatically terminate the logical inference turn. Failures of the Worker/transport or loss of the logical turn are application-level failures and must not be misrepresented as a successful Tool result.

No invocation is silently retried. A retained completed result is not re-executed during history restoration or application restart. Pending approval and in-progress operations follow the durable event and restart rules in Section 8.

### Bounds and continuation

Invocation is bounded by application-controlled limits covering, at minimum, call count and continuation rounds, argument and result sizes, execution duration, and concurrent work. Exact values and configuration surfaces are implementation policy, not plugin-controlled values. A plugin declaration or model argument cannot raise these limits. Cancellation and Force Quit are operation controls; they are distinct from stopping or force-shutting down a Tool/Integration component.

A Tool result is correlated to its originating call identifier and returned through the inference adapter's native continuation format. The model-owning Worker appends the assistant Tool-call message and corresponding Tool result to the same logical turn, then continues inference. It may make further Tool calls before producing its final answer. An approval wait, active Tool execution, or intermediate inference round does not complete the logical turn and does not trigger automatic model Sleep.

The Worker owns inference rounds and Tool-result continuation; the application/API transports Tool events and approval outcomes; Toolbox performs the separate authorized execution; and the Scheduler decides whether the Worker should Sleep only after the logical turn completes and queued/active work has drained. This is the Worker-owned flow detailed in Section 11 and its preserved Mermaid architecture and turn-flow diagram.

## 8. Authorization, approvals, and audit events

Authorization is an application-owned decision made for each action invocation. Package metadata, model output, Tool selection, plugin code, and client requests are inputs to that decision; none of them can grant themselves authority. The application evaluates authorization immediately before dispatch and preserves the decision and operation lifecycle as conversation events.

### Independent access gates

A Tool action is eligible to execute only when all relevant gates are satisfied. These gates are distinct and must not be collapsed into one enabled/approved flag:

1. **Installed and registered:** the plugin package is managed by the application and its manifest is validated.
2. **Globally available:** the component is globally enabled for chat use and its runtime and dependencies are ready.
3. **Activated for the conversation:** the Tool is explicitly selected for the current chat. Global enablement makes it eligible for selection; it does not automatically activate it in chats.
4. **Action authorized:** the exact action is permitted by the application policy and any required approval has been granted in the current execution context.
5. **Resource scope satisfied:** the action remains within the independently enforced filesystem, network, process, and other resource boundaries.

A per-chat selection cannot override global disablement, missing dependencies, failed readiness, or security restrictions. Likewise, selecting a Tool does not authorize all of its actions. Action permissions are declared per action, and enabling a Tool never creates a blanket grant. Resource scope is enforced separately: an action approval cannot widen sandbox access or grant access to resources outside the configured scope.

### Action policy and approval defaults

The application owns the permission vocabulary and policy interpretation. Permission identifiers in the manifest are declarations, not grants. The authorization layer resolves the action identity and permission declaration from the currently installed manifest; it does not trust a model-supplied identity, plugin-provided approval flag, or caller-supplied approval boolean. Unknown or invalid permission declarations fail closed.

The default policy requires user approval for ordinary actions, including actions whose declared permission list is empty. An empty list is not an implicit authorization. The agreed Web Search exception is narrowly application-controlled: a trusted application-owned allowlist may designate the specific Web Search action for automatic approval once Web Search is enabled in the chat. A plugin cannot declare itself auto-approved, and no manifest field can create this exception. Until the application registers a trusted action in that allowlist, the default remains approval-required.

Destructive or otherwise sensitive actions remain subject to the same application policy. A remembered approval is an explicit user choice, not a plugin or model decision. There is no global “Always allow” grant and no blanket grant for every action in a Tool or plugin.

### Approval decisions and scope

When an action requires approval, the application creates a bounded pending request for the exact invocation. The prompt identifies the Tool and Action and presents the requested arguments in an expandable, initially collapsed view. The user can choose:

- **Allow once:** authorize only this exact pending invocation.
- **Always allow:** remember approval for this exact action within the current chat, or within a specific configured agent when agent identity support exists.
- **Deny:** do not execute the pending action.

Remembered approvals are bound to the exact action identity (plugin, component, action, scope type, and scope ID) and to a fingerprint of the normalized permission declaration. A change to the action's permission declaration invalidates the remembered grant. Grants do not transfer between chats or agents, do not become global, and do not authorize sibling actions. The application provides review and exact-action revocation of remembered grants.

Pending approval requests and Allow-once tokens are bounded, expiring, in-memory state. They are not restored after application restart. Remembered approvals are persisted separately from conversation records in a dedicated approval store, so deleting, branching, or restoring a conversation does not silently erase, copy, or transfer an authorization grant. The application validates the trusted chat/agent identity; the model, plugin, and client cannot choose an arbitrary scope identity.

Agent-scoped records are part of the authorization identity model, but agent-specific availability, management UI, and approval review remain deferred until a trusted configured-agent identity and agent feature exist. Current behavior is chat-based.

A denial prevents dispatch and does not resume or retry the denied action. The denial outcome may be relayed to the originating Worker as the result of that call so the model can continue the same logical turn and explain or adapt. This is not permission to execute the denied action, nor does it restart the pending action. The Worker-owned continuation and approval relay are described in Section 11.

### Durable Tool activity and audit history

Tool calls and outcomes are first-class conversation events, not transient UI decorations. The event record preserves the relationship between the user request, logical Worker turn, model Tool call, application invocation, and any approval request. The application owns event identity and state transitions; clients render and relay decisions but cannot create trusted execution records or change authorization state directly.

The event lifecycle distinguishes approval waiting, execution, and terminal outcomes. Persisted records represent pending approval, running, completed, failed, cancelled, or interrupted work. A user denial is persisted as a cancelled event with a `user_denied` outcome; the Worker-facing Tool result is labelled denied. The same activity identity is updated as an operation moves through its lifecycle so that a live approval or terminal result remains attached to the original Tool call. Raw arguments and results are hidden by default in the conversation UI and may be expanded for inspection. Secrets and credential material are excluded from conversation history and ordinary logs; only bounded, appropriately sanitized information is retained for model continuation and user visibility.

Event correlation must remain exact across API transport and Worker IPC. The approval request maps to the originating request, native Worker turn, durable Tool event, and model Tool-call identifier. Resolving an approval can deliver an outcome only to that original pending invocation and turn. Duplicate or stale resolutions are rejected; one pending action cannot be used to resolve another call. The API transports events and user decisions, while the Worker owns the logical inference turn and receives the correlated Tool outcome.

### Restart, recovery, and replay safety

Conversation history preserves completed Tool activity and its result, but restoring history never re-executes an action. A pending approval is not carried across restart and must be requested again if the user later explicitly initiates the operation. An operation that was running when the application stopped is marked interrupted; it is not resumed or automatically retried. No operation is silently retried after a timeout, transport failure, denial, or uncertain dispatch outcome.

Remembered approval grants survive restart in their separate store, subject to current action identity and permission-fingerprint validation. They do not make a pending operation durable or authorize replay of a historical Tool call. Explicit user intent is required to run an action again.

### Ownership and enforcement invariants

- The application authorization service is the sole authority for action approval and dispatch eligibility.
- The plugin runtime receives an invocation only after application checks succeed; it cannot approve itself or expand its effective permissions.
- The sandbox independently enforces resource boundaries, even after an action has been approved.
- WebUI and CLI use the same authorization and invocation path. A client only presents approval controls and relays the user's decision.
- The Worker remains in the same logical turn while approval is pending or a Tool is executing. A Tool call, approval wait, denial outcome, or Tool result is not by itself logical-turn completion.
- The Scheduler makes the automatic Sleep decision only after the Worker reports logical-turn completion and queued/active work has drained.


## 9. Plugin process and sandbox architecture

Plugin code executes outside the betterVRAMd application process. This boundary applies to first-party and any future third-party plugins alike: a plugin crash, hang, or termination must not take down the application or give plugin code authority over application state. Process separation is necessary but is not itself a permission system. The application owns the effective sandbox policy and must enforce it before plugin code runs.

### Process and runtime contract

A plugin package may declare an optional manifest runtime entrypoint. The currently supported process runtime is Python; the manifest may identify a package-relative Python file but cannot choose the interpreter, command-line arguments, working directory, environment, handles, or operating-system permissions. Declarative-only packages remain valid but cannot be started as processes. The application resolves the entrypoint from the authoritative installed-plugin registry, validates the installed path and its components, and supplies the trusted interpreter and runtime roots.

Each installed plugin Tool runtime has at most one application-supervised plugin process host. That host owns plugin initialization, Tool action invocation, status, shutdown, and plugin JSON-RPC connection cleanup. Runtime startup is transactional: the host is not reported as running until the sandbox has started, the private credential channel has authenticated the child, and the plugin protocol initialization has succeeded. Concurrent start/stop and package mutation are serialized. Updates and uninstall must not race a live plugin process.

The process protocol is JSON-RPC 2.0 over bounded newline-delimited messages on dedicated standard-input and standard-output pipes. Standard output is protocol-only; standard error is kept separate for diagnostics. Requests and responses are correlated, payloads and outstanding work are bounded, and malformed frames, mismatched IDs, remote errors, process exit, or transport failure are surfaced as controlled runtime failures. The host does not accept arbitrary commands or method names from API callers: it invokes only actions declared by the currently installed manifest through the application-owned invocation path.

The runtime service owns process supervision and shutdown. It permits one host per plugin, refreshes state after unexpected exit, and does not silently restart a failed plugin. The Bubblewrap launcher is started and supervised from the main application process, not from a WebSocket-bound thread; closing a WebSocket therefore does not terminate the launcher’s parent or implicitly own the sandbox process lifetime. Shutdown attempts graceful protocol shutdown, then termination, then forced process-tree cleanup. If the process cannot be confirmed exited, the service blocks restart and package mutation rather than assuming the process is gone. API shutdown closes request admission, drains in-flight requests, and then stops plugin hosts.

Package-declared Integration processes use a separate application-owned host per immutable Integration instance/effective-configuration identity. Starting a Tool component starts its required Service dependencies first, resolves the Tool's globally selected enabled Integration instance, and connects/initializes that exact Integration process before reporting the Tool as running. Auto-start performs the same sequence for each Tool component whose Auto-start preference is enabled; a missing, disabled, ambiguous, or invalid Integration selection makes that Tool startup fail rather than leaving it partially started. A chat-specific Integration override is a separate instance/configuration identity and is started when that chat activates the Tool with that override. Integration processes use the manifest-declared entrypoint and selected provider environment, perform a private credential-channel handshake bound to the exact sandbox process, and do not speak the plugin JSON-RPC protocol. Their stdin/stdout are reserved for the Integration transport (including MCP STDIO); stderr remains diagnostic. The application starts committed Service dependencies before launch, supplies the non-secret effective configuration and generic provider-ID-to-endpoint map through allowlisted environment variables, and delivers instance-bound credentials only through the authenticated private binary channel. The trusted bootstrap exposes the received values to the entrypoint as the reserved `__bettervramd_credentials__` mapping of credential names to bytes. Secret values never enter environment variables, arguments, files, MCP messages, or logs. The authenticated credential channel is one-shot and closes immediately after startup delivery; the process retains its Service references until it exits or is stopped. Package update/removal is serialized against Integration activation and stops those children before package mutation.

### Application-owned sandbox policy

The effective policy is resolved by betterVRAMd, not by plugin metadata or plugin code. It consists of filesystem grants and explicit capability decisions for network, process execution, environment variables, system information, device/hardware access, clipboard, desktop automation, and resource limits. A plugin cannot request or expand its own effective permissions at runtime.

The restrictive baseline provides read-only access to the installed package and trusted runtime, and read/write access only to that plugin's private data and workspace. Application workspace and other host paths are not granted by default. Network, child-process execution, environment variables, system information, device access, clipboard, and desktop automation are denied by default. Additional filesystem access or other capabilities require explicit application/user policy. Broad or full-access overrides must be presented honestly as relaxing the corresponding isolation; removing a per-plugin override returns that setting to the current global default.

The policy model supports persistent application-owned global defaults and sparse per-plugin overrides. The store is separate from plugin-authored configuration, uses a private atomic JSON file, rejects corrupt or unsafe state, and fails closed if policy cannot be loaded. Resolution order is the fixed application baseline → global defaults → explicit per-plugin override; omitted plugin fields inherit the global value. The Toolbox Settings view exposes global network, child-process, application-provided environment-variable allowlist, open-file and CPU-time controls, plus per-plugin inherit/allow/deny, environment allowlist and custom resource-limit controls. The plugin environment is cleared by default; the allowlist only permits variables explicitly supplied by the application and never inherits the host environment. A per-plugin resource-limit override replaces the global resource-limit set. The UI's effective-policy summary identifies both the resolved value and whether it comes from the restrictive baseline, global default, or plugin override, and describes the policy used on the next package-runtime start; changing settings does not mutate an already-running process.

The initial filesystem baseline remains application-owned and fixed: installed package read-only, private plugin data read/write, and private plugin workspace read/write. This slice does not permit custom filesystem roots. System information, device access, clipboard and desktop automation remain denied and unsupported. Memory and process-count limits still require a configured delegated cgroup v2 root; the settings UI does not expose them in this slice. Integration and Managed Service process policies are deliberately outside this persistence system and remain on their existing independent launch paths. Runtime execution remains disabled by default, and unsupported platforms or missing enforcement prerequisites still fail closed.

### Linux enforcement and resource limits

The implemented Linux backend composes several independent controls before plugin code is imported or executed:

- **Bubblewrap** constructs a minimal filesystem and namespace view, including user, PID, IPC, UTS, and mount isolation. Network namespace isolation is applied when network access is denied. The installed package and trusted runtime are mounted read-only; only the plugin's private data/workspace and explicit grants are writable. For network-enabled processes, the launcher additionally exposes only the host resolver metadata files (`/etc/resolv.conf`, `/etc/hosts`, and `/etc/nsswitch.conf` when present) as read-only mounts, with matching exact-path Landlock read grants. It does not expose the host's full `/etc` tree.
- **Landlock** applies an additional monotonic filesystem restriction using descriptor-relative, no-follow path handling. It does not widen Bubblewrap mounts or grants.
- **seccomp** denies dangerous kernel interfaces and applies policy-specific network and process-creation restrictions. It is a capability-denial filter, not a complete syscall allowlist, and is used alongside the other controls.
- **no_new_privs**, a cleared/minimal process environment, and tightly controlled inherited descriptors reduce privilege and ambient host access.
- A trusted application-owned bootstrap applies Landlock and seccomp before importing plugin code, authenticates the private credential endpoint, and runs the declared entrypoint in-process. The launcher validates Bubblewrap and the required kernel/library capabilities at runtime rather than inferring support from a kernel version.

Resource limits must be described by the mechanism that actually enforces them. The Linux launcher applies configured CPU-time and open-file limits through `RLIMIT_CPU` and `RLIMIT_NOFILE` before plugin code starts. `cpu_seconds` is a cumulative CPU-time budget, not a CPU percentage or scheduler quota. A CPU-share/quota control is not currently implemented. Per-plugin memory and process-count caps use a delegated cgroup v2 leaf with `memory.max` and `pids.max`; the application does not create delegation or enable controllers outside the explicitly configured delegated root. The launcher places the process into that leaf before Bubblewrap and plugin code start, and uses `cgroup.kill` for process-tree termination where available. It deliberately does not pretend that `RLIMIT_AS` is a hard memory cap or that `RLIMIT_NPROC` is a per-plugin process cap.

Configured limits are mandatory: if the required mechanism or delegated controller is unavailable, launch fails closed. An unset optional limit is different from a configured limit that the platform cannot enforce. The Linux capability probe and real Bubblewrap acceptance were user-validated on WSL, including filesystem/network/process denial, credential authentication, and process-tree cleanup. Cgroup v2 limit application, placement, and cleanup have focused tests using controlled fixtures, but a real writable delegated cgroup v2 subtree and actual kernel memory/process enforcement have not been demonstrated in the user's WSL environment. The presence of a `cpu` controller in the probe is not evidence that a CPU quota is applied.

### Credentials and private channels

Secrets remain in the application's credential store and are separate from ordinary plugin configuration. The model, conversation history, logs, process arguments, and environment variables must never receive credential values. A plugin receives only the credentials required for an authorized Integration/action through a private, bounded, process-bound channel.

The implemented Linux channel uses an inherited private Unix-domain socket pair. The host authenticates the plugin-side sender using kernel-supplied peer credentials and verifies the expected process identity before delivering a bounded credential frame. The launcher passes only the intended child endpoint, not the host endpoint, and the trusted bootstrap binds the channel to the authenticated sandbox process. The channel is not ordinary JSON-RPC and must not be replaced with secrets in stdio, environment variables, command-line arguments, or files accessible to the plugin.

The credential abstraction is intended to use native secure stores on supported operating systems (Windows Credential Manager; Linux Secret Service or KWallet where available). If a secure store is unavailable or cannot be unlocked, the application must report that secure credential handling is unavailable rather than falling back to plaintext. The Linux private-channel implementation is present; a Windows sandbox and corresponding protected credential transport are not implemented.

### Platform support and fail-closed behavior

The production runtime service currently constructs the Bubblewrap launcher only on supported Linux environments and only when plugin runtime execution is explicitly enabled. Runtime execution is disabled by default. Missing Bubblewrap, failed namespace preflight, unsupported Landlock/seccomp requirements, invalid policy or paths, unavailable configured cgroup enforcement, or credential/protocol handshake failure prevents launch. There is no direct-subprocess or reduced-isolation fallback.

Windows enforcement remains future work. The agreed design direction is a native AppContainer process, explicit filesystem ACLs, Job Object containment and supported resource limits, a minimal environment/handle list, and a named credential pipe restricted to the application and exact AppContainer identity. This is a design direction, not implemented platform support. Other operating systems and additional plugin runtimes likewise require their own explicit, reviewed enforcement contracts.

### Current implementation boundary

Implemented and focused-test/user-validated foundations include the Linux Bubblewrap/Landlock/seccomp launch path, registry-backed runtime resolution, the authenticated private credential channel, bounded JSON-RPC process connection, one-host-per-plugin runtime service, API lifecycle operations, and graceful-to-forced process cleanup. Real WSL acceptance verifies the integrated Linux sandbox denials and process-tree cleanup.

The application launches package-declared Integration subprocesses through the same Linux Bubblewrap/Landlock/seccomp substrate and uses the private credential/status handshake to authenticate the exact sandbox process. The Integration does not use the plugin JSON-RPC host; stdin/stdout remain available to the native MCP STDIO client, while stderr is kept separately for diagnostics. Non-secret effective configuration and a generic provider-ID-to-loopback-endpoint map are passed only through application-allowlisted environment variables. Instance-bound credential values arrive over the authenticated private channel and are exposed to the entrypoint through `__bettervramd_credentials__`. When a Service dependency is present, the existing coarse network grant is enabled for that Integration process; this does not restrict traffic to only the declared endpoint. The launcher closes the one-shot credential channel after startup delivery. The process host retains the Service dependency until Integration exit/stop, and package mutation stops the Integration first.

The following remain explicit gaps rather than implied capabilities: real delegated-cgroup v2 memory/process enforcement on WSL; Windows sandbox and credential-channel enforcement; a CPU quota/percentage control; and broader platform acceptance. Persistent package-runtime sandbox defaults, per-plugin overrides, API routes and Toolbox Settings controls are implemented, with local test and browser acceptance still required before this slice is closed. The historical intermittent plugin SIGKILL was resolved as a process-lifecycle ownership defect: Bubblewrap had been launched from a WebSocket-bound thread, and launch ownership was moved to the main application process. These gaps do not permit an unsandboxed fallback.

Neither plugin nor Integration process hosting owns model inference, logical-turn ownership, Tool-call continuation, authorization, or Sleep/Wake; those boundaries remain as defined in Sections 3, 7, 8, and 11.

## 10. Model-facing Tool protocol

The inference protocol layer translates between a backend/model/template's supported structured Tool-call format and betterVRAMd's common inference contract. It is deliberately separate from installable plugins and from the application-owned orchestration described in Sections 7 and 8. An adapter may describe and translate a call; it cannot resolve plugin identities, authorize an action, request or grant approval, execute a plugin, persist conversation events, or own the logical model turn.

### Backend-independent contract

A protocol adapter is selected by verified backend and protocol capability, with the active template identity included where it affects the wire format. Model-family names and model filenames are not proof of compatibility and are not adapter-selection keys. Multiple model families may use the same adapter when their active backend/template combination exposes the same protocol; one model family may require different adapters for different templates or backends.

The common inference contract separates assistant text/reasoning from structured Tool calls. Each normalized call contains a bounded call ID, an opaque model-facing function name, and bounded JSON-object arguments. The adapter also owns the reverse direction: it validates and encodes the assistant Tool-call message and its correlated Tool-result messages in the native format required for the next inference request. Both directions are required; an adapter that can extract calls but cannot faithfully encode continuation history is incomplete.

The adapter registry is keyed by protocol-format identifier and accepts only complete, verified capability records. Capability identity includes the backend, protocol, and active template identity. Selection is deterministic and rejects incomplete or contradictory capability information. Model identity may be retained for diagnostics or compatibility hints, but it cannot independently enable Tool calling.

### Capability gate and definition delivery

Tool definitions are application-generated from the trusted request-scoped catalogue described in Section 7. The client cannot provide, replace, or extend definitions. The backend receives definitions only when the active backend/model/template combination has passed its explicit Tool-protocol capability gate. Merely enabling Jinja or exposing a generic chat-completions endpoint does not prove that the selected template can emit structured Tool calls.

For the implemented llama.cpp path, the gate requires explicit positive evidence that the worker supports Tools and structured Tool calls, together with a non-empty active chat template. Missing, unknown, false, or contradictory capability metadata is treated as unsupported. The production capability record identifies the openai_chat_completions_v1 protocol and includes a SHA-256 identity of the active template text; adapter selection is performed through the protocol registry, not a model-family branch.

When supported, the backend sends the catalogue definitions through the OpenAI-compatible chat-completions tools field with automatic tool choice. The same definitions are rendered through the backend's template-application path for token accounting and prompt diagnostics. This ensures the definitions used for generation and token accounting are consistent. A backend that cannot establish support must not receive Tool definitions. If Tools were explicitly required, the application may report a clear unsupported-capability error; otherwise the request can proceed as ordinary chat without Tools.

### Structured response and streaming normalization

Only structured fields returned by the selected backend protocol can become normalized Tool calls. Assistant prose, Markdown, fenced code, JSON-looking text, and model-generated descriptions are never parsed heuristically into executable requests. A response containing no structured Tool calls remains an ordinary assistant response, even if its text resembles a function call.

For the production OpenAI Chat Completions adapter, only structured tool_calls records are normalized. Streaming argument fragments are assembled by the adapter using bounded fragment indices and payload sizes; the completed result must satisfy the same common call contract as a non-streaming response. Streaming and non-streaming paths must therefore produce equivalent structured calls. Incomplete fragments, malformed records, duplicate call IDs, invalid function names, oversized arguments, and protocol mismatches are rejected rather than repaired through text parsing.

A structured call remains untrusted data after normalization. The application validates the complete returned batch and resolves each opaque function name only against the exact private catalogue snapshot supplied to that inference request. Unknown, stale, foreign, unsolicited, or client-injected identities cannot select a plugin or action. Authorization, availability, dependency readiness, resource scope, approval, event persistence, execution bounds, and dispatch remain application responsibilities.

### Continuation history and Tool results

After the application has handled a call through the trusted invocation path, the corresponding assistant Tool-call message and Tool-result message are supplied to the adapter for the next inference request. The adapter validates that the history is ordered and correlated: each result must correspond to a call in the preceding batch, with no missing, duplicate, unsolicited, or mismatched result IDs. Results are encoded in original call order using the selected protocol's required representation.

The adapter does not decide whether a call was allowed or executed. It receives only the structured conversation/protocol messages produced by the trusted application flow. An execution failure or denial can be represented as a Tool outcome for the model to interpret; that does not make the adapter responsible for the approval decision or for retrying the action. The Worker-owned logical-turn lifecycle, including waits and repeated inference rounds, is defined in Section 11.

Continuation protocol messages are transient inference context, not synthetic user messages. Their structured assistant-call and Tool-result fields must survive scheduler/request transport and backend normalization without being flattened into ordinary text or accidentally persisted as duplicate conversation messages. Durable Tool activity and conversation history remain governed by the application event model.

### Multimodal and ordinary-chat compatibility

The Tool protocol is an addition to the existing chat request, not a separate image-inference pipeline. When a request contains image content, the selected backend adapter must preserve the original multimodal message content while supplying verified Tool definitions and, on continuation, the correlated Tool-call/result protocol tail. The llama.cpp capability gate and protocol identity are applied consistently to text-only and image-bearing chat-completion paths. The adapter must not discard image content, turn image payloads into text heuristics, or create a second Tool-dispatch path for multimodal requests.

A request with no selected Tools follows the existing ordinary-chat path. It does not need to discover Tool capabilities or add Tool definitions, and its messages remain unchanged by the Tool-protocol layer. This is a regression boundary: enabling the protocol must not change ordinary no-Tool text or image inference.

### Implemented adapters and compatibility status

The production registry currently contains the implemented OpenAI Chat Completions adapter for the verified openai_chat_completions_v1 protocol on the llama.cpp backend. The common adapter contract has deterministic fixtures for both OpenAI Chat Completions and an Anthropic-style tool_use format. The second fixture proves that a different protocol can map into the same common contract; it is not evidence that a production Anthropic backend adapter is shipped.

The protocol contract and focused adapter/llama.cpp tests were user-validated, including capability-gate rejection, structured response normalization, bounded streaming-fragment assembly, continuation correlation, and ordinary no-Tool regression coverage. The native Worker-owned turn and end-to-end Tool flow have separately been accepted for the tested llama.cpp models and scenarios. This does not establish universal compatibility for every model or template. Qwen Coder native Tool-call compatibility remains model-specific/open; the tested Qwen3-VL repeated-call and multi-call scenarios passed.

Unsupported backend/model/template combinations remain unsupported until a matching adapter and capability evidence are implemented and verified. There is no Qwen-only path, filename-based protocol guess, generic prompt/parser fallback, or execution of assistant prose.

## 11. Worker-owned model turn

### Core ownership decision

The model-owning Worker owns one complete logical model turn, from the first inference round through every structured Tool-call round-trip and follow-up inference, until it emits a terminal answer or the turn otherwise terminates. A Tool call, an approval wait, Tool execution, or a Tool-level failure is an intermediate state inside that turn, not completion.

The ownership boundaries are:

- **Manager** receives and prepares application requests, coordinates model admission and explicit model-management actions, and submits work to the Scheduler. It does not own the iterative inference/Tool loop.
- **Scheduler** owns queued-request selection, dispatch policy, logical-turn completion handling, and the decision whether a Worker should continue or Sleep after work drains.
- **Worker** owns the loaded model, inference rounds, streaming, structured Tool-call detection, Tool-result continuation, and actual model Sleep/Wake operations.
- **Toolbox** is a separate application service that validates and executes authorized Tool invocations and returns correlated outcomes. It does not own inference or model-turn continuation.
- **API and clients** transport events, approvals, and user-visible output. They do not independently parse model output into executable calls or orchestrate persistent model turns.

This is the target architecture for persistent model-backed chat. The deterministic Demo-model functional-test path may retain its separate application-side simulated Tool loop; that exception is not the production real-model path.

### 11.1 Manager responsibilities

Manager is the application-facing coordination layer between clients, Scheduler, model lifecycle services, and the selected model Worker.

Manager:

- Receives user messages from WebUI, CLI, or another supported application interface and validates the application-level request.
- Resolves the requested model and performs required admission, preparation, readiness, and Wake coordination before execution.
- Submits user work to the Scheduler. It must not bypass Scheduler queue ownership by dispatching individual inference rounds itself.
- Supplies the execution handoff for the Worker selected by Scheduler, preserving the request and logical-turn correlation.
- Coordinates explicit user-directed Sleep and Wake operations and application-level failure cleanup or shutdown. Explicit management is distinct from automatic post-turn Sleep policy.
- Relays application transport and Toolbox outcomes to the pending Worker turn through the defined Worker/application boundary.

Manager does not run the persistent model's iterative Tool loop, decide that an intermediate inference round completes a request, or independently apply automatic Sleep policy while Scheduler still owns queued or active work. Lifecycle services may implement explicit management and recovery on Manager's behalf, but may not override Scheduler's normal queue policy.

### 11.2 Scheduler responsibilities

Scheduler owns the request queue and the decision about which model Worker receives each request.

For a logical turn, Scheduler:

1. Claims the next eligible request under the configured model-selection and queue policy.
2. Resolves/selects the Worker that owns the target model and dispatches the request through the Manager execution handoff.
3. Keeps the request active until it receives a valid terminal logical-turn completion, correlated to the expected request and turn.
4. Does not treat an inference-round result containing Tool calls, an approval wait, or an executing Tool as terminal completion.
5. After terminal completion, evaluates queued work, active sibling requests, and active model-turn leases for that Worker.
6. Returns the appropriate next action: dispatch further eligible work, retain the Worker, or request Sleep when no queued or active work requires it.

The completion contract must reject a purported terminal response that still contains unresolved assistant Tool calls. A Worker must not report completion while a Tool call is pending approval or execution.

**Automatic Sleep policy belongs to Scheduler.** A same-model queued request, active sibling request, pending Tool continuation, approval wait, or active turn lease prevents normal post-work Sleep. If work remains, Scheduler dispatches according to its queue policy without an unnecessary Sleep/Wake cycle. If no work remains, Scheduler requests Sleep and the Worker performs it.

Scheduler does not implement model Sleep/Wake mechanics. It issues the scheduling decision and relies on the selected Worker to perform the requested operation.

### 11.3 Worker responsibilities

The Worker is the process that owns the loaded model (currently the native llama.cpp Worker). It owns the complete inference lifecycle for a dispatched logical turn.

For each turn, the Worker:

- Accepts one logical-turn dispatch and starts or resumes inference for that request.
- Streams reasoning, answer content, progress, and structured Tool-call events through the Worker/application transport.
- Detects only structured Tool calls recognized by the active, verified inference protocol. It does not treat ordinary assistant prose or JSON-looking content as executable Tool requests.
- Emits complete, correlated Tool-call requests to the application boundary and waits for their outcomes without ending the turn or releasing the model's active state.
- Receives each correlated Tool outcome, including success, denial, or Tool-level failure, and supplies it to the same model conversation using the active protocol adapter's continuation format.
- Continues inference after the outcome and handles further Tool-call rounds in the same logical turn.
- Emits the terminal assistant response and reports logical-turn completion only when the model turn has actually finished.

A denial or Tool execution failure is a result for the model to interpret, not an instruction to retry or execute the denied/failed action. The Worker does not authorize actions, execute plugin code, grant permissions, or decide whether automatic post-work Sleep is appropriate.

The Worker also owns the actual model/process Sleep and Wake mechanisms when instructed by the appropriate application owner. It must not move Scheduler's automatic Sleep policy into the Worker.

#### Image-bearing turns

The turn lifecycle is modality-neutral. A text-only message and an image-bearing message both enter the same Manager → Scheduler → Worker path. Image inference does not create a separate Worker, Tool loop, or Sleep policy.

For an image-bearing turn, the original image-bearing message content remains part of the model conversation on the initial inference and any follow-up inference after Tool outcomes. The protocol adapter must preserve that multimodal content while adding the supported structured Tool definitions and correlated Tool-call/result continuation context. If the model emits a supported structured Tool call, it follows the same Toolbox, authorization, approval, execution, and result path as a text-originated call. Image content itself is not converted into a Tool request by the application.

### 11.4 Toolbox responsibilities during a model turn

Toolbox remains a separate application service from the model-owning Worker. It receives the Worker-originated, correlated Tool request through the application/API boundary and applies the trusted invocation contract defined in Sections 7 and 8.

For each request, the application-owned Toolbox path:

- Resolves the call only against the request-owned trusted Tool catalogue and its declared action schema.
- Rechecks current Tool availability, dependency readiness, authorization, resource scope, approval requirements, and applicable execution policy.
- Records and updates the durable Tool activity using the established request, turn, call, and event correlation.
- Presents or awaits the required user approval through the application-facing transport. An approval wait does not complete the Worker turn.
- Executes only an authorized and approved action, or returns a denial outcome without executing it.
- Returns a bounded, correlated success or failure outcome to the pending Worker turn.

Toolbox does not call model inference, append a separate assistant answer, decide when the logical turn is complete, or control automatic model Sleep. Tool execution failure is returned as a Tool-level outcome so the model can continue where the turn remains viable. Application/Worker transport failure is handled as an application or turn failure, not disguised as a Tool result.

### 11.5 API and client transport

The API is the transport boundary between clients, Manager/Scheduler/Worker, and Toolbox. It may coordinate the delivery of Worker events to clients and the dispatch of Worker-originated Tool requests to Toolbox, but this transport role does not make the API the owner of the logical model turn.

The API and clients:

- Submit user messages through the application path that reaches Manager and Scheduler.
- Stream reasoning, answer deltas, progress, and Tool activity to the client without changing the Worker-owned turn lifecycle.
- Present pending approval requests and Allow / Not Allow controls in the WebUI, then relay the user's decision to the exact pending operation and Worker turn.
- Relay Toolbox success, denial, and failure outcomes to the pending Worker through the defined command/IPC boundary.
- Preserve request, turn, model Tool-call, and durable Tool-event correlation across streaming and approval transitions.

WebUI and CLI render events; neither parses model prose into Tool calls, supplies trusted Tool definitions, authorizes actions, executes plugin code, nor implements a second continuation loop. The WebUI streaming and approval path is implemented and accepted for the tested native Worker scenarios. CLI message submission and streaming use the same Manager/Worker lifecycle, but full CLI Tool activity and approval interaction parity remains open.

The production persistent-chat path uses the Worker-owned turn. The remaining API-side iterative Tool loop is restricted to the deterministic Demo-model functional-test path; it is not the real-model inference path.

### 11.6 End-to-end turn and transport flow

The following flow is the modality-neutral architecture. A text-only or image-bearing user message enters the same path. For image-bearing requests, the original image content remains in the Worker/backend conversation on the initial and follow-up inference rounds; any structured Tool calls use the same Toolbox branch shown here.

```mermaid
flowchart TD
    U["User: WebUI / CLI"] --> M["Manager<br/>Receive message and submit"]
    M --> S["Scheduler<br/>Queue, select Worker, dispatch"]
    S --> W["Model Worker<br/>Owns complete logical model turn"]
    W --> I["Run inference and stream events"]
    I --> D{"Model requested a Tool?"}
    D -- "No" --> F["Stream final answer"]
    D -- "Yes" --> T["Toolbox<br/>Separate Tool execution service"]
    T --> A["Approval presented to user<br/>Allow / Not Allow"]
    A --> X{"Allowed?"}
    X -- "Allow" --> E["Execute Tool"]
    X -- "Not Allow" --> R["Create denial result"]
    E --> O["Return Tool result or Tool failure"]
    R --> O
    O --> C["Worker feeds outcome to same model turn"]
    C --> I
    F --> Z["Worker reports logical turn complete"]
    Z --> Q{"Scheduler: more messages queued?"}
    Q -- "Yes" --> N["Dispatch next message"]
    N --> W
    Q -- "No" --> SL["Scheduler requests Sleep"]
    SL --> SP["Worker performs actual model Sleep"]
```

The inference → Tool request → approval/execution → outcome → inference loop remains within one logical Worker-owned turn. The API transports stream and approval events; it does not own or repeat that loop.

### 11.7 Sleep/Wake ownership across turn states

The ownership split remains explicit in every lifecycle situation:

- **Normal drained work:** after a terminal logical-turn report, Scheduler checks queued and active work for the Worker. Only Scheduler decides whether automatic post-work Sleep is appropriate; Worker performs the actual Sleep.
- **Intermediate Tool activity:** a Tool call, pending approval, Tool execution, or queued Tool continuation is not turn completion and must not trigger Sleep.
- **Other work for the same Worker:** a queued request, active sibling request, or active model-turn lease prevents a normal post-work Sleep. A failure in one request must not Sleep a Worker still serving sibling work.
- **Explicit model management:** Manager coordinates explicit WebUI/API Sleep and Wake requests; Worker performs the actual operation. These user-directed actions do not consult or replace Scheduler's automatic queue policy.
- **Inference failure or unexpected stop:** failure handling first drains affected work and checks sibling activity. A healthy retained Worker may be put to Sleep only when safe; an unhealthy, quarantined, or unresponsive Worker must use the existing safe teardown/recovery path rather than report a false-success Sleep.
- **Application exit:** when the existing Sleep-on-exit setting is enabled, orderly shutdown requests Sleep for each healthy retained model before Worker teardown. When disabled, existing configured shutdown behavior is preserved. No duplicate setting is introduced.

Manager may coordinate explicit management, failure cleanup, and application shutdown. It must not independently override Scheduler's normal post-turn queue/Sleep decision.

### Implementation and acceptance status

The Worker-owned logical-turn path is implemented and accepted for the tested native llama.cpp models and scenarios. Native Worker turn execution, Tool-call detection and continuation, Scheduler-to-Worker dispatch, correlated Tool result/approval relay, Scheduler terminal completion and queue/Sleep decisions, and WebUI stream/approval transport were verified through focused implementation tests and the accepted live-model campaign.

The accepted live scenarios include ordinary text completion, Tool success, denial, Tool failure, repeated Tool use, multiple Tool calls in one turn, approval waits without premature Sleep, and queued same-model work. The tested Qwen3-VL repeated-call and multi-call reruns passed. This is not a universal model/template compatibility claim; Qwen Coder native Tool-call compatibility remains model-specific/open, as recorded in Section 10.

CLI submission and streaming lifecycle are verified through Manager and the Worker-owned path. Full CLI Tool activity/approval interaction parity remains open. A single combined automated native Worker-to-Toolbox regression was recorded as optional follow-up; focused boundary tests and the real-model live acceptance campaign were completed. The deterministic Demo-model API Tool loop remains a test-only exception.

## 12. Sleep/Wake, model residency, and resource coordination

### Model residency states and retained Workers

Model lifecycle distinguishes an unloaded model from a retained Worker whose model is either awake or asleep:

- **Unloaded:** no retained model-owning Worker is available for inference.
- **Awake:** the model is resident and its Worker can perform inference.
- **Asleep:** the model-owning Worker is retained, but the model is in its Sleep state and is not actively performing inference.
- **Stopping or failed:** the Worker is being torn down or has entered a state in which normal dispatch or Sleep cannot be assumed safe.

Sleep is not an alias for unload. It preserves a reusable model-owning Worker so a later request can Wake it without repeating the full load path, provided its retained configuration remains reusable and the Worker is healthy. Unload/exit is an explicit lifecycle operation and remains separate from normal inference residency management.

Sleep/Awake applies to CPU-only models as well as GPU-backed models. The residency state must be represented consistently rather than treating CPU-only models as permanently loaded or exempt from the model lifecycle.

### Single-awake-model constraint and admission

The application enforces the existing one-model-awake constraint: at most one model may be awake for inference at a time. Other registered models may remain retained in the asleep state. Model admission and switching are application-owned; a plugin or Tool cannot directly Wake a model, unload another model, or bypass the resource budget.

When a request targets a sleeping model, the application performs the normal admission/preparation path and the model-owning Worker performs the actual Wake before inference dispatch. If another model currently occupies the active residency slot, the application coordinates the required transition under the existing model-management and resource-budget rules. A retained Worker is reused only when its state and configuration are valid; otherwise the established load/recovery path applies.

This constraint is about model residency, not a claim that only one Worker process may exist. Multiple retained Workers may exist, but only the model selected under application admission may be awake.

### Automatic Sleep after inference

For normal inference, Scheduler owns the automatic post-work Sleep decision and Worker owns the operation:

1. Scheduler dispatches work to the selected model-owning Worker.
2. The Worker performs inference and, for a native logical turn, all Tool-call and result-continuation rounds.
3. The request is terminalized only after the logical turn or ordinary inference request has actually completed.
4. Scheduler evaluates queued work, active sibling requests, and active model-turn leases for that model.
5. Scheduler selects the post-completion directive:
   - `dispatch_next`: continue with eligible queued work while retaining the current Worker awake.
   - `sleep_then_dispatch`: release the current model's residency before dispatching work that requires another model.
   - `keep_awake`: an active sibling request or model-turn lease still requires the Worker.
   - `sleep`: no queued or active work requires the Worker, so it may Sleep.

Manager forwards the Scheduler's directive; the model-owning Worker performs the actual Sleep. The same Scheduler-owned completion decision applies to successful native Worker-owned logical turns and ordinary non-native inference, including image inference. Calibration and separately defined lifecycle paths retain their own existing behavior.

A request's completion cannot be used as a shortcut around sibling work. An earlier failing or completed request must not Sleep a Worker still serving another active request. A pending Tool approval, Tool execution, or Tool-result continuation keeps the logical turn active and therefore keeps its model-turn lease. Queue/lease state, rather than the end of an individual inference round, determines whether normal post-work Sleep is safe.

### Explicit Sleep and Wake

Explicit user-directed model management is separate from Scheduler's automatic policy:

- WebUI/API Sleep is coordinated by Manager through the existing Lifecycle management service, which resolves the retained model Worker and asks it to perform Sleep.
- WebUI/API Wake is coordinated by Manager through the existing model admission/load path. A reusable retained Worker performs Wake; an unloaded or non-reusable model follows normal creation/load behavior.
- Explicit actions do not ask Scheduler to choose whether the user-requested Sleep or Wake should occur. They must still respect model validity, the one-awake-model constraint, resource admission, and safe lifecycle handling.

Lifecycle may remain the implementation service for explicit management, model admission, and recovery. It must not independently override Scheduler's automatic decision for successful normal inference.

### Failure cleanup and application exit

Failure cleanup is neither ordinary successful completion nor an excuse to issue an unsafe Sleep:

- The affected request is first terminalized in Scheduler and concurrent same-model work is allowed to drain.
- Scheduler's active-request and model-turn-lease checks prevent cleanup from sleeping a Worker still needed by sibling work.
- If the retained Worker is healthy, non-quarantined, and able to accept Sleep, Manager may request the Worker-side Sleep after the safe drain.
- If the Worker is stopped, quarantined, backend-unready, its health cannot be established, or Sleep fails, the application uses the existing safe teardown/recovery path. It must not report a successful Sleep that did not occur.
- Queued work may be dispatched later and Wake the retained Worker as needed; it does not justify leaving a failed batch's otherwise-idle Worker awake indefinitely.

During orderly application exit, the existing `sleep_before_unload` setting controls whether healthy, awake retained Workers are asked to Sleep before Worker-pool teardown. When enabled, shutdown requests Sleep for each healthy retained Worker, including CPU-only models. Already-asleep, stopped, and quarantined Workers are not sent redundant Sleep commands. A Sleep failure prevents teardown from proceeding so shutdown can report/retry the failure safely. When the setting is disabled, no shutdown Sleep is issued. Do not introduce a duplicate Sleep-on-exit setting.

### Tool resource requirements and deferred VRAM coordination

Tool execution does not automatically Sleep the inference model. The default is to leave model residency unchanged:

- A lightweight Tool that does not need the model's VRAM runs while the model remains awake. Its result returns to the same Worker-owned turn without an unnecessary Sleep/Wake cycle.
- A Tool that needs resources currently occupied by the model may eventually declare or request those requirements through an application-controlled resource contract.
- If such a request is supported, betterVRAMd must validate it and coordinate the complete acquisition/release sequence: safely Sleep or otherwise release the model's resources, allow the Tool to acquire the required resources, confirm their release, then Wake the model when continuation requires it.
- Resource acquisition, execution, release, cancellation, Tool failure, and model Wake failure must leave durable Tool activity and turn state accurate. The application must not report that inference continued if the model could not be restored.
- Plugins never receive direct model-manager or Worker Sleep/Wake authority and cannot bypass the one-awake-model constraint.

**This resource coordinator is not implemented.** The current accepted Tool path supports non-VRAM Tools that leave model residency unchanged. VRAM-intensive Tools, such as a future ComfyUI workflow that competes for GPU memory with the inference model, remain unsupported until an application-owned resource coordinator and its failure/recovery behavior are implemented and verified. Do not imply that a Tool can currently request arbitrary residency transitions.

### Implementation and acceptance status

The Scheduler-owned Sleep/Wake architecture is implemented and user-validated for the tested native and ordinary inference paths:

- Scheduler makes the post-completion decision for successful native logical turns and non-native inference, including queue, sibling-request, and model-turn-lease checks.
- The Worker performs actual Sleep/Wake operations; it Wakes itself before native turn dispatch when retained asleep.
- Explicit WebUI/API Sleep and Wake remain Manager/Lifecycle-coordinated and are separately tested from Scheduler policy.
- Failure cleanup drains sibling work before sleeping a healthy Worker and uses safe teardown/recovery for an unhealthy or unresponsive Worker.
- Orderly exit reuses the existing `sleep_before_unload` setting.
- The live native Worker acceptance campaign verified approval waits, Tool continuation, queued same-model work, and Sleep only after the final work drains.

Section 11 records the Worker-owned lifecycle design and the reconciled acceptance evidence for Scheduler queue directives, native and non-native inference Sleep behavior, Worker dispatch Wake, explicit management, failure cleanup, and shutdown. These validations establish the implemented lifecycle paths; they do not establish the deferred VRAM Tool resource coordinator or universal platform/resource enforcement.
 
## 13. Configuration, credentials, and persistence

### 13.1 Persistence ownership and separation

Persistence is divided by the kind and lifetime of data. No single plugin configuration file or registry is a general-purpose store for every Toolbox concern.

| Data | Authoritative owner | Persistence boundary |
|---|---|---|
| Installed package identity and managed installation status | Plugin registry | Installed-plugin registry; package payload remains in the managed plugin directory |
| Ordinary plugin and Tool settings | Plugin configuration service | Per-plugin `config.json`, outside the package and registry |
| Integration instances, non-secret instance configuration, and instance selections | Integration configuration service | Application-owned `integrations.json` |
| Secret values | Native credential service | Windows Credential Manager or Linux Secret Service interface |
| Global Tool availability and per-chat activation | Tool availability service | Application-owned availability store, with conversation-scoped overrides |
| Remembered action approvals | Action authorization service | Dedicated SQLite approval store, separate from conversation history |
| Pending approvals and allow-once decisions | Action authorization service | Bounded in-memory state; not restored after restart |
| Tool activity and outcomes | Conversation database | Conversation-owned durable Tool events |
| Sandbox policy defaults and user overrides | Application-owned policy layer | Private persistent policy store; global defaults and sparse per-plugin overrides |

The application owns all stores and their validation. Plugin manifests declare metadata and schemas; they are not storage locations and do not grant runtime authority. Plugin code cannot choose persistence paths or access these stores directly.

### 13.2 Ordinary plugin and Tool configuration

Ordinary configuration is user/application state, not executable package content or trusted authority. It is isolated by validated plugin ID and stored outside the installed package:

- Linux: `$XDG_CONFIG_HOME/bettervramd/plugin-config/<plugin-id>/config.json`, falling back to `~/.config/bettervramd/plugin-config/<plugin-id>/config.json`.
- Windows: `%APPDATA%/betterVRAMd/plugin-config/<plugin-id>/config.json`, falling back to the user's roaming application-data directory.

The store accepts bounded strict JSON objects, rejects duplicate keys and non-finite numbers, validates paths without following symlinks/reparse points, and uses same-directory temporary files with flush/fsync and atomic replacement. POSIX directories/files use private permissions where supported. A missing file reads as an empty object; corrupt or unsafe data is an explicit error, never silently reset. The API exposes full-object GET/PUT semantics, not an ambiguous partial merge.

Tool components may declare an optional `config_schema` using JSON Schema Draft 2020-12. The same schema contract is used for Integration configuration, but the stores remain distinct: Tool settings use the per-plugin configuration store, while Integration instance configuration uses `integrations.json`. Schemas are declarative validation metadata, not executable code. Schema documents are bounded; remote references are rejected and local references must resolve.

Toolbox Settings reads declared Tool settings from installed manifests and persists values through the ordinary per-plugin configuration API. Tools without declared settings remain valid. Global Auto-start preferences are separate from Tool availability and from each Tool's ordinary settings; startup starts a package once when the global Auto-start master is enabled and at least one declared Tool in that package has its strict boolean Auto-start preference enabled.

A Tool setting that supplies a default action argument may declare `x-bettervramd-action-argument` on its schema property. The application applies the setting only when that action argument is absent; the model's explicit per-call argument takes precedence. `x-bettervramd-action-transform` may declare the supported value adaptation (`string-array` or `omit-any-time`) when a setting's UI-friendly representation differs from the action argument shape. These annotations are declarative metadata; the application performs the mapping before validating the final action arguments against the action's input schema.

Ordinary configuration is preserved by package updates. Uninstall defaults to retaining configuration; explicit deletion is performed only after package and registry removal commits. Cleanup failures are reported independently and do not falsely roll back an already committed uninstall. Orphan configuration is not silently adopted or deleted.

### 13.3 Integration instances and configuration

Integration instance state is stored in the application-owned `integrations.json`, separate from ordinary per-plugin settings and the native credential store. The version-1 store is bounded to 1 MiB and 256 instances. It uses strict JSON parsing, rejects duplicate keys and non-standard numeric constants, performs atomic writes/fsync, applies private POSIX permissions where supported, and rejects symlinks and special files.

The store owns three collections:

- `instances`: exact `(plugin_id, component_id, instance_id)` identity, Integration type, enabled state, and JSON-compatible non-secret configuration.
- `global_selections`: optional default Integration instance for a Tool's exact declared Integration dependency.
- `chat_overrides`: per-chat instance-selection overrides for that Tool/Integration component pair.

Selection precedence is chat override, then global default, then automatic selection only when exactly one eligible instance exists. Missing, disabled, invalid, ambiguous, or dependency-incompatible selections fail closed. Removing an instance prunes references to it. Active-use leases prevent normal removal while an operation is using the instance and serialize lease acquisition against removal.

Integration configuration uses JSON Schema Draft 2020-12 when the component declares `config_schema`. Defaults are applied only during an explicit write or migration, to a copy, and never overwrite supplied values. Reads validate without rewriting stored data. Each schema-backed instance records a deterministic SHA-256 fingerprint of the normalized schema used when it was last explicitly saved or migrated. A missing or changed fingerprint requires explicit migration even if the existing values still validate. Migration is an explicit store operation, blocked while the instance is in use; it may apply current defaults to a copy or accept caller-reviewed replacement values. Failed migration leaves the previous configuration and fingerprint untouched. No plugin-supplied migration code or automatic migration runs.

Global default and per-chat Integration instance-selection UI are implemented. Global defaults are managed in Toolbox → Integrations; per-chat overrides are managed in Chat → Configure → Tools → Integrations. New-chat selections are persisted after conversation creation and before the first turn is dispatched. Field-level per-chat configuration-value overlays remain deferred and are distinct from instance selection. The Toolbox Integrations subview also provides named instance creation and management; protocol-specific MCP server configuration beyond the manifest-declared Integration schema remains separate work.

### 13.4 Credential ownership and secret handling

Secret material belongs only to the native credential service:

- Windows uses Windows Credential Manager.
- Linux uses the Secret Service interface, including GNOME Keyring or KWallet when that interface is available.
- There is no generic keyring or plaintext-file fallback. An unavailable or locked native store fails closed.
- Secret references use the opaque versioned form `bvr1_<random-token>` and are scoped to one registered plugin. Integration credential bindings are additionally scoped to the owning Integration plugin/component.
- Secret values are never stored in manifests, ordinary configuration, Integration configuration, registry files, conversation history, model context, API responses, logs, command-line arguments, or environment variables.

Ordinary configuration and Integration records may contain opaque credential references, never the secret values. An Integration instance may bind up to 64 named references. Resolution requires an enabled Integration with valid, current configuration and produces a short-lived redacted bundle. The bundle holds an Integration usage lease, exposes values by binding name through read-only memory views, and overwrites its owned mutable buffers when closed. Partial resolution failure also clears copied buffers and releases the lease.

The private child-process delivery contract uses a bounded binary frame, not JSON-RPC or stdio. Version 1 binds plugin ID, Integration component ID, and instance ID; it supports at most 64 credentials, 2,500 bytes per credential, and a 256 KiB frame. Delivery is bound to the exact plugin process ID, temporary buffers are wiped, and the channel is closed on mismatch or failure. This is a transport contract, not proof of a secure endpoint: the concrete OS-protected channel must be created by the sandbox-enforcing launcher. The Linux inherited Unix socket-pair path is implemented; Windows private-channel enforcement is not. Secrets must not be delivered to a plugin process unless the enforced launcher has established the protected process-bound endpoint.

Uninstall offers an explicit retain/delete data policy, with retain as the safe default. Explicit deletion removes only that plugin's ordinary configuration and credentials after package/registry removal commits. Updates preserve configuration and credentials without reading, rewriting, migrating, or deleting either store. Retained credentials remain in the native store and are inaccessible through normal service operations while their plugin is unregistered; reinstalling the same plugin ID may make them addressable again subject to ownership checks.

### 13.5 Availability, approvals, and conversation event persistence

Global Tool availability and per-chat activation are persisted independently. Availability defaults to disabled. A chat may deactivate a globally enabled Tool but cannot activate a globally disabled, uninstalled, broken, or otherwise ineligible component. Availability is tied to the installed plugin generation so uninstall/reinstall does not inherit stale enablement or chat overrides. This state does not grant permission to execute any action.

Remembered approvals are persisted in a dedicated SQLite store and are scoped to the exact plugin/component/action identity, chat or configured-agent scope, and normalized permission-declaration fingerprint. A changed action identity or permission fingerprint invalidates the remembered grant. There is no global Always Allow. Pending approval requests and allow-once tokens are bounded, expiring, memory-only state and are never restored after restart. Agent-scoped approvals remain unavailable until trusted configured-agent identity exists.

Tool calls and outcomes are durable conversation events, not executable instructions. The conversation database owns their lifecycle and correlation with the originating request/turn. The event store bounds arguments to 256 KiB, results to 1 MiB, and errors to 16 KiB, and accepts only valid forward state transitions. Completed events remain in history. On startup, pending, awaiting-approval, and running events are marked interrupted; pending approvals are cleared, and no operation is resumed or retried. Historical activity is context for display and review only. It must not execute again unless the user explicitly initiates a new operation. Raw arguments and results are collapsed by default in the UI, and credential material is excluded.

### 13.6 Migration, retention, and current gaps

Persistence changes must be explicit, bounded, and non-destructive:

- Reads do not silently rewrite configuration or advance schema versions.
- Schema changes require an explicit migration; failed migration preserves the original record.
- Package updates preserve plugin configuration and credentials.
- Uninstall retention/deletion is an explicit user choice, with retention as the default.
- Conversation deletion follows conversation ownership for Tool events; remembered approvals are stored separately and are not implicitly deleted with conversation history.
- Restart recovery marks in-flight Tool events interrupted and never replays them.

Implemented foundations include ordinary per-plugin configuration, Tool settings, Integration instances/configuration/selections, schema validation and explicit migration, native credential-service adapters, opaque credential bindings, the private credential-channel contract and Linux transport, global/per-chat Tool availability, remembered approvals, and durable conversation Tool events.

Still open are persistent sandbox defaults/overrides, additional Integration adapters and MCP server configuration/persistence, a Windows sandbox and private credential channel, host-native validation of secure-store adapters on supported desktop environments, and any additional recovery/retention UX beyond the defined contracts. Credential-binding mutation and its process-invalidation contract are also deferred; changing bindings must invalidate every running configuration variant for the affected Integration instance before that mutation is exposed. These gaps must not be represented as completed capabilities.

## 14. Failure handling, interruption, cancellation, and shutdown

### 14.1 Failure isolation and readiness

Failure is contained at the narrowest boundary that can report it accurately. A broken package, component, Integration, plugin process, action, or model turn must not silently disable unrelated ready components or prevent the main application from starting.

Startup preflight and readiness are evaluated per component. The application discovers and validates installed packages, builds the component inventory, resolves dependencies, and checks required runtime/sandbox prerequisites. Installation, global enablement, initialization, process-running state, dependency readiness, and effective availability remain distinct states. A running plugin process does not by itself make a Tool available.

A component with a missing, disabled, cyclic, or otherwise blocked dependency is unavailable, with the relevant blocker exposed to the user. Dependency readiness is not a substitute for process or Integration health. A failure in one plugin/component is recorded and isolated; unrelated eligible components continue through startup and remain usable.

Runtime execution remains disabled unless explicitly enabled. Unsupported platforms, unavailable sandbox prerequisites, invalid launch context or policy, and any configured control that cannot be enforced fail closed. There is no unsandboxed fallback. A plugin is published as running only after sandbox launch, credential-channel authentication, and protocol initialization all succeed.

Automatic plugin restart/retry is not performed. Unexpected process exit is observed and reported as exited/failed. If a failed process cannot be confirmed terminated and reaped, the runtime service blocks restart and package mutation for that plugin rather than assuming the process is gone.

### 14.2 Tool failures versus model-turn failures

A Tool action failure is a Tool outcome, not automatically an inference or application failure. A plugin-declared action failure, process exit, protocol failure, or invalid plugin result is converted into a bounded, sanitized failed Tool outcome where the Worker-owned turn can still accept it. The Worker receives the correlated failure result and may continue inference in the same logical turn.

Unknown or malformed calls, invalid arguments, stale request/catalogue identity, unavailable dependencies, failed availability or authorization checks, and invalid approval decisions fail closed before dispatch or side effects. Complete Tool-call batches are validated before dispatch where batch semantics apply. Raw plugin tracebacks, untrusted error text, secret material, and internal paths are not returned to the model or user.

The Worker owns the logical inference turn. An intermediate Tool call, approval wait, Tool execution, or Tool-result handoff is not turn completion. The Worker reports terminal completion only after a final assistant response or a terminal failure/interruption. The API transports events and approval decisions but does not take over continuation orchestration.

### 14.3 Approval interruption and restart recovery

An approval request is bound to the exact pending action, request, conversation, and Worker turn. Allow once or a remembered grant resumes only the matching pending invocation. Denial prevents that action from executing; the denial outcome may be returned to the same Worker turn so the model can continue. A stale, expired, duplicate, or mismatched decision is rejected.

Pending approvals and allow-once tokens are bounded, expiring in-memory state. They do not survive application restart. Remembered approvals are stored separately and survive restart subject to exact action identity, scope, and permission-fingerprint validation. They do not authorize replay of a historical Tool event.

On startup recovery, completed Tool events remain completed. Pending/awaiting-approval events and operations that were running are marked interrupted. No pending action is automatically approved, resumed, re-executed, or retried. A user must explicitly initiate a new operation. Durable conversation events remain historical activity for display and review, not executable instructions.

### 14.4 Cancellation and Force Quit

Cancellation and Force Quit are operation-level controls, distinct from stopping a component or shutting down a plugin package.

The native Worker cancellation contract is tied to the originating IPC request ID. Cancelling the logical turn wakes pending Tool-result waits and terminates the turn's continuation path. Worker stop/shutdown also wakes pending waits. Cancellation must terminalize the Scheduler request and release its model-turn lease through the normal cleanup path; it must not leave the request running or cause a sibling request to be interrupted.

The application preserves durable Tool-event identity and truthful terminal outcomes across operation control. The active-operation registry is keyed by the durable `tool_event_id` and binds callbacks only through trusted dispatch. Application-owned endpoints require the exact conversation and Tool-event identity and reject stale, terminal, foreign-conversation, and mismatched operations. Live activity exposes controls only after the native/MCP request has actually been dispatched and its active request identity is available.

Cooperative Cancel is a request, not an immediate terminal state. The event remains `running` until execution confirms cancellation; if normal completion wins the race, the real result is retained. Confirmed cooperative cancellation is persisted as `cancelled`. Native JSON-RPC sends `$/cancelRequest` independently of the outstanding response wait, while MCP STDIO sends `notifications/cancelled` through a separate write lock. MCP cancellation error `-32800` is recognized as the confirmed cancellation outcome.

Force Quit escalates against the exact active operation's execution process. Native package-runtime and managed MCP Integration paths terminate and reap the relevant process tree before reporting success. A successful Force Quit is persisted as `interrupted` once the execution thread observes process termination. Cleanup uncertainty fails closed: the API surfaces the failure and Integration Service dependency leases remain held until process exit is confirmed. Operation controls remain distinct from component/package Stop and component Force Shutdown. No cancellation, timeout, transport failure, or Force Quit path retries or replays the action; the existing Worker turn receives one correlated terminal Tool outcome and retains ownership of continuation.

### 14.5 Component and package shutdown

Normal component disablement or package Stop must not interrupt an active dependent operation. The normal action is blocked while active-use leases exist. An explicit Force Shutdown may terminate dependent operations and then stop the component/package, but its exact UI wording, confirmation, and cleanup/error behavior remain open.

Integration instances use active-use leases. Completed, failed, and cancelled operations release their leases. Instance removal is serialized against lease acquisition and is blocked while the instance is in use. Shared Integrations remain available while another enabled Tool depends on them.

Plugin process shutdown is application-supervised and deterministic:

1. Request protocol-level graceful shutdown.
2. Wait for the process to exit and be reaped.
3. If it does not exit, terminate it.
4. If it still remains, force-kill it and reap the process tree.
5. Close transport and credential-channel resources and clean up temporary sandbox/resource scopes.

A successful protocol shutdown response alone does not prove process exit. Startup failure follows bounded terminate/kill cleanup. If the child cannot be reaped, report failure and retain a failed/blocked state; do not publish a clean stop or permit unsafe restart/package mutation. The Linux launcher uses process-tree cleanup and delegated cgroup `cgroup.kill` where available. Real WSL acceptance has verified Bubblewrap process-tree cleanup; real delegated cgroup v2 memory/process enforcement remains unverified.

### 14.6 Model failure cleanup and Sleep/Wake

For ordinary inference, native or non-native, Scheduler owns the post-completion queue decision. It considers queued work, active sibling requests, and model-turn leases. Tool calls, approval waits, Tool execution, and continuation retain the logical turn and prevent premature Sleep.

After a failed or cancelled request, Scheduler terminalizes the request and coordinates cleanup only after sibling work has safely drained. If the retained Worker is healthy, running, and not quarantined, it may receive the actual Sleep operation. If the Worker is stopped, unhealthy, quarantined, backend-unready, health cannot be established, or Sleep fails, Manager uses the existing safe Lifecycle abort/teardown/recovery path. A failure in one request must not Sleep or tear down a Worker still serving sibling requests. No false-success Sleep is reported.

Explicit WebUI/API Sleep and Wake are coordinated by Manager/Lifecycle and performed by the model-owning Worker; they do not ask Scheduler to make an automatic queue policy decision. The one-model-awake constraint and resource admission still apply.

### 14.7 Application shutdown and restart

Application shutdown first closes request admission and drains in-flight application requests. It then stops managed plugin hosts, stops Integration subprocesses and releases their Service references, and finally stops any remaining managed Service processes. Each child is terminated/reaped before its dependencies are released; package mutation is blocked if an Integration process cannot be confirmed stopped.

For retained model Workers, the existing `sleep_before_unload` setting governs Sleep-on-exit. When enabled, orderly shutdown Sleeps every healthy awake retained Worker, including CPU-only models, before worker-pool teardown. Already-asleep, stopped, and quarantined Workers are not sent redundant Sleep commands. A Sleep failure prevents teardown from proceeding so shutdown can report the failure and be retried. When disabled, existing shutdown behavior is preserved. Ordinary unload semantics are unchanged.

On the next startup, no in-flight Tool operation or pending approval is resumed. Durable Tool events are reconciled to interrupted/completed states as described above. Auto-start failures are logged and isolated; one broken installation or failed plugin start must not prevent API startup or other eligible packages from starting. If the plugin runtime is disabled or unavailable, automatic startup is skipped without affecting application startup.

### 14.8 Implemented behavior and remaining work

Implemented and validated foundations include per-component dependency/readiness resolution; fail-closed sandbox capability and launch checks; transactional plugin startup; observed process exit and no automatic restart; graceful-to-forceful process shutdown; API shutdown cleanup; active-use leases; Worker-owned cancellation wake-up of pending Tool-result waits; correlated durable Tool events and restart interruption; Scheduler-coordinated failure cleanup after sibling drain; healthy-Worker Sleep versus unhealthy-Worker teardown; and Sleep-on-exit through the existing setting.

Remaining work must remain explicit: component/package Force Shutdown UX and its dependent-operation cleanup contract, full CLI Tool approval/activity/cancellation parity, VRAM-intensive Tool resource coordination and its cancellation/recovery semantics, real delegated-cgroup v2 enforcement acceptance on WSL, Windows sandbox/process containment, and broader platform-native acceptance. Operation-level Cancel and Force Quit are implemented and user-accepted as specified in §14.4; they are not implied by the separate Worker-turn cancellation or process Stop primitives.

## 15. Security and non-goals

### 15.1 Trust boundaries and threat assumptions

Toolbox treats plugin packages, plugin code, model-generated Tool calls, Tool arguments, plugin responses, and data returned by external services as untrusted. A package being selected locally, installed, globally enabled, or declared by a first-party publisher does not make its contents authoritative. Third-party packages may be supported later, so the architecture must not rely on every plugin being developed or controlled by betterVRAMd.

The application and its policy services are the trusted control plane. They own package registration, component availability, request-scoped Tool catalogues, action authorization and approval, resource scopes, Integration selection, credential resolution, process launch, and durable activity correlation. The model proposes actions; it does not grant itself access. A plugin implements an explicitly invoked capability; it does not decide whether that capability may run.

The principal boundaries are:

- **Package to application:** package metadata and payload are validated as untrusted input. Inspection is read-only and installation is application-controlled; package contents are not executed as installation hooks.
- **Model to orchestration:** only structured calls from a verified supported inference protocol are candidates for execution. Names and arguments are resolved against the exact trusted request catalogue and rechecked before dispatch. Prose or JSON-looking text is never an invocation.
- **Application to plugin process:** the application passes a bounded invocation and only the resources and credentials required for it. Process separation alone is not a security guarantee; runtime execution is gated on the supported sandbox launcher and its required controls.
- **Plugin to external service:** a plugin or Integration may communicate with a remote endpoint for its declared purpose. Returned content remains untrusted input and does not become application policy or executable authority.
- **Client to application:** WebUI and CLI transport user intent, activity, and approval decisions. They do not define executable Tools, make authorization decisions, or run plugin code.

These boundaries assume the application process, operating-system kernel, and user's account are not already compromised by an attacker with equivalent or greater local privileges. This architecture is not a defense against a malicious local administrator, a compromised kernel, or an attacker who can modify the running application or its trusted data.

### 15.2 Authority that plugins and models must never receive

The following are application-owned authority and must not be delegated to model output or plugin code:

- Creating or changing the trusted Tool catalogue, component identity, manifest permissions, or action authorization policy.
- Approving an action, creating remembered approvals, or widening an approval beyond its exact action and scope.
- Bypassing global availability, per-chat activation, dependency readiness, resource scopes, or execution policy.
- Selecting arbitrary credential references, reading the native credential store, or receiving secrets outside the authorized Integration binding and protected process channel.
- Choosing its own interpreter, launch arguments, environment, working directory, inherited handles, sandbox policy, or persistence paths.
- Controlling model Worker residency, Scheduler decisions, or the one-model-awake constraint.
- Resuming or replaying historical Tool events, pending approvals, or interrupted operations after restart.

Manifest permission identifiers and schemas are declarations for application validation and policy evaluation. They are not grants. Likewise, a user's selection of a Tool for a conversation is not blanket authorization for every action it exposes. The application must fail closed when identity, catalogue membership, dependency state, authorization, approval, resource scope, or required runtime enforcement cannot be established.

### 15.3 Isolation, credentials, and operational safeguards

The package, invocation, authorization, credential, and lifecycle contracts are described in Sections 4, 7–9, and 13–14. Their security intent is summarized here:

- Packages are bounded and validated before managed installation; archive paths and metadata are never trusted as destination paths or authority.
- Plugin code runs in a separately supervised process. On the currently supported Linux runtime path, Bubblewrap isolation, Landlock restrictions, seccomp deny filters, no_new_privs, a minimal environment, and controlled inherited descriptors are applied by the trusted launcher. Seccomp is a deny filter, not a complete syscall allowlist.
- Configured sandbox controls are mandatory. If a required control or prerequisite is unavailable, runtime launch fails closed; there is no unsandboxed fallback. Runtime execution is disabled by default.
- Resource limits are only claimed where the operating system actually enforces them. In particular, RLIMIT_CPU is cumulative CPU time, not a CPU percentage/quota. Memory and process-count enforcement depends on a delegated cgroup v2 subtree. The presence of a controller or a successful capability probe alone is not proof that a configured limit is being enforced.
- Secrets remain in the native credential store. Only opaque references are persisted in ordinary configuration; resolved values are short-lived and delivered through the protected process-bound channel. They must not appear in model context, conversation history, logs, command-line arguments, environment variables, ordinary files, or plugin JSON-RPC.
- Process shutdown, approval recovery, and Tool event handling must not silently replay work. A process is not considered stopped until termination and reaping are confirmed; pending approvals and in-flight operations are not automatically resumed after restart.

These are architectural requirements, not a claim that every platform implementation or enforcement mechanism is complete. Section 16 records the current acceptance status and outstanding validation.

### 15.4 Known platform limits and deferred safeguards

The current enforced plugin runtime is Linux-only and depends on the Bubblewrap-based launcher. The Linux private credential channel is implemented, but actual memory/process enforcement through a delegated cgroup v2 subtree has not been demonstrated in the user's WSL environment. CPU quota enforcement is not provided by RLIMIT_CPU. Windows AppContainer, ACL, Job Object, and protected named-pipe isolation/credential delivery remain design direction, not implemented platform support. Unsupported platforms must not silently fall back to unrestricted plugin execution.

Package signing, publisher identity verification, provenance, online distribution/catalogue trust, and automatic update trust are deferred. The initial local package workflow validates package structure and contents but does not establish who authored a package or whether its publisher is trusted. A future distribution system must define those trust decisions explicitly rather than treating successful ZIP/manifest validation as provenance.

Persistent user-configurable sandbox policy controls for package-level plugin runtimes are implemented and user-validated. Global defaults and sparse per-plugin overrides are stored separately from plugin-authored configuration and are enforced on the next package-runtime start. Integration and Managed Service processes retain their independent policies and are outside this settings system. Operation-level Cancel and Force Quit are implemented and user-accepted; Windows sandbox enforcement and real delegated-cgroup acceptance remain open as described elsewhere.

### 15.5 Explicit non-goals

The Toolbox security boundary does not attempt to:

- Certify arbitrary third-party plugin code as safe or guarantee that a plugin's behavior matches its description.
- Treat manifest validation, package installation, process separation, or user approval as substitutes for sandbox enforcement.
- Protect against compromise of the user's operating system, kernel, application process, or local administrator account.
- Make remote services, MCP servers, web content, files, or plugin-returned data trustworthy merely because they are accessed through an Integration.
- Give plugins direct control over model inference, model residency, application scheduling, or application-owned persistence.
- Provide a general-purpose agent permission model in this milestone. Agent-specific availability and permissions remain deferred; an agent created from a chat cannot exceed that chat's access boundary.
- Support VRAM-intensive Tools by allowing plugins to manipulate model residency. Such Tools remain unsupported until the application-owned resource coordinator described in Section 12 exists and is accepted.

Security work should remain proportionate to the current milestone: enforce the defined boundaries, state platform limitations honestly, and do not expand this architecture into an unbounded threat-model or hardening project. New safeguards that materially change behavior require an explicit design decision and acceptance criteria.

## 16. Related documents

- [Toolbox Design](TOOLBOX_DESIGN.md)
- [Toolbox Implementation](TOOLBOX_IMPLEMENTATION.md)
- [Main application architecture](../ARCHITECTURE.md)
- [Roadmap](../ROADMAP.md)

## 17. Installation Manager and shared dependency architecture

**Status:** Accepted architecture with staged implementation. Delivered foundations are listed in Section 17.8; transaction orchestration, shared lifecycle aggregation, and migration remain incomplete.

### 17.1 Purpose and boundary

The Installation Manager is an application-owned planner and coordinator above the existing package archive, registry, Integration configuration, credential, and Managed Service primitives. It coordinates package installation/update/removal with shared provider provisioning and consumer ownership. It does not replace those primitives or become a second plugin process supervisor.

Package inspection and extraction remain read-only validation plus safe materialization of authored package content. The Installation Manager adds dependency resolution, previewable plans, explicit provisioning, provider ownership, transaction journaling, and reconciliation. It is not a package catalogue, publisher identity system, signing authority, or arbitrary package-script runner.

The package remains a validated, non-executable `.bvrplugin` data container. It carries our authored Tool/Integration/Service code, manifests, configuration templates, and declarative dependency/lock metadata. Third-party wheels, source trees, and binaries are not bundled by default. They are acquired during explicit install/update/repair through finite application-supported strategies. Startup, inference, and ordinary component use must not perform dependency downloads or unconstrained dependency resolution.

### 17.2 Provider and requirement identity

The existing `ComponentRef(package_id, component_id)` remains the current manifest-v1 component identity and compatibility path. A future manifest contract adds stable provider definitions and named requirements:

- A **provider definition** identifies a versioned implementation contract using a stable globally namespaced `provider_id`, provider version, finite kind, coexistence policy, supported scope, and an application-recognized provisioning strategy reference where applicable.
- A **requirement** identifies a stable requirement ID within its consumer component, an exact provider ID, an accepted semantic-version range, expected kind, allowed scope, and bounded selection/sharing policy.
- Package version, component identity, and provider version are distinct. A package update does not automatically imply a provider contract change.
- First-version resolution uses exact provider IDs. Capability aliases, heuristic substitution, and broad capability matching are deferred.
- Existing manifest-v1 exact component references remain valid until a separately implemented and tested migration translates them. They are not silently reinterpreted as provider requirements.

Provider installations are distinct from provider definitions. Each Toolbox-managed installation has its own stable installation ID, installed version, scope, integrity/source metadata, provenance, and owned files. Side-by-side versions are allowed only where the provider's declared isolation/coexistence contract permits them. Singleton conflicts block a plan; installing a new consumer never silently upgrades or downgrades a shared provider.

### 17.3 Ownership, instances, consumers, and leases

The manager records three separate relationships:

1. **Supplied by:** the package/component that declared or originally supplied a provider definition or provisioning recipe. This is provenance.
2. **Owned by Toolbox:** the manager's responsibility for the installed provider copy, files, and lifecycle.
3. **Consumed by:** the component or configured instance that requires a provider installation or instance.

Provisioned third-party dependencies live in Toolbox-managed locations. Removing the package that originally declared a dependency does not remove a Toolbox-managed provider still consumed elsewhere. Authored component code remains package-local; if another package requires that component implementation, its supplying package must remain installed unless a separately designed extraction mechanism exists.

An Integration implementation, configured Integration instance, Service implementation, Service instance, and running process are distinct records. Existing `IntegrationInstanceRef`, `IntegrationConfigStore`, credential storage, `IntegrationUsageTracker`, and `ManagedServiceHost` remain authoritative for their existing responsibilities. The manager adds consumer bindings and coordinated ownership; it must not duplicate configuration or secret stores.

A dependency edge records which installed provider/instance satisfies a consumer requirement. A runtime lease temporarily prevents a shared resource from being stopped or removed while an operation uses it; a lease is not a permanent consumer edge. Secrets never appear in manifests, lock files, plans, provider records, or journals.

### 17.4 Resolution, scope, and lifecycle

Resolution considers compatible Toolbox-managed installations first, then providers proposed by the package/plan, then supported provisioning sources. It validates provider identity, kind, version range, platform/interpreter compatibility, and scope. Ambiguous candidates are surfaced for explicit resolution. Existing committed edges are stable and are not opportunistically rebound on startup.

The initial supported runtime scopes are:

- **Provider-isolated:** a private runtime owned by one provider installation. This is the default for Python dependency closures.
- **Service-instance:** a configured Service instance with its own data/configuration identity, endpoint, process, and dependency reference.
- **Existing package payload:** authored files already carried by a package.
- **Application capability:** an explicitly registered built-in betterVRAMd capability.

Application-shared environments, cross-provider Python imports, arbitrary source builds, native package managers, system-wide libraries, and unrestricted binaries are not first-version strategies. A consumer reaches a provider through its declared interface; it does not gain arbitrary import access to another provider's private environment.

Shared-resource desired state is aggregated from all committed enabled consumers and explicit user intent. A consumer's Auto-start preference cannot stop a resource another consumer needs. The manager starts a shared provider once when policy requires it, and stops it only when no enabled consumer requires it and no active lease remains. Existing package-level Start/Stop and per-Tool Auto-start semantics remain unchanged. Component readiness continues to use the existing resolver, supplied with accurate provider and Service readiness state.

### 17.5 Provisioning sources and integrity

The initial third-party acquisition strategy is deliberately narrow: exact Python wheel artifacts from their declared official upstream package source, installed as a complete pinned closure into a provider-isolated runtime. The package's dependency lock records exact package/version, artifact filename, canonical source, compatibility metadata, and expected SHA-256 for each artifact.

The manager downloads only during explicit install/update/repair, calculates SHA-256 over the downloaded bytes, and compares it with the package's expected digest before extraction or installation. A mismatch, missing digest, unsupported artifact, or unavailable pinned source fails closed. SHA-256 establishes byte equality with the declared digest; it is not a publisher signature or independent proof of authorship.

Verified downloads may be cached by digest. Cache entries are re-verified when used. There is no fallback to another version or source. Offline use is possible only when the exact verified artifact is already available in the package or verified cache. Official release assets may be added when a concrete dependency requires them; source builds and general native provisioning require separate accepted strategies. For archive-backed Services, a provider may additionally declare a bounded set of hash-pinned UTF-8 generated files. Toolbox materializes these files into the extracted source tree during installation, only when the target does not already exist. On package update, when the pinned archive source is unchanged, Toolbox idempotently adds newly declared generated files to the existing published source and updates the persisted provider declaration; an existing file is accepted only when its bytes match the declared content, and is never overwritten. Changing the archive source pin requires a managed provider replacement rather than a package-only update. This supports upstream-generated metadata omitted from source archives without package setup scripts, runtime downloads, or Service-entrypoint workarounds. The declared file content is verified against its SHA-256 before publication or update reconciliation.

### 17.6 Plans, operations, and transactions

Mutating operations use a common immutable, reviewable plan bound to the state snapshot from which it was produced. The plan identifies the target, exact package/provider versions, selected or reused installations, new resources, consumer edges to add/change/release, affected consumers, source and integrity pins, platform requirements, active leases, data-retention outcomes, conflicts, confirmations, staging, rollback, and possible cleanup-pending work.

The manager supports inspect, resolve/preview, install, enable/disable reconciliation, explicit resource start/stop, update, remove, configured-instance operations, and repair/reconcile. Read-only inspection and preview do not mutate state. Installing third-party software, changing shared provider versions, deleting shared installations or persistent data, and changing instances used by other consumers require explicit confirmation. A provider with remaining consumers, an incompatible version constraint, or an active lease is blocked rather than silently cascaded or forcibly removed.

The manager owns a dedicated strict, versioned JSON state store for provider installations, provenance, consumer edges, resource identities, retention intent, and operation journal records. The existing PluginRegistry remains the package index; IntegrationConfigStore and credential storage remain authoritative for their data. This first version follows existing strict JSON, duplicate-key rejection, private permissions, locks, atomic replacement, and fsync conventions; SQLite is not required.

A write-ahead journal records operation intent and each side-effect result. Staged resources are not visible as committed consumer edges. One documented graph commit point atomically publishes the new manager-owned provider/consumer state and committed marker. Existing package registry and configuration stores are separate atomic stores, so the journal coordinates idempotent compensation and restart reconciliation rather than claiming a cross-file atomic transaction.

Recovery runs before dependency auto-start. An uncommitted operation preserves the prior committed graph and cleans only resources proven to be operation-owned staging. A committed operation treats the committed graph as authoritative and retries safe activation/cleanup. Active leases are recreated empty after restart. Unowned directories are never deleted; ambiguous or data-destructive discrepancies stop for repair. Cleanup failure is durable cleanup-pending state, not false success.

### 17.7 Dependency-aware removal and retention

Removing a consumer releases only its own dependency edges. It does not recursively uninstall providers or other consumers. The preview identifies resources that remain shared, resources eligible for removal, blocked resources, active leases, and user data to retain or delete.

A provider with remaining consumers is not removable by default. Removing the original supplying package does not destroy a Toolbox-managed provider still consumed elsewhere; provenance remains recorded while Toolbox owns the installation. Shared Integration instances, Service instances, runtime environments, binaries, and libraries follow the same consumer/lease rules. Configured instances, credentials, Service configuration, and persistent Service data have distinct owners and explicit retention policies. Package removal is not consent to delete them.

### 17.8 Implementation status and migration boundary

The accepted design is being implemented in independently validated stages. The following Installation Manager foundations have been delivered:

- Manifest v2 provider/requirement declarations and strict validation are implemented. Manifest v1 remains supported with its existing exact component-reference behavior.
- The manager-owned versioned state store persists provider installations, consumer edges, resources, explicit user intent, and the operation journal using the repository's existing strict JSON and atomic-write conventions.
- The pure provider resolver evaluates exact provider IDs, version ranges, scope, coexistence, and consumer constraints without mutating state.
- Deterministic install and uninstall preview plans report proposed provider/resource changes, shared-consumer retention, active-use deferral, ownership constraints, and explicit blockers. Preview generation remains read-only.

The following Installation Manager foundations are now implemented and user-validated:

- A strict Python lock-file contract, exact PyPI wheel metadata/artifact acquisition over HTTPS, SHA-256 verification, and a manager-owned verified content-addressed cache. Cache hits are re-hashed; cache storage is separate from provider installations (Implementation Slice 04).
- Provider-isolated CPython 3.14/Linux x86_64 environment staging, installation of the exact validated wheel closure from the verified cache, and ownership-aware atomic publication/rollback (Implementation Slice 05). Environments are created without pip or system site-packages; only validated purelib/platlib files are installed, and package-authored code is not executed.
- Read-only resolution of the exact committed provider installation for an Integration component, including consumer-edge/provider eligibility checks and ownership-marker/environment verification (Implementation Slice 06).
- An explicit provider-backed Integration launch mode using the provider venv interpreter and only its validated purelib/platlib paths. The trusted bootstrap retains isolated interpreter flags, excludes app/user/other-provider import paths, and exposes the provider environment through read-only Bubblewrap and Landlock boundaries. The package-carried launch mode remains unchanged and is still the compatibility path. Real WSL/Linux Bubblewrap acceptance verified provider-only imports, write denial, and STDIO/process behavior (Implementation Slice 06).

The following capabilities are not yet implemented and must not be inferred from those foundations:

- Journaled package/provider transaction orchestration, graph commit/recovery coordination, and end-to-end install/update/remove/repair execution.
- Integration/Service instance ownership, active-use leases, shared lifecycle aggregation, and dependency-aware Auto-start reconciliation.
- Web Search/SearXNG migration to the provider/lock contract.

The current package-carried wheel materializer remains the active runtime path until a separately implemented and accepted migration replaces it. Existing package install/update/uninstall behavior remains package-scoped. Slice 02 remains independent; its older package-carried runtime assumptions are reconciled only in a deliberate follow-up after that work is safely closed or explicitly re-scoped. Web Search/SearXNG preparation and package migration occur only in a dedicated later slice; preserve authored Tool, Integration, and Service code.

