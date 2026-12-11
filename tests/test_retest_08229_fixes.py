"""Re-test R21 of 0.82.29. The deep research got no answer from its provider a second time, and the answer written
from the usual search instead (#262) was the first consultant's document kept on the hosted platform. Its figures
were right. The money checks, written for a deck's lines of one claim each, took ten of its sums for the worth of
a volume elsewhere on the line: the cost of calibrating the meters for the worth of the twenty worst stations'
gas, the title's ₹24.9 crore by way of a threshold ("≥1 MMSCM") and a ₹25 crore cost in another cell. The model
asked to correct them wrote three costs over (T&P correction ₹0.3 crore became ₹2.80 crore, the leak sprint
₹0.8 crore became ₹8.96 crore, pressure management ₹0.05 crore became ₹0.56 crore), and the document went out with
a note calling four right figures wrong."""
from __future__ import annotations

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from agentcollab import figures, intake, research
from tests.conftest import ADMIN
from tests.test_advice_on_hub import ADVICE, ANSWER, PROJECT
from tests.test_research import DEEP_CFG, DEEP_SCOPE, hub_with_model, sse, wait_done
from tests.test_retest_08218_fixes import CFG, PRICE, model, put_right

H = {"X-Agent-Token": ADMIN}


@pytest.fixture(autouse=True)
def nothing_kept():
    research._kept_deep.clear()
    yield
    research._kept_deep.clear()


# what reaching the question's target is worth, as figures.worth gives it for the client's data of #262
AIM = {"pct": 2.0, "cut": 24.94e7, "remain": 17.83e7, "total": 42.78e7, "why": "8.91 MMSCM × ₹28 per SCM"}

# the lines of #262 as its model first wrote them: every figure in them is right
TITLE = "# Northgate City Gas: Cut UFG from 4.8% to <2% in 12 months — recover ₹24.9 crore/year"
RECOMMENDATION = (
    "Fix measurement first — it drives 60% of the loss (9.2 MMSCM = ₹25.8 crore) and pays back in 3–6 months. "
    "Replace/calibrate the 156 DRS meters (₹1.2 crore), swap the 4,823 stopped meters and the 69,048 estimated-read "
    "meters to AMR/prepaid (₹18 crore, ₹4.2 crore/year saved), and apply temperature-pressure correction at every "
    "customer meter (₹0.3 crore). In parallel, run a 30-day leak sprint on the 20 highest-loss DRSs (4.69 MMSCM = "
    "₹13.1 crore) — they are 30.7% of the gap and sit on pre-2005 steel mains where corrosion causes 46% of repair "
    "hours. These two tracks alone close 8.9 MMSCM (₹24.9 crore), hitting the 2% target.")
SO_WHAT = (
    "**So what**: Measurement is the single biggest lever. DRS calibration is ₹1.2 crore capex (₹7.5 lakh/station × "
    "156), payback 2 months. Customer meter swap to AMR/prepaid: 73,871 meters (stopped + estimated) × ₹2,500 = "
    "₹18.5 crore, saves ₹9.8 crore/year — payback 23 months, but PNGRB mandate [6] and 2% target force it; phase "
    "domestic first (69k), industrial/commercial later. T&P correction: firmware update on existing meters + new "
    "installs, ₹0.3 crore, payback 2 weeks.")
LEVERS = (
    "| | **Low effort** (Quick wins) | **High effort** (Structural) |\n|---|---|---|\n"
    "| **High value** (≥1 MMSCM) | **Priority 1 — Do first (70% effort)**<br/>1. DRS meter calibration/replacement "
    "— 3.2 MMSCM, ₹1.2 cr, 2 mo<br/>2. T&P correction enable — 2.5 MMSCM, ₹0.3 cr, 2 wk<br/>3. Top-20 DRS leak "
    "sprint — 2.3 MMSCM, ₹0.8 cr, 1 mo<br/>4. Third-party damage prevention (one-call, patrol) — 0.9 MMSCM, ₹0.2 cr, "
    "1 mo | **Priority 2 — Do fully (20% effort)**<br/>5. Domestic AMR/prepaid swap (69k estimated + 4.8k stopped) "
    "— 3.5 MMSCM, ₹18.5 cr, 6 mo<br/>6. Steel main replacement (Central + North worst sections) — 1.5 MMSCM, ₹25 cr, "
    "12 mo |\n"
    "| **Low value** (<1 MMSCM) | **Priority 3 — Do selectively (10% effort)**<br/>7. Industrial bypass audit & "
    "smart metering — 0.6 MMSCM, ₹2 cr, 3 mo<br/>8. Venting/purging SOP & measurement — 0.3 MMSCM, ₹0.1 cr, 1 mo"
    "<br/>9. Pressure management (winter 4→2.5 bar) — 0.2 MMSCM, ₹0.05 cr, 2 wk | **Discard — No action** |")
