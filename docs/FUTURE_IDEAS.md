# Future ideas — betterVRAMd and llama.cpp

This is a shared exploratory and decision-history document for both repositories. Entries marked **Idea** or **Researching** are not approved implementation requirements. Approved items are moved into the owning architecture and roadmap; their entries remain here as decision history.

## Status rules

- **Idea:** recorded for exploration only.
- **Researching:** technical feasibility is being investigated; not approved for implementation.
- **Approved:** explicitly accepted and moved into the owning architecture and roadmap.
- **Promoted:** no longer a future idea; retained here only as decision history.

Do not let an unapproved idea silently change current architecture or priorities.

## 1. Advanced memory-state preservation

**Scope:** llama.cpp, coordinated with betterVRAMd resource accounting  
**Status:** Idea — not approved

Explore preserving more than model weights between requests:

- KV cache.
- CUDA graphs and graph-related resources.
- Additional runtime buffers or backend state.
- Selective preservation policies based on memory pressure and wake cost.

Questions:
- Which state can be restored safely across context recreation?
- Which objects contain device/context-specific references?
- How should host RAM usage, wake latency, and compatibility be measured?
- Can the feature be optional per model/backend?

Current baseline remains model-weight SLEEP 2.0 with context/KV/compute recreation. Do not infer that KV or CUDA graph preservation is supported.

## 2. Expanded multi-model residency and role orchestration

**Scope:** both  
**Status:** Idea — not approved

Explore coordinated model roles such as reasoning/planning and acting/execution, with multiple registered models available without simultaneous VRAM residency.

Current implementation already supports a bounded pool of retained sleeping workers. Future exploration is broader:
- Model-role routing and handoff.
- RAM-aware residency and eviction under memory pressure.
- Priority/fairness between models and tasks.
- Explicit policy for whether one or multiple workers may be awake.
- Resource estimates for model transitions and shared host pages.

The existing retained-sleeping-worker pool is not approval for concurrent multi-model inference or an autonomous agent workflow.

## 3. Continuous interactive AI / asynchronous conversation

**Scope:** both  
**Status:** Idea — future-future exploration only

Explore moving beyond a strict one-message → one-inference → one-response interaction.

Possible capabilities:
- Keep the conversation input available while inference is running.
- Accept follow-up information while another task is generating.
- Associate multiple tasks with one conversation, including independent branches.
- Decide whether new input updates a task, interrupts it, reprioritizes it, or starts a separate task.
- Stream multiple task responses independently and cancel them individually.
- Separate evolving conversation state from execution state.
- Schedule interactive work against background reasoning under constrained RAM/VRAM.

Research questions:
- What can llama.cpp slots and continuous batching provide?
- What task/conversation orchestration must live in betterVRAMd?
- How should context snapshots, KV cache, branches, cancellation, fairness, and out-of-order completion work?
- Can the orchestration layer remain backend-agnostic?

This is a long-term concept, not a request to add concurrent inference now.

## 4. Resource-aware tool orchestration

**Scope:** both  
**Status:** Idea — not approved. The separate WebUI roadmap approves a permissioned catalog/configuration foundation only; it does not approve model-initiated execution or resource-aware orchestration.

Explore allowing an inference model to request supported tools or external services, for example ComfyUI for image generation, while betterVRAMd coordinates scheduling and resource impact. Integration does not require betterVRAMd to own or launch the external application's process.

Possible workflow:
1. The model emits a structured tool request and arguments.
2. betterVRAMd validates the tool, arguments, permissions, and resource policy.
3. Resource requirements and concurrency limits are checked.
4. If tool execution conflicts with retained model GPU resources, betterVRAMd requests SLEEP 2.0.
5. The tool executes under its own isolation and timeout policy.
6. betterVRAMd wakes the same model when safe, returns the result to the conversation, and resumes inference.
7. Failures, cancellation, timeouts, and result provenance are bounded and recorded.

Questions:
- Which tool protocol and integrations should be supported?
- Who owns tool process isolation, permissions, and execution?
- How are GPU/RAM requirements declared?
- How are timeouts, failures, cancellation, and result provenance represented?

