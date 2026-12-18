# P6 — Toolbox Design (Temporary)

**Status:** Core plugin runtime, chat Tool orchestration, Worker-owned logical turns, Manage/Settings foundation, and the revised Section E live acceptance campaign are implemented and reconciled through Slice 102. The tested native Worker path is accepted. P6's broader first-milestone scope is not complete: MCP and Integration connections, initial Web Search and read-only Files Tools, VRAM resource coordination, operation cancellation/Force Quit, full CLI Tool interaction, persistent sandbox overrides, and platform/cgroup validation remain open. See the reconciled master checklist and post-acceptance backlog.  
**Branch:** `vmm-sleep-wake`  
**Created:** 2026-12-14

> This is the approved architecture baseline and evolving decision record for sliced implementation. Keep unresolved implementation details and acceptance gates explicit; do not silently turn suggestions into requirements.

## Purpose

Define and maintain the scope, architecture, security model, user experience, and implementation boundaries for the P6 Toolbox as implementation proceeds.

## Existing foundation

The P6 implementation now includes manifest/package validation and lifecycle, plugin registry and discovery, ordinary configuration and secure credentials, Integration instance/configuration schemas and explicit migration, Linux sandboxed process execution, bounded action invocation, global/chat Tool availability, scoped action authorization and approvals, durable Tool events, model-driven dispatch, chat activity/approval UX, and the Worker-owned logical-turn architecture. Slices 65–99 and the architecture addendum record the native Worker, Scheduler, API transport, and Sleep/Wake ownership corrections. The revised Section E live campaign is complete and accepted for the tested native llama.cpp path, including approval/denial, Tool failures, repeated Tool use, multiple calls, history restoration, and queue/Sleep behavior; Qwen3-VL passed the repeated/multi-call reruns. Qwen Coder's native Tool-call behavior and some model response-quality observations remain model-specific compatibility caveats, not a demonstrated application dispatch defect. A single automated end-to-end native Worker-to-Toolbox regression is optional follow-up; deterministic fake-model/runtime HTTP integration and focused boundary tests already exist. Remaining scope is listed in the master checklist. Real delegated-cgroup v2 enforcement on WSL remains unverified; Windows sandboxing is future platform work. VRAM-intensive Tools remain unsupported until an application-owned resource coordinator is implemented.

P6 design must account for the existing foundation rather than assume a blank slate.

## Agreed decisions

### Toolbox, packages, and components

- **Toolbox** is the name of the application feature/workspace where users discover, add, configure, and manage plugins.
- A **plugin** is an installable package that can provide **Tools**, **Integrations**, or both.
- **Tools** are executable capabilities the model can use.
- **Integrations** provide connections to or capabilities from external services.
- Tools and Integrations are distinct component types, not mutually exclusive plugin categories.
- Dependencies may exist between Tools and Integrations in either direction. The architecture must not assume that integrations only support tools or impose a one-way hierarchy.
- Components should be independently identifiable and manageable even when one depends on another.
- Dependencies are declared at the component level, not automatically applied to every component in the same plugin.
- A component may have no dependencies, or may depend on one or more other components.
- The plugin itself declares its components' dependencies. Users do not manually define the functional dependency graph.
- Example: Tool A may require Integration C, while Tool B in the same plugin has no dependency on C. Tool A requires C to be enabled and ready; Tool B remains usable if C is disabled.
- Third-party plugins may be supported in the future. The system should not be designed on the assumption that all plugins must be developed in-house.

**Reason / consequence:** Toolbox is the user-facing management area; plugins are the packages users add there; Tools and Integrations are the technical components those packages provide.

### Global management and per-chat activation

- In the **Toolbox page**, users can add/download plugins and access their global settings.
- Global settings include whether a plugin/component is enabled for chat use and whether it is available for agent use.
- The chat already has a **Tools** button. That is the per-chat control for activating or deactivating available tools for that conversation.
- Global availability and chat activation are separate layers: a tool must be globally enabled/allowed before it can be activated in a chat.
- Installing or globally enabling a plugin/Tool makes its eligible Tools available for selection in every new and existing chat, but does not automatically activate them in any chat. The user explicitly ticks Tools per conversation.
- Global settings act as defaults; users can customize/override the relevant settings for an individual chat.
- Tool access and action authorization are separate. A tool must first be made available globally and activated for the relevant chat or agent; that does not automatically authorize every action the tool can perform.
- Each tool defines its own actions, and permissions are assigned per action. For example, a Files tool could distinguish reading, writing, and deleting; web search would be an action of its relevant tool.
- When an action requires approval, the user may approve it once or choose to always allow it for the current chat or the specific configured agent.
- An always-allow decision for a chat applies only to that conversation. An always-allow decision for an agent applies only to that configured agent.
- Approvals do not spread to other chats or agents, and are not global by default.
- The user must be able to review and revoke remembered approvals.
- Chat-specific settings must not silently change the global defaults or affect other conversations.

**Reason / consequence:** Users configure plugins centrally, then tailor their use and permissions for each conversation without changing the global setup.



### Tool availability across new and existing chats

- Tool availability is not limited to the Tools that existed when a conversation was created.
- Newly created chats may use any Tool that is currently globally enabled, ready, and otherwise available.
- Existing chats may also use Tools that are installed or enabled after those chats were created.
- Every chat can independently select the Tools it wants to use by ticking them in that chat's Tools control.
- The chat's selection is an editable selection against the current set of available Tools, not a permanent snapshot of the catalogue at chat creation.
- Global availability, dependency readiness, and security policy define the upper boundary. A chat cannot enable a globally disabled, unavailable, unresolved, or otherwise prohibited Tool.
- Installing or globally enabling a Tool makes it eligible for selection in all chats, including existing chats; it does not silently activate that Tool in any chat.
- Removing or globally disabling a Tool makes it unavailable to every chat. Existing chat selections must be reconciled safely and must never preserve execution authority for a Tool that is no longer available.
- Per-chat selection changes do not modify global settings or other conversations.

**Reason / consequence:** Users can start using newly installed capabilities immediately in both new and existing conversations, while retaining explicit control over which Tools each conversation may use.

### Agent behavior and access boundaries

- The model's agent-like behavior is not a separate plugin or tool: the model plans and acts by using the Tools made available to it.
- When a user explicitly starts an agent, the user controls which tools that agent can access.
- When an agent is created or started from a chat, its available tools are bounded by the tools enabled for that chat.
- A chat-created agent cannot grant itself access to tools or capabilities that the parent chat does not have.
- Agent instructions do not expand its permission boundary; tool access is determined by the user's configuration and approvals.
- Agent-specific availability, permissions, and settings are deferred until the agent feature is designed. The current milestone focuses on chat-based Tool use.

**Reason / consequence:** Agents inherit a deliberate capability boundary. They can act autonomously within the access granted by the user, but cannot exceed the parent chat's permissions.



### Tool execution and model VRAM residency

- Tool execution does **not** automatically put the inference model to sleep.
- The model remains awake while a Tool runs unless that Tool's declared or requested resource requirements require a residency change.
- Lightweight Tools that do not need the model's VRAM, such as the mock Echo Tool, execute while the model remains awake. The result is returned to the model for continuation without an unnecessary Sleep/Wake cycle.
- A Tool that needs VRAM currently occupied by the model, such as a ComfyUI workflow, may request an application-managed residency transition. The application safely sleeps the model before allowing the Tool to acquire the required resources.
- After the Tool releases those resources and completes, the application wakes the model when needed to continue the same inference turn.
- Resource requirements and residency transitions are coordinated by betterVRAMd. A plugin must not receive unrestricted authority to control the model manager or bypass the application's one-model-awake and Sleep/Wake rules.
- The Tool's resource needs must be declared or requested through a defined application-controlled contract. The application validates the request, coordinates active model use, handles failures/cancellation, and restores the required model state.
- If a Tool does not request a residency transition, the default behavior is to leave the model's residency unchanged.
- The system must handle resource acquisition failure, Tool failure, cancellation, and model wake failure without losing the durable Tool event or incorrectly reporting that inference continued.

**Reason / consequence:** Tool execution should not impose unnecessary model reloads or sleep/wake latency. VRAM-intensive Tools can still use the GPU safely through explicit application-managed resource coordination.

### Desired capability examples

These are illustrative examples, not a first-release commitment:

- Web search.
- ComfyUI integration and workflow execution.
- File access and project operations.
- Compile/build and test operations.
- Desktop automation, including mouse and keyboard control.
- Additional capabilities as needed.

### Component dependencies

- Dependencies are declared per component by the plugin.
- Example: Tool A may require Integration C, while Tool B does not. Tool A requires C to be enabled and ready; Tool B remains usable if C is disabled.
- Users do not manually define the functional dependency graph.

**Reason / consequence:** The plugin knows and declares its components' functional requirements; betterVRAMd evaluates those requirements per component, avoiding plugin-wide dependency coupling and manual guesswork.

### Disabling a component that is in use

- A component must not be normally disabled while another component is actively using it for an execution.
- The normal disable action should be blocked until the active use finishes.- The user may explicitly choose a **force shutdown** when they need to stop it immediately.
- Force shutdown may terminate the dependent operation(s) using that component, after which the component can be shut down.
- The exact UI wording, confirmation, and cleanup/error behavior for force shutdown remain open.

**Reason / consequence:** Normal lifecycle changes should not interrupt work unexpectedly. An explicit force action gives the user an override when immediate shutdown is necessary.

## Cross-layer Tool integration design

**Status:** Approved and substantially implemented. The native Worker owns the complete persistent-chat model turn; the application/API transports Tool events and approvals; WebUI presentation and Scheduler Sleep/Wake ownership are implemented and user-validated. The CLI submission/streaming path is verified, but full CLI Tool approval/activity parity remains open. See the P6 architecture addendum and the reconciled acceptance checklist.

### 1. Model and inference boundary

**Established direction**

- The model receives only the Tools selected for the current chat and currently eligible under global availability, dependency readiness, and security policy.
- Tool definitions are supplied by betterVRAMd through a trusted, request-scoped catalogue. The client cannot submit or replace executable Tool definitions.
- The model may request an action only through a backend's supported structured Tool-call protocol. Ordinary prose, JSON-looking text, or fenced code is never executable.
- Each supported inference adapter translates between its backend/model-native protocol and one backend-independent internal Tool-call representation. Unsupported protocols must fail clearly; betterVRAMd must not invent prompt adapters or silently fall back to text parsing.
- The model's Tool call is an untrusted request, not authority. Names and arguments are validated and resolved against the exact catalogue snapshot belonging to that inference request.

**Proposed contract to validate**

The common inference result should distinguish normal assistant text/reasoning from zero or more structured Tool calls. A Tool call carries a bounded call ID, opaque model-facing function name, and JSON-object arguments. A Tool result is correlated to that call ID and returned to the model using the adapter's native continuation format. The adapter owns protocol translation; it does not authorize or execute actions.

The current working baseline intentionally does not forward Tool definitions into inference. Reintroducing model-facing Tool support is a separate task and must begin with a verified protocol for the actual model/backend combination. The temporary Qwen-specific prompt/parser adapter was removed after it regressed ordinary chat.

### 2. Shared application-owned execution flow

**Architecture direction**

WebUI and CLI must use the same application-owned orchestration and trusted invocation path. Neither client independently parses model output, resolves plugin identities, authorizes actions, executes plugins, or implements its own Tool loop.

The intended flow is:

1. The client submits a normal chat turn and its conversation context. The application resolves the current per-chat Tool selection against the current global catalogue and readiness state.
2. The application creates a request-owned Tool catalogue and passes its model-facing definitions to a supported inference adapter.
3. The adapter returns assistant content and/or structured Tool calls. The application validates the complete call batch and resolves names only against that request's private catalogue snapshot.
4. Each action passes current availability, dependency, permission, resource-scope, approval, and execution-limit checks through the existing trusted invocation path.
5. The application records the Tool lifecycle as a durable conversation event. If approval is required, the turn pauses without executing the action until the user decides.
6. On successful execution, the application correlates the result with the original call and submits the assistant Tool-call message plus Tool result to a follow-up inference request.
7. The loop continues until the model returns a final answer or a defined bound, cancellation, failure, or approval pause stops it.

The application owns request/catalogue identity, authorization, event persistence, dispatch, continuation state, limits, and error boundaries. Plugins execute only the action they were given and return a bounded result or failure. The model interprets that result and decides what to do next; the application does not add a separate reasoning layer.

**VRAM/resource coordination**

- A Tool that does not request model VRAM runs without automatically sleeping the model.
- A Tool may declare/request resource requirements through an application-controlled contract. The application validates the request and coordinates any required Sleep → Tool execution/resource release → Wake sequence.
- Plugins never control model residency directly and cannot bypass the one-model-awake rule.
- The model is woken only when required to continue inference. Resource acquisition, execution, release, cancellation, and wake failures must be represented accurately in the durable event/turn state.

**Failure and lifecycle requirements**

- Invalid or unknown calls fail closed before side effects; the complete batch is validated before dispatch where batch semantics apply.
- Approval pauses preserve the exact pending action and turn context. Allow once/Remember resumes only the matching pending action; Deny does not resume it.
- Cancellation and Force Quit are distinct from component Force Shutdown. No operation is silently retried.
- Restart never re-executes retained Tool events. Pending approvals require a fresh decision; operations active at shutdown become interrupted.
- Bounds apply to Tool-call count, rounds, argument/result sizes, execution time, and concurrent work. Exact configurable values remain implementation details unless separately agreed.

### 3. WebUI responsibilities and experience

**Agreed information architecture**

- Rename the existing Tools / Plugins navigation entry to **Toolbox**.
- Toolbox contains two subpages:
  - **Manage:** install, inspect, and uninstall plugins; list installed packages and their provided Tools/Integrations; show installation, enablement, dependency, initialization, runtime, and readiness states. Users can install a local `.bvrplugin` ZIP by choosing a file or browsing to it. The existing package inspection, validation, and security pipeline remains authoritative; the UI must not introduce a separate or weaker installation path.
  - **Settings:** configure global Toolbox settings and each Tool's global settings/defaults. Tools inherit these global values unless a more specific supported override is configured. Global availability remains distinct from per-chat activation.
- The Toolbox Manage page owns package installation/removal and global component management. Chat-level controls do not install or uninstall packages.

**Chat Tools and Configure controls**

- The chat's **Tools** button opens a selector listing all Tools currently eligible for that conversation. The list is based on the live catalogue, so newly installed or globally enabled Tools can be selected in both new and already-open chats.
- The user explicitly ticks Tools for each chat. Global enablement makes a Tool eligible; it does not automatically activate it in any chat.
- The chat-side **Configure** panel exposes each Tool's name and an on/off control, plus its supported per-chat settings.
- Per-chat values override the corresponding global defaults only for that conversation. The UI should make inherited values and chat-specific overrides distinguishable, and provide a way to return an individual setting to its global default.
- The per-chat on/off control cannot override global disablement, missing dependencies, failed readiness, or security restrictions.
- Chat configuration must not silently change Toolbox global settings or affect other conversations.

**Tool activity and approvals**

- Tool activity is represented as first-class conversation events. Raw arguments and results remain collapsed by default and can be inspected by the user.
- Approval prompts identify the Tool and Action, with expandable raw arguments and Allow once, Always allow (scoped to the current chat or configured agent), and Deny choices.
- The UI displays unavailable dependencies, queued/running/completed/failed/interrupted states, and operation controls such as Cancel or Force Quit when supported.
- Users can review and revoke remembered approvals. Approval scope remains explicit and must not silently become global.
- Reviewing or revoking remembered chat approvals requires an existing conversation ID because those approvals are conversation-scoped. This is strictly a management-surface limitation: it must never gate live Tool inventory, per-chat Tool selection, the first message in a new chat, or model-driven Tool execution. New-chat Tool overrides are applied after the first message creates the conversation and before that turn is dispatched.

**Startup initialization and readiness**

- On application startup, the application performs a pre-initialization/preflight pass over every installed plugin: discover packages, validate manifests and component inventory, resolve component dependencies, and check sandbox/runtime prerequisites.
- After preflight, initialize and start the globally enabled, dependency-ready Tools that require a runtime process. This happens during application startup, not only on first use.
- Installed but globally disabled Tools remain installed and discoverable but are not started.
- Startup output in the application terminal reports clear pre-initialization and initialization stages, including per-plugin/component progress and the final Toolbox readiness result.
- Readiness is evaluated per component. A failed plugin or component is reported with a useful status/error and isolated; it must not prevent the main application from starting or make unrelated ready Tools unavailable.
- Keep installation, global enablement, initialization, process-running state, dependency readiness, and effective availability as distinct states. A running process alone does not mean a Tool is eligible for chat use.
- Shutdown remains application-owned and must cleanly stop managed plugin processes.

**Popover and focus behavior**

- The chat **Tools** and **Library** popovers close when the user clicks outside them, presses Escape, or moves focus to the message composer/another unrelated control.
- Clicking or interacting within an open popover must not close it prematurely.
- Opening one of these popovers closes the other; they must not remain stacked over the chat.
- The popovers remain anchored to their respective buttons rather than becoming persistent overlays. The user must be able to return to typing without having to click the same button a second time to dismiss a panel.

**Debug diagnostics**

- When the application is launched with `--debug`, relevant llama.cpp worker/backend debug output must be forwarded to the application terminal, including the expanded diagnostics needed to inspect actual native model Tool-call behavior.
- Debug output should make it possible to distinguish model-emitted structured Tool requests and protocol responses from betterVRAMd's trusted validation, authorization, approval, and execution steps. Include useful call/argument/protocol/error context while redacting credentials and other secrets.
- Without `--debug`, retain the normal concise terminal output. Debug mode must not change Tool authorization or execution behavior.

**Still open before visual implementation**

- Exact page layouts, component hierarchy, plugin cards/details, and visual treatment of component-level enablement.
- Detailed presentation of Integration instances, credentials, sandbox policy, updates, retained configuration/credential choices, and force-shutdown confirmation.
- Exact chat selector and Configure panel layout, including how changes to eligibility are presented while a chat is open.
- Detailed activity rendering for multiple calls/rounds, approval pauses, results, errors, cancellation, and interrupted events.
- Empty, loading, broken-plugin, missing-dependency, and recovery-state visuals.

The information architecture and interaction rules above are agreed. They do not approve a pixel-level layout or component mockup; those visual details remain to be designed before replacing the current placeholders.

### 4. CLI responsibilities and experience

**Architecture direction**

- CLI chat uses the same application-owned Tool catalogue, orchestration loop, authorization, approval, event persistence, continuation, and residency coordination as WebUI.
- CLI must not have a second implementation of model Tool parsing or plugin dispatch.
- The CLI presents Tool activity and outcomes in terminal-appropriate form while retaining the same security decisions and durable conversation events.
- Per-chat Tool selection must be explicit and consistent with the shared chat configuration. A CLI request cannot enable a globally disabled or unavailable Tool.

**Still to decide**

- How users inspect and change the selected Tools for a CLI conversation.
- How interactive approval prompts work, including Allow once, scoped Always allow, and Deny.
- What happens when approval is required in a non-interactive invocation: fail/ pause safely without executing, with a clear way to resume interactively.
- How progress, multiple calls, cancellation, Force Quit, raw arguments/results, and errors are rendered in terminal output.
- Whether CLI exposes Toolbox administration commands in this milestone or only consumes already configured plugins and chat selections.

The existing CLI chat is non-persistent; whether Tool-enabled CLI conversations remain non-persistent or gain explicit persistent-conversation support is an open product decision. This must not be inferred from WebUI behavior.

### 5. Testing boundaries and acceptance layers

Tests must identify which boundary failed. Passing one layer must never be reported as proof that the full stack works.

1. **Tool implementation tests:** invoke a mock/real Tool directly through the trusted runtime contract, without inference. Verify schema validation, result/error contract, limits, timeout, cancellation, and event lifecycle.
2. **Application orchestration tests:** use a deterministic fake model and mock Tool. Verify catalogue ownership, structured call validation, authorization, approval pause/resume, dispatch, correlated result handoff, follow-up inference, final answer, bounds, cancellation, and failure handling.
3. **Inference adapter compatibility tests:** for each explicitly supported model/backend pair, verify genuine native structured calls, streaming/non-streaming parsing, call IDs, argument assembly, Tool-result continuation, and final-answer behavior. Include unsupported-protocol and ordinary-chat regression tests.
4. **Client contract tests:** verify WebUI and CLI both call the same application orchestration path, preserve per-chat Tool selection, display/relay approval and lifecycle states, and cannot inject trusted Tool definitions or bypass authorization.
5. **Resource/residency tests:** verify non-VRAM Tools run while the model remains awake; VRAM-requiring Tools use application-managed Sleep → execute/release → Wake; and all acquisition, failure, cancellation, shutdown, and wake-error paths leave safe, truthful state.
6. **End-to-end acceptance:** with a real supported model/backend and the mock Echo Tool, select the Tool in a chat, ask the model to use it, observe a genuine structured call, execute it, return the result, and receive the model's final answer. Repeat through each supported client. A separate controlled-failure scenario must show the model receiving the failure safely and explaining it.

The mock Echo Tool alone proves only the Tool/runtime layer. A fake model plus mock Tool proves application orchestration. Only the real model/backend end-to-end scenario proves that the selected model actually emits and consumes the required native Tool protocol.

**Open decisions:** final supported model/backend matrix; non-interactive CLI approval/resume behavior; CLI conversation persistence; and the detailed WebUI/CLI presentation described above.

## Reference implementation review — 2026-12-16

This review compares the public LM Studio, vLLM, and llama.cpp implementations with betterVRAMd's current architecture. These are references for distinct layers, not interchangeable plugin systems.

### LM Studio: application-hosted MCP integrations and request-scoped selection

Official references:
- `lmstudio-ai/docs/0_app/2_mcp/index.mdx`
- `lmstudio-ai/docs/1_developer/0_core/mcp.mdx`

Observed design:
- LM Studio acts as an MCP host and supports local and remote MCP servers.
- Servers may be preconfigured in `mcp.json`, or supplied ephemerally for one request.
- A chat request explicitly lists the integrations it may use. A preconfigured server is selected by ID; an ephemeral server supplies its URL and label in the request.
- `allowed_tools` can narrow a server to a subset of its tools. If omitted, all tools exposed by that server are eligible.
- The API returns explicit typed `tool_call` output records, including tool name, arguments, result, and provider metadata. The model then continues with the result in its context.
- LM Studio gates preconfigured and ephemeral server use with separate user settings and warns that MCP servers may execute arbitrary code or access local resources/network.

Implications for betterVRAMd:
- Keep global installation/configuration separate from per-chat activation. A request must receive only the Tools selected for that chat and currently eligible under global availability and dependency readiness.
- Preserve the ability to expose a narrow subset of a plugin or MCP server's operations; do not require enabling every action provided by a component.
- Keep MCP as an adapter/integration boundary, not the plugin execution or authorization authority. The application still maps remote capabilities to trusted betterVRAMd Tool actions.
- Per-request/ephemeral integrations are a useful future pattern, but must be opt-in and must not bypass package validation, credentials handling, sandbox policy, or the user's chat-level Tool selection.

### LM Studio: model-template formatting plus output parsing

Official reference:
- https://lmstudio.ai/docs/developer/openai-compat/tools

Observed design:
- The client sends ordinary OpenAI-style `tools` function definitions to `/v1/chat/completions`.
- For native Tool-use support, LM Studio uses the model's Tool-capable chat template to inject the definitions and instruct the model in that model's expected call format. Its Qwen2.5 example renders function signatures in a `<tools>` block and expects the model's `<tool_call>` envelope.
- LM Studio parses the generated native-format output into `choices[0].message.tool_calls`. If it cannot parse a valid call, it leaves the generated output in `message.content`; it does not treat arbitrary JSON-looking assistant text as an executed call.
- LM Studio distinguishes Native support (compatible model template plus a parser for that output format) from Default support. Default mode supplies its own generic prompt/format and adapts tool history for templates without native tool-role support; quality varies by model.
- The model may instead return an ordinary text response. Supplying Tools does not mean every response should be JSON or must invoke a Tool.

Implications for betterVRAMd:
- Preserve the OpenAI-compatible request boundary, but verify that the active model template and backend parser agree on the native output format.
- A JSON object used as Tool arguments is expected inside a structured Tool call. JSON emitted in ordinary assistant `content` is not a Tool call and must not be heuristically executed.
- A malformed or unrecognized call should remain ordinary content or fail clearly; it must not bypass the trusted request catalogue and authorization path.
- A generic fallback format is a separate, explicit compatibility mode, not a reason to add a universal parser for arbitrary JSON text.

### vLLM: model-specific tool parsers are separate from engine plugins

Official references:
- `vllm-project/vllm/docs/features/tool_calling.md`
- `docs.vllm.ai/en/latest/design/plugin_system/`

Observed design:
- vLLM's engine plugin system uses Python entry points and distinct groups for model registration, platform support, I/O processors, logging, and API endpoints.
- Endpoint plugins are deliberately not loaded by default; they require explicit naming through `VLLM_PLUGINS`, because they add network-facing API routes.
- Tool-call parser plugins are a separate extension point. `--enable-auto-tool-choice` enables automatic calls, `--tool-call-parser` selects a parser, and `--tool-parser-plugin` can register a custom parser.
- Automatic function calling requires `--enable-auto-tool-choice` and an explicitly selected `--tool-call-parser`. The parser is model-output-format-specific; a compatible chat template may also be required to format tool definitions and prior tool-call/result history.
- The parser translates the model's native output format into structured API Tool calls. Tool-call history/results must be represented in the corresponding chat-template format for continuation.
- For Qwen2.5, vLLM documents the Hermes-style parser with the model's existing tool-capable tokenizer template. This is a concrete compatibility mapping, not a rule that all Qwen generations use the same format.
- vLLM's engine plugin mechanism is not an end-user Toolbox with per-chat action authorization. It extends the inference server; it does not replace betterVRAMd's trusted Tool lifecycle.

