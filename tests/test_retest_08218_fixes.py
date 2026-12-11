"""What the 0.82.18 re-test (R17) found in the hub's own answers: rupee figures ten times too big in a title and a
table, a correction that came back empty and a "Figures to check" note that was cut off with the model's own list
of sources, earlier answers copied over the client's data (and the client's documents dropped once a project had
twelve answers), a zone listing by percentage judged as a ranking by volume, and "15 stations hold 45%" where the
15 largest hold a quarter."""
from __future__ import annotations

import json
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from agentcollab import consult, extract, figures, research
from agentcollab.hub import create_app
from tests.conftest import ADMIN

H = {"X-Agent-Token": ADMIN}
PRICE = {28.0}
ZONES = ("North", "West", "Central", "East")
SCOPE = {"audience": "Board", "sources": 10, "slides": 5, "out": "Both"}
CFG = {"url": "https://models.example.com/v1", "model": "m", "key": "k", "searxng": ""}


def workbook(price: str = "Gas cost (landed): 28.0 rupees per SCM.") -> str:
    """Forty stations in four zones over two months: S-01 loses the most (0.40 million SCM), S-40 the least; 8.2
    million SCM in all. Central takes in half of what the others do, so its rate is the highest though its loss
    is third."""
    rows = []
    for month in ("2026-01", "2026-02"):
        for i in range(1, 41):
            zone = ZONES[(i - 1) % 4]
            gas_in = 2_500_000 if zone == "Central" else 5_000_000
            rows.append(f"{month} | S-{i:02d} | {zone} | {gas_in} | {gas_in - (41 - i) * 5000}")
    return (f"--- Sheet README (2 rows) ---\nNorthgate City Gas: data for the UFG review.\n{price}\n\n"
            f"--- Sheet DRS_Monthly ({len(rows) + 1} rows) ---\n"
            "Month | DRS | Zone | Gas in (SCM) | Gas billed (SCM)\n" + "\n".join(rows))


DRAFT = """# Northgate: bring UFG under 2% — ₹250 Crore a year at stake

## The answer: measurement first — ₹250 Cr/year recoverable
- UFG has held at 4.8% (15.3 MMSCM, ₹428 Cr/year) for 12 months [P1]
- At a capex of ₹17 Cr the plan recovers 9 MMSCM [P1]

## Measurement explains 9 MMSCM/year (₹250 Cr)
- Every 1% of meter error at the city gate is 3.2 MMSCM = ₹90 Cr/year [P1]

## Levers sized: measurement ₹250 Cr, leak repair ₹80 Cr, theft ₹40 Cr
| Lever | Annual volume (MMSCM) | Annual value (₹ Cr) | Capex (₹ Cr) | Payback |
|-------|----------------------|---------------------|--------------|---------|
| Meter calibration | 6.5 | 182 | 2.5 | <1 month |
| Estimated-bill purge | 2.5 | 70 | 8.0 | 5 months |
| Leak survey and repair | 2.8 | 78 | 5.0 | 3 months |
| **Total** | **11.8** | **330** | **15.5** | |
"""


def put_right(text: str, prices=PRICE, anchors=()) -> tuple[str, list[str]]:
    """As the hub does it: a figure, then the lines that repeat it."""
    changed = []
    for _ in range(3):
        text, done = figures.put_right(text, figures.money(text, prices, anchors))
        changed += done
        if not done:
            break
    return text, changed


def test_a_price_is_read_however_the_client_writes_it():
    assert figures.prices_in("Gas cost (landed): 28.0 rupees per SCM.") == {28.0}
    assert figures.prices_in("₹28/SCM, or Rs. 31.5 per SCM next year; INR 30 a SCM") == {28.0, 31.5, 30.0}
    assert figures.prices_in("₹2.8 crore per MMSCM, and 28 SCM per rupee") == set()


def test_a_table_ten_times_out_is_caught_row_by_row():
    wrong = figures.money(DRAFT, PRICE)
    rows = [p for p in wrong if "the table's column \"Annual value (₹ Cr)\"" in p["msg"]]
    assert [(p["old"], p["new"]) for p in rows] == [("182", "18.2"), ("70", "7"), ("78", "7.84"), ("330", "33.04")]
    assert "6.5 MMSCM × ₹28 per SCM = ₹18.20 crore" in rows[0]["msg"]
    right = DRAFT.replace("| 182 |", "| 18.2 |").replace("| 70 |", "| 7.0 |").replace("| 78 |", "| 7.8 |") \
        .replace("**330**", "**33.0**")
    assert not [p for p in figures.money(right, PRICE) if "the table's column" in p["msg"]]


def test_what_arithmetic_can_put_right_it_puts_right_in_the_title_and_the_headings_too():
    """R17, #250: ₹428 Cr and ₹250 Cr for ₹42.8 and ₹25.2 crore, in the title, three headings, the notes and the
    whole table; the correction came back with nothing changed."""
    text, changed = put_right(DRAFT)
    assert figures.money(text, PRICE) == [] and len(changed) == 12
    assert "# Northgate: bring UFG under 2% — ₹25.2 Crore a year at stake" in text
    assert "measurement first — ₹25.2 Cr/year recoverable" in text
    assert "(15.3 MMSCM, ₹42.84 Cr/year)" in text and "3.2 MMSCM = ₹8.96 Cr/year" in text
    # the heading over the table lists the table's values: all of it was ten times out
    assert "## Levers sized: measurement ₹25.2 Cr, leak repair ₹8 Cr, theft ₹4 Cr" in text
    assert "| Meter calibration | 6.5 | 18.2 | 2.5 | <1 month |" in text
    assert "| **Total** | **11.8** | **33.04** | **15.5** | |" in text
    assert "At a capex of ₹17 Cr the plan recovers 9 MMSCM" in text          # what a remedy costs is left alone
    assert changed[0].startswith("₹250 Crore is the figure that is wrong where it is worked out (9 MMSCM × ₹28")


