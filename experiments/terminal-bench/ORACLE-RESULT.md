# ORACLE-RESULT — pi-session-smoke

One oracle trial (reference solution + verifier) run against the approved
fixture. No model calls, no credentials.

## Command

```bash
cd /home/james/workspace/orchestra-bench/experiments/terminal-bench
.venv/bin/harbor run -p tasks/pi-session-smoke -a oracle -o results/pi-session-smoke-oracle --yes
```

## Version

- harbor: `0.24.0` (isolated `.venv/bin/harbor`, CPython 3.12.3)
- Docker daemon: accessible (server `29.6.1`)

## Result

| Field | Value |
|-------|-------|
| Trials | 1 |
| Exceptions | 0 |
| Reward (mean) | `1.0` |
| Harbor exit code | `0` |
| Total runtime | ~31s |

## Job paths

- Job dir: `results/pi-session-smoke-oracle/2026-10-09__22-13-44/`
- Job result: `results/pi-session-smoke-oracle/2026-10-09__22-13-44/result.json`
- Trial dir: `results/pi-session-smoke-oracle/2026-10-09__22-13-44/pi-session-smoke__bTPNbW7/`
- Trial result: `.../pi-session-smoke__bTPNbW7/result.json`
- Reward file: `.../pi-session-smoke__bTPNbW7/verifier/reward.txt` → `1`
- Verifier stdout: `.../pi-session-smoke__bTPNbW7/verifier/test-stdout.txt`
- Oracle log: `.../pi-session-smoke__bTPNbW7/agent/oracle.txt`
- task_checksum: `736942f2e59bedb345d3eb043b5fd22983f8dabb5fe911ca52d3e66b5bb0f436`

## Verification evidence

- `verifier/reward.txt` = `1`
- `verifier/test-stdout.txt` = `Exact file-content check: PASS`
- trial `result.json` → `verifier_result.rewards.reward = 1.0`, `exception_info = null`
- All phases completed with timestamps (no setup/agent/verifier failure):
  - environment_setup 22:13:45 → 22:14:01
  - agent_setup 22:14:01 → 22:14:01
  - agent_execution 22:14:01 → 22:14:02
  - verifier 22:14:03 → 22:14:04

## Limitations

- Single oracle trial only (reference solution path), not an agent/model trial;
  confirms the fixture + verifier contract, not agent behavior.
- No model/credential path exercised (oracle agent, `model_name = null`).
- Generated artifacts under `results/` are git-ignored; this file and the
  fixture remain tracked.
