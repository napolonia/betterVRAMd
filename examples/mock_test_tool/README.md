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

## Test directly without model inference

1. Open **Toolbox → Installed plugins** and refresh. Confirm `mock-test-tool`
   appears with status **Installed**.
2. On its card, select **Start process**. Confirm its process state becomes
   **running**.
3. In **Toolbox → Global Tool availability**, enable **Test Tool**.
4. Open a saved conversation and select **Configure → Tools**. Activate
   **Test Tool** for that conversation.
5. Return to **Toolbox → Installed plugins** and find **Run a plugin action
   directly**.
6. Select **Mock Test Tool → Test Tool → Echo test input**. The JSON arguments
   are prefilled. Select **Run action**.
7. Approve the action with **Allow once**. Confirm the result is shown in
   Toolbox and a Tool event is recorded in the selected conversation.
8. Select **Return a controlled test failure** and run it to verify the failure
   path is displayed without any model follow-up.

This direct test bypasses model inference only. It still uses the selected
conversation's global and chat Tool availability, manifest-declared action
schema validation, the normal approval service, sandboxed runtime, JSON-RPC
transport and durable Tool-event recording. It is not a browser-to-plugin
connection or an authorization bypass.

## Optional model-driven test

To test the complete model Tool-call loop after direct execution succeeds, ask
the model:

> Use the Test Tool to echo the message "hello from the WebUI" with label "smoke-test". Show me the returned result.

Approve the requested action and inspect the Tool event and model follow-up.
Choose **Return a controlled test failure** in a separate prompt to test the
failed-action path.

## Remove

Stop the plugin from its Installed plugin card, then uninstall it through
Toolbox. Do not delete its managed directory while its process is running.