def test_a_title_ten_times_what_the_document_works_out_is_that_value_slipped():
    """R17, #249: the body worked out ₹24.95 crore; the title and the first heading said ₹250 crore."""
    text = ("# Cut UFG to under 2% — ₹250 Crore Annual Value Recoverable\n\n"
            "## The answer: fix measurement first — ₹250 Cr/year recoverable\n"
            "- Reduction needed = 8.91 MMSCM = ₹24.95 Cr/year recoverable [P1]\n"
            "- A new ring main at ₹250 Cr is a separate decision [2]\n"
            "- Capex of ₹42 Cr recovers 1.5 MMSCM a year [P1]\n")
    wrong = figures.money(text, PRICE)
    assert [p["line"] for p in wrong] == [0, 2] and all(p["new"] == "24.95" for p in wrong)
    assert "is ten times ₹24.95 crore, which is what 8.91 MMSCM × ₹28 per SCM comes to" in wrong[0]["msg"]
    fixed, _ = put_right(text)
    assert "₹24.95 Crore Annual Value Recoverable" in fixed and "ring main at ₹250 Cr" in fixed
    assert "Capex of ₹42 Cr" in fixed
    # with nothing worked out in the document, what the client's own total is worth is the measure
    lone = "# UFG costs ₹428 Crore a year\n\n- Fix the meters first [P1]\n"
    assert figures.money(lone, PRICE) == []
    anchor = ((15.28e6 * 28, "15.28 MMSCM (difference) × ₹28 per SCM"),)
    assert [p["new"] for p in figures.money(lone, PRICE, anchor)] == ["42.78"]


def test_arithmetic_changes_only_what_it_can_be_sure_of():
    """A figure is put right here when the volume it is the worth of stands beside it, or when a title or a
    heading restates one that is. Anything else that looks ten times out is said, not changed: it may be another
    thing of the same size."""
    text = ("## Measurement explains 9 MMSCM/year (₹250 Cr)\n"
            "- Worked out: 15.3 MMSCM × ₹28 per SCM = ₹428 Cr [P1]\n"
            "- North loses 2.93 MMSCM a year; the zone's revenue is ₹82 Cr [P1]\n"
            "- A new ring main at ₹250 Cr is a separate decision [2]\n")
    wrong = figures.money(text, PRICE)
    assert [(p["old"], p["new"]) for p in wrong] == [("₹250 Cr", "25.2"), ("₹428 Cr", "42.84"), ("₹82 Cr", None),
                                                    ("₹250 Cr", None)]
    fixed, changed = put_right(text)
    assert len(changed) == 2 and "(₹25.2 Cr)" in fixed and "= ₹42.84 Cr" in fixed
    assert "revenue is ₹82 Cr" in fixed and "ring main at ₹250 Cr" in fixed
    assert len(figures.money(fixed, PRICE)) == 1          # the revenue line is still said: it reads as ten times out


def test_a_long_grouping_is_shown_by_its_largest_with_their_share_and_their_zone():
    s = extract.table_summary(workbook())
    assert "By DRS (the 20 largest of 40 by difference, each with its Zone): S-01 (Zone North): rows 2" in s
    assert ("Of the whole difference: the 5 largest hold 23.2%, the 10 largest hold 43.3%, the 15 largest hold "
            "60.4%, the 20 largest hold 74.4%") in s
    assert "By Zone, largest difference first: North: rows 20" in s
    drs = next(g for g in extract.group_sums(workbook()) if g["column"] == "DRS")
    assert len(drs["sums"]) == 40 and drs["within"]["Zone"]["S-03"] == "Central" and drs["total"] == 8_200_000
    zones = next(g for g in extract.group_sums(workbook()) if g["column"] == "Zone")
    assert list(zones["sums"]) == ["North", "West", "Central", "East"] and round(zones["rates"]["Central"], 2) == 4.0
    assert {"sheet": "DRS_Monthly", "name": "difference", "unit": "SCM", "total": 8_200_000.0,
            "of": "Gas in (SCM)", "base": 350_000_000.0, "less": "Gas billed (SCM)"} in extract.sheet_totals(workbook())


def test_the_clients_volumes_are_valued_here_at_the_clients_price():
    w = workbook()
    said, anchors, aim = figures.worth(extract.sheet_totals(w), extract.group_sums(w), PRICE)
    assert "The client's price is ₹28 per SCM, so 1 MMSCM (a million SCM) is ₹2.8 crore" in said
    assert "Sheet DRS_Monthly, difference: 8.20 MMSCM = ₹22.96 crore" in said
    assert "difference by Zone: North 2.20 MMSCM = ₹6.16 crore; West 2.10 MMSCM = ₹5.88 crore" in said
    assert "the 5 largest 1.90 MMSCM = ₹5.32 crore" in said
    assert any(abs(a - 8.2e6 * 28) < 1 for a, _ in anchors) and aim == {}
    assert figures.worth(extract.sheet_totals(w), extract.group_sums(w), {28.0, 45.0}) == ("", (), {})


def test_what_the_questions_target_is_worth_is_worked_out_and_checked():
    """The dry run of 0.82.19: every figure right, and then "Halving UFG to 2% saves ~₹21.4 crore" beside the
    ₹24.9 crore the same document had worked out: half the worth of a 4.8% loss is not what reaching 2% saves.
    Here the loss is 2.34% of 350 million SCM, and the question asks for under 1%."""
    w = workbook()
    asked = "We lose 2.3% of our gas. Find where, and how to bring it under 1% within a year."
    said, anchors, aim = figures.worth(extract.sheet_totals(w), extract.group_sums(w), PRICE, asked)
    assert ("The target in the question, 1% of Gas in (SCM) (it is 2.34% now): 3.50 MMSCM = ₹9.80 crore would "
            "still be lost, and 4.70 MMSCM = ₹13.16 crore is what reaching it recovers.") in said
    assert aim["pct"] == 1.0 and round(aim["cut"] / 1e7, 2) == 13.16 and round(aim["remain"] / 1e7, 2) == 9.8
    text = ("## Halving UFG to 1% saves ~₹11.5 crore/year; the levers add up to ₹13.2 crore\n"
            "- UFG 2.3% (₹22.96 cr) → target <1% (₹11.5 cr) = ₹11.5 crore annual upside [P1]\n"
            "- Target 1% of 350 MMSCM = 3.5 MMSCM allowed; the gap of 4.7 MMSCM = ₹13.16 crore [P1]\n"
            "- Reaching 1% costs ₹12 crore in meters and saves gas every year after [P1]\n")
    wrong = figures.money(text, PRICE, anchors, aim)
    assert [(p["line"], p["old"], p["new"]) for p in wrong] == [(0, "₹11.5 crore", None), (1, "₹11.5 cr", None),
                                                                (1, "₹11.5 crore", None)]
    assert wrong[0]["msg"].startswith("Reaching 1% recovers ₹13.16 crore (4.70 MMSCM (8.20 less 1% of 350.00) × "
                                      "₹28 per SCM) and leaves ₹9.80 crore lost; the line says ₹11.5 crore")
    # a target the data already meets, or a question that sets none, is no target
    assert figures.worth(extract.sheet_totals(w), extract.group_sums(w), PRICE, "bring it under 5%")[2] == {}
    assert figures.worth(extract.sheet_totals(w), extract.group_sums(w), PRICE, "Where is the gas lost?")[2] == {}


