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
| [6. Read the consulting answer](#6-read-the-consulting-answer) | One position, a framework, three scenarios, the value in rupees, the plan | — |
| [7. Make the board deck](#7-make-the-board-deck) | Researched, cited, exported to PowerPoint or PDF | — |
| [8. Take the next steps](#8-take-the-next-steps) | Data request, workshop, deck: one click each | — |
| [9. Approve the campaign posts](#9-approve-the-campaign-posts) | Nothing is posted without your yes | 2 min |
| [10. Build software](#10-build-software) | Approve the design and the plan; agents build and review | — |
| [11. Follow the work](#11-follow-the-work) | Board, team, who waits for what | — |
| [12. Usage and plans](#12-usage-and-plans) | What you used, what is left, upgrading | — |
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

**Quick or Deep research.** One of the questions is *How deep is the research?*

| | Quick | Deep |
|---|---|---|
| What happens | The web is searched for about 10 sources | A research model reads the web by itself, following what it finds, and names the pages it used (about 20 in our runs) |
| How long | About a minute | Several minutes |
| What it uses | A little of your plan's credits | Far more: one Deep research can use as much as many Quick ones |
| Where | Every plan | Plans other than free. On the free plan Deep is a wider search, about 30 sources |

Quick is chosen unless your request asks for deep research in so many words. Either way the answer is written
from your project's documents first, and its figures are checked the same way. Only your question is sent to the
research model; the documents you attached are not.

An answer cites the pages it uses, numbered from 1, and lists only those under **Sources**. A Deep research finds
more than one answer uses (an answer cited 5 of 19 pages in our runs), so all of it is kept for you as a second
document, **Research #N**, next to the answer: what the research model found, fact by fact, and every page it
rests on. The pages the answer cites come first there, under the same numbers. Later questions in the project are
not answered from that document; it is yours to read and to quote from.

Sometimes the research model does not answer (it runs at one outside provider, which can be slow to start). After
three minutes Vajra stops waiting and does the research with its own web searches, wider than a Quick one. The
result then says *The deep research did not answer, so this is written from the usual web search*, with how many
of the pages found are cited, and **Research #N** holds what those searches found. You are not charged for the
research model when it gives no answer. If you need the research model's own reading, ask the same question again
later.

**How the figures are checked.** The client's Excel is totalled from every row, and where the client gives a price
the volumes are valued at it. A sheet with nothing to total (when each meter was last calibrated, the error found,
whether that is above 1%) is counted instead, and set against the sheet it explains: *the 41 stations whose meter
error is above 1% hold 39.9% of the loss*. The answer is written from those counts, so it should not ask you for a
sheet you have already uploaded. Each rupee figure in the answer, in the text, the tables, the title and the
headings, is then checked by arithmetic, and so is every statement about which zones or stations lose the most.
A number arithmetic can put right is put right; anything else is listed under **Figures to check** at the end of
the document, so you know what to look at before it goes to the client. Vajra never changes a name in your answer:
if a station is listed under the wrong zone, or a "top 15" names seventeen stations, or the zones said to lose
the most are not the ones the data has, the note says so and gives what the data has, and the line stays as it
was written for you to settle. A rupee figure is held against a volume only
where the answer says it is that volume's worth ("9.2 MMSCM = ₹25.8 crore"); what a remedy costs, written beside
what it recovers, is the model's estimate and is left as written.

Vajra also re-does the sums the answer shows of its own: "69k meters at ₹4,000 = ₹2.8 cr" comes to ₹27.6 crore, and
is listed under **Figures to check** as ten times apart. It does not change such a line, because it cannot know
which number the slip is in (the price, the count or the total). The same goes for a share ("5.8 MMSCM; 50%
recoverable → 0.5 MMSCM") and for a price given in one place and the cost of so many in another ("AMR ₹2,200 a
meter" under Assumptions, "69k meters, ₹1.5 cr capex" under the levers), for a sum written out that does not add
up, for a total whose parts come to more than it ("₹6.5 crore total: ₹3.0 cr, ₹4.5 cr, ₹1.3 cr") and for a part
larger than its whole ("510 of 505 steel hours"). You can: it takes a minute, and it is the kind of
slip a client spots first. The task's result tells you how many figures were left for you. A source that is a post
on a social network is marked *(a social-media post)* in the list of sources.

**When the data is not gas.** The same sums are made for any workbook: a bank's loan book, a plant's downtime log.
Money columns kept in lakh are worked out in crore for the model, and a figure in the answer that is one of a
sheet's totals at ten times its size ("Loans outstanding ₹18,446 crore", where the sheet's 184,457 lakh is
₹1,844.57 crore) is listed under **Figures to check** with what the data has. Where your documents say what one of
something is worth ("Contribution: 14 rupees per good part"), the model is given what a lakh and a million of them
come to, and a line that ties so many of them to a sum ten times off ("5.2 million good parts (₹73 crore)") is
listed too, with where else that sum stands in the document ("also in the title and 1 other line"): look there
first, the title is what a client reads. On Fast or Balanced, an answer whose headline sum is ten times out
is written once more on the Accurate model before you see it, and the task's result says so; that one answer
costs what an Accurate answer costs.

**A permission only you can give.** When an agent asks for something only a person may allow (a protected path such as a CI workflow, the network, a secret) and nobody answers, the agent stops waiting after a quarter of an hour and its task stops with it. The request stays under **Waiting for you**; allow it any time later and the task runs again with that one thing allowed. On the hosted platform the workspace's owner is also emailed about what waits for them.

**Which model writes a consulting answer.** Consulting answers and decks are written on **Accurate**, whatever
the project's agents run on, because they go to a client: on two test clients' data Balanced got both wrong
(a figure given the wrong name, a plan that did not add up, a value ten times too large) and Accurate got both
right. It costs about four times the credits of a Balanced answer. A project set to **Fast** keeps Fast for
its answers too: that is a choice of cost over care. Agents' own work (code, posts, planning) follows the
project's model as before. A branch said under a region that is not its own, or "the 9 machines" followed by ten names, is said as
for stations and zones. Two things are not checked for such data: which branches, products or machines are the
largest, and what share of a total they hold. For gas Vajra knows the loss is what a sentence ranks; in a loan book
it cannot tell whether "the largest branches" means by loans or by bad loans. Read those lines against the sheet.
For an answer that goes to a client, prefer the **Accurate** model (the project's model, on its Team page): it
costs about five times as much per answer and, on the test clients, made fewer slips with units and with cuts of
the data than **Balanced**.

**Earlier answers.** A new answer is worked out from the client's data and fresh research. It is told what your
earlier answers in the project concluded (each one's title and recommendation), so that it does not contradict
them unawares, but it is not given their tables or their sources and does not cite them. To build on an earlier
answer, name it in the question: *Turn the answer to #252 into a board deck*, or *Take #264 further: …*. Then the
whole of that answer and its sources are used.

**What an answer used.** The result of an answer ends with about how many credits it used, and the task's history
shows the run and its tokens. A Deep answer uses far more than a Quick one.

## 6. Read the consulting answer

The answer opens under **Documents**, and it is written the way a senior consultant of a top firm writes:

- **Recommendation.** One position in the opening paragraph, with what it is worth. No "it depends".
- **What I heard.** Your question and the client's own target, said back in two or three lines.
- **How I looked at it.** The framework, built for this client: an issue tree with the amount in each branch, and
  a 2x2 that puts the options or the levers in order (what to do first, what later, what to drop).
- **Analysis.** What the client's data shows, with tables where numbers compare.
- **Three scenarios.** The next 12 months, one to three years, eight to ten years: for each, what happens if the
  client follows the recommendation, the main risk, the early sign of it, and what to do then.
- **Risks**, **next steps** for 30 and 90 days with owners, and **assumptions**, listed so you can correct them.
- For improvement work in one of the nine areas with a playbook, also **where it stands today**, **where it
  should be**, **the value in rupees** with its working, **how it is measured**, and **the data still needed**
  from the client.
- **Sources**, numbered.

![A consulting answer](img/09-answer.jpg)

If an answer comes back without one of these parts, the task says which ("It has no section on: three
scenarios"): ask again, or ask for that part. A deck is a separate thing: ask for it once you have read the
answer (step 7). Use **What does it change?**, **Edit**, **Deck** and **PDF** at the top of any document.

## 7. Make the board deck

Ask for a deck in **Consult**, from Maya, or with **Deck** on the answer. The deck starts from **your project's
own documents** (the kick-off notes, the client's data, and the answer you name, such as "the answer to #231")
and uses the web only for outside facts such as benchmarks and rules. Every claim carries a citation, and the
sources it cites are listed at the end. A deck made from an answer keeps that answer's sources.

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

**Where the agents run.** Everything runs on Vajra: consulting answers, decks and campaigns on the hub itself,
and software on Vajra's own runners, each agent in a container of its own that is thrown away when its task ends
(the runners are being switched on: until then a software project's code work waits, and the rest goes ahead).
Nothing runs on your laptop, and the client's code and data never sit on a personal machine. Each agent asks
before anything risky: tests and changes in its own copy go ahead, routine requests such as installing the
project's packages are answered by the project's engineer agent (and once allowed twice, not asked again), and
only what touches secrets, the network or anything outside the project waits for you.

## 11. Follow the work

**Board** shows every task as To do, In progress, In review or Done. Click one to see its history, its pull
request and who reviewed it.

![The board](img/15-board.jpg)

**Team** shows the agents, what each runs on, how many may run at once, the project's model (Fast, Balanced or
Accurate) and who decides what: who merges, who approves a plan.

![The team](img/16-team.jpg)

When something is stuck, Maya says so and names the fix: a task that waits for an agent nobody can run, a
permission that waits for you.

## 12. Usage and plans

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
