# betterVRAMd P6 Implementation Slice 07 — Secure Credential Storage

**Status:** Proposed scope; implementation not started  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** `docs/P6_IMPLEMENTATION_SLICE_06_TEMP.md` (complete and reconciled)  
**Master design:** `docs/P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`

> This slice establishes a native secure-store boundary for plugin credentials. Secret material must never be written to ordinary configuration, plugin packages, registry files, logs, or chat history. No plugin code is executed in this slice.

## 1. Purpose

Provide a cross-platform credential service for installed plugins, backed by the operating system's native secure credential store:

- Windows: Windows Credential Manager.
- Linux: Secret Service or KWallet, where available.

The service returns opaque references that can be stored in ordinary plugin configuration. Secret material remains inside the OS credential store and is retrieved only through a trusted application-side service API.

If the OS secure store is unavailable, locked, unsupported, or cannot safely complete an operation, the service fails closed. There is no plaintext fallback.

## 2. Scope

### Included

- A platform-independent credential-service interface.
- A native secure-store backend strategy for Windows and Linux.
- Explicit secure-store availability/status reporting.
- Store, replace, retrieve, and delete operations scoped to a registered plugin.
- Opaque, versioned secret references with plugin ownership checks.
- Strict input bounds and validation for plugin IDs, references, labels, and secret values.
- No secret values in return objects, logs, exceptions, API responses, or persisted application files.
- Tests using a fake backend for service behavior, ownership isolation, and failure handling.
- Platform-specific integration tests where the host environment provides a real unlocked secure store.

### Explicitly excluded

- Plugin execution, activation, process lifecycle, or sandboxing.
- Giving plugin processes direct access to the OS credential store.
- Exposing secret retrieval through a public HTTP endpoint.
- Toolbox credential forms/UI.
- Integration instance configuration and credential-field schemas.
- Automatic credential deletion during plugin uninstall.
- Credential migration, backup/export, or cross-device synchronization.
- Secret sharing between plugins.
- Model access to secret values.
- Any plaintext-file, environment-variable, or in-memory persistence fallback.

## 3. Ownership and reference contract

- Every secret belongs to exactly one registered plugin.
- A secret reference is opaque to plugin configuration and model-facing components. It identifies a stored secret but contains no secret material.
- References are versioned and validated before every operation.
- A plugin may operate only on references owned by its own plugin ID.
- The service rejects unknown, malformed, or cross-plugin references.
- Store/replace returns only the reference and non-sensitive metadata.
- Retrieve is an internal trusted-service operation. It returns secret bytes/text only to the caller that explicitly requests resolution; it is not exposed by HTTP.
- Delete removes only the exact referenced item owned by the requesting plugin.
- No secret values or reference-resolution results are included in exception messages.

## 4. Native backend contract

- The application uses an explicit platform backend, not an arbitrary backend selected by ambient configuration.
- Windows uses Windows Credential Manager.
- Linux uses Secret Service or KWallet when a supported secure backend is available and unlocked.
- Backend selection must verify the selected implementation is one of the approved secure native providers.
- An unavailable, unsupported, locked, or failed backend returns a typed error/status.
- No plaintext, file-based, null, failover, or environment-backed backend is accepted.
- The backend stores secrets under an application-owned service namespace and plugin-scoped account identity.
- Plugin code never receives OS-store handles, backend objects, or direct OS credential-store access.

The platform choice is settled: use Windows Credential Manager on Windows and the Linux Secret Service interface, supporting Secret Service providers such as GNOME Keyring and KWallet where they expose that interface. Keep one platform-independent application service above these native adapters. Backend selection is explicit and fail-closed; do not delegate provider choice to a generic fallback chain.

The implementation must declare any required Linux D-Bus/Secret Service package in a dedicated optional dependency file. Windows uses the operating-system API. No generic plaintext-capable keyring fallback is permitted.

## 5. Storage and persistence

