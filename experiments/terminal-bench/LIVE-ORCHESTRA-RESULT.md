# LIVE-ORCHESTRA-RESULT

## Command (sanitized)
```bash
cd experiments/terminal-bench && \
PYTHONPATH=. .venv/bin/harbor run \
  -p tasks/orchestra-harbor-smoke \
  -a harbor_agents.orchestra_pi:OrchestraPi -m vllm/LOADED \
  --ak model_api=openai-completions \
  --ae VLLM_BASE_URL=http://<host>:8000/v1 --ae VLLM_API_KEY=<key> -y
```
## Timing (UTC)
| Phase | Duration |
|-------|----------|
| Env setup | 2.7s |
| Agent setup | 2.4s |
| Agent execution | 12.2s |
| Verifier | 0.9s |
| **Total process elapsed** | **40.5s** |
## Result
- **Reward: 1.0** | Exception: none | Exit: 0
- Verifier: `Exact file-content check: PASS`
- Artifacts: orchestra (3), native sessions (1)

## Wiring evidence
- **Model**: `harbor-endpoint/LOADED` (backend: `qwen3.8-27b-int8-w8a8`)
- **Tokens**: 9695 in / 167 out / 57 reasoning
- **Native session**: `agent/pi/sessions/2026-10-10T00-33-44-735Z_01a1233a-...jsonl`
- **Extension/tool load**: `orch_status` + `orch_dispatch` in `toolsAdded`
- **Orchestra artifact**: `agent/orchestra/state/orchestra.db` (SQLite, sessions table)
- **No dispatch**: model used only `write` + `bash`; no `orch_dispatch` invoked

## Verdict
**PASS** — VLLM resolver, upload path, NVM command, model_api, artifact capture all verified live.
Job path: `jobs/2026-10-10__00-33-36/`
