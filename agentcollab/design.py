"""The design that goes with a plan: the architecture, the tech stack and why, and the low-level design.

Three project documents. The FDE writes them when it plans a requirement (and again whenever a person
asks); a person reads them beside the plan and approves both, sends them back with what to change, or edits a
document. Every agent then builds from the versions that are current.

A model writes all three in one reply, each under a line of its own, so that what one says fits the others.
The plan's JSON comes last, under its own line: a diagram or an example in a document is full of braces, and
without that line one of them was taken for the plan.
"""

from __future__ import annotations

import re

# key, the document's name, the name architect mode gives the same document, the line it is written under
PARTS = (
    ("architecture", "Architecture", "HLD", "ARCHITECTURE"),
    ("stack", "Tech stack", "ADRs", "TECH STACK"),
    ("detail", "Low-level design", "LLD", "LOW-LEVEL DESIGN"),
    # written when the project needs them: a small change to an existing system leaves them as they are
    ("delivery", "Delivery plan", "Delivery", "DELIVERY PLAN"),
    ("cloud", "Cloud and deployment", "Deployment", "CLOUD AND DEPLOYMENT"),
    ("security", "Security design", "Security", "SECURITY DESIGN"),
    ("api", "API contracts", "API", "API CONTRACTS"),
)
REQUIRED = ("architecture", "stack", "detail")      # a design without one of these is told so; the rest may be absent
KEYS = tuple(p[0] for p in PARTS)
HOLDS = {"architecture": "the system and its parts, with a diagram", "stack": "what is used and why",
         "detail": "modules, data model, interfaces and flows",
         "delivery": "the team, the size of the work, the quality gates, the test strategy and each agent's sandbox",
         "cloud": "the cloud services, the network and how it is deployed",
         "security": "threats, who may do what, secrets and personal data",
         "api": "every interface other teams and systems build against"}
NAMES = {p[0]: p[1] for p in PARTS}
ALSO = {p[0]: p[2] for p in PARTS}
PLAN = "PLAN"
SUMMARY = "SUMMARY"           # a design on its own ends with a few words about itself
NO_CHANGE = "(no change)"
LONGEST = 60_000            # characters of one document: more is a model that did not stop

_MARK = re.compile(r"^[ \t>#*_`]*={2,}[ \t]*(?P<name>[A-Za-z][A-Za-z \-]*?)[ \t]*={2,}[ \t*_`]*$", re.M)
_NAMES = {re.sub(r"[^a-z]", "", p[3].lower()): p[0] for p in PARTS}
_NAMES.update({"hld": "architecture", "highleveldesign": "architecture", "techstack": "stack",
               "technologystack": "stack", "lld": "detail", "lowleveldesign": "detail", "plan": PLAN,
               "delivery": "delivery", "deployment": "cloud", "cloud": "cloud", "clouddeployment": "cloud",
               "security": "security", "api": "api", "apicontract": "api", "apis": "api",
               "summary": PLAN})
_FENCE = re.compile(r"^(?P<ticks>```+)[ \t]*(?:markdown|md)[ \t]*\n(?P<body>.*)\n(?P=ticks)[ \t]*$", re.S | re.I)
_DIAGRAM = re.compile(r"^```+[ \t]*mermaid[ \t]*\n(.*?)^```+[ \t]*$", re.S | re.M)
_UNCHANGED = re.compile(r"^[\s(\[*_`]*(no|not)[ \-]?(change|changes|changed)\b[^\n]{0,80}$", re.I)


def split(reply: str) -> tuple[dict[str, str], str]:
    """A reply cut at its lines `=== NAME ===`: the documents by key, and what stands under `=== PLAN ===`
    (the whole reply, when it has no such lines: a plan alone, as every planner wrote before)."""
    marks = [(m, _NAMES.get(re.sub(r"[^a-z]", "", m.group("name").lower()))) for m in _MARK.finditer(reply or "")]
    marks = [(m, key) for m, key in marks if key]
    if not marks:
        return {}, reply or ""
    parts: dict[str, str] = {}
    rest = ""
    for i, (m, key) in enumerate(marks):
        body = reply[m.end():marks[i + 1][0].start() if i + 1 < len(marks) else len(reply)]
        if key == PLAN:
            rest = body
        elif len(clean(body)) > len(parts.get(key, "")):    # said twice (once in passing): the one written out
            parts[key] = clean(body)
    if PLAN not in {key for _, key in marks}:
        rest = reply[:marks[0][0].start()]      # a plan written before the documents
    return parts, rest


