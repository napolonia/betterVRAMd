# P9 — Remaining Work and Active Handover

**Branch:** `vmm-sleep-wake`  
**Status:** ACTIVE · P9 functional CLI acceptance, direct-chat UX, interactive `/tools`, and first standalone Toolbox/Integration inventory presentation pass are user-validated; latest fast regression gate is green; remaining work is final CLI visual/feel polish and documentation closeout  
**Last consolidated:** 2027-01-02

**Purpose:** This is the current source of truth for what is complete and what remains. Older sections below retain implementation history; where their status or next-action wording conflicts with this handover, this handover wins.

> **Start here in every P9 session.** Read this document first. Consult `docs/P9_TOOLBOX_CLI_SLICES_TEMP.md` only when implementation history or detailed contracts are needed.

## Today's handover

### Latest regression checkpoint — fast Python/JavaScript gate: PASS (2027-01-02)

The user chose to keep development moving rather than wait for the two slow API modules, each of which takes more than 30 minutes.

- Python command:
  ```bash
  .venv/bin/python -m pytest --ignore=tests/test_api_server.py --ignore=tests/test_conversation_api.py
  ```
- Result: **3,043 passed in 131.01s (2:11), zero failures**.
- JavaScript command: `node --test tests/*.js`.
- Result: **193 passed, 0 failed**.
- The two excluded modules, `tests/test_api_server.py` and `tests/test_conversation_api.py`, were deliberately not included in this latest fast gate because of their long runtime. Do not block bounded CLI work on rerunning them. Revisit them only if a change materially touches those API areas or during a separately planned final regression run.
- This is the latest broad regression checkpoint, not a claim that the two excluded modules passed against the current code state. Earlier historical API-module results remain recorded below.


### 0. Latest checkpoint — `/tools` compact/expanded presentation: PASS (2027-01-02)

The final CLI visual-and-feel pass has started with the interactive chat Tool inventory. This bounded slice is implemented and user-validated.

- `/tools` and `/tools list` now show a compact inventory with each Tool's friendly name and effective chat state (`ENABLED` / `DISABLED`).
- `/tools --expanded` and `/tools list --expanded` preserve the detailed diagnostics: global setting, chat override/inheritance, availability, blocker reasons, and dependency/runtime details.
- `/tools help` and `/help` document the expanded form.
- Tab completion offers `--expanded` after `/tools` and after `/tools list`.
- User validation: `.venv/bin/python -m pytest tests/test_cli_chat_terminal.py tests/test_cli_inference.py -q` → **33 passed in 7.09s**.
- Live validation: user ran `vramd chat -n 512` and inspected `/tools --expanded`; output correctly distinguished enabled/disabled Tools, plugin-runtime-not-ready status and dependency readiness. User explicitly confirmed Tab completion works.
- Implementation commits: `494b9ff`, `72dee59`, `7619b74`, `04ae31d`, `ac1beec`.

The direct `vramd chat` versus `vramd shell` input-history/output-presentation slice remains accepted:
- User validation: **60 passed in 12.09s** across `test_cli_chat_terminal.py`, `test_cli_chat_commands.py`, `test_cli_inference.py`, and `test_cli_shell.py`.
- Live direct-chat check confirmed Up/Down input history, command completion after `/`, `/tools` component completion, `/help`, `/model`, `/model -h`, `/tools`, and clean `/exit`.
- The quiet-mode fix remains accepted: no startup DEBUG/INFO lifecycle logs in quiet chat or one-shot run; interactive prompt and generated response remain visible.
- Earlier implementation checkpoint: `cfb895894235a7b73ca3a17317d230764264dc39` (`style(cli): format chat readline helpers`).

**Do not reopen:** the corrected extreme model-memory/sleep lifecycle issue, quiet-mode suppression, native CLI Tool invocation, ephemeral CLI session semantics, direct-chat history/completion, or the accepted `/tools` compact/expanded behavior unless new contradictory evidence appears. Continue GitHub-only implementation on `vmm-sleep-wake`, with no new branch and no Desktop Commander.

### 1. Latest bounded slice — standalone Integration inventory completeness: PASS (2027-01-02)

The user's live CLI review exposed a real inventory gap, not just a formatting issue:

