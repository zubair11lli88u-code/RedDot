#!/usr/bin/env bash
# install.sh — deploy OpenClaw + Capy-proxy as persistent systemd services
#
# Usage (as root on Ubuntu/Debian 22.04+ or any systemd Linux):
#   sudo bash install.sh
#
# Required env vars (export before running OR paste into /etc/openclaw.env afterwards):
#   TELEGRAM_BOT_TOKEN   e.g. 123456:ABC...
#   CAPY_API_KEY         e.g. capy_xxxxxxxxxxxx
#   CAPY_PROJECT_ID      e.g. 7148f33e-... (the UUID, not the SCO code)
#
# Optional:
#   CAPY_DEFAULT_MODEL   default claude-opus-4-7 (any Capy model id)
#   OPENCLAW_USER        system user to own the runtime (default: openclaw)
#
# Idempotent: re-running is safe; it will reconfigure and restart services.

set -euo pipefail

if [[ $EUID -ne 0 ]]; then
  echo "must run as root (try: sudo bash install.sh)"
  exit 1
fi

# --- config ------------------------------------------------------------------

OPENCLAW_USER="${OPENCLAW_USER:-openclaw}"
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROXY_PORT="${PROXY_PORT:-18800}"
GATEWAY_PORT="${GATEWAY_PORT:-18789}"
CAPY_DEFAULT_MODEL="${CAPY_DEFAULT_MODEL:-claude-opus-4-7}"

: "${TELEGRAM_BOT_TOKEN:?set TELEGRAM_BOT_TOKEN}"
: "${CAPY_API_KEY:?set CAPY_API_KEY}"
: "${CAPY_PROJECT_ID:?set CAPY_PROJECT_ID}"

echo "==> installing OpenClaw + Capy-proxy for user '$OPENCLAW_USER'"

# --- system deps -------------------------------------------------------------

export DEBIAN_FRONTEND=noninteractive
apt-get update -y
apt-get install -y curl ca-certificates python3 python3-pip

# Node 24 via NodeSource
if ! command -v node >/dev/null || [[ $(node -v | sed 's/v//; s/\..*//') -lt 22 ]]; then
  curl -fsSL https://deb.nodesource.com/setup_24.x | bash -
  apt-get install -y nodejs
fi

# Dedicated system user (home dir holds openclaw state)
if ! id "$OPENCLAW_USER" >/dev/null 2>&1; then
  useradd --system --create-home --shell /bin/bash "$OPENCLAW_USER"
fi
HOME_DIR="$(getent passwd "$OPENCLAW_USER" | cut -d: -f6)"

# OpenClaw CLI (global npm install)
npm install -g openclaw@latest

# --- layout ------------------------------------------------------------------

install -d -m 0755 -o "$OPENCLAW_USER" -g "$OPENCLAW_USER" /opt/openclaw-telegram
install -m 0755 -o "$OPENCLAW_USER" -g "$OPENCLAW_USER" \
  "$REPO_DIR/capy-proxy.py" /opt/openclaw-telegram/capy-proxy.py

install -d -m 0700 -o "$OPENCLAW_USER" -g "$OPENCLAW_USER" "$HOME_DIR/.openclaw"
install -d -m 0755 -o "$OPENCLAW_USER" -g "$OPENCLAW_USER" "$HOME_DIR/.openclaw/workspace"
for f in BOOTSTRAP.md IDENTITY.md USER.md SOUL.md AGENTS.md HEARTBEAT.md; do
  if [[ -f "$REPO_DIR/workspace/$f" ]]; then
    install -m 0644 -o "$OPENCLAW_USER" -g "$OPENCLAW_USER" \
      "$REPO_DIR/workspace/$f" "$HOME_DIR/.openclaw/workspace/$f"
  fi
done

# --- env file ----------------------------------------------------------------

cat >/etc/openclaw.env <<EOF
# secrets for openclaw + capy-proxy; edit and systemctl restart to apply
TELEGRAM_BOT_TOKEN=$TELEGRAM_BOT_TOKEN
CAPY_API_KEY=$CAPY_API_KEY
CAPY_PROJECT_ID=$CAPY_PROJECT_ID
CAPY_DEFAULT_MODEL=$CAPY_DEFAULT_MODEL
PROXY_HOST=127.0.0.1
PROXY_PORT=$PROXY_PORT
EOF
chmod 0600 /etc/openclaw.env
chown root:"$OPENCLAW_USER" /etc/openclaw.env

# --- openclaw initial config (run as openclaw user) --------------------------