def find(artifacts: list[dict]) -> dict[str, dict]:
    """Which of a project's documents are its design: by key, the document of that name, or the one FDE
    mode made for the same thing (HLD, ADRs, LLD)."""
    by_name = {a["name"].strip().lower(): a for a in artifacts if a.get("kind") != "skill"}
    found = {}
    for key in KEYS:
        art = by_name.get(NAMES[key].lower()) or by_name.get(ALSO[key].lower())
        if art:
            found[key] = art
    return found


def clean(text: str) -> str:
    """One document as it is kept: without the code fence a model wraps a whole document in, and not endless."""
    text = (text or "").strip()
    wrapped = _FENCE.match(text)
    if wrapped and wrapped.group("body").count("```") % 2 == 0:     # its own fences are whole inside the wrapper
        text = wrapped.group("body").strip()
    return text[:LONGEST]


def unchanged(text: str) -> bool:
    """A document its author left as it is: nothing under its line, or the words for it."""
    text = (text or "").strip()
    return not text or bool(_UNCHANGED.match(text))


def diagrams(text: str) -> list[str]:
    """The Mermaid diagrams in a document, as written."""
    return [d.strip() for d in _DIAGRAM.findall(text or "") if d.strip()]


def missing(parts: dict[str, str], have: set[str] | frozenset[str] = frozenset()) -> list[str]:
    """The names of the documents a reply should have brought and did not: those that do not exist yet
    (`have`: the keys of those that do) and are not written in it."""
    return [NAMES[k] for k in REQUIRED if k not in have and unchanged(parts.get(k, ""))]


def notes(parts: dict[str, str]) -> list[str]:
    """What a person should know about a design before reading it: a document without the diagram it is for."""
    said = []
    for key, what in (("architecture", "a diagram of the system"), ("detail", "a diagram of its modules or flows")):
        if not unchanged(parts.get(key, "")) and not diagrams(parts[key]):
            said.append(f"{NAMES[key]} has no diagram: it was asked for {what}")
    if not unchanged(parts.get("stack", "")) and "|" not in parts["stack"]:
        said.append(f"{NAMES['stack']} has no table of choices and reasons")
    return said


