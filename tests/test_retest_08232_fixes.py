"""After R22, 0.82.32 was run on the hosted platform over the question of #263, once on the hub's usual model and
once on the "Accurate" one, nothing saved. The Accurate answer's sums were all right, and the new check called one
of them a hundred times out: "recovery = 1.8 points × 318.46 MMSCM = 5.73 MMSCM", read as a bare 1.8. The usual
model's answer had slips the check did not see: "5.8 MMSCM/yr; 50% recoverable → 0.5 MMSCM", and AMR priced at
₹2,200 a meter among the assumptions with "69k meters … ₹1.5 cr capex" among the levers. And both answers asked the
client for the Meter_Calibration sheet, "the most important gap": the client had sent it. It has no column to add
up (a date, an error in %, Yes or No), so the sums computed for the writer said nothing of it, and it lies past the
part of the workbook the writer is shown."""
from __future__ import annotations

import json

import httpx
import pytest

from agentcollab import extract, figures, research
from tests.test_advice_on_hub import ADVICE, ANSWER
from tests.test_research import DEEP_CFG, DEEP_SCOPE
from tests.test_retest_08218_fixes import CFG, ZONES, model, workbook


def said(text: str) -> list[str]:
    return [p["msg"].split(": \"")[0] for p in figures.working(text)]


# ---------- a share written in words ----------

# as the Accurate answer had them: every one of these is right
POINTS = ("- At 3.0% (my plan for month 12): recovery = 1.8 points × 318.46 MMSCM = 5.73 MMSCM = ₹16.0 crore a year "
          "(estimate).")
BIAS = ("- DRS calibration is more than a year old at many stations [P2]. One 1% bias on 318.46 MMSCM is 3.18 MMSCM "
        "= ₹8.9 crore. Calibration is the cheapest lever.")
ROLLOUT = ("Effort split: about 70% to priority 1, 20% to priority 2, 10% to priority 3, nothing to the discard box. "
           "Say no to the full smart-meter rollout [2] this year: at an assumed ₹4,000 per meter, 390,301 meters "
           "cost about ₹156 crore (assumption), nearly four times the annual loss. Pilot it only where estimated "
           "reads are highest.")
PRIZE = ("Fix measurement and billing first. Reaching 2% recovers 8.91 MMSCM, which is ₹24.94 crore a year (8.91 × "
         "10^6 SCM × ₹28). That is a stretch: 2.8 points in 12 months, against 0.4 points a year at MGL [8].")
STOPPED = ("- 4,823 stopped meters [P1]. If each under-records about 20 SCM a month, the gap is 4,823 × 20 × 12 = "
           "1.16 MMSCM = ₹3.2 crore (assumption: 20 SCM a month per domestic connection).")


def test_points_are_percentage_points():
    assert said(POINTS) == []
    for right in ("Recovery = 2.8 percentage points × 318.46 MMSCM = 8.92 MMSCM.",
                  "Recovery = 2.8 pp × 318.46 MMSCM = 8.92 MMSCM.", "Each 10 bps × 318.46 MMSCM = 0.32 MMSCM.",
                  "Each 10 basis points × 318.46 MMSCM = 0.32 MMSCM.", "Recovery = 2.8% × 318.46 MMSCM = 8.92 MMSCM.",
                  "Recovery = 2.8 per cent × 318.46 MMSCM = 8.92 MMSCM."):
        assert said(right) == [], right
    # and a slip in such a line is still one
    assert said("Recovery = 1.8 points × 318.46 MMSCM = 57.3 MMSCM.") == [
        "1.8 points × 318.46 MMSCM comes to 5.73 MMSCM, and the line says 57.3 MMSCM: ten times apart, so one of the "
        "two is wrong"]


def test_the_accurate_answers_lines_are_all_left_alone():
    assert figures.working("\n".join((POINTS, BIAS, ROLLOUT, PRIZE, STOPPED))) == []


# ---------- a share of an amount ----------

# the usual model's, in the same run
HALF = ("4. **Stopped meters:** Average consumption 100 SCM/mo × 4,823 × 12 = 5.8 MMSCM/yr; 50% recoverable → 0.5 "
        "MMSCM (est.).")


