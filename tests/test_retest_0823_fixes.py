"""What the 0.82.3 re-test found: rupee figures ten times too big, a deck that cited Pakistan, a host's 403 taken
for a sign-out, the model allowance burning attempts, a commit with no git identity, and OPENAI_* handed to
Claude Code."""
from __future__ import annotations

import json
import subprocess

import httpx

from agentcollab import extract, figures, gitutil, research
from agentcollab.store import allowance_wait

SHEET = """--- Sheet DRS_Monthly (7 rows) ---
Month | DRS | Zone | Gas in (SCM) | Gas billed (SCM)
2026-01 | DRS-001 | North | 1000 | 900
2026-01 | DRS-002 | West | 1000 | 920
2026-01 | DRS-003 | Central | 500 | 470
2026-02 | DRS-001 | North | 1000 | 910
2026-02 | DRS-002 | West | 1000 | 930
2026-02 | DRS-003 | Central | 500 | 460"""


def test_a_workbook_comes_with_sums_from_every_row():
    s = extract.table_summary(SHEET)
    assert "computed from all 6 data rows" in s and "difference 410" in s
    assert "By Zone, largest difference first: North: rows 2" in s
    assert s.index("North:") < s.index("West:") < s.index("Central:")
    assert extract.table_summary("just text") == ""


def test_a_tenfold_rupee_slip_is_caught_by_arithmetic():
    wrong = figures.money_problems("UFG 4.8%: 15.3 MMSCM, ₹428 Cr/year\n9 MMSCM/year (₹250 Cr)",
                                    "Gas costs ₹28/SCM")
    assert len(wrong) == 2 and "₹42.84 crore, but the line says ₹428 Cr" in wrong[0]
    right = "15.28 MMSCM × ₹28 per SCM = ₹42.8 crore; at 2%, 8.9 MMSCM (₹24.9 crore)"
    assert figures.money_problems(right) == []


def test_another_countrys_sources_are_left_out():
    assert research.foreign({"url": "https://profit.pakistantoday.com.pk/a", "title": "UFG", "content": ""},
                            "India") == "Pakistan"
    assert research.foreign({"url": "https://news.example.com/a", "title": "SNGPL halves UFG",
                             "content": "Lahore"}, "India") == "Pakistan"
    assert research.foreign({"url": "https://pngrb.gov.in/a", "title": "UFG norms", "content": ""}, "India") == ""
    assert research.client_country("UFG", [("data", "Northgate, ₹28/SCM")]) == "India"
    assert research.abroad("How did utilities abroad cut UFG?")


def test_the_deck_is_checked_and_corrected_before_it_is_kept():
    asked = []

    def net(r: httpx.Request) -> httpx.Response:
        body = json.loads(r.content)
        asked.append(body)
        if body.get("plugins"):
            return httpx.Response(200, json={"choices": [{"message": {
                "content": "- SSGC cut UFG [https://profit.pakistantoday.com.pk/x]\n- PNGRB sets UFG norms "
                           "[https://pngrb.gov.in/ufg]",
                "annotations": [{"type": "url_citation", "url_citation": {
                    "url": "https://profit.pakistantoday.com.pk/x", "title": "SSGC UFG", "content": "Karachi"}},
                    {"type": "url_citation", "url_citation": {
                        "url": "https://pngrb.gov.in/ufg", "title": "UFG norms", "content": "India"}}]}}]})
        # 0.82.21: arithmetic puts the figure right itself and the line about another country is taken out, so
        # there is nothing left to ask a model to correct
        assert not body["messages"][0]["content"].startswith("You correct")
        return httpx.Response(200, json={"choices": [{"message": {"content":
            "# UFG\n\n- 15.3 MMSCM lost, ₹428 Cr a year [P1]\n- SSGC Karachi cut UFG [2]\n- Norms [1]\n"}}]})
    cfg = {"url": "https://models.example.com/v1", "model": "m", "key": "k", "searxng": ""}
    text = research.on_hub(cfg, "Board deck on UFG", {"audience": "Board", "sources": 10, "slides": 5,
                                                       "out": "Both"}, httpx.MockTransport(net),
                           project=[("Northgate data (data)", SHEET + "\nPrice ₹28/SCM")])
    writing = next(b for b in asked
                   if not b.get("plugins") and not b["messages"][0]["content"].startswith("You correct"))
    assert "pakistantoday" not in json.dumps(writing) and "Sums computed from every row" in json.dumps(writing)
    assert "(India)" in asked[0]["messages"][0]["content"]
    assert "15.3 MMSCM lost, ₹42.84 Cr a year" in text and "SSGC" not in text and "pakistantoday" not in text
    assert "Figures to check" not in text


def test_the_model_allowance_makes_a_task_wait_not_fail(tmp_path):
    from agentcollab.store import Store
    store = Store(str(tmp_path / "hub.db"))
    store.create_room("general", "", "mahi")
    t = store.create_task("general", "Build it", "", "mahi")
    said = ("custom rate-limited … HTTP 429: this workspace has used this five-hour model allowance; it frees up "
            "in about 1 h 47 min, or a paid plan carries on as extra usage")
    assert allowance_wait("nothing like it") is None
    got = store.complete_task(t["id"], "mahi", said, "open", is_human=True)
    assert got["status"] == "blocked" and got["result"].startswith("⏳") and "[waits for the model allowance until" \
        in got["result"]
    assert got["attempts"] == 0


