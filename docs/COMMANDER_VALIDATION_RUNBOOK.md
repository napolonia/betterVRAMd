# Local Validation Runbook

> Validation plan for branch `vmm-sleep-wake`. The user runs the commands locally in WSL and performs browser checks directly. Commander is not required. Keep this file until the acceptance campaign is complete.

## 1. Purpose and operating rules

This runbook consolidates the remaining validation into ordered, independently executable sessions. Each session has one objective, explicit commands, prerequisites, expected outcomes and a stopping point.

- Run sessions in order unless a prerequisite blocks progress. Do not combine separate live-GPU or failure-injection sessions.
- Start every session with the baseline commands in Section 2. Record the exact commit and worktree state.
- Preserve the user's local `config/default.toml` changes. **Do not stash, reset, checkout, overwrite, or automatically restore that file.**
- Do not change persistent configuration as part of a smoke test. If a test requires a different setting, stop and agree on a reversible change first.
- Record every test group as PASS, FAIL, BLOCKED or NOT RUN. Include exact command, counts, duration, key output and unresolved issues.
- If a test fails, preserve the complete failure output. Do not change production code while conducting an acceptance session. Test-only corrections require explicit authorization.
- Do not claim browser, runtime or hardware acceptance from Python/Node mock tests.
- betterVRAMd owns scheduling and worker lifecycle policy. Do not use llama.cpp `/internal/sleep` as the lifecycle controller.
- Use disposable conversations, Library files and model requests. Back up persistent application data before destructive database/migration tests.
- Never inject a worker/GPU failure or terminate a process until the target and cleanup procedure are understood.
- After each session, append its result under Section 6 before starting the next one. Update Development Status/Roadmap only when the evidence changes. Commit documentation after recording results.

### Evidence labels

- **Automated regression:** Python/Node/CTest test results.
- **CLI acceptance:** command-line behavior and terminal interaction.
- **Browser acceptance:** actual WebUI interaction in a real browser.
- **Runtime acceptance:** actual worker/model inference and lifecycle behavior.
- **Hardware acceptance:** measured device/host resource behavior.
- A PASS in one category does not imply a PASS in another.

## 2. Baseline commands (run at the start of every session)

~~~bash
cd ~/projects/betterVRAMd

# Inspect before pulling. The known local config edit is intentional.
git status --short --branch
git diff -- config/default.toml
git rev-parse HEAD
git log -1 --oneline

# Fast-forward only. Do not reset or discard local changes.
git pull --ff-only origin vmm-sleep-wake

git status --short --branch
git rev-parse HEAD
git log -1 --oneline
.venv/bin/python --version
node --version
~~~

Record date/time, branch, starting/ending commit, dirty files, Python/Node versions, OS/WSL, GPU/driver/CUDA, model GGUF and mmproj paths, betterVRAMd state/config location, and llama.cpp commit/build path where relevant.

**WSL GPU telemetry note:** this environment has a known driver/tooling issue with bare `nvidia-smi`, which may emit partial output and segfault. For all WSL GPU readings, use explicit targeted queries such as `nvidia-smi --query-gpu=name,memory.total,memory.used,memory.free,utilization.gpu,driver_version --format=csv`. For time-series sampling, use the timestamped targeted query specified in Session 31. Do not interpret failure of the bare command as a betterVRAMd monitoring failure.

If the pull refuses because of local changes, stop and resolve deliberately. Never use `git reset --hard`, `git clean`, or stash the user's config automatically.

## 3. Latest verified automated baseline

The user most recently completed Session 26 on 2026-12-09:

- `.venv/bin/python -m pytest -q`: **889 passed in 111.80s**.
- `node --test tests/test_*.js tests/test_*.mjs`: **43 passed, 0 failed** in 523.77 ms.
- `.venv/bin/python -m compileall -q vramd`: PASS.
- Root CLI help and all ten command-group help checks: PASS.
- `.venv/bin/python -m vramd config validate`: PASS.
- Read-only model/resource/queue/cache JSON commands: PASS; both registered models remained unloaded, with no active or retained worker.
- The prior focused dashboard/manager/multi-model/SLEEP-WAKE checkpoint remains **175 passed in 1.71s**.
- These results do not close browser, full TTY, P4 measured-admission or P5 allocator-level validation.

## 4. Consolidated upcoming sessions

Run these in order. Each session is deliberately bounded. The commands below are intended to be copied into the WSL terminal from the repository root.

### Session 26 — Automated regression refresh (Python, Node, compile and CLI)

**Objective:** establish a fresh automated baseline for the current branch before more manual acceptance.

**Commands:**

~~~bash
cd ~/projects/betterVRAMd

.venv/bin/python -m compileall -q vramd
.venv/bin/python -m pytest -q

node --test tests/test_*.js tests/test_*.mjs

.venv/bin/python -m vramd --help
.venv/bin/python -m vramd config validate

for command in status version model resource run chat queue cache config shell; do
  .venv/bin/python -m vramd "$command" --help >/dev/null || exit 1
done

.venv/bin/python -m vramd model list --json
.venv/bin/python -m vramd resource budget --json
.venv/bin/python -m vramd queue status --json
.venv/bin/python -m vramd queue list --json
.venv/bin/python -m vramd cache status --json
~~~

**Ran output:**
~~~bash
hramos@HRamosPC:~/projects/betterVRAMd$ cd ~/projects/betterVRAMd

# Inspect before pulling. The known local config edit is intentional.
git status --short --branch
git diff -- config/default.toml
git rev-parse HEAD
git log -1 --oneline

# Fast-forward only. Do not reset or discard local changes.
git pull --ff-only origin vmm-sleep-wake

git status --short --branch
git rev-parse HEAD
git log -1 --oneline
.venv/bin/python --version
node --version
## vmm-sleep-wake...origin/vmm-sleep-wake
 M config/default.toml
diff --git a/config/default.toml b/config/default.toml
index bfd8f88..386365a 100644
--- a/config/default.toml
+++ b/config/default.toml
@@ -41,14 +41,14 @@ enabled = true
 device_index = 0

 # Conservative initial budget for GTX 1050 (4 GB)
-max_vram_mb = 1800
+max_vram_mb = 4000

 monitor_interval_seconds = 1
 verify_memory_release = true

 # Future automatic budgeting
-automatic_budget = true
-minimum_free_vram_mb = 512
+automatic_budget = false
+minimum_free_vram_mb = 0

 # ============================================================
 # SYSTEM MEMORY
@@ -129,7 +129,7 @@ supported_formats = ["gguf"]
 # ============================================================

 [api]
-enabled = false
+enabled = true
 host = "127.0.0.1"
 port = 8765
 authentication = false
a45c8f1630507f6c8982a488e86c28f8ca1c1be9
a45c8f1 (HEAD -> vmm-sleep-wake, origin/vmm-sleep-wake) docs: polish local validation runbook commands
From https://github.com/napolonia/betterVRAMd
 * branch            vmm-sleep-wake -> FETCH_HEAD
Already up to date.
## vmm-sleep-wake...origin/vmm-sleep-wake
 M config/default.toml
a45c8f1630507f6c8982a488e86c28f8ca1c1be9
a45c8f1 (HEAD -> vmm-sleep-wake, origin/vmm-sleep-wake) docs: polish local validation runbook commands
Python 3.14.4
v22.22.1
hramos@HRamosPC:~/projects/betterVRAMd$ cd ~/projects/betterVRAMd

.venv/bin/python -m compileall -q vramd
.venv/bin/python -m pytest -q

node --test tests/test_*.js tests/test_*.mjs

.venv/bin/python -m vramd --help
.venv/bin/python -m vramd config validate

for command in status version model resource run chat queue cache config shell; do
  .venv/bin/python -m vramd "$command" --help >/dev/null || exit 1
done

.venv/bin/python -m vramd model list --json
.venv/bin/python -m vramd resource budget --json
.venv/bin/python -m vramd queue status --json
.venv/bin/python -m vramd queue list --json
.venv/bin/python -m vramd cache status --json
................................................................................................................ [ 12%]
................................................................................................................ [ 25%]
................................................................................................................ [ 37%]
................................................................................................................ [ 50%]
................................................................................................................ [ 62%]
................................................................................................................ [ 75%]
................................................................................................................ [ 88%]
.........................................................................................................        [100%]
889 passed in 111.80s (0:01:51)
✔ context trimming never keeps half of a completed exchange (8.5032ms)
✔ context trimming keeps a completed exchange together when it fits (0.5099ms)
✔ context trimming does not retain an orphaned assistant when its turn exceeds budget (0.55ms)
✔ context trimming excludes incomplete exchanges and retains the latest prompt (1.764ms)
✔ a failed turn with no answer is marked incomplete and excluded from follow-up context (1.003101ms)
✔ a failed turn with useful partial output remains available as context (0.7021ms)
✔ the newest prompt is retained intact when it alone exceeds the approximate budget (0.709ms)
✔ image-bearing exchanges are trimmed atomically against image count and byte limits (1.0961ms)
✔ failed turns preserve submitted image and Library attachment content (1.4532ms)
✔ unanswered failed turns exclude their submitted attachments from follow-up context (1.771ms)
✔ Enter submits and does not alter the textarea (10.842101ms)
✔ Shift+Enter forwards the editor event and lets its list handler add a prefix (2.3929ms)
✔ Shift+Enter continues an ordered Markdown list (1.2299ms)
✔ Shift+Enter preserves a selected range replacement (0.8708ms)
✔ Shift+Enter falls back to a plain newline outside a list (1.0842ms)
✔ Tab indents the current line and restores the caret (0.706ms)
✔ Shift+Tab outdents the current line and restores the caret (0.6698ms)
✔ IME composition Enter is left untouched (0.4926ms)
✔ IME keyCode 229 is left untouched (1.1395ms)
✔ dispose removes the adapter and disposes the editor (2.34ms)
✔ vendored markdown-it renders the supported structured Markdown fixture (35.793802ms)
✔ plain ASCII tables are not converted into semantic Markdown tables (4.7344ms)
Message action tests passed (copy formatting, accessibility, clipboard success/failure, fallback, disabled state).
✔ tests/test_message_actions.js (302.181718ms)
✔ merges new snapshots without dropping previously loaded rows (10.577501ms)
✔ deduplicates request IDs and sorts equal timestamps by descending ID (0.479ms)
✔ ignores malformed rows without request IDs (0.2889ms)
✔ restores a completed chat with its original transcript and answer (0.7491ms)
✔ restores partial failed chat output but rejects malformed or plain-completion requests (0.6381ms)
✔ buildConversationFromRequest restores model-emitted reasoning separately (0.6149ms)
✔ buildConversationFromRequest restores partial reasoning after cancellation (0.5579ms)
✔ buildConversationFromRequest restores partial answer after failure (0.4007ms)
✔ buildConversationFromRequest marks whitespace-only failed output as incomplete (1.0436ms)
✔ buildConversationFromRequest restores reasoning-only interrupted output (1.0116ms)
✔ restores a completed empty response without reasoning as an incomplete recoverable turn (0.4991ms)
✔ restores reasoning-only completed output as an incomplete recoverable turn (0.251ms)
✔ SSE parser handles chunking, error events, missing DONE, and HTTP errors (102.182806ms)
✔ consumeSSE cancels the reader as soon as DONE arrives (1.447401ms)
✔ consumeSSE preserves CRLF pairs split across stream chunks (1.3204ms)
✔ consumeSSE accepts CR-only separators across arbitrary stream chunks (1.771ms)
✔ consumeSSE accepts CR-only separators without a readable stream (0.8755ms)
✔ shared API error formatter classifies HTTP, network, timeout, and malformed responses (1.47ms)
✔ consumeSSE preserves the final incomplete-turn marker (0.7903ms)
✔ consumeSSE preserves separate reasoning and answer deltas (2.3739ms)
ℹ tests 43
ℹ suites 0
ℹ pass 43
ℹ fail 0
ℹ cancelled 0
ℹ skipped 0
ℹ todo 0
ℹ duration_ms 523.769831
usage: vramd [-h] <command> ...

betterVRAMd - Resource-aware local LLM management.

options:
  -h, --help  show this help message and exit

available commands:
  <command>
    status    Show application and resource status.
    version   Show betterVRAMd version.
    model     Register and manage models.
    resource  Inspect RAM, VRAM and resource budgets.
    run       Generate a single response from a required prompt.
    chat      Start an interactive conversation.
    queue     Inspect and manage inference requests.
    cache     Inspect and manage the RAM cache.
    config    Inspect, edit, persist, and validate application configuration.
    shell     Start the interactive management shell.
+--------------------------+
| Configuration validation |
+--------------------------+
| Valid : Yes              |
+--------------------------+
2026-12-09 07:02:11 INFO vramd.core.manager: betterVRAMd manager started
[
  {
    "name": "qwen2.5-coder-3b-instruct-q4_k_m",
    "path": "/home/hramos/models-tmp/qwen2.5-coder-3b-instruct-q4_k_m.gguf",
    "mmproj_path": null,
    "chat_capabilities": {
      "supports_reasoning_budget": false,
      "supports_reasoning_channel": false,
      "supports_thinking_toggle": false
    },
    "size_bytes": 2104932800,
    "size_mb": 2007.42,
    "state": "registered",
    "active": false,
    "worker_retained": false,
    "worker_running": false,
    "worker_tracked": false,
    "worker_pid": null,
    "worker_quarantined": false,
    "cached": false,
    "cache_size_bytes": null,
    "cache_warmed": false,
    "gpu_layers": null,
    "gpu_policy": null,
    "is_default": true
  },
  {
    "name": "Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M",
    "path": "/home/hramos/models-tmp/Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M.gguf",
    "mmproj_path": "/home/hramos/models-tmp/mmproj-Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-BF16.gguf",
    "chat_capabilities": {
      "supports_reasoning_budget": true,
      "supports_reasoning_channel": true,
      "supports_thinking_toggle": true
    },
    "size_bytes": 2707513696,
    "size_mb": 2582.09,
    "state": "registered",
    "active": false,
    "worker_retained": false,
    "worker_running": false,
    "worker_tracked": false,
    "worker_pid": null,
    "worker_quarantined": false,
    "cached": false,
    "cache_size_bytes": null,
    "cache_warmed": false,
    "gpu_layers": null,
    "gpu_policy": null,
    "is_default": false
  }
]
2026-12-09 07:02:11 INFO vramd.core.manager: betterVRAMd manager stopped
2026-12-09 07:02:11 INFO vramd.core.manager: betterVRAMd manager started
{
  "total_vram_mb": 4096.0,
  "used_vram_mb": 121.84,
  "available_vram_mb": 3974.16,
  "allocatable_vram_mb": 3462.16,
  "total_ram_mb": 9947.66,
  "available_ram_mb": 9266.71,
  "allocatable_ram_mb": 3584,
  "gpu_allowed": true,
  "warnings": [
    "A runtime-overhead reserve of 512 MiB is excluded from the RAM allocation budget.",
    "A runtime-overhead reserve of 512 MiB is excluded from the VRAM allocation budget."
  ]
}
2026-12-09 07:02:11 INFO vramd.core.manager: betterVRAMd manager stopped
2026-12-09 07:02:12 INFO vramd.core.manager: betterVRAMd manager started
{
  "enabled": true,
  "queued": 0,
  "running": 0,
  "completed": 0,
  "failed": 0,
  "cancelled": 0
}
2026-12-09 07:02:12 INFO vramd.core.manager: betterVRAMd manager stopped
2026-12-09 07:02:12 INFO vramd.core.manager: betterVRAMd manager started
[]
2026-12-09 07:02:12 INFO vramd.core.manager: betterVRAMd manager stopped
2026-12-09 07:02:13 INFO vramd.core.manager: betterVRAMd manager started
{
  "cached_models": [],
  "count": 0
}
2026-12-09 07:02:13 INFO vramd.core.manager: betterVRAMd manager stopped
hramos@HRamosPC:~/projects/betterVRAMd$
~~~

**Pass:** compileall exits 0; all Python and Node tests pass; every help command exits 0; config validates; read-only JSON commands return valid JSON and do not load a model.

**Stop:** on any failure, capture the failing command and complete output. Do not continue into model/GPU work until the automated baseline is understood.

### Session 27 — Interactive CLI/TTY acceptance

**Objective:** finish the real-terminal checks that Commander could not perform, especially raw Tab/arrow-key events.

**Read-only baseline:**

~~~bash
cd ~/projects/betterVRAMd
.venv/bin/python -m vramd --help
.venv/bin/python -m vramd shell --help
.venv/bin/python -m vramd model list
.venv/bin/python -m vramd status
~~~

**Interactive shell:**

~~~bash
cd ~/projects/betterVRAMd
.venv/bin/python -m vramd shell --debug
~~~

At the `vramd>` prompt, manually exercise:

1. `help`, `version`, `status`, `model list`, `resource budget`.
2. Enter `mo` then press the physical Tab key; verify model-command completion.
3. Enter a model-path prefix and press Tab; verify path completion without changing files.
4. Run `version`, then press Up-arrow; verify command history.
5. Exit and restart the shell; verify history persists.
6. Verify shell history directory/file permissions are private (directory 0700, file 0600):
   `stat -c '%a %n' ~/.local/state/bettervramd ~/.local/state/bettervramd/shell_history` (adjust only if the configured XDG state directory differs).
7. Test the shell's executable-prefix shorthand by entering `vramd version` at the interactive `vramd>` prompt. Expected output: the version (currently `0.1.0`) followed by the prompt. This is read-only and does not load a model. The implementation strips a leading `vramd` token before parsing the remaining command. (The history Up-arrow and `-h COMMAND` / `--help COMMAND` checks have since been confirmed in Session 27.)
8. Test Ctrl-C during a harmless long-running command only if one is available; verify the documented cancellation/exit status. Do not interrupt model loading during this session.
9. Type `exit` and confirm clean shutdown.

**Non-TTY/output checks:**

~~~bash
cd ~/projects/betterVRAMd
printf 'version\nexit\n' | .venv/bin/python -m vramd shell
.venv/bin/python -m vramd version --no-color
TERM=dumb .venv/bin/python -m vramd version
.venv/bin/python -m vramd model list --json | .venv/bin/python -c 'import json,sys; json.load(sys.stdin); print("valid JSON")'
~~~


**Ran Output:**

~~~bash
hramos@HRamosPC:~/projects/betterVRAMd$ cd ~/projects/betterVRAMd

# Inspect before pulling. The known local config edit is intentional.
git status --short --branch
git diff -- config/default.toml
git rev-parse HEAD
git log -1 --oneline

# Fast-forward only. Do not reset or discard local changes.
git pull --ff-only origin vmm-sleep-wake

git status --short --branch
git rev-parse HEAD
git log -1 --oneline
.venv/bin/python --version
node --version
## vmm-sleep-wake...origin/vmm-sleep-wake
 M config/default.toml
diff --git a/config/default.toml b/config/default.toml
index bfd8f88..386365a 100644
--- a/config/default.toml
+++ b/config/default.toml
@@ -41,14 +41,14 @@ enabled = true
 device_index = 0

 # Conservative initial budget for GTX 1050 (4 GB)
-max_vram_mb = 1800
+max_vram_mb = 4000

 monitor_interval_seconds = 1
 verify_memory_release = true

 # Future automatic budgeting
-automatic_budget = true
-minimum_free_vram_mb = 512
+automatic_budget = false
+minimum_free_vram_mb = 0

 # ============================================================
 # SYSTEM MEMORY
@@ -129,7 +129,7 @@ supported_formats = ["gguf"]
 # ============================================================

 [api]
-enabled = false
+enabled = true
 host = "127.0.0.1"
 port = 8765
 authentication = false
ef4277a81ce14046abdd363de11b8ee2a958e5b4
ef4277a (HEAD -> vmm-sleep-wake, origin/vmm-sleep-wake) docs: record session 26 automated validation results
From https://github.com/napolonia/betterVRAMd
 * branch            vmm-sleep-wake -> FETCH_HEAD
Already up to date.
## vmm-sleep-wake...origin/vmm-sleep-wake
 M config/default.toml
ef4277a81ce14046abdd363de11b8ee2a958e5b4
ef4277a (HEAD -> vmm-sleep-wake, origin/vmm-sleep-wake) docs: record session 26 automated validation results
Python 3.14.4
v22.22.1
hramos@HRamosPC:~/projects/betterVRAMd$ cd ~/projects/betterVRAMd
.venv/bin/python -m vramd --help
.venv/bin/python -m vramd shell --help
.venv/bin/python -m vramd model list
.venv/bin/python -m vramd status
usage: vramd [-h] <command> ...

betterVRAMd - Resource-aware local LLM management.

options:
  -h, --help  show this help message and exit

available commands:
  <command>
    status    Show application and resource status.
    version   Show betterVRAMd version.
    model     Register and manage models.
    resource  Inspect RAM, VRAM and resource budgets.
    run       Generate a single response from a required prompt.
    chat      Start an interactive conversation.
    queue     Inspect and manage inference requests.
    cache     Inspect and manage the RAM cache.
    config    Inspect, edit, persist, and validate application configuration.
    shell     Start the interactive management shell.
usage: vramd shell [-h] [--debug | --no-debug] [--no-color] [--quiet]

options:
  -h, --help  show this help message and exit
  --debug     Enable debug output and tracebacks.
  --no-debug  Disable debug output and tracebacks.
  --no-color  Disable automatic colors in interactive terminal output.
  --quiet     Suppress banners and lifecycle progress; keep results and errors.
2026-12-09 07:11:37 INFO vramd.core.manager: betterVRAMd manager started
Registered models
+--------------------------------------------------+---------+------------+------------+
| Name                                             | Size Mb | State      | Is Default |
+--------------------------------------------------+---------+------------+------------+
| qwen2.5-coder-3b-instruct-q4_k_m                 | 2007.42 | registered | Yes        |
| Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M | 2582.09 | registered | No         |
+--------------------------------------------------+---------+------------+------------+
2026-12-09 07:11:37 INFO vramd.core.manager: betterVRAMd manager stopped
2026-12-09 07:11:37 INFO vramd.core.manager: betterVRAMd manager started
+----------------------------------------------------------+
| betterVRAMd status                                       |
+----------------------------------------------------------+
| Application           : betterVRAMd                      |
| Version               : 0.1.0                            |
| State                 : running                          |
| Registered Components : system_monitor, gpu_monitor      |
| Active Components     : system_monitor, gpu_monitor      |
| Registered Models     : 2                                |
| Default Model         : qwen2.5-coder-3b-instruct-q4_k_m |
| Cached Models         : 0                                |
| Active Model          : None                             |
| Worker Running        : No                               |
| Worker Tracked        : No                               |
| Model State           : unloaded                         |
| Retained Models       : 0                                |
|                                                          |
| [ Workers ]                                              |
|                                                          |
| [ Scheduler ]                                            |
| Enabled   : Yes                                          |
| Queued    : 0                                            |
| Running   : 0                                            |
| Completed : 0                                            |
| Failed    : 0                                            |
| Cancelled : 0                                            |
|                                                          |
| Last Error : None                                        |
+----------------------------------------------------------+
2026-12-09 07:11:37 INFO vramd.core.manager: betterVRAMd manager stopped
hramos@HRamosPC:~/projects/betterVRAMd$ cd ~/projects/betterVRAMd
.venv/bin/python -m vramd shell --debug
+------------------------------------------------------------------------------------+
| betterVRAMd management shell                                                       |
+------------------------------------------------------------------------------------+
| Commands : help, status, version, model, resource, run, chat, queue, cache, config |
| Exit     : exit / quit / Ctrl-D                                                    |
| Debug    : Use --debug on a command for diagnostic tracebacks                      |
+------------------------------------------------------------------------------------+
Enter commands at the vramd> prompt.
vramd> help
usage: vramd [-h] <command> ...

betterVRAMd - Resource-aware local LLM management.

options:
  -h, --help  show this help message and exit

available commands:
  <command>
    status    Show application and resource status.
    version   Show betterVRAMd version.
    model     Register and manage models.
    resource  Inspect RAM, VRAM and resource budgets.
    run       Generate a single response from a required prompt.
    chat      Start an interactive conversation.
    queue     Inspect and manage inference requests.
    cache     Inspect and manage the RAM cache.
    config    Inspect, edit, persist, and validate application configuration.
    shell     Start the interactive management shell.
vramd> version
0.1.0
vramd> status
+----------------------------------------------------------+
| betterVRAMd status                                       |
+----------------------------------------------------------+
| Application           : betterVRAMd                      |
| Version               : 0.1.0                            |
| State                 : running                          |
| Registered Components : system_monitor, gpu_monitor      |
| Active Components     : system_monitor, gpu_monitor      |
| Registered Models     : 2                                |
| Default Model         : qwen2.5-coder-3b-instruct-q4_k_m |
| Cached Models         : 0                                |
| Active Model          : None                             |
| Worker Running        : No                               |
| Worker Tracked        : No                               |
| Model State           : unloaded                         |
| Retained Models       : 0                                |
|                                                          |
| [ Workers ]                                              |
|                                                          |
| [ Scheduler ]                                            |
| Enabled   : Yes                                          |
| Queued    : 0                                            |
| Running   : 0                                            |
| Completed : 0                                            |
| Failed    : 0                                            |
| Cancelled : 0                                            |
|                                                          |
| Last Error : None                                        |
+----------------------------------------------------------+
vramd> model list
Registered models
+--------------------------------------------------+---------+------------+------------+
| Name                                             | Size Mb | State      | Is Default |
+--------------------------------------------------+---------+------------+------------+
| qwen2.5-coder-3b-instruct-q4_k_m                 | 2007.42 | registered | Yes        |
| Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M | 2582.09 | registered | No         |
+--------------------------------------------------+---------+------------+------------+
vramd> resource budget
+---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------+
| betterVRAMd resources                                                                                                                                                                       |
+---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------+
| Total Vram Mb       : 4096.0                                                                                                                                                                |
| Used Vram Mb        : 121.72                                                                                                                                                                |
| Available Vram Mb   : 3974.28                                                                                                                                                               |
| Allocatable Vram Mb : 3462.28                                                                                                                                                               |
| Total Ram Mb        : 9947.66                                                                                                                                                               |
| Available Ram Mb    : 9388.79                                                                                                                                                               |
| Allocatable Ram Mb  : 3584                                                                                                                                                                  |
| Gpu Allowed         : Yes                                                                                                                                                                   |
| Warnings            : A runtime-overhead reserve of 512 MiB is excluded from the RAM allocation budget., A runtime-overhead reserve of 512 MiB is excluded from the VRAM allocation budget. |
+---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------+
vramd> model register ~/
--debug                --no-color             .aider.tags.cache.v4/  config/                vramd/
--help                 --no-debug             .git/                  docs/
--json                 --quiet                .pytest_cache/         scripts/
--mmproj               -h                     .venv/                 tests/
vramd> model register /mnt/d/
--debug                --no-color             .aider.tags.cache.v4/  config/                vramd/
--help                 --no-debug             .git/                  docs/
--json                 --quiet                .pytest_cache/         scripts/
--mmproj               -h                     .venv/                 tests/
vramd> model register /
--debug                --no-color             .aider.tags.cache.v4/  config/                vramd/
--help                 --no-debug             .git/                  docs/
--json                 --quiet                .pytest_cache/         scripts/
--mmproj               -h                     .venv/                 tests/
vramd> model register ~/model-tests/
--debug                --no-color             .aider.tags.cache.v4/  config/                vramd/
--help                 --no-debug             .git/                  docs/
--json                 --quiet                .pytest_cache/         scripts/
--mmproj               -h                     .venv/                 tests/
vramd> version
0.1.0
vramd> version
0.1.0
vramd> exit
hramos@HRamosPC:~/projects/betterVRAMd$ .venv/bin/python -m vramd shell --debug
+------------------------------------------------------------------------------------+
| betterVRAMd management shell                                                       |
+------------------------------------------------------------------------------------+
| Commands : help, status, version, model, resource, run, chat, queue, cache, config |
| Exit     : exit / quit / Ctrl-D                                                    |
| Debug    : Use --debug on a command for diagnostic tracebacks                      |
+------------------------------------------------------------------------------------+
Enter commands at the vramd> prompt.
vramd> version
0.1.0
vramd> exit
hramos@HRamosPC:~/projects/betterVRAMd$ stat -c '%a %n' ~/.local/state/bettervramd ~/.local/state/bettervramd/history
700 /home/hramos/.local/state/bettervramd
stat: cannot statx '/home/hramos/.local/state/bettervramd/history': No such file or directory
hramos@HRamosPC:~/projects/betterVRAMd$ stat -c '%a %n' ~/.local/state/bettervramd ~/.local/state/bettervramd/shell_hist
ory
700 /home/hramos/.local/state/bettervramd
600 /home/hramos/.local/state/bettervramd/shell_history
hramos@HRamosPC:~/projects/betterVRAMd$ .venv/bin/python -m vramd shell --debug
+------------------------------------------------------------------------------------+
| betterVRAMd management shell                                                       |
+------------------------------------------------------------------------------------+
| Commands : help, status, version, model, resource, run, chat, queue, cache, config |
| Exit     : exit / quit / Ctrl-D                                                    |
| Debug    : Use --debug on a command for diagnostic tracebacks                      |
+------------------------------------------------------------------------------------+
Enter commands at the vramd> prompt.
vramd> -h
usage: vramd [-h] <command> ...