Integrating with an external application does not mean betterVRAMd must own or launch that application's process.

## 5. Native cross-platform application and backend abstraction

**Scope:** primarily betterVRAMd; backend changes may affect llama.cpp  
**Status:** Idea — not approved

Long-term direction:
- Native Linux and Windows applications, with Windows treated as a first-class platform rather than a WSL-only frontend.
- A core resource/lifecycle manager independent of the UI.
- llama.cpp as the initial backend, with other backends considered only after a stable backend contract exists.
- CLI, GUI, API, diagnostics, and automation built around the same manager.

Questions:
- Which OS-specific memory and GPU interfaces are required?
- What should the backend interface guarantee?
- Can a backend expose estimates, lifecycle transitions, cancellation, and streaming consistently?

## 6. MTMD-native VMM optimization

**Scope:** llama.cpp  
**Status:** Idea — not approved

The current multimodal sleep implementation destroys MTMD state and reloads the projector and auxiliary models on wake. Explore a later optimization in which MTMD-owned projector/auxiliary weights can participate in a safe VMM backup/restore lifecycle.

This would require complete ownership discovery for projector weights, embedded audio-generation models, MTMD schedulers, compute buffers, streams, and per-sequence state. Do not simply extend main-model VMM enumeration or remove lifecycle guards without a complete transaction and tests.

## 7. Promoted — bounded thinking budget with reserved answer capacity

**Scope:** betterVRAMd and the llama.cpp inference contract  
**Status:** Promoted to approved implementation scope; tracked as Priority 0 in ROADMAP.md

The user approved prioritizing this after identifying a Chat failure mode in which Thinking/reasoning can consume the available context or generation capacity before a final answer is produced. The resulting incomplete inference was treated as a failure and could leave the existing conversation unable to accept further prompts.

Implementation requirements:
- Bound the number of generated reasoning tokens independently of the overall context window.
- Preserve a configurable minimum answer budget so reasoning cannot consume the entire generation allowance.
- Stop or transition out of the thinking phase cleanly when its budget is reached, then allow final-answer generation where the model/template supports that distinction.
- Keep the total context and `max_tokens` limits authoritative; the thinking cap must not increase the overall generation budget.
- Expose the limit clearly in Chat and retain it with request metadata/history.
- Treat reasoning-only/context-exhausted output as an incomplete, recoverable turn rather than closing or poisoning the conversation.
- Preserve partial reasoning/output and define whether incomplete assistant turns are included in subsequent model context.

Research and implementation questions:
- Can the active chat template and llama.cpp response format enforce a separate reasoning budget, or would this require a two-phase generation strategy?
- How can a transition to final answer be requested without relying on model-specific hidden tokens or unsafe prompt assumptions?
- What should happen when a model emits no explicit reasoning channel or cannot switch thinking mode?
- How should streaming, cancellation, token accounting and context trimming behave at the boundary?

A token cap alone may simply truncate generation before an answer. Do not implement this as a naive `max_tokens` reduction; the design must preserve a path to the final answer.

## 8. Promoted idea — safe retained wake preflight

**Scope:** both  
**Status:** Promoted to active architecture

Before restoring retained weights, check the complete model-weight plus context/compute footprint against configured VRAM/RAM limits and reserves. Use one bounded retry only for states proven safe to retry; otherwise quarantine and fully unload/reload. Never report awake before restoration and context recreation succeed.

This is no longer an exploratory feature. Its active contract is documented in the architecture and implementation status documents.

## 9. Promoted idea — local-first WebUI experience

**Scope:** betterVRAMd  
**Status:** Promoted to approved project scope; implementation planned in phases

The current browser dashboard is a functional management and inference surface, but the intended product experience is a cohesive local AI workspace with familiar chat-oriented navigation and a clear separation between everyday interaction and system administration.

### Product direction

