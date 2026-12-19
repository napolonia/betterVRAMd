# Toolbox Installation Manager — Implementation Slice 05: Provider-Isolated Python Environments (Temporary)

**Status:** Checkpoints A, B, C, and D complete and user-validated.
**Branch:** `vmm-sleep-wake`
**Prerequisites:** Installation Manager Implementation Slices 01–04, user-validated.
**Accepted design:** `TB_INSTALLATION_MANAGER_SLICE_01_SHARED_DEPENDENCY_DESIGN_TEMP.md`, especially Sections 5, 7, 11, and the accepted implementation sequence.
**Permanent architecture:** `docs/TOOLBOX/TOOLBOX_ARCHITECTURE.md`, Section 17.

## 1. Objective

Prepare a complete, pinned Python wheel closure from the Slice 04 verified artifact cache inside a private Python environment owned by one Toolbox provider installation.

The environment is staged and validated before it is published at its manager-owned provider location. A failed preparation must leave no published partial environment. Rollback may remove only staging or a published environment whose ownership can be proven.

This slice implements the finite `python-wheel-set` provisioning strategy only. It does not implement the broader Installation Manager transaction that coordinates package files, registry state, provider graph commit, or restart recovery.

## 2. Audit findings — Checkpoint A (2026-12-19)

### 2.1 Existing reusable foundations

Audited:

- `vramd/plugins/runtime_materialization.py`
- `vramd/plugins/wheel_validation.py`
- `vramd/plugins/python_lockfile.py`
- `vramd/plugins/python_artifact_download.py`
- `vramd/plugins/python_artifact_cache.py`
- `vramd/plugins/installation.py`
- `vramd/plugins/runtime.py`
- `vramd/plugins/integration_launch.py`
- `vramd/plugins/linux_sandbox_launcher.py`
- `vramd/plugins/sandbox_bootstrap.py`
- `vramd/plugins/installation_manager_state.py`
- `vramd/plugins/installation_manager_plans.py`
- The accepted shared-dependency design and Slice 04 checkpoint record.

Reusable behavior:

- `validate_python_lockfile` provides the strict, normalized CPython 3.14 wheel-closure contract.
- `PythonArtifactCache.get_or_acquire` returns a cache entry only after validating the lock entry and re-hashing cached/downloaded bytes. Its content-addressed cache is separate from provider installation locations.
- `validate_wheel` verifies wheel identity, compatibility tags, METADATA/WHEEL/RECORD consistency, RECORD hashes, archive paths and file types, and bounded expansion. It rejects `.pth` startup customization and wheel script/header payloads. The supported installation layout is limited to wheel root files and the wheel's `.data/purelib` and `.data/platlib` schemes.
- `runtime_materialization.py` already contains safe wheel path mapping, collision detection, private directory/file creation, and extraction logic. Its public operation is deliberately package-local and expects a fresh package staging directory.
- `installation.py` stages package files, prepares the existing package-carried runtime, and only then atomically renames the staged package into its final location. Its package-level transaction must remain intact.
- The Linux Integration bootstrap starts with isolated interpreter settings, removes site/dist-packages from the base path, then explicitly adds the package dependency directory. This is a useful future launch integration point for a provider environment's site-packages directory.
- The Linux plugin launcher accepts only application-resolved interpreter/runtime roots. It does not accept a plugin-selected interpreter.

### 2.2 Existing behavior that is not a provider environment

The existing package-carried materializer unpacks wheels into:

`.bvrplugin-runtime/dependencies`

It does not create a virtual environment, install distributions into a provider-owned location, or manage shared provider ownership. It is an interim package-local runtime path and remains unchanged in this slice.

The current Integration launch resolver requires that package-local dependency directory to exist and be inside the installed package. The current launcher selects an application-supplied Python executable. Neither currently selects a provider-specific interpreter/environment. This slice prepares the provider environment only; wiring provider selection into Integration launch is a separate follow-up and must not be smuggled into this implementation.

