# Exact commands and evidence

## Pi version
```
$ pi --version
0.99.2
```

## Run 1: default session

```bash
PROBE_DIR="/home/james/workspace/orchestra-bench/experiments/terminal-bench/probes/no-provider-slash-command"
ISOLATED_HOME=$(mktemp -d)
ISOLATED_CONFIG="$ISOLATED_HOME/.pi/agent"
SESSION_DIR="$PROBE_DIR/sessions"
mkdir -p "$ISOLATED_CONFIG" "$SESSION_DIR"

cat > "$ISOLATED_CONFIG/models.json" << 'EOF'
{
  "providers": {
    "probe-local": {
      "api": "openai-chat",
      "baseUrl": "http://127.0.0.1:9",
      "models": [
        { "id": "none", "name": "No Model", "contextWindow": 4096, "maxTokens": 1024 }
      ]
    }
  }
}
EOF

timeout 15 env \
  HOME="$ISOLATED_HOME" \
  PI_CODING_AGENT_DIR="$ISOLATED_CONFIG" \
  PI_OFFLINE=1 \
  PI_SKIP_VERSION_CHECK=1 \
  PI_TELEMETRY=0 \
  pi --offline --print \
    --model probe-local/none \
    --session-dir "$SESSION_DIR" \
    --extension "$PROBE_DIR/probe-extension.ts" \
    --no-tools \
    "/probe" \
  > "$PROBE_DIR/stdout.txt" 2> "$PROBE_DIR/stderr.txt"
echo "EXIT_CODE=$?"
```

**Result:** EXIT_CODE=0, stdout empty, stderr empty, no session files.

## Run 2: forced session-id

```bash
timeout 15 env \
  HOME="$ISOLATED_HOME" \
  PI_CODING_AGENT_DIR="$ISOLATED_HOME/.pi/agent" \
  PI_OFFLINE=1 \
  PI_SKIP_VERSION_CHECK=1 \
  PI_TELEMETRY=0 \
  pi --offline --print \
    --model probe-local/none \
    --session-dir "$SESSION_DIR" \
    --session-id probe-test-001 \
    --extension "$PROBE_DIR/probe-extension.ts" \
    --no-tools \
    "/probe" \
  > "$PROBE_DIR/stdout2.txt" 2> "$PROBE_DIR/stderr2.txt"
echo "EXIT_CODE=$?"
```

**Result:** EXIT_CODE=0, stdout empty, stderr:
```
Warning: No project session found with id 'probe-test-001'; creating a new session with that id.
```
No session files created.

## Session file search (both runs)

```bash
find "$SESSION_DIR" -type f
find "$ISOLATED_HOME" -name "*.jsonl"
```

**Result:** (empty) — no session files exist anywhere.

## Config dir contents after runs

```bash
find "$ISOLATED_HOME/.pi" -type f
```

**Result:**
```
/tmp/tmp.FvMbFrNO2k/.pi/agent/models.json
/tmp/tmp.FvMbFrNO2k/.pi/agent/models-store.json
/tmp/tmp.FvMbFrNO2k/.pi/agent/auth.json
```

No session files in the config dir either.