def test_no_handful_of_stations_holds_more_than_the_largest_do():
    """R17: "15 DRSs … contribute 45% of total UFG" in all three answers; the 15 largest hold a quarter."""
    groups = extract.group_sums(workbook())
    wrong = figures.group_problems("- 5 DRSs across North and West contribute 45% of total UFG [P1]", groups)
    assert len(wrong) == 1 and "The 5 largest of the 40 in DRS hold 23.2% of the difference (1.90 of 8.20 million " \
        "SCM), and no 5 of them can hold more; the line says 45%" in wrong[0]
    assert figures.group_problems("## Where the gas goes — 5 DRSs hold 45% of the loss", groups)
    assert figures.group_problems("- these 5 of 40 DRSs = 1.9 MMSCM (23% of UFG) [P1]", groups) == []
    # a share said of something else further on is not theirs
    assert figures.group_problems("- The 5 worst DRSs are surveyed first; meter error is 60% of the loss", groups) \
        == []
    assert figures.group_problems("- Payback in 1 month; the plan recovers 80% of the loss", groups) == []


def test_a_list_of_the_largest_names_the_largest():
    groups = extract.group_sums(workbook())
    wrong = figures.group_problems("- Top 5 DRSs by loss volume: S-01, S-02, S-03, S-20, S-31 [P1]", groups)
    assert len(wrong) == 1 and "are S-01, S-02, S-03, S-04, S-05; the line also names S-20 (20th), S-31 (31st)" \
        in wrong[0]
    assert figures.group_problems("- Top 5 DRSs by loss volume: S-05, S-04, S-03, S-02, S-01 [P1]", groups) == []
    # a list by something else the sheet does not rank (repair hours) is not judged by the gas lost
    assert figures.group_problems("- Top 3 DRSs by repair hours lost: S-20, S-31, S-40", groups) == []
    assert figures.group_problems("- The 3 worst DRSs are in North and East zones", groups) == [
        "The 3 largest in DRS by difference sit in North (1), West (1), Central (1); none of them is in East: "
        "\"- The 3 worst DRSs are in North and East zones\""]


def test_a_zone_beside_a_station_is_where_the_station_is_not_a_ranking_of_zones():
    """The dry run of 0.82.19: "Highest-loss DRS: DRS-063 (East) 0.35 MMSCM at 8.46%; DRS-089 (Central) …" was
    flagged for naming East and Central, which are not the zones that lose the most."""
    groups = extract.group_sums(workbook())
    assert figures.group_problems("- Highest-loss DRS: S-01 (North) 0.40 MMSCM at 4.00%; S-02 (West) 0.39 MMSCM; "
                                  "S-03 (Central) 0.38 MMSCM at 7.60% [P1]", groups) == []
    wrong = figures.group_problems("- The worst stations: S-01 (West) 0.40 MMSCM, S-03 (Central) 0.90 MMSCM", groups)
    assert sorted(w.split(": \"")[0] for w in wrong) == [
        "S-01 is in North (Zone), the line says West",
        "S-03 in DRS: the data gives 0.38 million SCM (difference), the line says 0.90 MMSCM"]
    # "20 stations (… of the loss), Central and North zones, …" lists three things: the zones are judged as zones
    headline = ("## The loss is concentrated in 20 DRS stations (74.4% of loss), Central and North zones, and "
                "estimated bills")
    listed = figures.group_problems(headline, groups)
    assert len(listed) == 1 and "largest (difference) are North 2.20 million SCM, West 2.10 million SCM" in listed[0]
    assert figures.group_problems(headline.replace("Central and North", "North and West"), groups) == []
    # with a word that says where the stations are, the zones are where they sit
    assert figures.group_problems("- The 3 worst DRSs sit in North, West and Central", groups) == []


def test_lines_that_single_out_no_zone_as_where_the_loss_is_are_left_alone():
    """The second dry run: five of the six "problems" sent for correction were right as they stood, and with its
    reasoning off the model obediently changed them (West for Central in a line about steel pipes, a rate made
    up for Central). A percent sign and two zones on a line are not a claim about where the loss is."""
    groups = extract.group_sums(workbook())
    for right in (
            "- West: 2.10 MMSCM (₹5.88 crore) at 2.10%; Central: 2.00 MMSCM (₹5.60 crore) at 4.00% [P1]",
            "- Estimated bills highest in East (10,810), Central (12,280) and West (10,981) [P1]",
            "| Zone steel-pipe replacement (North + Central, 5 km each) | 2.00 | 5.60 | 22% |",
            "Notes: The data shows where the gas goes: a handful of DRSs, aging steel mains in North and Central, "
            "and metering gaps. No new headcount is needed, only focus on the 20 DRSs and the two worst zones.",
            "- Target recovery 4.70 MMSCM × ₹2.8 crore = ₹13.16 crore [P1]"):
        assert figures.group_problems(right, groups) == [], right
    assert figures.money("- Target recovery 4.70 MMSCM × ₹2.8 crore = ₹13.16 crore [P1]\n"
                         "- UFG = 8.2 MMSCM = ₹22.96 crore at ₹28/SCM (₹2.8 crore/MMSCM) [P1]", PRICE) == []
    # the same zones in one sentence with the loss put on them are a claim, and it is checked
    assert figures.group_problems("Notes: The loss is concentrated in North and Central. Fix those first.", groups)


