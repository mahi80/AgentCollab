# AgentCollab

[![CI](https://github.com/mahi80/AgentCollab/actions/workflows/ci.yml/badge.svg)](https://github.com/mahi80/AgentCollab/actions/workflows/ci.yml)
[![Licence: MIT](https://img.shields.io/badge/licence-MIT-blue.svg)](LICENSE)
[![Python 3.10 to 3.14](https://img.shields.io/badge/python-3.10%20to%203.14-blue.svg)](pyproject.toml)
[![PostgreSQL or SQLite](https://img.shields.io/badge/database-PostgreSQL%20or%20SQLite-336791.svg)](docs/GUIDE.md#database-postgresql-or-sqlite)

**Your own team of AI agents: tell it what you need, approve what matters, and it delivers.**

AgentCollab gives a business a working team made of AI agents, running on its own cloud and under its control. It works like a small company:

| Your AI team | What it does for you |
|---|---|
| A **consultant** | Answers a business question as a strategy consultant would. For improvement work in **nine areas** (finance, gas and power distribution, supply chain, procurement, HR, pharma quality, banking operations, manufacturing) it works the way McKinsey, BCG and Kearney teams do: the baseline, the target and the value in rupees |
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
| **Host it yourself** | Companies that keep data and keys in their own cloud | Docker, Render, AWS, Azure or GCP, on PostgreSQL; or as a service for many consultants of your own: [docs/DEPLOY.md](docs/DEPLOY.md) |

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

Docker, a whole project on one laptop, one big server, your own cloud: [every way to run it](docs/DEPLOY.md).

## What you get

| | |
|---|---|
| **Consulting, done properly** | Consult answers with one position, its framework, the data (assumptions marked) and three scenarios. Improvement work in nine areas follows a playbook: a MECE issue tree, the Day-1 answer, 80/20, the area's own analyses, and an answer with the baseline, the target, the value in rupees and a 30/90-day plan, or it goes back |
| **A design before the build** | With every plan the forward deployed engineer writes the architecture, tech stack and low-level design, with diagrams; you approve, send back or edit them. A new BRD or client email mid-project becomes a change request |
| **Agents of every vendor** | Claude Code, Codex, Qwen Code, Gemini, Hermes, Copilot CLI and Qoder side by side; anything over MCP, ACP or A2A; LangGraph, CrewAI and JavaScript agents; n8n or Zapier as a web address |
| **Review and merge like a team** | Branch per task, internal MR, PR, cross-vendor review, CI, then the hub merges; protected paths wait for you |
| **You decide what matters** | Plans, risky actions, merges to main, deploys and every social post wait for your yes, in one list, and reach you on Slack, Teams or email |
| **A coach** | Maya or Arjun knows you and your projects, says what to do next, and connects tools by talking |
| **Researched decks and campaigns** | Web research with every claim cited, as PowerPoint or PDF; LinkedIn, Facebook and Instagram posts approved one by one |
| **Sandboxes** | Each change runs in its own Docker environment, with Azure, AWS and GCP emulators, and the reviewer runs it again |
| **Never stuck on a limit** | When a CLI hits its usage limit, the step runs again on an open model |
| **A twin of your SDLC** | Tasks ↔ Jira, documents ↔ Confluence, PRs, CI and deploys ↔ GitHub |
| **Safe for client work** | Your workspace, your GitHub, your keys; agents never see credentials; every decision on record |
| **Hosted or yours** | Online at [app.vajra.ink](https://app.vajra.ink) with plans that refill, or on your own server or cloud |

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
| Several people | Each on their own | Developers, leads and admins on one hub; each person's agents run on their own laptop |
| Where it runs | The vendor's cloud and your terminal | Your server: one Python process, your database, your GitHub token |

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

Version 0.78.0. The hub, the web UI, the GitHub pipeline and the sandboxes are tested in CI on Linux, macOS and Windows, against SQLite and PostgreSQL 15 and 18. Agent CLIs are driven through stand-ins in the tests; runs with the real CLIs are just starting, so [tell us](https://github.com/mahi80/AgentCollab/issues) what breaks.

## Roadmap

What is built is in the [changelog](CHANGELOG.md). What is next:

| When | What | Waits on |
|---|---|---|
| **Now: first real runs** | A live improvement case end to end (for example, UFG in a city gas network): the answer through the gate, the data request sent to a client | A client question |
| | Real posts on LinkedIn, Facebook and Instagram, approved one by one | The Meta and LinkedIn developer apps |
| | Paid plans switched on | PhonePe production keys and the final prices |
| | A new private repository from the hub for each project | The GitHub App's Administration permission |
| **Next: build** | **Analyses on the client's data**: upload the data request's files and the hub computes the baseline itself (gas balance by DRS, AT&C by feeder, close days, OEE losses, the spend cube) | |
| | **Monthly tracking**: an improvement project's measures month by month against baseline and target, with an owner each | |
| | **Sandboxes on our servers**: each change built and tested in its own container on the platform, not only on laptops | A Docker server |
| | **More areas**: telecom, hospital operations, insurance claims, retail, ESG and BRSR reporting | |
| **Later** | The platform's own open-model server live ([deploy/models](deploy/models/README.md)) | A GPU server |
| | A voice for the coach, AI-made pictures for posts, a phone app | |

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
