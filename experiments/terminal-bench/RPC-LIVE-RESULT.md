# RPC Live Trial Result

## Command (sanitized)

```
PYTHONPATH=. .venv/bin/harbor run -p tasks/orchestra-dispatch-smoke -a harbor_agents.orchestra_pi_rpc:OrchestraPiRpc \
  -m vllm/LOADED --ak model_api=openai-completions --ae VLLM_BASE_URL=http://192.168.1.237:8000/v1 \
  --ae VLLM_API_KEY=<redacted> -o results/orchestra-rpc-live --yes
```

## Outcome

- **Reward: 1.0** (verifier PASS) | **Exception: AgentTimeoutError** (120s) | **Wall: 149s**
- **API routing: local** (harbor-endpoint/LOADED → VLLM_BASE_URL, no public provider)

## Orchestration evidence (parent session timestamps)

| Time | Event |
|------|-------|
| 12:28:23 | `orch_dispatch`: "orchestra dispatched: intern dbe79212034d" |
| 12:28:43 | Orchestra return: "[orchestra: intern dbe79212034d success]" |
| 12:28:48 | Parent: "✅ Complete. The subagent successfully wrote /app/result.txt" |

Subagent runtime: ~20s. Parent continuation: ~5s. Total orchestration: ~35s.

## Harness timer

After second `agent_settled`, `_parent_doneish_seen`=False (requires `BENCH_PARENT_DONE`
sentinel; real model won't emit it). Harness looped in `parent_not_done` until SIGTERM.
**Timer waiting: ~75s.** Grace (10s) and quiet (45s) never reached. The old completion
rule does NOT work within Harbor without the sentinel — degrades to "wait until killed."

## Authoritative CLI status

`pi.txt`: `waiting for children: active=1` — CLI at `/usr/local/bin/orchestra --config
/opt/orchestra-config` was queried, reported active children. No fallback triggered.

## Artifacts

Parent session: present | Orchestra state/logs: absent (post-timeout) | Harness events: present (606) | summary.json: absent (killed)

## Verdict

Delegated workflow **completed successfully**: dispatch → subagent → return → parent continuation → file written.
Harness cannot self-report completion without the sentinel (timeout expected). Completion-detection gap, not orchestration failure.