Implications for betterVRAMd:
- Treat inference protocol adapters as a distinct layer from installable user plugins.
- Tool calling must not be restricted to Qwen or any other named model family. Qwen2.5-Coder is a test model, not an architectural dependency or special case.
- Select an adapter from verified backend/protocol/template capability information. Do not hardcode support to model names, rely on an unverified filename guess, or assume a generic “native” protocol.
- Design adapters around protocol formats and backend capabilities so that multiple model families can use the same adapter when they share a compatible protocol. Allow model/template-specific configuration where genuinely required.
- Each adapter must own both directions: model-native call extraction and model-native formatting of assistant Tool-call history plus Tool results for continuation.
- A backend/model/template combination without a verified adapter must fail clearly or run without Tools. Never execute ordinary assistant prose, fenced JSON, or arbitrary JSON-looking content.
- Add an adapter registration/capability contract so another inference backend can provide its own parser without changing the application-owned authorization and dispatch flow.

### llama.cpp: chat-template-driven Tool protocol at the actual backend boundary

Official reference:
- `ggml-org/llama.cpp/tools/server/README.md`

Observed design:
- llama.cpp exposes Tool definitions through its chat API and relies on the selected Jinja chat template to render them into the model prompt.
- OpenAI-style function calling is enabled through `--jinja`; a custom `--chat-template-file` may be required when the model's metadata template is not Tool-use-compatible.
- llama.cpp documents both native model-format handlers and a Generic handler for otherwise-unrecognized templates. The server logs the selected chat format (for example, `Chat format: Generic`); Generic mode may consume more tokens and is less efficient than a native format.
- The server parses the generated response into structured Tool-call fields. Its `--skip-chat-parsing` option explicitly disables that extraction and leaves reasoning/tool output in the content field.
- The client remains responsible for executing the returned calls, sending correlated Tool results, and requesting the next model response.

Implications for betterVRAMd:
- Our current runtime is the owned llama.cpp worker, so its actual template metadata and structured response are the primary compatibility boundary for the first implementation.
- `--jinja` alone is not proof that a particular model/template supports structured Tool calls. Capability detection must distinguish template availability from Tool-use support and verify the actual returned structured fields.
- Preserve the application-owned loop: llama.cpp returns structured calls; betterVRAMd validates the exact request catalogue, authorizes and executes through the trusted plugin path, then sends the correlated assistant call and Tool result back through the same backend/template.
- Do not move plugin execution or approval decisions into the inference worker.

### 2026-12-16 real-model acceptance audit

- The final chat-stream API places `tool_results` directly on `choices[0]`. The WebUI previously read `choices[0].delta.tool_results`, so it failed to associate approval request IDs with durable `awaiting_approval` events and rendered those events read-only. Slice 59 corrects the client lookup and adds a source-contract regression. No authorization or approval policy changed.
- The llama.cpp adapter previously accepted `supports_tools=true` when `supports_tool_calls` was unknown. The protocol gate now requires both flags to be explicitly true and a non-empty active chat template. This aligns the implementation with the fail-closed capability contract.
- The current backend sends OpenAI-style `tools` and `tool_choice: auto` to llama.cpp's chat-completions endpoint. It also renders the same definitions through `/apply-template` for token accounting and DEBUG prompt inspection. DEBUG response records distinguish ordinary `content` from the backend's structured `tool_calls` and the adapter's normalized calls.
- LM Studio and vLLM both demonstrate that the model's output format and the server's parser must agree. LM Studio returns unparseable generated calls as ordinary `message.content`; vLLM requires a matching parser and, where needed, a compatible template. llama.cpp similarly uses native or Generic chat-format handlers and can leave generated Tool syntax in content when chat parsing is disabled or not recognized.
- JSON arguments are normal within a structured Tool call. JSON appearing only as ordinary assistant content is not a Tool invocation. betterVRAMd must not execute it through a generic text/JSON heuristic.
- Still unverified: the exact active GGUF template and llama.cpp chat-format handler used by the user's real model, and whether the model's generated Tool syntax is returned as structured `tool_calls` or ordinary content. Slice 59 records the required DEBUG evidence and real-model acceptance steps. Do not mark real-model compatibility complete until structured call parsing and approval/resumption are validated end-to-end.

Slice 59 implementation record: `TOOLBOX/TOOLBOX_IMPLEMENTATION.md#6-chat-and-tool-integration`.

### Revised betterVRAMd boundary

The design is now explicitly divided into four independent responsibilities:

1. **Toolbox/plugin layer:** installs and manages packages, components, Integrations, credentials, lifecycle, and global availability.
2. **Inference protocol layer:** adapts a specific backend/model/template's native Tool-call format to and from the common structured inference contract. It never authorizes or executes.
3. **Application orchestration layer:** creates the request-owned Tool catalogue, validates returned calls, enforces availability/permissions/approval/resource policy, records events, dispatches actions, and manages bounded continuation.
4. **Client layer:** selects Tools for the chat and presents activity/approval state. It never parses model output or executes Tools.

**Model support is intentionally model-agnostic.** Tool calling is not a Qwen feature or a feature reserved for one model family. Qwen2.5-Coder was only the model used during our initial testing. Any model that has been trained or otherwise configured to use Tools should be able to use the Tools made available to it, provided its inference backend exposes a compatible structured Tool-call protocol and the relevant model/template configuration supports that protocol.

The common inference contract remains backend-independent. Protocol adapters are selected by the actual protocol and backend/template capabilities, not hardcoded to a particular model family. A single protocol adapter may support multiple models, and one model family may require different adapters for different templates or backends. Model identity may help identify likely compatibility, but must never be the sole proof of support.

A protocol adapter must prove:
- Tool definitions are delivered to the model through the backend's supported mechanism.
- Model-generated calls arrive as structured, bounded call records, not assistant text heuristics.
- Call names resolve only against the exact request-owned catalogue.
- Assistant Tool-call history and Tool results are re-encoded in the model's required format on follow-up requests.
- Streaming and non-streaming paths produce equivalent structured results.
- The model/backend/template combination can use the protocol, with capability discovery or explicit verified configuration rather than assumptions based on model name.
- Unsupported templates, missing protocol metadata, malformed calls, and protocol mismatches fail closed.

A model may use only the Tools that are installed, globally available/enabled, dependency-ready, and explicitly selected/enabled for its current chat or agent context. Model capability does not grant Tool access, and Tool availability does not imply that a model/backend can speak the required protocol. Both conditions must be satisfied.

### Slice-plan impact

- **Slices 30–39: model-driven Tool orchestration.** Structured Tool-call transport, request-owned catalogues, trusted dispatch, bounded model/Tool/model continuation, approval pause/resume, durable events, and the model-agnostic llama.cpp adapter are implemented. Slice 39's fake-model + real mock-runtime orchestration was user-validated. This is superseded by the stronger native Worker ownership described in the architecture addendum and Slices 65–99.
- **Slices 40–49: Toolbox and chat UX.** The Toolbox shell, real installed-plugin Manage page, global Tool availability Settings, live per-chat selector, activity/approval UI, remembered-approval review/revocation, and composer picker behavior were implemented. Slice 48/49 approval review is chat-scoped; New Chat Tool selection does not require a saved conversation.
- **Slices 50–64: first-turn and continuation corrections.** First-turn New Chat dispatch, deterministic Demo-model HTTP round-trip, live Tool activity, approval pause/resume, model lease retention, and single-assistant-turn persistence were corrected and covered. The Demo model remains a GPU-free functional-test path; it is not the production real-model execution path. Slices 45/46's dedicated Mock-test product surface was retired by Slice 102; the harmless fixture remains under tests/fixtures/mock_test_tool.
- **Slices 65–99: Worker-owned turn and Sleep/Wake architecture.** The P6 architecture addendum is the consolidated authority. The native Worker owns inference rounds and Tool-result continuation; Scheduler dispatches to the selected Worker and owns post-completion queue/Sleep decisions; API transports Tool calls/approvals; clients render. Sections A–D are complete and focused tests are user-validated. Section E live acceptance is complete for the tested native Worker path.
- **Slices 100–102: Toolbox finishing work.** Global Auto-start Settings and manager-owned startup orchestration are implemented; Auto-start behavior was user-verified in WSL. The dedicated Mock-test UI/API/scope was removed while automated fixtures and integration tests were retained.
- **Resolved lifecycle correction:** the intermittent plugin SIGKILL was caused by Bubblewrap being launched from a WebSocket-bound thread. Closing the WebSocket killed that parent thread/process context. The launcher was moved to the main application process, decoupling sandbox lifetime from WebSocket lifetime. This was not an unexplained OOM or sandbox-limit failure.
- The active Toolbox product surface is Manage and Settings, plus chat Tools/Configure. The requested simple-list Manage presentation with a collapsible Advanced component/plugin list remains a UI implementation/validation item if not yet reflected in the current browser build. CLI full Tool interaction parity and the broader initial Tool/Integration scope remain open.
- Reassess the proposed model-state refresh/debug slice independently against current code. Do not assume its previous implementation scope or dependencies still exist.
- The dormant Qwen helper module was deleted after the repository-wide reference audit; do not restore its model-family/text-envelope approach.

## Master task checklist

This is the working checklist for the major P6 tasks. Check items off when the work is actually complete. These groups are organisational guides, not strict milestone gates; tasks may be reordered, combined, partially completed, or deferred as the project evolves. Keep individual implementation subtasks in focused plans when needed rather than turning this list into a giant ticket backlog.

### Design closure
- [x] Define the plugin package/manifest contract, action schema, result/error boundary, and execution bounds (Slices 01–02, 25).
- [x] Define the component/dependency model and Integration instance-selection rules (Slices 12–19).
- [x] Consolidate the permission and Linux sandbox rules into an implementable policy (Slices 20–24). Persistent global/per-plugin policy settings and Windows enforcement remain open implementation work.
- [x] Define acceptance scenarios for the user-to-Tool-to-conversation flow (cross-layer design and Section E Phases 0–10).
- [x] Record and approve the cross-layer architecture and Toolbox information architecture. The live native Worker architecture is now implemented; see the P6 architecture addendum.

### Plugin foundation
- [x] Manifest, safe package inspection, local install, registry/discovery, transactional registration, safe update/uninstall, and retained-data choices (Slices 01–09).
- [x] Plugin process protocol, host lifecycle, component discovery/dependency resolution, Integration instance/configuration schemas, schema migration, credential binding, and private credential delivery (Slices 10–19).
- [x] Linux plugin process isolation, sandbox launcher, and application runtime integration (Slices 20–24). Real delegated-cgroup v2 enforcement on WSL remains unverified; Windows sandboxing is future platform work.
- [x] Common betterVRAMd plugin runtime contract for installed first-party/third-party packages: manifest, JSON-RPC lifecycle, declared actions, trusted invocation, and isolated process boundary (Slices 01, 10–12, 21–25). MCP is an adapter capability, not a requirement imposed on plugins.
- [x] Bounded action invocation, argument/result validation, and safe failure handling (Slice 25).

### Integrations and MCP
- [ ] Complete Integration connection lifecycle and configuration overlays. Instance identity, dependency selection, persistence, schemas, explicit migration, credential binding, and private credential delivery are implemented (Slices 13–19). Chat-specific configuration-value overlays and actual connection adapters remain open.
- [ ] Implement the native MCP backend adapter and server connection infrastructure.
- [ ] Map MCP capabilities into betterVRAMd Integration and Tool definitions.
- [ ] Implement direct HTTP/API and built-in Integration paths required by initial Tools.
- [ ] Add Toolbox UI for MCP server configuration/management when appropriate.

### Security and permissions
- [x] Implement Linux application-controlled plugin isolation and OS sandbox enforcement (Slices 22–24). Delegated cgroup v2 resource enforcement still needs a real WSL acceptance run; Windows enforcement remains future platform work.
- [ ] Persist and expose global sandbox defaults and per-plugin overrides. The policy model/resolution and launcher handoff exist (Slice 20), but persistence and user-facing controls remain open.
- [x] Enforce resource scopes independently from action approvals on Linux through the sandbox policy, Landlock, seccomp, and filesystem/network/process restrictions (Slices 20–24). Cgroup memory/process limits and Windows coverage remain qualified gaps.
- [x] Implement action-level permission declarations, approval prompts, and chat-scoped remembered approvals/revocation (Slices 01, 26, 35–37, 48, 60, 74, 77C).
- [x] Implement the secure credential abstraction and private delivery to the owning plugin process (Slices 07, 18–19). Native Windows/Linux secure-store integration remains host-dependent.
- [ ] Complete component shutdown safeguards plus graceful operation cancellation and Force Quit. Process shutdown escalation exists; user-facing per-operation cancellation/Force Quit and dependent-component force-shutdown behavior remain open.

### Initial Tools and chat flow
- [ ] Implement the initial Web Search Tool and its Integration.
- [ ] Implement workspace-restricted read-only Files access.
- [x] Implement global Tool availability and per-chat activation (Slices 27, 42, 44).
- [x] Implement model-driven Tool invocation through the trusted shared path (Slices 30–39 and native Worker Slices 71–78C).
- [x] Implement approval enforcement, Allow/Deny delivery, and scoped remembered approvals (Slices 26, 35–37, 48, 60, 74, 77C).
- [x] Display live and historical Tool activity with expandable arguments/results and terminal status (Slices 37, 57, 99).
- [x] Persist Tool events and recover pending/running events as interrupted without automatic re-execution (Slices 28–29 and native Worker event/history work).
- [ ] Complete full CLI Tool activity/approval interaction parity. CLI submission and streaming through Manager are verified (Slices 96–97); Section E Phase 8 verified lifecycle parity, not a complete interactive CLI Tool approval experience.

### Toolbox and user experience
- [x] Implement plugin discovery, package installation/update/removal, runtime status, and Start/Stop in Toolbox Manage (Slices 40–43).
- [x] Implement global Tool availability and per-Tool configuration/Auto-start preferences in Settings (Slices 44, 100–101). Integration instance/connection configuration UI remains open.
- [x] Implement the requested simple-list Manage rows with package-level Start/Stop and a collapsed Advanced component list, including independent per-Tool Auto-start preferences. The user confirmed the layout in the browser.
- [ ] Make dependency readiness and effective sandbox permissions fully understandable in Manage/Settings. Runtime readiness/dependency states exist, but the complete explanation and persistent sandbox override controls remain open.
- [x] Implement review and revocation of remembered chat-scoped approvals (Slice 48).
- [ ] Complete user-facing handling for unavailable dependencies, failed operations, component force shutdown, and operation cancellation.

### Model/Tool integration and residency acceptance
- [x] Mock Tool runtime tests cover deterministic Echo success, controlled failure, protocol, lifecycle, and sandboxed execution. The dedicated Mock-test product page was intentionally retired in Slice 102; the fixture remains test-only.
- [x] Deterministic fake-model + mock-runtime HTTP integration covers structured calls, execution, result handoff, follow-up answer, first-turn New Chat, and persisted conversation contract (Slices 39, 50–56, 102).
- [x] Focused tests cover native Worker IPC, Toolbox dispatch/approval handoff, Scheduler ownership, event correlation, and client transport (Slices 68–99). A single combined automated native Worker-to-Toolbox-to-Worker regression remains optional follow-up, not a live-acceptance blocker.
- [x] Live native model acceptance passed for the tested llama.cpp/Qwen3-VL path, including approval/denial, failure, repeated calls, multi-call turns, history restoration, and queue/Sleep ordering. Qwen Coder native Tool-call compatibility remains model-specific/open, and the exact runtime-selected chat-template identity remains an evidence gap (E-006), not a demonstrated application dispatch defect.
- [x] Non-VRAM Echo Tool behavior leaves the model Worker active during execution/approval and returns the result to the same Worker turn; Scheduler then applies the Sleep decision.
- [ ] Implement application-managed resource coordination for VRAM-intensive Tools (Sleep → resource grant/Tool execution/release → Wake). Such Tools remain unsupported until this exists.

### Verification and closeout
- [x] Verify package install, update, removal, and configuration/credential retention behavior through focused tests and user validation (Slices 03–09 and Toolbox Manage).
- [ ] Complete sandbox acceptance across delegated cgroup v2 on WSL and supported Windows environments. Bubblewrap/Landlock/seccomp real WSL acceptance passed; delegated cgroup enforcement was fixture-tested but not exercised against a real delegated WSL subtree.
- [ ] Verify MCP-backed and non-MCP-backed Integrations through the same Tool interface.
- [ ] Verify Web Search and workspace-restricted read-only Files end to end in chat.
- [x] Verify Tool event persistence, restart interruption, history restoration, and no automatic replay (Slices 28–29, 99, Section E).
- [ ] Complete operation-cancellation and Force Quit acceptance.
- [x] Verify deterministic mock Tool and fake-model + runtime integration paths (Slices 39, 50–56, 102).
- [x] Verify the supported llama.cpp structured Tool-call adapter and native Worker path with live model scenarios. Model-specific Qwen Coder behavior is retained as a compatibility caveat.
- [x] Verify non-VRAM Tools preserve model residency and Scheduler controls post-turn Sleep.
- [ ] Verify VRAM-intensive Tool resource coordination.
- [x] Complete the requested Manage simple-list/Advanced component-list presentation and browser validation. The user confirmed the package-level Start/Stop row and collapsed Advanced component list in the browser.
- [x] Reconcile all 109 numbered implementation slices against the permanent Toolbox documents and retire every numbered slice record. The permanent Architecture, Design, and Implementation documents are the maintained source of truth.

## Open design topics

### 1. Goals and scope

Agreed first-milestone direction:- Deliver the general-purpose plugin foundation rather than build the system around one specific Tool.
- Include backend MCP support in the first milestone: the MCP adapter and connection infrastructure must be able to connect to MCP servers and map their capabilities into betterVRAMd's Integration/Tool model.
- The full Toolbox UI for adding, configuring, and managing MCP server connections may follow later; backend MCP compatibility is part of the foundation.
- Include the end-to-end flow: install/manage plugins in Toolbox, configure Tools and Integrations, manage global availability and chat-level activation, and enforce permissions.
- Include a small set of useful capabilities so the model can demonstrate real tool use. The initial test capabilities are:
  - **Web search**, to validate external service integration and return useful search results.
  - **Read-only file access**, to validate local resource access and permission boundaries without introducing write or delete operations.
- These are initial demonstrators for testing the foundation, not a limit on the plugin system's future capabilities.
- The initial read-only file access Tool is restricted to the betterVRAMd workspace. Access to additional selected folders or broader filesystem locations is deferred until after the foundation is in place.
- The milestone must prove the complete interaction: a user makes a Tool available to a chat, the model can decide to invoke it, the Tool executes within the permission rules, and its result is returned to the conversation.
- Build out the broader set of capabilities after the general-purpose foundation is in place and working.

Questions still open:
- What acceptance scenarios demonstrate that the foundation and model-driven execution work end to end?

**Status:** Scope is agreed, but the two initial demonstrator Tools (Web Search and workspace-restricted read-only Files) have not yet been implemented. The plugin foundation and native model/Tool path are in place; these Tools remain product-scope work.

### 2. Integration model

Agreed plugin communication boundary:
- The betterVRAMd plugin interface is independent of MCP and is the common contract used by all plugins, including first-party plugins.- MCP compatibility is provided through an adapter that maps MCP server capabilities into betterVRAMd's own Integration/Tool model.
- Plugins are not required to implement or expose an MCP server.

Agreed direction:

- Use a **hybrid integration architecture**: built-in integrations, MCP-compatible servers, and direct HTTP/API integrations can coexist.
- MCP support is built into betterVRAMd as a native capability; users do not need to install a plugin to obtain MCP support.
- Users can add and manage MCP servers/connections through Toolbox.
- MCP may be implemented internally as a separate, modular subsystem (an internal-plugin-like boundary) without being exposed as an installable user plugin.
- Built-in integrations are maintained by betterVRAMd for functionality we want to control directly.
- Direct HTTP/API integrations cover services that do not expose MCP or where a direct connection is appropriate.
- Keep the Tool interface independent of the Integration implementation. For example, a `web_search` Tool could be backed by a search-provider API, web scraping, or an MCP server, while presenting a consistent interface to the model.
- MCP servers provide connections and capabilities, but their exposed operations are not presented directly to the model as an uncontrolled interface. betterVRAMd wraps/maps them through its own Tool definitions, controlling the model-facing interface, invocation, and permission enforcement consistently with built-in and direct-API-backed Tools.
- Additional integration mechanisms may be added later without redesigning the Tool interface.
- An Integration may be shared by Tools belonging to different plugins. Each Tool declares the integration capability it requires; betterVRAMd resolves the dependency and manages the shared integration connection.
- Multiple configured instances of the same Integration component may coexist when usage contexts require different configurations or credentials.
- A Tool selects an Integration instance explicitly when multiple enabled instances satisfy its declared Integration dependency. If exactly one enabled instance exists, betterVRAMd selects it automatically. If multiple exist and no selection is configured, the Tool remains unresolved until the user selects one; betterVRAMd must not guess.
- Selection precedence is chat-specific override, then global default, then automatic selection only when exactly one enabled candidate exists. A chat override does not mutate the global default. An invalid or unavailable explicit selection fails closed rather than silently falling back.
- Under manifest v1, a Tool's dependency identifies an exact Integration component reference. Multiple candidate instances therefore mean multiple configured instances of that declared component; capability-based matching across different Integration components is deferred.
- Integration configuration can have global defaults and chat-specific settings/overrides. A chat inherits global values for fields it has not overridden; changing a chat override does not alter another chat or the global configuration.
- Credentials are configured as part of adding/configuring the plugin that requires them. Tools use the credentials supplied through that plugin's Integration configuration; individual Tools do not each collect or manage duplicate credentials.
- A plugin may request additional credentials later when a newly added or enabled Integration requires them. The user must provide those credentials before that Integration can be used.
- Disabling or removing one plugin must not make a shared Integration unavailable while another enabled Tool still depends on it. The Integration remains available for the remaining dependants.
- A shared Integration instance remains in use until its last active operation releases it. Normal removal is blocked while active-use leases remain; forced interruption/shutdown is a separate lifecycle operation.
- The model-facing availability remains simple: the model sees whether a Tool is available, not which plugin owns or shares its backing Integration.

Questions:
- The first milestone includes backend MCP support through the native adapter and connection infrastructure. The full Toolbox UI for adding/configuring/managing MCP servers may follow later.
- The application and its plugin/integration runtime are local. A Tool may connect directly to a remote service when that is its function; the remote service is the Tool's endpoint, not a separately hosted integration runtime.
- Package/manifest v1 scope is defined: the manifest declares plugin identity and components/actions/dependencies; the ZIP package contains one authoritative root `manifest.json` plus payload files. Nested `manifest.json` files are payload. Package signing, payload hash declarations, and future package-version extensions remain deferred.
- What configuration and lifecycle should Toolbox expose for user-added MCP servers?
- How should capability-based matching across different Integration components work if manifest dependencies later move beyond exact component references?

**Status:** Architecture decisions are settled: the plugin/Integration boundary is MCP-independent; built-in, MCP, and direct HTTP/API integrations may coexist; MCP is a native adapter subsystem; and Tools consume shared Integration instances through application-owned Tool definitions. Slices 13–19 implement instance identity/selection, active-use leases, persistence, JSON Schema validation/defaults, explicit schema migration, credential bindings, and private credential delivery. Actual connection adapters/lifecycle, chat-specific configuration-value overlays, the native MCP adapter/server connections, capability mapping, and MCP management UI remain unimplemented. Package signing and payload hashes remain deferred.

### 3. Tool execution and model interaction

Agreed direction:

- The user controls whether a Tool is available in each chat through the chat's Tools controls.
- User-directed requests to use a Tool and model-initiated decisions to use a Tool follow the same invocation path. There is no separate manual-invocation mechanism.
- The model may decide a Tool is unnecessary when it can answer from its training or information already present in the conversation. A user's explicit request to use a Tool is still a request to use it, subject to availability and the same permission checks.
- If a Tool is not selected and available in that chat, the model cannot invoke or use it.
- New and existing chats both see newly installed or globally enabled Tools as candidates for per-chat selection; chat creation time does not freeze the Tool catalogue.
- If a Tool is available, the model may invoke it when appropriate; a separate user confirmation is not required for every call unless the relevant action's security rules require approval.
- Whether an invocation proceeds automatically or requires user approval is determined by the security and permission rules for the relevant Tool action and its Integration.
- **Web search** runs automatically once enabled for a chat; it does not require a separate approval for each search. This is an explicit exception for web search, not a blanket rule for all Tools.
- **Other Tool actions require the user's OK before execution by default**, unless the user has chosen an applicable **Always allow** approval for that action in the current chat or specific configured agent.
- Always-allow approvals bypass repeated prompts only within their granted scope. They do not carry over to other chats or agents.
- Resource scope still applies independently. For example, approving a read-only file action does not allow access outside its configured resource scope.
- Tool availability is therefore a capability boundary, while action-level security determines what the model may do through that capability.
- Tool execution does not automatically sleep the model. The model remains awake for Tools that do not need its VRAM. A VRAM-requiring Tool may request a resource transition through the application; betterVRAMd coordinates Sleep → Tool execution/resource release → Wake before model continuation. Plugins never control model residency directly.
- Tool activity is visible in the conversation, including what the model is doing and whether the operation is running, completed, or failed.
- Raw tool responses are hidden by default and can be expanded by the user within the chat when desired.
- Tool calls and their results are first-class conversation events, not merely temporary UI decorations. They are retained as part of the conversation history so continuation and regeneration can account for them.
- Tool activity, calls, and results remain saved in the chat after application restart. Saving an event does not mean executing it again: retained tool activity is historical context, not a queued command.
- Completed operations remain in conversation history with their results.
- Pending approvals do not execute after restart; the user must approve again.
- Operations still running when the application closes are recorded as interrupted and are not automatically resumed.
- Retained tool activity is not automatically re-run after restart. A user may explicitly ask the model to run an operation again.

