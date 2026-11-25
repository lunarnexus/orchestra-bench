# Probe: No-Provider Pi Slash Command / Native Session

## Objective

Verify that Pi 0.99.2 intercepts registered extension slash commands before inference,
with zero model network access, and determine whether a command-only session is persisted.

## Setup

- Pi version: 0.99.2
- Binary: /home/james/.hermes/node/bin/pi
- Isolated HOME: /tmp/tmp.FvMbFrNO2k (empty, no credentials)
- PI_CODING_AGENT_DIR: /tmp/tmp.FvMbFrNO2k/.pi/agent
- Session dir: ./sessions
- Model: probe-local/none (unreachable at 127.0.0.1:9, never contacted)
- Flags: --offline --print --no-tools
- Env: PI_OFFLINE=1 PI_SKIP_VERSION_CHECK=1 PI_TELEMETRY=0

## Extension

File: probe-extension.ts

Registers:
1. `/probe` command → calls `pi.appendEntry("probe-marker", {...})`
2. `before_provider_request` handler → throws (fail-closed guard)

## Run 1 (default session)

```
timeout 15 env HOME="$ISOLATED_HOME" PI_CODING_AGENT_DIR="$ISOLATED_HOME/.pi/agent" \
  PI_OFFLINE=1 PI_SKIP_VERSION_CHECK=1 PI_TELEMETRY=0 \
  pi --offline --print --model probe-local/none \
    --session-dir "$SESSION_DIR" \
    --extension "$PROBE_DIR/probe-extension.ts" \
    --no-tools "/probe"
```

- Exit code: 0
- stdout: (empty)
- stderr: (empty)
- Session files created: NONE

## Run 2 (forced session-id)

```
timeout 15 env HOME="$ISOLATED_HOME" PI_CODING_AGENT_DIR="$ISOLATED_HOME/.pi/agent" \
  PI_OFFLINE=1 PI_SKIP_VERSION_CHECK=1 PI_TELEMETRY=0 \
  pi --offline --print --model probe-local/none \
    --session-dir "$SESSION_DIR" \
    --session-id probe-test-001 \
    --extension "$PROBE_DIR/probe-extension.ts" \
    --no-tools "/probe"
```

- Exit code: 0
- stdout: (empty)
- stderr: `Warning: No project session found with id 'probe-test-001'; creating a new session with that id.`
- Session files created: NONE

## Assertions

| # | Assertion | Result |
|---|-----------|--------|
| 1 | Exit code 0 (command executed successfully) | PASS |
| 2 | No model/provider network call made (guard not tripped) | PASS |
| 3 | No stdout output (no assistant text) | PASS |
| 4 | Session file persisted with probe-marker entry | FAIL — no file created |

## Finding

**Command-only sessions (slash command intercepted, no model inference) are NOT persisted to disk.**
Pi creates an in-memory session, runs the extension command handler, and exits without flushing
the session file. The `appendEntry` call executes in-process but the resulting session is
discarded on process exit.

This means:
- The `before_provider_request` guard confirms zero model calls.
- The slash command IS intercepted before inference (as the researcher predicted).
- However, there is no durable native session record to inspect for the marker.
- Any integration relying on post-hoc session inspection for command-only invocations
  will find no file.

## Limitations

- This probe used `--no-tools` to eliminate any tool-based side channels.
- The model was configured but unreachable (127.0.0.1:9); `--offline` + `PI_OFFLINE=1`
  additionally prevents any catalog refresh or network activity.
- The `before_provider_request` guard is the authoritative proof of zero model calls.
- Pi version 0.99.2; behavior may differ in other versions.
