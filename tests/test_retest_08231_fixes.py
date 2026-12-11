"""Re-test R22 of 0.82.31: every check on the list passed, and the tester read the answer (#263) further than the
list went. Its own working was a power of ten out in two places it found (69,000 meters at ₹4,000 "= ₹2.8 cr";
4,823 stopped meters at 120 SCM a month "→ 0.69 MMSCM") and in two more it did not (69k × 12 × 120 × 0.20 "= 1.99
MMSCM"; 20 DRS at ₹16,000 "= ₹3.2 cr"). Its recommendation listed four stations as running above 10% that do not,
and a table counted ten such stations where the data has twelve. It was a "Deep" answer written from 28 pages and
cited two of them, one a post on LinkedIn; and its first source was listed as "pngrb.gov.in"."""
from __future__ import annotations

import json

import httpx
import pytest

from agentcollab import extract, figures, research
from tests.test_advice_on_hub import ADVICE, ANSWER, PROJECT
from tests.test_research import DEEP_CFG, DEEP_SCOPE
from tests.test_retest_08218_fixes import CFG, model, workbook


def said(text: str) -> list[str]:
    return [p["msg"].split(": \"")[0] for p in figures.working(text)]


# ---------- the working a line shows ----------

# as #263 and #262 have them
BILLS = ("- **Estimated bills:** 69,048 / 390,301 = 17.7%. South (19.0%) and West (19.0%) highest. If average "
         "domestic = 120 SCM/mo, estimation error ±20% → 69k × 12 × 120 × 0.20 = **1.99 MMSCM (₹5.6 cr)** annual "
         "error band.")
STOPPED = "- **Stopped meters:** 4,823 (1.2%). At 120 SCM/mo → **0.69 MMSCM (₹1.9 cr)** unbilled."
AMR = ("5. **AMR unit cost = ₹16,000/DRS** — market rate for ultrasonic + telemetry; 20 DRS = ₹3.2 cr. "
       "(assumption)")
SMART = "6. **Smart domestic meter = ₹4,000/unit** — PNGRB roadmap bulk price; 69k = ₹2.8 cr. (assumption)"
CALIBRATION = ("**So what**: Measurement is the single biggest lever. DRS calibration is ₹1.2 crore capex (₹7.5 "
               "lakh/station × 156), payback 2 months. Customer meter swap to AMR/prepaid: 73,871 meters (stopped + "
               "estimated) × ₹2,500 = ₹18.5 crore, saves ₹9.8 crore/year — payback 23 months.")
LEAKS = ("- **Network (3.8 MMSCM)**: corrosion share = 22.97 × 0.46 × 0.2 (leak-to-loss factor) = 2.1 MMSCM. "
         "Third-party damage = 50 leaks × 18 SCM/hr × 24 hr × 30 days = 0.9 MMSCM (estimate).")


def test_a_product_the_answer_writes_out_is_worked_out():
    assert said(BILLS) == ["69k × 12 × 120 × 0.20 comes to 19.87 MMSCM, and the line says 1.99 MMSCM: ten times "
                           "apart, so one of the two is wrong"]
    # its result first, the product in brackets after it; and beside it one that holds (73,871 × ₹2,500)
    assert said(CALIBRATION) == ["₹7.5 lakh × 156 comes to ₹11.70 crore, and the line says ₹1.2 crore: ten times "
                                 "apart, so one of the two is wrong"]
    # out by no power of ten, and by more than rounding: said as what it comes to. The product before it holds
    assert said(LEAKS) == ["50 × 18 SCM × 24 × 30 comes to 0.65 MMSCM; the line says 0.9 MMSCM"]
    for p in figures.working("\n".join((BILLS, CALIBRATION, LEAKS))):
        assert p["new"] is None and p["msg"].endswith("\"")         # never put right; the line is quoted
    assert [p["old"] for p in figures.working(BILLS + "\n\n" + CALIBRATION)] == ["1.99 MMSCM", "₹1.2 crore"]


