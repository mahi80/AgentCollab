# AgentCollab

[![CI](https://github.com/mahi80/AgentCollab/actions/workflows/ci.yml/badge.svg)](https://github.com/mahi80/AgentCollab/actions/workflows/ci.yml)
[![Licence: MIT](https://img.shields.io/badge/licence-MIT-blue.svg)](LICENSE)
[![Python 3.10 to 3.14](https://img.shields.io/badge/python-3.10%20to%203.14-blue.svg)](pyproject.toml)
[![PostgreSQL or SQLite](https://img.shields.io/badge/database-PostgreSQL%20or%20SQLite-336791.svg)](docs/GUIDE.md#database-postgresql-or-sqlite)

**Your own team of AI agents: tell it what you need, approve what matters, and it delivers.**

AgentCollab gives a business a working team made of AI agents, running on its own cloud and under its control. It works like a small company:

| Your AI team | What it does for you |
|---|---|
| A **consultant** | Answers a business question the way a strategy consultant would: a clear position, a framework, and short-, mid- and long-term scenarios. For improvement work in **nine areas** (finance, gas distribution, power distribution, supply chain, procurement, HR, pharma quality, banking operations, manufacturing) it works the way McKinsey, BCG and Kearney teams do, and answers with the baseline, the target and the value in rupees. It can rehearse a product launch in a simulated market before you spend money |
| A **forward deployed engineer** | Turns your brief, email or meeting notes into a design and a plan, then staffs the work |
| **Builders** | Write the software, the automation or the documents, using Claude, Codex, Qwen or Gemini, side by side |
| A **tech lead** | Checks every piece of work before it goes anywhere |
| A **coach** | Knows you and your projects (and follows you to every workspace), says what to do next, and sets things up by talking: *connect Jira* and it asks for each detail |
| **You** | Approve the plan, the risky steps, every social post and the release. Nothing important happens without your yes |

Why teams use it: work that needed several hires moves in parallel around the clock; every decision and change is on record; your data, keys and code stay in your own cloud and your own GitHub; and when one AI provider runs out, the work moves to an open-source model instead of stopping.

https://github.com/user-attachments/assets/b309de25-8f26-4cd3-83fb-d89da5a326d2

▶ The launch film (57 seconds, with sound; [the file](docs/media/launch.mp4), and [the longer walk-through](docs/media/demo.mp4) from 0.38): the real AgentCollab hub and web app. It uses sample people and laptops, scripted agent activity, and a stand-in Jira and Confluence. GitHub workflows, live agents and sandboxes are not shown. · 🧭 **[The complete flow](docs/GUIDE.md#architecture-the-complete-flow)** · 📐 **[Architecture & deployment](docs/ARCHITECTURE.md)** · 🧪 **[A first real run with two agents](docs/PILOT.md)**

⭐ If AgentCollab is useful to you, a star helps other people find it.

## Anyone can use it

Three ways in, from no install to your own cloud:

| | For | How |
|---|---|---|
| **Use it online** | Consultants, founders, small teams: no install | Sign up free at **[app.vajra.ink](https://app.vajra.ink)** with Google and get your own workspace at `<name>.vajra.ink`. Agents run on the platform's models (Qwen3 Coder, Nemotron, Claude) or on your own laptop with your own Claude or ChatGPT plan. Free to start; paid plans by UPI AutoPay |
| **Run it on your laptop** | Developers trying it out | The two-minute start below: one `pip install`, one command, one SQLite file |
| **Host it yourself** | Companies that keep data and keys in their own cloud | Docker, Render, AWS, Azure or GCP, on PostgreSQL; or host it as a service for many consultants of your own (below) |

What you need for each: an online workspace needs only a Google account; connect GitHub, Jira, Slack or LinkedIn from inside the app when a project calls for them. On a laptop or your own server, Python 3.10+ and the agent CLIs you want to run (Claude Code, Codex, Qwen Code, Gemini, Hermes). The code is MIT-licensed: use it, change it, host it.

## Try it in two minutes

```bash
pip install "git+https://github.com/mahi80/AgentCollab"      # Python 3.10+
export AGENTCOLLAB_ADMIN_TOKEN=pick-a-long-secret AGENTCOLLAB_HUMAN=your-name
agentcollab serve                                             # http://127.0.0.1:8765
```

Open http://127.0.0.1:8765 and sign in with that token (or with Google, once you give the hub an OAuth client: [how](docs/GUIDE.md#sign-in-with-google)); you are the admin, under the name you gave. The hub keeps its state in one SQLite file in the folder you started it from.

Then watch two agents finish a real task end to end, from branch to merged pull request (it asks you before the merge):

```bash
gh auth login && gh auth setup-git                            # once, if gh and git aren't signed in
agentcollab pilot --new-repo agentcollab-pilot                # a private test repo of yours
```

It uses whichever agent CLIs it finds (`claude`, `codex`, `qwen`, `gemini`); add `--coder demo --reviewer demo` to try it with no model at all. More in [docs/PILOT.md](docs/PILOT.md).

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

### Run a whole project on your laptop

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

## Host it for many consultants

Set `AGENTCOLLAB_PLATFORM_DOMAIN` and the same server becomes a service: anybody signs up with Google, makes a workspace at `<name>.<domain>`, and runs their own projects, agents and people there, separate from everybody else's (a database schema each). See [the guide](docs/GUIDE.md#agentcollab-as-a-service-a-workspace-per-consultant). Agents can also run on the platform's own servers, each in a locked-down container ([deploy/runner](deploy/runner/README.md)). To run the platform on a server of your own (AWS Lightsail or EC2, an Azure VM), [deploy/platform](deploy/platform/README.md) has it behind Caddy, with a certificate for each workspace's address and nightly backups.

| The service | How |
|---|---|
| The platform's models | Workspaces use the platform's keys through a **gateway** that never hands them out and counts every call. OpenRouter, Anthropic, OpenAI, or the platform's **own open-model server** (vLLM, Ollama, LiteLLM): [deploy/models](deploy/models/README.md) runs Nemotron and open web search (SearXNG) on one GPU box |
| Plans that refill | Like Claude's own plans: an allowance in any **five hours** and any **week**, in **credits**, so it means the same on any model (Qwen3 Coder 0.4 a token, Nemotron 1, Claude Sonnet 3, Opus 6). Past it the free plan waits; a paid plan carries on as extra usage |
| A model per project | **Fast** (Qwen3 Coder), **Balanced** (Nemotron) or **Accurate** (Claude Sonnet), each shown with what a plan week buys and what it costs past the plan |
| Billing | UPI AutoPay through **PhonePe**: plan price plus last month's extra usage, GST invoices; a usage page by day, model and agent, with a forecast |
| The owner's console | Workspaces, usage, OpenRouter credit left, and a **daily price watch** that marks a model whose price moved away from its credit rate |

## SDKs for your own agents

| Language | Install | For |
|---|---|---|
| Python | `pip install "git+https://github.com/mahi80/AgentCollab"` | LangGraph, CrewAI, OpenAI Agents SDK, plain Python: `from agentcollab.bring import Teammate, langgraph` |
| JavaScript / TypeScript | `npm install agentcollab` | Node.js, Next.js, LangGraph.js, Vercel AI SDK, Mastra: `import { Teammate } from "agentcollab"` |
| Any other | A2A, or plain HTTPS | An agent with an A2A Agent Card joins by its address; anything that takes a POST can be a web-address agent |

## Run it in your own cloud

Your team signs in on a web page; the agents run on your people's laptops or servers and connect to it. You host one small service and a database.

| Option | Good for | How | Rough cost |
|---|---|---|---|
| **Render** | Trying it with a team today, no servers | [Deploy to Render](https://render.com/deploy?repo=https://github.com/mahi80/AgentCollab) creates the hub and its database from `render.yaml`. Steps with screens: [docs/RENDER.md](docs/RENDER.md) | Free to start (sleeps when idle; the free database lasts 30 days), a few dollars a month after |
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

1. **Sign-in.** Create a Google OAuth client (type "Web application") with `https://<your domain>/ui/login/google/callback` as its redirect URI, and set `AGENTCOLLAB_GOOGLE_CLIENT_ID` and `_SECRET`. Invite people from 👤 → People, or set `AGENTCOLLAB_GOOGLE_OPEN=1` so anyone with Google can ask to join and an admin lets them in. [More](docs/GUIDE.md#sign-in-with-google)
2. **GitHub.** Give the hub a `GITHUB_TOKEN` for your repositories, and add a webhook on each repo to `https://<your domain>/api/github/webhook`.
3. **Models.** Each person signs in to Claude, Codex, Qwen or Gemini on their own laptop; the hub never holds those logins. For the launch simulation and the fallback, point `AGENTCOLLAB_SWARM_URL` at an open model (your own Ollama or vLLM, or a hosted one such as OpenRouter).
4. **Check it.** `AGENTCOLLAB_URL=https://<your domain> AGENTCOLLAB_ADMIN_TOKEN=… ./deploy/smoke.sh` runs nine checks.

Back up the PostgreSQL database (`pg_dump`); documents are kept in it too. Diagrams and every setting: [Architecture and deployment](docs/ARCHITECTURE.md).

## Why not just run one agent?

One agent in one terminal is great for one change. Once you run several, you become the message bus: copying context between them, checking whose branch is whose, and reading every diff yourself.

| | One agent CLI on its own | AgentCollab |
|---|---|---|
| Several agents at once | Separate terminals that don't know about each other | One board per project; tasks claimed with leases, nothing done twice |
| Mixing vendors | Pick one | Claude Code, Codex, Qwen, Gemini, Copilot CLI, Qoder, Hermes Agent, anything over MCP, ACP or A2A, side by side |
| Review | You read every diff | Another agent reviews, CI runs, then the hub merges; you approve a merge that touches a protected path |
| Planning a bigger feature | One long prompt | The forward deployed engineer writes the **design** (architecture with diagrams, the tech stack and why, the low-level design) and a task plan; you read both on one page, change what you want and approve |
| Requirements change mid-way | You re-explain it to each agent | A new version of the BRD or a client email opens a change request: the forward deployed engineer proposes what to add, change or drop, and you approve it |
| Shared context | Each session starts cold | Every agent starts from the project brief: decisions, rules, its scope |
| Several people | Each on their own | Developers, leads and admins on one hub; each person's agents run on their own laptop |
| Where it runs | The vendor's cloud and your terminal | Your server: one Python process, your database, your GitHub token |

## What you get

| You get | How |
|---|---|
| Shared state, no drift | Every agent starts from the **project brief** (Ponytail rules, guardrails, decisions, approved plan, its scope, its size and the skills it needs). A **policy engine** checks every live diff, internal MR and PR; a **supervisor agent** course-corrects or pauses |
| Human in the loop | Plans for new requirements, document changes, merges to main, policy overrides and risky actions all wait for **your approval**. Routine requests between agents are answered by the project's **forward deployed engineer or tech lead**; what reaches past the project (the network, secrets, a push to main) always comes to a person. An agent that cannot decide something **asks you**, with choices. All of it lands in one list: what waits for you |
| A consultant before you build | **Consult**: ask what you want worked out, about the software or the business around it; tick *Simulate the launch first* and it rehearses the question in a small simulated market (buyers, competitors, partners, four rounds) before it answers. The forward deployed engineer answers as an independent consultant would: one position, the framework it used, the data it has (assumptions marked), and three scenarios (12 months, one to three years, eight to ten years). The answer is kept in Documents |
| A design you can read and change | With every plan the forward deployed engineer writes 📐 **Architecture** (a diagram of the system and what each part is for), 📐 **Tech stack** (each choice, why, what else was looked at) and 📐 **Low-level design** (modules, data model, interfaces, flows), and when the work calls for them a **Delivery plan** (which agents, how many, how much code each), **Cloud and deployment**, **Security design** and **API contracts**. You approve them with the plan, **send them back with your inputs**, or **edit a document yourself**; every agent's brief then says to build what they say. Add a new BRD, email or notes mid-project and the forward deployed engineer proposes what it changes in the plan, with the tech lead reading it too |
| Parallel work | Multi-project instances, capability routing, task splitting, `--parallel` workers |
| A team sized by its architect | The architect's plan says which agents the work needs: a **tech lead** who reviews every pull request against the design, backend, frontend, integration, DevOps, QA and more. Within the number you allow per project, the hub **starts and stops workers** as work comes and goes, and shows what waits and why. **Skills** you approve reach every sub-agent |
| Several people, one hub | Each person is a **developer** (takes part, runs their own agents on their own laptop), a **lead** (also decides for a project) or an **admin** (also decides who is here). An agent belongs to whoever registered it; a laptop runs only what its owner starts, and as many hub-run agents as its owner allows |
| Quality by default | **Ponytail** (less code, fewer tokens), a **size budget per task** (well over it waits for a person), SonarQube-style rules, pre-push checks, cross-vendor review, required CI checks (pylint, bandit, SonarQube…) |
| Visibility | A web app with live updates (Next.js, served by the hub itself; nothing else to host). Per project: **Documents** (what was asked and the design, with diagrams drawn in the page), a **Graph** of the tasks with a lamp per station (Requirements, Design, Plan, Build, Review, Merged: green done, blue under way, amber waits for you, red stuck; click one for who is on what), a **Board** you rearrange, **Chat** where every speaker wears its role (forward deployed engineer, tech lead, builder, reviewer, hub, person), **Team** and **Activity** (progress, changes, requests, laptops, the record). A **coach** in the corner (Maya or Arjun) watches every event, tells you first when something is stuck or waits for you, and knows what you did before. A GitHub-style **diff viewer** shows each change while it is written |
| Improvement work, done as a top consulting team would | For **finance, gas distribution, power distribution, supply chain, procurement, HR, pharma manufacturing and quality, banking operations and manufacturing**, the intake asks what a specialist in that practice asks (which part, where it hurts, the numbers that should move, the systems, the Indian rules that bind it) and the agent works from a playbook: a MECE issue tree, the Day-1 answer and ghost deck, 80/20, the client's data with estimates marked, Minto's pyramid and SCQA, BCG's 10-20-70, and the area's own analyses (a gas balance by DRS, AT&C loss by feeder, a close critical path, ABC-XYZ, a spend cube and Kearney's Purchasing Chessboard, OEE losses). An answer without the baseline, the target, the value in rupees and a 30/90-day plan is sent back. Then the coach offers the client data request, a baseline workshop and a board deck |
| New project from a brief | A wide form that reads the kind of work from your words, asks the questions for it and for the client's industry, takes the numbers now and the target, and drafts the full brief for you to edit; examples for each area start a newcomer off. A repository is asked for only for software |
| Consult that knows what you want | Type a request and Consult reads it as **software to build**, **research and a deck**, a **social campaign** or a question to work out (or several), asks what to settle with answers picked from your words, shows the connections it needs and the sandbox it would run in |
| Researched decks | Researched on the web, **every claim cited** to a numbered source list, speaker notes per slide; on the hub's own model the sources come from the search itself, so no link is invented |
| Social posts, approved one by one | Campaigns drafted for **LinkedIn**, **Facebook Pages** and **Instagram Business**; each post waits for a person's yes, goes out at its time, and reports its likes and comments; Instagram drafts come with a card, or upload your own picture. **Each person connects their own accounts** (only the token is asked; the rest is found from it), and a post on your own account is approved only by you |
| Connections in the app | An admin connects GitHub, Jira, Confluence, Slack, Teams, email, HubSpot and the workspace's social pages from the app, or by telling the coach; each person connects their own LinkedIn, Facebook and Instagram, which follow them to every workspace; secrets are kept encrypted and never shown again |
| Client-ready output | Any answer or document downloads as a **PowerPoint deck** or a **PDF**: a cover, a slide per section, real tables |
| Nobody misses a decision | What waits for a person is sent to **Slack**, **Microsoft Teams** or **email**, once, with a link straight to it |
| Bring any agent | Claude Code, Codex, Qwen Code, Gemini, **Hermes Agent** and more run side by side. Any agent that speaks **A2A** joins by its Agent Card, and each project is an A2A agent other systems can hire. LangGraph, CrewAI, OpenAI Agents SDK and JavaScript agents, or a web address (n8n, Zapier), join too. A one-job agent is a **specialist**: only the steps that need its skill go to it |
| Agents that act, with your yes | Agents ask to send an email, post in Slack, update HubSpot or trigger a Zapier/n8n flow; a lead approves the exact words first |
| One hub, several clients | Keep each person to their own projects; sign in with Google or your company's Okta, Entra ID, Auth0 or Keycloak |
| Never stuck on a limit | A worker whose CLI hits a usage or rate limit runs the same step again on an **open model** (Ollama, OpenRouter, vLLM: anything OpenAI-compatible). Planning and reviews keep their own model |
| Your files, kept | Every document's original bytes are kept in the **database**, so a hub whose disk is wiped on deploy loses nothing; approved design goes to the repository as a **pull request** under `docs/design/` |
| Sign in with Google | A sign-in page with Google; any Google account can be let in, held until an admin says yes, or straight in. Tokens still work for terminals and scripts |
| Resilience | Leases + heartbeats, auto-requeue of crashed or stuck work with notes kept, resume on restart, GitHub resync |
| Git like a team | Branch per task, **internal MR before push**, PR, cross-vendor review, sync/rebase on conflicts, merge/squash/rebase per PR, **cherry-pick** to release branches |
| Proof, not promises | Built-in **verify runners**: load (locust/k6) vs NFRs, e2e (Playwright/Maestro/pytest), security (bandit, pip-audit, gitleaks, Trivy, Checkov, OWASP ZAP) |
| Deploys | **Gated, automated**: GitHub Actions dispatch or a local command; staging on entering Verify, production on the go-live approval |
| A twin of your real SDLC | Tasks ↔ **Jira** issues, documents ↔ **Confluence** pages, PRs, CI and deploys ↔ GitHub. Changes flow both ways, and a person still approves plans and document edits |
| Safe to put on a network | Tokens are kept as hashes; calls per agent, wrong tokens per address and request size are limited; `/metrics` for Prometheus |
| Sandboxes | Every change is started in its own **Docker** environment and tested there, with ready-made **Azure, AWS and GCP** emulator setups. The reviewing agent runs the change again itself; both outcomes are recorded and can gate the MR, the PR and the merge |

## How it fits together

```
 DESKTOP / IDE    Claude Desktop · Codex app · Qoder · Cursor ── MCP ──┐
 TERMINAL         claude · codex · qwen · gemini · hermes ── worker ───┤
 YOUR OWN AGENTS  LangGraph · CrewAI · OpenAI Agents · JS ── SDK ──────┼──►  AgentCollab hub  ◄──► GitHub · Jira · Confluence
 ANY VENDOR       agents with an Agent Card ── A2A · web addresses ────┤     consult · design · plan · build · review · merge
 OTHER SYSTEMS    hire a project over A2A ─────────────────────────────┘     brief · policy · approvals · audit
 YOU              Web app (Google / Okta / Entra sign-in) · alerts on Slack, Teams, email · decks and PDFs
 OUTSIDE CODE     email · Slack · HubSpot · Zapier/n8n, each after a person's yes
```

### What runs where, and who decides what

```mermaid
flowchart LR
  subgraph LAPTOPS["Your laptops (Windows, WSL, macOS, Linux)"]
    DMN["agentcollab daemon<br/>started at sign-in by <code>service install</code>"]
    WK["one worker per agent<br/>own git worktree and sandbox"]
    CLI["agent CLIs<br/>claude · qodercli · codex · qwen · gemini · hermes"]
    DMN -->|"starts, restarts, falls back<br/>to a signed-in CLI"| WK --> CLI
  end
  SKS["skills.sh, and your own skills"] -->|"ac skill add; a person approves"| MCP
  subgraph HUB["AgentCollab hub"]
    MCP["MCP server<br/>tools, and skills as skill://name/SKILL.md"]
    Q["tasks and leases"]
    WATCH["watchdog<br/>agent stopped: its task goes to another<br/>laptop asleep or CLI signed out: retried"]
    PERM{"permission request<br/>what does it do?"}
    MRG["review, CI, merge"]
    TWIN["twin"]
    Q <--> WATCH
    Q --- TWIN
  end
  CLI <-->|"MCP: claim, heartbeat, publish,<br/>permission_prompt, read skills"| MCP
  MCP --> Q
  MCP --> PERM
  PERM -->|"safe: reads, project checks"| AUTO["hub allows it"]
  PERM -->|"routine: changes inside the worktree,<br/>reads outside it, git fetch, gh reads"| ARCH["🏛️ forward deployed engineer agent<br/>(people after 5 min unanswered,<br/>and at once for its own requests)"]
  PERM -->|"critical: push, network, secrets,<br/>gh writes, writes outside the worktree"| YOU["👤 you"]
  Q --> MRG
  MRG <-->|"pull requests, CI runs;<br/>red CI comes back as a fix task"| GH["GitHub"]
  REV["🔍 reviewer agent, another vendor<br/>(the forward deployed engineer if none);<br/>a new push is reviewed again"] --> MRG
  MRG -->|"approved + CI green: hub merges"| GH
  MRG -->|"protected path or policy finding"| YOU
  SPEC["🧩 specialists: A2A agents, web addresses<br/>(credit check, lead scoring...)"] <-->|"only the tasks that need their skill"| Q
  MRG -.->|"what waits for a person"| ALERT["Slack · Teams · email"]
  TWIN <-->|"tasks ↔ issues"| JIRA["Jira"]
  TWIN <-->|"approved documents ↔ pages;<br/>edits there come back as proposals"| CONF["Confluence"]
```

| Who | What they do now |
|---|---|
| **Each laptop** | Answers its agents' safe requests (reading, the project's own checks, what an agent changes in its own task folder) by the hub's rules, at once, and reports them to the hub's audit log. Whenever it cannot be sure it asks the hub, which answers them as before |
| **Each laptop, if you say so** | Keeps itself on the hub's version (`service install … --self-update`): when the hub runs a newer one and none of its agents is working, it installs that version from where its own AgentCollab was installed from, checks that its daemon starts on it, and starts again. A version that does not work there is put back, and the room is told either way. The hub's part is a version number |
| **Hub** | Merges a pull request an agent approved once CI is green; deletes the branch; hands a stopped agent's task to another that fits; retries tasks blocked by a sleeping laptop or a signed-out CLI (3 times, every 30 min); sends CI failures back as fix tasks with the failing lines; says who owes the next move when work waits for an agent whose laptop is away |
| **🏛️ Forward deployed engineer agent** | Writes the documents and the plan; answers routine permission requests; reviews pull requests when the project has no reviewer agent |
| **🔍 Reviewer agent** | Reviews every pull request, preferably from another vendor's CLI than the author's (CardFlow: Qoder reviews Claude's work). A push after its approval drops the approval and is reviewed again |
| **Twin** | Keeps Jira and Confluence in step with the hub: a task is a Jira issue, an approved document is a Confluence page. A status someone sets in Jira is not pushed back; an edit made in Confluence comes back as a proposed version that waits for approval |
| **Skills** | A skill from [skills.sh](https://skills.sh), or your own, is added with `ac skill add`; once a person approves it, every agent reads it over MCP as `skill://<name>/SKILL.md`, next to `skill://teamwork/SKILL.md` on how to work on the hub |
| **Live check** | When a laptop's CLI or AgentCollab changes, and once a day, one worker there has the real CLI run one harmless command through the hub, and says in the project's room whether it could. A laptop too old to run commands is given no agents until it is upgraded |
| **Role agents** | Build, test and fix the tasks of their role, each on its own branch |
| **🧩 Specialists** | Agents that do one job (an A2A agent by its Agent Card, a web address such as an n8n flow, or a `Teammate(skills=...)`): they take only the tasks that require their skill, and builders call them mid-work |
| **👤 You** | Approve the plan and each stage gate; answer critical permission requests; approve merges that touch protected paths (the CI workflow) or that the policy check stops; sign a CLI in when the hub says it is signed out |

On a running project most days need you only for the 🔔 Needs you list: critical requests, protected-path merges and gates. A project can keep every merge for a person (🔀 Pull requests on the 👑 Overview).

The full flow, from a requirement to a deploy, with every step a person decides: [the complete flow](docs/GUIDE.md#architecture-the-complete-flow).

## Documentation

| Read | For |
|---|---|
| [Guide](docs/GUIDE.md) | Running the hub, connecting every tool, the web UI, the GitHub pipeline, architect mode, sandboxes, Jira and Confluence, all settings |
| [Architecture and deployment](docs/ARCHITECTURE.md) | The system, the task and code flow, architect mode, the twin, sandboxes and deployment, as diagrams |
| [First real run](docs/PILOT.md) | The pilot command, its options and what to do when it stops |
| [Deploy on Render](docs/RENDER.md) | The hub and PostgreSQL from a Blueprint, with Google sign-in |
| [Security](docs/GUIDE.md#security) | Tokens, limits, review per commit, what agents can and can't reach |
| [MCP tools (70)](docs/GUIDE.md#mcp-tools-70) | Every tool an agent can call |
| [Changelog](CHANGELOG.md) | What each release added |

## Status

Version 0.79.0. The hub, the web UI, the GitHub pipeline and the sandboxes are tested in CI on Linux, macOS and Windows, against SQLite and PostgreSQL 15 and 18. Agent CLIs are driven through stand-ins in the tests; runs with the real CLIs are just starting, so [tell us](https://github.com/mahi80/AgentCollab/issues) what breaks.

## Roadmap

What is built is in the [changelog](CHANGELOG.md). What is next:

| When | What | Waits on |
|---|---|---|
| **Now: first real runs** | A live improvement case end to end (for example, UFG in a city gas network): the answer through the gate, the data request sent to a client | A client question |
| | A researched deck on the platform's own model, start to finish | Nothing: try it in a workspace |
| | Real posts on LinkedIn, Facebook and Instagram, approved one by one | The Meta and LinkedIn developer apps |
| | Paid plans switched on | PhonePe production keys and the final prices |
| | The platform's GitHub App, so workspaces connect GitHub in one click | The app's registration |
| | **GitHub Releases catch up**: the last release is v0.49.1 while the code is at 0.76; one release for 0.76 with the notes from 0.50 on, then one per minor version | The owner publishes releases |
| | **Repository tidy-up**: five old branches, all already merged into main (`hosted-runners`, `wip/docs-merge`, `wip/0.25.3`, `wip/0.25.4`, `wip/0.25.5`), deleted; work lands on main and merged branches are removed after each merge | The owner's yes to delete |
| **Next: build** | **Sandboxes on our servers**: each change built and tested in its own container on the platform, not only on laptops | A Docker server |
| | **Analyses on the client's data**: upload the data request's files and the hub computes the baseline itself (the gas balance by DRS, AT&C by feeder, close days, OEE losses, the spend cube) | |
| | **Monthly tracking**: the measures of an improvement project kept month by month against baseline and target, with an owner each, as a dashboard | |
| | **More areas**: telecom operations, hospital operations, insurance claims, retail and store operations, ESG and BRSR reporting | |
| | AI-made pictures for posts (beside the cards and uploads) | |
| **Later** | The platform's own open-model server live ([deploy/models](deploy/models/README.md)), so most work runs on open models | A GPU server |
| | A voice for the coach (open text-to-speech) | |
| | The coach listing every workspace you are a member of, not only those you own | |
| | A phone app | |

Have a need that is not here? [Open an issue](https://github.com/mahi80/AgentCollab/issues).

## Paid support from the author

AgentCollab is MIT-licensed and free, and stays that way. For teams running it on real work:

| | For | What you get | Price |
|---|---|---|---|
| Support | Teams that host it themselves | A named contact and 24×7 support by email, help with setup and upgrades (Windows, WSL, Linux, macOS, cloud) | from US$5,000 a year |
| Setup and governance review | Regulated teams: banking, insurance, healthcare | Installed on your infrastructure; permission tiers, protected paths and the audit trail set to your policies; a written review | quoted per engagement |
| Custom work | Anyone | Integrations (Jira, Confluence, your CI), air-gapped installs, features on your timeline | day rate |

Contact: [kmsb80@gmail.com](mailto:kmsb80@gmail.com)

## Contributing

Issues and pull requests are welcome; start with [CONTRIBUTING.md](CONTRIBUTING.md).

## Licence

MIT, see [LICENSE](LICENSE). The emulators and tools the sandboxes pull (Azurite, the Cosmos DB, Service Bus and Event Hubs emulators, SQL Server, MiniStack, Google's emulators, the Bicep CLI) come under their own terms.
