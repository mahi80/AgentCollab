"""The design that goes with a plan: the architecture, the tech stack and why, the low-level design. CardFlow was
planned and nearly built with none of them written down: the plan was a list of tasks, and what the tasks added
up to was in the architect's head for one run. Its person asked for them, and to be able to change them."""

import base64
import hashlib
import re
from pathlib import Path

import httpx
import pytest

import agentcollab
from agentcollab import design, docview
from agentcollab.sdk import Client, HubError
from agentcollab.worker import Worker, _extract_json

from .conftest import ADMIN
from .test_staffing import stand_in

STATIC = Path(agentcollab.__file__).parent / "static"
HX = {"HX-Request": "true"}

ARCH = """# Architecture

```mermaid
flowchart LR
  U[Shopper] --> W[Web shop]
  W --> A[Orders API]
  A --> D[(PostgreSQL)]
```

The Orders API is the only thing that writes orders."""
STACK = """| Layer | Choice | Why this one | What else was looked at |
|---|---|---|---|
| API | FastAPI | the team writes Python and the repository is one | Flask |
| Data | PostgreSQL | orders need transactions | SQLite |"""
LLD = """## Modules

```mermaid
sequenceDiagram
  Web shop->>Orders API: POST /orders
  Orders API->>PostgreSQL: insert order
```

`POST /orders` answers 201 with the order, or 409 when the cart changed."""
TASKS = [{"key": "t1", "title": "Orders API", "requires": ["code"]},
         {"key": "t2", "title": "Order page", "depends_on": ["t1"]}]


def _shop(admin, hub, name="arch"):
    admin.create_workspace("shop", "mahi80/shop")
    arch = Client(hub, admin.register(name, "claude-code", roles=["architect"], workspaces=["shop"])["token"],
                  workspace="shop")
    arch.join("shop")
    return arch


def _docs(admin):
    return {a["name"]: a for a in admin.artifacts("shop")}


def _pending(admin, kind="plan"):
    return next(a for a in admin.approvals("pending") if a["kind"] == kind)


def _planned(admin, arch, title="Take orders", **parts):
    t = admin.new_requirement("shop", title)
    arch.claim(task_id=t["id"])
    arch.submit_plan(t["id"], "API first", TASKS, design=parts or None)
    return t


def test_a_plan_brings_its_design_and_one_approval_decides_both(admin, hub):
    arch = _shop(admin, hub)
    t = _planned(admin, arch, architecture=ARCH, stack=STACK, detail=LLD)
    ask = _pending(admin)
    assert "📐 Design: Architecture (new), Tech stack (new), Low-level design (new)" in ask["detail"]
    assert "⚠️" not in ask["detail"]
    docs = _docs(admin)
    assert set(docs) == {"Architecture", "Tech stack", "Low-level design"}
    assert all(d["kind"] == "spec" and d["current_version"] is None and d["pending"] == 1 for d in docs.values())
    assert admin.artifact_text(docs["Architecture"]["id"])["text"] == ARCH       # read before anybody approved it
    assert "## Design" not in admin.brief("shop")                               # and nobody builds from it yet
    assert not [a for a in admin.approvals("pending") if a["kind"] == "artifact"]   # one question, not four

    admin.decide(ask["id"], True)
    docs = _docs(admin)
    assert all(d["current_version"] == 1 and d["pending"] == 0 for d in docs.values())
    said = [m["text"] for m in admin.messages("shop")]
    assert any(m.startswith(f"📐 The design that came with plan #{t['id']} is current: Architecture v1; "
                            "Tech stack v1; Low-level design v1.") for m in said)
    work = next(x for x in admin.tasks() if x["title"] == "Orders API")
    brief = admin.brief(task_id=work["id"])
    assert "## Design (what this project builds: read the part your task touches" in brief
    assert f"- {docs['Tech stack']['id']}: Tech stack v1 (what is used and why)" in brief
    assert "a person changes the design, a task does not" in brief
    assert not [x for x in admin.tasks() if x["kind"] == "change"]      # the plan was written with it: no change


def test_sent_back_its_author_is_told_what_the_person_said(admin, hub, tmp_path):
    """A plan a person rejected went back to a planner that was started with the same prompt as before: what
    the person had typed was in the room and in the task's notes, and in nothing the planner read."""
    arch = _shop(admin, hub)
    reply = (f"=== ARCHITECTURE ===\n{ARCH}\n=== TECH STACK ===\n{STACK}\n=== LOW-LEVEL DESIGN ===\n{LLD}\n"
             '=== PLAN ===\n{"summary": "API first", "tasks": [{"key": "t1", "title": "Orders API"}]}')
    command, asked = stand_in(tmp_path, reply)
    worker = Worker(client=arch, command=command, workspace="shop", poll_wait=0, log=lambda *_: None)
    t = admin.new_requirement("shop", "Take orders")
    worker.step(wait=0)
    first = asked.read_text(encoding="utf-8")
    assert "sent it back" not in first
    admin.decide(_pending(admin)["id"], False, "Use MySQL, we run it already. Keep the rest.")
    docs = _docs(admin)
    assert all(d["current_version"] is None and d["pending"] == 0 for d in docs.values())    # turned down with it
    assert admin.task(t["id"])["plan"]["sent_back"] == [
        {"by": "mahi", "reason": "Use MySQL, we run it already. Keep the rest."}]

    asked.write_text("")
    worker.step(wait=0)
    again = asked.read_text(encoding="utf-8")
    assert "A person read your earlier version and sent it back." in again
    assert "- mahi: Use MySQL, we run it already. Keep the rest." in again
    assert "Your earlier plan (change what they asked for, keep the rest):\nAPI first\n- t1: Orders API" in again
    assert (f"### THE DESIGN, TECH STACK: your earlier version, which a person sent back (artifact "
            f"{docs['Tech stack']['id']}, v1)\n{STACK}") in again
    ask = _pending(admin)
    assert "Tech stack (new)" in ask["detail"]                  # v1 was never current
    admin.decide(ask["id"], True)
    docs = _docs(admin)
    assert all(d["current_version"] == 2 for d in docs.values())
    assert [v["status"] for v in admin.artifact(docs["Tech stack"]["id"])["versions"]] == ["rejected", "current"]