def test_a_listing_of_each_zones_percentage_is_not_a_ranking_by_volume():
    """R17, #251: "Zone UFG: Central 5.85%, North 5.48%, …" was flagged against the ranking by volume lost."""
    groups = [g for g in extract.group_sums(workbook()) if g["column"] == "Zone"]
    assert figures.group_problems("- Zone UFG: Central 4.00%, North 2.20%, West 2.10%, East 1.90% [P1]", groups) == []
    assert figures.group_problems("- Highest UFG: Central 4.0%, North 2.2% [P1]", groups) == []
    assert figures.group_problems("- By loss rate the worst zones are Central and North", groups) == []
    by_rate = figures.group_problems("- By loss rate the worst zones are North and West", groups)
    assert len(by_rate) == 1 and "highest rates (difference as a share) are Central 4.00%, North 2.20%" in by_rate[0]
    by_volume = figures.group_problems("- The worst zones by volume are North and Central", groups)
    assert len(by_volume) == 1 and "largest (difference) are North 2.20 million SCM, West 2.10 million SCM" \
        in by_volume[0]
    # "the worst zones", with neither named: by the rate Central and North are, by the amount North and West. A
    # line that has either pair is right in one reading and is left alone; one that has neither is not
    assert figures.group_problems("- The worst zones are North and Central", groups) == []
    assert figures.group_problems("- The worst zones are North and West", groups) == []
    assert len(figures.group_problems("- The worst zones are East and West", groups)) == 1


def model(draft: str, corrected: str | None, calls: list | None = None) -> httpx.MockTransport:
    """A model behind OpenRouter: a search that finds one page, the draft, and what a correction comes back as
    (None: nothing at all)."""
    def answer(r: httpx.Request) -> httpx.Response:
        body = json.loads(r.content)
        if calls is not None:
            calls.append(body)
        if body.get("plugins"):
            return httpx.Response(200, json={"choices": [{"message": {"content": "- PNGRB sets norms [x]",
                "annotations": [{"type": "url_citation", "url_citation": {
                    "url": "https://pngrb.gov.in/ufg", "title": "UFG norms", "content": "India"}}]}}]})
        if body["messages"][0]["content"].startswith("You correct"):
            return httpx.Response(200, json={"choices": [{"message": {"content": corrected}}]})
        return httpx.Response(200, json={"choices": [{"message": {"content": draft}}]})
    return httpx.MockTransport(answer)


# A list of names: said under Figures to check, and never changed (0.82.36, see test_retest_08235_fixes)
TOP5 = "- Top 5 DRSs by loss volume: S-01, S-02, S-03, S-20, S-31 [P1]"
# A station's own figure: the data gives the number, and only a model can rewrite the line around it
OWN = "- S-03: 0.90 MMSCM lost [P1]"
OWN_WRONG = "Wrong: S-03 in DRS: the data gives 0.38 million SCM (difference), the line says 0.90 MMSCM"


def test_what_could_not_be_put_right_is_said_above_the_sources():
    """R17, #250: the note was written, then cut off with the model's own "## Sources"."""
    draft = f"# UFG\n\n## Where\n{TOP5}\n- Norms [1]\n\n## Sources\n1. made up. https://x.example\n"
    notes, calls = [], []
    text = research.on_hub(CFG, "Where is the gas lost?", SCOPE, model(draft, draft, calls), alive=notes.append,
                           project=[("Northgate data (doc)", workbook())])
    assert text.count("## Sources") == 1 and "x.example" not in text
    assert "> **Figures to check.** These did not hold when checked against the client's data: The 5 largest" in text
    assert text.index("Figures to check") < text.index("## Sources")
    # which stations a list names is the reader's to settle: the line stands as written, no model is asked to
    # change it, and nothing says a correction was made
    assert TOP5 in text and not any(b["messages"][0]["content"].startswith("You correct") for b in calls)
    assert not any(n.startswith("correcting") or "the correction" in n for n in notes)
    assert notes[-1] == ("left for the reader under Figures to check: 1 figure(s) against the client's data, "
                         "0 line(s) of the document's own working")
    # a figure a model was asked about and left as it was: it answered, and asking again gets the same
    draft = f"# UFG\n\n## Where\n{OWN}\n- Norms [1]\n"
    notes = []
    research.on_hub(CFG, "Where is the gas lost?", SCOPE, model(draft, draft), alive=notes.append,
                    project=[("Northgate data (doc)", workbook())])
    assert notes[-3:] == ["correcting 1 figure(s) or line(s) the checks found", "the correction came back unchanged",
                          "left for the reader under Figures to check: 1 figure(s) against the client's data, "
                          "0 line(s) of the document's own working"]


def test_arithmetic_goes_first_and_the_model_is_asked_only_for_what_is_left():
    """The dry runs on the hosted platform. Asked for the whole document, the reasoning model spent 8,000 tokens
    thinking and wrote nothing; asked for the wrong lines with its reasoning off, it answered in 355 tokens, and
    left the plainest one as it was. So what the data settles is settled here, and the model gets the rest: a
    figure in a line that has to be reworded. Names are for neither (0.82.36)."""
    zones = "- North and Central zones hold the largest losses; Central has the highest loss rate [P1]"
    draft = (f"# UFG — ₹230 Crore a year\n\n## Where the gas goes\n{zones}\n{TOP5}\n{OWN}\n"
             "- 8.2 MMSCM lost, ₹230 Cr/year [P1]\n- 5 DRSs hold 45% of the loss [P1]\n- Norms [1]\n")
    calls, notes, told = [], [], []
    reply = ("Here are the lines.\nL6: S-03: 0.38 MMSCM lost [P1]\nL9: - Norms, rewritten [1]\n"
             "L5: - Top 5 DRSs by loss volume: S-01, S-02, S-03, S-04, S-05 [P1]\n"
             "L4: - North and West zones hold the largest losses; Central has the highest loss rate [P1]")
    cfg = {**CFG, "url": "https://openrouter.ai/api/v1"}
    text = research.on_hub(cfg, "Where is the gas lost?", SCOPE, model(draft, reply, calls), alive=notes.append,
                           told=told, project=[("Northgate data (doc)", workbook())])
    # by arithmetic: the title, the value, the share of the five largest
    assert "# UFG — ₹22.96 Crore a year" in text and "8.2 MMSCM lost, ₹22.96 Cr/year" in text
    assert "- 5 DRSs hold 23.2% of the loss [P1]" in text
    assert told == ["3 figure(s) were put right by arithmetic.",
                    "2 figures could not be settled: see “Figures to check” at the end of the document."]
    # by the model: the one figure left, with its reasoning off, and only that line is taken from its reply
    asked = [b for b in calls if b["messages"][0]["content"].startswith("You correct")]
    assert len(asked) == 1 and asked[0]["reasoning"] == {"enabled": False} and asked[0]["max_tokens"] == 4000
    assert asked[0]["messages"][1]["content"] == f"L6: {OWN}\n  {OWN_WRONG}"
    assert "- S-03: 0.38 MMSCM lost [P1]" in text                       # its bullet mark kept
    assert "- Norms [1]" in text and "rewritten" not in text
    # by neither: which zones lead and which stations a list names. They stand as written, though the reply
    # rewrote them unasked, and the note says what the data has
    assert zones in text and TOP5 in text
    note = text[text.index("> **Figures to check.**"):]
    assert "By Zone the data's largest (difference) are North 2.20 million SCM, West 2.10 million SCM" in note
    assert "The 5 largest in DRS by difference are S-01, S-02, S-03, S-04, S-05; the line also names S-20" in note
    assert "reasoning" not in next(b for b in calls if not b.get("plugins") and b not in asked)   # the writer thinks
    # a hub whose model is not behind OpenRouter is not sent a field its server may not know
    calls.clear()
    research.on_hub(CFG, "Where is the gas lost?", SCOPE, model(draft, reply, calls),
                    project=[("Northgate data (doc)", workbook())])
    assert all("reasoning" not in b for b in calls)