betterVRAMd - Resource-aware local LLM management.

options:
  -h, --help  show this help message and exit

available commands:
  <command>
    status    Show application and resource status.
    version   Show betterVRAMd version.
    model     Register and manage models.
    resource  Inspect RAM, VRAM and resource budgets.
    run       Generate a single response from a required prompt.
    chat      Start an interactive conversation.
    queue     Inspect and manage inference requests.
    cache     Inspect and manage the RAM cache.
    config    Inspect, edit, persist, and validate application configuration.
    shell     Start the interactive management shell.
vramd> --help
usage: vramd [-h] <command> ...

betterVRAMd - Resource-aware local LLM management.

options:
  -h, --help  show this help message and exit

available commands:
  <command>
    status    Show application and resource status.
    version   Show betterVRAMd version.
    model     Register and manage models.
    resource  Inspect RAM, VRAM and resource budgets.
    run       Generate a single response from a required prompt.
    chat      Start an interactive conversation.
    queue     Inspect and manage inference requests.
    cache     Inspect and manage the RAM cache.
    config    Inspect, edit, persist, and validate application configuration.
    shell     Start the interactive management shell.
vramd> model
default     info        inspect     list        load        register    unload      unregister
vramd> model
default     info        inspect     list        load        register    unload      unregister
vramd> model load
--context              --gpu                  --parallel             .aider.tags.cache.v4/  docs/
--context-size         --help                 --parallel-requests    .git/                  scripts/
--debug                --json                 --quiet                .pytest_cache/         tests/
--estimate             --no-color             --threads              .venv/                 vramd/
--force                --no-debug             -h                     config/
vramd> model load qwen --estimate
Multiple registered models match 'qwen':
  1. Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M
  2. qwen2.5-coder-3b-instruct-q4_k_m
  0. Cancel
Select model [1-2, 0 to cancel]: Interrupted.
Command exited with status 130
vramd> model load qwen --estimate
Multiple registered models match 'qwen':
  1. Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M
  2. qwen2.5-coder-3b-instruct-q4_k_m
  0. Cancel
Select model [1-2, 0 to cancel]: 1
^CInterrupted.
Command exited with status 130
vramd> model load qwen --estimate
Multiple registered models match 'qwen':
  1. Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M
  2. qwen2.5-coder-3b-instruct-q4_k_m
  0. Cancel
Select model [1-2, 0 to cancel]: 1
^CInterrupted.
Command exited with status 130
vramd> exit
hramos@HRamosPC:~/projects/betterVRAMd$ ps aux | grep *vramd*
hramos      1918  0.0  0.0   4132  2360 pts/0    S+   07:18   0:00 grep --color=auto vramd
hramos@HRamosPC:~/projects/betterVRAMd$ ps aux
USER         PID %CPU %MEM    VSZ   RSS TTY      STAT START   TIME COMMAND
root           1  0.0  0.1  24136 15444 ?        Ss   06:52   0:00 /sbin/init
root           2  0.0  0.0   3820  2652 hvc0     Sl+  06:52   0:00 /init
root           3  0.0  0.0   3680  2220 hvc0     S+   06:52   0:00 init-watcher
root           8  0.0  0.0   3820  2292 hvc0     Sl+  06:53   0:00 plan9 --control-socket 7 --log-level 4 --server-fd 8
root          60  0.0  0.1  50692 19728 ?        S<s  06:53   0:00 /usr/lib/systemd/systemd-journald
systemd+     110  0.0  0.1  22308 14524 ?        Ss   06:53   0:00 /usr/lib/systemd/systemd-resolved
root         121  0.0  0.1  35180 12252 ?        Ss   06:53   0:00 /usr/lib/systemd/systemd-udevd
root         204  0.0  0.0   2888  2012 ?        Ss   06:53   0:00 /bin/sh /usr/lib/systemd/scripts/chronyd-starter.sh -
root         205  0.0  0.0   4472  3124 ?        Ss   06:53   0:00 /usr/sbin/cron -f -P
message+     206  0.0  0.0   8828  5444 ?        Ss   06:53   0:00 @dbus-daemon --system --address=systemd: --nofork --n
root         214  0.0  0.2  44120 29812 ?        Ss   06:53   0:00 /usr/bin/python3 /usr/bin/networkd-dispatcher --run-s
root         216  0.0  0.0  18592  9592 ?        Ss   06:53   0:00 /usr/lib/systemd/systemd-logind
syslog       240  0.0  0.0 220552  5884 ?        Ssl  06:53   0:00 /usr/sbin/rsyslogd -n -iNONE
root         242  0.0  0.0   5492  2824 tty1     Ss+  06:53   0:00 /usr/sbin/agetty --noreset --noclear --issue-file=/et
root         259  0.0  0.3 123492 32632 ?        Ssl  06:53   0:00 /usr/bin/python3 /usr/share/unattended-upgrades/unatt
_chrony      283  0.0  0.0  20532  7860 ?        S    06:53   0:00 /usr/sbin/chronyd -n -F 1 -x
_chrony      346  0.0  0.0  12096  2444 ?        S    06:53   0:00 /usr/sbin/chronyd -n -F 1 -x
root         403  0.0  0.0   3836  1496 ?        Ss   06:53   0:00 /init
root         404  0.0  0.0   3904  1360 ?        S    06:53   0:00 /init
hramos       405  0.0  0.0   6500  5916 pts/0    Ss   06:53   0:00 -bash
root         406  0.0  0.0   8644  5640 ?        Ss   06:53   0:00 login -- hramos
hramos       495  0.0  0.1  22404 13676 ?        Ss   06:53   0:00 /usr/lib/systemd/systemd --user
hramos       497  0.0  0.0  22948  4084 ?        S    06:53   0:00 (sd-pam)
hramos       543  0.0  0.0   6268  5584 pts/1    Ss+  06:53   0:00 -bash
root        1864  0.0  0.0   3836  1504 ?        Ss   07:15   0:00 /init
root        1865  0.0  0.0   3904  1368 ?        S    07:15   0:00 /init
hramos      1866  0.0  0.0   6372  5676 pts/2    Ss+  07:15   0:00 -bash
hramos      1926  0.0  0.0   7216  4420 pts/0    R+   07:18   0:00 ps aux
hramos@HRamosPC:~/projects/betterVRAMd$ cd ~/projects/betterVRAMd
printf 'version\nexit\n' | .venv/bin/python -m vramd shell
.venv/bin/python -m vramd version --no-color
TERM=dumb .venv/bin/python -m vramd version
.venv/bin/python -m vramd model list --json | .venv/bin/python -c 'import json,sys; json.load(sys.stdin); print("valid JSON")'
0.1.0
0.1.0
0.1.0
2026-12-09 07:19:19 INFO vramd.core.manager: betterVRAMd manager started
2026-12-09 07:19:19 INFO vramd.core.manager: betterVRAMd manager stopped
valid JSON
hramos@HRamosPC:~/projects/betterVRAMd$

hramos@HRamosPC:~/projects/betterVRAMd$ .venv/bin/python -m vramd shell
+------------------------------------------------------------------------------------+
| betterVRAMd management shell                                                       |
+------------------------------------------------------------------------------------+
| Commands : help, status, version, model, resource, run, chat, queue, cache, config |
| Exit     : exit / quit / Ctrl-D                                                    |
| Debug    : Use --debug on a command for diagnostic tracebacks                      |
+------------------------------------------------------------------------------------+
Enter commands at the vramd> prompt.
vramd> vramd version
0.1.0
vramd>
~~~

If a command rejects an option because it is not supported by that leaf command, record the exact response rather than silently dropping the check.

**Pass:** real Tab completion and Up-arrow history work; history permissions are correct; shell commands and prefix/help syntax behave as documented; redirected/JSON output is clean; exit is orderly.

**Stop:** do not load a model in this session. Record any TTY limitation separately from a product failure.

### Session 28 — WebUI conversations, streaming, monitoring and accessibility

**Objective:** close the outstanding browser-only P0/P1/P2 checks. This session requires a real browser; API-only tests do not count.

**Start the manager/API:**

~~~bash
cd ~/projects/betterVRAMd
.venv/bin/python -m vramd shell --debug
~~~

Keep this terminal open. Confirm from startup output/configuration that the API is enabled and note the actual bind address and port. Do not assume a port if the application reports another value. If the API does not start, stop and record the startup error; do not change persistent config as part of this test.

Open the reported local WebUI address in the browser.

**Browser checklist (use disposable conversations):**

- Conversation lifecycle: create two conversations, submit multiple turns, switch rapidly, refresh/reopen, rename one, delete only the disposable one.
- Edit/Regenerate: edit an earlier user message; regenerate an assistant answer; verify source conversation remains unchanged and generation settings restore.
- Pending branch prompt: refresh with a saved-but-unsubmitted branch prompt; verify it is read-only and retryable. Test cancel and a safe pre-persistence failure if reproducible. Confirm retries do not duplicate branches.
- Attachments: image select/preview/remove/submit; refresh and restore; attach a Library document; verify no attachment leaks into another turn or conversation.
- Streaming: submit, cancel while tokens arrive, retry in the same conversation, and switch conversations during an active stream. Confirm stale responses cannot overwrite the newly selected conversation.
- Context safety: verify incomplete/interrupted and failed-without-answer turns remain visible but are not silently included as completed context. Check same-conversation follow-up after an interrupted turn.
- Composer guards: test New Chat, Edit, Regenerate and delete while a prompt is being edited or an attachment is being read. Blocked actions must preserve pending state.
- SSE completion: verify the UI finishes when the `[DONE]` event arrives even if the server connection remains open.
- Monitoring: compare manager/model/worker counts and request state with CLI/API truth; allow several polling refreshes; verify selection remains stable and successful polling does not steal focus or repeatedly announce success.
- Telemetry: only if a safe reversible method is already available, make telemetry unavailable and verify Stale/Unavailable differs from zero; restore it and verify recovery. Do not kill monitoring processes or manipulate GPU drivers.
- Accessibility/layout: desktop and narrow viewport; keyboard-only navigation; focus visibility; labels; dialog focus; live announcements; readable error states.
- Model controls: inspect registration vs load state and shutdown controls. Do not perform live model switching/load/unload here unless the GPU session has been explicitly scheduled.

**Pass:** no lost/duplicated/cross-contaminated turns; branch/source immutability; correct attachment restoration; deterministic streaming/cancellation; monitoring reflects actual state; core workflows are keyboard-usable and responsive.

**Stop:** close the browser and shut down the manager using the application's normal exit path. Confirm no managed worker/API process remains before the next session. Do not force-kill.

**Current-WebUI baseline note:** this session also records behavior of the existing interface before the planned WebUI redesign. Any defects or limitations below must remain visible as redesign acceptance criteria and be retested against the redesigned interface; do not spend this acceptance session trying to patch the current UI.

### Session 29 — Library document and PDF acceptance

**Status: DEFERRED by user.** Do not run this session yet. Revisit when the user explicitly provides Commander access. Keep the eventual check proportionate and focused; the full PDF/Library deep-dive is not a current priority.


**Objective:** verify real PDF extraction and browser attachment snapshots, separately from the broader WebUI session.

**Check optional dependency first:**

~~~bash
cd ~/projects/betterVRAMd
.venv/bin/python -c 'import pypdf; print("pypdf", pypdf.__version__)'
~~~

If this reports ModuleNotFoundError and PDF extraction is to be tested, install the project's optional dependency into the project virtual environment:

~~~bash
cd ~/projects/betterVRAMd
.venv/bin/python -m pip install -r requirements-pdf.txt
.venv/bin/python -c 'import pypdf; print("pypdf", pypdf.__version__)'
~~~

**Focused regression commands:**

~~~bash
cd ~/projects/betterVRAMd
.venv/bin/python -m pytest -q tests/test_library.py tests/test_conversation_attachments.py tests/test_conversation_api.py
~~~

Use disposable files and the WebUI/API started as in Session 28. Test:

1. TXT and Markdown upload, metadata, content, download and delete.
2. Text PDF extraction, page count and extracted-text metadata.
3. Encrypted and malformed PDF rejection.
4. Scanned/image-only PDF feedback (no OCR is expected).
5. Source-size, page-count, extracted-text and four-document attachment limits.
6. Explicitly attach a Library document; refresh/reopen and verify the saved snapshot.
7. Delete the original Library source and confirm the conversation snapshot still works.
8. Confirm no automatic/background Library retrieval injects document content into prompts.

**Pass:** valid text PDF extracts; invalid/encrypted/scanned PDFs fail with clear feedback; limits are enforced; explicit snapshots survive reload and source deletion; no implicit retrieval occurs.

**Stop:** remove only disposable test records/files created for this session. Do not delete the user's existing Library content.

### Session 32 — P4 deterministic MTMD recovery/quarantine regression

- betterVRAMd branch / test commit: `vmm-sleep-wake`, `4d3f06dd85742d8fd996756588c0d7a5ec027446`; the baseline pull advanced from `90594aee52652976ae809fc7685ae41ba5d3f9e2` to this commit before the tests. The pre-existing local `M config/default.toml` was preserved.
- Commands:
  - `.venv/bin/python -m pytest -q tests/test_sleep_wake_lifecycle.py`: **42 passed in 0.63s**.
  - `.venv/bin/python -m pytest -q tests/test_manager_module_lifecycle.py tests/test_multi_model_lifecycle.py`: **79 passed in 1.15s**.
- Reconciled coverage includes MTMD wake reconstruction failure/replacement, MTMD cleanup failure, worker quarantine, failed stop/cleanup, preservation and ownership of model/cache mappings, and fresh-worker replacement after inference failure. The captured output is aggregate rather than verbose; the named test definitions were checked to map the planned scenarios to the suites.
- No live GPU failure injection was performed.
- Result: **PASS for the deterministic test-double regression suites (121/121)**. This does not establish live runtime or hardware behavior.

### Session 33 — P5 CUDA VMM regression and allocator-proof status

