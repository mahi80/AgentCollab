"""Two clients that are not a gas utility (0.82.36, run on the hosted platform, nothing saved): a bank whose bad loans
are rising, its book in ₹ lakh, and a plant at 57% OEE whose good parts are worth 14 rupees each. Every check of an
answer's figures against the client's data had been built on one client's gas: a volume in SCM, its price, the zones
and stations that lose it. On these two they said nothing, and what the usual model wrote went out as it was:

- the bank's every rupee figure ten times too large ("Loans outstanding ₹18,446 crore", where 184,457 lakh is
  ₹1,844.57 crore), and its table of bad loans by product and channel made up from the channel's totals, because the
  sums gave a pair of marks one figure only, and that the sound loans;
- the plant's title "₹97 crore a year", where its own 6.9 million parts at ₹14 come to ₹9.7 crore.

The other model got both right, and asked the plant for a machine register it had been sent: the sums said nine
machines were overdue for maintenance and not which. So: money columns are given in crore and a total at ten times
its size is said; what the client says one of something is worth is held against so many of them; a pair of marks
is given every sum; the rows of a small kind are named; a sheet of month ends is not added up; and what needs no
measure (a member under another group, a list longer than its count) is checked for any client."""
from __future__ import annotations

import json

import httpx

from agentcollab import extract, figures, research
from tests.test_retest_08218_fixes import CFG, SCOPE, model, workbook

REGIONS = ("North", "West", "South", "East")
VACANT = {3, 7, 12, 21, 28, 30}


def bank() -> str:
    """Thirty-two branches in four regions, two products by two channels, in ₹ lakh. Unsecured loans that agents
    (DSA) brought in are a fifth bad; everything else a twenty-fifth."""
    book, profile = [], []
    for b in range(1, 33):
        region = REGIONS[(b - 1) % 4]
        for product in ("Unsecured", "Gold loan"):
            for channel in ("Branch", "DSA"):
                out = (100 * (1 + b % 5) + 3 * b + b % 7 + (product == "Unsecured")) * (2 if channel == "Branch" else 1)
                bad = out * (0.20 if (product, channel) == ("Unsecured", "DSA") else 0.04)
                book.append(f"BR-{b:03d} | {region} | {product} | {channel} | {out} | {bad:.2f}")
        profile.append(f"BR-{b:03d} | {region} | {'No' if b in VACANT else 'Yes'} | {'ABC'[b % 3]} | "
                       f"{100 + 5 * b + (150 if b in VACANT else 0)}")
    trend = [f"2026-{m:02d} | {1000 + 20 * m} | {30 + 5 * m} | {(30 + 5 * m) / (10 + 0.2 * m):.2f}"
             for m in range(1, 8)]
    flows = [f"2026-{m:02d} | BR-{b:03d} | {REGIONS[(b - 1) % 4]} | {10 + m + b % 3} | {2 + b % 2}"
             for m in range(1, 4) for b in range(1, 33)]
    return ("--- Sheet README (2 rows) ---\nMeridian Bank: data for the NPA review.\nProvision held on gross NPA: 40%."
            f"\n\n--- Sheet Book_Trend ({len(trend) + 1} rows) ---\n"
            "Month end | Loans outstanding (₹ crore) | Gross NPA (₹ crore) | Gross NPA %\n" + "\n".join(trend)
            + f"\n\n--- Sheet Loan_Book ({len(book) + 1} rows) ---\n"
            "Branch | Region | Product | Sourcing channel | Principal outstanding (₹ lakh) | Gross NPA (₹ lakh)\n"
            + "\n".join(book)
            + f"\n\n--- Sheet Slippages ({len(flows) + 1} rows) ---\n"
            "Month | Branch | Region | Fresh slippages (₹ lakh) | Recoveries (₹ lakh)\n" + "\n".join(flows)
            + f"\n\n--- Sheet Branch_Profile ({len(profile) + 1} rows) ---\n"
            "Branch | Region | Collections officer in post | Last audit rating | Overdue accounts per field officer\n"
            + "\n".join(profile))


def why(found: list[dict]) -> list[str]:
    return [p["msg"].split(": \"")[0] for p in found]


def sums_of(text: str) -> tuple[str, list[dict], list[dict]]:
    groups, totals = [], []
    return extract.table_summary(text, groups, totals), groups, totals


# ---------- the sums ----------

def test_what_a_sheet_holds_at_each_month_end_is_not_added_up():
    summary, groups, totals = sums_of(bank())
    trend = summary.split("\n\n")[0].splitlines()
    assert trend[1] == ("Sheet Book_Trend, computed from all 7 data rows (one for each Month end). It has no column "
                        "to add up: its rows are counted.")
    assert trend[2] == ("Loans outstanding (₹ crore) (what it stood at, each Month end: not added up): 1,020 at "
                        "2026-01, 1,140 at 2026-07; lowest 1,020, highest 1,140")
    assert trend[3].startswith("Gross NPA (₹ crore) (what it stood at, each Month end: not added up): 35.00 at 2026-01")
    assert trend[4].startswith("Gross NPA % (a rate: not added up): from ")
    assert not [t for t in totals if t["sheet"] == "Book_Trend"]       # seven loan books are the total of nothing
    # what happens in each month is added up as before, by month and by everything else
    assert [t["name"] for t in totals if t["sheet"] == "Slippages"] == [
        "Fresh slippages (₹ lakh)", "Recoveries (₹ lakh)", "difference"]
    assert "Sheet Slippages, computed from all 96 data rows. Totals: Fresh slippages (₹ lakh) 1,251" in summary
    # and a balance in a sheet that is no run of months is a figure like any other (the book, by branch)
    assert "Totals: Principal outstanding (₹ lakh) 67,164; Gross NPA (₹ lakh) 4,480" in summary


