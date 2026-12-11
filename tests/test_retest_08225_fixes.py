"""After the 0.82.25 re-test (R19), which passed: the Deep answer cited 5 of its 19 sources, as many as the Quick
one, and the rest of what the research found was seen by nobody; and a Sources list that read 1, 2, 6, 7, 10."""
from __future__ import annotations

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from agentcollab import intake, research
from tests.conftest import ADMIN
from tests.test_research import hub_with_model, net, wait_done
from tests.test_retest_08218_fixes import CFG, SCOPE, model, workbook

H = {"X-Agent-Token": ADMIN}
DEEP = {**CFG, "url": "https://openrouter.ai/api/v1", "deep": "deep"}


@pytest.fixture(autouse=True)
def nothing_kept():
    research._kept_deep.clear()
    yield
    research._kept_deep.clear()


def deep_net(written: str, seen: list | None = None) -> httpx.MockTransport:
    """A research model that read three pages (leaning most on the third), and a writer."""
    def answer(r: httpx.Request) -> httpx.Response:
        body = json.loads(r.content)
        if seen is not None:
            seen.append(body)
        if body["model"] == "deep":
            lines = ['data: {"choices": [{"delta": {"content": "## Norms\\n- Norms are 2% [3]\\n- Peers reached 1.5% '
                     '[3] [1]\\n- Smart meters cut the loss by a third [2]"}}]}',
                     'data: {"choices": [{"delta": {}}], "citations": ["https://a.example/1", "https://b.example/2", '
                     '"https://c.example/3"]}', "data: [DONE]"]
            return httpx.Response(200, text="\n\n".join(lines) + "\n\n", headers={"content-type": "text/event-stream"})
        return httpx.Response(200, json={"choices": [{"message": {"content": written}}]})
    return httpx.MockTransport(answer)


def test_the_cited_pages_are_numbered_from_one_with_no_gaps():
    """R19, the Quick answer: citations [1], [2], [6], [7], [10] and a Sources list numbered 1, 2, 6, 7, 10."""
    seen: list = []
    told: list = []
    text = research.on_hub(DEEP, "UFG norms in India", {**SCOPE, "deep": True},
                           deep_net("# UFG\n\n- Norms are 2% [1]\n- Smart meters cut the loss by a third [3] [1]\n"
                                    "- Not one of the pages [7].\n", seen), told=told)
    # the writer was given c, a, b as [1], [2], [3] and cited the first and the third
    assert "[3] b.example — https://b.example/2" in seen[-1]["messages"][1]["content"]
    assert "- Norms are 2% [1]\n- Smart meters cut the loss by a third [2] [1]\n- Not one of the pages.\n" in text
    assert text.endswith("## Sources\n1. c.example. https://c.example/3\n2. b.example. https://b.example/2\n")
    assert told == ["Researched in depth: 2 of the 3 sources the research model named are cited."]


def test_what_a_deep_research_found_is_kept_as_a_document_of_its_own():
    """R19: "Researched in depth: 5 of the 19 sources the research model named are cited", as many as the Quick
    answer cited. The other fourteen, and what they said, were paid for and shown to nobody."""
    kept: dict = {}
    research.on_hub(DEEP, "UFG norms in India", {**SCOPE, "deep": True},
                    deep_net("# UFG\n\n- Norms are 2% [1]\n- Smart meters cut the loss by a third [3]\n"), kept=kept)
    found = kept["research"]
    assert found.startswith("What the research model found on the web for this question, and the 3 pages it rests "
                            "on. The answer cites 2 of them: those come first in the list of sources, under the "
                            "numbers the answer gives them, and the others follow.\n\n## What the research found\n\n")
    # all of what it found, each fact with its page's number in the list below; the answer's [1] and [2] first
    assert "## Norms\n- Norms are 2% [1]\n- Peers reached 1.5% [1] [3]\n- Smart meters cut the loss by a third [2]" \
        in found
    assert found.endswith("## Sources\n1. c.example. https://c.example/3\n2. b.example. https://b.example/2\n"
                          "3. a.example. https://a.example/1\n")
    # an answer that cites every page, or none, says so
    research._kept_deep.clear()
    every: dict = {}
    research.on_hub(DEEP, "UFG norms in India", {**SCOPE, "deep": True},
                    deep_net("# UFG\n\n- Norms [1]\n- Peers [2]\n- Meters [3]\n"), kept=every)
    assert "and the 3 pages it rests on. The answer cites all of them.\n" in every["research"]
    research._kept_deep.clear()
    none: dict = {}
    research.on_hub(DEEP, "UFG norms in India", {**SCOPE, "deep": True}, deep_net("# UFG\n\n- Norms\n"), kept=none,
                    project=[("Northgate data (doc)", workbook())])
    assert "The answer cites none of them.\n" in none["research"]