def test_a_share_of_an_amount_is_worked_out():
    # the product before it holds (100 × 4,823 × 12 is 5.79 million); half of it is not 0.5
    assert said(HALF) == ["50% of 5.8 MMSCM comes to 2.90 MMSCM; the line says 0.5 MMSCM"]
    assert said("The target is 2% of 318.46 MMSCM = 63.7 MMSCM.") == [
        "2% of 318.46 MMSCM comes to 6.37 MMSCM, and the line says 63.7 MMSCM: ten times apart, so one of the two is "
        "wrong"]
    assert said("Leaks: 30% of ₹42.78 crore is ₹1.28 crore a year.") == [
        "30% of ₹42.78 crore comes to ₹12.83 crore, and the line says ₹1.28 crore: ten times apart, so one of the "
        "two is wrong"]


@pytest.mark.parametrize("line", [
    "The target is 2% of 318.46 MMSCM = 6.37 MMSCM.",
    "One 1% bias on 318.46 MMSCM is 3.18 MMSCM = ₹8.9 crore.",
    "The top 20 hold 30.7% of the 15.28 MMSCM loss = 4.69 MMSCM.",
    "Stopped meters: 5.8 MMSCM/yr; 50% recoverable → 2.9 MMSCM (est.).",
    "The loss is ₹42.78 crore, 58% recoverable = ₹24.94 crore.",
    "A 30% cut on 15.28 MMSCM is 10.70 MMSCM left.",                  # what is left after the cut
    "A 10% rise on ₹100 crore is ₹110 crore.",                        # what the rise comes to
    "Central is 16.6% of the 15.28 MMSCM = ₹7.09 crore.",             # gas said in money: `money` checks that
    "17.7% of 390,301 connections = 69,048 estimated bills.",         # a count, not gas or money
    "Steel (pre-2005) = 65% of repair hrs (505/776).",
    "The loss is 15.28 MMSCM; 2% of that = 6.37 MMSCM is the target on 318.46 MMSCM.",    # 2% of the gas bought
    "DRS calibration recovers 1–2% of throughput [3] → 3.0 MMSCM (est.).",                # of what is not said
])
def test_a_share_that_holds_or_is_of_something_else_is_left_alone(line):
    assert figures.working(line) == []


# ---------- priced in one place, counted and costed in another ----------

PRICES = ("7. **Capex estimates:** AMR ₹2,200/meter (vendor quote benchmark); DRS calibration ₹3,000/station; steel "
          "replacement ₹50 lakh/km (trenchless).")
CELL = ("| **Low Effort** (≤₹2 cr, ≤90 days, existing crew) | **PRIORITY 1 — DO FIRST (70% effort)**<br>1. DRS meter "
        "calibration & temp/pressure correction (all 156) — ~3 MMSCM, ₹8.4 cr, ₹0.5 cr capex<br>2. AMR on "
        "estimated-bill domestics (69k meters) — ~3.5 MMSCM, ₹9.8 cr, ₹1.5 cr capex<br>3. Stopped-meter replacement "
        "(4.8k) — ~0.5 MMSCM, ₹1.4 cr, ₹0.3 cr capex<br>4. Monthly gas-balance tool + DRS owners — enabler, ₹0.2 cr "
        "| **PRIORITY 2 — DO FULLY (20% effort)**<br>5. Third-party damage prevention (one-call, patrols) — ~0.8 "
        "MMSCM, ₹2.2 cr, ₹0.4 cr |")
STEEL = ("| **High Effort** (>₹2 cr or >90 days or new process) | **PRIORITY 3 — DO SELECTIVELY (10% effort)**<br>8. "
         "Steel-main replacement Central/North (phased, 15 km) — ~2.5 MMSCM, ₹7 cr, ₹8 cr capex, 9 mo<br>9. Full "
         "smart-meter rollout (prepaid, shut-off) — ~2 MMSCM, ₹5.6 cr, ₹12 cr capex, 12 mo |")
