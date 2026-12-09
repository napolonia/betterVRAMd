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

The WebUI now separates Discover / Add, Registry, and Manage / Activate into distinct destinations. Discover / Add records a local descriptor, Registry is a read-only view of registered metadata, and Manage / Activate exposes only the existing catalog-enabled and permission-grant settings. The current backend catalog remains declarative metadata and permission state, not an executable plugin system.

Preserve the existing security boundary:
- Catalog registration must not imply installation or execution.
- No arbitrary executable plugin loading.
- No external service connections unless separately designed and explicitly approved.
- No model-initiated tool invocation or automatic permission grants.
- Discovery, registration, installation, activation, permissions, and removal must remain distinct concepts where applicable.

This area should be designed further before any execution or external integration capability is implemented. Align with Priority 6 in ROADMAP.md.

## 9. Library

The current Library experience is straightforward and does not need a major visual redesign. It provides explicit upload, list, preview, download, and delete workflows with local-storage and no-automatic-indexing explanations.

A useful future enhancement is search, especially for users with hundreds of files. This is both a UI and backend/API capability and remains deferred until the search scope and API behavior are designed.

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
6. **Settings organization:** The category sidebar reflects the current configuration surface: Resources & VRAM, Models & inference, Advanced configuration, and API & networking. The initial General, Appearance, Scheduler and workers, Storage and Library, and Safety categories were proposals, not mandatory separate categories; no unsupported categories or controls are fabricated. The implemented modal switches category content in place and retains the existing Apply versus persistent Save/reset behavior.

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


### Slice 9 — Follow-up usability and visual refinement findings

**Reported by the user on 2026-12-09; consolidated for design correction. Implementation status is tracked below; visual acceptance remains pending user review.**

The following items were observed during the user's review of the current redesign. They are requirements/findings to address in the next refinement pass. They do not authorize unrelated backend changes. Preserve existing API and lifecycle behavior unless a specific supported change is identified.

#### 9.1 Recent chats: delete affordance

- Replace the **X** used to delete a conversation in the Recent chats list with a recognizable **trash/delete icon**.
- The current X reads as “close” or “dismiss”, not “delete”. The icon must communicate the destructive action clearly.
- Keep the action's accessible name/tooltip explicit (for example, “Delete conversation”) and retain any existing confirmation behavior.

#### 9.2 Chat transcript: message alignment and visual identity

- Give the user's messages and the assistant's messages distinct, deliberate placement in the transcript.
- The user's message should be visually slotted/aligned to the **right**; the assistant's response should be visually slotted/aligned to the **left**.
- Do not rely on a chat-bubble icon plus nearby text as the primary distinction. The transcript layout itself should communicate who is speaking through alignment, message grouping, spacing, and restrained styling.
- Keep the result readable for long messages, Markdown, code blocks, tables, and narrow viewports. Avoid making message content feel cramped or excessively wide.

#### 9.3 Copy individual code blocks

- When an assistant response contains code, provide a copy action on each individual code block.
- Copying a code block must copy only that block's code content, not the surrounding assistant message, explanation, or other code blocks.
- Retain the existing whole-message copy action as a separate action if it remains useful. The two actions must be visually and accessibly distinguishable.
- This is a UI enhancement subject to the actual Markdown rendering structure. Do not claim support for code-block copying until it works for all supported code languages and multi-block responses.

#### 9.4 Keep the composer visible while the transcript scrolls

- The Chat prompt/composer must remain visible and anchored at the bottom of the Chat workspace while the assistant generates long responses.
- The transcript should be the independently scrollable region. New streamed content must not push the composer below the viewport or require the user to scroll to the bottom just to reach the prompt.
- Preserve enough bottom spacing so the last message is not hidden behind the composer.
- Check desktop and narrow viewport layouts, including the behavior when the on-screen keyboard is present where applicable.

#### 9.5 Separate the active conversation from Recent chats