def test_what_one_costs_and_what_so_many_come_to():
    assert said(SMART) == ["69k at ₹4,000/unit comes to ₹27.60 crore, and the line says ₹2.8 cr: ten times apart, "
                           "so one of the two is wrong"]
    assert said(AMR) == ["20 DRS at ₹16,000/DRS comes to ₹3.20 lakh, and the line says ₹3.2 cr: a hundred times "
                         "apart, so one of the two is wrong"]
    assert said(STOPPED) == ["4,823 at 120 SCM a month comes to 6.95 MMSCM, and the line says 0.69 MMSCM: ten times "
                             "apart, so one of the two is wrong"]
    # the same lines with the slip taken out
    for line in (SMART.replace("₹2.8 cr", "₹27.6 cr"), SMART.replace("₹4,000/unit", "₹400/unit"),
                 AMR.replace("₹16,000/DRS", "₹16 lakh/DRS"), AMR.replace("₹3.2 cr", "₹3.2 lakh"),
                 STOPPED.replace("120 SCM/mo", "12 SCM/mo"), STOPPED.replace("0.69 MMSCM", "6.9 MMSCM"),
                 BILLS.replace("× 120 ×", "× 12 ×"), CALIBRATION.replace("₹1.2 crore", "₹11.7 crore")):
        assert said(line) == [], line


@pytest.mark.parametrize("line", [
    # they hold, as far as a document rounds
    "- stopped meters unbilled = 4,823 × 466 = 2.25 MMSCM; estimated bills 30% error = 69,048 × 466 × 0.30 = 9.6 MMSCM",
    "- DRS meters: PNGRB finds 2–3% drift typical [1]; 318.46 MMSCM × 1% = 3.2 MMSCM; 303.18 MMSCM × 0.8% = 2.5 MMSCM",
    "- winter pressure drop from 4 to 2.5 bar cuts loss 15% [7]; 15.28 × 0.15 × 0.25 (winter months) = 0.5 MMSCM",
    "| Recovery | 30 Nov 2027 | **~2.0 MMSCM = ₹5.6 cr/yr** | 2.0 × ₹2.8 cr/MMSCM = ₹5.6 cr (assumption) |",
    "- 505 leak hrs × ₹4,000/hr = ₹20.2 lakh; 20 DRS × ₹16 lakh = ₹3.2 cr; 156 × ₹7.5 lakh = ₹11.7 crore",
    # gas times its price is the money check's business, which knows the client's price and its units
    "- 15.3 MMSCM × ₹28 per SCM = ₹428 Cr",
    "| UFG ≤ 2.0% | 30 Nov 2027 | **₹24.94 crore/year recovered** | 8.91 MMSCM × ₹2.8 cr/MMSCM = ₹24.94 cr [P1] |",
    "| Top-20 DRS leak loss halved | 31 Jan 2027 | ₹6.6 crore/year | 4.69 MMSCM × 50% × ₹2.8 = ₹6.57 crore |",
    "| UFG < 2% | 30 Nov 2027 | (15.28 – 6.37) MMSCM × ₹2.8 crore/MMSCM = 8.91 × 2.8 = ₹24.94 crore |",
    # no product, or not one whose every factor is on the line
    "| Estimated bills (last cycle) | 69,048 / 390,301 = 17.7% | [P1] Billing_Extract |",
    "6. Third-party damage leak volume = 18 SCM/hr × 24 hr × 30 days per incident (estimate from [4] typical).",
    "8. AMR meter cost = ₹2,500/unit (domestic diaphragm + comms module; [9] ₹500 cr for 1M = ₹5,000).",
    "7. **Steel main LPT repair cost = ₹2 cr for Central/North** — based on 505 leak hrs, typical ₹4,000/hr repair.",
    "- AMR on DRS-063 × 2 crews = ₹0.4 cr; payback 2–3 × faster than the ₹18 cr plan",
    "- Budget ₹2 cr/yr for tech refresh; 5 = ₹10 cr over the plan; meters at ₹2,500/yr lease, 4,823 = ₹1.2 cr",
    "- Stopped meters: 4,823 of 390,301 connections. At 12 SCM/mo → 0.69 MMSCM unbilled",      # which of the two?
])
def test_working_that_holds_or_is_not_all_there_is_left_alone(line):
    assert figures.working(line) == []