### 2.3 Manager ownership foundations

- Provider records already identify a stable `installation_id`, safe relative `location_id`, source/lock provenance, verification status, and lifecycle state.
- Python runtime providers are constrained to `provider-isolated` scope and `python-wheel-set` provisioning.
- Install preview plans already propose a `python-environment` resource for Python runtime providers, with a manager-relative location identity.
- The state store validates and persists graph records, but it does not resolve location IDs to filesystem paths or execute journal steps.
- The verified artifact cache explicitly does not own provider references and must not be deleted when a provider is removed.

## 3. Checkpoint A decisions and implementation contract

1. **Keep the old path intact.** Do not change or remove `materialize_runtime_wheels`, its package install call, or the existing package-carried runtime launch behavior.
2. **Use only the declared lock closure.** The environment builder receives a validated lockfile and obtains every exact artifact through `PythonArtifactCache`. It performs no dependency resolution or index queries of its own.
3. **Use the application-owned Python runtime.** The environment is created from an explicit trusted application interpreter. The initial compatibility profile remains Linux x86_64 CPython 3.14, matching Slice 04. Do not accept an interpreter path from package metadata.
4. **Create a real isolated venv without pip.** Use the Python standard-library venv creation path with pip disabled and system site-packages disabled. The environment must not inherit the application `.venv` packages. No pip process, package hook, setup script, build backend, or package-authored code is executed.
5. **Install wheel files using the validated wheel format.** Reuse the existing wheel validator and safe extraction rules. Install only the supported purelib/platlib content into the staged environment's site-packages. Do not execute entry points or generate script wrappers. Unsupported wheel schemes remain rejected by the existing validator.
6. **Preflight the complete closure.** Verify every cached artifact again at the point of use, validate every wheel, enforce aggregate member/expanded-size limits, and detect cross-wheel destination collisions before writing dependency files.
7. **Stage and publish on one filesystem.** Use a manager-owned provider root, distinct from package directories and the artifact cache. Build under an operation-owned staging directory adjacent to the final provider environment. Publish only to an absent target using an atomic same-filesystem rename.
8. **Prove ownership before cleanup.** Staging names and a manager-written ownership marker identify the operation and provider installation. Rollback/removal helpers must reject symlinks, reparse points, unexpected files/paths, and ownership mismatches. Never recursively delete an arbitrary caller-supplied path.
9. **Do not mutate manager state here.** This slice returns a prepared/published resource result for a future transaction coordinator. It does not create journal records, commit provider/consumer/resource graph state, or coordinate PluginRegistry.
10. **Keep cache lifecycle independent.** Provider rollback/uninstall removes only its owned environment. It never evicts shared verified wheel artifacts.

## 4. Scope exclusions

- No changes to the existing package-carried materializer or its package install/update/uninstall behavior.
- No Web Search/SearXNG migration.
- No Integration launch resolver, sandbox bootstrap, or launcher wiring to provider environments.
- No package/provider multi-store transaction, provider graph commit, operation journal execution, or restart recovery.
- No provider update/swap workflow or shared-provider lifecycle aggregation.
- No cache eviction, reference counting, or cache cleanup on provider removal.
- No pip, package-authored scripts/hooks, setup.py, build backends, source builds, dependency resolution, alternate indexes, or unsupported wheel schemes.
- No Windows environment provisioning; the initial wheel compatibility profile is Linux x86_64 CPython 3.14.

## 5. Implementation checkpoints

### Checkpoint B — Provider environment staging primitive

- [x] Define the application-owned provider installation root and safe mapping from manager location identity to filesystem location.
- [x] Add a focused provider environment module with explicit trusted interpreter, provider installation identity, operation identity, and validated lockfile inputs. Artifact-cache consumption is intentionally deferred to Checkpoint C.
- [x] Validate interpreter implementation/version/platform against the supported profile before creating anything.
- [x] Create a fresh isolated venv with no pip and no system site-packages.
- [x] Determine the staged venv's purelib/platlib destination without trusting package input, rejecting symlinked library paths.
- [x] Add tests for interpreter compatibility, venv isolation flags, safe root/staging creation, empty lock closure, and cleanup on creation failure.

