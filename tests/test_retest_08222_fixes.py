"""What the 0.82.22 re-test (R18) found in the hub's own answers once the rupee figures held: a share written
before the stations it is said of ("58% of the loss sits in 20 DRS", under a heading that says 30.7%), and
citations written together ("[P1, 4, 5]"), which were neither counted as cited nor given a line under Sources."""
from __future__ import annotations

import json

import httpx

from agentcollab import extract, figures, research
from tests.test_retest_08218_fixes import CFG, SCOPE, model, workbook


def test_a_share_written_before_the_stations_it_is_said_of_is_checked_too():
    """R18, the deep answer: "58% of the loss sits in 20 DRS (4.69 MMSCM, ₹13.14 crore)". The check read a share
    only where it came after the stations ("20 DRS hold 58% of the loss")."""
    groups = extract.group_sums(workbook())
    line = "- 58% of the loss sits in 5 DRSs (1.90 MMSCM, ₹5.32 crore); North and West carry the most [P1]"
    wrong = figures.group_checks(line, groups)
    assert len(wrong) == 1 and "The 5 largest of the 40 in DRS hold 23.2% of the difference (1.90 of 8.20 million " \
        "SCM), and no 5 of them can hold more; the line says 58%" in wrong[0]["msg"]
    assert figures.put_right(line, wrong)[0] == line.replace("58%", "23.2%")
    for said in ("- 58% of UFG is concentrated in the top 5 DRSs [P1]",
                 "- About 45% of the total loss comes from just 5 DRSs [P1]",
                 "- 60% of losses are attributable to the 5 worst DRSs [P1]"):
        assert len(figures.group_problems(said, groups)) == 1, said
    # the right share, or the share of something else that happens to stand before them: left as written
    for said in ("- 23.2% of the loss sits in 5 DRSs (1.90 MMSCM) [P1]",
                 "- Measurement is 60% of the loss and the top 5 DRSs hold 23% of it [P1]",
                 "- Meter error explains 60% of the loss in 5 DRSs we sampled [P1]",
                 "- 60% of the loss is measurement. The top 5 DRSs come next [P1]",
                 "- 80% of the loss sits in three zones, and the 5 largest DRSs are all in them [P1]"):
        assert figures.group_problems(said, groups) == [], said


def test_a_document_is_not_left_contradicting_its_own_heading():
    draft = ("# UFG\n\n## Where the gas goes: 5 DRSs hold 23.2% of the loss\n"
             "- 58% of the loss sits in 5 DRSs (1.90 MMSCM, ₹5.32 crore) [P1]\n")
    told: list = []
    text = research.on_hub(CFG, "Where is the gas lost?", SCOPE, model(draft, None), told=told,
                           project=[("Northgate data (doc)", workbook())])
    assert "- 23.2% of the loss sits in 5 DRSs (1.90 MMSCM, ₹5.32 crore) [P1]" in text and "58%" not in text
    assert "Figures to check" not in text and told == ["1 figure(s) were put right by arithmetic."]


def test_citations_written_together_are_each_a_citation():
    """R18: "[P1, 4, 5]" and "[4, 5]" in the deep answer. Page 5 was cited only that way: it was not counted ("2
    of the 20 sources"), and would have had no line under Sources."""
    draft = "# UFG\n\n- North leads, inside the norm [P1, 1]\n- Over the years [2025, 2026] it held [1; P1]\n"
    text = research.on_hub(CFG, "Where is the gas lost?", SCOPE, model(draft, None),
                           project=[("Northgate data (doc)", workbook())])
    assert "- North leads, inside the norm [P1][1]\n" in text
    assert "- Over the years [2025, 2026] it held [1][P1]\n" in text            # a pair of years is not a citation
    assert text.endswith("## Sources\n1. UFG norms. https://pngrb.gov.in/ufg\n"
                         "P1. Northgate data (doc) (the project's own document)\n")


def test_a_deep_research_counts_the_pages_cited_together():
    def net(r: httpx.Request) -> httpx.Response:
        body = json.loads(r.content)
        if body["model"] == "deep":
            lines = ['data: {"choices": [{"delta": {"content": "- Norms are 2% [1]\\n- Peers reached 1.5% [2] [3]"}}]}',
                     'data: {"choices": [{"delta": {}}], "citations": ["https://a.example/1", "https://b.example/2", '
                     '"https://c.example/3"]}', "data: [DONE]"]
            return httpx.Response(200, text="\n\n".join(lines) + "\n\n", headers={"content-type": "text/event-stream"})
        return httpx.Response(200, json={"choices": [{"message": {
            "content": "# UFG\n\n- Norms are 2% [1]\n- Peers reached 1.5% [2, 3]\n"}}]})
    told: list = []
    text = research.on_hub({**CFG, "url": "https://openrouter.ai/api/v1", "deep": "deep"}, "UFG norms in India",
                           {**SCOPE, "deep": True}, httpx.MockTransport(net), told=told)
    assert told == ["Researched in depth: 3 of the 3 sources the research model named are cited."]
    assert "- Peers reached 1.5% [2][3]\n" in text and text.count("\n3. c.example. https://c.example/3\n") == 1


def test_an_answer_built_on_keeps_the_pages_of_its_citations_written_together():
    """An answer written before 0.82.25 can hold "[P1, 4, 5]". Built on (a deck of it), its sources are numbered
    anew, and a citation left as it was would point at other pages."""
    answer = ("# Where the gas goes\n\n- Norms and peers [P1, 4, 5], and the law [1]\n\n## Sources\n"
              "1. Law. https://a.example/law\n4. Norms. https://b.example/norms\n5. Peers. https://c.example/peers\n")
    sources: dict = {}
    assert research._carry(answer, sources) == "# Where the gas goes\n\n- Norms and peers [P1][2][3], and the law [1]"
    assert list(sources) == ["https://a.example/law", "https://b.example/norms", "https://c.example/peers"]