Questions still open:
- How are action permissions declared by a tool and presented to the user?
- How are arguments validated, results returned, and failures handled?
- What limits apply to execution time, output size, retries, and concurrency?
- Running Tool operations should support **Cancel** where the operation allows graceful cancellation.
- If an operation does not respond to cancellation or must be stopped immediately, provide a separate **Force Quit** escalation where technically possible.
- Cancellation/Force Quit of an operation is distinct from shutting down its Tool or Integration component. The existing component Force Shutdown behavior remains a separate lifecycle action.

**Status:** The model/Tool execution contract is implemented for persistent WebUI chats: user-directed and model-initiated use share the trusted path; global availability and chat activation gate access; protected actions use approval/remembered scopes; activity and results are visible and durable; the native Worker owns continuation. The initial Web Search and read-only Files Tools are not implemented. Full CLI Tool interaction and operation-level Cancel/Force Quit remain open. The live non-VRAM Echo path is accepted; VRAM-intensive Tool resource coordination is not implemented.
### 4. Permissions and security boundaries

Agreed plugin isolation direction:

- Every plugin, including first-party plugins maintained by betterVRAMd, runs separately from the main application process.
- The main application remains isolated from plugin crashes, hangs, and lifecycle operations. Plugins can be managed, restarted, or terminated without sacrificing the main application.
- The application remains the authority for permissions and safeguards across all plugins; process separation does not itself grant a plugin unrestricted access to system resources.

Agreed credential-storage direction:

- Credential storage must be cross-platform from the start, supporting both Windows and Linux.
- betterVRAMd uses a platform-independent credential interface backed by the native secure credential store on each operating system (Windows Credential Manager; Linux Secret Service or KWallet where available).
- Secrets are kept separate from ordinary plugin configuration and are never exposed to the model or written to chat history/logs.
- If a secure credential store is unavailable or cannot be unlocked, betterVRAMd reports that credentials cannot be securely stored or retrieved. It must not silently fall back to plaintext storage.
Agreed sandboxing and access configuration:

- Sandboxing is the responsibility of betterVRAMd. The application provides and enforces the security controls; plugins cannot set or expand their own permissions.
- Users have the final choice over each plugin's access level, including the option to grant broad or full system access when they explicitly want to.
- The default is restricted access, with betterVRAMd controlling sensitive resources such as filesystem and network access.
- Sandbox settings are managed globally by betterVRAMd and provide the default policy for plugins.
- Each plugin inherits the global sandbox settings unless the user configures plugin-specific overrides.
- During installation, the user can customise the sandbox/access settings for that plugin. Those settings remain independently configurable afterwards.
- Removing a plugin-specific override returns that setting to the current global default. Changes to global defaults affect plugins that still inherit them, but do not override explicit plugin-specific settings.
- Toolbox must make each plugin's effective access level visible and allow the user to change or revoke its overrides.
- The initial permission categories are a practical baseline, not a final or exhaustive list. They may be expanded, reduced, split into finer-grained permissions, or otherwise adjusted during implementation as real requirements become clear.
- Initial categories to account for are:  - Filesystem access (restricted to the plugin workspace by default).
  - Network access (restricted by default).
  - Process execution (denied by default).
  - Environment-variable access (restricted by default).
  - System information access (limited by default).
  - Device and hardware access (denied by default).
  - Clipboard access (denied by default).
  - Desktop, mouse, and keyboard automation (denied by default).
  - Credential and secret access (only through approved betterVRAMd APIs).
  - Resource usage (subject to limits by default).
- When the user grants broad or full access, betterVRAMd must clearly communicate that the corresponding isolation restrictions have been relaxed; it must not imply that protections remain in force when they have been explicitly disabled.

**Reason / consequence:** The application owns the sandboxing system, while the user controls the effective access of each plugin. Global defaults provide a consistent safe starting point, and per-plugin overrides allow deliberate exceptions without weakening every plugin.
- How are tool access and per-action permissions declared, granted, reviewed, and revoked?
- What central permission policy and default action classifications should betterVRAMd enforce?
- What safeguards, if any, should remain in place even after the user explicitly chooses Always allow for a destructive action?
- How are remembered approvals for the current chat and configured agent stored, reviewed, and revoked?
- How do global defaults and chat/agent-specific overrides interact with action-level approvals?
- How are secrets and credentials stored and exposed to integrations?
- What filesystem, network, process, and environment access is allowed?
- How are resource scopes (such as workspace-only, selected folders, or entire-system access) configured and enforced independently of action permissions?
- What isolation is required for first-party and third-party code?
- How are untrusted tool descriptions and results handled?
- How are global defaults, chat-specific overrides, one-time approvals, and remembered always-allow decisions represented and reconciled?

**Status:** The Linux policy model and launcher enforcement path are implemented through Slices 20–24 using Bubblewrap, Landlock, seccomp, and resource limits. The effective-policy model supports restrictive defaults and per-plugin overrides, but persistent global defaults/per-plugin override storage and user-facing controls remain open. Real delegated-cgroup v2 enforcement on WSL has not been validated; Windows enforcement remains future platform work.
### 5. Discovery, installation, and lifecycle

- Initial plugin installation is from local packages/files.
- After validation and user confirmation, betterVRAMd copies the plugin into its managed plugin directory. The original package is left untouched.
- Installed plugins run from the managed directory, not directly from the selected source or temporary download folder.
- A built-in online catalog or other distribution mechanism is deferred until the end of the design process; it is not required for the initial approach.
- Plugin updates preserve existing configuration and credentials automatically, unless a future explicitly designed migration requires user input.
- When removing a plugin, let the user choose whether to retain or delete its configuration and credentials. Define the exact removal behavior and any safety prompts.
- What do enable and disable mean at the global level?
- How are versions, compatibility, dependencies, and failures represented?
- Should components be available immediately or require an application restart?

**Status:** Local package lifecycle is implemented: validated install, registry/discovery, safe update, uninstall with explicit retain/delete, and application-owned runtime lifecycle are covered by Slices 01–24 and Toolbox Manage. Online catalog/distribution and package signing/provenance remain deferred. Operation-level cancellation and dependent-component force-shutdown behavior remain open.

### 6. User experience

- How does the user browse and add/download plugins in Toolbox?
- What global settings are exposed for each plugin and its components?
- How are global chat-use and agent-use settings represented?
- How does the existing chat Tools button show and activate/deactivate tools for the current conversation?
- How are global defaults and chat-specific customizations presented?
- Approval prompts follow a compact layout inspired by LM Studio: show the **Tool** name and requested **Action**, followed by a collapsed **Tool call** section that can be expanded to inspect the raw JSON arguments.
- Provide approval choices: **Allow once**, **Always allow** (using the already agreed current-chat or specific-agent scope), and **Deny**.
- Initial Tools will be created and maintained by the betterVRAMd developers, who control their implementation and define how each Tool reports success or failure. Tool implementations are responsible for executing their actions and returning results or failures.
- The model is responsible for interpreting successful results, errors, and unexpected output, deciding what to do next, and explaining the outcome to the user. betterVRAMd should not add a separate layer that reasons about or interprets Tool results on the model's behalf.
- betterVRAMd must still enforce execution safeguards, such as time/resource limits, cancellation and force-quit handling, permission and scope checks, and safe handling of failed or interrupted execution. These safeguards protect the application; they do not take over the model's reasoning.
- How are tool calls and results represented in chat and history?

**Status:** The Toolbox Manage simple-list and Advanced component presentation is implemented and user-verified. Settings includes global Tool availability, Tool-declared settings, and Auto-start controls; the user confirmed the settings fields in the browser. Chat Tool selector/Configure, live activity/approval, and remembered-approval review are implemented. Integration/MCP configuration UI, complete readiness/effective-sandbox explanations, and full CLI Tool interaction remain open.

### 7. API, configuration, and persistence

Agreed persistence behavior:

- Persist tool activity, calls, and results as part of the chat history.
- Completed operations remain available with their results.
- Pending approvals must be requested again after restart; they are never implicitly approved or executed.
- Operations active during shutdown are recorded as interrupted and are not resumed automatically.
- Saved tool activity is historical context only. It must not execute again unless the user explicitly asks to rerun it.

- Which entities need persistent records?
- What API operations are required?
- How are credentials kept separate from ordinary configuration and logs?
- What happens to conversations and history if a component is removed?
- How are interrupted or in-progress tool calls recovered?
**Status:** Plugin configuration, credentials, Integration instance/configuration storage and migration, Tool availability, approvals, and durable Tool events are implemented. Chat-specific Integration value overlays, persistent sandbox defaults/overrides, and MCP server configuration/persistence remain open.

### 8. Implementation stages and acceptance

- What is the smallest useful first milestone?
- Which foundations can be implemented without enabling arbitrary code execution?- What automated, security, and browser acceptance is required at each stage?
- What must be demonstrated before model-initiated tool execution is enabled?

**Status:** The Worker-owned model/Tool turn and revised Section E live acceptance are complete for the tested native llama.cpp path. P6's full agreed first-milestone product scope remains open until MCP/Integration connections, initial Web Search and Files Tools, VRAM resource coordination, cancellation/Force Quit, CLI Tool parity, and remaining sandbox/platform validation are addressed.

## Non-goals and guardrails

_To be agreed during discussion._

- Do not implement executable integrations before the execution and security boundaries are designed.- Do not treat the current declarative catalog or dormant permission grants as proof that an execution system already exists.- Do not assume that supporting MCP, arbitrary scripts, or remote APIs is required; decide scope explicitly.
- Keep implementation proposals separate from accepted decisions.
## Decision record

| Date | Topic | Decision | Reason / consequence |
|---|---|---|---|
| 2026-12-16 | Model-agnostic Tool calling | Tool calling is not tied to Qwen or a particular model family. Any model trained/configured for Tool use may use eligible Tools when its backend/template supports a verified protocol adapter and the Tools are installed, globally available, dependency-ready, and explicitly enabled for that chat/agent. | Keep model capability separate from Tool availability and authorization; use protocol adapters to bridge formats rather than hardcoding model-family support. |
| 2026-12-14 | First milestone MCP support | Include backend MCP support in the first milestone: the native adapter and connection infrastructure can connect to MCP servers and map their capabilities into betterVRAMd's Integration/Tool model. The full Toolbox UI for adding, configuring, and managing MCP servers may follow later. | Establish MCP interoperability in the foundation without making the first UI milestone depend on a complete server-management experience. |
| 2026-12-14 | Component model | A plugin may provide Tools, Integrations, or both. Dependencies may exist between the two component types in either direction. | Keep components distinct and independently manageable without imposing a one-way dependency hierarchy. |
| 2026-12-14 | Component dependencies | Dependencies are declared per component by the plugin. Tool A may require Integration C while Tool B does not; disabling C makes A unavailable but does not affect B. | The plugin knows and declares its components' functional requirements; avoid plugin-wide dependency coupling and manual guesswork. |
| 2026-12-14 | In-use shutdown | Normal disable is blocked while a component is actively being used. The user can explicitly force shutdown, which terminates dependent active work before shutdown. | Avoid unexpected interruption while preserving a deliberate emergency override. |
| 2026-12-14 | Terminology and packaging | **Toolbox** is the application page/workspace. A **plugin** is an installable package containing Tools, Integrations, or both. | Give the feature a clear user-facing name while retaining a useful name for the package unit. |
| 2026-12-14 | Global management | Users add/download plugins and manage their global settings in Toolbox, including whether they are enabled for chat use and agent use. | Configure plugin availability centrally rather than separately in every conversation. |
| 2026-12-14 | Per-chat activation | The existing chat **Tools** button is the control for activating/deactivating tools in that specific chat. | Keep conversation-level tool selection in the chat interface. |
| 2026-12-14 | Agent behavior | The model's agent-like behavior is the model planning and using available Tools, not a separate agent plugin/tool. | Keep the focus on capabilities the model can use rather than introducing a redundant agent component. |
| 2026-12-14 | Third-party support | Third-party plugins may be supported in the future; the design should allow for them. | Keep the architecture open to external contributions without requiring them for the initial implementation. |
| 2026-12-14 | Global defaults and chat overrides | Global plugin settings provide defaults; individual chats may customize the relevant settings without changing global defaults or other chats. A plugin/tool may request permission for a specific capability or operation; exact approval rules remain open. | Allow chat-specific control and consent while retaining central configuration. |
| 2026-12-14 | Agent access boundary | A user-started agent gets the tools selected by the user. An agent started from a chat is limited to the tools and permissions available to that parent chat; it cannot expand its own access. | Keep agent capabilities within the user's explicitly granted boundary. |
| 2026-12-14 | Tool access and action permissions | Tool access is enabled by the user in Toolbox for the relevant chat/agent context. Each tool defines distinct actions with their own permissions. An action requiring approval can be approved once or set to always allow for the current chat or the specific configured agent. These remembered approvals do not apply elsewhere and are not global by default. | Separate access to a capability from authorization to perform each action, while allowing users to avoid repetitive prompts for trusted tasks without widening access elsewhere. |
| 2026-12-14 | Integration architecture | Use a hybrid architecture with built-in integrations, MCP as a first-class external integration type, and direct HTTP/API integrations. Keep Tools independent of their backing Integration so implementations such as API search, scraping, or MCP can provide the same Tool capability. | Preserve control over core functionality while benefiting from MCP interoperability and supporting services through direct APIs where appropriate. |
| 2026-12-14 | MCP availability and packaging | MCP support is built into betterVRAMd; users manage MCP server connections in Toolbox and do not install an MCP plugin. Internally, MCP may be isolated as a modular subsystem with an internal-plugin-like boundary. | Make MCP a native application capability while preserving implementation modularity and keeping it out of the user's plugin-installation workflow. |
| 2026-12-14 | MCP-to-Tool boundary | MCP servers provide connections and capabilities, but betterVRAMd exposes their usable operations to the model through its own Tool definitions. The application controls the model-facing interface, invocation, and permission enforcement. | Keep model interaction and security consistent across MCP-backed, built-in, and direct-API-backed Tools. |
| 2026-12-14 | Plugin interface and MCP adapter | Keep the betterVRAMd plugin interface independent of MCP as the common contract for all plugins. Provide MCP compatibility through an adapter that maps MCP server capabilities into betterVRAMd's Integration/Tool model; plugins are not required to implement MCP. | Preserve one controlled plugin contract while allowing interoperability with MCP servers without coupling every plugin to that protocol. |
| 2026-12-14 | Shared integrations | Tools from separate plugins may depend on the same Integration. Disabling or removing one plugin does not disable that Integration while another enabled Tool still depends on it. betterVRAMd manages the shared dependency; the model only sees whether each Tool is available. | Preserve independent plugin lifecycles without breaking other plugins that rely on a shared connection or capability. |
| 2026-12-14 | Integration instances and configuration scope | Multiple instances of the same Integration may coexist when different plugins or usage contexts require different configurations or credentials. Integration settings support global defaults and chat-specific overrides; each chat inherits global values for fields it has not overridden, and its changes do not affect other chats or global defaults. Credentials are configured when adding/configuring the relevant plugin and are consumed by its Tools through the Integration, rather than being collected separately by each Tool. A plugin may request additional credentials later when a new Integration requires them; the user supplies them before that Integration can be used. | Support independent credentials and configurations while retaining convenient inheritance and conversation-level isolation, with credentials managed at plugin setup rather than duplicated across Tools. |
| 2026-12-14 | Local application boundary | betterVRAMd and its plugin/integration runtime are local. A Tool may connect directly to a remote service when required; that remote service is the Tool's endpoint, not a separately hosted integration runtime. | Keep the application local without preventing Tools from using network services. |
| 2026-12-14 | Permission authority | Plugins declare the capabilities they provide, their actions, and the permissions those actions require. betterVRAMd evaluates and enforces the permission policy; the user grants or denies access and approvals. Plugins cannot self-authorize, override policy, or downgrade an action's required protection. | Keep final security authority in the application and apply consistent enforcement across first-party and third-party plugins. |
| 2026-12-14 | Destructive actions | Actions that delete or destroy data require explicit user confirmation by default. The user may explicitly choose Always allow for that action in the current chat or for a specific configured agent; the approval is scoped there and permits unattended execution without repeated prompts. | Safe by default, while allowing users to deliberately authorize trusted agents or chats to perform destructive work without interrupting them. |
| 2026-12-14 | Resource scope | Access to user resources, such as the filesystem, is bounded separately from action permissions. For a Files tool, workspace-only access is the default; the user may explicitly add selected folders or grant broader entire-system access. Action permissions (read, write, delete, etc.) remain independently enforced within the authorized resource scope. | Limit where a tool can operate independently of what it is allowed to do, while letting the user deliberately widen the resource boundary. |
| 2026-12-14 | Initial plugin installation | Start with installing plugins from local packages/files. Defer a built-in catalog or online distribution mechanism until the end of the design process. | Keep the initial implementation focused on the plugin system; decide how plugins are distributed once the core design is settled. |
| 2026-12-14 | Installed plugin location | After validation and user confirmation, copy the plugin into betterVRAMd's managed plugin directory. Run it from there, leaving the original package untouched. | Keep installed plugin paths stable and make lifecycle management, updates, and validation predictable; never execute directly from a temporary or user-selected source folder. |
| 2026-12-14 | Plugin removal data choice | When removing a plugin, let the user choose whether to retain or delete its configuration and credentials. | Give users control over whether a later reinstall should preserve setup, or whether plugin-related data should be removed too. |
| 2026-12-14 | Plugin update configuration | Updating a plugin preserves its existing configuration and credentials automatically. | Avoid forcing users to reconfigure plugins after routine updates. |
| 2026-12-14 | First milestone scope | Deliver the general-purpose plugin foundation and its end-to-end flow, with web search and read-only file access as initial test capabilities. Build broader capabilities after the foundation is working. | Validate external integration and local resource access, including permission boundaries, through the complete model-driven tool-use path. |
| 2026-12-14 | Model tool invocation and approval defaults | A Tool unavailable in a chat cannot be used by the model. Web search runs automatically once enabled for the chat, without per-search approval. Other Tool actions require the user's OK before execution by default, unless an applicable Always allow approval exists for that action in the current chat or specific configured agent. Resource scopes remain independently enforced. | Keep the agreed frictionless web-search flow while requiring explicit consent for other actions unless the user has deliberately remembered approval within a bounded scope. |
| 2026-12-14 | Initial file access scope | The first read-only file access capability is restricted to the betterVRAMd workspace. Additional selected folders or broader filesystem access are deferred until after the foundation is established. | Validate local file access and resource boundaries without widening filesystem access in the first milestone. |
| 2026-12-14 | Tool activity in conversations | Show tool activity as visible conversation events. Keep raw tool responses hidden by default and let the user expand them in the chat. Tool calls and results are first-class conversation events retained in history, not temporary UI decorations. | Make model activity transparent without cluttering the conversation with raw output, while preserving the execution context needed for continuation and regeneration. |
| 2026-12-14 | Tool operation cancellation | Provide graceful Cancel for running operations where supported, with Force Quit as a separate escalation when cancellation is ineffective or immediate termination is needed. These operation controls are distinct from shutting down the Tool or Integration component. | Let users stop long-running or stuck work without conflating operation control with component lifecycle management. |
| 2026-12-14 | Approval prompt layout | Show the Tool name and requested Action, with a collapsed Tool call section that expands to reveal the raw JSON arguments. Offer Allow once, Always allow (scoped to the current chat or specific configured agent), and Deny. | Keep approval prompts compact while allowing users to inspect exactly what the model is requesting before authorizing it. |
| 2026-12-14 | Tool and model responsibility | Initial Tools are created and maintained by the betterVRAMd developers, who control their implementation and success/failure reporting. The model interprets results, errors, and unexpected output, decides what to do next, and explains the outcome. betterVRAMd enforces execution safeguards, including time/resource limits, cancellation, permission/scope checks, and safe interruption handling, without adding a separate result-interpretation or reasoning layer. | Keep execution responsibilities distinct from model reasoning while ensuring the application detects and reports failures in the execution infrastructure. |
| 2026-12-14 | Tool activity persistence and restart behavior | Tool activity, calls, and results are saved in chat history. Completed operations remain with their results; pending approvals must be requested again; running operations are marked interrupted on shutdown. Saved activity is not automatically executed again and only reruns when the user explicitly asks. | Preserve conversation context across restarts without accidentally repeating operations or treating historical events as commands. |
| 2026-12-14 | Cross-platform credential storage | Use a platform-independent credential interface backed by native secure storage on Windows and Linux. Keep secrets separate from ordinary configuration and out of model context, chat history, and logs. If secure storage is unavailable, report the limitation and do not fall back to plaintext. | Support both operating systems without weakening credential security on environments that lack an available secure store. |
| 2026-12-14 | Plugin process isolation | Every plugin, first-party or third-party, runs in a separate process from the main application. Plugins can crash, hang, restart, or be terminated without taking down the main application. Process separation does not bypass application-enforced permissions and safeguards. | Provide one consistent isolation boundary and allow plugin lifecycle management without sacrificing the main application. |
| 2026-12-14 | Plugin sandbox policy and inheritance | betterVRAMd owns and enforces sandboxing. Global sandbox settings provide defaults inherited by each plugin; users may configure per-plugin overrides during installation or later. Users may explicitly grant broad/full access, with the reduced isolation clearly communicated. Removing an override returns the plugin to the current global default. | Keep security controls under application responsibility while giving users final control over each plugin's effective access, without changing other plugins when one is customised. |
| 2026-12-14 | Initial sandbox permission baseline | Start with practical categories for filesystem, network, process execution, environment variables, system information, device/hardware, clipboard, desktop automation, credentials, and resource usage. Treat the list as non-exhaustive and adjust its breadth and granularity during implementation. | Establish a useful starting point without prematurely fixing the final permission model; real implementation needs may call for more, fewer, or finer-grained controls. |

| 2026-12-14 | Unified Tool invocation | User-directed requests to use a Tool and model-initiated decisions to use a Tool follow the same invocation path. The model may decide a Tool is unnecessary when it already has sufficient information from training or the conversation; an explicit user request directs it to use the Tool, subject to availability and the same permission checks. | Avoid separate manual and model-driven execution paths while allowing the model to use its judgement unless the user explicitly requests a Tool. |

| 2026-12-14 | Defer agent-specific Tool settings | Defer decisions about global agent-use availability and agent-specific Tool settings until the agent feature is designed. The current Toolbox milestone focuses on chat-based Tool use; agent behavior and permissions will be designed with the agent feature rather than pre-decided here. | Avoid designing settings for a feature that does not yet exist and make those decisions with the actual agent workflow in view. |

## Change history
- 2026-12-16: Added a consolidated cross-layer Tool integration design connecting model/inference protocol, application-owned orchestration, WebUI responsibilities and open visual decisions, CLI responsibilities and open interaction decisions, and layered acceptance testing. No visual implementation was started.


