# Toolbox Design

**Status:** Product and interaction design for the Toolbox subsystem. This document records the agreed user experience, interaction behavior, and presentation contracts.

This document owns the user-facing information architecture, interaction model, and visual behavior of Toolbox. System contracts and implementation details belong in the Toolbox Architecture and Implementation documents.

## 1. Product principles and terminology

### Product principles

- **Toolbox is the management workspace.** Users discover, install, configure, and manage plugin packages in Toolbox. The chat's Tools control is for per-conversation activation, not package administration.
- **Packages contain independently managed capabilities.** A plugin is the installable package; its Tools and Integrations are distinct components. Components retain their own enablement, dependencies, readiness, and lifecycle even when shipped together.
- **Global availability and chat activation are separate.** A globally available Tool becomes eligible for selection in any new or existing chat, but is never silently activated in a conversation. Each chat explicitly selects its own Tools against the live eligible catalogue.
- **Selection is not authorization.** A selected Tool may still require approval for a particular action. Approval scope is explicit, narrow, reviewable, and revocable; it does not become a global grant by implication.
- **The application remains in control.** The model requests actions through supported structured Tool calls. The application validates, authorizes, coordinates, and records them. Neither model output nor plugin code can grant itself access or bypass application policy.
- **Keep model residency stable unless resources require otherwise.** Ordinary Tools should run without automatically sleeping the model. Any VRAM/resource transition is application-managed; plugins never control model residency directly.
- **Make state and failure understandable.** Installation, global enablement, initialization, process state, dependency readiness, and effective availability are distinct. A failure should be visible and isolated to the affected component where possible.
- **Design for extension without pretending unfinished work is delivered.** The architecture can accommodate third-party packages and multiple Integration strategies, while the UI and status language must distinguish implemented capabilities from planned ones.

### Product terminology

| Term | Meaning in the Toolbox experience |
|---|---|
| **Toolbox** | The application workspace for discovering, installing, configuring, and managing plugins and their components. |
| **Plugin** | An installable package that may provide one or more Tools, Integrations, or both. |
| **Component** | An independently identifiable Tool or Integration declared by a plugin. |
| **Tool** | A capability that can be selected for a conversation and invoked by the model through the supported structured protocol. |
| **Integration** | A configured connection to, or capability from, an external service or system. |
| **Action** | A specific operation exposed by a Tool, with its own input contract and authorization requirements. |
| **Integration instance** | A configured use of an Integration component, including non-secret settings and references to securely stored credentials. |
| **Dependency** | A declared requirement from one component to another; readiness is evaluated for the dependent component, not automatically for the whole package. |
| **Global availability** | Whether a Tool is eligible for use across the application, subject to readiness, dependencies, and policy. |
| **Chat activation** | The explicit selection of eligible Tools for one conversation. It does not change global settings or authorize every action. |
| **Approval** | A user decision for a specific action, scoped to one invocation or a supported remembered grant for the current conversation. |

The Architecture document is the authoritative source for the full system/domain contracts. This section defines the user-facing vocabulary and principles that should remain consistent across Manage, Settings, and chat.

## 2. Toolbox navigation and page structure

### Navigation

- The former **Tools / Plugins** navigation entry is named **Toolbox**.
- Toolbox exposes exactly two product destinations:
  - **Manage** for installed plugin packages and their component lifecycle.
  - **Settings** for global Toolbox behavior and Tool-level settings.
- Opening Toolbox defaults to **Manage**. The user can move between Manage and Settings through the Toolbox navigation without returning to another application area.
- The retired Mock-test page is not a Toolbox destination. Deterministic mock runtime/model support remains test infrastructure only; it is not exposed as a user-facing page or direct invocation path.

### Page responsibilities

**Manage** is the operational inventory and package-lifecycle surface. It owns adding local packages, inspecting installed packages and their components, package-level Start/Stop, Update, and Uninstall. Component-specific controls and details are presented within the relevant package rather than creating a separate top-level page for every Tool or Integration.

**Settings** is the configuration surface for global Toolbox behavior and the settings declared by individual Tools. It includes the global Auto-start master and the collapsible Tool settings sections described in Section 5. Settings do not replace Manage's package lifecycle controls, and chat-level Tool selection remains in the chat rather than being moved into Toolbox.

