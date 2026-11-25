# WORKDIR-ADAPTER-RESULT

## Changes

1. **TB2 deduplication**: Removed `OrchestraPiTB2.run()` override. TB2 now inherits
   `OrchestraPiRpc.run()` which includes the child-session catalog upload.
   Installer remains TB2-specific.

2. **Workdir parameterization**: Added `OrchestraPiRpc._discover_workdir(environment)`:
   - First: `EnvironmentConfig.workdir` (Harbor metadata from Dockerfile WORKDIR)
   - Fallback: `exec pwd` in the environment
   - Raises `RuntimeError` if unknown (never defaults to /app)

3. **CWD propagation**: `run()` passes discovered workdir into `entrypoint_args["cwd"]`
   and uses `cd {shlex.quote(workdir)}` (no unquoted path). Entrypoint reads `cwd`
   from args, sets `harness._task_workdir`, used by both `start()` and
   `_status_from_orchestra_cli()`.

## Commands

```
cd experiments/terminal-bench
PYTHONPATH=. .venv/bin/python tests/verify_orchestra_pi_rpc.py        # 13/13 PASS
PYTHONPATH=. .venv/bin/python tests/verify_child_sessions.py           # 5/5 PASS
PYTHONPATH=. .venv/bin/python tests/verify_orchestra_pi.py            # 6/6 PASS
PYTHONPATH=. .venv/bin/python tests/verify_status_cache.py            # PASS
PYTHONPATH=. .venv/bin/python tests/cancellation/test_rpc_cancellation.py  # PASS
PYTHONPATH=. .venv/bin/python tests/verify_workdir_inheritance.py      # 7/7 PASS
PYTHONPATH=. .venv/bin/python -c "from harbor_agents.orchestra_pi_tb2 import OrchestraPiTB2; print(OrchestraPiTB2.run.__qualname__)"
# → OrchestraPiRpc.run
```

## Next live candidate

`terminal-bench/prove-plus-comm` @ `laude-institute/terminal-bench-2@69671fbaac6d67a7ef0dfec016cc38a64ef7a77c`
Image: `alexgshaw/prove-plus-comm:20251031` (ubuntu:24.04 + Coq), workdir `/workspace`.
