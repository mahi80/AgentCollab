"""A second reader of the hub's documents (0.82.53): after the arithmetic, a model reads the document against the
client's data and its sources and puts right a figure with no basis, a claim its source does not bear out, or two
lines that contradict each other. On the platform it reads every answer; a hub of one's own asks for it."""
from __future__ import annotations

import json

import httpx

from agentcollab import research
from tests.test_retest_08218_fixes import CFG, SCOPE

DRAFT = ("# Where the gas goes\n\n## The market\n- The city gas market grows 40% a year [1]\n"
         "- PNGRB sets the UFG norm at 2% [1]\n\n## What to do\n- Fix the meters first\n")
FIXED = "- The city gas market grows fast; 40% a year is an estimate, no source gives it"


def reader(reply, calls: list) -> httpx.MockTransport:
    def answer(r: httpx.Request) -> httpx.Response:
        body = json.loads(r.content)
        calls.append(body)
        if body.get("plugins"):
            return httpx.Response(200, json={"choices": [{"message": {"content": "- PNGRB sets norms [x]",
                "annotations": [{"type": "url_citation", "url_citation": {
                    "url": "https://pngrb.gov.in/ufg", "title": "UFG norms", "content": "PNGRB UFG norm 2%"}}]}}]})
        if body["messages"][0]["content"] == research.READER:
            if reply is None:
                return httpx.Response(500, json={"error": "down"})
            return httpx.Response(200, json={"choices": [{"message": {"content": reply}}]})
        return httpx.Response(200, json={"choices": [{"message": {"content": DRAFT}}]})
    return httpx.MockTransport(answer)


def test_a_figure_no_source_gives_is_put_right_by_the_second_reader():
    calls, notes, told = [], [], []
    text = research.on_hub({**CFG, "reader": True}, "How big is the market?", SCOPE,
                           reader(f"L4: {FIXED}\n  WHY: no source gives 40%", calls), alive=notes.append, told=told)
    assert FIXED in text and "grows 40% a year [1]" not in text
    assert "PNGRB sets the UFG norm at 2%" in text                     # the line it did not name is as written
    read = [c for c in calls if c["messages"][0]["content"] == research.READER]
    assert len(read) == 1 and "L4: - The city gas market grows 40% a year [1]" in read[0]["messages"][1]["content"]
    said = read[0]["messages"][1]["content"]
    assert "UFG norms" in said and "The sources the document cites:" in said     # the sources the document cites
    assert "What the searches found" in said and "PNGRB sets norms" in said      # and the findings they back
    assert any("put 1 line(s) right: L4 (no source gives 40%)" in n for n in notes)
    assert any("A second reader checked the claims against the sources and put 1 line right." in t for t in told)


def test_a_reader_that_finds_nothing_or_fails_leaves_the_document_as_written():
    for reply in ("NONE", None):
        calls, notes = [], []
        text = research.on_hub({**CFG, "reader": True}, "How big is the market?", SCOPE, reader(reply, calls),
                               alive=notes.append)
        assert "grows 40% a year [1]" in text
        assert any("found nothing to change" in n or "could not be asked" in n for n in notes), notes


def test_a_hub_of_ones_own_has_no_second_reader_unless_it_asks():
    calls = []
    research.on_hub(CFG, "How big is the market?", SCOPE, reader(f"L4: {FIXED}", calls))
    assert not [c for c in calls if c["messages"][0]["content"] == research.READER]
    on = research.hub_config({"url": "https://openrouter.ai/api/v1", "model": "m", "key": "k"},
                             {"AGENTCOLLAB_SECOND_READER": "on"})
    off = research.hub_config({"url": "https://openrouter.ai/api/v1", "model": "m", "key": "k"}, {})
    assert on["reader"] is True and off["reader"] is False
