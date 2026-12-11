"""Text extraction for project artifacts so agents can read them: BRDs, review docs, emails, notes, decks.

Dependency-free for docx/pptx/xlsx/eml/text (Office files are zip + XML; we pull text runs with regexes rather
than parsing untrusted XML). PDF uses pypdf (a scanned PDF is pictures: it has no text to read).
"""

from __future__ import annotations

import email
import email.policy
import html
import io
import re
import zipfile

MAX_TEXT = 400_000
TEXT_EXTS = ("md", "txt", "csv", "json", "yaml", "yml", "rst", "py", "sql", "xml", "")
_TAG = re.compile(r"<[^>]+>")


def _xml_runs(xml: str, tag: str) -> str:
    """Join the text of <tag>…</tag> runs, with paragraph breaks."""
    xml = re.sub(r"</(?:w|a):p>", "\n", xml)
    parts = re.findall(rf"<{tag}(?:\s[^>]*)?>(.*?)</{tag}>|(\n)", xml, flags=re.S)
    text = "".join(html.unescape(a) if a else b for a, b in parts)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _zip(data: bytes) -> zipfile.ZipFile:
    zf = zipfile.ZipFile(io.BytesIO(data))
    if sum(i.file_size for i in zf.infolist()) > 200_000_000:  # zip bomb guard
        raise ValueError("archive too large when uncompressed")
    return zf


def _docx(data: bytes) -> str:
    with _zip(data) as zf:
        return _xml_runs(zf.read("word/document.xml").decode("utf8", "replace"), "w:t")


def _pptx(data: bytes) -> str:
    with _zip(data) as zf:
        slides = sorted((n for n in zf.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)),
                        key=lambda n: int(re.findall(r"\d+", n)[-1]))
        out = []
        for i, n in enumerate(slides, 1):
            out.append(f"--- Slide {i} ---\n" + _xml_runs(zf.read(n).decode("utf8", "replace"), "a:t"))
            notes = n.replace("slides/slide", "notesSlides/notesSlide")
            if notes in zf.namelist():
                out.append("Notes: " + _xml_runs(zf.read(notes).decode("utf8", "replace"), "a:t"))
        return "\n".join(out)


_CELL = re.compile(r"<c\b([^>]*?)(?:/>|>(.*?)</c>)", re.S)
_ROW = re.compile(r"<row\b[^>]*>(.*?)</row>", re.S)
MAX_ROWS = 5000                     # a sheet's rows read; past it, the rest is counted, not listed


def _col(ref: str) -> int:
    n = 0
    for ch in re.match(r"[A-Z]*", ref).group():
        n = n * 26 + ord(ch) - 64
    return n - 1