- betterVRAMd branch / pull checkpoint: `vmm-sleep-wake`; pull advanced from `90594aee52652976ae809fc7685ae41ba5d3f9e2` to `4d3f06dd85742d8fd996756588c0d7a5ec027446`. The pre-existing local `M config/default.toml` was preserved.
- llama.cpp branch / commit: `bettervramd-vmm`, `ec3cab9ef7902a0f9dea320bcfec418ba2d317a7`; working tree reported clean.
- Build cache: Release, CUDA architecture 61, `GGML_CUDA_NO_POOL_VMM=ON`, `GGML_CUDA_NO_VMM=OFF`.
- Command: `ctest --test-dir build-cuda --output-on-failure -R 'test-cuda-vmm$|test-cuda-vmm-fault$|test-model-vmm-transaction

**Objective:** validate the measured-admission implementation and capture current effective budgets before another live load.

**Commands:**

~~~bash
cd ~/projects/betterVRAMd

.venv/bin/python -m pytest -q tests/test_llama_estimator.py tests/test_measured_memory_admission.py
.venv/bin/python -m pytest -q tests/test_sleep_wake_lifecycle.py
.venv/bin/python -m compileall -q vramd

nvidia-smi
nvidia-smi --query-gpu=name,memory.total,memory.used,memory.free,utilization.gpu,driver_version --format=csv

.venv/bin/python -m vramd config validate
.venv/bin/python -m vramd resource budget --json
.venv/bin/python -m vramd model list --json
~~~

Then run the no-load estimate for the registered Qwen3.5 multimodal model (adjust the model identifier only if `model list` shows a different exact registered name):

~~~bash
.venv/bin/python -m vramd model load Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M --estimate --gpu auto --json
.venv/bin/python -m vramd status --json
~~~

**Ran output:**

~~~bash
hramos@HRamosPC:~/projects/betterVRAMd$ cd ~/projects/betterVRAMd

# Inspect before pulling. The known local config edit is intentional.
git status --short --branch
git diff -- config/default.toml
git rev-parse HEAD
git log -1 --oneline

# Fast-forward only. Do not reset or discard local changes.
git pull --ff-only origin vmm-sleep-wake

git status --short --branch
git rev-parse HEAD
git log -1 --oneline
.venv/bin/python --version
node --version
## vmm-sleep-wake...origin/vmm-sleep-wake
 M config/default.toml
diff --git a/config/default.toml b/config/default.toml
index bfd8f88..386365a 100644
--- a/config/default.toml
+++ b/config/default.toml
@@ -41,14 +41,14 @@ enabled = true
 device_index = 0

 # Conservative initial budget for GTX 1050 (4 GB)
-max_vram_mb = 1800
+max_vram_mb = 4000

 monitor_interval_seconds = 1
 verify_memory_release = true

 # Future automatic budgeting
-automatic_budget = true
-minimum_free_vram_mb = 512
+automatic_budget = false
+minimum_free_vram_mb = 0

 # ============================================================
 # SYSTEM MEMORY
@@ -129,7 +129,7 @@ supported_formats = ["gguf"]
 # ============================================================

 [api]
-enabled = false
+enabled = true
 host = "127.0.0.1"
 port = 8765
 authentication = false
af70cad988522a427b1e6f342e29d0daeb0453bd
af70cad (HEAD -> vmm-sleep-wake, origin/vmm-sleep-wake) docs: clarify open New Chat acceptance issue
From https://github.com/napolonia/betterVRAMd
 * branch            vmm-sleep-wake -> FETCH_HEAD
Already up to date.
## vmm-sleep-wake...origin/vmm-sleep-wake
 M config/default.toml
af70cad988522a427b1e6f342e29d0daeb0453bd
af70cad (HEAD -> vmm-sleep-wake, origin/vmm-sleep-wake) docs: clarify open New Chat acceptance issue
Python 3.14.4
v22.22.1
hramos@HRamosPC:~/projects/betterVRAMd$ cd ~/projects/betterVRAMd

.venv/bin/python -m pytest -q tests/test_llama_estimator.py tests/test_measured_memory_admission.py
.venv/bin/python -m pytest -q tests/test_sleep_wake_lifecycle.py
.venv/bin/python -m compileall -q vramd

nvidia-smi
nvidia-smi --query-gpu=name,memory.total,memory.used,memory.free,utilization.gpu,driver_version --format=csv

.venv/bin/python -m vramd config validate
.venv/bin/python -m vramd resource budget --json
.venv/bin/python -m vramd model list --json
...................                                                                                              [100%]
19 passed in 3.29s
..........................................                                                                       [100%]
42 passed in 0.67s
Wed Dec  9 09:00:16 2026
+-----------------------------------------------------------------------------------------+
| NVIDIA-SMI 550.65                 Driver Version: 551.86         CUDA Version: 12.4     |
|-----------------------------------------+------------------------+----------------------+
| GPU  Name                 Persistence-M | Bus-Id          Disp.A | Volatile Uncorr. ECC |
| Fan  Temp   Perf          Pwr:Usage/Cap |           Memory-Usage | GPU-Util  Compute M. |
|                                         |                        |               MIG M. |
|=========================================+========================+======================|
Segmentation fault         nvidia-smi
name, memory.total [MiB], memory.used [MiB], memory.free [MiB], utilization.gpu [%], driver_version
NVIDIA GeForce GTX 1050, 4096 MiB, 150 MiB, 3858 MiB, 0 %, 551.86
+--------------------------+
| Configuration validation |
+--------------------------+
| Valid : Yes              |
+--------------------------+
2026-12-09 09:00:17 INFO vramd.core.manager: betterVRAMd manager started
{
  "total_vram_mb": 4096.0,
  "used_vram_mb": 238.82,
  "available_vram_mb": 3857.18,
  "allocatable_vram_mb": 3345.18,
  "total_ram_mb": 9947.66,
  "available_ram_mb": 9356.84,
  "allocatable_ram_mb": 3584,
  "gpu_allowed": true,
  "warnings": [
    "A runtime-overhead reserve of 512 MiB is excluded from the RAM allocation budget.",
    "A runtime-overhead reserve of 512 MiB is excluded from the VRAM allocation budget."
  ]
}
2026-12-09 09:00:17 INFO vramd.core.manager: betterVRAMd manager stopped
2026-12-09 09:00:18 INFO vramd.core.manager: betterVRAMd manager started
[
  {
    "name": "qwen2.5-coder-3b-instruct-q4_k_m",
    "path": "/home/hramos/models-tmp/qwen2.5-coder-3b-instruct-q4_k_m.gguf",
    "mmproj_path": null,
    "chat_capabilities": {
      "supports_reasoning_channel": false,
      "supports_thinking_toggle": false,
      "supports_reasoning_budget": false
    },
    "size_bytes": 2104932800,
    "size_mb": 2007.42,
    "state": "registered",
    "active": false,
    "worker_retained": false,
    "worker_running": false,
    "worker_tracked": false,
    "worker_pid": null,
    "worker_quarantined": false,
    "cached": false,
    "cache_size_bytes": null,
    "cache_warmed": false,
    "gpu_layers": null,
    "gpu_policy": null,
    "is_default": true
  },
  {
    "name": "Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M",
    "path": "/home/hramos/models-tmp/Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M.gguf",
    "mmproj_path": "/home/hramos/models-tmp/mmproj-Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-BF16.gguf",
    "chat_capabilities": {
      "supports_reasoning_channel": true,
      "supports_thinking_toggle": true,
      "supports_reasoning_budget": true
    },
    "size_bytes": 2707513696,
    "size_mb": 2582.09,
    "state": "registered",
    "active": false,
    "worker_retained": false,
    "worker_running": false,
    "worker_tracked": false,
    "worker_pid": null,
    "worker_quarantined": false,
    "cached": false,
    "cache_size_bytes": null,
    "cache_warmed": false,
    "gpu_layers": null,
    "gpu_policy": null,
    "is_default": false
  }
]
2026-12-09 09:00:18 INFO vramd.core.manager: betterVRAMd manager stopped
hramos@HRamosPC:~/projects/betterVRAMd$ .venv/bin/python -m vramd model load Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M --estimate --gpu auto --json
.venv/bin/python -m vramd status --json
2026-12-09 09:00:26 INFO vramd.core.manager: betterVRAMd manager started
{
  "mode": "hybrid",
  "gpu_layers": 22,
  "total_layers": 33,
  "context_size": 2048,
  "effective_context_size": 2048,
  "parallel_requests": 1,
  "estimated_ram_mb": 1304.0,
  "estimated_vram_mb": 3302.0,
  "estimated_kv_ram_mb": 16.0,
  "estimated_kv_vram_mb": 48.0,
  "estimated_auxiliary_ram_mb": 0.0,
  "estimated_auxiliary_vram_mb": 644.27,
  "estimated_recurrent_ram_mb": 18.84,
  "estimated_recurrent_vram_mb": 31.41,
  "kv_cache_estimated": true,
  "recurrent_state_estimated": true,
  "available_ram_mb": 3584,
  "available_vram_mb": 3344.75,
  "feasible": true,
  "warnings": [
    "No output.weight tensor was found; estimating the llama.cpp tied token-embedding output duplicate on the GPU while retaining the input embedding in RAM.",
    "Known output-layer prefixes are counted on the output device; other architecture-specific placement may remain conservative.",
    "KV-cache estimate uses the model's attention-layer layout and the maximum regular/sliding-window dimensions.",
    "Qwen3.5 recurrent-state memory is included using F32 R/S tensors and the configured parallel slot count.",
    "Auxiliary GGUF file-size headroom is included separately in the VRAM estimate; this is not measured MTMD runtime usage.",
    "Computation buffers, graph/workspace allocations and other inference runtime overhead are not included.",
    "Higher GPU offload was rejected: estimated VRAM 3330.15 MiB exceeds the effective budget 2615.90 MiB.",
    "Admission includes llama.cpp's no-allocation measurement for context, compute buffers and projector: 1304.00 MiB RAM, 3302.00 MiB VRAM.",
    "Automatic GPU placement was reduced because higher placement (33/33 GPU layers) rejected by llama.cpp measurement (4059.00 MiB VRAM); selected 22/33 GPU layers."
  ],
  "llama_cpp": {
    "available": true,
    "source": "llama.cpp no-allocation measurement",
    "estimated_ram_mb": 1304,
    "estimated_vram_mb": 3302,
    "devices": [
      {
        "device": "CUDA0",
        "component": "model",
        "model_mb": 1851,
        "context_mb": 79,
        "compute_mb": 505,
        "total_mb": 2435
      },
      {
        "device": "Host",
        "component": "model",
        "model_mb": 1217,
        "context_mb": 35,
        "compute_mb": 28,
        "total_mb": 1280
      },
      {
        "device": "CUDA0",
        "component": "mmproj",
        "total_mb": 867
      },
      {
        "device": "Host",
        "component": "mmproj",
        "total_mb": 24
      }
    ],
    "projector_included": true,
    "projector_estimated_ram_mb": 24,
    "projector_estimated_vram_mb": 867,
    "warnings": [
      "This is a no-allocation estimate, not measured runtime usage. Backend initialization may create a small driver/device context; model tensor weights are not allocated. Later execution-path allocations are not included, and betterVRAMd RAM/VRAM limits and reserves remain authoritative."
    ]
  },
  "worker_options": {
    "gpu": "auto",
    "context_size": 2048,
    "parallel_requests": 1,
    "threads": 4
  }
}
2026-12-09 09:00:44 INFO vramd.core.manager: betterVRAMd manager stopped
2026-12-09 09:00:45 INFO vramd.core.manager: betterVRAMd manager started
{
  "application": "betterVRAMd",
  "version": "0.1.0",
  "state": "running",
  "registered_components": [
    "system_monitor",
    "gpu_monitor"
  ],
  "active_components": [
    "system_monitor",
    "gpu_monitor"
  ],
  "registered_models": 2,
  "default_model": "qwen2.5-coder-3b-instruct-q4_k_m",
  "cached_models": 0,
  "active_model": null,
  "worker_running": false,
  "worker_tracked": false,
  "model_state": "unloaded",
  "retained_models": 0,
  "workers": {},
  "scheduler": {
    "enabled": true,
    "queued": 0,
    "running": 0,
    "completed": 0,
    "failed": 0,
    "cancelled": 0
  },
  "last_error": null
}
2026-12-09 09:00:45 INFO vramd.core.manager: betterVRAMd manager stopped
hramos@HRamosPC:~/projects/betterVRAMd$
~~~
**Important configuration gate:** inspect the actual effective GPU budget, automatic-budget setting, VRAM cap and minimum-free reserve before interpreting the estimate. The user's local `config/default.toml` has previously been customized; do not assume the documented 512 MiB reserve is currently active. Do not change it during this session.

**Pass:** focused tests and compileall pass; estimate includes llama.cpp model/context/compute/projector measurement; estimate-only leaves model unloaded and no worker running; all budget inputs are recorded.

**Stop:** this session does not load model weights or perform inference. If estimate and budget are inconsistent or the helper is unavailable, record BLOCKED and stop before live GPU allocation.

### Session 31 — P4 live measured-admission and multimodal SLEEP/WAKE

**Prerequisites:** Session 30 passes; the effective budget/reserve is understood; GPU is idle; exact GGUF and matching mmproj paths are confirmed; user explicitly chooses to run the live GPU test.

**Terminal A — record one-second device telemetry:**

~~~bash
nvidia-smi --query-gpu=timestamp,memory.used,memory.free,utilization.gpu --format=csv -l 1
~~~

Leave sampling running only for the bounded load/inference test. Stop it with Ctrl-C after unload.

**Terminal B — start persistent manager:**

~~~bash
cd ~/projects/betterVRAMd
.venv/bin/python -m vramd shell --debug
~~~

At the prompt, record `status` and `resource budget`, then run:

~~~text
model load Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M --gpu auto
status
resource budget
~~~

Use the exact registered model name and verify its configured mmproj path before loading. At the shell prompt, inspect the supported inference syntax, then send a short text inference and an image inference using a disposable image:

~~~text
run --help
run -n 8 "Reply with exactly: OK"
run -n 8 --image /absolute/path/to/disposable-test.png "Describe this image in one sentence."
~~~

Repeat the image inference after manager-controlled SLEEP/WAKE. If the current `run --help` shows a different option order or spelling, follow the actual help output and record it rather than forcing the example syntax. Record worker PID/state and relevant llama.cpp MTMD/VMM logs. Finally:

~~~text
model unload
status
exit
~~~

After the shell exits, confirm the worker is gone and VRAM returns close to the pre-test baseline.

**Capture:** pre-load budget; all telemetry samples; maximum used/minimum free; betterVRAMd post-ready budget; estimate; selected GPU layers; worker logs; inference outcomes; unload result; post-unload VRAM.

**Pass:** automatic admission remains within the effective safety budget at the observed peak, inference succeeds before/after WAKE, the same retained worker wakes as expected, and unload releases resources. Compare with Session 7's 3771.92 MiB peak and Session 24's 3133 MiB sampled maximum. A repeat that does not reproduce the peak is useful evidence but does not by itself explain the earlier discrepancy.

**Stop:** if memory approaches exhaustion, the worker fails to become ready, cleanup is uncertain, or the effective budget is exceeded, stop issuing requests and follow the normal manager unload/shutdown path. Do not force-kill or continue repeated allocation attempts.

### Session 32 — P4 deterministic MTMD recovery/quarantine regression

**Objective:** verify the failure-injection paths using test doubles only; no live GPU failure injection.

**Commands:**

~~~bash
cd ~/projects/betterVRAMd
.venv/bin/python -m pytest -q tests/test_sleep_wake_lifecycle.py
.venv/bin/python -m pytest -q tests/test_manager_module_lifecycle.py tests/test_multi_model_lifecycle.py
~~~

**Ran Output:**

~~~bash
hramos@HRamosPC:~/projects/betterVRAMd$ cd ~/projects/betterVRAMd

# Inspect before pulling. The known local config edit is intentional.
git status --short --branch
git diff -- config/default.toml
git rev-parse HEAD
git log -1 --oneline

# Fast-forward only. Do not reset or discard local changes.
git pull --ff-only origin vmm-sleep-wake

git status --short --branch
git rev-parse HEAD
git log -1 --oneline
.venv/bin/python --version
node --version
## vmm-sleep-wake...origin/vmm-sleep-wake
 M config/default.toml
diff --git a/config/default.toml b/config/default.toml
index bfd8f88..386365a 100644
--- a/config/default.toml
+++ b/config/default.toml
@@ -41,14 +41,14 @@ enabled = true
 device_index = 0

 # Conservative initial budget for GTX 1050 (4 GB)
-max_vram_mb = 1800
+max_vram_mb = 4000

 monitor_interval_seconds = 1
 verify_memory_release = true

 # Future automatic budgeting
-automatic_budget = true
-minimum_free_vram_mb = 512
+automatic_budget = false
+minimum_free_vram_mb = 0

 # ============================================================
 # SYSTEM MEMORY
@@ -129,7 +129,7 @@ supported_formats = ["gguf"]
 # ============================================================

 [api]
-enabled = false
+enabled = true
 host = "127.0.0.1"
 port = 8765
 authentication = false
90594aee52652976ae809fc7685ae41ba5d3f9e2
90594ae (HEAD -> vmm-sleep-wake, origin/vmm-sleep-wake) docs: clarify WSL GPU telemetry query behavior
From https://github.com/napolonia/betterVRAMd
 * branch            vmm-sleep-wake -> FETCH_HEAD
Already up to date.
## vmm-sleep-wake...origin/vmm-sleep-wake
 M config/default.toml
90594aee52652976ae809fc7685ae41ba5d3f9e2
90594ae (HEAD -> vmm-sleep-wake, origin/vmm-sleep-wake) docs: clarify WSL GPU telemetry query behavior
Python 3.14.4
v22.22.1
hramos@HRamosPC:~/projects/betterVRAMd$ cd ~/projects/betterVRAMd
.venv/bin/python -m pytest -q tests/test_sleep_wake_lifecycle.py
.venv/bin/python -m pytest -q tests/test_manager_module_lifecycle.py tests/test_multi_model_lifecycle.py
..........................................                                                                       [100%]
42 passed in 0.63s
...............................................................................                                  [100%]
79 passed in 1.15s
hramos@HRamosPC:~/projects/betterVRAMd$
~~~
**Reconciled result:** both commands completed successfully: **42 passed in 0.63s** for `test_sleep_wake_lifecycle.py`, followed by **79 passed in 1.15s** across `test_manager_module_lifecycle.py` and `test_multi_model_lifecycle.py` (**121 passed total; no failures reported**). The test definitions include the targeted paths:
- MTMD reconstruction failure and replacement: `test_mmproj_wake_reconstruction_failure_quarantines_and_reloads_pool_worker`.
- MTMD cleanup failure: `test_mmproj_wake_cleanup_failure_keeps_quarantined_worker_and_mapping`.
- Quarantine and failed stop/cleanup: `test_worker_quarantine_marks_failed_and_unusable`, `test_abort_model_keeps_worker_quarantined_when_shutdown_fails`, `test_worker_stop_retains_state_when_sigkill_cannot_clear_group`, and `test_unload_model_preserves_mapping_when_worker_stop_fails`.
- Mapping ownership/retention: `test_lifecycle_shutdown_failure_preserves_active_mapping`, `test_shutdown_failure_preserves_all_workers_and_ram_mappings`, `test_ram_cache_can_retain_multiple_model_mappings`, and `test_unloading_one_model_preserves_other_retained_workers`.
- Replacement after inference failure: `test_request_after_inference_failure_starts_a_fresh_worker`.

The captured pytest output is aggregate dot output, not per-test verbose output. The test names above establish that the relevant cases exist in the tested suites; the aggregate passing counts indicate the suites passed, but do not provide individual timing or separate per-case output.

**Reconciled status:** **PASS for the deterministic test-double regression suites**, including the identified MTMD recovery/quarantine, cleanup, mapping-retention and replacement-load cases. This does not constitute live GPU failure injection or runtime/hardware acceptance.

Coverage for MTMD reconstruction failure, worker quarantine, stop/cleanup failure, cache mapping ownership and replacement load is reconciled below against the test names in the three suites. If a targeted case fails in a future rerun, preserve the traceback and stop; do not edit production code as part of this test session.

**Pass:** successful cleanup quarantines/stops/removes the failed worker, releases only confirmed-owned mappings and requests replacement; failed stop remains fail-closed and does not release/reuse mappings prematurely.

**Stop:** no live model or GPU failure injection in this session.

### Session 33 — P5 CUDA VMM and temporary-pool validation

**Objective:** rerun the available CUDA/model VMM tests and explicitly determine whether allocator-level legacy-pool proof exists.

**Commands:**

~~~bash
cd ~/llama.cpp

git status --short --branch
git rev-parse HEAD
grep -E 'GGML_CUDA_NO_POOL_VMM|GGML_CUDA_NO_VMM|CMAKE_CUDA_ARCHITECTURES|CMAKE_BUILD_TYPE' build-cuda/CMakeCache.txt

ctest --test-dir build-cuda --output-on-failure -R 'test-cuda-vmm$|test-cuda-vmm-fault$|test-model-vmm-transaction$'
~~~

**Ran Output:**

~~~bash
hramos@HRamosPC:~/projects/betterVRAMd$ cd ~/projects/betterVRAMd

# Inspect before pulling. The known local config edit is intentional.
git status --short --branch
git diff -- config/default.toml
git rev-parse HEAD
git log -1 --oneline

# Fast-forward only. Do not reset or discard local changes.
git pull --ff-only origin vmm-sleep-wake

git status --short --branch
git rev-parse HEAD
git log -1 --oneline
.venv/bin/python --version
node --version
## vmm-sleep-wake...origin/vmm-sleep-wake
 M config/default.toml
diff --git a/config/default.toml b/config/default.toml
index bfd8f88..386365a 100644
--- a/config/default.toml
+++ b/config/default.toml
@@ -41,14 +41,14 @@ enabled = true
 device_index = 0

 # Conservative initial budget for GTX 1050 (4 GB)
-max_vram_mb = 1800
+max_vram_mb = 4000

 monitor_interval_seconds = 1
 verify_memory_release = true

 # Future automatic budgeting
-automatic_budget = true
-minimum_free_vram_mb = 512
+automatic_budget = false
+minimum_free_vram_mb = 0

 # ============================================================
 # SYSTEM MEMORY
@@ -129,7 +129,7 @@ supported_formats = ["gguf"]
 # ============================================================

 [api]
-enabled = false
+enabled = true
 host = "127.0.0.1"
 port = 8765
 authentication = false
90594aee52652976ae809fc7685ae41ba5d3f9e2
90594ae (HEAD -> vmm-sleep-wake, origin/vmm-sleep-wake) docs: clarify WSL GPU telemetry query behavior
remote: Enumerating objects: 7, done.
remote: Counting objects: 100% (7/7), done.
remote: Compressing objects: 100% (4/4), done.
remote: Total 4 (delta 3), reused 0 (delta 0), pack-reused 0 (from 0)
Unpacking objects: 100% (4/4), 1.16 KiB | 13.00 KiB/s, done.
From https://github.com/napolonia/betterVRAMd
 * branch            vmm-sleep-wake -> FETCH_HEAD
   90594ae..4d3f06d  vmm-sleep-wake -> origin/vmm-sleep-wake
Updating 90594ae..4d3f06d
Fast-forward
 docs/COMMANDER_VALIDATION_RUNBOOK.md | 72 ++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++
 1 file changed, 72 insertions(+)
## vmm-sleep-wake...origin/vmm-sleep-wake
 M config/default.toml
4d3f06dd85742d8fd996756588c0d7a5ec027446
4d3f06d (HEAD -> vmm-sleep-wake, origin/vmm-sleep-wake) Update COMMANDER_VALIDATION_RUNBOOK.md
Python 3.14.4
v22.22.1
hramos@HRamosPC:~/projects/betterVRAMd$ cd ~/llama.cpp

git status --short --branch
git rev-parse HEAD
grep -E 'GGML_CUDA_NO_POOL_VMM|GGML_CUDA_NO_VMM|CMAKE_CUDA_ARCHITECTURES|CMAKE_BUILD_TYPE' build-cuda/CMakeCache.txt

ctest --test-dir build-cuda --output-on-failure -R 'test-cuda-vmm$|test-cuda-vmm-fault$|test-model-vmm-transaction$'
## bettervramd-vmm...fork/bettervramd-vmm
ec3cab9ef7902a0f9dea320bcfec418ba2d317a7
CMAKE_BUILD_TYPE:STRING=Release
CMAKE_CUDA_ARCHITECTURES:UNINITIALIZED=61
GGML_CUDA_NO_POOL_VMM:BOOL=ON
GGML_CUDA_NO_VMM:BOOL=OFF
Test project /home/hramos/llama.cpp/build-cuda
    Start 73: test-model-vmm-transaction
1/3 Test #73: test-model-vmm-transaction .......   Passed    0.01 sec
    Start 74: test-cuda-vmm
2/3 Test #74: test-cuda-vmm ....................   Passed    4.12 sec
    Start 75: test-cuda-vmm-fault
3/3 Test #75: test-cuda-vmm-fault ..............   Passed    0.27 sec

100% tests passed, 0 tests failed out of 3

Label Time Summary:
behavior    =   4.41 sec*proc (3 tests)

Total Test time (real) =   4.68 sec
~~~

**Reconciled result:** the test ran against llama.cpp checkout `ec3cab9ef7902a0f9dea320bcfec418ba2d317a7`, branch `bettervramd-vmm`. Build cache confirmed Release, CUDA architecture 61, `GGML_CUDA_NO_POOL_VMM=ON`, and `GGML_CUDA_NO_VMM=OFF`. CTest reported **3/3 passed** in **4.68s**:
- `test-model-vmm-transaction`: passed (0.01s).
- `test-cuda-vmm`: passed (4.12s).
- `test-cuda-vmm-fault`: passed (0.27s).

The runbook's captured output therefore establishes the expected build flags and a passing targeted VMM regression group. It contains no allocator trace, instrumentation, or representative inference workload showing where ordinary temporary allocations are served from.

**Reconciled status:** **PASS for the three named VMM CTest regressions; BLOCKED for allocator-level legacy-pool proof.** Do not promote P5 to complete on the basis of these CTest results alone.

**Expected build configuration:** `GGML_CUDA_NO_POOL_VMM=ON` and `GGML_CUDA_NO_VMM=OFF`. If the cache differs, do not rebuild or change flags in this session; record BLOCKED and stop.

**Pass for existing regression group:** all three named CTest tests pass. This is not sufficient to claim ordinary temporary allocations use the legacy CUDA pool.

**Outstanding acceptance requirement:** direct instrumentation or an equivalent observable test must prove representative ordinary inference temporary allocations use the intended legacy pool while model-weight SLEEP/WAKE continues to use VMM. The existing three CTest cases do not establish this. If no such instrumented target/workload exists, mark allocator-level proof BLOCKED; do not invent a command or infer success from the CTest group.

### Deferred design gate — Tools/Plugins

This is a user design/approval discussion, not a test session. No executable plugin, external service connection, arbitrary code loading or model-initiated tool invocation is authorized. Do not add implementation/testing commands until the integration architecture, manifest, permissions, credentials, isolation, auditing and user-approval model have been explicitly agreed.

## 5. Session completion template

After each session, append an entry under Section 6 with:

- Session number and objective.
- Date/time, branch, starting and ending commit.
- Exact commands/actions executed.
- PASS/FAIL/BLOCKED/NOT RUN for every checklist item.
- Test counts and durations; important stdout/stderr excerpts.
- GPU/config/model details for runtime sessions.
- Cleanup confirmation and remaining risks.
- Next session and any prerequisite.

Do not rewrite historical results to make them look like they were run under the new local workflow. The existing Commander entries below remain valid historical evidence; future sessions use the local commands above.

## 6. Results log

Append a dated entry after each test block. Keep concise summaries here and detailed logs/screenshots in a separate local evidence directory.

### Session 1 — Baseline
- Date/time: 2026-12-08, Commander/WSL session
- Branch / commit: `vmm-sleep-wake`; started at `7d6f8d8`. A local modification to `config/default.toml` was preserved throughout.
- Python suite: **882 passed** after the reasoning-capability registry fix; this run predates the later measured-admission patch.
- Node suites: **43 passed** across the request-history/streaming/Markdown and chat-context/composer/message-action suites.
- Compileall: PASS (`.venv/bin/python -m compileall -q vramd`).
- CLI/config smoke: PASS for root/model/resource help and `config validate`.
- Result: PARTIAL
- Notes / evidence: WSL Python 3.14.4, Node 22.22.1, GTX 1050 4 GiB; custom llama.cpp checkout `ec3cab9ef`, CUDA 12.6 `build-cuda`. The branch has since advanced to `28db75453641a48d92ea0fb6b33c4d535395b7ae`; rerun the full suites after pulling the measured-admission changes.

### Session 2 — Priorities 1, 2 and 7 (API acceptance; browser blocked)
- Date/time / branch / commit: 2026-12-08; `vmm-sleep-wake`, latest code at `28db75453641a48d92ea0fb6b33c4d535395b7ae`.
- P1-A: API conversation create/read/rename/delete PASS. Disposable records were deleted.
- P1-B: API Edit and Regenerate branch creation PASS. Identical operation retry returned the same branch; reusing the operation ID with changed content returned HTTP 409; source conversation remained unchanged. Disposable branches were deleted.
- P1-C: API image attachment upload/read/delete PASS using a disposable PNG. Browser preview, reload restoration and actual multimodal attachment UI remain untested.
- P1-D: Streaming disconnect was acknowledged as cancellation; a partial response was retained and a same-conversation follow-up succeeded. Browser retry/cancel UI remains untested.
- P1-E: Explicit API model load/unload and retained-worker SLEEP were exercised. Interactive CLI default-model chat was also tested. Full same-manager UI model-switch/recovery flow remains untested.
- P1-F: BLOCKED. No Chromium/Chrome/Edge or Playwright/Puppeteer runtime was available to Commander; no browser interaction/accessibility run was possible.
- P2: API status/resource polling returned stable state and did not alter conversations. Dashboard polling, stale telemetry and recovery UI remain untested.
- P7: TXT Library upload/metadata/content/delete PASS. PDF upload PASS; extraction returned clear optional-dependency-unavailable feedback because `pypdf` is not installed. Text PDF extraction, scanned-PDF feedback, size/page limits, durable snapshots and no-implicit-retrieval browser checks remain BLOCKED/NOT RUN.
- Result: PARTIAL
- Failures / fixes / evidence: Browser acceptance requires a browser runtime. PDF extraction requires the optional `pypdf` dependency. Disposable API test data was cleaned up.

### Session 3 — Priority 3 (CLI)
- Date/time / branch / commit: 2026-12-08; `vmm-sleep-wake`, latest code at `28db75453641a48d92ea0fb6b33c4d535395b7ae`.
- P3-A: Root/model/resource help, config validation, readable `config list`, JSON model/resource estimates PASS. Estimate commands exposed RAM, VRAM, KV, recurrent state, compute-buffer and projector details; no model was loaded by estimate-only commands.
- P3-B: Piped interactive `chat` without `-m` selected the configured default Qwen2.5-Coder model and produced the requested exact response. PASS.
- P3-C: `model load --estimate`, `resource estimate`, model load/unload help and API explicit load/unload PASS. CLI interactive explicit load then unload in one shell remains NOT RUN.
- P3-D: Piped chat/EOF was exercised. Shell completion/history permissions, /file and /image commands, queue command UX, Ctrl-C exit 130, and redirection matrix remain NOT RUN.
- Result: PARTIAL
- Failures / fixes / evidence: `config/default.toml` local modification was not overwritten.

### Session 4 — Priorities 0, 4 and 5 (live model / GPU)
- Date/time / branch / commit: 2026-12-08; `vmm-sleep-wake`; current measured-admission implementation ends at `28db75453641a48d92ea0fb6b33c4d535395b7ae`.
- Model / mmproj: `Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M.gguf` plus `mmproj-Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-BF16.gguf`.
- llama.cpp commit / binary / build flags: checkout `ec3cab9ef`; `build-cuda/bin/llama-server`; CUDA 12.6, GTX 1050 4 GiB. Full CMake cache/build flags were not re-captured in this session.
- P0-A: Actual worker advertised reasoning-channel, thinking-toggle and reasoning-budget support. Initial registry refresh failed because only two capability keys were accepted; the registry was fixed to persist all three and migrate older two-key entries with budget support false.
- P0-B: Thinking ON completed with a correct final answer; reasoning budget was 256 tokens and completion usage was 262 tokens including final output. Thinking OFF produced a final-only response without a reasoning channel. PASS for these cases.
- P0-C: A 5,000-word prompt exceeded the 2,048-token context and returned a clear HTTP 400 error. A smaller follow-up in the same conversation then succeeded. PASS.
- P0-D: Client disconnect during SSE was acknowledged as cancellation; request history retained a 16-character partial response and a same-conversation retry succeeded. PASS for this path.
- P4: Fresh projector load and two image inferences (including SLEEP→WAKE reconstruction) succeeded. Logs showed MTMD release before main-model VMM unmap. Observed VRAM: approximately 0 MiB free at peak MTMD initialization, 594 MiB free after projector release, and 3,362 MiB free after main-model VMM unmap. Worker remained tracked and sleeping.
- P4 admission defect: the primary estimator reported a full-GPU projector placement feasible, while llama.cpp's no-allocation estimate was about 4,059 MiB against about 3,445 MiB allocatable. Runtime MTMD initialization consumed the remaining VRAM. A follow-up fix now incorporates llama.cpp's measured context/compute/projector footprint into admission, caches measurements and rechecks retained placements on WAKE. **This fix has not yet been tested.** The deterministic MTMD reconstruction-failure/quarantine path was not injected.
- P5: NOT RUN. The intended `GGML_CUDA_NO_POOL_VMM` build was not verified in this session.
- Result: PARTIAL; P4 admission remains BLOCKED pending retest.
- Failures / fixes / evidence: Reasoning-capability registry fix; measured-admission commits `28183bf`, `5b721d9`, `4c60d5e`, `dbbd0c0`, `5938d1f`, `bb86bb2`, `8c0ca0c`, `28db754`. Commander stopped returning command results during the final graceful API shutdown attempt; no force-kill was issued. Last confirmed state was the Qwen3.5 worker asleep with approximately 3.36 GiB VRAM free.

### P4 implementation review after Session 4 (not a Commander validation session)

- Branch: `vmm-sleep-wake`; implementation changes followed the documented Session 4 baseline.
- Reviewed `vramd/core/lifecycle.py`, `vramd/models/llama_estimator.py`, `vramd/core/manager.py`, `vramd/inference/llama_cpp.py`, and the estimator/admission regression coverage.
- Findings and corrections:
  - Automatic placement retries use `dataclasses.replace` on the resource budget; the original budget is not mutated. Successful admission reports the original allocatable RAM/VRAM values. Added a regression test.
  - Relative helper fallback is now anchored to `project_root`; absent helper/server configuration returns unavailable instead of using `Path(".")`.
  - `llama-fit-params` now receives `--device CUDA{device_index}`; the index was already part of the estimate cache key.
  - Effective thread count now reaches manager estimate, measured admission, fresh load/reload, and retained-worker WAKE revalidation. Explicit model-load thread changes trigger worker replacement instead of conflicting with retained settings.
  - `ModelMemoryEstimate.llama_cpp` remains the final optional dataclass field; positional compatibility is covered.
  - WAKE revalidates the exact retained GPU-layer count with the retained worker's context, parallel-slot and thread settings before sending WAKE.
- Commits: `d812fd3`, `ca0ddd5`, `fcf4aa9`, `7365567`, `2669560`, `aad0bf8`, `29304de`, `3fd34d4`, `59685db`.
- Tests added/updated: `tests/test_llama_estimator.py`, `tests/test_measured_memory_admission.py`.
- Result: IMPLEMENTATION REVIEW COMPLETE; **tests NOT RUN**. No Commander session, compile, full-suite, live model or GPU validation was performed.
- Next step: one bounded P4-only Commander session. Run focused admission/helper tests and compile checks first; stop and document immediately after that objective. Do not proceed to P5 or unrelated acceptance.

### Session 5 — P4 focused admission regression checkpoint

- Date: 2026-12-08.
- Branch: `vmm-sleep-wake`; user pulled through documentation commit `3cf94a7c5b75f0c6a5b254a0c1041bad84e758b9`.
- Commands:
  - `.venv/bin/python -m pytest -q tests/test_llama_estimator.py tests/test_measured_memory_admission.py`
  - `.venv/bin/python -m compileall -q vramd`
- Result: **18 passed, 1 failed** in 2.38s; compileall completed silently with exit status 0.
- Failure: `test_wake_rechecks_retained_gpu_layers_with_retained_worker_threads` failed at `vramd/core/lifecycle.py:842` because its `FakeWorker` fixture omits the `process` attribute accessed by the dead/quarantined-worker guard. This is currently a test-fixture contract mismatch; it does not establish a production worker failure.
- Other focused estimator/admission tests passed. No full Python suite, Node suite, hardware admission, live model or GPU test was run.
- Stop condition observed: testing stopped after this single bounded objective. No second Commander session was combined with it.
- Follow-up outside the test session: the fixture-only correction (`process = None`) was committed at `a55b6b9` (`test: complete retained worker fixture for WAKE admission`). This changes test setup only; it is not evidence that the regression tests pass.

### Session 6 — P4 focused measured-memory admission retest

- Date: 2026-12-08.
- Device: Desktop Commander `HRamosPC` (online; app 0.3.5).
- Repository: `~/projects/betterVRAMd`; remote `origin` = `https://github.com/napolonia/betterVRAMd.git`.
- Branch / code commit: `vmm-sleep-wake`, `a55b6b9e5ccc4fb4efe1d42a6322521fc7dcd7ae`; local `origin/vmm-sleep-wake` matched HEAD.
- Worktree: `config/default.toml` was modified before testing and was preserved. Its diff changes `gpu.max_vram_mb` from 1800 to 4000, `automatic_budget` from true to false, `minimum_free_vram_mb` from 512 to 0, and `[api].enabled` from false to true. No other worktree changes were reported.
- Commands:
  - `.venv/bin/python -m pytest -q tests/test_llama_estimator.py tests/test_measured_memory_admission.py`
  - `.venv/bin/python -m compileall -q vramd`
