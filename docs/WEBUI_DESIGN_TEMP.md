# Temporary WebUI Design Specification

**Status:** Design direction agreed with the user on 2026-12-09.  
**Purpose:** Preserve the agreed layout, interaction model, and product feel as the implementation reference for the WebUI redesign.  
**Document type:** Temporary design specification. This is not an implementation plan, API contract, or authorization to begin implementation.

This document records the decisions made in the design conversation. Items explicitly marked **proposed** or **to be designed** are not final requirements.

## 1. Product experience and design principles

betterVRAMd should feel like a cohesive desktop application for working with local AI, not a collection of loosely connected web pages.

The interface should:
- Keep Chat as the central working environment.
- Use recognizable icons/symbols alongside clear labels.
- Keep the main workspace visually clean. Technical explanations and manuals belong in contextual help, documentation, or tooltips, not as large explanatory paragraphs on the main Chat page.
- Make model, conversation, and tool behavior configurable without forcing users into global Settings.
- Separate workspace navigation, contextual controls, and application-wide configuration.
- Expose useful local-AI controls without treating the application as a locked-down hosted service.
- Preserve clear distinctions between configured preferences, per-conversation overrides, and actual runtime state.

The existing top-bar visual treatment was positively received and should be retained as the visual baseline.

## 2. Startup and navigation

### 2.1 Startup destination

- Opening/restarting the application should land on the main **Chat** page.
- Do not reopen whichever page happened to be active before the application was shut down.
- Within an active session, normal navigation should remain predictable. Whether a browser refresh restores the current page or returns to Chat is a separate behavior to settle during implementation/design review.

### 2.2 Main navigation

Use a **persistent left sidebar with expandable submenus**.

Proposed structure:

- **Chat**
  - Main chat workspace.
- **New Chat**
  - A distinct action that creates a genuinely new conversation.
- **History**
  - Dedicated conversation-history destination. Individual conversations must not accumulate as permanent top-level sidebar entries.
- **Models**
  - Registry
  - Load
- **Monitoring**
  - CPU / GPU
  - Scheduler
  - Workers
  - Requests
- **Tools / Plugins**
  - Discover / Add
  - Registry
  - Manage / Activate
- **Library**
- **Settings**
  - Opens a modal rather than navigating to an ordinary full page.

The submenu names and exact grouping for Monitoring and Tools / Plugins are initial visual organization proposals. Their final scope and behavior require further design.

Do not add a separate Model Details submenu unless a later design decision establishes a need for it.

## 3. Chat workspace

### 3.1 Main page

Chat should be clean and focused on the conversation.

Remove the large technical explanatory paragraph currently displayed on the main Chat page, including the explanation of text/image request paths, Library document limits/formats, audio availability, and SLEEP 2.0 restrictions. That information may remain available in appropriate help/documentation surfaces, but should not occupy the main workspace.

Retain the existing positive design direction:
- No repetitive visible “You” / “Assistant” labels.
- Correct Markdown rendering, including tables.
- Icon-only copy action for messages.
- Completion statistics at the end of assistant responses.
- Edit and Regenerate behavior should preserve relevant attachments and generation settings.
- Composer remains the natural place for immediate chat actions and attachments.

### 3.2 Chat Configuration drawer

A key product requirement is richer, contextual customization of the active chat and model behavior. LM Studio's separation of chat/model/plugin behavior is a useful reference for the level of attention to customization, but betterVRAMd should develop its own organization rather than copy it mechanically.

Provide a configuration drawer accessible from the Chat workspace. It should not replace or obscure the conversation as the primary workspace.

Initial proposed tabs/sections:

**Chat**
- System instructions.
- Context and conversation behavior.
- Response formatting.

**Model**
- Temperature and sampling controls.
- Maximum response length.
- Model-specific parameters.
- Context configuration.

**Tools**
- Tools/plugins available to the conversation.
- Enable/disable controls scoped to the conversation where appropriate.
- Tool behavior and permission visibility.

**Advanced**
- Additional inference controls.
- Runtime-specific options.
- Relevant diagnostics.

These are design categories, not a final inventory of controls. Each control must be checked against actual backend/API support before implementation.

### 3.3 Configuration scope

Keep three scopes distinct:

