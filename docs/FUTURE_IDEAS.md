# Future ideas — betterVRAMd and llama.cpp

This is a shared exploratory document for both repositories. Entries are not approved implementation requirements. Each idea identifies its project scope and must be researched and explicitly approved before promotion into architecture or roadmap.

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
**Status:** Idea — not approved

Explore allowing an inference model to request supported tools or external services, for example ComfyUI for image generation, while betterVRAMd coordinates scheduling and resource impact. Integration does not require betterVRAMd to own or launch the external application's process.

Possible workflow:
1. The model emits a structured tool request.
2. betterVRAMd validates the tool and arguments.
3. Resource requirements and concurrency policy are checked.
4. A conflicting inference worker may be put to SLEEP 2.0 before tool execution.
5. The tool result is returned to the conversation and inference resumes.

Possible workflow:
1. The model emits a structured tool request and arguments.
2. betterVRAMd validates the tool and schedules it under explicit resource/concurrency limits.
3. If tool execution conflicts with the retained model's GPU resources, betterVRAMd requests SLEEP 2.0.
4. After the tool completes, betterVRAMd wakes the same model, returns the result to the conversation, and resumes inference.
5. Timeouts, failures, cancellation, and result provenance are bounded and recorded.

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

## 7. Promoted idea — safe retained wake preflight

**Scope:** both  
**Status:** Promoted to active architecture

Before restoring retained weights, check the complete model-weight plus context/compute footprint against configured VRAM/RAM limits and reserves. Use one bounded retry only for states proven safe to retry; otherwise quarantine and fully unload/reload. Never report awake before restoration and context recreation succeed.

This is no longer an exploratory feature. Its active contract is documented in the architecture and implementation status documents.

## 8. WebUI Upgrade

**Scope:** betterVRAMd
**Status:** Idea - to be approved

A webui that matches other AI chats, such as https://lumo.proton.me/guest , or chatgpt.
To have a new chat with current and older chats list, library for added files, plugins/tools for
the model to have access to such things, settings in its own place, monitoring as its own menu item.
No need to over-complicate with accounts, this is a local app, not a production environment.
On top, a simplified frame, with status, queue, relavant things.

Other ideas are welcomed.