- Secret material exists only in the OS secure credential store.
- The application may persist opaque references in the ordinary plugin configuration file.
- No separate plaintext credential index or secret-value cache is introduced.
- Service/account identifiers must be deterministic enough to resolve an item from its reference and scoped to the application and plugin.
- Use bounded secret sizes and reject empty/oversized values.
- Do not persist secrets in temporary files, crash dumps, debug output, or API request logs.
- Do not expose secrets through repr/str of service objects or result dataclasses.

## 6. API boundary

No public secret retrieval endpoint is added.

A minimal local API may be considered for credential entry and deletion only if the existing API can guarantee that request bodies and secret values are not logged or echoed:

- Secure-store status endpoint returns availability/provider state only.
- Store/replace endpoint accepts secret input and returns an opaque reference only.
- Delete endpoint accepts an opaque reference and returns status only.
- Secret retrieval remains internal to a future trusted Integration/runtime service.

If the existing HTTP layer cannot guarantee non-logging and non-echoing of secret request bodies, defer HTTP credential entry and expose only the internal service in this slice.

## 7. Lifecycle and uninstall interaction

- Uninstalling a plugin does not automatically delete credentials in this slice.
- Credentials remain associated with the plugin ID and are inaccessible through normal service operations once the plugin is no longer registered.
- A future uninstall UX must offer an explicit retain/delete choice and call the credential service for deletion only after user confirmation.
- Reinstalling the same plugin ID may make retained credentials addressable again; this behavior must be explicit in user-facing lifecycle design before credential UI is added.
- No automatic orphan credential discovery or deletion is attempted.

## 8. Security and failure behavior

- No secret value is ever written to ordinary config, registry, package, logs, chat history, or HTTP response.
- The model never receives secret values.
- Plugin code never calls the OS credential API directly.
- Cross-plugin reference access is rejected.
- The service validates current plugin registration before store, resolve, replace, or delete.
- Backend exceptions are translated to typed, sanitized errors without embedding secret content.
- If the native store is unavailable or locked, operations fail closed.
- The application must not switch to a different unapproved backend or plaintext fallback.
- Secret retrieval is limited to trusted application code and should avoid unnecessary copies/lifetime extension.
- No plugin code is imported, activated, launched, or executed.

## 9. Implementation checklist

1. [x] Carry forward the agreed Windows Credential Manager and Linux Secret Service/KWallet architecture.
2. [x] Define a versioned opaque reference and plugin ownership contract.
3. [ ] Implement the platform-independent credential service and typed errors.
4. [ ] Implement explicit Windows and Linux native secure-store adapters.
5. [ ] Add fake-backend service tests and platform-gated integration tests.
6. [x] Keep secret retrieval internal; do not add public HTTP credential endpoints.
7. [ ] User runs focused validation on the available host platform.
8. [ ] Reconcile the completed slice with the master design.

## 10. Acceptance criteria

- [ ] Secret material is stored only in an approved OS secure store.
- [ ] No plaintext fallback exists.
- [ ] Service reports unavailable/locked/unsupported native stores and fails closed.
- [ ] Secret references are opaque, versioned, and scoped to one registered plugin.
- [ ] Cross-plugin access is rejected.
- [ ] Secret values never appear in logs, errors, reprs, API responses, chat history, or ordinary configuration.
- [ ] Retrieval is available only through trusted application-side service calls.
- [ ] Uninstall does not silently delete retained credentials.
- [ ] Fake-backend tests cover lifecycle, isolation, and failures.
- [ ] Platform integration tests pass where a native secure store is available.
- [ ] No plugin code is imported, activated, launched, or executed.

## 11. Deferred decisions

- Credential field declarations and user-facing forms.
- Integration instance ownership and sharing of credentials.
- Credential replacement/rotation UX and audit history.
- Retain/delete credential choice during uninstall.
- Credential migration and backup.
- Whether one credential may intentionally be shared between multiple plugins.
- Secret expiry and automatic rotation.
- Runtime delivery of credentials to isolated plugin processes without exposing them to the model.

## 12. Changelog

- 2026-12-15: Corrected to preserve the previously agreed native-store architecture. Windows Credential Manager and Linux Secret Service/KWallet are fixed requirements; no generic keyring fallback or public secret-retrieval endpoint.
