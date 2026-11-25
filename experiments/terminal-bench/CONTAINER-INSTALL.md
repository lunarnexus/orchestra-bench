# CONTAINER-INSTALL — Disposable Pi + Orchestra Sandbox

## Container

| Field | Value |
|-------|-------|
| Container ID | `6473506c481f647ef616678f0921bf40dd96e5c77c64cc205aa72dada37c8e1d` |
| Name | `pi-orchestra-sandbox` |
| Image | `pi-session-smoke-env:latest` (built from `python:3.12-slim` + `WORKDIR /app`) |
| Status | Running (`sleep infinity`) |

## Versions

| Component | Version |
|-----------|---------|
| Pi | 0.99.2 |
| Orchestra | 0.1.0+g3256d30 |
| Source revision | `3256d303cec9ab29eacf89fd926e9ae35a407c9b` |
| Node (container) | v22 (via nvm 0.40.2) |

## Paths

| Path | Purpose |
|------|---------|
| `/opt/pi-agent` | `PI_CODING_AGENT_DIR` (isolated from host) |
| `/opt/pi-agent/extensions/orchestra/index.ts` | Orchestra Pi extension (64,550 bytes) |
| `/opt/pi-agent/skills/orchestra/` | 9 Pi agent skills (build-tdd, plan-work, etc.) |
| `/opt/orchestra-config/` | `ORCHESTRA_CONFIG` directory (config.yaml, prompts.yaml, agent-catalog.yaml) |
| `/opt/orchestra-state` | Orchestra state directory |
| `/opt/orchestra-logs` | Orchestra log directory |
| `/opt/orchestra` | Orchestra source (copied from host) |

## Setup commands (sanitized)

```bash
# 1. Start container
docker run -d --name pi-orchestra-sandbox --workdir /app pi-session-smoke-env sleep infinity

# 2. Copy Orchestra source
docker cp /home/james/workspace/orchestra pi-orchestra-sandbox:/opt/orchestra

# 3. Install Pi (reuses Harbor-approved command)
docker exec pi-orchestra-sandbox bash -c '
  apt-get update -qq && apt-get install -y -qq curl
  curl -o- https://raw.githubusercontent.com/nvm-sh/nvm/v0.40.2/install.sh | bash
  export NVM_DIR="$HOME/.nvm" && \. "$NVM_DIR/nvm.sh"
  nvm install 22 && nvm alias default 22
  npm install -g --ignore-scripts @earendil-works/pi-coding-agent@0.99.2
'

# 4. Install Orchestra (setuptools-scm needs version pin)
docker exec pi-orchestra-sandbox bash -c '
  export NVM_DIR="$HOME/.nvm" && \. "$NVM_DIR/nvm.sh"
  export SETUPTOOLS_SCM_PRETEND_VERSION_FOR_ORCHESTRA=0.1.0+g3256d30
  pip install --no-cache-dir /opt/orchestra
'

# 5. Isolated PI_CODING_AGENT_DIR + extension + skills
docker exec pi-orchestra-sandbox bash -c '
  mkdir -p /opt/pi-agent/extensions/orchestra /opt/pi-agent/skills/orchestra
  cp /opt/orchestra/extensions/pi/orchestra/index.ts /opt/pi-agent/extensions/orchestra/
'
docker cp /home/james/workspace/ai-skills/orchestra/. pi-orchestra-sandbox:/opt/pi-agent/skills/orchestra/

# 6. Isolated ORCHESTRA_CONFIG (must be a DIRECTORY)
docker exec pi-orchestra-sandbox bash -c '
  mkdir -p /opt/orchestra-config
  cat > /opt/orchestra-config/config.yaml <<EOF
state_dir: /opt/orchestra-state
log_dir: /opt/orchestra-logs
default_timeout: 1500
mode: orchestrate
turn_limit: 50
soft_timeout: 1200
retention_days: 90
concurrency:
  global: 6
  per_session: 3
auto_verify: false
EOF
  cp /opt/orchestra/prompts.yaml /opt/orchestra-config/
  cp /opt/orchestra/agent-catalog.yaml /opt/orchestra-config/
  mkdir -p /opt/orchestra-state /opt/orchestra-logs
'

# 7. Persist env
docker exec pi-orchestra-sandbox bash -c '
  cat > /etc/profile.d/pi-orchestra.sh <<EOF
export PI_CODING_AGENT_DIR=/opt/pi-agent
export ORCHESTRA_CONFIG=/opt/orchestra-config
export NVM_DIR="$HOME/.nvm"
[ -s "$NVM_DIR/nvm.sh" ] && \. "$NVM_DIR/nvm.sh"
EOF
'
```

## Verification

```
$ pi --version
0.99.2

$ python -c "import orchestra; print(orchestra.__version__)"
0.1.0+g3256d30
```

## Evidence reused

- Installation command pattern from `PLAIN-PI-RESULT.md` (Harbor agent setup: nvm + npm install pi@0.99.2)
- Image base from `tasks/pi-session-smoke/environment/Dockerfile` (`python:3.12-slim`)

## Constraints

- Container is disposable; no host state modified
- No model calls, no subagent dispatch
- No global host Pi or Orchestra installation affected
- Container left running for next slash-check slice
