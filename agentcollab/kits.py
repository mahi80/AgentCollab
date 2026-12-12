"""Two fictional clients' data, made the same way every time: a bank whose bad loans are rising and a plant that
runs below its plan. Each is a workbook as a client would send it (sheets of rows, no totals), the notes of the
kickoff meeting and the question. Standard library only; `text()` gives the workbook as Vajra reads an .xlsx."""
import random


def _r1(x):
    x = round(x, 1)
    return int(x) if x == int(x) else x


def text(sheets):
    """The workbook as the hub's reader gives it: every sheet's rows, cells joined by " | "."""
    out = []
    for name, rows in sheets:
        lines = [" | ".join("%.16g" % c if isinstance(c, float) else str(c) for c in r) for r in rows]   # as Excel keeps a number
        out.append(f"--- Sheet {name} ({len(rows)} rows) ---\n" + "\n".join(lines))
    return "\n\n".join(out)


# ---------------------------------------------------------------- Meridian Small Finance Bank
M_REGIONS = (("North", 12, 1.0, 1.15), ("West", 10, 1.5, 0.85), ("South", 10, 1.1, 0.8), ("East", 8, 0.7, 1.45))
M_PRODUCTS = (("Micro-enterprise (unsecured)", 0.30, (("Branch", 0.45, 4.5), ("DSA", 0.40, 17.0), ("Digital", 0.15, 9.0))),
              ("Loan against property", 0.35, (("Branch", 0.60, 2.5), ("DSA", 0.35, 5.0), ("Digital", 0.05, 3.0))),
              ("Two-wheeler", 0.15, (("Branch", 0.30, 4.0), ("DSA", 0.50, 7.5), ("Digital", 0.20, 6.0))),
              ("Gold loan", 0.20, (("Branch", 0.95, 0.8), ("DSA", 0.02, 0.8), ("Digital", 0.03, 0.8))))
M_MONTHS = ["2025-12"] + [f"2026-{m:02d}" for m in range(1, 12)]
M_NO_OFFICER = {3, 7, 9, 12, 15, 21, 28, 33, 35, 38, 40}      # branches whose collections officer post is vacant
M_HOT = {5, 17, 36}                                             # and three that grew fast on DSA business
M_BUCKETS = (("1-30 days", 0.030, 92, 92), ("31-60 days", 0.012, 80, 58), ("61-90 days", 0.007, 55, 35))


