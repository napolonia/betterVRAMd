# P9 — Full Toolbox CLI parity slices

**Branch:** `vmm-sleep-wake`
**Status:** ARCHITECTURE CORRECTION REQUIRED · STANDALONE CLI IMPLEMENTATION IN PROGRESS
**Purpose:** Make `vramd toolbox` the terminal administration interface for the existing WebUI Toolbox. P9 must be completed before resuming P6 Slice C3 Tool activation/invocation work.

This is a standalone application surface over shared Toolbox domain services and persistent stores. The CLI and WebUI are independent applications: neither may require the other process, its HTTP API, or its UI to be running. They must reuse the same domain rules and persistence without routing CLI operations through the WebUI API or duplicating business logic. Runtime ownership and cross-process coordination must be explicit and safe.

## 0. Standalone application architecture (blocking prerequisite)

The current P9.1/P9.2 implementation violated the required separation: CLI inventory/runtime status queried the configured WebUI API, while install/update/uninstall sent mutations to that API. This made the CLI unusable for live Toolbox operations when the WebUI application/API was stopped. The CLI command dispatcher already supports standalone Toolbox commands; the service adapter was the wrong part.

**Required architecture:**
- `vramd toolbox` must execute locally in the CLI process. It must not send requests to `api_host`, require `api_enabled`, use the WebUI API key, or require the WebUI/API process.
- Extract Toolbox domain operations from `BetterVRamdAPI` into reusable application services. The API becomes an HTTP adapter over those services; the CLI calls the same services directly. Neither interface calls the other.
- Both interfaces continue to use the same registries, package roots, Installation Manager journal, Integration configuration, Tool settings, and sandbox-policy stores. No parallel CLI-only configuration or transaction format.
- Package install/update/uninstall planning, provider resolution, journaled transactions, rollback, recovery, cleanup, runtime mutation guards, Integration leases/barriers, and credential/configuration retention must remain in shared domain services. Do not copy route logic into CLI handlers.
- Runtime ownership must not be inferred from a missing HTTP response or fabricated from persisted settings. Define an explicit local runtime owner and cross-process coordination so concurrent CLI/WebUI use cannot start duplicate package hosts or mutate a package while another owner is using it. Preserve package-level dependency lifecycle and Force Shutdown guarantees.
- One-shot CLI commands must have truthful lifecycle semantics. In particular, a successful `manage start` cannot be immediately undone merely because the command process exits. Runtime owner lifetime/reattachment and shutdown behavior must be designed and tested before exposing persistent Start/Stop as complete.
- The CLI may still offer offline package build/inspection and read-only persisted inventory when no runtime owner is active. Runtime state that cannot be observed locally must be labelled unknown, never fetched from the WebUI API.

**Implementation sequence:**
1. P9.0.1: extract shared Toolbox package-management domain service and remove CLI HTTP dependency for install.
2. P9.0.2: extract update/uninstall transaction planning, dependency graph changes, journaling, and data cleanup into the shared local service. API and CLI adapters must supply lifecycle safety guards; do not bypass them during extraction.
3. P9.0.3: establish standalone runtime ownership and cross-process coordination for Plugin, Integration, and Managed Service processes, then connect CLI update/uninstall to the local service without the WebUI API.
4. P9.0.4: route API and CLI adapters through the shared services; remove Toolbox CLI API clients and API preflights.
5. Revalidate P9.1 inventory/readiness and all P9.2 lifecycle commands without starting the WebUI.

## 1. WebUI and backend audit

The WebUI Toolbox has three administration areas: Manage, Settings, and Integrations. The CLI command map and architecture boundaries are maintained in this document's existing sections.

## 2. CLI command map

The target command tree is maintained in the existing command-map section.

## 3. Explicit P9 boundaries

P9 remains incomplete until the Runtime Owner is the sole process owner and API/CLI attach to it. Windows named-pipe transport and standalone CLI update/uninstall are also outstanding.

## 4. Validation record

### Canonical Tool invocation service composition

User validation on Python 3.14.4 / pytest 9.2.0:
- Full plugin suite: `tests/test_plugin_*.py` selection, **1,223 passed in 62.38s**.
- Toolbox application/context/invocation/API suite: **322 passed in 264.58s**.

The Toolbox suite included:
```text
tests/test_toolbox_application_context.py
tests/test_toolbox_application.py
tests/test_toolbox_tool_invocation.py
tests/test_plugin_approval_resolution.py
tests/test_plugin_invocation_events.py
tests/test_api_server.py
```

This closes the compatibility regressions from the canonical context and invocation-service composition. It validates the existing API-local adapter behavior and the application-owned invocation service, but does not validate an owner RPC invocation path or API attachment.

Next bounded slice: expose the context-owned `ToolboxToolInvocationService` through a strict `toolbox.tool.invoke` Runtime Owner operation and typed client method. The owner must construct trusted `ActionExecutionContext` values from a validated conversation identity, never accept caller-supplied authorization flags, and keep approval tokens, durable event state, Plugin/Integration dispatch, and Service leases inside the owner. The initial operation should create a new event and return the existing safe approval/result envelope. Approval continuation and cancellation/Force Quit must be separate explicit owner operations, tested over independent authenticated connections before API attachment.
