"""Research and a deck: researched on the web, every claim cited, kept as a document that exports as a deck."""
import io
import json
import sys
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from agentcollab import credits, deck, intake, research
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
    assert scope == {"audience": "Board or leadership", "sources": 30, "slides": 17, "out": "Deck (PowerPoint)",
                     "deep": True}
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


def hub_with_model(database, tmp_path, deep="off"):
    """A hub with a model behind OpenRouter. `deep`: its deep-research model ("off": a "Deep" research is the wider
    search, as on the platform's free plan; "": the usual one)."""
    env = {"AGENTCOLLAB_SWARM_URL": "https://openrouter.ai/api/v1", "AGENTCOLLAB_SWARM_MODEL": "m",
           "AGENTCOLLAB_RESEARCH_MODEL": "big", "AGENTCOLLAB_DEEP_MODEL": deep}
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
        # the hub's own model searches; what goes to a client is written on Accurate (0.82.41)
        writer = credits.MODES[credits.CONSULT_MODE]["open"]
        assert len(searches) >= 2 and all(x["model"] == "big" for x in searches)
        assert {x["model"] for x in calls if not x.get("plugins")} == {writer}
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


# ---------- a deep research: one call to a deep-research model, then the deck as before ----------

def sse(*events) -> httpx.Response:
    """A stream as OpenRouter sends one: a comment that keeps the connection open, the events, the end."""
    text = ": OPENROUTER PROCESSING\n\n" + "".join(f"data: {json.dumps(e)}\n\n" for e in events) + "data: [DONE]\n\n"
    return httpx.Response(200, text=text, headers={"content-type": "text/event-stream"})


def cite(url, title):
    return {"type": "url_citation", "url_citation": {"url": url, "title": title}}


FOUND = [   # what the research model answers: its reasoning, findings with its own numbering, the pages, the cost
    {"choices": [{"delta": {"content": "<think>plan the searches, read the regulator first</think>"}}]},
    {"choices": [{"delta": {"content": "## Market\n- GLP-1 sales in India grew 30% in 2026 [1]\n"}}]},
    {"choices": [{"delta": {"content": "- Two companies hold most of it [2][3]\n- An older claim [9]\n"}}]},
    {"choices": [{"delta": {"content": "", "annotations": [
        cite("https://deep.example/a", "Regulator report"), cite("https://deep.example/b", "Company filing"),
        cite("https://deep.example/c", "Press")]}}]},
    {"choices": [], "usage": {"prompt_tokens": 300, "completion_tokens": 900, "cost": 0.42}},
]
WRITTEN = ("# GLP-1 in India\n\n## It grows 30% a year\n- growth 30% [1]\n- two companies hold most of it [2]\n"
           "Notes: say it.\n")
DEEP_CFG = {"url": "https://openrouter.ai/api/v1", "model": "big", "key": "k", "searxng": "",
            "deep": research.DEEP_MODEL}
DEEP_SCOPE = {"audience": "Board", "sources": 30, "slides": 5, "out": "Both", "deep": True}
CLIENT = [("Kick-off notes (notes)", "The client is Zenova Pharma of Pune. Their own target is 12% share.")]