def _xlsx(data: bytes) -> str:
    """Every sheet, as rows of cells separated by " | ": text, numbers and dates as stored (a date is Excel's
    day number unless the cell holds text). The workbook's own names for the sheets head each one."""
    with _zip(data) as zf:
        names = zf.namelist()
        shared = []
        if "xl/sharedStrings.xml" in names:
            for si in re.findall(r"<si>(.*?)</si>", zf.read("xl/sharedStrings.xml").decode("utf8", "replace"), re.S):
                shared.append(html.unescape("".join(re.findall(r"<t(?:\s[^>]*)?>(.*?)</t>", si, re.S))))
        book = zf.read("xl/workbook.xml").decode("utf8", "replace") if "xl/workbook.xml" in names else ""
        rels = zf.read("xl/_rels/workbook.xml.rels").decode("utf8", "replace") \
            if "xl/_rels/workbook.xml.rels" in names else ""
        targets = dict(re.findall(r'<Relationship\b[^>]*?Id="([^"]+)"[^>]*?Target="([^"]+)"', rels)) | dict(
            (i, t) for t, i in re.findall(r'<Relationship\b[^>]*?Target="([^"]+)"[^>]*?Id="([^"]+)"', rels))
        sheets = []
        for tag in re.findall(r"<sheet\b[^>]*/?>", book):
            name = html.unescape((re.search(r'name="([^"]*)"', tag) or [None, "?"])[1])
            rid = (re.search(r'r:id="([^"]*)"', tag) or [None, ""])[1]
            target = targets.get(rid, "")
            path = target.lstrip("/") if target.startswith("/") else "xl/" + target
            if path in names:
                sheets.append((name, path))
        if not sheets:
            sheets = [(n.rsplit("/", 1)[-1][:-4], n) for n in sorted(names)
                      if re.match(r"xl/worksheets/sheet\d+\.xml$", n)]
        out = []
        for name, path in sheets:
            xml = zf.read(path).decode("utf8", "replace")
            rows = _ROW.findall(xml)
            lines = []
            for body in rows[:MAX_ROWS]:
                cells: dict[int, str] = {}
                for attrs, inner in _CELL.findall(body):
                    ref = (re.search(r'r="([A-Z]+)\d+"', attrs) or [None, "A"])[1]
                    kind = (re.search(r't="([^"]+)"', attrs) or [None, ""])[1]
                    inner = inner or ""
                    v = re.search(r"<v>(.*?)</v>", inner, re.S)
                    if kind == "s" and v:
                        i = int(v.group(1))
                        val = shared[i] if i < len(shared) else ""
                    elif kind == "inlineStr":
                        val = "".join(re.findall(r"<t(?:\s[^>]*)?>(.*?)</t>", inner, re.S))
                    else:
                        val = v.group(1) if v else ""
                    if val != "":
                        cells[_col(ref)] = html.unescape(val).replace("\n", " ").strip()
                if cells:
                    lines.append(" | ".join(cells.get(i, "") for i in range(max(cells) + 1)))
            more = f"\n({len(rows) - MAX_ROWS} more rows not listed)" if len(rows) > MAX_ROWS else ""
            out.append(f"--- Sheet {name} ({len(rows)} rows) ---\n" + "\n".join(lines) + more)
        return "\n\n".join(out)


_SHEET = re.compile(r"^--- Sheet (.+?) \((\d+) rows\) ---$", re.M)
_UNIT = re.compile(r"\(([^)]+)\)\s*$")


def _num(v: str) -> float | None:
    try:
        return float(v.replace(",", ""))
    except ValueError:
        return None


def _fmt(x: float) -> str:
    x = round(x, 6)     # the same sum added up in another order is the same number: 171.5, not 171.49999999999997
    return f"{x:,.0f}" if abs(x) >= 100 else f"{x:,.2f}"


BIG = 30         # a grouping of more kinds than this is shown by its largest only
SHOWN = 20       # how many of them
RATED = 10       # and how many of the highest rates
MARKS = 12       # a column of at most this many kinds marks each row ("Above 1%": Yes or No; a pipe's material)
WITHIN = 5       # how many of a long grouping are shown for each of what they sit in (the stations of each zone)
UNDER = 15       # and for each kind of a mark with two or three kinds (the stations with the most hours on steel)
CELLS = 40       # two marks are set against each other while they make no more cells than this
# a column that says when: its kinds are a run of time, not kinds of thing, and are not crossed with the marks
_WHEN = re.compile(r"^(?:months?|dates?|years?|weeks?|days?|quarters?|periods?|fy|financial year)\b", re.I)
_A_WHEN = re.compile(r"^(?:\d{4}[-/]\d{1,2}(?:[-/]\d{1,2})?|(?:Q[1-4]|FY)[ -]?\d{2,4}|[A-Za-z]{3,9}[ -]\d{2,4})$")
_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}(?:[T ][\d:.]+Z?)?$")


def group_sums(text: str) -> list[dict]:
    """The by-group sums `table_summary` writes, as data, for checking what a model says about the groups:
    {"sheet", "column", "unit", "measure", "total", "sums": {group: value}, "rates": {group: %}, "within"} with the
    measure the groups are ranked by (the difference of a same-unit pair when the sheet has one, else its first
    total), largest first. `rates`: the difference as a share of what it is the difference from. `within`: for a
    long grouping, what else the sheet says one thing about for each (a station's zone)."""
    got: list[dict] = []
    table_summary(text, got)
    return got


def sheet_totals(text: str) -> list[dict]:
    """Each sheet's column totals, as data: {"sheet", "name", "unit", "total"}; a difference also says what it
    is the difference from ("of") and that column's total ("base")."""
    got: list[dict] = []
    table_summary(text, totals=got)
    return got