The existing application-wide **Settings → Advanced Configuration → Plugins** group remains the location for plugin runtime/host configuration exposed through the application configuration schema. It is distinct from the Toolbox Settings page: the latter presents user-facing Toolbox and Tool preferences, while Advanced Configuration retains the lower-level plugin runtime settings.

### Navigation boundaries

- Toolbox does not provide a separate Mock-test or direct plugin-invocation destination.
- Integration connection management lives in the dedicated **Integrations** subview within Toolbox. It does not introduce a third top-level Toolbox destination in the current information architecture.
- Each Integration component's identity line distinguishes its `integration_type` capability identity from its `adapter_type` implementation strategy (for example, `mcp.stdio · adapter: mcp.stdio`). This is descriptive metadata, not a promise that every registered adapter has an executable handler.
- Chat Tools selection, per-chat activation, approvals, and conversation activity remain in the chat experience.
- Package installation/removal and global component management remain in Toolbox Manage; chat controls cannot install, update, start, stop, or uninstall packages.

## 3. Manage page

### Package list presentation

Manage uses a compact **simple-list** layout with one top-level row/card for each installed plugin package. The layout is a compact package list using the existing betterVRAMd color scheme, typography, and established controls.

Each package row presents the information and package-level actions together:

- Package name, plugin identifier, and version.
- Short package description.
- Actual package runtime status.
- **Start / Stop**, **Update**, and **Uninstall** actions.

The list is package-oriented, not a permanently expanded inventory of every component. Avoid turning each Tool or Integration into a separate top-level card or duplicating package lifecycle actions on component rows.

### Package-level Start and Stop

- **Start** starts the plugin runtime for the package, including all runtime components belonging to that package.
- **Stop** stops that package runtime and its runtime components as one package-level operation.
- The displayed status reflects the actual runtime state; it must not be inferred from global Tool availability or Auto-start preferences.
- Start/Stop is independent of each Tool's Auto-start preference. A manual Start remains available even when Auto-start is disabled, and changing an Auto-start preference does not itself start or stop a package.

### Advanced component disclosure

Each package row contains a collapsed-by-default **Advanced** disclosure. Expanding it reveals the components declared by that package, including each component's name and description. This is where component-specific details and preferences belong; the default list remains compact.

- Show Tools and Integrations as independently identifiable components.
- Each Tool component has its own **Auto-start** preference.
- A Tool's Auto-start preference is persisted independently in the host-managed plugin configuration under the reserved `bettervramd_auto_start_tools` key. Updating it must preserve the plugin's other configuration fields.
- The preference is per Tool component, not per package. A package runtime is started once at application startup if at least one of its declared Tool components is configured for Auto-start and the global Auto-start master is enabled.
- Do not imply that a component's Auto-start setting controls global chat availability. Availability, Auto-start preference, and actual package runtime state are separate.

### Update and uninstall

**Update** and **Uninstall** remain package-level actions aligned with the package heading, not repeated inside the Advanced component list.

Uninstall presents explicit data-retention choices: **Keep data**, **Delete data**, or **Cancel**. The user must be able to understand that retained configuration/credentials are distinct from removing the installed package. The underlying package validation, transactional update/uninstall, and retention behavior remain application-owned; the UI must not introduce a weaker lifecycle path.

### Scope boundary

Manage presents the installed package inventory and its lifecycle. It does not expose direct Tool invocation, a Mock-test page, or per-chat activation. Chat selection and action approval remain in the chat experience; global Tool settings are described in Section 5.

## 4. Component-level presentation

### Where components appear

Tools and Integrations are shown as components within their owning plugin package's **Advanced** disclosure on Manage. The disclosure is collapsed by default so the main package list remains compact. Components are not separate top-level package rows and do not receive duplicate package Start/Stop, Update, or Uninstall controls.

Each component entry should identify:

- Component name.
- Component type: **Tool** or **Integration**.
- Its short manifest-provided description.
- Its current component-level state where the application has meaningful status to show.
- Any component-specific preference supported by that component, including the independent Auto-start switch for Tool components.

Keep the component's identity and state distinct from the containing package's runtime state. A package can be running while one of its components is unavailable because it is disabled, uninitialized, blocked by a dependency, or otherwise not ready.

### State and readiness presentation