def test_a_corrected_line_is_taken_only_if_it_leaves_less_wrong():
    draft = f"# UFG\n\n## Where\n{OWN}\n{OWN.replace('S-03', 'S-07')}\n- Norms [1]\n"
    notes: list[str] = []
    cfg = {**CFG, "url": "https://openrouter.ai/api/v1"}
    worse = "L4: - S-03: 0.95 MMSCM lost [P1]"
    text = research.on_hub(cfg, "Where is the gas lost?", SCOPE, model(draft, worse), alive=notes.append,
                           project=[("Northgate data (doc)", workbook())])
    assert "the correction came back no better" in notes and "0.95" not in text and "Figures to check" in text
    # each line on its own: the one that leaves less wrong is kept, the other is not
    mixed = worse + "\nL5: - S-07: 0.34 MMSCM lost [P1]"
    text = research.on_hub(cfg, "Where is the gas lost?", SCOPE, model(draft, mixed),
                           project=[("Northgate data (doc)", workbook())])
    assert "- S-07: 0.34 MMSCM lost [P1]" in text and "0.95" not in text
    assert OWN in text and text.count("Figures to check") == 1


def test_a_correction_that_cannot_be_asked_does_not_fail_the_document():
    """A provider that will not take the request (a model whose reasoning cannot be turned off, an allowance
    that ran out between the writing and the second look): the document is kept, checked and said."""
    draft = f"# UFG\n\n## The loss\n- 8.2 MMSCM lost, ₹230 Cr/year [P1]\n{OWN}\n"
    seen: list = []

    def net(r: httpx.Request) -> httpx.Response:
        body = json.loads(r.content)
        if body.get("plugins"):
            return httpx.Response(200, json={"choices": [{"message": {"content": "- nothing", "annotations": []}}]})
        if body["messages"][0]["content"].startswith("You correct"):
            seen.append(body.get("reasoning"))
            return httpx.Response(400, json={"error": {"message": "reasoning cannot be disabled"}})
        return httpx.Response(200, json={"choices": [{"message": {"content": draft}}]})
    notes: list[str] = []
    text = research.on_hub({**CFG, "url": "https://openrouter.ai/api/v1"}, "Where is the gas lost?", SCOPE,
                           httpx.MockTransport(net), alive=notes.append,
                           project=[("Northgate data (doc)", workbook())])
    # refused with the reasoning off, sent again with a low effort (as the model must think), and the second look
    # likewise
    assert seen == [{"enabled": False}, {"effort": "low"}, {"effort": "low"}]
    assert sum(n.startswith("the correction could not be asked (HTTP 400") for n in notes) == 2
    assert "₹22.96 Cr/year" in text and "Figures to check" in text and OWN in text


def test_when_the_correction_comes_back_empty_arithmetic_has_still_put_the_figures_right():
    """R17, #250: ₹428 crore for ₹42.8 crore in the title and the body, and a correction that changed nothing."""
    draft = f"# UFG — ₹230 Crore a year\n\n## The loss\n- 8.2 MMSCM lost, ₹230 Cr/year [P1]\n{OWN}\n- Norms [1]\n"
    notes, told = [], []
    text = research.on_hub(CFG, "Where is the gas lost?", SCOPE, model(draft, None), alive=notes.append,
                           project=[("Northgate data (doc)", workbook())], told=told)
    assert "# UFG — ₹22.96 Crore a year" in text and "8.2 MMSCM lost, ₹22.96 Cr/year" in text
    assert "230" not in text and told == [
        "2 figure(s) were put right by arithmetic.",
        "1 figure could not be settled: see “Figures to check” at the end of the document."]
    assert "the correction came back empty: asking once more" in notes and "the correction came back empty" in notes
    assert any(n.startswith("put right by arithmetic, 2 figure(s): ") and "8.2 MMSCM × ₹28 per SCM = ₹22.96 crore"
               in n for n in notes)
    assert "Figures to check" in text and "the line says 0.90 MMSCM" in text    # what only a model could rewrite


