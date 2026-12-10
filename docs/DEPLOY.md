# Ways to run AgentCollab

The [README](../README.md) has the two-minute start. This page has every other way to run it, from a laptop to a service for many consultants.

| You want | Section |
|---|---|
| The hub in Docker, on SQLite or with PostgreSQL | [Docker](#docker) |
| A whole project, agents included, on one laptop | [A whole project on your laptop](#a-whole-project-on-your-laptop) |
| Everything on one server, 24×7 | [One big server runs it all](#one-big-server-runs-it-all) |
| The hub in your own cloud account | [Run it in your own cloud](#run-it-in-your-own-cloud) |
| A service with a workspace per consultant | [Host it for many consultants](#host-it-for-many-consultants) |

## Docker

With Docker, one container and a SQLite file on a volume:

```bash
docker run -p 127.0.0.1:8765:8765 -e AGENTCOLLAB_ADMIN_TOKEN=pick-a-long-secret \
  -v agentcollab-data:/data ghcr.io/mahi80/agentcollab
```

Or the hub and PostgreSQL together:

```bash
git clone https://github.com/mahi80/AgentCollab && cd AgentCollab/deploy/local
AGENTCOLLAB_ADMIN_TOKEN=pick-a-long-secret docker compose up -d
```

The Compose file also starts Ollama with a small open model (`qwen2.5:3b`), which the hub uses for the launch simulation and as the fallback when an agent's own model runs out. Add `--scale ollama=0` to leave it out.

## A whole project on your laptop

Hub, web app and agents on one machine: the quickest way to test a real project end to end, and nothing leaves your
laptop but the agents' calls to their models and your pushes to GitHub.

| Step | Command (macOS, Linux, or Windows in WSL) |
|---|---|
| 1. The hub | `export AGENTCOLLAB_ADMIN_TOKEN=pick-a-long-secret AGENTCOLLAB_HUMAN=your-name GITHUB_TOKEN=$(gh auth token)` then `agentcollab serve` |
| 2. This laptop runs agents | In a second terminal: `agentcollab --token pick-a-long-secret laptop add mylaptop` (prints the laptop's own token, once) |
| 3. The agents' daemon | In a clone of your project: `agentcollab --token <the laptop's token> daemon --repo .` |
| 4. Your agent CLIs | Signed in as usual: `claude`, `codex`, `qwen`, `gemini`, `hermes`, whichever you have |
| 5. Work | Open http://127.0.0.1:8765 → **New project** (name, GitHub repo, what to build) → **Team → Add agents → start on mylaptop**; approve the plan and the merges as they come |

- **Windows:** run all of it inside WSL (Ubuntu), with the project cloned there; the agent CLIs too.
- **Keep it awake:** the hub and the agents stop when the laptop sleeps. Turn sleep off for a long run.
- **Others on your Wi-Fi:** `agentcollab serve --host 0.0.0.0`, then they open `http://<your laptop's IP>:8765`.
  From outside, put a tunnel in front (Cloudflare Tunnel or ngrok); never expose it without HTTPS.
- **CI results:** without a public address GitHub cannot reach the hub's webhook, so the hub checks pull requests
  and CI itself every few minutes. A tunnel and a webhook make it immediate.
- **Your data:** one SQLite file (`agentcollab.db`) in the folder you started the hub in. Copy it to back it up.
- **Try without any model first:** `agentcollab pilot --new-repo agentcollab-pilot --coder demo --reviewer demo`.

## One big server runs it all

The hub does not need anybody's laptop. On one server of your own (in your data centre, or a VM on AWS, Azure or
Google Cloud) the hub, PostgreSQL, the agents, their Docker sandboxes and an open model all run together, 24×7,
with the code and the keys in one place behind your firewall.

```bash
git clone https://github.com/mahi80/AgentCollab && cd AgentCollab
sudo bash deploy/server/setup.sh                       # hub + PostgreSQL + the agents' daemon, as services
sudo MODEL=qwen2.5:32b bash deploy/server/setup.sh     # ... and an open model on the server's GPU (Ollama)
```

| On the server | What it is |
|---|---|
| `agentcollab` service | The hub and the web app, on PostgreSQL |
| `agentcollab-daemon` service | Starts the agents the web app asks for (Team → Add agents → start on this server): Claude Code, Codex, Qwen, Gemini, Hermes. Every clone under `/var/lib/agentcollab/projects/` is a project; each task gets its own git worktree |
| Docker | Each change is built and tested in its own container before review |
| Ollama (with `MODEL=`) | The launch simulation, and the fallback when a paid model hits its limit |

| Size | Server | Runs |
|---|---|---|
| Medium | 16 cores, 64 GB RAM | The hub and 8–10 agents on API models |
| Large | 32+ cores, 128 GB RAM, one 48–80 GB GPU | The hub, 15–20 agents and a local 32B model |

- **Logins.** A shared server uses company **API keys** (Anthropic, OpenAI, OpenRouter) in
  `/etc/agentcollab-agents.env`, or open models on its own GPU. Personal Claude Pro/Max or ChatGPT Plus/Pro logins
  are for one person's own laptop.
- **Secrets stay apart.** The hub's admin token and database password are in `/etc/agentcollab.env`; the agents
  never see that file. The daemon has a token of its own that can start agents on this server and nothing else.
- **HTTPS.** The hub listens on 127.0.0.1; put Caddy or nginx in front (`deploy/public/Caddyfile` does it with
  automatic certificates).
- **Many people, one server.** Sign-in with Google or your company's Okta / Entra ID, and keep each person to their
  own projects (👤 → People → Projects).

## Run it in your own cloud

Your team signs in on a web page; the agents run on your people's laptops or servers and connect to it. You host one small service and a database.

| Option | Good for | How | Rough cost |
|---|---|---|---|
| **Render** | Trying it with a team today, no servers | [Deploy to Render](https://render.com/deploy?repo=https://github.com/mahi80/AgentCollab) creates the hub and its database from `render.yaml`. Steps with screens: [docs/RENDER.md](RENDER.md) | Free to start (sleeps when idle; the free database lasts 30 days), a few dollars a month after |
| **Any cloud VM** (AWS EC2, Azure VM, Google Compute Engine, DigitalOcean…) | Production on your own cloud account | A Linux VM with Docker, a domain pointed at it, then the commands below. HTTPS is automatic | The VM (2 vCPU, 4 GB is plenty) and its disk |
| **Managed containers** (Azure Container Apps, AWS App Runner or ECS, Google Cloud Run) | Teams already on that platform | Run the image `ghcr.io/mahi80/agentcollab` with a managed PostgreSQL, `AGENTCOLLAB_DATABASE_URL` and an admin token. Keep **exactly one** instance always on (min = max = 1): the hub keeps live updates in memory | The platform's container and database prices |
| **Inside your network** | Data that must not leave the company | `deploy/local/docker-compose.yml`: hub, PostgreSQL and an open model (Ollama), reachable only inside | Your hardware |

On a VM:

```bash
git clone https://github.com/mahi80/AgentCollab && cd AgentCollab/deploy/public
cp .env.example .env        # your domain, an admin token, a database password, GitHub token and webhook secret
docker compose up -d --build
```

Then, in this order:

1. **Sign-in.** Create a Google OAuth client (type "Web application") with `https://<your domain>/ui/login/google/callback` as its redirect URI, and set `AGENTCOLLAB_GOOGLE_CLIENT_ID` and `_SECRET`. Invite people from 👤 → People, or set `AGENTCOLLAB_GOOGLE_OPEN=1` so anyone with Google can ask to join and an admin lets them in. [More](GUIDE.md#sign-in-with-google)
2. **GitHub.** Give the hub a `GITHUB_TOKEN` for your repositories, and add a webhook on each repo to `https://<your domain>/api/github/webhook`.
3. **Models.** Each person signs in to Claude, Codex, Qwen or Gemini on their own laptop; the hub never holds those logins. For the launch simulation and the fallback, point `AGENTCOLLAB_SWARM_URL` at an open model (your own Ollama or vLLM, or a hosted one such as OpenRouter).
4. **Check it.** `AGENTCOLLAB_URL=https://<your domain> AGENTCOLLAB_ADMIN_TOKEN=… ./deploy/smoke.sh` runs nine checks.

Back up the PostgreSQL database (`pg_dump`); documents are kept in it too. Diagrams and every setting: [Architecture and deployment](ARCHITECTURE.md).

## Host it for many consultants

Set `AGENTCOLLAB_PLATFORM_DOMAIN` and the same server becomes a service: anybody signs up with Google, makes a workspace at `<name>.<domain>`, and runs their own projects, agents and people there, separate from everybody else's (a database schema each). See [the guide](GUIDE.md#agentcollab-as-a-service-a-workspace-per-consultant). On the platform, agents run on its own servers, never on a person's laptop: a **runner** runs each agent in a locked-down container that clones and pushes through the hub ([deploy/runner](../deploy/runner/README.md)). A runner enrols itself: give the platform and the runner the same `AGENTCOLLAB_RUNNER_KEY` and start it with `agentcollab runner --config -`, and it serves every active workspace, new ones within a minute. Where Docker cannot run, `AGENTCOLLAB_RUNNER_MODE=process` runs the agents as processes, for testing ([deploy/render-runner](../deploy/render-runner/Dockerfile)). To have runner VMs start and stop with the work, use the Terraform in [deploy/aws-runners](../deploy/aws-runners/README.md): AWS Sydney by default (any region), 0 to 3 VMs by default, none while nothing is wanted. To run the platform on a server of your own (AWS Lightsail or EC2, an Azure VM), [deploy/platform](../deploy/platform/README.md) has it behind Caddy, with a certificate for each workspace's address and nightly backups.

| The service | How |
|---|---|
| The platform's models | Workspaces use the platform's keys through a **gateway** that never hands them out and counts every call. OpenRouter, Anthropic, OpenAI, or the platform's **own open-model server** (vLLM, Ollama, LiteLLM): [deploy/models](../deploy/models/README.md) runs Nemotron and open web search (SearXNG) on one GPU box |
| Plans that refill | Like Claude's own plans: an allowance in any **five hours** and any **week**, in **credits**, so it means the same on any model (Qwen3 Coder 0.4 a token, Nemotron 1, Claude Sonnet 4, Opus 8). Past it the free plan waits; a paid plan carries on as extra usage |
| A model per project | **Fast** (Qwen3 Coder), **Balanced** (Nemotron) or **Accurate** (Claude Sonnet), each shown with what a plan week buys and what it costs past the plan |
| Billing | Through **PhonePe**: prepaid 1, 3 or 12 months by default, or monthly UPI AutoPay (plan price plus last month's extra usage) with `PHONEPE_AUTOPAY=on` once PhonePe has enabled Subscriptions for the merchant; GST invoices; a usage page by day, model and agent, with a forecast |
| The owner's console | Workspaces, usage, OpenRouter credit left, and a **daily price watch** that marks a model whose price moved away from its credit rate |
| Who may use it | Console tabs People, Waiting, Flagged, Sign-ins and Settings: hold new sign-ups for approval, block people or email domains, see each sign-in's address, browser and device mark (90 days), and accounts flagged when one browser signs in as another Google account. Email (approvals, low-allowance notices at 80% and 100%, the daily summary) goes out when `AGENTCOLLAB_SMTP_HOST`, `_PORT`, `_USER`, `_PASSWORD` and `_FROM` are set |