NEXT_STEPS = (
    "| Action | Owner | Cost | Target |\n|--------|-------|------|--------|\n"
    "| Calibrate all 156 DRS meters (contract lab) | Kavita Iyer | ₹1.2 cr | 3.2 MMSCM recovered |\n"
    "| Winter pressure management SOP (4→2.5 bar) | Farah Siddiqui | ₹0.05 cr | 0.2 MMSCM saved Dec–Feb |")
DIAGRAM = ("    A[UFG 15.28 MMSCM<br/>₹42.78 cr] --> B[Measurement 9.2 MMSCM<br/>₹25.8 cr 60%]\n"
           "    A --> C[Network 3.8 MMSCM<br/>₹10.6 cr 25%]")
TODAY = ("| Metric | Value | Source |\n|--------|-------|--------|\n"
         "| **Unaccounted-for gas (UFG)** | **15.28 MMSCM = ₹42.78 crore (4.80%)** | [P1] Purchases |\n"
         "| Estimated bills (domestic) | 5.8 MMSCM gross → 3.5 MMSCM net = ₹9.8 cr | [P1] Billing_Extract |")
DOCUMENT = "\n\n".join((TITLE, "## Recommendation\n" + RECOMMENDATION, "```mermaid\ngraph TD\n" + DIAGRAM + "\n```",
                        "## Where it stands today\n" + TODAY, SO_WHAT, "## The levers on a 2x2\n" + LEVERS,
                        "## Next steps\n" + NEXT_STEPS))


def wrong(text: str) -> list[tuple[str, str | None]]:
    return [(p["old"], p["new"]) for p in figures.money(text, PRICE, (), AIM)]


def test_what_a_remedy_costs_is_not_the_worth_of_a_volume_elsewhere_on_its_line():
    """All ten of R21: on 0.82.29 each of these was "wrong", and three were then changed."""
    assert wrong(DOCUMENT) == []
    assert put_right(DOCUMENT) == (DOCUMENT, [])
    # one by one, as they were said: a cost in a paragraph that also values the twenty worst stations' gas
    assert wrong(RECOMMENDATION) == [] and wrong(SO_WHAT) == []
    # a threshold and the costs in other items and another cell of a table's row; and with them the title, which
    # was "the figure that is wrong where it is worked out" because a ₹25 crore cost had been taken for one
    assert wrong(TITLE + "\n\n" + LEVERS) == []
    # a cost in one column, what it recovers in the next
    assert wrong(NEXT_STEPS) == []


@pytest.mark.parametrize("line", [
    "- DRS calibration recovers 3.2 MMSCM, ₹0.9 crore, 2 months",                   # recovers, costs, takes
    "- DRS calibration: 3.2 MMSCM (₹0.9 crore, 2 months)",
    "- The leak sprint recovers 2.3 MMSCM; the cost is ₹0.65 crore",
    "- The leak sprint recovers 2.3 MMSCM and is ₹0.65 crore of capex",
    "- DRS calibration costs ₹0.9 crore (3.2 MMSCM recovered)",
    "- High value = ≥1 MMSCM; High effort = >₹2.8 cr or >6 months",
    "| Lever | Recovery | Cost |\n|---|---|---|\n| DRS calibration | 3.2 MMSCM | ₹0.9 cr |\n"
    "| Leak sprint | 2.3 MMSCM | ₹0.65 cr |",
    "| Lever | Recovers<br/>Costs |\n|---|---|\n| DRS calibration | 3.2 MMSCM<br/>₹0.9 cr |\n"
    "| Leak sprint | 2.3 MMSCM<br/>₹0.65 cr |",
])
def test_a_cost_a_tenth_of_the_worth_beside_it_is_left_alone(line):
    """Each of these costs is, by chance, a tenth of what the volume beside it is worth, to the digit: the old
    check called it a slip of the decimal point and wrote the worth over the cost itself."""
    assert wrong(line) == [] and put_right(line) == (line, [])


