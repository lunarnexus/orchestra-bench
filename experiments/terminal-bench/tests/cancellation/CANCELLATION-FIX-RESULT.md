# CANCELLATION-FIX-RESULT

Scope: embedded `_ENTRYPOINT` in `harbor_agents/orchestra_pi_rpc.py` only
(process-factory construction + signal section). No bench/harnesses/pi_rpc.py,
no outer `run()`/config-upload (owned by ad40a519bfa2), no upstream edits.
## Fix
Added `_GroupJsonlProcess(_SubprocessJsonlProcess)` in the entrypoint:
- `__post_init__` reuses the parent RPC transport; spawns with
  `start_new_session=True` so the child is its own session+group leader
  (`pgid == pid`), isolated from the driver/test shell.
- `kill()` override: `os.killpg(pgid, SIGKILL)` group cleanup (child +
  descendants), with direct `proc.kill()` fallback on `OSError`.
Wired via `process_factory=_GroupJsonlProcess`. Signal path unchanged
(SIGTERM/SIGINT -> `kill()`); group kill closes the retained stdout/stderr pipe
-> prompt shutdown, no polling.

## Test (no model, no container)
Cmd: `cd experiments/terminal-bench && PYTHONPATH=. .venv/bin/python tests/cancellation/test_rpc_cancellation.py`
Result: `verdict: pass`, wall ~3.1s.
- no_retain: exit_delay 0.1s, direct_child_killed true, grandchild_leaked false,
  summary.json + events.jsonl present, dispatch event recorded.
- retain: exit_delay 0.1s (was 19.44s pre-fix), grandchild_leaked false,
  direct_child_killed true, summary/events present. Group isolation: driver's
  group kill never reached the test shell (test completed, printed the report).
PID cleanup: test `finally` SIGKILLs all owned PIDs; post-run `ps` shows no leftover `sleeper.py`/`fake_pi.py`/entrypoint orphans.

## Test-source expectation change
`tests/cancellation/test_rpc_cancellation.py`: retain now asserts prompt exit
(<5s) + no orphan (was "delayed to deadline 15-30s"); both scenarios now
require `grandchild_leaked == false`. Docstring updated to match.