1. **Global defaults:** persistent defaults used when creating new conversations.
2. **Conversation overrides:** choices applying only to the current conversation.
3. **Runtime state:** what the selected model, worker, scheduler, and request are actually doing.

Changing a conversation override must not silently change global defaults or other conversations. The UI should communicate when a value is inherited from defaults versus overridden locally.

Advanced/local-AI controls should remain accessible from Chat. Do not force users to visit global Settings for controls that directly affect the current conversation.

## 4. Conversation History

History must be a dedicated destination, separate from the New Chat action and separate from the main navigation's top-level entries.

The design must scale to hundreds of conversations without overwhelming the sidebar.

Proposed History capabilities:
- Search conversation titles.
- Group conversations by date or time period.
- Rename conversations.
- Archive conversations.
- Delete conversations with appropriate confirmation.
- Pagination or virtual scrolling for large histories.

The history view should make it easy to find and reopen a conversation. Creating a new chat must create a distinct conversation rather than merely clearing or reusing the current transcript.

Conversation persistence, switching, and recovery are important acceptance areas. See Section 9.

## 5. Monitoring

Monitoring should be available through a **right-side drawer**, matching the interaction pattern of the existing **Open Queue** button.

- Opening the drawer should keep Chat visible.
- It should feel like an integrated workspace panel, not a full navigation detour.
- The drawer should organize monitoring into clear areas, initially:
  - CPU / GPU
  - Scheduler
  - Workers
  - Requests

The Monitoring sidebar destination may provide a fuller monitoring workspace. The top-bar Monitor action specifically opens the contextual right-side drawer.

The exact relationship between the full Monitoring destination and the compact drawer remains to be refined.

## 6. Top bar and application actions

Retain the existing top-bar styling.

The agreed application actions are:
- **Monitor:** opens the right-side monitoring drawer.
- **Restart:** intended to restart the application. Backend operation is not yet implemented and must not be presented as functional until it exists.
- **Exit:** exits the application.

Use recognizable symbols/icons with concise labels. The application identity is already visible in the Application area, so button labels do not need to repeat the word “Application” or “app”.

## 7. Models

Models should have a navigational submenu rather than one crowded page:

- **Registry:** registered models and their management.
- **Load:** model loading workflow and relevant load state/progress.

Keep registration distinct from loading. Registering a model must not imply loading its weights.

Do not invent additional model lifecycle actions or alter existing backend semantics as part of the visual redesign.

## 8. Tools / Plugins

Tools / Plugins should have a submenu, initially organized around:
- **Discover / Add**
- **Registry**
- **Manage / Activate**

The end-user workflow and integration types still need dedicated design. The current backend catalog is declarative metadata and permission state, not an executable plugin system.

Preserve the existing security boundary:
- Catalog registration must not imply installation or execution.
- No arbitrary executable plugin loading.
- No external service connections unless separately designed and explicitly approved.
- No model-initiated tool invocation or automatic permission grants.
- Discovery, registration, installation, activation, permissions, and removal must remain distinct concepts where applicable.

This area should be designed further before any execution or external integration capability is implemented. Align with Priority 6 in ROADMAP.md.

## 9. Library

The current Library experience is straightforward and does not need a major visual redesign.

A useful future enhancement is search, especially for users with hundreds of files. This is both a UI and backend/API capability and should be designed as such.

Keep explicit attachment behavior and clear provenance. Do not silently inject Library content into prompts or introduce automatic retrieval as part of this redesign.

The user's prior decision to defer dedicated Library/PDF browser acceptance remains in force unless they reauthorize it.

## 10. Application Settings

Settings should open as a **large, centred modal** with:
- A category/navigation sidebar.
- A content area for the selected category.
- A cohesive application-settings feel, taking inspiration from the Lumo/Proton settings experience without copying it.

An Accounts category is unnecessary for this local application.

Initial proposed categories:
- General
- Appearance
- Models and inference
- Resources and VRAM
- Scheduler and workers
- API and networking
- Storage and Library
- Safety and advanced

These categories are an initial organization proposal and should be reconciled with the actual configuration schema before implementation.

Preserve the existing distinction between session-level Apply and persistent Save/reset behavior. Make restart-required changes and persistence scope clear. Chat-specific controls belong in the Chat Configuration drawer rather than being duplicated indiscriminately in global Settings.

