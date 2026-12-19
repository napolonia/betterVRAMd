# Integration Connections — Slice 01: SearXNG MCP Server Selection (Temporary)

**Status:** Active research slice. No betterVRAMd implementation changes are in scope.
**Parent:** [Integration Connections and Lifecycle](TB_INTEGRATION_CONNECTIONS_TEMP.md)
**Branch:** `vmm-sleep-wake`

## 1. Objective

Select the smallest practical Python SearXNG MCP server for the first Web Search Integration, and record exactly how it must be launched and configured.

This slice ends with a wrapper decision and a short launch contract. It does not implement the MCP client, Integration runtime, SearXNG installation, or Web Search Tool.

## 2. Fixed constraints

- Use the existing WSL/Linux Bubblewrap, Landlock, seccomp, process ownership, and reaping infrastructure. The mock Tool end-to-end fixture remains the regression reference.
- Keep MCP protocol handling separate from the existing betterVRAMd plugin JSON-RPC protocol.
- First transport is local MCP STDIO.
- Use an already-running SearXNG HTTP endpoint. Do not build an installer or service manager here.
- No paid search provider, account, API key, or silent paid fallback.
- The current sandbox network permission is a coarse boolean. This slice does not redesign it.
- betterVRAMd currently runs Python 3.14.4 in its WSL environment.

## 3. Candidate evaluation

### Candidate A — `danchev/searXNG`

Repository: https://github.com/danchev/searXNG  
Package: https://pypi.org/project/searXNG/

**Fit**
- Python package, requires Python >=3.11; supports Python 3.14.
- STDIO is the default transport. The console entry point is `searxng`.
- One focused MCP tool: `web_search`.
- Configures an explicit SearXNG endpoint with `--instance-url`.
- Uses the SearXNG `/search` JSON API. The SearXNG instance must have JSON output enabled.
- Its implementation uses the official Python MCP SDK and an HTTP client. The package dependencies are comparatively small: `mcp[cli]>=2.0.0`, `httpx2>=2.12.0,<3`, and `uvicorn>=0.34.0`.
- Has useful operational behavior: bounded search concurrency, bounded response size, request timeout/cancellation, and errors distinguished from valid empty results.
- Its MCP result is text content containing formatted result entries. The Integration adapter would need to parse that representation, or we would need to adjust the wrapper/adapter boundary if a structured result contract is required.

**Maintenance and license**
- PyPI identifies the project as Beta with one maintainer.
- The repository has a small history (9 commits at the time of this audit); the maintainer's latest code change was September 2026, with dependency automation continuing through December 2026.
- License: AGPL-3.0-or-later. This is not a permissive license. Treat this as an explicit adoption decision, not a detail to gloss over.

**Assessment:** Best technical fit for a minimal existing Python STDIO wrapper, but its AGPL license conflicts with the earlier preference for a permissively licensed dependency unless the user accepts that trade-off.

### Candidate B — `pete-builds/mcp-searxng`

Repository: https://github.com/pete-builds/mcp-searxng

**Fit**
- Python >=3.11, MIT license, and supports STDIO when `MCP_TRANSPORT=stdio`.
- Its default transport is Streamable HTTP, so STDIO must be explicitly configured.
- Exposes a larger set of nine tools, while the first betterVRAMd slice needs only search.
- Returns JSON-formatted text from tool calls, so the adapter can parse search results.
- Requires SearXNG's JSON API to be enabled.
- Dependencies include FastMCP, httpx, uvicorn, python-dotenv, trafilatura, and a direct GitHub-pinned `pete-mcp-core` dependency. There is no PyPI release in the reviewed README; installation is from a Git tag/source.
- The repository is active, with dependency updates observed on 15 December 2026.

**Assessment:** Permissive license and active maintenance, but materially more dependencies and feature surface than the first slice needs. The direct Git dependency and non-PyPI installation path also add avoidable packaging work.

### Candidate C — `Knuckles-Team/searxng-mcp`

Repository: https://github.com/Knuckles-Team/searxng-mcp  
Package: https://pypi.org/project/searxng-mcp/

**Fit**
- MIT license and Python >=3.12, so compatible with Python 3.14.
- Has STDIO support and a `searxng-mcp` console entry point.
- Depends on `scion-sdk[mcp]`; its documentation describes an ecosystem with additional graph/agent functionality and an embedded SearXNG mode.
- The package's dependency and deployment story is more involved than the single search capability needed here.