# ---------- stations said to run above a rate ----------

def groups() -> list[dict]:
    found, totals = [], []
    extract.table_summary(workbook(), found, totals)
    return found


def flagged(text: str) -> list[str]:
    return [p["msg"].split(": \"")[0] for p in figures.group_checks(text, groups())]


ABOVE_5 = "4 of the 40 in DRS have a rate above 5% (difference as a share): S-03, S-07, S-11, S-15"


def test_how_many_stations_run_above_a_rate_and_which():
    """#263: "the 12 industrial DRS with loss rates above 10% (DRS-018, 054, 063, 089, …)" named four that run
    below it, and "10 DRS >10% rate" stood two cells from "12 DRS >10% loss rate". In the test's data four of the
    forty stations run above 5%: S-03 7.6%, S-07 6.8%, S-11 6.0%, S-15 5.2%."""
    assert flagged("- Start a theft surge on the DRS with loss rates above 5% (S-03, 07, 11, 01 and 02) [P1]") \
        == [ABOVE_5 + "; the line lists as such S-01 (4.00%), S-02 (3.90%)"]
    assert flagged("| Theft surge | 31 Jan 2027 | Targets 4 DRS >5% loss rate | 6 DRS >5% rate [P1] |") \
        == [ABOVE_5 + "; the line says 6"]
    assert flagged("- Six of the top 4 by rate are in Central (S-03, 07, 11, 19) — drift or theft [P1]") \
        == ["The 4 largest in DRS by difference as a rate are S-03, S-07, S-11, S-15; the line also names S-19 (5th)"]
    for right in ("- Start a theft surge on the 4 DRS with loss rates above 5% (S-03, 07, 11 and 15) [P1]",
                  "- 4 DRS >5% rate: S-03, S-07, S-11, S-15 [P1]",
                  "- The top 4 by rate are in Central (S-03, 07, 11, 15) [P1]",
                  # a share of the whole, a line through something else, and one that parts nothing
                  "- 10 DRS hold over 30% of the loss [P1]",
                  "- Calibration shows >5% error on 6 DRS (S-01, S-02) [P1]",
                  "- All 40 DRS run a loss rate above 0.05% (S-01, S-40) [P1]"):
        assert flagged(right) == [], right


def test_names_given_by_number_are_the_names():
    keys = groups()[1]["sums"]
    assert figures._in_full("above 5% (S-03, 07, 11, 01 and 02), by 2027: S-15, 16/17 at 5.2%", keys) \
        == "above 5% (S-03, S-07, S-11, S-01 and S-02), by 2027: S-15, S-16/S-17 at 5.2%"
    assert figures._in_full("S-03, 7.6% and 120 SCM; DRS-03, 07", keys) == "S-03, 7.6% and 120 SCM; DRS-03, 07"
    assert figures._in_full("North, 07 and 11", {"North": 1, "West": 2}) == "North, 07 and 11"


# ---------- the hub ----------

