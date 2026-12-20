# AgentCollab

[![CI](https://github.com/mahi80/AgentCollab/actions/workflows/ci.yml/badge.svg)](https://github.com/mahi80/AgentCollab/actions/workflows/ci.yml)
[![Licence: MIT](https://img.shields.io/badge/licence-MIT-blue.svg)](LICENSE)
[![Python 3.10 to 3.14](https://img.shields.io/badge/python-3.10%20to%203.14-blue.svg)](pyproject.toml)
[![PostgreSQL or SQLite](https://img.shields.io/badge/database-PostgreSQL%20or%20SQLite-336791.svg)](docs/GUIDE.md#database-postgresql-or-sqlite)

**A team of AI agents that does consulting work, writes the deck and builds the software, while you approve what matters.**

You describe the work in plain English. AgentCollab (hosted as **[Vajra](https://app.vajra.ink)**) splits it up, gives it to AI agents, has another agent check it, and stops at every point where a person must say yes. You get an answer, a deck, posts or working code — and a record of every step.

https://github.com/user-attachments/assets/e8b68815-26ca-4e86-89a1-c1bb7539259d

▶ The 2-minute film: one consulting engagement from sign-in to the answer, the board deck and the software ([the file](docs/media/launch.mp4)). The step-by-step version with screenshots is the **[user guide](docs/guide/README.md)**.

## Which one are you?

| You are | You use it to | You need |
|---|---|---|
| **A consultant** (strategy, operations, IT) | Answer a client's question with numbers, turn it into a board deck, and get the software built | A Google account. Nothing to install |
| **A consulting firm serving companies** | Take on more client work with the same team: the analysis, the board deck and the software the recommendation needs | A Google account; GitHub only for the software part |
| **A developer** (any stack: frontend, backend, full stack, mobile, data, DevOps) | Run Claude Code, Codex, Qwen, Gemini and Hermes side by side on one board, on your repositories in any language, with review and CI before anything merges | Nothing on Vajra. To run agents on your own machines: your own hub (Linux, macOS or WSL), Python 3.10+ and the agent CLIs you use |
| **A company or IT team** | Run the same thing on your own cloud, with your keys, data and code staying inside | Docker or a cloud account and PostgreSQL ([how](docs/DEPLOY.md)) |

## Two ways to use it, end to end

Pick one. They are separate setups; you never need more than one.

### A. Our hosted hub, nothing installed

For consultants, and anyone who wants to start in five minutes. Agents run on Vajra's own servers and models: nothing runs on your laptop, and client code and data never sit on a personal machine.

1. Go to **[app.vajra.ink](https://app.vajra.ink)** and continue with Google.
2. Name your workspace. It lives at `<name>.vajra.ink`.
3. For software only: click **Connect GitHub** and choose *All repositories*.
4. **New project**, describe the work, attach the client's files. Done: answers, decks and code come back to the project page.

### B. Your own hub (on your laptop, a server or your cloud)

For trying it offline, or for companies that keep everything inside their own network. You run the hub and the agents on machines you manage, under your own security policies; nothing touches Vajra.

1. `pip install "git+https://github.com/mahi80/AgentCollab"` (Python 3.10+).
2. `export AGENTCOLLAB_ADMIN_TOKEN=pick-a-long-secret AGENTCOLLAB_HUMAN=your-name`, then `agentcollab serve`.
3. Open http://127.0.0.1:8765 and sign in with that token. Then follow [try it in two minutes](#for-developers-try-it-in-two-minutes) below.
4. For a team or production: Docker, Render, AWS, Azure or GCP on PostgreSQL, in [docs/DEPLOY.md](docs/DEPLOY.md).

## If you are a consultant

An example from start to finish. Your client, a city gas company, loses 4.8% of its gas and wants it under 2%.

| Step | You do | Vajra does |
|---|---|---|
| 1. Sign up | Go to **[app.vajra.ink](https://app.vajra.ink)**, continue with Google, name your workspace | Gives you `yourname.vajra.ink`. Maya, the coach, asks what you do and suggests the first step |
| 2. Start the engagement | **New project → A consulting answer**. Type the client, the question, and attach what they sent (meeting notes, Excel, PDFs). Pick **Quick** or **Deep** research: Deep has a research model read the web for several minutes, for more of your credits | Reads every sheet of the Excel and works out the totals from every row, so the numbers come from the client's data, not guesses |
| 3. Get the answer | Wait a few minutes | Writes the answer the way a top strategy firm would: the answer first, the baseline (4.8%), the target (2%), the value in rupees (₹24.9 crore a year), the causes in order, the worst zones, a 30/60/90-day plan, how to measure it, and sources. Every rupee figure is checked by arithmetic, and a second reader checks each claim against its source, before you see it |
| 4. Make the board deck | In the project, ask: *"Make a board deck on this"* | Builds the deck from your project's documents first and the web only for outside facts from the client's country, every claim cited. Download it as PowerPoint or PDF |
| 5. Next steps | Click Maya's suggestions | Drafts the data request to the client and the workshop agenda |
| 6. Tell the market (optional) | Ask for *"three LinkedIn posts on what we learned"* | Writes drafts. **Nothing is posted until you approve each one** |
| 7. Build the tool (optional) | **New project → Build software**, attach the client's requirements | Writes the design for you to approve, splits it into tasks, agents build each one on GitHub, another agent reviews, tests run, then it merges. You approve the plan and anything risky |
| 8. Client changes their mind | Add their email to the project | Turns it into a change request: what to add, change or drop, for you to approve |

**What stays with you:** every decision that matters — the plan, each social post, risky steps, merges to protected code — waits in one list for your yes, and can reach you on Slack, Teams or email.
**What it costs:** free to start; usage is counted in credits on the Usage page. Paid plans that refill monthly are coming soon ([pricing](https://app.vajra.ink/pricing)).
**Where the work lives:** your workspace, and your own GitHub for code. Clients' files are not shared with other workspaces.

Nine improvement areas have their own playbook (finance, gas distribution, power distribution, supply chain, procurement, HR, pharma quality, banking operations, manufacturing): the answer always has a baseline, a target, the value in rupees and a plan, or it is sent back.

## If you are a consulting firm serving companies

**How it helps your practice**

| Today | With Vajra |
|---|---|
| A small team can run only a few engagements at once | Agents do the first draft of the analysis, the deck and the code; your consultants review and decide, so the same team carries more clients |
| Numbers are worked by hand from the client's Excel, and mistakes slip through | Every sheet is read and totalled from all its rows; each rupee figure and ranking is checked by arithmetic, and a second reader checks every claim against its source, before the client sees it |
| The recommendation ends in a deck, and the software it needs is a separate project with a separate vendor | The same engagement goes on to build it: design, plan, code, review and tests, in the client's or your GitHub |
| Scope changes arrive as emails and get lost | Drop the client's email into the project: it becomes a change request with what to add, change or drop |
| Hard to show the client what was done and who approved it | Every step, review and approval is on the record, and the plan, risky steps and merges wait for your yes |

**How you use it on an engagement**

1. Sign up at **[app.vajra.ink](https://app.vajra.ink)**, name your workspace (one per firm, a project per client).
2. **New project → A consulting answer**: the client, their question, and the files they sent. You get the answer, then *"make a board deck on this"* for the deck (PowerPoint or PDF).
3. When the recommendation needs software: **Connect GitHub** (choose *All repositories*), then **New project → Build software** with the client's requirements; tick *Create a new private repository* or pick the client's.
4. Approve the design and the plan when they are ready, or send them back with a note.
5. Agents build in parallel, each task on its own branch and pull request; another agent reviews it, CI runs, and the hub merges. You and the client follow it on the project's board.
6. Nothing to install: agents run on Vajra's servers and models. A client that needs everything inside its own network gets its own hub (way B above).

## If you are a developer

On Vajra the agents run on its servers. To run them on your own machines with your own subscriptions, host your own hub (way B above): Linux, macOS or WSL on Windows. Your project can be in any language or framework: React, Next.js, Node, Java, .NET, Go, Python, Flutter, Terraform and so on. The agents work in your repository with its own build and tests; your CI decides what passes. Python is only what the hub and its runner are written in, the way you don't need to know Go to use Docker.

Run it on your own machine in two minutes (below), mix agent CLIs from different vendors on one board, and bring your own agents through the JavaScript/TypeScript or Python SDK, MCP, ACP or A2A. Every way to run it, from one laptop to your own cloud: [docs/DEPLOY.md](docs/DEPLOY.md).

## Your AI team, at a glance

| Who | What they do |
|---|---|
| **Consultant** | Answers the business question with numbers, a plan and sources |
| **Forward deployed engineer** | Turns a brief, email or meeting notes into a design and a plan, and staffs the work |
| **Builders** | Write the code, automation or documents, with Claude, Codex, Qwen or Gemini side by side |
| **Tech lead** | Reviews every piece of work before it goes anywhere |
| **Coach (Maya or Arjun)** | Knows you and your projects, says what to do next, connects tools when you ask |
| **You** | Approve the plan, the risky steps, every social post and the release |

⭐ If AgentCollab is useful to you, a star helps other people find it.

## For developers: try it in two minutes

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

Docker, a whole project on one laptop, one big server, your own cloud: [every way to run it](docs/DEPLOY.md).

## Deployment

| You want | What runs, and where | How |
|---|---|---|
| **To use it, nothing to run** | Vajra hosts the hub, the database, the model gateway and the runners that run the agents | Sign up at [app.vajra.ink](https://app.vajra.ink) |
| **Try it on one machine** | The hub on SQLite; agents in your terminals | `agentcollab serve` ([two minutes](#for-developers-try-it-in-two-minutes)), or `docker run … ghcr.io/mahi80/agentcollab` ([Docker](docs/DEPLOY.md#docker)) |
| **A team on its own server or cloud** | The hub and PostgreSQL behind HTTPS; agents on your people's machines or your own runner | A VM with Docker and [deploy/public](deploy/public) · Render from [render.yaml](render.yaml) ([steps](docs/RENDER.md)) · AWS, Azure or GCP containers ([options](docs/DEPLOY.md#run-it-in-your-own-cloud)) |
| **Everything inside your network** | Hub, PostgreSQL and an open model (Ollama); nothing leaves | [deploy/local/docker-compose.yml](deploy/local/docker-compose.yml) |
| **A service for many consultants, like Vajra** | The platform (a workspace per consultant at `<name>.<domain>`, Google sign-in, plans, owner console), the gateway to the models, and **runners**: each agent in its own locked-down container, cloning and pushing through the hub, so no GitHub key or client code sits on a person's laptop | [deploy/platform](deploy/platform/README.md) for the platform; [deploy/runner](deploy/runner/README.md) for a Docker runner, which enrols itself in every workspace with one shared key; [deploy/aws-runners](deploy/aws-runners/README.md) for runner VMs on AWS that start when agents wait and shut down when idle (Terraform); [deploy/models](deploy/models/README.md) for your own open-model server |

Every option, with commands, costs and settings: [docs/DEPLOY.md](docs/DEPLOY.md). How the pieces connect: [architecture](docs/ARCHITECTURE.md).

## What you get

| | |
|---|---|
| **Consulting, done properly** | Consult answers with one position, its framework, the data (assumptions marked) and three scenarios. Improvement work in nine areas follows a playbook: a MECE issue tree, the Day-1 answer, 80/20, the area's own analyses, and an answer with the baseline, the target, the value in rupees and a 30/90-day plan, or it goes back |
| **A design before the build** | With every plan the forward deployed engineer writes the architecture, tech stack and low-level design, with diagrams; you approve, send back or edit them. A new BRD or client email mid-project becomes a change request |
| **Agents of every vendor** | Claude Code, Codex, Qwen Code, Gemini, Hermes, Copilot CLI and Qoder side by side; anything over MCP, ACP or A2A; LangGraph, CrewAI and JavaScript agents; n8n or Zapier as a web address |
| **Review and merge like a team** | Branch per task, internal MR, PR, cross-vendor review, CI, then the hub merges; protected paths wait for you |
| **You decide what matters** | Plans, risky actions, merges to main, deploys and every social post wait for your yes, in one list, and reach you on Slack, Teams or email |
| **A coach** | Maya or Arjun knows you and your projects, says what to do next, and connects tools by talking |
| **Researched decks and campaigns** | Web research with every claim cited, as PowerPoint or PDF, quick (about a minute) or deep (a research model reads the web for several minutes); LinkedIn, Facebook and Instagram posts approved one by one |
| **Sandboxes** | On your own hub, each change runs in its own Docker environment, with Azure, AWS and GCP emulators, and the reviewer runs it again |
| **Never stuck on a limit** | When a CLI hits its usage limit, the step runs again on an open model |
| **A twin of your SDLC** | Tasks ↔ Jira, documents ↔ Confluence, PRs, CI and deploys ↔ GitHub |
| **Safe for client work** | Your workspace, your GitHub, your keys; agents never see credentials; every decision on record |
| **Hosted or yours** | Online at [app.vajra.ink](https://app.vajra.ink), where agents run on Vajra's servers, or on your own server or cloud |

All of it, with how each works: [docs/FEATURES.md](docs/FEATURES.md).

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
| Several people | Each on their own | Consultants, developers, leads and admins on one hub; the agents run on Vajra's servers, or on your own machines with your own hub |
| Where it runs | The vendor's cloud and your terminal | Vajra's servers with nothing to install, or your own server: one Python process, your database, your GitHub token |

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

What runs on the laptops, the hub and GitHub, and who decides what: [architecture](docs/ARCHITECTURE.md#what-runs-where-and-who-decides-what). The full flow from a requirement to a deploy: [the complete flow](docs/GUIDE.md#architecture-the-complete-flow).


## SDKs for your own agents

| Language | Install | For |
|---|---|---|
| Python | `pip install "git+https://github.com/mahi80/AgentCollab"` | LangGraph, CrewAI, OpenAI Agents SDK, plain Python: `from agentcollab.bring import Teammate, langgraph` |
| JavaScript / TypeScript | `npm install agentcollab` | Node.js, Next.js, LangGraph.js, Vercel AI SDK, Mastra: `import { Teammate } from "agentcollab"` |
| Any other | A2A, or plain HTTPS | An agent with an A2A Agent Card joins by its address; anything that takes a POST can be a web-address agent |

## Documentation

| Read | For |
|---|---|
| [User guide, step by step](docs/guide/README.md) | From signing up to an answer, a deck, a campaign and software, with screenshots |
| [What you get](docs/FEATURES.md) | Everything it does, in one table |
| [Ways to run it](docs/DEPLOY.md) | Docker, a laptop, one big server, your own cloud, a service for many consultants |
| [Guide](docs/GUIDE.md) | Running the hub, connecting every tool, the web UI, the GitHub pipeline, architect mode, sandboxes, Jira and Confluence, all settings |
| [Architecture and deployment](docs/ARCHITECTURE.md) | The system, the task and code flow, architect mode, the twin, sandboxes and deployment, as diagrams |
| [First real run](docs/PILOT.md) | The pilot command, its options and what to do when it stops |
| [Deploy on Render](docs/RENDER.md) | The hub and PostgreSQL from a Blueprint, with Google sign-in |
| [Security](docs/GUIDE.md#security) | Tokens, limits, review per commit, what agents can and can't reach |
| [MCP tools (70)](docs/GUIDE.md#mcp-tools-70) | Every tool an agent can call |
| [Changelog](CHANGELOG.md) | What each release added |

## Status

Version 0.82.54. The hub, the web UI, the GitHub pipeline and the sandboxes are tested in CI on Linux, macOS and Windows, against SQLite and PostgreSQL 15 and 18. Agent CLIs are driven through stand-ins in the tests. End-to-end runs with the real tools (a consulting answer and deck from a client's data, and Claude Code and Hermes building on the hosted runner through to a reviewed pull request) passed in December 2026; [tell us](https://github.com/mahi80/AgentCollab/issues) what breaks.

## Roadmap

What is built is in the [changelog](CHANGELOG.md). What is next:

| When | What | Waits on |
|---|---|---|
| **Now: first real runs** | A live improvement case end to end (for example, UFG in a city gas network): the answer through the gate, the data request sent to a client | A client question |
| | Real posts on LinkedIn, Facebook and Instagram, approved one by one | The Meta and LinkedIn developer apps |
| | Paid plans switched on | PhonePe production keys and the final prices |
| **Next: build** | **Analyses on the client's data**: upload the data request's files and the hub computes the baseline itself (gas balance by DRS, AT&C by feeder, close days, OEE losses, the spend cube) | |
| | **Monthly tracking**: an improvement project's measures month by month against baseline and target, with an owner each | |
| | **Agents on our own servers**: each agent in its own container on a production Docker server (running in test now) | A production server |
| | **More areas**: telecom, hospital operations, insurance claims, retail, ESG and BRSR reporting | |
| **Later** | The platform's own open-model server live ([deploy/models](deploy/models/README.md)) | A GPU server |
| | A voice for the coach, AI-made pictures for posts, a phone app | |

Have a need that is not here? [Open an issue](https://github.com/mahi80/AgentCollab/issues).

## Consulting support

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
