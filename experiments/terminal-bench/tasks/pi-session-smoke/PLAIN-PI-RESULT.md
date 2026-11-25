# PLAIN-PI-RESULT — pi-session-smoke

One plain-Pi (model-backed) Harbor trial. No Orchestra, no lifecycle debugging.

## Command — historical

> **Annotated per model/provider policy (DECISIONS.md)**: `openai/LOADED` was the Harbor routing provider name used for this trial. It mapped to the local vllm endpoint (`http://192.168.1.237:8000/v1`), not a public OpenAI call. Retained as evidence of what was actually executed. Prospective retries must use `vllm/LOADED`.

```bash
cd /home/james/workspace/orchestra-bench/experiments/terminal-bench
.venv/bin/harbor run \
  -p tasks/pi-session-smoke \
  -a pi \
  -m openai/LOADED \
  --ak version=0.99.2 \
  --ak model_api=openai-completions \
  --agent-env OPENAI_BASE_URL=http://192.168.1.237:8000/v1 \
  --agent-env OPENAI_API_KEY=<redacted> \
  -o results/pi-session-smoke-plain-pi \
  --yes
```

## Versions

| Component | Version |
|-----------|---------|
| harbor | 0.24.0 |
| Pi (container) | 0.99.2 |
| Python | CPython 3.12.3 (host) / 3.12-slim (container) |
| Node (container) | v22.23.3 (via nvm) |

## Model / Provider

- Model: `LOADED` (vllm alias for `qwen3.8-27b-int8-w8a8`)
- Provider (Harbor routing): `openai` (maps to documented vllm endpoint)
- Provider (Pi in-container): `harbor-endpoint`
- Base URL: `http://192.168.1.237:8000/v1` (from `config/pi/models.json`)
- API style: `openai-completions`
- API key: documented placeholder (sanitized above)
- Source: `config/pi/models.json` + `config/orchestra/agent-catalog.yaml`

## Result

| Field | Value |
|-------|-------|
| Trials | 1 |
| Exceptions | 0 |
| Reward | 1.0 |
| Harbor exit code | 0 |
| Total runtime | 1m 41s |
| Agent execution | ~8s (22:24:59 → 22:25:07) |
| Verifier | PASS (`Exact file-content check: PASS`) |

## Job paths

- Job dir: `results/pi-session-smoke-plain-pi/2026-10-09__22-23-42/`
- Trial dir: `.../pi-session-smoke__Thxjwda/`
- Trial result: `.../pi-session-smoke__Thxjwda/result.json`
- Reward file: `.../pi-session-smoke__Thxjwda/verifier/reward.txt` → `1`
- Verifier stdout: `.../pi-session-smoke__Thxjwda/verifier/test-stdout.txt`
- Native Pi JSONL: `.../pi-session-smoke__Thxjwda/agent/pi/sessions/2026-10-09T22-25-01-907Z_01a122c5-0dd0-72c2-be94-27e71afb26a1.jsonl`
- Filtered console log: `.../pi-session-smoke__Thxjwda/agent/pi.txt`
- Trajectory (ATIF): `.../pi-session-smoke__Thxjwda/agent/trajectory.json`
- task_checksum: `736942f2e59bedb345d3eb043b5fd22983f8dabb5fe911ca52d3e66b5bb0f436`

## Session retention analysis

### Native Pi JSONL (authoritative session record)

Tree-structured, append-only. Each entry has `id` + `parentId` forming a linked list.

| Record type | Retained | Evidence |
|-------------|----------|----------|
| Session header (id, version, cwd) | Yes | Line 1 |
| Model change (provider, modelId) | Yes | Line 2: `harbor-endpoint` / `LOADED` |
| System prompt (full sections) | Yes | Line 3 |
| User prompt | Yes | Line 4: full instruction text |
| Assistant messages (thinking + tool calls + text) | Yes | Lines 5, 7, 9: 3 assistant turns |
| Tool results | Yes | Lines 6, 8: write + bash results |
| Final completion (text) | Yes | Line 9: "Done. Wrote..." |
| Usage per model call | Yes | Each assistant message has `usage: {input, output, cacheRead, cacheWrite, reasoning, totalTokens, cost}` |
| Response metadata | Yes | `responseId`, `responseModel`, `stopReason`, `rawStopReason`, `thinkingLevel` |

### Filtered console log (pi.txt — streaming event log)

Linear event stream from `pi --print --mode json`, filtered by `grep -v '"type":"message_update"'`.

| Record type | Retained |
|-------------|----------|
| Session header | Yes |
| agent_start / agent_end / agent_settled | Yes |
| turn_start / turn_end | Yes |
| message_start / message_end | Yes |
| tool_execution_start / tool_execution_end | Yes |
| tool_execution_update (partial results) | Yes |
| User prompt | Yes |
| Assistant messages (full) | Yes |
| Tool results | Yes |
| Final completion | Yes |
| Usage | Yes (in message_end events) |

### Distinction: native session vs filtered output

- **Native JSONL**: tree of finalized message events only (7 lines). No intermediate streaming state. This is Pi's durable session store.
- **Filtered console (pi.txt)**: linear event log with streaming granularity (message_start → content → message_end, tool_execution_start → update → end). Includes lifecycle events (agent_start, turn_start, agent_settled) not in the JSONL. This is what Harbor captures from stdout.

Both retain the full conversation, tool records, final completion, and usage. The JSONL is the canonical session; pi.txt is the observability log.

## Usage summary (from trajectory.json)

| Metric | Value |
|--------|-------|
| Total prompt tokens | 5,164 |
| Total completion tokens | 169 |
| Total cached tokens | 0 |
| Reasoning tokens | 63 |
| Pi total tokens | 5,333 |
| Total steps | 4 |
| Cost | $0 (local vllm) |

## Residual gaps

- Single trial; no statistical confidence on model reliability.
- Provider name mapped from `vllm` → `openai` for Harbor routing (same endpoint, model, API); documented in command above.
- No `--thinking` level set (default `off`); reasoning tokens still present (63) because the model emits them regardless.
- Cost tracking reports $0 (local server); not meaningful for benchmarking.
- No multi-turn or tool-error path exercised.
