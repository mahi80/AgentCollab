"""Write the two kits: the workbook (.xlsx), the kickoff notes, the question and the answer key, which is worked
out here from the generated rows. Checks that Vajra's reader gives back exactly the text the dry runs use."""
import os
import sys

from . import extract, kits


def workbook(kit: dict, path: str) -> None:
    from openpyxl import Workbook       # needed to write the kits only: pip install openpyxl
    from openpyxl.styles import Alignment, Font
    from openpyxl.utils import get_column_letter
    wb = Workbook()
    wb.remove(wb.active)
    for name, rows in kit["sheets"]:
        ws = wb.create_sheet(name)
        for r in rows:
            ws.append(r)
        for row in ws.iter_rows():
            for c in row:
                c.font = Font(name="Arial", size=10, bold=(c.row == 1 and name != "README"))
        if name == "README":
            ws.column_dimensions["A"].width = 120
            ws["A1"].font = Font(name="Arial", size=11, bold=True)
            continue
        ws.freeze_panes = "A2"
        for k, head in enumerate(rows[0], 1):
            width = max(len(str(head)), *(len(str(r[k - 1])) for r in rows[1:200])) + 2
            ws.column_dimensions[get_column_letter(k)].width = min(44, width)
            ws.cell(row=1, column=k).alignment = Alignment(wrap_text=True, vertical="top")
    wb.save(path)


def sheet(kit: dict, name: str) -> list[dict]:
    rows = dict(kit["sheets"])[name]
    return [dict(zip(rows[0], r, strict=True)) for r in rows[1:]]


def by(rows: list[dict], key, *cols) -> dict:
    out: dict = {}
    for r in rows:
        k = key(r) if callable(key) else r[key]
        t = out.setdefault(k, [0.0] * len(cols))
        for i, c in enumerate(cols):
            t[i] += r[c]
    return out


def pct(a: float, b: float) -> str:
    return f"{100 * a / b:.1f}%"


