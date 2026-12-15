# Mock Test Tool

A deliberately harmless, local-only development plugin for exercising the real
betterVRAMd Tool pipeline.

## Capabilities

- **Echo test input** returns a supplied message and optional label.
- **Return a controlled test failure** returns a predictable failure outcome.

Both actions request normal chat approval. They do not access the network,
filesystem, credentials, environment secrets, or model files. The plugin runs
through the normal installed-plugin sandbox and JSON-RPC process runtime. It is
not a production plugin and should be removed after development testing.

## Build and install

From the repository root, with the API running:

```bash
.venv/bin/python scripts/install_mock_test_tool.py
```

The installer builds the package in memory and uploads it through the normal
`POST /v1/plugins/install` API. It does not bypass package validation or the
installed-plugin registry.

The plugin runtime is disabled by default. To execute the fixture, explicitly
enable `plugins.runtime_enabled` in the application configuration and restart
the API. The Linux Bubblewrap sandbox must be available; there is no unsandboxed
fallback. If runtime startup reports that the sandbox is unavailable, stop
there rather than weakening the sandbox.

## Enable and test

1. Start the plugin through the normal plugin runtime API or Toolbox controls.
2. Enable the `Test Tool` component globally.
3. Activate it in the conversation's Tools control.
4. Ask the model to use **Echo test input** with a short message.
5. Inspect the approval card. Try **Deny**, then repeat and try **Allow once**.
6. Repeat and choose **Always allow in this chat** to verify chat-scoped remembered approval.
7. Ask it to use **Return a controlled test failure** to verify failed Tool activity.
8. Reload the conversation and confirm historical events are display-only.

Remembered approvals are scoped to the test conversation. Revoke them through
the normal approvals UI/API when finished.

## Remove

Stop the plugin, then uninstall `mock-test-tool` through the normal plugin
uninstall API or Toolbox controls. Do not delete its managed directory while
its process is running.
