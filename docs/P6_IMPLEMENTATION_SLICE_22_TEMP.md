# betterVRAMd P6 Implementation Slice 22: Platform Sandbox Enforcement Design

**Status:** Design drafted, implementation not started  
**Branch:** `vmm-sleep-wake`  
**Predecessors:** Slice 20 sandbox policy model; Slice 21 runtime entrypoint contract  
**Master design:** `docs/P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`

## 1. Goal

Choose enforceable Windows and Linux primitives for the production plugin launcher, define what each primitive must enforce, and specify fail-closed capability checks and acceptance tests before writing OS process-launch code.

This slice is architecture and threat-boundary work only. It adds no executable launcher and does not change the existing guarantee that no plugin code is launched without an enforcing backend.

## 2. Security invariants

1. No plugin process is created until the launcher has constructed and verified every required restriction.
2. A requested capability must be enforced by an OS control or launch fails. Unsupported policy fields are never silently ignored.
3. The application, not the package, controls executable, arguments, working directory, environment, handles, mounts, and IPC endpoints.
4. Plugin package contents are immutable/read-only to the plugin process. Plugin writable data is limited to its dedicated private data/workspace directories.
5. The plugin cannot access betterVRAMd credentials or the host credential manager. Credentials cross only the separate private channel.
6. Plugin process descendants are contained and terminated with the owning plugin process.
7. No host stdin/stdout/stderr, inherited handle, environment variable, filesystem path, or command-line argument carries a secret.
8. The launcher reports the effective enforced policy and backend capabilities. It must not report a policy as enforced merely because it was parsed or passed to the backend.

## 3. Linux backend direction

Use a dedicated sandbox helper process based on Bubblewrap, with additional kernel controls applied inside the sandbox before plugin code is executed.

### Required controls

- **Mount/filesystem namespace:** construct a minimal filesystem view; bind the trusted interpreter/runtime read-only; bind the installed plugin package read-only; bind only the plugin's private data/workspace writable; add explicitly granted paths with exact requested access; provide minimal required pseudo-filesystems only.
- **Network:** use a new network namespace with no external interfaces for `network_access=false`. When network is explicitly allowed, the policy must state that this is broad network access unless a later network-proxy design narrows destinations.
- **Process isolation:** PID namespace and process supervision. Apply a seccomp policy to deny namespace creation, mount operations, ptrace, and other unnecessary process/kernel interfaces. Child process creation is denied unless explicitly allowed.
- **Filesystem hardening:** apply Landlock as a second, monotonic restriction layer where the running kernel supports all requested access rules. Bubblewrap mount layout and Landlock must agree; neither may widen the other.
- **Privilege hardening:** no_new_privs, no ambient capabilities, no inherited privileged file descriptors, no host D-Bus/session sockets, and no host namespace handles.
- **Resource limits:** apply configured rlimits before exec. Memory/process-count hard limits that cannot be guaranteed by rlimits alone require a supported cgroup v2 controller or another proven OS mechanism. Do not claim a hard memory cap from RLIMIT_AS alone.
- **Credential IPC:** use a dedicated Unix-domain socket or inherited anonymous socket endpoint created by the trusted launcher. The endpoint must be inaccessible to unrelated local users/processes, and the launcher must bind it to the child PID and plugin identity. No credential endpoint is mounted into the plugin filesystem.

### Linux support and fail-closed rules

- Bubblewrap must be present at a trusted, validated executable path and its required namespace/mount operations must pass a preflight check.
- Landlock ABI and requested rule support must be queried, not inferred from kernel version strings.
- Seccomp support and required filter installation must be verified before exec.
- If unprivileged user namespaces, mount namespaces, network namespaces, Landlock, seccomp, or a required cgroup control are unavailable for a requested policy, launch fails with a structured sandbox-unavailable reason.
- A policy may be accepted with a missing optional hard limit only when that limit is explicitly unset. A configured limit is mandatory and failure to apply it aborts launch.
- No automatic fallback to direct subprocess, plain namespace-only launch, or reduced isolation.

## 4. Windows backend direction

Use a native Win32 launcher that creates a dedicated per-plugin AppContainer identity and starts the trusted interpreter as an AppContainer process. A small native helper is preferred over a large ctypes-only implementation for complex structures, handle inheritance, and startup attributes; the helper itself must be shipped and verified as application-owned code.

### Required controls

- **Identity/process boundary:** create or derive a stable per-plugin AppContainer profile/SID; launch using `STARTUPINFOEX` with `PROC_THREAD_ATTRIBUTE_SECURITY_CAPABILITIES` and the AppContainer SID. Do not run plugin code under the application's unrestricted token.
- **Filesystem:** grant the AppContainer SID only the required package/runtime read access and plugin data/workspace write access through explicit ACLs. Explicit grants use narrowly scoped ACL entries and requested read/write rights. The installed package and interpreter remain read-only.
- **Network:** AppContainer network access is denied unless the required network capability is explicitly granted. The backend must map the policy to a reviewed capability set and fail if it cannot establish the intended access state.
- **Process descendants/resources:** assign the process to a Job Object before allowing it to run; set kill-on-job-close and configured process, memory, CPU, and active-process limits where supported. Apply child-process restrictions where the runtime contract and required process policy permit.
- **Environment/handles:** provide a newly constructed minimal environment block; inherit only explicitly selected anonymous pipes and the private credential endpoint. Do not inherit arbitrary parent handles.
- **Credential IPC:** use a dedicated named pipe with a restrictive security descriptor granting access to the application and exact AppContainer SID only. Verify the connecting client PID and bind it to the launched process. Do not use a broadly accessible named pipe or rely only on an unpredictable pipe name.
- **Other capabilities:** device, clipboard, desktop automation, and system-information permissions remain denied by default. Any future grant must have a concrete Windows security primitive and acceptance test; unsupported grants fail closed.