ASKED = "2. Accept 15 km steel replacement in Central/North at ~₹7.5 cr capex (payback 11 months at ₹7 cr/yr recovery)?"


def test_what_one_costs_is_held_against_what_so_many_are_said_to_cost_elsewhere():
    got = figures.working("\n".join((CELL, STEEL, "", "## Assumptions", PRICES, ASKED)))
    # 69,000 meters at ₹2,200 are ₹15 crore, not ₹1.5 crore. 15 km at ₹50 lakh are ₹7.5 crore, as both lines have it
    assert [p["msg"] for p in got] == [
        "69k meters at ₹2,200/meter comes to ₹15.18 crore, and the line says ₹1.5 cr: ten times apart, so one of "
        "the two is wrong: \"AMR on estimated-bill domestics (69k meters) — ~3.5 MMSCM, ₹9.8 cr, ₹1.5 cr capex\""]
    assert got[0]["line"] == 0 and got[0]["old"] == "₹1.5 cr" and got[0]["new"] is None
    # of a long line, the part that says it is what is quoted: not the first 160 characters of a table's row
    assert "PRIORITY 1" not in got[0]["msg"]


@pytest.mark.parametrize("lines", [
    # what they save is no cost
    ("AMR ₹2,200/meter (benchmark).", "AMR on 69k meters saves ₹15 lakh a year in reading cost."),
    # priced by another name: these meters are not the AMR ones
    ("AMR ₹2,200/meter (benchmark).", "Smart prepaid rollout to 69k meters — ₹1.5 cr capex"),
    # two prices for a meter, and the line does not say which
    ("AMR ₹2,200/meter; AMR with shut-off ₹4,000/meter.", "AMR on 69k meters — ₹1.5 cr capex"),
    # a rate over time is no price of one
    ("Reading contract ₹150/month per route.", "20 routes — ₹3 lakh capex"),
    # not a power of ten apart: a scope the price does not cover, or a discount; nobody can say from here
    ("AMR ₹2,200/meter (benchmark).", "AMR on 69k meters — ₹9 cr capex"),
    # and where the two agree
    ("AMR ₹2,200/meter (benchmark).", "AMR on 69k meters — ₹15.2 cr capex"),
    (ROLLOUT,),
])
def test_a_price_is_not_held_against_what_it_does_not_price(lines):
    assert figures.working("\n".join(lines)) == []


def test_the_usual_models_answer_gets_both_of_its_slips_under_figures_to_check():
    answer = ANSWER.replace("## Assumptions\n", "## Assumptions\n" + HALF + "\n" + PRICES + "\n").replace(
        "## Next steps\n", "## Next steps\n- AMR on estimated-bill domestics (69k meters): ₹1.5 cr capex\n")
    assert answer.count("69k meters") == 1 and HALF in answer
    notes, told = [], []
    text = research.on_hub(CFG, "Where is the gas lost?", ADVICE, model(answer, "L1: nothing"), alive=notes.append,
                           told=told)
    note = text.split("> **Figures to check.** ")[1].split("\n\n## Sources")[0]
    assert note.startswith("The working these lines show does not come to what they say, and the client's data does "
                           "not say which side is wrong: ")
    assert "50% of 5.8 MMSCM comes to 2.90 MMSCM; the line says 0.5 MMSCM" in note
    assert "69k meters at ₹2,200/meter comes to ₹15.18 crore, and the line says ₹1.5 cr: ten times apart" in note
    assert told == ["2 figures could not be settled: see “Figures to check” at the end of the document."]


# ---------- a sheet with nothing to add up ----------

def calibration(marked: int = 10) -> str:
    """The forty stations of `workbook`, each with when its meter was last calibrated, the error found, and whether
    that is above 1%: the first ten are."""
    rows = []
    for i in range(1, 41):
        error = round(1.2 + i / 10, 2) if i <= marked else round(0.1 + (i % 7) / 10, 2)
        rows.append(f"S-{i:02d} | {ZONES[(i - 1) % 4]} | 2025-{i % 11 + 1:02d}-{i % 27 + 1:02d} | {error} | "
                    f"{'Yes' if error > 1 else 'No'}")
    return (f"\n\n--- Sheet Meter_Calibration ({len(rows) + 1} rows) ---\n"
            "DRS | Zone | Last calibrated | Error found (%) | Above 1%\n" + "\n".join(rows))