def meridian():
    rng = random.Random(20261211)
    u = lambda a, b: a + (b - a) * rng.random()             # noqa: E731
    branches, n = [], 0
    for region, count, size, risk in M_REGIONS:
        for _ in range(count):
            n += 1
            branches.append((f"BR-{n:03d}", region, 4000 * size * u(0.7, 1.4),
                             risk * (1.5 if n in M_NO_OFFICER else 1.0) * (1.6 if n in M_HOT else 1.0), n))
    book = [["Branch", "Region", "Product", "Sourcing channel", "Accounts", "Principal outstanding (₹ lakh)",
             "Gross NPA (₹ lakh)"]]
    npa_of, out_of = {}, {}
    for br, region, size, risk, n in branches:
        for product, share, channels in M_PRODUCTS:
            for channel, part, rate in channels:
                lean = 1.5 if (n in M_HOT and channel == "DSA") else 1.0
                out = size * share * part * lean * u(0.85, 1.15)
                npa = out * min(0.6, rate / 100 * (risk if product != "Gold loan" else 1.0) * u(0.85, 1.15))
                out, npa = _r1(out), _r1(npa)
                book.append([br, region, product, channel, max(1, round(out / u(0.6, 3.5))), out, npa])
                npa_of[br, product] = npa_of.get((br, product), 0) + npa
                out_of[br] = out_of.get(br, 0) + out
    weights = [0.6 + 0.8 * k / 11 for k in range(12)]       # the slippages rise through the year
    slips = [["Month", "Branch", "Region", "Product", "Fresh slippages (₹ lakh)", "Recoveries and upgrades (₹ lakh)"]]
    for k, month in enumerate(M_MONTHS):
        for br, region, size, risk, n in branches:
            for product, _, _ in M_PRODUCTS:
                fresh = 0.9 * npa_of[br, product] * weights[k] / sum(weights) * u(0.8, 1.2)
                back = fresh * (0.12 if n in M_NO_OFFICER else 0.27) * u(0.8, 1.2)
                slips.append([month, br, region, product, _r1(fresh), _r1(back)])
    coll = [["Month", "Branch", "Region", "Overdue bucket", "Demand (₹ lakh)", "Collected (₹ lakh)"]]
    for month in M_MONTHS:
        for br, region, size, risk, n in branches:
            for bucket, part, with_, without in M_BUCKETS:
                demand = out_of[br] * part * u(0.85, 1.15)
                got = demand * min(0.99, ((without if n in M_NO_OFFICER else with_) + u(-4, 4)) / 100)
                coll.append([month, br, region, bucket, _r1(demand), _r1(got)])
    profile = [["Branch", "Region", "Opened", "Collections officer in post", "Overdue accounts per field officer",
                "Last audit rating"]]
    for br, region, size, risk, n in branches:
        profile.append([br, region, f"{2012 + n % 11}-{1 + n % 12:02d}-{1 + (n * 7) % 28:02d}",
                        "No" if n in M_NO_OFFICER else "Yes", round(u(260, 420) if n in M_NO_OFFICER else u(90, 180)),
                        "C" if (n in M_NO_OFFICER and n % 2) or n in M_HOT else "B" if n % 3 == 0 else "A"])
    total = sum(r[5] for r in book[1:]) / 100
    bad = sum(r[6] for r in book[1:]) / 100
    trend = [["Month end", "Loans outstanding (₹ crore)", "Gross NPA (₹ crore)", "Gross NPA %"]]
    for k, month in enumerate(["2025-11"] + M_MONTHS):
        loans = total * (0.86 + 0.14 * k / 12)
        pct = 3.4 + (100 * bad / total - 3.4) * (k / 12) ** 1.3
        trend.append([month, _r1(loans), _r1(loans * pct / 100) if k < 12 else _r1(bad), round(pct, 2)])
    trend[-1][1], trend[-1][3] = _r1(total), round(100 * bad / total, 2)
    readme = [["Meridian Small Finance Bank: data for the review of rising NPAs. FICTIONAL TEST DATA."], ["Sheets:"],
              ["Book_Trend: loans outstanding and gross NPA at each month end (₹ crore)"],
              ["Loan_Book: the book at 30 November 2026 by branch, product and sourcing channel (₹ lakh; 100 lakh = "
               "1 crore)"],
              ["Slippages: loans that turned NPA in each month, and what was recovered or upgraded, by branch and "
               "product"],
              ["Collections: demand raised on overdue accounts and the amount collected, each month, by branch and "
               "overdue bucket"],
              ["Branch_Profile: each branch, whether its collections officer post is filled, and its last audit "
               "rating"],
              ["Provision held on gross NPA: 40% (use it for the value at stake)."],
              ["Period: December 2025 to November 2026. DSA = direct selling agent."]]
    return {"key": "meridian", "client": "Meridian Small Finance Bank", "file": "Meridian_NPA_data",
            "area": "Banking operations",
            "question": ("Our gross NPA has risen from 3.4% to {pct:.1f}% of the loan book in a year. Find where the "
                         "bad loans are coming from and how to bring gross NPA under 3.5% within 12 months."
                         ).format(pct=100 * bad / total),
            "sheets": [("README", readme), ("Book_Trend", trend), ("Loan_Book", book), ("Slippages", slips),
                       ("Collections", coll), ("Branch_Profile", profile)],
            "notes": M_NOTES.format(pct=100 * bad / total)}


M_NOTES = """Kickoff meeting: review of rising NPAs
Meridian Small Finance Bank (fictional test client). Date: 3 December 2026. Venue: head office and video call.
Present: Anita Deshmukh (MD and CEO), Vikram Rao (Chief Risk Officer), Leela Nair (Head of Collections), Imran Sheikh (Head of Retail Business), Pooja Bansal (CFO), Asha Rao (consultant).

What the CEO wants
Gross NPA has gone from 3.4% to {pct:.1f}% of the loan book in twelve months. The board wants it under 3.5% within 12 months.
A clear answer before the board meeting on 20 January 2027: where the bad loans come from, what to fix first, what it is worth, and what it costs.
No new branches. Hiring for collections is possible if it pays back within a year.

What we heard
Vikram: unsecured micro-enterprise loans sourced by DSAs went through with many policy deviations last year; nobody has cut the book by product and channel together.
Leela: several branches have had no collections officer for months. In those branches the 31-60 day bucket is hardly worked and rolls forward.
Imran: the East region grew fastest. He thinks the problem is the economy there, not the sourcing.
Pooja: provisions are held at 40% of gross NPA. Every crore of NPA avoided frees 40 lakh.
Nobody tracks roll rates or collection efficiency by branch every month. Data sits in the loan management system and Excel.

Decisions
The consultant gets the book, twelve months of slippages and collections, and the branch profile by 10 December.
A baseline workshop with risk, collections and business on 17 December.

Actions
Send the data (Excel) - Vikram Rao - 10 Dec 2026
Confirm the provision rate for the value calculation (use 40% if not confirmed) - CFO office - 10 Dec 2026
Baseline workshop - Asha Rao - 17 Dec 2026
Board pack draft - Asha Rao - 12 Jan 2027
"""


