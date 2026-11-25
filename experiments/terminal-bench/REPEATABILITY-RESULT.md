# Repeatability — Sequential Recovery + Parallel (cached RPC adapter)

Both trials passed cleanly, sequentially, fresh containers, 300s budgets unchanged.

| Trial | Reward | Exceptions | Harness | Agent phase | CLI wall |
|---|---|---|---|---|---|
| Recovery | 1.0 | None | ok / exit 0 / settled | 137.6s | 2m 36s |
| Parallel | 1.0 | None | ok / exit 0 / settled | 157.5s | 2m 57s |

**Recovery** (blocked→recovery): intern dispatch 01:27:04 → fail return 01:27:26;
builder dispatch 01:27:32 → success return 01:28:02; final marker 01:28:08.

**Parallel** (two-overlapping→later): two dispatches same-timestamp 01:30:07;
"2 subagents returned" 01:30:46; third dispatch 01:30:52 → return 01:31:19; final 01:31:28.

**Status polling: zero in both trials.** Model relied solely on automatic returns;
completion-loop status cache was not exercised (differs from earlier cached runs).

Evidence:
- `results/orchestra-repeat-recovery/2026-10-11__01-26-44/orchestra-recovery-smoke__qNNENys/`
- `results/orchestra-repeat-parallel/2026-10-11__01-29-44/orchestra-parallel-smoke__4H4gVg5/`
- Prior: `COMPLETION-CACHE-RESULT.md`, `results/orchestra-{recovery,parallel}-cached/`

Command (both, sequential):
```
PYTHONPATH=. .venv/bin/harbor run -p tasks/<task> \
  -a harbor_agents.orchestra_pi_rpc:OrchestraPiRpc -m vllm/LOADED \
  --ak model_api=openai-completions \
  --ae VLLM_BASE_URL=http://192.168.1.237:8000/v1 --ae VLLM_API_KEY=vllm \
  -o results/<output-dir> --yes
```
