#!/usr/bin/env bash
# One big server runs it all: the hub, PostgreSQL, the agents' daemon, Docker sandboxes and an open model.
# Linux with systemd (Ubuntu 22.04+/Debian 12+/RHEL 9+). Run as root on the server:
#
#   sudo bash deploy/server/setup.sh                        # hub + PostgreSQL + daemon
#   sudo MODEL=qwen2.5:32b bash deploy/server/setup.sh      # ... and an open model on this server (Ollama)
#
# Safe to run again: what exists is kept. Secrets stay on the server, readable by root and the agentcollab user
# only, and nothing is printed but where to find them:
#   /etc/agentcollab.env          the hub's: its admin token, the database, GitHub, sign-in
#   /etc/agentcollab-agents.env   the agents': company API keys (Anthropic, OpenAI...), the model endpoints
#   /etc/agentcollab-daemon.env   the daemon's own token, which can start agents on this server and nothing else
# The agents never see the hub's file: an agent's CLI could read whatever its environment holds.
set -euo pipefail

USER_=agentcollab
HOME_=/var/lib/agentcollab
VENV=$HOME_/venv
ENV_FILE=/etc/agentcollab.env
AGENTS_ENV=/etc/agentcollab-agents.env
PORT=${PORT:-8765}
SOURCE=${SOURCE:-"git+https://github.com/mahi80/AgentCollab"}
MODEL=${MODEL:-}

say() { printf '\n\033[1m%s\033[0m\n' "$*"; }
[ "$(id -u)" = 0 ] || { echo "run as root: sudo bash $0"; exit 1; }
command -v systemctl >/dev/null || { echo "this script needs systemd"; exit 1; }

say "1/6 Packages: Python, git, PostgreSQL, Docker"
if command -v apt-get >/dev/null; then
  apt-get update -qq
  apt-get install -y -qq python3 python3-venv python3-pip git postgresql docker.io openssl curl >/dev/null
elif command -v dnf >/dev/null; then
  dnf install -y -q python3 python3-pip git postgresql-server docker openssl curl >/dev/null
  [ -d /var/lib/pgsql/data/base ] || postgresql-setup --initdb
fi
systemctl enable --now postgresql docker >/dev/null 2>&1 || true

say "2/6 The agentcollab user and AgentCollab itself"
id "$USER_" >/dev/null 2>&1 || useradd -r -m -d "$HOME_" -s /bin/bash "$USER_"
usermod -aG docker "$USER_"                       # sandboxes run as containers
mkdir -p "$HOME_/projects"
chown -R "$USER_:$USER_" "$HOME_"
sudo -u "$USER_" python3 -m venv "$VENV"
sudo -u "$USER_" "$VENV/bin/pip" install -q --upgrade pip
sudo -u "$USER_" "$VENV/bin/pip" install -q "agentcollab[postgres] @ $SOURCE" 2>/dev/null \
  || sudo -u "$USER_" "$VENV/bin/pip" install -q "$SOURCE" "psycopg[binary]>=3.1"

say "3/6 PostgreSQL database"
if [ ! -f "$ENV_FILE" ]; then
  DB_PASS=$(openssl rand -hex 24)
  ADMIN=$(openssl rand -hex 32)
  sudo -u postgres psql -qc "CREATE USER agentcollab WITH PASSWORD '$DB_PASS'" 2>/dev/null || true
  sudo -u postgres psql -qc "CREATE DATABASE agentcollab OWNER agentcollab ENCODING 'UTF8' TEMPLATE template0" \
    2>/dev/null || true
  umask 077
  cat > "$ENV_FILE" <<CONF
AGENTCOLLAB_ADMIN_TOKEN=$ADMIN
AGENTCOLLAB_HUMAN=${HUMAN:-admin}
AGENTCOLLAB_DATABASE_URL=postgresql://agentcollab@127.0.0.1:5432/agentcollab
PGPASSWORD=$DB_PASS
# GITHUB_TOKEN=...                 pull requests and merges
# AGENTCOLLAB_PUBLIC_URL=https://agents.example.com
# AGENTCOLLAB_GOOGLE_CLIENT_ID=... AGENTCOLLAB_GOOGLE_CLIENT_SECRET=...   or AGENTCOLLAB_OIDC_* for Okta / Entra ID
CONF
  chown root:"$USER_" "$ENV_FILE"
  chmod 640 "$ENV_FILE"
fi
if [ ! -f "$AGENTS_ENV" ]; then
  umask 077
  cat > "$AGENTS_ENV" <<CONF