The UI must not reduce component state to a single enabled/running indicator. Where relevant, distinguish:

- **Globally enabled:** permitted for application use under Toolbox settings.
- **Initialized / ready:** required initialization and operational checks have succeeded.
- **Dependency-ready:** all declared component dependencies are currently satisfied.
- **Available:** eligible for selection/use after global settings, runtime, readiness, dependencies, and policy are considered.
- **Auto-start:** whether this Tool component is a candidate for package startup when the global Auto-start master is enabled.

A running package process does not imply that every component is ready or available. Likewise, Auto-start does not mean globally enabled, and neither state means the Tool has been activated in a chat.

When a component is unavailable because of a dependency, the interface should identify the affected component and, where available, the missing, disabled, or unready dependency. Do not mark unrelated components in the same package unavailable merely because one component is blocked. Dependency relationships are declared by packages and evaluated by the application; users do not manually construct the dependency graph in Manage.

### Component relationships and controls

- Components remain independently identifiable even though package runtime Start/Stop controls the complete package runtime.
- Dependencies may connect Tool and Integration components in either direction. The UI should not imply that Integrations can only be dependencies of Tools.
- A Tool component exposes its own Auto-start preference inside Advanced. Integration components do not receive a Tool Auto-start control.
- The Tool Auto-start preference is independent of global Tool availability and chat activation.
- Do not expose a component-level process Start/Stop control where the runtime contract is package-scoped.
- Normal disable/shutdown of a component in active use is blocked. Any future Force Shutdown affordance must be an explicit, clearly distinguished interruption action; it is not the same as cancelling an individual Tool operation.

Detailed lifecycle states, dependency resolution, and enforcement rules are defined in the Architecture document. The Manage UI should present those states accurately without exposing internal implementation details as user-facing controls.

## 5. Settings page

### Page structure

Toolbox **Settings** presents global Toolbox behavior first, followed by a compact list of installed Tools. Each Tool has its own settings section, collapsed by default. Keep the existing betterVRAMd visual system and compact list treatment consistent with Manage.

### Global Auto-start master

- Provide one clearly labelled global **Auto-start** master switch.
- It is disabled by default.
- When disabled, application startup does not automatically start plugin runtimes for Tool Auto-start preferences.
- When enabled, application startup may start a package runtime if at least one declared Tool in that package has its own Auto-start preference enabled.
- The master switch is a saved preference for application startup. Changing it in the Settings page does not immediately start or stop a plugin.
- Manual package Start/Stop in Manage remains independent of this setting.

### Per-Tool settings sections

Each Tool section exposes the settings relevant to that Tool, including:

- **Global availability:** whether the Tool is enabled for potential use in chats. This is separate from selecting the Tool in an individual conversation.
- **Auto-start:** whether this Tool makes its containing package eligible for automatic startup when the global master switch is enabled.
- **Tool-declared configuration:** fields described by the Tool component's manifest `config_schema`, rendered from the declared schema rather than hardcoded per-Tool UI.

Tool-declared fields should support the schema types and constraints the application accepts. The implementation has exercised toggle, text, enum-choice, and bounded-integer fields; future supported schema controls should follow the same schema-driven contract. Invalid values must be rejected by the application rather than silently coerced by the UI.

Each Tool section is collapsed by default. Expanding one reveals that Tool's controls and declared settings without forcing every Tool's settings onto the page at once. Tools without a settings schema remain valid and should not display an empty or misleading settings form.

### Independent settings and persistence

The following values must remain visibly and behaviorally distinct:

- Global Tool availability.
- Per-Tool Auto-start preference.
- Global Auto-start master.
- Actual package runtime state.
- Per-chat activation, which is controlled from the chat and is not edited here.

Changing a setting updates its own persisted value only. In particular, changing availability or Auto-start preferences does not itself start or stop the package runtime. The global master and per-Tool Auto-start preferences are evaluated together by manager-owned application startup orchestration; multiple Auto-start Tools in one package still result in one package runtime start.

Tool configuration fields are stored through the plugin configuration path and validated against the Tool's declared schema. Auto-start uses its reserved host-managed preference and must not overwrite unrelated plugin configuration. Integration instance configuration and credentials are separate concerns, not ordinary Tool settings. Named Integration instances and their non-secret schema-declared configuration are managed in the dedicated Integrations subview; credential values remain within the separate credential boundary.

