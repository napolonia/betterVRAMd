# Toolbox Implementation

**Status:** Structure created. Current implementation details and test evidence will be migrated from the temporary P6 design and slice records section by section.

This document is the implementation record for the Toolbox subsystem. It describes what exists in the repository, where it lives, its API and persistence contracts, and the evidence and limitations of the implemented behavior.

## 1. Implementation map

The implementation is distributed across the plugin subsystem, API/application coordination, inference protocol adapters, model Worker/Scheduler, WebUI, and focused tests. These are separate ownership boundaries; the presence of a module in this map does not mean every planned capability is complete.

### Plugin and Toolbox domain

The application-owned plugin subsystem lives in `vramd/plugins/`:

| Area | Principal modules |
|---|---|
| Manifest and package validation | `manifest.py`, `validation.py`, `package.py`, `config_schema.py` |
| Discovery and registry | `discovery.py`, `registry.py` |
| Install/update/uninstall transactions | `installation.py`, `transaction.py`, `updates.py`, `uninstallation.py` |
| Components and Integrations | `components.py`, `integrations.py`, `integration_config.py` |
| Plugin configuration and Tool availability | `configuration.py`, `tool_availability.py` |
| Credentials and private delivery | `credentials.py`, `credential_channel.py`, `credential_linux.py`, `credential_windows.py`, `unix_credential_channel.py` |
| Runtime host and RPC | `runtime.py`, `runtime_service.py`, `host.py`, `rpc.py`, `process_connection.py` |
| Sandbox and Linux enforcement | `sandbox_policy.py`, `bubblewrap.py`, `landlock.py`, `seccomp.py`, `cgroup_v2.py`, `linux_launcher.py`, `linux_sandbox.py`, `linux_sandbox_launcher.py`, `sandbox_bootstrap.py` |
| Model-facing catalogue and authorization | `model_tool_catalog.py`, `action_authorization.py`, `chat_continuations.py` |

### Application, inference, and Worker integration

- **API and application boundary:** `vramd/api/server.py` wires plugin discovery, package lifecycle, runtime services, Tool availability, authorization, conversation activity, and the HTTP endpoints. It is the integration point, not a replacement for the domain contracts in `vramd/plugins/`.
- **Application lifecycle and scheduling:** `vramd/core/manager.py` owns application component lifecycle; `vramd/core/scheduler.py` owns queue dispatch and automatic Sleep decisions.
- **Inference protocol:** `vramd/inference/tool_adapters.py` defines the structured Tool-call adapter contract; backend-specific inference remains under `vramd/inference/`.
- **Worker ownership and handoff:** `vramd/worker/` contains Worker IPC, process/pool management, and live turn registry. In particular, `turn_registry.py` correlates approval/event identities with an already-running Worker turn. The Worker owns the logical inference turn; Toolbox execution remains separate.
- **Conversation orchestration:** `vramd/plugins/chat_continuations.py` and the API/Worker boundary coordinate the application-side Tool-result continuation and approval relay. The API transports events and decisions; it does not replace Worker ownership of the native logical turn.

### WebUI

The current WebUI is implemented primarily in:

- `vramd/web/app.js`: Toolbox Manage and Settings rendering, chat Tool selector/configuration, approval and activity presentation, and API interaction.
- `vramd/web/style.css`: shared application styling and Toolbox/chat presentation.
- `vramd/web/index.html`: application page structure and navigation entry points.
- `vramd/web/chat-context.js`, `streaming.js`, and related focused frontend modules: chat context and streaming behavior used by the shared chat experience.

Toolbox UI behavior is not a separate execution engine. It calls the application API and displays the resulting package, settings, availability, approval, and activity state.

### Automated test coverage

The focused test surface is distributed across:

- Package/manifest/registry lifecycle: `tests/test_plugin_manifest.py`, `test_plugin_package.py`, `test_plugin_discovery.py`, `test_plugin_registry.py`, `test_plugin_installation.py`, `test_plugin_transaction.py`, `test_plugin_updates.py`, and `test_plugin_uninstallation.py`.
- Components, configuration, Integrations, and credentials: `test_plugin_components.py`, `test_plugin_config_schema.py`, `test_plugin_configuration.py`, `test_plugin_integrations.py`, `test_plugin_integration_config.py`, `test_plugin_credentials.py`, and credential-channel tests.
- Runtime and sandbox: `test_plugin_runtime.py`, `test_plugin_runtime_service.py`, `test_plugin_host.py`, `test_plugin_rpc.py`, process-connection tests, and Linux sandbox/Landlock/seccomp/cgroup/credential-channel tests.
- Tool catalogue, authorization, events, and chat orchestration: `test_plugin_model_tool_catalog.py`, `test_plugin_action_authorization.py`, `test_plugin_approval_resolution.py`, `test_plugin_invocation_events.py`, chat continuation/delivery/loop tests, and `tests/test_api_server.py`.
- Worker, Scheduler, and protocol integration: Worker IPC/turn/pool tests, Scheduler tests, and `tests/test_tool_protocol_adapters.py`.
- WebUI contract: `tests/test_toolbox_navigation.js` and the focused WebUI chat interaction tests.

The deterministic mock runtime/model integration is test-only under `tests/fixtures/mock_test_tool/`. It is not a user-facing Toolbox page or a production direct-invocation path.

The following sections describe the current implementation contracts and acceptance evidence in more detail. Open scope and unverified platform behavior are explicitly identified rather than inferred from the presence of these modules.

## 2. Package discovery and lifecycle

> [Placeholder: registry, validation, installation, update, removal, and data-retention behavior.]

## 3. Manage implementation

> [Placeholder: package list, component expansion, status, Start/Stop, Update/Uninstall.]

## 4. Settings implementation

> [Placeholder: settings UI, endpoints, global availability, per-Tool auto-start, persistence, and validation.]

## 5. Startup auto-start orchestration

> [Placeholder: manager-owned startup adapter, manifest validation, component selection, and failure isolation.]

## 6. Chat and Tool integration

> [Placeholder: availability, activation, Tool selection, approvals, activity events, and Worker transport.]

## 7. Configuration, credentials, and persistence

> [Placeholder.]

## 8. API and frontend contracts

> [Placeholder.]

## 9. Tests and acceptance evidence

> [Placeholder: focused automated tests and user-validated browser/runtime behavior.]

## 10. Known gaps and deferred work

> [Placeholder: MCP management UI, connection adapters, sandbox controls, cancellation, CLI parity, and other remaining scope.]

## 11. Related documents

- [Toolbox Architecture](TOOLBOX_ARCHITECTURE.md)
- [Toolbox Design](TOOLBOX_DESIGN.md)
- [Toolbox Architecture](TOOLBOX_ARCHITECTURE.md)
- [P6 Architecture Addendum](TOOLBOX/TOOLBOX_ARCHITECTURE.md#11-worker-owned-model-turn)
- [Roadmap](ROADMAP.md)