- 2026-12-14: Agreed backend MCP adapter and connection support are part of the first milestone; the full Toolbox UI for managing MCP servers may follow later.
- 2026-12-14: Created as a temporary working document for P6 design discussions.
- 2026-12-14: Recorded the agreed plugin/component model and bidirectional dependency principle.
- 2026-12-14: Recorded per-component dependencies and the normal-disable / force-shutdown behavior.
- 2026-12-14: Recorded that the plugin declares component dependencies.
- 2026-12-14: Adopted Toolbox as the user-facing workspace name, with plugins as installable packages; recorded global settings and per-chat activation via the existing Tools button.
- 2026-12-14: Recorded global defaults with chat-specific customization and the agent access boundary inherited from the parent chat.
- 2026-12-14: Recorded the distinction between tool access and per-action permissions, including one-time approval and remembered always-allow decisions scoped only to the current chat or configured agent.
- 2026-12-14: Agreed on a hybrid integration architecture: built-in, MCP, and direct HTTP/API integrations coexist, with Tool interfaces independent of their backing implementation.
- 2026-12-14: Recorded that plugins declare capabilities/actions/requirements, while betterVRAMd evaluates and enforces permissions and the user grants or denies them.
- 2026-12-14: Recorded that destructive actions such as deletion require explicit user confirmation by default, while allowing the user to explicitly choose Always allow for the current chat or a specific configured agent, including unattended execution.
- 2026-12-14: Recorded that resource scope is independent of action permissions, with workspace-only as the default filesystem boundary and user-configurable selected-folder or broader access.
- 2026-12-14: Clarified the local application boundary: betterVRAMd and its plugin/integration runtime are local; a Tool may connect directly to a remote service as its endpoint.
- 2026-12-14: Agreed MCP support is built into betterVRAMd, with MCP server connections managed in Toolbox; its implementation may be modular internally without being a user-installable plugin.
- 2026-12-14: Agreed MCP capabilities are wrapped/mapped through betterVRAMd Tool definitions so the application retains control over the model-facing interface, invocation, and permissions.
- 2026-12-14: Agreed the betterVRAMd plugin interface remains independent of MCP, with an MCP adapter translating MCP server capabilities into the application's Integration/Tool model. Plugins do not need to implement MCP.
- 2026-12-14: Agreed Integrations may be shared across plugins and remain available while at least one enabled Tool depends on them; disabling/removing one plugin must not break another plugin's dependent Tool.
- 2026-12-14: Agreed multiple instances of an Integration may coexist for different configurations or credentials, with global defaults and chat-specific overrides. Chats inherit global values for fields they have not overridden; chat changes remain isolated from other chats and global defaults.
- 2026-12-14: Agreed credentials are supplied when adding/configuring the relevant plugin; its Tools consume those credentials through the Integration rather than managing separate credentials per Tool.
- 2026-12-14: Agreed a plugin may request additional credentials later when a newly added or enabled Integration requires them; the user supplies them before that Integration can be used.
- 2026-12-14: Agreed initial plugin installation will be local-only; defer a built-in catalog or online distribution mechanism until the end of the design process.
- 2026-12-14: Agreed installed plugins are copied into betterVRAMd's managed plugin directory after validation and user confirmation. They run from that managed location; the original package remains untouched.
- 2026-12-14: Agreed plugin removal should offer the user a choice to retain or delete its configuration and credentials.
- 2026-12-14: Agreed the first milestone should deliver the general-purpose plugin foundation and end-to-end flow, with web search and read-only file access as initial test capabilities. Broader capabilities follow after the foundation is working.
- 2026-12-14: Clarified model tool invocation and approval defaults: web search runs automatically once enabled in a chat; other Tool actions require the user's OK before execution unless an applicable Always allow approval exists for that action in the current chat or specific configured agent. Resource scopes remain independently enforced.
- 2026-12-14: Agreed the initial read-only file access capability is limited to the betterVRAMd workspace; additional folders and broader filesystem access follow after the foundation is established.
- 2026-12-14: Agreed tool activity is visible in the conversation, raw tool responses are hidden by default but expandable on demand, and tool calls/results are first-class conversation events retained in history.
- 2026-12-14: Agreed running Tool operations should support graceful Cancel where possible, with Force Quit as a separate escalation when cancellation is ineffective or immediate termination is needed. These controls are distinct from component Force Shutdown.
- 2026-12-14: Agreed approval prompts should show the Tool and Action, with a collapsed expandable Tool call containing the raw JSON arguments, plus Allow once, scoped Always allow, and Deny choices.
- 2026-12-14: Clarified responsibility boundaries: initial Tools are created and maintained by the betterVRAMd developers, who control their implementation and success/failure reporting. The model interprets outputs and decides how to proceed. betterVRAMd enforces execution safeguards (time/resource limits, cancellation, permission/scope checks, and safe interruption handling) without duplicating model reasoning.
- 2026-12-14: Agreed tool activity, calls, and results persist in chat history. Completed operations remain saved; pending approvals require fresh approval after restart; in-progress operations are marked interrupted and never resume or rerun automatically. The user may explicitly ask to rerun an operation.
- 2026-12-14: Agreed credential storage must support Windows and Linux through a platform-independent interface backed by native secure stores. Secrets stay out of ordinary configuration, model context, chat history, and logs; no plaintext fallback is permitted if secure storage is unavailable.
- 2026-12-14: Agreed all plugins, including first-party plugins, run in separate processes from the main application so they can be independently managed or terminated without sacrificing the main app. Application-enforced permissions and safeguards still apply.
- 2026-12-14: Agreed that betterVRAMd owns sandboxing and provides global defaults inherited by plugins, with per-plugin overrides configurable during installation or later. Users may explicitly grant broad/full access; overrides remain independent, and removing an override returns to the current global default. Toolbox must make effective access visible and communicate when isolation is relaxed.

- 2026-12-14: Agreed to use a practical initial sandbox permission baseline (filesystem, network, process execution, environment variables, system information, device/hardware, clipboard, desktop automation, credentials, and resource usage), while leaving the list explicitly non-exhaustive and adjustable during implementation for more, fewer, or finer-grained permissions.
- 2026-12-14: Agreed user-directed and model-initiated Tool use share the same invocation path; the model may skip unnecessary Tool use unless the user explicitly requests it. Removed manual invocation as a separate open design question.
- 2026-12-14: Deferred global agent-use settings and agent-specific Tool availability/permissions until the agent feature is designed. Current P6 milestone focuses on chat-based Tool use.
- 2026-12-14: P6 Slice 01 completed: manifest v1 parser and validator implemented; duplicate-key/non-finite JSON rejection, size/depth limits, strict field validation, component dependencies, required action descriptions, and SemVer syntax covered. User-reported validation: `pytest -q tests/test_plugin_manifest.py tests/test_plugin_catalog.py` passed 44 tests in 0.19s. Slice 02 will define and validate the on-disk plugin package/archive format; package installation remains a separate subsequent step.

## Slice reconciliation — 2026-12-15

P6 Slice 02 has been reconciled with the master design. The local package contract is now defined through manifest v1 (Slice 01) and the ZIP-based `.bvrplugin` inspection implementation (Slice 02). The inspector validates the archive and every regular member without extraction, validates the root manifest through the Slice 01 parser, and returns a deterministic inventory. User-run focused validation passed: `tests/test_plugin_package.py`, `tests/test_plugin_manifest.py`, and `tests/test_plugin_catalog.py` — **68 passed in 0.30s**.

This reconciliation does not mark installation or runtime work complete. Local installation into the managed plugin directory, atomic destination handling, process isolation, component discovery/lifecycle, Integration selection, action argument/result contracts, permissions/sandbox enforcement, and end-to-end chat execution remain separate design or implementation work. Signing, provenance, online distribution, and manifest-declared payload hashes remain deferred.


## Slice reconciliation — 2026-12-15

P6 Slice 03 has been reconciled with the master design. Local package installation is implemented through `install_package(source_path, managed_root)`: it revalidates the package from one open source handle, materializes only the inspected inventory into a private staging directory, checks written sizes and CRC-32 values, serializes cooperating installers with a per-root exclusive lock, and commits by same-volume directory rename. Existing plugin IDs are rejected; failed installs clean up only their own staging directory and lock. The original package remains untouched. The installer is filesystem-only and does not register, enable, import, launch, or execute plugin code. `default_plugin_root()` supplies Windows LocalAppData and Linux XDG data locations. User-run focused validation passed: installer, package, manifest, and catalog tests — **75 passed in 0.49s**.

This completes local package installation only. Plugin configuration, updates/removal, process isolation and lifecycle, component discovery/dependency resolution, Integration/MCP infrastructure, permissions/sandbox enforcement, Toolbox UI, and end-to-end chat execution remain outstanding. Cross-platform behavior beyond the user's current test environment still requires validation. Package signing, provenance, online distribution, and manifest-declared payload hashes remain deferred.

## Slice reconciliation — 2026-12-15

P6 Slice 04 has been implemented, user-validated, and reconciled with this master design. The old declarative `PluginCatalog` and its placeholder permission-grant semantics have been removed. The installed-plugin registry is stored separately from plugin payloads in the application configuration directory as `installed_plugins.json`, with schema version 1, strict JSON/schema validation, bounded reads, safe path/file checks, atomic writes, private POSIX permissions, and deterministic records. Registry entries retain only plugin ID, installed version, relative install directory, and UTC installation timestamp; validated installed manifests remain authoritative for plugin metadata.

Read-only discovery validates registered directories and manifests, matches manifest identity/version to registry entries, reports missing or invalid registrations as broken, and reports unregistered package directories as orphans. It does not silently adopt, delete, or repair them. The application-level `install_and_register()` operation preflights package identity, rejects registered/existing IDs, installs through the Slice 03 safe installer, verifies the committed directory identity, and rolls back only the directory it created if registry registration fails. It does not import, activate, launch, or execute plugin code.

The minimal API now exposes `GET /v1/plugins`, `GET /v1/plugins/{plugin_id}`, and `POST /v1/plugins/install`. Package upload currently uses a bounded Base64 JSON body with a 16 MiB decoded-package limit. The old descriptor creation, enable/permission update, and deletion placeholder routes are no longer supported. The existing Tools / Plugins WebUI is still a placeholder and must be redesigned before it can manage installed plugins; this remains deferred rather than being folded into Slice 04.

User-run validation on 2026-12-15: **94 passed in 1.12s** across manifest, package, installation, registry, discovery, and transaction tests; **3 passed, 173 deselected in 14.62s** for focused plugin API tests in `tests/test_api_server.py`. Cross-platform validation outside the user's current environment remains outstanding. Plugin enable/disable, update/uninstall, process isolation, execution, permissions, sandboxing, Integrations/MCP, and Toolbox UI remain future work.


## Slice reconciliation — 2026-12-15

P6 Slice 05 has been implemented, user-validated, and reconciled with this master design. Safe package uninstallation is provided by `uninstall_plugin()` and the `DELETE /v1/plugins/{plugin_id}` API route. The operation serializes with installation through the shared package-operation lock, validates the registered target and its tree without following links, then renames the package into a unique same-filesystem quarantine before removing the registry record. If registry persistence fails, it restores the original directory only when identity and destination checks permit; otherwise it reports a recovery-required state and preserves the quarantine. After registry removal commits, cleanup failures are reported as `removed_cleanup_pending` and do not recreate the registry entry.

Missing payloads are handled by removing stale registry records. Invalid manifests do not block explicit uninstall, while symlinks/reparse points and nested non-regular entries fail closed. Orphan directories are not adopted or deleted. Discovery reports interrupted uninstall quarantines as `pending_uninstall` or `unsafe_quarantine`; no automatic recovery or deletion is performed. Configuration, credentials, and future user data remain untouched, and no plugin code is imported, activated, launched, or executed.

User-run validation on 2026-12-15: **106 passed in 4.41s** across manifest, package, installation, registry, discovery, transaction, and uninstallation tests; **4 passed, 173 deselected in 12.43s** for focused plugin API tests in `tests/test_api_server.py`.

This completes package installation/registration and package removal only. Plugin configuration and credential retention choices, updates, enable/disable, process isolation and lifecycle, component discovery/dependency resolution, Integrations/MCP, permissions/sandbox enforcement, Toolbox UI, and end-to-end chat execution remain outstanding. Cross-platform validation outside the user's current environment remains outstanding. Automatic crash recovery, orphan repair/adoption, and package signing/provenance remain deferred.


## Slice reconciliation — 2026-12-15

P6 Slice 07 has been implemented and user-validated. The internal `PluginCredentialStore` provides a platform-independent interface backed by Windows Credential Manager and Linux Secret Service (including compatible GNOME Keyring and KWallet providers). It issues opaque versioned `bvr1_` references scoped to a currently registered plugin, validates ownership on every operation, and fails closed when the native store is unavailable, unsupported, or locked. Secret values are limited to 2,500 bytes and are excluded from result objects, ordinary configuration values, logs, and sanitized exceptions. Linux support is an optional `secretstorage` dependency declared in `requirements-plugins.txt`; no generic keyring or plaintext fallback is used.

Credential operations remain trusted in-process service calls only. No public HTTP credential endpoints, credential UI, plugin execution, or activation were added. Uninstall continues to retain credentials; the future uninstall flow must offer an explicit retain/delete choice rather than silently deleting them. User-run validation on 2026-12-15: `tests/test_plugin_credentials.py` — **17 passed in 0.10s**. Native Windows/Linux secure-store integration still requires validation on hosts with the respective services available.


## Slice 08 reconciliation — 2026-12-15

Slice 08 is complete and user-validated on `vmm-sleep-wake`.

- Uninstall keeps `retain` as the default for omitted/legacy requests and accepts explicit `delete`.
- Data deletion runs only after package registry removal commits. Configuration and credential cleanup are independent and their outcomes are reported separately; cleanup failure never resurrects the package registration.
- Ordinary configuration cleanup rejects linked/special filesystem entries and is idempotent.
- Credential cleanup is scoped to the exact application namespace and plugin ID in Windows Credential Manager and Linux Secret Service. The post-uninstall bypass methods are private to the application lifecycle; normal plugin credential/config access still requires a registered plugin.
- The DELETE API accepts an optional JSON body and reports cleanup state without exposing secret values, references, native identifiers, or raw backend errors.
- Focused validation commands and implementation details are recorded in `TOOLBOX/TOOLBOX_IMPLEMENTATION.md#2-package-discovery-and-lifecycle`.

User-run validation on 2026-12-15: **52 passed in 0.27s** across credential, configuration, and uninstallation tests; **8 passed, 173 deselected in 8.30s** for focused plugin API tests. The symlink-safety regression test initially failed because its setup omitted creation of the parent configuration directory; the test setup was corrected and the complete focused suite then passed. Native Windows Credential Manager and Linux Secret Service integration remains host-dependent and has not been validated on both operating systems. No plugin code execution or activation has been introduced.


Slice 08 closes the agreed plugin-removal data-retention requirement: uninstall retains configuration and credentials by default; an explicit delete choice performs scoped post-commit cleanup and reports independent cleanup outcomes. This does not implement plugin updates, schema migrations, runtime activation, or Toolbox UI.


## Slice 09 reconciliation — 2026-12-15

Slice 09 is complete, user-validated, and reconciled. The package update service uses the shared install/uninstall lock, SemVer precedence, safe staging and quarantine, guarded rollback, and post-commit cleanup reporting. Registry updates preserve the original `installed_at` and do not change schema version 1. The API endpoint is `PUT /v1/plugins/{plugin_id}/package`, with strict Base64 payload validation and the existing 16 MiB decoded upload limit. The update service has no configuration or credential-store dependency, so both stores remain untouched and are preserved across updates. No plugin code is imported, activated, launched, or executed.

User-run validation on 2026-12-15: **50 passed in 0.24s** across update, installation, registry, and uninstallation service tests; **11 passed, 173 deselected in 6.14s** for focused plugin API tests. The initial validation run exposed a missing outer exception handler in `updates.py`; the syntax error was corrected and both focused suites then passed. See `TOOLBOX/TOOLBOX_IMPLEMENTATION.md#2-package-discovery-and-lifecycle` for the full implementation contract and commands.

Package installation, registration, uninstallation with explicit retained-data policy, credential storage, and package updates now form a validated non-executing plugin-management foundation. Process isolation/lifecycle, component discovery and dependency management, Integration/MCP infrastructure, permission/sandbox enforcement, Toolbox UI, and end-to-end chat execution remain outstanding.


## Slice 09 reconciliation — 2026-12-15

Slice 09 has been implemented and user-validated. The update operation only accepts a strictly newer package with the exact installed plugin ID, preserves the registry's original `installed_at`, and commits through guarded staging/quarantine/rollback. Configuration and credentials are not read or modified. The focused service suite passed **50 tests** and the focused plugin API suite passed **11 tests**. No plugin code execution or activation has been introduced.


## Plugin process protocol decision — 2026-12-15

The plugin process communication protocol is **JSON-RPC 2.0 over newline-delimited UTF-8 JSON on stdin/stdout**.

- Each protocol message is one compact JSON object followed by a newline.
- Plugin stdout is reserved for protocol traffic. Human-readable diagnostics and logs go to stderr.
- Messages are bounded (8 MiB default) and strictly validated; duplicate object keys, non-finite numbers, invalid UTF-8, malformed envelopes, and oversized or unterminated lines are rejected.
- Requests, notifications, success responses, and error responses are supported. JSON-RPC batch messages are not supported in the initial contract.
- The protocol implementation is independent of the model-worker IPC. The existing worker IPC is a private socket protocol for the llama.cpp worker and is not reused as the plugin-facing contract.
- Slice 10 implements message validation and framing only. It does not start plugin processes or execute installed package code.
- A later plugin host must own process startup/supervision, enforce the application sandbox before launch, keep stderr separate, and define lifecycle/discovery methods and execution limits.



## Slice 10 reconciliation — 2026-12-15

Slice 10 is complete and user-validated. The plugin-facing process protocol is JSON-RPC 2.0 over newline-delimited UTF-8 JSON on stdin/stdout, with stdout reserved for protocol messages and stderr for diagnostics. The new `vramd.plugins.rpc` module provides strict envelope validation, compact encoding, bounded line framing (8 MiB default), clean EOF handling, and stream read/write helpers. It rejects duplicate JSON keys, non-finite numeric values (including exponent overflow), invalid UTF-8, malformed envelopes, extra envelope fields, and oversized or unterminated messages. JSON-RPC batch messages are not supported in the initial contract.

User-run validation on 2026-12-15: `tests/test_plugin_rpc.py` — **21 passed in 0.07s**. The first run exposed a test-fixture typo (literal backslash-n rather than a newline byte); the fixture was corrected and the full focused suite passed.

This slice defines and tests message framing only. It does not launch or supervise plugin processes, execute installed package code, implement sandbox enforcement, or define lifecycle/discovery methods, multiplexing, cancellation, heartbeat, or action invocation. The process-boundary and lifecycle implementation remains outstanding, and sandbox enforcement remains a prerequisite to launching third-party plugin code.



## Slice 11 reconciliation — 2026-12-15

Slice 11 adds an application-owned plugin lifecycle host contract in `vramd.plugins.host`. A `PluginProcessHost` supervises one plugin connection, negotiates protocol version 1 using JSON-RPC `initialize`, sends `initialized`, observes child exit, and performs bounded graceful shutdown followed by terminate/kill escalation. Lifecycle states distinguish stopped, starting, running, stopping, exited, and failed. Unexpected exits do not trigger automatic restarts.

The security boundary is intentionally fail-closed: startup requires an explicitly injected `SandboxedPluginLauncher`. This slice supplies only the abstract launcher contract and fake process connections for tests; it does not supply a concrete OS process launcher, resolve package entrypoints, or execute installed plugin code. A production launcher must not be added until application sandbox enforcement and the plugin runtime-entrypoint contract are designed and implemented. The process connection adapter must use Slice 10 framing, keep stdout protocol-only, separate/drain stderr, and enforce bounded transport operations.

User-run validation on 2026-12-15: `tests/test_plugin_host.py` — **15 passed in 0.09s**. Validation exposed a cleanup omission on the unreaped-child path; the host now closes its local transport handles while retaining the failed state and raising `PluginShutdownError`.

Slice 11 establishes lifecycle orchestration only. Process creation, sandbox enforcement, manifest runtime entrypoints, stderr capture policy, heartbeat, concurrent request routing, component discovery, and Tool invocation remain future work.



## Slice 12 reconciliation — 2026-12-15

Slice 12 adds a pure component catalog and dependency-readiness resolver in `vramd.plugins.components`. Component identity is the stable pair `(plugin_id, component_id)`. The catalog is built only from installed plugins with validated manifests and is ordered deterministically. Components default to disabled; callers provide an explicit enabled-component snapshot.

Readiness is dependency-graph readiness only. An enabled component is ready when all declared dependencies are present, enabled, and ready. Missing or unavailable dependencies, disabled dependencies, and dependencies blocked by other conditions block the dependent component. Cycle members are explicitly marked with `dependency_cycle`; their dependants are blocked through ordinary dependency propagation. The graph traversal and dependency-first resolution are iterative, avoiding Python recursion limits for deep installation graphs.

This slice does not persist enablement, activate components, start plugin processes, establish Integration connections, perform runtime health checks, select among multiple compatible Integration instances, or invoke Tools. Those remain later lifecycle and execution work. No plugin code is executed.

User-run validation on 2026-12-15: `tests/test_plugin_components.py` — **10 passed in 0.12s**.

## Slice 13 reconciliation — 2026-12-15

Slice 13 defines Integration instance identity and deterministic Tool-to-Integration selection in `vramd.plugins.integrations`. An Integration component may have multiple configured instances, each identified by its exact component reference plus a stable instance ID. Instance metadata contains only the Integration type and enabled state; configuration values and secrets are deliberately excluded.

Selection precedence is chat override, then global default, then automatic selection when exactly one enabled instance exists. Multiple enabled instances without an explicit selection produce `selection_required`; no enabled instance produces `unavailable`. Invalid explicit selections fail closed and do not silently fall back. Selection is constrained to the exact Integration component declared by the Tool's manifest v1 dependency; capability matching across different Integration components remains deferred.

The thread-safe `IntegrationUsageTracker` counts active operation leases and blocks normal removal while an instance is held. A future runtime owner must acquire/release leases across every operation exit path and coordinate this guard with actual connection lifecycle.

Implementation is in `vramd/plugins/integrations.py`, exported through `vramd.plugins`, with focused tests in `tests/test_plugin_integrations.py` and the implementation contract in `docs/TOOLBOX/TOOLBOX_ARCHITECTURE.md#6-integration-architecture`. User-run validation: `tests/test_plugin_integrations.py` — **13 passed in 0.12s**.

This slice does not persist Integration instances or selections, implement configuration schemas/overlays, bind credentials, create external connections, provide MCP/direct-API/built-in adapters, or launch plugin code. Sandbox enforcement remains a prerequisite to any production plugin process launch.

## Slice 14 implementation note — 2026-12-15

Slice 14 adds the application-owned `IntegrationConfigStore` in `vramd.plugins.integration_config`. It persists Integration instances and non-secret configuration, global Tool-to-Integration defaults, and per-chat selection overrides in a strict, bounded, atomically replaced `integrations.json` file. The store validates instance records and selections against the caller's current component catalog. Secret-like configuration keys are rejected; credential references may be stored, but secret values remain in the native credential store.

Removal prunes references to the removed instance and is coordinated with the usage tracker so a new operation cannot acquire a lease between the in-use check and removal. This is persistence/service logic only: no API/UI, plugin-defined config schema, field-level chat config merge, credential delivery, connection adapter, or plugin execution is added.

Superseded by the completed Slice 14 reconciliation immediately below. Permanent implementation record: `docs/TOOLBOX/TOOLBOX_IMPLEMENTATION.md#7-configuration-credentials-and-persistence`.


## Slice 14 reconciliation — 2026-12-15

Slice 14 is complete and user-validated. `vramd.plugins.integration_config.IntegrationConfigStore` persists Integration instance identity, enabled state, non-secret JSON configuration, global Tool-to-Integration defaults, and per-chat instance-selection overrides in an application-owned `integrations.json` store. The store uses bounded strict JSON, atomic writes, private POSIX permissions, and symlink/special-file checks. Instance and selection records are validated against the current enabled, dependency-ready component catalog. Secret-like configuration keys are rejected; opaque credential references are allowed, while secret values remain in the native credential store.

Removal prunes global and chat selections referencing the instance and is coordinated with the Slice 13 usage tracker to prevent new leases racing with removal. Removed instance references remain retired until explicitly recreated. Chat overrides affect instance selection only: field-level per-chat configuration-value overlays remain deferred. Plugin-defined configuration schemas, defaults, UI, migrations, credential delivery, API endpoints, connection adapters, and plugin execution are not part of this slice.

User-run validation on 2026-12-15: `tests/test_plugin_integration_config.py` — **20 passed in 0.11s**. The first run exposed a redundant `tmp_path` parent-directory creation in a test fixture; that test-only setup line was removed and the complete focused suite passed. No production implementation changes were required for the correction.

Slice 14 completes persistent Integration instance/configuration and global/chat selection storage. The broader Integration abstraction remains incomplete until plugin-defined configuration schemas, credential binding, connection lifecycle, and built-in/MCP/direct-API adapters are implemented.

## Slice 15 implementation note — 2026-12-15

Slice 15 adds optional `config_schema` declarations to Integration components in manifest v1. The schema contract uses JSON Schema Draft 2020-12 through the `jsonschema` library rather than a bespoke schema language. Existing manifests remain valid without a schema. Integration component schemas describe per-instance Integration configuration and remain distinct from Tool settings. Since 2026-12-18, Tool components may also declare a `config_schema` for ordinary per-plugin Tool settings; it uses the same Draft 2020-12 validation contract but is persisted through `PluginConfigStore`, not `IntegrationConfigStore`.

The application-side validator checks configuration values against the declared schema and reports JSON Pointer-like issue paths. JSON Schema defaults remain annotations and are not injected or persisted. Schema documents are bounded to 64 KiB, 10,000 schema nodes, and 32 nested schema levels. Remote `$ref`/`$dynamicRef` values are rejected, local references must resolve, and only the Draft 2020-12 dialect is accepted. The JSON Schema package is loaded lazily and declared in `requirements-plugins.txt`.

This slice does not yet connect schema validation to Slice 14 persistence operations, apply defaults, migrate existing configuration, build configuration UI/API, bind credentials, or establish Integration connections. User validation completed on 2026-12-15: `tests/test_plugin_config_schema.py tests/test_plugin_manifest.py` — **49 passed in 0.40s**. See `docs/TOOLBOX/TOOLBOX_ARCHITECTURE.md#6-integration-architecture`.


## Slice 15 reconciliation — 2026-12-15

Slice 15 is complete and user-validated. Integration manifest components may declare an optional `config_schema` using JSON Schema Draft 2020-12. Existing manifests without schemas remain valid; Tool components cannot declare Integration configuration schemas. Manifest parsing validates schema declarations, preserves valid schemas in normalized component metadata, rejects remote references, requires local references to resolve, and enforces schema size/node/depth limits. The `jsonschema` dependency is declared in `requirements-plugins.txt` and loaded lazily.

The reusable `validate_integration_config` API validates JSON-compatible non-secret configuration values against a declared schema and reports path-specific issues. JSON Schema defaults remain annotations and are not injected or persisted. The implementation and focused tests are in `vramd/plugins/config_schema.py` and `tests/test_plugin_config_schema.py`.

User-run validation on 2026-12-15: `tests/test_plugin_config_schema.py tests/test_plugin_manifest.py` — **49 passed in 0.40s**.

This completes the schema contract and standalone value validator only. Slice 14 persistence does not yet automatically validate stored configuration against the schema; defaults, schema/version migrations, configuration UI/API, per-chat configuration-value overlays, credential binding/delivery, and Integration connections/adapters remain outstanding.


## Slice 16 reconciliation — 2026-12-15