def test_a_slip_in_a_consultants_document_is_still_found_and_put_right():
    """The same document with real slips in it: each is found, and no line of it but the slip is touched."""
    slips = [   # as it stands in the document, as slipped, what is found, what it is put right to
        ("(9.2 MMSCM = ₹25.8 crore) and pays", "(9.2 MMSCM = ₹258 crore) and pays", "₹258 crore", "25.76"),
        ("**15.28 MMSCM = ₹42.78 crore (4.80%)**", "**15.28 MMSCM = ₹427.8 crore (4.80%)**", "₹427.8 crore", "42.78"),
        ("A[UFG 15.28 MMSCM<br/>₹42.78 cr]", "A[UFG 15.28 MMSCM<br/>₹427.8 cr]", "₹427.8 cr", "42.78"),
        ("3.5 MMSCM net = ₹9.8 cr", "3.5 MMSCM net = ₹98 cr", "₹98 cr", "9.8"),
    ]
    for right, slipped, found, put in slips:
        text = DOCUMENT.replace(right, slipped)
        assert text != DOCUMENT and wrong(text) == [(found, put)], slipped
        fixed, changed = put_right(text)
        assert len(changed) == 1 and wrong(fixed) == []
        differ = [(a, b) for a, b in zip(fixed.splitlines(), DOCUMENT.splitlines(), strict=True) if a != b]
        assert len(differ) <= 1 and all("₹" + put in a for a, _ in differ), slipped    # only the slip was touched
    # in the title, a figure ten times what the document works out is that figure, slipped
    text = DOCUMENT.replace("recover ₹24.9 crore/year", "recover ₹249 crore/year")
    assert wrong(text) == [("₹249 crore", "24.92")]
    # brackets after a volume hold its worth, or what recovering it costs: said when ten times out, for the model
    # to look at with the line before it, and not changed here
    text = DOCUMENT.replace("close 8.9 MMSCM (₹24.9 crore), hitting", "close 8.9 MMSCM (₹249 crore), hitting")
    assert wrong(text) == [("₹249 crore", None)] and put_right(text) == (text, [])
    # said by the year, they hold its worth
    assert put_right("- Measurement explains 9 MMSCM/year (₹250 Cr) [P1]")[0] \
        == "- Measurement explains 9 MMSCM/year (₹25.2 Cr) [P1]"


def test_a_sum_in_the_next_column_is_a_volumes_worth_when_the_header_says_so():
    table = ("| Zone | Loss | {} |\n|---|---|---|\n| North | 2.93 MMSCM | ₹82.1 crore |\n"
             "| West | 2.74 MMSCM | ₹7.67 crore |")
    for head in ("Value", "Loss in ₹", "Value at stake", "Worth a year"):
        assert wrong(table.format(head)) == [("₹82.1 crore", "8.2")], head
    for head in ("Cost", "Capex needed", "Budget", "Effort", "Owner"):         # and no header at all that says so
        assert wrong(table.format(head)) == [], head