def test_a_sheet_with_no_column_to_add_up_is_counted():
    groups, totals = [], []
    sums = extract.table_summary(workbook() + calibration(), groups, totals)
    block = sums.split("\n\n")[1].splitlines()
    assert block[0] == ("Sheet Meter_Calibration, computed from all 40 data rows (one for each DRS). It has no "
                        "column to add up: its rows are counted.")
    assert block[1] == "Last calibrated: from 2025-01-07 to 2025-11-22"
    assert block[2] == ("Error found (%) (a rate: not added up): from 0.10 (S-35) to 2.20 (S-10); the rows' plain "
                        "average 0.74, their median 0.50")
    assert block[3].startswith("  The 10 highest Error found (%): S-10 (Zone West) 2.20; S-09 (Zone North) 2.10; ")
    assert block[4].startswith("By Zone, most rows first: Central: rows 10, Error found (%) average 0.67, Above 1%: "
                               "No 8, Yes 2; East: rows 10, ")
    # how many are above 1%: what the answer key of the test kit has as "41 of 156", and no answer could say
    assert block[5] == ("By Above 1%, most rows first: No: rows 30, Error found (%) average 0.41; Yes: rows 10, Error "
                        "found (%) average 1.75")
    # which they are, where a kind has few (0.82.37): not the thirty, and not the zones the other sheet has itself
    assert block[6] == "  Above 1% Yes: S-01, S-02, S-03, S-04, S-05, S-06, S-07, S-08, S-09, S-10"
    # and what the other sheet's loss comes to at the stations it marks: read off neither sheet alone
    assert block[7] == ("  Set against sheet DRS_Monthly by DRS: of its difference 8,200,000, the 30 with Above 1% No "
                        "hold 4,650,000 (56.7% of it; 1.79% of their Gas in (SCM)); the 10 with Above 1% Yes hold "
                        "3,550,000 (43.3% of it; 3.94% of their Gas in (SCM))")
    assert len(block) == 8
    # the sums the checks go by are what they were: nothing of a count is a group to look for in a line
    assert [(g["sheet"], g["column"]) for g in groups] == [("DRS_Monthly", c) for c in ("Month", "DRS", "Zone")]
    assert extract.group_sums(workbook() + calibration()) == extract.group_sums(workbook())
    assert extract.sheet_totals(workbook() + calibration()) == extract.sheet_totals(workbook())
    assert sums.startswith(extract.table_summary(workbook()).rstrip("\n"))


def test_a_rate_is_given_by_its_range_and_never_added_up():
    months = "\n".join(f"2026-{m:02d} | {1000 + m} | {900 + m} | {4.7 + m / 100:.2f}" for m in range(1, 13))
    sums = extract.table_summary("--- Sheet Purchases (13 rows) ---\nMonth | Gas bought (SCM) | Gas billed (SCM) | "
                                 "UFG %\n" + months)
    assert "Totals: Gas bought (SCM) 12,078; Gas billed (SCM) 10,878; difference 1,200" in sums
    assert ("UFG % (a rate: not added up): from 4.71 (2026-01) to 4.82 (2026-12); the rows' plain average 4.76, "
            "their median 4.76") in sums.splitlines()
    assert "highest UFG %" not in sums                  # twelve rows are all shown: no need of their highest
    # and what one row of a column that is added up runs from and to, with whose row it is
    assert ("Each row: Gas bought (SCM) from 1,001 (2026-01) to 1,012 (2026-12), average 1,006; Gas billed (SCM) "
            "from 901 (2026-01) to 912 (2026-12), average 906") in sums.splitlines()


