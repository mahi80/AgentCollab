"""A Markdown document as something to hand a client: a PowerPoint deck or a PDF.

Each `##` section of the document becomes a slide (or several, when it is long); its first section, the
recommendation of a consulting answer, opens the deck in large type. Tables are real tables, lists are lists, bold
stays bold. A mermaid diagram cannot be drawn without a browser, so the deck says where it is shown.
"""
from __future__ import annotations

import io
import re
import time
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from markdown_it import MarkdownIt

FONTS = Path(__file__).parent / "static" / "fonts"
INK, MUTED, ACCENT, RULE, TINT = "1B2230", "5B6474", "0E5C63", "D5DBE3", "EEF3F4"
KINDS = {"pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
         "pdf": "application/pdf"}
SWAP = {"₹": "Rs ", "→": "->", "←": "<-", "✓": "yes", "✗": "no", "≥": ">=", "≤": "<=", "≈": "~", "…": "..."}
ROWS = 9            # table rows on one slide, the head not counted
CHARS = 900         # text on one slide before it goes on to the next


@dataclass
class Block:
    kind: str                                   # para, bullet, number, table, code, diagram, heading
    runs: list = field(default_factory=list)    # [(text, bold, italic)] for text blocks
    rows: list = field(default_factory=list)    # [[cell text]] for a table, the head first
    level: int = 0
    text: str = ""
    n: int = 0                                  # its number, in a numbered list

    def plain(self) -> str:
        return "".join(r[0] for r in self.runs) or self.text


@dataclass
class Section:
    title: str
    blocks: list = field(default_factory=list)
    notes: str = ""                             # "Notes: ..." paragraphs: what the presenter says, not on the slide


def _runs(inline) -> list:
    out, bold, italic = [], False, False
    for t in inline.children or []:
        if t.type == "strong_open":
            bold = True
        elif t.type == "strong_close":
            bold = False
        elif t.type == "em_open":
            italic = True
        elif t.type == "em_close":
            italic = False
        elif t.type in ("text", "code_inline"):
            out.append((t.content, bold, italic))
        elif t.type in ("softbreak", "hardbreak"):
            out.append((" ", bold, italic))
    return out


def parse(text: str) -> tuple[str, list[Section]]:
    """The document's title (its `#` heading, if any) and its sections, each with its blocks in order."""
    text = re.sub(r"\n(?=Notes:)", "\n\n", text.replace("\r\n", "\n"))   # a notes line ends the list above it
    tokens = MarkdownIt("commonmark").enable("table").parse(text)
    title, sections = "", [Section("")]
    lists: list[list] = []                      # [kind, how many so far] for each list we are in
    i = 0
    while i < len(tokens):
        t = tokens[i]
        if t.type == "heading_open":
            words = "".join(r[0] for r in _runs(tokens[i + 1])).strip()
            if t.tag == "h1" and not title:
                title = words
            elif t.tag in ("h1", "h2"):
                sections.append(Section(words))
            else:
                sections[-1].blocks.append(Block("heading", runs=[(words, True, False)]))
            i += 3
            continue
        if t.type in ("bullet_list_open", "ordered_list_open"):
            lists.append(["number" if t.type.startswith("ordered") else "bullet", int(t.attrGet("start") or 1) - 1])
        elif t.type in ("bullet_list_close", "ordered_list_close"):
            lists.pop()
        elif t.type == "inline" and tokens[i - 1].type == "paragraph_open":
            words = "".join(r[0] for r in _runs(t)).strip()
            if not lists and words[:6].lower() == "notes:":
                sections[-1].notes = (sections[-1].notes + "\n" + words[6:].strip()).strip()
                i += 1
                continue
            kind, n = (lists[-1][0], lists[-1][1] + 1) if lists else ("para", 0)
            if lists and tokens[i - 2].type == "list_item_open":
                lists[-1][1] = n
            sections[-1].blocks.append(Block(kind, runs=_runs(t), level=max(0, len(lists) - 1), n=n))
        elif t.type == "fence":
            lang = (t.info or "").strip().split(" ")[0]
            sections[-1].blocks.append(Block("diagram" if lang == "mermaid" else "code", text=t.content.rstrip()))
        elif t.type == "table_open":
            rows, row = [], None
            while tokens[i].type != "table_close":
                if tokens[i].type == "tr_open":
                    row = []
                elif tokens[i].type == "inline" and row is not None:
                    row.append("".join(r[0] for r in _runs(tokens[i])).strip())
                elif tokens[i].type == "tr_close":
                    rows.append(row)
                i += 1
            sections[-1].blocks.append(Block("table", rows=rows))
        i += 1
    return title, [s for s in sections if s.title or s.blocks]


def _pages(section: Section) -> list[list[Block]]:
    """A section cut into slides: text until about CHARS, a table on a slide of its own, cut every ROWS rows."""
    pages, page, used = [], [], 0
    for b in section.blocks:
        if b.kind == "table":
            if page:
                pages.append(page)
            head, body = b.rows[0], b.rows[1:] or [[""] * len(b.rows[0])]
            pages += [[Block("table", rows=[head, *body[k:k + ROWS]])] for k in range(0, len(body), ROWS)]
            page, used = [], 0
            continue
        size = len(b.plain()) + 60
        if page and used + size > CHARS:
            pages.append(page)
            page, used = [], 0
        page.append(b)
        used += size
    if page:
        pages.append(page)
    return pages or [[]]


