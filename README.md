# orchestra-bench

Container-isolated benchmark for comparing agent harnesses and measuring whether Orchestra improves parent/child agent work.

## Operations Summary

Extensive testing has shown some fairly obvious things.

- Smaller "dumber" models need more help to accomplish complex tasks, more guardrails, more workflow structure, more extensive planning.  
- Larger models don't need as much of these things if you're only concerned about the end result, and trust the model to pick any solution that works. 
- If you have specific security concerns, specific structure/architecture, or compliance needs, guardrails and workflow become more important again regardless of model size.  

- Orchestra was originailly designed with small models in mind, so LOTs of hints and guardrails were put in place.  This isn't needed with larger models, so features like auto_verify can be turned off with a sacrifice in output quality.



## Public commands

Use the root commands:

```bash
./01-start
./02-run
./03-results
./04-debug
```

The `scripts/` directory contains compatibility wrappers for the same commands.

## Start

```bash
./01-start
```

Builds/recreates the benchmark container from the latest `orchestra2` branch and syncs runtime config for Pi/Orchestra and other harnesses.

Orchestra uses its repository defaults. Optionally place files under `config/orchestra/` to override them: the entire directory is copied recursively over the installed defaults, preserving file contents. You can override any files, including `agent-catalog.yaml`, `harnesses.yaml`, `config.yaml`, and `prompts.yaml`, or add supporting files. An empty directory uses defaults only.

Automatic Pi runs wait for the session's queued/running jobs to finish, the consolidated Orchestra return to arrive, and the parent to settle before grading. Completion checks read Orchestra's queue directly.

## Run

List tasks:

```bash
./02-run --list
```

Manual Pi task run:

```bash
./02-run pi smoke-dependent-setup-chain
```

Automatic task or suite run:

```bash
./02-run --auto smoke-dependent-setup-chain
./02-run --auto smoke
./02-run --auto pi smoke-dependent-setup-chain
```

Automatic targets accept substrings of task IDs or suite names: `./02-run --auto normal` selects the normal tasks. Exact task IDs and suite names take precedence; `all` runs every suite.

Automatic runs acquire an exclusive runner lock before syncing runtime configuration. A second launch fails with the active run's ID instead of overlapping it. Runtime snapshots are stored per run under `artifacts/<run-id>/runtime-config-sync.json`.

Launch automatic suites from the host. The host runs one task's agent phase at a time, restarts the existing runner container with a one-second stop timeout, then grades that task. Restarting clears orphaned servers while preserving installed dependencies, workspaces, and results. Reset failures stop the run before grading or advancing. Process snapshots and measured restart times are saved in each task's `artifacts/container-reset.json`; the initial clean-start reset is recorded under `artifacts/runner-resets/<run-id>/start.json`.

`--verbose` is intended to stream more run detail. Current known issue: `--auto` output still needs operator UX cleanup so default mode shows brief milestones and verbose mode is proven with real public-command testing.

## Results

Dashboard:

```bash
./03-results
./03-results dash --suite smoke
```

Single run:

```bash
./03-results run <run-id>
```

Run details include recorded parent orchestration observations: accepted dispatches, `orch_status` calls by action, and a timestamped timeline with transcript file/line references. Completion markers list acknowledged job IDs without a recorded return; unidentified jobs or incomplete evidence produce `unknown`. These observations describe recorded events, not process liveness or a behavioral grade. Functionality scores are unchanged.

Compare:

```bash
./03-results comp run:<run-id> suite:smoke
./03-results comp model:qwen3.6 model:qwen3.8 --suite smoke
```

Useful filters:

```bash
--suite smoke
--task smoke-dependent-setup-chain
--model qwen3.8
--harness pi
--result pass|fail|error
--notes text
--since -10m|10m|-2h|today|yesterday
--orchestra yes|no
--role builder
--filter model:qwen3.8,suite:smoke,result:pass
```

## Debug

Debug is separate from results and works on one run at a time:

```bash
./04-debug <run-id> orch
./04-debug <run-id> full
./04-debug <run-id> raw
```

Views:

- `orch` — parent/orchestrator session only.
- `full` — parent + children sessions in chronological order.
- `raw` — raw session/debug artifacts.

Debug output can contain prompts, tool output, model text, file paths, and other sensitive run data. Treat run artifacts as sensitive.

## Result ownership repair

New runs should be host-deleteable. If old result dirs are root-owned from earlier bugs, repair them with:

```bash
find results -mindepth 1 -maxdepth 1 -user root -exec chown -R "$(id -u):$(id -g)" {} +
```

## Current state

Core runtime regressions fixed:

- manual task runs sync container workspace back before grading
- harness startup failures are result errors and skip grading
- runtime config sync is outside public `results/`
- Orchestra catalog/runtime extension sync works with current Pi
- result trees are normalized to host ownership
- V2 scoring/reporting/task migration is mostly implemented

Known remaining issue:

- `02-run --auto` output/verbose behavior still needs real operator acceptance work.
