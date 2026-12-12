"""What the 0.82.35 re-test (R23) showed. Twice the hub changed a line that was right and called it put right.

The Deep answer (#265) had "Concentrated in Central (DRS-095, 119, 089), North (DRS-127, 139), West (DRS-094)."
Every station there stands under its own zone. The check of a station's zone looked for a zone in the 24 characters
after the station, found the next group's, and arithmetic wrote "Central (DRS-095, 119, 089), Central (DRS-127, 139),
North (DRS-094)": "2 figure(s) were put right by arithmetic". The Quick answer (#266) had "Steel mains corrosion in
Central/North is the single largest network loss"; a sentence with two zones, the loss and "largest" in it was taken
for a ranking of the zones, and became "West/North". So: a zone is a station's where the line ties the two; a
sentence ranks zones only where it is built to; and no name is ever changed, by arithmetic or by a model. Names are
said to the reader, with what the data has.

Both answers had also copied from the answer of the re-test before (#264), which was given to the writer in 8,000
characters with its tables: "Central + North zones (steel): 510 hrs (66% of steel hours)", where 510 is the hours on
every pipe; a "top 15" of seventeen stations; a benchmark marked [5], which here was another page. An earlier answer
is now given by what it concluded, and the sums say what it had guessed at: two marks at once (zone and pipe), and
the largest stations under each kind of pipe. And the slips no check saw are seen: "510 of 505 steel hours", "₹6.5
crore total: ₹3.0 cr, ₹4.5 cr, ₹1.3 cr", a sum written out that does not add up, a list longer than its count."""
from __future__ import annotations

import json

import httpx
from fastapi.testclient import TestClient

from agentcollab import credits, extract, figures, research
from agentcollab.hub import create_app
from tests.conftest import ADMIN
from tests.test_retest_08218_fixes import CFG, SCOPE, H, model, wait_done

# The stations of the two answers, each in the zone the client's workbook has it in
HOME = {"Central": ("DRS-095", "DRS-119", "DRS-089", "DRS-155", "DRS-065", "DRS-143", "DRS-029", "DRS-137", "DRS-041",
                    "DRS-035", "DRS-059"),
        "North": ("DRS-127", "DRS-139", "DRS-091", "DRS-061", "DRS-151", "DRS-133", "DRS-115", "DRS-031"),
        "West": ("DRS-094", "DRS-118", "DRS-004", "DRS-088", "DRS-100", "DRS-016"),
        "East": ("DRS-063", "DRS-093", "DRS-087", "DRS-057"),
        "South": ("DRS-116", "DRS-134", "DRS-152", "DRS-056"),
        "Industrial Belt": ("DRS-054", "DRS-018", "DRS-108")}
# As in the client's data: North and West lose the most gas, Central and North the largest share of theirs
GAS_IN = {"Central": 400_000, "North": 700_000, "West": 950_000, "East": 900_000, "South": 800_000,
          "Industrial Belt": 1_000_000}
RATE = {"Central": 0.060, "North": 0.055, "West": 0.051, "East": 0.038, "South": 0.039, "Industrial Belt": 0.050}
CAUSES = ("Corrosion", "Joint", "Third-party damage", "Valve gland")


def leaks() -> list[tuple[str, str, str, str, float, str]]:
    """Two or three leaks a station: in Central and North the first two on steel, everything else on PE."""
    rows, n = [], 0
    for zone, stations in HOME.items():
        for k, drs in enumerate(stations):
            for j in range(2 + k % 2):
                n += 1
                pipe = "Steel (pre-2005)" if zone in ("Central", "North") and j < 2 else "PE"
                rows.append((f"2026-{1 + n % 12:02d}", drs, zone, pipe, 1.0 + (n * 7 % 40) / 10, CAUSES[n % 4]))
    return rows


def northgate() -> str:
    monthly, k = [], 0
    for month in ("2026-01", "2026-02"):
        k = 0
        for zone, stations in HOME.items():
            for drs in stations:
                k += 1
                monthly.append(f"{month} | {drs} | {zone} | {GAS_IN[zone]} | "
                               f"{round(GAS_IN[zone] * (1 - RATE[zone])) - 50 * k}")
    log = [f"L-{n:04d} | {m} | {drs} | {zone} | {pipe} | {h:.1f} | {cause}"
           for n, (m, drs, zone, pipe, h, cause) in enumerate(leaks(), 1)]
    return ("--- Sheet README (2 rows) ---\nNorthgate City Gas: data for the UFG review.\n"
            "Gas cost (landed): 28.0 rupees per SCM.\n\n"
            f"--- Sheet DRS_Monthly ({len(monthly) + 1} rows) ---\n"
            "Month | DRS | Zone | Gas in at DRS meter (SCM) | Gas billed downstream (SCM)\n" + "\n".join(monthly)
            + f"\n\n--- Sheet Leak_Log ({len(log) + 1} rows) ---\n"
            "Leak | Month | DRS | Zone | Pipe | Hours to repair | Cause\n" + "\n".join(log))