# First-time onboard: non-interactive, custom openai-compatible provider
su -s /bin/bash "$OPENCLAW_USER" -c "
set -e
if [[ ! -f \"$HOME_DIR/.openclaw/openclaw.json\" ]]; then
  openclaw onboard \
    --non-interactive \
    --accept-risk \
    --auth-choice skip \
    --flow quickstart \
    --no-install-daemon \
    --skip-channels \
    --skip-skills \
    --skip-search \
    --skip-ui \
    --skip-health \
    --skip-daemon \
    --secret-input-mode plaintext \
    --json >/dev/null
fi
openclaw plugins enable telegram >/dev/null
openclaw plugins disable ollama >/dev/null || true
openclaw channels add --channel telegram --name default --token '$TELEGRAM_BOT_TOKEN' >/dev/null
openclaw config set channels.telegram.dmPolicy open >/dev/null
openclaw config set channels.telegram.allowFrom '[\"*\"]' --strict-json >/dev/null
"

# Patch config: add Capy OpenAI-compatible provider pointing at local proxy
su -s /bin/bash "$OPENCLAW_USER" -c "python3 - <<'PY'
import json, os
p = os.path.expanduser('~/.openclaw/openclaw.json')
d = json.load(open(p))
d.setdefault('models', {}).setdefault('providers', {})
d['models']['providers'].pop('ollama', None)
d['models']['providers']['capy'] = {
    'baseUrl': 'http://127.0.0.1:${PROXY_PORT}/v1',
    'api': 'openai-completions',
    'apiKey': 'capy-proxy-ignored',
    'models': [
        {'id':'claude-opus-4-7','name':'Claude Opus 4.7','reasoning':False,'input':['text'],'cost':{'input':0,'output':0,'cacheRead':0,'cacheWrite':0},'contextWindow':200000,'maxTokens':8192},
        {'id':'claude-sonnet-4-6','name':'Claude Sonnet 4.6','reasoning':False,'input':['text'],'cost':{'input':0,'output':0,'cacheRead':0,'cacheWrite':0},'contextWindow':1000000,'maxTokens':8192},
        {'id':'claude-haiku-4-5','name':'Claude Haiku 4.5','reasoning':False,'input':['text'],'cost':{'input':0,'output':0,'cacheRead':0,'cacheWrite':0},'contextWindow':200000,'maxTokens':8192},
        {'id':'gpt-5.4','name':'GPT-5.4','reasoning':False,'input':['text'],'cost':{'input':0,'output':0,'cacheRead':0,'cacheWrite':0},'contextWindow':1000000,'maxTokens':8192},
        {'id':'gemini-3.1-pro-preview','name':'Gemini 3.1 Pro','reasoning':False,'input':['text'],'cost':{'input':0,'output':0,'cacheRead':0,'cacheWrite':0},'contextWindow':1000000,'maxTokens':8192},
    ]
}
d.setdefault('agents', {}).setdefault('defaults', {})['model'] = {'primary': 'capy/' + os.environ.get('CAPY_DEFAULT_MODEL','claude-opus-4-7')}
d.setdefault('plugins', {}).setdefault('entries', {}).pop('ollama', None)
json.dump(d, open(p, 'w'), indent=2)
PY
openclaw config validate >/dev/null
"

# --- systemd units -----------------------------------------------------------

install -m 0644 "$REPO_DIR/systemd/capy-proxy.service"       /etc/systemd/system/
install -m 0644 "$REPO_DIR/systemd/openclaw-gateway.service" /etc/systemd/system/

# patch the openclaw user into unit files
sed -i "s|__OPENCLAW_USER__|$OPENCLAW_USER|g; s|__HOME_DIR__|$HOME_DIR|g" \
  /etc/systemd/system/capy-proxy.service \
  /etc/systemd/system/openclaw-gateway.service

systemctl daemon-reload
systemctl enable --now capy-proxy.service
sleep 2
systemctl enable --now openclaw-gateway.service

# --- done --------------------------------------------------------------------

cat <<EOF

==> done.

Services installed and enabled:
  capy-proxy.service        (http://127.0.0.1:$PROXY_PORT)
  openclaw-gateway.service  (http://127.0.0.1:$GATEWAY_PORT)

Logs:
  journalctl -u capy-proxy -f
  journalctl -u openclaw-gateway -f

Control:
  systemctl restart openclaw-gateway
  systemctl stop capy-proxy openclaw-gateway
  systemctl status openclaw-gateway

Edit secrets / model in /etc/openclaw.env, then:
  systemctl restart capy-proxy openclaw-gateway

Both services are set to Restart=always so they survive crashes and reboots.
EOF
