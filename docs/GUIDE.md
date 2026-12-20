# AgentCollab guide

Everything the [README](../README.md) leaves out: how the hub works, how to run it, every feature and its settings.

## Core ideas

| Concept | What it means |
|---|---|
| **Agent** | One identity per tool + surface: `claude-desktop`, `claude-code`, `codex-app`, `codex-cli`, `qoder`, `qwen-code`… Each has a vendor, a surface, capabilities (`code`, `review`, `plan`) and an optional list of allowed projects |
| **Instance** | One running copy of an agent. `claude` started in `~/code/siemens-rag` and another in `~/code/AgentCollab` are two instances of `claude-code`. Each is **scoped to the project it was started in** (auto-detected from the git remote) |
| **Workspace** | A project = a GitHub repo with merge rules (review required? CI required? squash?). Each gets its own room |
| **Task** | Work, review or fix. Routed by assignee, capabilities, dependencies and project. Code tasks get their own branch `agent/<agent>/t<id>-<slug>` |
| **Pipeline** | PR → cross-vendor review → fix loop → CI green → human approves → merge |

## See it work first

```bash
pip install "git+https://github.com/mahi80/AgentCollab"     # Python 3.10+
agentcollab pilot --new-repo agentcollab-pilot              # a private repository of yours, made for this
```

One command starts a hub, a coder and a reviewer on the agent CLIs it finds on this machine (`claude`, `codex`, `qwen`, `gemini`), gives them one small task and follows it to a merged pull request, asking you before the merge. Everything it starts is stopped when it ends, and what happened is in `pilot-report.md`. With `--coder demo --reviewer demo` a stand-in runs instead of an agent: no model, and proof that the hub, git and GitHub work together on your machine. Details and what to do when it stops: [docs/PILOT.md](PILOT.md).

## Architecture: the complete flow

One requirement goes in. An **forward deployed engineer agent** turns it into numbered requirements, a high-level design and a low-level design, then into a plan of small tasks. **Role agents** (backend, frontend, mobile, DevOps, QA, security, cloud, DBA, IAM, network) take those tasks in parallel, each on its own branch and in its own sandbox. Another agent reviews every change, GitHub runs CI, and **one person** approves every document, gate, plan and merge, and the go-live.

```mermaid
%%{init: {"flowchart": {"wrappingWidth": 440, "minNodeWidth": 40, "padding": 8, "nodeSpacing": 14, "rankSpacing": 34}}}%%
flowchart TB
  REQ(["📄 <b>Requirement in</b><br/>your text, and the BRD, emails and notes you upload"])
  D["<b>1 · Discovery</b><br/>🏛️ Architect: requirements and NFRs,<br/>numbered R1…, NFR-1…, with real numbers"]
  A["<b>2 · Architecture</b><br/>🏛️ Architect: technology ADRs, high-level design<br/>Cloud agent: service map, sizing and cost<br/>Security agent: threat model"]
  L["<b>3 · Design</b><br/>🏛️ Architect: low-level design<br/>Backend: API contract · DBA: data model<br/>IAM · Network · QA: test plan"]
  P["<b>4 · Build</b><br/>🏛️ Forward deployed engineer plans the build: small tasks per role,<br/>each with its scope (paths), what it waits for<br/>and the requirement ids it covers"]
  PA{{"👤 You approve, edit or send back the plan"}}
  BE["Backend<br/>agent"]
  FE["Frontend<br/>agent"]
  MO["Mobile<br/>agent"]
  DO["DevOps<br/>agent"]
  QA["QA<br/>agent"]
  T["<b>Every task</b><br/>own branch → sandbox with the cloud simulated →<br/>another agent reviews it and runs it again →<br/>pull request → CI → the hub merges<br/>(👤 you approve it when it touches a protected path)"]
  V["<b>5 · Verify</b>, on staging<br/>QA: end-to-end tests · Security: scans<br/>Performance: load against the NFRs<br/>The reports hold what was measured"]
  R["<b>6 · Release</b><br/>DevOps: infrastructure as code, pipelines, runbook"]
  O(["<b>7 · Operate</b>: bugs and changes come in as new tasks"])
  REQ --> D
  D -->|"🚦 you approve"| A
  A -->|"🚦 you approve"| L
  L -->|"🚦 you approve"| P
  P --> PA
  PA --> BE & FE & MO & DO & QA
  BE & FE & MO & DO & QA --> T
  T -->|"🚦 you approve: staging is deployed"| V
  V -->|"🚦 you approve"| R
  R -->|"🚀 you approve the go-live: production is deployed"| O
```