# What the agents on this server use. On a shared server: company API keys, not one person's subscription login.
# ANTHROPIC_API_KEY=...            Claude Code
# OPENAI_API_KEY=...               Codex
# OPENROUTER_API_KEY=...           Hermes, Qwen and others through OpenRouter
CONF
  chown root:"$USER_" "$AGENTS_ENV"
  chmod 640 "$AGENTS_ENV"
fi

say "4/6 An open model for the launch simulation and the fallback (optional)"
if [ -n "$MODEL" ]; then
  command -v ollama >/dev/null || curl -fsSL https://ollama.com/install.sh | sh
  systemctl enable --now ollama >/dev/null 2>&1 || true
  ollama pull "$MODEL"
  for f in "$ENV_FILE" "$AGENTS_ENV"; do         # the hub plays the simulation; the agents fall back on it
    grep -q AGENTCOLLAB_SWARM_URL "$f" || cat >> "$f" <<CONF
AGENTCOLLAB_SWARM_URL=http://localhost:11434/v1
AGENTCOLLAB_SWARM_MODEL=$MODEL
AGENTCOLLAB_FALLBACK_URL=http://localhost:11434/v1
AGENTCOLLAB_FALLBACK_MODEL=$MODEL
CONF
  done
else
  echo "skipped (MODEL=qwen2.5:32b or another Ollama model turns it on)"
fi

say "5/6 The hub as a service"
cat > /etc/systemd/system/agentcollab.service <<UNIT
[Unit]
Description=AgentCollab hub
After=network-online.target postgresql.service
Wants=network-online.target

[Service]
User=$USER_
WorkingDirectory=$HOME_
EnvironmentFile=$ENV_FILE
ExecStart=$VENV/bin/agentcollab serve --host 127.0.0.1 --port $PORT
Restart=on-failure
NoNewPrivileges=true
PrivateTmp=true

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --now agentcollab >/dev/null
for _ in $(seq 1 30); do curl -sf "localhost:$PORT/healthz" >/dev/null && break; sleep 1; done
curl -sf "localhost:$PORT/healthz" >/dev/null && echo "hub is up on 127.0.0.1:$PORT" \
  || { echo "the hub did not start: journalctl -u agentcollab -n 50"; exit 1; }

say "6/6 This server runs the agents too (the daemon)"
if [ ! -f /etc/agentcollab-daemon.env ]; then
  set -a; . "$ENV_FILE"; set +a
  TOKEN=$(sudo -u "$USER_" "$VENV/bin/agentcollab" --url "http://127.0.0.1:$PORT" --token "$AGENTCOLLAB_ADMIN_TOKEN" \
          laptop add "$(hostname -s)" | head -1)
  umask 077
  printf 'AGENTCOLLAB_URL=http://127.0.0.1:%s\nAGENTCOLLAB_TOKEN=%s\n' "$PORT" "$TOKEN" > /etc/agentcollab-daemon.env
  chown root:"$USER_" /etc/agentcollab-daemon.env
  chmod 640 /etc/agentcollab-daemon.env
fi
cat > "$HOME_/run-daemon.sh" <<'RUN'
#!/usr/bin/env bash
# Every folder under projects/ that is a git clone is a project this server works on.
repos=()
for d in "$HOME/projects"/*/; do [ -d "${d}.git" ] && repos+=(--repo "${d%/}"); done
exec "$HOME/venv/bin/agentcollab" daemon --accept "${ACCEPT:-8}" "${repos[@]}"
RUN
chmod 755 "$HOME_/run-daemon.sh"
chown "$USER_:$USER_" "$HOME_/run-daemon.sh"
cat > /etc/systemd/system/agentcollab-daemon.service <<UNIT
[Unit]
Description=AgentCollab daemon: runs the agents the hub asks for on this server
After=agentcollab.service docker.service

[Service]
User=$USER_
Environment=HOME=$HOME_
WorkingDirectory=$HOME_/projects
EnvironmentFile=$AGENTS_ENV
EnvironmentFile=/etc/agentcollab-daemon.env
ExecStart=$HOME_/run-daemon.sh
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --now agentcollab-daemon >/dev/null

say "Done"
cat <<NEXT
  Hub:        http://127.0.0.1:$PORT (put Caddy or nginx with HTTPS in front: deploy/public/Caddyfile)
  Admin token: sudo grep ADMIN_TOKEN $ENV_FILE
  Projects:   sudo -u $USER_ git clone <repo> $HOME_/projects/<name>, then: sudo systemctl restart agentcollab-daemon
  Agent CLIs: install them for the $USER_ user (claude, codex, qwen, gemini, hermes); company API keys go in
              $AGENTS_ENV, then: sudo systemctl restart agentcollab-daemon
  Agents:     in the web app, Team -> Add agents -> start on $(hostname -s)
  Logs:       journalctl -u agentcollab -f    journalctl -u agentcollab-daemon -f
NEXT