def test_the_research_of_a_deck_built_on_an_answer_lists_what_the_research_found():
    """A deck of an answer, asked for as Deep: the answer's own pages are the answer's, not the research's, and are
    in the research document only where the deck cites them."""
    from tests.test_retest_08218_fixes import ANSWER

    def deep_too(r: httpx.Request) -> httpx.Response:
        body = json.loads(r.content)
        if body["model"] == "deep":
            lines = ['data: {"choices": [{"delta": {"content": "- Peers reached 1.5% [1]"}}]}',
                     'data: {"choices": [{"delta": {}}], "citations": ["https://peers.example/a"]}', "data: [DONE]"]
            return httpx.Response(200, text="\n\n".join(lines) + "\n\n", headers={"content-type": "text/event-stream"})
        return httpx.Response(200, json={"choices": [{"message": {
            "content": "# Board deck\n\n## The loss\n- The norm is 2% [2]\n- Peers reached 1.5% [3]\n"}}]})
    kept: dict = {}
    text = research.on_hub(DEEP, "Turn the answer to #252 into a board deck", {**SCOPE, "deep": True},
                           httpx.MockTransport(deep_too), kept=kept,
                           project=[("Northgate data (doc)", workbook()),
                                    ("Consulting #252 - Where is the gas lost (doc)", ANSWER)])
    assert "1. UFG norms. https://pngrb.gov.in/ufg\n2. peers.example. https://peers.example/a" in text
    found = kept["research"]
    assert "and the 2 pages it rests on. The answer cites all of them.\n" in found
    assert "- Peers reached 1.5% [2]" in found and "meters.example" not in found       # carried and not cited
    assert found.endswith("## Sources\n1. UFG norms. https://pngrb.gov.in/ufg\n2. peers.example. https://peers.example/a\n")


def test_a_quick_search_keeps_no_research_document():
    kept: dict = {}
    research.on_hub(CFG, "Where is the gas lost?", SCOPE, model("# UFG\n\n- Norms [1]\n", None), kept=kept,
                    project=[("Northgate data (doc)", workbook())])
    assert kept == {}


def test_the_writer_is_not_given_a_research_document_as_the_clients():
    calls: list = []
    research.on_hub(CFG, "Where is the gas lost?", SCOPE, model("# UFG\n\n- North leads [P1]\n", None, calls),
                    project=[("Research #250 - Where is the gas lost (doc)", "# Research for #250\n- a web finding"),
                             ("Northgate data (doc)", workbook())])
    sent = calls[-1]["messages"][1]["content"]
    assert "[P1] Northgate data (doc)" in sent and "a web finding" not in sent and "Research #250" not in sent
    assert research.is_research("Research #250 - Where is the gas lost") and not research.earlier("Research #250 - x")
    assert not research.is_research("Research notes from the client")


def test_the_hub_keeps_the_research_beside_the_answer_and_out_of_the_next_one(database, tmp_path):
    calls: list = []
    ask = "Which Indian cities should our client's GLP-1 clinics open in first, and what would make that wrong?"
    with TestClient(hub_with_model(database, tmp_path, deep="")) as c:
        c.app.state.http_transport = net(calls)
        c.post("/api/workspaces", headers=H, json={"name": "zenova", "repo": "local/zenova"})
        t = c.post("/api/workspaces/zenova/consult", headers=H, json={
            "question": ask, "answers": {"advice": {"depth": intake.DEEP}}}).json()
        done = wait_done(c, t["id"])
        assert done["status"] == "done", done
        assert done["result"].endswith("Researched in depth: 2 of the 3 sources the research model named are cited. "
                                       f"What the research found is in Documents as “Research #{t['id']}”.")
        doc = done["plan"]["doc"]
        names = {a["id"]: a["name"] for a in c.get("/api/artifacts?workspace=zenova", headers=H).json()}
        assert names[doc["artifact"]].startswith(f"Consulting #{t['id']} - ")
        assert names[doc["research"]].startswith(f"Research #{t['id']} - ") and len(names) == 2
        found = c.get(f"/api/artifacts/{doc['research']}/text", headers=H).json()["text"]
        assert found.startswith(f"# Research for #{t['id']}: ") and "The answer cites 2 of them" in found
        assert "- GLP-1 sales in India grew 30% in 2026 [1]\n- Two companies hold most of it [2] [3]" in found
        assert found.endswith("3. Press. https://deep.example/c\n")
        said = " ".join(m["text"] for m in c.get("/api/rooms/zenova/messages", headers=H).json())
        assert f"What the research found is in Documents as “Research #{t['id']}”." in said
        # the next question is answered from the client's documents and a new search, not from that document
        calls.clear()
        again = c.post("/api/workspaces/zenova/consult", headers=H, json={
            "question": "What should the clinics charge for a first consultation?"}).json()
        assert wait_done(c, again["id"])["status"] == "done"
        sent = calls[-1]["messages"][1]["content"]
        assert "What the research model found" not in sent and "Research #" not in sent