Slice 16 connects the Slice 15 JSON Schema contract to the Slice 14 Integration configuration lifecycle. The component catalog now exposes each Integration component's validated `config_schema`. `IntegrationConfigStore.put_instance` applies declared defaults explicitly to a copied configuration, validates the resulting value against the schema, rechecks the existing secret-key boundary, and only then persists it. Existing values are never overwritten by defaults. Default application is separate from validation and does not mutate caller-owned input.

`list_instances` validates stored configuration against the current component schema without writing changes. When a later schema change invalidates a stored value, the record is returned with `config_valid=False` and path-specific `config_issues`; the original persisted data is preserved. Invalid configurations cannot be newly selected, and a previously selected invalid instance resolves as unavailable with `configuration_invalid`. A caller can explicitly replace/fix the configuration through `put_instance`; no automatic migration or repair occurs.

Components without a schema retain the previous Slice 14 behavior. Secret-like keys remain prohibited, including in schema defaults; opaque credential references remain the only supported pointer to separately stored secrets. No UI/API, per-chat configuration-value overlays, schema migration/version pinning, credential delivery, connection adapters, or plugin execution is added.

Implementation: `vramd/plugins/components.py`, `vramd/plugins/config_schema.py`, and `vramd/plugins/integration_config.py`; focused coverage in `tests/test_plugin_integration_config.py` and `tests/test_plugin_config_schema.py`. See `docs/TOOLBOX/TOOLBOX_IMPLEMENTATION.md#7-configuration-credentials-and-persistence`. User-run validation on 2026-12-15: focused Integration configuration, schema, and component catalog suites — **51 passed in 0.38s**.

## Slice 17 implementation note — 2026-12-15

Slice 17 adds deterministic SHA-256 fingerprints for the Integration configuration schema associated with each schema-backed instance. Fingerprints are calculated from canonical JSON, persisted alongside the configuration, and compared during read/selection. A missing fingerprint on a legacy record or a changed fingerprint marks the configuration as requiring explicit migration even when its values still happen to validate. Reads remain non-destructive.

`IntegrationConfigStore.migrate_instance` performs an explicit migration. It can copy the existing values and apply current schema defaults, or accept a caller-supplied replacement configuration. The candidate must pass the current schema and existing secret-key boundary before the store is atomically updated. Migration is blocked while an active operation holds the instance. Failed migrations leave the original configuration untouched. No plugin code or automatic migration runs.

Implementation and focused tests are in `vramd/plugins/integration_config.py` and `tests/test_plugin_integration_config.py`; see `docs/TOOLBOX/TOOLBOX_ARCHITECTURE.md#13-configuration-credentials-and-persistence`. Superseded by the completed Slice 17 reconciliation immediately below. Permanent implementation record: `docs/TOOLBOX/TOOLBOX_IMPLEMENTATION.md#7-configuration-credentials-and-persistence`.


## Slice 17 reconciliation — 2026-12-15

Slice 17 is complete and user-validated. Schema-backed Integration instances now persist a deterministic SHA-256 fingerprint of the schema associated with their saved configuration. Legacy records without a fingerprint and records whose schema fingerprint has changed are marked as requiring explicit migration, even when their current values happen to validate. Reads do not rewrite stored data, and stale configurations cannot be selected.

`IntegrationConfigStore.migrate_instance` explicitly migrates one unused instance. It can apply current schema defaults to a copy of the existing values or accept a caller-reviewed replacement configuration. The candidate must satisfy the current schema and existing secret-key restrictions before atomic persistence. Migration is blocked while an active operation holds the instance; failed migrations leave the original record unchanged. No plugin-supplied migration code or automatic migration is run.

User-run validation on 2026-12-15: `tests/test_plugin_integration_config.py tests/test_plugin_config_schema.py tests/test_plugin_components.py` — **55 passed in 0.31s**. See `docs/TOOLBOX/TOOLBOX_ARCHITECTURE.md#13-configuration-credentials-and-persistence` for the focused contract and validation command.


### Slice 18: Integration credential binding and resolution

- Each Integration instance may persist up to 64 named opaque credential references alongside its non-secret configuration.
- References remain scoped to the owning Integration plugin. Binding and resolution verify ownership through the native `PluginCredentialStore`.
- Ordinary configuration replacement and explicit schema migration preserve bindings. Removing an Integration instance removes its bindings but does not delete the underlying credential.
- Resolution is allowed only for an enabled Integration with valid, current configuration. It produces a short-lived `ResolvedIntegrationCredentials` bundle with redacted representation, read-only access by binding name, mutable owned buffers that are overwritten on close, and an Integration usage lease held until close.
- Partial resolution failure clears already-copied buffers and releases the lease.
- **Important boundary:** this does not deliver secrets to plugin child processes. There is still no concrete sandbox-enforcing launcher or private credential-delivery transport. Never send secrets through ordinary JSON-RPC, environment variables, command-line arguments, or logs. Slice 19 defines the private binary-channel contract. A future sandbox/runtime slice must provide the actual OS-protected endpoint inside the enforced sandbox boundary.
- Slice 18 is complete and user-validated. Focused validation on 2026-12-15: `tests/test_plugin_integration_config.py tests/test_plugin_credentials.py` — **52 passed in 0.45s**. See `docs/TOOLBOX/TOOLBOX_ARCHITECTURE.md#13-configuration-credentials-and-persistence`.


### Slice 19: Private credential-delivery channel contract

- Credential material is delivered through a dedicated binary channel, never plugin stdio/JSON-RPC, command-line arguments, environment variables, ordinary files, or logs.
- Version 1 frames carry the owning plugin ID, Integration component ID, Integration instance ID, and up to 64 named raw credential values. Each value is capped at 2,500 bytes, each complete frame at 256 KiB, and delivery timeout at 30 seconds. Strict decoding rejects malformed identities, duplicate names, invalid lengths, truncation, and trailing data.
- The channel is process-scoped and bound to the exact plugin ID and child PID. It remains open for multiple deliveries during the child lifetime; the trusted host closes it on every process exit/cleanup path. A concrete adapter must synchronously serialize complete bounded frames without retaining mutable frame buffers, and make close idempotent.
- The delivery function verifies the channel's plugin/PID binding, consumes and zeroes the resolved credential bundle on every path, wipes temporary mutable frame buffers, and closes the channel on mismatch or delivery failure.
- **Not implemented:** no concrete OS pipe/socket/named-pipe endpoint or production sandbox launcher exists. The abstract interface and fake tests do not establish an OS security boundary or permit plugin execution. The future launcher must create a protected endpoint inaccessible to unrelated processes and bind it to the exact sandboxed child before credential delivery is enabled.
- Slice 19 implementation, design reconciliation, and user validation are complete. Focused validation on 2026-12-15: `tests/test_plugin_credential_channel.py tests/test_plugin_host.py tests/test_plugin_integration_config.py` — **64 passed in 0.50s**. See `docs/TOOLBOX/TOOLBOX_IMPLEMENTATION.md#7-configuration-credentials-and-persistence`. See `docs/TOOLBOX/TOOLBOX_IMPLEMENTATION.md#7-configuration-credentials-and-persistence`.


### Slice 20: Sandbox policy model and launcher handoff

- `vramd.plugins.sandbox_policy` defines immutable filesystem grants, network/process/environment/system/device/clipboard/desktop capabilities, and optional resource limits. Filesystem grants require absolute non-traversing roots and reject duplicate or overlapping roots.
- The restrictive baseline grants read-only access to the installed package and read/write access to the plugin's own data/private workspace. It does not grant application-workspace access by default; a component that needs it must receive a separate explicit read-only grant. Network, process execution, environment variables, system information, device access, clipboard, and desktop automation are denied.
- Per-plugin overrides use `None` to inherit the current global default; explicit false/empty values remain explicit. Removing an override restores inheritance.
- `PluginProcessHost` passes the complete resolved `SandboxPolicy` to `SandboxedPluginLauncher.launch(plugin_id, policy)`. When no policy is supplied, the host uses a deny-all policy. Invalid policy objects are rejected before launch.
- This is not enforcement. The policy model does not mount/open filesystem paths, constrain networking/processes, sanitize an OS process environment, or apply resource limits. A production backend must enforce every granted and denied capability before process creation and fail closed if any required control is unavailable.
- Global/per-plugin policy persistence and UI are not yet implemented. Manifest v1 also has no runtime entrypoint contract, so a launcher must not guess how to execute installed package contents.
- Slice 20 implementation, design reconciliation, and user validation are complete (39 focused tests passed). See `docs/TOOLBOX/TOOLBOX_ARCHITECTURE.md#9-plugin-process-and-sandbox-architecture`.


### Slice 21: Plugin runtime entrypoint contract

- Manifest v1 now accepts an optional top-level `runtime` object with `kind: "python"` and a package-relative `.py` entrypoint. Runtime metadata cannot specify an interpreter, arbitrary command, arguments, working directory, environment, or OS permissions.
- Runtime declarations are optional so declarative-only plugins remain valid; a plugin without one cannot be started as a process. Unknown runtime kinds are rejected.
- Package inspection verifies the entrypoint exists as a non-empty regular file in the inspected archive inventory. Existing archive safety checks reject symbolic links and unsafe paths.
- `vramd.plugins.runtime.resolve_plugin_launch_spec` uses an application-supplied absolute Python interpreter, validates the installed package root and each path component without following symlinks, and returns an immutable `-I -B` launch specification. It does not create a process or execute code.
- The future OS launcher must protect the installation tree against replacement between path resolution and process start, and independently enforce the complete Slice 20 sandbox policy. The launch spec is not proof of isolation.
- Additional runtimes require a separately designed contract. No production process launcher or Windows/Linux sandbox backend is implemented yet.
- Slice 21 implementation, design reconciliation, and user validation are complete (84 focused tests passed). See `docs/TOOLBOX/TOOLBOX_ARCHITECTURE.md#9-plugin-process-and-sandbox-architecture`.


### Slice 22: Platform sandbox enforcement design

- Drafted a concrete Windows/Linux enforcement architecture, now consolidated in `docs/TOOLBOX/TOOLBOX_ARCHITECTURE.md#9-plugin-process-and-sandbox-architecture`.
- Linux direction: Bubblewrap filesystem/mount and namespace isolation, seccomp syscall filtering, Landlock as an additional monotonic filesystem restriction, no-new-privileges, and resource limits only where the OS mechanism can actually enforce them. Runtime capability detection is mandatory; configured-but-unsupported controls fail launch.
- Windows direction: native AppContainer process creation using the security-capabilities startup attribute, explicit per-plugin filesystem ACLs, Job Object containment/limits, minimal environment and handle inheritance, and a named credential pipe ACLed to the exact AppContainer SID with client PID verification.
- Both platforms require a transactional pre-exec setup, independent verification of applied restrictions, descendant cleanup, and a process-bound private credential endpoint. No normal subprocess fallback is allowed.
- Acceptance tests must prove actual OS denials and process-tree cleanup; mocks and command-line inspection are insufficient.
- Slice 22 was a design draft, not an implementation. Slice 23 subsequently implemented and user-validated the Linux Bubblewrap/Landlock/seccomp backend; Windows enforcement remains unimplemented.

### Slice 23: Linux sandbox capability probe and enforcement primitives (implementation complete; WSL acceptance user-validated)

The following bullets preserve incremental implementation checkpoints and may describe earlier intermediate states. The later **Slice 23 reconciliation: Linux sandbox launch path user-validated** section at the end of this document is the authoritative final status and supersedes earlier pending/not-yet-integrated notes.

- Added `vramd/plugins/linux_sandbox.py` and exported `LinuxSandboxCapabilities`, `LinuxSandboxProbeError`, and `probe_linux_sandbox`.
- The probe validates a trusted Bubblewrap executable, executes a bounded namespace/mount smoke test using only `/usr/bin/true` (with `/usr` and the dynamic loader paths `/lib` plus optional `/lib64` mounted read-only), queries the Landlock ABI through the runtime syscall interface, checks that libseccomp can be loaded, and discovers cgroup v2 controllers.
- The readiness flag is deliberately strict: it requires Linux, Bubblewrap, a passing namespace test, Landlock ABI 1+, and loadable libseccomp.
- User-validated capability probe: `.venv/bin/python -m pytest tests/test_plugin_linux_sandbox.py -q` — 21 passed in 0.13s. The WSL probe reports Bubblewrap 0.11.1, `namespace_probe_passed=True`, Landlock ABI 7, loadable libseccomp, cgroup v2 controllers (`cpu`, `cpuset`, `io`, `memory`, `pids`), and no failure code. The initial `execvp /usr/bin/true` error was caused by missing dynamic-loader paths in the probe root; read-only `/lib` and optional `/lib64` mounts fixed the smoke test.
- The separate Landlock enforcement primitive in `vramd/plugins/landlock.py` applies runtime ABI-aware filesystem rulesets, opens grant roots through no-follow descriptor-relative traversal, sets `no_new_privs`, and restricts the calling process. A syscall-number mix-up was corrected: create-ruleset 444, add-rule 445, restrict-self 446.
- User-run validation on 2026-12-15: `.venv/bin/python -m pytest tests/test_plugin_landlock.py tests/test_plugin_linux_sandbox.py -q` — **33 passed in 0.52s**, including subprocess tests proving read-only access, write denial, unlisted-path denial, and scoped read/write grants.
- This validates the standalone Landlock primitive, not a complete sandbox. It is not connected to a plugin launcher. Seccomp application, filesystem namespace construction, resource limits, process supervision, private credential IPC, and integrated OS-denial/cleanup acceptance tests remain outstanding. No weaker fallback is permitted.


### Slice 23 implementation update: seccomp primitive (user-validated)

- Added `vramd/plugins/seccomp.py` using the system libseccomp library. The filter denies dangerous kernel interfaces including ptrace, mount/namespace changes, kernel module operations, BPF, key-management calls, userfaultfd, perf events, and io_uring.
- When `network_access` is false, socket and network syscalls are denied. When `process_execution` is false, fork/vfork/exec syscalls are denied, `clone3` returns ENOSYS to permit compatible thread-runtime fallback, and `clone` is denied unless `CLONE_THREAD` is set. Explicitly granted capabilities are not blocked by these policy-specific rules.
- Filter installation requires a single-threaded bootstrap, enables `no_new_privs`, requests libseccomp thread synchronization, and fails closed if setup or loading fails. The filter is default-allow with explicit capability denials; it is not a syscall allowlist and must be paired with the independently enforced Bubblewrap, Landlock, and resource boundaries.
- Added subprocess tests in `tests/test_plugin_seccomp.py` for denied network and process creation, permitted thread creation, and explicitly enabled network/process capabilities. User-run validation on 2026-12-15: `.venv/bin/python -m pytest tests/test_plugin_seccomp.py tests/test_plugin_landlock.py tests/test_plugin_linux_sandbox.py -q` — **38 passed in 0.93s**.
- This is not integrated into a process launcher and does not authorize plugin execution.


### Slice 23 reconciliation: seccomp user validation

The standalone seccomp enforcement primitive is now user-validated alongside the Landlock primitive and Linux capability probe. The focused combined test command completed with **38 passed in 0.93s**. The tests exercise actual subprocess denial of network and process creation, allow explicitly granted capabilities, and confirm ordinary thread creation still works under the process-creation restriction. Seccomp remains a standalone primitive, not integrated into a production plugin launcher. Bubblewrap filesystem namespace construction, resource limits, process supervision, private credential IPC, and integrated OS-denial/cleanup acceptance tests remain outstanding.


### Slice 23 implementation update: Bubblewrap credential descriptor transport (superseded)

- Extended `build_bubblewrap_command` with an optional credential descriptor. It emits Bubblewrap `--preserve-fd` only when the caller explicitly supplies a valid descriptor number (integer >= 3; booleans and non-integers rejected).
- The launch transaction must pass only the child socket endpoint using `subprocess.Popen(pass_fds=(child_fd,))`, close the parent's child-endpoint copy after successful spawn, and never pass the host endpoint. The host channel authenticates the child PID using kernel peer credentials before delivery.
- Added command-builder tests for explicit descriptor preservation and invalid descriptor rejection. User validation is pending.
- This remains argument construction only. It does not start Bubblewrap or bind descriptor lifecycle to process supervision.

### Slice 23 implementation update: Bubblewrap credential descriptor transport (superseded)

- Extended `build_bubblewrap_command` with an optional credential descriptor. It emits Bubblewrap `--preserve-fd` only when the caller explicitly supplies a valid descriptor number (integer >= 3; booleans and non-integers rejected).
- The launch transaction must pass only the child socket endpoint using `subprocess.Popen(pass_fds=(child_fd,))`, close the parent's child-endpoint copy after successful spawn, and never pass the host endpoint. The host channel authenticates the child PID using kernel peer credentials.
- User-run validation on 2026-12-15: `.venv/bin/python -m pytest tests/test_plugin_bubblewrap.py tests/test_plugin_unix_credential_channel.py -q` — **23 passed in 0.39s**.
- This remains argument construction only. It does not start Bubblewrap or bind descriptor lifecycle to process supervision.

### Slice 23 implementation update: Linux Unix credential socket-pair transport (awaiting validation)

- Added `vramd/plugins/unix_credential_channel.py` and exported the host transport plus plugin-side handshake/receive helpers.
- The host creates a private AF_UNIX stream socket pair. The child endpoint is inherited by the sandboxed command through subprocess.Popen(pass_fds=...), not exposed through a filesystem socket path.
- The plugin sends a first-message identity token. The host enables `SO_PASSCRED` and checks kernel-supplied `SCM_CREDENTIALS` for the sender PID and expected UID before allowing credential delivery. A caller may additionally pin the expected PID supplied by the launcher.
- Credential frames are length-prefixed, bounded to the existing frame maximum, serialized, sent synchronously, and temporary packet buffers are wiped. The plugin-side receiver enforces the same frame-size bound.
- Added real subprocess tests for successful peer authentication/delivery and rejection of wrong PID or plugin identity. User validation is pending.
- This is a transport primitive only. It is not yet integrated with Bubblewrap descriptor preservation, a concrete launcher, the process host's plugin PID identity, or the complete launch transaction. No plugin code can be started through it yet.

### Slice 23 implementation update: Linux Bubblewrap rlimits (awaiting validation)

- Bubblewrap command construction now emits `--rlimit-cpu` and `--rlimit-nofile` when `SandboxResourceLimits.cpu_seconds` and `open_files` are configured. These limits are applied before the trusted bootstrap and therefore before plugin code.
- `memory_bytes` and `process_count` remain fail-closed until delegated cgroup v2 enforcement is implemented. We intentionally do not map memory to `RLIMIT_AS` (virtual address space, not a reliable memory cap) or process count to `RLIMIT_NPROC` (per-UID rather than per-plugin).
- Builder tests cover both supported rlimits and explicit rejection of cgroup-dependent limits. User validation is pending.

### Slice 23 implementation update: trusted Linux sandbox bootstrap (awaiting validation)

- Added `vramd/plugins/sandbox_bootstrap.py` with `build_sandbox_bootstrap_argv`. The generated trusted Python `-I -B -c` bootstrap reconstructs the resolved sandbox policy, applies Landlock first and seccomp second, then announces the inherited private credential socket and executes the plugin entrypoint in-process using `runpy`. This avoids requiring a post-seccomp `execve` when process execution is denied.
- The bootstrap adds the read-only application package directory and trusted runtime roots to the Landlock policy, validates real absolute directory roots, and bounds the serialized policy payload.
- `build_bubblewrap_command` accepts the bootstrap argv only when its shape matches the trusted bootstrap contract, the application package is mounted read-only, the entrypoint matches the resolved launch spec, and the credential FD matches the descriptor inherited by the sandbox command.
- Seccomp network-denial rules still deny socket creation and network connection operations, but permit `recvfrom`/`sendmsg`/`recvmsg` for the one explicitly inherited private AF_UNIX credential descriptor. The eventual launcher must pass no other sockets or unexpected descriptors.
- Added bootstrap construction/source-compilation tests and a Bubblewrap integration test. User validation is pending.
- This remains a command/bootstrap composition step, not a production launcher. Descriptor lifecycle, actual Bubblewrap process startup, peer PID binding to the process connection, and cleanup remain outstanding.



### Slice 23 correction: Bubblewrap inherited descriptors and child PID

Bubblewrap 0.11.1 does not implement a --preserve-fd option. The earlier command-builder assumption was invalid and has been removed. The launcher inherits the private credential socket via subprocess.Popen(pass_fds=...); Bubblewrap forwards inherited descriptors to the command it executes. A separate pipe passed through --json-status-fd reports the sandbox command's host PID, which is then checked against SCM_CREDENTIALS. The Bubblewrap monitor PID remains the process-supervision handle and is deliberately distinct from the authenticated plugin PID. Real Bubblewrap acceptance tests are the required validation for this corrected path.

### Slice 23 WSL runtime mount correction

- The installed Bubblewrap 0.11.1 package does not provide `--preserve-fd`; this is now handled without requiring a newer Bubblewrap. The credential socket is inherited with `Popen(pass_fds=...)`, and `--json-status-fd` reports the sandbox command PID for kernel credential verification.
- Ubuntu/WSL uses merged-`/usr` aliases where `/lib` and `/lib64` are symlinks into `/usr`. Since mount roots must be real directories, the builder recreates only the exact conventional aliases inside the sandbox when those host symlinks resolve to `/usr/lib` and `/usr/lib64`. It does not bind symlink roots or expose additional host paths.
- The process-connection tests were updated to report the child PID through the inherited status descriptor. Real Bubblewrap acceptance tests must now verify the merged-`/usr` loader paths and complete handshake on WSL.

### Slice 23 implementation update: Bubblewrap filesystem view builder (user-validated)

- Added `vramd/plugins/bubblewrap.py` and exported `build_bubblewrap_command` / `BubblewrapError`.
- The builder creates an argument vector for a minimal Bubblewrap view: user/PID/IPC/UTS namespaces, an isolated network namespace unless network access is explicitly granted, minimal proc/dev/tmpfs, cleared environment, read-only trusted runtime and package roots, and policy-scoped writable plugin data/workspace plus explicit approved filesystem grants.
- It requires exact read-only package and read/write data/workspace grants; rejects symlinked or unavailable mount roots, file-level roots it cannot safely represent as directory mounts, overlapping runtime/grant roots, unmounted runtime executables, unapproved environment names, and a working directory outside mounted roots.
- The builder does not execute Bubblewrap, construct credential IPC, apply Landlock/seccomp, enforce resource limits, or launch plugin code. The eventual launcher must validate the executable with the capability probe and apply all remaining controls transactionally before plugin code executes.
- Added `tests/test_plugin_bubblewrap.py` for command layout and fail-closed validation. The overlapping-root case is tested at the `SandboxPolicy` boundary because invalid policies reject overlapping roots before reaching the builder. User-run validation on 2026-12-15: `.venv/bin/python -m pytest tests/test_plugin_bubblewrap.py -q` — **9 passed in 0.08s**.
- The command builder is now user-validated, but it is still not an executable launcher. Private credential IPC, resource limits, process supervision, integrated Landlock/seccomp application, and actual OS-denial/cleanup acceptance tests remain outstanding.


### Slice 23 reconciliation: Linux sandbox launch path user-validated

Slice 23's Linux sandbox launch path is implemented and its focused WSL acceptance checks are user-validated. The real Bubblewrap run completed with **25 passed in 2.19s**, including the trusted bootstrap, libseccomp SONAME fallback under Bubblewrap's cleared environment, Landlock filesystem denial, seccomp network/process denial, credential authentication, and process-tree cleanup after forced termination. The subsequent cgroup/launcher run completed with **26 passed in 1.31s**, covering delegated-controller validation, resource-limit application, empty-leaf cleanup, refusal to clean populated cgroups, cgroup.kill subtree termination, PID-preserving placement, and launcher fail-closed behavior.

The cgroup suite uses controlled fixtures. It does **not** establish that the current WSL environment exposes a writable delegated cgroup v2 subtree or prove memory/pids enforcement in a real delegated subtree. Keep this limitation explicit; do not claim real cgroup enforcement on WSL until that acceptance run is possible.

The resulting Linux launcher composes the application-owned registry resolver, Bubblewrap namespaces/filesystem view, trusted Landlock/seccomp bootstrap, PID-authenticated private Unix credential channel, JSON-RPC process connection, and optional delegated cgroup v2 resource scope. The launcher is not yet wired into application lifecycle management. Plugin execution must remain unavailable by default, with no unsandboxed fallback.

Application composition, disabled-by-default runtime configuration, per-plugin host ownership, API lifecycle routes, and deterministic API-shutdown cleanup are assigned to **Slice 24**, tracked in `TOOLBOX/TOOLBOX_IMPLEMENTATION.md#2-package-discovery-and-lifecycle`.


### Slice 24 reconciliation: application plugin runtime integration (user-validated)

Slice 24 connects the Slice 23 Linux sandbox launcher to application-owned lifecycle management.