def test_a_document_left_as_it_is_gets_no_new_version(admin, hub):
    arch = _shop(admin, hub)
    _planned(admin, arch, architecture=ARCH, stack=STACK, detail=LLD)
    admin.decide(_pending(admin)["id"], True)
    _planned(admin, arch, "Refunds", architecture=ARCH + "\n\nRefunds go through the Orders API too.",
             stack="(no change)", detail=LLD + "\n")                 # one changed, one waved through, one copied
    ask = _pending(admin)
    assert "📐 Design: Architecture (v1 → v2)\nunchanged: Tech stack, Low-level design" in ask["detail"]
    docs = _docs(admin)
    assert (docs["Architecture"]["pending"], docs["Tech stack"]["pending"], docs["Low-level design"]["pending"]) \
        == (1, 0, 0)
    admin.decide(ask["id"], True)
    docs = _docs(admin)
    assert [docs[n]["current_version"] for n in ("Architecture", "Tech stack", "Low-level design")] == [2, 1, 1]


def test_a_version_a_person_wrote_meanwhile_stays(admin, hub):
    arch = _shop(admin, hub)
    t = _planned(admin, arch, architecture=ARCH, stack=STACK, detail=LLD)
    docs = _docs(admin)
    mine = STACK.replace("PostgreSQL", "MySQL").replace("SQLite", "PostgreSQL")
    admin.propose_version(docs["Tech stack"]["id"], text=mine, summary="we run MySQL")     # a person: current at once
    admin.decide(_pending(admin)["id"], True)
    docs = _docs(admin)
    assert docs["Tech stack"]["current_version"] == 2 and docs["Architecture"]["current_version"] == 1
    assert admin.artifact_text(docs["Tech stack"]["id"])["text"] == mine
    assert [v["status"] for v in admin.artifact(docs["Tech stack"]["id"])["versions"]] == ["rejected", "current"]
    said = [m["text"] for m in admin.messages("shop")]
    assert any(f"plan #{t['id']} is current: Architecture v1; Tech stack stays at v2, which a person wrote after "
               "v1 was proposed; Low-level design v1." in m for m in said)


def test_a_plan_that_came_without_its_design_says_so(admin, hub):
    arch = _shop(admin, hub)
    _planned(admin, arch, stack="FastAPI and PostgreSQL, because.")
    ask = _pending(admin)
    assert "📐 Design: Tech stack (new)" in ask["detail"]
    assert ("⚠️ No Architecture / Low-level design came with this plan: send it back to ask for it, or ask for the "
            "design under Docs.") in ask["detail"]
    assert "⚠️ Tech stack has no table of choices and reasons" in ask["detail"]
    admin.decide(ask["id"], True)                               # a person may take it as it is
    assert _docs(admin)["Tech stack"]["current_version"] == 1


def test_architect_modes_documents_are_the_same_documents(admin, hub):
    arch = _shop(admin, hub)
    hld = admin.add_artifact("HLD", "spec", "shop", text="# High-level design\nOne service.")
    _planned(admin, arch, architecture=ARCH, stack=STACK, detail=LLD)
    ask = _pending(admin)
    assert "📐 Design: HLD (v1 → v2), Tech stack (new), Low-level design (new)" in ask["detail"]
    assert "Architecture" not in _docs(admin)                   # not a second document for the same thing
    admin.decide(ask["id"], True)
    assert admin.artifact_text(hld["id"])["text"] == ARCH