def why(found: list[dict]) -> list[str]:
    return [p["msg"].split(": \"")[0] for p in found]


def checks(line: str) -> list[dict]:
    return figures.group_checks(line, extract.group_sums(northgate()))


# ---------- a station's zone ----------

# #265, as the model wrote it and as the hub left it
UNDER = "- Concentrated in Central (DRS-095, 119, 089), North (DRS-127, 139), West (DRS-094)."
MADE_OF_IT = "- Concentrated in Central (DRS-095, 119, 089), Central (DRS-127, 139), North (DRS-094)."
# the lines of #265 and #266 that name stations and zones together, all right as they stand
RIGHT_AS_WRITTEN = (
    UNDER,
    "(3) remediate pre-2005 steel mains in Central and North zones (DRS-095, 119, 089, 139, 091, 127, 061, 151, 133, "
    "029, 137, 059, 155, 065, 143) where corrosion drives 46% of leak hours",
    "Central: DRS-095 (42.3h), DRS-119 (32.8h), DRS-089 (21.8h, **13.0% UFG**), DRS-155 (19.9h), DRS-065 (19.7h), "
    "DRS-143 (19.7h), DRS-029 (16.6h, **12.2% UFG**), DRS-137 (16.1h, **10.8% UFG**), DRS-041 (16.0h), DRS-035 "
    "(13.0h), DRS-059 (15.1h).",
    "North: DRS-127 (41.0h), DRS-139 (29.2h, **8.2% UFG**), DRS-091 (28.0h, **9.7% UFG**), DRS-061 (27.9h, **7.4% "
    "UFG**), DRS-151 (23.4h), DRS-133 (13.5h, **7.9% UFG**).",
    "| North | 53.49 | 2.93 | 5.48% | DRS-115, 133, 139, 031, 061 |",
    "| 2 (Apr-Jun) | DRS-127, 061, 151, 133, 029 (North/Central) | 41.0+27.9+23.4+13.5+16.6 = 122.4 | DCVG |",
    "| 3 (Jul-Sep) | DRS-137, 059, 155, 065, 143 (Central/North) | 16.1+15.1+19.9+19.7+19.7 = 90.5 | DCVG |",
    "Top 10 highest-error DRS (all >3.79% error): DRS-134 (South, 4.43%), DRS-004 (West, 4.41%), DRS-018 "
    "(Industrial, 4.34%), DRS-116 (South, 4.07%), DRS-115 (North, 4.04%), DRS-094 (West, 3.96%), DRS-059 (Central, "
    "3.81%), DRS-016 (West, 3.79%) [P1 Meter_Calibration].",
    "- Fix DRS-095 and DRS-119 first; North and West follow in the second quarter.")


def test_stations_listed_under_their_zones_are_right_as_written():
    for line in RIGHT_AS_WRITTEN:
        assert checks(line) == [], line


def test_a_station_under_another_zone_is_said_once_and_nothing_is_changed():
    found = checks(MADE_OF_IT)
    assert why(found) == ["DRS-127, DRS-139 are in North (Zone), the line has them under Central",
                          "DRS-094 is in West (Zone), the line has it under North"]
    # said: no place to write anything, and nothing to write
    assert all(p["say"] and p["at"] is None and p["new"] is None for p in found)
    assert figures.put_right(MADE_OF_IT, found) == (MADE_OF_IT, [])
    # a zone after a list of stations is said of all of them (#266: the first three are Central's, two are North's)
    row = "| 1 (Jan-Mar) | DRS-095, 119, 089, 139, 091 (Central) | 42.3+32.8+21.8+19.9+19.7 = 136.5 | DCVG survey |"
    assert why(checks(row)) == ["DRS-139, DRS-091 are in North (Zone), the line says Central"]
    # the forms a line ties a station to a zone in
    assert why(checks("- Highest-loss DRS: DRS-063 (North), DRS-089 (Central) and DRS-118 (West)")) == [
        "DRS-063 is in East (Zone), the line says North"]
    assert why(checks("- DRS-063 in East and DRS-089 in North lose the most.")) == [
        "DRS-089 is in Central (Zone), the line says North"]
    assert why(checks("North: DRS-127 (41.0h), DRS-095 (42.3h).")) == [
        "DRS-095 is in Central (Zone), the line has it under North"]
    assert why(checks("| West | 53.51 | 2.74 | 5.12% | DRS-118, 004, 088, 100, 054 |")) == [
        "DRS-054 is in Industrial Belt (Zone), the line has it under West"]