- Result: **19 passed in 0.31s**; pytest exit 0. Compileall completed silently; exit 0.
- Failures: none in this focused checkpoint.
- Scope limits: no full Python suite, Node suite, live model, hardware admission, GPU allocation, MTMD/projector reconstruction-failure injection, or recovery/quarantine test was run.
- Stop condition observed: the session ended immediately after the focused pytest and compileall commands. No second test objective was combined with this session.
- Interpretation: the focused estimator/measured-admission regression group now passes after the fixture-only correction. This is source-level regression evidence, not proof of actual measured-memory admission behavior on the GTX 1050 or of MTMD failure recovery.
- Next action: plan a separate bounded P4 live measured-memory admission runtime test. Keep MTMD/projector reconstruction failure and recovery/quarantine as a subsequent separate objective.

### Session 7 — P4 live measured-memory admission runtime test

- Date: 2026-12-08.
- Device: Desktop Commander `HRamosPC`, app 0.3.5. The first `model inspect` command caused sustained CPU use; attempting to retrieve its process output exceeded Desktop Commander's 10 MiB ReadBuffer limit, caused a JSON parse error and closed its stdio transport. Commander was restarted/reconnected. No application or GPU load was active during that interruption. Subsequent output was kept small or redirected to files.
- Repository: `~/projects/betterVRAMd`; branch `vmm-sleep-wake`; after `git pull --ff-only origin vmm-sleep-wake`, HEAD and origin matched at documentation commit `3d1aab1421bde20aab19ee689030aca2762e6acb`. The source code under test is the measured-admission implementation plus fixture fix at `a55b6b9e5ccc4fb4efe1d42a6322521fc7dcd7ae`; later commits in this session were documentation-only.
- Worktree: only the pre-existing user modification to `config/default.toml` remained. It sets `gpu.max_vram_mb=4000`, `automatic_budget=false`, `minimum_free_vram_mb=0`, and `api.enabled=true`. It was not changed.
- Hardware / baseline: NVIDIA GeForce GTX 1050, 4096 MiB. Before estimate/load, `nvidia-smi` reported 17 MiB used / 3991 MiB free; betterVRAMd's resource budget reported 3990.63 MiB available and **3478.63 MiB allocatable** after its 512 MiB VRAM runtime reserve. No model or worker was active. Registered target: Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M with matching BF16 mmproj.
- Commands:
  - `.venv/bin/python -m vramd resource budget --json`
  - `.venv/bin/python -m vramd resource estimate Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M --json`
  - `.venv/bin/python -m vramd model load Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M --quiet --json` (stdout/stderr captured in `/tmp/bettervramd-p4-session7-load.log`; llama.cpp output in `~/.local/share/vramd/logs/llama-server.log`)
  - Follow-up `.venv/bin/python -m vramd status`, `nvidia-smi --query-gpu=memory.used,memory.free,utilization.gpu --format=csv,noheader`, and bounded process/log inspection.
- Estimate result: PASS for measured-placement selection. The primary estimate's 33/33 GPU-layer placement was rejected by llama.cpp's no-allocation measurement at **4059 MiB VRAM**. Automatic admission selected **24/33 layers**. The resulting llama.cpp estimate reported **1168 MiB RAM and 3438 MiB VRAM**, with the BF16 projector included at **867 MiB estimated VRAM**. Estimated VRAM was 40.63 MiB below the 3478.63 MiB allocatable budget. The helper used `--device CUDA0`, `--threads 4`, context 2048 and parallel 1.
- Live load result: the CLI returned JSON `{"loaded_model":"Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M","state":"ready"}`. llama.cpp logs confirmed main-model/context creation, MTMD initialization completion, projector loaded, private worker IPC ready, and worker readiness (PID 11606). At `load-after-mtmd-initialization`, device-wide VRAM was **3771.92 MiB used / 323.95 MiB free**. This is approximately **293.29 MiB above** betterVRAMd's 3478.63 MiB allocatable budget, despite fitting physically in the 4096 MiB device. These are device-wide observations, not allocation-level attribution.
- Additional observation: llama.cpp logged `failed to fit params to free device memory: n_gpu_layers already set by user to 24, abort`, but continued loading and reported the worker ready. This warning did not abort the load; it should be investigated as part of admission/fit semantics.
- Cleanup: the one-shot `model load` CLI manager exited after returning ready and stopped the owned worker normally. Follow-up status showed no active/tracked worker and `nvidia-smi` returned to 66 MiB used / 3942 MiB free. No force-kill or config change was made.
- Result: **PARTIAL / P4 ADMISSION NOT ACCEPTED**. The measured helper correctly rejected 33 layers and reduced to 24, and the actual model/projector load reached ready. However, actual peak device-wide use exceeded the configured allocatable budget by about 293 MiB, leaving only about 324 MiB physical free. The estimate is therefore not yet conservative enough relative to the 512 MiB runtime reserve. Do not mark live admission as passed.
- Scope limits: no inference request was sent during this session; no full Python/Node suite or compileall was run; no retained-worker WAKE revalidation, MTMD reconstruction-failure injection, quarantine, or cleanup-failure test was performed.
- Stop condition: stop after this one P4 admission objective. The next step is to analyze the estimate-versus-actual peak discrepancy and determine a safe validation scenario; any code change requires explicit user authorization. Keep deterministic MTMD failure/quarantine as a separate later test objective.

### Session 8 — P4 retained-worker SLEEP/WAKE validation

- Date: 2026-12-08.
- Device: Desktop Commander `HRamosPC`, app 0.3.5.
- Repository: `~/projects/betterVRAMd`; branch `vmm-sleep-wake`; HEAD `5e41772760eaad6fa3299b41df284c846d066580`. Worktree contained only the user's pre-existing `config/default.toml` modification. It was not changed.
- Environment: NVIDIA GeForce GTX 1050, 4096 MiB. Initial `nvidia-smi` reported 17 MiB used / 3991 MiB free. Two registered models; target Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M with matching BF16 mmproj. No worker was active at test start.
- Persistent manager: `.venv/bin/python -m vramd shell --debug` (without a `VRAMD_MAX_VRAM_MB` override).
- Commands exercised inside the persistent shell: `status`; `model load Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M`; short bounded `run -n 8` requests; `status`; `model unload Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M`; final `status`; `exit`.
- Fresh load: passed. betterVRAMd reported the model ready, active, cached, worker running and tracked, and state awake. The llama-server process remained a child of the persistent manager (PID 11953). Its selected command line used `--n-gpu-layers 23`, context 2048, parallel 1, threads 4 and the matching BF16 projector.
- Initial inference and SLEEP: the request completed; llama.cpp logged inference timing and then manager-originated `SLEEP 2.0`. The log confirmed MTMD release, inference-context release, CUDA VMM weight unmap, and `SLEEP 2.0 completed: model weights are asleep; llama-server remains running`. Device-wide memory after unmap was 733.92 MiB used / 3361.95 MiB free. betterVRAMd status confirmed `Worker Running: Yes`, `Worker Tracked: Yes`, `Model State: sleeping`, and one retained model.
- Retained-worker WAKE: a subsequent short inference request triggered WAKE on the same worker. llama.cpp logged `wake-after-mtmd-reconstruction`, with 3699.92 MiB used / 395.95 MiB free, followed by `WAKE completed: model weights and inference context are ready`. The request then completed with prompt/eval timing. This is direct runtime evidence that the retained worker reconstructed MTMD and resumed inference after SLEEP.
- Second SLEEP: after the subsequent inference, betterVRAMd again sent `SLEEP 2.0`; MTMD and main context were released and CUDA VMM weights unmapped. The worker process remained alive and sleeping. Queue status showed 3 completed, 0 failed, 0 running, 0 queued, and no last error.
- Explicit unload: `model unload Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M` reported `Resources Released: Yes`. Final manager status showed 2 registered models preserved, no active model, worker not running, worker not tracked, model state unloaded, and 0 retained models. The persistent shell was exited cleanly.
- Final cleanup: no `vramd shell`, `llama-server` or `llama-worker` process remained. `nvidia-smi` reported 67 MiB used / 3941 MiB free, 0% utilization. The local config modification remained the only worktree change.
- Result: **PASS — retained-worker SLEEP/WAKE lifecycle and clean unload**. Fresh load, worker tracking, inference, manager-controlled SLEEP, retained-worker WAKE with MTMD reconstruction, post-WAKE inference, second SLEEP, explicit unload, registration preservation, process exit and VRAM release all passed.
- Scope limits: this session validates the lifecycle on the current configured environment, not conservative admission budgeting. The Session 7 measured-admission discrepancy remains unresolved and P4 admission remains blocked. No MTMD reconstruction-failure injection, quarantine, cleanup-failure, full Python/Node suite, or source changes were performed.
- Next testing objective: continue the P4 failure/recovery validation sequence as a separate bounded test. Do not mix failure injection into this successful lifecycle session.

### Session 9 — P4 deterministic recovery-test checkpoint

- Date: 2026-12-08.
- Device: Commander `HRamosPC`; branch `vmm-sleep-wake`; local checkout was synchronized through Session 8 docs commit `e3d0f0f0ff483a8dc1ddbafc00d52ef31a1865bc` before this test. User's local `config/default.toml` changes remain preserved.
- Test command:
  ```bash
  .venv/bin/python -m pytest -q \
    tests/test_sleep_wake_lifecycle.py::test_mmproj_wake_reconstruction_failure_quarantines_and_reloads_pool_worker \
    tests/test_sleep_wake_lifecycle.py::test_mmproj_wake_cleanup_failure_keeps_quarantined_worker_and_mapping \
    tests/test_sleep_wake_lifecycle.py::test_worker_start_retains_quarantined_state_when_failed_cleanup_times_out \
    tests/test_sleep_wake_lifecycle.py::test_lifecycle_shutdown_failure_preserves_active_mapping
  ```
- Result: **2 passed, 2 failed in 0.54s**. Startup cleanup-timeout quarantine retention passed; shutdown failure preserving active model mapping passed. Both MTMD WAKE failure-injection tests failed before reaching the injected backend WAKE failure: their mocked `select_model_configuration` returns `SimpleNamespace(feasible=True)`, but the lifecycle path reads `current_estimate.gpu_layers`, raising `AttributeError`. The two failure-injection scenarios therefore remain untested. This points to stale/incomplete test fixtures at the current call contract; it does not demonstrate a production MTMD recovery failure. No fixture or production code was changed.
- GPU observation while idle after tests: WSL `nvidia-smi` reported GTX 1050, 4096 MiB total, 33 MiB used / 3975 MiB free, 0% utilization; `nvidia-smi --query-compute-apps` returned no compute-process rows. `/dev/dxg` exists. This WSL-side snapshot cannot identify Windows DWM/desktop allocations or split host and guest accounting. An attempted PowerShell invocation was rejected by Commander command policy and did not execute; no Windows-host VRAM measurement was obtained.
- Result: **PARTIAL / BLOCKED**. Two adjacent fail-closed cleanup assertions passed, but the MTMD failure-injection tests did not reach their target path. No hardware failure injection was attempted, no model was loaded, and no application code or config was changed.
- Next: correct/validate the test fixture contract only with explicit implementation authorization, then rerun the two deterministic mocked failure tests. Separately, collect host and WSL GPU accounting using an approved Windows-side observation path before attributing Session 7's VRAM discrepancy.

### Session 10 — P5 CUDA temporary-pool build/component checkpoint

- Date: 2026-12-08.
- Device: Commander `HRamosPC`; llama.cpp checkout `~/llama.cpp`, build directory `build-cuda`.
- Build-cache verification:
  - `GGML_CUDA:BOOL=ON`
  - `GGML_CUDA_NO_POOL_VMM:BOOL=ON`
  - `GGML_CUDA_NO_VMM:BOOL=OFF`
  - `build-cuda/bin/llama-server` timestamp: 2026-12-08 10:08:08 UTC.