## 11. Visual and interaction language

- Use recognizable symbols/icons paired with concise labels.
- Keep the existing top-bar visual style.
- Use expandable navigation groups in the persistent sidebar.
- Use a right-side drawer for contextual Monitoring, matching Open Queue.
- Use a right-side Chat Configuration drawer for conversation/model/tool behavior.
- Use a large centred modal for global Settings.
- Keep the Chat transcript visually dominant while drawers are open.
- Avoid long technical/manual copy on the main Chat page. Put explanatory detail behind contextual help or in documentation.

The conceptual layouts discussed during the design session were illustrative only, not pixel-perfect specifications or approved production mockups.

## 12. Existing implementation and acceptance constraints

This redesign must be implemented against the current backend and project architecture, not by assuming unsupported capabilities.

Relevant project constraints:
- betterVRAMd owns scheduling, admission, worker supervision, and lifecycle policy.
- The custom llama.cpp worker owns model/context/backend operations for SLEEP 2.0 / WAKE.
- Do not use llama.cpp's built-in `/internal/sleep` as betterVRAMd's lifecycle policy.
- Registered models remain unloaded until selected for inference.
- Current worker contract permits one awake model at a time, with a configurable pool of retained sleeping workers.
- Tools/Plugins remain non-executable and non-connected until a separate design and approval.
- The application API lifecycle should eventually be managed by normal application startup according to `api.enabled`; directly running `python -m vramd.api` is a testing path, not the intended permanent startup workflow.

### Known WebUI acceptance findings to retest after redesign

The pre-redesign browser pass was partial and found:
- New Chat/history did not reliably create distinct conversations.
- Unsubmitted draft text and a selected image attachment were lost on refresh.
- Monitoring appeared correct provisionally.
- Streaming/SSE completion, cancellation/retry, pending-state, Library attachment, telemetry-unavailable recovery, keyboard/focus/accessibility, and responsive-layout acceptance were not fully completed.

These workflows must be retested against the redesigned UI. Do not treat the pre-redesign UI findings as acceptance of the new design.

The latest ROADMAP.md records automated and CLI acceptance separately from browser acceptance. The WebUI redesign and browser retest belong to Priority 1. Keep browser/mock evidence distinct from live-model and hardware acceptance.

## 13. Resolved design decisions and remaining open questions

The following decisions were resolved while implementing the redesign:

1. **Startup and refresh:** Every fresh page load, including a browser refresh or application restart, opens Chat. In-session navigation remains available, but the previously selected workspace is not restored.
2. **Chat configuration scope:** Global generation defaults are explicitly saved in browser-local storage and are used for new chats. Reopening an existing conversation restores the most recently saved turn's generation options; changing a control affects the next request and is saved with that turn. The drawer communicates these scopes. System instructions and separate conversation-context overrides are not exposed by the current chat API. Thinking preference remains a per-model browser preference. Runtime state belongs in Monitoring, not in generation defaults.
3. **Monitoring relationship:** The top-bar drawer is a compact live overview. The full Monitoring destination is the detailed operational workspace for resources, worker lifecycle, scheduler, and request diagnostics.
4. **Monitoring navigation:** CPU / GPU opens the resource area, Scheduler opens the queue, Workers opens runtime lifecycle, and Requests opens the request list. CPU utilization is shown as unavailable because the current telemetry API does not expose it; RAM and VRAM remain available independently.
5. **History behavior:** Groups are Today, Yesterday, Previous 7 days, Earlier this month, Earlier this year, and individual older years. Title search covers loaded records; Load older remains available during a search so older pages can be brought into the search scope. Pages contain 50 records. Archive remains unavailable because the conversation API has no archive operation.
6. **Settings organization:** The category sidebar reflects the current configuration surface: Resources & VRAM, Models & inference, Advanced configuration, and API & networking. The initial General, Appearance, Scheduler and workers, Storage and Library, and Safety categories were proposals, not mandatory separate categories; no unsupported categories or controls are fabricated.

The following remain intentionally open and are deferred:

