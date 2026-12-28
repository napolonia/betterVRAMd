# Mock Multi-Connection Integration

This is a **test-only, configuration-only** package for validating Toolbox's
multiple-instance Integration UI and API.

It intentionally has no runtime entrypoint, network behavior, credentials,
or external dependencies. It exists only to exercise the real package
installation and Integration configuration flow.

## What it validates

- Multiple named connections for one Integration component.
- Independent values for the required `Profile label` and `Region` fields.
- Persistence of each connection after refreshing Toolbox → Integrations.
- Independent enable/disable state for each connection.

The Integration declares:

- Cardinality: `multiple`
- Sharing: `shared`
- Integration type: `mock.config`

Do not use this package as a real Integration or include it in a production
package catalogue.

## Build

From the repository root:

```bash
.venv/bin/python -m vramd.cli.main toolbox package ./packages/mock-integration --output ./dist/mock-integration.bvrplugin
```

Install the resulting `.bvrplugin` through the normal Toolbox package
installation flow. After browser validation, uninstall this test package and
remove its configured connections.