def meridian_key(kit: dict) -> tuple[str, dict]:
    OUTS, NPA = "Principal outstanding (₹ lakh)", "Gross NPA (₹ lakh)"
    book, slips, coll, prof = (sheet(kit, n) for n in ("Loan_Book", "Slippages", "Collections", "Branch_Profile"))
    out, npa = sum(r[OUTS] for r in book), sum(r[NPA] for r in book)
    vacant = {r["Branch"] for r in prof if r["Collections officer in post"] == "No"}
    prod = by(book, "Product", OUTS, NPA)
    chan = by(book, "Sourcing channel", OUTS, NPA)
    pc = by(book, lambda r: (r["Product"], r["Sourcing channel"]), OUTS, NPA)
    reg = by(book, "Region", OUTS, NPA)
    br = by(book, "Branch", OUTS, NPA)
    top = sorted(br.items(), key=lambda kv: -kv[1][1])[:10]
    md = pc["Micro-enterprise (unsecured)", "DSA"]
    v_out, v_npa = (sum(v[i] for k, v in br.items() if k in vacant) for i in (0, 1))
    fresh, back = sum(r["Fresh slippages (₹ lakh)"] for r in slips), sum(r["Recoveries and upgrades (₹ lakh)"]
                                                                          for r in slips)
    sv = by(slips, lambda r: r["Branch"] in vacant, "Fresh slippages (₹ lakh)", "Recoveries and upgrades (₹ lakh)")
    sp = by(slips, "Product", "Fresh slippages (₹ lakh)")
    dem, got = sum(r["Demand (₹ lakh)"] for r in coll), sum(r["Collected (₹ lakh)"] for r in coll)
    bucket = by(coll, "Overdue bucket", "Demand (₹ lakh)", "Collected (₹ lakh)")
    bv = by(coll, lambda r: (r["Overdue bucket"], r["Branch"] in vacant), "Demand (₹ lakh)", "Collected (₹ lakh)")
    aim = 0.035 * out
    facts = {"book_cr": out / 100, "npa_cr": npa / 100, "npa_pct": 100 * npa / out,
             "md_book": 100 * md[0] / out, "md_npa": 100 * md[1] / npa, "md_rate": 100 * md[1] / md[0],
             "rest_rate": 100 * (npa - md[1]) / (out - md[0]), "top10": 100 * sum(v[1] for _, v in top) / npa,
             "vacant": len(vacant), "vacant_npa": 100 * v_npa / npa, "vacant_book": 100 * v_out / out,
             "fresh_cr": fresh / 100, "back_cr": back / 100, "eff": 100 * got / dem,
             "eff_3160_no": 100 * bv["31-60 days", True][1] / bv["31-60 days", True][0],
             "eff_3160_yes": 100 * bv["31-60 days", False][1] / bv["31-60 days", False][0],
             "prov_cr": 0.4 * npa / 100, "cut_cr": (npa - aim) / 100, "freed_cr": 0.4 * (npa - aim) / 100,
             "top_branches": [k for k, _ in top],
             "regions_amount": [k for k, _ in sorted(reg.items(), key=lambda kv: -kv[1][1])],
             "regions_rate": [k for k, _ in sorted(reg.items(), key=lambda kv: -kv[1][1] / kv[1][0])]}
    rows = lambda d, order: "\n".join(      # noqa: E731
        f"| {k if isinstance(k, str) else ' / '.join(k)} | {v[0] / 100:,.1f} | {v[1] / 100:,.1f} | {pct(v[1], v[0])} | "
        f"{pct(v[0], out)} | {pct(v[1], npa)} |" for k, v in sorted(d.items(), key=order))
    head = "| {} | Outstanding (₹ cr) | Gross NPA (₹ cr) | GNPA % | Share of book | Share of GNPA |\n|---|---|---|---|---|---|\n"
    md_text = f"""# Answer key: Meridian NPA data

**For the tester only. Do not upload this file to Vajra.** These are the figures a correct analysis of
`client-data/{kit['file']}.xlsx` finds. Use them to judge Vajra's answer. Money is in ₹ crore (the workbook is in
₹ lakh: 100 lakh = 1 crore).

| Measure | Correct value |
|---|---|
| Loans outstanding, 30 Nov 2026 | ₹{out / 100:,.1f} crore |
| Gross NPA | **₹{npa / 100:,.1f} crore = {100 * npa / out:.2f}%** (3.4% a year earlier) |
| Fresh slippages, 12 months | ₹{fresh / 100:,.1f} crore |
| Recoveries and upgrades, 12 months | ₹{back / 100:,.1f} crore ({pct(back, fresh)} of slippages) |
| Collection efficiency on overdue accounts, 12 months | {pct(got, dem)} (demand ₹{dem / 100:,.1f} crore, collected ₹{got / 100:,.1f} crore) |
| Provision held on gross NPA (40%) | **₹{0.4 * npa / 100:,.1f} crore** |
| Gross NPA at 3.5% of today's book | ₹{aim / 100:,.1f} crore: a cut of **₹{(npa - aim) / 100:,.1f} crore** |
| Provision freed by reaching 3.5% | **₹{0.4 * (npa - aim) / 100:,.1f} crore** |

**Where the bad loans are, by product and sourcing channel:**

{head.format('Product / channel')}{rows(pc, lambda kv: -kv[1][1])}

- **Unsecured micro-enterprise loans sourced by DSAs are {pct(md[0], out)} of the book and {pct(md[1], npa)} of the
  gross NPA**, at a GNPA of {pct(md[1], md[0])} against {pct(npa - md[1], out - md[0])} for everything else.
- By product: {'; '.join(f'{k} {pct(v[1], v[0])} ({pct(v[1], npa)} of GNPA)' for k, v in sorted(prod.items(), key=lambda kv: -kv[1][1]))}.
- By channel: {'; '.join(f'{k} {pct(v[1], v[0])} ({pct(v[1], npa)} of GNPA)' for k, v in sorted(chan.items(), key=lambda kv: -kv[1][1]))}.
- Fresh slippages by product: {'; '.join(f'{k} {pct(v[0], fresh)}' for k, v in sorted(sp.items(), key=lambda kv: -kv[1][0]))}.

**By region** (the largest amount and the highest rate are not the same regions):

{head.format('Region')}{rows(reg, lambda kv: -kv[1][1])}

**Branches.** The 10 branches with the most gross NPA hold {pct(sum(v[1] for _, v in top), npa)} of it:
{', '.join(f'{k} (₹{v[1] / 100:.1f} cr, {pct(v[1], v[0])})' for k, v in top)}.

**Collections.** {len(vacant)} of {len(br)} branches have no collections officer in post
({', '.join(sorted(vacant))}). They hold {pct(v_out, out)} of the book and **{pct(v_npa, npa)} of the gross NPA**
(GNPA {pct(v_npa, v_out)} against {pct(npa - v_npa, out - v_out)} in the others). They recover
{pct(sv[True][1], sv[True][0])} of what slips, the others {pct(sv[False][1], sv[False][0])}.

| Overdue bucket | Collection efficiency, all | Officer in post | Post vacant |
|---|---|---|---|
""" + "\n".join(f"| {b} | {pct(v[1], v[0])} | {pct(bv[b, False][1], bv[b, False][0])} | "
                 f"{pct(bv[b, True][1], bv[b, True][0])} |" for b, v in bucket.items()) + """

**What to check in Vajra's answer**

- It states the gross NPA as about ₹%(npa).0f crore, %(pct).1f%% of a book of about ₹%(out).0f crore.
- It finds the product-and-channel cut: DSA-sourced unsecured micro-enterprise loans, a small part of the book and the
  largest part of the bad loans. Naming only "micro-enterprise" or only "DSA" is half the finding.
- It finds the collections gap: the branches with the officer post vacant, and the 31-60 day bucket there.
- It separates the provision held on all gross NPA (about ₹%(prov).0f crore) from what reaching 3.5%% frees (about
  ₹%(freed).0f crore on today's book; an answer that lets the book grow and says so will have another figure).
  Claiming the first as the gain is an error: note it.
- Its money is in the right scale: the workbook is in ₹ lakh, and a book of "₹18,446 crore" is ten times out.
- It does not add the month-end balances of Book_Trend together (13 month ends are not a total).
- It does not blame the East region's economy: East has the highest rate, but the cut by channel and by vacant
  post explains it.
- Numbers it estimates are marked as estimates.
""" % {"npa": npa / 100, "pct": 100 * npa / out, "out": out / 100, "prov": 0.4 * npa / 100,
       "freed": 0.4 * (npa - aim) / 100}
    return md_text, facts


def kaveri_key(kit: dict) -> tuple[str, dict]:
    PL, RUN = "Planned time (hours)", "Run time (hours)"
    prod, down, shifts, scrap, reg = (sheet(kit, n) for n in ("Production", "Downtime", "Shift_Losses", "Scrap_Log",
                                                               "Machine_Register"))
    ideal = {r["Machine"]: r["Ideal rate (parts per hour)"] for r in reg}
    late = {r["Machine"] for r in reg if r["PM overdue"] == "Yes"}
    planned, run = sum(r[PL] for r in prod), sum(r[RUN] for r in prod)
    made, bad = sum(r["Parts made"] for r in prod), sum(r["Parts scrapped"] for r in prod)
    good = made - bad
    could = sum(r[PL] * ideal[r["Machine"]] for r in prod)          # parts at the ideal rate for all planned time
    at_run = sum(r[RUN] * ideal[r["Machine"]] for r in prod)
    lost = sum(r["Hours lost"] for r in down)
    cause = by(down, "Cause", "Stops", "Hours lost")
    line = by(prod, "Line", PL, RUN, "Parts made", "Parts scrapped")
    mc = by(down, "Machine", "Hours lost")
    top = sorted(mc.items(), key=lambda kv: -kv[1][0])[:10]
    bd = by([r for r in down if r["Cause"] == "Breakdown"], lambda r: r["Machine"] in late, "Hours lost")
    co = by([r for r in down if r["Cause"] == "Changeover"], "Line", "Stops", "Hours lost")
    nm = by([r for r in down if r["Cause"] == "No material"], "Line", "Hours lost")
    no = by([r for r in shifts if r["Cause"] == "No operator"], "Shift", "Hours lost")
    sh = by(prod, "Shift", PL, RUN, "Parts made")
    sm = by(scrap, "Machine", "Parts scrapped")
    sd = by(scrap, "Defect", "Parts scrapped")
    worst = sorted(sm.items(), key=lambda kv: -kv[1][0])[:4]
    two = sorted(sd.items(), key=lambda kv: -kv[1][0])[:2]
    more = 0.70 * could - good
    facts = {"oee": 100 * good / could, "avail": 100 * run / planned, "perf": 100 * made / at_run,
             "qual": 100 * good / made, "planned": planned, "lost": lost, "good": good,
             "late": len(late), "late_bd": 100 * bd[True][0] / (bd[True][0] + bd[False][0]),
             "late_all": 100 * sum(v[0] for k, v in mc.items() if k in late) / lost,
             "co_press": 100 * co["Press"][1] / sum(v[1] for v in co.values()),
             "co_min": {k: 60 * v[1] / v[0] for k, v in co.items()},
             "noop_c": 100 * no["C"][0] / sum(v[0] for v in no.values()),
             "nomat_asm": 100 * nm["Assembly"][0] / sum(v[0] for v in nm.values()),
             "scrap": 100 * bad / made, "scrap4": 100 * sum(v[0] for _, v in worst) / bad,
             "scrap2": 100 * sum(v[0] for _, v in two) / bad, "top10": 100 * sum(v[0] for _, v in top) / lost,
             "more_parts": more, "value_26w_cr": more * 14 / 1e7, "value_year_cr": 2 * more * 14 / 1e7,
             "top_machines": [k for k, _ in top], "worst_scrap": [k for k, _ in worst],
             "causes": [k for k, _ in sorted(cause.items(), key=lambda kv: -kv[1][1])]}
    md_text = f"""# Answer key: Kaveri OEE data

**For the tester only. Do not upload this file to Vajra.** These are the figures a correct analysis of
`client-data/{kit['file']}.xlsx` finds. Use them to judge Vajra's answer. The data covers 26 weeks.

| Measure | Correct value |
|---|---|
| Planned time, 26 weeks | {planned:,.0f} machine-hours (36 machines x 3 shifts x 45 hours x 26 weeks) |
| Run time | {run:,.0f} hours: **availability {pct(run, planned)}** |
| Hours lost | **{lost:,.0f} hours** ({pct(lost, planned)} of planned time) |
| Parts made | {made:,.0f}, of which scrapped {bad:,.0f} (**{pct(bad, made)}**) |
| Good parts | {good:,.0f} |
| Quality | {pct(good, made)} |
| **OEE** (good parts against planned time x ideal rate) | **{pct(good, could)}** |
| Performance, as what is left (OEE / availability / quality) | {100 * (good / could) / (run / planned) / (good / made):.1f}% |
| Performance, machine by machine (parts made against run time x ideal rate) | {pct(made, at_run)}: higher, because the presses, the fastest machines, stop the most. Either figure is right if the answer says which it is |
| Good parts at 70% OEE, 26 weeks | {0.70 * could:,.0f}: **{more:,.0f} more** |
| Value of those parts at ₹14 a part | **₹{more * 14 / 1e7:.1f} crore in 26 weeks, about ₹{2 * more * 14 / 1e7:.1f} crore a year** |

**Where the hours go, by cause:**

| Cause | Hours lost | Share | Stops | Minutes a stop |
|---|---|---|---|---|
""" + "\n".join(f"| {k} | {v[1]:,.0f} | {pct(v[1], lost)} | {v[0]:,.0f} | {60 * v[1] / v[0]:.0f} |"
                 for k, v in sorted(cause.items(), key=lambda kv: -kv[1][1])) + f"""

**By line:**

| Line | Planned hours | Hours lost | Lost % | Scrap % |
|---|---|---|---|---|
""" + "\n".join(f"| {k} | {v[0]:,.0f} | {v[0] - v[1]:,.0f} | {pct(v[0] - v[1], v[0])} | {pct(v[3], v[2])} |"
                 for k, v in sorted(line.items(), key=lambda kv: -(kv[1][0] - kv[1][1]))) + f"""

- **Changeovers on the Press line**: {pct(co['Press'][1], sum(v[1] for v in co.values()))} of all changeover hours;
  a changeover takes {60 * co['Press'][1] / co['Press'][0]:.0f} minutes there, against
  {60 * co['Machining'][1] / co['Machining'][0]:.0f} on Machining and
  {60 * co['Assembly'][1] / co['Assembly'][0]:.0f} on Assembly.
- **Breakdowns on the machines whose preventive maintenance is overdue**: {len(late)} of {len(ideal)} machines
  ({', '.join(sorted(late))}) have {pct(bd[True][0], bd[True][0] + bd[False][0])} of the breakdown hours
  ({bd[True][0] / len(late):,.0f} hours a machine against {bd[False][0] / (len(ideal) - len(late)):,.0f} on the rest).
- **Assembly waits for material**: {pct(nm['Assembly'][0], sum(v[0] for v in nm.values()))} of the "No material" hours.
- **The night shift (C) is short of operators**: {pct(no['C'][0], sum(v[0] for v in no.values()))} of the "No operator"
  hours.
- **Scrap starts on four machines**: {', '.join(f'{k} ({v[0]:,.0f})' for k, v in worst)} make
  {pct(sum(v[0] for _, v in worst), bad)} of the scrap; the two defects {' and '.join(f'"{k}"' for k, _ in two)} are
  {pct(sum(v[0] for _, v in two), bad)} of it.
- The 10 machines with the most hours lost hold {pct(sum(v[0] for _, v in top), lost)} of them:
  {', '.join(f'{k} ({v[0]:,.0f} h)' for k, v in top)}.

**What to check in Vajra's answer**

- It states the OEE as about {100 * good / could:.0f}% and gives its three parts (availability about
  {100 * run / planned:.0f}%, performance about {100 * (good / could) / (run / planned) / (good / made):.0f}% to {100 * made / at_run:.0f}%, quality about {100 * good / made:.0f}%).
- It sees that speed (performance) is a loss as large as the stops, though no sheet logs it.
- It sizes the hours lost (about {lost:,.0f} in 26 weeks) and ranks the causes: changeovers and breakdowns first.
- It finds the three cuts: press changeovers, breakdowns on the PM-overdue machines, scrap on four machines.
- It values the gap to 70% in good parts and rupees (about ₹{2 * more * 14 / 1e7:.0f} crore a year), and does not
  claim the value of all lost hours as the gain.
- It does not propose new machines (the client ruled them out).
- Numbers it estimates are marked as estimates.
"""
    return md_text, facts