def test_the_design_on_its_own(admin, agent, hub):
    arch = _shop(admin, hub)
    coder = agent("qwen", "qwen-code", ["code"], workspaces=["shop"])
    t = admin.ask_design("shop", "The queue worries me:\nshow where orders wait, and say why not Kafka.")
    assert t["kind"] == "design" and t["requires"] == ["plan"] and t["workspace"] == "shop"
    assert t["title"] == "Design: The queue worries me: show where orders wait, and say why not Kafka."
    assert "What mahi wants looked at or changed:\nThe queue worries me:" in t["detail"]
    with pytest.raises(HubError, match=f"design task #{t['id']} of shop is under way"):
        admin.ask_design("shop")
    with pytest.raises(HubError, match="a lead or an admin asks for the design|only a person"):
        arch.ask_design("shop")
    with pytest.raises(HubError, match="needs capabilities"):
        coder.claim(task_id=t["id"])
    arch.claim(task_id=t["id"])
    with pytest.raises(HubError, match="at least one of its documents"):
        arch.submit_design(t["id"], {"stack": "(no change)", "notes": "x"})
    arch.submit_design(t["id"], {"architecture": ARCH, "stack": STACK, "detail": LLD}, "Orders wait in one table.")
    ask = _pending(admin, "design")
    assert ask["action"] == "Approve the design of shop" and ask["detail"].startswith("Orders wait in one table.")
    assert admin.task(t["id"])["status"] == "review"

    admin.decide(ask["id"], False, "Say why not Kafka in the table, not under it.")
    back = admin.task(t["id"])
    assert back["status"] == "claimed" and back["plan"]["sent_back"][0]["reason"].startswith("Say why not Kafka")
    arch.submit_design(t["id"], {"architecture": ARCH, "stack": STACK + "\n| Queue | a table | one writer | Kafka |",
                                 "detail": LLD}, "Kafka is in the table now.")
    admin.decide(_pending(admin, "design")["id"], True)
    done = admin.task(t["id"])
    assert done["status"] == "done" and done["result"].startswith("approved by mahi: Architecture v2; Tech stack v2")
    assert all(d["current_version"] == 2 for d in _docs(admin).values())
    assert not [x for x in admin.tasks() if x["kind"] == "change"]      # it says what is; it changes no plan
    assert any(m["text"].startswith("📐 The design of shop is current: Architecture v2;")
               for m in admin.messages("shop"))

    again = admin.ask_design("shop")                    # asked again with nothing to add: brought up to date
    assert again["title"] == "Design: revise the architecture, tech stack and low-level design"
    arch.claim(task_id=again["id"])
    same = {k: admin.artifact_text(d["id"])["text"] for k, d in
            zip(design.REQUIRED, (_docs(admin)[n] for n in ("Architecture", "Tech stack", "Low-level design")),
                strict=True)}
    got = arch.submit_design(again["id"], same, "The code has not moved.")
    assert got["status"] == "done" and got["result"] == "the design stands as it is: The code has not moved."
    assert not [a for a in admin.approvals("pending") if a["kind"] == "design"]


def test_a_worker_that_does_not_know_design_tasks_is_not_given_one(admin, hub):
    """A worker takes a task of a kind it has never heard of for ordinary work: it would let its agent loose on
    the folder it runs in and report whatever came of it as done."""
    arch = _shop(admin, hub)
    t = admin.ask_design("shop")
    for said in ("0.27.2", None):
        old = Client(hub, arch.token, workspace="shop")
        if said:
            old.http.headers["X-Version"] = said
        else:
            del old.http.headers["X-Version"]
        assert old.claim() is None
        with pytest.raises(HubError, match="is a design task: it needs AgentCollab 0.28.0 or later where it is taken"):
            old.claim(task_id=t["id"])
    why = [m["text"] for m in admin.messages("shop") if m["text"].startswith(f"⏳ Task #{t['id']} Design:")]
    assert len(why) == 1 and "waits: arch runs AgentCollab 0.27.2, and a design task needs 0.28.0" in why[0]
    assert "hub: arch asked for work and was not given this: it runs AgentCollab 0.27.2" in \
        admin.task(t["id"])["progress"]
    plan = admin.new_requirement("shop", "Take orders")
    assert old.claim()["id"] == plan["id"]              # what it knows, it still gets
    assert arch.claim()["id"] == t["id"]


def test_the_planner_writes_the_design_before_the_plan(admin, hub, tmp_path):
    arch = _shop(admin, hub)
    admin.add_artifact("BRD", "brd", "shop", text="Shoppers order online.")
    reply = ("I read the repository.\n\n=== ARCHITECTURE ===\n" + ARCH + '\n\nAn order is `{"id": 1, "tasks": []}`.'
             "\n\n## === TECH STACK ===\n```markdown\n" + STACK + "\n```\n\n=== LOW-LEVEL DESIGN ===\n" + LLD +
             '\n\n**=== PLAN ===**\n```json\n{"summary": "API first", "tasks": [{"key": "t1", "title": "Orders API", '
             '"role": "backend"}]}\n```\n')
    command, asked = stand_in(tmp_path, reply)
    worker = Worker(client=arch, command=command, workspace="shop", poll_wait=0, log=lambda *_: None)
    t = admin.new_requirement("shop", "Take orders")
    worker.step(wait=0)
    prompt = asked.read_text(encoding="utf-8")
    for line in ("=== ARCHITECTURE ===", "=== TECH STACK ===", "=== LOW-LEVEL DESIGN ===", "=== PLAN ===",
                 "| Layer | Choice | Why this one | What else was looked at |", "opens with ```mermaid",
                 "First the design, then the plan.", "### BRD: BRD (artifact"):
        assert line in prompt, line
    assert prompt.index("=== LOW-LEVEL DESIGN ===") < prompt.index("=== PLAN ===") < prompt.index('{"summary"')
    plan = admin.task(t["id"])["plan"]
    assert [x["title"] for x in plan["tasks"]] == ["Orders API"]        # not the example in the architecture
    docs = _docs(admin)
    assert admin.artifact_text(docs["Tech stack"]["id"])["text"] == STACK       # without the fence around it
    assert admin.artifact_text(docs["Architecture"]["id"])["text"].endswith('`{"id": 1, "tasks": []}`.')
    assert "⚠️" not in _pending(admin)["detail"]

    admin.decide(_pending(admin)["id"], True)
    asked.write_text("")
    admin.new_requirement("shop", "Refunds")
    worker.step(wait=0)                                 # the next plan is written with the design in front of it
    prompt = asked.read_text(encoding="utf-8")
    assert (f"### THE DESIGN, ARCHITECTURE: Architecture (artifact {docs['Architecture']['id']}, v1)\n# Architecture"
            in prompt)
    assert prompt.index("### THE DESIGN, LOW-LEVEL DESIGN") < prompt.index("### BRD: BRD")
    assert "## Design (what this project builds" not in prompt       # once, and whole: not as a list to go and read


