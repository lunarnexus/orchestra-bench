# RPC Adapter Checks

## Commands

```bash
# Offline verification (13 checks)
cd experiments/terminal-bench && PYTHONPATH=. .venv/bin/python tests/verify_orchestra_pi_rpc.py

# Import check
PYTHONPATH=. .venv/bin/python -c "from harbor_agents.orchestra_pi_rpc import OrchestraPiRpc; print(OrchestraPiRpc.name())"

# Harbor dry-run (selects orchestra-dispatch-smoke)
PYTHONPATH=. .venv/bin/harbor run -p tasks/orchestra-harbor-smoke \
  -a harbor_agents.orchestra_pi_rpc:OrchestraPiRpc -m vllm/LOADED --dry-run
```

## Timer settings (inherited from PiRpcHarness)

| Parameter | Default | Env override |
|---|---|---|
| Parent-done grace | 10s | `BENCH_PARENT_DONE_GRACE_SECONDS` |
| Orchestra quiet | 45s | `BENCH_ORCHESTRA_QUIET_SECONDS` |
| Child wait floor | `default_timeout`+120s | `BENCH_AUTO_CHILD_WAIT_SECONDS` |
| Finalize window | child wait floor | `BENCH_PARENT_FINALIZE_WINDOW_SECONDS` |
| `default_timeout` | 1500s (from `/opt/orchestra-config/config.yaml`) | — |

## Status/timeout seam

- `_status_from_orchestra_cli` → `/usr/local/bin/orchestra --config /opt/orchestra-config status --session-id pi:<id> --json`
- `_orchestra_default_timeout_seconds` → reads `default_timeout` from `/opt/orchestra-config/config.yaml`
- Authoritative child-status preserved (no silent degradation to event fallback)

## Potential live integration risks

1. **`pi --mode rpc` protocol drift**: Pi 0.99.2 RPC framing must match `JsonlEventFramer` expectations; a Pi upgrade could break the JSONL contract.
2. **NVM in non-login shell**: entrypoint uses `bash -c ". ~/.nvm/nvm.sh; ..."` — if nvm path changes, `pi` won't be found.
3. **Signal race**: SIGTERM to the entrypoint kills the child via `process.kill()`; if the child has already spawned subagent processes, they may orphan.
4. **Config dir conflict**: `/opt/pi-agent` (baked) + models.json write must not race with Pi's own config loading at startup.
5. **Artifact retention**: `/logs/agent/bench/` is created by the entrypoint; Harbor's post-run collection must include it (verify `environment_logs_dir` mapping).

## Stop condition

Offline checks + dry-run pass. No live trial executed. Next slice: live Harbor run with `vllm/LOADED`.