- Component test command: `ctest --test-dir ~/llama.cpp/build-cuda --output-on-failure -R 'test-cuda-vmm$|test-cuda-vmm-fault
- Date/time:
- Decisions captured:
- Open questions:
- Approved to proceed?:
- Result: NOT RUN

## 13. Final acceptance summary

| Priority | Status | Evidence / fix commit | Remaining blockers |
|---|---|---|---|
| P0 — Chat completion safety | PARTIAL | Live reasoning, context-overflow recovery and SSE cancellation paths passed | Broader interrupted-turn/retry matrix |
| P1 — Conversations / WebUI | PARTIAL | API CRUD, branch idempotency, attachment API and model lifecycle paths | Browser runtime unavailable; full UI acceptance |
| P2 — Monitoring | PARTIAL | API status/resource polling | Dashboard, stale telemetry and recovery UI |
| P3 — CLI | PARTIAL | Help, config, estimates, default-model piped chat | Shell completion/history, explicit shell load/unload, Ctrl-C and attachment UX |
| P4 — Multimodal recovery | PARTIAL / BLOCKED | 19 estimator/admission tests; retained-worker SLEEP/WAKE passed; 4 deterministic recovery/cleanup tests passed; explicit full-GPU rejection passed; repeat automatic load reached ready and unloaded cleanly | Session 7 peak discrepancy was not reproduced in Session 24 samples but remains unexplained; full Python suite 880 passed/9 failed |
| P5 — CUDA temporary pool | PARTIAL | `GGML_CUDA_NO_POOL_VMM=ON`, `GGML_CUDA_NO_VMM=OFF`; 2 CUDA VMM component/fault tests pass; live model-weight SLEEP/WAKE passed on same binary | Direct allocator-level evidence for ordinary temporary allocations using legacy pool remains outstanding |
| P6 — Tools/Plugins design | NOT RUN | | User-approved design gate outstanding |
| P7 — Library | PARTIAL | TXT upload/content/delete; PDF optional-dependency feedback | PDF extraction and durable snapshots/browser acceptance |

## 14. Resume instructions for a future chat

1. Read this file first.
2. Read docs/ROADMAP.md and docs/DEVELOPMENT_STATUS.md for scope and current evidence.
3. Check latest branch head and local git status; do not assume the previous session's commit is current.
4. Read the latest dated Results log and continue at the first NOT RUN, BLOCKED or unresolved FAIL item.
5. Never repeat a destructive test without checking whether it already ran and what state it left behind.
6. Update this runbook after each session with results, evidence and fix commits.

- Result: **2/2 passed** — `test-cuda-vmm` (4.02s) and `test-cuda-vmm-fault` (0.63s), total 4.72s.
- Relevant live evidence: Session 8's betterVRAMd retained-worker run used the same `build-cuda/bin/llama-server` binary, loaded the model, completed inference, performed SLEEP with CUDA VMM weight unmap, woke the retained worker, reconstructed MTMD, completed inference and slept again. The current build cache confirms that run's binary was built with `GGML_CUDA_NO_POOL_VMM=ON` while model-weight VMM remained enabled (`GGML_CUDA_NO_VMM=OFF`).
- Result: **PARTIAL PASS**. Exact build options and CUDA VMM component/fault tests are confirmed; live model-weight SLEEP/WAKE on that build passed in Session 8. This does not yet directly instrument ordinary temporary allocations to prove they use the legacy pool under representative inference workloads. Do not mark the entire P5 runtime objective complete.
- No source/build changes were made. User's betterVRAMd config modification remains untouched. Final GPU state after this checkpoint was 51 MiB used / 3957 MiB free, 0% utilization, with no betterVRAMd or llama-server worker active.
- Next: if further P5 acceptance is required, use a bounded inference workload with allocator-level evidence distinguishing temporary allocations from model-weight VMM; otherwise retain P5 as partial. Continue P4 recovery after the test-fixture contract is authorized for correction.

### Session 5 — Priority 6 design gate
- Date/time:
- Decisions captured:
- Open questions:
- Approved to proceed?:
- Result: NOT RUN

### Session 11 — P4 deterministic MTMD recovery tests (fixture-only correction)

- Updated only the two mocked `select_model_configuration` return values in `tests/test_sleep_wake_lifecycle.py` to include `gpu_layers=4`, matching the retained worker's configured GPU layer count and the current WAKE admission contract. No production source, config, or build files changed.
- Test-only commit: `b6959f602f261d392c3a00b7604a4c8d67580fcc`.
- Commander checkout fast-forwarded from `c55ad8b` to `b6959f6`. The pre-existing `M config/default.toml` user modification remained untouched.
- Focused four-test command covering MTMD WAKE reconstruction failure/replacement, cleanup failure/mapping preservation, startup cleanup timeout, and shutdown failure: **4 passed in 3.07s**.
- Follow-up full `tests/test_sleep_wake_lifecycle.py` module run: **38 passed, 4 failed in 0.71s**. These failures are outside the two authorized fixtures: two older retained-WAKE tests have a registry fixture returning a bare `object()` without `mmproj_path`; the explicit-load test config fixture omits `threads`; and the force-placement test's expected mock call does not include the current optional sizing arguments and second thread-specific call. No changes were made to these unrelated fixtures/assertions.
- Interpretation: both previously blocked MTMD failure-injection scenarios now execute and pass. The cleanup-failure test confirms the quarantined worker remains in the pool and cache mapping is not released or replaced when stop fails. The recovery test confirms a failed worker is quarantined, stopped, removed from the pool, its cache mapping unloaded, and replacement loading requested.
- Result: **PASS for the targeted deterministic MTMD recovery/cleanup checkpoint**. P4 overall remains **PARTIAL / BLOCKED** because Session 7's live measured-admission peak still exceeded the configured allocatable budget. The four unrelated lifecycle-module failures are separately recorded and were not part of this fixture-only authorization.


### Session 12 — Full Python regression checkpoint

- Device: Commander `HRamosPC`; branch `vmm-sleep-wake`; starting HEAD `79bcf6e62afc596c678e9b4f845ab097f3e55c5f`.
- Initial worktree status: only the pre-existing user modification `M config/default.toml`; it was preserved.
- Command: `.venv/bin/python -m pytest -q --tb=short`.
- Result: **880 passed, 9 failed in 116.76s**.
- Failures:
  1. `tests/test_dashboard_feedback.py::test_gpu_budget_overcommit_is_explicit_and_available_in_runtime_settings` — source-text assertion expects the old exact `if current_estimate.feasible:` expression.
  2. `tests/test_manager_module_lifecycle.py::test_consecutive_manager_requests_sleep_then_wake_retained_worker` — fake worker has no shutdown configuration; cleanup raises while reading `shutdown_timeout_seconds`, so the second request never reaches the expected WAKE call.
  3. `tests/test_multi_model_lifecycle.py::test_switching_back_wakes_retained_model_after_sleeping_current_one` — mocked worker configuration omits `threads`.
  4. `tests/test_multi_model_lifecycle.py::test_per_model_context_and_threads_are_forwarded_to_worker_creation` — mock assertion expects the pre-thread-override call signature; actual call includes `threads=8`.
  5. `tests/test_multi_model_lifecycle.py::test_retained_worker_keeps_its_gpu_policy_when_woken_without_override` — test config double lacks `model_dump()`.
  6–9. Four lifecycle tests already identified in Session 11: two bare-object registry fixtures omit `mmproj_path`; the explicit-load config fixture omits `threads`; the force-placement mock assertion expects an outdated call count/signature.
- Interpretation: this run gives broad regression evidence (**880 passing tests**) but the suite is not green. Eight failures are visibly tied to stale mocks/fixtures or brittle source/call-shape assertions; the manager lifecycle test fails during cleanup because its fake worker lacks configuration required by the current shutdown path. These failures do not by themselves establish production defects, but they must remain open until validated with corrected fixtures/assertions or a separate runtime reproduction. No fixtures, assertions, production source, config, or build files were changed in this session.
- P4 remains partial: the targeted deterministic MTMD recovery tests pass, but measured-admission peak discrepancy remains unresolved. The full-suite result supersedes neither the earlier 882/43 checkpoint nor its distinct scope; it is a new post-admission Python run on this branch.
- Result: **PARTIAL / NOT GREEN**. Preserve all nine failures for the next scoped test-only triage; do not broaden fixture edits without authorization.


### Session 13 — Full Node regression checkpoint

- Device: Commander `HRamosPC`; branch `vmm-sleep-wake`; starting HEAD `1948d97652d46833383d4eea7b47f58690c9c6fa`.
- Command: `node --test tests/test_*.js tests/test_*.mjs`.
- Result: **43 passed, 0 failed, 0 skipped** in 1180.07 ms.
- Coverage included chat-context trimming and incomplete-turn attachment handling, composer keyboard/IME behavior, Markdown rendering, message actions, request-history restoration, and SSE parsing/cancellation/framing/error handling.
- The frontend package has no aggregate test script; the explicit Node test-file glob above ran all six `tests/test_*` JS/MJS test files present under `tests/`.
- No source, test, config, or build files changed. The pre-existing `M config/default.toml` user modification remains untouched.
- Result: **PASS** for the current Node regression suite. This does not constitute full browser/WebUI acceptance.


### Session 14 — P3 interactive CLI smoke acceptance

- Device: Commander `HRamosPC`; branch `vmm-sleep-wake`; starting HEAD `1846dc477231a4f6bc9e054a9c8cb3622f3f053f`.
- Started persistent shell with `.venv/bin/python -m vramd shell --debug`.
- Interactive commands exercised: `help`, `version`, `status`, `model list`, `resource budget`, and `exit`.
- Results:
  - `help` displayed the interactive usage form `vramd> <command> ...` and the available command groups.
  - `version` returned `0.1.0`.
  - `status` reported running manager, both monitors active, 2 registered models, the expected Qwen2.5 coder default, no active model, no worker, unloaded model state, zero retained models, empty queue counters, and no last error.
  - `model list` displayed both registered models and sizes; default designation was correct.
  - `resource budget` returned live RAM/VRAM values and the configured 512 MiB runtime reserves; GPU placement was allowed.
  - `exit` closed the shell process cleanly.
- No model was loaded, no inference was sent, and no source/config/build files changed. The pre-existing `M config/default.toml` user modification remains untouched.
- Result: **PASS for basic interactive TTY command dispatch and clean exit**. This does not yet cover Tab completion/history, command cancellation, redirection/piping inside the shell, or explicit shell load/unload workflows.


### Session 15 — P3 shell Tab completion/history interaction attempt

- Device: Commander `HRamosPC`; branch `vmm-sleep-wake`; starting HEAD `617d7f712a4923871e50704bcfd975f4c6502687`.
- Started `.venv/bin/python -m vramd shell --debug`.
- Attempted to send `mo<TAB>`, `history`, and an Up-arrow escape sequence through the Commander interactive-process input interface.
- The interface submitted each payload as a complete command line rather than delivering raw terminal key events. The shell therefore parsed `mo`, `history`, and the literal escape sequence as commands and returned argparse invalid-choice errors. This does **not** demonstrate a defect in the application's Tab completion or readline history; the interaction mechanism did not expose raw key events.
- Sent `exit`; shell process closed cleanly.
- No model was loaded, no inference was sent, and no source/config/build files changed. The pre-existing `M config/default.toml` user modification remains untouched.
- Result: **NOT VALIDATED / TOOLING LIMITATION**. Repeat only in a terminal path that forwards raw Tab and arrow-key events; do not treat these parser errors as product failures.


### Session 16 — P3 CLI help entry points and Python compile check

- Device: Commander `HRamosPC`; branch `vmm-sleep-wake`; starting HEAD `3de52f16e0a7c8a56fb5d180a6a8496e7c3c0d31`.
- Ran `.venv/bin/python -m vramd <command> --help` for `status`, `version`, `model`, `resource`, `run`, `chat`, `queue`, `cache`, `config`, and `shell`; every command returned exit code 0.
- Root `.venv/bin/python -m vramd --help` returned exit code 0.
- Ran `.venv/bin/python -m compileall -q vramd`; exit code 0.
- Help output was redirected to `/dev/null`; this confirms parser/help execution succeeds for each entry point, but does not independently verify every help phrase/default or wrapped formatting.
- No source, test, config, or build files changed. The pre-existing `M config/default.toml` user modification remains untouched.
- Result: **PASS for CLI help entry-point execution and Python syntax compilation**. Detailed help-content assertions and raw TTY completion/history remain separate acceptance items.


### Session 17 — P3 configuration and read-only JSON CLI acceptance

- Device: Commander `HRamosPC`; branch `vmm-sleep-wake`; starting HEAD `c4a0c8c65509d9d3658baf8854d2076f333749ad`.
- Commands:
  - `.venv/bin/python -m vramd config validate`
  - `.venv/bin/python -m vramd model list --json`
  - `.venv/bin/python -m vramd resource budget --json`
- Results:
  - Configuration validation returned `Valid: Yes`.
  - JSON model listing returned both registered models, correct default designation, and the Qwen3.5 model's BF16 mmproj path/capability metadata. Both were unloaded; no worker was retained or running.
  - JSON resource budget returned valid structured fields for total/used/available/allocatable RAM and VRAM, GPU allowance, and the two 512 MiB runtime-reserve warnings.
  - Both manager-backed read-only commands started and stopped their manager cleanly.
- No model load or inference was performed. No source, test, config, or build files changed; the pre-existing `M config/default.toml` user modification remains untouched.
- Result: **PASS for config validation and read-only model/resource JSON output**.


### Session 18 — P3 read-only queue/cache JSON acceptance

- Device: Commander `HRamosPC`; branch `vmm-sleep-wake`; starting HEAD `1dca45df44e0e3092a93cccc103f18a7dbac0e8d`.
- Commands: `.venv/bin/python -m vramd queue status --json`, `queue list --json`, and `cache status --json`.
- Results:
  - Queue status returned valid JSON with scheduler enabled and all lifecycle counters at zero.
  - Queue list returned an empty JSON array.
  - Cache status returned valid JSON with zero cached models and an empty model list.
  - Each manager-backed read-only command started and stopped the manager cleanly.
- No queue cancellation, cache clearing, model loading, or inference was performed. No source/test/config/build files changed; the pre-existing `M config/default.toml` user modification remains untouched.
- Result: **PASS for read-only queue/cache JSON status and list paths**.


### Session 19 — P3 invalid CLI argument rejection

- Device: Commander `HRamosPC`; branch `vmm-sleep-wake`; starting HEAD `4b062ac8b609fe9e7e8392e7ad47b01e7d96ea40`.
- Verified that invalid values are rejected during argument parsing with exit code 2 and actionable minimum-value messages:
  - `run --predict 0`: token limit must be at least 1.
  - `chat --predict 0`: token limit must be at least 1.
  - `queue cancel 0`: request ID must be at least 1.
  - `model load example --threads 0`: thread count must be at least 1.
  - `resource estimate example --context 511`: context size must be at least 512.
- These cases rejected before manager startup; no model lookup/load, queue cancellation, or inference occurred.
- No source/test/config/build files changed. The pre-existing `M config/default.toml` user modification remains untouched.
- Result: **PASS for parser-level rejection of invalid token limits, request IDs, thread counts, and context sizes**.


### Session 20 — P4 estimate-only CLI path with multimodal model

- Device: Commander `HRamosPC`; branch `vmm-sleep-wake`; starting HEAD `9a88f8a04f1c36bf95d1abcf292d8af64b3c28cc`.
- Command: `.venv/bin/python -m vramd model load Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M --estimate --gpu auto --json`.
- Result: command completed with exit code 0 and returned structured JSON. Automatic placement selected **24/33 GPU layers**, context 2048, parallel requests 1, threads 4; estimated RAM 1168 MiB and VRAM 3438 MiB. Current available budget reported by the estimate was 3584 MiB RAM and 3462.09 MiB VRAM.
- llama.cpp no-allocation measurement was included: CUDA0 model component 2571 MiB (1983 model + 83 context + 505 compute), Host model component 1144 MiB (1085 + 31 + 28), CUDA0 mmproj 867 MiB, Host mmproj 24 MiB. Projector inclusion was explicitly true.
- The estimate reports feasible, with a warning that execution-path allocations are not included and that this is not measured runtime usage.
- Follow-up `.venv/bin/python -m vramd status --json` confirmed 2 registered models, no active model, worker not running/tracked, model state unloaded, zero retained models, empty queue, and no last error. The manager started and stopped cleanly.
- No model weights were loaded and no inference was sent. No source/test/config/build files changed; the pre-existing `M config/default.toml` user modification remains untouched.
- Interpretation: **PASS for the estimate-only CLI/no-load behavior and multimodal no-allocation measurement integration**. This repeats the 3438 MiB estimate against 3462.09 MiB available but does not close the Session 7 runtime discrepancy, where actual device-wide use reached 3771.92 MiB during MTMD initialization.


### Session 21 — llama.cpp model VMM transaction regression

- Device: Commander `HRamosPC`; test tree: `~/llama.cpp/build-cuda`.
- Confirmed CTest discovery of `test-model-vmm-transaction` (test #73).
- Command: `ctest --test-dir ~/llama.cpp/build-cuda --output-on-failure -R 'test-model-vmm-transaction$'`.
- Result: **1/1 passed** in 0.02s (CTest total 0.04s).
- No source or build changes were made. This adds transaction-level VMM regression evidence but does not validate allocator selection for ordinary temporary allocations; P5 remains partial.


### Session 22 — Consolidated CUDA/model VMM CTest group

- Device: Commander `HRamosPC`; test tree: `~/llama.cpp/build-cuda`.
- Command: `ctest --test-dir ~/llama.cpp/build-cuda --output-on-failure -R 'test-cuda-vmm$|test-cuda-vmm-fault$|test-model-vmm-transaction$'`.
- Result: **3/3 passed** in 0.79s total:
  - `test-model-vmm-transaction`: passed.
  - `test-cuda-vmm`: passed.
  - `test-cuda-vmm-fault`: passed.
- This is a consolidated rerun of the model transaction, CUDA VMM behavior and CUDA VMM fault tests against the existing build tree. No source or build changes were made.
- Result: **PASS for the targeted VMM CTest group**. P5 remains partial because these tests do not instrument representative inference temporary allocations to prove their use of the legacy pool.


### Session 23 — P4 explicit full-GPU placement rejection

- Device: Commander `HRamosPC`; branch `vmm-sleep-wake`; starting HEAD `dfac81cf56f78bccdc9e8a4a3bf0a70f967c126d`.
- Command: `.venv/bin/python -m vramd model load Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M --estimate --gpu max --json`.
- Result: command rejected the explicit full-GPU placement and exited 1 with: llama.cpp no-allocation estimate exceeds effective resource budget (**RAM 543.00/3584.00 MiB, VRAM 4059.00/3462.09 MiB**).
- Follow-up `.venv/bin/python -m vramd status --json` confirmed no active model, worker not running/tracked, model state unloaded, zero retained models, empty queue, and no last error. Manager start/stop was clean.
- No model allocation or inference occurred. No source/test/config/build files changed; the pre-existing `M config/default.toml` user modification remains untouched.
- Interpretation: **PASS for fail-closed explicit placement rejection before load**. This supports P4 admission preflight behavior, but does not close the live measured-admission discrepancy: the automatic 24/33 estimate was 3438 MiB while Session 7's actual MTMD initialization reached 3771.92 MiB device-wide.


### Session 24 — P4 automatic measured-admission repeatability check

- Device: Commander `HRamosPC`; branch `vmm-sleep-wake`; starting HEAD `0578c3ec3ff8c1fc76fdacdcef33ee89569155e9`.
- Pre-load `nvidia-smi`: GTX 1050, 4096 MiB total, 51 MiB used, 3957 MiB free, 0% utilization.
- Pre-load `resource budget --json`: 4096 MiB total, 139.27 MiB used, 3956.73 MiB available, **3444.73 MiB allocatable** after the 512 MiB reserve.
- In a persistent manager shell, `model load Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M --gpu auto` completed and reported the worker ready. No inference request was sent.
- A separate sampler recorded 408 `nvidia-smi` used/free readings over 67.157 seconds during the load. Highest reported used memory was **3133 MiB** and lowest reported free memory was **875 MiB**.
- After readiness, betterVRAMd `resource budget` reported **3221.6 MiB used**, 874.4 MiB available, and 362.4 MiB allocatable. The no-allocation estimate from Session 20 was 3438 MiB VRAM, 6.73 MiB below this run's pre-load allocatable budget; steady post-load manager usage was 216.4 MiB below that estimate.
- Telemetry note: at the same post-load point, betterVRAMd's used counter (3221.6 MiB) was about 88.6 MiB higher than `nvidia-smi`'s highest observed used counter (3133 MiB), while the free readings were nearly identical (874.4 vs 875 MiB). Do not attribute this difference to Windows host use without a host-side measurement.
- Explicit `model unload` reported `Resources Released: Yes`. `nvidia-smi` returned to 51 MiB used / 3957 MiB free. Shell exited cleanly; process listing showed no llama-server or sampler process.
- Interpretation: **PASS for automatic admission reaching ready and clean unload in this repeat**. Session 7's 3771.92 MiB used / 323.95 MiB free peak was not reproduced by this run's 408 `nvidia-smi` samples or the post-ready manager reading. Because Session 7 recorded a different, higher peak and host-vs-WSL attribution remains unavailable, conservative measured admission is not accepted yet. A short-lived peak between samples or telemetry-source differences have not been ruled out.
- No source, test, config, or build files changed. The pre-existing `M config/default.toml` user modification remains untouched.

### Session 25 — Full Python regression suite after test-only corrections

- Date: 2026-12-08.
- Branch: `vmm-sleep-wake`; run performed by the user in the local WSL checkout after pulling the latest test-only corrections.
- Command: `.venv/bin/python -m pytest -q`.
- Result: **889 passed in 111.16s (0:01:51)**; pytest reported no failures or errors.
- The focused group covering dashboard feedback, manager module lifecycle, multi-model lifecycle, and SLEEP/WAKE lifecycle had immediately beforehand passed **175/175 in 1.71s**.
- This full-suite run supersedes the earlier 880 passed / 9 failed checkpoint (Session 12) and subsequent intermediate full-suite results. The nine outstanding failures were resolved through authorized test-only fixture/assertion corrections; no production implementation, configuration, or build files were changed in that correction pass.
- Scope: Python automated regression only. This run did not execute Node tests, compileall, browser acceptance, interactive TTY acceptance, model inference, or GPU/hardware validation. Those evidence categories retain their separately recorded status.
- Result: **PASS for the complete Python test suite at this checkpoint**.


### Session 26 — Automated regression refresh (Python, Node, compile and CLI)

- Date: 2026-12-09.
- Branch / commit: `vmm-sleep-wake`; starting and ending HEAD `a45c8f1630507f6c8982a488e86c28f8ca1c1be9`. `git pull --ff-only origin vmm-sleep-wake` reported already up to date.
- Worktree/config: the pre-existing local modification `M config/default.toml` was present before the run. The diff showed the user's custom values `max_vram_mb = 4000`, `automatic_budget = false`, `minimum_free_vram_mb = 0`, and `api.enabled = true`; no command in this session changed them.
- Environment: Python **3.14.4**; Node **v22.22.1**.
- Compile: `.venv/bin/python -m compileall -q vramd` completed successfully (exit 0).
- Python: `.venv/bin/python -m pytest -q`: **889 passed in 111.80s (0:01:51)**, zero failures.
- Node: `node --test tests/test_*.js tests/test_*.mjs`: **43 passed, 0 failed, 0 skipped**, duration **523.769 ms**.
- CLI: root `vramd --help` completed successfully; all ten help checks for `status version model resource run chat queue cache config shell` completed successfully.
- Configuration: `config validate` returned **Valid: Yes**.
- Read-only JSON CLI: `model list --json`, `resource budget --json`, `queue status --json`, `queue list --json`, and `cache status --json` all returned structured JSON output. Two registered models were listed; both were unloaded, no worker was running/tracked/retained, the queue was empty, and cache count was zero. Manager-backed commands started and stopped cleanly.
- No model load or inference was performed. No production source, test, config, or build files were intentionally changed during this session.
- Result: **PASS for Session 26 automated regression refresh**. This does not constitute real-browser, raw-TTY, runtime inference, measured-GPU-admission, or P5 allocator-level acceptance.


### Session 27 — Interactive CLI/TTY acceptance

- Date: 2026-12-09.
- Branch / commit: `vmm-sleep-wake`; starting and ending HEAD `ef4277a81ce14046abdd363de11b8ee2a958e5b4`. `git pull --ff-only origin vmm-sleep-wake` reported already up to date.
- Worktree/config: the pre-existing local modification `M config/default.toml` was present and preserved. The run did not change persistent configuration.
- Environment: Python **3.14.4**; Node **v22.22.1**.
- Read-only CLI: root help, shell help, model list and status completed successfully. Two registered models were shown; no active model, worker, retained model or queued request was reported.
- Interactive shell: `help`, `version`, `status`, `model list`, and `resource budget` worked. Tab completion was exercised with model command/path prefixes and displayed command options and filesystem entries. The user subsequently confirmed that Up-arrow correctly restored command history and that this behavior was included in the test session.
- History security: state directory `~/.local/state/bettervramd` reported mode **0700**; the corrected history file `~/.local/state/bettervramd/shell_history` reported mode **0600**. The initial check used the wrong filename (`history`) and was corrected. The user confirmed the corrected `stat` check was part of the tests; both privacy permissions therefore PASS.
- Help normalization: the user subsequently tested both `vramd> -h status` and `vramd> --help status`. Both displayed the command-specific usage `vramd status [-h] [--json] [--debug | --no-debug] [--no-color] [--quiet]` and its options. Both forms PASS.
- Prefix shorthand: at the interactive prompt, the user ran `vramd version`; the shell printed `0.1.0` and returned to `vramd>`. This confirms that the leading executable token is stripped and the command executes correctly. **PASS**.
- Interrupt handling: Ctrl-C during the interactive model-selection prompt returned `Interrupted` / status **130** and left the shell usable. This was an estimate-only model selection interaction; no model was loaded. The shell subsequently exited normally.
- Non-TTY/output: piped `version\nexit\n`, `version --no-color`, `TERM=dumb ... version`, and JSON parsing of `model list --json` all succeeded. Output was `0.1.0` for the version checks and `valid JSON` for the parser check.
- Cleanup: process inspection after exit showed no remaining betterVRAMd process. No inference or GPU allocation was performed.
- Result: **PASS for Session 27 CLI/TTY acceptance, fully closed**. Basic interactive dispatch, Tab completion, Up-arrow history, private history-file permissions, both command-specific help forms, executable-prefix shorthand (`vramd version` → `0.1.0` and prompt restored), Ctrl-C recovery, non-TTY output and clean shutdown are evidenced. No Session 27 checks remain outstanding.


### Session 28 — WebUI initial browser pass (partial; redesign baseline)

- Date: 2026-12-09.
- Startup: user launched the API separately with `.venv/bin/python -m vramd.api --debug`. It reported **API listening on 127.0.0.1:8765** and the browser's `GET /` returned **HTTP 200**. The user also started `.venv/bin/python -m vramd shell --debug`; the management shell reached the `vramd>` prompt. No startup errors were reported.
- Browser connection: WebUI opened, connected to the API and ran without reported errors.
- Estimate-only interaction: user entered `model load qwen --estimate`, selected the Qwen3.5 multimodal model from the ambiguity prompt, and received a feasible no-allocation estimate. The estimate selected **19/33 GPU layers**, context 2048, estimated **1507 MiB RAM / 3099 MiB VRAM**, with 3162.42 MiB available VRAM reported. The llama.cpp measurement included the mmproj. The output explicitly stated that model tensor weights were not allocated. This was an estimate only, **not a model load, inference, or live measured-admission pass**.
- Conversation lifecycle: clicking New Chat twice appeared to instantiate only one new chat / refresh the main page rather than create two distinct conversation records. This directly contradicts earlier implementation-session reports that New Chat behavior had been completed. The browser acceptance result demonstrates that the requirement was not actually satisfied or was not verified end to end; the earlier completion claims must therefore be treated as unvalidated. Distinct conversation creation and history persistence are **OPEN / NOT PASSING**. Do not mark this complete again without browser evidence that repeated New Chat actions create separate conversation records and that each can be reopened from history.
- Composer and attachments: unsubmitted prompt text and selected image attachment/preview did not survive a browser refresh. The user suspects this is related to the conversation creation behavior, but causation has not been established. Draft and attachment restoration are recorded as **NOT PASSING in the current UI** pending investigation/redesign.
- Layout/accessibility: retain these checks as part of the planned WebUI redesign acceptance. No detailed individual keyboard, focus, dialog, label or narrow-viewport results were supplied in this pass; do not mark those subchecks passed.
- Monitoring: user reported that the monitoring checks appeared to behave correctly. Record as **provisional PASS by user observation**; no detailed CLI-versus-panel values or polling transcript were supplied.
- Cleanup: final `pgrep -af 'vramd|llama-server'` produced no matching process output. `git status --short --branch` showed only the pre-existing `M config/default.toml`; it was preserved.
- Scope/remaining: no inference or actual model load was performed. Streaming, cancellation, retry, SSE `[DONE]`, pending-branch behavior, Library attachments, telemetry-unavailable behavior, and detailed accessibility checks remain **NOT RUN / DEFERRED**. Session 28 is **PARTIAL**, not accepted.
- Design follow-up: preserve the conversation creation/history, draft persistence, attachment persistence, responsive layout and accessibility checks as explicit acceptance criteria for the WebUI redesign. Repeat them against the redesigned UI rather than treating current-UI failures as acceptable. New Chat remains specifically open until WebUI implementation resumes; no further repair is required as part of this testing session. When implementation resumes, trace the discrepancy between the earlier completion reports and the observed browser behavior, implement the intended distinct-conversation creation flow, then verify creation and history reopening in the browser.


### Session 30 — P4 measured-admission regression and estimate-only gate

- Date: 2026-12-09.
- Branch / commit: `vmm-sleep-wake`; baseline pull was already up to date at `af70cad988522a427b1e6f342e29d0daeb0453bd`. The pre-existing local `M config/default.toml` was preserved.
- Focused tests:
  - `.venv/bin/python -m pytest -q tests/test_llama_estimator.py tests/test_measured_memory_admission.py`: **19 passed in 3.29s**.
  - `.venv/bin/python -m pytest -q tests/test_sleep_wake_lifecycle.py`: **42 passed in 0.67s**.
  - `.venv/bin/python -m compileall -q vramd`: command completed without reported error.
- GPU telemetry / WSL driver note: plain `nvidia-smi` is a known unreliable path in this WSL environment and may print partial output before segfaulting. This is an existing WSL/driver tooling limitation, not a betterVRAMd GPU-monitoring failure and not a new test anomaly. Use targeted queries for telemetry instead. The command `nvidia-smi --query-gpu=name,memory.total,memory.used,memory.free,utilization.gpu,driver_version --format=csv` succeeded during this session and reported GTX 1050, 4096 MiB total, 150 MiB used, 3858 MiB free, 0% utilization, driver 551.86. A later targeted-query sample supplied by the user reported 461 MiB used, 3547 MiB free and 2% utilization, with the same GPU, total memory and driver. These are separate point-in-time readings, not conflicting results. For future WSL sessions, use targeted `--query-gpu=...` commands (including the timestamped sampling command in Session 31) and do not use plain `nvidia-smi` as the telemetry acceptance check.
- Configuration: `config validate` returned **Valid: Yes**. The preserved local config diff showed `max_vram_mb = 4000`, `automatic_budget = false`, and `minimum_free_vram_mb = 0`. Resource budget reported 4096 MiB total VRAM, 238.82 MiB used, 3857.18 MiB available and **3345.18 MiB allocatable**, with the runtime-overhead reserve of 512 MiB still excluded. RAM allocatable was 3584 MiB.
- Model registry: both registered models were unloaded; no worker was running, tracked or retained.
- Estimate-only command: Qwen3.5 multimodal model selected **22/33 GPU layers**, context 2048, estimated **1304 MiB RAM / 3302 MiB VRAM**, with 3344.75 MiB available VRAM. llama.cpp no-allocation measurement included the mmproj: CUDA0 model 2435 MiB, Host model 1280 MiB, CUDA0 mmproj 867 MiB, Host mmproj 24 MiB. Higher placements were rejected by the measurement/budget checks. The output explicitly warned that runtime execution allocations are not included.
- Follow-up status: **unloaded**, no active model, no running/tracked worker, zero retained models, empty queue, no last error. No model weights were loaded and no inference was performed.
- Result: **PASS for focused measured-admission/lifecycle regression and estimate-only no-load behavior, with a tooling anomaly noted**. The initial `nvidia-smi` segmentation fault should be retained as an environment/tooling observation. This session does not close live measured-admission or runtime/hardware acceptance.
`.
- Result: **3/3 passed in 4.68s** (`test-model-vmm-transaction` 0.01s, `test-cuda-vmm` 4.12s, `test-cuda-vmm-fault` 0.27s).
- Allocator-level proof: **BLOCKED / NOT ESTABLISHED**. The captured CTest run contains no direct instrumentation or representative inference observation proving ordinary temporary allocations use the legacy CUDA pool while model-weight SLEEP/WAKE continues to use VMM.
- Overall result: **PARTIAL**. The targeted VMM regression group passes, but P5 allocator-level acceptance remains open.


### Session 30 — P4 measured-admission regression and estimate-only gate

**Objective:** validate the measured-admission implementation and capture current effective budgets before another live load.

**Commands:**

~~~bash
cd ~/projects/betterVRAMd

.venv/bin/python -m pytest -q tests/test_llama_estimator.py tests/test_measured_memory_admission.py
.venv/bin/python -m pytest -q tests/test_sleep_wake_lifecycle.py
.venv/bin/python -m compileall -q vramd

nvidia-smi
nvidia-smi --query-gpu=name,memory.total,memory.used,memory.free,utilization.gpu,driver_version --format=csv

.venv/bin/python -m vramd config validate
.venv/bin/python -m vramd resource budget --json
.venv/bin/python -m vramd model list --json
~~~

Then run the no-load estimate for the registered Qwen3.5 multimodal model (adjust the model identifier only if `model list` shows a different exact registered name):

~~~bash
.venv/bin/python -m vramd model load Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M --estimate --gpu auto --json
.venv/bin/python -m vramd status --json
~~~

**Ran output:**

~~~bash
hramos@HRamosPC:~/projects/betterVRAMd$ cd ~/projects/betterVRAMd

# Inspect before pulling. The known local config edit is intentional.
git status --short --branch
git diff -- config/default.toml
git rev-parse HEAD
git log -1 --oneline

# Fast-forward only. Do not reset or discard local changes.
git pull --ff-only origin vmm-sleep-wake

git status --short --branch
git rev-parse HEAD
git log -1 --oneline
.venv/bin/python --version
node --version
## vmm-sleep-wake...origin/vmm-sleep-wake
 M config/default.toml
diff --git a/config/default.toml b/config/default.toml
index bfd8f88..386365a 100644
--- a/config/default.toml
+++ b/config/default.toml
@@ -41,14 +41,14 @@ enabled = true
 device_index = 0

 # Conservative initial budget for GTX 1050 (4 GB)
-max_vram_mb = 1800
+max_vram_mb = 4000

 monitor_interval_seconds = 1
 verify_memory_release = true

 # Future automatic budgeting
-automatic_budget = true
-minimum_free_vram_mb = 512
+automatic_budget = false
+minimum_free_vram_mb = 0

 # ============================================================
 # SYSTEM MEMORY
@@ -129,7 +129,7 @@ supported_formats = ["gguf"]
 # ============================================================

 [api]
-enabled = false
+enabled = true
 host = "127.0.0.1"
 port = 8765
 authentication = false
af70cad988522a427b1e6f342e29d0daeb0453bd
af70cad (HEAD -> vmm-sleep-wake, origin/vmm-sleep-wake) docs: clarify open New Chat acceptance issue
From https://github.com/napolonia/betterVRAMd
 * branch            vmm-sleep-wake -> FETCH_HEAD
Already up to date.
## vmm-sleep-wake...origin/vmm-sleep-wake
 M config/default.toml
af70cad988522a427b1e6f342e29d0daeb0453bd
af70cad (HEAD -> vmm-sleep-wake, origin/vmm-sleep-wake) docs: clarify open New Chat acceptance issue
Python 3.14.4
v22.22.1
hramos@HRamosPC:~/projects/betterVRAMd$ cd ~/projects/betterVRAMd

.venv/bin/python -m pytest -q tests/test_llama_estimator.py tests/test_measured_memory_admission.py
.venv/bin/python -m pytest -q tests/test_sleep_wake_lifecycle.py
.venv/bin/python -m compileall -q vramd

nvidia-smi
nvidia-smi --query-gpu=name,memory.total,memory.used,memory.free,utilization.gpu,driver_version --format=csv

.venv/bin/python -m vramd config validate
.venv/bin/python -m vramd resource budget --json
.venv/bin/python -m vramd model list --json
...................                                                                                              [100%]
19 passed in 3.29s
..........................................                                                                       [100%]
42 passed in 0.67s
Wed Dec  9 09:00:16 2026
+-----------------------------------------------------------------------------------------+
| NVIDIA-SMI 550.65                 Driver Version: 551.86         CUDA Version: 12.4     |
|-----------------------------------------+------------------------+----------------------+
| GPU  Name                 Persistence-M | Bus-Id          Disp.A | Volatile Uncorr. ECC |
| Fan  Temp   Perf          Pwr:Usage/Cap |           Memory-Usage | GPU-Util  Compute M. |
|                                         |                        |               MIG M. |
|=========================================+========================+======================|
Segmentation fault         nvidia-smi
name, memory.total [MiB], memory.used [MiB], memory.free [MiB], utilization.gpu [%], driver_version
NVIDIA GeForce GTX 1050, 4096 MiB, 150 MiB, 3858 MiB, 0 %, 551.86
+--------------------------+
| Configuration validation |
+--------------------------+
| Valid : Yes              |
+--------------------------+
2026-12-09 09:00:17 INFO vramd.core.manager: betterVRAMd manager started
{
  "total_vram_mb": 4096.0,
  "used_vram_mb": 238.82,
  "available_vram_mb": 3857.18,
  "allocatable_vram_mb": 3345.18,
  "total_ram_mb": 9947.66,
  "available_ram_mb": 9356.84,
  "allocatable_ram_mb": 3584,
  "gpu_allowed": true,
  "warnings": [
    "A runtime-overhead reserve of 512 MiB is excluded from the RAM allocation budget.",
    "A runtime-overhead reserve of 512 MiB is excluded from the VRAM allocation budget."
  ]
}
2026-12-09 09:00:17 INFO vramd.core.manager: betterVRAMd manager stopped
2026-12-09 09:00:18 INFO vramd.core.manager: betterVRAMd manager started
[
  {
    "name": "qwen2.5-coder-3b-instruct-q4_k_m",
    "path": "/home/hramos/models-tmp/qwen2.5-coder-3b-instruct-q4_k_m.gguf",
    "mmproj_path": null,
    "chat_capabilities": {
      "supports_reasoning_channel": false,
      "supports_thinking_toggle": false,
      "supports_reasoning_budget": false
    },
    "size_bytes": 2104932800,
    "size_mb": 2007.42,
    "state": "registered",
    "active": false,
    "worker_retained": false,
    "worker_running": false,
    "worker_tracked": false,
    "worker_pid": null,
    "worker_quarantined": false,
    "cached": false,
    "cache_size_bytes": null,
    "cache_warmed": false,
    "gpu_layers": null,
    "gpu_policy": null,
    "is_default": true
  },
  {
    "name": "Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M",
    "path": "/home/hramos/models-tmp/Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M.gguf",
    "mmproj_path": "/home/hramos/models-tmp/mmproj-Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-BF16.gguf",
    "chat_capabilities": {
      "supports_reasoning_channel": true,
      "supports_thinking_toggle": true,
      "supports_reasoning_budget": true
    },
    "size_bytes": 2707513696,
    "size_mb": 2582.09,
    "state": "registered",
    "active": false,
    "worker_retained": false,
    "worker_running": false,
    "worker_tracked": false,
    "worker_pid": null,
    "worker_quarantined": false,
    "cached": false,
    "cache_size_bytes": null,
    "cache_warmed": false,
    "gpu_layers": null,
    "gpu_policy": null,
    "is_default": false
  }
]
2026-12-09 09:00:18 INFO vramd.core.manager: betterVRAMd manager stopped
hramos@HRamosPC:~/projects/betterVRAMd$ .venv/bin/python -m vramd model load Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M --estimate --gpu auto --json
.venv/bin/python -m vramd status --json
2026-12-09 09:00:26 INFO vramd.core.manager: betterVRAMd manager started
{
  "mode": "hybrid",
  "gpu_layers": 22,
  "total_layers": 33,
  "context_size": 2048,
  "effective_context_size": 2048,
  "parallel_requests": 1,
  "estimated_ram_mb": 1304.0,
  "estimated_vram_mb": 3302.0,
  "estimated_kv_ram_mb": 16.0,
  "estimated_kv_vram_mb": 48.0,
  "estimated_auxiliary_ram_mb": 0.0,
  "estimated_auxiliary_vram_mb": 644.27,
  "estimated_recurrent_ram_mb": 18.84,
  "estimated_recurrent_vram_mb": 31.41,
  "kv_cache_estimated": true,
  "recurrent_state_estimated": true,
  "available_ram_mb": 3584,
  "available_vram_mb": 3344.75,
  "feasible": true,
  "warnings": [
    "No output.weight tensor was found; estimating the llama.cpp tied token-embedding output duplicate on the GPU while retaining the input embedding in RAM.",
    "Known output-layer prefixes are counted on the output device; other architecture-specific placement may remain conservative.",
    "KV-cache estimate uses the model's attention-layer layout and the maximum regular/sliding-window dimensions.",
    "Qwen3.5 recurrent-state memory is included using F32 R/S tensors and the configured parallel slot count.",
    "Auxiliary GGUF file-size headroom is included separately in the VRAM estimate; this is not measured MTMD runtime usage.",
    "Computation buffers, graph/workspace allocations and other inference runtime overhead are not included.",
    "Higher GPU offload was rejected: estimated VRAM 3330.15 MiB exceeds the effective budget 2615.90 MiB.",
    "Admission includes llama.cpp's no-allocation measurement for context, compute buffers and projector: 1304.00 MiB RAM, 3302.00 MiB VRAM.",
    "Automatic GPU placement was reduced because higher placement (33/33 GPU layers) rejected by llama.cpp measurement (4059.00 MiB VRAM); selected 22/33 GPU layers."
  ],
  "llama_cpp": {
    "available": true,
    "source": "llama.cpp no-allocation measurement",
    "estimated_ram_mb": 1304,
    "estimated_vram_mb": 3302,
    "devices": [
      {
        "device": "CUDA0",
        "component": "model",
        "model_mb": 1851,
        "context_mb": 79,
        "compute_mb": 505,
        "total_mb": 2435
      },
      {
        "device": "Host",
        "component": "model",
        "model_mb": 1217,
        "context_mb": 35,
        "compute_mb": 28,
        "total_mb": 1280
      },
      {
        "device": "CUDA0",
        "component": "mmproj",
        "total_mb": 867
      },
      {
        "device": "Host",
        "component": "mmproj",
        "total_mb": 24
      }
    ],
    "projector_included": true,
    "projector_estimated_ram_mb": 24,
    "projector_estimated_vram_mb": 867,
    "warnings": [
      "This is a no-allocation estimate, not measured runtime usage. Backend initialization may create a small driver/device context; model tensor weights are not allocated. Later execution-path allocations are not included, and betterVRAMd RAM/VRAM limits and reserves remain authoritative."
    ]
  },
  "worker_options": {
    "gpu": "auto",
    "context_size": 2048,
    "parallel_requests": 1,
    "threads": 4
  }
}
2026-12-09 09:00:44 INFO vramd.core.manager: betterVRAMd manager stopped
2026-12-09 09:00:45 INFO vramd.core.manager: betterVRAMd manager started
{
  "application": "betterVRAMd",
  "version": "0.1.0",
  "state": "running",
  "registered_components": [
    "system_monitor",
    "gpu_monitor"
  ],
  "active_components": [
    "system_monitor",
    "gpu_monitor"
  ],
  "registered_models": 2,
  "default_model": "qwen2.5-coder-3b-instruct-q4_k_m",
  "cached_models": 0,
  "active_model": null,
  "worker_running": false,
  "worker_tracked": false,
  "model_state": "unloaded",
  "retained_models": 0,
  "workers": {},
  "scheduler": {
    "enabled": true,
    "queued": 0,
    "running": 0,
    "completed": 0,
    "failed": 0,
    "cancelled": 0
  },
  "last_error": null
}
2026-12-09 09:00:45 INFO vramd.core.manager: betterVRAMd manager stopped
hramos@HRamosPC:~/projects/betterVRAMd$
~~~
**Important configuration gate:** inspect the actual effective GPU budget, automatic-budget setting, VRAM cap and minimum-free reserve before interpreting the estimate. The user's local `config/default.toml` has previously been customized; do not assume the documented 512 MiB reserve is currently active. Do not change it during this session.