- Added `PluginRuntimeService`, which owns one supervised process host per plugin, resolves launch contexts from the authoritative installed-plugin registry, applies the restrictive baseline package/data/workspace policy, serializes lifecycle and package mutation operations, and exposes sanitized status snapshots. If a failed process cannot be confirmed exited, restart and package mutation remain blocked.
- Application composition uses the configured Python interpreter, application package, runtime roots, plugin installation root, and private per-plugin data/workspace directories. The Linux Bubblewrap launcher is constructed only when runtime execution is explicitly enabled. Unsupported platforms, unavailable sandbox prerequisites, invalid configuration, or launcher initialization errors leave runtime unavailable. There is no unsandboxed subprocess fallback.
- Added disabled-by-default `[plugins]` configuration: `runtime_enabled = false`, data and workspace directory settings, and an optional explicitly configured delegated cgroup root. The application does not invent or enable cgroup delegation.
- Added narrow API operations for runtime overview, per-plugin status, start, and stop. Requests identify a registered plugin only; callers cannot supply commands, interpreter paths, environment variables, filesystem roots, or sandbox policy grants. Package update/uninstall are serialized against plugin start and refused while a process may still be alive.
- API shutdown stops plugin hosts after request admission closes and in-flight requests drain. The runtime service remains reusable if the API object is restarted.
- Corrected virtual-environment interpreter handling. The launch specification preserves the configured interpreter path (for example, `.venv/bin/python`) so Python retains `pyvenv.cfg` and venv `site-packages` semantics. The resolver verifies the executable target and rejects traversal/symlinked parent components; the launcher requires both the preserved interpreter path and its resolved target to be contained in approved runtime mounts.
- Added a real enabled-application acceptance test that constructs `PluginRuntimeService.from_application`, launches a registered plugin through Bubblewrap, completes the JSON-RPC initialization handshake, verifies the plugin sees the application's `sys.prefix`, and shuts it down cleanly.
- User-run focused validation on 2026-12-15: **56 passed in 2.76s** across the plugin runtime, Linux sandbox launcher, runtime service, and process host focused suites. The real enabled-mode acceptance test ran successfully on WSL. Earlier user-run API runtime selection and package-mutation tests completed with **15 passed**, and CLI config tests with **14 passed**.
- The Slice 23 real Bubblewrap acceptance results remain **25 passed**, including filesystem/network/process denials and process-tree cleanup. The focused cgroup/launcher suite remains **26 passed**, but uses controlled cgroup fixtures. A real writable delegated cgroup v2 subtree and actual kernel memory/pids enforcement on this WSL environment have not been demonstrated.

**Result:** Application-owned plugin process execution is implemented and can be explicitly enabled for development. It remains disabled by default. This completes the Slice 24 implementation scope; it does not complete the Toolbox UI, tool invocation/approval flow, or end-user plugin activation design.


### Slice 25 reconciliation: bounded plugin action invocation (user-validated)

Slice 25 adds the first application-owned action invocation path on top of the Slice 24 supervised runtime. It deliberately stops short of model/chat integration and approval handling.

- Manifest Tool actions may declare an optional `input_schema`, validated with the existing Draft 2020-12 JSON Schema validator and its local-reference, size, and depth restrictions. Omitted schemas normalize to an object accepting no properties, preserving manifest v1 compatibility.
- The host exposes only the fixed JSON-RPC `tools/call` method. Invocation identity is the installed `(plugin_id, component_id, action_id)` tuple, and the runtime resolves Tool/action declarations from the authoritative installed manifest. Callers cannot supply arbitrary RPC methods.
- The runtime validates arguments before dispatch and validates the exact success/failure response envelope before returning it. Plugin error text is replaced with safe application text. Arguments are limited to 256 KiB, results to 1 MiB, JSON nesting to 32 levels, and calls default to 30 seconds with a hard 120-second maximum.
- Calls are serialized against host calls and runtime lifecycle/package mutation. Plugins must already be running. Timeout stops the process and discards the connection; no in-band cancellation, automatic restart, or retry is introduced.
- Focused user validation on 2026-12-15: `.venv/bin/python -m pytest tests/test_plugin_manifest.py tests/test_plugin_host.py tests/test_plugin_runtime_service.py -q` completed with **98 passed in 0.94s**.

**Result:** The bounded application-level action invocation contract is implemented and user-validated. The remaining permission/approval policy, chat/model dispatch, Tool UI, Integration connection lifecycle, and end-to-end user-to-Tool-to-conversation flow remain separate work. The action invocation primitive does not itself grant permission or bypass the independent sandbox/resource-scope boundary.



### Slice 26 reconciliation: action authorization and scoped approvals (user-validated)

Slice 26 implements the application-owned authorization layer between the trusted application caller and the bounded Slice 25 runtime invocation primitive.

- Ordinary Tool actions require approval by default, including actions with no declared permission identifiers. Permission declarations remain opaque policy inputs, not grants. Automatic approval is application-controlled; plugins cannot self-designate an action as automatic. The default automatic-action allowlist is empty, pending explicit trusted registration of the web-search action.
- Approvals are bound to the exact installed plugin/component/action identity, execution scope, and normalized permission-declaration fingerprint. A changed declaration invalidates an existing remembered grant.
- Approve-once requests/tokens are bounded, expiring, and memory-only. Remembered approvals are persisted in a dedicated SQLite store and scoped to one chat or one configured agent. There is no global Always Allow.
- The API exposes chat-scoped review, approve-once, remember, and exact-action revocation operations. The chat must exist. Agent review remains unavailable until trusted agent identity/configuration exists.
- The trusted API invocation entrypoint checks authorization immediately before runtime dispatch. When approval is required, it returns a pending approval request without invoking the plugin. No unauthenticated model-facing dispatch endpoint was added.
- Sandbox and resource-scope enforcement remain independent; approval does not expand process, filesystem, network, or other sandbox permissions.
- A regression found during validation was fixed: chat/agent scope IDs use a separate bounded identifier validator, allowing UUIDs beginning with digits without weakening plugin/component/action identifiers.
- User validation on 2026-12-15: `tests/test_plugin_action_authorization.py` **14 passed**; `tests/test_api_server.py -k plugin` **17 passed, 173 deselected**; compileall completed without errors.

**Result:** Slice 26 is implemented and user-validated. The backend authorization and scoped-approval contract is in place; approval UI and model-driven invocation remain outstanding.

### Slice 27 reconciliation: global Tool availability and chat activation (user-validated)

Slice 27 implements the separate capability-availability layer. It does not replace or grant action authorization.

- Added `vramd/plugins/tool_availability.py` with persistent global Tool settings and per-conversation overrides.
- Availability defaults to disabled. A chat may deactivate a globally enabled Tool, but cannot activate a globally disabled Tool. Clearing a chat override restores the global setting.
- Effective Tool identity is resolved against the installed plugin registry and manifest. Unknown, uninstalled, broken, or non-Tool components fail closed.
- Availability state is tied to the installed plugin generation (`installed_at`), so uninstall/reinstall does not inherit the previous installation's enabled state or chat overrides.
- Added `GET /v1/plugins/tools` and `POST /v1/plugins/tools/availability`. Chat-scoped operations verify conversation existence.
- The API invocation entrypoint enforces effective Tool availability before Slice 26 authorization and runtime dispatch. Dependency-bearing Tools fail closed unless an application-owned Integration readiness provider confirms readiness.
- Availability and action approval remain independent gates. Agent availability, UI controls, model-driven invocation, and Integration lifecycle remain outstanding.
- User validation on 2026-12-15: `tests/test_plugin_tool_availability.py` **13 passed**; focused API availability/dispatch tests **3 passed, 190 deselected**; compileall completed without errors.

**Result:** Slice 27 is implemented and user-validated. Global availability and chat activation are persisted and enforced by the application-owned invocation entrypoint.

### Slice 28 reconciliation: persistent Tool activity events (user-validated)

Slice 28 adds the conversation-history persistence foundation for Tool activity. It does not yet connect event creation/update to a model-driven invocation orchestrator.

- Added conversation database schema version 11 and a conversation-owned `tool_events` table with cascading deletion and indexes for conversation ordering and request correlation.
- Added bounded create/update/list operations for Tool events. Arguments are limited to 256 KiB, results to 1 MiB, and errors to 16 KiB. JSON payloads reject invalid/non-finite values and oversized data.
- Lifecycle states are pending, awaiting approval, running, completed, failed, cancelled, and interrupted. Only valid forward transitions are accepted; terminal events cannot be reopened.
- `ConversationDatabase.get_conversation` returns ordered `tool_events` separately from messages. Existing message order and message APIs are unchanged.
- API startup recovery marks pending, awaiting-approval, and running events interrupted. No pending operation is resumed or re-executed.
- The migration is now idempotent when the Tool event table/indexes already exist, including older-schema recovery fixtures.
- Focused user validation on 2026-12-15: `tests/test_conversation_tool_events.py tests/test_conversation_database.py -q` **55 passed in 1.47s**; `tests/test_api_server.py -k "incomplete_tool_events_interrupted" -q` **1 passed, 193 deselected in 1.33s**; compileall completed without errors.

**Result:** Slice 28 is implemented and user-validated. The future invocation orchestrator must write lifecycle events around real Tool execution, and the WebUI must render those events with raw results collapsed by default.


### Slice 29 reconciliation: Tool invocation event orchestration (user-validated)

- `BetterVRAMdAPI.invoke_plugin_action` now creates a conversation-owned Tool event after the global/chat availability gate passes and before authorization/dispatch.
- Approval-required actions transition to `awaiting_approval` and return the event ID with the approval request. The plugin is not invoked.
- A trusted continuation must supply the same event ID, chat context, plugin/component/action identity, and exact original arguments. It may proceed after a one-time approval token or a remembered approval is supplied/available.
- The event transitions to `running` immediately before the runtime call, then to `completed` with the validated result or `failed` with a safe error record. Plugin-provided failure text is not copied into event history.
- Event creation and the transition to running are fail-closed: runtime dispatch does not occur if those writes fail. Availability rejection happens before event creation.
- Added focused tests for approval pause/continuation, successful and failed outcomes, continuation identity/argument binding, runtime exceptions, and event-creation failure.
- User validation on 2026-12-15: `tests/test_plugin_invocation_events.py` — **5 passed in 4.33s**; `tests/test_api_server.py -k "plugin_action_dispatch"` — **1 passed, 193 deselected in 1.32s**. The requested compileall command was not included in the reported results.
- This slice does not add model tool-call parsing, model-driven planning, a public dispatch route, or UI rendering.

**Result:** Slice 29 is implemented and user-validated. Trusted action dispatch now records its approval and execution lifecycle durably; model-driven invocation/orchestration and user-facing activity/approval UI remain outstanding.


### Slice 30 reconciliation: structured model Tool-call transport (user-validated)

- Added `InferenceToolCall` and bounded `InferenceResult.tool_calls` to the common inference contract. Calls require a bounded ID, constrained function name, and valid JSON-object arguments capped at 256 KiB and depth 32. Results accept at most 16 calls.
- Added trusted Tool-definition storage to scheduler requests, with bounded JSON size/count and chat-only admission. The manager forwards definitions to the backend for queued chat inference.
- The llama.cpp adapter sends supplied function definitions with `tool_choice: auto`, includes them in context-template estimation, parses non-streaming calls, and incrementally assembles streamed function names and JSON argument fragments.
- The owned llama.cpp worker must be launched with `--jinja`; without it, Qwen-style template tool instructions can be emitted as ordinary JSON text instead of native structured `tool_calls`. This launch prerequisite was restored after the operational Toolbox backtrack and is covered by `tests/test_llama_cpp_command.py`.
- Malformed, incomplete, oversized, unsupported, or unsolicited Tool calls are rejected. Backends using the common plain-text fallback fail closed when non-empty Tool definitions are supplied.
- Focused user validation on 2026-12-15: `tests/test_inference_tool_calls.py -q` — **7 passed in 0.18s**. The initial streaming-fragment regression was fixed by normalizing the assembled calls to the standard nested function structure before parsing.
- This slice does not assemble Tool definitions from the installed registry, expose them through public chat requests, execute model-returned calls, or add approval/activity UI. Structured model output remains untrusted and must be mapped and routed through the existing availability, authorization, and event-recording path by the next orchestration slice.

Tracked in `TOOLBOX/TOOLBOX_IMPLEMENTATION.md#6-chat-and-tool-integration`. Status: implemented and user-validated.

### Slice 31 reconciliation: trusted model Tool catalog (user-validated)

- Added `vramd.plugins.model_tool_catalog` to build a per-chat catalog from read-only installed-plugin discovery records and the existing application-owned Tool availability service.
- Only entries with discovery status `installed`, a matching validated manifest identity, Tool components that pass the global/chat availability and dependency-readiness gate, and valid declared actions are included. Broken/unregistered plugins, unavailable Tools, Integration components, and malformed entries are omitted.
- Each action receives an ephemeral opaque `tool_<random>` function name. The catalog privately maps that exact name to the installed `(plugin_id, component_id, action_id)` tuple. Model names are never parsed as identities; names absent from the current snapshot do not resolve.
- Model-facing definitions use only manifest action descriptions and validated `input_schema` values. The catalog is bounded to the scheduler's 128-definition limit and follows deterministic installed-plugin/component/action ordering apart from intentionally random function names.
- Availability is checked during catalog creation and must be checked again by the existing trusted invocation entrypoint before dispatch. This catalog does not authorize or execute actions.
- Focused user validation on 2026-12-15: `tests/test_plugin_model_tool_catalog.py -q` — **6 passed in 0.69s**. The compileall command was not included in the reported result.
- This slice does not wire the catalog into public chat requests, execute returned calls, implement the model/tool multi-turn loop, start plugin runtimes, or add approval/activity UI. Catalog entries are definitions and temporary identity mappings only; they grant no authority.

Tracked in `TOOLBOX/TOOLBOX_IMPLEMENTATION.md#6-chat-and-tool-integration`. Status: implemented and user-validated.

### Slice 32 reconciliation: chat-turn Tool catalog delivery (user-validated)

- Scheduler-backed persistent chat requests now build a fresh model Tool catalog from authoritative installed-plugin discovery and the effective global/chat availability service. Only the trusted application path supplies definitions; HTTP clients cannot provide or override them.
- The private catalog snapshot, including its opaque function-name-to-action mapping, is retained in a bounded application-owned map keyed by scheduler request ID. It is registered before the worker can claim the request and remains available after completion, cancellation, or failure for subsequent trusted orchestration.
- Ordinary and streaming retries rebuild the catalog for the original conversation. An explicit empty catalog replaces stale definitions, including when a prior installation or availability state no longer exposes any Tools.
- Non-chat, demo, direct synchronous, and unscoped chat requests receive no Tool definitions. Structured model Tool calls are preserved through the terminal streaming response but are not resolved or executed here.
- User validation on 2026-12-15: `tests/test_plugin_chat_tool_delivery.py -q` — **2 passed in 0.44s**. The directly affected API retry tests had already passed: **5 passed, 189 deselected**. Compile checks and the broader structured Tool-call transport suite were not included in this latest validation report.
- Slice 33 must resolve returned function names only against the exact request-owned catalog snapshot, then route calls through `BetterVRAMdAPI.invoke_plugin_action` so availability, authorization, and durable event recording are rechecked.

**Result:** Slice 32 is implemented and user-validated for its focused catalog-delivery and retry cases. No model-returned Tool call is executed by this slice.

### Slice 33 reconciliation: trusted model Tool-call dispatch (user-validated)

- Added a one-pass dispatcher that retrieves the exact private catalog and persistent chat context by scheduler request ID. Missing, evicted, or foreign request context fails closed.
- The complete batch is checked before any side effect: bounded call count, unique call IDs, object/JSON arguments, argument size, and exact function-name membership in the originating catalog. Unknown names reject the entire batch.
- The dispatcher derives plugin/component/action identity only from the private catalog binding and constructs chat execution context only from the private conversation snapshot.
- Resolved calls execute sequentially through `BetterVRAMdAPI.invoke_plugin_action`, which rechecks current Tool availability and authorization and records durable Tool events with scheduler request correlation.
- Approval-required outcomes preserve the approval request and event ID and stop later calls in the batch. Runtime exceptions are logged internally and exposed only as safe generic errors.
- Scheduler-backed chat SSE completion now includes per-call `tool_results` alongside the original model `tool_calls`. This is not yet a multi-turn Tool loop.
- Added focused tests in `tests/test_plugin_model_tool_dispatch.py` for ordered trusted resolution, all-before-any validation, approval stop behavior, duplicate call rejection, and missing-snapshot failure.
- Slice 33 implementation: commit `3b8450e`; focused tests: commit `5ab9ff1`.
- User validation on 2026-12-15: `tests/test_plugin_model_tool_dispatch.py -q` — **5 passed in 0.52s**; `tests/test_plugin_invocation_events.py -q` — **5 passed in 0.81s**. Compileall was not reported.

**Result:** Slice 33 is implemented and user-validated. Slice 34 implements the bounded chat Tool loop and is user-validated: four focused suites, **19 passed in 5.15s** on 2026-12-15. Compileall was not reported. Approval-gated action continuation and UI activity/approval surfaces remain for later slices.

### Slice 34 reconciliation: iterative chat Tool loop (user-validated)

- Added a bounded orchestration loop to scheduler-backed persistent chat streaming. Each model Tool-call batch is dispatched using the exact scheduler request ID and its private catalog snapshot; the resulting assistant Tool-call message and ordered Tool-result messages are sent to a new inference request.
- Each follow-up request receives a fresh Tool catalog built from current installed-plugin availability and a new private request/catalog/context snapshot registered before worker execution. Retry follow-ups are linked to the original persistent user message.
- Streams follow-up text and reasoning through the same outer SSE response. The terminal event reports ordered Tool rounds, Tool results, Tool calls, and aggregated token usage.
- Approval-required outcomes pause immediately and return the approval request and durable event ID. Failed Tool outcomes are returned to the model as bounded safe Tool messages. Invalid batches, disconnects, and transfer/round limits stop further inference; Tool actions are never automatically retried.
- Bounds: 4 Tool rounds, 32 total calls, 1 MiB aggregate call-argument payload, 256 KiB per Tool outcome, and 1 MiB aggregate outcome payload. Oversized outcomes are replaced with an omission marker.
- Added tests/test_plugin_chat_tool_loop.py for one-round completion, multiple rounds with fresh request/catalog IDs, failed Tool results, approval pause, disconnect handling, round limit, and oversized result handling.
- Implementation commits: e896699, 9cf4d75, 8c8d47a, a4b653b, 5bac9db, fd9317e, f105d52, e8ffcdb; focused tests: 58ed6e0, 1e0b2ee, 4c61ed9.
- User validation on 2026-12-15: `tests/test_plugin_chat_tool_loop.py tests/test_plugin_model_tool_dispatch.py tests/test_plugin_chat_tool_delivery.py tests/test_plugin_invocation_events.py -q` — **19 passed in 5.15s**. Compileall was not reported.

**Result:** Slice 34 is implemented and user-validated. The model-to-Tool-to-model loop is bounded and approval pauses execution. Slice 35 will implement explicit Allow once/Remember/Deny continuation for the exact pending Tool event; model-loop resumption and WebUI approval/activity surfaces remain separate work.


### Slice 35 plan: approval-gated Tool continuation

Slice 35 will connect explicit user decisions to the durable `awaiting_approval` Tool event. The API will accept only the approval request ID, event ID, and decision; action identity and arguments must be derived from the event. It will verify request/event pairing before consuming or remembering approval, then execute Allow once or Remember through the existing trusted invocation path, or cancel the event on Deny. Availability is rechecked and decisions are single-use. The model loop remains paused after action completion; model-response resumption and WebUI approval/activity rendering are explicit later work. Plan: `TOOLBOX/TOOLBOX_IMPLEMENTATION.md#6-chat-and-tool-integration`.


### Slice 35 reconciliation: approval-gated Tool continuation (user-validated)

- Added event-bound approval identity. Pending approvals and one-time tokens now include the exact durable Tool event ID as well as action identity, chat scope, and permission fingerprint.
- Added atomic context-bound Allow once, Remember, and Deny authorization operations. Mismatched event IDs are rejected without consuming the pending approval.
- Added `POST /v1/plugins/approvals/resolve`. The client provides only approval request ID, Tool event ID, and decision; action identity and arguments are resolved from the durable event.
- Allow once and Remember recheck current Tool availability and invoke the same event through the existing trusted invocation path. Deny transitions the event from `awaiting_approval` to `cancelled` without invoking runtime.
- Added exact Tool event lookup in the conversation database and focused tests in `tests/test_plugin_approval_resolution.py`.
- Implementation commits: `9e6a6d5`, `06ad036`, `6416b10`, `8c76a06`, `d34b8a8`, `6569e8e`, `e84bd46`, `d96a5b7`; focused tests: `e0c8bf5`, `4ebcbe4`, `2cec196`, `4c0ac5b`, `e43b12b`.
- User validation on 2026-12-15: approval-resolution and action-authorization suites — **24 passed in 1.00s**; plugin API tests — **21 passed, 174 deselected in 11.46s**. The chat-scoped revoke UUID validation regression was fixed in commit `a3111080` by using the existing scope-identifier validator.

**Result:** Slice 35 is implemented and user-validated. The model loop remains paused after approval; Slice 36 implements trusted continuation and streamed model resumption. WebUI approval/activity rendering remains separate work.

### Slice 36 plan: resume chat after Tool approval

Slice 36 captures the exact server-owned loop state when a Tool call pauses for approval. Allow once or Remember will resolve the exact durable Tool event and return an opaque, single-use continuation handle. A dedicated streaming continuation endpoint will claim that handle, append the approved Tool result to the original assistant Tool-call protocol message, build a fresh Tool catalog/request snapshot, and resume the same bounded turn. Deny never resumes. Continuation state is bounded and expiring in memory; process restart invalidates it rather than reconstructing executable state from client input. Full plan: `TOOLBOX/TOOLBOX_IMPLEMENTATION.md#6-chat-and-tool-integration`.


### Inference Tool-protocol status correction (2026-12-16)

The earlier temporary Qwen-specific prompt/parser adapter was rolled back after it caused normal-chat regressions. That rollback was not completion of model-driven Tool interaction. Slice 38 now establishes a separate model-family-independent inference adapter contract and a capability-gated production adapter for the llama.cpp OpenAI-compatible structured Tool-call path. This remains an inference-protocol increment, not yet the complete application Tool loop.

The original source audit found that `vramd/inference/tool_protocols.py` contained dormant Qwen2.5-Coder prompt/parser helpers. The user ran a repository-wide `rg` reference audit excluding that file; the only matches were historical documentation references, with no source or test consumers. The helper file was therefore deleted. The live llama.cpp path selects `OpenAIChatCompletionsAdapter` from an explicit backend/protocol/active-template capability record. Do not restore the filename-based Qwen detection or text-envelope parser. Real-model/backend acceptance remains outstanding.

The Slice 38 implementation and validation record is maintained in `TOOLBOX/TOOLBOX_IMPLEMENTATION.md#6-chat-and-tool-integration`. The later application-loop connection remains a separate slice.

See “Reference implementation review — 2026-12-16” below for the original comparison and revised design implications.


- 2026-12-16: Clarified that Tool calling is model-agnostic: Qwen2.5-Coder was only the initial test model; any model with compatible Tool-use training/configuration can use Tools when its backend protocol is supported and the Tools are installed, globally available, dependency-ready, and explicitly enabled for the chat/agent context.

- 2026-12-16: Slice 38 focused validation now passes: `tests/test_tool_protocol_adapters.py` 19/19, `tests/test_llama_cpp_chat.py` 43/43, and `tests/test_inference_tool_calls.py` 15/15. The repository-wide reference audit found no source or test consumers of the dormant Qwen helper, which was deleted. The ordinary no-Tool chat regression is included in the 43/43 llama.cpp result. Real-model/backend acceptance remains outstanding. See the Slice 38 implementation record for commit-level detail.

### Slice 39 reconciliation: application Tool orchestration (user-validated, 2026-12-16)

- Connected the scheduler-owned chat Tool definitions through `VRAMdManager.execute_next` to the backend generation options. The manager forwards a detached copy only for chat requests with Tools; ordinary chat receives no Tool option. Backend capability checks remain authoritative.
- The application Tool loop is validated end-to-end with deterministic structured fake-model responses and the actual installed mock Tool runtime, including Linux Bubblewrap sandbox and JSON-RPC host. User validation: `tests/test_plugin_chat_tool_loop_integration.py` **7 passed in 20.39s**; manager/delivery regressions **10 passed**.
- Integrated scenarios cover Echo success, controlled failure, Allow once and continuation resume, Deny/cancellation, single-use continuation replay rejection, no-Tool chat, same-round multi-call execution, and separate multi-round execution with ordered correlated history and durable events. Non-VRAM Tools leave model residency unchanged.
- Existing focused suites were audited for dispatch fail-closed behavior, catalogue boundaries, limits/disconnect, continuation scope/expiry/concurrency/replay, durable-event restart recovery, and authorization/revocation. See `TOOLBOX/TOOLBOX_IMPLEMENTATION.md#6-chat-and-tool-integration` for the detailed test inventory and commit history.
- **Not implemented:** application-owned VRAM/resource acquisition and release coordination. No VRAM-intensive Tool is supported by this reconciliation; plugins must never control model Sleep/Wake directly. This remains a prerequisite for future VRAM-requiring Tools.
- **Next:** Toolbox WebUI design and implementation (Manage, Settings, Mock-test, new/existing chat Tool selection/configuration, activity and approval UX). CLI integration remains deferred until the WebUI workflow is implemented and user-validated. Real-model/backend compatibility remains separately outstanding.

**Result:** Slice 39's application orchestration objective is complete and user-validated within the stated non-VRAM scope. Proceed to the Toolbox WebUI layer without implying real-model compatibility or VRAM-resource coordination is complete.

## Toolbox WebUI implementation reconciliation — 2026-12-16

Slice 40 originally established the Toolbox navigation shell with Manage, Settings and a dedicated Mock-test destination. Slice 41 removed the obsolete metadata-only descriptor catalog. Slice 102 later retired the dedicated Mock-test destination and its diagnostic-only backend path; the harmless runtime package remains only as an automated test fixture.

Slice 42 connected the chat Tools selector to the installed Tool inventory and existing conversation-scoped availability API. It supports unsaved New Chat deactivation overrides and saved-chat selection. User validation: `tests/test_toolbox_navigation.js` **5/5 passed**. The user observed the installed Test Tool in the selector; this is expected because the selector reflects the real installed inventory, not a hardcoded sample.

