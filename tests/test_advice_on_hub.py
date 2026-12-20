"""A consulting answer the hub writes itself is the consultant's document: one position, a framework, three
scenarios, the risks, the assumptions. An agent that answers is given that brief (consult.RULES) and the intake
card promises it; the hub's own writer, which is who answers a consultant on the hosted platform, was given the
rules of a deck, and its answers had no scenarios, no assumptions and no framework in them."""
from __future__ import annotations

from fastapi.testclient import TestClient

from agentcollab import consult, playbooks, research
from agentcollab.hub import create_app
from tests.conftest import ADMIN
from tests.test_retest_08218_fixes import CFG, SCOPE, model, wait_done, workbook

H = {"X-Agent-Token": ADMIN}
ANSWER = """# Northgate can bring UFG under 2% in a year by fixing its measurement first

## Recommendation
Fix the measurement first: 8.2 MMSCM is lost, ₹22.96 crore a year [P1].

## What I heard
- The CEO wants UFG under 2% within a year [P2]

## Where it stands today
- 8.2 MMSCM lost, ₹22.96 crore a year [P1]

## Where it should be
- Under 2% within a year [P2]

## How I looked at it
- Measurement, network, commercial: the tree, with the loss in each branch (estimate)

## Analysis
### Where the gas goes
- North and West lose the most [P1]

## The levers on a 2x2
| | Low effort | High effort |
|---|---|---|
| High value | Calibrate the station meters | Replace old mains |

## Three scenarios
| | Short term | Mid term | Long term |
|---|---|---|---|
| If they follow it | Under 3% | Under 2% | Held under 2% |

## Risks and what to do about them
- The meters are not the cause: check ten stations first

## Next steps
- 30 days: calibrate the ten worst stations; owner: head of operations

## How it is measured
- UFG % by station, monthly

## Assumptions
- A calibration costs ₹2 lakh a station (assumption)

## Data still needed, and questions for the client
- The meter master, with the date of each calibration
"""
ADVICE = {**SCOPE, "advice": True}
GAS = {**ADVICE, "guide": playbooks.guide("gas")}
def _writer(calls):
    """The call that wrote the document: the second reader (research.READER) reads it after."""
    return [c for c in calls if c["messages"][0]["content"] != research.READER][-1]


PROJECT = [("Northgate data (doc)", workbook()), ("Kickoff meeting notes (notes)", "The CEO wants UFG under 2%.")]


def test_a_consulting_answer_on_the_hub_is_written_to_the_consultants_brief():
    calls, notes, told = [], [], []
    text = research.on_hub(CFG, "Where is the gas lost?", ADVICE, model(ANSWER, None, calls), alive=notes.append,
                           told=told, project=PROJECT)
    write = _writer(calls)
    system = write["messages"][0]["content"]
    assert system.startswith(consult.RULES) and "## Three scenarios         (short, mid, long term)" in system
    assert "On this hub the research is done" in system and "name no source that is not in the list" in system
    assert "present it as a deck" not in system and "slides" not in system.split("Numbers:")[0].lower()
    assert research.PROJECT_RULE in system and consult.NUMBERS in system        # as for a deck: the client first
    assert write["max_tokens"] == 16000                 # the scenarios, the risks and the rest need the room
    assert "writing the answer from 1 sources" in notes
    # no playbook, no outline of one; the document is kept whole, its sources added
    assert "The levers on a 2x2" not in system
    assert "## Three scenarios\n| | Short term | Mid term | Long term |" in text and told == []
    assert text.endswith("## Sources\nP1. Northgate data (doc) (the project's own document)\n"
                         "P2. Kickoff meeting notes (notes) (the project's own document)\n")


def test_where_a_playbook_applies_its_parts_sit_inside_the_consultants_document():
    calls, told = [], []
    research.on_hub(CFG, "Where is the gas lost?", GAS, model(ANSWER, None, calls), told=told, project=PROJECT)
    system = _writer(calls)["messages"][0]["content"]
    assert system.startswith(consult.RULES) and "The issue tree to start from:" in system       # the playbook
    for part in ("## Where it stands today", "## Where it should be", "## The levers on a 2x2",
                 "## Three scenarios", "## How it is measured", "## Data still needed, and questions for the client"):
        assert part in system.split("which replaces the order given further up:")[1], part
    assert "A figure of the client's that their data does not give is never assumed" in system
    assert "follow the method and the pages above as slides" not in system
    assert told == []                                   # the answer has every part