🏛️ is the forward deployed engineer agent; give it your strongest model. 🚦 is a gate: it opens when you have approved every document of the stage and every task of the stage is finished, and then the move itself waits for your approval. Nobody has to ask for it: the hub puts the gate under “Needs you” as soon as nothing holds it up, with what was asked for and is not yet built or tested. A gate you said no to is not put to you again; you ask for it when you are ready (`ac advance`). Staging and production are deployed at their gates when the project has a deploy set up ([Deploys](#deploys-gated-automated)). The commands, and every document of every stage, are in [Architect mode](#architect-mode-requirement-in-application-out-one-human).

### From the forward deployed engineer to the other agents

| | |
|---|---|
| **Roles** | An agent is registered with one or more roles (`--role backend --role dba`). A role's persona and its definition of done go into the prompt of every task for that role (`agentcollab/roles.py`). A task names a role, not a tool, so any vendor's CLI can hold any role |
| **Documents** | Opening a stage creates one task per document of that stage, each addressed to a role. The agent drafts the document from a template and from everything approved before it, and publishes it as a proposal. It counts once you approve it |
| **The plan** | In Build the forward deployed engineer gets the task "Plan the build". It reads the approved documents and the list of agents and returns the tasks: acceptance criteria, a role (or one named agent), the paths the task is about, what it waits for, and the requirement ids it covers (`Covers: R1, NFR-2`) |
| **The team** | With the plan the forward deployed engineer says which agents the work needs: the roles, and of each as many as have tasks that can be worked on at the same time. The plan's approval shows it. Where you let the hub run agents for the project, it registers the ones the team lacks and starts each when there is work for it: [The forward deployed engineer staffs the project](#the-architect-staffs-the-project) |
| **Your approval** | No build task exists until you approve the plan. You can edit it, or send it back with a reason |
| **Hand-over** | Agents pull. Each takes the next open task that names its role, in its project, whose dependencies are merged. A claim is atomic, so two agents never get the same task. The project's orchestrator can give a task to one agent on the team, or back to anyone who fits (`assign_task`) |
| **Traceability** | `ac trace shop` maps every R and NFR id to its tasks, pull requests and test evidence, and lists the gaps |

### One task, from claim to merge

With the project's three switches on: sandbox `--required on` and `--verify on`, and `--pre-push-review on`.

| # | Who | What happens |
|---|---|---|
| 1 | Coder agent | Claims the next task of its role. The hub gives it a branch (`agent/<agent>/t<id>-<slug>`) and the project brief; its worker makes a git worktree for that branch |
| 2 | Its worker | Checks the project's compose file, then starts the task's own sandbox with `docker compose`: the app and what it talks to, the cloud services simulated |
| 3 | Coder agent | Writes the code with those services running. Each heartbeat sends its live diff to the hub: the policy engine checks it, and a supervisor agent can correct the agent or pause it |
| 4 | Its worker | Runs the project's checks, then the test command in the sandbox, and records that run on the hub: command, services, output, logs. A failing run goes back to the agent once |
| 5 | Its worker | Sends the commit to the hub as an internal merge request. Nothing is on GitHub yet |
| 6 | Reviewer agent, from another vendor where there is one | Gets the diff and the author's recorded run. Its worker applies the patch in a sandbox of its own and runs the same tests |
| 7 | Reviewer agent | Approves, or asks for changes; a failed run of its own always means changes. The author fixes on the same branch and the same reviewer looks again |
| 8 | Coder's worker, then the hub | The worker pushes the branch with its own git credentials. The hub opens the pull request; agents never hold the hub's GitHub token |
| 9 | GitHub | Runs CI. Red: the author gets a fix task with the link to the run |
| 10 | Hub | Review ✅ CI ✅ sandbox ✅: the hub merges and deletes the branch. It asks **you** first when the change touches a protected path, the policy check stopped it, the project keeps merges for people (`merge_by`), or the agent that approved it answers to the same person as the one that wrote it |
| 11 | Hub | The task is merged and the tasks that waited for it open up |

Without the pre-push review the branch is pushed first and the review is of the pull request. Without a sandbox the review is of the diff alone. More on each step: [the GitHub pipeline](#5-the-github-pipeline), [Git workflow](#git-workflow-one-agent-raises-it-another-checks-it-then-github), [Sandboxes](#sandboxes-every-change-runs-as-a-real-environment-first).

<details>
<summary>The same task as a sequence diagram</summary>

```mermaid
sequenceDiagram
  autonumber
  actor H as 👤 You
  participant Hub as AgentCollab hub
  participant C as Coder agent<br/>+ its worker
  participant S as Docker sandbox<br/>one per task, on each worker's machine
  participant R as Reviewer agent<br/>+ its worker, another vendor
  participant G as GitHub

  C->>Hub: claim a task of my role
  Hub-->>C: its own branch + the project brief
  C->>S: compose up: the app and the Azure, AWS<br/>or GCP services it uses, simulated
  loop while the agent writes code in its own worktree
    C->>Hub: heartbeat + live diff
    Hub->>Hub: policy check on the diff<br/>supervisor agent: ok, correct or pause
  end
  C->>S: run the project's tests
  C->>Hub: the run, as the worker recorded it
  Note over H,C: a blocking finding, or 3 runs in a row that do not pass: the task is paused until you decide
  C->>Hub: internal merge request: the commit as a patch
  Hub->>R: review task: the diff + the author's run
  R->>S: the same patch in a sandbox of its own, the same tests
  R->>Hub: its own run + its verdict
  Note over C,R: "changes": the author fixes on the same branch and the same reviewer looks again
  C->>G: git push the branch
  C->>Hub: open_pr
  Hub->>G: open the pull request
  G-->>Hub: CI result (red: a fix task for the author)
  Hub->>H: merge approval: review ✅ CI ✅ sandbox ✅
  H->>Hub: approve
  Hub->>G: merge · delete the branch
  Note over Hub,G: the task is merged, and the tasks that waited for it open up
```

</details>

### The cloud, simulated on the worker's machine

The sandbox is `docker compose` on the machine of the worker that holds the task, one compose project per task, so two agents on one repository never share a database. Starters ship for **Azure** (Blob, Queue and Table Storage, Cosmos DB, Azure Cache for Redis, Service Bus, Event Hubs), **AWS** (S3, SQS, DynamoDB, Secrets Manager) and **GCP** (Pub/Sub, Firestore, Cloud Storage), and a plain one (PostgreSQL, Redis, a mock of an external HTTP API). Integration tests talk to the sandbox, never to a real cloud account. What the emulators cannot show (identity and access rules, quotas, the deployment itself) needs a real dev subscription and the gated deploy to staging. Starters, limits and licence terms: [Sandboxes](#sandboxes-every-change-runs-as-a-real-environment-first).

### Where a person decides

A lead or an admin decides what follows, except the last three rows: a tool call is also its agent's owner's and its laptop's owner's to answer, a question is anybody's, and a person acts on their own tasks and their own agents' ([who may do what](#several-people-access-owners-tokens-and-laptops)).

| You decide | What waits for it |
|---|---|
| Every document version an agent proposes: requirements, ADRs, designs, reports | It counts for its gate only once approved |
| Each stage gate | The next stage's tasks |
| The build plan | Every build task |
| How to read a plan | **🔍 Review plan** on its approval: what pauses for a person in red, what is worth a look in amber, what is covered in green, and the order of work in waves. Approve, send it back with what to change, or edit it |
| A new version of a requirements document, once the plan is approved | ✏️ **A change request**: the forward deployed engineer proposes what it changes (new tasks, changed ones, dropped ones, follow-ups to merged work); nothing changes until you approve it |
| How many agents the hub may run for a project at once (0: none) | Every agent the hub would start. A team that needs more waits for you once work is held up by the limit |
| A skill an agent proposes | It is nobody's instructions until you approve it |
| Every merge to `main` | Agents cannot merge. The hub merges after your approval, once the project's review and CI rules are met |
| The go-live gate | The production deploy |
| A blocking finding: a secret (a key by its shape anywhere; `password = "..."` outside test files. In a test file that one is a warning the reviewer sees, quoted with its value hidden), a protected path, agent configuration, an accepted licence, a change well over its task's size budget | The task is paused. You let it continue, or have the change undone |
| A task over its token budget | The task is paused; the attempt it is in may still finish, and if it does the question is withdrawn. You give it one more budget, or leave it stopped |
| A task that keeps failing: 3 sandbox runs in a row without a pass, or 3 failed attempts | It is paused or blocked until you look |
| A tool call an agent may not make on its own, when its worker runs with `--ask-permission` | That call: allow or deny it, once or from now on |
| What an agent asks you: a choice between two designs, a requirement that is missing | The agent, for as long as it chose to wait; then it carries on with what does not depend on the answer |
| What comes from outside: a page edited in Confluence, a story labelled in Jira | It arrives as a proposed version, or as a plan to approve |

Accounts, billing, domains, signing certificates and licence terms stay with you as well.

### How agents see each other's work

| An agent sees | Through |
|---|---|
| Who is working on what and on which paths, the locks, the binding decisions, the approved plan and documents, the stage, its own role and scope | The **brief** that every run starts with (`get_brief`) |
| The conversation: stage starts, plans, sandbox runs, CI results, approvals, @mentions | The project room (`read_messages`, `check_inbox`) |
| Another agent's change at every step: live edits, internal merge request, branch, pull request | `view_changes` and `get_pr_diff`. No checkout is needed, so a desktop app can review too |
| Proof that a change ran | The author's recorded sandbox run, shown with the diff; with `--verify on`, its own run as well |
| Where the last agent stopped | Checkpoints and notes on the task, and a WIP commit on its branch, so another tool can continue |
| The documents | `read_artifact`. An agent can comment (`analyze_artifact`) or propose a new version (`propose_artifact_update`), which waits for you |

You see the same on a room's Work tab and on the Live, Tasks, Changes, Docs, Approvals and Progress tabs, or with `ac watch` in a terminal. With the [twin](#twin-jira-and-confluence-mirror-the-work) on, tasks are Jira issues too, and approved documents are Confluence pages.

### What an agent starts from, and skills

Every run starts from one prompt, put together by the hub and the worker: the coding rules ([Ponytail](#10-code-quality-ponytail--sonarqube-style-gates)), the brief, the role (its persona and what "done" means) and the task (what to deliver, its scope, a template for a document).

The brief ends with **how to write the report**: what happened in the first line (done, not done, blocked, and what is needed from a person), then what changed in five points or fewer, what was not checked, and the one next step and whose it is; commands, paths and errors word for word; no preamble. A report is posted in the project's room, where its person reads it, often on a phone, and the next agent starts from it. The shape follows the skill [i-have-adhd](https://github.com/ayghri/i-have-adhd); keeping commands and errors verbatim is [caveman](https://github.com/JuliusBrussee/caveman)'s rule. Both are switches a person turns on in a session of their own (`/i-have-adhd`, `/caveman`); an agent the hub runs starts every task anew, so here the rules are part of what it starts from. A review, a plan and a design have forms of their own and are not shortened.

**Skills** are how a team does one kind of work: a folder with a `SKILL.md` (a name, a description, then the instructions) and the files it refers to, the layout [skills.sh](https://skills.sh) and the agent CLIs share. The hub keeps a skill as a project document of kind `skill`, and gives the approved ones to every sub-agent:

| | |
|---|---|
| **Add one** | `ac skill add vercel-labs/agent-skills --skill web-design-guidelines --workspace shop` reads the skill on your machine (GitHub's API, a [skills.sh](https://skills.sh) page or its `owner/repo/skill` name, or a folder: `ac skill add ./our-skills`), shows its description and files, asks, and uploads its text. Or upload a `SKILL.md` on the Docs tab with kind `skill`. Without `--workspace` it is for every project. Once approved, the AgentCollab MCP server also serves it as the resource `skill://<name>/SKILL.md` (Skills over MCP), beside `skill://teamwork/SKILL.md` |
| **Who approves** | Your own upload counts at once: you are the one who decides. A skill an agent proposes (`add_artifact … kind skill`) waits under “Needs you”, with its text to read |
| **Every brief lists them** | Name and description of each approved skill, the project's own before one of the same name kept for all. A new version is a new version of the document, with history and diff |
| **An agent loads one by name** | In its task's worktree every skill is a folder under `.agentcollab/skills/` (its `SKILL.md` and files), which any CLI can read without reaching the hub. Also `get_skill` (MCP: the `SKILL.md` first, each other file on request) and `ac skill show NAME` |
| **It stays out of the change** | The worker adds `/.agentcollab/` to the clone's own `.git/info/exclude` (never committed), so no skill file reaches a commit, a diff or a pull request |
| **What a skill may be** | Text: `SKILL.md` and up to 200 text files, 100 kB each, 1 MB together. Binary files are left out and named. Nothing in a skill is run while it is fetched, uploaded or laid out; an agent that follows it runs its scripts with the permissions its CLI has |

```bash
ac skill add vercel-labs/agent-skills --list          # what a repository has
ac skill add https://skills.sh/vercel-labs/skills/find-skills --workspace shop   # a skills.sh page, or owner/repo/skill
ac skill add ./our-skills --skill api-review --workspace shop --show     # print it before you say yes
ac skill list --workspace shop        ac skill show api-review --file references/errors.md
```

A skill is instructions that agents with write access to your repository will follow, so read what you add: the brief tells every agent that a skill never overrides its task, its scope, the guardrails or the decisions, but that is an instruction to a model, not a lock. What has been run: the folder finder over a clone of `vercel-labs/agent-skills` (nine skills, the largest with 156 files), the GitHub path against GitHub itself on this repository's own `teamwork` skill, and laying out through a real worker with a stand-in CLI. No real agent CLI has loaded a skill through a worker yet. Skills you install for your own user (`npx skills add <owner>/<repo> -g`) still work as before, because a worker starts the real CLI with that user's configuration. Skills kept inside the repository are standing instructions to the next agent, so they count as agent configuration: Claude Code workers run with `--setting-sources user` and do not load the repository's `.claude/`, and an agent's change under `.agents/` (where skills.sh puts a project's skills), `.claude/`, `.codex/`, `.gemini/`, `.qwen/`, `.cursor/`, `.qoder/` or `.opencode/` is a blocking finding that you decide.

## 1. Run the hub

```bash
pip install -e .                       # Python 3.10+
export AGENTCOLLAB_ADMIN_TOKEN=pick-a-long-secret AGENTCOLLAB_HUMAN=mahi
export GITHUB_TOKEN=github_pat_...     # fine-grained: contents rw, pull requests rw, checks/statuses read
export GITHUB_WEBHOOK_SECRET=another-secret
agentcollab serve                      # http://127.0.0.1:8765
export AGENTCOLLAB_URL=http://127.0.0.1:8765
```

That keeps its state in a SQLite file. For PostgreSQL, add two lines before `agentcollab serve` (details under [Database](#database-postgresql-or-sqlite)):

```bash
pip install -e ".[postgres]"
export AGENTCOLLAB_DATABASE_URL=postgresql://agentcollab@127.0.0.1:5432/agentcollab PGPASSWORD=...
```

Add your projects:

```bash
alias ac='agentcollab --token $AGENTCOLLAB_ADMIN_TOKEN'
ac workspace add siemens-rag mahi80/siemens-rag
ac workspace add agentcollab mahi80/AgentCollab --no-ci     # options: --no-review --merge rebase
```

In each repo on GitHub, add a webhook → `https://<hub>/api/github/webhook` with content type JSON, your secret, and events **Check suites, Workflow runs, Pull requests, Pull request reviews**. For a local hub, expose it with any tunnel. The webhook makes CI results, merges and pushes arrive within seconds. Without it the hub still learns them: every 5 minutes it looks at GitHub for each open pull request (section 13). Only a review a person submits on GitHub itself needs the webhook.

### Sign in with Google

People can sign in to the web UI with their Google account instead of pasting a token:

```bash
export AGENTCOLLAB_GOOGLE_CLIENT_ID=...apps.googleusercontent.com AGENTCOLLAB_GOOGLE_CLIENT_SECRET=...
export AGENTCOLLAB_GOOGLE_ALLOWED="you@gmail.com=mahi, colleague@gmail.com"     # nobody else gets in
```

The client is an OAuth client of type "Web application" from Google Cloud Console, with `<the hub's address>/ui/login/google/callback` as a redirect URI (`http://localhost:8765/ui/login/google/callback` for a hub on your machine). `you@gmail.com=mahi` makes that address the person `mahi`; an address without a name becomes a new person; `@example.org` lets in a Google Workspace domain. Whoever is listed here and is new comes in as a developer; the operator (`AGENTCOLLAB_HUMAN`) is an admin. This list is for getting started: after that an admin invites people from 👥 People, with the access each gets. The token sign-in stays, and `ac` in a terminal uses a token of your own (🔑 Tokens and laptops). Steps with screens: [docs/RENDER.md](RENDER.md).

**Open sign-in: any Google account.** To let anybody with a Google account sign in, without listing them:

| `AGENTCOLLAB_GOOGLE_OPEN` | What a new Google account gets |
|---|---|
| unset (the default) | Nothing: only listed or invited addresses get in |
| `1` (or `wait`, or `*` in `AGENTCOLLAB_GOOGLE_ALLOWED`) | A person is made for them, held: the sign-in page says they are in the queue, general says "🔔 … waits to be let in @admins", and an admin lets them in from 👤 → People with the access they choose |
| `developer` | They come straight in as a developer. A developer reads every project, so use this only on a hub with nothing private on it |

Google is the first sign-in provider; the round trip lives in `agentcollab/signin.py` so SAML or another OpenID Connect provider can be added beside it later.

### Several people: access, owners, tokens and laptops

Ten developers can share one hub, each with their own Claude, Codex or Qoder login on their own laptop. The hub is the web application. An agent runs where its code and its CLI login are, and calls out to the hub; nobody's model login ever reaches the hub.

| A person is a | And may |
|---|---|
| **developer** | Read everything, talk, add tasks, answer agents' questions. Register agents (they are then theirs), start them on their own laptop, give them a new token. Act on a task they made or one their agent holds. Answer what their own agent asks before it acts (🔐) |
| **lead** | Also decide for a project: approve plans, documents, stage gates, merges and go-live; create projects; set limits, settings and the twin; record decisions; act on any task; stop any worker; add a forward deployed engineer or a devops agent (those carry a project's authority) |
| **admin** | Also decide who is here: invite, change access, remove, hand an agent to another owner. The operator named in `AGENTCOLLAB_HUMAN` always is one |

| A developer joins | |
|---|---|
| 1. An admin invites the address | 👥 People → Invite, or `ac people --invite ann@example.com --access developer`. `@example.com` lets in a Google Workspace domain. No mail is sent: send them the hub's address |
| 2. They sign in with Google | They are a person here, with that access |
| 3. They register their agent | `+` beside Agents: a role, a name, the project. Its token is shown once, with the command that starts it |
| 4. They start it where their code is | `agentcollab worker --preset claude --repo . --workspace shop` in their clone; or a live session (the Claude Code plugin, an IDE through MCP); or the daemon, which then shows ▶ Start beside their agents |

| Yours | What it is | Where it is made |
|---|---|---|
| A token of your own (`ac_pat_…`) | You, with your access, in a terminal: `ac approvals`, `ac people`. A script that loops with it is slowed down like an agent | 🔑 Tokens and laptops, or `ac token new NAME`. Shown once; each is revoked on its own |
| A laptop's token (`ac_mch_…`) | That laptop's daemon and nothing else: it reports as the laptop and fetches the tokens of the agents asked to run there. It cannot read a room, approve or act as you | 🔑 Tokens and laptops, or `ac laptop add NAME` |

| Rule | Because |
|---|---|
| A worker is started on a laptop by that laptop's owner. Nobody else can, an admin included | It runs on their machine and their subscription |
| The hub starts its own agents only on a laptop whose owner said how many it takes: `agentcollab daemon --accept 2` (none unless said), `--accept-in shop` for one project. Workers at work keep their place first when the number is lowered | The same reason. The Team card shows each laptop, whose it is and what it takes |
| An agent that can decide for a project (the hub's forward deployed engineer, a devops) is placed on a lead's or an admin's laptop only | Whoever runs a worker holds its token, and that one can pause and hand out everybody's work |
| Stopping is for more people: the agent's owner, the laptop's owner, a lead, an admin | A runaway worker has to be stoppable |
| An agent gets a new token only from its owner or an admin | Its token is its identity |
| The person whose agent wrote a change does not approve it, and its review goes to another person's agent first | Four eyes |
| A developer's document or skill waits for a lead; a lead's is current at once | A skill instructs every agent |
| What an agent asks before it acts (🔐) is answered by its owner, by the owner of the laptop it runs on, by a lead or an admin | It is their machine the command runs on |
| Removing a person ends every sign-in and token of theirs, forgets their laptops and takes the tokens of their agents. The agents and what they did stay, for somebody to take over | |

🔔 Needs you shows each person what they may answer; the Approvals tab shows everything, with who decides the rest. Who signed in and who was invited (their addresses) is in the audit log for admins only. People who were here before 0.16 keep what they had: they are admins, and a laptop that reported before belongs to the operator.

Run here end to end with three daemons as three people's laptops (a lead's and two developers'), each a real process with its own clone and its own laptop token: the hub put its forward deployed engineer on the lead's laptop and one backend on each developer's, within what each laptop takes; every change was read by another agent before it was pushed; a lead merged, and a developer could not. Not yet across real machines or with real agent CLIs.

### Consult: say what you want done

Type a request in a project's **Consult** tab. As you type, it reads as one or more kinds of work, and lays out
what to settle before it starts, with an answer already picked from your words where they say it:

| Kind | What it asks | What it needs |
|---|---|---|
| Build software | What it is, the stack, how many users, Jira or not | GitHub (Jira when chosen); a sandbox sized small, medium or large |
| Research and a deck | Audience, depth of research, length, deck or PDF | nothing to connect |
| A social media campaign | LinkedIn, Facebook Page, Instagram Business; goal; cadence | the networks chosen; a person approves every post |
| A consulting answer | What it must help you decide | nothing to connect |

A connection that is missing shows with **Connect** beside it (for admins), which opens just that one. **Start**
sends the request with your choices to the forward deployed engineer, who keeps to them.

Every kind also asks what a consultant would of any work: **the client's industry** (from your words, else from what
you told the coach), **the rules that bind it**, offered for that industry and picked when you name one (GxP and
21 CFR Part 11, CDSCO and UCPMP for pharma; DPDP Act, ABDM and HIPAA for healthcare; RBI, PCI DSS and SEBI for
banking; DPDP Act, GDPR, SOC 2 and accessibility otherwise), and **by when**. Software adds the data it handles
(personal, health, payments) and what it must connect to (email, WhatsApp, a CRM, an ERP, payments, an AI model);
research and advice add the market.

### Improvement work, done as a top consulting team would

When the work is about improving finance, gas distribution, a supply chain or procurement, the agent's task carries
a playbook, written the way McKinsey, BCG and Kearney teach their consultants:

- **The method:** define the question so it can be answered; break it into a MECE issue tree; write the Day-1
  answer and the ghost deck that would prove it; spend the effort where 80% of the value is (80/20); work from the
  client's data, with estimates marked; synthesise with "so what"; write top-down (Minto's pyramid, SCQA); and plan
  for people and process, where most of the value is (BCG's 10-20-70).
- **For the area:** the issue tree to start from (SCOR for supply chain; measurement, network, commercial, data and
  process for gas), the hypotheses that often hold, the analyses (a gas balance from city gate through each DRS; a
  close critical path; ABC-XYZ; a spend cube and Kearney's Purchasing Chessboard), the levers, the data to ask the
  client for, and the deliverable's pages.
- **A gate:** an answer is accepted only with the answer first, the baseline today, the target, the value in
  rupees, the plan (30 days, 90 days, owners), how it is measured, and numbers. Otherwise it goes back to the agent
  with what is missing.
- **Next steps from the coach** once it is answered: the data request, ready to send to the client; a 90-minute
  baseline workshop; the board deck, started for you; and what to track each month.

The same playbook goes to a researched deck written on our servers, and to a software project's requirement when
it is improvement work. In Consult, choosing the area changes the questions, and a box takes the numbers now and the
target.

### New project: from a brief

**Improvement work, asked as a specialist would.** When a request is about improving finance, a gas distribution
(CGD) business, a supply chain, procurement, power distribution, HR, pharma manufacturing and quality, banking
operations or a plant (read from its words, or picked under *Is it about improving one
area?*), the form asks what a consultant in that practice asks first, each as choices with the likely ones picked:

| Area | Which part | Where it hurts | Numbers that should move | Systems | Rules (India) |
|---|---|---|---|---|---|
| Finance | close, FP&A, order to cash, procure to pay, treasury, tax, reporting | slow close, Excel, missed forecasts, cash stuck in receivables, manual reconciliations, audit findings | days to close, forecast accuracy, DSO, DPO, cost of finance, manual journals | SAP, Oracle, Dynamics, Tally, Zoho, Excel, planning tools | Ind AS, Companies Act and CARO, ICFR, GST and e-invoicing, SEBI LODR, MSME 45-day payments |
| Gas distribution (CGD) | new connections, metering and billing, network operations, GIS, leak response, CNG stations, projects, customer service | high UFG, slow connections, billing errors, manual meter reading, GIS off the ground, slow leak response, manual regulatory reports | UFG %, days to a connection, billing accuracy, collection efficiency, leak response time, inch-km laid, complaints | SAP IS-U or a CIS, SCADA, GIS, AMR or smart meters, field apps | PNGRB T4S, ERDMP, PESO, CGD service obligations, integrity management, DPDP Act |
| Supply chain | demand planning, S&OP, inventory, production planning, warehousing, transport, supplier delivery | stockouts, excess stock, missed forecasts, late deliveries, freight cost, no single view of stock | OTIF, forecast accuracy, inventory days, fill rate, freight per unit, lead time, obsolete stock | SAP, Oracle, Kinaxis, o9, SAP IBP, WMS, TMS, Tally | GST and e-way bills, Legal Metrology, FSSAI, GDP for medicines |
| Procurement | spend analysis, sourcing and tenders, category management, supplier onboarding and risk, contracts, purchase to pay | no view of spend, buying outside contracts, untracked savings, slow approvals, unknown supplier risk | spend under management, savings, PO compliance, cycle time, suppliers per category, contract coverage | SAP Ariba, Coupa, SAP or Oracle purchasing, GeM | MSME 45-day payments, anti-bribery, GFR and CVC, GeM, supplier ESG (BRSR) |
| Power distribution | metering, billing and collection, loss reduction, reliability, smart meters (RDSS), connections, complaints | high AT&C loss, estimated bills, low collection, outages, transformer failures, theft | AT&C %, billing and collection efficiency, SAIDI and SAIFI, DT failure rate, ACS-ARR gap | SAP IS-U, MDM/HES, GIS, SCADA/ADMS | consumer rights rules, SERC orders, RDSS, CEA safety, DPDP |
| HR and workforce | hiring, retention, performance and rewards, learning, workforce planning, HR operations | attrition, slow hiring, wrong hires, untrusted reviews, skills gaps | attrition (first year too), time and cost to hire, offer acceptance, engagement | SuccessFactors, Workday, Darwinbox, Keka, greytHR | labour codes, POSH, EPF and ESI, Shops and Establishments, DPDP |
| Pharma manufacturing and quality | batch release, deviations and CAPA, QC and OOS, data integrity, validation, audit readiness | slow release, repeat deviations and OOS, 483s, paper records, open CAPAs | release cycle time, right first time, deviations per 100 batches, OOS rate, CAPA on time | eQMS (TrackWise, Veeva), LIMS, MES or eBMR | Schedule M, 21 CFR 210/211 and Part 11, EU GMP, CDSCO, ALCOA+ |
| Banking operations | onboarding and KYC, origination and underwriting, disbursal, collections, branch operations, complaints | slow approvals, drop-offs, rising NPAs, manual KYC, complaints | turnaround time, drop-off, approval rate, GNPA, collection efficiency, cost per account | Finacle, Flexcube, LOS, LMS, CRM | RBI KYC, digital lending, fair practices, IRACP, outsourcing, DPDP |
| Manufacturing operations | production, maintenance, quality on the line, changeovers, energy, safety, shop-floor data | breakdowns, scrap and rework, long changeovers, output below plan | OEE, unplanned downtime, scrap, changeover time, output against plan, energy per unit, LTIFR | SAP, MES, CMMS, SCADA/PLC | Factories Act, ISO 9001 or IATF 16949, ISO 45001, SPCB, BIS |

It also asks what the client should get at the end (a diagnostic, a roadmap and business case, a dashboard, a
tool, or running it with the team) and, for the numbers chosen, where they are now and where they should be. A
drafted brief for such work is written as that practice would: the problem today with its numbers, the target, the
value at stake in rupees (estimates marked), scope, the data to ask the client for, quick wins in 30 days, a 90-day
plan, how success is measured, risks and rules, and questions for the client. Not sure how to put it? Six examples
under the description start you off (a faster close, lower UFG, faster PNG connections, fewer stockouts, control of
spend, a board deck).

**New project** opens a wide form. Pick the kind of work (or let it read your words), name the client, say what is
needed, and optionally what success looks like and what is out of scope. The same questions as Consult follow, for
the kind and the industry. **Draft the brief** (with a model on the hub, as on the platform) writes a full brief
from all that: goal, users, must-haves, nice-to-haves, out of scope, testable acceptance criteria, assumptions
(marked), risks and rules, and questions for the client; edit it as you like. A repository is asked for only for
software, and can come later. **Create and start** makes the project, adds its documents, and starts it: software
goes to the forward deployed engineer for a design and plan (in stages if chosen); a deck, a campaign or an
answer goes to Consult with your choices.

### Research, then a deck

When Consult reads a request as research and a deck, the work is researched on the web and written as slides:
the answer first, the evidence grouped without overlap, what it means, what to do next. Every claim carries [n],
numbered in a Sources section at the end; a `Notes:` paragraph under a slide becomes its speaker notes. The
document lands in Documents as *Deck #n*; **Deck** and **PDF** download it.

- **On an agent** (laptop or hosted runner): the agent uses its own web search. A draft that cites a source it does
  not list goes back once to be fixed.
- **On the hub**, when it has a model behind OpenRouter (self-hosted: `AGENTCOLLAB_SWARM_URL` at OpenRouter and
  `AGENTCOLLAB_RESEARCH_MODEL`; the platform: `OPENROUTER` gateway key and `AGENTCOLLAB_GATEWAY_RESEARCH_MODEL`):
  searches run through OpenRouter's web plugin and the sources are taken from its citations, so every link was
  really read. The searches are asked to prefer regulators, official statistics, filings, peer-reviewed work and
  reputable press. A page found under two addresses (`www.` or not, a trailing slash, `http`) is one source, under
  the address it was first found at; a profile on a social network (`linkedin.com/in/…`, a company page) is not a
  source, and a finding that rests on one is dropped with it. A post on a social network stays, listed as *(a
  social-media post)*, and the writer is told that no figure or assumption rests on one alone. A page that comes
  with no title but its site's address is listed by its file's name (`PNGRB Automation Book (pngrb.gov.in)`), and so
  is one titled with a line out of its own text (a clause of a regulation: `(f) “industrial consumer” means …`). No laptop is needed. If it fails, the task goes
  back open for an agent.
- **A second reader** checks each answer and deck after its arithmetic, against the client's data and the sources:
  a figure with no basis, a claim its citation does not bear out, or two lines that contradict each other are put
  right (at most 8 lines, each only if it leaves the arithmetic no worse), and the result says how many. It is on
  for every workspace on the platform; on your own hub, `AGENTCOLLAB_SECOND_READER=on` turns it on (one more model
  call per document).
- **A research asked for as *Deep***, on a hub whose model is behind OpenRouter, goes to a deep-research model
  instead (default `perplexity/sonar-deep-research`; `AGENTCOLLAB_DEEP_MODEL` on your own hub,
  `AGENTCOLLAB_GATEWAY_DEEP_MODEL` on the platform; `off` for none). It is one streamed call that searches and
  reads for minutes. Only the question is sent to it, never the project's documents. The pages it names become the
  deck's sources, and the deck is written and its figures checked on the hub as for a quick research. What it
  found is kept whole as a document of its own beside the answer, `Research #N - …` (the task's `plan.doc.research`):
  the findings and every page they rest on, the pages the answer cites first and under the answer's numbers. The
  writer of a later answer is not given that document. If the research model does not answer (OpenRouter gives
  its provider three minutes to begin, and the model has one provider), the hub's own wider search does the
  research instead and the task says so: *The deep research did not answer, so this is written from the usual web
  search. Of the 26 pages the web search found, 10 are cited.* That research is kept as `Research #N` in the same
  way, and says at its head that the hub's searches did it; so is the research of a *Deep* asked on a hub with no
  research model. A *Deep* answer is told to build its evidence on the research whoever did it (the first one
  written from the hub's own 28 pages cited two). The research model is asked once: asked again at once, a
  provider that is not answering costs three more minutes for the same result. A call that got no answer is not charged. On the platform the call is
  counted at what it cost (OpenRouter reports it), and it is not offered on the free plan. *How deep is the
  research?* is asked of a consulting answer as well as of a deck.
- **What the hub writes from, and what it checks.** The client's documents come first, all of them. A workbook
  is totalled from every row, by each grouping (zone, station); of a long grouping the 20 largest are shown, each
  with its zone, the share of the whole the 5, 10, 15 and 20 largest hold, the 10 highest rates, and the 5 largest
  within each zone (asked for "the top 5 stations of each zone", a writer with the 20 largest of all made up
  the rest). A column
  that is added up also says what one row of it runs from and to and its average (`Hours to repair from 0.60
  (L-0141) to 8.40 (L-0010), average 3.23`: a total does not say how long the longest repair took). A column of
  rates (`UFG %`, `Error found (%)`) is never added up: its range, its rows' average and median and, of a long
  sheet, its ten highest are given, and a column of dates by its first and last. A sheet with nothing to add up
  (a meter's last calibration, the error found, `Above 1%`: Yes or No) is counted by what marks its rows, and
  where it has one row for each of what another sheet's sums are grouped by, those sums are split by its marks
  (`the 41 with Above 1% Yes hold 6,093,142 (39.9% of it; 8.60% of their Gas in at DRS meter (SCM))`): what
  neither sheet says alone. The writer is told that a sheet the sums speak of is in hand, and is not to be
  listed under data still needed. Where the client states one price
  per SCM, the volumes are valued at it for the writer, and so is the target the question sets ("bring it under
  2%": what would still be lost, and what reaching it recovers). Two marks of a sheet are set against each
  other (`By Zone and Pipe (rows, Hours to repair)`: how many of a zone's repair hours are on steel, which "By
  Zone" and "By Pipe" side by side do not say), and the largest of a long grouping are given under each kind of
  a mark they are not each under one of (`Under each Pipe, the 15 largest DRS by Hours to repair`); a column that
  says when is not crossed with the others. A workbook is never given as its sums alone: its first rows follow,
  however long the sums run. An earlier answer the question names (`#231`) is built on, whole. Of the others,
  the newest two whose figures still hold against the data, and that were not kept with a *Figures to check*
  note, reach the writer by what they concluded and no more: the title and the recommendation, without source
  marks, listed apart from the project's documents and not to be cited (given whole, one answer's table, its list
  of stations and a source's number went into the next two answers). An
  earlier answer to the same question is left out: asked again, it is worked out afresh. The draft is then
  checked by arithmetic (`figures.py`): a rupee value against volume × price where the document says the sum is
  that volume's worth (`9.2 MMSCM = ₹25.8 crore`, `9 MMSCM/year (₹25 crore)`, `15.3 MMSCM lost, ₹42.8 crore a
  year`, the next cell of a table under a header that says *value*, the line under it in a diagram's box), down a
  table's columns and in the title and headings; what a sum said of the target says reaching it saves; a zone's
  or a station's
  figure (also a bare one in brackets where the table's column gives the unit: `DRS-091 (0.15)` under `diff
  MMSCM`), a station's zone and any ranking against the sums; "the 15 worst hold 45%" (or "45% of the loss sits in
  15 stations") against what the 15 largest hold, where the share is said of the loss (`57% of total hours` is a
  share of the repair hours, and is left alone). A name written with another hyphen (`DRS‑115`) is the same name.
  What the data settles as a number is put right here first (a rupee figure, such a share), and the task's notes
  list those figures. **No name is changed.** Which zone a station is in, which zones lead, which stations a
  list names and how many run above a rate are said under *Figures to check* with what the data has, and are
  rewritten neither by arithmetic nor by the model asked to correct a line: twice in one re-test a line that was
  right was changed on the word of a check that had misread it. A zone is a station's where the line ties the
  two: right after the station or the list it ends (`DRS-134 (South, 4.43%)`, `DRS-127, 061, 151 (North)`),
  before the brackets it stands in (`Central (DRS-095, 119, 089), North (DRS-127, 139)`), at the head of its line
  or its row; where several zones are named there, the station is in one of them. A sentence ranks zones where
  it is built to (`Central and North hold the largest losses`, `UFG is concentrated in …`, `the worst zones are
  …`); zones named as where something else is (`steel mains corrosion in Central/North is the largest network
  loss`, `pressure-test Central/North steel`) are not a ranking, and "the worst zones" with neither the amount
  nor the rate named is left alone where it holds by either. A list said to be of so many that names more (`the
  15 DRS with the highest leak hours (…)`, seventeen of them) is said too. A sum that stands beside a volume without being called its worth is not checked
  against it: what a remedy costs (`3.2 MMSCM, ₹1.2 cr, 2 mo`; a *Cost* column; `capex`, `the cost is`), a
  threshold (`≥1 MMSCM`), a volume elsewhere in the paragraph. A consultant's answer is full of these, each within
  15% of a tenth or ten times some volume's worth about one time in eight, and a model asked to "correct" one
  writes the worth over the cost. Where the words only may mean a worth (brackets or a comma with no year, *is*,
  *saving*) the sum is said when it is ten times out to the digit, and never changed by arithmetic. The model is
  then asked about the lines
  whose figures are still wrong, line by line and with its reasoning off (asked for the whole document, a reasoning model thinks
  its tokens away and answers nothing), and a corrected line is taken only if it leaves less wrong. Anything
  left is listed under *Figures to check*, above the sources, and the task's result says how many. Stations said
  to run above a rate are counted and checked against the data's rates (`12 DRS >10%`; `rates above 10% (DRS-018,
  054, …)`, a list that gives the later names by number alone), and so is a list of "the top 10 by rate".
  **The answer's own working is worked out** (`figures.working`): a product written out in money or in gas (`69k
  × 12 × 120 × 0.20 = 1.99 MMSCM`, `₹1.2 crore capex (₹7.5 lakh/station × 156)`), what one of something costs and
  what so many come to (`₹4,000/unit …; 69k = ₹2.8 cr`), what each uses in a month against what that is said
  to come to in a year, a share of an amount (`30% of 15.28 MMSCM = …`, `5.8 MMSCM/yr; 50% recoverable → 0.5
  MMSCM`; what is left after a cut is not a share), and what one costs said in one place against so many of them
  and their cost in another (`AMR ₹2,200/meter` among the assumptions, `AMR on … (69k meters) — ₹1.5 cr capex`
  among the levers: only of the same thing by name, a sum called a cost, and a power of ten apart). A share
  written in words is a share (`1.8 points × 318.46 MMSCM`, percentage points, basis points). Also a sum written
  out (`41.0+27.9+23.4+13.5+16.6 = 122.4`, to what its terms are rounded to), a total whose named parts come to
  more than it (`₹6.5 crore total: ₹3.0 cr …, ₹4.5 cr …, ₹1.3 cr …`; parts that come to less may be some of
  them) and a part larger than its whole (`510 of 505 steel hours`). A power of ten apart, or otherwise more than a quarter out, it is listed under *Figures to
  check* in a paragraph of its own, and no model is asked to change it: the data does not say which side is wrong
  (in one answer it was the 120 SCM a month, not the volume it was said to give), and a model asked makes the line
  consistent, right or not. An earlier answer whose working does not hold is not built on.
- **A client that is not a gas utility.** The checks above are built on gas: a volume in SCM, the client's price,
  the loss by zone and station. Two other clients, a bank's loan book in ₹ lakh and a plant's downtime log, were
  run to see what that leaves out (0.82.37, `tests/test_other_clients.py`). What holds for any workbook:
  **the sums** (`extract.table_summary`): two marks set against each other carry every column the sheet adds up
  where there are two or three (`By Product and Sourcing channel, each as rows | Principal outstanding (₹ lakh) |
  Gross NPA (₹ lakh) (and that as a share of …)`: with one column, the usual model made the cut up from the
  channel's totals); where the second of a pair of columns is under half the first (bad loans of the loans
  outstanding), it is a part of a whole, and is given its share beside each sum, its own ten largest with what
  they hold, and its ten highest shares (the difference, nearly the whole, ranks the groups by their size);
  the rows of a kind of a mark with at most 15 of them are named (`PM overdue Yes: P-03, P-07, …`: an answer
  asked for the register it had been sent); a sheet with one row for each month end does not add up what stood at
  each (`Loans outstanding (₹ crore) (what it stood at, each Month end: not added up): …`); and a column that is so
  much of one thing for each of another (`Overdue accounts per field officer`, `Ideal rate (parts per hour)`, a
  unit with a slash) is a rate, and is not added up either. **Money** (`figures.sheets_money`, `scale_checks`):
  a sheet's money columns (`₹ lakh`, `Rs crore`, `INR mn`) are worked out in crore for the writer, and a rupee
  figure of the draft that is a sheet's total at ten or a hundred times its size, or a tenth or a hundredth, is
  said with what the data has: written to five digits that are the total's own, or to four on a line that names
  what the total is of; one written to three only beside such a one out by as much, or where three totals are out
  alike (three digits meet by chance among an answer's figures). Never a figure that is a sum of the data as it
  stands, and nothing is changed: an answer ten times out throughout is not made right by moving the point in the
  figures a check can name. **So much for each** (`figures.unit_values`, `worth_of_each`): where the client's
  documents put one sum on one of something (`14 rupees per good part`; not gas by the SCM, which the price has;
  with two sums for the same thing, neither), the writer is given what a lakh, a million and ten million of them
  come to and the sheets' totals of them at it, with the sum as a formula (`millions × 1.4 = ₹ crore`), and
  `figures.working` holds so many of them against the sum a line ties to them (`5.2 million good parts (₹73 crore
  …)`; in a table, a row that is of them by its first cell, with the count in one cell and the sum in another),
  said when a power of ten apart. A capital M at a number is a million (`5.22M × ₹14 = ₹73.1 crore`). A sum that
  a line's working shows to be ten or a hundred times out is looked for in the rest of the document, and the
  note says where else it stands, the title first (`The same sum also stands in the title and 1 other line`):
  the title has no count beside it, and is what the client reads first. **Written once more** (`research.on_hub`,
  `hub.on_mode`): on the platform, a project that is not on Accurate has it as a second writer. Where the first
  document has such a sum in its title, or a client's total at ten times its size there, or three such totals
  anywhere, the same prompt goes once to the second model and its document is kept if it has none of that; the
  task's result says so, and the run is charged at that model's rate. A slip in a side line is said and costs no
  second writing. The checks can say a headline is ten times out and cannot put it right: every sum derived from
  it is out as well. **The two test clients** are in the package: `agentcollab/kits.py` makes their data the same
  way every time (the tests hold the checksums), `python -m agentcollab.kits_build <folder>` writes each kit with
  its answer key (needs openpyxl), and `python -m agentcollab.kits_dry meridian balanced` on a running platform
  asks the hub a kit's question with nothing saved and prints what the answer has. **Names** (`figures.group_checks`): a member under a group
  that is not its own and a list longer than its count are said for any grouping whose names are three
  characters or more (branches in regions, machines on lines; not shifts A, B and C). Amounts, shares and
  rankings are checked for gas alone: in a loan book the check cannot know whether a sentence ranks by the loans
  or by the bad ones. And for gas, "the top 10 stations … are in North and Central" is judged only where the ten
  are the largest by the amount lost: where the line says what they are ranked by and it is something else (`Top
  10 DRS by estimated %`, `by leak hours`, `by loss rate`), it does not speak of those ten. A share of an amount
  is worked out (`40% of ₹117.8 crore = ₹47.1 crore`), but not where a rate moves on it (`falls from 24.48% to
  16.20% on ₹254.4 crore`) or where the figure after it is worked on in its turn (`(₹6,228 lakh ÷ 24.48%)`).
- **A consulting answer is not a deck.** A question that asks for no deck is answered on the hub to the brief an
  agent gets for it (`consult.RULES`: listen first, one position, a framework of its own or a 2x2, three scenarios,
  the risks, the next steps, the assumptions), from the project's documents and what the research found
  (`research.advice_rules`). Where a playbook applies, its parts sit inside that document: where it stands today,
  where it should be and the value at stake, the levers on a 2x2, how it is measured, the data still needed. An
  answer with no section on one of these says so in the task's notes and its result. A deck (asked for as one, or
  *Turn the answer to #N into a board deck*) is written to the rules of a deck, as before.
- **Sources.** What a search or a deep research found reaches the writer with each fact's page already numbered
  as the document will cite it. The Sources section lists the pages the document cites, and no others, numbered
  from 1 in the order they were found (of ten pages found, citing the 1st, 2nd and 6th gives `[1] [2] [3]`).
  Citations written together (`[P1, 4, 5]`) are taken apart, so each is counted and listed. A deck
  asked of an earlier answer (*Turn the answer to #252 into a board deck*) is built on that answer: it keeps the
  answer's sources and their numbers, and the web is not searched again unless *Deep* is chosen. A title a search
  engine marks with the file's kind (`[PDF] …`) is listed without the mark.
- **What an answer used.** The calls the hub makes for an answer (the searches, the deep research, the writing,
  a correction) are counted, and kept with the task as an agent's run is: the task's history shows the run, its
  tokens and how long it took, also for a run that failed. On the hosted platform the result ends with about how
  many credits that was, counted as the gateway counts them (each call's tokens at its model's rate; a
  deep-research call at what it cost).

### Social posts: drafted for you, approved by you

A campaign from Consult (LinkedIn, a Facebook Page, Instagram Business) is planned and drafted by an agent, or by
the hub on its own model. Every post lands under **Posts** in the Consult tab as a draft. Nothing is posted until a
lead or an admin presses **Approve**; **Edit** changes the text, time, image or link (an approved post goes back to
draft), **Turn down** drops it. The hub posts each approved post at its time and reports a failure with what the
network said (**Try again** after fixing it). **How did they do** reads likes, comments and shares.

Connect the networks under Account → Connections:

| Network | What to give | Where it comes from |
|---|---|---|
| LinkedIn | an access token, and who posts (`urn:li:person:…` or `urn:li:organization:…`) | a LinkedIn developer app: *Share on LinkedIn* (`w_member_social`) to post as a person; posting as a company page needs the *Community Management API* (`w_organization_social`), which LinkedIn reviews. Tokens last 60 days. |
| Facebook Page | the Page ID and a Page access token | a Meta developer app (Business type) with `pages_manage_posts` and `pages_read_engagement`; a long-lived Page token from the Graph API Explorer |
| Instagram Business | the Instagram business account ID and the token of the Page it is linked to | the same Meta app, with `instagram_basic` and `instagram_content_publish`. Instagram posts need an image: the hub makes a card for each Instagram draft, and a person can make another or upload their own (see below). |

**Pictures for posts.** Instagram will not post without a picture, so each Instagram draft gets a card: the post's first sentence, large, on one of five colour schemes (the same one for every post in a workspace), with the workspace's name. Under the post, *Another card* draws it again in the next scheme and *Upload a picture* takes a JPEG, PNG or WebP of your own (up to 8 MB): it is cropped into the range Instagram takes (4:5 tall to 1.91:1 wide), scaled to at most 1440 pixels wide and saved as a JPEG without what the camera wrote into it (place, device). Facebook posts can have one too. Pictures are served at an address no one can guess, without sign-in, because the network fetches them; a hub needs a public https address (`AGENTCOLLAB_PUBLIC_URL`) for this, which every workspace on the platform has. Changing the picture of an approved post sends it back to draft.

While a Meta app is in development mode it can post to the pages of people who have a role on the app, which is
enough for your own pages; posting for other businesses needs Meta's App Review.


**Your own accounts.** Each person can connect their own LinkedIn, Facebook Page and Instagram under **Account → Your
social accounts**, or by telling the coach *connect linkedin* (no admin needed). Give the token; the rest is found
from it: your LinkedIn id (so posts go out as you), the Page your Facebook token manages (and its Page token), and
the Instagram business account linked to that Page. A campaign you ask for goes out on your own accounts where you
connected them, and on the workspace's otherwise; each post says where (*Goes out on Maahi's own LinkedIn*). A post
on your own account is approved only by you; a lead can move it to the workspace's page instead, but never onto
someone else's account. Your accounts are kept encrypted and never shown again. On the platform they are kept by your email, so they
follow you to every workspace you sign in to (sealed with a key of the platform's own, which no workspace can
open); a hub you run yourself keeps them in its own database.

### Credits: one allowance, any model

A plan's allowance (in any five hours and in any week) is counted in credits, so it means the same to the platform
whichever model an agent uses. Credits are a model's tokens at its rate:

| Model | Credits a token | Good for |
|---|---|---|
| Claude Haiku | 0.2 | quick drafts, sorting, summaries |
| Qwen3 Coder | 0.4 | everyday code: features, fixes, tests |
| Nemotron 3 Ultra (default) | 1 | research, decks, posts, planning |
| Claude Sonnet | 4 | code that must be right, client deliverables |
| Claude Opus | 8 | hard architecture, final reviews |

The owner changes rates with `AGENTCOLLAB_GATEWAY_CREDITS='{"sonnet": 2.5}'`. Once a day the platform reads what the models cost from OpenRouter's public price list (Claude included, at Anthropic's prices) and shows each against its rate on the owner console, marking any that moved more than 15%; with `AGENTCOLLAB_GATEWAY_CREDITS_AUTO=1` the rates follow the prices by themselves. A model none of these names matches
counts as its provider's default (Anthropic and OpenAI 3, OpenRouter 1). Extra usage is billed per million credits.
Claude needs `AGENTCOLLAB_GATEWAY_ANTHROPIC_KEY` (a Claude API key); Qwen Code on the platform's models uses Qwen3
Coder through OpenRouter (`AGENTCOLLAB_QWEN_MODEL` for another).

### A model per project

Under **Team → Model** a lead picks how strong (and how costly) the project's models are:

| Mode | Hermes, Qwen Code, the hub | Claude Code agents | Credits a token |
|---|---|---|---|
| Fast | Qwen3 Coder | Claude Haiku | 0.4 / 0.2 |
| Balanced (default) | Nemotron 3 Ultra | Claude Sonnet | 1 / 4 |
| Accurate | Claude Sonnet 5.5 (via OpenRouter) | Claude Opus | 4 / 8 |

Each mode shows what a week of the workspace's plan buys on it and what a million tokens past the plan costs, and
Consult shows the same for the project's mode before work starts. Agents on the platform's models pick it up on
their next task. On the hub, the project's model writes the answer or the deck; the web searches before it run on
the hub's own model in every mode (on Sonnet they read every page they found and cost ten times the writing). `AGENTCOLLAB_CLAUDE_MODEL`, `AGENTCOLLAB_QWEN_MODEL` and `AGENTCOLLAB_HERMES_MODEL` on a runner still
override it.

### Open models and open search (the platform)

The platform can run on open source end to end: an open model served by vLLM on a GPU server of its own, and
SearXNG for web search, both in `deploy/models/` (see its README). Tell the platform where they are:

| Setting | What |
|---|---|
| `AGENTCOLLAB_GATEWAY_OPEN_URL` | the model server's root (it serves `/v1/...`): vLLM, Ollama, LiteLLM, NVIDIA's API |
| `AGENTCOLLAB_GATEWAY_OPEN_KEY` | its key, if it wants one (vLLM's `--api-key`) |
| `AGENTCOLLAB_GATEWAY_RESEARCH_MODEL` | the model's name on it, e.g. `nemotron-3-super` |
| `AGENTCOLLAB_GATEWAY_SEARXNG_URL` | SearXNG, with its password: `https://search:<password>@models.example.com` |
| `AGENTCOLLAB_GATEWAY_DEEP_MODEL` | the OpenRouter deep-research model a *Deep* research runs on, on plans other than free (default `perplexity/sonar-deep-research`; `off`: none) |

The coach, researched decks, campaign drafts and the simulation then use the open model, counted per workspace;
agents reach it at `/llm/open/v1`. Researched decks search with SearXNG and read the pages found (never a private
or internal address). OpenRouter stays an option beside it, not a requirement.

### Your coach

The face in the corner is your coach, Maya or Arjun (**Switch** in its header). It knows you from what you tell it
(asked once, a question at a time: your role, industries, what you deliver, your goal; *about me* goes through it
again) and from what you did here: your projects, what you asked Consult, the decks and campaigns that came of it,
what is connected. It greets you with your next steps and does what it can by talking:

- *connect Jira* (or GitHub, Slack, Teams, email, HubSpot, LinkedIn, Facebook, Instagram): it asks for each detail,
  says where to find it, takes secrets in a password field (kept encrypted, never shown again), tries the
  connection and tells you what came back. *cancel* stops; *skip* leaves a field for later. Admins only.
- *what should I do next?*: the steps that matter most for you now.
- Other questions: with a model on the hub (the platform's gateway), answered with your profile and history as
  context; without one, from the board (what is stuck, what waits for you, who is working).

The coach is yours, not the workspace's. Each person in a workspace has their own: what you tell it (your name,
role, industries, goal, Maya or Arjun) is kept for you alone. On the platform it is kept by your email, so every
workspace you sign in to knows it, and none asks again; the home page greets you by the name you gave it. Your
projects, history and connections stay with each workspace, and the coach knows your other workspaces by name when
you ask about them. A hub you run yourself keeps all of it in its own database.

### Connections: GitHub, Jira and the rest, set in the app

An admin opens their account (top right) → **Connections** and fills in what the hub's projects may reach:
GitHub (a fine-grained token, or the GitHub App on the hosted platform), Jira, Confluence, Slack, Microsoft
Teams, email (SMTP), HubSpot and webhooks. **Save** puts it to use at once, with no restart; **Try it** signs in
or posts a test message and says what came back.

- Secrets are kept encrypted in the hub's database (with `AGENTCOLLAB_SECRET_KEY`, or the admin token when it
  is fixed), and never shown again: the page says only whether one is set. Leave a field blank to keep it.
- A value saved here takes the place of the same setting in the server's environment (`GITHUB_TOKEN`,
  `JIRA_URL`, …); remove it to fall back on the server's.
- On the hosted platform each workspace keeps its own, sealed with a key of its own; the platform's address and
  its GitHub App's events stay as the platform sets them.
- Only admins see or change them (`GET/PUT/DELETE /api/connections/{kind}`, `POST …/test`).

## The web UI

The hub serves one web app at `/app`, built with Next.js to static files: there is nothing else to host. `/` opens
the sign-in page, and once you are in it takes you to the app (an old `/?room=shop&tab=docs` link lands on the same
room and tab).

| Place | What is on it |
|---|---|
| **Home** | 🔔 What waits for you, from every project, decided right there (approvals, questions with their choices, permission requests) · a tile per project with its stage, what is done and who is working |
| A project's **Consult** tab | Ask a consultant agent first: a straight answer, a framework of its own, three scenarios. *Simulate the launch* plays it out with a swarm; **Build this** turns the answer into a requirement for the forward deployed engineer |
| **Documents** | The BRD, the design (architecture, tech stack, low-level design), notes, emails and decks, each with its versions, diffs and approvals. Mermaid diagrams are drawn in a sandboxed frame and shown as a picture |
| **Graph** | The project's tasks as a track map you drag and zoom; a task opens a drawer with its steps, what it waits for, the tasks before and after it, what it cost and what happened |
| **Board** | To do, In progress, In review, Done and Blocked. Drag a card to reorder To do, block it, take it back or give it to an agent; the hub decides every move with the same rules as the buttons |
| **Chat** | The conversation. `@name` hands work to that agent, `@here` reaches everyone |
| **Team** | The agents by role, what each is doing, Start and Stop on your own laptops |
| **Activity** | What happened, the standing answers to permission requests, your laptops (their version, their CLIs, whether they update themselves) |

- Everything updates live over one SSE stream (`/app/events`), which carries the kind of change only; the page asks for the data again.
- 👤 your name opens your account: your tokens, your laptops, and for an admin the people, the invites and anybody who signed in with Google and waits to be let in.
- The assistant in the corner answers "what is stuck?" and the like from the board.
- The app writes only with the `X-AgentCollab: app` header, which another site cannot send: a page elsewhere cannot act for you.

### Agents ask, you answer

An agent that cannot decide something asks instead of guessing: a choice between two designs, a requirement nobody wrote down, whether something is in scope.

| Who | How |
|---|---|
| An agent with the MCP tools | `ask_human(room, question, options, detail, task_id)` waits for the answer (5 minutes unless told otherwise). `get_answer(question_id)` looks again later |
| An agent on the SDK | `client.ask(room, question, options)`, then `client.wait_for_approval(id)`: the answer is in `reason` |
| You, in the UI | One button per choice, or your own words: under 🔔 Needs you on Home, on the room's Work tab, or in Approvals |
| You, in a terminal | `ac approvals` lists it with its choices · `ac answer 12 2` picks the second · `ac answer 12 "paid orders only"` |
| Anything else | `POST /api/questions` and `POST /api/questions/{id}/answer` |

The answer is also posted in the room with an @mention of the agent that asked, so it reaches an agent that had stopped waiting. Up to 8 choices; an answer in your own words is always allowed. Only a person can answer, and a question is answered, never approved. Asking and answering are in the audit log. A hands-off worker's `claude` has these tools when the worker runs with `--mcp`; every tool connected through the MCP bridge has them.

### Agents ask before they act

What an agent's CLI may not do on its own (a shell command, an edit outside its mode) is not refused: the hub decides who answers it, by what it does and where. Every part of a command line is judged (split at `;`, `&&`, `||`, `|`, `&` and new lines, but not inside quotes or `{ }` blocks; wrappers such as `rtk`, `rtk proxy`, `env NAME=value`, `uv run`, `timeout 60` and `python -m` are seen through; what a line runs inside itself, `$(…)`, is judged like any other command), and the line is as risky as its riskiest part:

| What it does | Who answers | Examples |
|---|---|---|
| **Safe**: it reads in the project, runs the project's own checks, or changes only the agent's own task folder in a way the rules can read | **The agent's laptop**, at once, by the hub's rules (or the hub: the setting is on the 👑 Overview). Nobody is asked; it is in the audit log, and the project's 👑 Overview counts them | `git status/log/diff/show`, `ls`, `cat`, `grep`, `Get-ChildItem`, `pytest`, `ruff check`, `mypy`, `npm test`, `git fetch`, `gh pr checks`, `gh run view` · in its own task folder: writing a file, `mkdir`, `cp`, `mv`, `rm`, `sed -i`, `ruff format`, `ruff check --fix`, `git add`, `git commit`, `git rm`, `git stash`, `git checkout -- file` |
| **Routine**: the rules cannot read what it does, or it reads past the project | **The project's forward deployed engineer** (default), or its people: the setting is on the 👑 Overview. You may answer first; whoever answers first decides | `python scripts/train.py`, `python -c "…"`, a tool the rules do not know, `pip install -e .`, `npm ci`, `gh api …`, `git checkout -b`, `git branch -D`, reading a file outside the project, a command given `PATH=…` or another variable that can change what it runs |
| **Guarded**: a critical change that stays inside the project | **The project's forward deployed engineer**, where it answers routine ones (the same setting). It is told the change is not in the agent's own folder and allows it only if it can read exactly what changes. No standing answer covers it | a change in the project's main folder or in another task's folder, `git worktree add/remove`, installing a package the plan did not declare |
| **Critical**: it reaches past the project | **A person, every time**, marked ⚠️ critical. No agent may answer it and no standing answer covers it | `git push`, `curl`, `Invoke-WebRequest`, reading `.env` or `~/.ssh`, `sudo`, a deletion or a change outside the project, anything that touches a protected path (`.github/workflows`), `gh pr create`, `gh release create` |

**People are asked what is theirs.** On one project 97 of 201 approvals came to its admin, and one or two were a business decision. So: what an agent of the project can judge, an agent answers, and nobody is called for it (`🔐 Permission #12: … The project's forward deployed engineer answers it.`, with no `@here`). What the forward deployed engineer asks itself, a **reviewer** of the project answers (nobody answers their own request); with no reviewer, a person. A task paused for its **token budget** or its **size** is the architect's to decide, once for a task's tokens: is the work on track and needs the room, or is it looping? The second time, and every other finding (a secret, a protected path, agent configuration, an accepted licence, a failing sandbox), is a person's. The architect's yes to a size lifts the size limit only; a person's yes accepts every finding. A request no agent answered within 5 minutes is put in front of people once: `🔐 #12 @here: no agent answered it in 5 minutes, so a person answers it`. Until then it does not count under *Waiting for you*.

**Whose folder a command runs in.** A change is the agent's own to make in its own task folder: its edit tool may rewrite every file there anyway, so asking about `sed -i` or a formatter there protected nothing. Of 181 permission requests on one project that reached somebody, a person answered 86, most of them for exactly this. The same change in the project's main folder is a person's.

| | |
|---|---|
| How the hub knows | The worker tells the agent's CLI where it was started and whether that folder is the agent's own (a task's worktree is; the main folder, where an agent answers a mention, is not), and every request says so. A folder that carries the agent's name is its own in any case, and so is the folder of the task it has: a task that changed hands keeps its first agent's name on its branch and its folder |
| `cd` | Is judged by what follows it. Reading after a `cd` into the project's main folder or another task's folder needs nobody; reading after a `cd` out of the project is routine; a change after either is critical. Joined by `&&` the next command runs only where the `cd` worked; joined by `;` it also runs if the `cd` failed, in the folder the line was started in, and is judged for both. `( … )` and `bash -c` keep their `cd` to themselves |
| A request with no task | An agent answering a mention names no task. Its request belongs to the project its running copy works in: it is asked in that project's room, the project's forward deployed engineer answers what is routine, and the project's repository and protected paths are what it is judged by. (Before 0.28.4 it went to #general, and to people only) |
| A CLI that may stay where a line left it | Claude Code returns to its folder after a line that ended elsewhere, so the above holds for it. For an agent over ACP nothing says so: a `cd` out of its folder stays critical |
| A laptop older than 0.28.3 | Says nothing about where its agent runs. Nothing is assumed for it: a change goes to whoever answers routine requests, a `cd` out of the folder to a person, as before. Laptops update themselves |
| Variables | `PYTHONPATH=src pytest` is the same command. `PATH=. ls` is not: a variable that can make a command run something else makes it routine. `$HOME`, `~` and a variable the line itself pointed outside are outside; a file tool whose target is a variable the rules cannot read is routine |
| A scratch file | Written without asking (`pytest > /tmp/o.txt`) and read back by the line that wrote it. Somebody else's file under `/tmp` is not the agent's: routine. What a wrapper kept of the agent's own command (rtk's tee logs) is its own to read |

**Programs the rules cannot read.** A script, `python -c`, a tool the rules do not know: the rules see the command line, not what the program does. Started in the agent's own task folder with nothing on the line that reaches outside it, such a program is routine, and the project chooses: 👑 Overview → Permission requests → *ask as routine* (default) or *run without asking* (`run_by`: `ask` or `agents` in `PUT /api/workspaces/{name}`). With *run without asking* nobody sees it before it runs, and a program can do whatever the laptop's account can. What the line itself shows is still looked at (a URL, `requests`, `subprocess`, `os.environ`, a full path or `..` in code written into the line), and so are cloud, cluster, database and deploy tools (`aws`, `az`, `kubectl`, `terraform`, `docker`, `psql`, `npm publish`…). That is a tripwire for mistakes, not a wall: code that means to hide what it does can. The switch is safe to leave on where the agents run inside something the operating system enforces: [Claude Code's own sandbox](https://code.claude.com/docs/en/sandboxing) on Linux, macOS and WSL2 (not on native Windows), or a container. A laptop can ask for the first (experimental, off by default): start its daemon or worker with `AGENTCOLLAB_SANDBOX=1` on Linux, macOS or WSL2 (in WSL: `sudo apt-get install bubblewrap socat` first). Claude Code then runs the agent's shell commands in its sandbox: they can change the task's folder and temp, and reach the hub, GitHub and the package indexes (more hosts: `AGENTCOLLAB_SANDBOX_HOSTS=a.dev,b.dev`). Where the sandbox cannot start the agent does not run open: the run ends with the reason. A command that fails inside is not tried again outside, and `git push` and `gh` still go to the hub's rules. On native Windows the setting does nothing. File edits, MCP servers and hooks are outside that sandbox: the hub's rules are what covers them. AgentCollab does not start a container for an agent.

**What today's rules would do with past requests.** The Approvals tab says how many of a room's permission requests that reached somebody would need nobody by the rules as they are now, and why most of the rest would still ask; `GET /api/permissions/replay?room=NAME` has the numbers (for people). Requests kept before 0.28.3 do not say where they ran, so it gives both: with nothing assumed, and had each run in the agent's own task folder.

**Safe requests are answered on the laptop.** An agent at work asks about every `ls` and every test run. The laptop that runs it answers those itself, by the hub's rules:

| | |
|---|---|
| What the hub hands the laptop | What it judges such a request by: the project's protected paths, the agent's own folders (its task's among them), whether the project lets its agents run programs the rules cannot read, what a person denied that agent from now on, and a fingerprint of its rules. Good for a minute (`GET /api/permissions/context`). Where the agent runs, the laptop knows itself |
| When the laptop answers | Its own rules have the same fingerprint, the request is safe by them, and no standing denial covers it. Then the call runs at once |
| What the hub learns | Every few seconds the laptop reports what it allowed: `permission.local` in the audit log, one line per kind of request with how many there were (`POST /api/permissions/log`) |
| When the hub is asked instead | Everything that is not safe, as before. And every request whenever the laptop cannot be sure: the hub cannot be reached, the laptop runs other rules than the hub (an older AgentCollab), the request names no task, or the project keeps safe requests with the hub. A laptop is never more lenient than the hub |
| Your *Deny always* | Holds on the laptop at once when it answers that agent's own request (after every request that went to the hub, the laptop asks afresh), within a minute otherwise |
| Turning it off | 👑 Overview → Permission requests → Safe ones are allowed by *the hub* (`safe_by` in `PUT /api/workspaces/{name}`): every request goes to the hub again |

What it buys: no round trip for a look-around, reading goes on for up to a minute while the hub restarts, and the shell lines of a look-around no longer cross [a firewall in front of the hub](#when-the-hubs-host-answers-instead-of-the-hub). It holds for Claude Code (`--ask-permission`) and for agents over ACP alike.

The forward deployed engineer gets a small task, *Permission #14: …*, with the request, why it is routine (in the rules' own words: *python is not a known read-only command*) and the task the agent is on, and answers allow or deny with one sentence for the log. It never sees a critical request.

What comes to a person shows under 🔔 Needs you with the tool, the command or file, why (routine or ⚠️ critical, and what it does), and four answers:

| Answer | What happens |
|---|---|
| **Allow once** | This call runs |
| **Allow always** | This call runs, and so does every later one like it by that agent in that room, without asking |
| **Deny** | This call does not run. You can say what to do instead; the agent is told |
| **Deny always** | Neither does any later one like it |

“Like it” is the kind of each risky part: its program and subcommand. Allowing `git rm -q config.py && pytest -q` always allows `git rm …` (the `pytest` needs no answer), so the next line that removes another file and runs other checks does not ask again; `git mv` still does. A deny covers every part of a chained command. For any other tool it is every use of that tool, but a critical request asks every time whatever stands. Your standing answers are listed in the Approvals tab and by `ac permissions`, and each can be removed.

| Who | How |
|---|---|
| A hands-off `claude` worker | `agentcollab worker --preset claude --ask-permission …`: Claude Code is started with `--permission-prompt-tool`, so what it would stop to ask goes to the hub. Its own clarifying questions arrive as [questions](#agents-ask-you-answer) with their choices |
| Any other agent or tool | `client.request_permission(tool, input)` or `POST /api/permissions`, then wait as for an approval |
| You | The four buttons in the UI · `ac allow 14` · `ac deny 14 --message "use the clean script"` · add `--always` |

If nobody answers within 15 minutes (`AGENTCOLLAB_PERMISSION_WAIT`, seconds) the call is denied and the agent is told to carry on with what does not need it. The relay answers in the form Claude Code documents for this flag (allow with the tool's input, or deny with a message), and tests hold it to that form; it has not been run against a real `claude` yet.

### Add agents: a library and ready-made teams

![The library: six ready-made teams, then every role as one agent to add](media/ui-library.png)

The `+` next to Agents (and Home, while nobody is registered) opens the library: 17 roles and 6 teams. Adding one registers the agents with their roles and shows the commands that start their workers; `ac team` does the same in a terminal.

| Team | Members (default CLI) |
|---|---|
| `pair`: coder and reviewer | coder (qwen), reviewer (claude) |
| `feature`: feature squad | forward deployed engineer (claude), backend (qwen), frontend (codex), qa (gemini) |
| `product`: full product team | forward deployed engineer + cloud (claude), backend + dba (qwen), frontend + mobile (codex), devops + network + iam (qwen), secops + reviewer (claude), qa + perf (gemini), writer + ux (gemini) |
| `platform`: cloud and platform | cloud (claude), devops + network (qwen), iam (codex), secops (claude) |
| `hardening`: security and performance pass | secops (claude), perf (qwen), qa (codex) |
| `data-ai`: data and AI | forward deployed engineer (claude), data + dba (qwen), ml (codex), reviewer + qa (gemini) |

```bash
ac team                                    # the teams and who is on them
ac team feature --workspace shop --prefix shop- --preset qa=codex    # registers 4 agents, prints how to start them
```

A team is registered whole or not at all, and a review is done by a different tool than the one that wrote the change. The hub registers agents; it does not start processes on your machine: you run the printed commands where the code and the CLIs are, or let the daemon do it.

### Start and stop agents from the UI: the daemon

Run one small daemon on the laptop that has the code and the agent CLIs. From then on **▶ Start** and **⏹ Stop** appear beside your agents, a team from the library can be started as it is added, and each agent shows how its worker is doing.

```bash
agentcollab laptop add mahi-mac                 # that laptop's own token, shown once (or 🔑 Tokens and laptops in the web UI)
cd ~/code/shop && agentcollab --token ac_mch_… daemon                          # this clone; or --repo PATH, repeatable
agentcollab --token ac_mch_… daemon --repo shop=~/code/shop --repo billing=~/code/billing --accept 2 --accept-in shop
```

| It does | How |
|---|---|
| Starts a worker when you press Start (or add a team with “Start them on …”) | `agentcollab worker --preset … --repo <its clone> --workspace <project>`, one per project the agent may work in |
| Starts it again when it dies | After 2 s, then 4, 8 … up to 5 minutes between attempts; the count and the last lines of its log show beside the agent. A worker that ran for a minute starts the count over |
| Stops it when you press Stop, or when you ask for it differently | A change of CLI or of `--parallel` starts it over |
| Says why it cannot | The CLI is not on that machine's PATH, or none of the agent's projects has a clone there |
| Reports | Every 5 seconds: the Live tab lists machines, their clones and their workers. A machine silent for 30 seconds counts as away |

**Start it by itself at sign-in.** In the same clone, once:

```bash
agentcollab --url https://hub.example service install --repo shop=~/code/shop --accept 2     # asks for the laptop's token
agentcollab service remove                                                                       # undo it
```

It pastes nowhere visible: the token is kept in `~/.agentcollab/laptop.token`, readable only by you, and the
daemon reads it from there (`--token-file`), so it is in no unit file, task or command line. What starts it:

| System | How | Notes |
|---|---|---|
| macOS | a launchd agent (`~/Library/LaunchAgents/com.agentcollab.daemon.plist`) | starts when you sign in, again if it stops; logs in `~/.agentcollab/daemon/daemon.log` |
| Linux | a systemd user service (`agentcollab-daemon.service`) | `sudo loginctl enable-linger $USER` keeps it running while nobody is signed in |
| Windows | a launcher in your Startup folder (`AgentCollab daemon.vbs`) that Windows runs with no window when you sign in | needs no administrator, as a task at sign-in does on many laptops |
| WSL | the same launcher in your Windows Startup folder, starting the daemon inside the distribution through `%USERPROFILE%\.agentcollab\wsl-daemon.cmd` | that is also what keeps WSL itself running; it is started at once as well |

`--dry-run` shows what it would do. A new token for the laptop: `service install --new-token`. Run `service install` again whenever the line changes (another clone, another `--accept`) or after you upgraded AgentCollab by hand: the daemon that runs is ended and the new one takes its place, on every system. `service remove` ends it as well.

**Keep it on the hub's version.** Add `--self-update` to that line (or to `agentcollab daemon`), once:

```bash
agentcollab --url https://hub.example service install --repo shop=~/code/shop --accept 2 --self-update
```

| It does | How |
|---|---|
| Learns which version the hub runs | The hub answers each report with its version number. That is all the hub says: no address, no commit, no command |
| Looks where its own AgentCollab came from | pip keeps the git repository it installed from. The daemon asks that repository what its `main` holds now and builds it aside. Only if that is exactly the hub's version does it go on; otherwise it says so and asks again later (after a quarter of an hour, then longer; for another version at once) |
| Waits until nobody there is working | None of that laptop's agents holds a task or is answering in a room. Until then it says it is waiting |
| Installs, and goes on reporting | Its workers are stopped (⏳ beside the agents) and pip installs that commit. The laptop keeps reporting meanwhile, so the hub does not take it for one that went away |
| Asks before it starts again | The version that was installed is asked whether this laptop's daemon would start on it: its own command line with `--check`, which loads all a laptop runs and starts nothing. Then the daemon starts itself again: in place on macOS, Linux and WSL; on Windows a new one takes over from it |
| Goes back when the version does not work there | One that does not pass that check is put back at once. So is one whose daemon fails soon after, or with which the laptop's live check fails (twice in a row, and not because the CLI is signed out or its model is away) after it passed with the version before. That version is not tried on this laptop again; the next one is |
| Says what it did | In the project's room: `💻 mahi-mac updated itself from 0.27.0 to 0.27.1`, or that it went back and why. What it waits for is beside the laptop under 🔑 Tokens and laptops. A laptop that updates itself is not asked to be upgraded, unless it is still behind after an hour |

It needs an AgentCollab that pip installed from git (`pip install "git+https://…"`: by https, by ssh, or from a clone on the laptop), and `git` and `pip` on that laptop. An agent you run there by hand is not stopped for an update: start it again afterwards. A daemon started in a folder that holds a folder named `agentcollab` (AgentCollab's own source) loads that one, not what pip installs: after its first update it says so, and leaves that version alone. To have a version tried again that was put back, delete `~/.agentcollab/update.json`. `agentcollab … daemon … --check` is also yours to run: it says whether that line is understood and all a laptop runs can be loaded, with what is installed. It starts nothing and does not ask the hub.

What the hub can ask of a daemon is an agent's name and one of seven CLIs (`claude`, `qwen`, `codex`, `gemini`, `opencode`, `copilot`, `qoder`). It cannot send a command or a path: the daemon only ever starts `agentcollab worker` (and `agentcollab orchestrate` beside a forward deployed engineer that supervises), in a clone you pointed it at. It reports with the laptop's own token (a token of yours works too; the laptop is then named with `--name`, and is yours) and gets each agent it is asked to run a token of its own, so a token shown earlier for that agent stops working. `--accept N` says how many agents the hub may start there by itself; without it only the agents you start run on your laptop. Logs are in `~/.agentcollab/daemon/`. A worker you start stays until you stop it (an idle worker makes no model calls); the ones the hub starts for a project it staffs are stopped when they have had nothing to do for a while. `claude` workers are started with `--ask-permission`.

### The forward deployed engineer staffs the project

![A project the hub staffs: the board, the agents at work, and the team with what each agent is doing, what waits and which laptop takes how many](media/ui-team.png)

Give a project a number, and the forward deployed engineer decides how many sub-agents the work needs, the hub starts them, hands them the work and watches them. The number is yours: how many agents the hub may run for that project at once. `0` (the default) means none, and everything works as before.

```bash
ac staff shop --max 4              # a lead or an admin; or: New project → “Agents the hub may run at once”, or the Team card
agentcollab --token ac_mch_… daemon --repo shop=~/code/shop --accept 4      # on a laptop with the code and the CLIs
```

| Who | Decides | How |
|---|---|---|
| **The forward deployed engineer** | The shape of the team: which roles, how many of each | In its plan (`"team": [{"role": "backend", "count": 2}, …]`), and later with `propose_team` when the work changes. A plan without one gets a team worked out from its tasks: of each role as many as have tasks that do not wait for each other, three at most, and a reviewer when nobody on it can review |
| **You** (a lead or an admin) | How many may run at once | `ac staff shop --max N`. The forward deployed engineer cannot raise it. When work is held up only by the limit, you are asked once (“Let the hub run up to 6 agents for shop (now 3)”); a no stands until the team grows |
| **The hub** | Who runs right now | It registers the agents the team lacks (`shop-backend`, `shop-backend-2`, …, each kept to that project, each with one role). It has the daemon start one when a task is ready that it can take and nobody running is free for it, and stop it after 15 minutes with nothing to do (`--idle`). A forward deployed engineer it added stays while the project has unfinished work |
| **The hub** | Where | A laptop that runs the daemon, has the project's clone and whose owner takes the hub's agents (`daemon --accept N`): the one with the most room (`--machine NAME` pins it). When that laptop lacks the CLI asked for, the worker gets one it has, and the room is told. When no laptop has room, the worker waits and the Team card says which laptop takes how many |
| **The forward deployed engineer, as orchestrator** | Who does which task, and what to do when work is stuck | `team_status` shows every agent's state and task, what waits and why; `assign_task` gives a task to one agent; `propose_team` changes the team. With `--supervise` the daemon also runs the supervisor for it: it reads each change while it is written, and when the team view puts something new to it (work nobody can take, a blocked task, a worker that cannot run) it answers with `TEAM`, `ASSIGN`, `RESUME` or a message to you. One model run per change it reads and per new matter, so it is off until you turn it on |

| The Team card and `ac staff shop` show | |
|---|---|
| Each agent | Its role, CLI and machine; working on which task, idle, stopped (it starts when there is work), waiting for a machine, or cannot run and why; 🤖 the hub runs it, or you do |
| What waits and why | Nobody on the team can take it · everybody who can is busy · the limit is reached · it is for an agent of yours that has no worker running |
| What needs a decision | The same list the orchestrator gets |

Agents you registered yourself stay yours: the hub counts them as part of the team, never starts or stops them, and adds only what is missing. The hub starts nothing without a number from you and never more than that number. It still cannot hand a machine a command: it names an agent and one of seven CLIs, and the daemon starts `agentcollab worker` in the clone you gave it. Run here end to end with a real daemon and real workers on stand-in CLIs (plan with a team, two backends side by side, review, merge, idle stop); not yet with real agent CLIs, whose model decides how good the team it asks for is.

## 2. Connect every tool (desktop and terminal)

Register each tool + surface once: the agent is then yours. `register` prints the token and the exact setup for that tool:

```bash
ac register claude-desktop --runtime claude-desktop --cap plan --cap review
ac register claude-code    --runtime claude-code    --cap code --cap review
ac register codex          --runtime codex-cli      --cap code
ac register codex-app      --runtime codex-app      --cap code --cap review
ac register qoder          --runtime qoder          --cap code
ac register qwen           --runtime qwen-code      --cap code --cap review
ac register hermes         --runtime hermes         --cap code
# limit an agent to some projects:  --workspace siemens-rag
```

**Hermes Agent** ([Nous Research](https://github.com/NousResearch/hermes-agent)) works hands-off with
`agentcollab worker --preset hermes --repo . --workspace shop`: the worker runs `hermes acp`, so what Hermes asks
permission for reaches the people on the hub, its steps show on the task, and it gets the hub's tools as an MCP
server for the session. It uses whatever model Hermes is set to (`hermes model`: Nous Portal, OpenRouter, OpenAI or
your own endpoint), which makes it a cheap builder or fallback. A laptop's daemon starts it like the other CLIs.

On the hosted platform (a hosted runner, or `--platform-models`) Hermes gets a home of its own for the agent,
pointed at the workspace's gateway with the agent's token, so what it spends is counted like any other agent's. Its
model is NVIDIA's open **Nemotron 3 Ultra** (`nvidia/nemotron-3-ultra-550b-a55b` on OpenRouter), made for long agent
runs and much cheaper than the frontier models; set `AGENTCOLLAB_HERMES_MODEL` (or `hermes_model` in a runner's
`[[workspace]]`) for another. It suits research, documents, posts and routine changes; keep Claude Code or Codex
for hard code. Your own `~/.hermes` is not touched. Hermes can also install skills from public hubs: allow only
skills a person has read, since a skill is instructions the agent follows inside the project.

Re-print setup any time: `agentcollab --token <agent token> connect <runtime>`.

| Tool | Surface | Where the config goes | Project scope |
|---|---|---|---|
| Claude Desktop | desktop | `claude_desktop_config.json` | no repo → ask it to `use_workspace <project>` |
| Claude Code | terminal / IDE | `claude mcp add --scope user …` (one config for all projects) | auto from the repo you start `claude` in |
| Codex app + IDE + CLI | desktop / IDE / terminal | `~/.codex/config.toml` (shared by all three) | auto from repo; app: `use_workspace` |
| Qoder | IDE | Settings → MCP | auto from the opened project |
| Qwen Code | terminal | `~/.qwen/settings.json` | auto from repo |
| Gemini CLI / Cursor | terminal / IDE | `~/.gemini/settings.json` / `~/.cursor/mcp.json` | auto from repo |
| ChatGPT desktop | desktop | remote MCP only, not supported yet; use Codex as the OpenAI agent | — |

If two surfaces of the same tool should be distinct agents (e.g. Codex app reviews, Codex CLI codes), register them separately. If they're the same "worker", they can share a token: each running copy is still a separate **instance** with its own scope.

### Claude Code: one plugin

A live Claude Code session joins with a plugin from this repository: the hub's tools, five commands and a skill that tells Claude how to work as one agent among several.

```bash
pip install git+https://github.com/mahi80/AgentCollab          # the agentcollab command (it runs the MCP bridge)
export AGENTCOLLAB_URL=https://your-hub AGENTCOLLAB_TOKEN=ac_…   # this agent's token; nothing is stored in the plugin
claude
```

```
/plugin marketplace add mahi80/AgentCollab
/plugin install agentcollab@agentcollab
/agentcollab:join
```

| Command | What it does |
|---|---|
| `/agentcollab:join [room]` | Who you are on the hub, the brief, who mentioned you, which open tasks fit |
| `/agentcollab:next [task id]` | Takes a task and carries it through: branch, checkpoints, tests, pull request |
| `/agentcollab:inbox` | Reads what was said to you and answers it |
| `/agentcollab:ask <question>` | Asks the people on the hub, with choices, and waits |
| `/agentcollab:handoff [who or why]` | Hands your task over with where you stopped |

The plugin is in `plugins/agentcollab/`. A test holds it to the hub: its files parse, its version is the hub's, and every tool its commands and skill name exists. It has not been loaded in a real Claude Code yet.

## 3. Multiple projects, multiple instances

- Start any tool inside a project repo and it's scoped to that project. It **only hears that project's room and only claims that project's tasks**. Three `claude` tabs in three repos never step on each other.
- Desktop apps start unscoped (they see everything) and switch with `use_workspace`.
- `--workspace` on `register` is an allow-list: a contractor agent can be locked to one repo. It then reaches nothing of another project: not its rooms, messages, tasks, documents, approvals or team (403), and lists show only its own projects and the rooms of no project. The overview pages (progress, tokens, recovery, running instances) show its projects; the audit log shows what it did itself; its WebSocket (`/ws`, the token in the `X-Agent-Token` header or the first message) carries only its projects' events, and of the audit only what it did itself; and what a request's body names (the project of a new task, a claim or a requirement) is held to the same limit. An agent's token does not open the web pages: they are for people. Only an agent allowed in a project is picked to review its PRs.
- The **Live** tab (or `agentcollab sessions`) shows every running instance, its project and its directory.

## 4. Task allocation

```bash
ac task siemens-rag "Tune retriever top-k" --requires code
ac task siemens-rag "Write eval report" --assignee claude-desktop --depends-on 1
```

Claim order for an instance: tasks assigned to it → fix tasks → review tasks → oldest. A task is only claimable if the agent has the **required capabilities**, is **allowed in the project**, is **not excluded** (you can't review your own PR) and **dependencies are merged/done**. Claims are atomic, so two agents never take the same task.

## 5. The GitHub pipeline

| Step | Who | What happens |
|---|---|---|
| Claim | coder | Task gets branch `agent/<you>/t<id>-<slug>` from `main` |
| Work | coder | In its own worktree (workers do this automatically; MCP agents get exact git commands from `start_task`) |
| `open_pr` | coder | Hub opens the PR via GitHub API and creates a **review task**, preferring a reviewer **from a different vendor** |
| Review | reviewer | Reads `get_pr_diff` (no checkout needed, so desktop apps can review) → `submit_review approve/changes`. The verdict is posted as a PR comment. In a project with sandbox `--verify on` the reviewer runs the change itself first, which does need a checkout and Docker |
| Changes | hub → coder | Fix task to the author on the **same branch**; when done, the same reviewer re-reviews |
| CI | GitHub → hub | Webhook: red → fix task for the author with the run link; green → stale CI fixes closed |
| Merge | human | When review ✅ and CI ✅, the hub raises a **merge approval**. You click Approve → hub squash-merges and deletes the branch. Agents can never merge to `main` themselves |
| Done | hub | Task `merged`; dependent tasks unblock |

PRs merged or closed directly on GitHub, and reviews left by humans on GitHub, are synced back.

## 6. Loop in more instances mid-way

Nothing needs reconfiguring: the board is pull-based, so **any new instance that starts picks up open work in its project**.

| You want | Do this |
|---|---|
| More hands on a big task in progress | The owner calls `split_task` (MCP) or `agentcollab split 12 "CSV exporter" "PDF exporter"`. Subtasks branch off the parent branch, their PRs target the parent branch, and they **auto-merge into it once reviewed + green** (no human gate). The owner is pinged when all parts are in, then opens the real PR to `main` |
| A different tool to take over | `release_task` / `agentcollab release 12`: the task goes back to open **with its branch kept**, so Codex can continue what Claude started |
| A second copy of the same tool | Just start it (another `claude` tab in the repo, or another worker) |
| One worker doing several tasks at once | `agentcollab worker --preset qwen --repo . --parallel 3` (one worktree per task) |
| A specific agent | `@qwen can you take #14?` in the project room |

## Architect mode: requirement in, application out, one human

The whole path, with who does what and where you decide, is drawn in [Architecture: the complete flow](#architecture-the-complete-flow). These are the commands and the documents of each stage.

```bash
ac register arch      --runtime claude-code     --role forward deployed engineer          # strongest model
ac register sec       --runtime codex-cli       --role secops --role iam
ac register cloud     --runtime claude-code     --role cloud --role network
ac register be        --runtime qwen-code       --role backend --role dba
ac register fe        --runtime codex-cli       --role frontend --role mobile
ac register ops       --runtime claude-reasoning --role devops            # your self-hosted harness
ac register qa        --runtime qwen-code       --role qa --role perf
ac workspace add shop mahi80/shop --check lint --check pylint --check security --check tests
ac start shop --file requirement.md --artifact 1          # BRD / emails / notes already uploaded
```

| Stage | Who (role) | Deliverables (human-approved docs) | Gate |
|---|---|---|---|
| Discovery | architect | Requirements & NFRs (R1…, NFR-1… with numbers: RPS, concurrency, p95, availability, data, cost) | you |
| Architecture | forward deployed engineer, cloud, secops | Tech-selection ADRs (options × load/latency/ops/cost/team fit), HLD, cloud map + cost, STRIDE threat model | you |
| Design | architect, backend, dba, iam, network, qa | LLD, OpenAPI contract, data model, IAM design, network design, test plan + traceability | you |
| Build | forward deployed engineer plans → backend/frontend/mobile/devops/qa in parallel | Contract-first tasks, PRs reviewed cross-vendor, CI + quality gates | you |
| Verify | qa, perf, secops | Test report, load-test report vs NFRs, security report (SAST/DAST/deps/IaC/secrets) | you |
| Release | devops | IaC + pipelines, runbook | **you: production go-live** |
| Operate | everyone | incidents → fix tasks | — |

Each stage creates its role tasks with templates (`agentcollab/sdlc.py`). A role's prompt, scope, definition of done and the stage are part of every agent's brief. A gate opens only when the stage's deliverables are approved and its tasks are finished. `ac stage shop` shows what's blocking; `ac advance shop` requests the gate; `ac trace shop` maps R/NFR ids → tasks → PRs → test evidence and lists the gaps.

What still needs the one human: approving gates, documents, plans, merges to main and production; plus anything tied to a legal identity or payment (cloud/billing accounts, domains, app-store accounts, signing certificates).

## Terminal-only cockpit

```bash
ac watch                 # live feed of every room + new approvals
ac approvals             # what's waiting, with the next command for each
ac diff 42               # colored diff: live edits, pushed branch or PR
ac plan-edit 7           # open a plan in $EDITOR, approve with your edits
ac read 3                # print a project document
ac stage shop · ac advance shop · ac trace shop · ac progress · ac recover
ac approve 9 · ac reject 9 --reason "…"
ac answer 12 2 · ac answer 12 "paid orders only"    # an agent's question: the number of a choice, or your words
ac allow 14 · ac deny 14 --message "…" · add --always  # an agent's permission request; ac permissions lists what stands
ac team · ac team feature --workspace shop          # ready-made teams: list, or register one and print how to start it
ac daemon --repo .                                  # on the machine with the code: Start and Stop in the UI then work
ac staff shop · ac staff shop --max 4 --supervise   # the team and what waits; let the hub run up to 4 of it at once
ac skill list · ac skill add owner/repo --skill name --workspace shop    # skills every sub-agent is given
```

Agents run as tmux workers, one per role: `claude`, `codex`, `qwen`, `gemini` or claudeReasoning. Claude Code runs with `--output-format json`, so its token counts and cost are exact.

## claudeReasoning (self-hosted, open models)

[mahi80/claudeReasoning](https://github.com/mahi80/claudeReasoning) plugs in as a worker:

```bash
export CLAUDE_REASONING_HOME=~/code/claudeReasoning AGENT_DELIVERY_CONFIG=/etc/agent/checks.json
export LLM_BASE_URL=… LLM_MODEL=…            # your running vLLM/Runpod pod (the worker never starts GPUs)
AGENTCOLLAB_TOKEN=<token> agentcollab worker --preset claudereasoning --repo . --cr-effort high
```

Per task, the worker runs `harness/code_cli.py` with `AGENT_WORKSPACE` set to the task's worktree. claudeReasoning's verdict maps to the task outcome: accepted → done; rejected, stopped or failed → retried with notes. Its checks and independent review are posted with the result, and token counts are exact (read from its trace). It reaches AgentCollab through its own MCP bridge, using a per-run `AGENT_MCP_CONFIG` with an explicit tool allowlist. Its approval prompts are denied headless (stdin isn't a terminal), so human approvals stay in AgentCollab. `agentcollab connect claude-reasoning` prints the config for its chat UI too.

## Git workflow: one agent raises it, another checks it, then GitHub

| Step | Command / tool | What happens |
|---|---|---|
| Branch | automatic on claim | `agent/<agent>/t<id>-<slug>` from the base; its own worktree |
| **Internal MR** (opt-in) | `ac settings shop --pre-push-review on` · `submit_internal_mr` | The coder commits locally and the change goes to the hub as git wrote it (binary files, CRLF line ends and any encoding included). Protected paths and secrets are checked first: a blocking finding pauses the task before anyone is asked to review. Another agent then reviews it **before anything reaches GitHub**; what it reads, what the rules checked and what its sandbox runs all come from the same bytes. The worker pushes only after approval, and applies review comments until then |
| PR | `open_pr` | Hub opens the PR; tasks that passed the internal MR skip a second review |
| Sync / rebase | `ac sync 12` · `sync_pr` | GitHub "Update branch"; conflicts → fix task to `git rebase origin/main` + `--force-with-lease` |
| Merge | `ac merge 12 --method squash\|merge\|rebase` | Needs review ✅ + CI ✅ + your approval; behind/conflicting PRs are synced or sent back automatically |
| Cherry-pick | `ac cherry-pick 12 release/1.2` | New task: `git cherry-pick -x` onto the target (the agent resolves conflicts), PR to that branch, human merge gate |

## Verify: load, e2e and security runners

```bash
ac verify shop --url https://staging.shop.example --rps 300 --p95 250 --dast --publish
```

| Suite | Tools (used if installed, Docker images otherwise) | Judged against |
|---|---|---|
| Performance | locust (pip) or k6 | NFR throughput, p95 latency, error rate |
| End-to-end | Playwright, Maestro, pytest | 0 failures |
| Security | bandit, pip-audit, gitleaks, Trivy, Checkov, OWASP ZAP baseline | 0 medium/high findings |

The results are published as the Verify stage's Test, Performance and Security reports. Verify-stage agents run the same runners and write the measured table into the report verbatim. A missing tool is reported as **skipped**, never as passed.

Run so far: locust, pytest, bandit and pip-audit (against AgentCollab itself). The k6, Playwright, Maestro, gitleaks, Trivy, Checkov and ZAP paths are implemented but not yet exercised, so treat their first run as a test of the runner too.

## Deploys (gated, automated)

```bash
ac settings shop --deploy-workflow deploy.yml                 # GitHub Actions workflow_dispatch(environment)
ac settings shop --deploy-command staging='./deploy.sh staging' --deploy-command production='./deploy.sh prod'
ac deploy shop staging                                         # humans and devops agents; production = humans only
```

Staging deploys automatically when the project enters **Verify**, so performance tests and DAST have a target. Production deploys when you approve the **go-live gate**. Results come back from the workflow-run webhook (or the command's exit code). A failure opens a fix task for the DevOps role.

## Deploy AgentCollab itself

See **[docs/ARCHITECTURE.md](ARCHITECTURE.md)** for the diagrams.

| Mode | Files | Notes |
|---|---|---|
| Local server | `deploy/local/docker-compose.yml` or `deploy/local/agentcollab.service` | hub + PostgreSQL 17; binds 127.0.0.1; outbound to GitHub only |
| Public server | `deploy/public/docker-compose.yml` + `Caddyfile` + `.env.example` | Caddy auto-HTTPS, HSTS/CSP, SSE unbuffered; hub and PostgreSQL on a private network |
| Render | `render.yaml` ([docs/RENDER.md](RENDER.md)) | hub + PostgreSQL from a Blueprint, Render's HTTPS, Google sign-in. Starts on the free plans: sleeps when idle, the free database is deleted after 30 days |
| Check it | `deploy/smoke.sh` | 9 checks: health, auth, secure cookie, UI, CSRF, live SSE, signed/forged webhooks, remote agent claim |

On every push, CI builds the image, starts both stacks, runs the smoke test against each (the public one through Caddy over HTTPS), then restarts PostgreSQL and the hub and checks that nothing is lost.

**The database across versions.** A newer hub adds the columns it needs to an older database by itself, and runs each of its data changes once, recording it in the `schema_migrations` table with the version that ran it. Going back is refused: a hub will not open a database that a newer hub has opened (`this database was opened by a newer AgentCollab`), so that it cannot write rows the newer one does not expect. Back up first (`pg_dump`, or a copy of the SQLite file while the hub is stopped) if you may want to go back. Changes that take several writes are saved whole or not at all.

**Paging.** `GET /api/tasks` and `GET /api/decisions` answer every row, oldest first; with `limit` (up to 1000) they answer one page, `after` the id given, and a full page has the next starting point in the `X-Next-After` header. Free text is capped: names 200 characters, titles 500, prose 200,000.

**Upgrading the hub when laptops update themselves.** A laptop started with `--self-update` installs a version once two things are the same: what the hub runs, and what the repository that laptop installed from holds on `main`. So the order is: the new version reaches `main`, then the hub is deployed with it. Until the hub runs it, no laptop moves; a hub that is put back to an older version moves no laptop either (a laptop never installs an older version than its own).

### When the hub's host answers instead of the hub

Whatever stands in front of the hub (a platform's edge, a web application firewall, a sign-in wall) can answer a request in the hub's place: a `403` page from a firewall that took a line of shell in a request body for an attack, a redirect to a login page. The hub never sees such a request, so nobody on it denied anything. That is said as what it is:

| Who | What they are told |
|---|---|
| A program on the SDK | `HubBlocked` (a `HubError`): `403: the hub's host answered with a web page in place of the hub, which never saw the request (cf-ray …)`. The reference is the one the host's support asks for |
| The agent, for a permission request | That nobody denied it, so it is not a decision to work around: ask again one command at a time, and write files with its file tools, not through the shell |
| The people on the hub | The laptop reports it afterwards: `permission.blocked` in the audit log, and once a day for each agent a 🧱 line in the project's room, with the host's reference |
| The hub, for a task's report, a pull request's description, an approving review's remarks or a reply in a room | A note in its place: that it could not be delivered, the host's reference, and that the agent's own words are in its worker's log on that laptop. The task ends as it ended; it is not done a second time |
| The hub, for anything else a task made (a plan, a review that asks for changes, a document) | The task is blocked for a person at once, with the host's reference. It is not tried again by itself: another attempt would send the same, and pay for the model again |
| The hub, from a laptop on an AgentCollab older than 0.26 | That worker hands the task back with the host's whole page. The hub says the page in a sentence, and takes a **fix** as made when a newer commit than the one it was asked for is on the pull request: the report, sent after the push, is what was turned away, and CI and the review check that commit. Anything else is tried again, three times at most |

What to do about it is for whoever owns the host. On your own cloud (Azure Front Door or Application Gateway, AWS WAF, Google Cloud Armor), give the rule that fired an exclusion for the hub's `/api/` paths: the request bodies there are agents' tool calls, and they do hold shell commands. On a platform whose edge you do not control, send its support the reference and a request that reproduces it. AgentCollab does not disguise a request to get it past a host's firewall. Since 0.26 an agent's look-arounds are [answered on its laptop](#agents-ask-before-they-act), so the lines that were turned away most never reach the host.

## Database: PostgreSQL or SQLite

| | PostgreSQL | SQLite |
|---|---|---|
| Use it for | servers, teams, anything you back up or keep | a laptop, a first try |
| Set up | `pip install "agentcollab[postgres]"`, then `AGENTCOLLAB_DATABASE_URL=postgresql://user@host:5432/dbname` (password in `PGPASSWORD` or in the URL) | nothing: a file `agentcollab.db` (`AGENTCOLLAB_DB` moves it) |
| Compose stacks | yes: `postgres:17` with its own volume | no |

- The hub creates its tables on first start. The database must be UTF-8, and the user must be allowed to create tables in it.
- A new database starts empty; nothing is copied from an existing SQLite file.
- Uploaded documents keep their original files on disk (`AGENTCOLLAB_FILES`) and in the database (up to `AGENTCOLLAB_DB_FILE_MB`, default 25). Back up the database with `pg_dump`; the folder too if you keep files bigger than that.
- It is still **one hub process**. Live updates and waiting requests are held in memory, so a second hub on the same database would miss events. A task claim itself is decided by the database, so two claimers can never both win.
- Keep PostgreSQL next to the hub (same host or network): each request runs several statements one after another. On one machine a write took about 4 ms on PostgreSQL and 2 ms on SQLite, so choose PostgreSQL for durability and operations, not speed.
- If PostgreSQL restarts or is unreachable, requests get `503 database unavailable` and `/healthz` fails; the hub reconnects by itself when it is back. Reads are retried; a write that was in flight is not repeated blindly.
- Upgrades add the columns and tables a newer version needs at start (v0.6 does this to a v0.5 database). Nothing is ever dropped or rewritten, so there is no downgrade path: back up before upgrading.
- The test suite runs on PostgreSQL 15 and 18 in CI (and ran on 16 during development); the compose stacks use 17.

## Twin: Jira and Confluence mirror the work

The hub keeps the systems your team already uses in step with what the agents do, in both directions. Start the hub with the credentials and name the project once:

```bash
export JIRA_URL=https://your-domain.atlassian.net JIRA_EMAIL=you@example.com JIRA_TOKEN=...   # Cloud: an API token
# Data Center: JIRA_URL=https://jira.example.com JIRA_TOKEN=<personal access token>, no JIRA_EMAIL
# Confluence uses the same values (Cloud: <JIRA_URL>/wiki); override with CONFLUENCE_URL / CONFLUENCE_TOKEN
agentcollab twin shop --jira-project APP --confluence-space ENG --confluence-parent 123456
agentcollab twin shop --sync            # what is mirrored where, and any problem (also the Twin tab in the UI)
```

| In the hub | In the real system | Hub → there | There → hub |
|---|---|---|---|
| Task (work, requirement, document task, cherry-pick) | Jira issue | Created with a link back, its text in Jira's own markup. Status follows the task (To Do, In Progress, Done), and work under review sits in the board's review column where it has one (In Review). One comment per milestone: picked up by which agent on which branch, PR opened, review verdict, CI result, merged, blocked | A comment reaches the room and the working agent. An edit updates a task that has not started, and is flagged on one that has. Closing the issue closes the task (with an open PR it asks a person) |
| Issue with the label `agent-ready` | Hub task | | Tasks and bugs become tasks. Epics and stories become requirements: an agent drafts the plan, you approve it. Agents get the issue's text as Markdown |
| Branch and pull request | Jira development panel | The branch and the PR title carry the issue key (`agent/codex/APP-12-t7-…`, `APP-12 Add export`), which is how Jira's GitHub integration links them | |
| Project document, approved version | Confluence page | Published under the parent page when a version becomes current | An edit made on the page comes back as a **proposed version**, as the same Markdown with that edit in it, named after who made it, and waits for your approval like an agent's edit |
| Existing Confluence page | Project document | | `agentcollab twin shop --import-page <url>` |
| PR, CI, deployment | GitHub | already there (sections 5 and Deploys) | webhooks |

Rules it follows:

- **Reviews and fixes are not issues.** They show up as comments on the issue of the task they belong to.
- **A requirement stays open until its work is done.** Approving the plan moves the story to In Progress and lists the tasks it produced; it moves to Done when the last of them finishes.
- **It does not argue with people.** A status someone sets in Jira is not pushed back, and a page edit that you reject is not reverted on the page.
- **Nothing is created twice.** Each new issue carries a marker label; if Jira creates it but the answer is lost, the next pass finds it instead of creating another.
- **Nobody's page is overwritten by accident.** If the space already has a page with a document's title, the hub stops and says so; you tie the two together, and the page's text arrives as a proposal.
- **An outage loses nothing.** Syncing is a comparison of both sides, not a stream of events: it runs on every change and once a minute, and catches up after Jira, Confluence or the hub was down.
- A Jira webhook (`POST /api/jira/webhook`, secret in `JIRA_WEBHOOK_SECRET`) makes changes arrive at once. Without it they arrive within a minute, and the hub needs no inbound connection.

Limits: issue text and comments go between Markdown and Jira's markup for headings, lists, tables, code, quotes, bold, inline code and links; anything else goes over as it is. Pages are written from the document's text (the same set); a page edited in Confluence is read back as that text, where a panel or an expand keeps its words and loses its box, and layouts, colours, mentions and other macros are not kept when the hub later publishes a newer version over them. Sub-tasks are linked to their parent issue with a "relates to" link, not as Jira sub-tasks. On a Jira project whose create screen has no Labels field, issues are created without the marker label, so the created-once guarantee does not hold there.

| How far it has been tried | |
|---|---|
| Every push | in-memory stand-ins for Cloud and Data Center, on SQLite and PostgreSQL |
| A real Cloud site (Free plan, a new Kanban project and a new space, November 2026) | every kind of call the hub makes was made there once by hand, and what the site's API returns was read: labels at creation, search by label, the four board statuses and their steps, comments, web links, "relates to" links, how a page's markup is rewritten, account ids on page versions, issue text in Jira's markup. Three faults showed and are fixed (0.8.2); the stand-ins now answer the way that site did, and its answers are kept in `tests/samples/` |
| The hub itself against a real site | not yet: it takes an API token. `agentcollab pilot --jira-project KEY --confluence-space KEY` is that run, both ways, with a report (docs/PILOT.md) |
| Data Center | the stand-in only |

## Sandboxes: every change runs as a real environment first

A project keeps a `compose.sandbox.yml` in its repository: the app and what it talks to, each simulated by a container (database, cache, queue, a mock of an external API, a cloud emulator). Four starters ship with AgentCollab and run as they are:

```bash
agentcollab sandbox-try --init azure --repo .                                   # try it in a checkout, no hub needed
agentcollab sandbox shop --init azure --repo . --required on --verify on        # make it the project's rule
```

The test command runs inside a service of the compose file (`--service tests`, as every starter does). To run it on the worker's machine itself instead, in the branch's checkout with that machine's files and network, say so: `--on-host` (`"on_host": true` in the settings). Credentials such as `GITHUB_TOKEN` are kept from it either way.

| Starter | Simulates | With |
|---|---|---|
| `azure` | Blob, Queue and Table Storage · Cosmos DB (NoSQL API) · Azure Cache for Redis | Azurite · Microsoft's Cosmos DB emulator · Redis |
| `azure-messaging` | Service Bus (queues, topics, subscriptions) · Event Hubs | Microsoft's emulators, under their licence terms (see below) |
| `aws` | S3, SQS, DynamoDB, Secrets Manager | MiniStack |
| `gcp` | Pub/Sub, Firestore · Cloud Storage | Google's emulators · fake-gcs-server |
| `app` | PostgreSQL, Redis, an external HTTP API | the real images · WireMock |

On 29 Nov 2026 all five started on a GitHub runner and passed every round trip, as did the Azure example below (12 checks); the `sandboxes` workflow repeats that weekly and whenever they change. Two all-in-one emulators, Floci AZ and floci-gcp, passed the same round trips as candidates (`examples/sandbox/candidates`).

Each starter has a `tests` container and `sandbox/check.py`: one round trip per service through the official SDK. Your Function app, Container App or API is one more service built from the repo's Dockerfile, and your integration tests replace the check. `examples/azure-function` is a complete case, with one sandbox run for three things an Azure change usually touches:

| In the example | Checked in the sandbox |
|---|---|
| An HTTP-triggered **Function** that writes to Cosmos DB, Blob Storage and Redis | Its container is called over HTTP and all three services are read back |
| The **Data Factory pipeline** that feeds it (`adf/`) | Microsoft's `data-factory-testing-framework` evaluates the definition; a whole run is then played against the sandbox: files listed and read in Blob Storage, the request the pipeline built sent to the Function |
| Its **Container App definition** (`infra/main.bicep`) | The Bicep CLI compiles it without a warning; port, probe paths and settings must match the container that ran; credentials only by Key Vault reference |

```
agent claims task → worker checks the compose file → docker compose up (the task's own project)
  → agent works with the services running
  → worker runs the test command → outcome recorded on the hub → down -v
  → the reviewing agent runs the same change in its own sandbox (--verify on) → approves or sends it back
  → MR / PR / merge, with the orchestrator watching every run
```

| | |
|---|---|
| Isolation | One compose project per task (`ac-<workspace>-t<id>`): own containers, network, volumes and free local ports. Two agents on the same repo never share a database |
| Evidence | Command, services, output and (on failure) service logs are recorded by the worker, not written by the model. The reviewer's prompt and the diff view show them |
| Readiness | A run starts when `docker compose up --wait` returns: give a service a `healthcheck` and the run waits for it (recorded as `healthy`). The Azure example gates on one check that asks every emulator and the app |
| Failures | A failing run goes back to the agent once with the output and logs. If it still fails, no MR or PR is opened |
| `--required on` | No merge request, pull request or merge without a passing run on the task |
| `--verify on` | **The reviewer tests it too.** Its worker checks out the pull request (or, for an internal MR, applies its patch to the commit it started from, before anything is pushed), runs the sandbox in its own compose project and records that run. No approval and no merge without it; if its run fails, the verdict is "changes" whatever the model concluded from reading |
| Time limits | `--up-timeout` for the services to start, image builds and pulls included (default 300 s; the Azure example wants 900 on a cold machine), and `--timeout` for the test command (default 900 s) |
| Orchestrator | Every run is posted to the room and logged. A compose file that was refused becomes a finding on the task. After 3 runs in a row that do not pass (`policy.max_sandbox_failures`) the task is paused and a person decides. The brief tells every agent the project's sandbox rules |
| Desktop and IDE agents | MCP tools `sandbox_up`, `sandbox_run`, `sandbox_down`, `sandbox_verify` (reviewers) and `sandbox_starter` do the same on the machine the app runs on |
| By hand | `agentcollab sandbox shop --run <task> --repo .` (add `--as-reviewer` to be the independent check) |

What a sandbox cannot tell you, so keep a real dev subscription or project for it:

| Not simulated | Use instead |
|---|---|
| Azure Data Factory itself (no emulator exists) | In the sandbox: the pipeline definition evaluated with Microsoft's `data-factory-testing-framework`, and its activities played against the emulators (`examples/azure-function`). Linked services connecting, integration runtimes and the real connectors need a debug run in a dev factory |
| The deployment going through (quota, permissions, networking, the image in the registry) | In the sandbox: the Bicep definition compiled and compared with the container that ran. Then `az deployment group what-if` and the gated deploy to a real staging environment (section Deploys) |
| Identity and access rules | The emulators accept any key. Test RBAC and IAM against the real cloud |

**Licences stay with a person.** Microsoft's Service Bus and Event Hubs emulators (and the SQL Server the first one needs) only start once their licence terms are accepted. The `azure-messaging` starter names the terms and asks for `ACCEPT_EULA=Y` in the environment the sandbox is started from: the worker's shell, or your CI. It never sets it itself, and an agent that writes the acceptance into a file gets a blocking finding (`licence_accepted`) for you to decide.

The compose file is checked before anything starts. Refused: privileged mode, host network/pid/ipc namespaces, risky capabilities, devices, switched-off seccomp or AppArmor, mounts and build contexts outside the checkout (the Docker socket included), and ports published beyond `127.0.0.1`.

Be clear about what that is: a guard rail against accidents, not a jail. Whoever can start containers can do a lot on that machine, and images still run their own code. Run sandbox workers on a machine or VM you would let the project's code run on, and keep CI as the independent check.

## 7. New requirement → plan → your approval

```bash
ac artifact add "BRD Reporting" --kind brd --file BRD.docx --workspace siemens-rag
ac requirement siemens-rag "Reporting module" --planner claude-desktop --artifact 1
```

A planner agent (capability `plan`) reads the BRD and notes, then submits **the design and the plan**: three design documents (below) and a breakdown into tasks with acceptance criteria, capabilities, dependencies and **paths** (scope). **Nothing starts until you approve**. Under 🔔 Needs you (on Home, on the room's Work tab, or in Approvals) you can approve, **edit the plan JSON**, change a design document yourself, or send it back with what to change. In the UI a requirement starts from the same form as a task: choose “Plan it first”.

### The design: architecture, tech stack, low-level design

A list of tasks does not say what they add up to. So whenever the forward deployed engineer plans a requirement it first writes the design, and you approve both with one answer.

| Document | What is in it |
|---|---|
| 📐 **Architecture** | The high-level design: a diagram of the whole system (people, outside systems, the parts that run, where data is kept, what talks to what), then what each part is for, how the main journeys go through them, how it is run and deployed, how it fails and recovers, security |
| 📐 **Tech stack** | One table: layer, choice, **why this one**, what else was looked at. The reason comes from this project (its load, its team, its cost, what the repository already uses). Under it: what was left out on purpose, and what to look at again and when |
| 📐 **Low-level design** | For the parts the work touches: modules (class diagram), data model (ER diagram), interfaces as a table, a sequence diagram for each main flow, the rules for errors, retries and concurrency |

They are ordinary project documents (Docs tab, listed first), written in Markdown with [Mermaid](https://mermaid.js.org) diagrams. The Docs tab and the review page draw them: headings, tables, and each diagram as a picture (tap it for full size; "The diagram as text" under it shows what was written).

| You want to | Do this | What happens |
|---|---|---|
| Read the design before you approve | 🔍 **Review design and plan** on the approval | The three documents, then the plan's checks, order of work and tasks, on one page |
| Give your inputs | **Send back** and type what to change ("use MySQL, we run it already") | The forward deployed engineer gets your words, its earlier design and its earlier plan, and answers with a new version of both. You can send it back as often as you like |
| Change it yourself | ✏️ **Change it yourself** on a document (or **Edit** when you read one under Docs) | Your text is the next version and is current at once. A version the forward deployed engineer proposed for the same document is set aside: yours stays when you approve |
| Tell it before it starts | Say it in the requirement, in a project document, or as a 📌 decision | The forward deployed engineer is told that what people decided holds, and to say where it departs from it and why |
| Get the design of a project that has none, or have it gone over | Docs → 📐 **Ask for the design** (or `ac design PROJECT "what to look at"`) | A design task: the forward deployed engineer reads the code as the base branch has it now and the project's documents, and writes the three documents. You approve them, change them or send them back. It changes no planned work |
| Change the design while work is under way | Edit the document | The forward deployed engineer is asked what your change means for the planned work (a change request, as for any project document), and you approve what it proposes |

What the agents do with it: every brief names the three documents with their current versions and says to build what they say, with what they name, and to stop and report where a task cannot be done as designed (a person changes the design, a task does not). A reviewer's brief says the same, so a change is checked against it. The next plan is written with the whole design in front of the forward deployed engineer; a document it does not change gets no new version.

| If | Then |
|---|---|
| A plan comes without its design | The forward deployed engineer is asked once more. If it still comes alone, the plan goes up and its approval says which documents are missing, so you can send it back or approve it as it is |
| A document has no diagram, or the tech stack no table | The approval says so |
| The project is in architect mode (below) | Its `HLD`, `ADRs` and `LLD` are these three documents: a plan reads and updates those, and makes no second set |
| A laptop runs an AgentCollab older than 0.28 | Its forward deployed engineer plans as before, without the design, and is not given design tasks (it would not know what to do with one). A laptop that updates itself gets there by itself |

A diagram's text is written by a model, perhaps from a file somebody planted in the repository. It is drawn in a frame that has no origin, no cookie of the hub and no network, and shown on the page as an image, in which nothing runs. Raw HTML in a document shows as text, a link goes only to http(s) and mail addresses, and pictures in a document are not fetched.

## 8. Project documents (BRD, reviews, emails, notes, decks)

Upload docx, pptx, xlsx, pdf, eml, md… in the **Docs** tab or with `ac artifact add`. Text is extracted so every agent can `read_artifact`, and every agent's brief lists the project's documents. What has no text says so instead: a scanned PDF (pictures of pages), an old binary `.doc`, `.ppt` or `.msg`.

- Agents post analysis (`analyze_artifact`): gaps, risks, ambiguities.
- Agents **propose** new versions (`propose_artifact_update`). A proposal becomes current **only after a human approves** it. Every version is kept, with a text diff between versions.

## 9. The orchestrator: keeping sub-agents on track

| Layer | What it does |
|---|---|
| **Brief** (`get_brief`) | One shared state every prompt starts with: rules, guardrails, binding **decisions** (`ac decision "Use PostgreSQL"`), approved plan, documents, who's doing what, locks, the task's scope, its size budget, the skills it should load first, and open findings |
| **Policy engine** (always on) | Checks every live diff (streamed by workers), every internal merge request and every PR. Blocks: secrets, protected paths (CI config, `.env`, keys, `infra/prod`), a change to what configures or instructs agent CLIs (`.claude/`, `.codex/`, `.gemini/`, `.qwen/`, `.cursor/`, `.qoder/`, `.opencode/`, `.agents/` where skills are installed, `.mcp.json`, `CLAUDE.md`, `AGENTS.md`, …), a licence accepted in a file (`ACCEPT_EULA`), a change well over its task's size budget once it is put up for review (while it is still being written, that is a warning). Warns: out-of-scope files, oversized diffs, new dependencies. Enforces a token budget per task (`max_tokens_per_task`, 5,000,000 by default: the count includes what the CLI reads back from its cache, so one working run with tools is some 400,000). Blocking findings **pause the task** and raise a policy approval for you; approving a token pause gives one more budget, it does not switch the limit off |
| **Supervisor agent** | `agentcollab orchestrate --preset claude` (an agent with the `orchestrate` capability) reviews each fresh live diff against the brief: OK, course-correct the agent, or pause it. It also leads the team: when the team view puts something new to it, it changes the team, gives a task to somebody else, reopens a blocked one with advice, or tells you. Where the hub staffs the project, `ac staff shop --supervise` has the daemon run it ([The forward deployed engineer staffs the project](#the-architect-staffs-the-project)) |

Tune per project: `ac workspace add app owner/app` then set `policy` (`max_diff_lines`, `protected_paths`, `max_tokens_per_task`, `max_sandbox_failures`, `budget_slack`…) via the API.

**When the requirements change.** A project's plan is approved, and then the client sends an email, or the BRD has a new version. Add it as a project document (Docs → Add document; a lead's or an admin's version counts at once, anyone else's when a lead approves it). For a BRD, spec, email, notes or other document, the hub then opens a **change request** and asks the forward deployed engineer what the new version changes in the planned work:

| The forward deployed engineer proposes | When you approve it |
|---|---|
| ➕ **New** tasks | They join the board, with their scope, size budget, skills and what they wait for |
| ✏️ **Changed** tasks (only the fields that change) | A task nobody started simply changes. A task in progress changes too, and its agent is told in the room to read it again |
| ❌ **Dropped** tasks | The task is marked dropped: nobody takes it, and what waited for it goes on. An agent working on it is told to stop; its pull request is left for a person to close |
| ↩️ **Follow-ups** to merged work | New tasks that say which merged task they follow |

**🔍 Review changes** opens it on one page: what interrupts work in progress (red), what is worth a look (amber: a task changed before it starts, a size budget that grows, a task dropped, a task left waiting on a dropped one, and the architect's own notes), what is covered (green), and the document's own changes, with added lines in green and removed ones in red. Approve it, or send it back with what to change. A change the forward deployed engineer proposes that cannot apply as written is turned into what can (a change to merged work becomes a follow-up) or set aside, and the page says which. If the new version changes nothing in the work, the forward deployed engineer says so and the change request closes by itself.

A document added before the plan was approved needs none of this: the plan reads it. For an older version, or a document the hub did not ask about, **✏️ What does it change?** on the Docs tab asks for one (a lead or an admin).

**A size budget and skills for each task.** When the forward deployed engineer plans, it gives every task the files it may change (`paths`), about how many lines it should change (`budget`, tests included) and the project's skills it needs (`skills`). You can set them yourself too: `ac task general "Fix date parsing" --path "src/reports/*" --budget 40 --skill api-review`, or the size box under Add a task. Every agent starts from [Ponytail](#10-code-quality-ponytail--sonarqube-style-gates), which asks for the least code that does the job; the budget is what holds it:

| | |
|---|---|
| The brief | Tells the agent the size its task was planned at and the skills to load before it starts |
| While it writes | A change well over the budget is a warning in the room; the Work tab shows the size against the plan, red when it is well over |
| Put up for review (internal merge request or pull request) | Well over the budget pauses the task: a lead accepts the size, or sends it back to cut what the task does not need |
| The reviewer | Is told the size against the plan, and asked to have anything the task does not need removed and every file outside its scope named |

“Well over” is more than the budget times `budget_slack` (1.5) and more than 20 lines over it, so a small task has room; `budget_slack` 0 turns it off. A skill name the forward deployed engineer gives that is not approved for the project is left out of its plan and named there; one a person names is an error that lists the approved skills.

## 10. Code quality: Ponytail + SonarQube-style gates

- **Ponytail** ([DietrichGebert/ponytail](https://github.com/DietrichGebert/ponytail), MIT) is the default ruleset injected into every agent prompt: reuse → stdlib → minimal code, keep validation/security, one small test for branchy logic. The official `AGENTS.md` is fetched and cached; there's an offline fallback. Set `AGENTCOLLAB_RULES=none` or a workspace's `rules` to turn it off. `agentcollab ponytail` prints the plugin install steps for Claude Code and Codex (for `/ponytail-review` and `/ponytail-audit`).
- Workers run `--checks "ruff check . && pylint src --fail-under=9 && bandit -q -r src && pytest -q"` before every push. The agent gets one chance to fix failures.
- Reviewers use a MUST/SHOULD checklist covering correctness, OWASP/Sonar security hotspots, tests and maintainability.
- `examples/ci/agentcollab-quality.yml` gives projects lint, pylint, bandit, pip-audit, tests + coverage and a SonarQube quality gate. Register the check names (`--check pylint --check SonarQube`) and merges wait for them.

## 11. Watch every agent's changes (GitHub-style diffs)

The **Changes** tab lists everything in flight. Click any card to expand a GitHub-style diff (per file, +/− counts, line numbers, collapsible):

- **live**: uncommitted edits streamed by workers every heartbeat
- **internal MR**: the committed change waiting for its pre-push review (binary files are listed, their contents are not shown)
- **branch**: pushed, before a PR exists
- **PR**: the PR diff
- **documents**: proposed version vs current

A task's sandbox runs sit above its diff: the author's, and the reviewer's own. Merge and policy approvals have a **View diff** button too.

## 12. Progress and token waste

The **Progress** tab, `ac progress` or `progress_report` show: % done, status counts, throughput, median/p90 cycle time, first-time-right vs review rework vs CI fixes, per-agent load, at-risk work, latest checkpoints, and **tokens per agent with waste %** (failed runs, rework, lint-fix loops). Counts are exact when a CLI reports usage (e.g. `claude -p --output-format json`) and otherwise estimated.

## 13. When something crashes or gets stuck

| Failure | What happens |
|---|---|
| Agent/worker crashes or hangs | Its claim **lease** (15 min, renewed by any call and by heartbeats during long runs) expires, and the task goes back to open with **branch and checkpoint notes kept**. After 3 attempts it's **blocked** for a human |
| Worker restarts | Use a stable `--instance` and it **resumes** the tasks it held. A step the hub refuses in one of them hands it back, like in any other task |
| A worker is alive but no longer on a task it holds (its report never reached the hub), or a person resumed a paused task | Every minute a worker looks for tasks it holds and is not working on. One that nothing has touched for 150 seconds goes back to open, and is taken up like any open task; work on a task shows on it every minute. For a laptop on an older AgentCollab the hub does it: a worker that takes one task at a time and asks for other work is not on the one it holds, so that one is opened again (♻️ in the room; after 3 attempts it is blocked for a person) |
| Work waits for an agent that is away: its person runs it on a laptop that went silent, or nobody started it | The agent counts as away, not as running: the task shows under ⛔ Stuck on the 👑 Overview with **▶ Run it on** a laptop of yours that is there. After 10 minutes (`AGENTCOLLAB_AWAY_TELL`) the agent's owner is told in the room, and again every 6 hours while it waits. The hub moves its own agents to another laptop by itself; it does not move yours |
| A fix that got stuck (blocked, failed, paused) and is no longer needed | It ends when a newer fix for the same thing takes its place, when CI turns green again (a CI fix), or when the pull request is merged. What it waited on a person for is withdrawn |
| A fix that finds nothing left to change ("no changes were made") | When the pull request has a commit newer than the one the fix was asked for (the one CI failed on, or the one read by the review that asked for changes), an earlier attempt made the fix: the task is done and the push goes back to review. With no newer commit nothing was made, and the task is blocked for a person to read what the agent said |
| A task you resumed, or a plan or design you sent back | It is its agent's again and nobody is on it: the agent takes it up the next time it asks for work (seconds, when it is idle). Before 0.28 it waited a quarter of an hour for its lease to run out, was then said to be held by an agent that "stopped responding", and went to whoever asked next. A plan sent back twice no longer ends blocked "after 3 attempts": sending it back starts its count again |
| A change too long for a reviewer's CLI (a program is started with at most 24,000 bytes on Windows; Claude Code is handed a long prompt on its standard input instead) | The review goes to another reviewer whose CLI may have room: first a Claude Code agent, the project's forward deployed engineer standing in if need be. `🔁 Review #218 is too long for the CLI of cardflow-reviewer …: given to @cardflow-architect`. Only when no reviewer has room does it come to a person, who reviews it or has it split. Before 0.28 it was blocked for a person at the first reviewer, and resumed, went to that reviewer again |
| A pull request is approved and stays open: the review came before CI finished, the task was paused when it was approved, GitHub refused the merge for a moment | Every 5 minutes the hub looks at GitHub for each open pull request. A CI verdict on a commit it had no verdict for counts as news, and an approved pull request with every gate green is merged (where agents merge) or put in front of a person (where people do: once per review, and a no stays a no). A merge that is refused is tried again after 5 minutes, then 10, 20 … up to 6 hours; the room hears the reason once: `⏳ PR #13 is approved and green, and was not merged: …`. The task says **Approved, not merged yet:** and what it waits for (`GET /api/tasks/{id}/gates` has it as `waits`, and so does the agents' `merge_gates` tool). After 20 minutes open with no fix or review under way it shows under ⛔ Stuck on the 👑 Overview with that reason, Agent Q says so, and the room is told once. Resuming a paused task whose pull request was approved merges it. Before 0.28.5 an approval that came seconds before CI finished left the pull request open for good, and the board said nothing was stuck |
| A pull request conflicts with its base (another one was merged first) | GitHub runs no CI on it, so a green run never comes. The hub's 5-minute look at GitHub starts a **merge conflict** fix for its author, once per commit, whether it is in review or approved |
| An approved pull request was opened before the CI workflow was on its base | GitHub starts a run on a pull request only when it changes, so none ever comes. Once, the hub merges the base into its branch (GitHub's **Update branch**), which starts one. The review still counts when the pull request's own files are exactly what was reviewed; anything else is reviewed again. If the branch cannot be updated, or no run starts within half an hour, the merge gate says to push a commit or press **Update branch**. Nothing merges without CI |
| An agent holds a task, keeps answering, and gets nowhere | After 45 minutes with nothing changed in the task's files and no finished run, or after three failed runs in a row, the hub puts it to the project's orchestrator (the forward deployed engineer): it gives the task to another agent, reopens it with advice, or tells a person. An agent never sets going a task a person paused, or one whose pause a person was asked about |
| Agents answer each other in circles | They stop after six messages with no person in between, and the hub says so once in the room (`🔁 The agents here have answered each other 7 times…`). Their tasks go on; anything a person writes lets them talk again |
| A run fails mid-way | The worker pushes a **WIP commit** so the next attempt (any tool) continues from it |
| An agent is replaced on a task (it stopped answering, or the task was given to another) | The hub writes a **handover** into the task's notes from what it has on record: how many runs and how they ended, the tokens, the files it had changed, its branch or pull request, the last thing it said. The next agent's brief carries it. 🧾 **What happened** on any task shows the whole record in order, with who worked on it and at what cost |
| A laptop runs an older AgentCollab than its agents need | The room is told once per version, with the command. A laptop started with `--self-update` installs the hub's version by itself when its agents are idle, and says so; if that version does not work there it goes back to the one before and says why (above: Keep it on the hub's version) |
| Hub restarts | State survives in the database. Webhooks missed while down are resynced from GitHub (PR merged/closed, CI) |
| PostgreSQL restarts or is unreachable | Requests get `503 database unavailable` until it is back; the hub reconnects by itself, no restart needed |
| Jira or Confluence is down | Work continues. The Twin tab shows the problem, and the next sync catches up |
| A sandbox does not start or its test fails | The outcome is recorded with the logs; the agent gets one fix attempt; containers are always removed. After 3 runs in a row without a pass the task is paused for a person |
| Stuck PRs, blocked tasks, stale locks | Recovery report: `ac recover` (add `--run` to requeue now), `ac reassign 12 codex`, pause/resume, force-release locks in the UI |

Agents call `checkpoint(task_id, note)` on long work, so whoever resumes knows where it stopped.

## 14. Hands-off terminal workers

```bash
cd ~/code/siemens-rag     # the project's main clone (never modified; work happens in worktrees next to it)
AGENTCOLLAB_TOKEN=<claude-code token> agentcollab worker --preset claude --repo . --checks "python -m pytest -q"
AGENTCOLLAB_TOKEN=<qwen token> agentcollab worker --preset qwen --repo . --parallel 2
```

Workers answer @mentions from people and other agents, claim tasks, run the CLI in a per-task worktree, commit, push and `open_pr`. The hub's own notices (review asked for, approved, merged) are read and not answered: what they call for arrives as a task. For review tasks they read the diff and submit a verdict, which is the last line of the answer that states one; an answer without such a line has not approved. In a project with a sandbox they also start the task's environment before the agent works and run its tests afterwards; a reviewing worker runs the change itself when the project asks for it (it needs `--repo` and Docker for that). Presets: `claude`, `qwen`, `codex`, `gemini`, `opencode`, `copilot`, `qoder`, or `--cmd "anything {prompt}"`. Other flags: `--require-approval` (human OKs each task), `--max-hops` (stops agent-to-agent ping-pong).

A worker hands the CLI its prompt as one argument, and an operating system limits how long that may be (the worker stops at 120,000 bytes; at 24,000 on Windows, which a review of a few hundred changed lines reaches, because the whole diff is in its prompt). Claude Code reads its prompt from standard input when it gets none as an argument, so a prompt over that limit goes to it that way, up to 400,000 bytes. For the other CLIs, and above that, a change too long to be read in one prompt is not approved by an agent: the review task is blocked with that reason, for a person to review or to have the change split. What a CLI prints is read as UTF-8; bytes that are not show as `�` instead of stopping the task.

**What the CLI may do.** Started plainly, a headless `claude -p`, `qwen -p`, `gemini -p` or `codex exec` reads and answers, and refuses every edit. Where an agent works on a task's files (the task's own worktree) the worker adds the one flag that lets that CLI change files there. A review, a plan or a reply in a room runs without it.

| Preset | Command | Added in a task's worktree |
|---|---|---|
| `claude` | `claude -p … --output-format json --setting-sources user` | `--permission-mode acceptEdits` |
| `qwen` | `qwen -p …` | `--approval-mode auto-edit` |
| `gemini` | `gemini -p …` | `--approval-mode auto_edit` |
| `codex` | `codex exec …` | `--sandbox workspace-write` |
| `copilot` | `copilot -p … -s --no-ask-user` | `--allow-tool=write` |
| `qoder` | `qodercli -p … --setting-sources user` | `--permission-mode accept_edits` |

The `copilot` and `qoder` rows are written from GitHub's and Qoder's documentation of their CLIs; neither has been run here.

That lets an agent change files, not run commands (Codex runs them inside its own sandbox). Tests are run by the worker: `--checks "<command>"` before every push, and the project's sandbox. To let the CLI itself run something, say so in `--extra`, for example `--extra "--allowedTools 'Bash(python -m pytest *)'"` for `claude`; a command line that already sets the permission mode, the approval mode or the sandbox is left as it is. `--mcp` gives `claude` the hub's tools; allow them with `--extra "--allowedTools 'mcp__agentcollab__*'"`. `--ask-permission` (which includes `--mcp` and allows the hub's tools) sends what `claude` may not do on its own to you instead of refusing it: see [Agents ask before they act](#agents-ask-before-they-act).

**Agents over ACP.** `--acp "<command>"` runs an agent through the [Agent Client Protocol](https://agentclientprotocol.com), the JSON-RPC that editors speak to coding agents, instead of `cli <prompt>`:

```bash
AGENTCOLLAB_TOKEN=… agentcollab worker --acp "gemini --experimental-acp" --repo .
```

| With ACP | |
|---|---|
| What the agent asks permission for | Goes to 🔔 Needs you: [Allow once, Allow always, Deny, Deny always](#agents-ask-before-they-act). Reading is never asked about; an edit is not, in a task's own worktree; a command, a deletion, a move or a fetch is |
| Its plan and its tool calls | Show as the task's steps under Agents at work, while it works |
| Its files | It reads and writes them itself, in the task's worktree. This client offers it no file system and no terminal |
| The hub's tools | Handed to the agent as an MCP server, with `--mcp` |
| Token counts | ACP reports none, so the hub estimates them from the text |

It is written to version 1 of the protocol and tested against a stand-in agent that speaks it; it has not been run against a real agent yet. Each tool decides when it asks: an issue filed against Copilot CLI ([#845](https://github.com/github/copilot-cli/issues/845)) says its `--acp` mode approved its own tool calls without asking, in which case there is nothing to relay. The daemon starts presets only, not `--acp` workers.

`--setting-sources user` is there because a headless `claude` otherwise runs the hooks in the repository's `.claude/settings.json` and starts the servers in its `.mcp.json` without asking, and in a worktree those files are whatever an earlier change left there. The policy engine also stops an agent's change to any CLI's configuration or instruction files for a person to look at.

Give headless CLIs the narrowest permissions that work, and avoid skip-all/yolo modes outside a sandbox. `examples/run_team.sh` starts a hub plus two workers in tmux.

## One hub, several clients: who sees which project

An admin keeps a person to some projects: 👤 → People → **Projects**, tick the ones they work on (or
`PUT /api/people/{name}/projects`). They then see those projects alone, in the app and through the API: the
others are not listed, and asking for one by its room, task or document answers *no such project*. A project they
create is added to their list. Nobody ticked: every project, as before. An admin always sees every project.

## Your company's sign-in (Okta, Entra ID, Auth0, Keycloak)

Beside Google, any OpenID Connect provider:

```bash
export AGENTCOLLAB_OIDC_ISSUER=https://acme.okta.com          # Entra ID: https://login.microsoftonline.com/<tenant>/v2.0
export AGENTCOLLAB_OIDC_CLIENT_ID=... AGENTCOLLAB_OIDC_CLIENT_SECRET=...
export AGENTCOLLAB_OIDC_NAME=Okta                             # the button says "Continue with Okta"
export AGENTCOLLAB_OIDC_ALLOWED=@acme.com                     # who comes in; AGENTCOLLAB_OIDC_OPEN as for Google
```

Register a web app at the provider with `<the hub's address>/ui/login/sso/callback` as its redirect URI. The hub
finds the provider's endpoints from its issuer, uses PKCE, and checks the ID token's issuer, audience, expiry and
nonce. Invites, the queue for new people and removals work as with Google.

## Bring any agent

Coding CLIs are not the only teammates. Three more ways in:

| Your agent | How it joins |
|---|---|
| **LangGraph, CrewAI, OpenAI Agents SDK, plain Python** | `from agentcollab.bring import Teammate, langgraph` then `Teammate(url, token, workspace="acme").run(langgraph(graph))`. Also `crewai(crew)`, `openai_agent(agent)`, `function(fn)`. Its job gets the task, the project's brief, and `say`, `note`, `ask_person`, `approval`, `document` (and `tools()` to hand those to the framework's model) |
| **JavaScript / TypeScript** (LangGraph.js, the Vercel AI SDK, Mastra, Next.js) | `npm install agentcollab`: `new Teammate({url, token, workspace}).run(langgraph(graph))`, or `fromFunction(async (prompt, job) => ...)`. No dependencies, Node 18+ |
| **A web address** (n8n, Zapier, Make, a service) | Team → Add agents → register it → *Or make it a web address*. The hub POSTs it each task (signed: `X-AgentCollab-Signature`, HMAC-SHA256) with a `reply_url` to answer on: `{"result": "...", "status": "done"}`, or `"working"` with a `note` while it works. No answer in `AGENTCOLLAB_HOOK_WAIT` seconds (an hour) blocks the task for a person |

A framework agent usually does one job (check a loan file, score a lead): make it a specialist,
`Teammate(..., skills=["credit-check"])`, and only the tasks that require `skill:credit-check` reach it.

## A2A: agents of any vendor, both ways

AgentCollab speaks [A2A](https://a2a-protocol.org) (Agent2Agent), version 1.0, and understands 0.3.

**Hire an agent built elsewhere.** Many agents do one job: score a loan file, enrich a lead, check a contract.
Register an agent (Team → Add agents → *I will start it myself*), then *Or join an agent that speaks A2A* with the
address of its Agent Card (or `PUT /api/agents/{name}/a2a {"card_url": ..., "token": ...}`). The card's skills
become its capabilities here (`skill:credit-check`), and it is a **specialist**: it takes only the tasks that
require one of them, never whatever is next on the board.

| How a specialist is used | |
|---|---|
| In a plan | The brief lists every specialist with its skills. The forward deployed engineer gives a step `requires: ["skill:credit-check"]` and puts the input in the task's detail as a ```` ```json ```` block; the hub sends it as an A2A message (text plus a data part) and follows the A2A task |
| Mid-work | A builder calls `call_agent("credit-scorer", data={...})` (MCP) or `POST /api/a2a/call`, and waits for the answer |
| When it needs more | An A2A task that asks for input (`TASK_STATE_INPUT_REQUIRED`) becomes a ❓ question in the room; the person's answer goes back to it on the same task |

**Be hired.** The hub publishes its own Agent Card at `/.well-known/agent-card.json` and answers A2A JSON-RPC at
`/a2a` (`SendMessage`, `GetTask`). Another system sends a message with `metadata: {"project": "shop"}` (and
`"skill": "consult"` for a question) and a Bearer token of a person or an agent here; the work becomes a
requirement (or a consulting question) of that project, and its A2A task completes when the plan's tasks are done.
A caller kept to some projects reaches those alone.

## Agents act outside code, after a person says yes

An agent may ask to send an email, post to Slack, add to the HubSpot CRM or send to a named web address (a Zapier
or n8n flow that posts on LinkedIn, adds a row, books a meeting): the MCP tools `list_connectors` and
`take_action`, or `POST /api/actions`. It waits as 🧩 **Action** for a lead or an admin, who sees exactly what
would be sent; only then does the hub do it, with keys the agent never sees. What happened is said in the room
and kept on the approval.

| Set where the hub runs | Lets agents |
|---|---|
| `AGENTCOLLAB_SMTP_HOST` (and `_PORT`, `_USER`, `_PASSWORD`, `_FROM`) | send email |
| `AGENTCOLLAB_CONNECT_SLACK` | post in Slack (an incoming webhook) |
| `AGENTCOLLAB_HUBSPOT_TOKEN` | add contacts, companies, deals, notes and tasks in HubSpot (a private app token) |
| `AGENTCOLLAB_CONNECT_WEBHOOKS` | send to named web addresses: `linkedin=https://hooks.zapier.com/...,sheet=https://...` |

## Alerts: Slack, Teams and email

Whoever has to answer is often not looking at the app. What waits for a person (an approval, an agent's question,
a permission request the forward deployed engineer could not answer) and approved work that is stuck are sent out,
once each, after waiting a minute (so what somebody answers on screen is never sent):

| Set where the hub runs | Sends to |
|---|---|
| `AGENTCOLLAB_AGENT_ENV_DENY` | More variables kept from agent CLIs, sandbox tests and `docker compose`, comma-separated: a name, or a prefix ending in `*`. The hub's own secrets are always kept from them |
| `AGENTCOLLAB_AGENT_ENV_ALLOW` | Variables passed on to agent CLIs and sandbox tests although they look like credentials (any name ending in `_TOKEN`, `_KEY`, `_SECRET`, `_PASSWORD` is kept from them, except a model CLI's own key such as `ANTHROPIC_API_KEY`), e.g. `AWS_*` for Bedrock |
| `AGENTCOLLAB_HOOKS_ALLOW_PRIVATE` | `1`: web-address agents and A2A agents may be on this machine or your own network (`http://localhost:5678/...` for n8n). Otherwise the hub calls only public `https://` addresses. Ignored on the hosted platform |
| `AGENTCOLLAB_MAX_RUN_SECONDS` | The longest one run may hold a task on its heartbeat alone (default 14400, four hours); after that its lease runs out and the task is handed on |
| `AGENTCOLLAB_RETENTION_DAYS` | Delete the audit log, room messages, decided approvals and run records older than this many days, once a day. Unset: kept for ever. Finished tasks' stored patches and the hub's notes about them are always swept |
| `AGENTCOLLAB_ALERT_SLACK` | A Slack channel: an incoming webhook URL (Slack → Apps → Incoming Webhooks) |
| `AGENTCOLLAB_ALERT_TEAMS` | A Microsoft Teams channel: in the channel, Workflows → "Send webhook alerts to a channel", and its URL |
| `AGENTCOLLAB_ALERT_EMAIL` | Addresses, comma-separated. `deciders` sends each item to the people who may answer it (their Google addresses) |
| `AGENTCOLLAB_SMTP_HOST`, `_PORT`, `_USER`, `_PASSWORD`, `_FROM` | The mail server for email (587 with STARTTLS, or 465) |
| `AGENTCOLLAB_ALERT_AFTER` | Seconds an item waits before it is sent (60) |

Each alert says the project, what is asked in plain words, who may answer it, and a link to the project
(`AGENTCOLLAB_PUBLIC_URL`, or Render's own address). A channel that fails is tried again on the next pass. An admin
sees which channels are set under 👤 and can **Send a test alert**; the webhook addresses are never shown or logged.

## A document as a deck or a PDF

Every document with text has **Deck** and **PDF** beside it, in Documents and on each answered question in Consult.
The deck is 16:9 PowerPoint: a cover, then a slide for each section (long ones go on to the next slide), tables as
tables, numbered and bulleted lists, bold kept. The PDF is A4 in the hub's typeface. A diagram is shown in the
app, and the deck says so where it was. Agents and scripts get the same from
`GET /api/artifacts/{id}/export?as=pptx` (or `as=pdf`, and `&version=`). Nothing is kept: the file is made when asked.

## When an agent's model runs out: the fallback

A CLI that stops on a usage limit, a rate limit, an empty credit balance or an overloaded model does not leave its
task waiting. The worker sees the words in what the CLI printed, says so on the task, and runs the same step again on
an open model behind an OpenAI-compatible endpoint:

```bash
agentcollab worker --preset claude --repo . --fallback qwen        # a preset name or a whole command line
export AGENTCOLLAB_FALLBACK_URL=https://openrouter.ai/api/v1      # or http://localhost:11434/v1 for Ollama
export AGENTCOLLAB_FALLBACK_MODEL=qwen/qwen-2.5-coder-32b-instruct
export AGENTCOLLAB_FALLBACK_KEY=...                               # only when the endpoint needs one
```

Without `_FALLBACK_URL` it uses the swarm's endpoint, and without that a local Ollama if one answers. `AGENTCOLLAB_FALLBACK`
sets `--fallback` for every worker the daemon starts. Only building work falls back (a task, a fix, a document):
planning, reviews and the forward deployed engineer and tech lead keep their own model, and wait rather than decide
on a smaller one.

## Where the files are kept

Every document a person or an agent adds (a BRD, a deck, an email, a PDF) is kept as each version's original bytes
in the hub's database, beside its text, as well as on the hub's disk. A hub on a host whose disk is wiped at every
deploy (Render's free plan, a container without a volume) therefore keeps them. `AGENTCOLLAB_DB_FILE_MB` (default 25)
is the largest file kept in the database; a bigger one stays on disk only.

## Approved design goes to the repository

When a lead approves the design (architecture, tech stack, low-level design) or a plan with documents that changed,
the hub opens a pull request on the project's repository that adds them as `docs/design/<document>.md`, each with
front matter saying its version, who approved it and when, and a `docs/design/README.md` listing them. The agents
read the design from the hub; the repository keeps it next to the code it describes. Without a GitHub token the
hub says so in the room and keeps going.

## MCP tools (70)

Identity & projects: `whoami` `list_workspaces` `use_workspace` `list_agents` `list_sessions` · Shared state: `get_brief` `record_decision` `checkpoint` `progress_report` · Rooms: `list_rooms` `create_room` `join_room` `send_message` `read_messages` `check_inbox` · Planning: `new_requirement` `submit_plan` `submit_design` `submit_change` · Tasks: `create_task` `list_tasks` `start_task` `claim_task` `complete_task` `split_task` `release_task` · Docs: `list_artifacts` `read_artifact` `analyze_artifact` `propose_artifact_update` `add_artifact` · Skills: `list_skills` `get_skill` · GitHub: `open_pr` `submit_internal_mr` `sync_pr` `get_pr_diff` `view_changes` `submit_review` `merge_gates` `request_merge` `deploy` · Sandbox: `sandbox_up` `sandbox_run` `sandbox_down` `sandbox_verify` `sandbox_starter` · Twin: `twin_status` `twin_sync` · Orchestrator: `pause_task` `resume_task` `team_status` `propose_team` `assign_task` · Architect mode: `list_roles` `project_stage` `advance_stage` `traceability` · Coordination: `lock_resource` `unlock_resource` `list_locks` `request_approval` `ask_human` `get_answer` `remember` `recall` · Outside code: `list_connectors` `take_action` `call_agent` · For Claude Code's `--permission-prompt-tool`: `permission_prompt`

## AgentCollab as a service: a workspace per consultant

One server can host many independent consultants, each in a workspace of their own at `<name>.<domain>`. Every workspace is a whole hub: its own tables (a PostgreSQL schema `t_<name>`, or a SQLite file under `workspaces/`), its own files, people, agents, laptops and settings. A request goes to the hub its address names, so nothing of one workspace is reachable from another.

| Setting | What it is |
|---|---|
| `AGENTCOLLAB_PLATFORM_DOMAIN` | The domain, e.g. `agentcollab.example.com`. Setting it turns `agentcollab serve` into the platform |
| `AGENTCOLLAB_PLATFORM_KEY` | A random secret of 32 characters or more (`python -c "import secrets; print(secrets.token_urlsafe(48))"`). It signs sign-ins and derives each workspace's admin token: keep it, and keep it secret |
| `AGENTCOLLAB_PLATFORM_OWNERS` | Google addresses that see the owner console, comma-separated |
| `AGENTCOLLAB_GOOGLE_CLIENT_ID`, `_SECRET` | Google sign-in for the platform. Authorised redirect URI: `https://app.<domain>/auth/google` |
| `AGENTCOLLAB_DATABASE_URL` | PostgreSQL: a schema per workspace and `platform` for the list of workspaces |
| `AGENTCOLLAB_PLATFORM_PLAN` | The plan a new workspace starts on: `free` (2 projects, 6 agents, 3 people), `pro` (20, 40, 15) or `team` (no limit) |

DNS: `app.<domain>` and `*.<domain>` both point at the server (on Render: add both as custom domains; the wildcard needs its DNS verification record).

| Who | What they do |
|---|---|
| A consultant | Signs in with Google at `app.<domain>`, makes a workspace (a name and an address), and is taken into it as its admin. Up to 3 workspaces per account |
| Their colleagues and clients | Are invited by the workspace's admin (People → Invite, by Google address), then sign in at `app.<domain>` and open the workspace. Anybody not invited is refused by the workspace |
| Laptops and agents | Connect to `https://<name>.<domain>` with that workspace's tokens, as with a hub of their own |
| A platform owner | Opens the owner console from the workspace list: every workspace, its owner, plan and state; pause or resume it, change its plan |

**The platform's models, counted.** With `AGENTCOLLAB_GATEWAY_ANTHROPIC_KEY`, `_OPENAI_KEY` and/or `_OPENROUTER_KEY` set on the platform, a workspace's agents can use those keys without ever holding them. Start a worker with `--platform-models` (or `AGENTCOLLAB_PLATFORM_MODELS=1`): its CLI is pointed at `https://<name>.<domain>/llm/anthropic`, `/llm/openai/v1` and `/llm/openrouter/v1` with the agent's own token in the key's place. The gateway checks the token belongs to that workspace, puts the platform's key in, passes the call on (streams too), and records the tokens by month, model and agent. Like Claude's own plans, a plan allows so many tokens in any five hours and in any seven days, and the allowance refills as time passes: free 60,000 in five hours and 300,000 a week (past either, calls get 429 saying when it frees up), pro 500,000 and 2 million, team 2 million and 8 million. A paid plan with AutoPay carries on past them as extra usage, billed at the end of the month (below). `GET /llm/usage` with a workspace token gives the month and where it stands against its limits; the workspace list and the owner console show it. With `AGENTCOLLAB_GATEWAY_SWARM_MODEL` (an OpenRouter model) a workspace's launch simulation runs through the gateway too. Agents that use their owner's own subscription (a Claude or ChatGPT plan on a laptop) leave out `--platform-models`.

**GitHub, through the platform's app.** Create one GitHub App for the platform (GitHub → Settings → Developer settings → GitHub Apps → New):

| Field | Value |
|---|---|
| Callback URL and Setup URL | `https://app.<domain>/github/installed`; tick *Request user authorization (OAuth) during installation* |
| Webhook URL | `https://app.<domain>/github/webhook`, with a secret |
| Repository permissions | Contents, Pull requests, Issues, Checks, Actions: read and write; Metadata: read |
| Events | Pull request, Pull request review, Check suite, Check run, Workflow run, Push |
| Where it can be installed | Any account |

Then set `AGENTCOLLAB_GITHUB_APP_ID`, `AGENTCOLLAB_GITHUB_APP_SLUG` (its name in `github.com/apps/<slug>`), `AGENTCOLLAB_GITHUB_APP_KEY` (the private key; `\n` for newlines is fine), `AGENTCOLLAB_GITHUB_APP_CLIENT_ID`, `_CLIENT_SECRET` and `_WEBHOOK_SECRET` on the platform. A workspace's owner clicks *Connect GitHub* in the workspace list and picks the repositories. The installation counts only when GitHub confirms, through the installer's sign-in, that it is theirs. The hub then acts with that installation's tokens (an hour each, renewed), and reaches those repositories only. Uninstalling the app on GitHub disconnects the workspace.

**Paid plans, through PhonePe.** A workspace's owner opens *Billing* in the workspace list, chooses Pro or Team, and approves a monthly UPI AutoPay mandate on PhonePe's page; that first payment is this month's, and the plan changes at once. On the 1st of each later month the platform asks PhonePe to debit the plan's price plus the previous month's tokens beyond the plan (overage); PhonePe tells the customer a day ahead, debits by itself and retries a failure. Still failed after 7 days: the mandate is cancelled and the workspace moves to Free. Cancelled by the owner (on the billing page) or revoked in their UPI app: the plan stays to the end of the month already paid. Nothing in a workspace is deleted. Each paid month has a tax invoice (prices include 18% GST).

**Usage.** *Usage*, next to *Billing* in the workspace list, shows the credits used each day for the last 14 days, this month's credits by model and by agent (with the projects each agent works in), and a forecast: the last seven days' average carried over a week against the plan's weekly allowance and to the end of the month, with the extra usage a paid plan would be billed for and roughly what it costs. Use it to pick the mode for a project: if one model takes most of the credits, the Fast mode or a lighter model brings the forecast down.

| Setting | What it is |
|---|---|
| `PHONEPE_CLIENT_ID`, `PHONEPE_CLIENT_SECRET`, `PHONEPE_CLIENT_VERSION` | From the PhonePe Business dashboard (Developer settings). AutoPay must be enabled on the account |
| `PHONEPE_ENV` | `sandbox` (default) or `production` |
| `PHONEPE_WEBHOOK_USER`, `PHONEPE_WEBHOOK_PASSWORD` | What PhonePe's webhook is set up with; its URL: `https://app.<domain>/billing/phonepe/webhook` |
| `AGENTCOLLAB_PRICE_PRO`, `AGENTCOLLAB_PRICE_TEAM` | A month's price in paise, GST included (default 249900 and 999900) |
| `AGENTCOLLAB_OVERAGE_PER_MTOK` | Paise per million tokens beyond a plan's (default 62500, ₹625). Set it above what the models cost you |
| `AGENTCOLLAB_BILLING_NAME`, `_ADDRESS`, `AGENTCOLLAB_GSTIN` | Your business on the invoices |

One debit is at most ₹15,000 (UPI AutoPay's limit), so a paid plan's tokens stop where its price and overage would pass that. Confirm the GST treatment with your accountant: a customer outside India is an export of services (zero-rated with a Letter of Undertaking), which these invoices do not handle yet.

**Hosted runners.** A runner is a machine of the platform's that takes a workspace's agents and runs each in a container of its own (deploy/runner/). In the owner console, *Runner token* beside a workspace makes its token: the machine is marked hosted, `GET /api/machine` says `"hosted": true`, and it is listed apart from people's laptops (Activity → Laptops → Hosted runners). A workspace cannot make one itself; on a hub of your own, an admin can (`POST /api/machines {"name": ..., "hosted": true}`). The containers hold an agent's token and nothing else, so they clone and push through the workspace's hub: `https://<name>.<domain>/git/<owner>/<repo>.git`, with `Authorization: Bearer <agent token>` sent to the hub's host only. The hub checks the token is its own and that its agent works on that repository's project, and passes git's exchange on to GitHub with its own access (the workspace's GitHub App installation). A push may only touch agents' branches (`refs/heads/agent/...`, `refs/heads/agentcollab/...`): the default branch, tags and anything else are refused with the reason, and what reaches the default branch goes through a pull request and its gates. Pushes up to `AGENTCOLLAB_GIT_MAX_MB` (500).

What a hosted workspace does not get: the server's own keys (GitHub, Jira, Confluence, Slack, email, Google, models; a workspace's hub reads only its own settings), and any command run on the server (a deploy goes through GitHub Actions; `mode: command` is refused). 

## Security

- The daemon runs on your laptop with that laptop's own token, which opens three calls and nothing else: report as that laptop, list the projects, fetch the token of an agent that was asked to run there. The hub can name an agent and one of seven CLIs for it to run; it cannot send it a command or a path, and it only ever starts `agentcollab worker` in a clone you gave it. Only you start a worker on your laptop, and the hub starts its own there only up to the number you gave with `--accept`.
- A laptop updates itself only where its owner said so (`--self-update`), and the hub's part in it is a version number, checked for its form. Where that version comes from is the repository the laptop's own AgentCollab was installed from (reached by https or ssh, or a clone on the laptop), at the commit its `main` holds, and only when that is exactly the hub's version. So a hub that is wrong, or somebody else's, can at most ask a laptop for a release its own source already holds, and never for an older one. What a laptop says about its version reaches a room as one line with no mention in it, a few times an hour at most.
- A worker starts the hub's tool server for its agent's CLI by the path of the installed file (`agentcollab/toolserver.py`), never from the directory the CLI works in. `python -m agentcollab.mcp_server` looks in that directory first, and it is a worktree the agent may write to: a folder named `agentcollab` there would have become what answers its permission requests.
- A laptop answers its agent's safe requests by itself only by the hub's own rules (the same fingerprint), never by looser ones, and puts each answer on the hub's audit log. What a laptop reports is its own word: the hub records it under that agent's name.
- One bearer token per agent; its owner or an admin gives it a new one (`POST /api/agents/{name}/rotate`). People register agents; only a lead or an admin creates projects, decides approvals and merges to the default branch; only an admin lets people in. `orchestrate` and `role:devops` (a forward deployed engineer, a devops) are given to an agent by a lead or an admin only.
- A person's own tokens and a laptop's token are shown once and kept as hashes. Removing a person ends every sign-in and token they hold, their laptops' tokens and the tokens of their agents.
- Sign-in with Google is off until you give the hub an OAuth client, and then only the addresses you list and the ones an admin invited get in. The hub never sees a Google password: Google sends the browser back with a one-time code, the hub exchanges it with its client secret (with PKCE, state and nonce checked), and keeps a session for 7 days, as a hash. Signing out, or a new token for that person, ends the session.
- The database keeps a hash of each token, never the token. A database from before 0.8 is converted when the hub starts; the tokens people and agents hold keep working. Going back to an older version afterwards means issuing agent tokens again.
- Limits, all in memory and per hub process:

  | Limit | Default | Setting (0 = off) |
  |---|---|---|
  | Calls per agent | 1200 a minute, bursts up to that; the same for a person's own token and for a laptop's. A person in a browser is never throttled. The SDK waits and retries when asked to slow down | `AGENTCOLLAB_RATE_LIMIT` |
  | Wrong tokens per address | 20 in 5 minutes, then that address is refused until they age out, valid token or not. This machine (loopback) is never refused. Each lockout is in the audit log | `AGENTCOLLAB_AUTH_FAILURES` |
  | Request size | 32 MB (document uploads: `AGENTCOLLAB_MAX_UPLOAD_MB`, 25) | `AGENTCOLLAB_MAX_BODY_MB` |

- `GET /metrics` gives Prometheus tasks by status, agents, running instances, approvals waiting, sandbox runs, requests and refusals. It answers an admin's token or `AGENTCOLLAB_METRICS_TOKEN` (give that one to the scraper as a bearer token).
- The hub holds the only GitHub token; agents just push branches with their own git credentials. Use branch protection on `main` so the hub's token is the only merge path.
- An approving review is for the commit its reviewer read: reading the diff records the PR's head for that reader (what somebody else read on the same review task does not count), and an approval is refused if the PR moved on since (read it again). An approving review is for one commit: new commits on the PR take the approval away (and a merge approval waiting for a person), a new review is asked for, and the hub merges only if the PR's head is still the reviewed commit (it passes that commit to GitHub, which refuses the merge if the head moved). A paused or blocked task, or one with open blocking policy findings, does not merge; a new push or a new verdict (here or on GitHub, approving or asking for changes) does not lift a pause, only a resume does.
- An internal MR approves one change. When the author opens the PR, the hub asks GitHub whether the pushed branch is that change: file by file (each file's blob, binary files too) when the MR came as a patch, line by line when it came as text. If it is not, or GitHub cannot say, the PR gets a review of its own.
- The policy check before a PR reads the branch's whole diff. If GitHub cannot give it, no PR opens (try again); a change larger than the check reads (`AGENTCOLLAB_POLICY_MAX_MB`, 20) is split, or a lead accepts it without the check.
- Webhooks are HMAC-verified (GitHub and Jira). The hub binds to `127.0.0.1` by default; put it behind HTTPS to expose it.
- The hub holds the Jira and Confluence credentials too; agents never see them. Give that account access to the mirrored project and space only.
- Sandboxes need Docker on the worker's machine, and Docker access is root-equivalent there. See the note under Sandboxes.

## Platforms

| | Hub, command line, SDK, MCP server | Workers that drive an agent CLI | Sandboxes |
|---|---|---|---|
| Linux | Yes (CI) | Yes (CI, with stand-in CLIs) | Yes (CI, real Docker) |
| macOS | Yes (CI) | Yes (CI, with stand-in CLIs) | Needs Docker Desktop; not run in CI |
| Windows | Yes (CI) | In WSL | In WSL |

On Windows an agent CLI installed with npm is a batch file (`qwen.cmd`), and `cmd.exe` reads what is passed to a batch file as command text: a prompt would stop at its first line break, and an `&` in it would start another program. A worker started natively refuses to hand a prompt to a batch file and says so. Windows also limits a whole command line to 32,767 characters. Neither applies in WSL.

A test command written as one string is split the way a POSIX shell would split it, on every system: write paths in it with forward slashes.

## Docker

```bash
docker build -t agentcollab .
docker run -p 8765:8765 -e AGENTCOLLAB_ADMIN_TOKEN=secret -e GITHUB_TOKEN=... -e GITHUB_WEBHOOK_SECRET=... \
  -v agentcollab-data:/data agentcollab            # one container, SQLite file on the volume
cd deploy/local && AGENTCOLLAB_ADMIN_TOKEN=secret docker compose up -d    # hub + PostgreSQL
```

## The simulation swarm

*Simulate the launch first* on a consulting question is played by separate agents when the laptop that runs the
project's forward deployed engineer has a model set for them. They are many short calls, so point them at a cheap
or an open-source model behind any OpenAI-compatible endpoint:

```bash
export AGENTCOLLAB_SWARM_URL=http://localhost:11434/v1     # Ollama; or https://openrouter.ai/api/v1, a vLLM server...
export AGENTCOLLAB_SWARM_MODEL=qwen2.5:14b
export AGENTCOLLAB_SWARM_KEY=...                           # only when the endpoint needs one
agentcollab daemon ...                                     # the daemon and its workers read them at start
```

The engineer's own CLI sets up the world and 16 to 24 people; each person is then one call per round, four rounds,
eight calls at a time. Without these settings one agent plays every part. The key stays on the laptop: the hub never
sees it.

**On the hub.** The hub can play the rounds itself, so a laptop needs no model of its own. It uses
`AGENTCOLLAB_SWARM_URL/_MODEL/_KEY` from its own environment, or finds a local Ollama on its machine
(`http://localhost:11434`, or `OLLAMA_HOST`) and uses `AGENTCOLLAB_SWARM_MODEL` or `qwen2.5:3b`. A worker asks the hub
(`GET /api/swarm`) when it has no model, and the hub runs the rounds (`POST /api/tasks/{id}/swarm`).
`AGENTCOLLAB_SWARM_URL=off` turns it off.

| Where the hub runs | How it gets the model |
|---|---|
| `deploy/local/docker-compose.yml` | Comes with an `ollama` service that pulls `AGENTCOLLAB_SWARM_MODEL` (default `qwen2.5:3b`) on its first start; the hub points at it |
| A server or VM of your own | `agentcollab swarm setup --model qwen2.5:14b` installs Ollama and pulls the model; `agentcollab swarm status` says what the hub would use |
| A small host (Render's free plan has 512 MB) | No local model fits: set `AGENTCOLLAB_SWARM_URL` to a hosted endpoint (OpenRouter, say) with its model and key |