def test_a_plan_that_comes_alone_is_asked_for_once_more_and_then_goes_up(admin, hub, tmp_path):
    arch = _shop(admin, hub)
    command, _ = stand_in(tmp_path, '{"summary": "API first", "tasks": [{"key": "t1", "title": "Orders API"}]}')
    worker = Worker(client=arch, command=command, workspace="shop", poll_wait=0, log=lambda *_: None)
    t = admin.new_requirement("shop", "Take orders")
    worker.step(wait=0)
    back = admin.task(t["id"])
    assert back["status"] == "open" and not back["plan"]
    assert ("the reply has a plan and not the design that goes with it: Architecture, Tech stack, Low-level design"
            in back["progress"])
    worker.step(wait=0)                                 # the same again: a plan a person can read beats none
    assert admin.task(t["id"])["status"] == "review"
    assert "⚠️ No Architecture / Tech stack / Low-level design came with this plan" in _pending(admin)["detail"]


def test_a_design_the_hubs_host_turns_away_does_not_take_the_plan_with_it(admin, hub, tmp_path):
    """A design quotes commands and queries. A firewall in front of the hub turned such requests away before
    (CardFlow's #166), and the hub never heard of them."""
    from .test_host_in_the_way import _firewalled
    arch = _shop(admin, hub)
    reply = (f"=== ARCHITECTURE ===\n{ARCH}\n\nDeploy with `docker build . && docker push`.\n=== TECH STACK ===\n"
             f"{STACK}\n=== LOW-LEVEL DESIGN ===\n{LLD}\n"
             '=== PLAN ===\n{"summary": "API first", "tasks": [{"key": "t1", "title": "Orders API"}]}')
    command, _ = stand_in(tmp_path, reply)
    logged = []
    worker = Worker(client=arch, command=command, workspace="shop", poll_wait=0, log=logged.append)
    tried = _firewalled(arch, "submit_plan")
    t = admin.new_requirement("shop", "Take orders")
    worker.step(wait=0)
    plan = admin.task(t["id"])
    assert plan["status"] == "review" and len(tried) == 2          # the plan went up: once more, without the design
    assert plan["plan"]["summary"].startswith("API first\n\n(The design written with this plan could not be "
                                              "delivered: the hub's host turned it away before the hub saw it, "
                                              "HTTP 403, cf-ray a64109e89de43ef1. Its text is in the worker's log on ")
    assert "⚠️ No Architecture / Tech stack / Low-level design came with this plan" in _pending(admin)["detail"]
    assert any("docker build . && docker push" in line and "=== Architecture ===" in line for line in logged)


def test_long_documents_are_cut_to_what_the_cli_can_be_handed(admin, hub, tmp_path, monkeypatch):
    """Where a program is started with at most 24,000 bytes (Windows), a long BRD made every plan "too long
    for this machine", and with the design in the prompt as well every plan after the first would have been."""
    import agentcollab.worker as worker_module
    arch = _shop(admin, hub)
    brd = admin.add_artifact("BRD", "brd", "shop", text="Shoppers order online. " * 2000)      # 46,000 characters
    reply = (f"=== ARCHITECTURE ===\n{ARCH}\n=== TECH STACK ===\n{STACK}\n=== LOW-LEVEL DESIGN ===\n{LLD}\n"
             '=== PLAN ===\n{"summary": "API first", "tasks": [{"key": "t1", "title": "Orders API"}]}')
    command, asked = stand_in(tmp_path, reply)
    monkeypatch.setattr(worker_module, "PROMPT_LIMIT", 24_000)
    worker = Worker(client=arch, command=command, workspace="shop", poll_wait=0, log=lambda *_: None)
    t = admin.new_requirement("shop", "Take orders")
    worker.step(wait=0)
    prompt = asked.read_text(encoding="utf-8")
    assert admin.task(t["id"])["status"] == "review" and len(prompt.encode()) < 24_000
    assert f"[… 38,000 more characters: read_artifact({brd['id']}, offset=8000)]" in prompt
    assert "=== PLAN ===" in prompt                     # what it is asked for is whole; only the documents give way