DOCUMENTS = f"""\
=== ARCHITECTURE ===
The high-level design. Start with one Mermaid flowchart of the whole system: the people and outside systems, \
the parts that run (apps, services, jobs), where data is kept, and what talks to what. Then short sections: \
what each part is for; how the main journeys go through them (a second diagram where it helps); how it is run \
and deployed; how it fails and recovers; security (who may do what, where secrets and personal data are).
=== TECH STACK ===
One table, `| Layer | Choice | Why this one | What else was looked at |`, a row for each choice: language and \
runtime, framework, data store, queue, front end, tests, CI/CD, hosting, monitoring, every library that \
matters. "Why" is a reason from this project (its load, its team, its cost, what the repository already \
uses), not a general virtue. Under the table: what was left out on purpose, and what to look at again and when.
=== LOW-LEVEL DESIGN ===
For the parts this work touches: the modules and what each is responsible for (a Mermaid classDiagram or \
flowchart); the data model (a Mermaid erDiagram: entities, keys, relations); the interfaces (endpoints or \
functions with inputs, outputs and errors, as a table); a Mermaid sequenceDiagram for each main flow; the rules \
for errors, retries, idempotency and concurrency.

Four more, each under its own line, when this work needs them (a new project needs all four; a change that \
touches none of what one says leaves it out). Keep each to what a person reads in a few minutes: tables first.
=== DELIVERY PLAN ===
How it gets built. The team as a table, `| Role | How many | Why |`: which roles from the plan's "team" and \
why that many, with a tech lead who reviews every pull request when there are more than a handful of tasks. The \
size of the work: tasks per role and the changed lines you gave them, summed. The quality gates CI holds \
(lint and format, static analysis, security scan, tests, a coverage floor; name the tools, for example ruff, \
pylint, bandit, SonarQube where the project has one). The test strategy: what is written test-first, what is \
behaviour-driven (Given/When/Then), the QA plan from unit to end-to-end, and what a release must pass. The \
sandbox each agent works in: one Docker Compose file that stands in for every outside service (for a cloud, its \
emulator: LocalStack for AWS, Azurite and the Azure emulators, the Google Cloud emulators), and the project \
skills each role needs. What only a person decides: list it, so everything else stays with the FDE and \
the tech lead.
=== CLOUD AND DEPLOYMENT ===
Where it runs. Which cloud and why (AWS, Azure, Google Cloud, or none), then a table \
`| Need | Service | Size or tier | Why | Its stand-in in the sandbox |`: compute, GPUs where a model needs them, \
data stores, queues, storage, identity, secrets, observability. One Mermaid flowchart of the network: the \
networks and subnets, what is public and what is private, the way in from the internet, the way out, and which \
part may talk to which. The environments (preview, staging, production), how a release goes out and how it is \
taken back, and a rough monthly cost with what drives it.
=== SECURITY DESIGN ===
What could go wrong and what stops it: a table `| Threat | Where | What stops it | How it is tested |` for this \
system (not a general list). Who may do what (roles and permissions as a table), how people and services \
prove who they are, where secrets live and how they rotate, what personal or regulated data there is, where it \
is kept, masked and deleted, what is logged for audit, and which rules apply (name them).
=== API CONTRACTS ===
Every interface another team or system builds against, for people outside this team to review: for each, its \
purpose, its version and how versions change, then a table \
`| Method and path (or event) | Request | Response | Errors | Who may call it |`, with one example of a request \
and a response. Mark what is new, what changes and what must not break.

Rules for the documents:
- Each begins under a line that reads exactly as above (`=== ARCHITECTURE ===` and so on) and ends where the \
next line of that form begins. Write them in Markdown.
- A diagram is Mermaid in a fenced block that opens with ```mermaid. Keep labels short; put a label that has \
brackets or punctuation in double quotes; no HTML and no colours or styles (the reader's theme draws them); at \
most about 15 boxes in a diagram, two diagrams rather than a crowded one.
- Name what is real in this project: its modules, tables, endpoints, services. No placeholders, no generic advice.
- What the people of this project decided holds: the requirement, their documents, the decisions in your \
brief. Where you depart from one of them, say so and why.
- A document that exists already and that this work does not change: write `{NO_CHANGE}` under its line.
"""

WITH_A_PLAN = (
    "First the design, then the plan. The design is three documents, and up to four more when the work needs "
    "them, that the people of this project read and approve together with the plan, and that every agent then "
    "builds from. If this folder holds the project's "
    "code, read it before you write: say what is there, then what this requirement adds or changes.\n\n"
    + DOCUMENTS)

ON_ITS_OWN = (
    "Write the design of this project: three documents, and up to four more when it needs them, that its people "
    "read, change and approve, and that every agent then builds from. Read the code in this folder before you "
    "write (the README, how the package "
    "is laid out, the main modules, the configuration and the CI files) and the project's documents below: "
    "the design says what is built and what is planned, and marks which is which.\n\n" + DOCUMENTS)


def in_repo(project: str, docs: dict[str, dict], texts: dict[str, str], by: str, when: str) -> dict[str, str]:
    """The design as files of the project's repository: docs/design/<key>.md, each with YAML front matter a
    program can read (what it is, its version, who approved it and when) over the Markdown a person reads.
    `docs`: {key: artifact}, `texts`: {key: the text of its current version}."""
    out = {}
    for key, art in docs.items():
        if key not in texts:
            continue
        front = [f"title: {NAMES.get(key, art['name'])}", f"project: {project}", f"document: {key}",
                 f"version: {art['current_version']}", "status: approved", f"approved_by: {by}",
                 f"approved_at: {when}", f"source: AgentCollab document {art['id']}"]
        out[f"docs/design/{key}.md"] = "---\n" + "\n".join(front) + "\n---\n\n" + texts[key].strip() + "\n"
    readme = ["# Design", "", f"The design of {project}, as approved in AgentCollab. Change it there: a new approved "
              "version comes here as a pull request.", "", "| Document | Version |", "|---|---|"]
    readme += [f"| [{NAMES.get(k, docs[k]['name'])}]({k}.md) | {docs[k]['current_version']} |"
               for k in docs if k in texts]
    if out:
        out["docs/design/README.md"] = "\n".join(readme) + "\n"
    return out