### Windows support and fail-closed rules

- The launcher must verify AppContainer profile creation/lookup, process attribute setup, Job Object assignment, ACL application, pipe ACL, and required process restrictions before releasing the child to run plugin code.
- If the process cannot be created suspended, fully configured, assigned to its job, and then resumed, terminate it and fail.
- If a requested policy cannot be represented by AppContainer capabilities/ACLs/job limits or a separately reviewed control, reject launch.
- No fallback to a normal user-token subprocess, restricted token without AppContainer, or ordinary Job Object alone.

## 5. Runtime and process lifecycle

The launch transaction must be ordered:

1. Validate plugin registry identity and installed package state.
2. Resolve the Slice 21 launch specification using trusted application interpreter.
3. Revalidate package immutability and safe path identity; avoid a check/use gap by opening/holding trusted handles or by relying on application-owned, non-writable install directories and OS ACL/mount enforcement.
4. Resolve the complete effective Slice 20 policy.
5. Create private credential IPC endpoint and process-specific security identity.
6. Create the process suspended or behind a trusted pre-exec helper.
7. Apply all filesystem, network, process, environment, device, resource, and IPC restrictions.
8. Verify process membership in the sandbox/job and verify endpoint ACL/identity.
9. Only then resume/exec plugin code and begin JSON-RPC initialization.
10. On exit, close the credential endpoint, reap all descendants, release sandbox resources, and report actual exit state.

A failed step before step 9 must terminate/reap the child and clean up endpoints and temporary resources. A process that cannot be proven contained must not enter the running state.

## 6. Backend capability negotiation

Each backend must expose a capability report with:
- platform/backend identifier and version;
- required kernel/OS features detected at runtime;
- supported policy fields;
- effective restrictions applied;
- resource limits actually installed;
- credential endpoint type and bound process identity.

The launcher compares this report with the requested effective policy. Missing or weaker controls are fatal. Do not persist a "sandboxed" status from a backend's self-assertion without validating concrete OS state.

## 7. Implementation sequencing

- **Slice 23:** Linux Bubblewrap/Landlock/seccomp launcher and Unix credential endpoint, behind a platform-specific backend interface; integration tests must prove denied network/filesystem/process behavior, not only inspect command arguments.
- **Slice 24:** Windows AppContainer native launcher, Job Object containment, ACL-scoped filesystem and named-pipe credential endpoint; tests must verify real access denial and process-tree cleanup.
- **Slice 25:** shared backend capability report, host integration, launch transaction/rollback, and cross-platform acceptance matrix.
- Platform implementation order may be adjusted if a platform's prerequisites cannot be met, but unsupported platforms remain unavailable rather than receiving a weaker fallback.

## 8. Acceptance requirements

- Plugin cannot read files outside explicitly granted roots.
- Plugin cannot write to package, application code, model files, or host configuration.
- Plugin cannot access network when denied.
- Plugin cannot spawn descendants when process execution is denied.
- Plugin cannot inspect or manipulate unrelated host processes.
- Plugin cannot access host environment secrets, credential stores, D-Bus/session sockets, desktop, clipboard, or devices when denied.
- Plugin cannot connect to another plugin's credential endpoint or impersonate another plugin instance.
- Closing/killing a plugin terminates all descendants and closes credential IPC.
- Every unsupported requested permission or limit fails before plugin code executes.
- Tests use actual OS behavior and adversarial subprocesses; mock launchers alone do not satisfy security acceptance.

## 9. External platform references

- Linux Landlock kernel documentation: https://docs.kernel.org/userspace-api/landlock.html
- Bubblewrap project and sandbox security notes: https://github.com/containers/bubblewrap
- Microsoft AppContainer isolation: https://learn.microsoft.com/en-us/windows/win32/secauthz/appcontainer-isolation
- Microsoft AppContainer launch procedure: https://learn.microsoft.com/en-us/windows/win32/secauthz/implementing-an-appcontainer
- Microsoft process-thread AppContainer attribute: https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-updateprocthreadattribute
- Microsoft Job Objects: https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects
- Microsoft named-object ACL guidance: https://learn.microsoft.com/en-us/windows/apps/develop/communication/sharing-named-objects

## 10. Checklist

- [x] Define cross-platform fail-closed invariants.
- [x] Select Linux backend primitives and support checks.
- [x] Select Windows backend primitives and support checks.
- [x] Define process creation, verification, and rollback ordering.
- [x] Define credential IPC requirements per platform.
- [x] Define capability negotiation and real-OS acceptance requirements.
- [ ] Review design decisions against target Windows and Linux deployment environments.
- [ ] Implement Linux backend.
- [ ] Implement Windows backend.
- [ ] Validate actual OS restrictions on both platforms.