def test_what_only_may_be_a_worth_is_said_when_ten_times_out_to_the_digit_and_never_changed():
    """A comma, "is", "saving": often a volume and its worth, and sometimes a volume and something else. Said
    when the sum is ten times the worth to the digit; a model asked to check it is told it may be another thing."""
    # the next sentence, and words that join loosely
    for line in ("North has the highest volume, 2.93 MMSCM a year. That is ₹82.1 crore.",
                 "- 58% of the loss sits in 20 DRS (4.69 MMSCM, ₹131.4 crore) [P1]",
                 "- The sprint closes 4.69 MMSCM, saving ₹131 crore [P1]"):
        found = figures.money(line, PRICE)
        assert [p["new"] for p in found] == [None] and "× ₹28 per SCM = ₹" in found[0]["msg"], line
        assert put_right(line) == (line, [])
    # right as they stand, or not near enough to be a slip of the decimal point
    for line in ("- 58% of the loss sits in 20 DRS (4.69 MMSCM, ₹13.14 crore) [P1]",
                 "- The sprint closes 4.69 MMSCM, saving ₹1.2 crore of repairs [P1]"):
        assert figures.money(line, PRICE) == [], line
    # said by the year, a comma says it plainly, as a deck's line does: put right
    assert put_right("- 15.3 MMSCM lost, ₹428 Cr a year [P1]")[0] == "- 15.3 MMSCM lost, ₹42.84 Cr a year [P1]"
    # and what a loss costs by the year is its worth, where what a remedy costs is not
    assert put_right("- UFG costs ₹428 crore a year (15.28 MMSCM) [P1]")[0] \
        == "- UFG costs ₹42.78 crore a year (15.28 MMSCM) [P1]"
    assert put_right("- UFG is 15.28 MMSCM, which costs the company ₹427.8 crore [P1]")[1] == []
    assert [p["new"] for p in figures.money("- UFG is 15.28 MMSCM, which costs the company ₹427.8 crore", PRICE)] \
        == [None]


def test_the_target_is_checked_against_the_sum_said_of_it_not_every_sum_in_its_paragraph():
    """A paragraph that names the 2% target and a saving had every sum in it held against what reaching the target
    saves, once the costs elsewhere in the paragraph no longer switched the check off."""
    assert wrong(SO_WHAT) == []                         # ₹18.5 crore is what the meters cost: 73,871 × ₹2,500
    para = SO_WHAT + " Halving UFG to 2% saves about ₹21.4 crore a year."
    assert wrong(para) == [("₹21.4 crore", None)]
    assert "Reaching 2% recovers ₹24.94 crore" in figures.money(para, PRICE, (), AIM)[0]["msg"]
    for line, found in (("## Cut UFG to under 2% — ₹21.4 crore a year recovered", "₹21.4 crore"),
                        ("- Target <2% (₹21.4 cr) by November [P1]", "₹21.4 cr"),
                        ("- At 2% the annual upside is ₹21.4 crore [P1]", "₹21.4 crore")):
        assert wrong(line) == [(found, None)], line
    assert wrong("- Reaching 2% costs ₹21.4 crore in meters and saves gas every year after [P1]") == []
    assert wrong("- To hit the 2% target the board must approve ₹18.5 crore [P1]") == []
    assert wrong("- The 2% target needs 73,871 meters × ₹2,500 = ₹18.5 crore [P1]") == []
    assert wrong("- Reaching 2% recovers ₹24.9 crore a year and leaves ₹17.8 crore lost [P1]") == []


def test_the_hub_leaves_a_right_answer_as_its_model_wrote_it():
    """End to end: nothing to correct, so no model is asked to correct anything, and the costs stand."""
    levers = ("| | Low effort | High effort |\n|---|---|---|\n"
              "| High value (≥1 MMSCM) | 1. Calibrate the station meters — 3.2 MMSCM, ₹0.9 cr, 2 mo<br/>2. Leak sprint "
              "— 2.3 MMSCM, ₹0.65 cr, 1 mo | 3. Replace old mains — 1.5 MMSCM, ₹25 cr, 12 mo |")
    answer = ANSWER.replace("| | Low effort | High effort |\n|---|---|---|\n"
                            "| High value | Calibrate the station meters | Replace old mains |", levers)
    answer = answer.replace("- 30 days: calibrate the ten worst stations; owner: head of operations",
                            "| Action | Cost | Target |\n|---|---|---|\n"
                            "| Calibrate the ten worst stations | ₹0.9 cr | 3.2 MMSCM recovered |")
    assert answer.count("₹0.9 cr") == 2
    calls, notes, told = [], [], []
    text = research.on_hub(CFG, "Where is the gas lost?", ADVICE, model(answer, "L1: nothing", calls),
                           alive=notes.append, told=told, project=PROJECT)
    assert levers in text and "| Calibrate the ten worst stations | ₹0.9 cr | 3.2 MMSCM recovered |" in text
    assert "Figures to check" not in text and not any("correct" in n or "arithmetic" in n for n in notes)
    assert not any(c["messages"][0]["content"].startswith("You correct") for c in calls)
    assert not any("put right" in t for t in told)