def test_a_design_its_agent_handed_in_itself_is_not_written_again(admin, hub, tmp_path):
    """CardFlow's first design: the architect's Claude Code has the hub's tools, called submit_design itself and
    answered its worker "I submitted the three design documents". The worker found no document in that answer,
    reported that none was produced, and the task was open again, to be written a second time, with its
    approval still waiting for a person."""
    arch = _shop(admin, hub)
    command, _ = stand_in(tmp_path, "I submitted the three design documents. They wait for a person.")
    logged = []
    worker = Worker(client=arch, command=command, workspace="shop", poll_wait=0, log=logged.append)
    ran = worker.run_cli

    def with_the_tool(prompt, *a, **kw):            # the agent, while it runs, hands the design in
        arch.submit_design(kw["task_id"], {"architecture": ARCH, "stack": STACK, "detail": LLD}, "One service.")
        return ran(prompt, *a, **kw)
    worker.run_cli = with_the_tool
    t = admin.ask_design("shop")
    assert "submit_design" not in t["detail"]       # a worker's agent is not sent to the tool: the worker hands in
    worker.step(wait=0)
    now = admin.task(t["id"])
    assert now["status"] == "review" and "could not produce" not in (now["progress"] or "") + (now["result"] or "")
    assert len([a for a in admin.approvals("pending") if a["kind"] == "design"]) == 1
    assert any("its agent handed it in itself" in line for line in logged)
    assert all(d["pending"] == 1 for d in _docs(admin).values())        # one proposal each, not two

    # a laptop that has not updated yet still says so: the hub keeps the task where it is
    said = arch.complete(t["id"], "could not produce the design: I submitted the three design documents", "open")
    assert said["status"] == "review" and admin.task(t["id"])["status"] == "review"
    assert "arch, after handing it in: could not produce the design" in admin.task(t["id"])["progress"]
    worker.step(wait=0)                             # and nobody takes it up again
    assert len([a for a in admin.approvals("pending") if a["kind"] == "design"]) == 1
    admin.decide(_pending(admin, "design")["id"], True)
    assert admin.task(t["id"])["status"] == "done"


def test_a_plan_its_agent_handed_in_itself_stays_handed_in(admin, hub, tmp_path):
    arch = _shop(admin, hub)
    command, _ = stand_in(tmp_path, "The plan is submitted and waits for approval.")
    worker = Worker(client=arch, command=command, workspace="shop", poll_wait=0, log=lambda *_: None)
    ran = worker.run_cli

    def with_the_tool(prompt, *a, **kw):
        arch.submit_plan(kw["task_id"], "API first", TASKS, design={"architecture": ARCH, "stack": STACK,
                                                                    "detail": LLD})
        return ran(prompt, *a, **kw)
    worker.run_cli = with_the_tool
    t = admin.new_requirement("shop", "Take orders")
    worker.step(wait=0)
    assert admin.task(t["id"])["status"] == "review" and "could not produce" not in admin.task(t["id"])["progress"]
    assert len([a for a in admin.approvals("pending") if a["kind"] == "plan"]) == 1


def test_a_worker_answers_a_design_task(admin, hub, tmp_path):
    arch = _shop(admin, hub)
    reply = (f"=== ARCHITECTURE ===\n{ARCH}\n=== TECH STACK ===\n{STACK}\n=== LOW-LEVEL DESIGN ===\n(no change)\n"
             "=== SUMMARY ===\nOne service and one database. I could not see how it is deployed.")
    command, asked = stand_in(tmp_path, reply)
    worker = Worker(client=arch, command=command, workspace="shop", poll_wait=0, log=lambda *_: None)
    t = admin.ask_design("shop", "Is one database enough?")
    worker.step(wait=0)
    prompt = asked.read_text(encoding="utf-8")
    assert f"Design task #{t['id']}: Design: Is one database enough?" in prompt
    assert "Write the design of this project: three documents" in prompt and "=== SUMMARY ===" in prompt
    assert "=== PLAN ===" not in prompt
    ask = _pending(admin, "design")
    assert ask["detail"].startswith("One service and one database. I could not see how it is deployed.")
    assert "📐 Design: Architecture (new), Tech stack (new)" in ask["detail"]
    assert "⚠️ No Low-level design came with this design" in ask["detail"]


def test_a_reply_is_cut_at_its_lines():
    parts, rest = design.split("=== ARCHITECTURE ===\nA\n=== tech stack ===\n\nB\n\n=== Low-Level Design ===\nC\n"
                               "=== PLAN ===\n{}")
    assert parts == {"architecture": "A", "stack": "B", "detail": "C"} and rest.strip() == "{}"
    assert design.split('{"tasks": []}') == ({}, '{"tasks": []}')              # a plan alone, as before
    parts, rest = design.split("Here: === ARCHITECTURE ===, then the rest.\n=== ARCHITECTURE ===\n# A\n== Notes ==\nx")
    assert parts == {"architecture": "# A\n== Notes ==\nx"} and rest.startswith("Here:")
    assert design.missing({"architecture": "A", "stack": " (no change) "}, {"detail"}) == ["Tech stack"]
    assert design.unchanged("No changes.") and design.unchanged("") and not design.unchanged("No change here.\nBut:")
    assert design.diagrams(ARCH) == ["flowchart LR\n  U[Shopper] --> W[Web shop]\n  W --> A[Orders API]\n"
                                    "  A --> D[(PostgreSQL)]"]
    assert design.notes({"architecture": "words", "stack": STACK, "detail": LLD}) == [
        "Architecture has no diagram: it was asked for a diagram of the system"]
    assert _extract_json('An order is {"id": 1}. {"tasks": [1]}', having="tasks") == {"tasks": [1]}
    assert _extract_json('{"plan": {"tasks": [2]}}', having="tasks") == {"tasks": [2]}
    assert _extract_json('{"id": 1}') == {"id": 1} and _extract_json('{"id": 1}', having="tasks") is None