def test_the_answers_own_working_is_said_under_figures_to_check_and_no_model_is_asked_to_change_it():
    """Which side of "69k at ₹4,000 = ₹2.8 cr" is wrong is no matter of arithmetic: asked to correct it, a model
    makes the line consistent, and in #263 that would have kept the 120 SCM a month and written 19.87 MMSCM."""
    answer = ANSWER.replace("## Assumptions\n", "## Assumptions\n" + SMART + "\n")
    assert answer != ANSWER
    calls, notes, told = [], [], []
    text = research.on_hub(CFG, "Where is the gas lost?", ADVICE, model(answer, "L1: nothing", calls),
                           alive=notes.append, told=told, project=PROJECT)
    assert SMART in text                                                  # as written
    assert text.split("## Sources")[0].rstrip().endswith(
        "> **Figures to check.** The working this line shows does not come to what it says, and the client's data "
        "does not say which side is wrong: 69k at ₹4,000/unit comes to ₹27.60 crore, and the line says ₹2.8 cr: "
        "ten times apart, so one of the two is wrong: \"" + SMART + "\"")
    assert not any(c["messages"][0]["content"].startswith("You correct") for c in calls)
    assert notes[-1] == ("left for the reader under Figures to check: 0 figure(s) against the client's data, 1 "
                         "line(s) of the document's own working")
    assert told == ["1 figure could not be settled: see “Figures to check” at the end of the document."]


def test_the_note_keeps_what_the_data_contradicts_apart_from_what_only_the_writer_can_settle():
    """#263 on 0.82.32: three lines against the client's data and four of its own working, seven in one paragraph."""
    surge = "- Start a theft surge on the DRS with loss rates above 5% (S-03, 07, 11, 01 and 02) [P1]"
    answer = ANSWER.replace("## Assumptions\n", "## Assumptions\n" + SMART + "\n").replace(
        "## Next steps\n", "## Next steps\n" + surge + "\n")
    told: list = []
    text = research.on_hub(CFG, "Where is the gas lost?", ADVICE, model(answer, None), told=told,
                           project=[("Northgate data (doc)", workbook())])
    note = text[text.index("> **Figures to check.**"):text.index("## Sources")].rstrip()
    first, second = note.split("\n>\n> ")
    assert first.startswith("> **Figures to check.** These did not hold when checked against the client's data: "
                            + ABOVE_5 + "; the line lists as such S-01 (4.00%), S-02 (3.90%): \"" + surge[:60])
    assert second.startswith("The working this line shows does not come to what it says, and the client's data does "
                             "not say which side is wrong: 69k at ₹4,000/unit comes to ₹27.60 crore")
    assert told[-1] == "2 figures could not be settled: see “Figures to check” at the end of the document."


def test_an_answer_whose_working_does_not_hold_is_not_built_on():
    """#263 was kept before its working was looked at: no note, nothing the other checks find."""
    calls, notes = [], []
    project = [("Northgate data (doc)", workbook()),
               ("Consulting #9 - Bad working (doc)",
                "# Before\n- 8.2 MMSCM lost, ₹22.96 crore a year\n" + SMART + "\n"),
               ("Consulting #8 - Fine (doc)", "# Fine\n- 8.2 MMSCM lost, ₹22.96 crore a year\n")]
    research.on_hub(CFG, "What should the board decide first?", ADVICE, model(ANSWER, None, calls),
                    alive=notes.append, project=project)
    sent = calls[-1]["messages"][1]["content"]
    assert "PNGRB roadmap bulk price" not in sent and "Consulting #8 - Fine" in sent
    assert "left out 1 earlier answer(s) whose figures do not hold against the client's data" in notes