### Scope boundary

Settings configures global Toolbox and Tool preferences. It does not replace Manage's package lifecycle actions, expose per-chat activation, grant action approvals, or provide unrestricted sandbox-policy editing. Lower-level plugin runtime settings exposed through **Application Settings → Advanced Configuration → Plugins** remain separate, as described in Section 2.

## 6. Startup and runtime feedback

### Startup progress

Application startup performs package discovery and preflight before starting eligible runtimes. Terminal output should make the stages understandable:

1. Toolbox preflight begins.
2. Installed packages and manifests are discovered and validated.
3. Component inventory and dependency readiness are evaluated.
4. Required host, runtime, and sandbox prerequisites are checked.
5. The global Auto-start master and per-Tool Auto-start preferences are evaluated.
6. Eligible package runtimes are started, with per-package outcomes reported.
7. A final Toolbox readiness summary is emitted.

The global Auto-start master being disabled is an intentional skip, not a startup failure. Likewise, a package with no Tool component configured for Auto-start is not an error. Startup failures should identify the affected package/component and reason, while allowing the main application and unrelated eligible packages to continue.

### Runtime status

Manage displays the actual package runtime state on each package row. Component-level readiness and availability belong in the expanded Advanced disclosure. Keep these concepts distinct in labels and status presentation:

- **Stopped**, **Starting**, **Running**, and **Stopping** describe package runtime lifecycle.
- **Failed** indicates a reported package/runtime or component initialization failure.
- **Dependency blocked** indicates that a declared dependency is missing, disabled, unavailable, or not ready.
- **Ready** indicates the component has passed its applicable initialization and readiness checks.
- **Unavailable** indicates the component cannot currently be used, even if its package runtime is running.
- **Auto-start enabled/disabled** describes a saved startup preference, not the current runtime state.

Use concise, user-readable status text. Where a component is blocked, show the affected component and the known reason rather than presenting the whole package as broken. A failure in one package or component must not obscure the state of unrelated packages.

### Operation feedback

Package Start, Stop, Update, and Uninstall actions provide clear progress and terminal feedback. The interface should distinguish an operation in progress from the resulting runtime state; a request to start is not proof that the package is running. Errors should identify the failed operation and preserve enough context for the user to understand what happened without exposing secrets or raw internal tracebacks.

Update must remain available for a running or stopped package. The application performs an orderly runtime stop under its package-mutation guard before replacing package files. If the process cannot be confirmed stopped/reaped, the update is rejected and the installed package remains untouched. Uninstall retains its explicit data-retention choice and stop requirement.

### Recovery and failure behavior

- Broken or unregistered package directories are reported as such; they are not silently adopted, executed, or deleted.
- A failed package/component initialization is isolated and reported. The application itself should still start when an individual plugin fails.
- Unexpected plugin process exit is visible as a failure. Do not imply that the application automatically restarts a failed plugin.
- If process termination/reaping cannot be confirmed, report the failure and block package mutation or restart until the process state is safe.
- Interrupted Tool operations and approval recovery are shown in conversation activity, not disguised as successful package/runtime status. Historical Tool events are not automatically replayed after restart.
- Do not claim that full dependency explanations, effective sandbox-policy explanations, or persistent sandbox controls are already available. Their user-facing treatment remains incomplete and is tracked in the Architecture/Implementation documents.

The detailed lifecycle and recovery contracts belong to the Architecture document. This section defines the feedback users should receive and the distinctions the interface must preserve.

## 7. Install, update, and uninstall interactions

### Install a local package

The current package acquisition flow is local-file based. Manage provides an **Add / Install plugin** action that opens the user's file picker for a `.bvrplugin` package. Online catalogues and in-app package discovery/download are deferred and must not be implied by the current UI.

The interaction should:

1. Let the user choose a local `.bvrplugin` file.
2. Present the selected package and begin the application-owned inspection/validation flow only after the user confirms installation.
3. Show clear progress while the package is inspected, validated, materialized, and registered.
4. Add the package to the Manage list only after installation and registry persistence both succeed.
5. On failure, explain that installation did not complete and leave the source file and any prior valid installation untouched.

The UI must use the existing application package pipeline. It must not unpack archives itself, execute package code during inspection, derive trusted identity from the filename, or provide a weaker alternate installation route.

