# Harbor Orchestra Adapter

## Image

`orchestra-pi-harbor:local` — sha256:7a834e4f569dc7507b46fb7cbf2528524008a7d97458c608f2a413d3609b8b1b
Pi 0.99.2, Orchestra 0.1.0+g3256d30, secret-clean. Prebuilt snapshot; no Dockerfile build.

## Dry-run

```
cd experiments/terminal-bench
PYTHONPATH=. .venv/bin/harbor run \
  -p tasks/orchestra-harbor-smoke \
  -a harbor_agents.orchestra_pi:OrchestraPi \
  -m vllm/LOADED --dry-run
```

> **Policy note**: `vllm/LOADED` is the required model selection per the binding policy in DECISIONS.md. The earlier dry-run used `openai/LOADED` (Harbor routing alias for the same vllm endpoint); that was a historical artifact, not an approval of public-provider routing.

Result: `Dry run OK — 1 trial(s); nothing was run.`
Selected task: `orchestra-bench/orchestra-harbor-smoke` (not pi-session-smoke).

## Task config

`[task] name = "orchestra-bench/orchestra-harbor-smoke"` — required by Harbor 0.24.0 `PackageInfo` schema (`ORG_NAME_PATTERN`: `org/name`).

## Artifact mapping (container → trial)

| Container path | Trial path |
|---|---|
| `/logs/agent/pi/sessions/` | `agent/pi/sessions/` (Pi session JSON) |
| `/logs/agent/orchestra/state/` | `agent/orchestra/state/` |
| `/logs/agent/orchestra/logs/` | `agent/orchestra/logs/` |

Agent copies `/opt/orchestra-state` → `/logs/agent/orchestra/state/` and
`/opt/orchestra-logs` → `/logs/agent/orchestra/logs/` post-run.

## Known lifecycle limitation

Pi runs in `--print --mode json` single-shot mode. This does not support
multi-turn delegated subagent completion. End-to-end delegated workflow is
NOT validated; only the print-lifecycle smoke path is exercised.