def test_a_pair_of_marks_is_given_every_sum_where_they_are_few():
    summary, _, _ = sums_of(bank())
    line = next(x for x in summary.splitlines() if x.startswith("By Product and Sourcing channel, each as "))
    assert line.startswith("By Product and Sourcing channel, each as rows | Principal outstanding (₹ lakh) | Gross NPA "
                           "(₹ lakh) (and that as a share of Principal outstanding (₹ lakh)), largest Gross NPA (₹ "
                           "lakh) first: Unsecured, DSA: 32 | 11,210 | 2,242 (20.00%); ")
    # the cut the answer needed: a sixth of the book, half of what is bad, at five times the rate of the rest
    for cell in ("Unsecured, DSA: 32 | 11,210 | 2,242 (20.00%)", "Unsecured, Branch: 32 | 22,420 | 897 (4.00%)",
                 "Gold loan, DSA: 32 | 11,178 | 447 (4.00%)", "Gold loan, Branch: 32 | 22,356 | 894 (4.00%)"):
        assert cell in line, cell
    assert any(x.startswith("By Region and Product, each as rows | ") for x in summary.splitlines())
    # what goes in and what comes out are no whole and its part: the two, the difference and its share
    flows = "\n".join(f"2026-0{m} | {z} | {p} | {1000 * m} | {1000 * m - (30 if p == 'Steel' else 10) * m}"
                      for m in (1, 2, 3) for z in ("North", "South") for p in ("Steel", "PE"))
    gas = extract.table_summary("--- Sheet Mains (13 rows) ---\nMonth | Zone | Pipe | Gas in (SCM) | Gas out (SCM)\n"
                                + flows)
    assert ("By Zone and Pipe, each as rows | Gas in (SCM) | Gas out (SCM) | difference (and that as a share of Gas in "
            "(SCM)), largest difference first: North, Steel: 3 | 6,000 | 5,820 | 180 (3.00%); South, Steel: 3 | "
            "6,000 | 5,820 | 180 (3.00%); North, PE: 3 | 6,000 | 5,940 | 60.00 (1.00%); ") in gas
    # a sheet that adds up one column, or more than three, gives the one it ranks by, as it did
    leaks = "\n".join(f"L-{n} | {z} | {p} | {n}.5"
                      for n, (z, p) in enumerate((z, p) for z in "ABCD" for p in ("Steel", "PE")))
    one = extract.table_summary(workbook() + "\n\n--- Sheet Leaks (9 rows) ---\nLeak | Zone | Pipe | Hours\n" + leaks)
    assert "By Zone and Pipe (rows, Hours), largest first: D, PE: 1, 7.50; D, Steel: 1, 6.50" in one


def test_the_rows_of_a_small_kind_of_a_mark_are_named():
    summary, _, _ = sums_of(bank())
    profile = next(b for b in summary.split("\n\n") if b.startswith("Sheet Branch_Profile"))
    assert "  Collections officer in post No: BR-003, BR-007, BR-012, BR-021, BR-028, BR-030" in profile.splitlines()
    assert "  Last audit rating A: " in profile                 # ten of them
    assert "Collections officer in post Yes: " not in profile   # the 26: a count is enough
    assert "  Region North: " not in profile                    # the other sheets have the regions themselves
    # set against the other sheets, as a calibration sheet's marks were against the gas lost
    assert ("  Set against sheet Loan_Book by Branch: of its difference 62,684, the 26 with Collections officer in "
            "post Yes hold ") in profile


def test_a_small_part_of_a_whole_is_given_its_share_and_its_own_largest():
    """Loans outstanding less the bad ones is nearly all the loans: ranked by it, the branches stood by their size,
    and "the 10 highest rates" were the ten with the fewest bad loans."""
    summary, _, _ = sums_of(bank())
    book = next(b for b in summary.split("\n\n") if b.startswith("Sheet Loan_Book")).splitlines()
    assert book[0].endswith("(difference = Principal outstanding (₹ lakh) − Gross NPA (₹ lakh), 93.33% of Principal "
                            "outstanding (₹ lakh); Gross NPA (₹ lakh) is 6.67% of it)")
    most = next(x for x in book if x.startswith("  The 10 largest by Gross NPA (₹ lakh): "))
    assert most.startswith("  The 10 largest by Gross NPA (₹ lakh): BR-029 (Region North) 235; BR-024 (Region East) "
                           "230; ")
    assert most.endswith("(of the whole Gross NPA (₹ lakh): the 5 largest hold 25.0%, the 10 largest hold 46.2%, the "
                         "15 largest hold 64.0%, the 20 largest hold 78.5%)")
    assert any(x.startswith("  The 10 highest Gross NPA (₹ lakh) as a share of Principal outstanding (₹ lakh): BR-005 "
                            "(Region North) 6.68% (48.28); ") for x in book)
    assert ("By Region, largest difference first: East: rows 32, Principal outstanding (₹ lakh) 18,966, Gross NPA (₹ "
            "lakh) 1,265 (6.67%), difference 17,701 (93.33%); ") in summary
    # gas in and gas billed are no whole and its part: where the second is most of the first, nothing is added
    gas = extract.table_summary(workbook())
    assert ("Totals: Gas in (SCM) 350,000,000; Gas billed (SCM) 341,800,000; difference 8,200,000 (difference = Gas "
            "in (SCM) − Gas billed (SCM), 2.34% of Gas in (SCM))") in gas
    assert "largest by Gas billed" not in gas and "as a share of Gas in (SCM)): " in gas


