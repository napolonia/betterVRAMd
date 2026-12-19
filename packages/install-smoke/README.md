# Installation Smoke Test package

This is the repository-owned .bvrplugin source package for exercising the real Toolbox installation endpoint.

It deliberately contains only:
- one Tool component;
- one package-owned Integration component;
- a shared Integration provider declaration and a Tool requirement referencing it;
- a tiny Python entrypoint with no third-party wheels.

Build it from the repository root:

```bash
mkdir -p dist
.venv/bin/python -m vramd.cli.main toolbox package ./packages/install-smoke --output ./dist/install-smoke.bvrplugin
```

Then install dist/install-smoke.bvrplugin through Toolbox's normal package-install flow. This package is a focused installation fixture, not a production search integration.