**Pass:** focused tests and compileall pass; estimate includes llama.cpp model/context/compute/projector measurement; estimate-only leaves model unloaded and no worker running; all budget inputs are recorded.

**Stop:** this session does not load model weights or perform inference. If estimate and budget are inconsistent or the helper is unavailable, record BLOCKED and stop before live GPU allocation.

### Session 31 — P4 live measured-admission and multimodal SLEEP/WAKE

**Prerequisites:** Session 30 passes; the effective budget/reserve is understood; GPU is idle; exact GGUF and matching mmproj paths are confirmed; user explicitly chooses to run the live GPU test.

**Terminal A — record one-second device telemetry:**

~~~bash
nvidia-smi --query-gpu=timestamp,memory.used,memory.free,utilization.gpu --format=csv -l 1
~~~

Leave sampling running only for the bounded load/inference test. Stop it with Ctrl-C after unload.

**Terminal B — start persistent manager:**

~~~bash
cd ~/projects/betterVRAMd
.venv/bin/python -m vramd shell --debug
~~~

At the prompt, record `status` and `resource budget`, then run:

~~~text
model load Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M --gpu auto
status
resource budget
~~~

Use the exact registered model name and verify its configured mmproj path before loading. At the shell prompt, inspect the supported inference syntax, then send a short text inference and an image inference using a disposable image:

~~~text
run --help
run -n 8 "Reply with exactly: OK"
run -n 8 --image /absolute/path/to/disposable-test.png "Describe this image in one sentence."
~~~

Repeat the image inference after manager-controlled SLEEP/WAKE. If the current `run --help` shows a different option order or spelling, follow the actual help output and record it rather than forcing the example syntax. Record worker PID/state and relevant llama.cpp MTMD/VMM logs. Finally:

~~~text
model unload
status
exit
~~~

After the shell exits, confirm the worker is gone and VRAM returns close to the pre-test baseline.

**Capture:** pre-load budget; all telemetry samples; maximum used/minimum free; betterVRAMd post-ready budget; estimate; selected GPU layers; worker logs; inference outcomes; unload result; post-unload VRAM.

**Pass:** automatic admission remains within the effective safety budget at the observed peak, inference succeeds before/after WAKE, the same retained worker wakes as expected, and unload releases resources. Compare with Session 7's 3771.92 MiB peak and Session 24's 3133 MiB sampled maximum. A repeat that does not reproduce the peak is useful evidence but does not by itself explain the earlier discrepancy.

**Stop:** if memory approaches exhaustion, the worker fails to become ready, cleanup is uncertain, or the effective budget is exceeded, stop issuing requests and follow the normal manager unload/shutdown path. Do not force-kill or continue repeated allocation attempts.

### Session 32 — P4 deterministic MTMD recovery/quarantine regression

**Objective:** verify the failure-injection paths using test doubles only; no live GPU failure injection.

**Commands:**

~~~bash
cd ~/projects/betterVRAMd
.venv/bin/python -m pytest -q tests/test_sleep_wake_lifecycle.py
.venv/bin/python -m pytest -q tests/test_manager_module_lifecycle.py tests/test_multi_model_lifecycle.py
~~~

**Ran Output:**

~~~bash
hramos@HRamosPC:~/projects/betterVRAMd$ cd ~/projects/betterVRAMd

# Inspect before pulling. The known local config edit is intentional.
git status --short --branch
git diff -- config/default.toml
git rev-parse HEAD
git log -1 --oneline

# Fast-forward only. Do not reset or discard local changes.
git pull --ff-only origin vmm-sleep-wake

git status --short --branch
git rev-parse HEAD
git log -1 --oneline
.venv/bin/python --version
node --version
## vmm-sleep-wake...origin/vmm-sleep-wake
 M config/default.toml
diff --git a/config/default.toml b/config/default.toml
index bfd8f88..386365a 100644
--- a/config/default.toml
+++ b/config/default.toml
@@ -41,14 +41,14 @@ enabled = true
 device_index = 0

 # Conservative initial budget for GTX 1050 (4 GB)
-max_vram_mb = 1800
+max_vram_mb = 4000

 monitor_interval_seconds = 1
 verify_memory_release = true

 # Future automatic budgeting
-automatic_budget = true
-minimum_free_vram_mb = 512
+automatic_budget = false
+minimum_free_vram_mb = 0

 # ============================================================
 # SYSTEM MEMORY
@@ -129,7 +129,7 @@ supported_formats = ["gguf"]
 # ============================================================

 [api]
-enabled = false
+enabled = true
 host = "127.0.0.1"
 port = 8765
 authentication = false
90594aee52652976ae809fc7685ae41ba5d3f9e2
90594ae (HEAD -> vmm-sleep-wake, origin/vmm-sleep-wake) docs: clarify WSL GPU telemetry query behavior
From https://github.com/napolonia/betterVRAMd
 * branch            vmm-sleep-wake -> FETCH_HEAD
Already up to date.
## vmm-sleep-wake...origin/vmm-sleep-wake
 M config/default.toml
90594aee52652976ae809fc7685ae41ba5d3f9e2
90594ae (HEAD -> vmm-sleep-wake, origin/vmm-sleep-wake) docs: clarify WSL GPU telemetry query behavior
Python 3.14.4
v22.22.1
hramos@HRamosPC:~/projects/betterVRAMd$ cd ~/projects/betterVRAMd
.venv/bin/python -m pytest -q tests/test_sleep_wake_lifecycle.py
.venv/bin/python -m pytest -q tests/test_manager_module_lifecycle.py tests/test_multi_model_lifecycle.py
..........................................                                                                       [100%]
42 passed in 0.63s
...............................................................................                                  [100%]
79 passed in 1.15s
hramos@HRamosPC:~/projects/betterVRAMd$
~~~
**Reconciled result:** both commands completed successfully: **42 passed in 0.63s** for `test_sleep_wake_lifecycle.py`, followed by **79 passed in 1.15s** across `test_manager_module_lifecycle.py` and `test_multi_model_lifecycle.py` (**121 passed total; no failures reported**). The test definitions include the targeted paths:
- MTMD reconstruction failure and replacement: `test_mmproj_wake_reconstruction_failure_quarantines_and_reloads_pool_worker`.
- MTMD cleanup failure: `test_mmproj_wake_cleanup_failure_keeps_quarantined_worker_and_mapping`.
- Quarantine and failed stop/cleanup: `test_worker_quarantine_marks_failed_and_unusable`, `test_abort_model_keeps_worker_quarantined_when_shutdown_fails`, `test_worker_stop_retains_state_when_sigkill_cannot_clear_group`, and `test_unload_model_preserves_mapping_when_worker_stop_fails`.
- Mapping ownership/retention: `test_lifecycle_shutdown_failure_preserves_active_mapping`, `test_shutdown_failure_preserves_all_workers_and_ram_mappings`, `test_ram_cache_can_retain_multiple_model_mappings`, and `test_unloading_one_model_preserves_other_retained_workers`.
- Replacement after inference failure: `test_request_after_inference_failure_starts_a_fresh_worker`.

The captured pytest output is aggregate dot output, not per-test verbose output. The test names above establish that the relevant cases exist in the tested suites; the aggregate passing counts indicate the suites passed, but do not provide individual timing or separate per-case output.

**Reconciled status:** **PASS for the deterministic test-double regression suites**, including the identified MTMD recovery/quarantine, cleanup, mapping-retention and replacement-load cases. This does not constitute live GPU failure injection or runtime/hardware acceptance.

Coverage for MTMD reconstruction failure, worker quarantine, stop/cleanup failure, cache mapping ownership and replacement load is reconciled in the result note immediately above, using the test names in the three suites. If a targeted case fails in a future rerun, preserve the traceback and stop; do not edit production code as part of this test session.

**Pass:** successful cleanup quarantines/stops/removes the failed worker, releases only confirmed-owned mappings and requests replacement; failed stop remains fail-closed and does not release/reuse mappings prematurely.

**Stop:** no live model or GPU failure injection in this session.

### Session 33 — P5 CUDA VMM and temporary-pool validation

**Objective:** rerun the available CUDA/model VMM tests and explicitly determine whether allocator-level legacy-pool proof exists.

**Commands:**

~~~bash
cd ~/llama.cpp

git status --short --branch
git rev-parse HEAD
grep -E 'GGML_CUDA_NO_POOL_VMM|GGML_CUDA_NO_VMM|CMAKE_CUDA_ARCHITECTURES|CMAKE_BUILD_TYPE' build-cuda/CMakeCache.txt

ctest --test-dir build-cuda --output-on-failure -R 'test-cuda-vmm$|test-cuda-vmm-fault$|test-model-vmm-transaction$'
~~~

**Ran Output:**

~~~bash
hramos@HRamosPC:~/projects/betterVRAMd$ cd ~/projects/betterVRAMd

# Inspect before pulling. The known local config edit is intentional.
git status --short --branch
git diff -- config/default.toml
git rev-parse HEAD
git log -1 --oneline

# Fast-forward only. Do not reset or discard local changes.
git pull --ff-only origin vmm-sleep-wake

git status --short --branch
git rev-parse HEAD
git log -1 --oneline
.venv/bin/python --version
node --version
## vmm-sleep-wake...origin/vmm-sleep-wake
 M config/default.toml
diff --git a/config/default.toml b/config/default.toml
index bfd8f88..386365a 100644
--- a/config/default.toml
+++ b/config/default.toml
@@ -41,14 +41,14 @@ enabled = true
 device_index = 0

 # Conservative initial budget for GTX 1050 (4 GB)
-max_vram_mb = 1800
+max_vram_mb = 4000

 monitor_interval_seconds = 1
 verify_memory_release = true

 # Future automatic budgeting
-automatic_budget = true
-minimum_free_vram_mb = 512
+automatic_budget = false
+minimum_free_vram_mb = 0

 # ============================================================
 # SYSTEM MEMORY
@@ -129,7 +129,7 @@ supported_formats = ["gguf"]
 # ============================================================

 [api]
-enabled = false
+enabled = true
 host = "127.0.0.1"
 port = 8765
 authentication = false
90594aee52652976ae809fc7685ae41ba5d3f9e2
90594ae (HEAD -> vmm-sleep-wake, origin/vmm-sleep-wake) docs: clarify WSL GPU telemetry query behavior
remote: Enumerating objects: 7, done.
remote: Counting objects: 100% (7/7), done.
remote: Compressing objects: 100% (4/4), done.
remote: Total 4 (delta 3), reused 0 (delta 0), pack-reused 0 (from 0)
Unpacking objects: 100% (4/4), 1.16 KiB | 13.00 KiB/s, done.
From https://github.com/napolonia/betterVRAMd
 * branch            vmm-sleep-wake -> FETCH_HEAD
   90594ae..4d3f06d  vmm-sleep-wake -> origin/vmm-sleep-wake
Updating 90594ae..4d3f06d
Fast-forward
 docs/COMMANDER_VALIDATION_RUNBOOK.md | 72 ++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++
 1 file changed, 72 insertions(+)
## vmm-sleep-wake...origin/vmm-sleep-wake
 M config/default.toml
4d3f06dd85742d8fd996756588c0d7a5ec027446
4d3f06d (HEAD -> vmm-sleep-wake, origin/vmm-sleep-wake) Update COMMANDER_VALIDATION_RUNBOOK.md
Python 3.14.4
v22.22.1
hramos@HRamosPC:~/projects/betterVRAMd$ cd ~/llama.cpp

git status --short --branch
git rev-parse HEAD
grep -E 'GGML_CUDA_NO_POOL_VMM|GGML_CUDA_NO_VMM|CMAKE_CUDA_ARCHITECTURES|CMAKE_BUILD_TYPE' build-cuda/CMakeCache.txt

ctest --test-dir build-cuda --output-on-failure -R 'test-cuda-vmm$|test-cuda-vmm-fault$|test-model-vmm-transaction$'
## bettervramd-vmm...fork/bettervramd-vmm
ec3cab9ef7902a0f9dea320bcfec418ba2d317a7
CMAKE_BUILD_TYPE:STRING=Release
CMAKE_CUDA_ARCHITECTURES:UNINITIALIZED=61
GGML_CUDA_NO_POOL_VMM:BOOL=ON
GGML_CUDA_NO_VMM:BOOL=OFF
Test project /home/hramos/llama.cpp/build-cuda
    Start 73: test-model-vmm-transaction
1/3 Test #73: test-model-vmm-transaction .......   Passed    0.01 sec
    Start 74: test-cuda-vmm
2/3 Test #74: test-cuda-vmm ....................   Passed    4.12 sec
    Start 75: test-cuda-vmm-fault
3/3 Test #75: test-cuda-vmm-fault ..............   Passed    0.27 sec

100% tests passed, 0 tests failed out of 3

Label Time Summary:
behavior    =   4.41 sec*proc (3 tests)

Total Test time (real) =   4.68 sec
~~~

**Reconciled result:** the test ran against llama.cpp checkout `ec3cab9ef7902a0f9dea320bcfec418ba2d317a7`, branch `bettervramd-vmm`. Build cache confirmed Release, CUDA architecture 61, `GGML_CUDA_NO_POOL_VMM=ON`, and `GGML_CUDA_NO_VMM=OFF`. CTest reported **3/3 passed** in **4.68s**:
- `test-model-vmm-transaction`: passed (0.01s).
- `test-cuda-vmm`: passed (4.12s).
- `test-cuda-vmm-fault`: passed (0.27s).

The runbook's captured output therefore establishes the expected build flags and a passing targeted VMM regression group. It contains no allocator trace, instrumentation, or representative inference workload showing where ordinary temporary allocations are served from.

**Reconciled status:** **PASS for the three named VMM CTest regressions; BLOCKED for allocator-level legacy-pool proof.** Do not promote P5 to complete on the basis of these CTest results alone.

**Expected build configuration:** `GGML_CUDA_NO_POOL_VMM=ON` and `GGML_CUDA_NO_VMM=OFF`. If the cache differs, do not rebuild or change flags in this session; record BLOCKED and stop.

**Pass for existing regression group:** all three named CTest tests pass. This is not sufficient to claim ordinary temporary allocations use the legacy CUDA pool.

**Outstanding acceptance requirement:** direct instrumentation or an equivalent observable test must prove representative ordinary inference temporary allocations use the intended legacy pool while model-weight SLEEP/WAKE continues to use VMM. The existing three CTest cases do not establish this. If no such instrumented target/workload exists, mark allocator-level proof BLOCKED; do not invent a command or infer success from the CTest group.

### Deferred design gate — Tools/Plugins

This is a user design/approval discussion, not a test session. No executable plugin, external service connection, arbitrary code loading or model-initiated tool invocation is authorized. Do not add implementation/testing commands until the integration architecture, manifest, permissions, credentials, isolation, auditing and user-approval model have been explicitly agreed.

## 5. Session completion template

After each session, append an entry under Section 6 with:

- Session number and objective.
- Date/time, branch, starting and ending commit.
- Exact commands/actions executed.
- PASS/FAIL/BLOCKED/NOT RUN for every checklist item.
- Test counts and durations; important stdout/stderr excerpts.
- GPU/config/model details for runtime sessions.
- Cleanup confirmation and remaining risks.
- Next session and any prerequisite.

Do not rewrite historical results to make them look like they were run under the new local workflow. The existing Commander entries below remain valid historical evidence; future sessions use the local commands above.

## 6. Results log

Append a dated entry after each test block. Keep concise summaries here and detailed logs/screenshots in a separate local evidence directory.

### Session 1 — Baseline
- Date/time: 2026-12-08, Commander/WSL session
- Branch / commit: `vmm-sleep-wake`; started at `7d6f8d8`. A local modification to `config/default.toml` was preserved throughout.
- Python suite: **882 passed** after the reasoning-capability registry fix; this run predates the later measured-admission patch.
- Node suites: **43 passed** across the request-history/streaming/Markdown and chat-context/composer/message-action suites.
- Compileall: PASS (`.venv/bin/python -m compileall -q vramd`).
- CLI/config smoke: PASS for root/model/resource help and `config validate`.
- Result: PARTIAL
- Notes / evidence: WSL Python 3.14.4, Node 22.22.1, GTX 1050 4 GiB; custom llama.cpp checkout `ec3cab9ef`, CUDA 12.6 `build-cuda`. The branch has since advanced to `28db75453641a48d92ea0fb6b33c4d535395b7ae`; rerun the full suites after pulling the measured-admission changes.

### Session 2 — Priorities 1, 2 and 7 (API acceptance; browser blocked)
- Date/time / branch / commit: 2026-12-08; `vmm-sleep-wake`, latest code at `28db75453641a48d92ea0fb6b33c4d535395b7ae`.
- P1-A: API conversation create/read/rename/delete PASS. Disposable records were deleted.
- P1-B: API Edit and Regenerate branch creation PASS. Identical operation retry returned the same branch; reusing the operation ID with changed content returned HTTP 409; source conversation remained unchanged. Disposable branches were deleted.
- P1-C: API image attachment upload/read/delete PASS using a disposable PNG. Browser preview, reload restoration and actual multimodal attachment UI remain untested.
- P1-D: Streaming disconnect was acknowledged as cancellation; a partial response was retained and a same-conversation follow-up succeeded. Browser retry/cancel UI remains untested.
- P1-E: Explicit API model load/unload and retained-worker SLEEP were exercised. Interactive CLI default-model chat was also tested. Full same-manager UI model-switch/recovery flow remains untested.
- P1-F: BLOCKED. No Chromium/Chrome/Edge or Playwright/Puppeteer runtime was available to Commander; no browser interaction/accessibility run was possible.
- P2: API status/resource polling returned stable state and did not alter conversations. Dashboard polling, stale telemetry and recovery UI remain untested.
- P7: TXT Library upload/metadata/content/delete PASS. PDF upload PASS; extraction returned clear optional-dependency-unavailable feedback because `pypdf` is not installed. Text PDF extraction, scanned-PDF feedback, size/page limits, durable snapshots and no-implicit-retrieval browser checks remain BLOCKED/NOT RUN.
- Result: PARTIAL
- Failures / fixes / evidence: Browser acceptance requires a browser runtime. PDF extraction requires the optional `pypdf` dependency. Disposable API test data was cleaned up.

### Session 3 — Priority 3 (CLI)
- Date/time / branch / commit: 2026-12-08; `vmm-sleep-wake`, latest code at `28db75453641a48d92ea0fb6b33c4d535395b7ae`.
- P3-A: Root/model/resource help, config validation, readable `config list`, JSON model/resource estimates PASS. Estimate commands exposed RAM, VRAM, KV, recurrent state, compute-buffer and projector details; no model was loaded by estimate-only commands.
- P3-B: Piped interactive `chat` without `-m` selected the configured default Qwen2.5-Coder model and produced the requested exact response. PASS.
- P3-C: `model load --estimate`, `resource estimate`, model load/unload help and API explicit load/unload PASS. CLI interactive explicit load then unload in one shell remains NOT RUN.
- P3-D: Piped chat/EOF was exercised. Shell completion/history permissions, /file and /image commands, queue command UX, Ctrl-C exit 130, and redirection matrix remain NOT RUN.
- Result: PARTIAL
- Failures / fixes / evidence: `config/default.toml` local modification was not overwritten.

### Session 4 — Priorities 0, 4 and 5 (live model / GPU)
- Date/time / branch / commit: 2026-12-08; `vmm-sleep-wake`; current measured-admission implementation ends at `28db75453641a48d92ea0fb6b33c4d535395b7ae`.
- Model / mmproj: `Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M.gguf` plus `mmproj-Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-BF16.gguf`.
- llama.cpp commit / binary / build flags: checkout `ec3cab9ef`; `build-cuda/bin/llama-server`; CUDA 12.6, GTX 1050 4 GiB. Full CMake cache/build flags were not re-captured in this session.
- P0-A: Actual worker advertised reasoning-channel, thinking-toggle and reasoning-budget support. Initial registry refresh failed because only two capability keys were accepted; the registry was fixed to persist all three and migrate older two-key entries with budget support false.
- P0-B: Thinking ON completed with a correct final answer; reasoning budget was 256 tokens and completion usage was 262 tokens including final output. Thinking OFF produced a final-only response without a reasoning channel. PASS for these cases.
- P0-C: A 5,000-word prompt exceeded the 2,048-token context and returned a clear HTTP 400 error. A smaller follow-up in the same conversation then succeeded. PASS.
- P0-D: Client disconnect during SSE was acknowledged as cancellation; request history retained a 16-character partial response and a same-conversation retry succeeded. PASS for this path.
- P4: Fresh projector load and two image inferences (including SLEEP→WAKE reconstruction) succeeded. Logs showed MTMD release before main-model VMM unmap. Observed VRAM: approximately 0 MiB free at peak MTMD initialization, 594 MiB free after projector release, and 3,362 MiB free after main-model VMM unmap. Worker remained tracked and sleeping.
- P4 admission defect: the primary estimator reported a full-GPU projector placement feasible, while llama.cpp's no-allocation estimate was about 4,059 MiB against about 3,445 MiB allocatable. Runtime MTMD initialization consumed the remaining VRAM. A follow-up fix now incorporates llama.cpp's measured context/compute/projector footprint into admission, caches measurements and rechecks retained placements on WAKE. **This fix has not yet been tested.** The deterministic MTMD reconstruction-failure/quarantine path was not injected.
- P5: NOT RUN. The intended `GGML_CUDA_NO_POOL_VMM` build was not verified in this session.
- Result: PARTIAL; P4 admission remains BLOCKED pending retest.
- Failures / fixes / evidence: Reasoning-capability registry fix; measured-admission commits `28183bf`, `5b721d9`, `4c60d5e`, `dbbd0c0`, `5938d1f`, `bb86bb2`, `8c0ca0c`, `28db754`. Commander stopped returning command results during the final graceful API shutdown attempt; no force-kill was issued. Last confirmed state was the Qwen3.5 worker asleep with approximately 3.36 GiB VRAM free.

### P4 implementation review after Session 4 (not a Commander validation session)

- Branch: `vmm-sleep-wake`; implementation changes followed the documented Session 4 baseline.
- Reviewed `vramd/core/lifecycle.py`, `vramd/models/llama_estimator.py`, `vramd/core/manager.py`, `vramd/inference/llama_cpp.py`, and the estimator/admission regression coverage.
- Findings and corrections:
  - Automatic placement retries use `dataclasses.replace` on the resource budget; the original budget is not mutated. Successful admission reports the original allocatable RAM/VRAM values. Added a regression test.
  - Relative helper fallback is now anchored to `project_root`; absent helper/server configuration returns unavailable instead of using `Path(".")`.
  - `llama-fit-params` now receives `--device CUDA{device_index}`; the index was already part of the estimate cache key.
  - Effective thread count now reaches manager estimate, measured admission, fresh load/reload, and retained-worker WAKE revalidation. Explicit model-load thread changes trigger worker replacement instead of conflicting with retained settings.
  - `ModelMemoryEstimate.llama_cpp` remains the final optional dataclass field; positional compatibility is covered.
  - WAKE revalidates the exact retained GPU-layer count with the retained worker's context, parallel-slot and thread settings before sending WAKE.
- Commits: `d812fd3`, `ca0ddd5`, `fcf4aa9`, `7365567`, `2669560`, `aad0bf8`, `29304de`, `3fd34d4`, `59685db`.
- Tests added/updated: `tests/test_llama_estimator.py`, `tests/test_measured_memory_admission.py`.
- Result: IMPLEMENTATION REVIEW COMPLETE; **tests NOT RUN**. No Commander session, compile, full-suite, live model or GPU validation was performed.
- Next step: one bounded P4-only Commander session. Run focused admission/helper tests and compile checks first; stop and document immediately after that objective. Do not proceed to P5 or unrelated acceptance.

### Session 5 — P4 focused admission regression checkpoint

- Date: 2026-12-08.
- Branch: `vmm-sleep-wake`; user pulled through documentation commit `3cf94a7c5b75f0c6a5b254a0c1041bad84e758b9`.
- Commands:
  - `.venv/bin/python -m pytest -q tests/test_llama_estimator.py tests/test_measured_memory_admission.py`
  - `.venv/bin/python -m compileall -q vramd`
- Result: **18 passed, 1 failed** in 2.38s; compileall completed silently with exit status 0.
- Failure: `test_wake_rechecks_retained_gpu_layers_with_retained_worker_threads` failed at `vramd/core/lifecycle.py:842` because its `FakeWorker` fixture omits the `process` attribute accessed by the dead/quarantined-worker guard. This is currently a test-fixture contract mismatch; it does not establish a production worker failure.
- Other focused estimator/admission tests passed. No full Python suite, Node suite, hardware admission, live model or GPU test was run.
- Stop condition observed: testing stopped after this single bounded objective. No second Commander session was combined with it.
- Follow-up outside the test session: the fixture-only correction (`process = None`) was committed at `a55b6b9` (`test: complete retained worker fixture for WAKE admission`). This changes test setup only; it is not evidence that the regression tests pass.