Validation feedback should distinguish at least an unsupported/invalid package, an already installed plugin identity, an unsafe or malformed archive, and a filesystem/registration failure. Keep low-level paths and diagnostics out of the primary message; expose safe actionable detail where available.

### Update an installed package

Update is a package-level action on the package row. It uses the same local package selection and validation rules as installation and must verify that the replacement package is the intended plugin identity.

- Keep Update available whether the package is currently running or stopped.
- During file selection/upload, prevent duplicate Update submissions for that package.
- The application coordinates an orderly runtime stop under the package-mutation guard before replacing package files.
- If the runtime cannot be confirmed stopped and reaped, reject the update and preserve the existing installed package.
- Preserve the package's configuration and credentials across updates unless a separately designed migration explicitly requires user input.
- Report success only after the replacement package is committed and registered. On failure, clearly distinguish a rejected update from a completed update with a cleanup warning.

Do not expose component-level Update actions. Updating a package updates the package, not an individual Tool or Integration.

### Uninstall and retained data

Uninstall is a package-level action. Before committing removal, present three explicit choices:

- **Keep data:** remove the installed package while retaining its associated configuration and credentials.
- **Delete data:** remove the installed package and its associated configuration and credentials.
- **Cancel:** leave the package and its data unchanged.

The dialog must make clear that Keep data is the default retention-safe choice and that Delete data is destructive. Do not silently delete configuration or credentials as a side effect of removing the package.

The application owns the uninstall transaction and runtime guard. The UI must report whether package removal succeeded, whether retained data remains, and whether post-commit cleanup is still pending. It must not imply that a failed cleanup restored an already committed package registration.

### General interaction rules

- Disable or guard duplicate submissions while the same package operation is in progress.
- Preserve the package row and its last known truthful state while an operation is pending; do not optimistically report success.
- Show a clear success or error notification when the operation reaches a terminal result.
- Keep package operations separate from Tool availability, per-Tool Auto-start, and per-chat activation.
- Broken/orphaned installations may be reported for diagnosis, but the UI must not silently adopt or delete them.

The Architecture document owns the transactional, filesystem, registry, and process-safety contracts. This section specifies the user-facing flow and feedback.

## 8. Chat Tools and configuration experience

### Live Tool selector

The chat composer **Tools** control opens the selector for the current conversation. It lists Tools from the live eligible catalogue, not a frozen list captured when the conversation was created. Newly installed or globally enabled Tools can therefore become selectable in existing chats as well as new ones.

- Each Tool has a compact on/off switch for this conversation.
- A Tool that is globally disabled, unavailable, or blocked by dependencies is visibly unavailable and cannot be activated.
- If a Tool is globally enabled and dependency-ready but its package runtime is stopped, switching it on offers a confirmation to start the package runtime and enable the Tool for the current chat.
- Confirming starts the package through the application-owned package lifecycle and applies the chat selection. Cancelling leaves both runtime and chat selection unchanged.
- A Tool that is not running is shown OFF in the selector even if the chat has a prior selection. The interface must not imply that a stopped Tool is currently ready for use.
- Activating a Tool in one chat does not activate it in another chat or change its global availability.

The selector is anchored to the Tools button. It closes when the user clicks outside, presses Escape, or moves focus to the composer or another unrelated control. Interacting within the selector must not close it prematurely. Opening the Tools selector closes the Library popover, and opening Library closes Tools; the two popovers must not stack.

### Per-chat Configure experience

The chat's **Configure** surface presents the Tools selected for that conversation and their supported per-chat settings.

- Each Tool is identified by name and has a clear on/off control.
- Supported per-chat setting values override that Tool's global defaults only for the current conversation.
- The UI distinguishes inherited global values from chat-specific overrides and provides a way to restore an individual setting to its global default.
- Changing a chat setting must not modify Toolbox global settings or another conversation.
- A per-chat control cannot override global disablement, missing dependencies, failed readiness, or security restrictions.
- Per-chat Integration instance selection is presented in a dedicated **Integrations** section within **Chat → Configure → Tools**. Each Tool → Integration dependency has a full-width connection selector, shows the effective connection and whether it comes from a chat override, global default, or automatic selection, and offers **Use global default** when an override is active. The composer Tools picker remains limited to Tools; it does not contain Integration connection controls.
- Chat-specific Integration configuration-value overlays are implemented separately from instance selection. In a saved chat's Configure → Tools → Integrations area, the editor distinguishes inherited instance values from chat overrides, saves sparse differences, and supports per-field and full reset. The conversation must already exist before this editor is available.