- The conversation currently being used should have its own clearly visible entry/identity above the **Recent chats** submenu/group.
- The active conversation should not also appear as a duplicate entry inside Recent chats.
- Recent chats should contain previous/recent conversations, not the currently active one.
- When **New Chat** creates a conversation, it becomes the active conversation in the dedicated current-chat position. It should not be inserted into Recent chats while it is still the active chat.
- Because the current conversation is already directly accessible, it does not need its own submenu. Keep Recent chats as the collapsible group for switching to other conversations.
- Preserve History as the full searchable archive.

#### 9.6 In-app Back navigation and mouse back button

- The browser/mouse Back action should navigate within the WebUI's own navigation flow when the user has moved from History to an individual conversation.
- Expected example: open **History** → select a conversation → press the mouse Back button → return to **History**, rather than navigating away from the WebUI or changing the browser tab's external page.
- Implement this using coherent in-app navigation/history state, not by globally disabling the browser's Back behavior.
- Back/Forward buttons, keyboard navigation, and ordinary browser navigation must remain predictable. Direct page refresh and opening a conversation URL (if supported) must not break.
- Confirm the existing routing/state model before implementation; do not assume a routing framework or invent URL behavior.

#### 9.7 Models submenu: preserve expanded state and improve Refresh placement

- In **Models → Load**, using **Refresh** currently causes the **Advanced** disclosure/toggle to collapse/reset.
- Refreshing model data must not reset unrelated user interface state. Preserve the Advanced expanded/collapsed state across refresh.
- Revisit the Refresh button's placement. Its current position between other controls feels visually awkward; group it with the page-level refresh/status actions using consistent spacing and hierarchy.
- Refresh should update data, not rebuild the page in a way that discards the user's current interaction state.

#### 9.8 Rename the Models → Load destination

- The **Load** label does not accurately describe the destination because that page offers more than loading alone.
- Choose a label that reflects the full set of operations and information actually present on the page. A candidate such as **Model Operations** may be considered, but is not final until the page's actual scope and navigation labels are reconciled.
- Keep the distinction between the model Registry and the operational/lifecycle workspace clear. Do not rename backend commands or change model lifecycle semantics as part of this UI label correction.

#### 9.9 Models submenu destinations must be distinct

- The Models submenu entries currently appear to display the same content rather than separate destinations.
- **Registry** and the operational page (currently labelled **Load**) must each open their own clearly differentiated view, with a matching active submenu state and page heading.
- Reuse existing supported views and API operations. If the current implementation routes both entries to one shared view, correct the view selection rather than fabricating a new backend feature.
- Verify that direct submenu clicks, navigation after refresh, and navigation back/forward all retain the correct destination.

#### 9.10 Preserve operation feedback long enough to read

- On the Models → Load/operations page, after the user invokes **Unload**, a status message appeared but automatic refresh removed it before it could be read.
- Operation feedback must remain visible long enough to be read and must not be immediately erased by a background polling/refresh cycle.
- Separate transient operation results/notifications from the periodically refreshed model data. A data refresh must not overwrite a recent success or error message.
- Prefer a stable status area with clear success/error wording. If the message is dismissible, keep it until dismissed or until a reasonable, user-visible timeout; do not let routine polling control its lifetime.
- Apply the same principle to other model operations that produce user feedback.

#### Refinement acceptance checklist

The next browser review should explicitly check:

1. Delete uses a trash icon and clearly communicates deletion.
2. User messages align right and assistant messages align left, with long-form content remaining readable.
3. Each code block has an independent copy action that copies only that block.
4. The composer remains visible while long responses stream; only the transcript scrolls.
5. The active conversation is shown separately; Recent chats excludes it.
6. Mouse Back returns from an opened History conversation to History within the WebUI.
7. Models → Load/operations keeps Advanced expanded state and has a coherent Refresh placement.
8. The operational destination has a name that accurately reflects its scope.
9. Models → Registry and the operational destination open distinct views.
10. Unload and other operation feedback is not erased by automatic refresh.

