# Installation Manager Implementation Slice 06: Provider-Specific Integration Launch Wiring (Temporary)

**Status:** Active, Checkpoints B and C user-validated (90 and 159 focused tests passed, respectively, 2026-12-19). Checkpoint D provider-backed Bubblewrap smoke harness is implemented; actual WSL/Linux execution and acceptance remain pending. Existing package-carried launch behavior remains the default.
**Branch:** vmm-sleep-wake
**Previous slice:** Slice 05, Provider-Isolated Python Environment.
**Related active work:** Integration Connections Slice 02, Integration Subprocess Launch.

## 1. Objective

Add an application-owned launch-resolution path that selects the committed python-runtime provider installation required by an Integration component and launches that Integration with the provider's isolated CPython environment and installed wheel closure.

This slice connects the accepted Installation Manager foundations to the existing Integration launch boundary. It does not implement Installation Manager install/update/remove transactions, graph commit/recovery, Integration connection lifecycle, MCP protocol handling, Service lifecycle, or the Web Search migration.

The existing package-carried Integration dependency materializer and launch path remain active and unchanged as the compatibility path. This slice must not silently switch existing Integrations to provider environments. A later migration slice will explicitly opt a package/component into the new provider contract and remove its obsolete package-carried wheel payload only after acceptance.

## 2. Confirmed current architecture

### 2.1 Existing Integration launch boundary

- integration_launch.py defines IntegrationLaunchSpec and resolve_integration_launch_spec(). The resolver accepts an application-selected interpreter, resolves a manifest-declared relative entrypoint inside the installed package, and currently fixes dependencies at .bvrplugin-runtime/dependencies inside that package.
- sandbox_bootstrap.py defines build_integration_sandbox_bootstrap_argv(). It validates the package and dependency roots, requires the dependency root to be inside the package, and runs the Integration under -I -S -B. After Landlock/seccomp are applied, the bootstrap adds the package-local dependency root, entrypoint directory, package root, and interpreter-only base path to sys.path.
- linux_integration_launcher.py accepts the trusted Integration launch spec and sandbox policy, constructs the Integration-specific Bubblewrap command, and launches it through integration_process.py.
- integration_process.py owns the child's stdin/stdout pipes, stderr diagnostics, parent-guard thread, exit observation, termination, and reaping. It is intentionally separate from the plugin credential/status handshake and plugin JSON-RPC connection.
- The Integration launcher is currently a launch primitive, not an Installation Manager resolver or a complete Integration connection manager. No provider-selection logic is present in it.

### 2.2 Accepted provider environment boundary

- InstallationManagerStateStore.read_state() returns the manager-owned state snapshot containing provider installations, consumer edges, resources, user intent, and operation records.
- A committed consumer edge identifies its consumer as plugin_id, component_id, and nullable instance_id; it also identifies requirement_id, provider_id, provider_installation_id, optional resource_id, and edge state.
- A provider installation records its installation identity, exact provider identity/version, kind/scope, provisioning strategy and lock reference, manager location_id, verification status, and lifecycle state.
- A Python provider environment is mapped by PythonProviderEnvironmentManager.environment_path_for(location_id). The published environment has an ownership marker containing provider installation ID, operation ID, location ID, provider version, and lock digest.
- PythonProviderEnvironmentManager currently supports stage, publish, and ownership-aware rollback. It does not yet expose a read-only operation that resolves and validates a published environment for launch.
- The committed provider record does not persist the publication operation_id or lock_digest from the environment marker. Journal step results are generic and completed operations may be pruned, so a launch resolver cannot claim to compare those two marker values with durable provider-state fields. For this slice, the resolver must compare provider_installation_id, location_id, and provider_version with the committed provider record, validate operation_id and lock_digest formats, and verify the manager-owned path/tree. A stronger expected lock-digest receipt requires a separate durable-state contract and must not be improvised here.
- The provider environment's bin/python is a venv interpreter path; its resolved base-interpreter target remains in the trusted application runtime. The environment's purelib/platlib directories hold the validated wheel closure.

### 2.3 Existing sandbox contract to preserve

