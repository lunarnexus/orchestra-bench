# Research: Why Smoke Children Have No Collected Native Pi JSONL

## Evidence Unit

Why do Orchestra-dispatched child Pi sessions not appear in collected `agent/pi/sessions/`?

## Root Cause: Session Directory Mismatch

**Children write sessions to `/opt/pi-agent/sessions/`, not `/logs/agent/pi/sessions/`.**

### Launch Flag Analysis

| Process | Exact Command | Session Location |
|---------|--------------|-----------------|
| Parent | `pi --mode rpc --session-dir /logs/agent/pi/sessions --provider harbor-endpoint --model LOADED` | `/logs/agent/pi/sessions/` ✓ collected |
| Children | `pi --session-id orchestra-worker-{run_id} --model vllm/LOADED -p {prompt}` | `/opt/pi-agent/sessions/` ✗ NOT collected |

### Code Path (pinned source)

1. **Parent launch** — `harbor_agents/orchestra_pi_rpc.py:209-212`:
   ```
   PI_CODING_AGENT_DIR=/opt/pi-agent ORCHESTRA_CONFIG=/opt/orchestra-config
   pi --mode rpc --session-dir /logs/agent/pi/sessions --provider ... --model ...
   ```

2. **Child command template** — `bundles/orchestra-config/agent-catalog.yaml` (harness_configs.pi.command):
   ```yaml
   - pi
   - --model
   - '{model}'
   - -p
   - '{prompt}'
   ```

3. **Session ID injection** — `src/orchestra/harnesses/subprocess.py:88-97` (`_with_pi_worker_session`):
   - Strips `--no-session` if present
   - Adds `--session-id orchestra-worker-{run_id}` if no `--session`/`--session-id` already
   - Does NOT add `--session-dir`

4. **Child env inheritance** — `src/orchestra/harnesses/common.py:35-64` (`worker_subprocess_env`):
   - Starts with `dict(env or os.environ)` → inherits `PI_CODING_AGENT_DIR=/opt/pi-agent`
   - Pi's default session dir = `{PI_CODING_AGENT_DIR}/sessions/` = `/opt/pi-agent/sessions/`

5. **Artifact capture** — `harbor_agents/orchestra_pi_rpc.py:257-262`:
   - Copies `session_dir` (i.e. `/logs/agent/pi/sessions/`) → `/logs/agent/pi/sessions/` (self-copy, no-op)
   - Copies `/opt/orchestra-state` → `/logs/agent/orchestra/state`
   - Does NOT copy `/opt/pi-agent/sessions/`

### Sessions Are NOT Disabled

`PiHarness` uses `worker_session_mode = "pi"` (not `"none"`). Children DO get `--session-id` and DO write session files. They just write to the wrong directory for collection.

## Reviewer's "Copy All *.jsonl" Suggestion — Insufficient

Copying all `*.jsonl` from `/logs/agent/pi/sessions/` would only find the parent's session. Children's sessions are in a completely different directory (`/opt/pi-agent/sessions/`).

## Latest Repeat-Parallel (4H4gVg5): All 3 Returns Present

The parent native JSONL at `results/orchestra-repeat-parallel/.../agent/pi/sessions/` contains all 3 child return messages as user-role entries:
- `0f7f86a73cdf` (batch 1, with a74eeebea503)
- `a74eeebea503` (batch 1)
- `632f8a552caa` (batch 2, separate)

The prior "missing third return" finding was specific to the earlier `eqEp9Fh` run and does NOT generalize.

## Minimal Scoped Experimental Fix

**Config-only change** to `bundles/orchestra-config/agent-catalog.yaml`:

```yaml
harness_configs:
  pi:
    harness: pi
    command:
    - pi
    - --session-dir
    - /logs/agent/pi/sessions
    - --model
    - '{model}'
    - -p
    - '{prompt}'
```

This makes children write to the same directory as the parent. No upstream code change needed.

**Alternative (upstream, requires approval)**: Modify `subprocess.py` `_with_pi_worker_session` to also inject `--session-dir` from an env variable (e.g. `ORCHESTRA_SESSION_DIR`). More general but touches shared code.

## Classification

- **Config change (experiment)**: Add `--session-dir` to command template in `agent-catalog.yaml`
- **NOT an upstream code bug**: The harness correctly adds `--session-id`; the template simply lacks `--session-dir`
- **NOT a session-disabled issue**: `worker_session_mode="pi"` is active
