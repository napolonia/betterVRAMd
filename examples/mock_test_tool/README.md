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

## Install

Start the betterVRAMd API and open **Toolbox → Install plugin** in the WebUI.
The fixture can be installed using the package helper:

```bash
.venv/bin/python scripts/install_mock_test_tool.py
```

The installer builds the package in memory and uploads it through the normal
`POST /v1/plugins/install` API. It does not bypass package validation or the
installed-plugin registry. Alternatively, upload a `.bvrplugin` package
directly from Toolbox.

The plugin runtime is disabled by default. To execute the fixture, explicitly
set `plugins.runtime_enabled = true` in the active application configuration
and restart the API. The Linux Bubblewrap sandbox must be available; there is
no unsandboxed fallback. If runtime startup reports that the sandbox is
unavailable, stop there rather than weakening the sandbox.

## Enable and test in the WebUI

1. Open **Toolbox → Installed plugins** and refresh. Confirm `mock-test-tool`
   appears with status **Installed**.
2. On its card, select **Start process**. Confirm its process state becomes
   **running**.
3. In **Toolbox → Global Tool availability**, enable **Test Tool**.
4. Open a saved conversation and select **Configure → Tools**. Activate
   **Test Tool** for that conversation.
5. Ask the model:

   > Use the Test Tool to echo the message "hello from the WebUI" with label "smoke-test". Show me the returned result.

6. Inspect the approval card. Try **Deny**, then repeat and try **Allow once**.
7. Repeat and choose **Always allow in this chat** to verify chat-scoped
   remembered approval.
8. Ask the model to use **Return a controlled test failure** to verify failed
   Tool activity and model follow-up.
9. Reload the conversation and confirm historical events are display-only.

The normal chat path exercises the installed manifest, global availability,
chat activation, action authorization, sandboxed runtime, JSON-RPC transport,
durable Tool events, approval continuation, and model follow-up. The Toolbox
does not expose a test-only action endpoint or bypass normal approval.

## CLI fallback

For scripted setup, the activation helper can still start the fixture, enable
its Tool globally, and activate it for one saved conversation:

```bash
.venv/bin/python scripts/activate_mock_test_tool.py --conversation-id YOUR_CONVERSATION_ID
```

This is optional; the WebUI flow above is the primary manual test path.

## Remove

Stop the plugin from its Installed plugin card, then uninstall it through
Toolbox. Do not delete its managed directory while its process is running.