# ---------- which zones a sentence ranks ----------

# #266, right as written: what is largest is the corrosion, and the steel it is on lies in Central and North
STEEL = ("**So what:** Steel mains corrosion in Central/North is the single largest network loss (~2.0 MMSCM, ₹5.6 "
         "cr). It is concentrated in 15 DRS, driven by coating failure and CP degradation [4].")
NOT_A_RANKING = (
    STEEL,
    "1. **Steel mains corrosion in Central/North** — 65% of leak hours on pre-2005 steel; 46% corrosion; Central/North "
    "= 66% of steel hours; highest UFG rates (5.85%, 5.48%) [4].",
    "- The largest network loss is steel mains corrosion in Central/North.",
    "- Pressure-test Central/North pre-2005 steel, the largest loss driver.",
    "- Leak repair in Central and North is the biggest lever for the loss.",
    "| Central + North zones (steel) | 462 hrs (91% of steel hours) | [P1 Leak_Log] |",
    "- Old steel mains in North and Central leak; the leak log is kept but nobody analyses it [P2].",
    "2. **Estimated billing + stopped meters** — 69k estimated bills (17.7%) and 4,823 stopped meters concentrate "
    "in South, Central, West zones; commercial loss ~2.5 MMSCM.",
    # right by what they rank by: Central and North have the highest rates, North and West lose the most
    "**So what:** Central (6.08%) and North (5.61%) have the highest **rates** — driven by steel corrosion. West "
    "and Industrial Belt have high **volumes**.",
    "- By loss rate the worst zones are Central and North.",
    "- North and West zones hold the largest losses; Central has the highest rate.",
    # "the worst zones", with neither said: right by the rate, and left alone
    "- Central and North are the two worst zones.",
    "- Central and North, the two worst zones, get the first crews.")
A_RANKING = (
    "- The largest loss is in Central and North.",
    "- UFG is concentrated in Central and North [P1].",
    "- Central and North zones hold the largest losses [P1].",
    "- The worst zones by volume are Central and North.",
    "- East and South, the two worst zones, get the first crews.",
    "## The loss is concentrated in 20 DRS stations (30.7% of loss), Central and North zones, and estimated bills",
    "- Central and North zones have both the highest absolute loss and the most high-rate DRS [P1]")


def test_what_is_largest_in_two_zones_is_no_ranking_of_the_zones():
    for line in NOT_A_RANKING:
        assert checks(line) == [], line


def test_a_ranking_of_zones_is_said_and_never_rewritten():
    for line in A_RANKING:
        found = checks(line)
        assert len(found) == 1 and found[0]["say"] and found[0]["new"] is None and found[0]["at"] is None, line
        assert found[0]["msg"].startswith("By Zone the data's largest (difference) are North 0.63 million SCM, West "
                                          "0.59 million SCM"), line
        assert figures.put_right(line, found) == (line, [])
    by_rate = checks("- By loss rate the worst zones are North and West.")
    assert len(by_rate) == 1 and by_rate[0]["say"] and by_rate[0]["msg"].startswith(
        "By Zone the data's highest rates (difference as a share) are Central 6.08%, North 5.61%")


def test_the_two_lines_of_the_re_test_come_through_the_hub_as_they_were_written():
    draft = f"# UFG\n\n## Where the network leaks\n{UNDER}\n{STEEL.replace('[4]', '[1]')}\n- Norms [1]\n"
    calls, notes, told = [], [], []
    text = research.on_hub(CFG, "Where is the gas lost?", SCOPE, model(draft, None, calls), alive=notes.append,
                           told=told, project=[("Northgate data (doc)", northgate())])
    assert UNDER + "\n" in text and "Steel mains corrosion in Central/North is the single largest" in text
    assert "Figures to check" not in text and told == []
    assert not any("put right" in n or n.startswith("correcting") for n in notes)
    assert not any(b["messages"][0]["content"].startswith("You correct") for b in calls)