def test_what_one_row_runs_to_is_given_with_the_totals():
    """An answer of the run: "Repair hours exceed 24 h for several leaks". The log's longest repair took 8.4 hours;
    the writer had the 776 hours of all 240 and no way to know."""
    leaks = "\n".join(f"L-{i:04d} | {ZONES[i % 4]} | {'Steel' if i % 3 else 'PE'} | {0.6 + (i % 14) * 0.6:.1f}"
                      for i in range(1, 41))
    sums = extract.table_summary(f"--- Sheet Leak_Log (41 rows) ---\nLeak | Zone | Pipe | Hours to repair\n{leaks}")
    assert "Each row: Hours to repair from 0.60 (L-0014) to 8.40 (L-0013), average 4.50" in sums.splitlines()
    # a sheet of many rows for each station names no row: the months of forty stations
    assert "Each row: Gas in (SCM) from 2,500,000 to 5,000,000, average 4,375,000; Gas billed (SCM) from " \
        in extract.table_summary(workbook())


def test_marks_are_set_against_another_sheet_only_where_both_are_about_the_same_things():
    # the other sheet has a Zone of its own, and its own sums by it: the calibration sheet's zones add nothing
    assert "and Zone" not in extract.table_summary(workbook() + calibration()) \
        and "with Zone" not in extract.table_summary(workbook() + calibration())
    # a calibration sheet of other stations says nothing of these
    other = calibration().replace("S-", "T-")
    assert "Set against" not in extract.table_summary(workbook() + other)
    assert "By Above 1%, most rows first: No: rows 30" in extract.table_summary(workbook() + other)
    # words alone are no table: a README, a list of names
    names = "\n".join(f"Person {i} | notes on what person {i} said at the kick-off" for i in range(1, 9))
    assert extract.table_summary("--- Sheet People (9 rows) ---\nName | Notes\n" + names) == ""


def test_the_writer_is_given_the_sheet_and_told_it_is_in_hand():
    """Both answers of the run listed "Meter_Calibration sheet" under data still needed; #263 had said "No
    calibration sheet in data — gap"."""
    calls: list = []
    research.on_hub(CFG, "Where is the gas lost?", ADVICE, model(ANSWER, "L1: nothing", calls),
                    project=[("Northgate UFG data (doc)", workbook() + calibration())])
    rules, given = calls[-1]["messages"][0]["content"], calls[-1]["messages"][1]["content"]
    assert "the 10 with Above 1% Yes hold 3,550,000 (43.3% of it; 3.94% of their Gas in (SCM))" in given
    assert "By Above 1%, most rows first: No: rows 30" in given
    assert ("the sums computed from every row speak of every sheet of it: a sheet they speak of is in hand" in rules
            and "do not list that sheet under data still needed" in rules)