# ---------------------------------------------------------------- Kaveri Auto Components
K_LINES = (("Press", "P", 12, 420), ("Machining", "M", 16, 95), ("Assembly", "A", 8, 160))     # ideal parts an hour
K_WEEKS = [f"2026-W{w:02d}" for w in range(23, 49)]
K_OVERDUE = {"P-03", "P-07", "P-09", "P-11", "M-02", "M-05", "M-09", "M-14", "A-06"}     # preventive maintenance late
K_SCRAPPY = {"M-03": 0.13, "M-07": 0.11, "M-11": 0.12, "P-02": 0.09}                      # where the scrap starts
K_PLANNED = 45
# hours lost a machine in a week, by cause: (Press, Machining, Assembly); and how long one stop takes there
K_CAUSES = (("Breakdown", (7.0, 7.5, 5.0), (2.6, 2.2, 1.8)), ("Changeover", (20.0, 4.5, 2.5), (1.25, 0.5, 0.4)),
            ("No material", (2.5, 2.5, 13.0), (0.8, 0.8, 0.9)), ("No operator", (4.0, 4.5, 4.0), (1.5, 1.5, 1.5)),
            ("Minor stops", (3.5, 5.0, 3.0), (0.15, 0.15, 0.15)), ("Quality hold", (1.5, 3.5, 1.5), (0.7, 0.7, 0.7)))
K_DEFECTS = ("Burr", "Dimension out of tolerance", "Surface scratch", "Crack", "Missing operation")


def kaveri():
    rng = random.Random(20261212)
    u = lambda a, b: a + (b - a) * rng.random()             # noqa: E731
    machines = [(f"{p}-{k:02d}", line, i, round(ideal * u(0.9, 1.1)))
                for i, (line, p, count, ideal) in enumerate(K_LINES) for k in range(1, count + 1)]
    month_of = {week: f"2026-{6 + min(5, w * 6 // 26):02d}" for w, week in enumerate(K_WEEKS)}
    lost, by_cause, by_shift = {}, {}, {}
    for week in K_WEEKS:
        for mc, line, i, ideal in machines:
            for cause, by_line, each in K_CAUSES:
                mean = by_line[i] * ((3.0 if mc in K_OVERDUE else 0.5) if cause == "Breakdown" else 1.0)
                for shift in "ABC":
                    part = (0.6 if shift == "C" else 0.2) if cause == "No operator" else 1 / 3
                    if cause == "Breakdown" and rng.random() > 0.4:
                        continue                # a breakdown comes in lumps
                    hours = mean * part * u(0.5, 1.5) / (0.4 if cause == "Breakdown" else 1.0)
                    hours = _r1(min(hours, K_PLANNED - 6 - lost.get((week, mc, shift), 0)))
                    if hours <= 0:
                        continue
                    lost[week, mc, shift] = round(lost.get((week, mc, shift), 0) + hours, 1)
                    t = by_cause.setdefault((month_of[week], line, mc, cause), [0, 0.0])
                    t[0], t[1] = t[0] + max(1, round(hours / (each[i] * u(0.8, 1.2)))), round(t[1] + hours, 1)
                    k = (month_of[week], line, shift, cause)
                    by_shift[k] = round(by_shift.get(k, 0) + hours, 1)
    down = [["Month", "Line", "Machine", "Cause", "Stops", "Hours lost"]] + [
        [*k, n, _r1(h)] for k, (n, h) in by_cause.items()]
    shifts = [["Month", "Line", "Shift", "Cause", "Hours lost"]] + [[*k, _r1(h)] for k, h in by_shift.items()]
    prod = [["Week", "Line", "Machine", "Shift", "Planned time (hours)", "Run time (hours)", "Parts made",
             "Parts scrapped"]]
    scrap, weekly = {}, {}
    for week in K_WEEKS:
        for mc, line, i, ideal in machines:
            for shift in "ABC":
                run = _r1(K_PLANNED - lost.get((week, mc, shift), 0))
                made = round(run * ideal * u(0.76, 0.88) * (0.95 if shift == "C" else 1.0))
                bad = round(made * K_SCRAPPY.get(mc, 0.016) * u(0.8, 1.2))
                prod.append([week, line, mc, shift, K_PLANNED, run, made, bad])
                k = (month_of[week], line, mc)
                scrap[k] = scrap.get(k, 0) + bad
                t = weekly.setdefault(week, [0, 0.0, 0, 0, 0.0])
                t[0] += K_PLANNED
                t[1] += run
                t[2] += made
                t[3] += made - bad
                t[4] += K_PLANNED * ideal
    scraps = [["Month", "Line", "Machine", "Defect", "Parts scrapped"]]
    for (month, line, mc), parts in scrap.items():
        mix = (0.55, 0.30, 0.08, 0.04, 0.03) if mc in K_SCRAPPY else (0.18, 0.2, 0.3, 0.14, 0.18)
        left = parts
        for k, defect in enumerate(K_DEFECTS):
            n = left if k == 4 else min(left, round(parts * mix[k] * u(0.85, 1.15)))
            left -= n
            if n:
                scraps.append([month, line, mc, defect, n])
    register = [["Machine", "Line", "Commissioned", "PM compliance (%)", "PM overdue", "Ideal rate (parts per hour)"]]
    for k, (mc, line, i, ideal) in enumerate(machines):
        late = mc in K_OVERDUE
        register.append([mc, line, f"{2009 + (k * 5) % 13}-{1 + (k * 7) % 12:02d}-{1 + (k * 11) % 28:02d}",
                         round(u(38, 62) if late else u(84, 98)), "Yes" if late else "No", round(ideal)])
    plant = [["Week", "Planned time (hours)", "Run time (hours)", "Parts made", "Good parts", "OEE %"]]
    for week, (planned, run, made, good, ideal) in weekly.items():
        plant.append([week, planned, _r1(run), made, good, round(100 * good / ideal, 1)])
    good, ideal = sum(t[3] for t in weekly.values()), sum(t[4] for t in weekly.values())
    readme = [["Kaveri Auto Components, Hosur plant: data for the OEE review. FICTIONAL TEST DATA."], ["Sheets:"],
              ["Plant_Weekly: the plant's planned and run hours, parts made, good parts and OEE, by week"],
              ["Production: planned time, run time, parts made and parts scrapped, by week, machine and shift"],
              ["Downtime: stops and hours lost by month, machine and cause"],
              ["Shift_Losses: hours lost by month, line, shift and cause"],
              ["Scrap_Log: parts scrapped by month, machine and defect"],
              ["Machine_Register: each machine, its line, preventive maintenance (PM) compliance, and its ideal "
               "rate"],
              ["OEE = good parts / (planned time x ideal rate). Planned time is 45 hours a machine, a shift, a "
               "week."],
              ["Contribution: 14 rupees per good part (use it for the value at stake)."],
              ["Period: 26 weeks, 2026-W23 to 2026-W48. Three lines: Press, Machining, Assembly. Shifts A, B and C "
               "(night)."]]
    return {"key": "kaveri", "client": "Kaveri Auto Components", "file": "Kaveri_OEE_data",
            "area": "Manufacturing operations",
            "question": ("Our plant runs at about {oee:.0f}% OEE and misses its output plan. Find where the hours "
                         "and the parts are lost and how to reach 70% OEE within 9 months, without buying machines."
                         ).format(oee=100 * good / ideal),
            "sheets": [("README", readme), ("Plant_Weekly", plant), ("Production", prod), ("Downtime", down),
                       ("Shift_Losses", shifts), ("Scrap_Log", scraps), ("Machine_Register", register)],
            "notes": K_NOTES.format(oee=100 * good / ideal)}