- Use the existing Integration-specific Bubblewrap command builder and trusted bootstrap. Do not route an Integration through LinuxPluginLaunchContextResolver, PluginProcessHost, the plugin credential channel, or LinuxPluginRPCConnection.
- Keep the existing application-owned Landlock/seccomp policy application before package code executes.
- Keep package entrypoint, working directory, arguments, and effective sandbox policy application-resolved.
- The provider environment and its library directories must be mounted read-only. The installed Integration package remains a separate read-only package mount. Do not widen package write access or inherit application/user site-packages.
- The process remains launched with isolated interpreter flags and no shell, implicit PATH lookup, package install hooks, or package-authored provisioning code.
- Preserve the existing package-local dependency path behavior for legacy Integrations.

## 3. Audit decisions and open contract details

1. **Provider binding source:** resolve the Integration component's declared python-runtime requirement from the validated installed manifest, then match it to exactly one committed manager consumer edge for that component. A staged or pending-removal edge is not launchable. Do not guess by provider name, location, package directory, or most-recent installation.
2. **Consumer identity:** the Python runtime is a component runtime shared by the Integration component's configured instances, not an instance-specific connection. The launch binding should therefore use the component consumer identity with instance_id null, unless inspection of the actual package/plan construction path demonstrates a different accepted contract. Do not silently match an arbitrary instance edge.
3. **Provider eligibility:** require an exact matching provider installation record with kind python-runtime, scope provider-isolated, the expected provider ID, a compatible version, verification_status verified, and lifecycle_state installed. Require the expected python-wheel-set provisioning metadata and a valid lock reference. Reject duplicate or inconsistent state records.
4. **Published environment proof:** add a read-only environment resolution/verification API to the environment manager. It must derive the target from the manager-owned root and provider location_id, verify the ownership marker against the exact committed provider record, validate the environment interpreter and purelib/platlib paths, and reject missing, substituted, symlinked, or mismatched content. It must not repair, stage, publish, or delete anything during launch resolution.
5. **Interpreter and import path:** use the provider venv's bin/python, not the application venv interpreter. Because the Integration bootstrap uses -S, explicitly add only the provider environment's validated purelib/platlib directories to sys.path, alongside the Integration entrypoint directory and package root. Preserve the interpreter-only standard-library path and do not add application site-packages.
6. **Sandbox mounts:** inspect the current Bubblewrap and Landlock path contracts before choosing how to expose the provider environment. The environment root must be a read-only runtime mount, while the base interpreter target remains inside an approved application runtime mount. Do not treat the provider environment as part of the Integration package.
7. **Compatibility:** keep the existing dependency_root package-local behavior intact for legacy launch specs. Prefer an explicit provider-backed launch input/variant over changing the meaning of the existing field.
8. **Scope boundary:** do not modify the active Slice 02 managed-Service lifecycle, MCP transport/client, Integration instance selection, or package-carried runtime materializer. Do not implement transaction orchestration or Web Search/SearXNG migration in this slice.

## 4. Checkpoints

### Checkpoint A — Current-path and ownership audit

- [x] Inspect Integration launch spec, bootstrap, Bubblewrap launcher, process handle, and their focused tests.
- [x] Inspect provider environment staging/publication and manager state schemas.
- [x] Confirm the current launcher has no Installation Manager provider-selection seam.
- [x] Confirm the launch-boundary differences: package-local dependency root today versus provider-owned environment outside the package.
- [x] Record compatibility and Slice 02 separation requirements.
- [x] User approved continuation from the audit into Checkpoint B.

**Audit result:** the clean seam is above LinuxBubblewrapIntegrationLauncher: an application-owned resolver should turn a validated Integration component plus committed Installation Manager state into a trusted launch spec. The launcher should remain concerned only with validated paths, argv, sandbox policy, and process ownership. The provider environment manager should own marker/path verification; the launch resolver should own graph binding and provider eligibility.

### Checkpoint B — Read-only committed provider resolution