def test_a_ranking_by_what_the_other_sheet_counts_is_not_a_ranking_of_the_loss():
    """With the calibration sheet in hand an answer ranks zones by it. By loss the zones are North, West, Central,
    East; a line that names two others for their meters is right, and was not to be "put right"."""
    groups = extract.group_sums(workbook() + calibration())
    for line in ("- The largest zones by meters above 1% are Central and East.",
                 "- Meter error is worst in Central and East, the two largest zones for drift.",
                 "- Central and East are the top two zones for calibration error.",
                 "- The worst zones for estimated bills are Central and East.",
                 "- Stopped meters are highest in Central and East, the two worst zones.",
                 "- 10 of 40 DRS meters read more than 1% out at their last calibration [P1].",
                 "- The 10 DRS with meter error above 1% hold 43.3% of the loss, at a rate of 3.94% against 1.79% "
                 "for the other 30 [P1]."):
        assert figures.group_checks(line, groups) == [], line
    # said of the loss, the same names are still wrong
    assert len(figures.group_checks("- Central and East are the two worst zones by loss.", groups)) == 1
    # a line drawn through the meters' error is not one drawn through the loss: 32 of the 40 lose more than 1%
    assert figures.group_checks("- 10 DRS are above 1% error and carry 43.3% of the UFG.", groups) == []
    assert figures.group_checks("- 10 DRS run meters above 1% error; 32 DRS run UFG above 1%.", groups) == []
    wrong = figures.group_checks("- 10 DRS run meters above 1% error; 30 DRS meters have loss rates above 1%.", groups)
    assert len(wrong) == 1 and wrong[0]["msg"].startswith("32 of the 40 in DRS have a rate above 1% (difference as "
                                                          "a share)") and "the line says 30" in wrong[0]["msg"]
    # nor are the ten highest by what their meters are out by the ten that lose at the highest rate
    by_error = "- The 5 DRS with the highest error rates are S-10, S-09, S-08, S-07 and S-06 [P1]."
    assert figures.group_checks(by_error, groups) == []
    assert len(figures.group_checks(by_error.replace("error rates", "loss rates"), groups)) == 1
    # to calibrate is what is done about a loss, not what the stations are ranked by: the answers to #252 to #261
    # have "Week 1: Calibrate DRS-089, DRS-059, DRS-029, DRS-115, DRS-137 (top 5 by rate)", two of them 8th and 9th
    plan = "- Week 1: Calibrate S-03, S-07, S-11, S-01, S-02 (top 5 by rate) — immediate [P1]"
    assert [p["msg"].split(": \"")[0] for p in figures.group_checks(plan, groups)] == [
        "The 5 largest in DRS by difference as a rate are S-03, S-07, S-11, S-15, S-19; the line also names S-01 "
        "(6th), S-02 (7th)"]
    assert len(figures.group_checks("- Calibrate the 30 DRS with loss rates above 1% first.", groups)) == 1
    assert len(figures.group_checks("- Replace the meters at the 30 DRS above 1% loss rate.", groups)) == 1
    # and what no ten stations can hold is still said, whatever they are picked by
    assert "no 10 of them can hold more; the line says 60%" in figures.group_checks(
        "- The 10 DRS with meter error above 1% hold 60% of the loss.", groups)[0]["msg"]


# ---------- what 0.82.34 showed, run once more ----------

def test_a_share_of_the_repair_hours_is_no_share_of_the_loss():
    """The answer had it right, from the sums: "Top 20 DRSs by repair hours = 57% of total hours". The check that
    no 20 stations hold more of the loss than the 20 largest do read "57% of total" as of the loss, and arithmetic
    "put it right" to the 30.7% of the loss. In the forty stations of the test, the 10 largest hold 43.3%."""
    groups = extract.group_sums(workbook())
    for line in ("- **Top 10 DRSs by repair hours** = 57% of total hours. S-05 (North) 42.3 hrs [P1].",
                 "- The top 10 DRS hold 57% of total repair hours.",
                 "- 10 DRS account for 57% of all leak repair hours [P1].",
                 "- 10 DRS (57% of total leak hours) need a dedicated crew.",
                 "- 10 DRS hold 57% of the loss events and 57% of total connections."):
        assert figures.group_checks(line, groups) == [], line
    for line in ("- 10 DRS hold 57% of the loss.", "- 10 DRS hold 57% of total UFG.", "- 10 DRS hold 57% of the total.",
                 "- 10 DRS hold 57% of leakage [P1]."):
        found = figures.group_checks(line, groups)
        assert len(found) == 1 and found[0]["new"] == "43.3", line


def test_a_name_written_with_another_hyphen_is_the_same_name():
    """One model writes every station as "DRS‑115", with a hyphen that does not break: no check knew the names."""
    groups = extract.group_sums(workbook())
    plain = "- The worst stations: S-01 (West) 0.40 MMSCM, S-03 (Central) 0.90 MMSCM"
    other = plain.replace("S-", "S\u2011")
    assert other != plain and len(other) == len(plain)
    assert sorted(m.split(": \"")[0] for m in figures.group_problems(other, groups)) == [
        "S-01 is in North (Zone), the line says West",
        "S-03 in DRS: the data gives 0.38 million SCM (difference), the line says 0.90 MMSCM"]
    assert said("Recovery = 69k × 12 × 120 × 0.20 = 1.99 MMSCM at S\u201103.") == said(
        "Recovery = 69k × 12 × 120 × 0.20 = 1.99 MMSCM at S-03.")


