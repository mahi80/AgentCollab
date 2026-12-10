#!/usr/bin/env bash
# A hosted runner on a Windows laptop with WSL (Ubuntu) and Docker, for testing the platform before a real server:
# each agent in a container of its own, as on a server. It enrols itself in the platform's workspaces.
#
#   curl -fsSL https://raw.githubusercontent.com/mahi80/AgentCollab/main/deploy/runner/wsl-test.sh | bash
#
# Needs: Docker Desktop with WSL integration on for this distribution (or Docker Engine in WSL), and the runner key
# (Render: Environment Groups -> vajra-runner -> AGENTCOLLAB_RUNNER_KEY), pasted when asked; it is never shown.
# Afterwards: ~/vajra-runner/start, ~/vajra-runner/stop, ~/vajra-runner/logs.
set -euo pipefail

DIR="$HOME/vajra-runner"
NAME="${RUNNER_NAME:-hosted-laptop2}"
PLATFORM="${RUNNER_PLATFORM:-https://app.vajra.ink}"
say() { printf '\n\033[1m%s\033[0m\n' "$*"; }

say "1/6 Docker"
if ! docker info >/dev/null 2>&1; then
  echo "Docker is not reachable from WSL. In Docker Desktop: Settings -> Resources -> WSL integration -> turn on"
  echo "this distribution, Apply, then run this again."
  exit 1
fi
docker version --format 'Docker {{.Server.Version}}'

say "2/6 git and Python"
if ! command -v git >/dev/null || ! python3 -m venv --help >/dev/null 2>&1; then
  sudo apt-get update -qq && sudo apt-get install -y -qq git python3-venv
fi
mkdir -p "$DIR" && chmod 700 "$DIR"

say "3/6 AgentCollab"
python3 -m venv "$DIR/venv"
"$DIR/venv/bin/pip" install -q --upgrade pip
"$DIR/venv/bin/pip" install -q --upgrade "git+https://github.com/mahi80/AgentCollab@main"
"$DIR/venv/bin/agentcollab" --version

say "4/6 The agents' image (Claude Code, Codex, Hermes): 5-10 minutes the first time"
rm -rf "$DIR/src" && git clone -q --depth 1 https://github.com/mahi80/AgentCollab "$DIR/src"
docker build -q -f "$DIR/src/deploy/runner/Dockerfile" -t agentcollab-runner:local "$DIR/src"

say "5/6 The runner key"
if [ ! -s "$DIR/key" ]; then
  echo "Paste AGENTCOLLAB_RUNNER_KEY (Render -> Environment Groups -> vajra-runner), then Enter. It is not shown:"
  read -rs KEY </dev/tty
  [ -n "$KEY" ] || { echo "no key given"; exit 1; }
  (umask 077 && printf %s "$KEY" > "$DIR/key")
  unset KEY
fi
echo "kept in $DIR/key (only you can read it)"

say "6/6 Start"
cat > "$DIR/start" <<EOF
#!/usr/bin/env bash
# Starts the runner in the background; it goes on after this terminal closes, until stop or WSL shuts down.
cd "$DIR"
if [ -f runner.pid ] && kill -0 "\$(cat runner.pid)" 2>/dev/null; then echo "already running (pid \$(cat runner.pid))"; exit 0; fi
AGENTCOLLAB_RUNNER_PLATFORM="$PLATFORM" AGENTCOLLAB_RUNNER_KEY="\$(cat key)" AGENTCOLLAB_RUNNER_MODE=docker \\
AGENTCOLLAB_RUNNER_NAME="$NAME" AGENTCOLLAB_RUNNER_IMAGE=agentcollab-runner:local \\
AGENTCOLLAB_RUNNER_LOGS="$DIR/agent-logs" AGENTCOLLAB_RUNNER_ACCEPT="\${ACCEPT:-2}" \\
  PYTHONUNBUFFERED=1 nohup "$DIR/venv/bin/agentcollab" runner --config - >> "$DIR/runner.log" 2>&1 &
echo \$! > runner.pid
echo "started (pid \$!); agent logs: $DIR/agent-logs"
EOF
cat > "$DIR/stop" <<EOF
#!/usr/bin/env bash
# Stops the runner; it stops and removes every agent container it started.
# It waits until the runner has gone (it stops its containers first), so a start right after it is not refused.
cd "$DIR" || exit 1
P="\$(cat runner.pid 2>/dev/null)"
if [ -z "\$P" ] || ! kill "\$P" 2>/dev/null; then echo "not running"; rm -f runner.pid; exit 0; fi
for _ in \$(seq 90); do kill -0 "\$P" 2>/dev/null || break; sleep 1; done
rm -f runner.pid; echo stopped
EOF
cat > "$DIR/logs" <<EOF
#!/usr/bin/env bash
tail -n 50 -f "$DIR/runner.log"
EOF
chmod 700 "$DIR/start" "$DIR/stop" "$DIR/logs"
"$DIR/start"
sleep 8
tail -n 8 "$DIR/runner.log"
say "Done. The runner is $NAME. ~/vajra-runner/logs follows it; ~/vajra-runner/stop ends it."
echo "Keep the laptop awake (Windows: Settings -> System -> Power -> Sleep: Never, while testing)."