- [x] Add a read-only provider-environment resolution API that validates the published ownership marker and returns trusted interpreter, environment root, purelib, and platlib paths for an exact provider record.
- [x] Resolve the Integration component's declared python-runtime requirement to exactly one committed component-level consumer edge and exact installed provider record.
- [x] Reject absent, ambiguous, staged, pending-removal, unverified, non-installed, incompatible, or marker-mismatched providers with stable actionable errors.
- [x] Keep launch resolution side-effect-free: no network access, environment creation, cache mutation, manager-state mutation, repair, or cleanup.
- [x] Add focused tests for valid binding, missing/duplicate edges, mismatched consumer identity, wrong provider kind/scope/version, uncommitted edge, invalid lifecycle/verification state, missing environment, and marker/path tampering.

**Checkpoint B implementation notes:**

- Added PythonProviderEnvironmentManager.resolve_published() and ResolvedPythonProviderEnvironment. The API validates the exact provider record, manager-owned path chain, ownership marker, marker identity/digest formats, venv isolation configuration, and site-packages locations without modifying the environment.
- The provider venv's bin/python must be a symlink resolving to the trusted application interpreter. Path probing uses that trusted interpreter directly with -I -S; it never executes an environment-substituted interpreter or provider-owned code.
- Added resolve_integration_python_provider() and ResolvedIntegrationPythonProvider. It binds the normalized Integration component's single mandatory python-runtime requirement to the exact committed edge with instance_id null, then validates provider kind, scope, wheel-set strategy, verified/installed state, and SemVer compatibility.
- The marker's operation ID and lock digest are format-checked. They cannot be compared to durable provider-state fields because the current state schema does not retain those values; that accepted limitation remains explicit above.
- Added focused tests in tests/test_plugin_integration_provider_resolution.py and read-only publication-resolution tests in tests/test_plugin_python_provider_publication.py.

**Focused validation, user-confirmed (2026-12-19):** 90 passed in 2.88s.

```bash
.venv/bin/python -m pytest -q \
  tests/test_plugin_integration_provider_resolution.py \
  tests/test_plugin_python_provider_publication.py \
  tests/test_plugin_python_provider_environment.py \
  tests/test_plugin_python_provider_wheel_installation.py \
  tests/test_plugin_python_lockfile.py
```

Result: **90 passed in 2.88s**. Checkpoint B is accepted; proceed to Checkpoint C.

### Checkpoint C — Provider-backed Integration launch specification and sandbox wiring

- [x] Add an explicit provider-backed Integration launch input without changing the existing package-carried launch contract.
- [x] Use the provider venv interpreter and only its validated purelib/platlib directories for third-party imports.
- [x] Extend the trusted Integration bootstrap to accept validated provider library paths and construct the minimal sys.path; retain the existing package-local mode unchanged.
- [x] Add the provider environment as a read-only Bubblewrap/runtime mount and retain the base-interpreter mount and existing package/data/config policy boundaries.
- [x] Ensure Landlock grants and path-overlap validation cover the provider environment without granting write access or exposing another provider's environment.
- [x] Add argv, mount, bootstrap-order, import-isolation, and negative-path tests. Verify that app venv, user site, arbitrary PYTHONPATH, and other provider environments are not imported.

**Checkpoint C implementation notes:**

- IntegrationLaunchSpec now has mutually exclusive package-backed and provider-backed modes. Legacy callers still require and use the package-local dependency root. Provider-backed specs omit it and carry the manager-verified provider environment root plus purelib/platlib paths.
- resolve_provider_backed_integration_launch_spec() builds the provider-backed spec from a ResolvedPythonProviderEnvironment; it does not select or discover providers itself. The caller first resolves the committed provider through resolve_integration_python_provider().
- The provider venv bin/python is the launch executable. The bootstrap requires it to remain a symlink inside the provider environment and requires its resolved target to be inside an approved application runtime root.
- The provider environment is mounted read-only in Bubblewrap and added as a read-only Landlock grant. It cannot overlap the application package, Integration package, or interpreter runtime roots.
- The trusted bootstrap runs with -I -S -B, excludes site-packages/dist-packages and any implicit paths under the provider root from the inherited base path, then adds only the validated provider purelib and platlib directories plus the Integration entrypoint/package paths. Legacy package-backed sys.path behavior is unchanged.
- Focused tests cover provider interpreter argv, read-only provider mount/grant, explicit library-path ordering, no package dependency directory requirement, and rejection of a substituted non-symlink interpreter.

