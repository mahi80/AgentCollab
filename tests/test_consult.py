"""A consulting question: asked by a person, worked out by the forward deployed engineer, kept as a document."""
import sys

import pytest

from agentcollab import consult
from agentcollab.sdk import HubError
from agentcollab.worker import Worker

from .test_ui_home import signed_in

ANSWER = """Some words the CLI says first.

# Which market first: India or China?

## Recommendation
Enter India first, with one plant in Pune, and revisit China in year three.

## What I heard
You must choose one market this year and the board wants the downside named.

## Three scenarios
| Horizon | What happens | Main risk |
|---|---|---|
| Short term | plant opens | permits |
| Mid term | break-even | pricing |
| Long term | 12% share | policy |
"""


def test_the_rules_say_how_a_consultant_answers():
    for words in ("independent consultant", "Listen first", "Answer first", "Do not hedge", "Do not ask for more data",
                  "framework", "next 12 months", "one to three years", "eight to ten years", "## Recommendation",
                  "## Three scenarios", "## Assumptions", "two-by-two grid", "priority 1, do first",
                  "priority 2", "priority 3, do selectively", "discard", "## The options on a 2x2", "about 70% to",
                  "20% to priority 2, 10% to priority 3", "Saying no is part of the answer",
                  "The golden triangle", "good deal",
                  "present where the buyer is", "functional", "emotional", "A framework of your own", "The 5-95 rule",
                  "About 95% of it is marketing", "conferences and industry events", "social media",
                  "be known before you pitch", "LinkedIn",
                  "Build the framework for this client", "a short plain name of its own",
                  "two to four parts", "A framework that is drawn and not used"):
        assert words in consult.RULES
    assert consult.doc_name("Buy/build? " + "x" * 200, 7).startswith("Consulting #7 - Buy build?")


def test_a_question_is_asked_answered_and_kept(admin, agent, hub, tmp_path):
    admin.create_workspace("shop", "mahi80/shop")
    fde = agent("shop-architect", "claude-code", ["plan", "orchestrate"], workspaces=["shop"])
    coder = agent("shop-backend", "qwen-code", ["code"], workspaces=["shop"])
    with pytest.raises(HubError, match="a sentence or more"):
        admin.ask_consult("shop", "India?")
    with pytest.raises(HubError, match="lead or an admin|only a person"):
        fde.ask_consult("shop", "Which market should we enter first, India or China?")
    t = admin.ask_consult("shop", "Which market should we enter first, India or China?")
    assert (t["kind"], t["requires"], t["status"]) == ("consult", ["plan"], "open")
    assert t["title"] == "Consult: Which market should we enter first, India or China?"
    with pytest.raises(HubError, match="needs capabilities"):
        coder.claim(task_id=t["id"])

    c, app = signed_in(hub), {"X-AgentCollab": "app"}
    seen = c.get("/app/data/consult", params={"room": "shop"}).json()
    assert seen["can"] and [(a["id"], a["status"], a["doc"]) for a in seen["asked"]] == [(t["id"], "open", None)]
    assert seen["asked"][0]["question"] == "Which market should we enter first, India or China?"
    assert t["id"] not in [n["id"] for n in c.get("/app/data/project", params={"room": "shop"}).json()["flow"]["nodes"]]
    assert c.post("/app/data/consult", json={"room": "shop", "question": "x"}, headers=app).status_code == 422
    more = c.post("/app/data/consult", json={"room": "shop", "question": "Where is the saving in procurement?"},
                  headers=app)
    assert more.status_code == 200 and admin.task(more.json()["id"])["kind"] == "consult"

    reply = tmp_path / "answer.md"
    reply.write_text(ANSWER, encoding="utf-8")
    cli = [sys.executable, "-c", "import sys; print(open(sys.argv[2], encoding='utf-8').read())", "{prompt}",
           str(reply)]
    w = Worker(client=fde, command=cli, workspace="shop", poll_wait=0, log=lambda *_: None)
    w.handle_task(fde.claim(task_id=t["id"]))
    done = admin.task(t["id"])
    assert done["status"] == "done" and done["result"].startswith("Enter India first")
    doc = next(a for a in admin.artifacts("shop") if a["name"].startswith(f"Consulting #{t['id']} - Which market"))
    text = admin.artifact_text(doc["id"])["text"]
    assert text.startswith("# Which market first") and "Some words the CLI says" not in text
    assert doc["current_version"] == 1 and not [x for x in admin.tasks("shop") if x["kind"] == "change"]
    assert not [a for a in admin.approvals("pending")]                     # advice: nobody approves it
    said = [m["text"] for m in admin.messages("shop") if f"#{t['id']} is answered" in m["text"]]
    assert said and "@mahi" in said[0] and "Enter India first" in said[0]
    seen = c.get("/app/data/consult", params={"room": "shop"}).json()["asked"]
    assert [(a["status"], a["doc"]) for a in seen if a["id"] == t["id"]] == [("done", doc["id"])]

    # build what it recommends: a requirement with the answer attached, and the question says where it led
    assert c.post(f"/app/data/consult/{more.json()['id']}/build", json={}, headers=app).status_code == 409   # open
    built = c.post(f"/app/data/consult/{t['id']}/build", json={}, headers=app)
    assert built.status_code == 200, built.text
    plan = admin.task(built.json()["plan"])
    assert plan["kind"] == "plan" and plan["title"].endswith("Which market should we enter first, India or China?")
    assert f"consulting answer #{t['id']}" in plan["detail"] and "Recommendation:\nEnter India first" in plan["detail"]
    seen = c.get("/app/data/consult", params={"room": "shop"}).json()["asked"]
    assert [a["led_to"] for a in seen if a["id"] == t["id"]] == [plan["id"]]
    assert c.post(f"/app/data/consult/{t['id']}/build", json={}, headers=app).status_code == 409           # once


