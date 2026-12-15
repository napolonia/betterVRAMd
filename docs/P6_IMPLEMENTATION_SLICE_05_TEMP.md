# betterVRAMd P6 Implementation Slice 05 — Safe Plugin Uninstallation

**Status:** Scope proposal, awaiting review  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** `docs/P6_IMPLEMENTATION_SLICE_04_TEMP.md` (complete and reconciled)  
**Master design:** `docs/P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`

> This slice proposes the next narrow package-lifecycle capability. It does not activate, import, launch, or execute plugin code.

## 1. Purpose

Add a safe application-level uninstall operation for a registered plugin. Uninstallation must keep the managed package directory and installed-plugin registry consistent, must never remove an unrelated or replacement path, and must leave the application usable if filesystem cleanup fails.

The operation is package removal only. Plugin configuration, credentials, runtime state, and user-data retention are not implemented in this slice.

## 2. Scope

### Included

- An application-level uninstall operation for a plugin ID.
- Preflight validation of the registry entry and managed installation path.
- Safe handling of missing, broken, or unsafe registered installations.
- A recoverable filesystem/registry transaction with rollback when registry persistence fails.
- Cleanup of the removed package directory without following links.
- Structured errors/results that distinguish removal failure from post-commit cleanup failure.
- Focused tests for successful removal, missing/broken state, path replacement, registry failure, cleanup failure, and preservation of unrelated files.
- A minimal API endpoint for uninstalling an installed plugin, once the service contract is validated.

### Explicitly excluded

- Plugin update or downgrade.
- Plugin enable/disable or execution.
- Plugin configuration, credentials, and retained-data choices.
- Deleting orphan directories or automatically adopting them.
- Process isolation, sandboxing, permissions, component lifecycle, Integrations/MCP, and Toolbox UI.
- Automatic crash recovery or a general repair workflow.

## 3. Proposed operation contract

Expose one application-level operation, conceptually:

`uninstall_plugin(plugin_id, managed_root, registry)`

The caller/UI is responsible for obtaining user approval before invoking it.

The operation should:

1. Validate the plugin ID and locate its registry entry.
2. Inspect the registered installation without following links.
3. Confirm that the managed root and target are real directories, not symlinks or reparse points, and that the target is contained directly under the managed root.
4. Capture the target directory identity before changing it.
5. Move the package directory to a private, same-filesystem quarantine/tombstone name. This makes the visible installation disappear through one directory rename while preserving the original until the registry operation commits.
6. Remove the registry entry using the registry's atomic persistence mechanism.
7. Once registry removal commits, delete only the quarantined directory, after verifying its identity.
8. Return success only when the registry no longer advertises the plugin. If final tombstone cleanup fails after registry commit, report that uninstall committed but cleanup remains pending; do not restore the registry entry or claim the plugin is still installed.

If registry persistence fails after the directory has been moved, restore the directory to its original name only if the original path is still absent and the quarantined directory still has the captured identity. If safe restoration is impossible, report a distinct rollback/recovery error and preserve the quarantine object for manual recovery.

The implementation must not claim atomicity across arbitrary power loss. Interrupted states must be detectable and must not be silently deleted or adopted.

## 4. Missing, broken, and unsafe installations

Proposed behavior:

- **Valid registered installation:** perform the quarantine/registry-removal transaction.
- **Registry entry but installation directory missing:** remove the stale registry record and report that the package payload was already absent. No filesystem deletion occurs.
- **Registry entry with invalid manifest:** allow explicit uninstall of the registered directory after path safety checks. Manifest validity should not prevent removal of a package the user explicitly chose to uninstall.
- **Symlink/reparse point or unsafe managed root/target:** fail closed. Do not follow, delete, or silently unregister the unsafe object.
- **Unregistered orphan directory:** do not remove it in this slice. Orphan recovery/removal needs its own explicit policy.

The exact handling of a registered directory containing unexpected nested links/reparse points must be specified before implementation. The deletion routine must never traverse outside the captured target directory.

## 5. Registry and filesystem consistency

- The registry remains authoritative for whether betterVRAMd recognizes the plugin as installed.
- The package directory remains at `<managed-root>/<plugin-id>` while installed.
- Quarantine names must be reserved, unique, non-colliding, and excluded from normal orphan discovery.
- Quarantine objects left by interrupted operations must be visible to a diagnostic/recovery path, not silently purged.
- Registry mutation must use the existing strict validation and atomic-write behavior.
- The operation must never remove a pre-existing directory, a replacement directory, another plugin's files, the registry file, or the source `.bvrplugin` package.

## 6. API proposal

Add:

- `DELETE /v1/plugins/{plugin_id}`: invoke the application-level uninstall operation.

The route must not be confused with the removed placeholder delete behavior: it will remove an actual registered package and its registry record, not a declarative catalog descriptor. It must return structured status for successful removal, already-missing payload cleanup, and post-commit quarantine cleanup pending.

No Toolbox UI changes are included. The existing Tools / Plugins page remains a placeholder until its planned redesign.

## 7. Data-retention boundary

This slice removes only the managed installed package directory and its registry record.

It does not delete:
- plugin configuration;
- credentials or secrets;
- future plugin-owned persistent data;
- chat history or Tool events.

Those stores do not yet have an implemented plugin ownership/retention contract. They must not be guessed at or swept into package deletion. A later configuration/data slice must define explicit retention choices before such data can be removed.

## 8. Implementation and validation checklist

1. [ ] Confirm uninstall behavior for valid, missing, broken, and unsafe installations.
2. [ ] Confirm quarantine naming, interrupted-state visibility, and rollback behavior.
3. [ ] Implement a focused uninstall service using directory identity checks and the existing registry atomic-write path.
4. [ ] Add the minimal DELETE API route and structured response mapping.
5. [ ] Add focused tests for successful uninstall, source/unrelated-file preservation, broken/missing states, symlink/reparse rejection, replacement-path protection, registry-write rollback, and post-commit cleanup failure.
6. [ ] User runs focused uninstall, registry, discovery, and API tests.
7. [ ] Reconcile Slice 05 with the master design only after validation passes.

## 9. Acceptance criteria

- [ ] A registered plugin can be uninstalled through one application-level operation.
- [ ] The operation never follows or deletes a symlink/reparse point.
- [ ] The registry and visible installation state remain consistent on ordinary success/failure paths.
- [ ] Registry failure triggers a safe restore where possible; otherwise a distinct recovery error is reported.
- [ ] A post-commit cleanup failure is not misreported as an installed plugin.
- [ ] Missing/broken states are handled explicitly without touching unrelated paths.
- [ ] Orphans are not automatically adopted or deleted.
- [ ] No plugin code is imported, activated, launched, or executed.
- [ ] Configuration, credentials, and future user data are untouched.
- [ ] Focused user-run tests pass.

## 10. Open decisions before implementation

1. **Registered directory with an invalid manifest:** proposed behavior is to allow uninstall after filesystem/path safety checks, because uninstall should not require trusting or successfully parsing the package manifest. Confirm or revise.
2. **Nested symlink/reparse entries inside the installed directory:** proposed behavior is to reject the uninstall and preserve the whole directory for manual recovery rather than risk recursive deletion. Confirm or revise.

## 11. Changelog

- 2026-12-15: Created as the proposed next implementation slice after Slice 04 reconciliation. Scope is limited to safe package uninstall; update, configuration, retained data, runtime, security policy, and Toolbox UI remain deferred.