def test_so_much_of_one_thing_for_each_of_another_is_not_added_up():
    """The forty branches' "Overdue accounts per field officer" came to a total of 7,838, and by region."""
    summary, _, totals = sums_of(bank())
    profile = next(b for b in summary.split("\n\n") if b.startswith("Sheet Branch_Profile")).splitlines()
    assert profile[0].endswith("(one for each Branch). It has no column to add up: its rows are counted.")
    assert profile[1] == ("Overdue accounts per field officer (a rate: not added up): from 105.00 (BR-001) to 400.00 "
                          "(BR-030); the rows' plain average 210.62, their median 197.50")
    assert ("By Collections officer in post, most rows first: Yes: rows 26, Overdue accounts per field officer average "
            "182.12; No: rows 6, Overdue accounts per field officer average 334.17") in profile
    assert not [t for t in totals if t["sheet"] == "Branch_Profile"]
    for head, a_rate in (("Gross NPA %", True), ("Ideal rate (parts per hour)", True), ("Cost (₹/unit)", True),
                         ("Average ticket size (₹)", True), ("Planned time (hours)", False), ("Parts made", False),
                         ("Operating expenses (₹ crore)", False), ("Sales (FY24/25)", False), ("Persons", False)):
        assert bool(extract._A_RATE.search(head)) == a_rate, head


# ---------- money that is no gas ----------

def test_money_in_lakh_is_worked_out_in_crore_for_the_writer():
    _, groups, totals = sums_of(bank())
    block, anchors, known = figures.sheets_money(totals, groups)
    assert block.splitlines()[0] == (
        "--- The client's money in crore, worked out here (the sheets are in ₹ lakh: 1 crore is 100 lakh, so ₹ lakh "
        "÷ 100 = ₹ crore; use these figures as they are, and turn any other figure of these sheets the same way) ---")
    # sheets in other units, each with how it turns; a sheet kept in crore is given no line and is held to all the same
    sales = "\n".join(f"S-{n} | {'AB'[n % 2]} | {1000 + 37 * n} | {40 + n} | {3 + n}" for n in range(1, 9))
    _, g2, t2 = sums_of("--- Sheet Sales (9 rows) ---\nShop | Kind | Sales (₹) | Rent (Rs mn) | Stock held (₹ crore)\n"
                        + sales)
    other, held, _ = figures.sheets_money(t2, g2)
    assert other.splitlines()[0].startswith(
        "--- The client's money in crore, worked out here (the sheets are in Rs mn and ₹: 1 crore is 10 mn, so Rs mn "
        "÷ 10 = ₹ crore; 1 crore is 10,000,000 rupees, so rupees ÷ 10,000,000 = ₹ crore; use these figures")
    assert other.splitlines()[1] == "Sheet Sales: Sales 9,332 = ₹9,332; Rent 356 = ₹35.60 crore"
    assert (60e7, "Stock held in sheet Sales: ₹60.00 crore") in held
    assert block.splitlines()[1] == ("Sheet Loan_Book: Principal outstanding 67,164 = ₹671.64 crore; Gross NPA 4,480 "
                                     "= ₹44.80 crore; Principal outstanding less Gross NPA 62,684 = ₹626.84 crore")
    assert block.splitlines()[2] == ("Sheet Slippages: Fresh slippages 1,251 = ₹12.51 crore; Recoveries 240 = ₹2.40 "
                                     "crore; Fresh slippages less Recoveries 1,011 = ₹10.11 crore")
    assert (67164e5, "Principal outstanding in sheet Loan_Book: 67,164 ₹ lakh = ₹671.64 crore") in anchors
    assert 33630e5 in known and 22388e5 in known        # what each product and each channel comes to, in rupees
    assert [figures.rupees_in(u) for u in ("₹ lakh", "Rs crore", "₹", "INR mn", "SCM", "hours")] == [
        1e5, 1e7, 1, 1e6, None, None]
    # a gas utility's sheets have no money in them: nothing is added to what its writer is given
    _, groups, totals = sums_of(workbook())
    assert figures.sheets_money(totals, groups) == ("", (), ())