def _rgb(hexa: str):
    from pptx.dml.color import RGBColor
    return RGBColor.from_string(hexa)


def pptx(name: str, text: str, project: str = "", when: str = "") -> bytes:
    """The document as a 16:9 PowerPoint deck."""
    from pptx import Presentation
    from pptx.util import Emu, Pt

    title, sections = parse(text)
    deck = Presentation()
    deck.slide_width, deck.slide_height = Emu(12192000), Emu(6858000)
    blank = deck.slide_layouts[6]
    W, H, M = 12192000, 6858000, 640000
    count = [0]

    def box(slide, x, y, w, h):
        tf = slide.shapes.add_textbox(Emu(x), Emu(y), Emu(w), Emu(h)).text_frame
        tf.word_wrap = True
        return tf

    def put(p, runs, size, color=INK, bold=None):
        for words, b, it in runs:
            r = p.add_run()
            r.text = words
            r.font.size, r.font.bold, r.font.italic = Pt(size), b if bold is None else bold, it
            r.font.color.rgb = _rgb(color)
            r.font.name = "Calibri"

    def frame(heading: str):
        count[0] += 1
        s = deck.slides.add_slide(blank)
        bar = s.shapes.add_shape(1, Emu(0), Emu(0), Emu(120000), Emu(H))
        bar.fill.solid()
        bar.fill.fore_color.rgb = _rgb(ACCENT)
        bar.line.fill.background()
        put(box(s, M, 360000, W - 2 * M, 800000).paragraphs[0], [(heading, True, False)], 28)
        foot = box(s, M, H - 460000, W - 2 * M, 300000).paragraphs[0]
        put(foot, [(f"{project + ' · ' if project else ''}{name}   {count[0]}", False, False)], 10, MUTED)
        return s

    # the cover
    s = deck.slides.add_slide(blank)
    count[0] += 1
    bg = s.shapes.add_shape(1, Emu(0), Emu(0), Emu(W), Emu(H))
    bg.fill.solid()
    bg.fill.fore_color.rgb = _rgb(ACCENT)
    bg.line.fill.background()
    put(box(s, M, 2200000, W - 2 * M, 1600000).paragraphs[0], [(title or name, True, False)], 40, "FFFFFF")
    put(box(s, M, 4000000, W - 2 * M, 600000).paragraphs[0],
        [(" · ".join(x for x in (project, when) if x), False, False)], 16, "D7E7E8")

    first = True
    for sec in sections:
        for n, page in enumerate(_pages(sec)):
            s = frame(sec.title + (" (continued)" if n else "") if sec.title else name)
            if sec.notes and not n:
                s.notes_slide.notes_text_frame.text = sec.notes
            big = first and not n and all(b.kind == "para" for b in page)
            if any(b.kind == "table" for b in page):
                rows = page[0].rows
                cols = max(len(r) for r in rows)
                shape = s.shapes.add_table(len(rows), cols, Emu(M), Emu(1300000), Emu(W - 2 * M),
                                           Emu(min(4700000, 420000 * len(rows))))
                for r, row in enumerate(rows):
                    for c in range(cols):
                        cell = shape.table.cell(r, c)
                        cell.text = ""
                        put(cell.text_frame.paragraphs[0], [(row[c] if c < len(row) else "", r == 0, False)],
                            14 if len(rows) > 6 else 16, "FFFFFF" if r == 0 else INK)
                        cell.fill.solid()
                        cell.fill.fore_color.rgb = _rgb(ACCENT if r == 0 else ("FFFFFF" if r % 2 else TINT))
                continue
            tf = box(s, M, 1300000, W - 2 * M, H - 2000000)
            p = tf.paragraphs[0]
            for k, b in enumerate(page):
                if k:
                    p = tf.add_paragraph()
                p.space_after = Pt(8)
                if b.kind in ("code", "diagram"):
                    words = "Diagram: open the online version of this document to see it drawn." \
                        if b.kind == "diagram" else b.text
                    put(p, [(words, False, b.kind == "diagram")], 14, MUTED)
                    continue
                lead = "•  " if b.kind == "bullet" else (f"{b.n}.  " if b.kind == "number" else "")
                p.level = min(b.level, 4)
                put(p, ([(lead, False, False)] if lead else []) + b.runs,
                    28 if big else (22 if b.kind == "heading" else 20), ACCENT if b.kind == "heading" else INK)
            first = False
    out = io.BytesIO()
    deck.save(out)
    return out.getvalue()


@lru_cache(maxsize=1)
def _glyphs() -> frozenset:
    from fontTools.ttLib import TTFont
    return frozenset(TTFont(FONTS / "Figtree-Regular.ttf").getBestCmap())