Implementation: `vramd/plugins/python_provider_environment.py` exports `PythonProviderEnvironmentManager`, `StagedPythonEnvironment`, `PythonProviderEnvironmentError`, and `default_python_provider_environment_root`. The manager validates an explicit trusted interpreter as CPython 3.14/Linux x86_64, validates the normalized lockfile, creates an operation-specific private staging directory, and invokes the standard-library `venv` builder with `with_pip=False` and `system_site_packages=False`. It validates `pyvenv.cfg`, interpreter prefix, and purelib/platlib locations. It does not acquire or install wheels, publish the environment, mutate manager state, or change the package-carried runtime path. Failed creation removes only the staging directory created by that call.

**User validation:** `70 passed in 0.68s`.

### Checkpoint C — Verified wheel-set installation

- [x] Acquire/reuse each exact lock entry through the Slice 04 cache.
- [x] Re-hash and structurally validate every artifact immediately before installation.
- [x] Preflight aggregate limits and all cross-wheel path collisions before extracting any wheel content.
- [x] Install only purelib/platlib files into the staged venv with exclusive file creation and symlink/reparse-safe directory traversal.
- [x] Preserve wheel metadata and validated RECORD content; do not execute wheel code.
- [x] Add tests for successful multi-wheel installation, purelib data mapping, duplicate/colliding paths, malformed/corrupt cache entries, aggregate limits, and no partial writes on preflight failure.

Implementation: `vramd/plugins/python_provider_wheel_installation.py` adds `install_provider_wheel_set`, `PythonProviderWheelInstallationError`, and `PythonProviderWheelInstallationResult`. It obtains each exact artifact from `PythonArtifactCache`, independently re-hashes the cache bytes immediately before use, calls the existing `validate_wheel` structural validator, verifies wheel identity against the lock entry, and preflights aggregate member/expanded-byte limits and cross-wheel destination collisions. It maps wheel root and `.data/purelib` files to purelib, and `.data/platlib` files to platlib. All validated member bytes are prepared before the first write; files are then created exclusively beneath validated staged site-packages directories. Wheel metadata and RECORD are retained. No package code, entry point, or installer hook is executed. The existing package-carried runtime materializer is unchanged.

**User validation:** **75 passed in 0.60s**.

### Checkpoint D — Ownership-aware publication and rollback

- [x] Define a bounded manager-owned environment marker tied to provider installation ID, operation ID, provider version, and lock digest.
- [x] Publish the complete environment atomically to an absent manager-derived target using Linux `renameat2(RENAME_NOREPLACE)`; an existing target cannot be replaced, including an empty directory.
- [x] Verify the published environment and exact marker before reporting success.
- [x] Add rollback for identity-derived staging and newly published environments only; verify marker ownership and reject unsafe filesystem substitutions.
- [x] Ensure a target collision leaves the existing target intact and the staged environment available for explicit rollback.
- [x] Add tests for target collision, failed rename, marker mismatch/tampering, target and parent symlink substitution, rollback idempotence, and preservation of unrelated provider directories.

Implementation: `PythonProviderEnvironmentManager.publish` writes a bounded `.bvr-provider-environment.json` marker containing schema version, provider installation ID, operation ID, location ID, provider version, and a canonical SHA-256 digest of the normalized lock closure. It then publishes the staged directory with an atomic no-replace rename. The returned `PublishedPythonEnvironment` records the same ownership tuple and digest. `rollback_staged` accepts only the exact staging path derived from the staged identities. `rollback_published` first verifies the manager-derived target and every marker field, then rejects symlinks, reparse points, and special files before removing the owned tree. The standard venv interpreter symlink is allowed only when it resolves to the trusted application interpreter. A repeated rollback of an already-removed published environment returns false. This checkpoint does not mutate Installation Manager state or introduce transaction journaling.