def test_a_total_written_at_ten_times_its_size_is_said():
    _, groups, totals = sums_of(bank())
    _, anchors, known = figures.sheets_money(totals, groups)

    def scale(line: str) -> list[str]:
        return why(figures.scale_checks(line, anchors, known))
    # as the answer had them: the lakh divided by ten
    assert scale("| Loans outstanding | ₹6,716 crore | Loan_Book |") == [
        "₹6,716 crore is ten times what the client's data has: Principal outstanding in sheet Loan_Book: 67,164 ₹ "
        "lakh = ₹671.64 crore"]
    assert scale("| Gross NPA | ₹448.0 crore (6.67%) | Loan_Book |") == [
        "₹448.0 crore is ten times what the client's data has: Gross NPA in sheet Loan_Book: 4,480 ₹ lakh = ₹44.80 "
        "crore"]
    # five digits that are the total's own need no word beside them
    assert scale("The book is ₹67,164 crore.") == [
        "₹67,164 crore is a hundred times what the client's data has: Principal outstanding in sheet Loan_Book: "
        "67,164 ₹ lakh = ₹671.64 crore"]
    assert scale("Standard loans stand at ₹6,268.4 crore.") == [
        "₹6,268.4 crore is ten times what the client's data has: Principal outstanding less Gross NPA in sheet "
        "Loan_Book: 62,684 ₹ lakh = ₹626.84 crore"]
    assert scale("Fresh slippages of ₹1.251 crore in three months") == [
        "₹1.251 crore is a tenth of what the client's data has: Fresh slippages in sheet Slippages: 1,251 ₹ lakh = "
        "₹12.51 crore"]
    # three digits meet by chance among an answer's figures: one is said only beside a surer one that is out by as
    # much, or where three totals are out alike
    alone = "Fresh slippages of ₹125 crore."
    assert scale(alone) == [] and scale(alone + "\nLoans outstanding of ₹6,720 crore.") == []
    assert scale(alone + "\n| Gross NPA | ₹448.0 crore |")[0] == (
        "₹125 crore is ten times what the client's data has: Fresh slippages in sheet Slippages: 1,251 ₹ lakh = "
        "₹12.51 crore")
    assert len(scale(alone + "\nLoans outstanding of ₹6,720 crore.\nFresh slippages less recoveries: ₹101 crore.")) == 3
    assert scale(alone + "\n| Gross NPA | ₹4.480 crore |") == [        # out the other way: no witness to this one
        "₹4.480 crore is a tenth of what the client's data has: Gross NPA in sheet Loan_Book: 4,480 ₹ lakh = ₹44.80 "
        "crore"]
    found = figures.scale_checks("| Gross NPA | ₹448.0 crore |", anchors, known)
    assert found[0]["say"] and found[0]["new"] is None and found[0]["at"] is None
    for right in ("| Loans outstanding | ₹671.6 crore | Loan_Book |", "Gross NPA is ₹44.8 crore, or ₹4,480 lakh.",
                  # a sum of the data as it stands: the branch channel's loans are ₹447.76 crore, which is no
                  # gross NPA of ₹44.80 crore written ten times too large
                  "The Branch channel holds ₹448 crore of the book, with little NPA.",
                  # four digits on a line that does not say what they are of, a rounded figure, and two digits
                  "A one-off cost of ₹6,716 crore would be needed.", "The book is ₹6,700 crore.",
                  "The plan frees ₹45 crore of provision.", "Slippages ran at ₹4.17 crore a month."):
        assert scale(right) == [], right


def test_a_tenfold_book_reaches_the_reader_and_the_writer_is_given_the_crore():
    draft = ("# NPA\n\n## Where it stands today\n| Measure | Value |\n|---|---|\n| Loans outstanding | ₹6,716 crore |\n"
             "| Gross NPA | ₹448.0 crore |\n\n## Recommendation\n- Fill the six vacant posts first [P1]\n- Norms [1]\n")
    calls, told = [], []
    text = research.on_hub(CFG, "Where do the bad loans come from?", SCOPE, model(draft, None, calls), told=told,
                           project=[("Meridian data (doc)", bank())])
    sent = calls[-1]["messages"][1]["content"]
    assert "--- The client's money in crore, worked out here (the sheets are in ₹ lakh" in sent
    assert sent.index("--- The client's money in crore") < sent.index("[P1] Meridian data (doc)")
    # said, each with what the data has; the figures stand as written, and no model is asked to change them
    note = text[text.index("> **Figures to check.**"):]
    assert "₹6,716 crore is ten times what the client's data has: Principal outstanding in sheet Loan_Book" in note
    assert "₹448.0 crore is ten times what the client's data has: Gross NPA in sheet Loan_Book" in note
    assert "| Loans outstanding | ₹6,716 crore |" in text
    assert not any(b["messages"][0]["content"].startswith("You correct") for b in calls)
    assert told == ["2 figures could not be settled: see “Figures to check” at the end of the document."]


# ---------- what one of something is worth ----------

PLANT = ("--- Sheet README (3 rows) ---\nKaveri Auto Components: data for the OEE review.\n"
         "Contribution: 14 rupees per good part (use it for the value at stake).\nPeriod: 26 weeks.")


def test_what_a_client_says_one_of_something_is_worth():
    assert figures.unit_values(PLANT) == {"part": (14.0, "good part")}
    assert figures.unit_values("A smart meter costs ₹4,000 per meter.") == {"meter": (4000.0, "meter")}
    # the word after the thing is not the thing
    assert figures.unit_values("AMR costs ₹2,200 per meter installed.") == {"meter": (2200.0, "meter")}
    assert figures.unit_values("A fee of ₹500 per connection for the first year.") == {
        "connection": (500.0, "connection")}
    assert figures.unit_values("Paid Rs 150 per field officer and ₹90 per the agreement.") == {
        "officer": (150.0, "field officer")}
    # gas by the SCM is the business of the price; a rate over time is the worth of nothing; two worths are none
    assert figures.unit_values("Gas cost (landed): 28.0 rupees per SCM. Crews cost ₹500 a day.") == {}
    assert figures.unit_values("Meters cost ₹4,000 per meter; AMR is ₹2,200/meter.") == {}