A new chat may have no conversation ID until its first message is persisted. This must not block Tool or Integration selection before the first turn. Hold a selected Integration connection as a pending chat override, then persist it after the conversation is created and before that first turn is dispatched. The pending state is communicated as **“Choice saved for new chat”**. Existing-chat overrides persist immediately. Conversation-scoped remembered-approval review is a separate management action and must not gate normal chat Tool use.

### Approval prompts

When an action requires approval, show a compact prompt identifying the **Tool** and requested **Action**. Include a collapsed **Tool call** disclosure that the user can expand to inspect the raw JSON arguments before deciding.

Provide the supported decisions:

- **Allow once:** approve only this exact pending invocation.
- **Always allow:** remember the grant for this exact action in the current chat. Do not present a global grant. Agent-scoped grants remain deferred until a trusted agent identity and agent feature are implemented.
- **Deny:** do not execute the pending action.

Make the approval scope explicit in the wording. A remembered grant must remain reviewable and revocable. Approval UI is a presentation and decision-relay surface; the application remains the authority that validates and enforces the decision. Approval never expands the Tool's resource/sandbox scope.

### Tool activity in the conversation

Tool calls and outcomes appear as first-class conversation activity and remain part of the conversation history. The activity display should make the operation's lifecycle understandable without overwhelming the conversation:

- Show the Tool and Action identity.
- Represent approval waiting, running, completed, failed, cancelled/denied, and interrupted states accurately. A user denial is stored as a cancelled durable event but presented as a denied outcome in the conversation.
- Keep raw arguments and results collapsed by default, with an explicit affordance to inspect them.
- Present a concise result or safe error summary when available.
- Preserve the relationship between the original Tool call, any approval prompt, and the final outcome as the event changes state.
- Support multiple calls and repeated Tool rounds within one logical model turn without presenting each intermediate result as a separate completed user turn.

Completed activity is historical and must never execute again merely because a conversation is restored. Pending approvals are not silently approved after restart; in-progress operations become interrupted and are not automatically resumed or retried. User-facing Cancel and Force Quit controls remain incomplete and must not be presented as supported until their operation contract and cleanup behavior are finished.

### Ownership boundary

WebUI presents Tool selection, configuration, activity, and approval decisions. It does not parse model output, create trusted Tool definitions, authorize actions, or execute plugin code. WebUI and CLI use the same application-owned invocation and authorization path; full interactive CLI activity/approval parity remains open.

## 9. Accessibility, responsiveness, and visual system

### Visual consistency

- Reuse the existing betterVRAMd color palette, typography, spacing, and established controls across Manage, Settings, and chat Tool surfaces.
- Preserve the confirmed simple package-list structure and the existing betterVRAMd visual system; no external image reference is required.
- Keep package rows compact and scannable. The Advanced component disclosure and individual Tool settings sections are collapsed by default so secondary detail does not overwhelm the primary page.
- Use consistent labels and status treatments for the same concepts across pages. Do not use color alone to communicate enabled, running, unavailable, failed, or approval-required states.

### Accessibility and interaction

- All navigation, disclosure controls, switches, dialogs, and package actions must be operable by keyboard as well as pointer.
- Provide visible focus indication and preserve logical focus order when opening or closing a disclosure, popover, or dialog.
- Give switches and icon-only actions accessible names that describe the setting or operation and its current state.
- Ensure collapsed Advanced and per-Tool settings sections expose their expanded/collapsed state to assistive technology.
- Dialogs must keep focus within the active dialog while open, provide an accessible title and clear action labels, and return focus to the initiating control when dismissed.
- Chat popovers follow the outside-click, Escape, and focus-dismissal behavior in Section 8 without closing when the user interacts inside them.
- Status and operation outcomes must be available as text, not conveyed solely through transient color or animation.

### Responsive behavior

Manage and Settings should remain usable at narrower window sizes without turning the package inventory into an unreadable dense table. Package identity and primary lifecycle actions remain discoverable; secondary component detail remains inside Advanced. Controls may reflow as needed, but must not be hidden in a way that removes access to essential package or Tool settings.

