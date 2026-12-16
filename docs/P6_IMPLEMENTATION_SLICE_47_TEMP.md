# betterVRAMd P6 Implementation Slice 47: Plugin SIGKILL Investigation

**Status:** Preliminary diagnosis; kernel-level cause not yet established  
**Branch:** `vmm-sleep-wake`  
**Related slices:** 23 (Linux sandbox and delegated cgroup v2), 45 (Mock-test action runner), 46 (standalone Mock-test scope)

## Reported symptom

The user reported that the `mock-test-tool` plugin process exited unexpectedly after running for some time:

```text
2026-12-16 20:10:32 WARNING vramd.plugins.host:
Plugin mock-test-tool exited unexpectedly with code -9; stderr tail: '<empty>'
```

Exit code `-9` is the conventional subprocess return code for SIGKILL. It establishes forced termination but does not identify the sender. Empty stderr is expected when a process is killed without an opportunity to flush output.

## Code inspection findings

- The default sandbox policy sets all four explicit resource limits to `None`: memory bytes, process count, open files, and CPU seconds. Therefore the default policy does not install a per-plugin cgroup memory/process cap or RLIMIT CPU/open-file cap.
- The Linux launcher creates a delegated cgroup resource scope only when memory or process-count limits are explicitly configured. The default policy does not request one.
- When network access and process execution are denied, the seccomp implementation uses `SCMP_ACT_ERRNO`, not a seccomp kill action. Those capability denials should surface as syscall errors, not explain a SIGKILL by themselves.
- The host's unexpected-exit log currently reports only the numeric return code and stderr tail. It does not collect kernel OOM evidence.
- The code inspected so far contains no runtime idle timer or automatic stop path in `PluginRuntimeService`.

These findings mean the current evidence does **not** support blaming a configured per-plugin memory/process limit. A host/WSL OOM killer or another external SIGKILL source remains possible, but must be confirmed from kernel logs. Do not loosen sandbox controls blindly based only on `-9`.

## Frontend test correction

The Slice 46 frontend test used an end marker located before the Mock-test code section, causing the extracted test string to be empty. The assertion then failed despite the runtime readiness check being present. Corrected the test to locate the Mock-test refresh event listener after the section start and assert that the boundary exists.

Commit: `6c92ef6f4762f783da746dbda70d29cb63b9c7f7`.

## Next diagnostic evidence

After pulling the test correction, run:

```bash
{
  node --test tests/test_toolbox_navigation.js
  .venv/bin/python -m pytest -q tests/test_api_server.py -k 'direct_plugin_action_endpoint or plugin_action_dispatch_checks_tool_availability'
  dmesg -T 2>&1 | grep -Ei 'oom|out of memory|killed process|memory cgroup' | tail -n 40
  free -h
} | wl-copy
```

If `dmesg` is restricted, use:

```bash
{
  journalctl -k --since "2026-12-16 20:00:00" 2>&1 | grep -Ei 'oom|out of memory|killed process|memory cgroup' | tail -n 40
} | wl-copy
```

The kernel log around the reported exit is the key evidence. If it reports an OOM kill, inspect WSL memory pressure and the relevant cgroup. If it does not, trace other SIGKILL senders and plugin lifecycle events. Do not disable the sandbox or remove controls without identifying the source.

## Acceptance

- [ ] Corrected focused frontend test passes.
- [ ] Kernel logs identify or rule out an OOM kill at the reported time.
- [ ] The actual SIGKILL source is identified before changing runtime limits or sandbox capabilities.
- [ ] The mock-test plugin remains running during idle periods unless explicitly stopped or the application shuts down.
