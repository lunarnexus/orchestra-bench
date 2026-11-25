# RPC Parallel Multi-Round Trial Result

## Command (sanitized)

```
PYTHONPATH=. .venv/bin/harbor run -p tasks/orchestra-parallel-smoke -a harbor_agents.orchestra_pi_rpc:OrchestraPiRpc \
  -m vllm/LOADED --ak model_api=openai-completions --ae VLLM_BASE_URL=http://192.168.1.237:8000/v1 \
  --ae VLLM_API_KEY=<local-placeholder> -o results/orchestra-parallel-rpc --yes
```

## Outcome

- **Reward: 1.0** | **Exception: AgentTimeoutError** (300s) | **Wall: 321s**
- Agent phase: 301.9s (14:31:23 → 14:36:25). Orchestration complete at 14:35:30.
- Harness grace+quiet (55s) pushed completion to 302s — 2s over budget.

## Parallel Dispatch Evidence (parent native session)

| Time | Event |
|------|-------|
| 14:31:47.978Z | **Both** `orch_dispatch` calls share same timestamp (parallel, same model turn) |
| 14:33:07 | Parent: "Both subagents dispatched in parallel (part-a: d76306732609, part-b: 00f802f6de94)" |
| 14:33:30 | **RETURN**: "[orchestra: 2 subagents returned]" — both success, ~23s parallel runtime |
| 14:33:39 | Third `orch_dispatch`: concatenate into `/app/result.txt` |
| 14:34:34 | **RETURN**: third subagent success (55s) |
| 14:35:30 | Parent final: verification table + `BENCH_PARENT_DONE` |

## DB/Process Overlap

`pi.txt` (authoritative CLI): `active=2` at 14:33 → both subagents running simultaneously.

## Verdict

**Parallel multi-round workflow PROVEN**: two simultaneous dispatches → both returns → third dispatch → third return → parent verification → completion marker. Reward 1.0.

**Timeout**: 300s budget 2s insufficient. Startup+first-call ~104s, orchestration ~143s, grace+quiet 55s = 302s. No harness summary or Orchestra state collected (post-timeout).

## Artifacts

- Trial: `results/orchestra-parallel-rpc/2026-10-10__14-31-17/orchestra-parallel-smoke__sdb6MvS/`
- Parent session: present | Orchestra state/harness: absent (post-timeout) | Verifier: PASS

## Note

Parallel model inference may have competed with the concurrent recovery trial (9c1eb37a053e). Timing variance is expected; timeout root cause is budget arithmetic (302s needed vs 300s allocated), not inference contention.