def test_names_are_said_to_the_reader_and_no_model_is_asked_to_change_them():
    """A model told "Wrong:" does as it is told, and a line is taken from it when the check then finds less: a
    check that had misread the line would have its misreading written in. So of names nothing is asked."""
    zones, top = "- The largest loss is in Central and North [P1]", "- Top 3 DRS by loss: DRS-108, 018, 054, 016 [P1]"
    draft = f"# UFG\n\n## Where\n{zones}\n{MADE_OF_IT}\n{top}\n- Norms [1]\n"
    obliging = (f"L4: {zones.replace('Central', 'West')}\nL5: {UNDER}\n"
                "L6: - Top 3 DRS by loss: DRS-108, 018, 054 [P1]")
    calls, notes, told = [], [], []
    text = research.on_hub({**CFG, "url": "https://openrouter.ai/api/v1"}, "Where is the gas lost?", SCOPE,
                           model(draft, obliging, calls), alive=notes.append, told=told,
                           project=[("Northgate data (doc)", northgate())])
    assert all(line + "\n" in text for line in (zones, MADE_OF_IT, top))
    assert not any(b["messages"][0]["content"].startswith("You correct") for b in calls)
    assert not any(n.startswith("correcting") or "put right" in n for n in notes)
    note = text[text.index("> **Figures to check.** These did not hold when checked against the client's data: "):]
    for said in ("By Zone the data's largest (difference) are North 0.63 million SCM, West 0.59 million SCM",
                 "DRS-127, DRS-139 are in North (Zone), the line has them under Central",
                 "DRS-094 is in West (Zone), the line has it under North",
                 "The line speaks of 3 in DRS, and the list it gives names 4"):
        assert said in note, said
    assert told == ["4 figures could not be settled: see “Figures to check” at the end of the document."]
    assert "set a ranking" not in research.CORRECT and "keep every name in it" in research.CORRECT


# ---------- a list longer than its count ----------

def test_a_list_said_to_be_of_so_many_that_names_more():
    # #264, in its recommendation: eleven of Central's and six of North's make seventeen
    seventeen = ("Run DCVG surveys on the pre-2005 steel mains feeding the 15 DRS with the highest leak hours "
                 "(Central: DRS-095, 119, 089, 155, 065, 143, 029, 137, 041, 035, 059; North: DRS-127, 139, 091, 061, "
                 "151, 133).")
    assert why(checks(seventeen)) == ["The line speaks of 15 in DRS, and the list it gives names 17"]
    # #265, which copied it: the count on one line, the list on the two under it
    over_lines = ("**Top 15 DRS by steel leak hours (73% of steel hours, 25.6 MMSCM gas in, avg UFG 7.8%):**\n"
                  + RIGHT_AS_WRITTEN[2] + "\n" + RIGHT_AS_WRITTEN[3] + "\n\nAnd DRS-094 is in the west.")
    found = checks(over_lines)
    assert why(found) == ["The line speaks of 15 in DRS, and the list it gives names 17"] and found[0]["line"] == 0
    assert found[0]["say"]
    for right in ("- Top 5 DRSs by loss volume: DRS-118, DRS-004, DRS-100, DRS-088, DRS-016 [P1]. Next come DRS-094 "
                  "and DRS-054.",
                  "- The 2 largest DRS in each zone: North DRS-115, 133; West DRS-118, 004; Central DRS-095, 119",
                  "- The top 3 DRS (DRS-118, 004, 100) hold 9% of the loss; DRS-088, 016, 094 and 054 follow",
                  "**Top 3 DRS by loss:**\n| DRS | Loss |\n|---|---|\n| DRS-118 | 0.10 |\n| DRS-004 | 0.10 |\n"
                  "| DRS-100 | 0.10 |\n\nDRS-088 is next."):
        assert not [w for w in why(checks(right)) if "speaks of" in w], right


# ---------- the sums: two marks at once ----------