These are visual and interaction acceptance items for the user's local browser review. The user will perform that testing; do not run local browser tests, builds, or commands on the user's PC unless separately requested.

#### Slice 9 implementation update — first chat/navigation pass

The following source changes have now been made on `vmm-sleep-wake`:

- **9.1 Recent chats delete affordance:** replaced the X with a recognizable trash-can SVG icon. The explicit accessible name, tooltip, and existing confirmation flow remain.
- **9.2 Message alignment:** user messages align to the right and assistant/system messages to the left. No visible “Your message” or “Assistant response” speaker tags are added; the existing accessible group names remain available to assistive technology.
- **9.3 Per-code-block copy:** every rendered fenced code block receives its own “Copy code block” action. It copies only that block's code. The separate message-level copy action remains unchanged.
- **9.4 Sticky composer:** the Chat workspace now uses a bounded vertical layout. The transcript scrolls independently while the composer and its controls remain anchored at the bottom of the chat workspace. Responsive sizing rules are included for narrower and shorter viewports.
- **9.5 Active conversation identity:** added a dedicated “Current chat” entry above Recent chats. The active conversation is excluded from the Recent chats list, which now contains only previous conversations. New Chat remains represented in the dedicated slot before it has a saved conversation record.

These changes are source implementation only. No tests, builds, or browser checks were run; the user will validate the visual and interaction behavior locally. Remaining Slice 9 findings (9.6 onward) are still pending.

#### Slice 9 implementation update — navigation and Models pass

The remaining Slice 9 refinements have now been implemented in the WebUI source:

- **9.6 In-app Back/Forward:** view changes and saved-conversation selections create browser-history entries using the current URL. Back from a selected conversation returns to the preceding in-app view (including History); Forward restores the selected conversation. The browser's normal navigation is not globally disabled.
- **9.7 Models refresh state:** each registered model row now preserves its Advanced disclosure state and entered per-model GPU policy, GPU ratio, context size, and parallel-slot values when model data is refreshed. The Models refresh action is positioned in the page heading and has a clearer label.
- **9.8 Destination naming:** the operational submenu is **Load**, matching the design specification. The earlier “Model Operations” label was too broad and obscured the intended Registry / Load distinction.
- **9.9 Distinct Models destinations:** Registry contains model discovery, registration, and registered-model administration. Load contains the model lifecycle table with load, wake, switch, unload, and per-load Advanced options. The page heading and active submenu item follow the selected destination. The two tables are rendered from the same model data but expose only the actions appropriate to each workflow.
- **9.10 Operation feedback:** model-operation success and error messages now have a dedicated status area separate from polled model data and the transient global notice. Refresh polling does not overwrite this feedback; it remains visible until dismissed.

The source changes do not introduce new backend endpoints or claim unsupported backend capabilities. As requested, no tests, builds, or browser acceptance checks have been run. Local validation remains with the user.

#### Slice 9 follow-up correction — Models submenu and Advanced placement

Following the user's review, the Models navigation has been corrected to match Section 7 of this specification:

- **Registry** is the registered-model workspace: discover model files, register them, and manage registered entries.
- **Load** is the lifecycle workspace: load, wake, switch, and unload registered models, with per-load settings.
- The model tables now separate administrative actions from lifecycle actions instead of putting both workflows in one destination.
- In the Load table, the **Advanced** disclosure is placed after the lifecycle buttons, at the end of the action group.
- The prior “Model Operations” label has been reverted to **Load** because the destination is now specifically about loading and worker lifecycle.

No backend endpoints or lifecycle semantics were changed. No tests, builds, or browser checks were run.

### Slice 10 — Tools / Plugins workflow separation and remaining design alignment

**Source updated on `vmm-sleep-wake`; visual and interaction acceptance pending.**