- A persistent application frame with clear navigation and a compact global status area.
- **Chats:** start a new conversation, browse current and older conversations, reopen them, and manage conversation history.
- **Library:** a dedicated place to add, browse, and manage files that can be attached to conversations. File retention, limits, and model access must be explicit.
- **Tools / plugins:** a dedicated area to discover and configure integrations that models may be allowed to use. This is a UI and product requirement, not evidence that model tool-calling or plugin execution already exists.
- **Monitoring:** a dedicated view for system RAM, VRAM, GPU, active/retained workers, and request queue activity.
- **Settings:** a dedicated location for application, inference, model, and integration settings, with clear distinction between session-only and persisted values.
- **Model operations:** registration, inspection, estimates, projector association, load/unload, and recovery remain available without overwhelming the chat experience.
- A small global status/queue summary should keep relevant operational information visible without turning every page into a monitoring dashboard.

### Product constraints

- Local-first, single-user application. Do not add accounts, sign-up, multi-tenant infrastructure, or production SaaS complexity.
- Keep the existing manager/API as the control plane; the UI must not launch or manage llama.cpp processes directly.
- Preserve the existing lifecycle, resource-budget, queue, cancellation, and worker-ownership invariants.
- Use progressive disclosure: everyday chat stays simple, while advanced generation, model, resource, and operational controls remain accessible in their dedicated places.
- Do not present planned library retrieval, plugin execution, or tool calling as available until the corresponding backend contracts and safety controls exist.

### Phased delivery

1. **Application shell and navigation:** establish the persistent frame and separate Chat, Models, Monitoring, and Settings views; retain a compact global connection/status/queue summary. Reuse existing API capabilities and avoid changing inference semantics.
2. **Conversation management:** introduce explicit conversation identity and persistence, a new-chat action, a browsable conversation list, and reliable restore/continue behavior. Request history is diagnostic/execution history and must not be mistaken for a complete conversation store.
3. **Library foundation:** add local file registration, browsing, attachment, size/type limits, and lifecycle/retention rules. Do not imply retrieval-augmented generation until indexing and retrieval are implemented.
4. **Tools and plugins foundation:** define a permissioned tool catalog and configuration model, then implement the model-to-tool execution contract, scheduling/resource coordination, cancellation, and provenance. UI-only mock integrations are not functional tool support.
5. **Polish and accessibility:** responsive layouts, keyboard navigation, clear empty/loading/error states, and consistent visual hierarchy across the workspace.

The first implementation slice is the application shell and navigation. Later phases depend on explicit backend design and must not be smuggled into the first UI refactor.

## 10. Unified CLI and API runtime ownership

**Scope:** betterVRAMd  
**Status:** Idea — future architectural priority; investigate before approving implementation

A consistency issue was observed when the API server was started directly through the `vramd.api` testing entry point and a separate `vramd shell` was launched. The API/WebUI and shell appeared to operate on different manager instances: a model loaded from the shell was not reflected as loaded in the WebUI.

Initial source inspection found that the standalone API entry point creates and owns a manager, while `vramd shell` independently calls `create_application()` and creates another manager. This explains the observed behavior for those two entry points, but it does not yet establish how the intended completed application should start and own its runtime. The direct API entry point may be a testing-only workflow, so do not treat this observation alone as proof that the production architecture is incorrect.

Research questions:
- What is the intended production application startup/shutdown path, and which component owns the authoritative manager and worker pool?
- Is `vramd.api` explicitly a standalone/testing entry point, and how should it relate to the normal application lifecycle?
- When an application runtime is already running, should CLI shell and one-shot CLI commands connect to it through the API or another local control mechanism rather than create a second manager?
- When no shared runtime is running, should standalone CLI operation continue to create and own a local manager?
- Which stateful CLI operations need to be supported through the shared runtime (status, model registry/load/sleep/unload, inference, queue, cancellation, and shutdown)?
- How should ownership, connection failure, API-disabled mode, startup races, and shutdown responsibilities be represented without allowing a client to stop a runtime it does not own?

