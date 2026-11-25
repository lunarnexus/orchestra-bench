# ADAPTER-VERIFICATION

## Scope
`experiments/terminal-bench/harbor_agents/orchestra_pi.py` + `tests/verify_orchestra_pi.py`

## Change
Added `MODEL_CONNECTION = ModelConnectionSpec(passthrough=True, api_key_envs=("VLLM_API_KEY",), base_url_envs=("VLLM_BASE_URL",))` to `OrchestraPi`.

## Exact assertions (offline, no model call)

| # | Check | Assertion |
|---|-------|-----------|
| 1 | Resolver (real property) | `access.provider=="vllm"`, `access.api_key==VLLM_KEY`, `access.configured_base_url==VLLM_URL`, `access.env=={"VLLM_API_KEY":key,"VLLM_BASE_URL":url}` |
| 2 | models.json content | `providers["harbor-endpoint"].apiKey=="$VLLM_API_KEY"`, `.baseUrl==VLLM_URL`, `.api=="openai-completions"`, `.models[0].id=="LOADED"` |
| 3 | Upload boundary | `_upload_config_text` called with `remote_path="/opt/pi-agent/models.json"` |
| 4 | Launch command | starts `. ~/.nvm/nvm.sh; `, contains `--provider harbor-endpoint --model LOADED`, `PI_CODING_AGENT_DIR=/opt/pi-agent`, `ORCHESTRA_CONFIG=/opt/orchestra-config`; env has `VLLM_API_KEY`/`VLLM_BASE_URL` |
| 5 | Artifact capture | `cp -r /opt/orchestra-state/*` + `cp -r /opt/orchestra-logs/*` with `2>/dev/null; true` |
| 6 | Missing key | `api_key=None` → `ValueError("…API-key environment-variable reference")` |
| 7 | Missing URL | `configured_base_url=None` → `ValueError("…explicitly configured base URL")` |
| 8 | Extension dir | `_BAKED_PI_CONFIG==/opt/pi-agent`, orch dirs unchanged |

## Command
```bash
cd experiments/terminal-bench && PYTHONPATH=. .venv/bin/python tests/verify_orchestra_pi.py
```

## Sanitized live command
```bash
VLLM_BASE_URL=http://<host>:8000/v1 VLLM_API_KEY=<key> \
  harbor run --agent orchestra-pi -m vllm/LOADED \
    --agent-env VLLM_BASE_URL=http://<host>:8000/v1 \
    --agent-env VLLM_API_KEY=<key> \
    --agent-arg model_api=openai-completions <task>
```

## Evidence
- Before: `model_connection` property patched (bypassed resolver); apiKey assertion was `$OPENAI_API_KEY` (wrong env name).
- After: real `resolve_model_connection()` exercised via `extra_env`; all 6 sections pass.
