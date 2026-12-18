# Mock Test Tool

A deliberately harmless, local-only development plugin for exercising the real
betterVRAMd Tool pipeline.

## Capabilities

- **Test Tool settings** declares harmless sample preferences (toggle, text, choice, and bounded number) so the Toolbox Settings UI can be visually and functionally tested. These settings do not affect plugin execution.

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
set `plugins.runtime_enabled = true` in the active application configuration
and restart the API. The Linux Bubblewrap sandbox must be available; there is
no unsandboxed fallback. If runtime startup reports that the sandbox is
unavailable, stop there rather than weakening the sandbox.

## Enable and test

1. Create or open a saved conversation in the WebUI.
2. List saved conversations with `curl -s http://127.0.0.1:8765/v1/conversations?limit=50`
   and copy the exact `id` for the conversation you intend to test.
3. Run `.venv/bin/python scripts/activate_mock_test_tool.py --conversation-id YOUR_CONVERSATION_ID`.
   This explicitly starts the sandboxed process, enables the component globally,
   and activates it only for that conversation.
4. Ask the model to use **Echo test input** with a short message.
5. Inspect the approval card. Try **Deny**, then repeat and try **Allow once**.
6. Repeat and choose **Always allow in this chat** to verify chat-scoped remembered approval.
7. Ask it to use **Return a controlled test failure** to verify failed Tool activity.
8. Reload the conversation and confirm historical events are display-only.

The existing Toolbox/Tools management screen is still a placeholder, so the
activation helper uses the real API directly. Remembered approvals are scoped
to the selected conversation. Revoke them through the approvals API when
finished.

## Remove

Stop the plugin through `POST /v1/plugins/mock-test-tool/stop`, then uninstall
`mock-test-tool` through the plugin uninstall API. Do not delete its managed
directory while its process is running.
