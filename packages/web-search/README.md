# Web Search plugin package

This directory is the authored source workspace for the Web Search
`.bvrplugin`. Package construction is performed by the generic Toolbox package
builder. The package itself must declare its components and provider
requirements in its root `manifest.json`.

## Ownership

- The Web Search Tool, MCP Integration entrypoint, and SearXNG Service
  entrypoint are package-authored code.
- The Toolbox installer acquires and installs declared provider dependencies.
- The SearXNG engine source is a hash-pinned Service source archive acquired by
  Toolbox installation, not downloaded or copied into this package workspace.
- Python runtime dependencies are declared through hash-pinned provider lock
  files. Toolbox acquires the declared wheels when installing those providers.
- Building a `.bvrplugin` is an offline packaging operation. It must not resolve
  dependencies, download upstream source, download wheels, or mutate this
  source workspace.

## Build

From the repository root:

```bash
.venv/bin/python -m vramd.cli.main toolbox package ./packages/web-search --output ./dist/web-search.bvrplugin
```

The package builder validates the authored manifest and packages the files in
this directory. All dependency acquisition belongs to the Toolbox installation
transaction, not package preparation or package building.