**Focused validation, user-confirmed (2026-12-19):** 159 passed in 2.95s. The initial run exposed only a test assertion spelling mismatch (`read-only` versus the established serialized enum value `read_only`); the assertion was corrected without changing implementation. The rerun passed. Checkpoint C is accepted; proceed to Checkpoint D.

### Checkpoint D — Regression and acceptance

- [x] Run the focused provider-resolution, provider-environment, Integration-launch, bootstrap, Bubblewrap, and process tests. User validation: 159 passed (2026-12-19).
- [x] Run existing package-carried Integration runtime/materialization tests unchanged as part of the same focused command; legacy launch coverage passed.
- [x] Run the relevant Integration process-launch regression tests unchanged as part of the same focused command; process coverage passed.
- [x] Add a real WSL/Bubblewrap smoke test that stages, installs a locally generated test wheel into, publishes, and resolves a provider environment before launching a fixture Integration. It verifies provider-only import resolution, excludes app-venv/user-site/PYTHONPATH/other-provider paths, checks provider-root write denial, and exercises stdin/stdout, stderr diagnostics, and clean process exit.
- [ ] User runs the provider-backed real Bubblewrap smoke test in WSL/Linux with the actual kernel sandbox prerequisites available; a skipped test is not acceptance.
- [x] User ran the Checkpoint C focused validation command and confirmed 159 passed in 2.95s (2026-12-19).
- [ ] Update permanent Toolbox Architecture/Implementation documents only after acceptance; record the explicit compatibility boundary and leave package migration for its own slice.

**Checkpoint D real-provider smoke command (run in WSL/Linux):**

```bash
.venv/bin/python -m pytest -q tests/test_plugin_integration_launch.py -k provider_backed_integration_real_bubblewrap_smoke
```

This test creates a genuine published provider environment from a pinned, locally generated wheel fixture and launches it through the real Linux Bubblewrap/Landlock/seccomp path. It cleans up the published environment after the process exits. It is intentionally skipped when the host is not Linux CPython 3.14 x86_64 or the existing sandbox prerequisite probe is not ready; a skip does not complete Checkpoint D.

## 5. Initial focused test surface

**Checkpoint C focused validation command (user-confirmed):**

```bash
.venv/bin/python -m pytest -q \
  tests/test_plugin_integration_launch.py \
  tests/test_plugin_sandbox_bootstrap.py \
  tests/test_plugin_bubblewrap.py \
  tests/test_plugin_integration_provider_resolution.py \
  tests/test_plugin_python_provider_publication.py \
  tests/test_plugin_python_provider_environment.py \
  tests/test_plugin_python_provider_wheel_installation.py \
  tests/test_plugin_python_lockfile.py \
  tests/test_plugin_integration_process.py \
  tests/test_plugin_runtime_materialization.py
```

Existing tests to preserve and extend:

- tests/test_plugin_integration_launch.py
- tests/test_plugin_sandbox_bootstrap.py
- tests/test_plugin_python_provider_environment.py
- tests/test_plugin_python_provider_publication.py
- tests/test_plugin_python_provider_wheel_installation.py
- tests/test_plugin_bubblewrap.py
- tests/test_plugin_integration_process.py
- tests/test_plugin_runtime_materialization.py

The exact final command will be set after implementation identifies the smallest affected test set. No test result is claimed by this audit checkpoint.

## 6. Explicit exclusions

- Installation Manager transaction orchestration, package/provider graph commit, compensation, and restart recovery.
- Changes to package install/update/uninstall transactions.
- Migration or removal of package-carried wheel payloads/materialization.
- Web Search/SearXNG package rebuild or migration.
- Managed Service process lifecycle, generated settings, readiness, or dependency-aware shutdown.
- MCP initialization, framing, request/notification handling, Tool mapping, or Integration UI.
- Windows provider environment support or Windows Integration sandbox implementation.
- Cache eviction/reference counting and provider garbage collection.
- Changes to the existing plugin process protocol, plugin launcher, or plugin .venv behavior.
