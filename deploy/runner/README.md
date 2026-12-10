# Hosted runner

A hosted runner runs the agents of hosted workspaces (`https://<slug>.<domain>`) on a server of the platform's,
for teams with no laptop of their own running a daemon. To each workspace's hub it is one more laptop,
`hosted-<host>`; the hub starts agents on it as on any other, within the `accept` its config gives.

Each worker runs in a container of its own:

- one container per worker, labelled `agentcollab.workspace`, `agentcollab.project` and `agentcollab.agent`, and
  stopped and removed when the worker is stopped (or dies and is started again);
- the project is cloned inside the container, into a tmpfs; nothing of the server is mounted (no Docker socket,
  no credentials, no home directory);
- its environment is written from nothing: the hub's address, the agent's own token, and the hub's model gateway
  as each CLI's provider (`/llm/anthropic`, `/llm/openai/v1`, `/llm/openrouter/v1`), with the agent's token as the
  key. No variable of the runner's own and no real provider key reaches it;
- it runs as an unprivileged user, on a read-only root, with `--cap-drop ALL`, `no-new-privileges`, and limits on
  processes, memory and CPU (`[limits]` in the config).

## Set up (Ubuntu 24.04 VM with Docker)

1. Install Docker Engine and git:
   ```bash
   sudo apt-get update && sudo apt-get install -y docker.io git python3-venv
   sudo systemctl enable --now docker
   ```
2. Make the runner's user. Membership of `docker` is root on this server, so this user runs nothing else:
   ```bash
   sudo useradd -r -m -d /var/lib/agentcollab-runner -G docker agentcollab-runner
   ```
3. Install AgentCollab for it:
   ```bash
   sudo python3 -m venv /opt/agentcollab-runner
   sudo /opt/agentcollab-runner/bin/pip install "git+https://github.com/mahi80/AgentCollab@main"
   ```
4. Build the workers' image from a checkout of this repository (each version is a build argument):
   ```bash
   git clone https://github.com/mahi80/AgentCollab && cd AgentCollab
   sudo docker build -f deploy/runner/Dockerfile -t agentcollab-runner:local \
     --build-arg CLAUDE_CODE_VERSION=2.1.337 --build-arg CODEX_VERSION=0.174.0 --build-arg HERMES_VERSION=v0.23.6 .
   ```
5. Give the runner its tokens. Either let it enrol itself: set `AGENTCOLLAB_RUNNER_KEY` on the platform and the
   runner, and start it with `--config -` and `AGENTCOLLAB_RUNNER_PLATFORM=https://app.<domain>` (every active
   workspace is served, new ones within a minute); or, for a hand-kept list, make each workspace's token in the
   platform's owner console (**Runner** beside the workspace) and keep it in a file only the runner reads:
   ```bash
   sudo install -d -m 700 -o agentcollab-runner /etc/agentcollab
   sudo -u agentcollab-runner bash -c 'umask 077; read -rs T && printf %s "$T" > /etc/agentcollab/acme.token'
   ```
6. Write the config from [runner.example.toml](runner.example.toml), with one `[[workspace]]` per workspace:
   ```bash
   sudo install -m 600 -o agentcollab-runner runner.example.toml /etc/agentcollab/runner.toml
   sudo -u agentcollab-runner /opt/agentcollab-runner/bin/agentcollab runner --config /etc/agentcollab/runner.toml --check
   ```
7. Make the network the workers run on (see Egress), then start the runner:
   ```bash
   sudo docker network create agentcollab-runners
   sudo cp deploy/runner/agentcollab-runner.service /etc/systemd/system/
   sudo systemctl daemon-reload && sudo systemctl enable --now agentcollab-runner
   journalctl -u agentcollab-runner -f
   ```

Each workspace has its own thread and its own log folder (`log_dir/<host of the workspace>/`). A workspace whose hub
is away, or whose token was revoked, is tried again on its own, waiting longer each time; the others are not
affected. `systemctl stop agentcollab-runner` stops and removes every container before the runner ends.

## Egress

A worker needs to reach only its own hub, GitHub and the package registries. Allow those and nothing else:

| what | hosts |
| --- | --- |
| the hubs, and their model gateway | `*.<domain>` |
| clone, push, pull requests | `github.com`, `api.github.com`, `codeload.github.com`, `objects.githubusercontent.com` |
| package registries | `registry.npmjs.org`, `pypi.org`, `files.pythonhosted.org` (and any other the projects use) |

Everything else, and in particular the cloud's metadata address `169.254.169.254` and this server's own private
network, stays closed. There are two ways to do it.

**A proxy (recommended)**: names, not addresses, so `*.<domain>` and GitHub's changing addresses just work. Make the
workers' network internal (no route out) and put a proxy on it and on the outside network. With squid:

```bash
sudo docker network create --internal agentcollab-runners
cat > squid.conf <<'EOF'
http_port 3128
acl allowed dstdomain .agentcollab.example.com github.com api.github.com codeload.github.com
acl allowed dstdomain objects.githubusercontent.com registry.npmjs.org pypi.org files.pythonhosted.org
acl SSL_ports port 443
acl CONNECT method CONNECT
http_access deny CONNECT !SSL_ports
http_access allow allowed
http_access deny all
EOF
sudo docker run -d --name egress --restart unless-stopped --network agentcollab-runners \
  -v "$PWD/squid.conf:/etc/squid/squid.conf:ro" ubuntu/squid
sudo docker network connect bridge egress
```

and in `runner.toml`:

```toml
[limits]
network = "agentcollab-runners"
proxy = "http://egress:3128"
```

The containers get `HTTPS_PROXY`/`HTTP_PROXY` with that address and nothing else; with an internal network, a
program that ignores the proxy has no way out at all.

**iptables / nftables**: addresses, enforced by the kernel. Docker sends container traffic through the `DOCKER-USER`
chain; allow DNS, the addresses of the hosts above, and drop the rest for the workers' bridge:

```bash
sudo docker network create -o com.docker.network.bridge.name=br-acrun agentcollab-runners
sudo iptables -I DOCKER-USER -i br-acrun -j DROP
sudo iptables -I DOCKER-USER -i br-acrun -m set --match-set acrun-allow dst -p tcp --dport 443 -j ACCEPT
sudo iptables -I DOCKER-USER -i br-acrun -p udp --dport 53 -j ACCEPT
sudo iptables -I DOCKER-USER -i br-acrun -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
```

`acrun-allow` is an ipset of the allowed hosts' addresses, kept current by a timer that resolves them (GitHub
publishes its ranges at `https://api.github.com/meta`). A wildcard like `*.<domain>` cannot be resolved ahead, so
list the workspaces' hosts, or put the platform behind one address. Persist the rules with
`iptables-persistent`, or write the same in nftables.

## Without Docker (a Render worker, for testing)

Where Docker cannot run, `AGENTCOLLAB_RUNNER_MODE=process` runs each worker as a process with its own HOME and
clone (through the hub's git proxy), removed when it stops, and an environment written from nothing as a
container's is. The workers share the host's user, disk and network, so this is for a platform in testing, not
for client work. [deploy/render-runner/Dockerfile](../render-runner/Dockerfile) is a Render background worker set
up this way: give it `AGENTCOLLAB_RUNNER_PLATFORM` and `AGENTCOLLAB_RUNNER_KEY` (the same key as the platform's).