def _fit(words: str) -> str:
    """Only what the PDF's font can draw: a few signs in words, anything else (an emoji) left out."""
    have = _glyphs()
    out = []
    for ch in words:
        if ord(ch) in have or ch in "\n\t":
            out.append(ch)
        elif ch in SWAP:
            out.append(SWAP[ch])
    return "".join(out)


def pdf(name: str, text: str, project: str = "", when: str = "") -> bytes:
    """The document as an A4 PDF, a section to a page or more, in the hub's own typeface."""
    from fpdf import FPDF
    from fpdf.fonts import FontFace

    title, sections = parse(text)
    doc = FPDF(format="A4")
    doc.add_font("Figtree", "", str(FONTS / "Figtree-Regular.ttf"))
    doc.add_font("Figtree", "B", str(FONTS / "Figtree-Bold.ttf"))
    doc.add_font("Figtree", "I", str(FONTS / "Figtree-Regular.ttf"))
    doc.add_font("Figtree", "BI", str(FONTS / "Figtree-Bold.ttf"))
    doc.set_margins(20, 20, 20)
    doc.set_auto_page_break(True, 20)
    ink, muted, accent = (tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)) for h in (INK, MUTED, ACCENT))
    doc.set_title(_fit(title or name))
    doc.set_creator("AgentCollab")

    def footer():
        if doc.page_no() == 1:
            return
        doc.set_y(-14)
        doc.set_font("Figtree", "", 8)
        doc.set_text_color(*muted)
        doc.cell(0, 6, _fit(f"{project + ' · ' if project else ''}{name}   {doc.page_no()}"), align="R")

    doc.footer = footer
    doc.add_page()
    doc.set_fill_color(*accent)
    doc.rect(0, 0, 210, 297, "F")
    doc.set_xy(20, 110)
    doc.set_text_color(255, 255, 255)
    doc.set_font("Figtree", "B", 28)
    doc.multi_cell(170, 12, _fit(title or name))
    doc.set_font("Figtree", "", 13)
    doc.ln(4)
    doc.multi_cell(170, 7, _fit(" · ".join(x for x in (project, when) if x)))

    doc.add_page()
    for k, sec in enumerate(sections):
        if k:
            doc.ln(6)
            if doc.get_y() > 230:
                doc.add_page()
        doc.set_text_color(*ink)
        if sec.title:
            doc.set_font("Figtree", "B", 18)
            doc.multi_cell(0, 9, _fit(sec.title))
            doc.set_draw_color(*accent)
            doc.set_line_width(0.6)
            doc.line(20, doc.get_y() + 1, 50, doc.get_y() + 1)
            doc.ln(5)
        for b in sec.blocks:
            doc.set_text_color(*ink)
            if b.kind == "table":
                doc.set_font("Figtree", "", 9)
                doc.set_fill_color(238, 243, 244)
                cols = max(len(r) for r in b.rows)
                with doc.table(headings_style=FontFace(emphasis="BOLD", color=(255, 255, 255), fill_color=accent),
                               cell_fill_color=(238, 243, 244), cell_fill_mode="ROWS", line_height=5.5,
                               padding=1.5) as table:
                    for r in b.rows:
                        row = table.row()
                        for c in range(cols):
                            row.cell(_fit(r[c] if c < len(r) else ""))
                doc.ln(4)
                continue
            if b.kind in ("code", "diagram"):
                doc.set_font("Figtree", "I", 9)
                doc.set_text_color(*muted)
                doc.multi_cell(0, 5, _fit("Diagram: open the online version of this document to see it drawn."
                                          if b.kind == "diagram" else b.text))
                doc.ln(3)
                continue
            size = 12 if b.kind == "heading" else 10.5
            indent = 20 + (5 + 5 * b.level if b.kind in ("bullet", "number") else 0)
            doc.set_x(indent)
            if b.kind in ("bullet", "number"):
                doc.set_font("Figtree", "", size)
                doc.set_x(indent - 4)
                doc.write(5.5, "•  " if b.kind == "bullet" else f"{b.n}. ")
            doc.set_left_margin(indent)
            for words, bold, italic in b.runs:
                doc.set_font("Figtree", ("B" if bold or b.kind == "heading" else "") + ("I" if italic else ""), size)
                if b.kind == "heading":
                    doc.set_text_color(*accent)
                doc.write(5.5, _fit(words))
            doc.set_left_margin(20)
            doc.ln(8 if b.kind in ("para", "heading") else 6.5)
    return bytes(doc.output())


def export(as_: str, name: str, text: str, project: str = "", when: float | None = None) -> tuple[bytes, str, str]:
    """(the file, its media type, its file name) for `pptx` or `pdf`."""
    if as_ not in KINDS:
        raise ValueError("export as pptx or pdf")
    day = time.strftime("%d %B %Y", time.gmtime(when or time.time()))
    data = (pptx if as_ == "pptx" else pdf)(name, text, project, day)
    stem = re.sub(r"[^\w .-]+", "", name).strip()[:80] or "document"
    return data, KINDS[as_], f"{stem}.{as_}"
