# DELEGATED-RESULT — orchestra-dispatch-smoke

## Command (sanitized)
```bash
cd experiments/terminal-bench && PYTHONPATH=. .venv/bin/harbor run \
  -p tasks/orchestra-dispatch-smoke \
  -a harbor_agents.orchestra_pi:OrchestraPi -m vllm/LOADED \
  --ak model_api=openai-completions \
  --ae VLLM_BASE_URL=http://<host>:8000/v1 --ae VLLM_API_KEY=<key> -y
```

## Timing: env 3.0s | setup 2.9s | agent 24.3s | verifier 1.5s | **total 46.6s**

## Result
- **Reward: 0.0** | Exception: none | Verifier: FAIL

## Dispatch lifecycle
| Check | Status |
|-------|--------|
| Native `orch_dispatch` tool call | **YES** (role=builder, taskLabel="write result.txt") |
| Worker spawned + started | **YES** (run=d9e756cfea39, pid=494, status=running) |
| Worker completed | **NO** (no run.completed event) |
| Report delivered to parent | **NO** |

## Root cause
Parent pi exited (stopReason=stop) after dispatch. `--print` mode terminates on
model stop; Orchestra non-blocking dispatch requires parent alive for subagent
return. Worker killed with parent before completing.

## Config change
Added `vllm` provider entry to models.json alongside `harbor-endpoint` so child
catalog `vllm/LOADED` resolves. Override in `harbor_agents/orchestra_pi.py`.

## Artifacts
- Job: `jobs/2026-10-10__01-05-52/orchestra-dispatch-smoke__bFecyXx/`
- Events: `agent/orchestra/state/runs/d9e756cfea39/events.jsonl`
- Trajectory: `agent/trajectory.json`

## Verdict
**FAIL** — Dispatch invoked correctly (tool call + worker spawn), but lifecycle
broken: parent exits before subagent completes in `--print` mode. Known lifecycle
gap, not a config/model issue.