Constraints:
- Preserve one authoritative runtime manager/worker pool when interfaces are intended to control the same application instance.
- CLI and WebUI must report the same actual worker-pool lifecycle state; a selected active model must not be confused with an awake worker.
- Do not solve this by copying state between independent managers or periodically synchronizing snapshots.
- Do not prematurely add API-backed CLI routing until the intended production startup architecture and API coverage have been reviewed.
- Preserve standalone CLI operation where appropriate.

This is a future investigation, not an approved implementation task. Revisit during architecture/priority planning after the current CLI and WebUI redesign closeout; then decide whether to promote it to the active roadmap.

## 11. Self-contained application and portable runtime layout

**Scope:** betterVRAMd  
**Status:** Idea — not approved for implementation; explicitly outside the active P0–P7 roadmap

Move toward distributing betterVRAMd as a self-contained application rather than a project checkout that depends on the user's working directory, globally installed Python packages, or scattered temporary/runtime locations. This should also make a native Windows build and installation substantially easier to deliver and support.

Desired direction:
- Keep application-owned temporary files, caches, sockets, logs, runtime state, downloads, and other working directories inside a clearly defined betterVRAMd-managed directory tree. Avoid writing transient application data to arbitrary system or project locations.
- Keep application dependencies and pinned runtime requirements packaged or provisioned through the application's own installation/update mechanism, with a reproducible dependency set.
- Define a predictable directory layout that separates immutable application files and bundled dependencies from mutable user data, configuration, models, logs, and caches. User data must survive application upgrades and must not be deleted by routine cleanup.
- Resolve all paths from the application/runtime location or the platform's standard per-user application-data locations, never implicitly from the current working directory.
- Provide controlled creation, permissions, cleanup, migration, and upgrade behavior for every application-owned directory.
- Make platform-specific paths and process/service handling explicit so Linux and Windows can share the same application-level contracts.
- Treat Windows as a first-class packaging and runtime target, not merely as a place to launch a browser against a WSL-hosted service.

Research and design questions:
- Should distribution use a self-contained executable, an embedded Python runtime, a managed virtual environment, or different packaging strategies per platform?
- Which dependencies can be bundled, and which remain genuine host prerequisites (for example GPU drivers and platform-specific CUDA support)?
- Where should models and large user-managed assets live, and how should users choose another storage volume without breaking the managed directory contract?
- How should logs, temporary files, sockets, databases, caches, and crash leftovers be bounded and cleaned safely?
- What are the Windows equivalents for process supervision, IPC, memory telemetry, GPU discovery, and lifecycle operations currently implemented for Linux/WSL?
- How will installation, first-run setup, updates, rollback, uninstall, and user-data preservation work?


**Priority boundary:** This is long-term future work, not a current project priority or a reason to reorder the active roadmap. Continue with the existing P0–P7 priorities first. Revisit this idea during a later architecture-planning cycle; do not begin packaging or Windows-port implementation until it is explicitly promoted.

This idea does not mean copying GPU drivers or every operating-system component into the application. The goal is to own and reliably provision the application/runtime dependencies and all application-managed working paths, while detecting and documenting unavoidable host prerequisites. Promote this to the active roadmap only after the packaging model, directory contract, and cross-platform runtime boundaries are designed.

## 12. Unified operation-progress popup for WebUI actions

**Scope:** betterVRAMd - WebUI
**Status:** Future idea — not yet scheduled.

Replace the transient status messages and banners that appear at the top of pages when an operation starts, stops, or otherwise changes application state with the application's custom popup as a consistent live progress surface.

For an operation in progress, the popup should show a concise status line that updates as progress information arrives, so the user can see what the application is currently doing without having to infer progress from a sequence of unrelated page-level messages. When the operation finishes, update that same surface with a clear success or failure result rather than leaving the user with an intermediate status.

Apply this consistently to relevant WebUI actions, including start/stop and other operations that have meaningful progress or a completion result. Keep the feedback tied to the operation that produced it, and avoid showing duplicate or contradictory notifications for the same action.

The intent is a reusable, coherent progress-and-result experience across the WebUI, not a redesign of the underlying operation flows or their lifecycle behavior. 