def test_so_many_at_what_each_is_worth_against_the_sum_beside_them():
    valued = figures.unit_values(PLANT)

    def said(line: str) -> list[str]:
        return why(figures.working(line, valued))
    # the plant's answer on the usual model, in its recommendation
    assert said("These levers lift OEE from 57.4% to 70%, adding 5.2 million good parts (₹73 crore contribution over "
                "9 months, ₹97 crore annualized).") == [
        "5.2 million good parts at ₹14 a good part (the client's figure) comes to ₹7.28 crore, and the line says ₹73 "
        "crore: ten times apart, so one of the two is wrong"]
    assert said("Good parts at 70% OEE: 3,483,600 more parts, worth ₹49 crore in 26 weeks.") == [
        "3,483,600 more parts at ₹14 a good part (the client's figure) comes to ₹4.88 crore, and the line says ₹49 "
        "crore: ten times apart, so one of the two is wrong"]
    assert said("One OEE point is 275,800 good parts = ₹3.86 lakh per 26 weeks.") != []
    for right in ("adding 5.2 million good parts (₹7.3 crore contribution over 9 months)",
                  # the other model's own working, every line of it right
                  "One OEE point is 0.01 × 27.58 M = 275,800 good parts × ₹14 = ₹38.6 lakh per 26 weeks.",
                  "| Scrap at 4 machines | recover about 138,600 parts | n/a | 138,600 × ₹14 | ₹0.19 crore | 0.5 |",
                  # a sum that is not theirs, and what one of them costs
                  "Scrap is 394,293 parts (2.43% of made); the tooling costs ₹5.5 lakh.",
                  "Each of the 5,000 parts (₹14 per part) is checked.", "5,000 parts at ₹14 a part."):
        assert said(right) == [], right
    assert why(figures.working("adding 5.2 million good parts (₹73 crore)")) == []      # no worth stated: no check


def test_the_writer_is_given_what_round_numbers_of_them_come_to():
    made = "\n".join(f"W{w:02d} | P-0{1 + w % 3} | {40000 + 1000 * w} | {900 + 10 * w}" for w in range(1, 9))
    plant = PLANT + f"\n\n--- Sheet Production (9 rows) ---\nWeek | Machine | Parts made | Parts scrapped\n{made}"
    _, _, totals = sums_of(plant)
    assert figures.worth_of_each(figures.unit_values(plant), totals).rstrip().splitlines() == [
        "--- So much for each, worked out here from the client's own figure (use these as they are; work any other "
        "number of them out the same way, in rupees first) ---",
        "The client's figure is ₹14 for each good part. A million of them come to ₹1.40 crore, so millions × 1.4 = ₹ "
        "crore (a crore is 10 million rupees, not one million); a lakh of them come to ₹14.00 lakh, and 10 million to "
        "₹14.00 crore.",
        "  Sheet Production: Parts made 356,000 × ₹14 = ₹49.84 lakh",
        "  Sheet Production: Parts scrapped 7,560 × ₹14 = ₹1.06 lakh"]
    assert figures.worth_of_each({}, totals) == ""
    assert "The client's figure is ₹4,000 for each meter. A million of them come to ₹400.00 crore, so millions × 400 " \
           "= ₹ crore" in figures.worth_of_each({"meter": (4000.0, "meter")}, [])


def test_the_plants_tenfold_value_reaches_the_reader():
    draft = ("# Reach 70% OEE\n\n## Recommendation\n- The plan adds 5.2 million good parts (₹73 crore contribution "
             "over 9 months) [P1]\n- Norms [1]\n")
    told, calls = [], []
    text = research.on_hub(CFG, "How do we reach 70% OEE?", SCOPE, model(draft, None, calls), told=told,
                           project=[("Kaveri data (doc)", PLANT)])
    assert ("The client's figure is ₹14 for each good part. A million of them come to ₹1.40 crore, so millions × 1.4 "
            "= ₹ crore") in calls[-1]["messages"][1]["content"]
    note = text[text.index("> **Figures to check.**"):]
    assert "5.2 million good parts at ₹14 a good part (the client's figure) comes to ₹7.28 crore" in note
    assert told == ["1 figure could not be settled: see “Figures to check” at the end of the document."]


# ---------- what needs no measure ----------

def test_a_member_under_another_group_and_a_list_longer_than_its_count_for_any_client():
    _, groups, _ = sums_of(bank())

    def checks(line: str) -> list[str]:
        return why(figures.group_checks(line, groups))
    assert checks("- East (BR-004, BR-008, BR-021) has the branches without an officer") == [
        "BR-021 is in North (Region), the line has it under East"]
    assert checks("BR-017 (North), BR-005 (North) and BR-002 (East) lead by amount") == [
        "BR-002 is in West (Region), the line says East"]
    assert checks("The 6 branches without an officer: BR-003, 007, 012, 021, 028, 030, 031.") == [
        "The line speaks of 6 in Branch, and the list it gives names 7"]
    found = figures.group_checks("- East (BR-004, BR-008, BR-021) has them", groups)
    assert found and all(p["say"] and p["new"] is None for p in found)
    for right in ("- East (BR-004, BR-008, BR-012) and North (BR-001, BR-005) have them",
                  "The 6 branches without an officer: BR-003, 007, 012, 021, 028, 030.",
                  # which sum a sentence ranks by is not known here: nothing is said of amounts or of who leads
                  "By amount, North and West lead. By rate, East leads at 10.3%.",
                  "- East and South hold the largest NPA [P1]",
                  "- The top 3 branches by NPA are BR-001, BR-002, BR-003", "- BR-004: ₹9.9 crore of NPA"):
        assert checks(right) == [], right
    # names a sentence is full of anyway are no names to look for: the shifts A, B and C of a plant
    shifts = ("--- Sheet Shift_Losses (9 rows) ---\nLine | Shift | Hours lost\n" + "\n".join(
        f"{line} | {shift} | {10 + k}" for k, (line, shift) in enumerate((x, y) for x in ("Press", "Assembly")
                                                                         for y in "ABCD")))
    _, by_shift, _ = sums_of(shifts)
    assert figures.group_checks("A clear answer: the 2 shifts (A, B, C) lose the most.", by_shift) == []


