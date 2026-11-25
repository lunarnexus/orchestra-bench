# RPC Spike Handoff — recovery from failed worker eab5e7605779

## Predecessor status

Worker eab5e7605779 ran 11:45–11:59 UTC (14 min), exit 0, **0 bytes stdout**.
No files created or modified during that window. No trial launched. No active Harbor jobs.
The empty result is a protocol failure, not proof of trial failure. **The RPC spike is entirely unstarted.**

## Exact inventory of experimental files (as of recovery)

| Path | State |
|---|---|
| `harbor_agents/orchestra_pi.py` | Complete print adapter (NVM + custom provider). Last modified Oct 10 01:05. |
| `harbor_agents/__init__.py` | Package init. |
| `tasks/orchestra-dispatch-smoke/task.toml` | Task fixture for RPC spike (name=`orchestra-bench/orchestra-dispatch-smoke`). |
| `tasks/orchestra-dispatch-smoke/instruction.md` | "Dispatch a subagent to write `orchestra-harbor-ok` to `/app/result.txt`." |
| `tasks/orchestra-dispatch-smoke/environment/` | Empty dir (required by Harbor). |
| `bench/harnesses/pi_rpc.py` | Reference RPC harness (JSONL framing, Orchestra status, child-wait). |
| `results/orchestra-harbor-smoke-live/` | Two prior print-adapter trials (both failed pre-model). |
| `ADAPTER-FIX.md` | Print adapter fix doc. |
| `HARBOR-ORCHESTRA-ADAPTER.md` | Print adapter doc. |
| `DECISIONS.md` | Binding decisions incl. model/provider policy. |

**No `orchestra_pi_rpc.py`, no `RPC-SPIKE-RESULT.md`, no dispatch-smoke results dir.**

## Known blocker from print adapter (carries to RPC)

Last live trial (`2026-10-10__00-09-57`) failed at `orchestra_pi.py:78`:
`ValueError: model_api requires an explicitly configured base URL`.

Root cause: `vllm/LOADED` → Harbor resolves `configured_base_url` from `VLLM_BASE_URL`
(adapter's `MODEL_CONNECTION.base_url_envs`), but the trial passed `--agent-env OPENAI_BASE_URL=...`.
No base URL found → exception before model call.

**Fix (minimal):** use `openai/LOADED` for the parent model label (resolves `OPENAI_BASE_URL`
correctly) OR pass `--agent-env VLLM_BASE_URL=... --agent-env VLLM_API_KEY=...` with `vllm/LOADED`.
The adapter's `_build_custom_models_json` still injects the `vllm` provider entry for subagents.

## RPC spike scope (from request.json)

1. Create isolated RPC adapter (`harbor_agents/orchestra_pi_rpc.py`) alongside print adapter.
   - Use `pi --rpc` mode (JSONL stdin/stdout) like `bench/harnesses/pi_rpc.py`.
   - Preserve NVM sourcing, vllm/LOADED config, Orchestra extension from `/opt/pi-agent`.
   - Support async dispatch/return lifecycle (not `--print` single-shot).
2. No-model checks: RPC command framing, delayed return, failure→redispatch,
   child-active prevents exit, TERM forwards/captures.
3. ONE live trial with `tasks/orchestra-dispatch-smoke` using local vllm endpoint.
4. Write `RPC-SPIKE-RESULT.md` ≤60 lines.

## Next smallest action

1. Fix model-label resolution: change trial command to `openai/LOADED` (same env vars,
   resolves base URL) OR add `VLLM_BASE_URL`/`VLLM_API_KEY` to agent-env.
2. Create `harbor_agents/orchestra_pi_rpc.py` subclassing `OrchestraPi`, overriding
   `run()` to use `pi --rpc` with JSONL event framing (reuse patterns from `pi_rpc.py`).
3. Run offline import + dry-run check.
4. Run one live trial with `orchestra-dispatch-smoke`.