def test_the_stations_of_each_zone_are_given_and_a_bare_figure_under_a_unit_is_checked():
    """Asked for the zones, the answer gave each its "Top 5 DRSs in zone (diff MMSCM)". The writer had the 20
    largest of all 156: two or three a zone were right, and the rest were made up, one station twice."""
    sums = extract.table_summary(workbook())
    assert ("  The 5 largest in each Zone by difference: North: S-01 400,000, S-05 360,000, S-09 320,000, S-13 "
            "280,000, S-17 240,000; West: S-02 390,000, S-06 350,000, S-10 310,000, S-14 270,000, S-18 230,000; "
            "Central: S-03 380,000, S-07 340,000, S-11 300,000, S-15 260,000, S-19 220,000; East: S-04 370,000, "
            "S-08 330,000, S-12 290,000, S-16 250,000, S-20 210,000") in sums.splitlines()
    groups = extract.group_sums(workbook())
    table = ("| Zone | Difference (MMSCM) | UFG% | Top 3 DRSs in zone (diff MMSCM) |\n|---|---|---|---|\n"
             "| North | 2.20 | 2.20% | S\u201101 (0.40), S\u201105 (0.36), S\u201121 (0.31) |\n"
             "| West | 2.10 | 2.10% | S-02 (0.39), S-06 (0.35), S-10 (0.3) |\n")
    assert [p["msg"].split(": \"")[0] for p in figures.group_checks(table, groups)] == [
        "S-21 in DRS: the data gives 0.20 million SCM (difference), the line says 0.31 (in a column of MMSCM)"]
    # the same figures under a header that gives no unit say nothing of what they are
    assert figures.group_checks(table.replace("(diff MMSCM)", "(share)"), groups) == []


# ---------- a source whose title is a line of its text ----------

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


def test_a_clause_of_a_regulation_is_no_title():
    """Sources 3 and 7 of the Accurate answer: "(f) “industrial consumer” means an industrial establishment which
    is provided PNG connection within the authorized CGD network." and "Provided further that the capacity
    webhosted shall be the available capacity;."."""
    base = "https://www.pngrb.gov.in/OurRegulation/PNGRB%20Regulations/A.%20CGD%20Network/"
    service = base + "A.5.%20CGD%20Service%20Regulations/CGD%20Service-Post%20Amendment-15.03.2018.pdf"
    access = base + "A.6.%20CGD%20Access%20Code%20Regulations/CGD%20Access%20Code-Post%20Amendment-01.01.2015.pdf"
    clause = "(f) “industrial consumer” means an industrial establishment which is provided PNG connection"
    assert research._titled(service, clause) == "CGD Service Post Amendment 15.03.2018 (pngrb.gov.in)"
    assert research._titled(access, "Provided further that the capacity webhosted shall be the available capacity;") \
        == "CGD Access Code Post Amendment 01.01.2015 (pngrb.gov.in)"
    assert research._titled(access, "the entity shall webhost the capacity on its site every month") \
        == "CGD Access Code Post Amendment 01.01.2015 (pngrb.gov.in)"
    # a title that is one stays, whatever the file is called; so does a line of text where the file has no name
    report = "Gas Loss Analysis and Improvement Strategy Report 2020-2024"
    assert research._titled("https://www.pngrb.gov.in/pdf/press-note/20250407_Statistics.pdf", report) == report
    assert research._titled("https://example.org/view?id=3", "(a) the licensee shall maintain records;") \
        == "(a) the licensee shall maintain records;"
    assert research._titled("https://example.org/news/ebay-plan", "eBay sets out a plan") == "eBay sets out a plan"
    calls: list = []
    text = research.on_hub({**DEEP_CFG, "deep": ""}, "UFG in India", {**DEEP_SCOPE, "sources": 10, "deep": False},
                           pages(calls, [(service, clause), (access, "CGD Access Code Regulations")]))
    assert text.endswith(f"## Sources\n1. CGD Service Post Amendment 15.03.2018 (pngrb.gov.in). {service}\n"
                         f"2. CGD Access Code Regulations. {access}\n")
