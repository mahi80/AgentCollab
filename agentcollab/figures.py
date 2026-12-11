"""Figures checked by arithmetic: what a model wrote about money and about groups, against what the client's own
data comes to.

A model that multiplies million SCM by rupees per SCM lands a factor of ten out as often as not, repeats the slip
in its headings, and names "the worst zones" from the rows it happened to see. None of that is a matter of
judgement: the sums of every row are known (extract.table_summary), the price is the client's, and a document's
own working either holds or does not. So it is checked here, put right where arithmetic alone can do it, and said
where it cannot. A check that fires on a line that is right is not harmless: a model asked to correct it will
change it. Each check here says what it takes for a line to be a claim at all.
"""
from __future__ import annotations

import math
import re

from .extract import BIG

_NUM = r"(\d[\d,]*(?:\.\d+)?)"
_NUM_ONLY = re.compile(r"\d[\d,]*(?:\.\d+)?")
_VOL = re.compile(_NUM + r"\s*(MMSCMD?|million\s+SCM|M\s?SCM|mn\s+SCM|lakh\s+SCM|crore\s+SCM)\b", re.I)
_CUR = r"(?:₹|\b(?:Rs\.?|INR))"       # "Rs" as a word: not the end of "customers"
_RS = re.compile(_CUR + r"\s*" + _NUM + r"\s*(crore|cr\b|lakh|million|mn\b|billion|bn\b)", re.I)
# a price of gas as a client writes it: "₹28/SCM", "Rs. 28 per SCM", "28.0 rupees per SCM"
_PRICE = re.compile(r"(?:" + _CUR + r"\s*" + _NUM + r"|" + _NUM + r"\s*(?:rupees?|Rs\.?|INR))\s*(?:/|per\s+|a\s+)"
                    r"\s*SCM\b", re.I)
SCALE = {"mmscm": 1e6, "mmscmd": 1e6, "million scm": 1e6, "m scm": 1e6, "mscm": 1e6, "mn scm": 1e6,
         "lakh scm": 1e5, "crore scm": 1e7, "scm": 1.0, "crore": 1e7, "cr": 1e7, "lakh": 1e5, "million": 1e6,
         "mn": 1e6, "billion": 1e9, "bn": 1e9, "": 1.0}
# a table's columns, by what their headers say they hold
_VOL_HEAD = re.compile(r"\b(MMSCMD?|million\s+SCM|M\s?SCM|mn\s+SCM|lakh\s+SCM|crore\s+SCM|SCM)\b", re.I)
_RS_HEAD = re.compile(r"(?:₹|\b(?:Rs\.?|INR|rupees?))\s*\(?\s*(crore|cr|lakh|million|mn|billion|bn)?\b", re.I)
_PER = re.compile(r"\s*(?:/|\bper\b)\s*\(?\s*(?:MM)?SCM", re.I)
_TIMES = re.compile(r"(?:×|\*|(?<=\s)x)\s*$")
_ROW = re.compile(r"^\s*\|")
_RULE = re.compile(r"^\s*\|[\s:|-]+\|?\s*$")
_HEADING = re.compile(r"^\s*#{1,6}\s")
# money that is not the worth of the gas beside it: what a remedy costs
_SPENT = re.compile(r"\b(capex|opex|invest\w*|budget\w*|outlay|spend\w*|fees?)\b", re.I)


# A name written with another hyphen than the data's ("DRS‑115", non-breaking, as one model writes every station) is
# the same name. One character for one, so a place in the line stays where it was
_HYPHENS = {0x2010: "-", 0x2011: "-", 0x2212: "-"}


def _n(x: str) -> float:
    return float(x.replace(",", ""))


def _amount(x: float) -> str:
    """A number as a document writes it: two decimals at most, none it does not need."""
    return f"{x:,.0f}" if abs(x) >= 1000 else f"{x:,.2f}".rstrip("0").rstrip(".")


def _rupees(x: float) -> str:
    return f"₹{x / 1e7:,.2f} crore" if abs(x) >= 1e7 else f"₹{x / 1e5:,.2f} lakh" if abs(x) >= 1e5 else f"₹{x:,.0f}"


def prices_in(text: str) -> set[float]:
    """The prices per SCM a text states."""
    return {_n(a or b) for a, b in _PRICE.findall(text or "")} - {0.0}


def _near(x: float, y: float, by: float) -> bool:
    return bool(y) and abs(x / y - 1) <= by


def _tied(line: str, a: tuple[int, int], b: tuple[int, int]) -> bool:
    """Do a volume and a value stand together on a line, as a figure and its worth do: a few words between them
    at most (the price it is worked out at does not count), and no other sentence or sum of money."""
    lo, hi = sorted((a, b))
    gap = re.sub(r"[×x*]\s*(?:₹|Rs\.?|INR)\s*[\d.,]+(?:\s*(?:/|per)\s*SCM)?", "", line[lo[1]:hi[0]])
    return len(gap) <= 40 and not re.search(r"[.;]\s|₹|\bRs\b|\bINR\b", gap)


# A consulting answer has paragraphs and table cells with several volumes and several sums of money in them: what a
# remedy recovers, what it costs, how long it takes ("3.2 MMSCM, ₹1.2 cr, 2 mo"). Every one of those sums is within
# 15% of some volume on the line × the price × a power of ten about one time in eight, and was then taken for that
# volume's worth, slipped. The answer to #262 had ten such, all of them right as written: a cost of ₹1.2 crore
# "should be ₹13.13 crore", the title's ₹24.9 crore was "wrong" by way of a threshold ("≥1 MMSCM") and a cost of
# ₹25 crore, and the model asked to correct them wrote three costs over with the worth of the gas beside them. So
# a sum of money is checked against a volume only where the document says it is that volume's worth.
_WORKING = r"(?:[×x*@]|\bat)\s*(?:₹|Rs\.?|INR)\s*[\d.,]+(?:\s*(?:/|per|a)\s*SCM)?"       # the price it is worked out at
_ABOUT = r"\s*(?:about|around|roughly|some|nearly|almost|approximately|approx\.?|~|≈)?\s*"
_MONEY = re.compile(r"₹|\bRs\b|\bINR\b")
# what joins a volume to its worth, at the end of what stands between them. Plainly: "9.2 MMSCM = ₹25.8 crore",
# "6.5 MMSCM, worth ₹18.2 crore", and brackets where either is said by the year ("9 MMSCM/year (₹25 crore)")
_IS_WORTH = re.compile(r"(?:=|≈|\(|\b(?:worth|equals?|valued at|equivalent to|i\.e\.,?))" + _ABOUT + r"$", re.I)
# and by words that often say so, and sometimes say another thing ("recovering 2.3 MMSCM is ₹1 crore cheaper"):
# "15.28 MMSCM lost a year, which is ₹42.78 crore", "8.9 MMSCM, saving ₹24.9 crore", "8.9 MMSCM (₹24.9 crore)".
# Said when ten times out to the digit, never changed
_MAY_BE_WORTH = re.compile(r"(?:→|\b(?:is|are|or|saving|savings? of|saves?|recover(?:s|ing)?|los(?:es|ing)|a loss of"
                           r"|amount(?:s|ing) to|comes? to|translat(?:es|ing) (?:to|into)|meaning"
                           r"|cost(?:s|ing) (?:the company|the utility|the client|it|them|us)))" + _ABOUT + r"$", re.I)
# a comma, a dash or a colon says it plainly where the money is said by the year, as a volume lost in a year is
# ("15.3 MMSCM lost, ₹42.8 crore a year"), and may say it otherwise ("20 DRS (4.69 MMSCM, ₹13.14 crore)"). Not
# where the list goes on after the sum: "3.2 MMSCM, ₹1.2 cr, 2 mo" is what a remedy recovers, costs and takes
_BY_COMMA = re.compile(r"[,:–—-]" + _ABOUT + r"$")
_LIST_ON = re.compile(r"(?:\s*(?:/\s*(?:year|yr)|a year|per year))?\s*,\s*(?:\d|payback|over\b|in \d|within\b)", re.I)
_A_YEAR = re.compile(r"\s*(?:/\s*(?:year|yr|annum)|a year|per year|per annum|p\.a\.|annually|every year|each year)",
                     re.I)
# the worth first, then the volume it is the worth of: "₹24.9 crore (8.91 MMSCM)", "₹24.9 crore a year from 8.91"
_OF_VOLUME = re.compile(r"(?:\(|=|≈|\b(?:from|or|is|being|i\.e\.,?|for the))\s*(?:about|around|roughly|some|the|~|≈)?"
                        r"\s*$", re.I)
_BR = re.compile(r"<br\s*/?>", re.I)
# what something costs, said between a volume and a sum ("recovers 2.3 MMSCM; the cost is ₹0.65 crore"). "Which
# costs the company ₹42 crore a year" is the worth of a loss, and is not meant
_A_COST = re.compile(r"\b(?:costs?|capex|opex|invest\w*|budget\w*|outlay|spend\w*|fees?|price[sd]?|payback|tender\w*"
                     r"|contract\w*|funding)\b", re.I)
_COSTS_US = re.compile(r"\bcost(?:s|ing)? (?:the company|the utility|the client|it|them|us)\b", re.I)
# money said to be what something costs, by the word after it ("₹1.2 crore capex", "₹18.5 crore a year of opex")
_SPENT_AFTER = re.compile(r"(?:\s*(?:/\s*(?:year|yr)|a year|per year|annually))?\s*(?:of\s+|in\s+)?(?:capex|opex|cost\b"
                          r"|invest\w*|budget\w*|outlay|spend\w*)", re.I)
# or by the word before it, where the volume follows in brackets ("costs ₹0.9 crore (3.2 MMSCM recovered)"), unless
# it is said by the year, as what a loss costs is ("costs ₹42.8 crore a year (15.28 MMSCM)")
_COST_BEFORE = re.compile(r"\b(?:costs?|costing|priced at|price of|(?<!accounts )(?<!accounting )for)" + _ABOUT + r"$",
                          re.I)
# a table's column that holds what its volumes are worth, by its header, and one that holds what remedies cost
_WORTH_HEAD = re.compile(r"₹|\b(?:Rs|INR|rupees?|crore|value|worth|loss|lost|losses|saving|savings|saved|recover\w*"
                         r"|revenue|stake|benefit|gain|upside|impact)\b", re.I)