def pages(calls: list, found: list[tuple[str, str]], cites: str = "[1] [2]") -> httpx.MockTransport:
    def answer(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        calls.append(body)
        if body.get("plugins"):
            return httpx.Response(200, json={"choices": [{"message": {
                "content": "\n".join(f"- Fact {k} [{u}]" for k, (u, _) in enumerate(found, 1)),
                "annotations": [{"type": "url_citation", "url_citation": {"url": u, "title": t}} for u, t in found]}}]})
        return httpx.Response(200, json={"choices": [{"message": {"content": f"# UFG\n\n- It is so {cites}\n"}}]})
    return httpx.MockTransport(answer)


def test_a_source_is_listed_by_what_it_is():
    """#263's Sources: "1. pngrb.gov.in. https://pngrb.gov.in/pdf/e-publication/20260930_PNGRB_Automation_Book.pdf"
    and "2. Winter Challenge in CGD Networks … | Sushil Kumar. https://www.linkedin.com/posts/…"."""
    book = "https://pngrb.gov.in/pdf/e-publication/20260930_PNGRB_Automation_Book.pdf"
    post = "https://www.linkedin.com/posts/sushil-kumar-a3bb5950_cgd-citygasdistribution-activity-7417-MTQO"
    assert research._titled(book, "pngrb.gov.in") == research._titled(book) == research._titled(book, book) \
        == "PNGRB Automation Book (pngrb.gov.in)"
    assert research._titled("https://www.pngrb.gov.in/data-bank/", "www.pngrb.gov.in") == "data bank (pngrb.gov.in)"
    assert research._titled("https://www.pngrb.gov.in/", "www.pngrb.gov.in") == "pngrb.gov.in"
    assert research._titled("https://co.example/ar.pdf") == "co.example"            # a file's name that says nothing
    assert research._titled(book, "PNGRB Automation Book, September 2026") == "PNGRB Automation Book, September 2026"
    assert research._titled(post, "Winter Challenge in CGD Networks | Sushil Kumar") \
        == "Winter Challenge in CGD Networks | Sushil Kumar (a social-media post)"
    calls: list = []
    text = research.on_hub({**DEEP_CFG, "deep": ""}, "UFG in India", {**DEEP_SCOPE, "sources": 10, "deep": False},
                           pages(calls, [(book, "pngrb.gov.in"), (post, "Winter Challenge | Sushil Kumar")]))
    assert text.endswith(f"## Sources\n1. PNGRB Automation Book (pngrb.gov.in). {book}\n"
                         f"2. Winter Challenge | Sushil Kumar (a social-media post). {post}\n")
    rules, given = calls[-1]["messages"][0]["content"], calls[-1]["messages"][1]["content"]
    assert f"[2] Winter Challenge | Sushil Kumar (a social-media post) — {post}" in given
    assert research.POST_RULE in rules and "no figure, benchmark or assumption of the document rests on it" in rules
    # carried from that answer into the next, it is listed the same way, and marked once
    calls.clear()
    again = research.on_hub({**DEEP_CFG, "deep": ""}, "Turn the answer to #7 into a board deck",
                            {**DEEP_SCOPE, "sources": 10, "deep": False}, pages(calls, []),
                            project=[("Consulting #7 - UFG (doc)", text)])
    assert again.count("(a social-media post)") == 1 and research.POST_RULE in calls[-1]["messages"][0]["content"]
    # no post among the sources, nothing said of one
    calls.clear()
    research.on_hub({**DEEP_CFG, "deep": ""}, "UFG in India", {**DEEP_SCOPE, "sources": 10, "deep": False},
                    pages(calls, [(book, "pngrb.gov.in")], "[1]"))
    assert research.POST_RULE not in calls[-1]["messages"][0]["content"]


def test_a_deep_answer_is_told_to_build_on_its_research_whoever_did_the_research():
    """#263 was asked as "Deep", written from the hub's own 28 pages when the research model gave no answer, and
    cited two of them: the rule that says to build the evidence on the research went only with the model's."""
    found = [("https://regulator.example/losses.pdf", "Gas losses 2024"), ("https://paper.example/ufg", "UFG paper")]
    calls: list = []
    research.on_hub({**DEEP_CFG, "deep": ""}, "UFG in India", DEEP_SCOPE, pages(calls, found))
    assert research.DEEP_RULE in calls[-1]["messages"][0]["content"]
    calls.clear()                                                   # a Quick one is not held to it
    research.on_hub({**DEEP_CFG, "deep": ""}, "UFG in India", {**DEEP_SCOPE, "sources": 10, "deep": False},
                    pages(calls, found))
    assert research.DEEP_RULE not in calls[-1]["messages"][0]["content"]