def test_a_deck_is_still_written_to_the_rules_of_a_deck():
    calls, notes = [], []
    research.on_hub(CFG, "UFG in Indian city gas", {**SCOPE, "guide": playbooks.guide("gas")},
                    model("# UFG\n\n## Norms\n- Norms are 2% [1]\n", None, calls), alive=notes.append)
    system = _writer(calls)["messages"][0]["content"]
    assert system.startswith("You research a subject and present it as a deck for board.")
    assert "follow the method and the pages above as slides" in system and "senior independent consultant" not in system
    assert _writer(calls)["max_tokens"] == 8000 and "writing the deck from 1 sources" in notes


def test_what_an_answer_leaves_out_is_said():
    assert research.advice_lacks(ANSWER, area=True) == []
    short = ANSWER.split("## Three scenarios")[0] + "## Next steps\n- 30 days: calibrate\n"
    assert research.advice_lacks(short) == ["three scenarios", "the risks", "the assumptions"]
    deck = "# UFG\n\n## The loss is in the measurement\n- 8.2 MMSCM lost, ₹22.96 crore a year [P1]\n"
    assert research.advice_lacks(deck) == ["the recommendation", "the framework", "three scenarios", "the risks",
                                           "the next steps", "the assumptions"]
    assert research.advice_lacks(deck, area=True)[6:] == ["the baseline today", "the target", "how it is measured"]
    # a word in the text is not a section on it
    assert "three scenarios" in research.advice_lacks("# A\n\n## Recommendation\nIn every scenario, wait.\n")
    notes, told = [], []
    research.on_hub(CFG, "Where is the gas lost?", ADVICE, model(short, None), alive=notes.append, told=told,
                    project=PROJECT)
    assert told == ["It has no section on: three scenarios, the risks, the assumptions."]
    assert "the answer has no section on: three scenarios, the risks, the assumptions" in notes
    # of a deck nothing of the kind is asked
    told.clear()
    research.on_hub(CFG, "UFG in Indian city gas", SCOPE, model(deck, None), told=told, project=PROJECT)
    assert told == []


def test_the_hub_gives_the_brief_to_its_own_writer_when_no_deck_is_asked_for(database, tmp_path):
    calls: list = []
    env = {"AGENTCOLLAB_SWARM_URL": "https://openrouter.ai/api/v1", "AGENTCOLLAB_SWARM_MODEL": "m",
           "AGENTCOLLAB_DEEP_MODEL": "off"}
    app = create_app(database, ADMIN, "mahi", files_dir=str(tmp_path / "f"), reap_interval=3600, env=env)
    with TestClient(app) as c:
        c.app.state.http_transport = model(ANSWER, None, calls)
        c.post("/api/workspaces", headers=H, json={"name": "northgate", "repo": "local/northgate"})
        for name, text, kind in (("Northgate UFG data", workbook(), "doc"),
                                 ("Kickoff meeting notes", "The CEO wants UFG under 2% within a year.", "notes")):
            c.post("/api/artifacts", headers=H, json={"workspace": "northgate", "name": name, "kind": kind,
                                                      "text": text})
        ask = "Our city gas network loses 4.8% of its gas as unaccounted-for gas. Find where it is lost."
        t = c.post("/api/workspaces/northgate/consult", headers=H, json={"question": ask}).json()
        done = wait_done(c, t["id"])
        assert done["status"] == "done", done
        system = _writer(calls)["messages"][0]["content"]
        assert system.startswith(consult.RULES) and "## The levers on a 2x2" in system       # gas: its playbook too
        assert "writing the answer from" in done["progress"] and "It has no section" not in done["result"]
        assert done["result"].startswith("Recommendation: Fix the measurement first: 8.2 MMSCM is lost")
        assert done["plan"]["doc"]["name"].startswith(f"Consulting #{t['id']} - ")
        # a deck asked of that answer is a deck
        calls.clear()
        d = c.post("/api/workspaces/northgate/consult", headers=H, json={
            "question": f"Turn the answer to #{t['id']} into a board deck"}).json()
        deck = wait_done(c, d["id"])
        assert deck["status"] == "done", deck
        system = _writer(calls)["messages"][0]["content"]
        assert system.startswith("You research a subject and present it as a deck") and research.NAMED_RULE in system
        assert "writing the deck from" in deck["progress"] and deck["plan"]["doc"]["name"].startswith("Deck #")