def test_a_launch_is_rehearsed_first_when_that_is_asked(admin, agent, hub, tmp_path):
    """Simulate first: the worker rehearses the launch in one run, writes the answer from it in a second, and both
    are kept as documents."""
    for words in ("12 to 20", "Four rounds", "Round 4, a year in", "not market data", "## The count"):
        assert words in consult.SIMULATE
    admin.create_workspace("shop", "mahi80/shop")
    fde = agent("shop-architect", "claude-code", ["plan", "orchestrate"], workspaces=["shop"])
    t = admin.ask_consult("shop", "We launch an invoicing app for small traders: tier-2 cities or metros first?", True)
    assert consult.SIM_MARK in t["detail"]
    c = signed_in(hub)
    seen = c.get("/app/data/consult", params={"room": "shop"}).json()["asked"][0]
    assert seen["simulate"] and seen["question"].endswith("metros first?") and consult.SIM_MARK not in seen["question"]

    said = tmp_path / "prompts.txt"
    code = ("import sys; p = sys.argv[1]; open(sys.argv[2], 'a', encoding='utf-8').write(p[-9000:] + '\\n=====\\n');"
            "print(('# Simulation: the launch\\n\\n## The world\\n' + 'a trader reacts. ' * 30) if 'rehearse the launch' in p"  # noqa: E501
            " else ('# Tier-2 first\\n\\n## Recommendation\\nGo to tier-2 cities first, through accountants.\\n\\n' + 'x ' * 150))")  # noqa: E501
    w = Worker(client=fde, command=[sys.executable, "-c", code, "{prompt}", str(said)], workspace="shop", poll_wait=0,
               log=lambda *_: None)
    w.handle_task(fde.claim(task_id=t["id"]))
    first, second = said.read_text(encoding="utf-8").split("=====")[:2]
    assert "Before any advice, rehearse the launch" in first and "## Recommendation" not in first
    assert "The simulation:\n# Simulation: the launch" in second and "Do not hedge" in second
    done = admin.task(t["id"])
    assert done["status"] == "done" and done["result"].startswith("Go to tier-2 cities first")
    names = sorted(a["name"][:14] for a in admin.artifacts("shop"))
    assert names == ["Consulting #1 ", "Simulation #1 "]
    seen = c.get("/app/data/consult", params={"room": "shop"}).json()["asked"][0]
    assert seen["doc"] and seen["sim"] and seen["doc"] != seen["sim"]
    assert admin.artifact_text(seen["sim"])["text"].startswith("# Simulation: the launch")