def test_an_answer_that_went_out_with_figures_to_check_is_not_built_on():
    """#262 is kept with a note that four of its figures did not hold (they did) and with three costs written over
    (they had been right). Today's checks find nothing wrong in its lines, so it would be handed to the writer of
    the next answer as one whose figures hold."""
    from tests.test_retest_08218_fixes import workbook
    calls, notes = [], []
    noted = ("# The answer of the round before\n- 8.2 MMSCM lost, ₹22.96 crore a year\n- T&P correction costs "
             "₹2.80 crore\n\n> **Figures to check.** These did not hold when checked against the client's data: "
             "₹1.2 crore is the figure that is wrong where it is worked out\n")
    project = [("Northgate data (doc)", workbook()),
               ("Consulting #9 - With a note (doc)", noted),
               ("Consulting #8 - Fine (doc)", "# Fine\n- 8.2 MMSCM lost, ₹22.96 crore a year\n")]
    assert figures.money(noted, PRICE) == []
    research.on_hub(CFG, "What should the board decide first?", ADVICE, model(ANSWER, None, calls),
                    alive=notes.append, project=project)
    sent = calls[-1]["messages"][1]["content"]
    assert "T&P correction costs ₹2.80 crore" not in sent and "Consulting #8 - Fine" in sent
    assert "left out 1 earlier answer(s) whose figures do not hold against the client's data" in notes
    # named in the question, it is what the person asked for, note and all
    calls.clear()
    research.on_hub(CFG, "Turn the answer to #9 into a board deck", {**ADVICE, "advice": False},
                    model("# UFG\n\n- North leads [P1]\n", None, calls), project=project)
    assert "T&P correction costs ₹2.80 crore" in calls[-1]["messages"][1]["content"]


# ---------- the research model gives no answer ----------

