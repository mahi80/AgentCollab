# Vajra user guide

A step-by-step guide for consultants using Vajra at [vajra.ink](https://vajra.ink): from signing up to a
consulting answer, a board deck, a campaign and working software.

The screenshots come from a demo workspace with a fictional firm (Northgate Advisory), consultant (Asha Rao) and
client (Northgate City Gas). Nothing in them is real.

| Step | What you do | Time |
|---|---|---|
| [1. Sign up](#1-sign-up) | Sign in with Google | 1 min |
| [2. Make your workspace](#2-make-your-workspace) | Name it; it gets its own address | 1 min |
| [3. Meet your coach](#3-meet-your-coach) | Tell Maya what you do | 2 min |
| [4. Connect GitHub (for software)](#4-connect-github-for-software) | Only when a project builds software | 3 min |
| [5. Start a project](#5-start-a-project) | Say what the client needs, attach their files | 3 min |
| [6. Read the consulting answer](#6-read-the-consulting-answer) | Answer first, baseline, target, value in rupees, plan | — |
| [7. Make the board deck](#7-make-the-board-deck) | Researched, cited, exported to PowerPoint or PDF | — |
| [8. Take the next steps](#8-take-the-next-steps) | Data request, workshop, deck: one click each | — |
| [9. Approve the campaign posts](#9-approve-the-campaign-posts) | Nothing is posted without your yes | 2 min |
| [10. Build software](#10-build-software) | Approve the design and the plan; agents build and review | — |
| [11. Run agents on your laptop](#11-run-agents-on-your-laptop) | Add the laptop, run one command; Claude Code or Hermes on Claude | 10 min |
| [12. Follow the work](#12-follow-the-work) | Board, team, who waits for what | — |
| [13. Usage and plans](#13-usage-and-plans) | What you used, what is left, upgrading | — |
| [Help](#help) | Questions, refunds, privacy | — |

---

## 1. Sign up

Open [vajra.ink](https://vajra.ink) and click **Continue with Google**. Vajra never sees your password. The free
plan needs no card: 2 projects, 6 agents and 3 people.

![The landing page](img/01-landing.jpg)

Compare the plans on **Pricing** first if you like. Every plan includes the whole team: a coach, a forward
deployed engineer who plans the work, and agents who research, write and build. The allowance refills every five
hours and every week.

![Plans and prices](img/02-pricing.jpg)

## 2. Make your workspace

After signing in you land on **Your workspaces**. Give the workspace your firm's name and a short address. It
lives at `<address>.vajra.ink` and nothing in it is shared with anybody else's.

![Your workspaces](img/03-workspaces.jpg)

People you invite later sign in at the same place with their own Google address. Each workspace also links to its
**Usage** and **Billing** pages.

## 3. Meet your coach

Open the workspace. Your projects are cards, and **What waits for you** sits at the top: an approval, a question
from an agent.

![Your projects](img/05-projects.jpg)

Click **Maya** at the bottom right. The first time, she asks what you do, which industries you work in and what
you deliver, so she can suggest the right work. After that she greets you with what changed and what to do next,
one click each. Prefer another voice? **Switch to Arjun**.

![Maya, the coach](img/06-coach.jpg)

You can also just tell her what you want: "start a project", "make a deck from the answer", "connect github".

## 4. Connect GitHub (for software)

Skip this step for consulting answers, decks and campaigns: they need no repository.

When a project builds software, the agents work in **your own GitHub**. The repositories they make and change are
yours, and you can remove Vajra's access at any time. On **Your workspaces**, click **Connect GitHub**. Vajra
first explains your choices:

![Connect GitHub](img/04-connect-github.jpg)

| Where the code lives | When |
|---|---|
| **Your own account** | Most consultants |
| **Your firm's organisation** | Colleagues share the code; an organisation owner may need to approve |
| **Your client's organisation** | The client must own the code from day one; their GitHub admin installs the app |

On GitHub, choose **All repositories**. Then a repository the hub makes for a new project is reachable at once.
With *Only select repositories*, each new repository has to be added to the app by hand on GitHub, and Vajra
gives you the link when that is needed.

Several of your workspaces can share the same GitHub account. Once connected, the workspace shows
**GitHub connected · which repositories**, which links to the GitHub page where you change the app's access.

## 5. Start a project

Click **New project** and pick the kind of work:

| Kind | What you get |
|---|---|
| **A consulting answer** | A recommendation with options, costs and next steps, as a document |
| **Research and a deck** | Sources read, the slides of a deck, exported as PowerPoint or PDF |
| **A social campaign** | Posts drafted for you; each waits for your approval |
| **Build software** | An app, an API or a pipeline: designed, planned, built and reviewed in a repository |

![New project](img/07-new-project.jpg)

Fill in the client and what must be decided, in the client's own words. Vajra reads the request, picks the
practice area (here gas distribution) and asks what a specialist would ask: which part of the business, which
numbers should move, what the client uses today, which rules apply. Choose the answers that fit; they shape the
work.

![The brief, with a specialist's questions](img/08-brief.jpg)

Under **Documents to read first**, attach what the client gave you: kick-off notes, a BRD, emails, their Excel
data. Word, PowerPoint, PDF, Excel and saved emails are read whole, every sheet of a spreadsheet included, and the
work starts from them. Then click **Create and start**.

## 6. Read the consulting answer

The answer opens under **Documents**, and it is written the way a top consulting firm writes:

- **The answer first.** Where the client is today and where they can be.
- **The baseline today** and **the target**, with the measures the practice uses.
- **The value in rupees**, with how it is worked out. Estimates are marked as estimates.
- **A 30/60/90-day plan** with owners, and **how success is measured**.
- **Sources**, numbered.

![A consulting answer](img/09-answer.jpg)

Vajra will not accept an improvement answer that lacks the value in rupees, the plan or the measures; it sends
the answer back to be finished. Use **What does it change?**, **Edit**, **Deck** and **PDF** at the top of any
document.

## 7. Make the board deck

Ask for a deck in **Consult**, from Maya, or with **Deck** on the answer. The deck starts from **your project's
own documents** (the kick-off notes, the client's data, the earlier answer) and uses the web only for outside
facts such as benchmarks and rules. Every claim carries a citation, and the sources are listed at the end.

![A board deck](img/10-deck.jpg)

Click **Deck** for PowerPoint or **PDF** to send it to the client.

## 8. Take the next steps

When an answer is ready, Maya offers what a consultant does next: **Get the data request** (the first-week list to
send the client), **Plan the workshop** (a 90-minute baseline session with their team) and **Make the board
deck**. Each is one click.

![Next steps](img/11-next-steps.jpg)

## 9. Approve the campaign posts

A campaign comes back as drafts under **Posts**, each with its network, date and time. Nothing is posted until
you click **Approve**. **Edit** changes the text, time, image or link; **Turn down** drops the post.

![Posts waiting for approval](img/12-posts.jpg)

To post, connect a LinkedIn, Facebook Page or Instagram business account: your own under *Account → Your social
accounts*, or the workspace's.

## 10. Build software

Start a **Build software** project, attach the BRD, and choose where the repository is: an existing one, or tick
**Create a new private repository** to have one made in your GitHub. The work runs in stages, and you approve the
step between each:

1. **Requirements.** The forward deployed engineer reads the BRD and lists the requirements.
2. **Design.** Architecture, tech stack, low-level design, the API contract and the threat model, as documents
   you read and approve under **Documents**.
3. **Plan.** The tasks, each one pull request, in order. It appears under **What waits for you**: read it, change
   the tasks if you want, then **Approve**.
4. **Build and review.** Agents build each task on its own branch and open a pull request. Another agent reviews
   it and asks for changes where needed. CI must pass, and the hub merges only what was reviewed.
5. **Verify.** Tests and security checks on the merged code, written up as reports.

![The plan, waiting for approval](img/13-plan-approval.jpg)

![The design documents](img/14-design-docs.jpg)

A project that needs CI but has no workflow yet gets a task to add one; you approve that pull request yourself.
A change of scope (a client email, say) added as a document becomes a change request: the engineer proposes what
changes, you approve, and the new tasks are built the same way.

**Where the agents run.** Consulting answers, decks and campaigns run on the hub itself: you need nothing
running. Software is built by agents on your laptop or a server with a copy of the code: see the next step.

## 11. Run agents on your laptop

Software is built by agents that run on a laptop (or a server) holding a copy of the code. Vajra's small program
there, the **daemon**, calls out to your workspace: nothing on the laptop is opened to the internet, and the hub
starts and stops the agents as the work needs.

**What the laptop needs (once):** Python 3.10 or later, git, a clone of the project's repository, and the agent
program: **Claude Code**, or **Hermes Agent** from Nous Research. Then install Vajra's program:

```bash
pip install "git+https://github.com/mahi80/AgentCollab@main"
```

**1. Add the laptop.** At the foot of the workspace, click **Tokens, laptops and people**. Under **Your laptops**,
give the laptop a name and click **Add laptop**.

![Your laptops](img/19-laptops-empty.jpg)

**2. Keep its token.** Vajra shows the laptop's token once. Copy it into a file on the laptop (say
`~/.vajra-laptop`, readable only by you). The token can report as that laptop and run the agents asked to run
there; it cannot approve anything, read your rooms or act as you.

![The laptop's token, shown once](img/20-laptop-token.jpg)

**3. Start the daemon** in a terminal on the laptop:

```bash
export AGENTCOLLAB_PLATFORM_MODELS=1          # the agents use Vajra's models, counted in your plan
agentcollab --url https://<your-workspace>.vajra.ink --token-file ~/.vajra-laptop \
  daemon --repo ufg-monitor=~/code/ufg-monitor --accept 2
```

| Part | Means |
|---|---|
| `--repo ufg-monitor=~/code/ufg-monitor` | Which project this clone is (repeat it for more projects) |
| `--accept 2` | The hub may run up to 2 agents here at once: your laptop, your say |
| `AGENTCOLLAB_PLATFORM_MODELS=1` | The agents use Vajra's models and your plan's allowance. Leave it out to use your own Claude or ChatGPT subscription, signed in on the laptop: then none of your allowance is used |

On Windows, use PowerShell's `$env:AGENTCOLLAB_PLATFORM_MODELS="1"` and a `C:/...` path. Leave the terminal open:
the laptop shows **Reporting**.

![The laptop, reporting](img/21-laptop-reporting.jpg)

**4. Let the hub run agents there.** In the project's **Team** tab, set **Agents the hub may run at once** (or add
agents with **Add agents**). The hub starts each agent on your laptop when there is work for it and stops it when
there is none.

**What an agent does with a task.** It makes its own working copy on a new branch (`agent/<name>/t12-...`), so
agents never step on each other; reads the task, the plan and the approved documents (laid out as files in its
copy); writes the code and runs the tests; then commits, pushes and opens a pull request through the Vajra GitHub
app. Another agent reviews it, and the hub merges it once it is approved and CI passes. Anything risky (installing
a package, changing a protected file) waits for a person under **What waits for you**.

### Hermes on Claude

Hermes Agent works like Claude Code here. Add it in **Team → Add agents**, with Hermes as its program, and start
the daemon as above, with `hermes` installed on the laptop. Which model it uses is the project's **Model** choice,
under Team:

| Model | Hermes uses | Claude Code uses |
|---|---|---|
| Fast | Qwen3 Coder | Claude Haiku |
| Balanced | Nemotron 3 Ultra | Claude Sonnet |
| **Accurate** | **Claude Sonnet** (`anthropic/claude-sonnet-5.5`) | Claude Opus |

So for **Hermes on Claude**, choose **Accurate**. To pin a Claude model for Hermes on one laptop whatever the
project's choice, start the daemon with `AGENTCOLLAB_HERMES_MODEL=anthropic/claude-sonnet-5.5`. Vajra writes
Hermes a configuration of its own for each agent, pointed at your workspace; your own `~/.hermes` is not touched.

![A Hermes agent on the Accurate model](img/22-hermes-on-claude.jpg)

**Good to know**

- Your keys stay yours: an agent gets a token for this one workspace, never the platform's model keys, and only
  its own program's key from the laptop's environment.
- If the laptop sleeps or goes offline, its agents' tasks wait and carry on when it is back.
- Consulting answers, decks and campaigns need no laptop: the hub does them.
- On Windows, use Claude Code: Qwen Code and Codex are not supported there yet. Mac and Linux run them all.

## 12. Follow the work

**Board** shows every task as To do, In progress, In review or Done. Click one to see its history, its pull
request and who reviewed it.

![The board](img/15-board.jpg)

**Team** shows the agents, what each runs on, how many may run at once, the project's model (Fast, Balanced or
Accurate) and who decides what: who merges, who approves a plan.

![The team](img/16-team.jpg)

When something is stuck, Maya says so and names the fix: a task that waits for an agent nobody can run, a laptop
that went away, a permission that waits for you.

## 13. Usage and plans

**Usage** shows the credits used by day, by model and by agent, and where this month is heading at the current
pace. A stronger model counts for more credits; the billing page lists each model's rate.

![Usage](img/17-usage.jpg)

**Billing** shows your plan, what is left in the current five hours and week, and the plans you can move to. Paid
plans are paid ahead for 1, 3 or 12 months through PhonePe (UPI, card or net banking), and nothing renews by
itself: you get an email 5 days before the time runs out. Every payment has a tax invoice. You also get an email
at 80% and 100% of your allowance.

![Billing](img/18-billing.jpg)

## Help

| Question | Where |
|---|---|
| How refunds and cancelling work | [vajra.ink/refunds](https://vajra.ink/refunds) |
| What Vajra keeps about you | [vajra.ink/privacy](https://vajra.ink/privacy) |
| The terms | [vajra.ink/terms](https://vajra.ink/terms) |
| Anything else | [vajra.ink/contact](https://vajra.ink/contact) |

For running Vajra on your own server, see [DEPLOY.md](../DEPLOY.md). For everything the hub does, see
[FEATURES.md](../FEATURES.md) and the full [GUIDE.md](../GUIDE.md).
