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

> [Placeholder: simple-list presentation, package rows, collapsed Advanced component list, package Start/Stop, Update/Uninstall.]

## 4. Component-level presentation

> [Placeholder: component types, readiness/status, dependencies, auto-start behavior, and expanded details.]

## 5. Settings page

> [Placeholder: global settings, per-Tool settings sections, availability, auto-start, and defaults.]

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