Exact responsive breakpoints and pixel-level layout remain implementation choices. Preserve the existing application visual system rather than introducing a separate Toolbox theme.

## 10. Design decisions and unresolved questions

### Settled design decisions

The following decisions are established and should not be reopened during visual polish without an explicit product change:

- Toolbox has two destinations: **Manage** and **Settings**; Manage is the default.
- Manage uses a compact package-level simple list. Each package has package-level Start/Stop, Update, and Uninstall; its components are inside a collapsed Advanced disclosure.
- Package Start/Stop controls the complete plugin runtime. Each Tool component has an independent Auto-start preference.
- Settings has a global Auto-start master, disabled by default, and collapsed per-Tool settings sections. Tool-declared fields are rendered from the component's configuration schema.
- Global Tool availability, per-Tool Auto-start, global Auto-start master, package runtime state, and per-chat activation are separate.
- A Tool is explicitly selected per conversation. A stopped but otherwise eligible Tool may prompt the user to start its package when switched on.
- Approval prompts identify the Tool and Action, show raw arguments in a collapsed disclosure, and offer Allow once, chat-scoped Always allow, and Deny.
- Tool activity is part of conversation history, with raw arguments/results collapsed by default and no automatic replay after restart or history restoration.
- The existing betterVRAMd visual system is retained. The simple-list image is a structural reference, not a color/style specification.

### Open design and interaction work

The following areas require additional product/UI design or implementation before they can be described as complete:

- **Integration configuration overlays:** implemented. Each conversation stores a sparse overlay keyed by its Integration instance reference. Effective values recursively merge the instance's saved non-secret configuration with that chat's overlay, then validate the merged result against the current component schema. The overlay never mutates the saved instance configuration or another chat. The effective configuration fingerprint participates in process identity, so different chat-effective values are isolated while identical effective configurations can reuse a process. Credential bindings remain instance-owned and are not part of the overlay.
- **Dependency and policy explanation:** a clear user-facing explanation of why a component is unavailable, including dependency readiness and effective sandbox permissions. Persistent global sandbox defaults and per-plugin overrides also need their own controls and explicit inheritance presentation.
- **Operation controls:** user-facing Cancel and Force Quit for individual Tool operations, plus the distinct dependent-component Force Shutdown flow, including confirmation, affected-operation reporting, and cleanup/error outcomes.
- **CLI interaction:** per-conversation Tool selection, interactive approvals, activity/results, non-interactive approval behavior, cancellation, and the decision about whether Tool-enabled CLI conversations remain non-persistent.
- **VRAM-intensive Tools:** user-facing feedback for application-managed resource acquisition, model Sleep/Wake, release, and recovery once the resource coordinator exists. Such Tools remain unsupported until that coordinator is implemented and accepted.
- **Initial built-in capabilities:** Web Search and workspace-restricted read-only Files need their Integration/Tool implementations and end-to-end chat experience. Their detailed settings and activity presentation should be finalized with those implementations.
- **Visual detail:** remaining responsive refinements for other Toolbox surfaces and detailed layouts for future operation-control dialogs.

These are not permission to imply unfinished features exist in the current UI. Where the product surface is not implemented, the design and status documentation must say so plainly.

### Explicitly deferred scope

The following are intentionally deferred rather than unresolved decisions for this Toolbox milestone:

- Agent-specific availability, settings, and approval review. A chat-created agent remains bounded by its parent chat.
- Online package catalogues/download distribution, publisher identity, signing, and package provenance.
- Broad filesystem access beyond the initial workspace-restricted read-only Files capability.
- Windows plugin sandbox/credential-channel implementation and broad cross-platform sandbox acceptance.
- VRAM-intensive Tool use before application-owned resource coordination is complete.

The Architecture document owns system-level contracts and security boundaries. The Implementation document owns the code/test evidence and remaining implementation checklist. This section records the user-facing decisions and open experience work only.

## 11. Related documents

- [Toolbox Architecture](TOOLBOX_ARCHITECTURE.md)
- [Toolbox Implementation](TOOLBOX_IMPLEMENTATION.md)
- [Main application architecture](../ARCHITECTURE.md)
- [Roadmap](../ROADMAP.md)