def test_a_commit_without_a_git_identity_still_goes(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "no-gitconfig"))   # nor one the machine points at
    monkeypatch.setenv("GIT_CONFIG_COUNT", "0")                                # nor one given in the environment
    monkeypatch.setenv("AGENTCOLLAB_AGENT", "ufg-ci-backend")
    for k in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL", "EMAIL"):
        monkeypatch.delenv(k, raising=False)
    subprocess.run(["git", "init", "-q", str(tmp_path / "r")], check=True)
    (tmp_path / "r" / "a.txt").write_text("x")
    who = gitutil.identity(str(tmp_path / "r"))
    assert who == ["-c", "user.name=ufg-ci-backend", "-c", "user.email=agentcollab@users.noreply.github.com"]
    gitutil.commit_all(str(tmp_path / "r"), "WIP")
    assert gitutil.git("log", "--format=%an", cwd=str(tmp_path / "r")) == "ufg-ci-backend"


def test_claude_code_is_given_only_anthropics_address_and_key(agent):
    from agentcollab.worker import Worker
    a = agent("coder", "claude-code")
    env = Worker(client=a, name="coder", command=["claude"], platform_models=True)._env()
    assert env["ANTHROPIC_AUTH_TOKEN"] == a.token
    assert not [k for k in env if k.startswith(("OPENAI_", "OPENROUTER_"))]
    qwen = Worker(client=a, name="coder", command=["qwen"], platform_models=True)._env()
    assert "OPENAI_API_KEY" in qwen and "ANTHROPIC_AUTH_TOKEN" not in qwen


def test_zone_figures_are_checked_against_the_sums_of_every_row():
    """0.82.6 re-test: the answer copied "North 3.1, Central 2.8, West 2.0 MMSCM" from an earlier answer; the data
    gives North and West as the worst."""
    groups = extract.group_sums(SHEET)
    zones = next(g for g in groups if g["column"] == "Zone")
    assert list(zones["sums"]) == ["North", "West", "Central"] and zones["unit"] == "SCM"
    big = [{**zones, "sums": {k: v * 10_000 for k, v in zones["sums"].items()}}]     # 1.9, 1.5, 0.7 million SCM
    wrong = figures.group_problems("| Central | 2.8 MMSCM |\nThe worst zones are North and Central.\n"
                                    "| North | 1.9 MMSCM |", big)
    assert len(wrong) == 2 and "Central in Zone: the data gives 0.70 million SCM" in wrong[0]
    assert "largest (difference) are North 1.90 million SCM, West 1.50 million SCM" in wrong[1]
    assert figures.group_problems("The worst zones are North and West, 1.9 MMSCM in North.", big) == []


def test_earlier_answers_come_after_the_data_and_are_marked():
    seen = []

    def net(r: httpx.Request) -> httpx.Response:
        body = json.loads(r.content)
        seen.append(body)
        if body.get("plugins"):
            return httpx.Response(200, json={"choices": [{"message": {"content": "- nothing", "annotations": []}}]})
        return httpx.Response(200, json={"choices": [{"message": {"content": "# UFG\n\n- North leads [P1]\n"}}]})
    cfg = {"url": "https://models.example.com/v1", "model": "m", "key": "k", "searxng": ""}
    research.on_hub(cfg, "Board deck on UFG", {"audience": "Board", "sources": 10, "slides": 5, "out": "Both"},
                    httpx.MockTransport(net), project=[("Consulting #211 - UFG (doc)", "North leads, West next"),
                                                       ("Northgate data (data)", SHEET)])
    sent = json.dumps(seen[-1])
    assert sent.index("Northgate data") < sent.index("Consulting #211")
    # marked as what it is: an answer given before, by what it concluded, and no source of this document's
    assert "each by what it concluded (not sources: cite none of them, and take no figure from them)" in sent
    assert "- Consulting #211 - UFG (doc): North leads, West next" in sent and "[P2] Consulting" not in sent


def test_a_line_saying_which_zones_hold_the_loss_is_checked_too():
    """0.82.10 re-test R3: "15 DRSs across North, Central and West zones contribute 45% of total UFG"."""
    zones = next(g for g in extract.group_sums(SHEET) if g["column"] == "Zone")
    big = [{**zones, "sums": {"North": 2.93e6, "West": 2.74e6, "Industrial Belt": 2.63e6, "Central": 2.53e6}}]
    wrong = figures.group_problems("North, Central and West zones contribute 45% of total UFG", big)
    assert len(wrong) == 1 and "North 2.93 million SCM, West 2.74 million SCM, Industrial Belt" in wrong[0]
    # as it was written, the zones are where the 15 stations are and the stations are what contributes: with the
    # stations' own sums in hand it is judged by where the 15 largest sit and what they hold; without, by nothing
    assert figures.group_problems("15 DRSs across North, Central and West zones contribute 45% of total UFG",
                                  big) == []
    assert figures.group_problems("North and West contribute most of the loss.", big) == []
    assert figures.group_problems("We met the North and Central teams.", big) == []


def test_a_ranking_of_something_else_by_zone_is_not_judged_by_the_gas_lost():
    """0.82.13 re-test: "Central 83 leaks (269 hours), North 72 leaks (241 hours) - these two zones = 66% of repair
    hours" is right about leaks and was flagged against the ranking by gas lost."""
    zones = next(g for g in extract.group_sums(SHEET) if g["column"] == "Zone")
    big = [{**zones, "sums": {"North": 2.93e6, "West": 2.74e6, "Industrial Belt": 2.63e6, "Central": 2.53e6}}]
    leaks = ("- By zone: Central 83 leaks (269 hours), North 72 leaks (241 hours) - these two zones = 66% of "
             "repair hours")
    assert figures.group_problems(leaks, big) == []
    assert figures.group_problems("North and Central zones hold most of the UFG loss", big)
