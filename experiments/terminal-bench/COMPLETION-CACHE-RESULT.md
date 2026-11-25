# Completion-loop status cache validation

## Diagnosis and experimental correction

Replaying captured recovery events through the actual legacy wait loop required 547 status checks. With zero status latency it completed in 55 virtual seconds; with 0.1 seconds per status check it required 109.4 virtual seconds. Higher simulated latency could exhaust the controlled test deadline with events unread. These are controlled simulations, not measured live-trial timings.

Five no-model CLI status calls in the actual smoke image took 0.405, 0.391, 0.272, 0.273, and 0.333 seconds. Repeated subprocess launches per buffered event therefore impose substantial overhead. This identifies a reproducible overhead mechanism; it does not individually reconstruct every earlier timeout.

Experimental RPC wrapper now caches successful CLI status for one second, invalidating on accepted dispatch generation or session change. Failed status calls are not cached. The legacy completion marker, grace, quiet, and child checks remain unchanged. No upstream or legacy source modified.

Behavioral test: `PYTHONPATH=. .venv/bin/python tests/verify_status_cache.py` passes; 547 same-time reads use one subprocess, with dispatch, expiry, and session changes refreshing. Existing RPC adapter offline checks also pass.

## Sequential live trials

Both use `vllm/LOADED`, local VLLM_BASE_URL, openai-completions API, existing image, 300-second fixture budgets, and the unchanged RPC completion rule.

| Trial | Reward | Exceptions | Harness | Agent phase | CLI wall |
| --- | --- | --- | --- | --- | --- |
| Failure recovery | 1.0 | None | ok / exit 0 / settled | 138.9s | about 158s |
| Parallel then third dispatch | 1.0 | None | ok / exit 0 / settled | 207.9s | about 227s |

Recovery: intern failure return 16:32:34.798Z; recovery dispatch 16:32:39.566Z; builder success return 16:33:13.222Z; parent completion 16:33:18.178Z.

Parallel: two dispatches in one turn at 16:35:13.502Z; parent observed two active runs and both terminal histories before third dispatch 16:36:16.269Z. Parent used status/history polling rather than waiting exclusively for automatic messages. A delayed consolidated follow-up arrived 16:36:57.846Z; parent processed it and emitted final completion 16:37:19.256Z. This proves parallel execution and multi-round clean completion, but not push-only sequencing.

Both collected parent native sessions, harness summaries/events, and Orchestra database. Full child-session capture has not been exhaustively audited here.

Results:
- `results/orchestra-recovery-cached/2026-10-10__16-31-53/orchestra-recovery-smoke__6uyRTeB/`
- `results/orchestra-parallel-cached/2026-10-10__16-34-45/orchestra-parallel-smoke__eqEp9Fh/`

## Remaining boundary

Genuine Terminal-Bench 2.0 tasks supply their own environments. Current adapter install is a no-op and requires the smoke image's baked Pi/Orchestra runtime. A task-preserving installation step is needed before genuine benchmark execution; these results are integration smoke tests, not Terminal-Bench benchmark scores.
