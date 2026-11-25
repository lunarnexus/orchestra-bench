# Artifact Audit — Three Successful Runs

Read-only audit of actual collected artifacts. No models, trials, or code edits.

## Matrix

| Check | Recovery (6uyRTeB) | Parallel (eqEp9Fh) | TB2 (8LWDNSi) |
|---|---|---|---|
| Expected children | 2 | 3 | 0 |
| DB runs (done) | 2 ✓ | 3 ✓ | 0 ✓ |
| Parent Pi session | 14 lines ✓ | 42 lines ✓ | 34 lines ✓ |
| Child Pi sessions | **0 found** ✗ | **0 found** ✗ | N/A |
| Child Orch events | 2 files ✓ | 3 files ✓ | N/A |
| Child parent-context | 2 files (empty) | 3 files (empty) | N/A |
| Parent session clean | ✓ no child content | ✓ no child content | ✓ no child content |
| Returns in parent | 2 separate ✓ | **1 of 3** ✗ | N/A |
| DB token accounting | Complete ✓ | Complete ✓ | N/A |
| DB transcript_path | None (all) | None (all) | N/A |
| Harness summary | ok/0/settled ✓ | ok/0/settled ✓ | ok/0/settled ✓ |
| Verifier | N/A (smoke) | N/A (smoke) | PASSED ✓ |
| Parent usage/cost | Not reported (vllm) | Not reported (vllm) | Not reported (vllm) |

## Findings

### 1. Child native Pi sessions not captured (HIGH)

All three runs: only the parent's Pi session JSONL exists in `agent/pi/sessions/`.
Children's native Pi sessions (thinking, tool calls, results, usage) are absent.

- DB `transcript_path` is `None` for every child run — the path was never set.
- DB `log_path` points to `/opt/orchestra-state/runs/{id}/events.jsonl` — these ARE
  collected (as `agent/orchestra/state/runs/{id}/events.jsonl`) but contain only
  Orchestra-level lifecycle events (run.created, run.updated, worker.started), not
  Pi-level session content.
- The `--session-dir /logs/agent/pi/sessions` parameter captures the parent's session.
  Children's Pi sessions are written to the same directory inside the container but
  are not collected by the artifact capture step.

**Impact**: Child sessions cannot be inspected for thinking, tool calls, results, or
usage. Only the DB summary (token counts + result_summary text) is available.

### 2. Parallel run: 3rd child return missing from parent (MEDIUM)

Parent session shows 3 dispatches but only 1 consolidated return
(`[orchestra: 2 subagents returned]` covering children 45a582627917 + 642e1aa2d48f).
The 3rd child (1d8767f247b1, dispatched at line 24) completed per DB and status
polling, but its return was never delivered to the parent as a user message.

The parent completed based on its own status polling + file verification, not on
receiving all child returns. This is a delivery gap, not a correctness failure
(the task passed), but it means the parent's trajectory is incomplete.

### 3. Parent usage not captured (LOW)

vllm/LOADED does not report token usage in the Pi session or harness summary.
Parent `usage` is empty in all three runs. Child token counts exist only in the DB.

## Session Separation

Confirmed: parent Pi sessions contain only the parent's own messages. No child
session content is embedded. The orchestra return messages (user role) are the
only child-derived content in the parent, and they are correctly formatted as
`[orchestra: {role} {run_id} {status}]` summaries.

## Exact Missing Records

| Run | Missing |
|---|---|
| Recovery | 2 child Pi session JSONL files (ab198e9f7d8a, 679d9174e36d) |
| Parallel | 3 child Pi session JSONL files (642e1aa2d48f, 45a582627917, 1d8767f247b1) + 1 child return message (1d8767f247b1) |
| TB2 | None (no children expected) |

## Capture Path Correction

The artifact collection step copies `/logs/agent/pi/sessions/` from the container.
This captures only the session(s) written to that directory by the parent process.
Children's Pi sessions are written to the same `--session-dir` but with different
session IDs. To capture them, the collection step must copy **all** `.jsonl` files
from the session directory, not just the parent's.

Minimal experiment-only fix: in the RPC entrypoint's artifact capture, replace the
single-session copy with a directory-wide copy of `*.jsonl` from the session dir.

## Paths Verified

- `results/orchestra-recovery-cached/2026-10-10__16-31-53/orchestra-recovery-smoke__6uyRTeB/` ✓
- `results/orchestra-parallel-cached/2026-10-10__16-34-45/orchestra-parallel-smoke__eqEp9Fh/` ✓
- `results/tb2-break-filter-runtime/2026-10-10__17-33-59/break-filter-js-from-html__8LWDNSi/` ✓
- COMPLETION-CACHE-RESULT.md paths match ✓
- TB2-LIVE-RESULT.md path matches ✓