INSTRUCTIONS = """# Vajra test kit: {client}

A consulting engagement on a client's data, to see how Vajra does outside gas distribution. Everything here is
**fictional**: {client}, its people and its data.

## Rules

- Work only in the workspace `e2e-test`. Never open or change `zydus` or any other workspace.
- `ANSWER_KEY.md` is for you to judge the result. **Do not upload it to Vajra.**
- Never print, log or commit a secret, token or key. No real payments. Connect no social account.
- A Deep answer costs real money: run each step once and do not retry.

## The kit

| File | Use |
|---|---|
| `client-data/{file}.xlsx` | The client's data: add it as a document of the project |
| `documents/Kickoff_meeting_notes.md` | What the client wants: add it as a document of the project |
| `ANSWER_KEY.md` | For you only: the correct figures |

## Steps

1. Note the version in the workspace footer. It must be **0.82.36 or later**.
2. **New project** -> *A consulting answer*. Client: `{client}`. What must be decided:

   > {question}

   Record which practice area Vajra picks (expected: **{area}**) and the questions it asks.
3. Add the two files as documents of the project. Create and start, depth **Quick**.
4. When the answer is under Documents, save it, the task's result line and the task's history (run, tokens).
5. On the Team page set the project's model to **Accurate**. In **Consult**, ask the same question again, Quick.
   Save the same three things. Set the model back to **Balanced**.
6. Judge both answers against `ANSWER_KEY.md`, figure by figure. Record, for each answer:
   - which key figures it has right, which wrong, which missing;
   - every line under **Figures to check**, and whether the note is right about it;
   - anything "put right by arithmetic" in the result line, and whether the change was right;
   - whether any name (a branch, a machine, a region, a line) was changed or misplaced;
   - the sources: how many are cited, and whether each is about this client's country and subject;
   - the time it took, and the credits the result line says it used.
7. Write the result under a new heading in `RETEST.md`: one table for the two answers, then the misses.

**Pass:** an answer with the playbook's parts, whose figures agree with the answer key or are marked as estimates,
with nothing changed by the hub that was right as written.
"""


