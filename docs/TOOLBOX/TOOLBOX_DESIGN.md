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

> [Placeholder: Toolbox navigation, Manage and Settings destinations, and page-level behavior.]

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
