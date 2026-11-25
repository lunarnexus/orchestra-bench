# OrchestraPi Adapter Fix

## Root cause

Harbor trial exit 127: `pi: command not found` (non-login shell, no NVM) + custom endpoint
unreachable (forced `/opt/pi-agent` config had no `models.json`, bypassing Harbor's
`model_api` routing).

## Fix applied (2 corrections)

File: `experiments/terminal-bench/harbor_agents/orchestra_pi.py`

### 1. NVM sourcing

- `get_version_command()`: `"pi --version"` → `". ~/.nvm/nvm.sh; pi --version"`
- `run()` command: prefixed with `". ~/.nvm/nvm.sh; "`

### 2. Custom provider via `model_api`

- `run()` now calls inherited `_build_custom_models_json(access, model_id)` to build
  the `harbor-endpoint` provider config (api=`openai-completions`, baseUrl from
  `OPENAI_BASE_URL` env, apiKey from `OPENAI_API_KEY` env ref).
- New `_write_baked_models_json()` writes `models.json` to `/opt/pi-agent/models.json`
  (the baked config dir), preserving the Orchestra extension.
- Provider in the `pi` CLI is set to `harbor-endpoint` (the `_CUSTOM_PROVIDER` constant).
- `PI_CODING_AGENT_DIR=/opt/pi-agent` unchanged — extension config stays present.

## Offline verification

Command:
```
cd experiments/terminal-bench && PYTHONPATH=. .venv/bin/python tests/verify_orchestra_pi.py
```

Checks (all PASS):
1. `get_version_command()` sources NVM
2. `_build_custom_models_json()` → provider=`harbor-endpoint`, api=`openai-completions`, baseUrl=`http://192.168.1.237:8000/v1`
3. `PI_CODING_AGENT_DIR=/opt/pi-agent` (Orchestra extension preserved)
4. `models.json` target = `/opt/pi-agent/models.json`
5. `run()` command starts with NVM, uses `--provider harbor-endpoint --model LOADED`
6. No public OpenAI route; only local endpoint

## Sanitized live retry command

```bash
cd /home/james/workspace/orchestra-bench/experiments/terminal-bench
PYTHONPATH=. .venv/bin/harbor run \
  -p tasks/orchestra-harbor-smoke \
  -a harbor_agents.orchestra_pi:OrchestraPi \
  -m vllm/LOADED \
  --ak model_api=openai-completions \
  --agent-env OPENAI_BASE_URL=http://192.168.1.237:8000/v1 \
  --agent-env OPENAI_API_KEY=<placeholder:vllm> \
  -o results/orchestra-harbor-smoke-live \
  --yes
```

Note: `--ak model_api=openai-completions` is required (same as plain-Pi run). The
`OrchestraPi` adapter now reads `self.options.model_api` via the inherited
`_build_custom_models_json()` path.

## Stop condition

Offline checks pass. No live retry executed. Separate handoff must verify safe local
route before running the live command.