**Assessment:** Permissive license, but the additional framework and embedded-engine surface make it a poor fit for a deliberately small first Integration.

### Candidate D — `88plug/searxng-mcp`

Repository: https://github.com/88plug/searxng-mcp

**Assessment:** Not selected for further evaluation. Its published metadata uses the Functional Source License (FSL-1.1-ALv2), and its dependency set includes substantial unrelated functionality such as Playwright, PDF extraction, tokenization, and additional web-serving components.

### Other transport/runtime options

- `ihor-sokoliuk/mcp-searxng` is a Node-based wrapper. Exclude it to avoid introducing Node/npm solely for this first slice.
- Some Python wrappers found in the search are Streamable-HTTP-only or require additional local services. They do not improve on the focused STDIO candidates above.

## 4. Current recommendation and unresolved decision

Technically, Candidate A (`danchev/searXNG`) is the smallest and most direct existing Python STDIO wrapper found. It matches the existing Python runtime and provides exactly one `web_search` MCP capability.

However, it is AGPL-3.0-or-later, while the parent task previously called for a permissively licensed wrapper. Do not silently waive that preference or adopt the dependency without the user's decision.

If AGPL is not acceptable, Candidate B is the closest permissively licensed alternative reviewed, but its dependency and packaging footprint is larger. Another option would be to implement a very small first-party SearXNG MCP server, but that changes the premise from reusing an existing wrapper and should be considered only if the user prefers it.

## 5. Launch contract to carry into the next slice

Once a candidate is accepted, the next slice must verify the exact installed executable and launch it as a directly managed child process:

- Use STDIO; MCP protocol traffic exclusively uses child stdin/stdout.
- Keep diagnostics/logging on stderr. Never merge stderr into the MCP protocol stream.
- Pass the configured SearXNG base URL explicitly. Do not rely on a public default instance.
- SearXNG must be reachable from the sandboxed child and expose its `/search` JSON endpoint.
- Install/pin the wrapper in a controlled Python environment before launch. Do not run `uvx`/package resolution on every connection or make runtime startup depend on reaching PyPI.
- Launch through the existing WSL Bubblewrap/process substrate, reusing its applicable process ownership and cleanup facilities. Do not reuse the plugin-specific host handshake or plugin JSON-RPC methods.
- The wrapper needs outbound HTTP access to the configured SearXNG endpoint. The current sandbox grants network access as a boolean; this is a known coarse boundary, not endpoint-level filtering.
- The wrapper should not need permission to spawn child processes when launched directly by the trusted application.

The next slice must inspect the exact current launcher callers and tests before extending any process-launch contract.

## 6. Tasklist

### Research and selection

- [x] Identify Python SearXNG MCP wrappers with STDIO support.
- [x] Inspect candidate package metadata, licenses, Python requirements, transports, and runtime dependencies.
- [x] Inspect the smallest candidate's actual MCP tool/result implementation and SearXNG HTTP behavior.
- [x] Compare a permissively licensed alternative and identify its additional dependency/packaging cost.
- [ ] User decides whether the AGPL-3.0-or-later Candidate A is acceptable, or whether the permissive-license preference must remain strict.
- [ ] Record the selected wrapper and pinned version/source.

### Slice acceptance

- [ ] One wrapper is selected with license explicitly accepted.
- [ ] Its supported Python version includes the project's WSL Python 3.14 runtime.
- [ ] STDIO is confirmed as the launch transport, with stdout reserved for MCP messages.
- [ ] Its SearXNG endpoint requirements and JSON API configuration are documented.
- [ ] The installation/launch command can be executed without package downloads during connection startup.
- [ ] The parent task and next slice link to this decision; no implementation work has leaked into this slice.

## 7. Progress

- [x] Candidate research and source inspection complete.
- [x] Technical recommendation recorded.
- [ ] Awaiting license preference and final wrapper selection.
- [ ] After acceptance, create Slice 02 for the minimal MCP subprocess launch/connection contract.

## 8. References

- danchev wrapper README and package metadata: https://github.com/danchev/searXNG and https://pypi.org/project/searXNG/
- Pete Builds wrapper README and package metadata: https://github.com/pete-builds/mcp-searxng
- Knuckles-Team wrapper README and package metadata: https://github.com/Knuckles-Team/searxng-mcp
- Existing betterVRAMd sandbox/Tool audit: [parent task §3](TB_INTEGRATION_CONNECTIONS_TEMP.md)