# ---------- reading it: a page, with its diagrams as pictures ----------
HOSTILE = """# Architecture

<script>alert(1)</script> and <img src=x onerror=alert(2)>.

```mermaid
flowchart LR
  A["<b>Shop</b>"] --> B[(Orders)]
```

| Layer | Choice |
|---|---|
| API | `FastAPI` |

[the site](https://example.com) [no](javascript:alert(3)) ![a picture](https://elsewhere.example/p.png?orders=42)
"""


def test_a_document_is_drawn_and_nothing_in_it_runs():
    page = str(docview.page(HOSTILE, "Architecture.md", "Architecture"))
    assert page.startswith('<div class="doc"><p>&lt;script&gt;alert(1)&lt;/script&gt;')     # its title is above it
    assert '<figure class="diagram"><pre class="diagram-src" tabindex="0">flowchart LR\n' in page
    assert "A[&#34;&lt;b&gt;Shop&lt;/b&gt;&#34;] --&gt; B[(Orders)]</pre></figure>" in page    # a diagram stays text
    assert '<div class="tablewrap"><table class="grid">' in page and "<td><code>FastAPI</code></td>" in page
    assert '<a href="https://example.com" target="_blank" rel="noopener noreferrer nofollow">the site</a>' in page
    for runs in ("<script", "<img", "onerror=alert(2)>", 'href="javascript', "<b>"):
        assert runs not in page, runs
    assert 'src="https://elsewhere' not in page             # a picture's address is never fetched by the reader
    assert str(docview.page("a <b>\nline two", "notes.txt")) == '<pre class="doc-plain">a &lt;b&gt;\nline two</pre>'
    assert "<h1>Other</h1>" in str(docview.page("# Other\ntext", "x.md", "Architecture"))     # only a repeat goes


def test_the_frame_that_draws_diagrams_can_reach_nothing(hub):
    """A diagram's text was written by a model, perhaps from a file somebody planted. It is drawn where there is
    no cookie of the hub and no page to reach into, and shown as an image, in which nothing runs."""
    frame = httpx.get(f"{hub}/ui/diagram-frame")                    # no session: the frame has none to send
    assert frame.status_code == 200
    policy = frame.headers["content-security-policy"]
    assert policy.startswith("sandbox allow-scripts; default-src 'none'; script-src ")
    assert "allow-same-origin" not in policy and "connect-src" not in policy and "'unsafe-eval'" not in policy
    scripts = re.findall(r'<script src="([^"]+)"', frame.text)
    assert [s.split("?")[0] for s in scripts] == ["/static/mermaid.tiny.js", "/static/diagram-frame.js"]
    assert all(httpx.get(hub + s).status_code == 200 for s in scripts)
    page, inside = ((STATIC / n).read_text(encoding="utf-8") for n in ("diagrams.js", "diagram-frame.js"))
    assert 'setAttribute("sandbox", "allow-scripts")' in page and "allow-same-origin" not in page + inside
    assert "e.source !== frame.contentWindow" in page and "e.source !== parent" in inside
    assert '"data:image/svg+xml;charset=utf-8," + encodeURIComponent' in page and "innerHTML" not in page
    assert 'securityLevel: "strict"' in inside and "htmlLabels: false" in inside
    said = (STATIC / "THIRD_PARTY.md").read_text(encoding="utf-8")
    digest = base64.b64encode(hashlib.sha384((STATIC / "mermaid.tiny.js").read_bytes()).digest()).decode()
    assert f"`mermaid.tiny.js`: `sha384-{digest}`" in said and "@mermaid-js/tiny 12.4.1" in said
    assert "Copyright (c) 2014 - 2022 Knut Sveidqvist" in (STATIC / "mermaid.LICENSE.txt").read_text(encoding="utf-8")