def test_two_marks_are_set_against_each_other_and_the_largest_are_given_under_each_kind():
    """"By Zone" and "By Pipe" side by side do not say how many of a zone's hours are on steel. The answer took the
    two zones' whole hours for it, and ranked "the top 15 by steel leak hours" by the hours on every pipe."""
    summary = extract.table_summary(northgate())
    rows = leaks()

    def hours(**where) -> tuple[int, float]:
        got = [h for m, drs, zone, pipe, h, cause in rows
               if all({"drs": drs, "zone": zone, "pipe": pipe, "cause": cause}[k] == v for k, v in where.items())]
        return len(got), sum(got)
    line = next(x for x in summary.splitlines() if x.startswith("By Zone and Pipe (rows, Hours to repair), largest "
                                                                "first: "))
    for zone, pipe in (("Central", "Steel (pre-2005)"), ("North", "Steel (pre-2005)"), ("Central", "PE"),
                       ("West", "PE")):
        n, h = hours(zone=zone, pipe=pipe)
        assert f"{zone}, {pipe}: {n}, {h:,.2f}" in line
    assert "West, Steel" not in line                    # no leak there: nothing to say of it
    assert any(x.startswith("By Zone and Cause (rows, Hours to repair), largest first: ") for x in
               summary.splitlines())
    n, h = hours(pipe="PE", cause="Corrosion")
    assert f"PE, Corrosion: {n}, {h:,.2f}" in next(x for x in summary.splitlines() if x.startswith("By Pipe and Cause"))
    assert "By Month and" not in summary and "and Month" not in summary         # a run of time is no kind of thing
    # the stations with the most hours on steel, which no line of the sums said
    under = next(x for x in summary.splitlines() if x.startswith("Under each Pipe, the 15 largest DRS by Hours to "
                                                                 "repair: "))
    steel = sorted({drs: hours(drs=drs, pipe="Steel (pre-2005)")[1] for _, drs, zone, *_ in rows
                    if zone in ("Central", "North")}.items(), key=lambda kv: -kv[1])
    assert "Steel (pre-2005): " + ", ".join(f"{k} {v:,.2f}" for k, v in steel[:3]) + ", " in under
    whole = hours(pipe="Steel (pre-2005)")[1]
    assert f"(these 15 hold {100 * sum(v for _, v in steel[:15]) / whole:.1f}% of its {whole:,.0f})" in under
    assert any(x.startswith("Under each Cause, the 5 largest DRS by Hours to repair: ") for x in summary.splitlines())
    # stations each lie in one zone: their largest in each zone are given already, and are not given again
    assert "Under each Zone" not in summary
    # a mark that only says another again (each zone in one region) is not set against it
    said_again = ("--- Sheet Leaks (9 rows) ---\nLeak | Zone | Region | Pipe | Hours\n" + "\n".join(
        f"L-{n} | {z} | {'Up' if z in 'AB' else 'Down'} | {p} | {n}.0"
        for n, (z, p) in enumerate((z, p) for z in "ABCD" for p in ("Steel", "PE"))))
    again = extract.table_summary(said_again)
    assert "By Zone and Pipe" in again and "By Zone and Region" not in again


def test_the_same_sum_reads_the_same_in_whatever_order_it_was_added():
    assert extract._fmt(171.49999999999997) == extract._fmt(171.5) == "172"
    assert extract._fmt(42.300000000000004) == "42.30"


def test_the_sums_are_never_all_that_is_given_of_a_workbook(monkeypatch):
    """With every sheet's sums in it, a workbook's summary came to 16,000 of the 20,000 characters given of the
    document. A longer one would have left no room for the README that says what the gas costs."""
    monkeypatch.setattr(extract, "table_summary", lambda text, *a: "--- Sums computed from every row ---\n"
                        + "x" * 21000 + "\n\n" if "Sheet" in text else "")
    calls: list = []
    research.on_hub(CFG, "Where is the gas lost?", SCOPE, model("# UFG\n\n- Norms [1]\n", None, calls),
                    project=[("Northgate data (doc)", northgate())])
    sent = calls[-1]["messages"][1]["content"]
    assert "Gas cost (landed): 28.0 rupees per SCM." in sent and "2026-01 | DRS-095 | Central" in sent


# ---------- an earlier answer ----------

