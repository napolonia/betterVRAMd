# Toolbox Installation Manager — Implementation Slice 04: Lockfiles and Verified Artifact Cache (Temporary)

**Status:** Slice 04 complete. Checkpoints A–E accepted and user-validated.
**Branch:** `vmm-sleep-wake`
**Prerequisites:** Implementation Slices 01–03, all user-validated.
**Accepted design:** `TB_INSTALLATION_MANAGER_SLICE_01_SHARED_DEPENDENCY_DESIGN_TEMP.md`, especially the dependency source, pinning, SHA-256, cache, and Python wheel strategy sections.

## 1. Objective

Define and implement the concrete versioned Python wheel lock-file contract, then acquire the exact declared wheel artifacts from their declared HTTPS upstream and place only SHA-256-verified bytes into a content-addressed cache.

This is the first half of the accepted provider-isolated Python provisioning strategy. It does not create Python environments or install wheels into a provider runtime; that is a separate follow-on slice.

## 2. Scope

### Included

- Validate the versioned lock-file schema referenced by a manifest v2 Python runtime provider.
- Validate exact wheel identity, version, filename, source URL, SHA-256, Python compatibility metadata, and supported wheel tags.
- Reject ambiguous, incomplete, duplicate, unsafe, or unsupported lock entries before network access.
- Download only exact declared artifacts over HTTPS, with bounded streaming and controlled redirects.
- Calculate SHA-256 over completed downloaded bytes and compare it with the lock before the bytes can enter the verified cache.
- Store verified artifacts in a private content-addressed cache keyed by SHA-256.
- Re-verify cache contents against the requested digest before reuse; discard corrupt cache entries and fetch the exact declared artifact again.
- Use temporary files and atomic publication so partial downloads never appear as cache hits.
- Keep cache ownership separate from provider installation/resource ownership.
- Add focused tests for lock validation, download behavior, digest mismatch, redirects, size limits, cache reuse/corruption, and atomic cleanup.

### Explicitly excluded

- Creating provider-isolated virtual environments or installing wheels into them.
- Executing pip, setup scripts, package code, or unconstrained dependency resolution.
- Resolving package versions or dependency closures at install time.
- General package install/update/uninstall transaction orchestration.
- Provider state mutations, journal execution, runtime activation, Service provisioning, or Web Search migration.
- GitHub release assets, source archives, native package managers, source builds, or arbitrary binaries.
- Replacing or deleting the existing package-carried runtime materializer.

## 3. Checkpoint A — implementation audit (2026-12-19)

The current branch was inspected before choosing the implementation boundary.

### Existing behavior and reusable code

- `vramd/plugins/package.py` already verifies provider lock-file references are safe package members, regular files, and non-empty. It does not parse or validate lock-file contents yet.
- `vramd/plugins/runtime_materialization.py` is the existing offline package-carried wheel materializer. It checks each declared wheel SHA-256, validates wheel structure, detects aggregate size/member limits and destination collisions before creating the runtime directory, then extracts supported wheel contents. Its current destination is package-local `.bvrplugin-runtime/dependencies`.
- `vramd/plugins/wheel_validation.py` provides substantial reusable wheel validation: filename and distribution/version identity, supported tags, METADATA/WHEEL/RECORD consistency, RECORD hashes, path and file-type checks, rejection of `.pth` startup customization, and bounded archive expansion. The current compatibility profile is Linux x86_64 CPython 3.14, including pure-Python and supported ABI3/native wheel tags.
- `vramd/plugins/package_builder.py` computes SHA-256 values for the older manifest-v1 package-carried `runtime.wheels` declarations. It does not currently build provider lock files.
- `vramd/plugins/installation.py` materializes the older package-carried runtime inside a fresh package staging directory before atomically publishing the package. A materialization failure removes that staging directory and releases the package-operation lock.
- The manager state store already records source/artifact/hash/lock-reference provenance, but there is no verified artifact downloader or content-addressed cache.
- `LinuxPluginLaunchContextResolver` receives application-owned runtime roots and an application-owned Python executable. The existing launch path does not yet select a provider-specific interpreter or environment; that belongs to the later runtime-staging/activation slice.

### Decisions and boundaries