Slice 43 replaces the Toolbox Manage placeholder with the registered-plugin inventory, validated package installation/update/uninstall flows, application-owned runtime status and Start/Stop controls. Unregistered plugin directories are reported but never adopted automatically. Focused user validation pending. Plan: `TOOLBOX/TOOLBOX_DESIGN.md#3-manage-page`.

Toolbox Settings owns global Tool availability and plugin-level defaults, independently from per-chat selection. The former Mock-test workflow has been retired; test-only mock packages remain isolated under `tests/fixtures`.


## Slice implementation reconciliation (2026-12-16)

- **Slice 43 validated:** Toolbox Manage lists registered plugin installations, runtime state, and supports validated package install/update, runtime start/stop, and uninstall with explicit retain/delete data choice. User validation: `tests/test_toolbox_navigation.js` **6/6 passed**; JavaScript syntax check passed.
- **Slice 44 validated:** Toolbox Settings exposes global availability for installed Tool components, distinct from per-chat activation and separate from Tool-specific configuration. User validation: `tests/test_toolbox_navigation.js` **7/7 passed**; JavaScript syntax check passed.
- **Slices 45–46 implemented historically, then retired in Slice 102:** the standalone direct-action runner and its hidden event/approval scope were removed, including the availability bypass. Normal model-driven invocation and approval resumes now enforce current global/chat Tool availability. The harmless mock runtime remains under `tests/fixtures/mock_test_tool` for automated integration coverage.
- **Slice 47 resolved:** the user identified the cause as Bubblewrap being launched from a WebSocket-bound thread whose lifetime ended when the WebSocket closed. The launcher was moved to the main application process. This decouples sandbox process ownership from WebSocket transport lifetime; the investigation is closed and is not an outstanding risk.

**Slice 48 implemented:** Chat Configure → Tools lists remembered approvals for the active saved chat and supports exact chat-scoped revocation. The unsaved-chat state is limited to this review/revocation panel; it does not restrict Tool selection or use. The former internal Mock-test approval scope was excluded at the time and was removed in Slice 102.

**Slice 49 implemented:** Reworded the unsaved-chat approval-review state to explicitly say that Tool use does not require a saved conversation and that saving is needed only to review or revoke remembered approvals. Added regression coverage for pre-save Tool inventory and selection. The initial test run found a malformed source-layout regex in that new test; corrected without changing application behavior (commit `e262c42e`). See `TOOLBOX/TOOLBOX_DESIGN.md#8-chat-tools-and-configuration-experience`.

**Slice 50 implemented:** Fixed the first-turn dispatch boundary exposed by real-model acceptance. The initial streamed request and Tool-loop context now retain the automatically created conversation scope even when the user has not selected any prior-message/history context. Explicit history-context selection is optional and cannot gate model Tool dispatch or durable event recording. Added a deterministic fake-model + real mock-runtime round-trip regression for a brand-new conversation with no history-context IDs. See `TOOLBOX/TOOLBOX_IMPLEMENTATION.md#6-chat-and-tool-integration`. Real Qwen acceptance is still pending user retest.

**Historical next-step note:** Slice 50 validation and real-model/backend compatibility were tracked separately. The dedicated Mock-test acceptance/UI work was retired in Slice 102; normal model-driven Tool use continues to use the ordinary chat-scoped availability and authorization path.


### Slice 51 reconciliation: shared Tool orchestration and GPU-free Demo Model (implementation validation pending)

- The built-in Demo Model now emits genuine `InferenceToolCall` objects from the request's actual Tool catalogue. It derives required argument values from the function schema, supports deterministic same-round multi-call, multi-round, and controlled-failure scenarios, and generates its follow-up response from returned Tool-result messages.
- Demo requests use synthetic request IDs and the same stream registration, private catalogue/context snapshots, model Tool dispatcher, durable Tool-event lifecycle, and iterative chat Tool loop as real queued requests. The Demo path never submits inference to VRAMDManager and never loads, wakes, or sleeps a registered model.
- The Demo Tool catalogue is built for persistent chats even when queue workers are disabled. Demo initial and follow-up requests use the shared stream boundary rather than bypassing orchestration.
- Added manager model-turn leases. A lease is acquired before the first queued inference can be claimed, keeps the active model awake while the application executes Tools and submits follow-up inference, and is released when the outer streamed turn ends. Normal idle Sleep resumes after release.
- Corrected the follow-up submission callback parameter name so the shared stream boundary can invoke custom follow-up submitters using its documented `on_progress` keyword.
- Added concise application-boundary logs for structured Tool-call results and dispatch, so the real-model path can be located precisely if backend parsing succeeds but application orchestration still does not.
- Added `tests/test_demo_model_tools.py`, a manager residency-lease regression, and an integration regression that drives the Demo Model through the installed mock Tool runtime and checks the durable event without submitting any GPU model request.
- No new security gates or sandbox-policy changes are introduced in this slice. Security-hardening work is deferred until the functional Tool workflow is proven.
- Implementation commits: `dbd7f8f`, `2670735`, `0aab1d8`, `5354081`, `610f8af`, `20dc34a`, `00c95ec`, `22ca3a1`, `83845a5`, `5e3bff8`, `41f127d`, `8054123`, `b370770`, `37fcffe`, `384c04d`, `3ae6801`. Focused user validation pending.

**Result:** Slice 51 implementation is committed. The Demo Model is intended to provide a GPU-free application-level Tool test path; user test results are still required before marking it validated. Real-model/backend acceptance remains separate.


### Slice 52 reconciliation: HTTP chat-stream end-to-end coverage

- Added an endpoint-level regression that submits a persistent streamed chat request through `/v1/chat/completions` using the GPU-free Demo Model and installed mock Tool runtime.
- The integration fixture now uses a real temporary `AttachmentStore` bound to its conversation database, so persistent-turn admission follows the same contract as the WebUI.
- The regression checks Demo request admission, structured Tool dispatch, Tool-result handoff, final streamed answer, durable completed Tool event, and absence of inference-manager/GPU lifecycle requests.
- This closes the gap between direct orchestration-method tests and the actual HTTP request handler. Real Qwen/backend structured-call behavior remains unvalidated until a real-model test.
- Slice document: `TOOLBOX/TOOLBOX_IMPLEMENTATION.md#6-chat-and-tool-integration`. Focused validation pending.

- Slice 52 endpoint-test follow-up: the first real HTTP Demo Tool round-trip exposed an `UnboundLocalError` because `priority` was initialized only in the queued-worker branch but referenced by the Demo Tool-loop callback. Priority is now initialized and validated before the Demo/queued execution split; the endpoint regression supplies a non-default priority (`2`). Focused validation remains pending.

**Slice 53 reconciliation: persistent turn request linking across Tool rounds**

- Fixed the HTTP stream handler so a persistent user-message claim is linked to the first inference request only. Tool follow-up inference requests remain part of the same application-owned turn and no longer attempt to consume the already-linked claim a second time.
- The Slice 52 endpoint regression exposed this after the first structured Tool call successfully reached the shared Tool loop: the follow-up Demo request invoked the same request-start callback, which attempted to link the original user-message claim again and raised `ConversationNotFoundError`.
- This was a turn/request association bug, not a Tool schema, Demo dispatch, or Tool-result parsing failure.
- Slice document: `TOOLBOX/TOOLBOX_IMPLEMENTATION.md#6-chat-and-tool-integration`. User validation pending.

**Slice 54 reconciliation: Demo request ID assertion**

- Corrected the Slice 52 HTTP endpoint regression to match the actual synthetic Demo request-ID format. Demo request IDs are integer IDs in a reserved high range (for example, `1000000003`), not strings prefixed with `demo-`.
- The preceding endpoint run passed the final streamed Tool-round-trip answer and failed only this overly specific assertion. The test now verifies a submitted request event with a numeric ID in the Demo-reserved range, while also checking that the inference manager received no requests and performed no Sleep operations.
- Slice document: `TOOLBOX/TOOLBOX_IMPLEMENTATION.md#6-chat-and-tool-integration`. Focused validation pending.

**Slice 55: Demo functional dispatch without chat security gates**

- The user reported that the real WebUI Demo chat emitted a structured Tool call but ended with no final answer. The handler logs showed the Tool batch reached application dispatch, while the UI did not complete the round-trip.
- Demo requests now receive a private `functional_test_mode` request-context marker, including when there is no persisted conversation context. This prevents the Demo functional path from depending on saved-chat state merely to dispatch a Tool.
- Demo dispatch retains request/catalogue identity checks and full call/argument structural validation, then invokes the already-running installed Tool through the application plugin runtime directly. It bypasses chat availability rechecks, approval policy, saved-conversation lookup, and durable Tool-event storage during this functional test pass.
- The normal model-driven chat path is unchanged and continues to use the existing authorization/approval/durable-event path. Security work is deferred rather than removed from the product design.
- Demo still exercises structured interception, runtime execution, Tool-result handoff, follow-up inference, and final answer streaming. It remains GPU-free and does not change model residency. The plugin itself must already be running.
- Added a focused dispatch regression proving that Demo can invoke the runtime without a saved conversation or approval flow. Slice document: `TOOLBOX/TOOLBOX_IMPLEMENTATION.md#6-chat-and-tool-integration`.
- Commits: `a1e8a10` (Demo dispatch path), `57e9cc2` and `b496e1a` (dispatch regression), `034dd02` (Slice 55 documentation). Focused test validation pending.
- Slice 55 validation reconciliation: the HTTP Demo endpoint regression's old assertion that one durable Tool event must be stored was stale. Demo functional-test mode explicitly bypasses durable event storage, so the test now asserts an empty durable event list while still requiring a completed model/tool/model round-trip and no manager/Sleep activity. Test correction: `0e88ece`; Slice 55 doc reconciliation: `29bb0e3`. Focused rerun pending.


**Slice 55 validation:** On 2026-12-16 the user confirmed the real WebUI Demo path now completes structured Tool dispatch, runtime execution, Tool-result handoff, and follow-up answer streaming. The observed API log reached structured dispatch and the UI displayed the Tool result plus the model-generated follow-up. No GPU model request or Sleep occurred. The HTTP regression was reconciled to the intended Demo contract: no durable Tool events and no remembered-approval prerequisite (commit `7e6ac2c`). Focused pytest rerun remains pending.

**Slice 56: New-chat first-turn Tool discovery integration regression**

- Added an HTTP-level regression that mirrors the WebUI New Chat sequence: fetch the installed Tool inventory without a conversation ID, confirm a globally enabled and dependency-ready Tool is available for default selection, create a conversation only when starting the first message, and submit that first message without history-context IDs or pre-existing chat approval state.
- The regression verifies the Demo model completes the Tool round-trip, while no VRAMDManager inference request, Sleep operation, or durable Demo Tool event is created.
- The existing browser test covers local pre-conversation deselection overrides; this integration test covers the backend inventory-to-first-turn path.
- Implementation/test commit: `7c5b3b3`; Demo endpoint assertion reconciliation: `7e6ac2c`.
- Focused user validation pending. See `TOOLBOX/TOOLBOX_IMPLEMENTATION.md#6-chat-and-tool-integration`.

**Slice 56 validation:** User reported the new-chat integration test passed, while the existing Demo endpoint test still failed on its old durable-event assertion. Inspection found that stale assertion remained at the endpoint test's final lines despite the earlier attempted replacement. Commit b31db08 corrects the exact assertion to expect no durable Demo Tool events. The new-chat integration test passed; browser navigation tests passed. Focused rerun of the corrected endpoint test is pending.

**Slice 57: Live chat Tool activity presentation (initial implementation committed)**

- The shared model/Tool orchestration loop now emits transient request-scoped SSE activity events for each structured Tool call: `running` before dispatch, followed by `completed`, `failed`, or `awaiting_approval`.
- Activity IDs combine the originating request ID and Tool-call ID, keeping repeated calls and multiple rounds distinct.
- The displayed action name is taken from the trusted request-catalogue definition. Model-provided arguments and assistant prose are not used to invent the activity identity.
- The SSE parser forwards activity separately from token content. The WebUI inserts a separate activity card, updates it in place, and provides expandable result/error details. The assistant follow-up remains its own message.
- Demo functional mode remains transient and GPU-free. This presentation does not add durable Demo Tool events, saved approval state, manager inference requests, or Sleep operations.
- When a normal-model activity has a durable Tool-event ID, the live card is replaced by the existing durable card after the response, preserving approval controls without duplicates. Demo has no durable ID, so its transient activity card remains.
- Regression coverage now checks the SSE parser, static WebUI wiring, and Demo HTTP endpoint event ordering/result payload.
- Implementation commits: `074e50a`, `d0d38d4`, `93b6bc4`, `990266b`, with follow-up test/style/docs commits on the same branch.
- Focused validation by the user is pending. See `TOOLBOX/TOOLBOX_IMPLEMENTATION.md#6-chat-and-tool-integration`.


### Slice 58 reconciliation: chat composer picker dismissal

- The chat composer Tools and Library popovers now close when focus leaves their respective picker. Focus moving between controls inside a picker does not close it.
- An outside pointer press also closes either picker, including when the clicked page area is not focusable. This prevents either panel from lingering over the message input.
- The behavior is limited to the chat composer pickers; Tool availability, Library attachment semantics, and Toolbox workflows are unchanged.
- Added a focused regression in `tests/test_toolbox_navigation.js`. User validation: **12/12 passed**; the user confirmed the corrected interaction works, including retaining the picker during internal checkbox selection. Slice 58 is complete.
- Slice record: `TOOLBOX/TOOLBOX_IMPLEMENTATION.md#6-chat-and-tool-integration`.


### Slice 58 follow-up: preserve picker during internal selection

- Browser validation found that activating a checkbox inside a composer picker can produce a `focusout` event with a null `relatedTarget`. Treating null as outside focus prematurely closed the panel.
- The focus handler now closes only when focus is explicitly transferred to an element outside the picker. Null related targets are ignored; the outside-pointer handler remains responsible for pointer dismissal.
- This preserves checkbox and other internal selection interactions while retaining dismissal on genuine focus departure.
- User validation complete: `node --test tests/test_toolbox_navigation.js` **12/12 passed**, with visual confirmation that internal checkbox selection keeps the picker open and outside interaction dismisses it.



### Slice 60 reconciliation: approval pauses and resumes the same model turn

- Approval is a pause inside the model's logical turn, not a completed or incomplete assistant response. The initial stream now marks this state as `paused`, and the WebUI presents the request as waiting for Tool approval rather than telling the user the model ended without an answer.
- The user may allow once, deny, or choose the remembered/always-allow decision for the chat. Each decision resolves the Tool call and returns its terminal outcome to the preserved model continuation.
- The continuation reconstruction now accepts completed, failed, and cancelled Tool events. It sends a successful result for completion, or a bounded error/status payload for failure or denial, then submits the follow-up inference so the model decides what to do next.
- Approval preflight failures and invocation exceptions are converted into safe failed Tool outcomes and resume the model instead of leaving the turn stranded. Denial no longer discards the continuation.
- The WebUI no longer exits early on Deny. It resumes the same model turn after every approval decision and can return to waiting if the resumed model requests another approval.
- Added a focused browser-source regression for paused status, terminal outcome handoff, and denial continuation.
- Implementation commits: `5977fb9`, `7980571`, `bddca44`, `cfe962c`, `a30f870`, `ffaf655`, `e29ca65`.
- Focused automated validation and real-model acceptance are pending. The next acceptance must cover Allow once, Deny, Always, Tool failure, and a model follow-up after each outcome.


### Slice 61: preserve the awake model lease across approval and complete New Chat Tool round-trips

- Corrected the approval pause lifecycle to match the agreed logical-turn contract: a real model remains awake from its initial structured Tool call, through Tool execution and the user's approval wait, and through all resumed model/Tool rounds. The model may Sleep only after the logical turn completes or is otherwise terminated.
- A paused continuation now records ownership of the existing model-turn lease. The initial SSE request transfers that lease to the continuation instead of releasing it during the approval wait. The resumed continuation stream adopts the inherited lease without incrementing the lease count, and releases it after the turn completes. Repeated approval pauses transfer the same lease again.
- The inherited lease is honored even if the Tool catalogue changes while approval is pending. Demo Model continuations explicitly carry no model lease.
- Fixed normal queued New Chat Tool dispatch: the shared Tool loop now always receives the regular-model follow-up submission callback. Previously it was supplied only for retries and approval continuations, so a new chat could execute a Tool but never send its result back to the model.
- Added regression coverage for real-model versus Demo continuation lease metadata and browser-source checks for lease transfer/release and unconditional normal-model follow-up submission.
- Implementation commits: `d71617c`, `5e3bfdd`, `2a05379`, `4e22dc1`, `3a8ef7e`.

**Acceptance:** Focused automated tests and real-model verification are pending. The real-model test must confirm the worker remains awake while the approval card is waiting, Allow executes the Tool and submits a follow-up request containing the Tool result, the model produces its own final answer, and normal Sleep occurs only after that final answer. Also verify Deny and repeated approval pauses.




### Slice 62: diagnose continuation rejection

- Real-model verification of Slice 61 exposed an HTTP 400 on `POST /v1/chat/continuations/stream` after the approval-resolution endpoint returned HTTP 200. Approval and Tool execution completed, but the model-resume request was rejected before inference. Slice 61's real-model acceptance remains open.
- Added diagnostics for continuation-dispatch validation and API request rejections. Logs report the request method, path, status, code, payload key names, safe field types/lengths, scheduler-worker availability, and conversation presence. The chat UI surfaces the API error message.
- Added regression coverage for the exact continuation request shape and visible rejection details.
- The model-turn lease remains owned by the paused logical turn throughout approval and continuation. No extra lease timer, post-approval deadline, or automatic lease expiry is added. The resumed stream adopts the same lease; normal logical-turn completion releases it.
- Implementation commits for continuation diagnostics: `fc187a5`, `26841d6`, `db359b5`, `ea6dcf6`, `451f9fe`. The lease-expiry commits are intentionally not part of the accepted design and their behavior has been removed.

**Acceptance:** Focused automated validation and real-model verification are pending. First identify why the continuation request returned HTTP 400. Then verify Allow → Tool result → same-model follow-up → final answer → Sleep, with the model remaining awake for the entire approval pause and continuation.


### Slice 63 reconciliation: restore approval continuation and remove expiry timers

- Fixed the HTTP 400 during real-model continuation restoration. The initial request stores an unset thinking preference as `thinking: None`; continuation restoration now omits that unset value before running the normal generation-option validator. Explicit invalid client values remain rejected.
- Removed the five-minute continuation-store TTL and the separate five-minute approval-to-continuation binding expiry. A paused approval remains resumable until claimed, explicitly discarded/replaced, or the API process exits. No approval wait deadline or model-lease expiry is introduced.
- Continuation setup now releases the inherited model-turn lease if setup fails after claiming the snapshot but before the resumed stream starts. Once streaming starts, the stream's normal finalization releases the lease after completion or incomplete/failure; an approval pause transfers ownership onward.
- Added tests for saved `thinking: None` restoration and non-expiring, single-use, conversation-scoped continuation handles.
- Slice document: `TOOLBOX/TOOLBOX_IMPLEMENTATION.md#6-chat-and-tool-integration`. Focused validation and real-model acceptance are pending.
- Implementation commits: `de7f0b6`, `19a0669`, `54cf633`, `aa7be41`, `cbafb16`, `1dc0424`, `6a8871b`.

### Slice 64 reconciliation: preserve one assistant turn and continue after Tool process exit

- Fixed duplicate assistant history caused by persisting an intermediate structured Tool-call request as an empty/incomplete assistant answer. Scheduler persistence now skips results containing structured Tool calls or finish_reason=tool_calls; the final continuation request is the persisted assistant answer for the user turn.
- Removed the application-defined Tool action deadline from runtime-service and process-host action invocation. Tool RPC waits without a deadline and checks child-process liveness while waiting. A plugin process killed with SIGKILL is surfaced as a process/RPC failure even if an inherited stdout pipe delays EOF.
- Process/RPC failure is converted by the runtime into a failed Tool outcome. The model Tool loop returns that outcome as a role=tool message and submits follow-up inference instead of treating the plugin crash as an inference failure.
- Fixed a lease-transfer edge case: an approval pause transfers the model-turn lease only if its continuation snapshot was stored and bound successfully. If preservation fails, the stream ends incomplete/rejected and the normal finalizer releases the lease.
- Added regressions for intermediate Tool-call persistence, unbounded action RPC and SIGKILL detection, failed Tool-result handoff/follow-up, and continuation-storage failure cleanup.
- Slice document: TOOLBOX/TOOLBOX_IMPLEMENTATION.md#6-chat-and-tool-integration. Focused automated validation and real-model acceptance are pending.
- Implementation commits: 1f9d21f, 3312c33, b0bec39, 0ec0319, 03716ad, 6ca5741, e0e3a3a, f4a65cc, bcc92ba, 8644995, d53742b, 53cfb2f, fc9ef26, e2b8eb2, 049985a, 0823d83, 419a1bc.

**Status:** Implementation committed. User validation pending.

### Slice 65 reconciliation: begin Worker-owned turn boundary investigation

- Started the architecture addendum incrementally rather than attempting the complete refactor in one slice.
- Inspected the current Manager, Scheduler, Worker process/IPC, llama.cpp backend, API-server Tool loop, and Worker IPC documentation.
- Confirmed the current Manager executes each inference request through the backend; Scheduler queues individual inference requests; the model-owning Worker process currently receives individual `chat_completion` commands; and the API server owns Tool dispatch, approval continuation, and follow-up inference orchestration.
- This is an actual mismatch with the agreed Worker-owned logical-turn architecture. Existing implementation is not treated as satisfying the target merely because it exists.
- The repository contains Python Worker process/IPC management but not the native C++ command-dispatch source described by the IPC documentation. That native source/build integration must be located and inspected before implementing a complete-turn command.
- No production code changed and no tests were run in this investigation slice.
- Slice log: `TOOLBOX/TOOLBOX_ARCHITECTURE.md#11-worker-owned-model-turn`.
- Resume point: locate/inspect the native llama.cpp worker command dispatcher, then finalize the minimal logical-turn command/request contract before implementing it.


### Slice 66 reconciliation: native llama.cpp Worker IPC inspected

- Located the model-owning native Worker in the separate `napolonia/llama.cpp` repository, branch `bettervramd-vmm`.
- Inspected native IPC dispatcher, server startup, chat route integration, task queue, CMake build integration, and VMM architecture/status docs.
- Confirmed `tools/server/CMakeLists.txt` compiles `server-ipc.cpp` into `llama-server-impl`, linked into `llama-server`.
- Current native IPC supports individual `chat_completion` calls with correlated chunk events and one terminal response. It has no logical model-turn command or correlated Tool-result resume command.
- Native IPC receives ordinary commands on independent dispatcher threads, and Python IPC client supports multiplexed correlated requests. This gives a possible basis for a pending logical-turn command plus a separate result-delivery command, but no wait/resume state machine currently exists.
- Managed IPC mode explicitly rejects llama.cpp server Tools/MCP. This matches the target where betterVRAMd Toolbox remains the separate Tool executor; the Worker needs a Tool request/result relay, not native plugin execution.
- The backend currently starts llama.cpp with `--sleep-idle-seconds -1`, leaving idle Sleep policy to betterVRAMd rather than native autonomous idle Sleep.
- No production code changed and no tests/builds were run.
- Slice log: `TOOLBOX/TOOLBOX_ARCHITECTURE.md#11-worker-owned-model-turn`.
- Resume point: Slice 67 should define the logical-turn command/event contract and correlated Tool-result/approval resume command before implementation.


### Slice 67 reconciliation: define Worker logical-turn IPC contract

- Defined the long-running `model_turn` command and distinct IPC request, logical `turn_id`, and per-invocation `tool_call_id` correlation.
- Defined typed turn events for text/reasoning deltas, Worker status, and complete structured Tool calls.
- Defined the separate `tool_result` command with completed, denied, and failed outcomes. The Worker owns Tool-message insertion and inference continuation; the application relays events, handles approval/Toolbox execution, and returns outcomes only.
- Multiple Tool calls in one model response are independently correlated; the Worker resumes after all outcomes for that emitted batch arrive. Results may arrive independently.
- The original `model_turn` request has one terminal response only after final model completion. Approval and Tool execution waits do not finish the turn.
- Cancellation remains tied to the original IPC request ID. Worker cancellation/shutdown wakes pending Tool-result waits. No new timeout, expiry, or approval deadline is introduced.
- Slice log: `TOOLBOX/TOOLBOX_ARCHITECTURE.md#11-worker-owned-model-turn`. Contract only; no production code or tests changed.
- Resume point: implement the native IPC pending-turn state and result-delivery foundation in Slice 68.

### Slice 68 reconciliation: native IPC pending-turn foundation

- Added native pending-turn state keyed by logical turn ID and associated with the original IPC request ID.
- Added registration of unique Tool-call IDs, batch waiting, ordered result collection, and explicit turn cleanup.
- Added the `tool_result` IPC command with completed, denied, and failed outcomes. It acknowledges accepted outcomes independently and rejects malformed, unknown, and duplicate results.
- Cancellation of the originating request and Worker stop/shutdown wake pending Tool-result waits. No new timeout or expiry behavior was introduced.
- Added native IPC tests for reverse-order result arrival, waiting for the whole batch, result ordering, unknown/duplicate rejection, denial retention, cancellation wake, and shutdown wake.
- This is not yet a complete logical-turn path: no `model_turn` dispatcher currently creates/uses the state, emits turn events, or performs inference continuation. Existing `chat_completion` and Python/API orchestration remain unchanged.
- Native build and focused test execution are pending user validation.
- Slice log: `TOOLBOX/TOOLBOX_ARCHITECTURE.md#11-worker-owned-model-turn`.
- Resume point: connect this state to a native `model_turn` dispatcher and correlated event stream in Slice 69.