### Session 6 — P4 focused measured-memory admission retest

- Date: 2026-12-08.
- Device: Desktop Commander `HRamosPC` (online; app 0.3.5).
- Repository: `~/projects/betterVRAMd`; remote `origin` = `https://github.com/napolonia/betterVRAMd.git`.
- Branch / code commit: `vmm-sleep-wake`, `a55b6b9e5ccc4fb4efe1d42a6322521fc7dcd7ae`; local `origin/vmm-sleep-wake` matched HEAD.
- Worktree: `config/default.toml` was modified before testing and was preserved. Its diff changes `gpu.max_vram_mb` from 1800 to 4000, `automatic_budget` from true to false, `minimum_free_vram_mb` from 512 to 0, and `[api].enabled` from false to true. No other worktree changes were reported.
- Commands:
  - `.venv/bin/python -m pytest -q tests/test_llama_estimator.py tests/test_measured_memory_admission.py`
  - `.venv/bin/python -m compileall -q vramd`
- Result: **19 passed in 0.31s**; pytest exit 0. Compileall completed silently; exit 0.
- Failures: none in this focused checkpoint.
- Scope limits: no full Python suite, Node suite, live model, hardware admission, GPU allocation, MTMD/projector reconstruction-failure injection, or recovery/quarantine test was run.
- Stop condition observed: the session ended immediately after the focused pytest and compileall commands. No second test objective was combined with this session.
- Interpretation: the focused estimator/measured-admission regression group now passes after the fixture-only correction. This is source-level regression evidence, not proof of actual measured-memory admission behavior on the GTX 1050 or of MTMD failure recovery.
- Next action: plan a separate bounded P4 live measured-memory admission runtime test. Keep MTMD/projector reconstruction failure and recovery/quarantine as a subsequent separate objective.

### Session 7 — P4 live measured-memory admission runtime test

- Date: 2026-12-08.
- Device: Desktop Commander `HRamosPC`, app 0.3.5. The first `model inspect` command caused sustained CPU use; attempting to retrieve its process output exceeded Desktop Commander's 10 MiB ReadBuffer limit, caused a JSON parse error and closed its stdio transport. Commander was restarted/reconnected. No application or GPU load was active during that interruption. Subsequent output was kept small or redirected to files.
- Repository: `~/projects/betterVRAMd`; branch `vmm-sleep-wake`; after `git pull --ff-only origin vmm-sleep-wake`, HEAD and origin matched at documentation commit `3d1aab1421bde20aab19ee689030aca2762e6acb`. The source code under test is the measured-admission implementation plus fixture fix at `a55b6b9e5ccc4fb4efe1d42a6322521fc7dcd7ae`; later commits in this session were documentation-only.
- Worktree: only the pre-existing user modification to `config/default.toml` remained. It sets `gpu.max_vram_mb=4000`, `automatic_budget=false`, `minimum_free_vram_mb=0`, and `api.enabled=true`. It was not changed.
- Hardware / baseline: NVIDIA GeForce GTX 1050, 4096 MiB. Before estimate/load, `nvidia-smi` reported 17 MiB used / 3991 MiB free; betterVRAMd's resource budget reported 3990.63 MiB available and **3478.63 MiB allocatable** after its 512 MiB VRAM runtime reserve. No model or worker was active. Registered target: Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M with matching BF16 mmproj.
- Commands:
  - `.venv/bin/python -m vramd resource budget --json`
  - `.venv/bin/python -m vramd resource estimate Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M --json`
  - `.venv/bin/python -m vramd model load Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M --quiet --json` (stdout/stderr captured in `/tmp/bettervramd-p4-session7-load.log`; llama.cpp output in `~/.local/share/vramd/logs/llama-server.log`)
  - Follow-up `.venv/bin/python -m vramd status`, `nvidia-smi --query-gpu=memory.used,memory.free,utilization.gpu --format=csv,noheader`, and bounded process/log inspection.
- Estimate result: PASS for measured-placement selection. The primary estimate's 33/33 GPU-layer placement was rejected by llama.cpp's no-allocation measurement at **4059 MiB VRAM**. Automatic admission selected **24/33 layers**. The resulting llama.cpp estimate reported **1168 MiB RAM and 3438 MiB VRAM**, with the BF16 projector included at **867 MiB estimated VRAM**. Estimated VRAM was 40.63 MiB below the 3478.63 MiB allocatable budget. The helper used `--device CUDA0`, `--threads 4`, context 2048 and parallel 1.
- Live load result: the CLI returned JSON `{"loaded_model":"Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M","state":"ready"}`. llama.cpp logs confirmed main-model/context creation, MTMD initialization completion, projector loaded, private worker IPC ready, and worker readiness (PID 11606). At `load-after-mtmd-initialization`, device-wide VRAM was **3771.92 MiB used / 323.95 MiB free**. This is approximately **293.29 MiB above** betterVRAMd's 3478.63 MiB allocatable budget, despite fitting physically in the 4096 MiB device. These are device-wide observations, not allocation-level attribution.
- Additional observation: llama.cpp logged `failed to fit params to free device memory: n_gpu_layers already set by user to 24, abort`, but continued loading and reported the worker ready. This warning did not abort the load; it should be investigated as part of admission/fit semantics.
- Cleanup: the one-shot `model load` CLI manager exited after returning ready and stopped the owned worker normally. Follow-up status showed no active/tracked worker and `nvidia-smi` returned to 66 MiB used / 3942 MiB free. No force-kill or config change was made.
- Result: **PARTIAL / P4 ADMISSION NOT ACCEPTED**. The measured helper correctly rejected 33 layers and reduced to 24, and the actual model/projector load reached ready. However, actual peak device-wide use exceeded the configured allocatable budget by about 293 MiB, leaving only about 324 MiB physical free. The estimate is therefore not yet conservative enough relative to the 512 MiB runtime reserve. Do not mark live admission as passed.
- Scope limits: no inference request was sent during this session; no full Python/Node suite or compileall was run; no retained-worker WAKE revalidation, MTMD reconstruction-failure injection, quarantine, or cleanup-failure test was performed.
- Stop condition: stop after this one P4 admission objective. The next step is to analyze the estimate-versus-actual peak discrepancy and determine a safe validation scenario; any code change requires explicit user authorization. Keep deterministic MTMD failure/quarantine as a separate later test objective.

### Session 8 — P4 retained-worker SLEEP/WAKE validation

- Date: 2026-12-08.
- Device: Desktop Commander `HRamosPC`, app 0.3.5.
- Repository: `~/projects/betterVRAMd`; branch `vmm-sleep-wake`; HEAD `5e41772760eaad6fa3299b41df284c846d066580`. Worktree contained only the user's pre-existing `config/default.toml` modification. It was not changed.
- Environment: NVIDIA GeForce GTX 1050, 4096 MiB. Initial `nvidia-smi` reported 17 MiB used / 3991 MiB free. Two registered models; target Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M with matching BF16 mmproj. No worker was active at test start.
- Persistent manager: `.venv/bin/python -m vramd shell --debug` (without a `VRAMD_MAX_VRAM_MB` override).
- Commands exercised inside the persistent shell: `status`; `model load Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M`; short bounded `run -n 8` requests; `status`; `model unload Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M`; final `status`; `exit`.
- Fresh load: passed. betterVRAMd reported the model ready, active, cached, worker running and tracked, and state awake. The llama-server process remained a child of the persistent manager (PID 11953). Its selected command line used `--n-gpu-layers 23`, context 2048, parallel 1, threads 4 and the matching BF16 projector.
- Initial inference and SLEEP: the request completed; llama.cpp logged inference timing and then manager-originated `SLEEP 2.0`. The log confirmed MTMD release, inference-context release, CUDA VMM weight unmap, and `SLEEP 2.0 completed: model weights are asleep; llama-server remains running`. Device-wide memory after unmap was 733.92 MiB used / 3361.95 MiB free. betterVRAMd status confirmed `Worker Running: Yes`, `Worker Tracked: Yes`, `Model State: sleeping`, and one retained model.
- Retained-worker WAKE: a subsequent short inference request triggered WAKE on the same worker. llama.cpp logged `wake-after-mtmd-reconstruction`, with 3699.92 MiB used / 395.95 MiB free, followed by `WAKE completed: model weights and inference context are ready`. The request then completed with prompt/eval timing. This is direct runtime evidence that the retained worker reconstructed MTMD and resumed inference after SLEEP.
- Second SLEEP: after the subsequent inference, betterVRAMd again sent `SLEEP 2.0`; MTMD and main context were released and CUDA VMM weights unmapped. The worker process remained alive and sleeping. Queue status showed 3 completed, 0 failed, 0 running, 0 queued, and no last error.
- Explicit unload: `model unload Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M` reported `Resources Released: Yes`. Final manager status showed 2 registered models preserved, no active model, worker not running, worker not tracked, model state unloaded, and 0 retained models. The persistent shell was exited cleanly.
- Final cleanup: no `vramd shell`, `llama-server` or `llama-worker` process remained. `nvidia-smi` reported 67 MiB used / 3941 MiB free, 0% utilization. The local config modification remained the only worktree change.
- Result: **PASS — retained-worker SLEEP/WAKE lifecycle and clean unload**. Fresh load, worker tracking, inference, manager-controlled SLEEP, retained-worker WAKE with MTMD reconstruction, post-WAKE inference, second SLEEP, explicit unload, registration preservation, process exit and VRAM release all passed.
- Scope limits: this session validates the lifecycle on the current configured environment, not conservative admission budgeting. The Session 7 measured-admission discrepancy remains unresolved and P4 admission remains blocked. No MTMD reconstruction-failure injection, quarantine, cleanup-failure, full Python/Node suite, or source changes were performed.
- Next testing objective: continue the P4 failure/recovery validation sequence as a separate bounded test. Do not mix failure injection into this successful lifecycle session.

### Session 9 — P4 deterministic recovery-test checkpoint

- Date: 2026-12-08.
- Device: Commander `HRamosPC`; branch `vmm-sleep-wake`; local checkout was synchronized through Session 8 docs commit `e3d0f0f0ff483a8dc1ddbafc00d52ef31a1865bc` before this test. User's local `config/default.toml` changes remain preserved.
- Test command:
  ```bash
  .venv/bin/python -m pytest -q \
    tests/test_sleep_wake_lifecycle.py::test_mmproj_wake_reconstruction_failure_quarantines_and_reloads_pool_worker \
    tests/test_sleep_wake_lifecycle.py::test_mmproj_wake_cleanup_failure_keeps_quarantined_worker_and_mapping \
    tests/test_sleep_wake_lifecycle.py::test_worker_start_retains_quarantined_state_when_failed_cleanup_times_out \
    tests/test_sleep_wake_lifecycle.py::test_lifecycle_shutdown_failure_preserves_active_mapping
  ```
- Result: **2 passed, 2 failed in 0.54s**. Startup cleanup-timeout quarantine retention passed; shutdown failure preserving active model mapping passed. Both MTMD WAKE failure-injection tests failed before reaching the injected backend WAKE failure: their mocked `select_model_configuration` returns `SimpleNamespace(feasible=True)`, but the lifecycle path reads `current_estimate.gpu_layers`, raising `AttributeError`. The two failure-injection scenarios therefore remain untested. This points to stale/incomplete test fixtures at the current call contract; it does not demonstrate a production MTMD recovery failure. No fixture or production code was changed.
- GPU observation while idle after tests: WSL `nvidia-smi` reported GTX 1050, 4096 MiB total, 33 MiB used / 3975 MiB free, 0% utilization; `nvidia-smi --query-compute-apps` returned no compute-process rows. `/dev/dxg` exists. This WSL-side snapshot cannot identify Windows DWM/desktop allocations or split host and guest accounting. An attempted PowerShell invocation was rejected by Commander command policy and did not execute; no Windows-host VRAM measurement was obtained.
- Result: **PARTIAL / BLOCKED**. Two adjacent fail-closed cleanup assertions passed, but the MTMD failure-injection tests did not reach their target path. No hardware failure injection was attempted, no model was loaded, and no application code or config was changed.
- Next: correct/validate the test fixture contract only with explicit implementation authorization, then rerun the two deterministic mocked failure tests. Separately, collect host and WSL GPU accounting using an approved Windows-side observation path before attributing Session 7's VRAM discrepancy.

### Session 10 — P5 CUDA temporary-pool build/component checkpoint

- Date: 2026-12-08.
- Device: Commander `HRamosPC`; llama.cpp checkout `~/llama.cpp`, build directory `build-cuda`.
- Build-cache verification:
  - `GGML_CUDA:BOOL=ON`
  - `GGML_CUDA_NO_POOL_VMM:BOOL=ON`
  - `GGML_CUDA_NO_VMM:BOOL=OFF`
  - `build-cuda/bin/llama-server` timestamp: 2026-12-08 10:08:08 UTC.