_COST_HEAD = re.compile(r"\b(?:costs?|capex|opex|invest\w*|budget\w*|outlay|spend\w*|effort|price|fees?|funding"
                        r"|expens\w*|expenditure|tender|contract)\b", re.I)
# where one thought ends: a sentence, a table's cell, a line of a cell
_PIECE = re.compile(r"(?<!\bRs)(?<!\bNo)(?<!\bvs)(?<!\bapprox)(?<!\bi\.e)(?<!\be\.g)(?<!\best)[.;!?]\s+|\||<br\s*/?>",
                    re.I)


def _span(line: str, at: int) -> tuple[int, int]:
    """Where the sentence, table cell or line of a cell that a place in a line lies in begins and ends."""
    start, end = 0, len(line)
    for m in _PIECE.finditer(line):
        if m.end() <= at:
            start = m.end()
        elif m.start() >= at:
            end = m.start()
            break
    return start, end


def _piece(line: str, at: int) -> str:
    """The sentence, table cell or line of a cell that a place in a line lies in."""
    start, end = _span(line, at)
    return line[start:end]


def _worth_of(line: str, vol: tuple[int, int], rs: tuple[int, int], cells=(), heads=()) -> int:
    """Does the document say that a sum of money is what a volume is worth? 2: plainly; 1: by words that often
    say so; 0: no. In running text: the two joined by such words, with no other volume or sum between them, and
    nothing about a cost. In a table's row (`cells`, with the header's names in `heads`): the same, within one
    cell; or the sum alone in the cell after the volume's, under a header that says the column holds a value and
    not a cost. In a diagram's box: the sum on the line under the volume."""
    if cells:
        a, b = (next((j for j, (lo, hi) in enumerate(cells) if lo <= at[0] < hi), None) for at in (vol, rs))
        if a is None or b is None:
            return 0
        if a != b:
            head = heads[b] if b < len(heads) else ""
            return 2 * (b == a + 1 and len(_VOL.findall(line[slice(*cells[a])])) == 1
                        and len(_RS.findall(line[slice(*cells[b])])) == 1
                        and bool(_WORTH_HEAD.search(head)) and not _COST_HEAD.search(head))
    elif "|" in line[min(vol[1], rs[1]):max(vol[0], rs[0])]:
        return 0
    if vol[1] <= rs[0]:
        between = line[vol[1]:rs[0]]
        if _BR.fullmatch(between.strip()):
            return 0 if cells else 2        # in a cell, a line break parts the items of a list
        gap = re.sub(_WORKING, "", between)
        if len(gap) > 60 or _MONEY.search(gap) or _VOL.search(gap) or _BR.search(gap) \
                or _A_COST.search(_COSTS_US.sub(" ", gap)):
            return 0
        on = bool(_LIST_ON.match(line, rs[1]))      # more of a list after the sum: brackets or a comma join nothing
        by_year = bool(_A_YEAR.match(line, rs[1]))
        if j := _IS_WORTH.search(gap):
            if not j.group(0).lstrip().startswith("("):
                return 2
            # brackets hold a volume's worth, and now and then what recovering it costs ("3.2 MMSCM (₹0.9 crore)")
            return 0 if on else 2 if by_year or _A_YEAR.match(line, vol[1]) else 1
        if _BY_COMMA.search(gap):
            return 0 if on else 2 if by_year else 1
        return int(bool(_MAY_BE_WORTH.search(gap)))
    by_year = _A_YEAR.match(line, rs[1])
    if _COST_BEFORE.search(line[max(0, rs[0] - 24):rs[0]]) and not by_year:
        return 0
    gap = line[by_year.end() if by_year else rs[1]:vol[0]]
    if len(gap) > 30 or _MONEY.search(gap) or _BR.search(gap) or not _OF_VOLUME.search(gap):
        return 0
    return 2 if by_year else 1          # "₹0.9 crore (3.2 MMSCM)" is as often a cost and what it recovers


def _tables(lines: list[str]) -> list[tuple[int, list[int]]]:
    """The Markdown tables in a text: (the header's line, its rows' lines)."""
    out, i = [], 0
    while i < len(lines):
        if _ROW.match(lines[i]) and not _RULE.match(lines[i]):
            j = i + 1
            while j < len(lines) and _ROW.match(lines[j]):
                j += 1
            rows = [k for k in range(i + 1, j) if not _RULE.match(lines[k])]
            if rows:
                out.append((i, rows))
            i = j
        else:
            i += 1
    return out


def _cells(line: str) -> list[tuple[int, int]]:
    """Where each cell of a table's row lies in its line."""
    bars = [m.start() for m in re.finditer(r"\|", line)]
    return [(a + 1, b) for a, b in zip(bars, bars[1:], strict=False)]


def _figure(line: str, span: tuple[int, int]) -> tuple[float, int, int] | None:
    """A cell's one number, and where it lies: None when the cell holds words, a range or nothing."""
    cell = line[span[0]:span[1]]
    found = list(re.finditer(r"\d[\d,]*(?:\.\d+)?", cell))
    if len(found) != 1 or re.search(r"[A-Za-z%]", re.sub(r"Rs\.?|INR", "", cell)):
        return None
    m = found[0]
    return _n(m.group(0)), span[0] + m.start(), span[0] + m.end()


