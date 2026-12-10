"""Research and a deck: researched on the web, every claim cited, kept as a document that exports as a deck."""
import io
import json
import sys
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from agentcollab import deck, intake, research
from agentcollab.hub import create_app
from agentcollab.worker import Worker
from tests.conftest import ADMIN

H = {"X-Agent-Token": ADMIN}
ASK = "Do deep research on the GLP-1 market in India and make a 15 slides deck for the board"
DECK = """Searching the web first...

# GLP-1 in India

## The market triples by 2030
- Sales grow 30% a year [1]
- Two companies hold most of it [2]
Notes: Lead with the growth.

## What to do next
- Partner with a distributor [1]

## Sources
1. Market report, Example, 2026. https://example.org/a
2. Filing, Example, 2026. https://example.org/b
"""


def test_the_scope_and_the_rules_follow_the_intake():
    brief = intake.brief(intake.read(ASK))
    scope = research.scope_of("What mahi asks:\n" + ASK + "\n\n" + brief)
    assert scope == {"audience": "Board or leadership", "sources": 30, "slides": 17, "out": "Deck (PowerPoint)"}
    assert research.wanted(brief) and "at least 30 sources" in research.rules(scope)
    assert "about 17 slides" in research.rules(scope)


def test_a_citation_without_its_source_is_caught():
    assert research.check(DECK) == []
    assert research.check(DECK.replace("2. Filing", "Filing")) == ["cited but not in Sources: [2]"]
    assert research.check("# x\n## a\n- y\n") == ["it has no Sources section"]


def test_notes_go_to_the_presenter_not_the_slide():
    Presentation = pytest.importorskip("pptx").Presentation      # the deck export is an optional extra
    slides = Presentation(io.BytesIO(deck.pptx("d", DECK[DECK.find("# "):]))).slides
    first = slides[1]
    assert first.notes_slide.notes_text_frame.text == "Lead with the growth."
    assert "Lead with" not in " ".join(sh.text_frame.text for sh in first.shapes if sh.has_text_frame)