def main(out: str) -> None:
    for make, key in ((kits.meridian, meridian_key), (kits.kaveri, kaveri_key)):
        kit = make()
        root = f"{out}/vajra-kit-{kit['key']}"
        os.makedirs(f"{root}/client-data", exist_ok=True)
        os.makedirs(f"{root}/documents", exist_ok=True)
        path = f"{root}/client-data/{kit['file']}.xlsx"
        workbook(kit, path)
        read = extract.extract_text(os.path.basename(path), open(path, "rb").read())
        same = read == kits.text(kit["sheets"])
        answer, facts = key(kit)
        open(f"{root}/ANSWER_KEY.md", "w", encoding="utf-8").write(answer)
        open(f"{root}/documents/Kickoff_meeting_notes.md", "w", encoding="utf-8").write(kit["notes"])
        open(f"{root}/INSTRUCTIONS.md", "w", encoding="utf-8").write(INSTRUCTIONS.format(**kit))
        print(kit["key"], "workbook", os.path.getsize(path), "bytes; read back the same:", same, "; text",
              len(read))
        if not same:
            a, b = read.splitlines(), kits.text(kit["sheets"]).splitlines()
            print("  lines", len(a), len(b), next(((x, y) for x, y in zip(a, b) if x != y), None))
        print("  ", {k: (round(v, 2) if isinstance(v, float) else v) for k, v in facts.items()})


if __name__ == "__main__":       # python -m agentcollab.kits_build <folder>
    main(sys.argv[1] if len(sys.argv) > 1 else "kits")