def net(calls, deep=None, writer=None):
    """OpenRouter as the hub sees it: the deep-research model, the web plugin, and the model that writes."""
    def answer(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        calls.append(body)
        if body["model"] == research.DEEP_MODEL:
            return deep(body) if deep else sse(*FOUND)
        if body.get("plugins"):
            return httpx.Response(200, json={"choices": [{"message": {"content": "- a fact [x]", "annotations": [
                cite(f"https://usual.example/{len(calls)}", "Usual search")]}}]})
        return writer(body) if writer else httpx.Response(200, json={"choices": [{"message": {"content": WRITTEN}}]})
    return httpx.MockTransport(answer)


@pytest.fixture(autouse=True)
def nothing_kept():
    research._kept_deep.clear()
    yield
    research._kept_deep.clear()


def test_a_deep_research_is_one_call_with_the_question_only_and_the_deck_cites_its_pages():
    calls, notes, told = [], [], []
    text = research.on_hub(DEEP_CFG, "GLP-1 market in India", DEEP_SCOPE, net(calls), notes.append, CLIENT, told)
    deep = [c for c in calls if c["model"] == research.DEEP_MODEL]
    assert len(deep) == 1 and deep[0]["stream"] is True and not any(c.get("plugins") for c in calls)
    asked = json.dumps(deep[0])
    assert "GLP-1 market in India" in asked and "The client is in India" in asked
    assert "Zenova" not in asked and "12% share" not in asked          # the client's documents never go to it
    wrote = calls[-1]["messages"][-1]["content"]                       # what the writer was given
    assert "Zenova Pharma" in wrote                                    # the documents go to the writer, as before
    # a fact comes with its page's number in the list the writer cites from, not the research model's own number
    # (here they happen to agree) and not a link the writer would have to look up
    assert "grew 30% in 2026 [1]" in wrote and "hold most of it [2] [3]" in wrote
    assert "[https://" not in wrote
    assert "[9]" not in wrote and "older claim" in wrote               # a marker with no page behind it is dropped
    assert "<think>" not in wrote and "plan the searches" not in wrote
    assert "[1] Regulator report — https://deep.example/a" in wrote
    assert "1. Regulator report. https://deep.example/a" in text and "2. Company filing. https://deep.example/b" in text
    assert "deep.example/c" not in text and research.check(text) == []
    assert told == ["Researched in depth: 2 of the 3 sources the research model named are cited."]
    assert any("a research model is reading the web" in n for n in notes)
    assert research._kept_deep == {}                                   # written: asked again, it is researched afresh


def test_a_quick_research_never_goes_to_the_deep_model():
    calls: list = []
    research.on_hub(DEEP_CFG, "GLP-1 market in India", {**DEEP_SCOPE, "sources": 10, "deep": False}, net(calls))
    assert not any(c["model"] == research.DEEP_MODEL for c in calls) and any(c.get("plugins") for c in calls)
    calls.clear()
    research.on_hub({**DEEP_CFG, "deep": ""}, "GLP-1 market in India", DEEP_SCOPE, net(calls))   # no model for it
    assert not any(c["model"] == research.DEEP_MODEL for c in calls)
    assert len([c for c in calls if c.get("plugins")]) == 5            # "Deep" is then the wider search it was


@pytest.mark.parametrize("deep, why", [
    (lambda b: httpx.Response(502, json={"error": {"message": "Provider returned error"}}), "HTTP 502"),
    (lambda b: sse({"error": {"code": 502, "message": "Upstream stopped"},
                    "choices": [{"delta": {"content": ""}, "finish_reason": "error"}]}), "Upstream stopped"),
    (lambda b: sse({"choices": [{"delta": {"content": "- a fact with no page behind it"}}]}), "named no sources"),
    (lambda b: sse({"choices": [{"delta": {"content": "<think>only thinking</think>"}}]}), "answered nothing"),
    (lambda b: httpx.Response(200, text="<html>not json</html>"), ""),
])
def test_when_the_deep_research_does_not_answer_the_usual_search_does_the_job(deep, why):
    calls, notes, told = [], [], []
    text = research.on_hub(DEEP_CFG, "GLP-1 market in India", DEEP_SCOPE, net(calls, deep), notes.append, None, told)
    assert len([c for c in calls if c.get("plugins")]) == 5 and "usual.example" in text
    assert told == ["The deep research did not answer, so this is written from the usual web search.",
                    "Of the 5 pages the web search found, 2 are cited."]
    said = next(n for n in notes if "did not answer" in n)
    assert why in said and said.endswith("searching the usual way")


def test_a_workspace_out_of_its_allowance_waits_and_does_not_fall_back_to_the_usual_search():
    said = ("this workspace has used this five-hour model allowance; it frees up in about 0 h 20 min, or a paid "
            "plan carries on as extra usage")
    calls: list = []
    with pytest.raises(RuntimeError, match="HTTP 429"):
        research.on_hub(DEEP_CFG, "GLP-1 market in India", DEEP_SCOPE,
                        net(calls, lambda b: httpx.Response(429, json={"error": {"type": "gateway", "message": said}})))
    assert len(calls) == 1                                             # the task waits: nothing else was tried


def test_a_run_that_fails_after_the_deep_research_does_not_pay_for_it_twice():
    calls, notes = [], []
    down = {"n": True}

    def writer(body):
        return httpx.Response(500) if down["n"] else httpx.Response(200, json={"choices": [{"message": {
            "content": WRITTEN}}]})
    with pytest.raises(RuntimeError, match="HTTP 500"):
        research.on_hub(DEEP_CFG, "GLP-1 market in India", DEEP_SCOPE, net(calls, None, writer))
    down["n"] = False
    text = research.on_hub(DEEP_CFG, "GLP-1 market in India", DEEP_SCOPE, net(calls, None, writer), notes.append)
    assert len([c for c in calls if c["model"] == research.DEEP_MODEL]) == 1 and "deep.example/a" in text
    assert any("a little while ago" in n for n in notes)
    research.on_hub(DEEP_CFG, "GLP-1 market in India", DEEP_SCOPE, net(calls, None, writer))     # asked again later
    assert len([c for c in calls if c["model"] == research.DEEP_MODEL]) == 2                     # researched afresh
    # and what one hub found is not another's: on the platform each workspace has its own gateway address
    assert research._deep_key(DEEP_CFG, "q", "India") != research._deep_key(
        {**DEEP_CFG, "url": "https://other.example/llm/openrouter/v1"}, "q", "India")


def test_only_so_many_deep_researches_run_at_once():
    held = [research._deep_gate.acquire(blocking=False) for _ in range(research.DEEP_AT_ONCE)]
    try:
        calls, told = [], []
        research.on_hub(DEEP_CFG, "GLP-1 market in India", DEEP_SCOPE, net(calls), None, None, told)
        assert not any(c["model"] == research.DEEP_MODEL for c in calls) and "Ask again for the deep one." in told[0]
    finally:
        for h in held:
            if h:
                research._deep_gate.release()
    calls = []
    research.on_hub(DEEP_CFG, "GLP-1 market in India", DEEP_SCOPE, net(calls))
    assert any(c["model"] == research.DEEP_MODEL for c in calls)                                 # free again


def test_the_models_own_numbering_follows_its_citations_list_and_never_reaches_the_deck():
    got = {"text": ["Sales grew [2]. Share is 40% [1, 2]. A link [3](https://x.example/three). Year [2026]."],
           "notes": [cite("https://x.example/two", "Two"), cite("https://x.example/one", "One")],
           "cites": ["https://x.example/one", "https://x.example/two"],
           "results": [{"url": "https://x.example/one", "title": "One, the report", "snippet": "40% share"},
                       {"url": "ftp://x.example/no", "title": "not a page"}]}
    text, pages = research._deep_answer(got)
    assert text == ("Sales grew [https://x.example/two]. Share is 40% [https://x.example/one] "
                    "[https://x.example/two]. A link [https://x.example/three]. Year [2026].")
    assert [p["url"] for p in pages] == ["https://x.example/one", "https://x.example/two"]      # in its own order
    assert pages[0] == {"url": "https://x.example/one", "title": "One", "content": "40% share"}
    assert "from_text" not in got
    # annotations that mark stretches of the text are not a numbering: a stray marker is dropped, not guessed
    spans = {"text": ["Sales grew [1]."], "cites": [], "results": [], "notes": [
        {"type": "url_citation", "url": "https://y.example/a", "title": "A", "start_index": 0, "end_index": 10}]}
    assert research._deep_answer(spans) == ("Sales grew.", [{"url": "https://y.example/a", "title": "A",
                                                             "content": ""}])
    # an answer that comes with no list of its pages at all: the links it wrote after its facts are its pages
    bare = {"text": ["- Sales grew 30% [https://www.regulator.example/report-2026]\n- Share is 40% "
                     "([the filing](https://co.example/ar.pdf)) [4]\n- see https://not.a.citation.example"],
            "notes": [], "cites": [], "results": []}
    text, pages = research._deep_answer(bare)
    # a page that comes with no title is known by its file, and failing that by its site
    assert pages == [{"url": "https://www.regulator.example/report-2026",
                      "title": "report 2026 (regulator.example)", "content": ""},
                     {"url": "https://co.example/ar.pdf", "title": "co.example", "content": ""}]
    assert bare["from_text"] is True and "[4]" not in text


def test_the_depth_is_asked_of_a_consulting_answer_too_and_once_with_a_deck():
    advice = intake.read("Which market should we enter first, and what would make that the wrong call?")
    q = {x["key"]: x for x in advice["parts"][0]["questions"]}
    assert advice["kinds"] == ["advice"] and q["depth"]["picked"] == "Quick: about 10 sources"
    deep = intake.read("Research in depth where our gas is lost, and what to do first")
    assert research.scope_of("What mahi asks:\nx\n\n" + intake.brief(deep))["deep"] is True
    assert research.scope_of("What mahi asks:\nx\n\n" + intake.brief(advice))["deep"] is False
    # words that only describe the subject, or the deck, do not choose the dearer research
    for words in ("A deck on deep learning chips for investors", "Make a detailed, comprehensive deck on EV charging"):
        assert research.scope_of(intake.brief(intake.read(words)))["deep"] is False
    both = intake.read("Make a board deck, then tell us which option to take: which market should we enter first?")
    assert both["kinds"] == ["advice", "deck"]                # one research serves both: its depth is asked once
    assert [x["key"] for p in both["parts"] for x in p["questions"]].count("depth") == 1
    assert next(p for p in both["parts"] if p["kind"] == "deck")["questions"][1]["key"] == "depth"


def test_deep_no_longer_promises_thirty_sources_and_the_old_wording_is_still_understood():
    """R17: the option read "Deep: 30 or more, with citations"; the research model named 19 and 20 sources."""
    depth = next(q for q in intake.read(ASK)["parts"][0]["questions"] if q["key"] == "depth")
    assert depth["options"] == ["Quick: about 10 sources", "Deep: about 20 sources or more"]
    assert depth["picked"] == intake.DEEP
    # a task asked before the option was reworded is still a deep one when it runs again
    scope = "What mahi asks:\nx\n\nScope, settled with the person at intake:\n- A consulting answer:\n  - "
    was = research.scope_of(scope + "How deep is the research? Deep: 30 or more, with citations")
    now = research.scope_of(scope + "How deep is the research? " + intake.DEEP)
    assert was == now and was["deep"] is True and was["sources"] == 30
    assert research.scope_of(scope + "How deep is the research? " + intake.QUICK)["deep"] is False
    # and an answer sent the old way picks the option it became; anything else is not an option
    asked = intake.read("Which market should we enter first, and what would make that the wrong call?")
    got = intake.answered(asked, {"advice": {"depth": "Deep: 30 or more, with citations"}}, "")
    assert next(q for q in got["parts"][0]["questions"] if q["key"] == "depth")["picked"] == intake.DEEP
    got = intake.answered(intake.read("Which market should we enter first?"), {"advice": {"depth": "Deepest"}}, "")
    assert next(q for q in got["parts"][0]["questions"] if q["key"] == "depth")["picked"] == intake.QUICK


def test_the_hub_does_a_deep_deck_end_to_end_and_says_how(database, tmp_path):
    calls: list = []
    with TestClient(hub_with_model(database, tmp_path, deep="")) as c:
        c.app.state.http_transport = net(calls)
        c.post("/api/workspaces", headers=H, json={"name": "shop", "repo": "acme/shop"})
        it = c.post("/api/workspaces/shop/consult/intake", headers=H, json={"question": ASK}).json()
        depth = next(q for q in it["parts"][0]["questions"] if q["key"] == "depth")
        assert depth["picked"].startswith("Deep") and "uses far more credits" in depth["why"]
        t = c.post("/api/workspaces/shop/consult", headers=H, json={"question": ASK}).json()
        done = wait_done(c, t["id"])
        assert done["status"] == "done", done
        assert [x["model"] for x in calls] == [research.DEEP_MODEL, credits.MODES[credits.CONSULT_MODE]["open"]]
        assert done["result"].endswith("Researched in depth: 2 of the 3 sources the research model named are cited. "
                                       f"What the research found is in Documents as “Research #{t['id']}”.")
        assert "a research model is reading the web" in done["progress"]
        said = " ".join(m["text"] for m in c.get("/api/rooms/shop/messages", headers=H).json())
        assert "researches it in depth on the web, which takes several minutes, and writes the deck" in said
        text = c.get(f"/api/artifacts/{done['plan']['doc']['artifact']}/text", headers=H).json()["text"]
        assert "https://deep.example/a" in text and research.check(text) == []


def test_with_no_deep_model_the_intake_says_nothing_of_one(database, tmp_path):
    with TestClient(hub_with_model(database, tmp_path)) as c:                # "off", as on the free plan
        c.post("/api/workspaces", headers=H, json={"name": "shop", "repo": "acme/shop"})
        it = c.post("/api/workspaces/shop/consult/intake", headers=H, json={"question": ASK}).json()
        assert next(q for q in it["parts"][0]["questions"] if q["key"] == "depth")["why"] == ""


def test_a_consulting_answer_can_be_researched_in_depth_too(database, tmp_path):
    """A consultant's project has no code and no machine: the hub answers, and "Deep" is its to choose."""
    calls: list = []
    ask = "Which Indian cities should our client's GLP-1 clinics open in first, and what would make that wrong?"
    with TestClient(hub_with_model(database, tmp_path, deep="")) as c:
        c.app.state.http_transport = net(calls)
        c.post("/api/workspaces", headers=H, json={"name": "zenova", "repo": "local/zenova"})
        it = c.post("/api/workspaces/zenova/consult/intake", headers=H, json={"question": ask}).json()
        depth = next(q for q in it["parts"][0]["questions"] if q["key"] == "depth")
        assert it["kinds"] == ["advice"] and depth["picked"].startswith("Quick") and "research model" in depth["why"]
        quick = c.post("/api/workspaces/zenova/consult", headers=H, json={"question": ask}).json()
        assert wait_done(c, quick["id"])["status"] == "done"
        assert not any(x["model"] == research.DEEP_MODEL for x in calls)        # Quick unless chosen
        calls.clear()
        t = c.post("/api/workspaces/zenova/consult", headers=H, json={
            "question": ask, "answers": {"advice": {"depth": "Deep: about 20 sources or more"}}}).json()
        done = wait_done(c, t["id"])
        assert done["status"] == "done" and calls[0]["model"] == research.DEEP_MODEL, done
        assert "How deep is the research? Deep: about 20 sources or more" in done["detail"]
        # the option as it read until 0.82.22 (a tester's script, a page left open) still chooses the deep research
        calls.clear()
        old = c.post("/api/workspaces/zenova/consult", headers=H, json={
            "question": ask, "answers": {"advice": {"depth": "Deep: 30 or more, with citations"}}}).json()
        done = wait_done(c, old["id"])
        assert done["status"] == "done" and calls[0]["model"] == research.DEEP_MODEL, done
        assert "How deep is the research? Deep: about 20 sources or more" in done["detail"]
        assert "Researched in depth" in done["result"] and done["plan"]["doc"]["name"].startswith("Consulting")
        said = " ".join(m["text"] for m in c.get("/api/rooms/zenova/messages", headers=H).json())
        assert "researches it in depth on the web, which takes several minutes, and works it out" in said
        # the app sends the choices as the card showed them, so a brief that says "thorough" further down does not
        # choose the deep research by itself
        calls.clear()
        brief = ask + "\nClient: Zenova\n\nThe brief:\nA thorough, in-depth review of where to open first."
        seen_quick = c.post("/api/workspaces/zenova/consult", headers=H, json={
            "question": brief, "answers": {"advice": {"depth": "Quick: about 10 sources"}}}).json()
        assert wait_done(c, seen_quick["id"])["status"] == "done"
        assert calls and not any(x["model"] == research.DEEP_MODEL for x in calls)
        # before a project exists: a deck's research is the hub's; who answers advice is not known yet
        new = c.post("/api/intake", headers=H, json={"question": ASK}).json()
        assert "research model" in next(q for q in new["parts"][0]["questions"] if q["key"] == "depth")["why"]
        new = c.post("/api/intake", headers=H, json={"question": ask}).json()
        assert next(q for q in new["parts"][0]["questions"] if q["key"] == "depth")["why"] == ""
