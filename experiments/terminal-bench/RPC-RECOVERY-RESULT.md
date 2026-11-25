# RPC Failure-Recovery Trial Result

## Command (sanitized)

```
PYTHONPATH=. .venv/bin/harbor run -p tasks/orchestra-recovery-smoke -a harbor_agents.orchestra_pi_rpc:OrchestraPiRpc \
  -m vllm/LOADED --ak model_api=openai-completions --ae VLLM_BASE_URL=http://192.168.1.237:8000/v1 \
  --ae VLLM_API_KEY=<local-placeholder> -o results/orchestra-recovery-rpc --yes
```

## Outcome

- **Reward: 1.0** | **Exception: AgentTimeoutError** (180s) | **Wall: 200s**
- Agent phase 180.8s; harness killed before writing summary.

## Orchestration evidence (parent native session)

| Time | Event |
|------|-------|
| 14:14:57 | `orch_dispatch`: first subagent to read `/app/recovery-input.txt` |
| 14:15:26 | **RETURN (FAIL)**: `Status: blocked Verdict: blocked` — file not found |
| 14:15:35 | `orch_dispatch`: **different** continuation to write `/app/result.txt` |
| 14:16:46 | **RETURN (SUCCESS)**: `Status: complete Verdict: pass` — file written |
| 14:16:58 | Parent verifies with `od -c` (still in final turn at timeout) |

## Verdict

**Failure-recovery workflow PROVEN**: blocked return received, different continuation
dispatched, second subagent succeeded, parent continued. Reward 1.0.

**Timeout**: 180s inadequate for two-round workflow. Orchestration: ~120s.
Parent's final turn + harness wait exceeded budget. No `BENCH_PARENT_DONE` observed.

## Artifacts

- Trial: `results/orchestra-recovery-rpc/2026-10-10__14-14-33/orchestra-recovery-smoke__wvj98ub/`
- Parent session present (17 lines); Orchestra state/harness absent (post-timeout).
- `pi.txt`: `waiting for children: active=1` (authoritative CLI active).

## Next: 180s inadequate for two-round recovery; requires approval to enlarge.