def table_summary(text: str, collect: list | None = None, totals: list | None = None) -> str:
    """Totals computed from every row of each sheet in an extracted workbook (the text `_xlsx` makes): column
    totals, the difference of two columns in the same unit, and those by each grouping column; of a long grouping
    its largest, with what share of the whole they hold. A column of rates is not added up: its range, its rows'
    average and its highest are given. A sheet with nothing to add up (a meter's last calibration, the error found
    and whether that is above 1%) is counted instead, by what marks its rows; and where it has one row for each of
    what another sheet's sums are grouped by, those sums are split by its marks ("the 41 stations marked Yes hold
    39.9% of the difference"). A model given only the first rows of a long sheet invents its sums; these are the
    sums. Empty when the text holds no sheets."""
    out: list[list[str]] = []
    facts: list[dict] = []      # a sheet's sums by a grouping, kept to be set against another sheet's marks
    marked: list[dict] = []     # a sheet with one row for each of something, and what marks each
    marks = list(_SHEET.finditer(text or ""))
    for k, m in enumerate(marks):
        body = text[m.end():marks[k + 1].start() if k + 1 < len(marks) else len(text)].strip().splitlines()
        rows = [r.split(" | ") for r in body if r and not r.startswith("(")]
        if len(rows) < 6:
            continue
        head, data = rows[0], rows[1:]
        width = len(head)
        cols = [[r[i] if i < len(r) else "" for r in data] for i in range(width)]
        nums = [i for i in range(width) if sum(_num(v) is not None for v in cols[i] if v) >= 0.9 * max(
            1, sum(1 for v in cols[i] if v)) and any(cols[i])]
        sums = [i for i in nums if "%" not in head[i]]
        rates = [i for i in nums if i not in sums]
        kinds_of = {g: {v for v in cols[g] if v} for g in range(width) if g not in nums}
        # what the sheet has one row for (a station, a month), and what marks each row
        one_each = next((g for g, kinds in kinds_of.items() if len(kinds) == len(data) and all(cols[g])), None)
        marking = [g for g, kinds in kinds_of.items() if 2 <= len(kinds) <= min(MARKS, len(data) / 2) and g != one_each]
        days = [g for g, kinds in kinds_of.items() if len(kinds) > MARKS and g != one_each
                and sum(bool(_DAY.match(v)) for v in cols[g] if v) >= 0.9 * sum(1 for v in cols[g] if v)]
        if one_each is not None and marking:
            marked.append({"sheet": m.group(1), "column": head[one_each], "block": len(out),
                           "marks": {head[g]: {r[one_each]: r[g] for r in data if g < len(r) and r[g]}
                                     for g in marking}})

        def of_rates(rates=rates, cols=cols, head=head, data=data, one_each=one_each, kinds_of=kinds_of) -> list[str]:
            """A column of rates: from its lowest to its highest, its rows' average, and of a long sheet its
            highest. Nothing of it is a sum, and its average is of the rows, whatever their weight."""
            got = []
            tag = next((g for g, kinds in kinds_of.items()
                        if g != one_each and 2 <= len(kinds) <= min(BIG, len(data) / 2)), None)

            def named(j: int, with_tag: bool = False) -> str:
                if one_each is None:
                    return ""
                return (data[j][one_each] + (f" ({head[tag]} {data[j][tag]})" if with_tag and tag is not None
                                             and tag < len(data[j]) and data[j][tag] else ""))
            for i in rates:
                vals = [(v, j) for j, c in enumerate(cols[i]) if (v := _num(c)) is not None]
                if len(vals) < 2:
                    continue
                vals.sort(key=lambda vj: (-vj[0], vj[1]))
                just = sorted(v for v, _ in vals)
                mid = just[len(just) // 2] if len(just) % 2 else (just[len(just) // 2 - 1] + just[len(just) // 2]) / 2
                lo, hi = vals[-1], vals[0]
                got.append(f"{head[i]} (a rate: not added up): from {lo[0]:,.2f}"
                           + (f" ({named(lo[1])})" if one_each is not None else "") + f" to {hi[0]:,.2f}"
                           + (f" ({named(hi[1])})" if one_each is not None else "")
                           + f"; the rows' plain average {sum(just) / len(just):,.2f}, their median {mid:,.2f}")
                if one_each is not None and len(vals) > BIG:
                    got.append(f"  The {RATED} highest {head[i]}: "
                               + "; ".join(f"{named(j, True)} {v:,.2f}" for v, j in vals[:RATED]))
            return got

        def of_days(days=days, cols=cols, head=head) -> list[str]:
            return [f"{head[g]}: from {min(v for v in cols[g] if _DAY.match(v))[:10]} to "
                    f"{max(v for v in cols[g] if _DAY.match(v))[:10]}" for g in days]
        if not sums:
            # nothing to add up: the sheet is counted, by what marks its rows, with its rates' averages beside
            if not rates and not marking:
                continue
            lines = [f"Sheet {m.group(1)}, computed from all {len(data):,} data rows"
                     + (f" (one for each {head[one_each]})" if one_each is not None else "")
                     + ". It has no column to add up: its rows are counted."] + of_days() + of_rates()
            for g, kinds in kinds_of.items():
                if g == one_each or not 2 <= len(kinds) <= min(BIG, len(data) / 2):
                    continue        # a column whose every row says something else marks nothing: words, not kinds
                per: dict[str, list[int]] = {}
                for j, r in enumerate(data):
                    if g < len(r) and r[g]:
                        per.setdefault(r[g], []).append(j)

                def about(js: list[int], g=g, marking=marking, rates=rates, cols=cols, head=head,
                          kinds_of=kinds_of) -> str:
                    bits = [f"rows {len(js)}"]
                    for i in rates:
                        got = [v for j in js if (v := _num(cols[i][j])) is not None]
                        if got:
                            bits.append(f"{head[i]} average {sum(got) / len(got):,.2f}")
                    for f in marking:
                        if f == g or len(kinds_of[f]) > len(kinds_of[g]):
                            continue    # zones within "Yes" say again what "Yes" within each zone has said
                        seen: dict[str, int] = {}
                        for j in js:
                            if cols[f][j]:
                                seen[cols[f][j]] = seen.get(cols[f][j], 0) + 1
                        bits.append(f"{head[f]}: " + ", ".join(f"{v} {n}" for v, n in sorted(
                            seen.items(), key=lambda kv: (-kv[1], kv[0]))))
                    return ", ".join(bits)
                lines.append(f"By {head[g]}, most rows first: " + "; ".join(
                    f"{key}: {about(js)}" for key, js in sorted(per.items(), key=lambda kv: (-len(kv[1]), kv[0]))))
            out.append(lines)
            continue
        units: dict[str, list[int]] = {}
        for i in sums:
            if (u := _UNIT.search(head[i])):
                units.setdefault(u.group(1), []).append(i)
        pair = next((v[:2] for v in units.values() if len(v) == 2), None)

        def values(r: list[str], sums=sums, pair=pair) -> list[float]:
            def cell(i: int) -> float:
                return (_num(r[i]) or 0.0) if i < len(r) else 0.0
            got = [cell(i) for i in sums]
            if pair:
                got.append(cell(pair[0]) - cell(pair[1]))
            return got
        names = [head[i] for i in sums] + (["difference"] if pair else [])
        total = [sum(x) for x in zip(*(values(r) for r in data), strict=True)]
        if totals is not None:
            for n, t, i in zip(names, total, [*sums, *([pair[0]] if pair else [])], strict=True):
                u = _UNIT.search(head[i])
                totals.append({"sheet": m.group(1), "name": n, "unit": u.group(1) if u else "", "total": t})
            if pair:        # what the difference is the difference from, and that column's total
                totals[-1].update(of=head[pair[0]], base=total[sums.index(pair[0])])
        lines = [f"Sheet {m.group(1)}, computed from all {len(data):,} data rows. Totals: "
                 + "; ".join(f"{n} {_fmt(t)}" for n, t in zip(names, total, strict=True))
                 + (f" (difference = {head[pair[0]]} − {head[pair[1]]}, "
                    f"{100 * total[-1] / total[sums.index(pair[0])]:.2f}% of {head[pair[0]]})"
                    if pair and total[sums.index(pair[0])] else "")]
        # what one row of each such column runs from and to: a total does not say that the longest repair took 8.4
        # hours, and an answer said that "repair hours exceed 24 h for several leaks"
        each = []
        for i in sums:
            vals = [(v, j) for j, c in enumerate(cols[i]) if (v := _num(c)) is not None]
            if len(vals) > 1:
                lo, hi = min(vals), max(vals, key=lambda vj: (vj[0], -vj[1]))
                whole = all(v == int(v) for v, _ in vals)       # a count of meters is "5", not "5.00"
                each.append(f"{head[i]} from " + (f"{lo[0]:,.0f}" if whole else _fmt(lo[0]))
                            + (f" ({data[lo[1]][one_each]})" if one_each is not None else "")
                            + " to " + (f"{hi[0]:,.0f}" if whole else _fmt(hi[0]))
                            + (f" ({data[hi[1]][one_each]})" if one_each is not None else "")
                            + f", average {_fmt(sum(v for v, _ in vals) / len(vals))}")
        if each:
            lines.append("Each row: " + "; ".join(each))
        lines += of_days() + of_rates()
        for g in range(width):
            if g in nums:
                continue
            kinds = {v for v in cols[g] if v}
            if not 2 <= len(kinds) <= 1000 or len(kinds) > len(data) / 2:
                continue
            by: dict[str, list[float]] = {}
            many: dict[str, int] = {}
            for r in data:
                key = r[g] if g < len(r) else ""
                if key:
                    by[key] = [a + b for a, b in zip(by.get(key, [0.0] * len(names)), values(r), strict=True)]
                    many[key] = many.get(key, 0) + 1
            rank = len(names) - 1 if pair else 0   # by the difference when there is one, else the first total
            order = sorted(by.items(), key=lambda kv: -kv[1][rank])
            long = len(order) > BIG
            facts.append({"sheet": m.group(1), "column": head[g], "head": head, "by": by, "rank": rank,
                          "base": sums.index(pair[0]) if pair else None, "total": total[rank],
                          "measure": names[rank], "of": head[pair[0]] if pair else ""})
            inside: dict[str, dict[str, str]] = {}
            if long:        # what a long grouping's members each sit in, where the sheet says one thing for each
                for h in range(width):
                    if h == g or h in nums:
                        continue
                    seen: dict[str, set] = {}
                    for r in data:
                        if g < len(r) and h < len(r) and r[g] and r[h]:
                            seen.setdefault(r[g], set()).add(r[h])
                    if seen and all(len(v) == 1 for v in seen.values()) \
                            and 2 <= len({next(iter(v)) for v in seen.values()}) <= BIG:
                        inside[head[h]] = {k: next(iter(v)) for k, v in seen.items()}
            if collect is not None:
                u = _UNIT.search(head[pair[0] if pair else sums[0]])
                base = sums.index(pair[0]) if pair else -1
                collect.append({"sheet": m.group(1), "column": head[g], "unit": u.group(1) if u else "",
                                "measure": names[rank], "total": total[rank],
                                "sums": {k: v[rank] for k, v in order},
                                "rates": {k: 100 * v[rank] / v[base] for k, v in order if pair and v[base]},
                                "within": inside})
            top = order[:SHOWN] if long else order
            tag = next(iter(inside), "")
            lines.append(f"By {head[g]}" + (f" (the {len(top)} largest of {len(order)} by {names[rank]}"
                                            + (f", each with its {tag}" if tag else "") + ")"
                                            if long else f", largest {names[rank]} first")
                         + ": " + "; ".join(key + (f" ({tag} {inside[tag].get(key, '?')})" if tag else "")
                                            + f": rows {many[key]}, " + ", ".join(
                             f"{n} {_fmt(v)}" + (f" ({100 * v / x[sums.index(pair[0])]:.2f}%)"
                                                 if pair and n == names[-1] and x[sums.index(pair[0])] else "")
                             for n, v in zip(names, x, strict=True)) for key, x in top))
            if long and total[rank] > 0:    # how much of the whole the largest hold: nobody need guess it
                lines.append("  Of the whole " + names[rank] + ": " + ", ".join(
                    f"the {k} largest hold {100 * sum(v[rank] for _, v in order[:k]) / total[rank]:.1f}%"
                    for k in (5, 10, 15, 20) if k < len(order)))
            if long and pair:   # and the highest rates: a ranking by rate cannot be made from the largest alone
                base = sums.index(pair[0])
                rated = sorted(((k, 100 * v[rank] / v[base], v[rank]) for k, v in order if v[base] > 0),
                               key=lambda r: -r[1])[:RATED]
                lines.append(f"  The {len(rated)} highest rates ({names[rank]} as a share of {head[pair[0]]}): "
                             + "; ".join(f"{k}" + (f" ({tag} {inside[tag].get(k, '?')})" if tag else "")
                                         + f" {r:.2f}% ({names[rank]} {_fmt(v)})" for k, r, v in rated))
            if long and tag and total[rank] > 0 and len(set(inside[tag].values())) <= MARKS:
                # and the largest of each: asked for "the top 5 stations of each zone", a writer with the 20
                # largest of all had two or three a zone, and made up the rest
                per: dict[str, list[tuple[str, float]]] = {}
                for key, x in order:
                    per.setdefault(inside[tag].get(key, "?"), []).append((key, x[rank]))
                lines.append(f"  The {WITHIN} largest in each {tag} by {names[rank]}: " + "; ".join(
                    f"{kind}: " + ", ".join(f"{key} {_fmt(v)}" for key, v in members[:WITHIN])
                    for kind, members in per.items()))
        # Two marks at once, and the largest of a long grouping under each kind of a mark. "By Zone" and "By
        # Pipe" side by side do not say how many of a zone's hours are on steel: an answer took two zones' whole
        # hours for their steel ("Central + North zones (steel): 510 hrs (66% of steel hours)", where their steel
        # is 462 of 505), and ranked "the top 15 by steel leak hours" by the hours on every pipe (R23)
        rank = len(names) - 1 if pair else 0
        small = [g for g, kinds in kinds_of.items()
                 if g != one_each and 2 <= len(kinds) <= min(MARKS, len(data) / 2) and not _WHEN.match(head[g])
                 and sum(bool(_A_WHEN.match(v)) for v in kinds) < 0.9 * len(kinds)]

        def crossed(a: int, b: int, data=data, values=values, rank=rank) -> dict[str, dict[str, list[float]]]:
            """For each kind of column `a`, what each kind of column `b` under it comes to: [rows, the sum]."""
            got: dict[str, dict[str, list[float]]] = {}
            for r in data:
                if a < len(r) and b < len(r) and r[a] and r[b]:
                    c = got.setdefault(r[a], {}).setdefault(r[b], [0, 0.0])
                    c[0], c[1] = c[0] + 1, c[1] + values(r)[rank]
            return got
        for x, a in enumerate(small):
            for b in small[x + 1:]:
                got = crossed(a, b)
                cells = [((ka, kb), c) for ka, under in got.items() for kb, c in under.items()]
                if len(kinds_of[a]) * len(kinds_of[b]) > CELLS \
                        or len(cells) <= max(len(kinds_of[a]), len(kinds_of[b])):
                    continue        # too many to read; or one says the other again (each zone in one region)
                lines.append(f"By {head[a]} and {head[b]} (rows, {names[rank]}), largest first: " + "; ".join(
                    f"{ka}, {kb}: {c[0]}, {_fmt(c[1])}" for (ka, kb), c in sorted(cells, key=lambda kc: -kc[1][1])))
        for g, kinds in kinds_of.items():
            if g == one_each or not BIG < len(kinds) <= len(data) / 2:
                continue
            for a in small:
                got = crossed(a, g)
                if sum(len(under) for under in got.values()) <= len(kinds) or total[rank] <= 0:
                    continue        # each sits under one kind only: their largest in each are given above
                n = UNDER if len(kinds_of[a]) <= 3 else WITHIN
                parts = []
                for kind, under in sorted(got.items(), key=lambda ku: -sum(c[1] for c in ku[1].values())):
                    whole = sum(c[1] for c in under.values())
                    top = sorted(under.items(), key=lambda kc: -kc[1][1])[:n]
                    parts.append(f"{kind}: " + ", ".join(f"{key} {_fmt(c[1])}" for key, c in top)
                                 + (f" (these {len(top)} hold {100 * sum(c[1] for _, c in top) / whole:.1f}% of "
                                    f"its {_fmt(whole)})" if whole > 0 and len(top) < len(under) else ""))
                lines.append(f"Under each {head[a]}, the {n} largest {head[g]} by {names[rank]}: " + "; ".join(parts))
        out.append(lines)
    # One sheet's marks against another's sums, where both speak of the same things: the stations a calibration
    # sheet marks "Above 1%", and what the monthly sheet's difference comes to at those stations. The second sheet
    # has no such column, so nobody could have read this off either sheet
    for a in marked:
        for f in facts:
            if f["sheet"] == a["sheet"] or f["column"] != a["column"] or f["total"] <= 0:
                continue
            for name, mark in a["marks"].items():
                both = [key for key in f["by"] if key in mark]
                if name in f["head"] or len(both) < 0.8 * len(f["by"]) or len(both) < 0.8 * len(mark):
                    continue        # that sheet has the column itself; or the two are not about the same things
                split: dict[str, list[str]] = {}
                for key in both:
                    split.setdefault(mark[key], []).append(key)
                rank, base = f["rank"], f["base"]
                parts = []
                for v, keys in sorted(split.items(), key=lambda kv: -sum(f["by"][key][rank] for key in kv[1])):
                    held = sum(f["by"][key][rank] for key in keys)
                    of = sum(f["by"][key][base] for key in keys) if base is not None else 0
                    parts.append(f"the {len(keys)} with {name} {v} hold {_fmt(held)} ({100 * held / f['total']:.1f}% "
                                 "of it" + (f"; {100 * held / of:.2f}% of their {f['of']}" if of > 0 else "") + ")")
                out[a["block"]].append(f"  Set against sheet {f['sheet']} by {a['column']}: of its {f['measure']} "
                                       f"{_fmt(f['total'])}, " + "; ".join(parts))
    return ("--- Sums computed from every row (use these, not sums of the rows shown) ---\n"
            + "\n\n".join("\n".join(lines) for lines in out) + "\n\n") if out else ""


def _eml(data: bytes) -> str:
    msg = email.message_from_bytes(data, policy=email.policy.default)
    head = "\n".join(f"{h}: {msg[h]}" for h in ("From", "To", "Cc", "Date", "Subject") if msg[h])
    body = msg.get_body(preferencelist=("plain", "html"))
    text = body.get_content() if body else ""
    if body and body.get_content_type() == "text/html":
        text = html.unescape(_TAG.sub(" ", text))
    atts = [p.get_filename() for p in msg.iter_attachments() if p.get_filename()]
    return f"{head}\n\n{text.strip()}" + (f"\n\nAttachments: {', '.join(atts)}" if atts else "")


def _pdf(data: bytes) -> str:
    try:
        from pypdf import PdfReader
    except ImportError:
        return "(PDF text extraction needs `pip install pypdf`)"
    reader = PdfReader(io.BytesIO(data))
    return "\n\n".join(f"--- Page {i} ---\n{p.extract_text() or ''}" for i, p in enumerate(reader.pages, 1))


def extract_text(filename: str, data: bytes) -> str:
    """Best-effort plain text of a file, truncated to MAX_TEXT chars. Never raises."""
    ext = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    try:
        if ext == "docx":
            text = _docx(data)
        elif ext == "pptx":
            text = _pptx(data)
        elif ext == "xlsx":
            text = _xlsx(data)
        elif ext == "eml":
            text = _eml(data)
        elif ext == "pdf":
            text = _pdf(data)
        elif ext in ("html", "htm"):
            text = html.unescape(_TAG.sub(" ", data.decode("utf8", "replace")))
        elif ext in TEXT_EXTS or b"\0" not in data[:4096]:
            text = data.decode("utf8", "replace")
        else:
            text = f"(binary .{ext} file: no text extracted)"
    except Exception as e:  # corrupt or unsupported file: say so instead of failing the upload
        text = f"(could not extract text: {e})"
    return text[:MAX_TEXT]