def test_a_gas_utility_is_checked_as_it_was():
    _, groups, totals = sums_of(workbook())
    assert figures.unit_values(workbook()) == {}
    wrong = figures.group_checks("- North and Central zones hold the largest losses [P1]", groups)
    assert len(wrong) == 1 and wrong[0]["msg"].startswith("By Zone the data's largest (difference) are North 2.20")
    assert figures.money_problems("8.2 MMSCM lost, ₹230 Cr/year", workbook()) != []


# ---------- what the re-run on 0.82.37 showed ----------
# The bank came out right on both models. The plant, on the usual model, still had its value ten times too large in
# the title, a table and its own working, and one line of it was said: the working wrote its millions as "5.22M",
# the table had the count in one cell and the sum in another, and the title has no count at all. Two notes were
# wrong, of lines that were right, both from checks older than these clients.

PLAN = """# Reach 70% OEE in 9 months on the 9 worst machines — worth ₹73 crore over 9 months at zero capex

## Recommendation
Three levers: SMED on Press changeovers to recover 3,100 hours, PM on the 9 overdue machines, a supermarket [P1]

| Metric | Value | | Worth |
|---|---|---|---|
| Parts scrapped | 394,293 (₹55.2 lakh) | | |
| **Top scrap machine** | P-02: 76,336 parts (₹1.07 cr) | | |
| **Additional good parts (9 months)** | **5.22 million** | | **₹73.1 crore** |
| **Investment (tooling, spares, training)** | **₹2.5 crore** | | **Payback: month 3** |
| Good parts a year | 31.65M | 38.61M | ₹9.74 crore |

*Working: annual good parts = 31.65M. At 70% OEE = 38.61M. Delta = 6.96M/year = 5.22M in 9 months. 5.22M × ₹14 = \
₹73.1 crore.*
- Norms [1]
"""


def test_the_plants_value_is_said_in_its_working_its_table_and_its_title():
    found = why(figures.working(PLAN, figures.unit_values(PLANT)))
    assert found == [
        "76,336 parts at ₹14 a good part (the client's figure) comes to ₹10.69 lakh, and the line says ₹1.07 cr: ten "
        "times apart, so one of the two is wrong",
        # so many in one cell and the sum in another, of a row that is of them by its first cell
        "Additional good parts (9 months): 5.22 million at ₹14 a good part (the client's figure) comes to ₹7.31 "
        "crore, and the line says ₹73.1 crore: ten times apart, so one of the two is wrong",
        # a million written as a capital M at the number
        "5.22M × ₹14 comes to ₹7.31 crore, and the line says ₹73.1 crore: ten times apart, so one of the two is wrong"]
    # and where else the sum stands: the title has no count beside it, and is what the client reads first
    said = [p["msg"] for p in figures.working(PLAN, figures.unit_values(PLANT))]
    assert said[1].endswith("| **₹73.1 crore** |\" The same sum also stands in the title and 1 other line.")
    assert said[2].endswith("The same sum also stands in the title and 1 other line.")
    assert "The same sum" not in said[0]
    assert all(sorted(p) == ["line", "msg", "new", "old"] for p in figures.working(PLAN, figures.unit_values(PLANT)))
    # the same document with the sums it should have had: nothing to say, and two counts in a row are not one
    right = PLAN
    for wrong, sum_ in (("₹73 crore", "₹7.3 crore"), ("₹73.1 crore", "₹7.31 crore"), ("₹1.07 cr", "₹10.7 lakh")):
        right = right.replace(wrong, sum_)
    assert figures.working(right, figures.unit_values(PLANT)) == []
    # "M" is a million only at a number: a machine's name is not one
    for line in ("Stops on M-02, 4 M-05 events and 3 M-14 events cost 40 hours.", "5.22M × ₹14 = ₹7.31 crore.",
                 "One OEE point is 0.01 × 27.58 M = 275,800 good parts × ₹14 = ₹38.6 lakh per 26 weeks."):
        assert figures.working(line, figures.unit_values(PLANT)) == [], line


def test_a_rate_that_moves_on_an_amount_is_not_a_share_of_it():
    """The bank's answer on the Accurate model, right as written, was said not to come to what it says."""
    line = ("11 branches: gap falls from 24.48% to 16.20% on ₹254.4 crore of demand (₹6,228 lakh ÷ 24.48%) = 8.28% × "
            "₹254.4 crore")
    assert figures.working(line) == []
    assert figures.working("The gap is 16.20% on ₹254.4 crore of demand (₹6,228 lakh ÷ 24.48%).") == []
    # a share of an amount is still worked out, in money as in gas
    assert why(figures.working("Provision is 40% of ₹117.8 crore = ₹4.71 crore")) == [
        "40% of ₹117.8 crore comes to ₹47.12 crore, and the line says ₹4.71 crore: ten times apart, so one of the two "
        "is wrong"]
    assert figures.working("Provision is 40% of ₹117.8 crore = ₹47.1 crore") == []
    assert len(figures.working("a 1% bias on 318.46 MMSCM is 31.8 MMSCM")) == 1


def test_the_top_ten_by_something_else_are_not_the_top_ten_by_the_loss():
    """Northgate on 0.82.37: "Top 10 DRS by estimated % (all >25 %) are in South, Central, West, Industrial Belt" was
    said to have a zone that none of the ten largest by the gas lost is in. It does not speak of those ten."""
    from tests.test_retest_08235_fixes import northgate
    _, groups, _ = sums_of(northgate())

    def checks(line: str) -> list[str]:
        return why(figures.group_checks(line, groups))
    for other in ("Top 10 DRS by estimated % (all >25 %) are in South, Central and West – they hold most such bills.",
                  "The top 10 DRS by leak hours are in Central and North.", "Top 10 DRS by loss rate are in Central.",
                  "The top 10 DRS by UFG % sit in Central and North."):
        assert checks(other) == [], other
    # by the gas lost, said or not: the ten are in Industrial Belt, West and North
    for by_loss in ("Top 10 DRS by loss volume are in South and West.", "The 10 worst DRS are in South and West.",
                    "The top 10 DRS by UFG are in South and West."):
        assert checks(by_loss) == ["The 10 largest in DRS by difference sit in West (6), Industrial Belt (3), North "
                                   "(1); none of them is in South"], by_loss
    assert checks("The 10 worst DRS are in West, Industrial Belt and North.") == []