# #264 as it stood among the project's documents, cut to what was copied from it
EARLIER = """# Fix pre-2005 steel mains in Central and North zones first — a DCVG + CP programme on the worst 15 DRS \
areas recovers ~2.0 MMSCM a year

## Recommendation
Run DCVG coating-defect surveys on the pre-2005 steel mains feeding the 15 DRS with the highest leak hours (Central: \
DRS-095, 119, 089, 155, 065, 143, 029, 137, 041; North: DRS-127, 139, 091, 061, 151, 133). Remediate coating \
holidays and restore CP on the worst segments (per Ankleshwar-Valia benchmark) [5]. This addresses the hours on \
pre-2005 steel, concentrated in Central and North zones [P1 Leak_Log].

## Where it stands today
| Metric | Value | Source |
|--------|-------|--------|
| Central + North zones (steel) | 510 hrs (66% of steel hours) | [P1 Leak_Log] |

### 3. Ankleshwar-Valia benchmark — what DCVG + CP remediation delivers [5]
- Leak frequency dropped by more than 80% after the survey and the repairs [5]

## Sources
5. Integrity of the Ankleshwar-Valia pipeline. https://example.org/ankleshwar-valia
P1. Northgate data (doc) (the project's own document)
"""
NAME = "Consulting #264 - Which lever first (doc)"


def test_an_earlier_answer_reaches_the_writer_by_what_it_concluded():
    assert research._concluded(EARLIER) == (
        "Fix pre-2005 steel mains in Central and North zones first — a DCVG + CP programme on the worst 15 DRS areas "
        "recovers ~2.0 MMSCM a year. Run DCVG coating-defect surveys on the pre-2005 steel mains feeding the 15 DRS "
        "with the highest leak hours. Remediate coating holidays and restore CP on the worst segments (per "
        "Ankleshwar-Valia benchmark). This addresses the hours on pre-2005 steel, concentrated in Central and North "
        "zones.")
    calls: list = []
    project = [("Northgate data (doc)", northgate()), (NAME, EARLIER)]
    research.on_hub(CFG, "Where is the gas lost, and what should the board do first?", SCOPE,
                    model("# UFG\n\n- Norms [1]\n", None, calls), project=project)
    system, sent = (calls[-1]["messages"][k]["content"] for k in (0, 1))
    given = sent[sent.index("Answers given before in this project, each by what it concluded (not sources: cite none "
                            "of them, and take no figure from them):"):sent.index("What the searches found")]
    assert f"- {NAME}: Fix pre-2005 steel mains in Central and North zones first" in given
    # its table, its list of stations, its source's mark and what that source said are not there to be copied
    for copied in ("510 hrs", "66% of steel hours", "DRS-155", "[5]", "[P1", "Leak frequency dropped", "example.org"):
        assert copied not in given, copied
    assert "510 hrs" not in sent and "example.org" not in sent
    assert "[P2] " not in sent                              # no document of this one
    assert "They are not sources: cite none of them, and take no figure, list or outside fact from them." in system
    # one the question names is what the new document is built on: whole, with its source under a number of this one's
    research.on_hub(CFG, "Turn the answer to #264 into a board deck", SCOPE,
                    model("# UFG\n\n- Norms [1]\n", None, calls), project=project)
    sent = calls[-1]["messages"][1]["content"]
    assert f"[P2] {NAME}, an earlier answer: where its figures differ" in sent and "510 hrs" in sent
    assert "Answers given before in this project" not in sent
    assert "[1] Integrity of the Ankleshwar-Valia pipeline — https://example.org/ankleshwar-valia" in sent


def test_what_an_answer_with_no_sections_or_a_deck_concluded():
    assert research._concluded("North leads, West next [P1]") == "North leads, West next"
    assert research._concluded("# Answer 13\n- answer number 13 said this [2]\n") == ("Answer 13. answer number 13 "
                                                                                       "said this")
    deck = ("# Cut UFG to 2% — ₹25 crore a year at stake\n\n## The answer: fix measurement first, then the 15 worst "
            "DRSs\n- UFG has held at 4.8% for 12 months [P1]\n- Measurement drives most of it [1][2]\n"
            "Notes: The deck opens with the bottom line.\n\n## Where the gas goes\n- 15 DRSs hold 25% [P1]\n")
    assert research._concluded(deck) == (
        "Cut UFG to 2% — ₹25 crore a year at stake. The answer: fix measurement first, then the 15 worst DRSs. UFG "
        "has held at 4.8% for 12 months; Measurement drives most of it; The deck opens with the bottom line.")
    long = "# T\n\n## Recommendation\n" + " ".join(f"Sentence number {n} of the recommendation." for n in range(90))
    cut = research._concluded(long)
    assert len(cut) <= research.CONCLUDED and cut.endswith("of the recommendation.")


# ---------- the document's own sums ----------

def said(text: str) -> list[str]:
    return why(figures.working(text))


