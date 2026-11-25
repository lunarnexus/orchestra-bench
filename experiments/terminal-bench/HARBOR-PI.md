# Harbor Pi inspection

Source revision: `harbor-framework/harbor@d5ac1be17f575852eaf4fffc4072fd18481c209b` (main resolved through GitHub API). Exact raw Python was inspected because web extraction flattened code and removed part of the shell pipeline.

## Native session capture

`src/harbor/agents/installed/pi.py:435–456` creates the session directory under `environment_logs_dir / pi/sessions`, passes `--session-dir`, and launches:

```text
pi --print --mode json --session-dir <directory> ... <instruction>
2>&1 </dev/null | grep -v '"type":"message_update"' | stdbuf -oL tee <pi.txt>
```

Thus `pi.txt` combines stdout/stderr and filters streaming message updates; it is not an unfiltered process recording. Native JSONL files are the primary debugging record, and should be retained alongside console output. Session persistence still requires a runtime check.

`pi.py:460+` parses native sessions after log collection and writes `trajectory.json`. The loader chooses the newest session file and converts the active branch; preserve all native files, not only the derived trajectory. Do not put parent and subagent files into one folder and assume newest means parent.

## Log collection

`src/harbor/models/trial/paths.py:39–46`: agent logs default to `/logs/agent`, mirrored to the trial's `agent/` directory.

`src/harbor/trial/trial.py:669–711`: mounted environments prepare logs for the host; non-mounted environments download the agent log directory. Include/exclude filters are honored. `_sync_agent_output` downloads logs before populating agent context.

Keep Orchestra state/run artifacts and subagent native sessions under the collected agent log tree, with explicit parent/subagent separation. Runtime config containing secrets should not be archived indiscriminately.

## Setup/config hooks

- `BaseInstalledAgent.setup(environment)` calls the integration's `install(environment)` (`base.py:1125+`). A custom subclass can add Orchestra installation and configuration without modifying benchmark task environments.
- `exec_as_agent(environment, command, env=None, cwd=None, timeout_sec=None)` delegates execution to the task environment (`base.py:1071+`). `_exec` prepends `set -o pipefail` and raises on nonzero status; Pi pipeline failures are not silently hidden by tee.
- Pi chooses `/tmp/harbor-pi-agent` through `PI_CODING_AGENT_DIR` when custom endpoint or MCP configuration is needed (`pi.py:397–410`). Orchestra's extension/config must use the same effective directory.
- Generic installed-agent options include version, prompt template, and config. A generic config field does not establish Pi-specific support for arbitrary Orchestra setup.
- The stock Pi run takes one instruction and closes stdin with `/dev/null`. It does not expose a persistent command-input channel. Slash-command and delayed-return semantics are assigned to a separate researcher; findings pending.

## First fixture

`tasks/pi-session-smoke/` is a minimal local Harbor-format task: write one exact output file, then verify its bytes. It isolates file execution and session preservation from Orchestra workflow complexity.

Checks performed: task TOML parses with Python `tomllib`; both shell scripts pass `bash -n`. Harbor schema validation, container execution, oracle execution, Pi session retention, slash commands, and model calls have not run.

Proposed first runtime command after dependency/provider approval (use `vllm/LOADED` per DECISIONS.md model/provider policy):

```bash
harbor run -p experiments/terminal-bench/tasks/pi-session-smoke \
  -a pi -m vllm/LOADED --ak version=<pinned-pi-version> -n 1
```

Inspect the complete native JSONL in trial `agent/pi/sessions/` and compare it with `agent/pi.txt`. Do not treat reward 1 as proof that session capture is complete.