def test_the_design_is_read_changed_and_asked_for_in_the_browser(admin, hub):
    arch = _shop(admin, hub)
    with httpx.Client(base_url=hub) as web:
        web.post("/ui/login", data={"token": ADMIN})
        docs = web.get("/ui/panel/docs?room=shop").text
        assert "This project has no architecture, no tech stack, no low-level design written down." in docs
        assert "📐 Ask for the design</button>" in docs
        assert "Ask the forward deployed engineer for the design of shop" in web.get("/ui/modal/ask-design?room=shop").text  # noqa: E501
        assert web.post("/ui/design?room=shop", data={"inputs": "x"}).status_code == 403    # not from a page of ours
        asked = web.post("/ui/design?room=shop", data={"inputs": "Where do orders wait?"}, headers=HX).text
        t = next(x for x in admin.tasks() if x["kind"] == "design")
        assert f"📐 Design task #{t['id']} is waiting for the forward deployed engineer." in asked and "Ask for the design" not in asked  # noqa: E501
        arch.claim(task_id=t["id"])
        arch.submit_design(t["id"], {"architecture": ARCH, "stack": STACK, "detail": LLD}, "One service.")
        ask = _pending(admin, "design")
        assert "📐 Read the design</button>" in web.get("/ui/panel/approvals?room=shop").text
        review = web.get(f"/ui/modal/design-review/{ask['id']}?room=shop").text
        assert "The design of shop" in review and "asked for by mahi: Where do orders wait?" in review
        for name in ("Architecture", "Tech stack", "Low-level design"):
            assert f"<summary><b>{name}</b>" in review
        assert review.count('<figure class="diagram">') == 2 and "<th>Why this one</th>" in review
        assert review.count("<h1>") == 0                        # each document's title is its line above
        assert 'Approve<span class="more"> the design</span>' in review

        docs = _docs(admin)
        stack = docs["Tech stack"]["id"]
        form = web.get(f"/ui/doc/{stack}/edit?version=1&room=shop&back={ask['id']}").text
        assert "Editing v1 (proposed), written by arch" in form and "| API | FastAPI |" in form
        assert "Save as v2" in form
        mine = STACK.replace("PostgreSQL", "MySQL")
        saved = web.post(f"/ui/doc/{stack}/edit?room=shop&back={ask['id']}", headers=HX,
                         data={"text": mine.replace("\n", "\r\n"), "summary": "we run MySQL"}).text
        assert "v2 <span class=\"pill done\">current</span> · mahi" in saved and "we run MySQL" in saved
        assert f'hx-get="/ui/modal/design-review/{ask["id"]}?room=shop"' in saved   # and back to what is approved
        assert admin.artifact_text(stack)["text"] == mine                           # as typed, with its own line ends
        review = web.get(f"/ui/modal/design-review/{ask['id']}?room=shop").text
        assert "This is v2, which mahi wrote after the forward deployed engineer proposed v1. It stays when you approve" in review  # noqa: E501
        assert "<td>MySQL</td>" in review and "<td>PostgreSQL</td>" not in review
        assert "An empty document was not saved." in web.post(f"/ui/doc/{stack}/edit?room=shop", headers=HX,
                                                              data={"text": "  "}).text
        web.post(f"/ui/approval/{ask['id']}/decide?approve=1&room=shop&back=work", headers=HX)
        reader = web.get(f"/ui/doc/{docs['Architecture']['id']}?room=shop").text
        assert "📐 Design · spec · v1 <span class=\"pill done\">current</span>" in reader
        assert '<figure class="diagram"><pre class="diagram-src"' in reader and "✏️ Edit</button>" in reader
        docs_tab = web.get("/ui/panel/docs?room=shop").text
        assert docs_tab.index("📐 Architecture") < docs_tab.index("📐 Tech stack") < docs_tab.index("📐 Low-level")
        assert "📐 Go over the design</button>" in docs_tab and "written down" not in docs_tab
    assert {n: d["current_version"] for n, d in _docs(admin).items()} == {
        "Architecture": 1, "Tech stack": 2, "Low-level design": 1}


def test_a_change_to_the_design_asks_what_it_means_for_the_work(admin, hub):
    """Once work is approved, a person's new version of a design document is a change to what is being built:
    the forward deployed engineer is asked what it changes in the planned work, and the person approves that."""
    arch = _shop(admin, hub)
    _planned(admin, arch, architecture=ARCH, stack=STACK, detail=LLD)
    stack = _docs(admin)["Tech stack"]["id"]
    admin.propose_version(stack, text=STACK + "\n| Cache | none | nothing is slow yet | Redis |")   # before approval
    assert not [x for x in admin.tasks() if x["kind"] == "change"]
    admin.decide(_pending(admin)["id"], True)
    with httpx.Client(base_url=hub) as web:
        web.post("/ui/login", data={"token": ADMIN})
        web.post(f"/ui/doc/{stack}/edit?room=shop", headers=HX, data={"text": STACK.replace("PostgreSQL", "MySQL")})
        review = web.get(f"/ui/modal/plan-review/{admin.approvals()[0]['id']}?room=shop").text
    change = [x for x in admin.tasks() if x["kind"] == "change"]
    assert len(change) == 1 and change[0]["title"] == "Change request: Tech stack v3"
    assert "The design this plan builds" in review          # the plan that was approved still shows what it built