def openrouter(calls):
    def answer(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        calls.append(body)
        if body.get("plugins"):
            n = len(calls)
            return httpx.Response(200, json={"choices": [{"message": {"content": f"- fact {n} [x]", "annotations": [
                {"type": "url_citation", "url_citation": {"url": f"https://src.example/{n}", "title": f"Source {n}",
                                                          "content": "growth 30%"}}]}}]})
        return httpx.Response(200, json={"choices": [{"message": {"content":
            "# GLP-1 in India\n\n## It grows 30% a year\n- growth 30% [1]\n- made up [99]\nNotes: say it.\n\n"
            "## Sources\n1. invented https://fake.example\n"}}]})
    return httpx.MockTransport(answer)


def hub_with_model(database, tmp_path):
    env = {"AGENTCOLLAB_SWARM_URL": "https://openrouter.ai/api/v1", "AGENTCOLLAB_SWARM_MODEL": "m",
           "AGENTCOLLAB_RESEARCH_MODEL": "big"}
    return create_app(database, ADMIN, "mahi", files_dir=str(tmp_path / "f"), reap_interval=3600, env=env)


def wait_done(c, tid):
    for _ in range(100):
        t = c.get(f"/api/tasks/{tid}", headers=H).json()
        if t["status"] in ("done", "open"):
            return t
        time.sleep(0.05)
    return t


def test_the_hub_researches_and_writes_the_deck_with_real_sources(database, tmp_path):
    calls: list = []
    with TestClient(hub_with_model(database, tmp_path)) as c:
        c.app.state.http_transport = openrouter(calls)
        c.post("/api/workspaces", headers=H, json={"name": "shop", "repo": "acme/shop"})
        it = c.post("/api/workspaces/shop/consult/intake", headers=H, json={"question": ASK}).json()
        assert it["research_here"] is True
        t = c.post("/api/workspaces/shop/consult", headers=H, json={"question": ASK}).json()
        done = wait_done(c, t["id"])
        assert done["status"] == "done", done
        searches = [x for x in calls if x.get("plugins")]
        assert len(searches) >= 2 and all(x["model"] == "big" for x in calls)
        doc = done["plan"]["doc"]
        assert doc["deck"] and doc["name"].startswith(f"Deck #{t['id']}")
        text = c.get(f"/api/artifacts/{doc['artifact']}/text", headers=H).json()["text"]
        assert "https://src.example/1" in text and "fake.example" not in text and "[99]" not in text
        assert research.check(text) == []


def test_when_the_hub_cannot_research_an_agent_takes_it(database, tmp_path):
    with TestClient(hub_with_model(database, tmp_path)) as c:
        c.app.state.http_transport = httpx.MockTransport(lambda r: httpx.Response(500))
        c.post("/api/workspaces", headers=H, json={"name": "shop", "repo": "acme/shop"})
        t = c.post("/api/workspaces/shop/consult", headers=H, json={"question": ASK}).json()
        back = wait_done(c, t["id"])
        assert back["status"] == "open" and back["claimed_by"] in (None, "")


def test_an_agent_writes_the_deck_and_fixes_a_missing_source(admin, agent, tmp_path):
    admin.create_workspace("shop", "mahi80/shop")
    fde = agent("shop-architect", "claude-code", ["plan", "orchestrate"], workspaces=["shop"])
    t = admin.ask_consult("shop", ASK)
    bad, good = tmp_path / "bad.md", tmp_path / "good.md"
    bad.write_text(DECK.replace("2. Filing", "Filing"), encoding="utf-8")
    good.write_text(DECK, encoding="utf-8")
    script = ("import sys,pathlib; p=sys.argv[1]; "
              "print(pathlib.Path(sys.argv[3] if 'Fix this' in p else sys.argv[2]).read_text(encoding='utf-8'))")
    cli = [sys.executable, "-c", script, "{prompt}", str(bad), str(good)]
    w = Worker(client=fde, command=cli, workspace="shop", poll_wait=0, log=lambda *_: None)
    w.handle_task(fde.claim(task_id=t["id"]))
    done = admin.task(t["id"])
    assert done["status"] == "done" and done["result"].startswith("The market triples by 2030")
    doc = next(a for a in admin.artifacts("shop") if a["name"].startswith(f"Deck #{t['id']}"))
    assert admin.artifact_text(doc["id"])["text"].startswith("# GLP-1 in India")


def test_a_deck_stopped_by_the_model_allowance_runs_again_on_the_hub(database, tmp_path):
    """0.82.10 re-test R3: deck #238 hit the allowance, went back open "for an agent" and never ran again."""
    calls: list = []
    full = {"n": True}

    def net(request):
        if full["n"]:
            said = ("this workspace has used this five-hour model allowance; it frees up in about 0 h 1 min, "
                    "or a paid plan carries on")
            return httpx.Response(429, json={"error": {"type": "gateway", "message": said}})
        return openrouter(calls).handle_request(request)
    with TestClient(hub_with_model(database, tmp_path)) as c:
        c.app.state.http_transport = httpx.MockTransport(net)
        c.post("/api/workspaces", headers=H, json={"name": "shop", "repo": "acme/shop"})
        t = c.post("/api/workspaces/shop/consult", headers=H, json={"question": ASK}).json()
        for _ in range(100):
            waits = c.get(f"/api/tasks/{t['id']}", headers=H).json()
            if waits["status"] == "blocked":
                break
            time.sleep(0.05)
        assert waits["status"] == "blocked" and "[hub job: research]" in waits["result"], waits
        full["n"] = False
        c.portal.call(c.app.state.retry_env_blocked, time.time() + 600)
        done = wait_done(c, t["id"])
        assert done["status"] == "done" and done["plan"]["doc"]["deck"], done
