# AgentCollab architecture

## What runs where, and who decides what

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

The full flow, from a requirement to a deploy, with every step a person decides: [the complete flow](GUIDE.md#architecture-the-complete-flow).

## 1. System architecture

```mermaid
flowchart LR
  subgraph Human["👤 One human in the loop"]
    UI["Web app (Next.js, static, + SSE)"]
    CLI["Terminal cockpit<br/>agentcollab watch · diff · approvals"]
  end

  subgraph Agents["🤖 Agents — any surface, any vendor"]
    D["Desktop / IDE<br/>Claude Desktop · Codex app · Qoder · Cursor"]
    T["Terminal workers<br/>claude · codex · qwen · gemini · hermes (ACP)"]
    CR["claudeReasoning<br/>(self-hosted, open models)"]
    OWN["Your own agents<br/>LangGraph · CrewAI · OpenAI Agents · JS (SDKs)"]
    SPEC["Specialists<br/>A2A agents · web addresses (n8n, Zapier)"]
    SUP["Orchestrator / supervisor<br/>agentcollab orchestrate"]
  end

  subgraph Hub["AgentCollab hub (FastAPI · one process)"]
    API["REST API + SSE + WS"]
    ORCH["Orchestrator<br/>brief · policy engine · decisions"]
    SDLC["Architect mode<br/>roles · stage gates · traceability"]
    PIPE["Git pipeline<br/>internal MR · PR · review · sync · merge · cherry-pick"]
    REC["Recovery<br/>leases · heartbeats · resync"]
    STAFF["Staffing<br/>the architect's team · a limit a person sets · start and stop through the daemon"]
    SKILLS["Skills<br/>approved documents · listed in every brief"]
    VER["Verify runners<br/>locust/k6 · Playwright · bandit · pip-audit · Trivy · ZAP"]
    DEP["Deployments<br/>GitHub Actions dispatch · local command"]
    TWIN["Twin<br/>reconciles tasks ↔ issues, documents ↔ pages"]
    A2AS["A2A server<br/>/.well-known/agent-card.json · /a2a"]
    ACT["Actions and alerts<br/>email · Slack · HubSpot · webhooks (after a yes)<br/>Slack · Teams · email alerts"]
    SIGN["Sign-in<br/>tokens · Google · any OIDC (Okta, Entra ID)<br/>projects per person"]
    DB[("PostgreSQL<br/>(or a SQLite file)<br/>+ original files in the database")]
  end
  EXT["Other systems<br/>hire a project over A2A"]
  OUT["Slack · Teams · mail server · HubSpot · Zapier/n8n"]

  GH["GitHub<br/>repos · PRs · Actions · webhooks"]
  ATL["Jira · Confluence<br/>issues · pages · webhook"]
  SBX["Docker sandbox per task<br/>(on the worker's machine)"]
  RULES["Ponytail rules"]

  UI <--> API
  CLI <--> API
  D -- "MCP (stdio bridge)" --> API
  T -- "worker · SDK" --> API
  CR -- "adapter + its MCP bridge" --> API
  SUP --> API
  OWN -- "SDK (Python, npm)" --> API
  API -- "A2A messages · signed POSTs" --> SPEC
  EXT -- "A2A JSON-RPC" --> A2AS --> API
  ACT --> OUT
  API --- ORCH & SDLC & PIPE & REC & VER & DEP & TWIN
  ORCH & SDLC & PIPE & REC & DEP & TWIN --- DB
  TWIN <-- "REST · poll or webhook" --> ATL
  T -- "compose up · test · down" --> SBX
  T -- "sandbox outcome" --> API
  PIPE <-- "REST + webhooks" --> GH
  DEP -- "workflow_dispatch" --> GH
  T -- "git push (own creds)" --> GH
  ORCH -. "fetched + cached" .- RULES
```

**Design choices**

| Choice | Why |
|---|---|
| One process, PostgreSQL or SQLite | The coordination load is small (messages, tasks), so one process is enough and keeps live updates simple. PostgreSQL gives durable, backed-up, inspectable state; SQLite keeps a laptop install to one file. The store speaks one portable SQL dialect (`agentcollab/db.py` adapts placeholders, keys and types). Running several hubs would need a shared event channel first: live updates are in memory. |
| Pull-based task board with atomic claims | Any number of agents/instances can join or crash without coordination; no double work. |
| Leases + heartbeats | A crashed or stuck agent's work returns to the queue with its branch and notes. |
| Agents never hold the GitHub token | The hub alone opens PRs/merges; agents only push their own branches → least privilege. |
| Deterministic policy engine + LLM supervisor | Hard guarantees (secrets, protected paths, scope, budgets) don't depend on a model's judgement. |
| Web app + SSE | A Next.js app built to static files and served by the hub at /app (nothing else to host), reading the hub's JSON over the signed-in session, with live updates over one stream; same API rules as agents. Home lists what waits for a person and a tile per project; a project has Documents, Graph, Board, Chat, Team and Activity. Its two typefaces (Bricolage Grotesque, Figtree) are served by the hub. The server renders only the sign-in page; everything after it is the app |
| Specialists take only their skill's tasks | An agent built for one job (an A2A agent, a web address, `Teammate(skills=...)`) never claims whatever is next; plans route a step to it with `requires: [skill:<id>]`, and builders call it mid-work |
| A2A both ways | Agents of any vendor join by their Agent Card, and each project is itself an A2A agent other systems can hire, so no glue code is needed on either side |
| Actions wait for a person; keys stay on the hub | Email, Slack, CRM and webhook actions are approved word for word by a lead, then done by the hub with keys no agent ever holds |
| Secrets apart on a shared server | On one big server (`deploy/server/setup.sh`) the hub's token, the agents' API keys and the daemon's token live in separate files; an agent never sees the hub's |
| Original files in the database | Each version's bytes are kept in `artifact_blobs` (`bytea` on PostgreSQL) as well as on disk, so a host whose disk is wiped on deploy keeps them; `AGENTCOLLAB_DB_FILE_MB` caps one file |
| A fallback model, not a stuck task | A worker whose CLI stops on a usage or rate limit reruns that building step on an OpenAI-compatible open model; planning and reviews never fall back |
| The swarm next to the hub | The hub plays the simulation's rounds on a model it is given or a local Ollama it finds, so laptops need no model of their own |
| The twin reconciles, it does not forward events | Each pass compares the hub with what every link last pushed or saw and closes the gap. A crash, a restart or an Atlassian outage therefore loses nothing, and repeating a pass changes nothing. |
| Sandbox evidence comes from the worker | The model can claim its tests passed; the worker actually ran them in a fresh environment and recorded the output. Reviewers and gates rely on the record, and CI stays the independent check. |

## 2. Task and code flow

```mermaid
sequenceDiagram
  autonumber
  actor H as Human
  participant A as Coder agent
  participant R as Reviewer agent (other vendor)
  participant Hub as AgentCollab
  participant G as GitHub
  H->>Hub: requirement / task
  A->>Hub: claim (atomic) → branch agent/<a>/t<id>
  loop while working
    A->>Hub: heartbeat + live diff
    Hub->>Hub: policy check (secrets, scope, size, tokens)
  end
  opt pre_push_review (internal MR)
    A->>Hub: MR with the unpushed change (a patch git applies)
    R->>Hub: approve / changes
  end
  A->>G: git push branch
  A->>Hub: open_pr
  Hub->>G: create PR
  Hub->>R: review task
  R->>Hub: approve / changes → fix loop
  G-->>Hub: CI webhook (lint · pylint · bandit · tests · SonarQube)
  Hub->>H: merge approval (review ✅ CI ✅)
  H->>Hub: approve
  Hub->>G: merge (squash/merge/rebase) · delete branch
```

### The design a plan builds

Before any of the above, a requirement is planned, and the plan comes with its design.

```mermaid
sequenceDiagram
  participant H as Person
  participant Hub
  participant A as Forward deployed engineer (worker)
  participant D as Docs
  H->>Hub: requirement (or: Ask for the design)
  Hub->>A: plan task (or design task)
  A->>A: read the code at origin/base, the documents, the design so far
  A->>Hub: Architecture · Tech stack · Low-level design · plan
  Hub->>D: each document as a proposed version, tied to the one approval
  Hub->>H: Review design and plan
  alt send back with what to change
    H->>Hub: the person's words
    Hub->>A: the same task again, with their words, its earlier design and plan
  else change a document yourself
    H->>D: the person's version, current at once (theirs stays)
  else approve
    Hub->>D: proposed versions become current
    Hub->>Hub: tasks are created, and every brief names the design
  end
```

| Piece | Where | What it does |
|---|---|---|
| The three documents | `design.py` | Their keys and names (`architecture`, `stack`, `detail`), what a planner is asked to write, and `split()`: a reply cut at its lines `=== ARCHITECTURE ===` … `=== PLAN ===`, so a diagram's or an example's braces are not taken for the plan's JSON |
| Writing them | `worker.py` `do_plan`, `do_design` | One model run writes all three and the plan. The code is read in a checkout of the base branch that is thrown away afterwards. A plan sent back carries what the person said (`plan.sent_back`) and the earlier versions |
| Keeping them | `hub.py` `propose_design`, `settle_design` | Proposed versions of ordinary project documents (kind `spec`), linked to the plan's or the design task's approval. Approve: current. Send back: rejected, and replaced by the next proposal. A version a person wrote meanwhile wins. Architect mode's `HLD`, `ADRs`, `LLD` are found under the same keys |
| Using them | `hub.py` `brief` | Every brief (not the planner's own, which has them whole) lists the three with their versions and says to build what they say |
| Drawing them | `docview.py`, `web/lib/diagram.ts`, `static/diagram-frame.js` | Markdown to HTML with raw HTML off and pictures off. Mermaid runs only in `/ui/diagram-frame`: a frame sandboxed to scripts alone, under a content policy of `default-src 'none'`. It gets a diagram's text by message and answers with SVG text, which the page shows as an `<img>` |
| A kind old workers do not know | `store.py` `claim_task(skip=…)` | A caller says the AgentCollab it runs (`X-Version`); a design task is not given to one older than 0.28, which would take it for ordinary work |

## 3. Architect mode (SDLC)

The same path with who does what at every stage, one task step by step and where a person decides is in the guide: [Architecture: the complete flow](GUIDE.md#architecture-the-complete-flow).

```mermaid
flowchart LR
  R[Requirement + BRD/notes] --> D[Discovery<br/>NFRs]
  D -->|gate| A[Architecture<br/>ADRs · HLD · cloud cost · threat model]
  A -->|gate| L[Design<br/>LLD · OpenAPI · data · IAM · network · test plan]
  L -->|gate| B[Build<br/>plan → parallel role tasks]
  B -->|gate + staging deploy| V[Verify<br/>runners: load · e2e · security]
  V -->|gate| Rel[Release<br/>IaC · pipelines · runbook]
  Rel -->|go-live gate = production deploy| O[Operate]
```

### The team, the gate and skills

| | Who decides | What the hub does (module) |
|---|---|---|
| The shape of the team (roles, how many of each) | The architect: in its plan, later with `propose_team` | Keeps it with the project; works one out from a plan's tasks when the plan names none (`staffing.py`) |
| How many agents may run for the project at once | A person; 0 by default | Never starts more. When work is held up only by that number, it asks the person once |
| Which agent runs now | The hub | One round per machine heartbeat (every 5 s) and on every change of team or limit: it starts a worker it manages when a ready task has nobody free to take it, and stops one idle for 15 minutes. A daemon is told an agent's name and one of seven CLIs, never a command |
| Who does a task | Agents pull by role; the project's orchestrator may reassign | `assign_task`; the supervisor (`agentcollab orchestrate`) decides on what the team view puts to it: `TEAM`, `ASSIGN`, `RESUME`, or a message to the person |
| The stage gate | A person | The hub requests it as soon as the stage has no blockers, with the requirement ids that have no finished task (leaving Build) or no test evidence (leaving Verify, Release). A rejected gate is not requested again by the hub |
| Skills | A person approves each | A skill is a document of kind `skill` (its `SKILL.md`, then its text files under marker lines). The brief lists approved skills; a worker lays them out under `.agentcollab/skills/` in the task's worktree, which git is told to ignore (`skills.py`) |

## 4. A twin of the delivery process

Every object the agents work on has a counterpart in a system your team already uses. The `links` table is the registry: one row per pair, with what was last pushed or seen.

```mermaid
flowchart LR
  subgraph HUB["AgentCollab hub"]
    RQ["Requirement<br/>(plan task)"]
    DOC["Documents<br/>BRD · HLD · LLD · runbook"]
    TK["Tasks<br/>work · document · cherry-pick"]
    PR["Branch · PR · review · CI"]
    DP["Deployments"]
    EV["Sandbox run per task"]
  end
  subgraph REAL["Systems of record"]
    JE["Jira<br/>epic or story"]
    CF["Confluence pages"]
    JI["Jira issues<br/>status · comments"]
    GH["GitHub<br/>PRs · checks · Actions"]
    DK["Docker<br/>compose project per task"]
  end
  JE -- "label agent-ready → plan, you approve" --> RQ
  RQ -- "issue + status" --> JE
  DOC -- "approved version → page" --> CF
  CF -- "page edit → proposed version, you approve" --> DOC
  TK -- "issue · status · milestone comments" --> JI
  JI -- "comments · edits · closed" --> TK
  PR <-- "REST + webhooks · issue key in branch and PR title" --> GH
  DP -- "workflow_dispatch" --> GH
  EV <-- "up · test · logs · down" --> DK
```

| Rule | How it is kept |
|---|---|
| An issue is created once | The link row is written first with a marker; the issue carries the marker as a label. A create whose answer is lost is found by that label on the next pass |
| The hub does not fight a person | It pushes a status only when the task's status changed since the last push. A status set in Jira is recorded, acted on once (close the task, or ask), and left alone |
| A human approves | Imported epics and stories become plan tasks. A page edit becomes a proposed document version. Both use the approvals that agents' work already goes through |
| No page is overwritten by accident | A page with the same title that the hub did not publish stops the publish. A page edited since the last look is pulled in as a proposal before the approved version is written |
| Outages are harmless | State lives in `links.synced`; a pass is idempotent. After a restart the hub asks Jira for everything updated in the last week |

## 5. Sandboxes

```mermaid
sequenceDiagram
  autonumber
  participant A as Coder agent
  participant W as Author's worker
  participant D as Docker (each worker's machine)
  participant Hub as AgentCollab (orchestrator)
  participant R as Reviewer's worker and agent
  W->>D: compose config → safety check
  W->>D: compose up --wait (project ac-<workspace>-t<id>)
  W->>A: run with the services up
  A-->>W: change made
  W->>D: up again (rebuild) · run the project's test command
  W->>Hub: outcome (command, services, output, logs)
  Hub->>Hub: findings · 3 failed runs in a row → pause the task, ask a person
  W->>D: compose down -v
  Hub->>R: review task: the diff and the author's recorded run
  R->>D: throwaway worktree (PR head, or the MR's patch on its base) · own compose project · same tests
  R->>Hub: its own outcome
  alt the reviewer's run failed
    Hub->>W: changes requested, with the failing output
  else passed and approved
    Note over Hub: merge request / pull request / merge may proceed
  end
```

| Setting | Effect |
|---|---|
| `required` | The author's worker must record a passing run before a merge request, a pull request and a merge |
| `verify` | The reviewer runs the change in its own sandbox; no approval and no merge without that run, and a failing run forces "changes" |
| `policy.max_sandbox_failures` (3) | That many runs in a row without a pass pause the task for a person |
| `timeout` (900 s) · `up_timeout` (300 s) | How long the test command may take, and how long the services may take to start (image builds and pulls included) |

Starters (`agentcollab/starters`: `app`, `azure`, `azure-messaging`, `aws`, `gcp`) are compose files with a `tests` container; nothing is published on the host, the test command runs inside the sandbox's network.

A run begins when `compose up --wait` returns, so a service with a healthcheck is waited for and recorded as `healthy`. `examples/azure-function` uses that as a gate: its test runner's healthcheck asks Cosmos DB, Blob Storage, Redis and the Function app, and only then do the tests (the Function, its Data Factory pipeline, its Container App definition) start.

## 6. Deployment

| Shape | How | Fits |
|---|---|---|
| One laptop | `agentcollab serve` | Trying it |
| **One big server** | `sudo bash deploy/server/setup.sh`: hub, PostgreSQL, the agents' daemon, Docker sandboxes and an optional Ollama model as services | A team or a client who wants everything in one place behind their firewall |
| Hub in the cloud, agents on laptops | Render, a VM with `deploy/public`, or managed containers (one instance) | Several people, each with their own CLI logins |

### Local server (one machine / LAN)

```mermaid
flowchart LR
  subgraph Machine["Your machine or a LAN server"]
    Hub["agentcollab serve<br/>127.0.0.1:8765<br/>(systemd or Docker)"]
    PG[("PostgreSQL<br/>(own volume)")]
    Vol[("document files")]
    W1["tmux: worker claude"]
    W2["tmux: worker qwen / claudeReasoning"]
    Desk["Claude Desktop / Qoder (MCP)"]
    Browser["Browser → http://localhost:8765"]
  end
  GH["GitHub"]
  Hub --- PG
  Hub --- Vol
  W1 & W2 & Desk & Browser --> Hub
  W1 & W2 -- "git push" --> GH
  Hub -- "PRs, merges (outbound only)" --> GH
```

Files: `deploy/local/docker-compose.yml` (hub + PostgreSQL 17) or `deploy/local/agentcollab.service` (SQLite file unless `AGENTCOLLAB_DATABASE_URL` is set). No inbound ports; PostgreSQL is not published at all. Without a public URL, GitHub webhooks can't reach you, so the hub polls GitHub every 5 minutes to resync PR and CI state (or run `ac recover --run`).

### Public server (team / remote agents / GitHub webhooks)

```mermaid
flowchart LR
  Internet((Internet))
  subgraph VM["VM (Azure / AWS / any VPS) — only 80/443 open"]
    Caddy["Caddy<br/>automatic HTTPS · HSTS · CSP<br/>SSE unbuffered"]
    subgraph Net["private Docker network"]
      Hub["AgentCollab hub :8765<br/>(no published port)"]
    end
    PG[("PostgreSQL<br/>(own volume)<br/>→ pg_dump backup")]
    Vol[("document files")]
  end
  Agents["Remote agents & workers<br/>(per-agent tokens)"]
  Human["You (browser)"]
  GH["GitHub webhooks<br/>(HMAC-signed)"]
  Internet --> Caddy
  Agents & Human & GH --> Internet
  Caddy --> Hub --- PG
  Hub --- Vol
```

Files: `deploy/public/docker-compose.yml`, `deploy/public/Caddyfile`, `deploy/public/.env.example`. Set `DOMAIN`, a long `AGENTCOLLAB_ADMIN_TOKEN`, `POSTGRES_PASSWORD` and `GITHUB_WEBHOOK_SECRET`, run `docker compose up -d`, and point the repo webhook at `https://DOMAIN/api/github/webhook`.

| Concern | How it's handled |
|---|---|
| TLS | Caddy (Let's Encrypt), HSTS |
| Auth | per-agent bearer tokens, kept as hashes in the database; UI cookie HttpOnly + Secure + SameSite=Strict; writes need `HX-Request` (CSRF) |
| Limits | calls per agent (1200 a minute), wrong tokens per address (20 in 5 minutes, then refused), request size (32 MB); in memory, per hub process |
| Metrics | `GET /metrics` (Prometheus text format) for the operator's token or `AGENTCOLLAB_METRICS_TOKEN` |
| Webhooks | HMAC-SHA256 verified, forged ones rejected |
| Proxy headers | trusted only from `AGENTCOLLAB_TRUSTED_PROXIES` |
| Data | PostgreSQL volume plus the document-files volume; back up with `docker compose exec postgres pg_dump -U agentcollab agentcollab` and a copy of the files |
| Database outage | requests get `503`, `/healthz` fails, the hub reconnects by itself |
| Least privilege | hub holds the only GitHub token; branch protection on `main` |

### People, owners and laptops

Several people share a hub; each has their own agent logins on their own laptop (`people.py` holds the rules, the hub
asks them before it acts and the web UI before it shows a button).

| | Who | What the hub does |
|---|---|---|
| Access | A person is a developer (takes part), a lead (also decides for a project) or an admin (also decides who is here). An admin invites and changes it | Every action a person takes is checked against it; 🔔 Needs you lists for each person what they may answer |
| An agent's owner | The person who registered it; the hub itself for the agents it adds to a team | Its owner or an admin starts it, gives it a new token and changes what it may do. A lead or an admin gives an agent `orchestrate` or `role:devops` |
| A laptop's owner | The person whose token it first reported with (its own token is made by that person) | A worker is started there by its owner only. The hub places its own agents there only up to the number the owner gave (`daemon --accept N`), busy workers keeping their place first; one that can decide for a project (a forward deployed engineer, a devops) only on a lead's or an admin's laptop, because whoever runs a worker holds its token |
| A laptop's token | Its daemon | Opens three calls: report as that laptop, list projects, fetch the token of an agent that was asked to run there. It is no person and no agent to every other call |
| A person's own token | That person, in a terminal | Shown once, kept as a hash, revoked alone; slowed down like an agent when a script loops |
| Four eyes | | A review goes to another person's agent before the author's owner's own; that person cannot approve the change themselves; a merge is a lead's or an admin's |

### What has been verified

`deploy/smoke.sh` runs 9 checks against any running deployment:

health · token required · session cookie flags · UI served · CSRF refusal · live SSE stream · signed webhook accepted · forged webhook rejected · remote agent registers/joins/claims

| Setup | How it is checked |
|---|---|
| `agentcollab serve` on SQLite and on PostgreSQL 16 | smoke test 9/9 during development |
| A real PostgreSQL restart and outage under a running hub | `503` while down, recovered without a hub restart, data intact (development, and in CI on the local stack) |
| Local compose stack: image build, hub + PostgreSQL 17 | CI on every push: smoke test, then PostgreSQL restart and hub restart with data intact |
| Public compose stack: the same behind Caddy with HTTPS | CI on every push: smoke test through Caddy (its own certificate for `localhost`), HTTP→HTTPS redirect, HSTS |
| Let's Encrypt certificate for a real domain | not covered: needs your domain and open ports 80/443 |
| Sandboxes on real Docker (start, test, logs, cleanup, isolation, refusals, every shipped compose file parsed) | CI on every push |
| The reviewer's own run (pull request head, internal MR patch), orchestrator pause | CI on every push, with a stand-in `docker` and real git |
| An internal MR reaching the reviewer byte for byte: binary files, CRLF, text that is not UTF-8, renames, mode changes, a hunk ending in a blank line | CI on every push, with real git; the author's git settings do not shape the patch |
| A prompt too long for a command line reaching the CLI on standard input: every byte, line endings as they were, the prompt no longer an argument, a whole review done that way | CI on every push, on Windows too, with a stand-in that reads its prompt as Claude Code's print mode is documented to. Not tried here: the real `claude` handed a prompt that way |
| Starters on real Docker: `azure` (Blob, Queue, Table, Cosmos DB, Redis), `aws` (S3, SQS, DynamoDB, Secrets Manager), `gcp` (Cloud Storage, Pub/Sub, Firestore), `app` (PostgreSQL, Redis, WireMock) | `sandboxes` workflow, weekly and on change: every round trip passed on 29 Nov 2026 |
| Azure example (`examples/azure-function`): the Function's container with Cosmos DB, Blob Storage and Redis; its Data Factory pipeline evaluated by Microsoft's `data-factory-testing-framework` (on the .NET 10 runtime) and played against the sandbox; its Container App definition compiled by the Bicep CLI (v0.49.2) and compared with the running container | same workflow: all 12 checks passed on 29 Nov 2026 |
| All-in-one candidates Floci AZ and floci-gcp | same workflow: passed the starters' round trips on that date; not part of the starters |
| Starter `azure-messaging`: Service Bus (queue, topic and subscription) and Event Hubs (consumer group) with Microsoft's emulators, licence accepted in the workflow by the repository's owner | same workflow: all three round trips passed on 29 Nov 2026 |
| Sign-in with Google: the round trip, who is let in and as whom, refusals, sessions | CI on every push, against a stand-in for Google's token endpoint. Against Google itself: once, on 30 Nov 2026, on the Render deploy below (an OAuth client in Testing, one listed address): the person landed in the hub as the operator, and the audit log has the sign-in |
| `render.yaml` (hub + PostgreSQL on Render) | deployed once from the Blueprint, on 30 Nov 2026 (v0.9.0, free plans, Singapore): the image built, the hub came up with PostgreSQL 18 and `/healthz` answered. Not tried: a paid plan, a disk for uploaded files, the GitHub webhook there |
| The web UI in a browser: answering from Home, live updates, the task dialog, chat, the phone menu | by hand before a release, with Playwright against a seeded hub (0.10: 23 checks passed in Chromium, desktop and phone sizes). CI checks the pages and the event stream, not a browser |
| An agent over ACP (`--acp`): the handshake, a prompt, permission requests relayed to the hub, the plan as steps, an agent that needs a login, dies, refuses or does not finish | CI on every push, against a stand-in agent that speaks version 1 of the protocol. Not tried: a real ACP agent (Gemini CLI, Copilot CLI, OpenCode) |
| The Claude Code plugin; the `copilot` and `qoder` presets | CI: the plugin's files parse and name only tools the hub has; the presets' flags are as their vendors document them. Not tried: any of the three in the real tool |
| The daemon: start, stop, a change of what is wanted, a worker that keeps dying (longer waits each time), what cannot run and why | CI on every push, with real child processes in place of workers. By hand, once: it started a real `agentcollab worker`, which claimed a task and ran a stand-in CLI in the task's worktree. Not tried: the real agent CLIs under it, Windows |
| Staffing: a team in a plan or worked out from it, the limit, starting on demand, stopping when idle, a machine without the CLI, an agent a person runs beside the hub's, the question about the limit, the orchestrator's decisions | CI on every push, with a daemon whose workers are real child processes and a stand-in CLI for the orchestrator. By hand, once (0.15): a real daemon and real `agentcollab worker` processes on stand-in CLIs took a requirement through plan with a team, two backends side by side, review, merge and idle stop. Not tried: real agent CLIs, whose model decides how good the team it asks for is; more than one machine |
| The hub requesting a stage gate; what a gate says is not built or tested | CI on every push |
| Several people: what each access may do, owners of agents and laptops, a person's own tokens, a laptop's token and what it cannot do, placement within what each laptop takes, invites and removal, the pages each person sees | CI on every push (14 tests, with daemons that start real child processes and a stand-in for Google). By hand, once (0.16): three `agentcollab daemon` processes as three people's laptops (a lead's, two developers'), each with its own clone and laptop token, real workers on stand-in CLIs: the forward deployed engineer placed on the lead's laptop and a backend on each developer's, each change read by another agent before it was pushed, merged by a lead. A 0.15 database upgraded by hand on SQLite. 15 browser checks in Chromium as an admin, a lead and a developer. Not tried: separate machines, real agent CLIs |
| Skills: what counts as one, a person's upload and an agent's proposal, the brief, loading by name and by file, laying out in a worktree without reaching a commit, finding them on GitHub and in a folder | CI on every push, against a stand-in for GitHub's API and real git. By hand, once (0.15): the folder finder over a clone of `vercel-labs/agent-skills` (9 skills, the largest 156 files), and the GitHub path against GitHub itself on this repository's own `teamwork` skill. Not tried: a real agent CLI following a skill |
| Permission requests: what “always” reaches, standing answers, the answer Claude Code's `--permission-prompt-tool` reads | CI on every push, against the documented form of that answer. Not tried: a real `claude` started with `--ask-permission` |
| A laptop answering its agent's safe requests by itself: the same verdict as the hub for a table of real commands, a person's denial, when it asks the hub instead, its report to the audit log; a host that answers in the hub's place (a "blocked" page, a redirect) and a report it turns away; a worker that holds a task it is not on, and the hub freeing one for an older worker | CI on every push: the laptop's side and the hub's in one process, with stand-ins for the host's firewall and for the CLIs. Not tried: a real laptop and a real CLI answering locally (0.26.0 is the first release that does), a real firewall |
| A laptop keeping itself on the hub's version: what the hub may say (a version number), the source being the laptop's own, waiting for idle agents, reporting while it installs, the check before it starts again, a version that does not start or breaks the live check being put back and not tried again, a download that fails being tried later | CI on every push, with stand-ins for git and pip. Run once by hand on Linux with the real git and pip, from a local repository: an update, a release that could not start (put back), and the release after it. Not tried: a real Windows laptop (there a new daemon takes over from the old one, which nothing here can exercise), macOS under launchd, and a live check failing after an update |
| Limits, token hashing, metrics, lean task rows | CI on every push (SQLite, PostgreSQL 15 and 18); a 0.7.1 database upgraded by hand on both |
| Python 3.10 to 3.14 on Linux; macOS and Windows on 3.13 | CI on every push: the whole suite with stand-ins for docker and the agent CLIs. No file or child process is read in the machine's own text encoding (a test checks the source for it) |
| Agent CLIs started natively on Windows; sandboxes on macOS and Windows | not covered: on Windows workers and sandboxes belong in WSL (guide: Platforms) |
| The whole path on github.com: clone, push, pull request, diff, review comment, merge | run once by hand with `agentcollab pilot` and the stand-in agent (0.8.1), in a private throwaway repository. CI runs the same command against a stand-in GitHub on every push |
| A real agent CLI (`claude`, `codex`, `qwen`, `gemini`) driven by a worker | not run yet. The flags each is started with come from its documentation (docs/PILOT.md) |
| A pipeline run in a real Data Factory (linked services, integration runtime, connectors), a real deployment (quota, permissions, network), identity rules | not covered by any sandbox here |
| Jira and Confluence (Cloud and Data Center) | in-memory stand-ins on SQLite and PostgreSQL, on every push. On a real Cloud site (Free plan, November 2026) each kind of call the hub makes was made once by hand and the API's answers were read; the stand-ins answer the same way since 0.8.2 and the answers are kept in `tests/samples/`. The hub itself has not run against a real site: `agentcollab pilot --jira-project … --confluence-space …` is that run |

```bash
AGENTCOLLAB_URL=https://agents.example.com AGENTCOLLAB_ADMIN_TOKEN=… GITHUB_WEBHOOK_SECRET=… ./deploy/smoke.sh
# INSECURE=1 for a self-signed certificate
```
