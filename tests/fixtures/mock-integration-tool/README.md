# Mock Integration Test Tool

This is an isolated, test-only package fixture for validating the A4 Integration
instance-selection UI with a Tool → Integration dependency.

It declares a `Mock Test Tool` with `Echo` and `Controlled failure` actions,
and depends on the existing `mock.integration/multi-connection` Integration.
It contains no executable runtime and must not be used to execute chat tool
calls. Its only purpose is to make the real Integration selection UI expose
the mock Integration's multiple configured instances.

## Build

From the repository root:

```bash
.venv/bin/python -m vramd.cli.main toolbox package ./tests/fixtures/mock-integration-tool --output ./dist/mock-integration-tool.bvrplugin
```

Install the generated package through Toolbox's normal package installation
flow, then enable `Mock Test Tool` in Toolbox → Manage. For the UI validation,
open a saved chat's Configure panel and confirm that `north-test` is selectable
and `south-test` is excluded while disabled. After validation, uninstall this
fixture package. Do not remove or alter the separate mock Integration package
or its configured connections as part of this test.