K_NOTES = """Kickoff meeting: OEE review
Kaveri Auto Components, Hosur plant (fictional test client). Date: 4 December 2026. Venue: plant conference room.
Present: Suresh Iyer (Plant Head), Meenakshi Rajan (Head of Maintenance), Arvind Gowda (Production Manager), Fatima Khan (Quality Manager), Dinesh Shah (CFO), Asha Rao (consultant).

What the plant head wants
The plant has run at about {oee:.0f}% OEE for six months and misses its output plan. The owners want 70% within 9 months.
A clear answer before the review on 22 January 2027: where the hours and the parts are lost, what to fix first, what it is worth, and what it costs.
No new machines. Tooling, spares and small fixes are possible if they pay back within six months.

What we heard
Meenakshi: preventive maintenance has fallen behind on some machines since two fitters left; the same machines keep breaking down.
Arvind: press changeovers take well over an hour. Dies and tools are looked for after the line has stopped.
Arvind: the night shift (C) is often short of operators, and assembly waits for parts from machining.
Fatima: a few machining centres make most of the scrap, mainly burrs and dimensions out of tolerance.
Dinesh: every good part is worth about 14 rupees of contribution.
Downtime is written down every shift, but nobody adds it up by cause and machine. There is no MES; data sits in Excel.

Decisions
The consultant gets 26 weeks of production, downtime and scrap data and the machine register by 11 December.
A loss workshop on the shop floor with maintenance, production and quality on 18 December.

Actions
Send the data (Excel) - Arvind Gowda - 11 Dec 2026
Confirm the contribution per part for the value calculation (use 14 rupees if not confirmed) - CFO office - 11 Dec 2026
Loss workshop - Asha Rao - 18 Dec 2026
Review pack draft - Asha Rao - 14 Jan 2027
"""
