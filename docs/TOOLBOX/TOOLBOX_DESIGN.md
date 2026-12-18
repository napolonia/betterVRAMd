# Toolbox Design

**Status:** Structure created. Product and interaction decisions will be migrated and reviewed section by section.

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
- Integration connection management belongs within the Toolbox component/Integration experience when that UI is implemented; it does not introduce a third top-level Toolbox destination in the current information architecture.
- Chat Tools selection, per-chat activation, approvals, and conversation activity remain in the chat experience.
- Package installation/removal and global component management remain in Toolbox Manage; chat controls cannot install, update, start, stop, or uninstall packages.

## 3. Manage page

### Package list presentation

Manage uses a compact **simple-list** layout with one top-level row/card for each installed plugin package. The layout reference is [`docs/simple-list.png`](../simple-list.png). The image communicates the list structure only: retain the existing betterVRAMd color scheme, typography, and established controls rather than copying the illustration's temporary Paint styling.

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

Tool configuration fields are stored through the plugin configuration path and validated against the Tool's declared schema. Auto-start uses its reserved host-managed preference and must not overwrite unrelated plugin configuration. Integration instance configuration and credentials are separate concerns, not ordinary Tool settings; their full configuration UI remains part of the unfinished Integration experience.

### Scope boundary

Settings configures global Toolbox and Tool preferences. It does not replace Manage's package lifecycle actions, expose per-chat activation, grant action approvals, or provide unrestricted sandbox-policy editing. Lower-level plugin runtime settings exposed through **Application Settings → Advanced Configuration → Plugins** remain separate, as described in Section 2.

## 6. Startup and runtime feedback

> [Placeholder: loading, starting, stopping, ready, unavailable, failed, and recovery states.]

## 7. Install, update, and uninstall interactions

> [Placeholder: local package selection, validation feedback, retention choices, confirmation, and errors.]

## 8. Chat Tools and configuration experience

> [Placeholder: composer selection, per-chat activation, approval prompts, and Tool activity.]

## 9. Accessibility, responsiveness, and visual system

> [Placeholder.]

## 10. Design decisions and unresolved questions

> [Placeholder.]

## 11. Related documents

- [Toolbox Architecture](TOOLBOX_ARCHITECTURE.md)
- [Toolbox Implementation](TOOLBOX_IMPLEMENTATION.md)
- [Toolbox Architecture](TOOLBOX_ARCHITECTURE.md)