def test_a_model_that_writes_nothing_is_asked_once_more_and_an_empty_document_is_never_kept():
    notes: list[str] = []
    with pytest.raises(RuntimeError, match="the model wrote nothing"):
        research.on_hub(CFG, "Where is the gas lost?", SCOPE, model("", None), alive=notes.append,
                        project=[("Northgate data (doc)", workbook())])
    assert "the model wrote nothing: asking once more" in notes
    drafts = iter(["", "# UFG\n\n- North leads [P1]\n- Norms [1]\n"])
    thought: list = []

    def second_time(r: httpx.Request) -> httpx.Response:
        body = json.loads(r.content)
        if not body.get("plugins"):
            thought.append(body.get("reasoning"))
        if body.get("plugins"):
            return httpx.Response(200, json={"choices": [{"message": {"content": "- Norms [x]", "annotations": [
                {"type": "url_citation", "url_citation": {"url": "https://pngrb.gov.in/ufg", "title": "UFG norms",
                                                          "content": "India"}}]}}]})
        return httpx.Response(200, json={"choices": [{"message": {"content": next(drafts)}}]})
    text = research.on_hub({**CFG, "url": "https://openrouter.ai/api/v1"}, "Where is the gas lost?", SCOPE,
                           httpx.MockTransport(second_time), project=[("Northgate data (doc)", workbook())])
    assert text.startswith("# UFG") and "North leads [P1]" in text
    assert thought == [None, {"enabled": False}]        # the second time without the reasoning that ate the first


def test_a_document_cut_off_part_way_is_written_again_without_the_reasoning():
    """A long deck and a reasoning model share 8,000 tokens: when the reasoning takes most of them, the document
    stops in the middle of a slide, and was kept so."""
    whole = "# UFG\n\n## The loss\n- North leads [P1]\n\n## What to do\n- Calibrate the meters first [P1]\n"
    asked: list = []

    def net(r: httpx.Request) -> httpx.Response:
        body = json.loads(r.content)
        if body.get("plugins"):
            return httpx.Response(200, json={"choices": [{"message": {"content": "- nothing", "annotations": []}}]})
        asked.append(body.get("reasoning"))
        if len(asked) == 1:
            return httpx.Response(200, json={"choices": [{"finish_reason": "length",
                                                          "message": {"content": whole[:38]}}]})
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": whole}}]})
    notes: list[str] = []
    text = research.on_hub({**CFG, "url": "https://openrouter.ai/api/v1"}, "Where is the gas lost?", SCOPE,
                           httpx.MockTransport(net), alive=notes.append,
                           project=[("Northgate data (doc)", workbook())])
    assert asked == [None, {"enabled": False}] and "Calibrate the meters first" in text
    assert "the model ran out of tokens part way through the document: asking once more" in notes


def test_an_earlier_answer_is_passed_on_only_when_its_figures_hold():
    """R17: the three answers shared a title, a "45%" and a list of stations with an answer of five rounds
    earlier; the writer was given the oldest answers, and copied them."""
    calls, notes = [], []
    project = [("Northgate data (doc)", workbook()), ("Kickoff notes (notes)", "The CEO wants UFG under 2%."),
               ("Consulting #9 - Newest (doc)", "# Newest\n- 8.2 MMSCM lost, ₹22.96 crore a year\n"),
               ("Deck #8 - Ten times out (doc)", "# Ten times out\n- 8.2 MMSCM lost, ₹230 Cr a year\n"),
               ("Consulting #7 - Fine (doc)", "# Fine\n- North loses most\n"),
               ("Consulting #6 - Older (doc)", "# Older\n- West is next\n"),
               ("Consulting #3 - Named (doc)", "# Named\n- 5 DRSs hold 45% of UFG\n")]
    research.on_hub(CFG, "Turn the answer to #3 into a board deck", SCOPE,
                    model("# UFG\n\n- North leads [P1]\n", None, calls), alive=notes.append, project=project)
    system, sent = (calls[-1]["messages"][k]["content"] for k in (0, 1))
    assert "left out 1 earlier answer(s) whose figures do not hold against the client's data" in notes
    assert "Ten times out" not in sent and "Older" not in sent             # wrong, and one too many
    # the one the question names is a document of this one, whole; the newest two of the others are given by what
    # they concluded, after the documents, and are no [P] of anything (0.82.36)
    order = [sent.index(x) for x in ("[P1] Northgate data", "[P2] Kickoff notes", "[P3] Consulting #3 - Named",
                                     "Answers given before in this project, each by what it concluded (not "
                                     "sources: cite none of them, and take no figure from them):",
                                     "- Consulting #9 - Newest (doc): Newest. 8.2 MMSCM lost, ₹22.96 crore a year",
                                     "- Consulting #7 - Fine (doc): Fine. North loses most")]
    assert order == sorted(order) and "[P4]" not in sent and "# Named\n- 5 DRSs hold 45% of UFG" in sent
    assert "Write this document afresh" in system and "it was wrong" in system
    assert "They are not sources: cite none of them" in system
    assert sent.index("--- Money, worked out here from the client's own price") < sent.index("[P1]")
    assert "Sheet DRS_Monthly, difference: 8.20 MMSCM = ₹22.96 crore" in sent
    assert "The target in the question" not in sent                 # this question sets none
    # with no earlier answer there is nothing to say of one
    research.on_hub(CFG, "Where is the gas lost?", SCOPE, model("# UFG\n\n- North leads [P1]\n", None, calls),
                    project=project[:2])
    assert "Write this document afresh" not in calls[-1]["messages"][0]["content"]


def test_the_writer_is_given_the_target_worked_out_and_a_wrong_saving_is_said():
    draft = ("# UFG\n\n## Halving UFG to 1% saves ₹11.5 crore a year\n- The gap of 4.7 MMSCM = ₹13.16 crore [P1]\n"
             "- Norms [1]\n")
    calls: list = []
    text = research.on_hub(CFG, "We lose 2.3% of our gas: how do we bring it under 1% within a year?", SCOPE,
                           model(draft, draft, calls), project=[("Northgate data (doc)", workbook())])
    writing = next(b for b in calls if not b.get("plugins") and not b["messages"][0]["content"].startswith("You c"))
    assert "4.70 MMSCM = ₹13.16 crore is what reaching it recovers" in writing["messages"][1]["content"]
    correcting = next(b for b in calls if b["messages"][0]["content"].startswith("You correct"))
    assert correcting["messages"][1]["content"].startswith(
        "L3: ## Halving UFG to 1% saves ₹11.5 crore a year\n  To check, and to change only if the figure is what "
        "the line says it is (leave it if it is something else, a cost or a revenue): Reaching 1% recovers ₹13.16")
    assert "Figures to check" in text and "Reaching 1% recovers ₹13.16 crore" in text


