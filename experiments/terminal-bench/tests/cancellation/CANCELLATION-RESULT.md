# CANCELLATION-RESULT

Test: `test_rpc_cancellation.py` — 2 scenarios, no model, no container.
Fix: `pi_cmd` regex replacement missing 4-space indent → `IndentationError` rc=1.

| Metric | no_retain | retain |
|---|---|---|
| driver exit_delay (s) | 0.10 | 19.44 |
| direct_child_killed | true | true |
| grandchild_leaked | **true** | **true** |
| summary.json / events.jsonl | present | present |
| dispatch_event_recorded | true | true |

**Descendant leakage**: `kill()` (pi_rpc.py:380) calls `self._proc.kill()` — kills
only the direct child, NOT descendants. Grandchild sleeper survives SIGTERM in both.
**Direct child killed**: SIGTERM → entrypoint handler → `h._process.kill()` →
direct child terminated in both scenarios.
**Pipe retention**: retain-mode grandchild inherits stdout/stderr pipes; driver
blocked until 20 s request timeout (19.44 s). no_retain uses DEVNULL → 0.10 s.
**Artifacts**: summary.json (`lifecycle_failed`, `missing agent_settled`) and
events.jsonl (with `orch_dispatch` event) present in both.

**Minimal proposed correction (NOT implemented)**: spawn child with
`start_new_session=True`; replace `kill()` with `os.killpg(pgid, SIGKILL)`.
