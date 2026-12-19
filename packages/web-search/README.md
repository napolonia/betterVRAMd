# Web Search plugin package

This is the source workspace for the Web Search `.bvrplugin`. The package owns
the Tool, its MCP Integration, and the SearXNG Service implementation. Python
dependencies are separate Toolbox-managed providers, not bundled wheel files.

## Package layout

- **Web Search Tool** requires the package's MCP Integration provider.
- **SearXNG MCP Integration** provides an Integration provider, requires the
  SearXNG Service provider, and has its own isolated Python runtime provider.
- **SearXNG Engine Service** provides a managed Service provider and has a
  separate isolated Python runtime provider.
- Each Python provider points to its own generated, hash-pinned PyPI lock file.
  Toolbox downloads and verifies those wheels into provider-owned environments.
  Other packages can reuse compatible providers rather than installing copies.

The package still contains the pinned upstream SearXNG and MCP wrapper source
because those are the actual component implementations. It does not contain
their Python dependency wheels.

## Prepare and build

From the repository root:

```bash
.venv/bin/python packages/web-search/prepare.py --python .venv/bin/python
.venv/bin/python -m vramd.cli.main toolbox package ./packages/web-search --output ./dist/web-search.bvrplugin
```

Preparation fetches the pinned upstream source revisions, resolves the two
independent Python dependency sets for the selected interpreter, downloads
compatible wheels temporarily, and writes exact wheel metadata and SHA-256
hashes into `locks/searxng-engine.json` and `locks/searxng-mcp.json`.

Wheel files are not copied into the package. Toolbox acquires them from the
canonical PyPI source when installing the providers.

## Pinned component sources

- SearXNG engine: `searxng/searxng@d370bd309721f54f4548c93c13fc2161153c4634`
- MCP wrapper: `danchev/searXNG@7d22476b84374896ac1e0ec4745dae9a25ec512f`