def test_a_part_larger_than_its_whole():
    # #266
    assert said("**So what:** Central and North together hold 510 of 505 steel hours (data rounding) — i.e., "
                "virtually all steel-main leaks.") == [
        "510 of 505: the part is larger than the whole it is said to be part of"]
    assert said("2,500 of 2,000 meters were read.") == [
        "2,500 of 2,000: the part is larger than the whole it is said to be part of"]
    for right in ("41 of 156 DRS are above 1%; 69,048 of 390,301 bills were estimated.",
                  "PNGRB Act 19 of 2006; Regulation 12 of 2008.", "An average of 3.23 hours; a total of 776 hours.",
                  "40% of 505 steel hours.", "Central and North hold 462 of 505 steel hours (91%)."):
        assert said(right) == [], right


def test_a_total_and_the_parts_it_is_made_of():
    # #265: the parts are ₹8.8 crore
    split = ("**Effort split:** 70% / 20% / 10% / 0% of management attention and capex (₹6.5 crore total: ₹3.0 cr "
             "Priority 1, ₹4.5 cr Priority 2, ₹1.3 cr Priority 3).")
    assert said(split) == ["₹3.0 cr + ₹4.5 cr + ₹1.3 cr comes to ₹8.80 crore; the line says ₹6.5 crore in total"]
    for right in (split.replace("₹6.5", "₹8.8"),
                  # some of its parts may be named, and not all of them
                  split.replace("₹4.5 cr", "₹2.0 cr"),
                  # a part's own parts are not counted with it
                  "Capex ₹10 crore total: ₹3.0 cr meters (₹2 cr AMR, ₹1 cr calibration), ₹4.5 cr steel, ₹2 cr spare."):
        assert said(right) == [], right


def test_a_sum_written_out():
    assert said("| 2 (Apr-Jun) | five stations | 41.0+27.9+23.4+13.5+16.6 = 132.4 | DCVG |") == [
        "41.0 + 27.9 + 23.4 + 13.5 + 16.6 comes to 122.4; the line says 132.4"]
    assert said("Together 7.3 + 0.7 + 0.5 = 8.9 MMSCM closes the gap.") == [
        "7.3 + 0.7 + 0.5 comes to 8.5; the line says 8.9 MMSCM"]
    assert said("Survey ₹0.5 cr + CP refurb ₹1.5 cr + spot replacement ₹1.5 cr = ₹4.5 crore.") == [
        "₹0.5 cr + ₹1.5 cr + ₹1.5 cr comes to ₹3.50 crore; the line says ₹4.5 crore"]
    assert said("₹50 lakh + ₹1.5 cr = ₹3 cr") == ["₹50 lakh + ₹1.5 cr comes to ₹2.00 crore; the line says ₹3 cr"]
    assert said("Shares: 35% + 23% + 36% + 6% = 90%") == ["35% + 23% + 36% + 6% comes to 100%; the line says 90%"]
    for right in (
            # the three rows of #266's plan, and the levers of #265
            "| 1 (Jan-Mar) | five stations | 42.3+32.8+21.8+19.9+19.7 = 136.5 | DCVG survey |",
            "| 2 (Apr-Jun) | five stations | 41.0+27.9+23.4+13.5+16.6 = 122.4 | DCVG |",
            "| 3 (Jul-Sep) | five stations | 16.1+15.1+19.9+19.7+19.7 = 90.5 | DCVG |",
            "Levers: 2.8 + 2.5 + 2.0 = 7.3 MMSCM (₹20.4 crore).", "₹7.8 crore + ₹7.0 crore + ₹5.6 crore = ₹20.4 crore",
            "₹50 lakh + ₹1.5 cr = ₹2 cr", "5.3 + 3.5 + 5.5 + 1.0 = 15.28 MMSCM",       # as far as it is rounded
            "Central 2.53 + North 2.93 = 5.46 MMSCM", "Shares: 35% + 23% + 36% + 6% = 100%",
            # a number that numbers something, and what is no sum of numbers at all
            "Stage 1 + Stage 2 = 12 months", "Phase 1 + 2 = ₹3.5 cr", "DCVG+CP remediation = 80% leak reduction",
            "T+30 days = 15 Jan", "8.91 MMSCM × ₹2.8 cr/MMSCM = ₹24.94 cr"):
        assert said(right) == [], right