- Global `integrations list` previously enumerated only Integration components whose catalogue resolution was already `ready`. Configured instances belonging to a blocked Integration (the user's `web.search/searxng-mcp/default`) were therefore omitted even though `integrations show` could inspect the instance and report `blocked`.
- The global response also supplied no per-component readiness, so the CLI printed the unhelpful phrase "Component readiness: reported by Runtime Owner inventory".

Implementation:
- `c48af2b` — global Integration inventory now includes configured instances for all Integration components, including blocked ones, and returns readiness/error/blocker details keyed by `plugin_id/component_id`. Instance enumeration remains read-only and uses `require_ready=False`; no readiness/authorization or mutation guard is weakened.
- `a413b6a` — CLI list renders each instance's actual component readiness and blocker detail; the show view also includes blocker detail.
- `4033daf` — regression test for global inventory retaining a blocked configured Integration and its readiness details.
- `7061dcc` — CLI regression test for rendering blocked inventory readiness and blockers.

**User validation: PASS**
- Focused command: `.venv/bin/python -m pytest tests/test_toolbox_application_context.py tests/test_cli_toolbox_inventory.py -q` → **57 passed in 10.07s**.
- Live `vramd toolbox integrations list` now shows both mock Integration instances as ready and `web.search/searxng-mcp/default` as enabled, configuration-valid, and `blocked` by `web.search/searxng-engine`.
- This closes the inventory completeness issue. The observed blocked state is reported, not modified.

### 2. Standalone Toolbox inventory presentation: PASS (2027-01-02)

The standalone `manage list/show/components` output has received its first hierarchy/readability pass. The original repeated per-component unknown-readiness presentation was replaced with a single command-level statement that live readiness was not queried; declared package/component information remains available in the standalone read-only inventory.

Implementation:
- `2e119a6` — headings and indentation for `manage list/show/components`; clearer separation of declared inventory and live runtime/readiness.
- `618813c` — clarify the offline readiness comment/semantics.
- `b0b1ebc` — update presentation regression assertions.
- `fc1f58b` — rename the readiness presentation test to reflect the not-queried contract.

**User validation: PASS**
- Focused command: `.venv/bin/python -m pytest tests/test_cli_toolbox_inventory.py -q` → **37 passed in 4.02s**.
- Live validation: user re-ran `manage list`, `manage show web.search`, `manage components`, and the package-filtered components view. Headings, indentation, dependency hierarchy and the single live-readiness explanation were clear.
- The user rechecked Integration `list/show` and filtered listing; the output remains clear and correctly distinguishes enabled state, configuration validity, and component readiness/blockers.
- The Web Search Integration remained visible as enabled/configuration-valid and blocked by `web.search/searxng-engine`. This is a readiness observation, not a presentation defect; no configuration or package state was changed.
- Standalone inventory remains read-only and does not attach to/start the Runtime Owner.

Next focused command if this area is modified again:
```bash
.venv/bin/python -m pytest tests/test_cli_toolbox_inventory.py -q
```

### Historical validation checkpoint — earlier code state (2027-01-02)

The following earlier run included both API/conversation modules. Retain it as historical evidence only; the latest fast checkpoint above is the current regression gate.

**Broad Python selection (all tests except the two slow API modules):**

Command:
```bash
.venv/bin/python -m pytest tests --ignore=tests/test_api_server.py --ignore=tests/test_conversation_api.py
```

Result:
```text
3009 passed in 133.96s (0:02:13)
```

**API and Conversation API modules:**

Command:
```bash
.venv/bin/python -m pytest tests/test_api_server.py tests/test_conversation_api.py
```

Result:
```text
395 passed in 5934.54s (1:38:54)
```

Both previously excluded modules therefore passed. They are slow, but they are not untested. The user observed that these tests create many `bwrap` processes which remain until pytest exits, when they are cleaned up. Do not misreport these as leaked after pytest completion. Avoid rerunning the two modules without a concrete reason because of their nearly 99-minute runtime and process accumulation during the run.

**Full JavaScript suite:**

Command:
```bash
node --test tests/*.js
```

Result: **193 passed, 0 failed, 0 skipped**.

The 3,009-test broad selection and 395-test API/conversation selection are separate and together cover the Python suite reported in this handover. The older 3,387-test full-suite result predates the latest native CLI Tool changes and is historical only.

### 2. What is complete

**CLI package update workflow**
- The single package update command is `vramd toolbox manage update`; it updates a package as a whole, whether it provides Tools, Integrations, or both.
- Guided confirmations, orderly package-owned runtime shutdown, active-use blocker handling, bounded dependency diagnostics, safe retry classification, local archive validation and cleanup recovery are implemented.
- Dependency ownership, Integration usage leases, mutation guards/barriers, compatibility checks and rollback safety remain fail-closed.
- A committed external consumer dependency is not treated as transient active use and does not trigger a pointless retry.
- Live Tool package install, update and uninstall acceptance succeeded, including both keep-data and delete-data uninstall options. The live update of `mock.integration.tool` to v0.1.1 succeeded.
- Updating the separate Integration provider package remains correctly fail-closed while another installed package has a committed dependency on its provider. This accepted protection must not be weakened.

**CLI native Tool invocation**
- CLI chat builds the canonical per-session Tool catalogue and dispatches native Worker Tool calls through the Runtime Owner's trusted invocation path.
- Authorization, approvals, Integration selection/configuration, leases, cancellation and lifecycle protections are reused.
- Tool calls, results, approvals and chat history remain ephemeral in the current CLI session. No ConversationDatabase conversation, WebUI History entry, persistent Tool events or persistent CLI approval decisions are created.
- Tool results and errors are printed in the terminal before being returned to the Worker. MCP text blocks are human-readable; structured results are formatted as JSON. `--quiet` suppresses the display.
- The user has live-tested the Web Search Tool round-trip: actual results were displayed, returned to the same Worker turn, and inference resumed to produce the final answer. The earlier poor answer was due to an insufficient `-n` generation budget, not a Tool dispatch or Web Search defect.
- **Native CLI Tool calling is corrected and accepted. Do not reopen it as an outstanding issue.**

**Runtime Owner / CLI lifecycle**
- CLI chat starts auto-start Tools according to persisted Auto-start settings and uses the manager-owned Runtime Owner.
- Runtime Owner lifecycle, CLI session cleanup, Tool availability scope and package cleanup/recovery behavior have focused and broad regression coverage.

**Tool availability rule**
- A Tool must not be exposed to the model unless it is enabled and has a usable Integration backend. Selection eligibility and execution readiness remain distinct. This is the intended contract, not an open question.

### 3. Agreed remaining work: live acceptance, then documentation reconciliation

The next phase is **acceptance-led, not implementation-led**. Do not assume the earlier Integration-connection concern is still a defect. Exercise the current CLI in live use, record the observed behaviour, and let concrete results determine whether any code changes are needed.

The working method is interactive and incremental:
- The assistant supplies one bounded test sequence at a time.
- Each sequence includes its purpose, prerequisites, exact commands to run, a ticklist of expected observations, and what output/state the user should report.
- The user runs the commands and returns the results before the next sequence is issued.
- The assistant records each sequence as passed, failed, blocked, or requiring clarification, with concise evidence and any relevant logs.
- Do not invent command syntax. First establish the available command surface from the current CLI help/usage and repository implementation, then provide exact commands appropriate to the user's setup.
- Prefer read-only checks first. Mutating tests must state their effects and cleanup/rollback expectations before the user runs them. Avoid destructive operations against useful user data.

#### Live acceptance checklist

Run these as separate, reportable sequences. The order can be adjusted when prerequisites or safe test fixtures require it.

1. **CLI startup and inventory**
   - [ ] CLI starts in the intended standalone/API state without unexpected traceback or ownership conflict.
   - [ ] Toolbox/package inventory is readable and consistent.
   - [ ] Tool and Integration availability/readiness is accurately represented.
   - [ ] Disabled Tools or Tools without a usable Integration backend are not exposed to the model.
   - [ ] Report any discrepancy between CLI output and WebUI state.

2. **Integration connections and selection**
   - [ ] List and show existing Integration connections.
   - [ ] Add/update a disposable test connection where safe; verify validation and persistence.
   - [ ] Enable/disable and remove a disposable test connection where safe.
   - [ ] Check global defaults and any-chat selection behaviour.
   - [ ] Check chat-scoped selection/configuration only through the supported CLI surface, if exposed.
   - [ ] Confirm blocked dependencies and unusable connections fail safely and are explained accurately.
   - [ ] Capture any actual connection failure, state mismatch or unexpected Tool exposure with relevant logs.

3. **Toolbox settings and Tool configuration**
   - [ ] Inspect global Integration defaults and Tool preferences.
   - [ ] Check Auto-start master and per-Tool Auto-start behaviour.
   - [ ] Check Tool availability and summary preferences.
   - [ ] Inspect and, where safe, change manifest-declared Tool configuration.
   - [ ] Verify validation, persistence and preservation of unrelated/reserved configuration.
   - [ ] Restore any temporary setting changes after the test.

4. **Package build, inspect and lifecycle**
   - [ ] Build/inspect a suitable local package using the supported CLI commands.
   - [ ] Install a disposable test package.
   - [ ] Update a test package and verify the resulting version/state.
   - [ ] Uninstall a disposable test package with keep-data and delete-data policies where safe.
   - [ ] Verify invalid archive paths are rejected before Runtime Owner attachment or mutation.
   - [ ] Verify active-use and committed-dependency blockers are correctly distinguished and fail closed.
   - [ ] Confirm recovery/cleanup behaviour does not leave partial or unsafe state.
   - [ ] Do not attempt to bypass or weaken the accepted committed provider-dependency blocker.

5. **Runtime lifecycle and CLI/WebUI coexistence**
   - [ ] Check Runtime Owner start/stop behaviour through the supported commands.
   - [ ] Check component start/stop and Force Shutdown only against safe test components.
   - [ ] Check CLI attachment to a WebUI-owned Runtime Owner.
   - [ ] Confirm the CLI does not take ownership of or shut down the WebUI-owned Runtime Owner.
   - [ ] Check expected contention/blocker behaviour for simultaneous or overlapping operations.
   - [ ] Confirm shutdown and cleanup leave no unintended running test processes.

6. **CLI chat and native Tool round-trip**
   - [ ] Start an ephemeral CLI chat session and verify no persistent ConversationDatabase/WebUI History conversation is created.
   - [ ] Verify the model sees only enabled Tools with usable backends.
   - [ ] Exercise an approved native Tool call and verify the result is displayed and returned to the same Worker turn.
   - [ ] Check structured and MCP text result rendering.
   - [ ] Check a safe Tool error/denial path and its terminal explanation.
   - [ ] Check cancellation and `--quiet` behaviour where practical.
   - [ ] Verify the session ends cleanly and does not persist CLI-only Tool events or approval decisions.

7. **Final cross-surface acceptance**
   - [ ] Recheck CLI and WebUI Toolbox state after the preceding tests.
   - [ ] Confirm settings, package state, Integration state and Runtime Owner ownership are consistent.
   - [ ] Record any remaining limitations explicitly rather than treating them as silent passes.

For every sequence, record: date/build or commit tested, exact commands, expected observations, actual observations, pass/fail/blocked status, relevant output/log excerpts, and cleanup performed. Do not mark an item passed merely because a command exited successfully if the expected state was not verified.

### Live acceptance log — 2027-01-02

**Baseline reported by user:** branch `vmm-sleep-wake`, commit `a27b7b50` (`packages update`), working tree clean.

**Sequence 1 — CLI startup and inventory: PASS**
- The user ran `toolbox --help`, Manage/Integrations/Settings help, `manage list`, `manage components`, and `settings show`.
- Help and inventory output rendered correctly. The standalone inventory explicitly reported that live runtime state was not queried; component readiness was correctly labelled unknown in that read-only inventory.
- Existing settings observed: global Tool Auto-start enabled; `mock-test-tool` globally enabled with Auto-start disabled; `mock.integration.tool/mock-test-tool` globally disabled; Web Search globally enabled with Auto-start and any-chat authorization enabled. No settings were changed.
- Preserve these settings during subsequent acceptance.

**Sequence 2 — Integration connections and selection: IN PROGRESS**
- The user listed and inspected `mock.integration/multi-connection/north-test` and `.../East`. Both configurations were valid and component readiness was reported ready; north-test is enabled, East is disabled. Preserve East's disabled state.
- Global defaults initially showed the mock Tool selected on `north-test`, with Tool and Integration ready. Web Search initially showed `blocked/default` with `tool_not_ready`.
- The Web Search Integration instance `web.search/searxng-mcp/default` exists, is enabled, and has valid configuration. Its first readiness observation was blocked.
- A later fresh CLI invocation at 11:04:16 reported the Web Search Integration ready; the following defaults listing reported `selected/default`, with both Web Search Tool and Integration ready. Earlier blocked and later ready observations are both retained; treat readiness as transient/unresolved until checked against the continuously running WebUI-owned Runtime Owner. Do not claim a root cause or change configuration based on these observations.
- The user inspected the SearXNG `settings.yml` and `searxng.log` under `~/.local/share/vramd/plugin-data/service-data/prv_9e361491b9e902b100dd/`. The log contains repeated engine-specific setup/registration errors, including engines requiring `general.contact_url`, plus bot-detection header warnings. No fatal process exit or definitive Managed Service startup failure was established from the supplied excerpt. Do not treat individual engine registration errors as proof that the SearXNG service is unavailable.
- The user ran `vramd toolbox integrations list --plugin web.search --component searxng-mcp --debug` at 11:01:35; it reported readiness blocked, then the manager stopped cleanly.
- The user subsequently started `python -m vramd.api` at 11:03:42. Startup completed, the API listened on `127.0.0.1:8765`, and the supplied WebUI request log excerpt shows successful HTTP 200 responses for the page and Toolbox/runtime/config endpoints. The user then displayed `toolbox --help`; this confirms command help only, not the live WebUI integration state.
- No package, connection, default, or Tool settings were modified during this sequence.

**Next acceptance action:** while the WebUI API process remains running, inspect the WebUI Toolbox Integration connection/default state and Web Search Tool readiness. Compare it with the latest CLI output without changing anything. Then continue the remaining Sequence 2 checks only where safe. Record any mismatch with the exact UI state and contemporaneous Runtime Owner/API logs.


**Sequence 2A — Integration mutation command help: PASS**
- The user ran `add`, `update`, `enable`, `disable`, `remove`, `defaults set`, and `defaults clear` help.
- All seven displayed expected positional/options usage and exited normally. No state was changed.
- Repository manifest inspection confirms `mock.integration/multi-connection` is a configuration-only test Integration with required `profile_label` (string, 1–80 chars) and `region` (north/south/east/west), with no external-service operations. Use a uniquely named disposable instance for the lifecycle test; preserve existing `north-test` and disabled `East`.


**Sequence 2B — Create and inspect disposable Integration: PASS**
- Created `mock.integration/multi-connection/p9-acceptance-20270102` using a temporary JSON config (`profile_label: P9 acceptance test`, `region: south`).
- CLI reported creation successful and enabled by default.
- `integrations show --quiet` confirmed Integration type `mock.config`, enabled, configuration valid, migration not required, readiness ready, and both supplied non-secret values persisted exactly.
- `integrations list --plugin mock.integration --component multi-connection` showed the new connection alongside the existing instances. `north-test` remained enabled and `East` remained disabled; both remained configuration-valid and ready.
- Manager/Runtime Owner started and stopped cleanly for each standalone invocation. No unrelated state was changed.
- Disposable connection remains present for the next enable/disable and removal checks.


**Sequence 2C — Enable/disable Integration connection: PASS**
- Disabled `mock.integration/multi-connection/p9-acceptance-20270102`; CLI confirmed the transition.
- A separate `show --quiet` invocation confirmed `Enabled: no`, configuration still valid, and the saved label/region unchanged.
- Re-enabled the same connection; CLI confirmed the transition.
- A separate `show --quiet` invocation confirmed `Enabled: yes`, configuration valid, readiness ready, and saved configuration unchanged.
- Each standalone invocation started and stopped Manager/Runtime Owner cleanly. Existing `north-test` and `East` were not touched.
- Disposable connection remains enabled pending removal test.


**Sequence 2D — Remove disposable Integration: PASS**
- Removed `mock.integration/multi-connection/p9-acceptance-20270102`; CLI confirmed removal.
- A separate list invocation confirmed the disposable connection is absent.
- Original connections remain unchanged: `East` disabled and `north-test` enabled; both configuration-valid and ready.
- Manager/Runtime Owner started and stopped cleanly for both invocations.
- Temporary JSON file was created at `/tmp/bettervramd-p9-integration.json`; remove this local test file during acceptance cleanup if it is still present.


**Sequence 2E — Global default selection eligibility: PASS (rejection guard)**
- Initial defaults inventory confirmed the Mock Test Tool global default was `north-test`; Tool and Integration were ready.
- Attempted to set disabled connection `East` as the global default. Runtime Owner rejected it with `Selected Integration instance is not available for this Tool.`
- A subsequent defaults inventory confirmed the global default remained `north-test`; Tool and Integration remained ready.
- This is expected eligibility protection, not a defect: disabled connections cannot be selected as a Tool's default. No state change occurred. Web Search remained blocked as previously observed; cause is deferred until the full acceptance pass is complete.


**Sequence 2F — Clear global default and observe fallback: PASS**
- `defaults clear mock.integration.tool/mock-test-tool mock.integration/multi-connection` succeeded.
- Subsequent defaults inventory showed `selected/north-test [source: automatic]`, with Tool and Integration still ready.
- Clearing the explicit global selection therefore falls back to the available eligible `north-test` connection automatically. Web Search remained blocked as previously observed; cause remains deferred until the full acceptance pass is complete.


**Sequence 2G — Restore explicit global default: PASS**
- Re-set the Mock Test Tool global default to `north-test`; CLI confirmed the selection.
- Subsequent defaults inventory confirmed `selected/north-test [source: global]`; Tool and Integration ready.
- The original explicit global selection is restored. Web Search remains in its previously observed blocked state.


**Sequence 3A — Toolbox settings read-only baseline: PARTIAL**
- `toolbox settings --help` listed `show`, `auto-start`, and singular `tool` subcommands.
- `toolbox settings show` completed and reported Global Tool Auto-start enabled. Existing per-Tool preferences were displayed: Test Tool enabled (auto-start off, any-chat off, summaries on); Mock Test Tool globally disabled (auto-start off, any-chat off, summaries default/effectively off); Web Search enabled (auto-start on, any-chat on, summaries on).
- Package-runtime sandbox defaults were all null.
- The attempted `toolbox settings tools --help` returned an invalid-choice error because the command is singular `tool`. No settings were changed.


**Sequence 3B — Settings command structure: PASS**
- Global master command exposes `auto-start enable|disable`.
- Per-Tool settings expose `availability`, `auto-start`, `summary`, `config`, and `any-chat`.
- Help inspection made no changes. Nested command syntax will be inspected before any reversible mutation.


**Sequence 3C — Preference action structure: PASS**
- Global master enable/disable actions accept only standard CLI flags.
- Per-Tool availability and auto-start expose enable/disable; summary exposes enable/disable/default; any-chat exposes authorize/revoke.
- Help inspection made no changes. The next check will inspect nested action arguments and Tool config commands before selecting a reversible toggle.


**Sequence 3D — Nested preference arguments: PASS**
- Availability, Auto-start, and summary actions all require the Tool identifier as `PLUGIN/COMPONENT`; no additional mutation arguments are required.
- Any-chat authorization requires an explicit `--confirm`; revoke does not.
- Tool config supports `show` and `set`; `set` merges a JSON object into package configuration.
- Help inspection made no changes. The next step is to inspect config subcommands, then exercise a reversible summary preference while preserving all existing values.


**Sequence 3E — Tool config command arguments: PASS**
- Config `show` takes `PLUGIN/COMPONENT`.
- Config `set` takes `PLUGIN/COMPONENT JSON_FILE`; the command help confirms JSON-file input.
- Help inspection made no changes. Before any config mutation, inspect the current package configuration and manifest-declared fields.


**Sequence 3F — Current Tool configuration and settings: PASS**
- Mock Test Tool package configuration is currently an empty object: `{}`.
- Settings baseline remains unchanged: global Auto-start enabled; Test Tool available with summary enabled; Mock Test Tool unavailable with summary preference default/effectively disabled; Web Search available with Auto-start and any-chat authorization enabled, summary enabled.
- All package-runtime sandbox defaults remain null. No changes were made.


**Sequence 3G — Enable Tool-result summaries: PASS**
- Enabling summaries for `mock.integration.tool/mock-test-tool` succeeded.
- Settings inventory confirmed only that Tool's summary preference changed to `enabled (effective enabled)`; its availability remained disabled, Auto-start and any-chat remained disabled, and all other Tool preferences/global settings were unchanged.
- Restoration to `default` is the next step; do not treat this test as complete until verified.


**Sequence 3G — Restore Tool-result summary default: PASS**
- Reset Mock Test Tool summary preference to manifest `default`; CLI confirmed `manifest default`.
- Settings inventory confirmed `default (effective disabled)` restored. All other Tool preferences and global settings remained unchanged.
- The reversible summary-preference test is complete; no lasting settings changes.


**Sequence 3H — Disable global Auto-start: PASS (restore pending)**
- Global Auto-start disable command succeeded.
- Settings inventory confirmed the global master is disabled while per-Tool preferences remained unchanged, including Web Search Auto-start enabled.
- Restore global Auto-start to enabled and verify before closing this sequence.


**Sequence 3H — Restore global Auto-start: PASS**
- Global Auto-start was re-enabled successfully.
- Settings inventory confirmed the master is enabled and all individual Tool preferences match the original baseline.
- Reversible global Auto-start test complete; no lasting settings changes.


**Sequence 3I — Enable per-Tool Auto-start: PASS (restore pending)**
- Enabling Auto-start for `mock-test-tool/test_tool` succeeded.
- Settings inventory confirmed only Test Tool's individual Auto-start changed to enabled; global master stayed enabled, Web Search remained enabled, and all other preferences were unchanged.
- Restore Test Tool Auto-start to disabled and verify before closing this sequence.


**Sequence 3I — Restore per-Tool Auto-start: PASS**
- Test Tool Auto-start was disabled successfully after the enable test.
- Settings inventory confirmed Test Tool returned to disabled; global Auto-start remained enabled and every other preference matched baseline.
- Reversible per-Tool Auto-start test complete; no lasting settings changes.


**Sequence 3J — Disable Test Tool availability: PASS (restore pending)**
- Availability disable command succeeded.
- Settings inventory confirmed Test Tool availability disabled; its Auto-start remained disabled, global Auto-start remained enabled, and all other Tool preferences were unchanged.
- Restore Test Tool availability to enabled before continuing.


**Sequence 3J / 3K — Availability and Any-chat authorization batch: PASS**
- Test Tool availability was restored to enabled.
- Mock Test Tool Any-chat authorization was enabled with explicit `--confirm`; the CLI displayed the expected warning that declared actions become available in every chat without per-chat action approval prompts.
- Any-chat authorization was then revoked.
- Final settings inventory matched the original baseline: Test Tool available, Mock Test Tool unavailable with Any-chat disabled, global Auto-start enabled, Web Search settings unchanged, and all summary preferences unchanged.
- No lasting settings changes.


**Sequence 4A — Package management CLI surface: PASS with command-surface clarification**
- `manage --help` exposes `install`, `update`, `uninstall`, `list`, `show`, and `components`.
- `build` and `inspect` are not `manage` subcommands; their help invocations correctly returned invalid-choice errors. This is a command-surface clarification, not a lifecycle failure.
- Install/update/uninstall help rendered expected arguments and safety options, including keep-data/delete-data and explicit confirmation.
- Inventory listed the four installed packages and six declared components/dependencies. Standalone component readiness correctly reports unknown because readiness belongs to the active Runtime Owner.
- No package or configuration state changed.


**Sequence 4 — Package build, inspection and lifecycle: ACCEPTED**
- The user confirmed the three existing archives in `dist/` are correct and have been installed previously: `mock-integration.bvrplugin`, `mock-integration-tool.bvrplugin`, and `web-search.bvrplugin`.
- Archive inspection was intentionally skipped; no unzip utility was available, and no additional archive check was needed given the user's prior installation validation.
- Existing live acceptance evidence already records successful Tool package install, update and uninstall, including keep-data and delete-data policies; committed provider-dependency protection remains accepted.
- The current CLI help confirms install/update/uninstall interfaces and safety options. `build` and `inspect` are not `manage` subcommands; local package build/inspect are separate CLI surfaces.
- No package operation or state change was performed in this acceptance sequence.


**Sequence 4B — Inspect built package archives: PASS**
- The user ran `vramd toolbox package inspect` against all three existing archives in `dist/`.
- All three inspections reported valid packages and explicitly confirmed that no files were extracted and no package code was executed.
- `mock-integration-tool.bvrplugin`: `mock.integration.tool` v0.1.3; one Tool component; two files.
- `mock-integration.bvrplugin`: `mock.integration` v0.1.1; one Integration component; two files.
- `web-search.bvrplugin`: `web.search` v0.2.3; Tool, Integration and Service components; nine files.
- The package command surface is `toolbox package`, separate from `toolbox manage`; top-level help describes it as build/inspect. No package was installed or changed.
- Version observations: the inspected Web Search archive is v0.2.3 while the installed inventory previously reported v0.2.2; the mock Integration archive is v0.1.1 while installed inventory previously reported v0.1.0. These are simply archive-versus-installed version observations, not defects or a request to update packages.


**Sequence 5A — Standalone Runtime Owner lifecycle: PASS, with existing readiness observation**
- WebUI/API was not running. Before the CLI checks, `ps` showed no `vramd` or Runtime Owner processes.
- `vramd shell --help` rendered the interactive shell options successfully.
- `toolbox integrations list` started the Manager and Runtime Owner, returned the two expected mock connections (East disabled; north-test enabled), then logged `betterVRAMd manager stopped`.
- `toolbox integrations defaults list` independently started the Manager and Runtime Owner, returned the explicit global mock Tool default `north-test` with Tool and Integration ready, then stopped the Manager cleanly.
- The Web Search default remained blocked with `tool_not_ready`; record this as an existing readiness observation only. No investigation during acceptance.
- After both invocations, `ps` again showed no `vramd` or Runtime Owner processes. No orphaned process was observed.
- No settings or Integration configuration were changed.


**Sequence 5B — Status command and interactive shell lifecycle: PASS**
- `vramd status --help` rendered the expected human-readable/JSON and diagnostic options.
- `vramd status` started the Manager, reported a healthy running application with six registered models, no active/retained model or Worker, scheduler enabled and idle, and no last error; Manager shutdown was logged cleanly.
- Before shell launch, no `vramd` or Runtime Owner processes were present.
- `vramd shell` displayed its banner and prompt. The `help` command rendered the top-level command catalogue, and `exit` returned to the parent shell normally.
- After shell exit, no `vramd` or Runtime Owner processes remained.
- No model, package, Integration, or settings state was changed.


**Sequence 5C — WebUI/CLI process coexistence: PASS**
- With WebUI/API running, the user captured all matching `vramd` PIDs, ran `toolbox integrations list --quiet` with output redirected, then captured PIDs again.
- Before and after PID sets were identical: `295151,295164,295181,295182,295183,295195,295196,295197`. No matching process was added or removed.
- The user confirmed the WebUI remained responsive and working normally after the CLI invocation.
- A separate invocation of the same quiet Integration inventory command returned exit code `0`.
- Together these observations confirm successful CLI execution without disrupting the WebUI process tree or its Runtime Owner. No orphaned process was observed and no state was changed.


**Sequence 6A/6B — CLI chat help, startup, Tool catalogue and exit: PASS with availability observations**
- `vramd chat --help` displayed the supported model, force, response-token, debug, color and quiet options; it documents `/tools`, `/clear`, and `/exit`.
- Started an ephemeral CLI chat using `qwen2.5-0.5b-instruct-q4_k_m` with `-n 128`. Manager and Runtime Owner startup completed; model chat prompt appeared.
- `/tools` displayed the session Tool catalogue:
  - `mock-test-tool/test_tool`: globally enabled, but unavailable because its plugin runtime was not running.
  - `mock.integration.tool/mock-test-tool`: globally disabled; its Integration dependency was reported ready and globally selected.
  - `web.search/web-search`: globally enabled and ready; SearXNG MCP Integration and Engine Service were both reported ready.
- The user exited with `exit`; Manager shutdown was logged cleanly and the shell returned normally.
- These are recorded as live availability observations only; no settings were changed and no readiness cause was investigated during acceptance.


**Sequence 6D — CLI quiet mode: FAIL (output suppression not effective)**
- Ran `vramd chat -m qwen2.5-0.5b-instruct-q4_k_m -n 128 --quiet` while WebUI/API remained running.
- Despite `--quiet`, DEBUG/INFO startup and metadata-cache logs were emitted. The chat banner/prompt did not appear before the user interrupted with Ctrl-C; Manager then stopped cleanly.
- Retried without `--quiet`: normal chat banner and prompt appeared, a short user prompt produced a visible assistant response, and `exit` stopped the retained Worker and Manager cleanly.
- The ordinary chat path therefore worked. The quiet-mode suppression contract was not met. No investigation during acceptance.


**Sequence 6E — Ctrl-C cancellation during active inference: PASS**
- Started CLI chat with `qwen2.5-0.5b-instruct-q4_k_m`, `-n 512`, submitted a longer virtual-memory explanation prompt, then pressed Ctrl-C during generation.
- Runtime Owner acknowledged cancellation for the active inference request.
- Worker received SLEEP 2.0 and confirmed sleeping; CLI reported `Inference interrupted; exiting chat.`
- CLI then stopped the owned llama.cpp Worker process group and Manager cleanly. The session exited rather than returning to the prompt; no orphan was reported in the captured output.
- No investigation or state changes.

**Sequence 6F — CLI chat Tool catalogue and chat-scoped availability overrides: PASS**
- In a direct `vramd chat` session, `/tools help` returned the supported usage string. There is no dedicated `/tools help` command; note as a CLI discoverability/polish observation, not a functional failure.
- `/tools list` displayed all three installed Tools with global/chat availability and dependency/runtime readiness details.
- Enabling globally disabled `mock.integration.tool/mock-test-tool` was correctly rejected: a chat cannot activate a globally unavailable Tool. No persistent setting changed.
- Disabling globally enabled `mock-test-tool/test_tool` made the chat override explicit; resetting it restored inheritance from the global setting.
- Enabling `mock-test-tool/test_tool` then showed it as enabled in this chat but still unavailable because its plugin runtime was not running. Reset restored global inheritance. The other Tools remained unchanged.
- These checks confirm chat overrides do not bypass global availability or runtime readiness. No persistent settings changed.
- User clarified that the difference in feel between direct `vramd chat` and `vramd shell` concerns interactive terminal UX (Up-arrow input history and cleaner output), not Tool permissions or inventory. Carry this forward as a CLI polish observation.


**Sequence 6G — CLI chat ephemerality / WebUI History isolation: PASS**
- After exiting the direct CLI chat session, the user refreshed WebUI History and confirmed that no additional conversation entry had been created.
- Confirms this CLI chat remained ephemeral and did not add a persistent WebUI History conversation.


**Sequence 7 — final cross-surface acceptance: IN PROGRESS (Settings match; remaining views pending)**
- The user ran CLI `toolbox settings show`, `toolbox integrations list`, `toolbox integrations defaults list`, and `toolbox manage list` while checking WebUI Toolbox.
- CLI settings match the WebUI Settings view: global Auto-start enabled; Test Tool globally enabled with Auto-start and any-chat disabled and result summaries enabled; Mock Integration Test Tool globally disabled with Auto-start/any-chat disabled and summary default/effective disabled; Web Search globally enabled with Auto-start, any-chat and result summaries enabled.
- WebUI reports Test Tool package runtime not ready and execution blocked, consistent with the CLI chat readiness observation. Its component dependencies are ready.
- CLI Integration inventory: East disabled and valid; north-test enabled and valid; Web Search default connection enabled and valid. CLI defaults: Mock Integration Test Tool selects north-test globally with Tool/Integration ready; Web Search selects default globally with Tool/Integration ready.
- CLI package inventory: mock-test-tool v1.0.3; mock.integration v0.1.0; mock.integration.tool v0.1.3; web.search v0.2.2.
- User supplied the WebUI Settings view only so far. WebUI Integrations/defaults and Manage package/version views remain to be compared before Sequence 7 can be closed.


**Sequence 7 — final cross-surface acceptance: PASS (with documented sandbox-policy limitation)**
- The user supplied the WebUI Toolbox Integrations and Manage views. They agree with the preceding CLI inventories and settings.
- Integrations: Mock Multi-Connection is ready; East remains disabled with its original east profile; north-test remains enabled with its original north profile; Web Search's default connection remains enabled and ready. Global defaults match CLI: Mock Integration Test Tool selects north-test; Web Search selects default.
- Manage package versions match CLI exactly: mock-test-tool v1.0.3; mock.integration v0.1.0; mock.integration.tool v0.1.3; web.search v0.2.2.
- WebUI runtime state shows Mock Test Tool package runtime stopped and Web Search plus SearXNG Engine Service running. This is compatible with the earlier CLI `manage list` output, which explicitly does not query live runtime state. Integration process state is not exposed by the WebUI inventory.
- WebUI Manage displays the package-runtime and Integration/Service sandbox launch policies. It explicitly notes that persistent global defaults and per-plugin overrides are not yet wired into runtime settings; the CLI settings inventory currently reports all global sandbox defaults as null. Record this as a known sandbox-policy implementation limitation, not a cross-surface state mismatch. P9.6 sandbox policy administration remains outstanding.
- No unintended changes to settings, Integration connections/defaults, package inventory or versions were observed. Sequence 7 cross-surface comparison is complete.


### P9 live acceptance consolidation and confirmed follow-ups — 2027-01-02

All seven live acceptance areas have now been completed. Sequences 1–7 and the detailed checkpoints above record the actual commands and user-observed outcomes. Final cross-surface comparison found no unintended changes to Toolbox settings, Integration connections/defaults, package inventory or versions.

**Confirmed functional acceptance:** Integration connection CRUD and default selection; Toolbox Tool preferences and restoration; package archive inspection and previously accepted package lifecycle; Runtime Owner lifecycle and CLI/WebUI coexistence; CLI chat startup, native Tool invocation/result round-trip, chat-scoped availability overrides, cancellation, and ephemeral-session isolation. Do not reopen these accepted areas without new contradictory evidence.

**Consolidated observations for post-acceptance investigation/polish:**
1. **CLI chat `--quiet` — confirmed failure:** startup DEBUG/INFO logs still reach the terminal, and the quiet session did not display the normal chat banner/prompt before the user interrupted it. The ordinary non-quiet chat path worked. Investigate this first.
2. **Direct chat vs shell terminal UX — polish:** the user reports that `vramd shell` provides Up-arrow input-history recall and cleaner output compared with direct `vramd chat`. This is a presentation/input UX observation, not a Tool permission or inventory difference.
3. **`/tools help` discoverability — polish:** no dedicated help handler; the unsupported form returns the usage string prefixed with an error. The supported usage itself is displayed.
4. **Test Tool runtime readiness — observed limitation:** globally enabled Test Tool is selectable, but its package runtime is not ready/running, so actions cannot execute. WebUI Manage confirms the package runtime is stopped. Investigate only after the quiet-mode issue and only if needed to close the runtime-readiness acceptance question.
5. **Web Search readiness fluctuation — unresolved observation:** an earlier standalone CLI check reported the Web Search Integration/Tool blocked, while later standalone and chat checks reported it ready. No cause established during acceptance.
6. **Summary generation validation fallback — unresolved observation:** one dedicated summary generation failed output validation after a retry; canonical assistant output was preserved and used as fallback. No defect established.
7. **Sandbox policy administration — known outstanding work:** WebUI Manage reports persistent global defaults and per-plugin overrides are not wired into runtime settings; CLI currently shows null global sandbox defaults. P9.6 remains outstanding. This is not a cross-surface mismatch.

### CLI quiet-mode failure — root cause and bounded fix submitted (2027-01-02)

**Root cause:** the CLI main dispatcher creates the Manager before invoking the inference handler. Although `handle_chat()` and `handle_run()` call `run_with_manager(..., suppress_console_logs=True)`, those calls receive the already-created Manager; the existing-Manager branch does not apply configuration updates. The outer `vramd.cli.main` dispatch had not requested console-log suppression, so startup/lifecycle logs reached the terminal.

**Fix submitted on `vmm-sleep-wake`:**
- `44bbd3e` — the outer CLI dispatch now requests console-log suppression for `run` and `chat`, before Manager creation. File logging remains enabled through the existing configuration behaviour.
- `3cec0dc` — quiet interactive chat retains the `You> ` input prompt when stdin is a TTY, while continuing to suppress the welcome banner and interactive notices. Non-interactive/piped input remains prompt-free.
- `5115201` — regression test for the quiet interactive prompt.
- `3843d71`, `ce54f59`, `37614eb` — regression test that outer dispatch requests log suppression for both inference commands, plus import formatting correction.

**User validation pending:**
- Focused tests: `.venv/bin/python -m pytest tests/test_cli_execution.py tests/test_cli_inference.py -q --tb=short`.
- Live quiet chat: `.venv/bin/python -m vramd chat -m qwen2.5-0.5b-instruct-q4_k_m -n 128 --quiet`. Expected: no DEBUG/INFO startup/lifecycle logs on the terminal; visible `You> ` prompt; assistant result and errors remain visible; `/exit` exits cleanly.
- Live quiet one-shot inference: `.venv/bin/python -m vramd run --quiet -m qwen2.5-0.5b-instruct-q4_k_m -n 32 "Reply with one short sentence."`. Expected: no console lifecycle logs/progress, but the model result remains visible and the command exits cleanly.

**Validation passed — user-reported (2027-01-02):**
- Focused tests: `38 passed in 5.39s` for `tests/test_cli_execution.py` and `tests/test_cli_inference.py`.
- Live quiet chat: no startup DEBUG/INFO logs or welcome banner; visible `You>` prompt; `/tools` inventory remained visible; `exit` returned cleanly. The Tool inventory is intentional interactive command output, not lifecycle logging.
- Live quiet one-shot inference: no startup/lifecycle logs or progress; generated response remained visible; command returned to the shell cleanly.

**Status: accepted.** The original quiet-mode failure is resolved. No further work on this issue is needed unless a regression appears. No investigation of the other consolidated observations is in scope for this slice.
 No investigation of the other consolidated observations is in scope for this slice.


**Post-acceptance order (updated 2027-01-02):** the quiet-mode failure is fixed and user-accepted; the direct-chat versus shell input-history/output-presentation slice is also complete and user-accepted (60 focused tests passed). Continue the remaining distinct CLI visual-and-feel polish in bounded slices, beginning with Toolbox inventory readability. Continue the remaining distinct CLI visual/feel polish (prompts/confirmation flows, help/discoverability and cross-command output consistency), then reconcile the detailed P9 slice document and complete P9 closeout. Do not repeat accepted work without new contradictory evidence.


### Standalone CLI acceptance follow-up — 2027-01-02

**Sequence 2 standalone check: PARTIAL PASS; Web Search readiness BLOCKED**
- The user ran both commands with the WebUI/API stopped:
  - `python -m vramd toolbox integrations list --plugin web.search --component searxng-mcp`
  - `python -m vramd toolbox integrations defaults list`
- Both invocations independently initialized the Manager and started the Toolbox Runtime Owner. Both then logged `betterVRAMd manager stopped` before returning to the shell. This confirms the standalone command lifecycle for these read-only operations; no WebUI/API process was required.
- The Web Search Integration instance `web.search/searxng-mcp/default` is enabled and configuration-valid, but readiness is **blocked**.
- The global defaults command reports `web.search/web-search -> web.search/searxng-mcp`, `blocked/default`, `tool_not_ready`; both Tool and Integration are blocked.
- The mock Tool remains selected on `north-test`, with Tool and Integration ready.
- This reproduces the Web Search readiness blocker in standalone mode. It is not merely a WebUI/CLI state mismatch. The previous transient ready observation is superseded by this repeatable standalone blocked observation for the current checkpoint.
- No settings, connections, defaults, or package contents were changed.

**Next diagnostic:** inspect the Runtime Owner's detailed readiness/blocker diagnostics for the Web Search Service → Integration → Tool dependency chain. Do not change settings or package versions until the actual blocker reason is visible.

### 4. Confirmed-issue handling

- If live testing reveals a defect, reproduce it and inspect actual state/logs before changing code.
- Make only a bounded fix for a confirmed issue, then repeat the relevant live sequence and run focused regression tests.
- Preserve the Tool exposure rule, provider ownership, active Integration leases, Runtime Owner mutation guards/barriers, authorization and rollback safety.
- Do not redesign the accepted committed-dependency blocker.
- Do not reopen accepted native CLI Tool invocation or package-update work without new contradictory evidence.

### 5. Final CLI visual-and-feel polish

The CLI visual-and-feel/usability pass is an explicit final P9 deliverable. It was previously deferred and must not disappear from the remaining-work list.

After functional live acceptance is stable, review and polish the terminal experience, including:
- [ ] Consistent output hierarchy, spacing and formatting.
- [ ] Readable inventory/status displays, tables and long values. The interactive chat `/tools` inventory is complete: compact default output plus `--expanded` diagnostics and Tab completion were user-validated (33 focused tests passed). Standalone Toolbox `manage list/show/components` received a first presentation pass in commits `2e119a6` and `618813c`: package sections now have explicit headings/indentation, component dependency details have a consistent hierarchy, and unavailable live readiness is described once as not queried rather than repeated as per-component unknown. Matching regression assertions were updated in `b0b1ebc`. **User live visual validation: PASS** (2027-01-02). Integration `list/show` output remains unchanged and was rechecked as readable.
- [ ] Clear, consistent success, warning, blocker and error messages.
- [ ] Interactive prompts and confirmation flows.
- [x] Help text, command discoverability, terminology and examples. The first argument/action-help pass covers Integration list/show/add/update, Integration defaults set/clear, global Auto-start actions, Tool availability/Auto-start/summary actions, Tool config show/set, and any-chat authorization. Implementation commits: `fee04d0` and formatting follow-up `fae3a52`; help-output regression coverage: `94b1311`, with whitespace-normalized help capture hardened in `3eb86ad`. **User validation: PASS (2027-01-02)**. Focused test: `.venv/bin/python -m pytest tests/test_cli_toolbox_inventory.py -q` → **38 passed in 2.98s**. User also live-reviewed the relevant nested `--help` screens and confirmed the descriptions were readable and clear.
- [ ] Consistent behaviour across interactive and non-interactive/quiet modes.
- [ ] Overall coherence and finish compared with the WebUI Toolbox, while respecting terminal constraints.

This is a distinct acceptance stage. Do not mix broad cosmetic changes into functional defect fixes. Capture the user's visual/interaction feedback and address it in bounded slices.


### Help and command discoverability: PASS (2027-01-02)

- User live-reviewed Integration add/update, Integration defaults set/clear, global Auto-start, Tool summary, Tool config set, and any-chat authorization help. Argument descriptions and action semantics were clear; no command behavior or confirmation semantics changed.
- Focused validation: `tests/test_cli_toolbox_inventory.py` → **38 passed in 2.98s**.
- The regression test normalizes captured argparse help whitespace before checking descriptions, avoiding terminal-width-dependent line-wrap failures (`3eb86ad`).
- Implementation commits: `fee04d0`, `fae3a52`; test commits: `94b1311`, `f2a3610`, `c0248de`, `3eb86ad`.

### 6. Reconcile P9 documentation

After live acceptance, any confirmed fixes, and the CLI polish pass:
- Update this roadmap with the exact live-test results and validation evidence.
- Reconcile `docs/P9_TOOLBOX_CLI_SLICES_TEMP.md` so detailed slice statuses and next actions agree with the current accepted state.
- Reconcile other active P9 handover references, including `docs/TODO_NOW_TEMP.md` where relevant.
- Mark superseded historical status/next-action sections clearly; retain useful implementation history without allowing it to contradict the current handover.
- Ensure the final P9 remaining-work list reflects only genuinely outstanding work.
- Record final functional and presentation acceptance separately.

### 7. Validation guidance and constraints

- No new branch. Continue on `vmm-sleep-wake`.
- Use GitHub for repository inspection and edits. Do not use Desktop Commander. The user pulls and runs local tests/builds/live checks.
- Keep changes bounded and avoid speculative cleanup.
- Do not change CLI chat/run into persistent conversations. CLI remains ephemeral, with one active CLI chat session.
- Do not weaken authorization, provider ownership, Integration leases, Runtime Owner mutation guards/barriers or rollback safety.
- Do not claim tests passed until the user reports the result.
- Do not rerun the 395 API/conversation tests by default. They passed, but take 98m54s and accumulate `bwrap` processes until pytest exits.
- Functional live acceptance comes before cosmetic polish; both come before final P9 documentation reconciliation.


---

## 1. Current position

P9 is the work to make `vramd toolbox` a complete terminal administration surface for the existing WebUI Toolbox, using the same domain services and persistent stores. CLI operations must work independently of the WebUI/API process. Runtime state and package mutations must be owned and coordinated by the persistent Runtime Owner, not inferred from persisted settings or obtained by calling the WebUI API.

The Runtime Owner architecture and a substantial portion of its operation surface are implemented. The Runtime Owner is an application-managed process: the manager starts it, owns its child process handle, and shuts it down with the application. CLI commands may attach to an already-running WebUI-owned instance, but must not take over its shutdown. The remaining work is primarily:
1. finish the current API-to-owner boundary audit and validate the latest shared recovery change;
2. connect the remaining Manage lifecycle commands to the Runtime Owner and prove safe standalone semantics;
3. finish and validate the remaining Settings CLI commands;
4. run integrated standalone acceptance.

P9 must be completed before resuming P6 C3 Tool activation/invocation work.

## 2. Historical status snapshot (superseded)

> **Historical snapshot only.** This table predates the latest CLI package lifecycle acceptance, native CLI Tool invocation, and the 3,009-test post-change Python run. It is retained as implementation-history context and is not the current status. Use **Tomorrow's handover** at the top of this document for current completion state and next actions.

Statuses in this older table distinguished user-validated work from code that was implemented but not yet validated.

| Area | Status | What that means |
|---|---|---|
| P9.0.1 shared package install service | **Complete · user-validated** | Shared local package transaction service and CLI recovery-before-Manage preflight exist. |
| P9.0.2 shared update/uninstall transactions | **Service extraction implemented** | Shared update/uninstall transaction operations exist. CLI update/uninstall are still API-backed and are not standalone-ready. |
| P9.0.3 Runtime Owner and API boundary | **Implemented · final audit/validation in progress** | Persistent owner, authenticated client/facade, RPC dispatch, Integration/Service/Tool lifecycle ownership and many settings operations are implemented. Latest API recovery delegation still needs focused validation. |
| P9.1 CLI foundation/inventory | **Partially complete** | Local package build/inspect and owner-backed package/Tool inventory exist. Recheck all inventory/readiness output against the standalone contract. |
| P9.2.1 package build/inspect | **Complete · user-validated** | Both legacy and explicit build forms remain; inspect is read-only. |
| P9.2.2 Manage install | **Implemented · user-validated focused recovery tests** | Local shared-service install and recovery-before-install are in place. |
| P9.2.3 Manage update/uninstall | **Implemented · focused validation complete; live acceptance pending** | CLI uses standalone Runtime Owner operations with shared runtime/Integration safeguards. Live CLI update/uninstall with API stopped and API/CLI contention remain. |
| P9.2.4 Manage start/stop/Force Shutdown | **Manager lifecycle implemented · acceptance pending** | Runtime Owner startup/shutdown is manager-owned for API, CLI chat and shell. Remaining command-level lifecycle acceptance and live checks are tracked below. |
| P9.2.5 integrated Manage lifecycle acceptance | **Not started** | Depends on 2.3 and 2.4. |
| P9.3 Integration connection CRUD | **Complete · user-validated** | Owner-backed CLI list/show/add/update/enable/disable/remove. |
| P9.4 global Integration defaults | **Complete · user-validated** | Owner-backed list/set/clear. |
| P9.5.1 global and per-Tool preferences | **Complete · user-validated** | Auto-start master, availability, per-Tool Auto-start, summary preference/default reset and any-chat authorization. |
| P9.5.2 manifest-declared Tool configuration | **Implemented · user validation pending** | Owner-backed config show/set with schema validation and preservation of unrelated/reserved config. |
| P9.6 sandbox policy administration | **Not started** | CLI global policy, per-plugin overrides, effective display and reset. |
| P9.7 integrated parity/acceptance | **Not started** | Cross-surface and API-stopped acceptance, then permanent documentation reconciliation. |

Do not upgrade a status based only on implementation commits. User test output is the validation record.

## 3. Historical next-action checkpoint (superseded)

> **Do not follow this as the current next action.** The recovery/bootstrap work described here was an earlier checkpoint. The current handover and tomorrow's remaining work are listed at the top of this document.

The change is documented in the historical P9 file under **“Remaining API-side Toolbox references audit”**. Implementation commits recorded there:
- `d6bed32` — shared API recovery adapter and removal of API-owned duplicate recovery logic.
- `a551a6d` — startup/recovery regression tests.
- `6d0d0cf` — Tool-inventory preparation uses shared recovery.

User validation completed on 2027-01-01: the exact four-test selection passed **4 passed in 7.12s**.

Command used:

```bash
.venv/bin/python -m pytest \
  tests/test_api_server.py::test_api_startup_uses_shared_package_recovery_before_tool_auto_start \
  tests/test_api_server.py::test_api_startup_recovers_committed_plugin_removal \
  tests/test_api_server.py::test_api_startup_defers_credential_cleanup_when_secret_service_is_unavailable \
  tests/test_api_server.py::test_api_start_waits_for_an_in_progress_stop_then_restarts \
  -q --tb=short
```

The API-boundary audit is now unblocked.

Recent adjacent user validation already recorded in the historical document:
- Tool component settings read through Runtime Owner: **1 passed in 9.68s**.
- Native Worker summary preference, missing-manifest-default and inventory delegation selection: **3 passed in 29.48s**.
- Chat-scoped Tool availability owner/API selection: **8 passed in 23.02s**.
- Tool inventory application/client/facade/API selection: **7 passed in 70.04s**.
- Broad plugin suite after owner migrations: **1,225 passed in 60.15s**.

These are separate checkpoints, not substitutes for the four tests above.

## 4. Remaining work, in dependency order

### A. Finish P9.0.3 API/Runtime Owner boundary audit

After the immediate tests pass:

**Audit checkpoint — approval listing route**

- The API route `GET /v1/plugins/approvals` bypassed the existing `BetterVRAMdAPI.list_plugin_approvals()` adapter and read `plugin_action_authorization.list_approvals()` directly from the API-local application context.
- Changed the route to use the adapter. Normal persistent-owner execution now reads through the typed Runtime Owner facade; the explicit in-process lifecycle-owner compatibility path remains intact.
- Added `test_plugin_approval_api_delegates_listing_to_runtime_owner_adapter`.
- Implementation commits: `0b58d8c65aa0cc4b4e53053620787a740d531b74` (API route), `45fc4450df77ba85bdc5475ccec7331b3c65c4a5` (regression test).
- User validation completed on 2027-01-01: **2 passed in 16.65s**. The approval-listing route correction is now user-validated.

**Chat-scoped Integration selection/configuration-overlay audit**

The remaining direct API-to-store paths are:

- `GET /v1/plugins/integrations/selections?conversation_id=...`: builds the component catalog, lists Integration instances, and resolves both global and effective chat selection directly through the API-local `integration_config_store`.
- `POST /v1/plugins/integrations/selections` with `conversation_id`: builds the catalog, writes the chat selection, then resolves the effective selection in the API process.
- `DELETE /v1/plugins/integrations/selections` with `conversation_id`: clears the chat selection directly in the API process.
- `GET /v1/plugins/integrations/instances/{plugin}/{component}/{instance}/config-overlay?conversation_id=...`: resolves the Integration component and instance, reads the base config and sparse overlay, resolves effective config, and fingerprints it in the API process.
- `PUT /v1/plugins/integrations/instances/{plugin}/{component}/{instance}/config-overlay`: validates/persists the overlay and resolves the effective config directly in the API process.
- `DELETE /v1/plugins/integrations/instances/{plugin}/{component}/{instance}/config-overlay`: clears the whole overlay or one path and resolves the effective config directly in the API process.

The typed Runtime Owner surface initially had only Integration instance CRUD and global selection list/set/clear operations. The focused implementation below extends the canonical owner surface with chat-scoped selection and overlay operations.

**Adjacent API boundary regression-test cleanup (2027-01-01):** a subsequent focused run exposed two stale test expectations, unrelated to the chat-scoped Integration routes:
- The in-process application runtime deliberately receives an API adapter callback for Tool Auto-start, so `start_tool_components` is not a method bound to the runtime object. Updated the runtime-graph test to assert the callback delegates to the API adapter.
- The persistent Runtime Owner contract is `runtime_snapshot()`; the facade retains `plugin_runtime_snapshot()` only as a compatibility alias. Updated the API adapter test double to expose the canonical owner method.
- Test-only commits: `ef845cfd8dd2e59d2a603e3794d08200ccf46080` and `13029f1a69fb32a73c7bd010ebd94d398cdc5089`.
- Follow-up local result: the snapshot fixture correction passed; the first revised graph test still failed because it invoked real plugin discovery without an installed-plugin fixture. Corrected it again to stub `runtime.start_plugin_components` and verify the graph callback delegates to that runtime operation. Test commit: `91413951285493703697a537bf6128c0236b8a13`.
- User validation completed: the two corrected runtime-graph/owner-fixture tests passed (**2 passed in 5.51s**).

**Boundary conclusion:** these are normal-path domain operations, not HTTP adaptation. The API retains request-shape validation, conversation existence checks, URL/path parsing, and HTTP error/status mapping. Catalog construction, instance lookup, selection resolution/mutation, overlay validation/persistence, effective-config resolution, and fingerprinting now execute inside the Runtime Owner/application context.

**Implementation checkpoint (2027-01-01):**
- Extended `ToolboxApplicationContext` with chat-scoped selection set/clear and overlay get/put/clear operations. Chat selection listing now returns the existing global/effective response shape and `chat_override_active`.
- Added owner application dispatch operations, typed Runtime Owner client methods, and facade methods.
- Added API adapters for both the persistent owner and the explicitly injected in-process compatibility path.
- Replaced all six direct API-local selection/overlay paths with those adapters. The API still validates request shape and conversation existence, parses the instance URL, and maps Integration errors to HTTP responses.
- Preserved blocked-dependency selection readability and overlay resolution with `allow_unready=True`; no disabled-connection behavior was changed.
- Added route-delegation, API-adapter, application-dispatch, and typed-client tests.
- Implementation commits: `ba7ddaa` (context operations), `f773f11` (application dispatch), `d7ef48e` (typed client), `44acaa6` (facade), `00c7113` (API adapters), `24b824f` (route delegation).
- Test commits: `475b291`, `725a226`, `fdb4f88`, `ee524f1`, `3e944d5`.
- Follow-up compatibility fix: `e2876f8` preserves the no-argument global-list adapter contract for existing narrow test doubles.
- **User validation completed on 2027-01-01:** the eight-test focused command initially reported 7 passed and one stale expected-call-shape failure. After correcting that test expectation in `a8a10d6`, the isolated failing test passed (**1 passed in 3.71s**). Together these results validate all eight focused tests. The chat-scoped Integration selection/config-overlay slice is now user-validated.

Focused validation command:
```bash
.venv/bin/python -m pytest \
  tests/test_api_server.py::test_integration_chat_config_overlay_api_reads_merges_and_resets_paths \
  tests/test_api_server.py::test_integration_selection_api_supports_global_defaults_chat_overrides_and_reset \
  tests/test_api_server.py::test_integration_selection_api_remains_readable_when_dependency_is_blocked \
  tests/test_api_server.py::test_integration_selection_api_rejects_disabled_or_undeclared_instances \
  tests/test_api_server.py::test_chat_integration_selection_and_overlay_routes_delegate_to_runtime_owner \
  tests/test_api_server.py::test_api_global_integration_selection_adapters_delegate_to_injected_runtime_owner \
  tests/test_toolbox_application.py::test_application_dispatches_global_integration_selection_operations \
  tests/test_toolbox_runtime_owner_client.py::test_typed_owner_client_maps_global_integration_selection_operations_to_rpc \
  -q --tb=short
```

**Conversation-deletion Integration overlay cleanup boundary**

The conversation DELETE route previously reached through `owner.manager.integration_config_store.clear_chat_config_overlays()` after the conversation database committed the deletion. This bypassed the canonical Runtime Owner in persistent-owner execution.

Implementation now delegates bulk cleanup through the owner/application boundary:
- Added `ToolboxApplicationContext.clear_chat_integration_config_overlays()`, which invokes the existing store bulk-delete method and returns the removed count.
- Added the `toolbox.integration-config-overlay.clear-conversation` application operation, typed client method, and Runtime Owner facade method.
- Added the API adapter for persistent-owner execution and the explicit in-process compatibility path.
- Replaced API-local store access in the DELETE route with the adapter. Conversation deletion remains in the API. Overlay cleanup remains best-effort after deletion: failures are logged and do not change the successful deletion response.
- Added application-dispatch, typed-client, API-adapter, and conversation-delete success/failure regression coverage.
- Implementation commits: `21c7587` (context), `00817ef` (application), `590ba97` (client), `2d51358` (facade), `7b394c2` (API).
- Test commits: `fac792b` (application), `382084a` (client), `8efda1b` (API tests).
- **User validation completed on 2027-01-01:** focused command passed (**5 passed in 37.00s**). Conversation-deletion Integration overlay cleanup is now validated.

Focused validation:
```bash
.venv/bin/python -m pytest \
  tests/test_api_server.py::test_conversation_delete_cleans_integration_config_overlays \
  tests/test_api_server.py::test_conversation_delete_succeeds_when_integration_overlay_cleanup_fails \
  tests/test_api_server.py::test_api_global_integration_selection_adapters_delegate_to_injected_runtime_owner \
  tests/test_toolbox_application.py::test_application_dispatches_global_integration_selection_operations \
  tests/test_toolbox_runtime_owner_client.py::test_typed_owner_client_maps_global_integration_selection_operations_to_rpc \
  -q --tb=short
```

Preserve the established behavior: conversation existence/deletion remains API/database work; cleanup is owner-held and best-effort. Do not change disabled-connection behavior.

**Approval mutation boundary identified and implemented (2027-01-01)**

The three approval mutation routes (`approve-once`, `remember`, and `revoke`) previously invoked `owner.plugin_action_authorization` directly in the API process. These operations mutate pending approval state or persistent authorization records, so they belong to the canonical Runtime Owner.

- Added `toolbox.approvals.approve-once`, `toolbox.approvals.remember`, and `toolbox.approvals.revoke` application operations.
- Added typed Runtime Owner client and facade methods.
- Added API adapters for persistent-owner and explicit in-process compatibility execution; remote authorization errors are translated back to `ActionAuthorizationError` to preserve HTTP status/error mapping.
- Replaced direct authorization-service access in the three HTTP routes. Request validation and HTTP response shaping remain in the API.
- Added application, client, API adapter, and route delegation tests.
- Commits: application `bdd90b3`; client `bb8f6fe`; facade `018caa1`; API `0dac21f`, `8e5ca8f`; tests `c168520`, `d135166`, `9814c9c`, `75bd6c2`.
- **User validation completed on 2027-01-01:** the focused six-test selection passed (**6 passed in 68.90s**). Approval mutation delegation is now user-validated.

Focused validation:
```bash
.venv/bin/python -m pytest \
  tests/test_api_server.py::test_plugin_approval_mutation_routes_delegate_to_runtime_owner_adapters \
  tests/test_api_server.py::test_api_approval_mutation_adapters_delegate_to_injected_runtime_owner \
  tests/test_api_server.py::test_plugin_approval_api_reviews_chat_scope_and_revokes_exact_action \
  tests/test_api_server.py::test_plugin_approval_api_rejects_unknown_pending_requests \
  tests/test_toolbox_application.py::test_application_dispatches_plugin_approval_mutations \
  tests/test_toolbox_runtime_owner_client.py::test_typed_owner_client_maps_approval_mutations_to_rpc \
  -q --tb=short
```

Preserve owner-only pending approval state and existing `ActionAuthorizationError` mapping. Do not move API-side conversation/tool-event continuation orchestration as part of this slice.

Next: continue Section 4A audit for remaining normal-path API access to Toolbox-owned state or lifecycle. The chat Tool approval-resolution path was inspected: when a persistent Runtime Owner is attached, `resolve_plugin_approval()` delegates the durable event/authorization/invocation transaction to `owner.resolve_tool_approval()` and uses the returned result only to resume the API-owned Worker/native Tool-protocol continuation. Its direct database/availability/authorization fallback is limited to the explicit no-owner embedded/fixture path. Preserve that compatibility path and the API-owned continuation registry; no change is indicated in this slice.

The `_build_chat_tool_catalog()` boundary has now been implemented and locally validated. Runtime Owner builds a fresh catalog snapshot from its installed Plugin discovery and canonical per-chat Tool availability service, returning model-facing definitions plus exact ephemeral-name-to-action bindings. The typed client validates the snapshot; the API reconstructs its existing `ModelToolCatalog` for inference and dispatch. The explicit embedded/test compatibility path dispatches through the local Toolbox application. Worker orchestration, queued catalog lifetime, function-name resolution, and continuation callbacks remain API-side. The existing builder still enforces fail-closed availability filtering and the 128-definition cap. Focused validation: the first run passed 11 tests and exposed a test-fixture branch-selection error in the API delegation test; after correcting the fixture to clear its injected lifecycle/runtime owner references, the isolated failing test passed (**1 passed in 15.06s**), completing the 12-test focused slice.

**Lazy Runtime Owner attachment during approval resolution (2027-01-01):** `resolve_plugin_approval()` previously selected the persistent Runtime Owner only when `_toolbox_runtime_owner` was already cached on the API object. A pending approval can survive an API restart, while owner attachment is lazy, so the first approval-resolution request after restart could incorrectly enter the API-local compatibility transaction. Updated the method to attach through `_get_toolbox_runtime_owner()` when a canonical installation state path exists and no explicit in-process lifecycle owner was injected. The explicit lifecycle-owner/pathless embedded fallback and API-owned Worker continuation delivery remain unchanged. Added `test_pending_approval_lazily_attaches_persistent_runtime_owner`.

The first implementation attempt placed the lazy attachment in `cancel_plugin_action()` rather than `resolve_plugin_approval()`; the focused regression exposed that placement error. The misplaced change was reverted and the attachment was moved to the approval resolver itself.

- Corrected implementation commit: `78c7552debd019b848f4efe09d9b14e9917b42f9`.
- **User validation completed on 2027-01-01:** the focused approval-resolution selection passed (**3 passed in 87.55s**), including the lazy-attachment regression, native Worker live-turn resume, and existing approval review/revoke behavior.

Validation command:
```bash
.venv/bin/python -m pytest \
  tests/test_api_server.py::test_pending_approval_lazily_attaches_persistent_runtime_owner \
  tests/test_api_server.py::test_native_worker_approval_resolution_reports_live_turn_resume \
  tests/test_api_server.py::test_plugin_approval_api_reviews_chat_scope_and_revokes_exact_action \
  -q --tb=short
```

**Lazy Runtime Owner attachment for Tool cancellation and Force Quit (2027-01-01):** the same API-restart gap also existed in `cancel_plugin_action()` and `force_quit_plugin_action()`. Both methods used the persistent owner only when it was already cached, then fell back to the API-local operation control. A live Tool process and its operation-control handle can remain in the persistent Runtime Owner after the API process restarts. Both methods now lazily attach to the persistent owner when the canonical installation state path exists and no explicit in-process lifecycle owner was injected. Pathless/explicit embedded compatibility behavior is unchanged.

- Implementation commit: `0acaaad03776f9751af7ce2cefc57ce6aaf5457b`.
- Regression tests: `test_tool_cancellation_lazily_attaches_persistent_runtime_owner` and `test_tool_force_quit_lazily_attaches_persistent_runtime_owner`.
- Test commit: `6d8ea089b1a4ce83860cadf35e8ec295bfa7f625`.
- **User validation completed on 2027-01-01:** focused selection passed (**5 passed in 148.31s**), covering both new restart cases, lazy approval resolution, persisted cancellation terminal event, and exact-event Force Quit API behavior.

Validation command:
```bash
.venv/bin/python -m pytest \
  tests/test_api_server.py::test_tool_cancellation_lazily_attaches_persistent_runtime_owner \
  tests/test_api_server.py::test_tool_force_quit_lazily_attaches_persistent_runtime_owner \
  tests/test_api_server.py::test_pending_approval_lazily_attaches_persistent_runtime_owner \
  tests/test_api_server.py::test_confirmed_tool_cancellation_persists_cancelled_terminal_event \
  tests/test_api_server.py::test_plugin_operation_force_quit_api_requires_exact_active_conversation_event \
  -q --tb=short
```
```bash
.venv/bin/python -m pytest \
  tests/test_api_server.py::test_tool_cancellation_lazily_attaches_persistent_runtime_owner \
  tests/test_api_server.py::test_tool_force_quit_lazily_attaches_persistent_runtime_owner \
  tests/test_api_server.py::test_pending_approval_lazily_attaches_persistent_runtime_owner \
  tests/test_api_server.py::test_confirmed_tool_cancellation_persists_cancelled_terminal_event \
  tests/test_plugin_operation_force_quit_api_requires_exact_active_conversation_event \
  -q --tb=short
```


**Section 4A audit conclusion (2027-01-01):** the remaining `vramd/api/server.py` references were traced to their call paths. Normal persistent-installation paths now delegate installed-package inventory/status, Tool catalog construction, Tool invocation and durable Tool event/approval transactions, Integration selection/config-overlay operations, approval listing/mutations, lifecycle operations, cancellation and Force Quit to the Runtime Owner/application context. The API retains HTTP validation/error mapping, chat/Worker orchestration and continuation delivery. Remaining direct service references are confined to explicit embedded/fixture compatibility adapters, injected lifecycle-owner paths, cleanup of caller-owned in-process runtimes, or the dedicated functional-test execution path. No further production-path ownership leak was identified in this audit pass.

The API-restart edge case for pending approvals, cancellation and Force Quit is covered by lazy persistent-owner attachment and user-validated regression tests. Startup/shutdown and rollback continue to distinguish a persistent owner attachment from a caller-owned compatibility runtime. No changes were made to deferred disabled-Integration connection semantics.

**Section 4A acceptance:** satisfied by the focused implementation/audit checkpoints recorded above. The full test suite remains independently tracked and is not implied by these focused validations.

**Historical transition note:** this was the next action at the time of the Section 4A audit. It has since been implemented and focused-validated as recorded in Section B. Follow the current handover at the top of this document for today's work.

### B. Complete P9.2.3 Manage update/uninstall as standalone operations

<badge color="success">IMPLEMENTED · FOCUSED VALIDATION PASSED · LIVE ACCEPTANCE PENDING</badge>

The CLI mutation path has been moved off the WebUI API and onto the existing persistent Runtime Owner operations. Do not rebuild package update/uninstall transactions.

Implemented:
1. `manage update` now runs local package-journal recovery and the target cleanup guard, then attaches through `ToolboxRuntimeOwnerFacade` and calls the typed `update_package()` operation with an absolute, owner-local package path.
2. `manage uninstall` follows the same recovery/cleanup sequence and calls typed `uninstall_package()`, preserving retain/delete data policy and cleanup-pending output.
3. Removed the CLI `ToolboxAPIClient`, `ToolboxRuntimeStatusClient`, API preflight, HTTP request construction, API authentication dependency and API endpoint configuration from package mutation.
4. Updated confirmation text/help. Update warns that the Runtime Owner may orderly-stop the package runtime. Uninstall still confirms explicitly; delete-data still requires typing the exact Plugin ID. Non-interactive calls fail closed without `--yes`.
5. The existing owner operations were audited rather than duplicated:
   - Update reserves the Plugin runtime mutation guard with orderly stop allowed, begins the Integration package-mutation barrier, captures active Managed Service references, and delegates dependency/ownership planning plus the journaled update/rollback to `PackageManagementService.update_package()`. Active dependent Service references remain blockers.
   - Uninstall reserves the Plugin runtime mutation guard, begins the Integration package-mutation barrier, captures active references, and delegates quarantine, dependency graph commit, registry mutation and configuration/credential cleanup to `PackageManagementService.uninstall_package()`. It also releases Managed Service dependencies and records cleanup-pending when cleanup cannot complete.
   - Both operations execute inside the persistent Runtime Owner, so API and CLI share the same live runtime graph, mutation guards and Integration leases/barrier. The package service's canonical Installation Manager operation lock serializes journaled package mutation/recovery across processes.
6. Extended the typed Runtime Owner client to use its long package-operation timeout for update and uninstall as well as install; the ordinary 2-second timeout remains for short control/status RPCs.
7. Added CLI regression coverage for owner dispatch, local recovery ordering, absence of WebUI configuration/API dependency, confirmation and cleanup-pending reporting. Existing application tests cover owner-side mutation guard/barrier ordering, active references and Managed Service release; typed client/facade tests cover RPC forwarding.

Implementation commits:
- `a7790fa03a8a56e7d3c9ea0915089d962fe06b29` — long timeout for package mutations.
- `73f8ef0a2dfa559eb24fd6caef9a18f120e9656a`, `8b8179f8d442e31e7a8e62f63a36b5be2d8e9d60`, `10761def086fb4e33f07fc7fe61ce69a2e0559b2`, `87c516c42f08fe48dab3425ac73228defd163353` — standalone CLI owner dispatch and removal of API dependencies/help cleanup.
- `47c52be370fe728171ecfc4204d61bf8c4bf3240`, `190ba57ed8ab63078e09b7a0502e89dae4df2e6a`, `d6e1cb23dd983ccfc992febeb5d26eb58e07e2b0`, `17c703c8f7a8c08d227743b2d2461f91d51d4241` — CLI regression coverage, including explicit non-interactive `--yes` use.
- `4046486c9d03269b3207b01b98e3c853c54cc24a` — long-timeout regression coverage.
- `3f535243ca765281e89884f206ea275469a1eaa0` — preserve zero-argument facade forwarding for global Integration selection listing.

**User focused validation completed on 2027-01-01:** the complete 76-test Section B selection passed (**76 passed in 8.57s**). The first run exposed a facade compatibility issue; after the forwarding fix above, the full selection passed.

Validation command:
```bash
.venv/bin/python -m pytest \
  tests/test_cli_toolbox_inventory.py \
  tests/test_toolbox_application.py::test_application_updates_package_inside_owner_runtime_mutation_guards \
  tests/test_toolbox_application.py::test_application_uninstalls_package_inside_owner_runtime_mutation_guards \
  tests/test_toolbox_application.py::test_application_uninstall_delete_policy_uses_owner_credential_store \
  tests/test_toolbox_runtime_owner_client.py::test_typed_owner_client_updates_package_with_owner_local_source_path \
  tests/test_toolbox_runtime_owner_client.py::test_typed_owner_client_uninstalls_package_with_explicit_data_policy \
  tests/test_toolbox_runtime_owner_client.py::test_typed_owner_client_uses_longer_timeout_for_all_package_mutations \
  tests/test_toolbox_runtime_owner_facade.py \
  tests/test_package_management_service.py \
  -q --tb=short
```

Focused validation is complete. Remaining acceptance: perform a live CLI update and uninstall with the WebUI/API stopped, plus confirm that API and CLI contend through the same live Runtime Owner guards. Do not mark P9.2.3 complete until those live checks are reported by the user.

Historical details: `P9_TOOLBOX_CLI_SLICES_TEMP.md`, sections **P9.2.3**, **Owner-side package uninstall operation**, **Owner-side package update operation**, and **CLI standalone package recovery regression coverage**.

### C. P9.2.4 Manage runtime lifecycle — manager registration implemented; acceptance pending

Add/complete:
- `toolbox manage start PLUGIN`
- `toolbox manage stop PLUGIN`
- `toolbox manage force-shutdown PLUGIN`

Requirements:
1. All operations go through the persistent Runtime Owner. No API HTTP fallback.
2. Preserve package-level lifecycle semantics and the full Tool → Integration → Managed Service dependency graph.
3. Preserve startup ordering, rollback, stop/reap guarantees, leases, process-sharing safety and uncertain-child fail-closed behavior.
4. Force Shutdown must retain dependency closure, active Tool operation interruption, durable terminal-event verification and explicit danger confirmation.
5. **Current approved lifecycle:** Runtime Owner lifetime follows the application manager. The manager starts it and shuts it down with the application. CLI chat/shell must register and use the same manager-owned component; a CLI attaching to a WebUI-owned instance must leave shutdown to the WebUI manager. No Runtime Owner may run independently after its owning application exits. (This supersedes the earlier one-shot persistence wording.)
6. Runtime status must be authoritative. If the owner cannot establish status, report unknown/error; never fabricate stopped/ready.
7. Test concurrent CLI/API operations and owner shutdown/restart behavior.

**Acceptance:** start/stop/Force Shutdown work with API/WebUI stopped, preserve dependency semantics, and obey application-scoped lifetime. A one-shot CLI invocation leaves no Runtime Owner or managed child processes running when it exits.

Historical details: `P9_TOOLBOX_CLI_SLICES_TEMP.md`, **P9.2.4** and Runtime Owner lifecycle/dispatcher sections.

### D. Finish P9.1 inventory/readiness consistency

**Synchronous Tool invocation RPC timeout correction (2027-01-01, implementation pending focused validation):**

The first live WebUI Tool invocation after the inventory fix timed out in the Runtime Owner IPC receive path while waiting for toolbox.tool.invoke. The typed client was sending this synchronous owner operation through its ordinary 2-second control-RPC client. The owner-side authorization/dispatch path can take longer (the invocation service's default authorization timeout is 30 seconds), while the API-side event-delivery loop polls the durable event separately.

- Added a dedicated tool_invocation_timeout client, defaulting to 60 seconds, and routed only toolbox.tool.invoke through it.
- Ordinary event reads, approval resolution, cancellation, Force Quit, status/control RPCs retain the short default timeout. Package operations and Auto-start retain their existing independent timeout clients.
- Added regression coverage asserting the Tool invocation request uses the dedicated timeout and does not change the other operation timeouts.
- Implementation/test commits are recorded in the latest branch history; focused validation is pending.

**Runtime Owner inventory response-envelope correction (2027-01-01, implementation pending user validation):**

Live API startup exposed that the component readiness catalogue and Tool inventory dispatcher operations returned raw lists, while the Runtime Owner IPC success contract requires a JSON object/Mapping. The owner therefore rejected both operations with `Runtime Owner operation returned an invalid result`, making `GET /v1/plugins/components` and `GET /v1/plugins/tools` unavailable.

- Changed both dispatcher results to the object envelope `{"items": [...]}`.
- Updated the typed client to validate and unwrap `items`, preserving the existing list return shape for API callers.
- Updated application-dispatch and typed-client regression fixtures.
- Implementation commits: `3f0e969afafaef0793611089ae1705032b64f763` (dispatcher), `f16b8d93f03da5751fa581836c0bd386006c92bc` (typed client), `61ed220ccca5e4e53e1bc41cdf1ee08cdd6e2c32`, `ddfc1cff9a7ded419b0b11f28d81990776942f4e`, and `96d0fde5d250cd1a8e67ea5c189f2e1f00a2d2f5` (tests).
- Focused validation and live API endpoint checks remain pending. Do not mark inventory/readiness consistency complete until user results are reported.

Revisit the original P9.1 checklist after the owner-backed package and Tool inventory migrations:
- `manage list/show/components` should use authoritative owner inventory/readiness where available.
- Clearly distinguish package installation state, component readiness, configured Integration instance enabled state, and actual process runtime state.
- Never label persisted enabled configuration as a running process.
- Report unknown when no live owner status can be obtained.
- Keep list output concise and show commands detailed/actionable.
- Verify orphan inventory and package detail behavior remain compatible.

Do not reopen already validated Integration connection CRUD or global Integration defaults unless a concrete regression requires it.

### E. Validate P9.5.2 manifest-declared Tool configuration

Run the focused Python selection already recorded in the historical section for P9.5.2. Verify:
- config show reads through the Runtime Owner;
- config set accepts a JSON object patch;
- invalid/unreadable/non-object input is rejected before owner startup/contact;
- schema validation remains owner-side;
- unrelated plugin config and reserved `bettervramd_*` fields survive;
- no secrets are accepted or printed.

No JavaScript tests are needed unless WebUI files change.

### F. Implement P9.6 sandbox policy administration

Implement:
- `toolbox settings sandbox show`
- global policy set for supported fields;
- per-plugin policy set with inheritance;
- per-plugin reset to global defaults.

Use existing Runtime Owner operations and sandbox policy store. Preserve exact supported fields, inheritance, validation, fail-closed defaults and effective-policy reporting. Explain that these policies apply to package-level Tool runtimes, not Integration/Managed Service processes. Do not overstate CPU/cgroup enforcement.

### G. P9.7 integrated acceptance and closeout

1. Check root/nested help and examples for consistency.
2. Check safe confirmations, non-interactive behavior and error messages.
3. Prove CLI mutations appear in WebUI and vice versa through shared stores.
4. Run Manage install/update/uninstall/start/stop/Force Shutdown with API/WebUI stopped.
5. Test owner attachment, concurrent API/CLI mutation, owner restart and recovery after interrupted package operations.
6. Run focused tests for each changed slice; only run broad suites when the accumulated change justifies it.
7. User runs final Python/JavaScript suites and interactive CLI acceptance.
8. Update permanent Toolbox architecture/implementation status documents with accepted behavior. Keep temporary handover documents temporary.

## 5. Architectural decisions and constraints to preserve

- Work only in `napolonia/betterVRAMd`, branch `vmm-sleep-wake`. Do not create a branch.
- Use GitHub for repository inspection and edits. The user runs local tests/builds/live checks. Do not use Desktop Commander.
- CLI and WebUI are independent applications. Neither may call the other or require the other's process.
- The persistent Runtime Owner owns live Toolbox lifecycle and authoritative runtime state. API and CLI are adapters/clients.
- Shared package-management services and persistent stores remain canonical. No CLI-only duplicate transaction/configuration format.
- Installation Manager recovery is journal-driven, idempotent and protected by the canonical operation lock. It must run from standalone CLI Manage operations, not only API startup.
- Preserve package mutation exclusion against active Plugin/Integration/Managed Service use. Do not weaken mutation guards to make CLI operations pass.
- Preserve the one authoritative Integration/Service process graph, leases, stop/reap guarantees, Force Shutdown semantics and cleanup-pending reporting.
- Persisted Integration instance enabled state is configuration, not process readiness.
- Keep chat-specific Integration overlays out of P9. They remain in Chat → Configure. Do not reopen deferred disabled-connection semantics unless explicitly requested.
- Keep P6 C3 per-chat Tool activation/invocation, chat approval UI and chat Tool activity out of P9.
- Do not add credential CRUD or secret command-line arguments. Keep secret values out of CLI output.
- No WebUI files changed means no JavaScript tests are required. Ask only for tests relevant to the changed files.
- Keep slices small. Record implementation separately from user validation. Never claim tests/live checks passed without the user's result.
- Provide bounded test commands; when useful, wrap shell snippets in `{ ...; } | wl-copy`.

## 6. Historical references

Use these for detailed design, implementation history, exact operation contracts and older test evidence:

- `docs/P9_TOOLBOX_CLI_SLICES_TEMP.md` — full P9 implementation history, operation contracts, owner RPC coverage, test checkpoints and previous CLI slices. Treat older status badges as historical unless this handover explicitly repeats their current status.
- `docs/TODO_NOW_TEMP.md` — general project handover and prior work. Its P6 material is not the active P9 roadmap.
- `docs/ARCHITECTURE.md`, `docs/ROADMAP.md`, `docs/DEVELOPMENT_STATUS.md`, and `docs/TOOLBOX/` — permanent architecture and project direction. Consult the relevant sections before changing ownership contracts.

**Historical next-session note superseded by the current handover above.** Preserve API-owned Worker continuation delivery and explicit embedded compatibility paths.


### Runtime Owner application-lifetime correction (2027-01-01)

The previous P9.2.4 requirement that a successful one-shot CLI `manage start` survive CLI exit was not an approved product decision and is superseded. betterVRAMd is one application: the application manager owns the Runtime Owner process and all package/Integration/Managed Service children. Manager shutdown must stop the Runtime Owner, which performs strict child cleanup before releasing its endpoint and singleton lock.

Implementation in progress:
- API entrypoint registers the Runtime Owner process as a manager-owned component before manager startup.
- CLI commands that use live Runtime Owner operations register the same component before manager startup; the normal CLI manager teardown then shuts down a Runtime Owner launched by that CLI invocation.
- A CLI attaching to a Runtime Owner already started by a live WebUI manager does not claim shutdown ownership.
- Client facades are attach-only; process launch belongs to the manager component.
- Startup rollback and shutdown failures retain strict Runtime Owner cleanup behavior.


### CLI chat Runtime Owner registration correction (2027-01-01)

The interactive CLI chat path also uses the Runtime Owner through its session-scoped `/tools` command. It now registers the Runtime Owner component before standalone chat manager startup. The long-lived `vramd shell` registers the component before starting its shared manager, and dispatches chat through that already-managed application. Thus `/tools` inventory and per-chat Tool overrides attach to a manager-started owner, and the owner is stopped when the standalone chat or shell application exits.


### CLI chat Toolbox Auto-start correction (2027-01-01)

CLI chat now invokes the Runtime Owner's existing `start_auto_start_tools()` operation after the manager has started and before accepting chat input. This applies the same persisted global and per-Tool Auto-start policy used by API startup. It does not implicitly start every globally enabled Tool: only Tools opted into Auto-start are eligible, and existing Integration selection/dependency readiness rules remain authoritative.


### Update-workflow scope clarification (2027-01-01)

The user confirmed that the intended update entrypoint is the single `vramd toolbox manage update` command. It updates an entire installed package, regardless of whether its manifest provides Tools, Integrations, or both. Do not conflate this with Integration instance configuration CRUD (`toolbox integrations update`), which is not the P9 update workflow. Stage 1 is scoped only to guided blocker handling for package update.


### Guided package-update blocker implementation (2027-01-01)

Implemented on `vmm-sleep-wake`:

- `integration_in_use` is now preserved when an Integration package-mutation barrier cannot stop a connection because an active operation holds its usage lease. A single underlying stop error is no longer hidden behind a generic package-stop error; the mutation barrier is still released on failure.
- `dependency_removal_blocked` now carries bounded blocker detail: blocker code, provider/resource identity where available, and the preview's explanation. The package transaction still aborts before creating/executing the replacement plan.
- `toolbox manage update` now recognizes those two blocker classes. Interactive users receive specific guidance and may confirm one retry after resolving the blocker. Non-interactive invocations, including `--yes`, never retry automatically and print instructions to resolve the blocker and rerun.
- The CLI does not stop or force-stop dependent packages. The package's own Plugin runtime and Integration processes remain governed by the existing Runtime Owner mutation guard/barrier. No separate Tool or Integration package-update command was introduced.

Implementation commits:
- `9db482d`, `67d7899` — preserve active Integration lease blocker code, including multiple leased connections.
- `8802e59` — include actionable package dependency-blocker details.
- `c2b2c4a` — guided CLI blocker explanation and one explicit retry.
- `37dfdea`, `20f4ac4` — Integration lease blocker regression coverage, including multiple active leases.
- `28fa3d6` — CLI blocker/retry regression coverage.
- `bb29545` — package dependency detail regression coverage.

**Validation status:** user-confirmed focused regression selection: **63 passed in 5.42s**. The next checkpoint is live CLI package-update acceptance, including a successful update and a safely blocked update/retry scenario. Do not mark Stage 1 fully complete until live acceptance is reported.


### Focused blocker regression validation (2027-01-01)

User ran the Stage 1 focused command:

```text
63 passed in 5.42s
```

This validates the focused CLI, Integration process runtime, package management service and Runtime Owner mutation-guard regression selection. Live CLI package-update acceptance remains the next checkpoint; broader Stage 2 suites follow it.

### Separate package-update confirmations (2027-01-01)

The interactive `toolbox manage update` flow now asks two independent questions: first whether to update the named package from the supplied archive, then whether to continue knowing the Runtime Owner may orderly-stop that package's runtime during replacement. Declining either cancels before package recovery or Runtime Owner attachment. `--yes` continues to bypass both prompts as the deliberate non-interactive confirmation path.

Implementation commits: `233fd3c` (CLI prompts), `17f055e` (regression assertion for both prompts). User should verify the two-prompt flow live; Stage 1 acceptance is still pending.

### Package-update retry workflow correction (2027-01-01)

The user clarified that the second confirmation already authorizes the Runtime Owner to orderly-stop the package's own runtime during replacement. The CLI must not ask a third time whether to retry after an active-use blocker. It now makes one automatic retry for the recognized `integration_in_use` and `dependency_removal_blocked` errors. The Runtime Owner's existing mutation guard/barrier remains responsible for orderly stopping the package's own runtime and Integration processes; the CLI does not stop dependent packages. If the automatic retry remains blocked, the command reports the blocker and exits with failure. Unexpected retry errors still propagate.

The retry is automatic for interactive and `--yes` invocations because both have already passed the applicable confirmation path. Regression tests now assert two confirmation prompts only, one automatic retry, clean reporting when the retry remains blocked, and no dependent-package force stop.

Implementation commits: `d164040`, `9c85ce7` (automatic retry after confirmed orderly-stop and clearer output); `ae5623b`, `c3c1a1e` (automatic retry regression coverage). Focused test execution and live CLI validation are pending.

### Tool-package update preview diagnostics (2027-01-01)

A live update attempt for `mock.integration.tool` passed both CLI confirmations and reached the Runtime Owner, but failed before transaction execution because the replacement install preview was non-executable. The previous combined error only said that both removal and replacement previews must be executable, hiding the actual dependency-resolution blocker.

- `333d2db` — report bounded structured blocker details from whichever update preview is non-executable, including component, requirement, provider/resource identity and message where available.
- `c003315` — regression test for replacement-preview blocker detail reporting.
- **Validation pending:** run the focused planner test and retry the Tool package update to capture the actual dependency blocker. No dependency guard or transaction safety check was relaxed.


### External package-owned provider retention during consumer update (2027-01-01)

The live Tool update diagnostic identified a planner bug rather than a malformed Tool manifest. The Tool requires `org.bettervramd.mock.integration`, whose installed provider record is supplied by the separate `mock.integration` package. When planning an update of the consuming Tool package, the removal preview released the Tool's last consumer edge and incorrectly marked that external package-owned provider as cleanup-eligible. The replacement snapshot consequently removed the provider, so dependency resolution could no longer reuse it and reported `provider_source_unavailable`.

- `0905e46` — retain a provider installation when its ownership is proven as `package-owned` by a different installed package. Releasing a consumer's last edge must not remove another package's provider declaration.
- `6419101` — add an end-to-end planner regression covering removal preview, replacement snapshot, and reuse of the external provider during package update.
- This does not relax supplier-package uninstall protection: removing the package that actually supplies the provider still checks all remaining consumers and blocks when required.
- **Validation pending:** rerun `tests/test_plugin_installation_manager_plans.py`, then retry the live `mock.integration.tool` update. No transaction or graph mutation occurred in the failed live attempt.


### Stable consumer-edge identity during package update (2027-01-01)

The next live Tool update attempt passed provider resolution and reached update-plan composition, where it failed with `Replacement consumer edge identities collide with released edges`. Consumer-edge IDs are deterministic logical binding identities (consumer + requirement + provider installation), so an unchanged dependency naturally has the same ID in the old and replacement package versions.

- `9dafdcc` — allow an unchanged released edge to remain committed when the replacement resolves the same consumer, requirement, provider, and resource. It is omitted from both the removal list and replacement staging list. If the deterministic ID maps to different binding details, the planner still fails closed.
- `f16c68c` — add regression tests for retaining an unchanged edge and rejecting a same-ID/different-binding collision.
- `62529ac` — compare against the full original graph edge record, because the removal preview's released-edge summary intentionally omits the provider ID.
- **User validation completed (2027-01-01):** `.venv/bin/python -m pytest tests/test_plugin_installation_manager_plans.py -q --tb=short` passed **60 tests in 2.61s**. The subsequent live `mock.integration.tool` update also succeeded, as recorded below.


### Live Tool-package update acceptance (2027-01-01)

The user successfully ran:

```text
vramd> toolbox manage update mock.integration.tool dist/mock-integration-tool.bvrplugin
Update mock.integration.tool from package dist/mock-integration-tool.bvrplugin? [y/N] y
The Runtime Owner may orderly-stop the package runtime during replacement. Continue? [y/N] y
Plugin mock.integration.tool v0.1.1: updated.
```

This confirms the successful CLI package-update path end-to-end after the planner fixes for external package-owned provider retention and unchanged consumer-edge identity. The separate Integration package update remains blocked while `mock.integration.tool` has a committed dependency on the Integration package's provider; the user explicitly chose to retain this fail-closed behavior for now.

**Validation complete:** the user ran `.venv/bin/python -m pytest tests/test_plugin_installation_manager_plans.py -q --tb=short` and reported **60 passed in 2.61s**. Stage 1's successful live Tool-package update and focused planner validation are now complete. Proceed with broader Stage 2 Python/JavaScript stabilisation and investigate genuine regressions.


### Stage 2 Python failure triage — first bounded fixes (2027-01-01)

The first full Python-suite summary contained a large cascade of conversation/API setup errors, plus CLI inference failures and API response-shape failures. Representative tracebacks identified these causes:

- The conversation and Library HTTP fixtures started BetterVRAMdAPI without explicitly injecting the embedded compatibility runtime. Their default configuration has a persistent Installation Manager state path, so API startup correctly tries to attach to the manager-owned Runtime Owner. The mock Managers in these tests do not start that process. The fixtures now explicitly inject _get_toolbox_application_runtime(), matching the established api_server fixture pattern. Production Runtime Owner ownership/startup behavior is unchanged.
- The inference-only CLI tests used minimal fake Managers but did not isolate the separate CLIToolSession dependency. An autouse test fixture now stubs that session in tests/test_cli_inference_streaming.py; dedicated Toolbox/CLI integration tests continue to cover the real session.
- The API's embedded compatibility path returned the Runtime dispatch envelope ({"items": [...]}) from Tool and component inventory methods, whereas the persistent Runtime Owner client returns the item list. Both API adapter paths now normalize the local envelope to the same list contract. This fixes the API contract rather than weakening test assertions.
- The API shutdown-order unit test now explicitly injects the in-process lifecycle runtime, so it tests cleanup ordering for a caller-owned compatibility runtime rather than accidentally exercising production's manager-owned shutdown delegation.

Implementation commits: 0cc7ca0 (normalize local Tool/component inventory results); 0c9d3c1 and 5c4bb33 (conversation and Library fixtures); ad39f1d (shutdown-order test); b30cc83 (CLI inference test isolation).

The prior CLI inference fixture note above claimed the helper was present, but the current branch file did not contain it; this correction now adds the isolation directly to the actual test module.

**User validation pending.** First rerun the focused modules:

```bash
.venv/bin/python -m pytest \
  tests/test_conversation_api.py \
  tests/test_library.py \
  tests/test_cli_inference_streaming.py \
  tests/test_api_server.py -q --tb=short
```

Then reassess the remaining full-suite failures. The JavaScript suite remains user-confirmed green at 193 passed, 0 failed. Stage 2 is not complete.


### Stage 2 Python focused rerun — second bounded test corrections (2027-01-01)

The user reran the focused conversation, Library, CLI inference and API server modules after the first fixture/API fixes. Result: **429 passed, 3 failed**. The remaining failures were test setup/expectation issues:

- Two conversation API tests construct additional API instances outside the shared fixture. Those instances now explicitly inject the embedded compatibility runtime, consistent with the lightweight mock manager used by the tests. They are testing conversation restart reconciliation and stream retry ordering, not persistent Runtime Owner bootstrap.
- The terminal cursor test assumed clear() resets the process-wide cursor to zero. The actual buffer intentionally keeps _next_id monotonic while clearing retained entries. The test now obtains the first emitted entry's actual ID and requests entries after that cursor. It also checks the formatted log message suffix rather than assuming the buffer stores an unformatted message; the production formatter includes timestamp, level and logger.

Implementation commits: 26e1282 (conversation API test runtime injection); 1a2cfee (monotonic terminal cursor test). **User validation pending.** Rerun the same four focused modules before the next full Python suite.


### Stage 2 Python triage — remaining focused failures (2027-01-01)

The user reran the three previously failing tests after the second bounded corrections:

```text
3 passed in 26.04s
```

This confirms the two conversation API fixture injections and monotonic terminal cursor test are fixed.

A separate focused run then isolated three failures (19 passed):

- Two `tests/test_cli_toolbox_package.py` tests still mocked the removed `ToolboxAPIClient` and `_require_package_runtime_preflight` workflow. The production CLI now performs local recovery/cleanup readiness, then calls the persistent Runtime Owner directly. The tests now mock `_runtime_owner`, assert the canonical operation order and absolute package path, and ensure a pending cleanup blocks before Runtime Owner access.
- `test_web_search_model_tool_dispatch_uses_trusted_chat_and_integration_path` replaces API compatibility aliases after the fixture's embedded Toolbox context has already been synchronized. The test now calls `_get_toolbox_application_runtime()` after replacing Tool availability, which synchronizes the deliberate API aliases into the canonical application context before model-catalog generation. This preserves the production application-context path rather than bypassing it.

Implementation commits: `11f3214` (CLI update tests use Runtime Owner seam); `62c5e61` (sync replaced Tool availability into embedded Toolbox context in integration test). **User validation pending.** Run the isolated 22-test selection again, then rerun the four-module focused selection and full Python suite as appropriate. Stage 2 remains open.


### Stage 2 Python validation — CLI package and Web Search integration tests (2027-01-01)

User reran the isolated CLI package and Tool chat integration selection after commits `11f3214` and `62c5e61`:

```text
22 passed in 48.44s
```

This confirms the two CLI Runtime Owner test updates and the embedded Toolbox context synchronization test correction. Together with the previously user-confirmed three targeted fixes (two conversation API cases and terminal cursor), the recent focused regressions are resolved. Next validation: rerun the four-module focused selection (`test_conversation_api.py`, `test_library.py`, `test_cli_inference_streaming.py`, `test_api_server.py`), then rerun the full Python suite. Stage 2 remains open pending full-suite and live acceptance.


### Stage 2 live acceptance — package lifecycle and update diagnostics (2027-01-01)

The user reports live CLI acceptance for package lifecycle operations:
- Tool package install works.
- Tool package update works.
- Tool package uninstall works with both keep-data and delete-data policies.

Two Integration-package update diagnostics were then observed:

1. A mistyped/nonexistent archive path reached the Runtime Owner and surfaced as a Python traceback (package_source_unavailable). The CLI now checks that the archive exists and is a regular, non-symlink file before prompting, recovery, or Runtime Owner attachment. Expected package input/validation failures are reported as concise CLI errors rather than escaping as tracebacks.
2. Updating mock.integration was blocked by provider_payload_package_owned: another installed package still consumes a provider implementation owned by mock.integration. This is a committed dependency, not an active runtime lease. The CLI previously retried every dependency_removal_blocked result, although stopping the target package cannot release a committed consumer edge. It now retries dependency blockers only when their detail explicitly identifies active use; committed provider ownership blockers are reported without a pointless retry. Dependency ownership remains fail-closed and no dependent package is stopped.

Implementation:
- dae1d5e — local package-path validation and blocker-aware retry classification.
- 2611e87 — remove unused local stat binding.
- a4946bf — regression tests for missing archive paths and non-retryable committed dependency blockers.

Focused validation pending: run tests/test_cli_toolbox_inventory.py and the relevant package/Integration mutation tests. The user's broader Python suite remains deferred while short live acceptance and focused checks continue. Integration connection/provider dependency behavior remains the active investigation; do not weaken ownership guards or treat a committed provider consumer edge as a runtime process blocker.


### CLI chat native Tool invocation and result visibility — validated (2027-01-01)

The CLI chat native Tool-call path now displays the actual Tool result immediately after each invocation, before submitting it back to the Worker. MCP text content blocks are rendered as readable text; structured and other result values are pretty-printed as JSON. Failed calls display their error details. The existing `--quiet` behavior suppresses this output.

**User validation completed:**
- The focused native invocation architecture selection passed **233 tests**.
- After adding terminal result display, `tests/test_cli_inference.py` passed **28 tests in 5.54s**.
- The user then performed a live `vramd chat` Web Search request. The terminal displayed three actual search results, including the Python Developer's Guide, the official Python Source Releases page, and Python version support information.
- The model received the returned results and produced a final answer. The user identified the earlier poor response as insufficient generation budget (`-n`), not a Tool invocation or Web Search integration defect.

This validates the complete CLI native Tool round-trip: canonical Tool catalogue and readiness, model-generated Tool call, Runtime Owner dispatch, Integration execution, result display, result submission to the same Worker turn, and resumed model inference. CLI chat remains ephemeral; no persistent conversation or Tool-event history was introduced.

Implementation commits:
- `a64cc3f` — display native Tool results in CLI chat.
- `e35768d` — render multiple MCP text blocks on separate lines.
- `8a9d9e8`, `719ceb2` — regression coverage for structured and MCP text result rendering.

**Status:** CLI native Tool calling and visible result round-trip are validated. Do not reopen or modify the Web Search schema/integration on the basis of the earlier low-`-n` response. Continue with the remaining broader P9 validation.


### CLI package-update test fixtures follow archive-path validation (2027-01-01)

A focused run of `tests/test_cli_toolbox_package.py` reported two failures in the local-recovery/update tests. Both supplied a nonexistent relative `new.bvrplugin` path. The production CLI now deliberately validates that the archive exists and is a regular non-symlink file before recovery or Runtime Owner access, so those tests exited at the intended input-validation boundary before exercising their recovery assertions.

- Commit `ee6227c` updates both tests to create a temporary existing package-file fixture and pass its path. Production validation and recovery ordering are unchanged.
- **User validation pending:** rerun `tests/test_cli_toolbox_package.py` and the broader focused selection.


Follow-up fixture assertion correction:
- Commit `47abfe7` updates the expected Runtime Owner package path to `str(package_file.absolute())`, matching the temporary archive created by the test. The prior assertion still expected the old repository-relative fixture path.
- **User validation pending:** rerun `tests/test_cli_toolbox_package.py`.


### Manager lifecycle tests updated for CLI native Tool callbacks (2027-01-01)

A bounded validation selection containing `tests/test_manager_module_lifecycle.py` found three stale mock-call expectations after `VRAMdManager.run()` and `_execute_inference()` gained native Tool-turn support. Runtime calls correctly pass `tools=None`, `native_model_turn=False`, `on_turn_event=None`, and `on_turn_started=None`; the tests still asserted the pre-native-Tool call signatures.

- Commit `4c8fd55` updates only those three expected call signatures. No production behavior changed.
- The user is intentionally excluding `tests/test_api_server.py` and `tests/test_conversation_api.py` from this validation pass because together they take more than 30 minutes. Continue with bounded selections and do not request those suites unless a specific issue requires them.
- **User validation pending:** rerun `tests/test_manager_module_lifecycle.py` and the bounded selection.
