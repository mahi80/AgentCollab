"""A document as a client deck or a PDF: sections become slides, tables stay tables."""
import io

import httpx
import pytest
from pypdf import PdfReader

from agentcollab import deck

from .conftest import ADMIN

Presentation = pytest.importorskip("pptx", reason="decks need Python 3.11 or newer").Presentation

ANSWER = """# Launch plan

## Recommendation
Launch to **salaried users** first, at 1.2% a transfer. 🚀 Costs ₹30 cr → fine.

## The options on a 2x2
| | Low effort | High effort |
|---|---|---|
| High value | Salaried (1) | Merchants (2) |
| Low value | Students (3) | Rural (discard) |

## Next steps
1. Sign two banks
2. Launch the beta
- a point

```mermaid
flowchart LR
 A-->B
```
"""


def test_sections_become_slides_and_tables_stay_tables():
    title, sections = deck.parse(ANSWER)
    assert title == "Launch plan" and [s.title for s in sections] == ["Recommendation", "The options on a 2x2",
                                                                       "Next steps"]
    steps = sections[2].blocks
    assert [(b.kind, b.n) for b in steps[:2]] == [("number", 1), ("number", 2)] and steps[-1].kind == "diagram"
    data, kind, name = deck.export("pptx", "Consulting: launch", ANSWER, "shop")
    assert name == "Consulting launch.pptx" and kind.endswith("presentationml.presentation")
    slides = Presentation(io.BytesIO(data)).slides
    assert len(slides) == 4                                    # the cover and a slide a section
    texts = ["\n".join(sh.text_frame.text for sh in s.shapes if sh.has_text_frame) for s in slides]
    assert "Launch plan" in texts[0] and "salaried users" in texts[1]
    table = next(sh for sh in slides[2].shapes if sh.has_table).table
    assert table.cell(1, 1).text == "Salaried (1)" and len(table.rows) == 3
    assert "1.  Sign two banks" in texts[3] and "open the online version" in texts[3]


def test_a_long_table_goes_on_over_slides_and_the_pdf_reads():
    rows = "\n".join(f"| r{i} | {i} |" for i in range(25))
    data, _, _ = deck.export("pptx", "Long", f"## Numbers\n| name | n |\n|---|---|\n{rows}\n")
    assert len(Presentation(io.BytesIO(data)).slides) == 1 + 3                  # 9 rows a slide
    pdf, kind, name = deck.export("pdf", "Consulting: launch", ANSWER, "shop")
    assert kind == "application/pdf" and name.endswith(".pdf")
    text = "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)
    assert "Launch to" in text and "Rs 30 cr -> fine" in text and "Merchants (2)" in text


def test_the_app_and_the_api_hand_out_a_document_as_a_deck(hub, admin):
    admin.create_workspace("shop", "mahi80/shop")
    a = admin.add_artifact("Consulting: launch", kind="doc", workspace="shop", text=ANSWER)
    c = httpx.Client(base_url=hub)
    assert c.post("/ui/login", data={"token": ADMIN}).status_code == 303
    r = c.get(f"/app/data/doc/{a['id']}/export", params={"as": "pdf"})
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    assert "Consulting%20launch.pdf" in r.headers["content-disposition"]
    r = httpx.get(f"{hub}/api/artifacts/{a['id']}/export", headers={"X-Agent-Token": ADMIN})
    assert r.status_code == 200 and r.content[:2] == b"PK"                     # a pptx is a zip
    wrong = httpx.get(f"{hub}/api/artifacts/{a['id']}/export?as=doc", headers={"X-Agent-Token": ADMIN})
    assert wrong.status_code == 422
    assert httpx.get(f"{hub}/app/data/doc/{a['id']}/export").status_code == 401
