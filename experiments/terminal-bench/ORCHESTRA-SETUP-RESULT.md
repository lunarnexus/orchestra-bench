# Orchestra Setup Result — Host-Directory Checks

Source revision: `3256d303cec9ab29eacf89fd926e9ae35a407c9b` (git HEAD of /home/james/workspace/orchestra)

## Completed checks (host directory)

All four checks were run with `ORCHESTRA_CONFIG=<sandbox>/pi-agent/orchestra` (directory, not file) and the **global** extension at `/home/james/.hermes/node/lib/node_modules/@earendil-works/pi-coding-agent/`.

| Check | Session ID | Result |
|-------|-----------|--------|
| `/orch help` | orch-dirconfig | success; extension loaded, help text emitted |
| `/orch doctor` | orch-doctor-test | success; all checks ok |
| `/orch roles` | orch-roles-test | success; 6 enabled roles listed |
| `/orch off` | orch-off-test | success; "Orchestra tools hidden for this session" |

### Doctor isolation proof

`/orch doctor` confirmed full isolation — no global state touched:

```
config: ok :: .../sandbox/pi-agent/orchestra/config.yaml
agent_catalog: ok :: .../sandbox/pi-agent/orchestra/agent-catalog.yaml
database: ok :: .../sandbox/state/orchestra.db
log_dir: ok :: .../sandbox/logs
roles:enabled: ok :: 6 enabled roles configured
```

### Config used

`experiments/terminal-bench/sandbox/pi-agent/orchestra/config.yaml`:
```yaml
state_dir: /home/james/workspace/orchestra-bench/experiments/terminal-bench/sandbox/state
log_dir: /home/james/workspace/orchestra-bench/experiments/terminal-bench/sandbox/logs
default_timeout: 1500
mode: 'orchestrate'
turn_limit: 50
soft_timeout: 1200
retention_days: 90
concurrency:
  global: 6
  per_session: 3
auto_verify: false
```

## NOT DONE

- **Harbor container installation** — NOT DONE. No Dockerfile, no container build, no version pin of orchestra CLI inside a container.
- **`/orch on`** — NOT DONE.
- **`/orch orchestrate`** — NOT DONE.

## Validity caveat

The global extension was used per the handoff instructions. This does **NOT** validate isolated extension discovery (i.e., Pi discovering the extension from `PI_CODING_AGENT_DIR` without a pre-installed global copy). The `orch-help-output.json` file on disk contains an error from a prior attempt (session `orch-setup-smoke`) using `PI_CODING_AGENT_DIR`; the successful run used the global extension and its output was not captured to that file.

## Repeatability gaps

1. No Dockerfile or container build recipe.
2. No version pin of the orchestra CLI.
3. `ORCHESTRA_CONFIG` must point to the **directory** containing `config.yaml`, not the file itself (CLI validates `--config` as directory).
4. Native session JSONL not confirmed for command-only runs (known bug in docs/KNOWN_BUGS.md); captured outputs are the JSON event stream from stdout.

## Next slice

Actual Harbor sandbox installation with:
- Isolated extension/config (no global extension dependency)
- Container build with pinned orchestra CLI version
- `/orch on` and `/orch orchestrate` exercised inside the container
