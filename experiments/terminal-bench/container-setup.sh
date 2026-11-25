#!/bin/bash
# Container setup: Pi 0.99.2 + Orchestra source with isolated config dirs
set -euo pipefail

# --- Install Pi 0.99.2 (reuses approved Harbor installation command) ---
apt-get update -qq && apt-get install -y -qq curl > /dev/null
curl -o- https://raw.githubusercontent.com/nvm-sh/nvm/v0.40.2/install.sh | env -u NODE_VERSION bash > /dev/null 2>&1
export NVM_DIR="$HOME/.nvm"
\. "$NVM_DIR/nvm.sh"
nvm install 22 > /dev/null 2>&1
nvm alias default 22 > /dev/null 2>&1
npm install -g --ignore-scripts @earendil-works/pi-coding-agent@0.99.2 2>&1 | tail -1

# --- Install Orchestra from /opt/orchestra (copied from host) ---
pip install --no-cache-dir /opt/orchestra 2>&1 | tail -1

# --- Isolated PI_CODING_AGENT_DIR ---
PI_AGENT_DIR=/opt/pi-agent
mkdir -p "$PI_AGENT_DIR/extensions/orchestra"
mkdir -p "$PI_AGENT_DIR/skills/orchestra"

# Copy canonical Orchestra extension
cp /opt/orchestra/extensions/pi/orchestra/index.ts "$PI_AGENT_DIR/extensions/orchestra/index.ts"

# Copy canonical Orchestra skills
cp -r /opt/orchestra/skills/orchestra/* "$PI_AGENT_DIR/skills/orchestra/"

# --- Isolated ORCHESTRA_CONFIG ---
cat > /opt/orchestra-config.yaml <<'EOF'
state_dir: /opt/orchestra-state
log_dir: /opt/orchestra-logs
default_timeout: 1500
mode: 'orchestrate'
turn_limit: 50
soft_timeout: 1200
retention_days: 90
concurrency:
  global: 6
  per_session: 3
auto_verify: false
EOF

mkdir -p /opt/orchestra-state /opt/orchestra-logs

# --- Persist env for shell sessions ---
cat > /etc/profile.d/pi-orchestra.sh <<'EOF'
export PI_CODING_AGENT_DIR=/opt/pi-agent
export ORCHESTRA_CONFIG=/opt/orchestra-config.yaml
export NVM_DIR="$HOME/.nvm"
[ -s "$NVM_DIR/nvm.sh" ] && \. "$NVM_DIR/nvm.sh"
EOF

# --- Verification ---
echo "=== VERSIONS ==="
pi --version
orchestra --help 2>&1 | head -1
python -c "import orchestra; print(f'orchestra {orchestra.__version__}')"
echo "=== PATHS ==="
echo "PI_CODING_AGENT_DIR=$PI_AGENT_DIR"
echo "ORCHESTRA_CONFIG=/opt/orchestra-config.yaml"
echo "Extension: $PI_AGENT_DIR/extensions/orchestra/index.ts"
echo "Skills: $PI_AGENT_DIR/skills/orchestra/"
ls "$PI_AGENT_DIR/skills/orchestra/" | head -5
echo "=== DONE ==="
