# Web Search plugin package source

This directory is the source tree for the single-install Web Search `.bvrplugin`.

## Package contents

The package will contain these three components:

1. **Web Search Tool**: the model-facing Tool and betterVRAMd plugin runtime.
2. **SearXNG MCP Integration**: the local STDIO MCP wrapper, pinned to `danchev/searXNG==0.1.2`.
3. **SearXNG Engine Service**: the package-managed local search engine. The Integration depends on this Service and connects to its application-assigned loopback endpoint.

The package must carry the component source and complete pinned runtime wheel inventories. Toolbox prepares the component runtimes from those included files. Installing this package must not require a separately installed SearXNG instance, a user-created Python environment, manual `pip` commands, or an externally supplied endpoint.

## Build

Once the package source and all runtime artifacts are present, build it from the repository root:

```bash
.venv/bin/python -m vramd.cli.main toolbox package ./packages/web-search --output ./dist/web-search.bvrplugin
```

This directory is currently the package source workspace. Do not build or install it until the component entrypoints and complete wheel inventories have been added and verified.