1. Which plugin/integration types and lifecycle steps should the first supported Tools / Plugins workflow expose. This remains aligned with Priority 6 in ROADMAP.md and requires separate design approval.
2. What Library search scope and indexing behavior are needed for large collections. This remains a future UI and API enhancement; automatic retrieval is not part of this redesign.
3. The exact visual treatment of the conceptual layouts remains subject to browser review. The sketches were illustrative, not pixel-perfect production mockups.

## 14. Implementation progress

### Slice 1 — Workspace shell and History

**Source implemented, validation pending.** On `vmm-sleep-wake`:
- Chat is the initial destination on a fresh page load.
- Conversation History is a dedicated workspace; conversation entries are no longer rendered in the persistent sidebar.
- New Chat is available both from the sidebar and from History.
- The long technical explanation paragraph has been removed from the main Chat workspace.

Files changed: `vramd/web/index.html`, `vramd/web/app.js`, `vramd/web/style.css`.

No tests, builds, or browser acceptance have been run for this slice.

### Slice 2 — Application shell

**Source implemented, validation pending.** On `vmm-sleep-wake`:
- Reorganized the persistent sidebar into expandable Models, Monitoring, and Tools / Plugins groups.
- Added submenu navigation for model registry/load workflow, monitoring areas, and plugin catalog areas. Existing workspace views and backend operations remain in place.
- Added top-bar Monitor, Restart, and Exit actions.
- Monitor initially opened the full Monitoring workspace; this behavior was superseded by Slice 3, which implements the contextual right-side drawer while preserving the full Monitoring destination.
- Restart is visibly disabled with an explanation because no application restart API exists yet. It is not presented as a working control.
- Exit retains the existing `/v1/app/shutdown` behavior and resource-release confirmation.

Files changed: `vramd/web/index.html`, `vramd/web/app.js`, `vramd/web/style.css`.

No tests, builds, or browser acceptance have been run for this slice. Continue with the contextual Monitoring drawer, Chat configuration drawer, and Settings modal.

### Slice 3 — Contextual Monitoring drawer

**Source implemented, validation pending.**
- The top-bar Monitor action returns to Chat when opened from another workspace, then opens the right-side drawer so Chat remains visible behind it.
- The drawer summarizes live RAM/VRAM telemetry, scheduler counts, worker state, active model, and request activity from the same refresh data used by the full Monitoring workspace. CPU utilization is not displayed because the current telemetry API does not expose a supported CPU usage metric.
- Added explicit refresh, close, View all requests, and Full monitoring actions.
- The Queue and Monitoring drawers are mutually exclusive; Escape and backdrop close the active drawer, and focus returns to the invoking control.
- The full Monitoring workspace remains available through sidebar navigation.

No automated tests, browser tests, or visual acceptance have been run for this slice.


### Slice 4 — Chat configuration drawer and Settings modal

**Source implemented, validation pending.**
- Moved the existing per-request generation controls into a contextual Chat configuration drawer and retained their original element IDs and request behavior.
- Added Chat, Model, Tools, and Advanced sections. Sections explicitly distinguish supported controls from capabilities not exposed by the current API; no system-prompt editor or executable tool controls were fabricated.
- Added a large centered Settings modal with category navigation mapped to the actual existing configuration controls: Resources & VRAM, Models & inference, Advanced configuration, and API & networking.
- Preserved session Apply, persistent Save/reset, advanced schema-driven overrides, and the in-memory API token flow.
- Settings now overlays the current workspace instead of replacing it. Escape and backdrop close the modal; the contextual drawers remain mutually exclusive.

No automated tests, browser tests, or visual acceptance have been run for this slice.


### Slice 5 — History refinement

**Source implemented, validation pending.**
- Added client-side title search over the currently loaded conversation records.
- Grouped conversations by recency: Today, Yesterday, Previous 7 days, Earlier this month, Earlier this year, and older years.
- Added incremental loading in 50-record pages using the existing conversation list endpoint's limit/offset parameters.
- Existing rename, delete, reopen, and New Chat actions remain in place.
- Archive is not exposed because the current conversation API does not provide an archive operation. Search is explicitly scoped to loaded records, and the Load older action retrieves additional pages.

No automated tests, browser tests, or visual acceptance have been run for this slice.

### Slice 6 — Design audit corrections and scope separation

