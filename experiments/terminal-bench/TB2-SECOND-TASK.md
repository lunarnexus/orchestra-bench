# TB2 Second Task Selection — prove-plus-comm

## Candidate

| Field | Value |
|---|---|
| Task | `terminal-bench/prove-plus-comm` |
| Registry ref | `laude-institute/terminal-bench-2@69671fbaac6d67a7ef0dfec016cc38a64ef7a77c` |
| Image | `alexgshaw/prove-plus-comm:20251031` (ubuntu:24.04 + Coq) |
| Workdir | `/workspace` (Dockerfile `WORKDIR /workspace`) |
| Budget | 1 CPU, 2G RAM, 10G storage, 900s agent, 900s verifier |
| Difficulty | easy (5 min expert) |
| Differentiator | workdir `/workspace` ≠ first task's `/app`; image base ubuntu:24.04 ≠ python:3.13-slim-bookworm |

## Adapter compatibility: NOT runnable unchanged

### Blocker 1: hardcoded `cd /app`

- `orchestra_pi_tb2.py:364` — entrypoint command: `f"cd /app && "`
- `orchestra_pi_rpc.py:203` — `HarborPiRpcHarness.start()`: `cwd="/app"`

Pi RPC process would start in `/app` (empty), but task files are in `/workspace`.
Agent could navigate, but initial cwd is wrong for the task's verifier expectations.

### Blocker 2: child-session catalog bypass

- `OrchestraPiTB2.run()` (lines 149–213) does **not** upload the rewritten
  agent catalog with `--session-dir /logs/agent/orchestra/child-sessions`.
- `OrchestraPiRpc.run()` lines 442–449 **does** upload it.
- `OrchestraPiTB2` extends `OrchestraPiRpc` but overrides `run()` entirely,
  dropping the catalog upload step.
- **Impact**: if a TB2 task delegates work via `orch_dispatch`, child Pi
  sessions are NOT routed to the dedicated capture dir. Child session capture
  is silently missed for delegated TB2 runs.
- **Non-delegated runs** (like break-filter) are unaffected.

### Non-blockers

- **Installer assumptions**: ubuntu:24.04 (Debian apt ✓), root ✓, internet
  for nvm/npm ✓. No conflict.
- **Task.toml schema**: TB2 registry uses `version = "1.0"` + `memory`/`storage`
  (string); Harbor accepts both (deprecated-field conversion in
  `harbor/models/task/config.py`). Requires adding `[task] name` section for
  discovery, same as break-filter conversion.
- **Image pull**: `alexgshaw/prove-plus-comm:20251031` from Docker Hub;
  no local build needed (pre-built image).

## Test command (if workdir blocker resolved)

```
PYTHONPATH=. .venv/bin/harbor run -p tasks/prove-plus-comm \
  -a harbor_agents.orchestra_pi_tb2:OrchestraPiTB2 -m vllm/LOADED \
  --ak model_api=openai-completions \
  --ae VLLM_BASE_URL=http://192.168.1.237:8000/v1 --ae VLLM_API_KEY=vllm \
  -o results/tb2-prove-plus-comm --yes
```

Prerequisite: convert registry task.toml to Harbor schema (add `[task] name`,
`schema_version = "1.1"`, `memory_mb`/`storage_mb`), copy `environment/` and
`instruction.md`, create `tests/` dir.

## Exact blocker

`orchestra_pi_tb2.py:364` and `orchestra_pi_rpc.py:203` hardcode `cd /app` /
`cwd="/app"`. Task workdir is `/workspace`. Fix: parameterize workdir from
task config (Harbor `Task.workdir` or Dockerfile `WORKDIR`) instead of
hardcoding.