def test_a_deep_research_is_told_to_build_on_its_sources():
    def net(r: httpx.Request) -> httpx.Response:
        body = json.loads(r.content)
        seen.append(body)
        if body["model"] == "deep":
            lines = ['data: {"choices": [{"delta": {"content": "- Norms [1]"}}]}',
                     'data: {"choices": [{"delta": {}}], "citations": ["https://pngrb.gov.in/ufg"]}', "data: [DONE]"]
            return httpx.Response(200, text="\n\n".join(lines) + "\n\n", headers={"content-type": "text/event-stream"})
        return httpx.Response(200, json={"choices": [{"message": {"content": "# UFG\n\n- Norms [1]\n"}}]})
    seen: list = []
    told: list = []
    research.on_hub({**CFG, "url": "https://openrouter.ai/api/v1", "deep": "deep"}, "UFG norms in Indian city gas",
                    {**SCOPE, "deep": True}, httpx.MockTransport(net), told=told)
    assert seen[0]["model"] == "deep" and told == ["Researched in depth: 1 of the 1 sources the research model "
                                                   "named are cited."]
    assert "The research was a deep one" in seen[-1]["messages"][0]["content"]


ANSWER = ("# Where the gas goes\n\n## The loss\n- 8.2 MMSCM is lost, ₹22.96 crore a year [P1]\n"
          "- The regulator's norm is 2% [5]\n- Smart meters cut losses elsewhere [1][5]\n- An aside [9]\n\n"
          "## Sources\n1. Smart meters. https://meters.example/study\n5. UFG norms. https://pngrb.gov.in/ufg\n"
          "P1. Northgate data (doc) (the project's own document)\n")


def test_a_deck_of_an_answer_is_built_on_that_answer_and_its_sources():
    """R18, #254: "Turn the answer to #252 into a board deck" searched the web for that sentence, cited none of
    what it found, and listed all ten pages (a World Bank update, press releases) as the deck's sources."""
    calls, notes = [], []
    deck = "# Board deck\n\n## The loss\n- 8.2 MMSCM, ₹22.96 crore a year [P1]\n- The norm is 2% [2]\n"
    project = [("Northgate data (doc)", workbook()), ("Consulting #252 - Where is the gas lost (doc)", ANSWER),
               ("Consulting #240 - Something else (doc)", "# Else\n- North loses most\n")]
    text = research.on_hub(CFG, "Turn the answer to #252 (Where is the gas lost) into a board deck", SCOPE,
                           model(deck, None, calls), alive=notes.append, project=project)
    assert not any(c.get("plugins") for c in calls)                 # the answer was researched when it was written
    assert "building on the earlier answer and its 2 source(s): no new search" in notes
    system, sent = (calls[-1]["messages"][k]["content"] for k in (0, 1))
    # its sources under the numbers its text now gives them, and its own list of them gone
    assert "The regulator's norm is 2% [2]" in sent and "Smart meters cut losses elsewhere [1][2]" in sent
    assert "- An aside\n" in sent and "## Sources\n1. Smart meters" not in sent
    assert "[1] Smart meters — https://meters.example/study" in sent and "[2] UFG norms — https://pngrb.gov.in/ufg" \
        in sent
    assert "this document is built on it" in system and "Write this document afresh" in system   # #240 is context
    # of the answer's two pages the deck cites one: its list is that page, numbered from 1
    assert "- The norm is 2% [1]\n" in text
    assert text.endswith("## Sources\n1. UFG norms. https://pngrb.gov.in/ufg\n"
                         "P1. Northgate data (doc) (the project's own document)\n")
    # a question that asks more of the answer than to present it is still searched for; what is found is numbered
    # after the answer's own sources, whose numbers its text keeps
    calls.clear()
    research.on_hub(CFG, "Using #252, what changes if gas costs ₹35 per SCM?", SCOPE, model(deck, None, calls),
                    project=project[:2])
    assert len([c for c in calls if c.get("plugins")]) == 2
    sent = calls[-1]["messages"][1]["content"]
    assert "The regulator's norm is 2% [2]" in sent and "[2] UFG norms — https://pngrb.gov.in/ufg" in sent
    # asked for as Deep, the research is still run, and what it finds is numbered after the answer's own
    calls.clear()

    def deep_too(r: httpx.Request) -> httpx.Response:
        body = json.loads(r.content)
        calls.append(body)
        if body["model"] == "deep":
            lines = ['data: {"choices": [{"delta": {"content": "- Peers reached 1.5% [1]"}}]}',
                     'data: {"choices": [{"delta": {}}], "citations": ["https://peers.example/a"]}', "data: [DONE]"]
            return httpx.Response(200, text="\n\n".join(lines) + "\n\n", headers={"content-type": "text/event-stream"})
        return httpx.Response(200, json={"choices": [{"message": {"content": deck + "- Peers reached 1.5% [3]\n"}}]})
    text = research.on_hub({**CFG, "url": "https://openrouter.ai/api/v1", "deep": "deep"},
                           "Turn the answer to #252 into a board deck", {**SCOPE, "deep": True},
                           httpx.MockTransport(deep_too), project=project[:2])
    sent = calls[-1]["messages"][1]["content"]
    assert "- Peers reached 1.5% [3]" in sent and "[3] peers.example — https://peers.example/a" in sent
    assert "- The norm is 2% [1]\n- Peers reached 1.5% [2]\n" in text
    assert "1. UFG norms. https://pngrb.gov.in/ufg\n2. peers.example. https://peers.example/a" in text