def test_a_changed_design_holds_the_work_under_way_until_it_is_decided(admin, agent, hub):
    """A person changes the tech stack while a backend agent is writing: that work is held at once (its worker
    stops the CLI at its next sign of life), nothing else is, and when the change request is decided the task
    goes back to the agent that had it. A document that is not design holds nothing."""
    arch = _shop(admin, hub)
    _planned(admin, arch, architecture=ARCH, stack=STACK, detail=LLD)
    admin.decide(_pending(admin)["id"], True)
    coder = agent("qwen", "qwen-code", ["code"], workspaces=["shop"])
    api = next(t for t in admin.tasks("shop") if t["title"] == "Orders API")
    coder.claim(task_id=api["id"])
    page = next(t for t in admin.tasks("shop") if t["title"] == "Order page")

    brd = admin.add_artifact("Shop BRD", "brd", workspace="shop", text="# Shop\n\nOrders.\n")
    admin.propose_version(brd["id"], text="# Shop\n\nOrders and refunds.\n", summary="refunds")
    assert admin.task(api["id"])["status"] == "claimed"                 # what was asked changed: nothing is held
    assert [t["title"][-6:] for t in admin.tasks("shop") if t["kind"] == "change"] == ["BRD v1", "BRD v2"]

    admin.propose_version(_docs(admin)["Tech stack"]["id"], text=STACK.replace("PostgreSQL", "MySQL"))
    change = next(t for t in admin.tasks("shop") if t["title"] == "Change request: Tech stack v2")
    assert admin.task(api["id"])["status"] == "blocked" and admin.task(page["id"])["status"] == "open"
    assert change["plan"]["held"] == [[api["id"], "qwen"]]
    said = [m["text"] for m in admin.messages("shop") if "Work under way is held" in m["text"]]
    assert said and said[-1].endswith(f"#{api['id']}.")
    coder.heartbeat(api["id"])                                           # its worker's sign of life says so
    assert coder.heartbeat(api["id"])["status"] == "blocked"

    arch.claim(task_id=change["id"])
    arch.submit_change(change["id"], "MySQL changes the migrations of the Orders API",
                       [{"op": "change", "task": api["id"], "detail": "Orders in MySQL 8"}])
    assert admin.task(api["id"])["status"] == "blocked"                 # proposed, not decided: still held
    admin.decide(_pending(admin, "change")["id"], True)
    back = admin.task(api["id"])
    assert (back["status"], back["claimed_by"], back["assignee"], back["detail"]) == ("open", None, "qwen",
                                                                                      "Orders in MySQL 8")
    assert any("Work goes on with the design as it now is" in m["text"] for m in admin.messages("shop"))
    assert coder.claim()["id"] == api["id"]


def test_a_design_may_bring_four_more_documents_and_none_of_them_is_missed(hub, admin, agent):
    """Delivery plan, cloud and deployment, security design, API contracts: kept as documents of their own when
    the forward deployed engineer writes them, approved with the rest, and never called missing when it does not."""
    parts, rest = design.split(
        "=== ARCHITECTURE ===\nA\n=== DELIVERY PLAN ===\n| Role | How many | Why |\n=== CLOUD AND DEPLOYMENT ===\n"
        "AWS\n=== SECURITY DESIGN ===\nthreats\n=== API CONTRACTS ===\nGET /orders\n=== PLAN ===\n{}")
    assert set(parts) == {"architecture", "delivery", "cloud", "security", "api"} and rest.strip() == "{}"
    assert design.missing(parts) == ["Tech stack", "Low-level design"]        # only the first three can be missed
    assert design.missing({"architecture": "A", "stack": "S", "detail": "D"}) == []
    for words in ("=== DELIVERY PLAN ===", "LocalStack", "tech lead", "=== CLOUD AND DEPLOYMENT ===", "GPUs",
                  "=== SECURITY DESIGN ===", "=== API CONTRACTS ===", "What only a person decides"):
        assert words in design.DOCUMENTS

    admin.create_workspace("shop", "mahi80/shop")
    arch = agent("shop-architect", "claude-code", ["plan", "code"], workspaces=["shop"])
    t = admin.ask_design("shop")
    arch.claim(task_id=t["id"])
    arch.submit_design(t["id"], {"architecture": ARCH, "stack": STACK, "detail": LLD,
                                 "delivery": "| Role | How many | Why |\n|---|---|---|\n| backend | 2 | two tracks |",
                                 "api": "| Method and path | Request | Response |\n|---|---|---|\n| GET /orders | | |"},
                       "With how it is delivered.")
    admin.decide(_pending(admin, "design")["id"], True)
    docs = _docs(admin)
    assert {"Architecture", "Tech stack", "Low-level design", "Delivery plan", "API contracts"} <= set(docs)
    assert "Cloud and deployment" not in docs
    assert "two tracks" in admin.artifact_text(docs["Delivery plan"]["id"])["text"]


def test_the_tech_lead_reviews_the_pull_requests(hub, admin, agent):
    """A project with a tech lead: it is first in line for a review, before any other reviewer; and it is shown
    as what it is."""
    from agentcollab.roles import ROLES, TEAMS
    assert ROLES["techlead"]["capabilities"] == ["review", "orchestrate"] and "integration" in ROLES
    assert [m[0] for m in TEAMS["delivery"]["members"]][:2] == ["architect", "techlead"]
    admin.create_workspace("shop", "mahi80/shop", ci_required=False)
    admin.workspace_settings("shop", pre_push_review=True)
    agent("a-reviewer", "qoder-cli", ["review"], workspaces=["shop"])          # first by name, and another vendor
    agent("shop-techlead", "claude-code", ["review", "orchestrate", "role:techlead"], workspaces=["shop"])
    coder = agent("shop-backend", "claude-code", ["code"], workspaces=["shop"])
    t = admin.create_task("shop", "Models", requires=["code"])
    coder.claim(task_id=t["id"])
    coder.mr(t["id"], "diff --git a/m.py b/m.py\n--- /dev/null\n+++ b/m.py\n@@ -0,0 +1 @@\n+x = 1\n", "models",
             "0" * 40)
    review = [x for x in admin.tasks() if x["kind"] == "review"][0]
    assert review["assignee"] == "shop-techlead"
    c = httpx.Client(base_url=hub, headers={"X-Agent-Token": admin.token})
    assert c.get("/api/agents").status_code == 200