def money(text: str, prices: set[float], anchors: tuple = (), aim: dict | None = None) -> list[dict]:
    """Rupee figures that arithmetic says are wrong. Each: {"line", "at": (from, to) in the line, "old", "new":
    the figure put right, or None where arithmetic alone cannot tell, "msg"}.

    Checked: a value beside the volume it is the worth of (volume × price, where a model slips a factor of ten);
    a table whose value column is ten times its volume column at the price; the same wrong figure repeated on a
    line with no working; a heading's figure ten times one the document works out elsewhere (`anchors`: what
    the client's own totals are worth, as (rupees, how it is worked out)); and what a line says reaching the
    question's target saves (`aim`, from `worth`) where it is neither what that recovers nor what stays lost."""
    if not prices:
        return []
    lines = text.splitlines()
    out: list[dict] = []
    good: list[tuple[float, str]] = list(anchors)       # values that hold, with their working
    bad: list[tuple[float, float, str, bool]] = []      # (as written, as it should be, its working, certain)
    loose: list[tuple[int, re.Match]] = []              # values with no working beside them
    # a table's rows, each with the names its header gives the columns
    in_table = {k: [lines[head][a:b].strip(" *") for a, b in _cells(lines[head])]
                for head, rows in _tables(lines) for k in rows}
    known: list[float] = []         # what a table's rows come to, where the table's arithmetic holds
    tenfold: set[int] = set()       # the tables (by their header's line) whose values are all ten times out
    for i, line in enumerate(lines):
        vols = [(m.group(0), _n(m.group(1)) * SCALE[" ".join(m.group(2).lower().split())], m.span())
                for m in _VOL.finditer(line)]
        cells = _cells(line) if i in in_table else ()
        for m in _RS.finditer(line):
            unit = m.group(2).lower().rstrip(".")
            said = _n(m.group(1)) * SCALE[unit]
            if not said or _SPENT.search(line[max(0, m.start() - 30):m.start()]) or _SPENT_AFTER.match(line, m.end()) \
                    or _PER.match(line[m.end():m.end() + 14]) or _TIMES.search(line[max(0, m.start() - 4):m.start()]):
                continue    # what a remedy costs is not the worth of the gas beside it; nor is what a unit of
                # it is worth ("₹2.8 crore/MMSCM", "8.91 MMSCM × ₹2.8 crore = ₹24.95 crore")
            # the volumes the document says this sum is the worth of: no other volume on the line is its business
            fits = [(v, scm, p, at, how) for v, scm, at in vols
                    if (how := _worth_of(line, at, m.span(), cells, in_table.get(i, ()))) for p in prices if scm * p]
            ok = [(v, scm, p) for v, scm, p, *_ in fits if 0.85 <= said / (scm * p) <= 1.15]
            if ok:
                v, scm, p = ok[0]
                good.append((scm * p, f"{v} × ₹{p:g} per SCM"))
                continue
            # a power of ten out: of what it is plainly said to be, within what rounding the volume gives; of
            # what it may be the worth of, to the digit only (a cost is as near as that one time in fifty)
            off = [(v, scm, p, k, at, how) for v, scm, p, at, how in fits for k in (0.1, 10, 0.01, 100)
                   if _near(said, scm * p * k, 0.15 if how == 2 else 0.025)]
            if not off:
                if i not in in_table:
                    loose.append((i, m))
                continue
            v, scm, p, k, at, how = off[0]
            # certain when it is a power of ten out to the digit, one volume explains it, the document says
            # plainly that the sum is its worth, and the two stand together as a figure and its worth do ("9
            # MMSCM/year (₹250 Cr)"), not in two halves of a sentence
            sure = (how == 2 and _near(said, scm * p * k, 0.025) and _tied(line, at, m.span())
                    and all(_near(s2 * p2, scm * p, 0.01) for _, s2, p2, *_ in off))
            why = f"{v} × ₹{p:g} per SCM"
            bad.append((said, scm * p, why, sure))
            out.append({"line": i, "at": m.span(1), "old": m.group(0),
                        "new": _amount(scm * p / SCALE[unit]) if sure else None,
                        "msg": f"{why} = ₹{scm * p / 1e7:,.2f} crore, but the line says {m.group(0)}: "
                               f"\"{line.strip()[:160]}\""})
    for head, rows in _tables(lines):
        spans = _cells(lines[head])
        names = [lines[head][a:b].strip(" *") for a, b in spans]
        vol_at = [(j, SCALE[" ".join(m.group(1).lower().split())]) for j, c in enumerate(names)
                  if (m := _VOL_HEAD.search(c)) and not _RS_HEAD.search(c) and not _PER.search(c)]
        rs_at = [(j, SCALE[(m.group(1) or "").lower()]) for j, c in enumerate(names)
                 if (m := _RS_HEAD.search(c)) and not _PER.search(c)]
        for rj, rscale in rs_at:
            judged = []              # per volume column: the rows, each with how far out its value is
            for vj, vscale in vol_at:
                seen = []
                for k in rows:
                    at = _cells(lines[k])
                    if max(vj, rj) >= len(at):
                        continue
                    v, r = _figure(lines[k], at[vj]), _figure(lines[k], at[rj])
                    if not v or not r or not v[0] or not r[0]:
                        continue
                    scm, said = v[0] * vscale, r[0] * rscale
                    p = min(prices, key=lambda q: abs((x := math.log10(said / (scm * q))) - round(x)))
                    f = next((f for f in (1, 10, 0.1, 100, 0.01)
                              if _near(said, scm * p * f, 0.15 if f == 1 else 0.05)), None)
                    seen.append((k, f, scm, p, said, r))
                judged.append(seen)
            # the column is the worth of a volume column when at least half its rows (two or more) come to that
            # volume × the price: then only the odd row out is wrong. Failing that, a column of which half the
            # rows are out by the same power of ten is that column, slipped throughout
            found = None
            for seen in judged:
                right = [s for s in seen if s[1] == 1]
                if len(right) >= max(2, (len(seen) + 1) // 2):
                    found = [s for s in seen if s[1] not in (1, None)]
                    known += [s[4] for s in right]
                    break
            for seen in judged if found is None else []:
                f = next((f for f in (10, 0.1, 100, 0.01)
                          if sum(1 for s in seen if s[1] == f) >= max(2, (len(seen) + 1) // 2)), None)
                if f:
                    found = [s for s in seen if s[1] == f]
                    if f == 10:
                        tenfold.add(head)
                    break
            for k, _f, scm, p, said, r in found or []:
                why = f"{scm / 1e6:g} MMSCM × ₹{p:g} per SCM"
                bad.append((said, scm * p, why, True))
                out.append({"line": k, "at": (r[1], r[2]), "old": lines[k][r[1]:r[2]],
                            "new": _amount(scm * p / rscale),
                            "msg": f"{why} = ₹{scm * p / 1e7:,.2f} crore, but the table's column "
                                   f"\"{names[rj]}\" says {lines[k][r[1]:r[2]]}: \"{lines[k].strip()[:160]}\""})
    holds = good + [(b[1], b[2]) for b in bad]            # what the document's own working comes to
    slipped: dict[int, tuple[str, float]] = {}           # a heading's figure that is certainly out, and by how much
    rest: list[tuple[int, re.Match, float, str]] = []
    says_aim = re.compile(rf"(?<![\d.]){re.escape(format(aim['pct'], 'g'))}(?:\.0+)?\s*%") if aim else None
    for i, m in loose:
        unit = m.group(2).lower().rstrip(".")
        said = _n(m.group(1)) * SCALE[unit]
        twin = next((b for b in bad if _near(said, b[0], 0.005)), None)
        if twin:            # the same figure as one that is wrong where its working is shown: in a title or a
            sure = twin[3] and bool(_HEADING.match(lines[i]))       # heading it restates it; elsewhere, it may
            out.append({"line": i, "at": m.span(1), "old": m.group(0),      # be another thing of the same size
                        "new": _amount(twin[1] / SCALE[unit]) if sure else None,
                        "msg": f"{m.group(0)} is the figure that is wrong where it is worked out ({twin[2]} = "
                               f"₹{twin[1] / 1e7:,.2f} crore): \"{lines[i].strip()[:160]}\""})
            if sure:
                slipped.setdefault(i, (m.group(0), said / twin[1]))
            continue
        # the sum is said of the target, not merely on a line that names it: a paragraph says many things, and
        # what a remedy costs stands beside what it saves ("× ₹2,500 = ₹18.5 crore, saves ₹9.8 crore/year")
        if aim and _of_aim(lines[i], m.span(), says_aim) and 0.5 <= said / aim["cut"] <= 1.5 \
                and not any(_near(said, x, 0.03) for x in (aim["cut"], aim["remain"], aim["total"])) \
                and not any(_near(said, g, 0.03) for g, _ in holds):
            # what reaching the target saves is one figure, and the line gives another near it ("halving" a
            # loss of 4.8% to 2% is not half its worth)
            out.append({"line": i, "at": m.span(1), "old": m.group(0), "new": None,
                        "msg": f"Reaching {aim['pct']:g}% recovers ₹{aim['cut'] / 1e7:,.2f} crore ({aim['why']}) "
                               f"and leaves ₹{aim['remain'] / 1e7:,.2f} crore lost; the line says {m.group(0)}: "
                               f"\"{lines[i].strip()[:160]}\""})
            continue
        if not _HEADING.match(lines[i]):
            continue
        # a heading restates what the document works out: ten times a worked-out value is that value, slipped
        tenth = [] if any(_near(said, g, 0.015) for g, _ in holds) else sorted(
            ((abs(said / (g * 10) - 1), g, why) for g, why in holds if _near(said, g * 10, 0.015)),
            key=lambda t: t[0])
        if tenth:
            _, g, why = tenth[0]
            out.append({"line": i, "at": m.span(1), "old": m.group(0), "new": _amount(g / SCALE[unit]),
                        "msg": f"{m.group(0)} is ten times ₹{g / 1e7:,.2f} crore, which is what {why} comes to: "
                               f"\"{lines[i].strip()[:160]}\""})
            slipped.setdefault(i, (m.group(0), 10.0))
        else:
            rest.append((i, m, said, unit))
    for w in out:           # a heading's figure wrong beside its own working counts as well
        if w["new"] and _HEADING.match(lines[w["line"]]) and w["line"] not in slipped:
            was, now = _n(_NUM_ONLY.search(w["old"]).group(0)), _n(w["new"])
            if now and _near(was / now, 10, 0.025):
                slipped[w["line"]] = (w["old"], 10.0)
    known += [g for g, _ in holds]
    for i, m, said, unit in rest:
        # the other figures of a heading in which one is ten times out. A heading lists like with like (the
        # levers' values, one after another), so the slip is likely the same: certain where the heading stands
        # over a table that is ten times out throughout, or where a tenth of the figure is what the document
        # works out and the figure itself is not
        if i not in slipped or not _near(slipped[i][1], 10, 0.025):
            continue
        as_is, a_tenth = (any(_near(x, k, 0.06) for k in known) for x in (said, said / 10))
        if as_is and not a_tenth and not {i + 1, i + 2} & tenfold:
            continue
        sure = bool({i + 1, i + 2} & tenfold) or (a_tenth and not as_is)
        out.append({"line": i, "at": m.span(1), "old": m.group(0),
                    "new": _amount(said / 10 / SCALE[unit]) if sure else None,
                    "msg": f"{m.group(0)} stands in the same heading as {slipped[i][0]}, which is ten times out: "
                           + (f"by the same slip it is ₹{said / 1e8:,.2f} crore" if sure else "check it too")
                           + f": \"{lines[i].strip()[:160]}\""})
    return sorted(out, key=lambda p: (p["line"], p["at"]))


def money_problems(text: str, more: str = "", anchors: tuple = ()) -> list[str]:
    """Rupee values that do not follow from the volume and the price: a volume in million SCM times a price per
    SCM, put in crore, is where a model slips a factor of ten. Checked by arithmetic. `more`: where else a price
    is stated (the client's documents)."""
    return [p["msg"] for p in money(text, prices_in(text) | prices_in(more[:400000]), anchors)]


def put_right(text: str, problems: list[dict]) -> tuple[str, list[str]]:
    """The text with each figure arithmetic can put right put right, and what was changed."""
    lines, done = text.splitlines(), []
    for p in sorted((p for p in problems if p["new"]), key=lambda p: (p["line"], p["at"]), reverse=True):
        a, b = p["at"]
        line = lines[p["line"]]
        if line[a:b] and line[a:b] != p["new"]:
            lines[p["line"]] = line[:a] + p["new"] + line[b:]
            done.append(p["msg"].split(": \"")[0])
    return "\n".join(lines), done[::-1]


# ---------- the working a line shows ----------
# A consultant's answer shows its own working: "69k × 12 × 120 × 0.20 = 1.99 MMSCM", "₹1.2 crore capex (₹7.5 lakh/
# station × 156)", "₹16,000/DRS …; 20 DRS = ₹3.2 cr". The model that wrote the answer to #263 did four such sums and
# every one was a power of ten out (R22); #262 had one. None of it is the client's data, so no check above sees it.
# Which side is wrong is no matter of arithmetic either: in #263 it was the 120 SCM a month, not the 1.99 MMSCM it
# was said to give. So nothing here is put right. It is said, for the person whose answer it is to settle.
_SCALES = {"lakh": 1e5, "lac": 1e5, "crore": 1e7, "cr": 1e7, "million": 1e6, "mn": 1e6, "billion": 1e9, "bn": 1e9}
# a number as a line of working writes it: "₹7.5 lakh", "69k", "30%", "466 SCM", "318.46 MMSCM", "156". Not the
# number in a name ("DRS-063", "T4S", "FY26")
# A share is written "30%", and as often in words: "1.8 points × 318.46 MMSCM = 5.73 MMSCM" is 1.8% of it (read as
# a bare 1.8 it was called a hundred times out, of a line that was right)
_TOKEN = re.compile(r"(?P<cur>₹|\bRs\.?|\bINR)?\s*(?<![A-Za-z.\d])(?<![A-Za-z]-)(?P<num>\d[\d,]*(?:\.\d+)?)"
                    r"(?:\s*(?P<bps>bps\b|basis\s+points?\b)"
                    r"|\s*(?P<pct>%(?:\s*points?\b)?|percentage\s+points?\b|points?\b|pts?\b|pp\b|per\s?cent\b)"
                    r"|(?P<k>k)\b|\s*(?P<scale>lakh|lac|crore|cr|million|mn|billion|bn)\b)?"
                    r"(?:\s*(?P<vol>MMSCMD?|SCM)\b)?", re.I)
_TIMES_SIGN = re.compile(r"\s*(?:×|\*)\s*|(?<=[\d%k)])\s+x\s+(?=[₹\d(])", re.I)
_CHAIN_START = re.compile(r"[.;!?]\s|\||→|=|:\s|\(|—|–\s")
_RESULT_LEAD = re.compile(r"\s*(?:~|≈|about\s+|around\s+|roughly\s+|approx\.?\s+)*")
_RANGE = re.compile(r"\d\s*%?\s*(?:[-–—]|\bto\b)\s*(?:₹\s*)?\d")
# "₹4,000/unit", "₹16,000 per DRS", "₹7.5 lakh/station": what one of something costs. Not a rate over time
_EACH = re.compile(r"(?:₹|\bRs\.?|\bINR)\s*(?P<num>\d[\d,]*(?:\.\d+)?)\s*(?P<scale>lakh|lac|crore|cr)?\s*"
                   r"(?:/\s*|\bper\s+)(?P<unit>[A-Za-z]+)", re.I)
_OVER_TIME = re.compile(r"^(?:y(?:ea)?rs?|annum|mo(?:nth)?s?|days?|weeks?|quarters?|(?:MM)?SCMD?)$", re.I)
# "20 DRS = ₹3.2 cr", "69k = ₹2.8 cr": so many of them, and what they come to
_SO_MANY = re.compile(r"(?<![A-Za-z.\d₹])(?<![A-Za-z]-)(?P<n>\d[\d,]*(?:\.\d+)?)(?P<k>k\b)?\s*(?P<unit>[A-Za-z]+)?"
                      r"\s*=\s*(?P<said>(?:₹|Rs\.?|INR)\s*(?P<t>\d[\d,]*(?:\.\d+)?)\s*"
                      r"(?P<scale>lakh|lac|crore|cr|million|mn)?)", re.I)
# "At 120 SCM/mo → 0.69 MMSCM": what each uses, and what that is said to come to in a year
_USES = re.compile(r"(?<![A-Za-z.\d])(?P<rate>\d[\d,]*(?:\.\d+)?)\s*SCM\s*(?:/\s*|\bper\s+|\ba\s+)"
                   r"(?P<per>mo|yr|year|annum|day)\w*\b[^\d₹=×|]{0,25}?(?:→|=|:|\bis\b|\bgives?\b|\bmeans?\b)\s*"
                   r"(?:~|≈|about\s+)*(?P<said>(?P<vol>\d[\d,]*(?:\.\d+)?)\s*MMSCM)\b", re.I)
# the number of things on a line: "4,823", "69048". Not a share, a volume, a sum of money or a number of hours
_HOW_MANY = re.compile(r"(?<![A-Za-z.\d₹])(?<![A-Za-z]-)(\d{1,3}(?:,\d{3})+|\d{3,7})(?![\d.,]*\d)"
                       r"(?!\s*(?:%|SCM|MMSCM|hrs?\b|hours?\b))")


# "30% of 15.28 MMSCM = 4.58 MMSCM", "a 1% bias on 318.46 MMSCM is 3.18 MMSCM": a share of an amount, and what that
# is said to be
_PART_OF = re.compile(r"(?<![A-Za-z.\d])(?P<p>\d+(?:\.\d+)?)\s*(?:%|per\s?cent\b)\s*(?:[A-Za-z-]+\s+){0,2}?(?:of|on)\s+"
                      r"(?:the\s+|a\s+|all\s+|total\s+|that\s+)?(?=[₹\d]|Rs|INR)", re.I)
_IS_THEN = re.compile(r"\s*(?:/\s*(?:yr|year|annum)|a year|per year)?(?:\s+(?!is\b|or\b)[A-Za-z]+){0,2}?\s*"
                      r"(?:=|→|:|\bis\b|\bor\b|\bgives?\b|\bcomes? to\b|\bmeans?\b|\bi\.e\.,?|\()\s*"
                      r"(?:~|≈|about\s+|around\s+|roughly\s+)*", re.I)
# "= 5.8 MMSCM/yr; 50% recoverable → 0.5 MMSCM": an amount, the share of it that can be had, and what that is said
# to come to. Only of words that say the share is of the amount before it
_THEN_PART = re.compile(r"\s*(?:/\s*(?:yr|year|annum)|a year|per year)?\s*[;,]\s*(?:of which\s+|at\s+)?"
                        r"(?P<p>\d+(?:\.\d+)?)\s*%\s*(?:is\s+|are\s+)?(?:recover\w*|captur\w*|addressable|achievable"
                        r"|reali[sz]\w*|avoidable|preventable|of (?:that|this|it|which|these|them))\s*"
                        r"(?:→|=|:|\bis\b|\bgives?\b|\bmeans?\b)\s*(?:~|≈|about\s+|around\s+|roughly\s+)*", re.I)
# so many of something, with its name: "69k meters", "390,301 meters", "15 km"
_SO_MANY_OF = re.compile(r"(?<![A-Za-z.\d₹/])(?<![A-Za-z]-)(?P<n>\d[\d,]*(?:\.\d+)?)(?P<k>k\b)?\s*(?P<unit>[A-Za-z]+)\b"
                         r"(?!\s*/)")
# a sum of money that is no price of one, and no end of a range: "₹1.5 cr", not "₹2,200/meter" or the 1 of "₹1–2 crore"
_A_SUM = re.compile(r"(?:₹|\bRs\.?|\bINR)\s*(?P<t>\d[\d,]*(?:\.\d+)?)(?![\d,.]*\d)\s*"
                    r"(?P<scale>lakh|lac|crore|cr|million|mn)?\b(?!\s*(?:lakh|lac|crore|cr|million|mn)\b)"
                    r"(?!\s*(?:/|per\b|a\s+(?:meter|unit|station|km)\b|[-–—]\s*\d))", re.I)
_SPENT_ON = re.compile(r"^\s*(?:\(est\.?\)\s*)?(?:of\s+|in\s+)?(?:capex|opex|costs?|investment|outlay|budget|spend)\b",
                       re.I)
_COSTING = re.compile(r"\b(?:costs?|costing|capex(?: of)?|investment of|outlay of|budget of|spend of|priced at)"
                      r"\s*(?:is\s+|are\s+|of\s+)?(?:~|≈|about\s+|around\s+|roughly\s+|nearly\s+|at\s+)*$", re.I)
_NO_SUBJECT = {"at", "an", "a", "the", "assumed", "about", "of", "for", "is", "are", "cost", "costs", "price", "per",
               "and", "with", "around", "roughly", "approx", "estimated", "estimate", "typical", "typically",
               "average", "to", "in", "on", "or", "from", "capex", "est", "assumption", "say", "its", "their"}
_ANY_ONE = {"unit", "units", "piece", "pieces", "item", "items", "each", "nos", "no", "head", "set", "sets"}


def _thing(unit: str) -> str:
    """What is counted, as one word for one and for many: "meters" and "meter", but "DRS" as it stands."""
    return unit.lower()[:-1] if len(unit) > 3 and unit.endswith("s") and not unit.isupper() else unit.lower()


def _value(m: re.Match) -> tuple[float, str]:
    """What a number of a line of working stands for, with its scale, and what it is: "money", a volume in SCM
    written in "mmscm" or in "scm", or "plain" (a count, a share, a number of months)."""
    v = _n(m["num"])
    if m["pct"] or m["bps"]:
        return v / (100 if m["pct"] else 10000), "plain"
    v *= 1e3 if m["k"] else _SCALES.get((m["scale"] or "").lower(), 1.0)
    vol = (m["vol"] or "").upper()
    if vol:
        return v * (1.0 if vol == "SCM" else 1e6), "scm" if vol == "SCM" else "mmscm"
    return v, "money" if m["cur"] else "plain"


def _apart_by(said: float, comes: float) -> int | None:
    """0: what a line says and what its working comes to agree, as far as a document rounds; 1, 2, -1, -2: the line
    says ten or a hundred times more or less, to the digit; None: neither."""
    if not said or not comes:
        return None
    if 0.85 <= said / comes <= 1.15:
        return 0
    return next((k for k in (1, -1, 2, -2) if _near(said, comes * 10 ** k, 0.03)), None)


def _as_said(x: float, kind: str) -> str:
    return _rupees(x) if kind == "money" else f"{x / 1e6:,.2f} MMSCM" if x >= 5e3 else f"{x:,.0f} SCM"


def working(text: str) -> list[dict]:
    """The lines whose own working does not come to what they say. A product written out ("a × b × c = d", or "d (a
    × b)") in money or in gas: said when it is a power of ten out, and when it is otherwise more than a quarter
    out. What one costs and what so many come to ("₹4,000/unit …; 69k = ₹2.8 cr"), and what each uses in a month
    and what that comes to in a year for the number on the line ("4,823 … at 120 SCM/mo → 0.69 MMSCM"): said when
    a power of ten out, to the digit. Gas times its price is the business of `money`, which knows the client's
    price. Each: {"line", "old", "new": None, "msg"}; nothing here is put right."""
    out: list[dict] = []
    lines = text.translate(_HYPHENS).splitlines()

    def add(i: int, shown: str, comes: float, kind: str, said: str, k: int | None, at: int = 0) -> None:
        how = "" if not k else f": {'ten' if abs(k) == 1 else 'a hundred'} times apart, so one of the two is wrong"
        msg = (f"{shown} comes to {_as_said(comes, kind)}, and the line says {said}{how}" if k else
               f"{shown} comes to {_as_said(comes, kind)}; the line says {said}")
        quote = lines[i].strip()
        if len(quote) > 160:        # of a long line (a cell of a table with five levers in it), the part that says it
            a, b = _span(lines[i], at)
            quote = lines[i][a:b].strip()
        if not any(o["line"] == i and o["old"] == said for o in out):
            out.append({"line": i, "old": said, "new": None, "msg": f"{msg}: \"{quote[:200]}\""})

    def product(pieces: list[str], result: re.Match) -> tuple[str, float, str] | None:
        """What a written-out product comes to, in the terms of its result: (as shown, the amount, the kind)."""
        said, kind = _value(result)
        kind = "volume" if kind in ("scm", "mmscm") else kind
        if kind == "plain" or not said:
            return None
        found = []
        for n, piece in enumerate(pieces):
            tokens = list(_TOKEN.finditer(piece))
            # each factor is one number; the first stands at the end of whatever leads up to the sum
            if not tokens or (n and len(tokens) != 1) or ")" in piece[tokens[-1].end():] \
                    or _RANGE.search(piece[max(0, tokens[-1].start() - 12):]):
                return None
            found.append(tokens[-1])
        kinds = [_value(m)[1] for m in found]
        if kind == "money" and ("money" not in kinds or "mmscm" in kinds):
            return None     # no price among them; or gas by the million and its price, which `money` checks
        if kind == "volume" and "money" in kinds:
            return None
        comes = 1.0
        for m in found:
            comes *= _value(m)[0]
        if kind == "volume" and not {"scm", "mmscm"} & set(kinds) and _apart_by(_n(result["num"]), comes) == 0:
            comes *= 1e6    # bare numbers, meant in the result's own millions: "15.28 × 0.15 × 0.25 = 0.57 MMSCM"
        return " × ".join(" ".join(m.group(0).split()) for m in found), comes, kind

    for i, raw in enumerate(lines):
        # a source's mark is no number of the working, and bold is how the result is often written
        line = re.sub(r"\[[^\]]*\]", lambda m: " " * len(m.group(0)), raw).replace("*", " ")
        for eq in re.finditer("=", line):
            result = _TOKEN.match(line, _RESULT_LEAD.match(line, eq.end()).end())
            if not result or _TIMES_SIGN.match(line, result.end()):
                continue        # no figure after it; or one that is a step on the way ("= 8.91 × 2.8 = …")
            start = max((b.end() for b in _CHAIN_START.finditer(line, 0, eq.start())), default=0)
            pieces = _TIMES_SIGN.split(line[start:eq.start()])
            got = product(pieces, result) if len(pieces) > 1 else None
            if not got:
                continue
            shown, comes, kind = got
            said = _value(result)[0]
            k = _apart_by(said, comes)
            if k or (k is None and 0.1 < said / comes < 10 and not 0.75 <= said / comes <= 1.33):
                add(i, shown, comes, kind, " ".join(result.group(0).split()), k, result.start())
        for br in re.finditer(r"\(([^()=]*(?:×|\*)[^()=]*)\)", line):   # "₹1.2 crore capex (₹7.5 lakh/station × 156)"
            before = list(_TOKEN.finditer(line, max(0, br.start() - 45), br.start()))
            if not before or re.search(r"[\d,.;:()]", line[before[-1].end():br.start()]) \
                    or len(line[before[-1].end():br.start()].split()) > 3:
                continue
            got = product(_TIMES_SIGN.split(br.group(1)), before[-1])
            if got:
                shown, comes, kind = got
                said = _value(before[-1])[0]
                k = _apart_by(said, comes)
                if k or (k is None and 0.1 < said / comes < 10 and not 0.75 <= said / comes <= 1.33):
                    add(i, shown, comes, kind, " ".join(before[-1].group(0).split()), k, before[-1].start())
        for each in _EACH.finditer(line):
            if _OVER_TIME.match(each["unit"]):
                continue
            one = _n(each["num"]) * _SCALES.get((each["scale"] or "").lower(), 1.0)
            for many in _SO_MANY.finditer(line, each.end()):
                unit = (many["unit"] or "").lower()
                times = {"m": 1e6, **_SCALES}.get(unit)      # "1M = …", "3.9 lakh = …": a scale, not a thing
                if unit and not times and unit[:3] != each["unit"].lower()[:3] \
                        and each["unit"].lower() not in ("unit", "units", "piece", "item", "each", "nos"):
                    continue    # so many of something else
                n = _n(many["n"]) * (1e3 if many["k"] else times or 1.0)
                said = _n(many["t"]) * _SCALES.get((many["scale"] or "").lower(), 1.0)
                if k := _apart_by(said, n * one):
                    add(i, f"{' '.join(many.group(0).split('=')[0].split())} at {' '.join(each.group(0).split())}",
                        n * one, "money", " ".join(many["said"].split()), k, many.start())
        for uses in _USES.finditer(line):
            who = _HOW_MANY.findall(line[:uses.start()])
            if len(who) != 1:
                continue        # which number of the line uses it is not said
            a_year = _n(who[0]) * _n(uses["rate"]) * {"mo": 12, "day": 365}.get(uses["per"].lower(), 1)
            if k := _apart_by(_n(uses["vol"]) * 1e6, a_year):
                per = {"mo": "month", "yr": "year", "annum": "year"}.get(uses["per"].lower(), uses["per"].lower())
                add(i, f"{who[0]} at {_amount(_n(uses['rate']))} SCM a {per}", a_year, "volume",
                    " ".join(uses["said"].split()), k, uses.start())
        # a share of an amount: "30% of 15.28 MMSCM = 4.58 MMSCM"; and "5.8 MMSCM/yr; 50% recoverable → 0.5 MMSCM"
        shares = [(part["p"], _TOKEN.match(line, part.end()), None) for part in _PART_OF.finditer(line)]
        shares += [(then["p"], base, then) for base in _TOKEN.finditer(line)
                   if (then := _THEN_PART.match(line, base.end()))]
        for p, base, then in shares:
            if not base or _value(base)[1] == "plain":
                continue
            then = then or _IS_THEN.match(line, base.end())
            result = _TOKEN.match(line, then.end()) if then else None
            if not result or _TIMES_SIGN.match(line, result.end()) or _RANGE.match(line, result.end() - 1):
                continue
            (amount, kind), (said, said_kind) = _value(base), _value(result)
            if said_kind == "plain" or (kind == "money") != (said_kind == "money") or not said:
                continue        # a share of gas said in money is the business of `money`
            comes = _n(p) / 100 * amount
            if not comes or any(_apart_by(said, amount * (1 + sign * _n(p) / 100)) == 0 for sign in (1, -1)):
                continue        # what is left after a cut of so much, or what a rise of so much comes to
            k = _apart_by(said, comes)
            if k or (k is None and 0.1 < said / comes < 10 and not 0.75 <= said / comes <= 1.33):
                add(i, f"{p}% of {' '.join(base.group(0).split())}", comes, "money" if kind == "money" else "volume",
                    " ".join(result.group(0).split()), k, result.start())
    # What one costs, said in one place ("AMR ₹2,200/meter", among the assumptions), and so many of them with what
    # they cost in another ("AMR on estimated-bill domestics (69k meters) — … ₹1.5 cr capex", among the levers): the
    # model that writes both does not multiply. Only of the same thing by name, where the line that counts them
    # speaks of what was priced, and only when a power of ten apart
    clean = [re.sub(r"\[[^\]]*\]", lambda m: " " * len(m.group(0)), raw).replace("*", " ") for raw in lines]
    priced: dict[str, list[tuple[float, frozenset, int, str]]] = {}
    for i, line in enumerate(clean):
        for each in _EACH.finditer(line):
            if _OVER_TIME.match(each["unit"]) or each["unit"].lower() in _ANY_ONE:
                continue
            lead = re.split(r"[;:(|—–]|<br\s*/?>", line[:each.start()])[-1]
            subject = frozenset(w.lower()[:5] for w in re.findall(r"[A-Za-z][A-Za-z-]{2,}", lead)[-3:]
                                if w.lower() not in _NO_SUBJECT)
            one = _n(each["num"]) * _SCALES.get((each["scale"] or "").lower(), 1.0)
            priced.setdefault(_thing(each["unit"]), []).append((one, subject, i, " ".join(each.group(0).split())))
    for j, line in enumerate(clean if priced else []):
        for many in _SO_MANY_OF.finditer(line):
            costs = priced.get(_thing(many["unit"]))
            if not costs:
                continue
            piece = _piece(line, many.start())
            sums = list(_A_SUM.finditer(piece))
            spent = [m for m in sums if _SPENT_ON.match(piece[m.end():]) or _COSTING.search(piece[:m.start()])]
            if len(spent) != 1:
                continue        # which sum of the piece is what they cost is not said: a saving is no cost
            cost = spent[0]
            words = {w.lower()[:5] for w in re.findall(r"[A-Za-z][A-Za-z-]{2,}", piece)}
            fits = {(one, shown) for one, subject, i, shown in costs if subject & words or (not subject and i == j)}
            if len({one for one, _ in fits}) != 1:
                continue        # priced by another name, or at two prices
            one, shown = sorted(fits)[0]
            n = _n(many["n"]) * (1e3 if many["k"] else 1.0)
            said = _n(cost["t"]) * _SCALES.get((cost["scale"] or "").lower(), 1.0)
            if k := _apart_by(said, n * one):
                add(j, f"{' '.join(many.group(0).split())} at {shown}", n * one, "money",
                    " ".join(cost.group(0).split()), k, many.start())
    return out


# a rate the question sets as its target: "bring it under 2%", "to 2.5%", "<2%"
_AIM = re.compile(r"\b(?:under|below|to|at most|less than|within)\s+(?:about\s+|just\s+)?(\d+(?:\.\d+)?)\s*%"
                  r"|<\s*(\d+(?:\.\d+)?)\s*%", re.I)
_SAVES = re.compile(r"\b(sav\w+|recover\w*|upside|gain\w*|worth|at stake|unlock\w*)\b", re.I)
_COSTS = re.compile(r"\b(costs?|capex|opex|invest\w*|spend\w*|budget\w*)\b", re.I)
_SAVED_AFTER = re.compile(r"\s*(?:(?:/\s*(?:year|yr|annum)|a year|per year|per annum|annual(?:ly)?|yearly|p\.a\.)\s*)?"
                          r"(?:in |of |is )?(?:sav\w+|recover\w*|upside|gain\w*|at stake|unlock\w*)\b", re.I)


def _of_aim(line: str, at: tuple[int, int], says_aim: re.Pattern) -> bool:
    """Is a sum of money said of the target: what reaching it saves, by the words before the sum, back to the sum
    or the sentence before ("reaching 2% saves about ₹21 crore"), or by the word right after it ("₹21 crore a
    year recovered"), in a sentence that names the target; or the target's own worth ("target <2% (₹21 crore)")?
    What a remedy costs stands in the same sentence as what it saves, and is neither."""
    before = re.split(r"₹|\bRs\b|\bINR\b|[.;!?]\s|\|", line[max(0, at[0] - 60):at[0]])[-1]
    if _COSTS.search(before):
        return False
    if re.search(says_aim.pattern + r"(?:[\s(:=–—~-]|\b(?:target|UFG|loss|is|at|of)\b)*$", before, re.I):
        return True                 # the target, and its worth right after it
    return bool(says_aim.search(_piece(line, at[0]))) and bool(_SAVES.search(before)
                                                              or _SAVED_AFTER.match(line, at[1]))


def worth(totals: list[dict], groups: list[dict], prices: set[float], asked: str = "") -> tuple[str, tuple, dict]:
    """What the client's volumes are worth at the client's own price, worked out here, for the writer to use as
    they are; the totals among them as anchors for checking what is written; and what the target the question
    sets (`asked`: "bring it under 2%") is worth: {"pct", "cut", "remain", "total", "why"} in rupees, or {}. Only
    where the client's documents state one price: with two, which one a volume is worth is a judgement."""
    if len(prices) != 1:
        return "", (), {}
    p = next(iter(prices))
    lines, anchors, aim = [], [], {}
    for t in totals:
        if t["unit"].upper() != "SCM" or t["total"] <= 0:
            continue
        lines.append(f"Sheet {t['sheet']}, {t['name']}: {t['total'] / 1e6:,.2f} MMSCM = {_rupees(t['total'] * p)}")
        if not any(_near(t["total"] * p, a, 0.001) for a, _ in anchors):
            anchors.append((t["total"] * p, f"{t['total'] / 1e6:,.2f} MMSCM ({t['name']}) × ₹{p:g} per SCM"))
        rate = 100 * t["total"] / t["base"] if t.get("base") else 0
        pct = next((x for x in (float(a or b) for a, b in _AIM.findall(asked)) if 0 < x < rate), None)
        if pct and not aim:     # a difference, and the question says how small it should become
            remain = t["base"] * pct / 100
            cut = t["total"] - remain
            why = (f"{cut / 1e6:,.2f} MMSCM ({t['total'] / 1e6:,.2f} less {pct:g}% of {t['base'] / 1e6:,.2f}) "
                   f"× ₹{p:g} per SCM")
            aim = {"pct": pct, "cut": cut * p, "remain": remain * p, "total": t["total"] * p, "why": why}
            lines.append(f"  The target in the question, {pct:g}% of {t['of']} (it is {rate:.2f}% now): "
                         f"{remain / 1e6:,.2f} MMSCM = {_rupees(remain * p)} would still be lost, and "
                         f"{cut / 1e6:,.2f} MMSCM = {_rupees(cut * p)} is what reaching it recovers.")
            anchors += [(cut * p, why), (remain * p, f"{remain / 1e6:,.2f} MMSCM ({pct:g}% of "
                                                     f"{t['base'] / 1e6:,.2f}) × ₹{p:g} per SCM")]
    for g in groups:
        if g["unit"].upper() != "SCM" or g.get("total", 0) <= 0:
            continue
        vals = list(g["sums"].values())
        if len(vals) <= BIG:
            lines.append(f"Sheet {g['sheet']}, {g['measure']} by {g['column']}: " + "; ".join(
                f"{k} {v / 1e6:,.2f} MMSCM = {_rupees(v * p)}" for k, v in g["sums"].items()))
        else:
            lines.append(f"Sheet {g['sheet']}, {g['measure']} of the largest of the {len(vals)} in {g['column']}: "
                         + "; ".join(f"the {n} largest {sum(vals[:n]) / 1e6:,.2f} MMSCM = {_rupees(sum(vals[:n]) * p)}"
                                     for n in (5, 10, 15, 20) if n < len(vals)))
    if not lines:
        return "", (), {}
    return ("--- Money, worked out here from the client's own price (use these figures as they are; do not "
            f"multiply the units again) ---\nThe client's price is ₹{p:g} per SCM, so 1 MMSCM (a million SCM) is "
            f"₹{p / 10:g} crore: MMSCM × {p / 10:g} = ₹ crore.\n" + "\n".join(lines) + "\n\n", tuple(anchors), aim)


# a line that says which groups hold the problem: the loss, with a word that puts it somewhere ("North, Central
# and West contribute 45% of total UFG"). Or the ranking said of the grouping itself ("the worst zones"): `_ranks`
_PUTS = re.compile(r"\b(concentrat\w*|contribut\w*|account\w* for|holds?|held|driv\w+|bulk|majority|most of"
                   r"|hot ?spots?|largest|highest|biggest|worst|leads?|leading|top)\b", re.I)
# a ranking is checked against the sums only where the line is about what they measure (gas lost), not about
# something else counted by the same groups ("Central 83 leaks, 269 hours of repair")
_OTHER_MEASURE = re.compile(r"\b(leaks?|hours?|repairs?|complaints?|connections?|customers?|meters? read)\b", re.I)
# What else a client's data counts by zone or station besides the gas lost, where a sentence ranks by it: "the
# largest zones by meters above 1% are West and Central", "meter error is worst in West". It says nothing of where
# the loss is, and is right. Only where the words make it what is ranked: "concentrated in 20 stations, Central and
# North zones, and estimated bills" still ranks the zones by the loss
_BY_ANOTHER = re.compile(
    r"\b(?:by|for|on)\s+(?:the\s+)?(?:number\s+of\s+|share\s+of\s+|count\s+of\s+|average\s+|mean\s+)?"
    r"(?:meters?\s+(?:above|over|out|with|that|which|whose)|meter(?:ing)?\s+errors?|calibrat\w+|drift\w*|errors?"
    r"|estimated\s+(?:bills?|reads?|readings?)|stopped\s+meters?)\b"
    r"|\b(?:meter(?:ing)?\s+errors?|calibration\s+errors?|drift|stopped\s+meters?"
    r"|estimated\s+(?:bills?|reads?|readings?)|meters?\s+(?:above|over)\s+\d+(?:\.\d+)?\s*%)\s+(?:is|are|was|were)\s+"
    r"(?:the\s+)?(?:worst|highest|largest|greatest|most|concentrated)\b"
    r"|\bmost\s+(?:drifting|stopped|estimated|uncalibrated|inaccurate|faulty)\b"
    r"|\bmost\s+meters?\s+(?:above|over|out)\b", re.I)


def _of_another(part: str) -> bool:
    """A sentence that speaks of, or ranks by, something the data counts besides the gas lost."""
    return bool(_OTHER_MEASURE.search(part) or _BY_ANOTHER.search(part))


# what a station's meter is out by: the other thing a client's data has a percentage of for each station
_ITS_METER = re.compile(r"\b(?:errors?|drift\w*|inaccura\w*|bias|deviation|tolerance|accuracy|meters?|readings?"
                        r"|estimated|bills?)\b", re.I)
# the ten highest by what their meters are out by ("the 10 DRS with the highest error rates are …"): not by the loss.
# "Calibrate DRS-089, DRS-059, … (top 5 by rate)" is by the loss: to calibrate is what is to be done about it
_BY_ITS_ERROR = re.compile(r"\b(?:highest|largest|biggest|worst|greatest|most)[\s-]+(?:[A-Za-z-]+\s+){0,2}?"
                           r"(?:errors?|drift|bias|inaccurac\w*)\b|\b(?:errors?|drift|bias)\s+(?:rates?|found)\b", re.I)


def _of_its_meter(part: str, at: tuple[int, int]) -> bool:
    """A line drawn at so many per cent that is not drawn through the loss: "the 41 DRS with meter error above 1%
    hold 39.9% of the loss", "41 meters read more than 1% out", "above 1% error". Judged by what stands right
    before the figure, the meter or the loss: "12 DRS meters with loss rates above 10%" is of the loss, and so is
    "replace the meters at the 10 DRS above 10%", where a number stands between."""
    lead = part[max(0, at[0] - 40):at[0]]
    meter = max(_ITS_METER.finditer(lead), key=lambda m: m.end(), default=None)
    loss = max((m.end() for rx in (_RATE, _LOSS) for m in rx.finditer(lead)), default=-1)
    near = bool(meter) and meter.end() > loss and not re.search(r"\d", lead[meter.end():]) \
        and len(lead[meter.end():].split()) <= 4
    return near or bool(re.match(r"\s*(?:meter(?:ing)?\s+|calibration\s+)?(?:errors?|drift\w*|bias|out\b)",
                                 part[at[1]:], re.I))


_RATE = re.compile(r"\b(rates?|percentages?|per ?cent)\b|\bin % terms\b|\bby %|% ?UFG\b|\bUFG ?%|\bloss ?%", re.I)
# a group's name with its own percentage straight after it: a listing, each with its figure, not a choice of some
_OWN_PCT = re.compile(r"^\s*(?:zones?|areas?|regions?)?\s*[:(=–—-]?\s*~?\d+(?:\.\d+)?\s*%", re.I)
_TOP = re.compile(r"\b(top|worst|largest|biggest|highest)\b", re.I)
_LOSS = re.compile(r"\b(loss(?:es)?|lost|UFG|unaccounted|difference|gap|shrinkage|shortfall)\b", re.I)
# A share of the gas lost: "30.7% of the loss", "58% of total UFG", "45% of leakage", "30% of the total". Not a
# share of something else the data counts: "57% of total hours" and "57% of all leak repair hours" are of the
# hours it took to repair leaks, and a line that had the right 57% of them was "put right" to the 30.7% of the loss
_SHARE = re.compile(r"(\d+(?:\.\d+)?)\s*%\s+of\s+(?:the\s+|total\s+|all\s+|annual\s+|network\s+|overall\s+)*"
                    r"(?:UFG|loss(?:es)?|lost|unaccounted|leakage|difference|gap|shrinkage|shortfall"
                    r"|leaks?(?!\s+(?:repairs?|hours?|hrs?|events?|incidents?|reports?|counts?|log|calls?)\b)"
                    r"|total(?=\s*(?:[.,;:)\]|*\[]|$)))\b"
                    r"(?!\s+(?:repair\s+)?(?:hours?|hrs?|events?|incidents?|reports?|counts?|bills?|meters?"
                    r"|connections?|customers?|complaints?)\b)", re.I)


_TIME = re.compile(r"^(months?|dates?|years?|weeks?|days?|quarters?|periods?)$", re.I)
_BREAK = re.compile(r"[;:.!?]\s|\s[—–-]\s")
# what stands between a share and the N it is said of, when the share comes first: "58% of the loss [sits in] 20
# DRS", "[is concentrated in the] top 20 DRS", "[comes from just] 20 DRS". Anything else between them ("60% of the
# loss is measurement, and 20 DRS…", "60% of the loss in 20 DRS") says the share of something else
_SITS = re.compile(r"^\s*(?:is|are|was|were|sits?|lies?|comes?|arises?|originates?|occurs?|stems?)\s+"
                   r"(?:(?:all|mostly|largely|concentrated|located|found|held|lost|driven|caused|explained"
                   r"|accounted\s+for|attributable|traced|traceable)\s+)?"
                   r"(?:in|from|at|by|across|within|through|among|to|with|on)\s+"
                   r"(?:(?:just|only|the|its|our|these|those|a|mere)\s+)*$", re.I)


_WHERE = re.compile(r"\b(across|in|within|span\w*|spread|sit\w*|lie|located|found|inside)\b", re.I)
# what may stand between two names of one list: "North, West and Central", "North/Central", "North zone and West
# zone", "North (2.93 MMSCM) and West (2.74 MMSCM)"
_BETWEEN = re.compile(r"^\s*(?:zones?|areas?|regions?)?\s*(?:\([^()]{0,40}\)\s*)?"
                      r"(?:,\s*(?:and\s+|or\s+)?|and\s+|or\s+|&\s*|/\s*|\+\s*)$", re.I)
# where a stretch of a sentence ends: its end, a colon or a semicolon, a dash, a table's cell; and a clause, at a
# comma as well
_HARD = r"[.;:!?](?:\s|$)|\s[—–-]\s|\|"
_HARD_END = re.compile(_HARD)
_CLAUSE_END = re.compile(_HARD + r"|,\s")
# a ranking by the amount itself, said in so many words: judged by the amount even where a rate is named too
_ABS = re.compile(r"\babsolute\b|\b(?:by|in) volume\b", re.I)
# a name with its own figure straight after it: "Central (2.53 MMSCM)", "North: ₹8.21 cr", "West 5.12%"
_FIGURED = re.compile(r"\s*(?:zones?|areas?|regions?)?\s*[(:=–—-]?\s*~?(?:₹|Rs\.?\s*)?\d")


def _claims(x: str, ranks: re.Pattern) -> bool:
    """Does a stretch of text say where the loss is: a ranking of the grouping ("the worst zones"), or the loss
    with a word that puts it somewhere ("hold the largest losses", "is concentrated in")?"""
    return bool(ranks.search(x) or (_LOSS.search(x) and _PUTS.search(x)))


def _clauses(part: str, find: re.Pattern) -> list[tuple[int, int, int, list[str]]]:
    """The names a sentence gives, each run of them that is one list ("North, West and Central"), with where the
    stretch they stand in starts (after a colon, a semicolon, a dash), where their own clause starts (a comma too)
    and where it ends. What their clause says is what the sentence says of those names; another clause of the same
    sentence is about something else ("calibrate the 5 worst DRS meters, …, and pressure-test Central/North
    pre-2005 steel" ranks no zones). The stretch before is for what governs a list ("the loss is concentrated in
    20 stations, Central and North zones, and estimated bills")."""
    runs: list[list[re.Match]] = []
    for mt in find.finditer(part):
        if runs and _BETWEEN.match(part[runs[-1][-1].end():mt.start()]):
            runs[-1].append(mt)
        else:
            runs.append([mt])
    out = []
    for run in runs:
        a, b = run[0].start(), run[-1].end()
        hard = [m.end() for m in _HARD_END.finditer(part, 0, a)]
        cut = [m.end() for m in _CLAUSE_END.finditer(part, 0, a)]
        end = _CLAUSE_END.search(part, b)
        out.append((hard[-1] if hard else 0, cut[-1] if cut else 0, end.start() if end else len(part),
                    [m.group(0) for m in run]))
    return out


def _named(keys) -> re.Pattern:
    """Finds a grouping's members by name in a line, the longest names first."""
    return re.compile("|".join(rf"(?<!\w){re.escape(k)}(?!\w)" for k in sorted(keys, key=len, reverse=True)), re.I)


def _ranks(column: str) -> re.Pattern:
    """A ranking said of the grouping itself: "the worst zones", "top three zones", "the highest-loss zones"."""
    return re.compile(rf"\b(?:worst|top|largest|biggest|highest|leading|main|priority|focus|hot ?spot)\b"
                      rf"[\w \t-]{{0,20}}\b{re.escape(column)}s?\b", re.I)


def _count(column: str) -> re.Pattern:
    """How a line says how many of a grouping it means: "15 DRSs", "the 15 worst DRSs", "15 of 156 DRSs", "top 15
    DRS"."""
    return re.compile(rf"\b(?:(\d{{1,4}})\s+(?:of\s+(?:the\s+)?\d+\s+)?(?:(?:worst|largest|biggest|top|highest"
                      rf"|main|leading)[- ]+)?|(?:top|worst|largest|biggest)[- ]+(\d{{1,4}})\s+)"
                      rf"{re.escape(column)}(?:s|es)?\b", re.I)


def _nth(n: int) -> str:
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def _sentences(line: str) -> list[tuple[int, str]]:
    """A line's sentences, each with where it starts in the line."""
    out, start = [], 0
    for m in re.finditer(r"(?<=[.;])\s+", line):
        out.append((start, line[start:m.start()]))
        start = m.end()
    return [*out, (start, line[start:])]


# "loss rates above 10%", ">10% rate", "exceeding 10%": a line drawn through a grouping's rates. Not "30% of the loss"
_ABOVE = re.compile(r"(?P<how>\babove\b|\bover\b|\bexceed(?:s|ing)?\b|\bgreater than\b|\bmore than\b|>=?|≥"
                    r"|\bat least\b)\s*(?P<x>\d+(?:\.\d+)?)\s*%(?!\s*(?:of|share)\b)", re.I)
_TOP_N = re.compile(r"\btop[- ]+(\d{1,3})\b", re.I)


def _in_full(line: str, keys) -> str:
    """A line with the members of a grouping it names by number alone given their names: "DRS-018, 054 and 063"
    is DRS-018, DRS-054 and DRS-063, where every member is that prefix and so many digits."""
    shape = {(m.group(1), len(m.group(2))) for k in keys if (m := re.fullmatch(r"(\D+)(\d+)", k))}
    if len(shape) != 1 or len(keys) < 2 or not all(re.fullmatch(r"\D+\d+", k) for k in keys):
        return line
    (prefix, width), = shape
    rest = rf"(?:\s*(?:,|&|/|\band\b|,\s*and\b)\s*\d{{{width}}}(?![\d%]|\.\d))+"
    return re.sub(rf"(?<!\w){re.escape(prefix)}\d{{{width}}}{rest}",
                  lambda m: re.sub(rf"(?<![\w-])(\d{{{width}}})(?!\d)", prefix + r"\1", m.group(0)), line, flags=re.I)


def _over(i: int, part: str, g: dict, rates: dict, by_rate: list, count, find, lower: dict, add) -> None:
    """What a sentence says of the members of a long grouping whose rate is above some line: how many there are
    ("10 DRS >10% rate", where the data has 12), and that each one listed right after as such is one ("loss rates
    above 10% (DRS-018, 054, 063 …)", where DRS-054 runs at 6.46%). The answer to #263 had both, in its
    recommendation. Said, not changed: a count may be of some of them only."""
    for th in _ABOVE.finditer(part):
        if not (_RATE.search(part) or _LOSS.search(part)) or _of_its_meter(part, th.span()):
            continue
        x = float(th["x"])
        over = [k for k in by_rate if (rates[k] >= x if th["how"].lower() in (">=", "≥", "at least") else rates[k] > x)]
        if not over or len(over) == len(by_rate):
            continue        # a line through nothing, or under everything: not one drawn through these rates
        said = [m for m in count.finditer(part, 0, th.start()) if th.start() - m.end() <= 40
                and not _BREAK.search(part[m.end():th.start()]) and "|" not in part[m.end():th.start()]]
        the = f"{len(over)} of the {len(by_rate)} in {g['column']} have a rate above {th['x']}% " \
              f"({g['measure']} as a share): {', '.join(over[:15])}{'…' if len(over) > 15 else ''}"
        if said and int(said[-1].group(1) or said[-1].group(2)) != len(over):
            add(i, f"{the}; the line says {said[-1].group(1) or said[-1].group(2)}")
        # the list given for them: in brackets right after, or after a colon
        after = re.match(r"[^().;:]{0,30}(?:\(([^()]*)\)|:\s*([^.;]*))", part[th.end():])
        listed = list(dict.fromkeys(lower[m.group(0).lower()] for m in find.finditer(after.group(1) or after.group(2)
                                                                                      or ""))) if after else []
        under = [k for k in listed if k not in over]
        if under:
            add(i, f"{the}; the line lists as such {', '.join(f'{k} ({rates[k]:.2f}%)' for k in under)}")


def group_checks(text: str, groups: list[dict]) -> list[dict]:
    """What a draft says about groups (zones, stations…) that the sums from every row of the client's data do not
    bear out: a group's volume more than 5% off its sum; a station put in another zone than its own; "the worst
    zones" naming others than the largest; "the 15 worst stations hold 45%" where the 15 largest hold less; a list
    of "the top 15" that names others. The sums are arithmetic; a model's sample, or an earlier answer it copied,
    is not. Each: {"line", "msg", "at", "new"}, `at` and `new` being what to write instead and where in the line,
    where the data says it (the share, the names of a ranking), else None."""
    out: list[dict] = []
    lines = text.translate(_HYPHENS).splitlines()
    under = {row: head for head, rows in _tables(lines) for row in rows}       # a table's row, and its header

    def add(i: int, msg: str, at: tuple[int, int] | None = None, new: str | None = None) -> None:
        if not any(o["line"] == i and o["msg"].startswith(msg + ": \"") for o in out):
            out.append({"line": i, "at": at, "new": new, "msg": f"{msg}: \"{lines[i].strip()[:160]}\""})

    def unit_above(i: int, at: int) -> str:
        """The unit a table's header gives the column a place of one of its rows lies in: "MMSCM" for "DRS-091
        (0.15)" under "Top 5 DRSs in zone (diff MMSCM)"."""
        if i not in under:
            return ""
        k = next((n for n, (a, b) in enumerate(_cells(lines[i])) if a <= at <= b), None)
        heads = _cells(lines[under[i]])
        m = _VOL_HEAD.search(lines[under[i]][slice(*heads[k])]) if k is not None and k < len(heads) else None
        return " ".join(m.group(1).lower().split()) if m else ""
    for g in groups:
        if g["unit"].upper() != "SCM" or len(g["sums"]) < 2:
            continue
        find = _named(g["sums"])
        lower = {k.lower(): k for k in g["sums"]}
        order, vals = list(g["sums"]), list(g["sums"].values())
        total = sum(vals)
        rates = g.get("rates") or {}
        by_rate = sorted(rates, key=lambda k: -rates[k]) if len(rates) == len(order) else []
        few = len(order) <= BIG
        count = _count(g["column"])
        ranks = _ranks(g["column"])
        # the long groupings of the same sheet whose members each sit in one of these groups (stations in zones)
        longs = [(L, _count(L["column"]), _named(L["sums"])) for L in groups if L is not g
                 and L["sheet"] == g["sheet"] and L["unit"].upper() == "SCM"
                 and g["column"] in (L.get("within") or {})]
        for i, line in enumerate(lines):
            # however they are chosen, no N of a grouping hold more of the whole than its N largest do ("6 months"
            # is a length of time, not six of the months)
            for m in count.finditer(line) if not _TIME.match(g["column"]) else []:
                n = int(m.group(1) or m.group(2))
                # the share said of them: after them ("20 DRS hold 30.7% of the loss") or before ("58% of the
                # loss sits in 20 DRS"), in the same stretch of the sentence
                share = _SHARE.search(line, m.end())
                if share and (share.start() - m.end() > 80 or _BREAK.search(line[m.end():share.start()])):
                    share = None
                if not share:
                    share = next((x for x in _SHARE.finditer(line[:m.start()])
                                  if _SITS.match(line[x.end():m.start()])), None)
                if not share or not 2 <= n < len(order) or total <= 0:
                    continue        # no share said of them, or it is said of something else
                most = 100 * sum(vals[:n]) / total
                if float(share.group(1)) > most + max(3.0, 0.1 * most):
                    add(i, f"The {n} largest of the {len(order)} in {g['column']} hold {most:.1f}% of the "
                           f"{g['measure']} ({sum(vals[:n]) / 1e6:,.2f} of {total / 1e6:,.2f} million SCM), and no "
                           f"{n} of them can hold more; the line says {share.group(1)}%", share.span(1),
                        f"{most:.1f}".removesuffix(".0"))
            # a line drawn through the grouping's rates ("12 DRS >10%"): how many are above it, and who
            if by_rate and not _TIME.match(g["column"]) and _ABOVE.search(line):
                for _, part in _sentences(_in_full(line, g["sums"])):
                    if not _of_another(part):
                        _over(i, part, g, rates, by_rate, count, find, lower, add)
            named = [(lower[mt.group(0).lower()], mt.end()) for mt in find.finditer(line)]
            if not named:
                continue
            if not few:
                for key, end in named:      # a station's own figure: "DRS-063 (East) 0.35 MMSCM"
                    v = _VOL.match(re.sub(r"^\s*\([^)]{0,30}\)", "", line[end:end + 60]).lstrip(" :–-—(|,"))
                    real = g["sums"][key]
                    if v and real and abs(_n(v.group(1)) * SCALE[" ".join(v.group(2).lower().split())] / real
                                          - 1) > 0.05:
                        add(i, f"{key} in {g['column']}: the data gives {real / 1e6:,.2f} million SCM "
                               f"({g['measure']}), the line says {v.group(0)}")
                    # and a bare figure in brackets after it, in a table whose column gives the unit: "DRS-091
                    # (0.15)" under "Top 5 DRSs in zone (diff MMSCM)". Right to the digits it is written to
                    bare = None if v else re.match(r"\s*\(\s*(\d+(?:\.(\d+))?)\s*\)", line[end:end + 20])
                    unit = unit_above(i, end) if bare and real else ""
                    if unit in SCALE and SCALE[unit] > 1:
                        said = float(bare.group(1))
                        if abs(said * SCALE[unit] / real - 1) > 0.05 \
                                and abs(said - real / SCALE[unit]) > 0.6 * 10 ** -len(bare.group(2) or ""):
                            add(i, f"{key} in {g['column']}: the data gives {real / 1e6:,.2f} million SCM "
                                   f"({g['measure']}), the line says {bare.group(1)} (in a column of "
                                   f"{_VOL_HEAD.search(lines[under[i]]).group(1)})")
                # "the top 15 stations: …": each one named is among the 15 largest. It takes the count: "the
                # highest-rate stations: A, B, C" does not say they are the three highest. A list that names the
                # first in full and the rest by number ("DRS-059, 089, 029") names them all
                for _, part in _sentences(_in_full(line, g["sums"])):
                    n = next((int(m.group(1) or m.group(2)) for m in count.finditer(part)), 0) \
                        or next((int(m.group(1)) for m in _TOP_N.finditer(part)), 0)
                    here = list(dict.fromkeys(lower[mt.group(0).lower()] for mt in find.finditer(part)))
                    if n < 2 or len(here) < 3 or not _TOP.search(part) or _of_another(part) \
                            or not (_LOSS.search(part) or (_RATE.search(part) and by_rate)) \
                            or _BY_ITS_ERROR.search(part):
                        continue        # the last: the ten highest by what their meters are out by, not by the loss
                    ranked = by_rate if _RATE.search(part) and by_rate else order
                    out_of = [k for k in here if ranked.index(k) >= max(n, len(here))]
                    if out_of:
                        add(i, f"The {max(n, len(here))} largest in {g['column']} by {g['measure']}"
                               + (" as a rate" if ranked is by_rate else "") + " are "
                               + ", ".join(ranked[:max(n, len(here))]) + "; the line also names "
                               + ", ".join(f"{k} ({_nth(ranked.index(k) + 1)})" for k in out_of))
                continue
            # a line that names stations: a zone beside one is where that station is, not a ranking of zones
            about = [(L, mt) for L, _, find_l in longs for mt in find_l.finditer(line)]
            for k, (L, mt) in enumerate(about):
                home = L["within"][g["column"]].get(next(x for x in L["sums"] if x.lower() == mt.group(0).lower()))
                upto = about[k + 1][1].start() if k + 1 < len(about) and about[k + 1][1].start() > mt.end() \
                    else len(line)
                z = find.search(line[mt.end():min(mt.end() + 24, upto)])
                if z and home and lower[z.group(0).lower()] != home:
                    add(i, f"{mt.group(0)} is in {home} ({g['column']}), the line says {z.group(0)}",
                        (mt.end() + z.start(), mt.end() + z.end()), home)
            if about:
                continue
            for key, end in named:
                v = _VOL.match(line[end:end + 40].lstrip(" :–-—(|"))
                if not v:
                    continue
                said = _n(v.group(1)) * SCALE[" ".join(v.group(2).lower().split())]
                real = g["sums"][key]
                if real and abs(said / real - 1) > 0.05:
                    add(i, f"{key} in {g['column']}: the data gives {real / 1e6:,.2f} million SCM "
                           f"({g['measure']}), the line says {v.group(0)}")
            # which groups a sentence says hold the loss: judged sentence by sentence ("steel mains in North and
            # Central. … the two worst zones." names no zones as the worst)
            for start, part in _sentences(line):
                names = list(dict.fromkeys(lower[mt.group(0).lower()] for mt in find.finditer(part)))
                first = find.search(part)
                if not names or _of_another(part):
                    continue
                # "the 15 worst stations are in North and Central": judged by where those stations are, and a
                # group named for them holds at least one. It takes a word that says so (across, in, span): "20
                # stations (30.7% of the loss), Central and North zones, 17.7% estimated bills" lists three things
                of = next(((L, int(c.group(1) or c.group(2))) for L, find_n, _ in longs
                           if (c := find_n.search(part)) and (_TOP.search(part) or _LOSS.search(part))
                           and _WHERE.search(part[c.end():first.end()])), None)
                if of:
                    L, n = of
                    sit = [L["within"][g["column"]].get(k) for k in list(L["sums"])[:n]]
                    none = [k for k in names if k not in sit]
                    if none and 2 <= n < len(L["sums"]):
                        add(i, f"The {n} largest in {L['column']} by {L['measure']} sit in "
                               + ", ".join(f"{z} ({sit.count(z)})" for z in sorted(
                                   dict.fromkeys(z for z in sit if z), key=lambda z: -sit.count(z)))
                               + f"; none of them is in {', '.join(none)}")
                    continue
                # each list of names, judged by the clause it stands in (0.82.26 put "West/North pre-2005 steel"
                # in a heading for "Central/North", because "the 5 worst DRS" and "the loss" were in the same
                # sentence: the steel is in Central and North)
                for hs, cs, ce, said in _clauses(part, find):
                    names = list(dict.fromkeys(lower[k.lower()] for k in said))
                    clause, led = part[cs:ce], part[hs:ce]
                    if len(names) < 2 or len(names) == len(order) or not _claims(led, ranks) \
                            or sum(1 for mt in find.finditer(clause)
                                   if _OWN_PCT.match(clause[mt.end():mt.end() + 24])) >= 2:
                        continue    # nothing singled out as where the loss is, or each listed with its own figure
                    # Put right only where the names' own clause makes the claim: one made further back in the
                    # sentence may govern this list or another. "The highest absolute loss and the highest rate" is
                    # judged by the amount, and only said: which names would hold both is not a matter of
                    # arithmetic. Nor is a name with its own figure beside it ("Central (2.53 MMSCM)"): another name
                    # would take a figure that is not its own
                    both = not _claims(clause, ranks) or bool(_ABS.search(clause) and _RATE.search(clause)) or any(
                        _FIGURED.match(clause, mt.end()) for mt in find.finditer(clause))
                    by = by_rate if _RATE.search(clause) and by_rate and not _ABS.search(clause) else order
                    want = by[:len(names)]
                    if set(names) == set(want):
                        continue
                    # what to write instead, where it is a matter of names: the ones that do not belong give way
                    # to the ones that do, in this clause and nowhere else
                    wrong, missing = [k for k in names if k not in want], [k for k in want if k not in names]
                    new = clause
                    for w, m in zip(wrong, missing, strict=True):
                        new = re.sub(rf"(?<!\w){re.escape(w)}(?!\w)", m, new, flags=re.I)
                    at = None if both else (start + cs, start + ce)
                    if by is by_rate:
                        top = ", ".join(f"{k} {rates[k]:.2f}%" for k in by[:len(names) + 1])
                        add(i, f"By {g['column']} the data's highest rates ({g['measure']} as a share) are {top}; "
                               f"the line names {', '.join(names)}", at, None if both else new)
                    else:
                        top = ", ".join(f"{k} {g['sums'][k] / 1e6:,.2f} million SCM" for k in by[:len(names) + 1])
                        add(i, f"By {g['column']} the data's largest ({g['measure']}) are {top}; the line names "
                               f"{', '.join(names)}", at, None if both else new)
    return out


def group_problems(text: str, groups: list[dict]) -> list[str]:
    """What `group_checks` found, in words."""
    return list(dict.fromkeys(p["msg"] for p in group_checks(text, groups)))
