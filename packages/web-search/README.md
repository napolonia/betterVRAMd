# Web Search plugin package

This directory is the authored source workspace for the Web Search
`.bvrplugin`. Package construction and dependency preparation are performed
together by the generic Toolbox package builder.

## Ownership

- The Web Search Tool, MCP Integration entrypoint, and SearXNG Service
  entrypoint are package-authored code.
- The package manifest declares the components and their provider requirements.
- For each Python provider, the manifest points to a requirements input and a
  generated lockfile path. The package builder resolves binary wheels, records
  exact versions and SHA-256 digests, and writes the lockfile into the package
  archive without modifying this source workspace.
- The Toolbox installer acquires and installs the declared provider dependencies.
- When the Integration starts, Toolbox supplies a JSON mapping of declared
  Service provider IDs to their loopback endpoints through
  `BETTER_VRAMD_SERVICE_ENDPOINTS`. The Integration resolves the SearXNG
  endpoint by its declared provider ID; it does not select or construct a
  service URL itself.
- The SearXNG engine source is a revision-pinned Service source archive. The
  package builder calculates its SHA-256 digest for the packaged declaration;
  Toolbox acquires and publishes the source during installation. The source is
  not copied into this package workspace.

Package creation may access package indexes to resolve and inspect dependency
wheels. It does not install those dependencies into the application environment.
Actual dependency installation and source provisioning remain Toolbox
installation responsibilities.

## Toolbox settings

The Web Search Tool exposes its default search engines, language, maximum result
count, and time range in **Toolbox → Settings**. Select one or more engines to
query together. These values are applied when a search action omits the corresponding
argument. A model-provided value takes precedence only when it satisfies the
declared action schema; invalid engine IDs or language codes fall back to the
configured defaults rather than being sent to SearXNG. Choosing `Any time`
for the configured time range leaves the search unrestricted by age.

## Build

From the repository root:

```bash
.venv/bin/python -m vramd.cli.main toolbox package ./packages/web-search --output ./dist/web-search.bvrplugin
```

The command prepares declared provider lockfiles and creates the validated
`.bvrplugin` in one operation. No separate preparation command is required.