def silent(calls: list, deep_model: bool = True) -> httpx.MockTransport:
    """OpenRouter on 11 December 2026: the research model's only provider did not begin to answer within the three
    minutes OpenRouter gives it, three askings running (R20, R21, and one asked for a lighter research). The hub's
    own searches find a page each, and the writer cites the first and the fourth."""
    def answer(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        calls.append(body)
        if body["model"] == research.DEEP_MODEL:
            assert deep_model, "no research model is set up, and one was asked"
            return sse({"error": {"code": 504, "message": "Provider timed out after 180326ms"}})
        if body.get("plugins"):
            n = len([c for c in calls if c.get("plugins")])
            return httpx.Response(200, json={"choices": [{"message": {
                "content": f"- Finding {n} of the search [https://usual.example/{n}]",
                "annotations": [{"type": "url_citation", "url_citation": {
                    "url": f"https://usual.example/{n}", "title": f"Page {n}"}}]}}]})
        return httpx.Response(200, json={"choices": [{"message": {
            "content": "# GLP-1 in India\n\n## It grows\n- growth 30% [1]\n- two companies hold most of it [4]\n"
                       "Notes: say it.\n"}}]})
    return httpx.MockTransport(answer)


NO_ANSWER = "The deep research did not answer, so this is written from the usual web search."


def test_when_the_research_model_gives_no_answer_the_hubs_own_search_is_the_research_and_is_kept():
    """R20 and R21: "Deep" was asked and paid for with a wait, the research model's provider timed out, and the
    answer came from the hub's five searches: 26 pages, of which the answer showed the 10 it cited. There was no
    research document, so the re-test of it could not run, and nor could a consultant see the other sixteen."""
    calls, notes, told, kept = [], [], [], {}
    text = research.on_hub(DEEP_CFG, "GLP-1 market in India", DEEP_SCOPE, silent(calls), notes.append, None, told,
                           kept)
    # asked once: a second asking of a provider that is not answering is three more minutes of the same wait
    # (the third timeout of the day was a lighter research, asked for to see whether it would begin sooner)
    assert [c["model"] for c in calls].count(research.DEEP_MODEL) == 1
    assert any(n == "the deep research did not answer (the research model stopped: Provider timed out after "
               "180326ms): searching the usual way" for n in notes)
    assert told == [NO_ANSWER, "Of the 5 pages the web search found, 2 are cited."]
    assert text.endswith("## Sources\n1. Page 1. https://usual.example/1\n2. Page 4. https://usual.example/4\n")
    found = kept["research"]
    assert found.startswith(
        "What the hub's own web searches found for this question (they did the research in place of the research "
        "model), and the 5 pages it rests on. The answer cites 2 of them: those come first in the list of sources, "
        "under the numbers the answer gives them, and the others follow.\n\n## What the research found\n\n")
    # every finding with its page's number in the list below: the answer's two first, under the answer's numbers
    assert "- Finding 1 of the search [1]\n\n- Finding 2 of the search [3]" in found
    assert "- Finding 4 of the search [2]" in found
    assert found.endswith("## Sources\n1. Page 1. https://usual.example/1\n2. Page 4. https://usual.example/4\n"
                          "3. Page 2. https://usual.example/2\n4. Page 3. https://usual.example/3\n"
                          "5. Page 5. https://usual.example/5\n")


def test_deep_on_a_hub_with_no_research_model_keeps_its_research_too():
    calls, told, kept = [], [], {}
    research.on_hub({**DEEP_CFG, "deep": ""}, "GLP-1 market in India", DEEP_SCOPE, silent(calls, False), None, None,
                    told, kept)
    assert told == ["Of the 5 pages the web search found, 2 are cited."]
    assert kept["research"].startswith("What the hub's own web searches found for this question, and the 5 pages it "
                                       "rests on. The answer cites 2 of them")
    # a Quick search is what it was: no document, nothing said of how it was researched
    calls, told, kept = [], [], {}
    research.on_hub(DEEP_CFG, "GLP-1 market in India", {**DEEP_SCOPE, "sources": 10, "deep": False},
                    silent(calls, False), None, None, told, kept)
    assert told == [] and kept == {}


def test_the_hub_keeps_that_research_in_documents_and_says_where(database, tmp_path):
    calls: list = []
    ask = "Which Indian cities should our client's GLP-1 clinics open in first, and what would make that wrong?"
    with TestClient(hub_with_model(database, tmp_path, deep="")) as c:
        c.app.state.http_transport = silent(calls)
        c.post("/api/workspaces", headers=H, json={"name": "zenova", "repo": "local/zenova"})
        t = c.post("/api/workspaces/zenova/consult", headers=H, json={
            "question": ask, "answers": {"advice": {"depth": intake.DEEP}}}).json()
        done = wait_done(c, t["id"])
        assert done["status"] == "done", done
        assert NO_ANSWER in done["result"] and done["result"].endswith(
            "Of the 5 pages the web search found, 2 are cited. "
            f"What the research found is in Documents as “Research #{t['id']}”.")
        doc = done["plan"]["doc"]
        names = {a["id"]: a["name"] for a in c.get("/api/artifacts?workspace=zenova", headers=H).json()}
        assert names[doc["research"]].startswith(f"Research #{t['id']} - ") and len(names) == 2
        found = c.get(f"/api/artifacts/{doc['research']}/text", headers=H).json()["text"]
        assert found.startswith(f"# Research for #{t['id']}: ") and "The answer cites 2 of them" in found
        assert "What the hub's own web searches found for this question (they did the research in place of" in found
        assert found.endswith("5. Page 5. https://usual.example/5\n")


# ---------- the sources of the hub's own search, as the first dry run of 0.82.30 listed them ----------

def test_a_page_found_under_two_addresses_is_one_source_and_a_profile_is_none():
    """The dry run on the hosted platform: Sources 1 and 7 were one report of the regulator, at www.pngrb.gov.in
    and at pngrb.gov.in, and Source 9 was a consultant's LinkedIn profile."""
    report = "/pdf/press-note/20250407_Statistics.pdf"
    pages = [("https://www.pngrb.gov.in" + report, "Gas Loss Analysis and Improvement Strategy Report"),
             ("https://linkedin.com/in/rgoel24", "Rahul Kumar Goel, PMP"),
             ("https://pngrb.gov.in" + report, "Gas Loss Analysis and Improvement Strategy Report"),
             ("http://indianinfrastructure.com/2017/03/04/meter-measures/", "Meter Measures"),
             ("https://www.linkedin.com/posts/sushil-kumar_cgd-activity-7417", "Winter Challenge in CGD Networks")]
    calls: list = []

    def answer(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        calls.append(body)
        if body.get("plugins"):
            return httpx.Response(200, json={"choices": [{"message": {
                "content": "\n".join(f"- Fact {k} [{u}]" for k, (u, _) in enumerate(pages, 1)),
                "annotations": [{"type": "url_citation", "url_citation": {"url": u, "title": t}} for u, t in pages]}}]})
        return httpx.Response(200, json={"choices": [{"message": {
            "content": "# UFG\n\n- Losses fell [1]\n- Meters drift [2]\n- Winter is worse [3]\n"}}]})
    told, kept = [], {}
    text = research.on_hub({**DEEP_CFG, "deep": ""}, "UFG in India", {**DEEP_SCOPE, "sources": 10},
                           httpx.MockTransport(answer), None, None, told, kept)
    search, sent = calls[0]["messages"][0]["content"], calls[-1]["messages"][1]["content"]
    assert search.startswith(research.SEARCH_ASK) and "Prefer regulators, official statistics" in search
    # the writer is given three pages: the report once, under the address it was first found at, and no profile
    assert "[1] Gas Loss Analysis and Improvement Strategy Report — https://www.pngrb.gov.in" + report in sent
    assert "[2] Meter Measures" in sent and "[4] " not in sent
    assert "[3] Winter Challenge in CGD Networks (a social-media post) — https://www.linkedin.com/posts/" in sent
    assert "rgoel24" not in sent and "Fact 2" not in sent                 # nor what rested on the profile alone
    assert "- Fact 1 [1]" in sent and "- Fact 3 [1]" in sent              # said of the other address: said of it
    assert text.endswith("## Sources\n1. Gas Loss Analysis and Improvement Strategy Report. https://www.pngrb.gov.in"
                         + report + "\n2. Meter Measures. http://indianinfrastructure.com/2017/03/04/meter-measures/"
                         "\n3. Winter Challenge in CGD Networks (a social-media post). "
                         "https://www.linkedin.com/posts/sushil-kumar_cgd-activity-7417\n")
    assert told == ["Of the 3 pages the web search found, 3 are cited."]
    assert "and the 3 pages it rests on. The answer cites all of them." in kept["research"]


def test_two_addresses_of_one_page_are_told_from_two_pages():
    same = research._same
    assert same("https://www.PNGRB.gov.in/pdf/Report.pdf") == same("http://pngrb.gov.in/pdf/Report.pdf/") \
        == same("https://pngrb.gov.in/pdf/Report.pdf#page=3") == "pngrb.gov.in/pdf/Report.pdf"
    assert same("https://a.example/x") != same("https://a.example/x.pdf") != same("https://a.example/x?page=2")
    assert same("https://a.example/Report") != same("https://a.example/report")       # a path is as it is written
    # a page carried over from the answer this one builds on stands, and a searched twin of it is that page
    sources = {"https://a.example/x": {"url": "https://a.example/x", "carried": True},
               "https://www.a.example/x/": {"url": "https://www.a.example/x/"},
               "https://a.example/x.pdf": {"url": "https://a.example/x.pdf"}}
    kept, said = research._one_each(sources, ["- one [https://www.a.example/x/], its paper [https://a.example/x.pdf]"])
    assert list(kept) == ["https://a.example/x", "https://a.example/x.pdf"]
    assert said == ["- one [https://a.example/x], its paper [https://a.example/x.pdf]"]
    for url, profile in (("https://www.linkedin.com/in/someone", True), ("https://linkedin.com/company/gail", True),
                         ("https://www.linkedin.com/pulse/ufg-losses-someone", False),
                         ("https://x.com/someone", True), ("https://x.com/pngrb/status/1", False),
                         ("https://www.facebook.com/gailgas", True), ("https://example.com/in/x.com/a", False)):
        assert bool(research._PROFILE.match(url)) is profile, url
