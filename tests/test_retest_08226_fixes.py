"""What the 0.82.26 re-test (R20) showed in a Quick answer (#261): arithmetic turned a right heading wrong.
"…: calibrate the 5 worst DRS meters, launch daily gas balance on the top 20 DRS, and start night lock-pressure
tests on Central/North pre-2005 steel" became "West/North pre-2005 steel", because "the loss" and "worst" were in
the same sentence as the zones; the steel is in Central and North. A ranking of zones is now judged by the clause
the zones stand in, and put right only where that clause makes the claim. And a "Top 5 DRS by loss rate" was wrong
because the writer was shown the 20 largest stations and none of the highest rates."""
from __future__ import annotations

from agentcollab import extract, figures, research
from tests.test_retest_08218_fixes import CFG, SCOPE, model, workbook

# By volume the zones go North 2.2, West 2.1, Central 2.0, East 1.9 million SCM; by rate Central is first
HEADING = ("## Three actions in 30 days recover 1.9 MMSCM (₹5.32 crore) from the 8.2 MMSCM (₹22.96 crore) loss: "
           "calibrate the 5 worst DRS meters, launch a daily gas balance on the top 20 DRS, and start night pressure "
           "tests on Central/East steel mains")


def test_zones_named_as_where_work_is_done_are_not_a_ranking_of_zones():
    groups = extract.group_sums(workbook())
    assert figures.group_checks(HEADING, groups) == []
    assert figures.group_checks("- Pressure-test the old steel in Central and East, where most repairs were [P1]",
                                groups) == []
    # a ranking said in the zones' own clause is checked, and put right
    sure = figures.group_checks("- North and Central zones hold the largest losses [P1]", groups)
    assert [p["new"] for p in sure] == ["- North and West zones hold the largest losses [P1]"]
    assert figures.put_right("- UFG is concentrated in North, Central and East [P1]",
                             figures.group_checks("- UFG is concentrated in North, Central and East [P1]", groups))[0] \
        == "- UFG is concentrated in North, Central and West [P1]"      # East gives way to West


def test_what_arithmetic_cannot_settle_is_said_and_left_as_written():
    groups = extract.group_sums(workbook())
    for line in (
            # the claim is made further back in the sentence: it may govern this list or another
            "## The loss is concentrated in 5 DRS stations, Central and East zones, and estimated bills",
            # the amount and the rate at once: which zones hold both is not arithmetic
            "- Central and East zones have both the highest absolute loss and the most high-rate DRS [P1]",
            # each with its own figure: West would take Central's
            "- North (2.2 MMSCM) and Central (2.0 MMSCM) hold the largest losses [P1]"):
        found = figures.group_checks(line, groups)
        assert len(found) == 1 and found[0]["new"] is None, line
        assert found[0]["msg"].startswith("By Zone the data's largest (difference) are North 2.20 million SCM, West")
        assert figures.put_right(line, found) == (line, [])
    # a rate named beside the zones, in another clause, does not make their ranking one by rate
    assert figures.group_checks("- North and West zones hold the most UFG by volume, though Central has the "
                                "highest rate [P1]", groups) == []


def test_the_heading_of_the_re_test_is_kept_as_it_was_written():
    draft = f"# Three actions\n\n{HEADING}\n- Central and East have the oldest steel mains [P1]\n"
    notes, told = [], []
    text = research.on_hub(CFG, "Which three actions would cut UFG fastest?", SCOPE, model(draft, None),
                           alive=notes.append, told=told, project=[("Northgate data (doc)", workbook())])
    assert HEADING + "\n" in text and "Figures to check" not in text
    assert told == [] and not any("put right by arithmetic" in n for n in notes)


def test_the_writer_is_shown_the_highest_rates_too():
    summary = extract.table_summary(workbook())
    line = next(x for x in summary.splitlines() if "highest rates" in x)
    assert line.startswith("  The 10 highest rates (difference as a share of Gas in (SCM)): S-03 (Zone Central) "
                           "7.60% (difference 380,000); S-07 (Zone Central) 6.80% (difference 340,000);")
    assert "S-01 (Zone North) 4.00% (difference 400,000)" in line          # the largest, sixth by rate
    # a short grouping shows every member with its rate already: no list of the highest
    assert sum("highest rates" in x for x in summary.splitlines()) == 1