# ---------- the headline sum ten times out: written once more, on the more careful model ----------

def two_writers(first: str, second: str, calls: list) -> httpx.MockTransport:
    """The hub's model writes `first`; the project's second writer, asked for by name, writes `second`."""
    def answer(r: httpx.Request) -> httpx.Response:
        body = json.loads(r.content)
        calls.append(body)
        if body.get("plugins"):
            return httpx.Response(200, json={"choices": [{"message": {"content": "- Norms [x]", "annotations": [
                {"type": "url_citation", "url_citation": {"url": "https://x.example/oee", "title": "OEE norms",
                                                          "content": "India"}}]}}]})
        return httpx.Response(200, json={"choices": [{"message": {
            "content": second if body["model"] == "careful/model" else first}}]})
    return httpx.MockTransport(answer)


RIGHT_PLAN = PLAN.replace("₹73 crore", "₹7.3 crore").replace("₹73.1 crore", "₹7.31 crore").replace(
    "₹1.07 cr", "₹10.7 lakh")


def test_a_headline_sum_ten_times_out_is_written_once_more_on_the_second_model():
    calls, told, notes = [], [], []
    text = research.on_hub({**CFG, "second": "careful/model"}, "How do we reach 70% OEE?", SCOPE,
                           two_writers(PLAN, RIGHT_PLAN, calls), alive=notes.append, told=told,
                           project=[("Kaveri data (doc)", PLANT)])
    assert "worth ₹7.3 crore over 9 months" in text and "₹73" not in text and "Figures to check" not in text
    assert told == ["It was written a second time, on the Accurate model: the first had its headline sum ten times "
                    "out."]
    writers = [b["model"] for b in calls if not b.get("plugins")]
    assert writers == [CFG["model"], "careful/model"]
    assert calls[-1]["messages"] == [b for b in calls if not b.get("plugins")][0]["messages"]   # the same prompt
    assert any(n.startswith("the document's sums are ten times out (2 place(s)") for n in notes)


def test_the_first_document_stands_where_the_second_is_no_better_or_there_is_none():
    # a second writing with the same slip: the first is kept, with its note
    calls, told = [], []
    text = research.on_hub({**CFG, "second": "careful/model"}, "How do we reach 70% OEE?", SCOPE,
                           two_writers(PLAN, PLAN, calls), told=told, project=[("Kaveri data (doc)", PLANT)])
    assert "worth ₹73 crore" in text and "The same sum also stands in the title" in text
    assert told == ["3 figures could not be settled: see “Figures to check” at the end of the document."]
    # no second model (a hub of one's own, or a project already on Accurate): asked once, as before
    calls = []
    research.on_hub(CFG, "How do we reach 70% OEE?", SCOPE, two_writers(PLAN, RIGHT_PLAN, calls),
                    project=[("Kaveri data (doc)", PLANT)])
    assert len([b for b in calls if not b.get("plugins")]) == 1
    # a slip that does not reach the title is said, and costs no second writing
    calls, side = [], RIGHT_PLAN.replace("₹10.7 lakh", "₹1.07 cr")
    text = research.on_hub({**CFG, "second": "careful/model"}, "How do we reach 70% OEE?", SCOPE,
                           two_writers(side, RIGHT_PLAN, calls), project=[("Kaveri data (doc)", PLANT)])
    assert len([b for b in calls if not b.get("plugins")]) == 1 and "76,336 parts at ₹14" in text


def test_three_totals_ten_times_out_are_written_once_more():
    wrong = ("# NPA\n\n## Where it stands today\n| Measure | Value |\n|---|---|\n| Loans outstanding | ₹6,716 crore |\n"
             "| Gross NPA | ₹448.0 crore |\n| Fresh slippages | ₹125.1 crore |\n\n## Recommendation\n- Fill the six "
             "vacant posts first [P1]\n- Norms [1]\n")
    right = wrong.replace("₹6,716", "₹671.6").replace("₹448.0", "₹44.80").replace("₹125.1", "₹12.51")
    calls, told = [], []
    text = research.on_hub({**CFG, "second": "careful/model"}, "Where do the bad loans come from?", SCOPE,
                           two_writers(wrong, right, calls), told=told, project=[("Meridian data (doc)", bank())])
    assert "₹671.6 crore" in text and "Figures to check" not in text and told[0].startswith("It was written a second")


def test_the_two_kits_are_the_same_data_every_time():
    """The answer keys and every dry run rest on these rows: a word changed in the generator changes them."""
    import hashlib

    from agentcollab import kits
    sums = {k: hashlib.md5(kits.text(getattr(kits, k)()["sheets"]).encode(), usedforsecurity=False).hexdigest()
            for k in ("meridian", "kaveri")}
    assert sums == {"meridian": "8ff899493e6513ef7af72527bd442162", "kaveri": "f704c7a160bc845a48d01bfae728dede"}
    assert kits.meridian()["area"] and "70%" in kits.kaveri()["question"]