def test_the_slips_of_the_re_test_reach_the_reader():
    draft = ("# UFG\n\n## Network\n- Central and North together hold 510 of 505 steel hours (data rounding) [P1]\n"
             "- Capex (₹6.5 crore total: ₹3.0 cr Priority 1, ₹4.5 cr Priority 2, ₹1.3 cr Priority 3)\n- Norms [1]\n")
    told: list = []
    text = research.on_hub(CFG, "Where is the gas lost?", SCOPE, model(draft, None), told=told,
                           project=[("Northgate data (doc)", northgate())])
    note = text[text.index("> **Figures to check.**"):]
    assert "The working these lines show does not come to what they say" in note
    assert "510 of 505: the part is larger than the whole" in note and "comes to ₹8.80 crore" in note
    assert told == ["2 figures could not be settled: see “Figures to check” at the end of the document."]


# ---------- a source's title, and what an answer used ----------

def test_a_search_engines_mark_of_the_file_is_no_part_of_its_title():
    assert research._titled("https://pngrb.gov.in/pdf/press-note/20260330_Report.pdf",
                            "[PDF] Leverage Global Innovations to fuel CGD growth in India - PNGRB") == \
        "Leverage Global Innovations to fuel CGD growth in India - PNGRB"
    assert research._titled("https://x.example/a.docx", "[DOC]  Board note") == "Board note"
    assert research._titled("https://x.example/a", "[Update] Board note") == "[Update] Board note"


def test_what_an_answer_of_the_hubs_used_is_kept_with_its_task(database, tmp_path):
    """R22 and R23: "The hub exposes no per-run credits (tokens: 0, runs: 0 …); it cannot attribute them to #265"."""
    def net(r: httpx.Request) -> httpx.Response:
        body = json.loads(r.content)
        use = {"prompt_tokens": 1200, "completion_tokens": 300, "cost": 0.004}
        if body.get("plugins"):
            return httpx.Response(200, json={"usage": use, "choices": [{"message": {
                "content": "- PNGRB sets norms [x]", "annotations": [{"type": "url_citation", "url_citation": {
                    "url": "https://pngrb.gov.in/ufg", "title": "UFG norms", "content": "India"}}]}}]})
        return httpx.Response(200, json={"usage": {**use, "prompt_tokens": 9000, "completion_tokens": 2500},
                                         "choices": [{"message": {"content": "# UFG\n\n## Recommendation\n- Calibrate "
                                                                             "the meters first [P1]\n- Norms [1]\n"}}]})
    env = {"AGENTCOLLAB_SWARM_URL": "https://openrouter.ai/api/v1", "AGENTCOLLAB_SWARM_MODEL": "m",
           "AGENTCOLLAB_DEEP_MODEL": "off"}
    for hosted in (True, False):
        app = create_app(database if hosted else str(tmp_path / "own.db"), ADMIN, "mahi",
                         files_dir=str(tmp_path / f"f{hosted}"), reap_interval=3600, env=env, hosted=hosted)
        with TestClient(app) as c:
            c.app.state.http_transport = httpx.MockTransport(net)
            c.post("/api/workspaces", headers=H, json={"name": "northgate", "repo": "local/northgate"})
            c.post("/api/artifacts", headers=H, json={"workspace": "northgate", "name": "Northgate UFG data",
                                                      "kind": "doc", "text": northgate()})
            t = c.post("/api/workspaces/northgate/consult", headers=H,
                       json={"question": "Our city gas network loses gas. Where is it lost?"}).json()
            done = wait_done(c, t["id"])
            assert done["status"] == "done", done
            history = c.get(f"/api/tasks/{t['id']}/history", headers=H).json()
            searches = sum(1 for e in history["events"] if e["what"].startswith("run"))
            assert history["runs"] == 1 == searches and history["failed"] == 0
            calls = (history["tokens"] - 11500) // 1500         # the searches, and the one call that wrote it
            assert calls >= 1 and history["tokens"] == 11500 + 1500 * calls
            assert history["agents"] == {"agentcollab": {"runs": 1, "failed": 0, "tokens": history["tokens"]}}
            # in credits where there are credits: on the platform, each call at its model's rate. The searches
            # run on the hub's own model (an unknown model's rate is 1); the answer is written on Accurate (0.82.41)
            wrote = credits.of(11500, credits.MODES[credits.CONSULT_MODE]["open"])
            assert (f"It used about {1500 * calls + wrote:,} credits." in done["result"]) is hosted
            # and which model wrote it, where the project's own model no longer says (0.82.42)
            assert ("It was written on the Accurate model." in done["result"]) is hosted