1. Reuse the current wheel validator as the structural authority; do not write a second wheel parser.
2. Keep the existing package-carried materializer working unchanged during this slice. New cache acquisition must not silently change current Integration behavior.
3. Lock files are data, never executable configuration. Runtime installation must not run package-authored scripts or perform dependency resolution.
4. A lock entry must pin one exact wheel artifact and expected SHA-256. A version-only requirement is insufficient.
5. The initial source strategy is the canonical PyPI index (`https://pypi.org`). Each lock entry pins exact normalized distribution name, version, wheel filename, compatibility tags, Requires-Python constraint, and SHA-256. At install time, the later downloader will query the exact PyPI project/version JSON endpoint, select only the exact filename, compare the index-published SHA-256 with the lock, and accept only the official `files.pythonhosted.org` artifact URL. No mirror fallback, alternate version, or unconstrained index search is permitted.
6. A cache hit is not trusted by filename or metadata alone; the cached bytes are re-hashed against the expected SHA-256 before use.
7. Cache paths are manager-owned and separate from provider installation paths. Cache eviction must never remove an installed provider environment.
8. Keep the current compatibility profile explicit. Broadening wheel/platform support requires a separately reviewed target-runtime compatibility contract, not an accidental widening in the downloader.

**Audit complete.** No production code was changed during this checkpoint.

## 4. Proposed lock-file contract

The lock file is independently versioned and referenced by the provider's validated `provisioning.lockfile` package-relative path.

Initial shape:

```json
{
  "lock_version": 1,
  "source": "https://pypi.org",
  "artifacts": [
    {
      "kind": "python-wheel",
      "name": "example-library",
      "version": "2.4.1",
      "filename": "example_library-2.4.1-py3-none-any.whl",
      "sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
      "requires_python": ">=3.14",
      "tags": ["py3-none-any"]
    }
  ]
}
```

The digest above is an illustrative placeholder, not a real artifact. The lock pins the canonical PyPI index once and identifies each artifact by exact normalized name, version, filename, tags, Requires-Python constraint, and SHA-256. The downloader resolves the actual file URL from the exact PyPI project/version metadata response, then requires its filename and published SHA-256 to match the lock before downloading. It must not discover a substitute artifact.

## 5. Checkpoint B — lock-file validation implementation

Implemented on 2026-12-19:

- Added `vramd/plugins/python_lockfile.py` with a strict lock v1 parser and normalized immutable records.
- Lock v1 has exact top-level fields `lock_version`, `source`, and `artifacts`; source is currently fixed to canonical `https://pypi.org`.
- Each wheel entry has exact fields `kind`, `name`, `version`, `filename`, `sha256`, `requires_python`, and `tags`.
- Distribution names are normalized using PEP 503 separator/case normalization. The wheel filename is checked against the declared name/version and the existing Linux x86_64 CPython 3.14 compatibility profile.
- Requires-Python accepts the intentionally supported comparison subset (`==`, `!=`, `<`, `<=`, `>`, `>=`, `~=`, plus wildcard equality/inequality) and must include CPython 3.14.0. Unsupported specifier syntax fails closed.
- The lock parser rejects duplicate JSON keys, non-finite numbers, invalid UTF-8/JSON, unknown fields, unsupported versions/sources, duplicate distribution/version entries, mismatched tags, malformed SHA-256, excessive size/depth/artifact/tag counts, and non-JSON object data.
- `wheel_validation.py` now exposes filename-only parsing backed by the same compatibility parser used for full wheel validation. No second wheel filename grammar was introduced.
- `inspect_package` now parses every referenced provider lock file after validating its package membership, regular-file status, non-empty content, and size bound. Package building inherits this validation because it finishes by inspecting the completed archive.
- No network access, artifact download, cache write, environment creation, or runtime installation was added.

Focused implementation tests added:
- `tests/test_plugin_python_lockfile.py`
- Additional package-inspection tests in `tests/test_plugin_package.py`

Suggested focused validation command:

```bash
.venv/bin/python -m pytest -q \
  tests/test_plugin_python_lockfile.py \
  tests/test_plugin_package.py \
  tests/test_plugin_package_builder.py \
  tests/test_plugin_wheel_validation.py \
  tests/test_plugin_manifest.py
```