**Source implemented, validation pending.**
- Moved Monitoring, Settings, and Chat configuration event binding into one-time navigation initialization. Workspace navigation no longer re-registers those handlers on every view change.
- Added keyboard focus trapping and focus restoration for the Settings modal, plus an active category indication.
- Added explicit global chat generation defaults saved in this browser. New chats use those defaults; existing conversations restore their most recently saved turn settings; edits apply to the next request and do not silently alter global defaults.
- Made History date grouping independent of daylight-saving-time day lengths and kept Load older available while a title search is active.
- Made CPU utilization explicitly unavailable in both Monitoring surfaces rather than leaving the CPU / GPU area ambiguous.
- Ensured the Monitor action always leaves Chat as the visible workspace beneath the contextual drawer, even when invoked from another destination.
- Updated the dashboard source-regression tests for the modal-based Settings and chat-first navigation, and added checks for one-time event binding, generation-default scope, Monitor behavior, Settings focus handling, and History pagination/date grouping.

The new/updated automated tests have not yet been executed. Browser tests and visual acceptance have also not been run for this slice.

## 15. Implementation discipline

This document records the agreed design direction. Implementation of the redesign was explicitly authorized by the user on 2026-12-09; this document does not authorize unrelated product or backend capabilities.

Before implementation:
- Reconcile the design with current UI source, API endpoints, configuration schema, and ROADMAP priorities.
- Identify which parts are already implemented and should be retained.
- Do not repair the old UI merely to preserve its layout; implement and validate the redesigned experience.
- Do not invent backend behavior to make a visual control appear functional.
- Keep implementation, automated testing, browser acceptance, and live hardware acceptance as separate activities.
- Obtain separate user authorization before starting work outside the approved redesign or a dedicated validation session.

---

**Temporary design reference:** `docs/WEBUI_DESIGN_TEMP.md`  
**Related active plan:** `docs/ROADMAP.md`, Priority 1 (WebUI acceptance) and Priority 6 (Tools/Plugins design).


### Slice 7 — Chat workspace hierarchy and icon language

**Source updated, browser acceptance pending.**
- Reworked the Chat workspace into a conversation-first layout with a quieter transcript canvas, clearer empty state, and a single integrated composer surface.
- Increased the visual hierarchy and legibility of the model picker and immediate chat controls while keeping attachment limits and capability notes available contextually rather than as permanent clutter.
- Replaced the sidebar, top-bar action, chat configuration, attachment, send, History, and Monitoring refresh text glyphs with consistent inline SVG icons. This avoids font-dependent Unicode rendering and keeps icons crisp at different display scales.
- Preserved existing element IDs, form semantics, API behavior, and the Queue / Monitoring drawer layout.
- No browser visual or interaction acceptance has yet been performed. The screenshot must be reviewed at desktop and narrow viewport widths before treating this slice as accepted.


### Slice 8 — Chat reference alignment and configuration navigation

**Source updated on `vmm-sleep-wake`; visual and interaction acceptance pending.**
- Used `docs/test_chatui.png` as the visual reference for the composer hierarchy: prompt area, compact attachment actions, then Model and Thinking controls.
- Removed the ambiguous Clear action. New Chat remains the explicit way to start a separate conversation.
- Restored the five most recent saved conversations as compact sidebar entries beneath a collapsible Recent chats group. Delete actions appear on hover or keyboard focus; History remains the full searchable archive.
- Main navigation groups start collapsed, with a more legible chevron indicator and clearer submenu spacing.
- Replaced the stacked Chat configuration sections with four tabs: Chat, Model, Tools, and Advanced. Only the selected tab's content is displayed, and tab switching keeps the drawer open. Keyboard arrow/Home/End navigation is supported.
- Kept supported generation controls and their existing element IDs/request behavior. API-unsupported conversation instructions, response-format overrides, and executable tools are identified as unavailable rather than presented as working controls.
- Changed Settings category navigation to switch the visible category content instead of scrolling through one long page. The four categories remain mapped to the existing configuration surface.
- Preserved existing model selection, Thinking preference, attachments, Library selection, and send/cancel behavior.

Files changed: `vramd/web/index.html`, `vramd/web/app.js`, `vramd/web/style.css`, `docs/WEBUI_DESIGN_TEMP.md`.

No tests, builds, or browser acceptance have been run. The user will perform visual and interaction validation locally.