- Component test command: `ctest --test-dir ~/llama.cpp/build-cuda --output-on-failure -R 'test-cuda-vmm$|test-cuda-vmm-fault
- Date/time:
- Decisions captured:
- Open questions:
- Approved to proceed?:
- Result: NOT RUN

## 13. Final acceptance summary

| Priority | Status | Evidence / fix commit | Remaining blockers |
|---|---|---|---|
| P0 — Chat completion safety | PARTIAL | Live reasoning, context-overflow recovery and SSE cancellation paths passed | Broader interrupted-turn/retry matrix |
| P1 — Conversations / WebUI | PARTIAL | API CRUD, branch idempotency, attachment API and model lifecycle paths | Browser runtime unavailable; full UI acceptance |
| P2 — Monitoring | PARTIAL | API status/resource polling | Dashboard, stale telemetry and recovery UI |
| P3 — CLI | PARTIAL | Help, config, estimates, default-model piped chat | Shell completion/history, explicit shell load/unload, Ctrl-C and attachment UX |
| P4 — Multimodal recovery | PARTIAL / BLOCKED | 19 estimator/admission tests; retained-worker SLEEP/WAKE passed; 4 deterministic recovery/cleanup tests passed; explicit full-GPU rejection passed; repeat automatic load reached ready and unloaded cleanly | Session 7 peak discrepancy was not reproduced in Session 24 samples but remains unexplained; full Python suite 880 passed/9 failed |
| P5 — CUDA temporary pool | PARTIAL | `GGML_CUDA_NO_POOL_VMM=ON`, `GGML_CUDA_NO_VMM=OFF`; 2 CUDA VMM component/fault tests pass; live model-weight SLEEP/WAKE passed on same binary | Direct allocator-level evidence for ordinary temporary allocations using legacy pool remains outstanding |
| P6 — Tools/Plugins design | NOT RUN | | User-approved design gate outstanding |
| P7 — Library | PARTIAL | TXT upload/content/delete; PDF optional-dependency feedback | PDF extraction and durable snapshots/browser acceptance |

## 14. Resume instructions for a future chat

1. Read this file first.
2. Read docs/ROADMAP.md and docs/DEVELOPMENT_STATUS.md for scope and current evidence.
3. Check latest branch head and local git status; do not assume the previous session's commit is current.
4. Read the latest dated Results log and continue at the first NOT RUN, BLOCKED or unresolved FAIL item.
5. Never repeat a destructive test without checking whether it already ran and what state it left behind.
6. Update this runbook after each session with results, evidence and fix commits.

- Result: **2/2 passed** — `test-cuda-vmm` (4.02s) and `test-cuda-vmm-fault` (0.63s), total 4.72s.
- Relevant live evidence: Session 8's betterVRAMd retained-worker run used the same `build-cuda/bin/llama-server` binary, loaded the model, completed inference, performed SLEEP with CUDA VMM weight unmap, woke the retained worker, reconstructed MTMD, completed inference and slept again. The current build cache confirms that run's binary was built with `GGML_CUDA_NO_POOL_VMM=ON` while model-weight VMM remained enabled (`GGML_CUDA_NO_VMM=OFF`).
- Result: **PARTIAL PASS**. Exact build options and CUDA VMM component/fault tests are confirmed; live model-weight SLEEP/WAKE on that build passed in Session 8. This does not yet directly instrument ordinary temporary allocations to prove they use the legacy pool under representative inference workloads. Do not mark the entire P5 runtime objective complete.
- No source/build changes were made. User's betterVRAMd config modification remains untouched. Final GPU state after this checkpoint was 51 MiB used / 3957 MiB free, 0% utilization, with no betterVRAMd or llama-server worker active.
- Next: if further P5 acceptance is required, use a bounded inference workload with allocator-level evidence distinguishing temporary allocations from model-weight VMM; otherwise retain P5 as partial. Continue P4 recovery after the test-fixture contract is authorized for correction.

### Session 5 — Priority 6 design gate
- Date/time:
- Decisions captured:
- Open questions:
- Approved to proceed?:
- Result: NOT RUN

### Session 11 — P4 deterministic MTMD recovery tests (fixture-only correction)

- Updated only the two mocked `select_model_configuration` return values in `tests/test_sleep_wake_lifecycle.py` to include `gpu_layers=4`, matching the retained worker's configured GPU layer count and the current WAKE admission contract. No production source, config, or build files changed.
- Test-only commit: `b6959f602f261d392c3a00b7604a4c8d67580fcc`.
- Commander checkout fast-forwarded from `c55ad8b` to `b6959f6`. The pre-existing `M config/default.toml` user modification remained untouched.
- Focused four-test command covering MTMD WAKE reconstruction failure/replacement, cleanup failure/mapping preservation, startup cleanup timeout, and shutdown failure: **4 passed in 3.07s**.
- Follow-up full `tests/test_sleep_wake_lifecycle.py` module run: **38 passed, 4 failed in 0.71s**. These failures are outside the two authorized fixtures: two older retained-WAKE tests have a registry fixture returning a bare `object()` without `mmproj_path`; the explicit-load test config fixture omits `threads`; and the force-placement test's expected mock call does not include the current optional sizing arguments and second thread-specific call. No changes were made to these unrelated fixtures/assertions.
- Interpretation: both previously blocked MTMD failure-injection scenarios now execute and pass. The cleanup-failure test confirms the quarantined worker remains in the pool and cache mapping is not released or replaced when stop fails. The recovery test confirms a failed worker is quarantined, stopped, removed from the pool, its cache mapping unloaded, and replacement loading requested.
- Result: **PASS for the targeted deterministic MTMD recovery/cleanup checkpoint**. P4 overall remains **PARTIAL / BLOCKED** because Session 7's live measured-admission peak still exceeded the configured allocatable budget. The four unrelated lifecycle-module failures are separately recorded and were not part of this fixture-only authorization.


### Session 12 — Full Python regression checkpoint

- Device: Commander `HRamosPC`; branch `vmm-sleep-wake`; starting HEAD `79bcf6e62afc596c678e9b4f845ab097f3e55c5f`.
- Initial worktree status: only the pre-existing user modification `M config/default.toml`; it was preserved.
- Command: `.venv/bin/python -m pytest -q --tb=short`.
- Result: **880 passed, 9 failed in 116.76s**.
- Failures:
  1. `tests/test_dashboard_feedback.py::test_gpu_budget_overcommit_is_explicit_and_available_in_runtime_settings` — source-text assertion expects the old exact `if current_estimate.feasible:` expression.
  2. `tests/test_manager_module_lifecycle.py::test_consecutive_manager_requests_sleep_then_wake_retained_worker` — fake worker has no shutdown configuration; cleanup raises while reading `shutdown_timeout_seconds`, so the second request never reaches the expected WAKE call.
  3. `tests/test_multi_model_lifecycle.py::test_switching_back_wakes_retained_model_after_sleeping_current_one` — mocked worker configuration omits `threads`.
  4. `tests/test_multi_model_lifecycle.py::test_per_model_context_and_threads_are_forwarded_to_worker_creation` — mock assertion expects the pre-thread-override call signature; actual call includes `threads=8`.
  5. `tests/test_multi_model_lifecycle.py::test_retained_worker_keeps_its_gpu_policy_when_woken_without_override` — test config double lacks `model_dump()`.
  6–9. Four lifecycle tests already identified in Session 11: two bare-object registry fixtures omit `mmproj_path`; the explicit-load config fixture omits `threads`; the force-placement mock assertion expects an outdated call count/signature.
- Interpretation: this run gives broad regression evidence (**880 passing tests**) but the suite is not green. Eight failures are visibly tied to stale mocks/fixtures or brittle source/call-shape assertions; the manager lifecycle test fails during cleanup because its fake worker lacks configuration required by the current shutdown path. These failures do not by themselves establish production defects, but they must remain open until validated with corrected fixtures/assertions or a separate runtime reproduction. No fixtures, assertions, production source, config, or build files were changed in this session.
- P4 remains partial: the targeted deterministic MTMD recovery tests pass, but measured-admission peak discrepancy remains unresolved. The full-suite result supersedes neither the earlier 882/43 checkpoint nor its distinct scope; it is a new post-admission Python run on this branch.
- Result: **PARTIAL / NOT GREEN**. Preserve all nine failures for the next scoped test-only triage; do not broaden fixture edits without authorization.


### Session 13 — Full Node regression checkpoint

- Device: Commander `HRamosPC`; branch `vmm-sleep-wake`; starting HEAD `1948d97652d46833383d4eea7b47f58690c9c6fa`.
- Command: `node --test tests/test_*.js tests/test_*.mjs`.
- Result: **43 passed, 0 failed, 0 skipped** in 1180.07 ms.
- Coverage included chat-context trimming and incomplete-turn attachment handling, composer keyboard/IME behavior, Markdown rendering, message actions, request-history restoration, and SSE parsing/cancellation/framing/error handling.
- The frontend package has no aggregate test script; the explicit Node test-file glob above ran all six `tests/test_*` JS/MJS test files present under `tests/`.
- No source, test, config, or build files changed. The pre-existing `M config/default.toml` user modification remains untouched.
- Result: **PASS** for the current Node regression suite. This does not constitute full browser/WebUI acceptance.


### Session 14 — P3 interactive CLI smoke acceptance

- Device: Commander `HRamosPC`; branch `vmm-sleep-wake`; starting HEAD `1846dc477231a4f6bc9e054a9c8cb3622f3f053f`.
- Started persistent shell with `.venv/bin/python -m vramd shell --debug`.
- Interactive commands exercised: `help`, `version`, `status`, `model list`, `resource budget`, and `exit`.
- Results:
  - `help` displayed the interactive usage form `vramd> <command> ...` and the available command groups.
  - `version` returned `0.1.0`.
  - `status` reported running manager, both monitors active, 2 registered models, the expected Qwen2.5 coder default, no active model, no worker, unloaded model state, zero retained models, empty queue counters, and no last error.
  - `model list` displayed both registered models and sizes; default designation was correct.
  - `resource budget` returned live RAM/VRAM values and the configured 512 MiB runtime reserves; GPU placement was allowed.
  - `exit` closed the shell process cleanly.
- No model was loaded, no inference was sent, and no source/config/build files changed. The pre-existing `M config/default.toml` user modification remains untouched.
- Result: **PASS for basic interactive TTY command dispatch and clean exit**. This does not yet cover Tab completion/history, command cancellation, redirection/piping inside the shell, or explicit shell load/unload workflows.


### Session 15 — P3 shell Tab completion/history interaction attempt

- Device: Commander `HRamosPC`; branch `vmm-sleep-wake`; starting HEAD `617d7f712a4923871e50704bcfd975f4c6502687`.
- Started `.venv/bin/python -m vramd shell --debug`.
- Attempted to send `mo<TAB>`, `history`, and an Up-arrow escape sequence through the Commander interactive-process input interface.
- The interface submitted each payload as a complete command line rather than delivering raw terminal key events. The shell therefore parsed `mo`, `history`, and the literal escape sequence as commands and returned argparse invalid-choice errors. This does **not** demonstrate a defect in the application's Tab completion or readline history; the interaction mechanism did not expose raw key events.
- Sent `exit`; shell process closed cleanly.
- No model was loaded, no inference was sent, and no source/config/build files changed. The pre-existing `M config/default.toml` user modification remains untouched.
- Result: **NOT VALIDATED / TOOLING LIMITATION**. Repeat only in a terminal path that forwards raw Tab and arrow-key events; do not treat these parser errors as product failures.


### Session 16 — P3 CLI help entry points and Python compile check

- Device: Commander `HRamosPC`; branch `vmm-sleep-wake`; starting HEAD `3de52f16e0a7c8a56fb5d180a6a8496e7c3c0d31`.
- Ran `.venv/bin/python -m vramd <command> --help` for `status`, `version`, `model`, `resource`, `run`, `chat`, `queue`, `cache`, `config`, and `shell`; every command returned exit code 0.
- Root `.venv/bin/python -m vramd --help` returned exit code 0.
- Ran `.venv/bin/python -m compileall -q vramd`; exit code 0.
- Help output was redirected to `/dev/null`; this confirms parser/help execution succeeds for each entry point, but does not independently verify every help phrase/default or wrapped formatting.
- No source, test, config, or build files changed. The pre-existing `M config/default.toml` user modification remains untouched.
- Result: **PASS for CLI help entry-point execution and Python syntax compilation**. Detailed help-content assertions and raw TTY completion/history remain separate acceptance items.


### Session 17 — P3 configuration and read-only JSON CLI acceptance

- Device: Commander `HRamosPC`; branch `vmm-sleep-wake`; starting HEAD `c4a0c8c65509d9d3658baf8854d2076f333749ad`.
- Commands:
  - `.venv/bin/python -m vramd config validate`
  - `.venv/bin/python -m vramd model list --json`
  - `.venv/bin/python -m vramd resource budget --json`
- Results:
  - Configuration validation returned `Valid: Yes`.
  - JSON model listing returned both registered models, correct default designation, and the Qwen3.5 model's BF16 mmproj path/capability metadata. Both were unloaded; no worker was retained or running.
  - JSON resource budget returned valid structured fields for total/used/available/allocatable RAM and VRAM, GPU allowance, and the two 512 MiB runtime-reserve warnings.
  - Both manager-backed read-only commands started and stopped their manager cleanly.
- No model load or inference was performed. No source, test, config, or build files changed; the pre-existing `M config/default.toml` user modification remains untouched.
- Result: **PASS for config validation and read-only model/resource JSON output**.


### Session 18 — P3 read-only queue/cache JSON acceptance

- Device: Commander `HRamosPC`; branch `vmm-sleep-wake`; starting HEAD `1dca45df44e0e3092a93cccc103f18a7dbac0e8d`.
- Commands: `.venv/bin/python -m vramd queue status --json`, `queue list --json`, and `cache status --json`.
- Results:
  - Queue status returned valid JSON with scheduler enabled and all lifecycle counters at zero.
  - Queue list returned an empty JSON array.
  - Cache status returned valid JSON with zero cached models and an empty model list.
  - Each manager-backed read-only command started and stopped the manager cleanly.
- No queue cancellation, cache clearing, model loading, or inference was performed. No source/test/config/build files changed; the pre-existing `M config/default.toml` user modification remains untouched.
- Result: **PASS for read-only queue/cache JSON status and list paths**.


### Session 19 — P3 invalid CLI argument rejection

- Device: Commander `HRamosPC`; branch `vmm-sleep-wake`; starting HEAD `4b062ac8b609fe9e7e8392e7ad47b01e7d96ea40`.
- Verified that invalid values are rejected during argument parsing with exit code 2 and actionable minimum-value messages:
  - `run --predict 0`: token limit must be at least 1.
  - `chat --predict 0`: token limit must be at least 1.
  - `queue cancel 0`: request ID must be at least 1.
  - `model load example --threads 0`: thread count must be at least 1.
  - `resource estimate example --context 511`: context size must be at least 512.
- These cases rejected before manager startup; no model lookup/load, queue cancellation, or inference occurred.
- No source/test/config/build files changed. The pre-existing `M config/default.toml` user modification remains untouched.
- Result: **PASS for parser-level rejection of invalid token limits, request IDs, thread counts, and context sizes**.


### Session 20 — P4 estimate-only CLI path with multimodal model

- Device: Commander `HRamosPC`; branch `vmm-sleep-wake`; starting HEAD `9a88f8a04f1c36bf95d1abcf292d8af64b3c28cc`.
- Command: `.venv/bin/python -m vramd model load Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M --estimate --gpu auto --json`.
- Result: command completed with exit code 0 and returned structured JSON. Automatic placement selected **24/33 GPU layers**, context 2048, parallel requests 1, threads 4; estimated RAM 1168 MiB and VRAM 3438 MiB. Current available budget reported by the estimate was 3584 MiB RAM and 3462.09 MiB VRAM.
- llama.cpp no-allocation measurement was included: CUDA0 model component 2571 MiB (1983 model + 83 context + 505 compute), Host model component 1144 MiB (1085 + 31 + 28), CUDA0 mmproj 867 MiB, Host mmproj 24 MiB. Projector inclusion was explicitly true.
- The estimate reports feasible, with a warning that execution-path allocations are not included and that this is not measured runtime usage.
- Follow-up `.venv/bin/python -m vramd status --json` confirmed 2 registered models, no active model, worker not running/tracked, model state unloaded, zero retained models, empty queue, and no last error. The manager started and stopped cleanly.
- No model weights were loaded and no inference was sent. No source/test/config/build files changed; the pre-existing `M config/default.toml` user modification remains untouched.
- Interpretation: **PASS for the estimate-only CLI/no-load behavior and multimodal no-allocation measurement integration**. This repeats the 3438 MiB estimate against 3462.09 MiB available but does not close the Session 7 runtime discrepancy, where actual device-wide use reached 3771.92 MiB during MTMD initialization.


### Session 21 — llama.cpp model VMM transaction regression

- Device: Commander `HRamosPC`; test tree: `~/llama.cpp/build-cuda`.
- Confirmed CTest discovery of `test-model-vmm-transaction` (test #73).
- Command: `ctest --test-dir ~/llama.cpp/build-cuda --output-on-failure -R 'test-model-vmm-transaction$'`.
- Result: **1/1 passed** in 0.02s (CTest total 0.04s).
- No source or build changes were made. This adds transaction-level VMM regression evidence but does not validate allocator selection for ordinary temporary allocations; P5 remains partial.


### Session 22 — Consolidated CUDA/model VMM CTest group

- Device: Commander `HRamosPC`; test tree: `~/llama.cpp/build-cuda`.
- Command: `ctest --test-dir ~/llama.cpp/build-cuda --output-on-failure -R 'test-cuda-vmm$|test-cuda-vmm-fault$|test-model-vmm-transaction$'`.
- Result: **3/3 passed** in 0.79s total:
  - `test-model-vmm-transaction`: passed.
  - `test-cuda-vmm`: passed.
  - `test-cuda-vmm-fault`: passed.
- This is a consolidated rerun of the model transaction, CUDA VMM behavior and CUDA VMM fault tests against the existing build tree. No source or build changes were made.
- Result: **PASS for the targeted VMM CTest group**. P5 remains partial because these tests do not instrument representative inference temporary allocations to prove their use of the legacy pool.


### Session 23 — P4 explicit full-GPU placement rejection

- Device: Commander `HRamosPC`; branch `vmm-sleep-wake`; starting HEAD `dfac81cf56f78bccdc9e8a4a3bf0a70f967c126d`.
- Command: `.venv/bin/python -m vramd model load Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M --estimate --gpu max --json`.
- Result: command rejected the explicit full-GPU placement and exited 1 with: llama.cpp no-allocation estimate exceeds effective resource budget (**RAM 543.00/3584.00 MiB, VRAM 4059.00/3462.09 MiB**).
- Follow-up `.venv/bin/python -m vramd status --json` confirmed no active model, worker not running/tracked, model state unloaded, zero retained models, empty queue, and no last error. Manager start/stop was clean.
- No model allocation or inference occurred. No source/test/config/build files changed; the pre-existing `M config/default.toml` user modification remains untouched.
- Interpretation: **PASS for fail-closed explicit placement rejection before load**. This supports P4 admission preflight behavior, but does not close the live measured-admission discrepancy: the automatic 24/33 estimate was 3438 MiB while Session 7's actual MTMD initialization reached 3771.92 MiB device-wide.


### Session 24 — P4 automatic measured-admission repeatability check

- Device: Commander `HRamosPC`; branch `vmm-sleep-wake`; starting HEAD `0578c3ec3ff8c1fc76fdacdcef33ee89569155e9`.
- Pre-load `nvidia-smi`: GTX 1050, 4096 MiB total, 51 MiB used, 3957 MiB free, 0% utilization.
- Pre-load `resource budget --json`: 4096 MiB total, 139.27 MiB used, 3956.73 MiB available, **3444.73 MiB allocatable** after the 512 MiB reserve.
- In a persistent manager shell, `model load Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M --gpu auto` completed and reported the worker ready. No inference request was sent.
- A separate sampler recorded 408 `nvidia-smi` used/free readings over 67.157 seconds during the load. Highest reported used memory was **3133 MiB** and lowest reported free memory was **875 MiB**.
- After readiness, betterVRAMd `resource budget` reported **3221.6 MiB used**, 874.4 MiB available, and 362.4 MiB allocatable. The no-allocation estimate from Session 20 was 3438 MiB VRAM, 6.73 MiB below this run's pre-load allocatable budget; steady post-load manager usage was 216.4 MiB below that estimate.
- Telemetry note: at the same post-load point, betterVRAMd's used counter (3221.6 MiB) was about 88.6 MiB higher than `nvidia-smi`'s highest observed used counter (3133 MiB), while the free readings were nearly identical (874.4 vs 875 MiB). Do not attribute this difference to Windows host use without a host-side measurement.
- Explicit `model unload` reported `Resources Released: Yes`. `nvidia-smi` returned to 51 MiB used / 3957 MiB free. Shell exited cleanly; process listing showed no llama-server or sampler process.
- Interpretation: **PASS for automatic admission reaching ready and clean unload in this repeat**. Session 7's 3771.92 MiB used / 323.95 MiB free peak was not reproduced by this run's 408 `nvidia-smi` samples or the post-ready manager reading. Because Session 7 recorded a different, higher peak and host-vs-WSL attribution remains unavailable, conservative measured admission is not accepted yet. A short-lived peak between samples or telemetry-source differences have not been ruled out.
- No source, test, config, or build files changed. The pre-existing `M config/default.toml` user modification remains untouched.

### Session 25 — Full Python regression suite after test-only corrections

- Date: 2026-12-08.
- Branch: `vmm-sleep-wake`; run performed by the user in the local WSL checkout after pulling the latest test-only corrections.
- Command: `.venv/bin/python -m pytest -q`.
- Result: **889 passed in 111.16s (0:01:51)**; pytest reported no failures or errors.
- The focused group covering dashboard feedback, manager module lifecycle, multi-model lifecycle, and SLEEP/WAKE lifecycle had immediately beforehand passed **175/175 in 1.71s**.
- This full-suite run supersedes the earlier 880 passed / 9 failed checkpoint (Session 12) and subsequent intermediate full-suite results. The nine outstanding failures were resolved through authorized test-only fixture/assertion corrections; no production implementation, configuration, or build files were changed in that correction pass.
- Scope: Python automated regression only. This run did not execute Node tests, compileall, browser acceptance, interactive TTY acceptance, model inference, or GPU/hardware validation. Those evidence categories retain their separately recorded status.
- Result: **PASS for the complete Python test suite at this checkpoint**.


### Session 26 — Automated regression refresh (Python, Node, compile and CLI)

- Date: 2026-12-09.
- Branch / commit: `vmm-sleep-wake`; starting and ending HEAD `a45c8f1630507f6c8982a488e86c28f8ca1c1be9`. `git pull --ff-only origin vmm-sleep-wake` reported already up to date.
- Worktree/config: the pre-existing local modification `M config/default.toml` was present before the run. The diff showed the user's custom values `max_vram_mb = 4000`, `automatic_budget = false`, `minimum_free_vram_mb = 0`, and `api.enabled = true`; no command in this session changed them.
- Environment: Python **3.14.4**; Node **v22.22.1**.
- Compile: `.venv/bin/python -m compileall -q vramd` completed successfully (exit 0).
- Python: `.venv/bin/python -m pytest -q`: **889 passed in 111.80s (0:01:51)**, zero failures.
- Node: `node --test tests/test_*.js tests/test_*.mjs`: **43 passed, 0 failed, 0 skipped**, duration **523.769 ms**.
- CLI: root `vramd --help` completed successfully; all ten help checks for `status version model resource run chat queue cache config shell` completed successfully.
- Configuration: `config validate` returned **Valid: Yes**.
- Read-only JSON CLI: `model list --json`, `resource budget --json`, `queue status --json`, `queue list --json`, and `cache status --json` all returned structured JSON output. Two registered models were listed; both were unloaded, no worker was running/tracked/retained, the queue was empty, and cache count was zero. Manager-backed commands started and stopped cleanly.
- No model load or inference was performed. No production source, test, config, or build files were intentionally changed during this session.
- Result: **PASS for Session 26 automated regression refresh**. This does not constitute real-browser, raw-TTY, runtime inference, measured-GPU-admission, or P5 allocator-level acceptance.


### Session 27 — Interactive CLI/TTY acceptance

- Date: 2026-12-09.
- Branch / commit: `vmm-sleep-wake`; starting and ending HEAD `ef4277a81ce14046abdd363de11b8ee2a958e5b4`. `git pull --ff-only origin vmm-sleep-wake` reported already up to date.
- Worktree/config: the pre-existing local modification `M config/default.toml` was present and preserved. The run did not change persistent configuration.
- Environment: Python **3.14.4**; Node **v22.22.1**.
- Read-only CLI: root help, shell help, model list and status completed successfully. Two registered models were shown; no active model, worker, retained model or queued request was reported.
- Interactive shell: `help`, `version`, `status`, `model list`, and `resource budget` worked. Tab completion was exercised with model command/path prefixes and displayed command options and filesystem entries. The user subsequently confirmed that Up-arrow correctly restored command history and that this behavior was included in the test session.
- History security: state directory `~/.local/state/bettervramd` reported mode **0700**; the corrected history file `~/.local/state/bettervramd/shell_history` reported mode **0600**. The initial check used the wrong filename (`history`) and was corrected. The user confirmed the corrected `stat` check was part of the tests; both privacy permissions therefore PASS.
- Help normalization: the user subsequently tested both `vramd> -h status` and `vramd> --help status`. Both displayed the command-specific usage `vramd status [-h] [--json] [--debug | --no-debug] [--no-color] [--quiet]` and its options. Both forms PASS.
- Prefix shorthand: at the interactive prompt, the user ran `vramd version`; the shell printed `0.1.0` and returned to `vramd>`. This confirms that the leading executable token is stripped and the command executes correctly. **PASS**.
- Interrupt handling: Ctrl-C during the interactive model-selection prompt returned `Interrupted` / status **130** and left the shell usable. This was an estimate-only model selection interaction; no model was loaded. The shell subsequently exited normally.
- Non-TTY/output: piped `version\nexit\n`, `version --no-color`, `TERM=dumb ... version`, and JSON parsing of `model list --json` all succeeded. Output was `0.1.0` for the version checks and `valid JSON` for the parser check.
- Cleanup: process inspection after exit showed no remaining betterVRAMd process. No inference or GPU allocation was performed.
- Result: **PASS for Session 27 CLI/TTY acceptance, fully closed**. Basic interactive dispatch, Tab completion, Up-arrow history, private history-file permissions, both command-specific help forms, executable-prefix shorthand (`vramd version` → `0.1.0` and prompt restored), Ctrl-C recovery, non-TTY output and clean shutdown are evidenced. No Session 27 checks remain outstanding.


### Session 28 — WebUI initial browser pass (partial; redesign baseline)

- Date: 2026-12-09.
- Startup: user launched the API separately with `.venv/bin/python -m vramd.api --debug`. It reported **API listening on 127.0.0.1:8765** and the browser's `GET /` returned **HTTP 200**. The user also started `.venv/bin/python -m vramd shell --debug`; the management shell reached the `vramd>` prompt. No startup errors were reported.
- Browser connection: WebUI opened, connected to the API and ran without reported errors.
- Estimate-only interaction: user entered `model load qwen --estimate`, selected the Qwen3.5 multimodal model from the ambiguity prompt, and received a feasible no-allocation estimate. The estimate selected **19/33 GPU layers**, context 2048, estimated **1507 MiB RAM / 3099 MiB VRAM**, with 3162.42 MiB available VRAM reported. The llama.cpp measurement included the mmproj. The output explicitly stated that model tensor weights were not allocated. This was an estimate only, **not a model load, inference, or live measured-admission pass**.
- Conversation lifecycle: clicking New Chat twice appeared to instantiate only one new chat / refresh the main page rather than create two distinct conversation records. This directly contradicts earlier implementation-session reports that New Chat behavior had been completed. The browser acceptance result demonstrates that the requirement was not actually satisfied or was not verified end to end; the earlier completion claims must therefore be treated as unvalidated. Distinct conversation creation and history persistence are **OPEN / NOT PASSING**. Do not mark this complete again without browser evidence that repeated New Chat actions create separate conversation records and that each can be reopened from history.
- Composer and attachments: unsubmitted prompt text and selected image attachment/preview did not survive a browser refresh. The user suspects this is related to the conversation creation behavior, but causation has not been established. Draft and attachment restoration are recorded as **NOT PASSING in the current UI** pending investigation/redesign.
- Layout/accessibility: retain these checks as part of the planned WebUI redesign acceptance. No detailed individual keyboard, focus, dialog, label or narrow-viewport results were supplied in this pass; do not mark those subchecks passed.
- Monitoring: user reported that the monitoring checks appeared to behave correctly. Record as **provisional PASS by user observation**; no detailed CLI-versus-panel values or polling transcript were supplied.
- Cleanup: final `pgrep -af 'vramd|llama-server'` produced no matching process output. `git status --short --branch` showed only the pre-existing `M config/default.toml`; it was preserved.
- Scope/remaining: no inference or actual model load was performed. Streaming, cancellation, retry, SSE `[DONE]`, pending-branch behavior, Library attachments, telemetry-unavailable behavior, and detailed accessibility checks remain **NOT RUN / DEFERRED**. Session 28 is **PARTIAL**, not accepted.
- Design follow-up: preserve the conversation creation/history, draft persistence, attachment persistence, responsive layout and accessibility checks as explicit acceptance criteria for the WebUI redesign. Repeat them against the redesigned UI rather than treating current-UI failures as acceptable. New Chat remains specifically open until WebUI implementation resumes; no further repair is required as part of this testing session. When implementation resumes, trace the discrepancy between the earlier completion reports and the observed browser behavior, implement the intended distinct-conversation creation flow, then verify creation and history reopening in the browser.


### Session 30 — P4 measured-admission regression and estimate-only gate

- Date: 2026-12-09.
- Branch / commit: `vmm-sleep-wake`; baseline pull was already up to date at `af70cad988522a427b1e6f342e29d0daeb0453bd`. The pre-existing local `M config/default.toml` was preserved.
- Focused tests:
  - `.venv/bin/python -m pytest -q tests/test_llama_estimator.py tests/test_measured_memory_admission.py`: **19 passed in 3.29s**.
  - `.venv/bin/python -m pytest -q tests/test_sleep_wake_lifecycle.py`: **42 passed in 0.67s**.
  - `.venv/bin/python -m compileall -q vramd`: command completed without reported error.
- GPU telemetry / WSL driver note: plain `nvidia-smi` is a known unreliable path in this WSL environment and may print partial output before segfaulting. This is an existing WSL/driver tooling limitation, not a betterVRAMd GPU-monitoring failure and not a new test anomaly. Use targeted queries for telemetry instead. The command `nvidia-smi --query-gpu=name,memory.total,memory.used,memory.free,utilization.gpu,driver_version --format=csv` succeeded during this session and reported GTX 1050, 4096 MiB total, 150 MiB used, 3858 MiB free, 0% utilization, driver 551.86. A later targeted-query sample supplied by the user reported 461 MiB used, 3547 MiB free and 2% utilization, with the same GPU, total memory and driver. These are separate point-in-time readings, not conflicting results. For future WSL sessions, use targeted `--query-gpu=...` commands (including the timestamped sampling command in Session 31) and do not use plain `nvidia-smi` as the telemetry acceptance check.
- Configuration: `config validate` returned **Valid: Yes**. The preserved local config diff showed `max_vram_mb = 4000`, `automatic_budget = false`, and `minimum_free_vram_mb = 0`. Resource budget reported 4096 MiB total VRAM, 238.82 MiB used, 3857.18 MiB available and **3345.18 MiB allocatable**, with the runtime-overhead reserve of 512 MiB still excluded. RAM allocatable was 3584 MiB.
- Model registry: both registered models were unloaded; no worker was running, tracked or retained.
- Estimate-only command: Qwen3.5 multimodal model selected **22/33 GPU layers**, context 2048, estimated **1304 MiB RAM / 3302 MiB VRAM**, with 3344.75 MiB available VRAM. llama.cpp no-allocation measurement included the mmproj: CUDA0 model 2435 MiB, Host model 1280 MiB, CUDA0 mmproj 867 MiB, Host mmproj 24 MiB. Higher placements were rejected by the measurement/budget checks. The output explicitly warned that runtime execution allocations are not included.
- Follow-up status: **unloaded**, no active model, no running/tracked worker, zero retained models, empty queue, no last error. No model weights were loaded and no inference was performed.
- Result: **PASS for focused measured-admission/lifecycle regression and estimate-only no-load behavior, with a tooling anomaly noted**. The initial `nvidia-smi` segmentation fault should be retained as an environment/tooling observation. This session does not close live measured-admission or runtime/hardware acceptance.


### Session 31 — P4 live measured-admission and multimodal SLEEP/WAKE — result

- Date: 2026-12-09.
- Device/environment: Desktop Commander device `HRamosPC`; WSL Linux; Python **3.14.4**; Node **v22.22.1**; NVIDIA GeForce GTX 1050, **4096 MiB**, driver **551.86**.
- betterVRAMd checkout tested: branch `vmm-sleep-wake`, starting/ending source HEAD **`4d3f06dd85742d8fd996756588c0d7a5ec027446`**. The pre-existing local `M config/default.toml` was preserved throughout. Its diff remained exactly the user's values: `max_vram_mb = 4000`, `automatic_budget = false`, `minimum_free_vram_mb = 0`, and `api.enabled = true`. No source, test, config, or build files were changed.
- llama.cpp worker: `~/llama.cpp/build-cuda/bin/llama-server`, custom fork build previously validated at commit **`ec3cab9ef7902a0f9dea320bcfec418ba2d317a7`**. The registered model and matching projector both existed and were verified:
  - `/home/hramos/models-tmp/Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M.gguf`
  - `/home/hramos/models-tmp/mmproj-Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-BF16.gguf`
- Pre-load: targeted `nvidia-smi` reported **151 MiB used / 3857 MiB free**, 0% utilization. betterVRAMd `resource budget` reported **239.53 MiB used**, 3856.47 MiB available and **3344.47 MiB allocatable** after the 512 MiB runtime reserve. Both registered models were unloaded; no active/retained worker, queued request, or last error.
- Automatic load: `model load Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M --gpu auto` completed and reported **ready**. The launched worker arguments show **22 GPU layers**, context 2048, the exact matching mmproj, and worker PID **3991**. After readiness, betterVRAMd reported **3122.13 MiB used**, 973.87 MiB available and **461.87 MiB allocatable**.
- One-second external telemetry: the sampler recorded a maximum of **3082 MiB used** and minimum **926 MiB free** during the captured interval. These sampled values did not capture the higher instantaneous device-wide readings emitted by the llama-server memory-phase instrumentation below.
- llama.cpp device-wide phase telemetry (explicitly labelled by llama.cpp as device-wide samples, not allocation-level accounting):
  - After initial MTMD initialization: **3635.92 MiB used / 459.95 MiB free**.
  - After WAKE MTMD reconstruction: **3633.92 MiB used / 461.95 MiB free**.
  - During the image request, immediately before MTMD release for SLEEP: **3683.92 MiB used / 411.95 MiB free**.
  - The 512 MiB runtime reserve was therefore crossed in the llama-server phase readings: by **52.05 MiB** after initial MTMD initialization, **50.05 MiB** after WAKE reconstruction, and **100.05 MiB** at the image-inference phase sample. These readings differ materially from the one-second `nvidia-smi` sampler and betterVRAMd's post-ready budget; the source/timing discrepancy remains unresolved. Do not treat the lower sampled maximum as proof that the reserve was respected.
- Text inference: two short `run -n 8 "Reply with exactly: OK"` requests were processed; llama-server logs show two completed tasks (8 generated tokens each), and the scheduler later reported **2 completed, 0 failed**. However, the shell displayed `Response: .` for both rather than the requested exact `OK`. Record task execution as completed but **text-response correctness as FAIL**.
- Multimodal inference: a disposable 256×256 synthetic PNG at `/tmp/bettervramd-session31-test.png` was submitted with `run -n 8 --image ... "Describe this image in one sentence."`. The shell returned **“This image displays a simple graphic”** and the scheduler reported **3 completed, 0 failed** overall. The image task completed after a manager-controlled WAKE and the matching mmproj was reconstructed.
- SLEEP/WAKE evidence: `llama-server.log` records repeated manager IPC `SLEEP 2.0` and `WAKE` transitions. The same retained worker process (PID **3991**) remained alive across the transitions. Logs confirm MTMD release on SLEEP, CUDA VMM weight unmap, main model/context restoration on WAKE, MTMD reconstruction from the configured mmproj, and successful subsequent image-task completion. The final state before unload was sleeping, with one retained worker and no scheduler failures.
- Cleanup: explicit `model unload` reported **Resources Released: Yes**. Follow-up shell status showed no active model, worker running/tracked, or retained model; queue/running/failed counts were zero and last error was None. The shell exited normally. The sampler was stopped. Process inspection showed no remaining betterVRAMd, llama-server, or sampler process. Final targeted GPU query reported **17 MiB used / 3991 MiB free**, 0% utilization. The disposable test PNG was created under `/tmp`, not in the repository.
- Result: **PARTIAL / FAIL for Session 31 live acceptance**. **PASS** for automatic load reaching ready, retained-worker SLEEP/WAKE and MTMD reconstruction, successful multimodal inference after WAKE, explicit unload, and clean resource/process release. **FAIL** for exact text response (`.` instead of `OK`) and for measured-admission safety acceptance: llama.cpp's device-wide phase instrumentation repeatedly reported less than the 512 MiB reserve, reaching 411.95 MiB free, while the external one-second sampler reported a much lower peak. This unresolved telemetry discrepancy means measured admission is **not accepted**. The earlier Session 7 peak of 3771.92 MiB used / 323.95 MiB free is not fully explained; this run's internal phase sample reached 3683.92 MiB used / 411.95 MiB free.


### Session 34 — P5 allocator routing proof

- Date: 2026-12-09.
- Device: Desktop Commander `HRamosPC`; test tree `~/llama.cpp/build-cuda`.
- llama.cpp checkout: branch `bettervramd-vmm`, commit **`ec3cab9ef7902a0f9dea320bcfec418ba2d317a7`**; worktree clean.
- Build configuration: Release; CUDA architecture **61**; `GGML_CUDA_NO_POOL_VMM=ON`; `GGML_CUDA_NO_VMM=OFF`.
- Compiled CUDA backend: inspected the exact `build-cuda/compile_commands.json` entry for `ggml/src/ggml-cuda/ggml-cuda.cu`. Its compiler command contains **`-DGGML_CUDA_NO_POOL_VMM`**. The CMake option description explicitly says this setting uses the legacy CUDA allocator pool while keeping VMM-backed model weights. `common.cuh` defines `GGML_USE_VMM` when `GGML_CUDA_NO_VMM` is not set; the build cache has `GGML_CUDA_NO_VMM=OFF`, so VMM remains enabled generally.
- Source-path proof:
  - The VMM pool class and its selector branch are guarded by `defined(GGML_USE_VMM) && !defined(GGML_CUDA_NO_POOL_VMM)`. With `GGML_CUDA_NO_POOL_VMM` defined for the compiled CUDA backend, that VMM pool branch is excluded.
  - `ggml_backend_cuda_context::new_pool_for_device()` therefore falls through to `ggml_cuda_pool_leg` (the legacy pool).
  - `ggml_cuda_pool_alloc` obtains and returns temporary buffers through the selected pool's `alloc/free`; CUDA kernels use this wrapper and `ctx.pool()` for ordinary temporary buffers. The legacy pool's allocation path uses `ggml_cuda_device_malloc` and its buffer release path uses `cudaFree`.
  - No `GGML_CUDA_POOL_DEBUG` or unified-memory environment override was set during the runtime test.
- Runtime binary linkage: `ldd build-cuda/bin/llama-server` resolved `libggml-cuda.so.1` to **`/home/hramos/llama.cpp/build-cuda/bin/libggml-cuda.so.1`**. Session 31 then exercised this same `build-cuda/bin/llama-server` with actual text and multimodal inference; its logs show model-weight CUDA VMM SLEEP unmap and WAKE restore while the ordinary CUDA backend was compiled with the legacy-pool selector above.
- Regression tests rerun:
  `ctest --test-dir build-cuda --output-on-failure -R 'test-cuda-vmm$|test-cuda-vmm-fault$|test-model-vmm-transaction$'`
  Result: **3/3 passed in 4.50s**:
  - `test-model-vmm-transaction`: passed (0.02s).
  - `test-cuda-vmm`: passed (4.07s).
  - `test-cuda-vmm-fault`: passed (0.39s).
- No source, test, build, or configuration files were changed.
- Result: **PASS for P5 allocator separation at compiled source-path and representative runtime level**. The compiled selector deterministically routes ordinary CUDA temporary allocations through `ggml_cuda_pool_leg`, while the same linked server retains the separate VMM-backed model-weight SLEEP/WAKE path demonstrated in Session 31. There is no per-allocation runtime trace in this build, so this is not a dynamic log of every temporary buffer; the compile definition, guarded selector, legacy allocator implementation, linked backend and representative inference together establish the allocator route without inferring it from CTest results alone.