- **Discover / Add** is a separate destination containing the existing local descriptor form. It explicitly explains that this is not connected to an external discovery service and does not install or connect an integration.
- **Registry** is a read-only view of the registered descriptor identities, descriptions, and catalog-only status.
- **Manage / Activate** is a separate configuration view for the existing catalog-enabled flag, permission grants, and descriptor removal. The page explicitly states that these settings do not activate execution, connect services, or allow model-initiated tool calls.
- All three destinations have distinct headings, active submenu state, and in-app navigation entries. The existing `/v1/plugins` catalog API remains the only source of data and behavior.
- **Library** remains intentionally simple: upload, list, preview, download, and delete are present. Search remains deferred because it needs a defined search/indexing scope and API support; no automatic retrieval or prompt injection was added.
- **Settings** already matches the resolved design: a centered modal with Resources & VRAM, Models & inference, Advanced configuration, and API & networking categories. The existing Apply and persistent Save/reset scopes are retained; unsupported settings categories are not fabricated.

The user will perform browser visual and interaction review. No tests, builds, or browser checks were run.



### Slice 11 — Review corrections and System inspection destinations

**Source updated on `vmm-sleep-wake`; visual and interaction acceptance pending.**

- The top-bar Monitor button now opens the contextual drawer over the current workspace and no longer forces navigation back to Chat. Explicit drawer actions still navigate when the user asks for the full Monitoring workspace or Requests.
- CPU cards in the compact drawer and full Monitoring workspace use a blue/white treatment consistent with resource telemetry styling.
- Monitoring submenu destinations are now separate in-page views: CPU / GPU, Scheduler, Workers, and Requests. The request list is separated from the Scheduler panel.
- Settings' System memory controls are explicitly grouped into Resources & VRAM, so they no longer remain visible when another category is selected. Other settings controls remain mapped to their actual API/configuration scope.
- Navigation group icons now receive the same green hover, focus, expanded, and active-submenu feedback as ordinary navigation icons.
- Added a System navigation group with Terminal and Log files destinations. These are clearly marked as unavailable: console output currently goes to process stdout, rotating file logging already exists, but there are no HTTP endpoints for browser terminal streaming or safe log reading. No shell execution or arbitrary filesystem access was introduced.

No backend endpoints were added. No tests, builds, or browser checks were run.


### Settings category visibility correction

The shared runtime configuration form is now shown only for Resources & VRAM and Models & inference. Advanced configuration and API & networking display their own panels without the unrelated runtime-settings heading and session Apply controls, while the underlying configuration values and persistence behavior remain unchanged.


### Slice 12 — Chat empty state, Monitoring metric colours, and Models destinations

**Source updated on `vmm-sleep-wake`; visual acceptance pending.**

- The Chat transcript no longer displays a scrollbar while its empty-state placeholder is the only content. The empty-state placeholder is removed as soon as a message is rendered, restoring normal transcript scrolling.
- The compact Monitor drawer now uses the same green telemetry accent as the Monitoring page's RAM/VRAM meters for System RAM and GPU memory. The incorrect blue/white CPU styling has been removed; CPU uses the normal neutral treatment because utilization is unavailable.
- Models navigation is restored to the intended two-workspace structure: **Registry** for discovery/registration/removal, and **Manage** for the complete operational table. Manage includes Inspect, Estimate, default selection, projector association, load/wake/switch/unload, and the per-model Advanced disclosure at the end of the action group. Registry retains only Remove among registered-model actions.
- Inspect/Estimate detail output now appears in Manage, where those actions are available.

No backend behavior or API endpoints were changed. No tests, builds, or browser checks were run.

### Slice 13 — Single Registry list with inline removal

Following the user's visual review, the Registry workspace now uses only the discovered-model list. Registered models in that list show an enabled **Remove** action instead of a disabled **Registered** button. Unregistered models continue to show **Register** (or the existing manual-projector choice when needed). The separate registered-model table has been removed from Registry; the operational model table remains only in Manage. The device-wide VRAM telemetry note is retained beneath the Manage table.