## 6. Checkpoint C — exact artifact acquisition implementation

Implemented on 2026-12-19:

- Added `vramd/plugins/python_artifact_download.py` with `acquire_python_wheel`, which accepts a normalized `PythonWheelArtifact` and re-validates its complete lock-entry contract before any network request.
- Resolves only the exact `https://pypi.org/pypi/{normalized-name}/{exact-version}/json` endpoint. Metadata is bounded to 8 MiB and parsed with duplicate-key and non-finite JSON rejection.
- Requires the PyPI project name/version, exact wheel filename, `bdist_wheel` package type, published SHA-256, and `Requires-Python` value to match the lock entry. Missing or duplicate exact filenames are rejected.
- Accepts only HTTPS URLs on the exact `files.pythonhosted.org` host, without credentials or non-default ports. The standard-library redirect handlers enforce separate host allowlists for PyPI metadata and wheel downloads, and the final response URL is checked again.
- Streams wheel bytes in 64 KiB chunks into a newly-created private temporary directory/file (POSIX modes 0700/0600), enforces a 512 MiB artifact limit and PyPI/HTTP size agreement, computes SHA-256 while streaming, flushes and fsyncs the file, and rejects any mismatch.
- HTTP errors, malformed metadata, identity/digest/compatibility/size mismatches, disallowed redirects, and interrupted streams fail without leaving partial temporary artifacts. The returned `DownloadedPythonWheel` exposes explicit cleanup.
- Exported the downloader API from `vramd.plugins`.
- No cache publication, environment creation, wheel installation, pip invocation, dependency resolution, or changes to the existing package-carried runtime materializer.

Focused tests added in `tests/test_plugin_python_artifact_download.py` cover exact endpoint/filename selection, metadata identity, duplicate/missing files, source and redirect restrictions, published and downloaded hashes, Requires-Python, size limits, private permissions, interrupted transfers, cleanup, and invalid lock-entry objects.

Suggested focused validation command:

```bash
.venv/bin/python -m pytest -q \
  tests/test_plugin_python_artifact_download.py \
  tests/test_plugin_python_lockfile.py \
  tests/test_plugin_package.py \
  tests/test_plugin_package_builder.py \
  tests/test_plugin_wheel_validation.py \
  tests/test_plugin_manifest.py
```

## 7. Implementation tasklist

### Checkpoint B — lock-file validation

- [x] Define and document exact lock v1 fields, types, bounds, and normalization.
- [x] Validate unique normalized distribution/version/artifact identities.
- [x] Validate wheel filename, declared name/version, tags, and `requires_python` against the supported application runtime profile.
- [x] Pin the canonical PyPI index at lock level. Exact artifact URLs are resolved later from the official project/version metadata endpoint; no arbitrary source URL is accepted in a lock.
- [x] Validate lowercase 64-character SHA-256 digests.
- [x] Reject unknown fields, duplicate JSON keys, non-finite values, excessive size/depth/count, and malformed UTF-8/JSON.
- [x] Integrate lock validation into package inspection for provider lock-file references without changing manifest-v1 package-carried runtime behavior.
- [x] Add focused lock parser and package-inspection tests.

### Checkpoint C — exact artifact acquisition

- [x] Implement a downloader that accepts only validated lock entries.
- [x] Stream to a private temporary file with a documented artifact-size bound.
- [x] Enforce HTTPS for the initial URL and every redirect; do not follow a redirect to an undeclared host.
- [x] Compute SHA-256 while streaming and reject a mismatch before cache publication.
- [x] Handle HTTP errors, interrupted transfers, oversized bodies, malformed responses, and cancellation/cleanup without leaving partial cache entries.
- [x] Do not retry with another version, filename, source, or mirror.

### Checkpoint D — verified content-addressed cache

Implemented:

- Added `vramd/plugins/python_artifact_cache.py` with `PythonArtifactCache`, `CachedPythonWheel`, `PythonArtifactCacheError`, and `default_python_artifact_cache_root`.
- The default cache is under the platform cache directory (`XDG_CACHE_HOME/bettervramd/python-artifacts` on Linux, `LOCALAPPDATA/betterVRAMd/cache/python-artifacts` on Windows), separate from plugin registry and provider installation paths.
- Cache layout is deterministic: `sha256/<first-two-hex>/<full-sha256>.whl`.
- Lock entries are revalidated before lookup. Existing cache hits are opened as regular files without following symlinks where supported and are re-hashed before reuse.
- A digest-mismatched regular cache entry is removed and the exact requested lock entry is reacquired through the Slice 04 downloader. Symlink, reparse-point, and non-regular substitutions fail closed.
- Download staging bytes are independently re-hashed, copied into a private same-filesystem temporary file, flushed and fsynced, then atomically published with `os.replace`. Temporary cache files are removed on failed staging/publication; downloader-owned temporary directories are cleaned after use.
- Cache directories/files use private permissions. This checkpoint deliberately adds no eviction or reference-counting behavior; cache retention/eviction remains a separate manager concern and is not coupled to provider removal.
- Exported the cache API from `vramd.plugins`.
- Added `tests/test_plugin_python_artifact_cache.py` for deterministic paths, cache reuse, re-hashing and corruption recovery, unverified staging rejection, symlink rejection, concurrent same-digest publication, failed-publication cleanup, and invalid lock entries.

Suggested focused validation command:

```bash
.venv/bin/python -m pytest -q \
  tests/test_plugin_python_artifact_cache.py \
  tests/test_plugin_python_artifact_download.py \
  tests/test_plugin_python_lockfile.py \
  tests/test_plugin_package.py \
  tests/test_plugin_package_builder.py \
  tests/test_plugin_wheel_validation.py \
  tests/test_plugin_manifest.py
```

**Implementation and user validation are complete:** the focused Checkpoint D test run passed.

- [x] Choose a manager-owned cache root and deterministic SHA-256 path layout.
- [x] Use private directories/files and reject symlink/reparse-point substitutions.
- [x] Publish verified temporary downloads atomically.
- [x] Re-hash cache hits before returning them.
- [x] Remove a corrupt cache entry and reacquire only the exact pinned artifact.
- [x] Keep cache eviction/reference management outside provider installation deletion.
- [x] Add focused tests for cache reuse, corruption, races/collisions, atomicity, and cleanup.

### Checkpoint E — acceptance

- [x] Run only focused lock, downloader, cache, wheel-validation, and package-inspection tests for the completed checkpoints.
- [x] Record the exact user-run command and result for Checkpoints B, C, and D.
- [x] Confirm the existing package-carried runtime tests remain unchanged and passing: `tests/test_plugin_runtime_materialization.py` **7 passed in 0.21s**.
- [ ] Record implementation commits and close this slice only after user validation.

## 8. Acceptance criteria

1. A provider lock file is strictly parsed and validated before network access.
2. Every downloaded artifact is selected by exact declared identity and HTTPS source.
3. The expected SHA-256 comes from the lock, never from the downloaded response.
4. No unverified or partial artifact is visible in the cache.
5. Cache hits are re-verified against the requested digest.
6. No fallback source/version, pip resolver, package script, or package code is executed.
7. Existing package-carried runtime materialization remains behaviorally unchanged.
8. Focused tests pass and the user validates the result.

## 9. Checkpoint record

Checkpoint A audit completed on 2026-12-19. Checkpoint B implementation and user validation completed on 2026-12-19. The user ran the focused command listed in Section 5 (lock parser, package inspection, package builder, wheel validation, and manifest tests): **216 passed in 3.94s**. Checkpoint C implementation and user validation completed on 2026-12-19. The user ran the focused command listed in Section 6 (downloader, lock parser, package inspection, package builder, wheel validation, and manifest tests): **236 passed in 2.01s**. The initial run had one failure because the temporary-root safety check occurred after the PyPI metadata request; the check was moved before all network access and the test now asserts zero requests for an unsafe root. Checkpoint D implementation and user validation completed on 2026-12-19. The user ran the focused command listed in Section 7 (cache, downloader, lock parser, package inspection, package builder, wheel validation, and manifest tests): **244 passed in 2.64s**. Checkpoint E acceptance completed on 2026-12-19. The user independently ran `.venv/bin/python -m pytest -q tests/test_plugin_runtime_materialization.py`: **7 passed in 0.21s**. This confirms the existing package-carried runtime materialization path remains intact. Slice 04 is complete.