**User validation:** **23 passed in 0.40s**.

### Checkpoint E — Acceptance

- [x] Run the combined focused provider-environment, publication, wheel-installation, artifact-cache/download, lockfile, wheel-validation, package-inspection, and package-carried runtime regression tests.
- [x] Reconcile accepted behavior into permanent Toolbox Architecture and Toolbox Implementation; close Slice 05 in the active next-task backlog.
- [x] Keep provider-specific Integration launch wiring and Installation Manager transaction orchestration as separate follow-up tasks.
- [x] Record the exact final user-run command and result before closing this temporary slice.

## 6. Acceptance boundary

A successful result from this slice means the application can create and publish a private CPython 3.14 environment for one provider installation using only the exact wheel closure in a validated lockfile and the verified artifact cache. It does not mean that an Integration is already launched from that environment, that provider graph state is committed, or that package install/update/remove is coordinated across stores.

The existing package-carried runtime remains the active Integration runtime until a later, separately implemented and accepted migration.

## 7. Checkpoint record

- Checkpoint A audit completed on 2026-12-19.
- Checkpoint B implementation and user validation completed on 2026-12-19.
- Checkpoint C implementation and user validation completed on 2026-12-19.
- Checkpoint B focused validation command:

  ```bash
  .venv/bin/python -m pytest -q \
    tests/test_plugin_python_provider_environment.py \
    tests/test_plugin_python_lockfile.py \
    tests/test_plugin_python_artifact_cache.py \
    tests/test_plugin_runtime_materialization.py
  ```

- User validation result: **70 passed in 0.68s**.
- Checkpoint C focused validation command:

  ```bash
  .venv/bin/python -m pytest -q \
    tests/test_plugin_python_provider_wheel_installation.py \
    tests/test_plugin_python_provider_environment.py \
    tests/test_plugin_python_lockfile.py \
    tests/test_plugin_python_artifact_cache.py \
    tests/test_plugin_runtime_materialization.py
  ```

- Checkpoint C user validation result: **75 passed in 0.60s**.
- Checkpoint D implementation and user validation completed on 2026-12-19.
- Checkpoint D focused validation command:

  ```bash
  .venv/bin/python -m pytest -q \
    tests/test_plugin_python_provider_publication.py \
    tests/test_plugin_python_provider_environment.py \
    tests/test_plugin_python_provider_wheel_installation.py
  ```

- Checkpoint D user validation result: **23 passed in 0.40s**.
- Checkpoint E acceptance command:

  ```bash
  .venv/bin/python -m pytest -q \
    tests/test_plugin_python_provider_environment.py \
    tests/test_plugin_python_provider_wheel_installation.py \
    tests/test_plugin_python_provider_publication.py \
    tests/test_plugin_python_artifact_cache.py \
    tests/test_plugin_python_artifact_download.py \
    tests/test_plugin_python_lockfile.py \
    tests/test_plugin_wheel_validation.py \
    tests/test_plugin_package.py \
    tests/test_plugin_package_builder.py \
    tests/test_plugin_manifest.py \
    tests/test_plugin_runtime_materialization.py
  ```

- Checkpoint E user validation command:

  ```bash
  .venv/bin/python -m pytest -q \
    tests/test_plugin_python_provider_environment.py \
    tests/test_plugin_python_provider_wheel_installation.py \
    tests/test_plugin_python_provider_publication.py \
    tests/test_plugin_python_artifact_cache.py \
    tests/test_plugin_python_artifact_download.py \
    tests/test_plugin_python_lockfile.py \
    tests/test_plugin_wheel_validation.py \
    tests/test_plugin_package.py \
    tests/test_plugin_package_builder.py \
    tests/test_plugin_manifest.py \
    tests/test_plugin_runtime_materialization.py
  ```

- Checkpoint E user validation result: **274 passed in 1.03s**. All Slice 05 checkpoints are complete and user-validated; Slice 05 is closed.