### Slice 69 reconciliation: native model-turn route integration investigated

- User rebuilt the native `test-server-ipc` target and confirmed **1/1 test passed** (3.43 seconds), validating Slice 68's pending-turn foundation and `tool_result` transport.
- Inspected the native chat route, task queue, HTTP response stream, and IPC dispatcher. The native `post_chat_completions` route can be invoked internally for each inference round while the IPC dispatcher retains and updates the logical conversation.
- Confirmed that native route streaming is OpenAI SSE, with Tool-call deltas potentially fragmented across chunks. A native accumulator must reconstruct complete Tool-call batches before registration/emission.
- The IPC reader's independent command dispatch allows `tool_result` to be received while the original `model_turn` command waits.
- No production code changed in Slice 69. The next implementation step is Slice 70: a native SSE-to-turn-event accumulator and focused parser tests, followed by integration into the Worker-owned `model_turn` loop.
- Slice log: `TOOLBOX/TOOLBOX_ARCHITECTURE.md#11-worker-owned-model-turn`.


### Slice 70 reconciliation: native chat SSE accumulator implemented

- Added a native SSE accumulator that reconstructs fragmented OpenAI-compatible chat-completion stream frames.
- Added ordered reasoning/text delta events, complete Tool-call batch reconstruction by Tool-call index, JSON-object argument parsing, and round-completion events.
- Added focused tests for fragmented SSE transport, CRLF/LF handling, Tool-call name/argument reassembly, event ordering, and malformed Tool arguments.
- Added the new parser source/header to the native server implementation CMake target.
- Native build and focused test execution are pending user validation. This parser is not yet connected to a `model_turn` dispatcher; no inference-turn ownership behavior is claimed complete.
- Slice log: `TOOLBOX/TOOLBOX_ARCHITECTURE.md#11-worker-owned-model-turn`.


### Slice 71 reconciliation: native Worker-owned model-turn dispatcher implemented

- Added the native `model_turn` IPC command, invoking llama.cpp's existing chat-completion route internally for each inference round.
- Native Worker streams correlated text/reasoning/status/Tool-call turn events with per-turn sequence numbers.
- Complete Tool-call batches are registered before emission. The Worker waits for correlated Tool outcomes, appends the assistant Tool-call and Tool result messages itself, and continues inference in the same logical turn.
- The original IPC request receives one terminal response only after a final non-Tool round.
- Added native IPC tests for text-only completion and Tool-result continuation.
- Build and focused test execution remain pending user validation. Slice 70's SSE accumulator is exercised by the same native test target and also remains unverified until that run passes.
- The Python IPC client/backend and application transport have not yet been connected to `model_turn`; the previous API Tool loop remains active until subsequent slices complete that migration.
- Slice log: `TOOLBOX/TOOLBOX_ARCHITECTURE.md#11-worker-owned-model-turn`.


### Slice 71 reconciliation: native Worker-owned model-turn dispatcher validated

- User configured and built the native `test-server-ipc` target successfully and confirmed **1/1 test passed** (2.93 seconds).
- This run validates the Slice 70 SSE accumulator and Slice 71 native `model_turn` dispatcher tests, including Tool-result continuation.
- The native Worker side is verified; the Python IPC/backend and application transport were still outstanding at the start of Slice 72.
- Slice log: `TOOLBOX/TOOLBOX_ARCHITECTURE.md#11-worker-owned-model-turn`.

### Slice 72 reconciliation: Python model-turn IPC transport

- Added typed `turn_event` dispatch correlated to the long-running `model_turn` IPC request.
- Added indefinite-wait `request_model_turn` and independent `send_tool_result` methods, plus backend wrappers. Neither operation has a client-side deadline.
- Added focused socket-pair tests for concurrent Tool-result delivery and turn-event correlation.
- User validation is pending. The API approval/Toolbox event handler and Scheduler integration are not connected by this slice.
- Slice log: `TOOLBOX/TOOLBOX_ARCHITECTURE.md#11-worker-owned-model-turn`.


### Slice 72 reconciliation: Python Worker model-turn IPC transport validated

- User ran the focused Worker IPC tests: **34 passed** across `tests/test_worker_turn_ipc.py` and `tests/test_worker_ipc.py`.
- Python compileall for `vramd/worker/ipc.py` and `vramd/inference/llama_cpp.py` completed successfully.
- The Python transport now supports a long-running correlated `model_turn`, typed Worker turn events, and independent `tool_result` requests. Both turn and Tool-result waits have no client-side deadline.
- This validates transport only. API approval/Toolbox event handling and Scheduler ownership are not yet migrated.
- Slice log: `TOOLBOX/TOOLBOX_ARCHITECTURE.md#11-worker-owned-model-turn`.


### Slice 73 reconciliation: API approval and Worker-turn handoff investigated

- Verified that the current API `_run_chat_tool_loop()` owns iterative inference, Tool protocol message insertion, and Manager follow-up submissions.
- Verified that approval currently pauses by storing a continuation snapshot, returning a paused response, resolving approval through `/v1/plugins/approvals/resolve`, and starting a separate `/v1/chat/continuations/stream` request.
- This existing two-request approval flow cannot be reused unchanged: the native Worker logical turn must remain pending and receive the approved/denied/failed result through `tool_result`, without a new inference request.
- Next slice should implement a focused live-turn registry mapping approval/event identity to the still-running Worker turn and pending Tool call. API must remain a transport/Toolbox bridge, not own model-message insertion or inference continuation.
- No production code changed and no tests run in this investigation slice.
- Slice log: `TOOLBOX/TOOLBOX_ARCHITECTURE.md#11-worker-owned-model-turn`.


### Slice 74 reconciliation: live Worker-turn approval handoff primitive

- Added `LiveWorkerTurnRegistry` in `vramd/worker/turn_registry.py`. It maps a live native turn to its originating request and maps exact approval/event identities to pending Worker Tool-call IDs.
- Approval outcomes can be delivered as completed/denied/failed `tool_result` payloads to the original turn. Concurrent duplicate resolution is prevented; failed IPC submission restores the mapping for retry; turn cleanup removes its approval mappings.
- `BetterVRAMdAPI` now owns the registry instance. Chat stream registration and approval-resolution integration are deliberately deferred to Slice 75.
- Added focused tests in `tests/test_worker_turn_registry.py`; user validation is pending.
- No inference continuation or Tool protocol message construction was added to Python. No timeouts, limits, or security behavior added.
- Slice log: `TOOLBOX/TOOLBOX_ARCHITECTURE.md#11-worker-owned-model-turn`.


### Slice 74 reconciliation: live Worker-turn approval handoff validated

- User pulled the latest branch and ran `tests/test_worker_turn_registry.py`: **8 passed**.
- The registry primitive is validated. It maps approval/event identity to the original native turn and delivers completed/denied/failed outcomes through the independent `tool_result` IPC callback.
- The registry is still not connected to chat stream registration or `resolve_plugin_approval()`; the legacy API-owned Tool loop remains active.
- Slice log: `TOOLBOX/TOOLBOX_ARCHITECTURE.md#11-worker-owned-model-turn`.

### Slice 75 reconciliation: verify the native Worker-turn integration seam

- Confirmed the live chat route still submits ordinary Scheduler requests, and Manager's worker execution calls `backend.generate_messages()`. The existing `LlamaCppBackend.run_model_turn()` method is not called by Manager or Scheduler.
- Directly invoking the backend from the HTTP handler would bypass Scheduler queue ordering and Manager-owned Worker lifecycle, so that is not an acceptable integration.
- Confirmed the IPC turn-event callback runs synchronously on the IPC reader thread. It must enqueue events and return; Toolbox dispatch and `tool_result` submission must run on a separate consumer to avoid blocking the reader before its acknowledgement can be received.
- Confirmed the current browser approval handler expects a continuation handle. Native Worker approvals need a distinct response state indicating that the result was delivered to the still-running original turn; no second inference request should be started.
- No production code or tests changed in this investigation slice.
- Slice log: `TOOLBOX/TOOLBOX_ARCHITECTURE.md#11-worker-owned-model-turn`.
- Resume point: Slice 76 implements the minimal Scheduler/Manager request-kind seam for native logical turns, before connecting the API Tool-event and approval bridge.


### Slice 76 reconciliation: Scheduler/Manager native model-turn execution seam

- Added an explicit `native_model_turn` request kind to `InferenceRequest`. Scheduler validates that native turns are chat requests and creates a distinct logical `turn_id` while retaining the ordinary Scheduler request ID and queue ordering.
- Manager now dispatches marked requests through the active backend's `run_model_turn()` after the normal queued claim, model preparation, generation admission, cancellation setup, and lifecycle ownership.
- The Worker payload contains the Scheduler-owned structured message snapshot, Tool definitions, logical turn ID, and generation settings. The native terminal assistant message is adapted to the existing `InferenceResult` and the normal Scheduler completion/cleanup path.
- Native text/reasoning deltas and status events are adapted to the existing Manager callbacks. Tool-call event dispatch and approval delivery remain the next API bridge slice; this seam does not yet activate native turns from chat API requests.
- Ordinary chat requests continue through `generate_messages()`; prompt requests continue through `generate()`.
- Added focused Scheduler validation and Manager dispatch tests in `tests/test_scheduler_thinking.py` and `tests/test_manager_parallel_inference.py`.
- User validation is pending. No new timeout, deadline, limit, or security behavior added.
- Slice log: `TOOLBOX/TOOLBOX_ARCHITECTURE.md#11-worker-owned-model-turn`.
- Resume point: Slice 77 connects the API chat stream to this Scheduler request kind, consumes Worker Tool-call events on a separate event consumer, and registers the live turn/approval mappings without blocking the IPC reader thread.


### Slice 77A reconciliation: non-blocking Worker turn-event transport

- Added an optional typed Worker-turn event callback to Manager execution.
- Manager forwards the original typed event to that callback while retaining the existing text/reasoning/status adapters.
- API queue workers pass a transport-only callback that enqueues a detached event snapshot to the request's stream queue. The IPC reader callback does not invoke Toolbox actions or approval code.
- The streamed request consumer forwards queued typed events on the `worker_turn_event` channel. This establishes the separate-consumer boundary required by the Addendum.
- Native chat activation and Tool-call dispatch/approval/result delivery are intentionally not enabled in this phase; doing so before the consumer is connected would leave a Worker waiting for a Tool result.
- Focused Manager regression test covers Tool-call event delivery to the separate consumer callback.
- Slice 77A is a transport sub-step, not completion of Slice 77 or the Addendum.

### Slice 77B-1 reconciliation: register the original live Worker turn

The API queue worker now registers each native Worker turn before run_model_turn begins, capturing the backend's independent submit_tool_result operation. The original request stream unregisters the turn after completion or termination. This establishes the destination required for approval outcomes without moving inference continuation into the API. Tool-call dispatch and approval-result delivery remain the next integration step; native chat activation remains off until that bridge is complete.

### Slice 77B-2 reconciliation: immediate Toolbox result delivery

- Extended the live Worker-turn registry with direct delivery for non-approval Tool outcomes, correlated by the originating Scheduler request, Worker turn, and Tool-call ID.
- Completed and failed Toolbox results can now be sent through the registered independent `tool_result` callback without involving approval state or creating a second inference request.
- Added focused tests for completed/failed delivery and rejection of mismatched or missing live-turn identities.
- This is the result-delivery primitive only. API native Tool-call dispatch, approval presentation/resolution, and native chat activation remain outstanding.
- Slice log: `TOOLBOX/TOOLBOX_ARCHITECTURE.md#11-worker-owned-model-turn`.

### Slice 77B-3 reconciliation: API stream-consumer Toolbox dispatch

- The queued stream consumer now recognizes native Worker `tool_call` events and dispatches each call through the request-scoped Tool catalog and existing Toolbox invocation path.
- Immediate completed/failed outcomes are serialized and delivered to the exact registered Worker turn through the independent `tool_result` channel. The IPC reader callback remains enqueue-only.
- Approval-required outcomes are correlated in the live-turn registry and emitted as `tool_activity` events carrying the approval request. The client approval presentation/resolution bridge remains a follow-up; native chat activation remains disabled.
- Added API tests for immediate result delivery and pending-approval registration.
- Slice log: `TOOLBOX/TOOLBOX_ARCHITECTURE.md#11-worker-owned-model-turn`.

### Slice 77B-4 reconciliation: approval decision to live Worker turn

- Approval correlation distinguishes the Scheduler request identity from the approval-request identity returned to the client. The live registry keys pending approvals by approval request ID plus Tool event ID while retaining the originating Worker request/turn mapping.
- The existing approval-resolution API forwards completed, denied, and failed outcomes to the matching live Worker turn through the independent Tool-result channel. Legacy approvals without a live Worker mapping retain their existing continuation response behavior.
- The native approval registration test resolves using a deliberately different approval ID and verifies delivery to the original Worker turn.
- Slice log: `TOOLBOX/TOOLBOX_ARCHITECTURE.md#11-worker-owned-model-turn`.

### Slice 77C: live Worker approval presentation and resume

- Native Worker Tool-call activity carries its argument object to the WebUI so the user can review the requested operation before deciding.
- The WebUI renders Allow once, Always allow in this chat, and Deny controls directly in the active assistant turn when a native Worker approval event arrives.
- Approval resolution reports `worker_turn_resumed` when the result is delivered to the original live Worker turn. The WebUI keeps the original stream in place and shows that the model is continuing, instead of opening a second continuation stream.
- The approval-resolution finalizer returns the resolved response rather than recursively calling itself.
- Focused tests cover live approval result delivery and the WebUI's native approval presentation path.
- Slice log: `TOOLBOX/TOOLBOX_ARCHITECTURE.md#11-worker-owned-model-turn`.

### Slice 78A: activate native Worker turns for Tool-enabled chats

- Queued chat submissions with a non-empty, request-scoped Tool catalog set `native_model_turn=True`, selecting the Worker-owned logical-turn path.
- The selection is made before either ordinary queued submission or retry submission, so retries with a fresh Tool catalog follow the same ownership boundary.
- Chats without active Tool definitions do not opt into native model turns.
- A focused delivery test verifies that the admitted Tool catalog and native-turn selection reach the Scheduler submission together.
- Slice log: `TOOLBOX/TOOLBOX_ARCHITECTURE.md#11-worker-owned-model-turn`.

---

## Consolidated slice reconciliation — 2026-12-18

The numbered slice documents were reviewed against this master design, the Worker architecture addendum, and Section E live results. The master checklist above is the current status authority. Key corrections from the review:

- Slices 01–25 establish the package, registry, plugin runtime, Linux sandbox, Integration configuration/credential contracts, and bounded action invocation. Their implementation decisions and qualifications are reflected in the foundation and security sections above. The real delegated-cgroup v2 WSL acceptance gap remains open.
- Slices 26–39 implement action authorization, scoped approvals, global/chat availability, durable Tool events, structured model calls, trusted dispatch, and the initial application-owned model/Tool loop. Slice 39's mock-model/runtime acceptance was user-validated; later Worker-owned architecture supersedes the earlier API-owned continuation implementation for persistent real-model chats.
- Slices 40–49 implement the Toolbox and chat UX: Manage, Settings, per-chat selection, Tool activity/approval, remembered-approval review/revocation, and picker behavior. Slice 42's earlier pending-validation label is superseded by later user validation. Slice 47's plugin SIGKILL investigation was resolved by moving Bubblewrap launch ownership to the main application process, independent of WebSocket lifetime.
- Slices 50–64 correct first-turn New Chat dispatch, Demo-model HTTP integration, Tool activity, approval continuation, and one-assistant-turn persistence. The Demo model remains a deterministic no-GPU test path. The dedicated Mock-test page and direct invocation bypass from Slices 45–46 were retired in Slice 102; only the test fixture remains.
- Slices 65–99 are consolidated in the P6 architecture addendum. Worker-owned logical turns, native Tool-result handoff, client approval relay, Scheduler dispatch/completion, Sleep/Wake ownership, failure cleanup, and live Tool activity are implemented and user-validated. Section E's revised Phases 0–10 are complete; the real native Worker path is accepted for the tested models/scenarios. The optional combined automated native Worker-to-Toolbox regression is not a live-acceptance prerequisite.
- Slices 100–102 complete the global Auto-start preference, manager-owned startup orchestration, and retirement of the Mock-test product surface. Auto-start was user-verified in WSL; focused Mock-test retirement/integration checks passed.

All 109 numbered implementation slice records have now been reconciled and retired. The final Integration configuration, schema migration, credential, sandbox policy/enforcement, and resolved process-lifecycle details are consolidated in the permanent Toolbox Architecture and Implementation documents. References formerly pointing to numbered slice files have been redirected to permanent sections. The architecture addendum's former slice references point to the permanent Worker-owned architecture section.

## Post-acceptance Toolbox improvements backlog

The live-model native Tool-call acceptance campaign is complete. The following items were identified during actual application use and are follow-up product/UI work, not missing acceptance coverage. Implement them one at a time, keeping this section as the scope checklist.

### 1. Chat Tool selector
**Status: implementation committed, targeted WebUI suite validated (69/69 passed), and runtime behavior confirmed by user.**
- Replaced each checkbox with a compact on/off switch in both Chat → Tool button → Tool list and the chat configuration Tool summary.
- Kept per-chat availability and persistence separate from global Tool availability and plugin runtime state.
- A Tool is shown OFF while its plugin is not running. If the Tool is globally enabled and dependency-ready, switching it on opens the app's custom confirmation popup to start the plugin globally and enable the Tool in the current chat. Confirming starts the plugin and persists this Tool as ON for the current chat (or clears the new-chat OFF override); Cancel changes nothing.
- Tools disabled globally or blocked by missing dependencies remain disabled and do not offer a start prompt.
- Chat Tool refresh now reads the plugin runtime snapshot as well as Tool availability. Regression coverage checks the custom confirmation, global start route, runtime-aware OFF state, and preserved per-chat update path.
- Original commits: `4f23dcb` (renderer), `bd1f849` (switch styling), `beec9c4` (regression test). Follow-up implementation commit recorded below.
- Follow-up commits: `99bf1fe` (runtime-aware switch and custom start confirmation), `fc8b0f5` (initial OFF-after-start behavior), and the follow-up correction below.
- Automated targeted validation passed after the follow-up correction: `node --check vramd/web/app.js` and `node --test tests/test_webui_chat_interactions.js` (69/69). User confirmed in the WebUI that the corrected start-and-enable interaction works. Item 1 is complete.

### 2. Toolbox → Manage: installed Tool rows
- Match the simple-list visual reference in `docs/simple-list.png`, retaining the existing betterVRAMd color palette and controls.
- Render one top-level row/card per installed plugin package: package name, identifier/version, short description, actual runtime status, and package-level Start/Stop, Update, and Uninstall actions.
- The package Start/Stop action controls the whole plugin runtime and therefore starts/stops all runtime components belonging to that package together.
- Put the package's declared components inside a collapsed-by-default **Advanced** disclosure. Show each component's name and description there; each Tool component has its own Auto-start preference.
- Auto-start preferences are independent per Tool component and are persisted in the host-managed plugin configuration under the reserved `bettervramd_auto_start_tools` key. Existing plugin configuration fields must be preserved when preferences change.
- Keep package runtime state/actions distinct from component auto-start preferences. Update and Uninstall remain package-level actions. Uninstall offers Keep data, Delete data, or Cancel.
- The global Auto-start master switch and startup orchestration are separate follow-on items; this Manage slice only stores and displays each component's preference.

**Item 2: implementation committed and user-verified in the browser.**
- Replaced the always-expanded component rows and compact per-component presentation with a simple package-level list matching `docs/simple-list.png`.
- Moved declared components into a collapsed **Advanced** section. Each Tool component retains its independent Auto-start switch.
- Aligned Start/Stop, Update, and Uninstall with the package heading; Start/Stop controls the complete plugin runtime.
- Preserved existing package installation, update, uninstall confirmation, configuration persistence, and runtime API behavior.

### 3. Toolbox → Settings: global settings and visual refresh
**Status: implementation committed, focused automated validation passed, and the user confirmed the Settings fields render correctly in the browser.**
- Redesigned the page around collapsed-by-default per-Tool settings sections, matching the existing palette and compact list treatment.
- Added a persistent global Auto-start master switch, disabled by default, stored in the existing application-owned Tool availability SQLite database.
- Added `GET/POST /v1/plugins/settings` for the master preference. The API accepts only a strict boolean.
- Each Tool section exposes its existing global availability switch and its independent Auto-start preference. Per-component preferences remain in the host-managed plugin configuration under `bettervramd_auto_start_tools`.
- Availability, per-Tool Auto-start preference, global Auto-start master, and runtime state remain separate. This slice stores settings only; it does not start or stop plugins.
- Focused validation passed: `node --test tests/test_toolbox_navigation.js` (**16/16**), `tests/test_plugin_tool_availability.py` (**17 passed**), and `tests/test_api_server.py -k "toolbox_auto_start_settings_api"` (**1 passed, 206 deselected**). `node --check vramd/web/app.js` also completed without errors.
- The user confirmed the Manage redesign and the Tool-declared Settings fields in the browser.

### 4. Application startup behavior
**Status: implemented and user-verified in WSL; focused manager-owned startup tests passed (2/2).**
- On application startup, read the global Auto-start master switch. If it is disabled, do not discover or start plugins for this purpose.
- When enabled, inspect only validated installed plugin manifests and each plugin's host-managed `bettervramd_auto_start_tools` configuration.
- Start a plugin runtime once when at least one of its declared Tool components has an exact boolean `true` Auto-start preference. Multiple eligible Tools in one plugin still produce one package-level runtime start.
- Ignore disabled preferences, non-Tool components, and broken/unregistered installations.
- A preference read or plugin startup failure is logged and skipped; it must not prevent the application or other eligible plugins from starting.
- If the plugin runtime is disabled or unavailable, automatic startup is skipped without affecting application startup.
- Manual package Start/Stop remains available independently of Auto-start preferences.

### 5. Mock-test fixture cleanup
**Status: implemented in Slice 102 and user-validated; complete.**
- Removed the user-facing Mock-test Toolbox page, navigation entry, frontend runner, and dedicated styles.
- Removed the direct-invocation API route, hidden diagnostic conversation/approval scope, and the availability bypass that existed only for that route. Normal Tool invocation and approval always recheck current availability.
- Removed the manual installer/activation scripts and user-facing example README.
- Retained the harmless runtime plugin as a test-only fixture under `tests/fixtures/mock_test_tool`, preserving real sandbox/JSON-RPC integration coverage and manifest-declared settings regression coverage.
- User validation passed: fake-model/runtime integration **11/11**, Toolbox navigation and cleanup regressions **19/19**, frontend syntax check passed, and focused API lifecycle/availability tests **4 passed**.

### Implementation order
Work one item at a time. Item 1 (Chat Tool selector toggles) and item 2 (Toolbox → Manage) are complete and user-verified. Item 3 (Toolbox → Settings) is implemented, focused automated validation passed, and the user confirmed the rendered settings fields in the browser. Item 4 (application startup orchestration) is implemented and user-verified in WSL, including master-off, Tool Auto-start-off, and successful automatic startup. Item 5 (Mock-test fixture cleanup) is implemented in Slice 102 and user-validated; complete.


## Automated plugin settings fixture — 2026-12-18

The test-only plugin fixture declares settings on its `test_tool` component with harmless sample preferences (boolean, text, enum choice, and bounded integer). Toolbox Settings reads Tool-declared `config_schema` fields from installed plugin manifests and renders them inside the plugin's Tool disclosure. Values are persisted through the existing per-plugin configuration API. The fixture now lives under `tests/fixtures/mock_test_tool`; it is not shipped or installed through a dedicated helper. Tools without declared settings remain valid and show only their availability and Auto-start controls. Global Auto-start remains independent.


## Application startup Auto-start orchestration — 2026-12-18

- Connected the global Auto-start master preference to API application startup.
- When enabled, startup discovers validated installed packages and reads each package's existing host-managed Tool Auto-start map.
- A package is started once if any declared Tool component has its preference set to the strict boolean `true`; duplicate eligible Tools do not trigger duplicate starts.
- Broken installations, disabled preferences, and non-Tool components are ignored.
- Configuration/discovery/start failures are logged and isolated so one plugin cannot block the API or other eligible plugins.
- If the plugin runtime is disabled or unavailable, automatic startup is skipped without affecting API startup.
- `BetterVRAMdAPI` registers the Auto-start adapter with `VRAMdManager` before manager startup. The manager invokes it in its normal component lifecycle before the HTTP listener starts. The feature does not alter manual Start/Stop behavior.
- Focused tests cover master-off behavior, per-component filtering, one start per package, broken-installation skipping, and continuation after an individual start failure.
- Slice log: `TOOLBOX/TOOLBOX_IMPLEMENTATION.md#5-startup-auto-start-orchestration`.


## Slice 102 validation reconciliation — 2026-12-18

Slice 102 is closed. The user ran the focused validation after the synthetic-turn persistence correction: `tests/test_plugin_chat_tool_loop_integration.py` passed **11/11**; `tests/test_toolbox_navigation.js` passed **19/19**; `node --check vramd/web/app.js` passed; and the focused `tests/test_api_server.py` selection passed **4 tests** (206 deselected). The direct-call tests now persist their synthetic user turns before queue execution, matching the production API contract. Strict selected-context ownership validation remains unchanged. See `TOOLBOX/TOOLBOX_IMPLEMENTATION.md#9-tests-and-acceptance-evidence`.