Removal continues through the existing model unregister action, including its confirmation and status feedback. No API or backend behavior changed. No tests, builds, or browser checks were run; the user will validate locally.


### Slice 14 — Browse model directories

The Find Models path field now has a **Browse…** action. It opens a folder picker backed by an authenticated, read-only API endpoint. The picker starts at the configured or currently entered model directory, navigates one directory level at a time, supports moving to the parent folder, and applies the selected folder to the path field. The user still explicitly chooses **Scan directory** to discover GGUF files; browsing does not scan, register, or load models.

The backend returns only immediate child directories (not file listings), skips symlinked child directories, and does not modify filesystem contents. No tests, builds, or browser checks were run; the user will validate locally.


### Slice 15 — Preserve per-model Advanced load controls across refresh

Manage model rows are now constructed directly in the visible Manage table instead of being cloned from a detached staging row. This avoids browser form-control clone semantics replacing live user-entered values with default values during the five-second auto-refresh. The existing per-model state snapshot/restore remains in place, keyed by the explicit model name stored on the row. Registry removal remains available only in the discovery list; Manage keeps its operational actions and Advanced controls.

No tests, builds, or browser checks were run; the user will validate locally.

### Slice 16 — Recover unsent Chat drafts and image attachments

**Source implemented on `vmm-sleep-wake`; browser acceptance pending.**

The previously recorded refresh-recovery finding is now addressed in the WebUI source:

- Unsent composer text is saved as the user types.
- Selected JPEG, PNG, and WebP image attachments are stored in browser IndexedDB, keeping large image data out of localStorage.
- On a fresh page load, the draft and supported image attachments are restored to the Chat composer, with a visible notice.
- Text-only localStorage fallback is used if IndexedDB is unavailable; image recovery requires IndexedDB.
- Draft state is cleared when a new chat is deliberately created or when a turn is durably submitted. If submission fails before the turn is saved, the typed prompt is returned to the composer.
- A restore guard prevents a late IndexedDB read from overwriting text or attachments the user has already started entering.

No server-side draft endpoint or conversation persistence behavior was added. The draft is browser-local and is not synchronized between browsers or devices.

No tests, builds, or browser checks were run. The user will validate refresh recovery locally.

### Remaining implementation boundaries and acceptance

The source audit against this specification found no additional unimplemented redesign item that can safely be completed as a frontend-only change without changing an agreed scope or inventing backend behavior. The following remain intentionally unavailable or deferred:

- **Conversation archive:** the conversation API has no archive operation. History search, date grouping, rename, delete, and paginated loading are implemented.
- **Chat system instructions, separate context overrides, and custom response formatting:** the current chat API does not expose these controls.
- **Executable Tools / Plugins, external discovery, installation, and service connections:** intentionally deferred pending separate design approval and the Priority 6 security/integration work.
- **Library search:** deferred until search scope and indexing behavior are designed and supported by an API. Automatic retrieval remains out of scope.
- **Application Restart:** remains disabled until a supported restart operation exists.
- **Terminal streaming and safe log reading:** the current API has no terminal stream or bounded log-list/tail endpoints. The System destinations explain this limitation and do not expose shell or arbitrary filesystem access.

The remaining items in Section 12 concerning streaming/SSE completion, cancellation and regeneration, pending-state, Library attachment, telemetry-unavailable recovery, keyboard/focus/accessibility, and responsive layout are **browser acceptance tasks**, not claims of verified completion. They remain for the user's local review. No local browser, build, or test validation has been performed by the assistant.
### Slice 18 — Simplify Advanced Settings and composer Library picker

- Removed the redundant disclosure toggle inside Settings → Advanced configuration; the category now displays its content immediately.
- Narrowed the Advanced inventory to specialist Application, Paths and storage, Worker lifecycle, Scheduler and queue, Model registry, and Logging fields. Everyday GPU, memory, inference and API settings remain in their dedicated categories; internal fields are not repeated.
- Moved the Chat composer Library picker above its trigger, matching the existing Tools popover so the chat panel's anchored overflow does not clip the menu below the composer.
- No local tests, builds, or browser acceptance checks were run; these remain for user validation.