def test_what_was_found_reaches_the_writer_under_the_numbers_it_cites_by():
    """R17 and R18: 2 of the 20 sources of a deep research cited, twice. Each fact came with its page's link,
    and the writer had to look the link up in the numbered list to cite it."""
    def net(r: httpx.Request) -> httpx.Response:
        body = json.loads(r.content)
        seen.append(body)
        if body["model"] == "deep":     # its own numbering: 1, 2, 3 in the order it read them
            lines = ['data: {"choices": [{"delta": {"content": "- Norms are 2% [3]\\n- Peers reached 1.5% [3] [1]"}}]}',
                     'data: {"choices": [{"delta": {}}], "citations": ["https://a.example/1", "https://b.example/2", '
                     '"https://c.example/3"]}', "data: [DONE]"]
            return httpx.Response(200, text="\n\n".join(lines) + "\n\n", headers={"content-type": "text/event-stream"})
        return httpx.Response(200, json={"choices": [{"message": {"content": "# UFG\n\n- Norms are 2% [1]\n"}}]})
    seen: list = []
    told: list = []
    text = research.on_hub({**CFG, "url": "https://openrouter.ai/api/v1", "deep": "deep"}, "UFG norms in India",
                           {**SCOPE, "deep": True}, httpx.MockTransport(net), told=told)
    sent = seen[-1]["messages"][1]["content"]
    # the page the findings lean on most is the first in the list, and the findings say [1] where it is meant
    assert "[1] c.example — https://c.example/3" in sent and "[2] a.example — https://a.example/1" in sent
    assert "- Norms are 2% [1]\n- Peers reached 1.5% [1] [2]" in sent and "[https://" not in sent
    assert "keep it with the fact" in sent
    assert told == ["Researched in depth: 1 of the 3 sources the research model named are cited."]
    assert "## Sources\n1. c.example. https://c.example/3\n" in text and "a.example" not in text


def test_only_what_is_cited_is_listed_as_a_source():
    found = research.on_hub(CFG, "Where is the gas lost?", SCOPE, model("# UFG\n\n- North leads [P1]\n", None),
                            project=[("Northgate data (doc)", workbook())])
    assert found.endswith("## Sources\nP1. Northgate data (doc) (the project's own document)\n")
    assert "pngrb.gov.in" not in found                  # found, not used: not a source of anything said here
    none = research.on_hub(CFG, "Where is the gas lost?", SCOPE, model("# UFG\n\n- North leads\n", None),
                           project=[("Northgate data (doc)", workbook())])
    assert none.endswith("## Sources\nNo source is cited in this document.\n")


def wait_done(c, tid):
    for _ in range(100):
        t = c.get(f"/api/tasks/{tid}", headers=H).json()
        if t["status"] in ("done", "open"):
            return t
        time.sleep(0.05)
    return t


def test_the_clients_documents_are_never_crowded_out_by_earlier_answers(database, tmp_path):
    """R17: with twelve answers in the project, the hub's writer was given twelve answers and neither of the
    client's documents; and the oldest answers, not the newest."""
    ask = "Our city gas network loses 4.8% of its gas as unaccounted-for gas. Find where it is lost."
    calls: list = []
    env = {"AGENTCOLLAB_SWARM_URL": "https://openrouter.ai/api/v1", "AGENTCOLLAB_SWARM_MODEL": "m",
           "AGENTCOLLAB_DEEP_MODEL": "off"}
    app = create_app(database, ADMIN, "mahi", files_dir=str(tmp_path / "f"), reap_interval=3600, env=env)
    with TestClient(app) as c:
        c.app.state.http_transport = model("# UFG\n\n## The loss\n- 8.2 MMSCM lost, ₹22.96 crore a year [P1]\n"
                                           "- Norms [1]\n", None, calls)
        c.post("/api/workspaces", headers=H, json={"name": "northgate", "repo": "local/northgate"})

        def keep(name: str, text: str, kind: str = "doc") -> None:
            r = c.post("/api/artifacts", headers=H, json={"workspace": "northgate", "name": name, "kind": kind,
                                                          "text": text})
            assert r.status_code == 200, r.text
        for n in range(1, 14):
            keep(f"Consulting #{n} - An older question {n}", f"# Answer {n}\n- answer number {n} said this\n")
        same = consult.doc_name(consult.title(ask), 0).split(" - ", 1)[-1]
        keep(f"Consulting #14 - {same}", "# The same question, answered before\n- copied forward\n")
        keep("Northgate UFG data", workbook())
        keep("Kickoff meeting notes", "The CEO wants UFG under 2% within a year.", "notes")
        t = c.post("/api/workspaces/northgate/consult", headers=H, json={"question": ask}).json()
        done = wait_done(c, t["id"])
        assert done["status"] == "done", done
        sent = calls[-1]["messages"][1]["content"]
        assert "[P1] Northgate UFG data (doc)" in sent and "[P2] Kickoff meeting notes (notes)" in sent
        assert "answer number 13 said this" in sent and "answer number 12 said this" in sent     # the newest two
        assert "answer number 11 said this" not in sent and "answer number 1 said this" not in sent
        assert "copied forward" not in sent                 # asked again, it is worked out afresh
        assert "₹22.96 crore" in done["result"]


def test_how_it_was_done_is_said_whole_and_the_answer_gives_way_at_a_word(database, tmp_path):
    """R17: "… - Quick w Researched in depth: 7 of the 19 sources…" cut the answer in the middle of a word."""
    ask = "Our city gas network loses 4.8% of its gas as unaccounted-for gas. Find where it is lost."
    long = "# UFG — ₹230 Crore a year\n\n## The loss is in the measurement, and it is large\n" + "".join(
        f"- Finding number {n}: the meters at the stations drift and nobody checks them, 8.2 MMSCM lost, "
        f"₹230 Cr/year [P1]\n" for n in range(1, 9))
    env = {"AGENTCOLLAB_SWARM_URL": "https://openrouter.ai/api/v1", "AGENTCOLLAB_SWARM_MODEL": "m",
           "AGENTCOLLAB_DEEP_MODEL": "off"}
    app = create_app(database, ADMIN, "mahi", files_dir=str(tmp_path / "f"), reap_interval=3600, env=env)
    with TestClient(app) as c:
        c.app.state.http_transport = model(long, None)
        c.post("/api/workspaces", headers=H, json={"name": "northgate", "repo": "local/northgate"})
        c.post("/api/artifacts", headers=H, json={"workspace": "northgate", "name": "Northgate UFG data",
                                                  "kind": "doc", "text": workbook()})
        t = c.post("/api/workspaces/northgate/consult", headers=H, json={"question": ask}).json()
        done = wait_done(c, t["id"])
        assert done["status"] == "done", done
        # (the stand-in for the model wrote a deck where an answer was asked for, which is said too)
        assert "… 9 figure(s) were put right by arithmetic. It has no section on: the recommendation, the " \
            "framework, " in done["result"] and done["result"].endswith(", the target, how it is measured.")
        assert len(done["result"]) <= 600 and "₹22.96 Cr/year" in done["result"] and "230" not in done["result"]
        assert "put right by arithmetic, 9 figure(s)" in done["progress"]