# ---------- what the tester's run of the two kits showed (R24, 0.82.38) ----------

def test_a_gain_larger_than_all_of_them_are_worth_is_said_and_written_once_more():
    """The plant's answer on the usual model: "₹73 crore at stake" from a formula of seven factors, which no check
    could work out, and no note at all. Its 356,000 parts here are worth ₹49.84 lakh."""
    made = "\n".join(f"W{w:02d} | P-0{1 + w % 3} | {40000 + 1000 * w} | {900 + 10 * w}" for w in range(1, 9))
    plant = PLANT + f"\n\n--- Sheet Production (9 rows) ---\nWeek | Machine | Parts made | Parts scrapped\n{made}"
    _, _, totals = sums_of(plant)
    valued = figures.unit_values(plant)
    assert why(figures.beyond("# Reach 70% OEE: ₹7.3 crore at stake", valued, totals)) == [
        "₹7.3 crore is more than three times what all the good parts in the client's data are worth (Parts made "
        "356,000 × ₹14 = ₹49.84 lakh in sheet Production)"]
    for right in ("# Reach 70% OEE: worth ₹9.8 lakh a year", "Revenue of ₹22 crore is at stake.",
                  "The press line costs ₹3 crore to replace.", "The owner asked about ₹5 crore."):
        assert figures.beyond(right, valued, totals) == [], right
    assert figures.beyond("# ₹7.3 crore at stake", {}, totals) == []
    wrong = "# Reach 70% OEE: ₹7.3 crore at stake\n\n## Recommendation\n- SMED on the presses [P1]\n- Norms [1]\n"
    calls, told = [], []
    text = research.on_hub({**CFG, "second": "careful/model"}, "How do we reach 70% OEE?", SCOPE,
                           two_writers(wrong, wrong.replace("₹7.3 crore", "₹7.3 lakh"), calls), told=told,
                           project=[("Kaveri data (doc)", plant)])
    assert "₹7.3 lakh at stake" in text and told[0].startswith("It was written a second time")
    # with no second writer it is said
    text = research.on_hub(CFG, "How do we reach 70% OEE?", SCOPE, model(wrong, None),
                           project=[("Kaveri data (doc)", plant)])
    assert "is more than three times what all the good parts in the client's data are worth" in text


def test_points_that_are_counted_shares_multiplied_and_a_share_of_two_amounts():
    # so many points, each worth so many parts: right as written, and said a hundred times out (the plant, Accurate)
    assert figures.working("Speed: 8 points × 551,600 × ₹14 = ₹6.2 crore a year") == []
    assert why(figures.working("Speed: 8 points × 551,600 × ₹14 = ₹62 crore a year")) == [
        "8 points × 551,600 × ₹14 comes to ₹6.18 crore, and the line says ₹62 crore: ten times apart, so one of the "
        "two is wrong"]
    assert figures.working("1.8 points × 318.46 MMSCM = 5.73 MMSCM") == []              # points of a share, as before
    assert len(figures.working("1.8 points × 318.46 MMSCM = 57.3 MMSCM")) == 1
    # the plant on the usual model: its target's three parts do not multiply to the target
    assert why(figures.working("Target: 92% × 85% × 99.2% = 70%")) == [
        "92% × 85% × 99.2% comes to 77.6%; the line says 70%"]
    assert figures.working("84.3% × 84.3% × 98.5% = 70.0%") == []
    # the bank on Accurate: the two amounts are right and the share said of them is not
    assert why(figures.working("The 31-90 day buckets are 39% of the gap (₹143.6 crore of ₹196.8 crore)")) == [
        "₹143.6 crore of ₹196.8 crore is 73.0%; the line says 39%"]
    for right in ("The 31-90 day buckets are 73% of the gap (₹143.6 crore of ₹196.8 crore)",
                  "65% of repair hours (505 of 776)", "41 of 156 (26%) meters", "Between 30% and 40% (see 3 of 9)"):
        assert figures.working(right) == [], right


def test_what_the_hub_writes_for_a_client_is_written_on_accurate():
    from agentcollab import credits
    # a project is on Balanced until its lead says otherwise: that is no choice, and gets Accurate
    assert [credits.consult_mode(m) for m in (None, "", "balanced", "accurate", "fast")] == [
        "accurate", "accurate", "accurate", "accurate", "fast"]
    assert credits.DEFAULT_MODE == "balanced"       # agents' own work is as it was


# ---------- what the tester's run on 0.82.41 showed (R25) ----------

def test_a_rate_moving_towards_another_and_millions_written_mm():
    """The bank (Accurate): "the gap from 24.5% towards 16.2% on ₹254 crore: about ₹22 crore" is 8.3 points of it,
    and was read as 16.2% of it. The plant (Fast): "₹15.8 crore in contribution (22.7 MM parts × ₹14)" is ₹31.78
    crore, and with "MM" read as nothing the product came to ₹318 and nothing was said."""
    assert figures.working("The 11 branches' gap from 24.5% towards 16.2% on ₹254 crore demand: about ₹22 crore") == []
    valued = figures.unit_values(PLANT)
    assert why(figures.working("This path reaches 70% OEE, recovering ₹15.8 crore in contribution (22.7 MM parts × "
                               "₹14) without capital.", valued)) == [
        "22.7 MM × ₹14 comes to ₹31.78 crore; the line says ₹15.8 crore"]
    assert figures.working("recovering ₹31.8 crore in contribution (22.7 MM parts × ₹14)", valued) == []
    assert figures.working("Volume lost: 22.7 MMSCM, worth ₹63.6 crore at ₹28 a SCM") == []     # MMSCM is a volume