### Slice 17 — Keep Advanced selection usable and make preflight match load settings

Following local review, three Manage/Estimate refinements were implemented:

- **GPU policy menu stability:** the five-second model refresh now leaves the existing Manage rows untouched while a per-model GPU policy select is focused. This prevents the native dropdown from closing while the user is choosing an option. The next refresh after focus leaves the selector reconciles the table.
- **Estimate uses the Advanced settings:** the shared per-model option reader now supplies the same GPU policy/layer ratio, context size, and parallel slot values to both **Estimate** and **Load**. The estimate endpoint accepts and validates those optional query overrides and passes them to the manager's existing estimate_model_memory method. The manager already supports these per-worker overrides without mutating global configuration.
- **Visible estimate inputs:** the preflight result now states the effective GPU offload setting, context size, and parallel slots used for the calculation. This makes it possible to confirm which settings the estimate actually evaluated.
- **RAM/VRAM emphasis:** Estimated RAM and Estimated VRAM now have larger, higher-contrast, distinct teal and indigo treatments so the two headline resource requirements are easier to spot.

The Load action continues to send the same per-model options to the existing /v1/models/load route. The manager validates the overrides and passes them into model lifecycle selection and worker launch; they are per-worker settings and do not rewrite global configuration.

No tests, builds, or browser checks were run. The user will validate the dropdown interaction, estimate changes, load behavior, and visual emphasis locally.



### Slice 19 — Store Chat images in the Library

Chat image attachments now follow the same persistent Library rule as document attachments:

- Selecting JPEG, PNG or WebP images in the Chat composer uploads each image to the managed Library before adding it to the pending message.
- The Library accepts and validates JPEG, PNG and WebP files alongside TXT, Markdown and PDF, with the existing 10 MiB per-file storage limit. Chat keeps its stricter 8 MiB per-image and 16 MiB combined attachment limits.
- The Library workspace lists images with their file metadata and supports preview, download and delete.
- The Chat Library picker can attach supported images as well as text documents. Image bytes are integrity-checked when read back from the Library.
- Unsent image drafts continue to be recoverable from browser IndexedDB, including their Library file reference. Once sent, the conversation retains its own managed image attachment copy, so deleting the separate Library asset does not break the saved conversation.
- Removing an image from the pending composer does not delete the Library asset. Library deletion remains an explicit action in the Library workspace.

No tests, builds, or browser checks were run; the user will validate locally.



### Slice 20 — Keep routine API access logs out of normal terminal output

- The HTTP handler now records routine request/response access lines at DEBUG rather than INFO.
- Normal API startup therefore keeps the terminal focused on application-level messages, warnings and errors.
- The standalone `python -m vramd.api` entry point explicitly raises the logging threshold to DEBUG when `debug = true`, even if the configured general log level remains INFO.
- Setting `log_level = "DEBUG"` also enables access records through the normal logging-level configuration.
- No request handling, response behavior or API endpoints were changed.

No tests, builds, or browser checks were run; the user will validate locally.


### Slice 21 — Correct Settings category visibility and save placement

- Fixed Settings category navigation to use the same category-selection function as the initial modal open. The shared Runtime settings form is now hidden on Advanced configuration and API & networking, rather than remaining visible when switching categories.
- Moved the persistent runtime-defaults save action to the bottom of the Runtime settings form, after the session Apply action. Its label and status text now clearly describe saving runtime defaults for future launches.
- Removed that runtime-defaults save action from Specialist options. Advanced fields retain their own per-field **Save override** actions, which apply to those specialist settings.
- No backend behavior or API endpoints changed. No tests, builds, or browser checks were run; the user will validate locally.
