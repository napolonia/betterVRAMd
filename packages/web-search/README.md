# Web Search plugin package source

This directory is the source workspace for the single-install Web Search .bvrplugin.

## Package contents

The generated package contains three linked components:

1. **Web Search Tool**: the model-facing search action.
2. **SearXNG MCP Integration**: the local STDIO MCP wrapper, pinned to danchev/searXNG==0.1.2.
3. **SearXNG Engine Service**: the pinned SearXNG engine, managed as a local HTTP service by Toolbox.

The Integration depends on the Service, and the Tool depends on the Integration. The package carries the engine source, wrapper source, license texts, and one shared offline wheel inventory. The preparation step resolves and downloads wheels for the current Python/platform and records their exact versions and SHA-256 hashes in the generated manifest.

## Prepare and build

Run these commands from the repository root:

```bash
.venv/bin/python packages/web-search/prepare.py --python .venv/bin/python

.venv/bin/python -m vramd.cli.main toolbox package ./packages/web-search --output ./dist/web-search.bvrplugin
```

The preparation step is a package-authoring operation. It fetches the two pinned upstream source revisions and uses pip's resolver/download command to assemble binary wheels for the active interpreter. It does not install dependencies into the betterVRAMd environment. It fails if a complete binary-wheel set cannot be resolved for the current platform.

The resulting .bvrplugin is self-contained. Toolbox installation and component startup must not access the network, invoke pip, create a separate virtual environment, or require a manually installed SearXNG endpoint.

## Pinned upstream sources

- SearXNG engine: searxng/searxng@d370bd309721f54f4548c93c13fc2161153c4634
- MCP wrapper: danchev/searXNG@7d22476b84374896ac1e0ec4745dae9a25ec512f

The engine's version_frozen.py is generated into its bundled source so importing SearXNG does not need to invoke Git at runtime.
