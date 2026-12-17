# P6 Section E: Live-model acceptance results

**Status:** Not started.  
**Plan:** `docs/P6_SECTION_E_LIVE_TEST_PLAN_TEMP.md`  
**Branch:** `vmm-sleep-wake`  
**Rule:** This file records observed results only. Do not copy expected outcomes here as if they occurred.

## Campaign environment

- Date/time and timezone:
- betterVRAMd branch and commit:
- Working-tree state:
- llama.cpp branch and commit:
- WSL/kernel:
- GPU/driver/CUDA:
- API URL and process:
- Application log path:
- Worker log path:
- Model registry name and exact GGUF path, Qwen Instruct:
- Model registry name and exact GGUF path, Qwen Coder:
- Projector path, if applicable:
- Relevant model/template metadata:
- Relevant inference settings:
- Mock fixture installation state before campaign:
- Dedicated conversation ID:

## Result legend

- **PASS:** Expected live behavior was directly observed.
- **FAIL:** Actual behavior differed from the expected outcome.
- **BLOCKED:** A prerequisite/environment issue prevented the test.
- **NOT RUN:** Test has not been attempted.
- **INCONCLUSIVE:** Evidence is insufficient to classify the result.

## Phase results

### Phase 0. Environment and baseline inventory

- Status: NOT RUN
- Commands executed:
- Checkout/branch/commit:
- API health/status:
- Registered models and paths:
- Configuration snapshot:
- Queue/resource/GPU baseline:
- Log paths:
- Observations:
- Evidence/log references:

### Phase 1. Mock fixture and Tool availability baseline

- Status: NOT RUN
- Fixture installed before campaign:
- Fixture runtime state:
- Conversation ID:
- Echo action result:
- Controlled failure result:
- Approval/event observations:
- History/reload observations:
- Evidence/log references:

### Phase 2. Real-model Tool-call selection and native formatting

#### Qwen Instruct

- Status: NOT RUN
- Exact registry name/path:
- Template metadata:
- Prompt A exact output and native-call observation:
- Prompt B exact output and native-call observation:
- Prompt C exact output and native-call observation:
- Attempts required before first native call:
- Structured Tool name/arguments:
- JSON-as-text observed:
- Request/turn/Tool-call/event IDs:
- Relevant logs:
- Diagnosis / unresolved questions:

#### Qwen Coder

- Status: NOT RUN
- Exact registry name/path:
- Template metadata:
- Prompt A exact output and native-call observation:
- Prompt B exact output and native-call observation:
- Prompt C exact output and native-call observation:
- Attempts required before first native call:
- Structured Tool name/arguments:
- JSON-as-text observed:
- Request/turn/Tool-call/event IDs:
- Relevant logs:
- Diagnosis / unresolved questions:

### Phase 3. Real-model Allow and same-turn continuation

- Status: NOT RUN
- Model:
- Exact prompt:
- Native Tool call observed:
- Approval card appeared:
- Worker state before/during/after approval:
- Allow action:
- Tool execution/result:
- Same Worker turn resumed:
- Final assistant answer:
- Duplicate/premature completion observed:
- Request/turn/Tool-call/event IDs:
- Relevant logs:
- Diagnosis:

### Phase 4. Real-model Deny and Tool-failure continuation

#### Scenario A: Deny

- Status: NOT RUN
- Model/prompt:
- Approval card:
- Deny action:
- Denial result delivered:
- Same Worker turn resumed:
- Final assistant answer:
- IDs/logs/diagnosis:

#### Scenario B: Controlled Tool failure

- Status: NOT RUN
- Model/prompt:
- Approval action:
- Fixture failure result:
- Failure result delivered:
- Same Worker turn resumed:
- Final assistant answer:
- IDs/logs/diagnosis:

### Phase 5. Multiple Tool calls in one logical turn

- Status: NOT RUN
- Model/prompt:
- Structured calls observed, in order:
- Approval choices:
- Tool results, in order:
- Correlation IDs:
- Same Worker turn continued:
- Final assistant answer:
- Duplicate/lost/crossed events:
- Relevant logs:
- Diagnosis:

### Phase 6. Queue continuation and Sleep ordering

#### Scenario A: Empty queue

- Status: NOT RUN
- Model/prompt:
- Final answer completed:
- Worker state before/after:
- Queue state:
- Sleep observed and when:
- Relevant logs:
- Diagnosis:

#### Scenario B: Queued follow-up

- Status: NOT RUN
- Model:
- Request IDs:
- Submission order:
- Execution/completion order:
- Worker Sleep between requests:
- Final Worker state:
- Queue/request snapshots:
- Relevant logs:
- Diagnosis:

### Phase 7. WebUI and CLI Worker-turn parity

- Status: NOT RUN
- CLI command actually used:
- Model:
- CLI request/turn result:
- Equivalent WebUI request/turn result:
- Manager/Scheduler/Worker path evidence:
- Sleep behavior comparison:
- Relevant logs:
- Diagnosis:

### Phase 8. Restore/reload and historical Tool activity

- Status: NOT RUN
- Conversation ID:
- Final assistant message count:
- Historical Tool event statuses/results:
- Approval controls correctly display-only:
- Any duplicate execution or worker restart:
- Relevant logs:
- Diagnosis:

### Phase 9. Final cleanup and acceptance review

- Status: NOT RUN
- Final API/Worker state:
- Pending approvals/actions:
- Fixture stopped:
- Fixture installation preserved/removed:
- Evidence saved:
- Outstanding issues:

## Issue register

| ID | Phase | Model | Observed symptom | Evidence | Suspected boundary | Status |
| --- | --- | --- | --- | --- | --- | --- |
| E-001 | 2 | Qwen Instruct | Requires repeated/very explicit prompting to call Tool | User reported before campaign | Tool selection/prompt/template | Open |
| E-002 | 2 | Qwen Coder | Emits JSON as ordinary text instead of native Tool call | User reported before campaign | Chat template/native Tool-call formatting | Open |

Add new issues in order. Do not collapse distinct symptoms into one issue without evidence.

## Section E acceptance summary

| Criterion | Result | Evidence / phase |
| --- | --- | --- |
| Normal text final answer then empty-queue Sleep | NOT RUN | 6A |
| Allow and same-turn continuation | NOT RUN | 3 |
| Deny and same-turn continuation | NOT RUN | 4A |
| Tool failure and same-turn continuation | NOT RUN | 4B |
| Multiple Tool calls in one turn | NOT RUN | 5 |
| Worker stays active during approval | NOT RUN | 3–4A |
| No duplicate/premature assistant completion | NOT RUN | 3–5 |
| Queued follow-up without unnecessary Sleep | NOT RUN | 6B |
| Sleep after final answer | NOT RUN | 6A |
| WebUI/CLI Worker-turn parity | NOT RUN | 7 |
| Targeted automated boundary coverage reviewed | NOT RUN | Separate review |
| Complete real-model end-to-end acceptance | NOT RUN | 2–8 |

## Handover notes

- Last completed phase:
- Next phase:
- Current application/model state:
- Any local uncommitted changes:
- Exact next action:
