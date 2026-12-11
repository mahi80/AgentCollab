"""What the 0.82.26 re-test (R20) showed in a Quick answer (#261): arithmetic turned a right heading wrong.
"…: calibrate the 5 worst DRS meters, launch daily gas balance on the top 20 DRS, and start night lock-pressure
tests on Central/North pre-2005 steel" became "West/North pre-2005 steel", because "the loss" and "worst" were in
the same sentence as the zones; the steel is in Central and North. A ranking of zones is now judged by the clause
the zones stand in, and put right only where that clause makes the claim. And a "Top 5 DRS by loss rate" was wrong
because the writer was shown the 20 largest stations and none of the highest rates."""
from __future__ import annotations

from agentcollab import extract, figures, research
from tests.test_retest_08218_fixes import CFG, SCOPE, model, workbook

# By volume the zones go North 2.2, West 2.1, Central 2.0, East 1.9 million SCM; by rate Central is first
HEADING = ("## Three actions in 30 days recover 1.9 MMSCM (₹5.32 crore) from the 8.2 MMSCM (₹22.96 crore) loss: "
           "calibrate the 5 worst DRS meters, launch a daily gas balance on the top 20 DRS, and start night pressure "
           "tests on Central/East steel mains")


def test_zones_named_as_where_work_is_done_are_not_a_ranking_of_zones():
    groups = extract.group_sums(workbook())
    assert figures.group_checks(HEADING, groups) == []
    assert figures.group_checks("- Pressure-test the old steel in Central and East, where most repairs were [P1]",
                                groups) == []
    # a ranking said of the zones themselves is checked. It is said, and no longer put right: the next re-test
    # but two (R23) had "Steel mains corrosion in Central/North is the single largest network loss" turned into
    # "West/North" by this very substitution
    for line in ("- North and Central zones hold the largest losses [P1]",
                 "- UFG is concentrated in North, Central and East [P1]"):
        sure = figures.group_checks(line, groups)
        assert len(sure) == 1 and sure[0]["say"] and sure[0]["new"] is None and sure[0]["at"] is None
        assert sure[0]["msg"].startswith("By Zone the data's largest (difference) are North 2.20 million SCM, West")
        assert figures.put_right(line, sure) == (line, [])


def test_what_arithmetic_cannot_settle_is_said_and_left_as_written():
    groups = extract.group_sums(workbook())
    for line in (
            # the claim is made further back in the sentence: it may govern this list or another
            "## The loss is concentrated in 5 DRS stations, Central and East zones, and estimated bills",
            # the amount and the rate at once: which zones hold both is not arithmetic
            "- Central and East zones have both the highest absolute loss and the most high-rate DRS [P1]",
            # each with its own figure: West would take Central's
            "- North (2.2 MMSCM) and Central (2.0 MMSCM) hold the largest losses [P1]"):
        found = figures.group_checks(line, groups)
        assert len(found) == 1 and found[0]["new"] is None, line
        assert found[0]["msg"].startswith("By Zone the data's largest (difference) are North 2.20 million SCM, West")
        assert figures.put_right(line, found) == (line, [])
    # a rate named beside the zones, in another clause, does not make their ranking one by rate
    assert figures.group_checks("- North and West zones hold the most UFG by volume, though Central has the "
                                "highest rate [P1]", groups) == []


def test_the_heading_of_the_re_test_is_kept_as_it_was_written():
    draft = f"# Three actions\n\n{HEADING}\n- Central and East have the oldest steel mains [P1]\n"
    notes, told = [], []
    text = research.on_hub(CFG, "Which three actions would cut UFG fastest?", SCOPE, model(draft, None),
                           alive=notes.append, told=told, project=[("Northgate data (doc)", workbook())])
    assert HEADING + "\n" in text and "Figures to check" not in text
    assert told == [] and not any("put right by arithmetic" in n for n in notes)


def test_the_writer_is_shown_the_highest_rates_too():
    summary = extract.table_summary(workbook())
    line = next(x for x in summary.splitlines() if "highest rates" in x)
    assert line.startswith("  The 10 highest rates (difference as a share of Gas in (SCM)): S-03 (Zone Central) "
                           "7.60% (difference 380,000); S-07 (Zone Central) 6.80% (difference 340,000);")
    assert "S-01 (Zone North) 4.00% (difference 400,000)" in line          # the largest, sixth by rate
    # a short grouping shows every member with its rate already: no list of the highest
    assert sum("highest rates" in x for x in summary.splitlines()) == 1


def test_a_model_whose_reasoning_cannot_be_turned_off_is_asked_for_a_low_effort():
    """The dry runs of 0.82.27 on Accurate (Claude Sonnet 5.5 through OpenRouter). First its long answer came back
    cut, the second asking turned its reasoning off, OpenRouter answered 400 "Reasoning is mandatory for this
    endpoint and cannot be disabled.", and the whole answer failed after three paid calls. Then, asked with its
    reasoning left to itself, it thought for all 16,000 tokens, twice, and wrote a title; given a budget of 4,000
    or 1,024 tokens, it took the 16,000 all the same. Asked for a low effort, it thought for none."""
    import json

    import httpx
    whole = ("# UFG\n\n## Recommendation\n- S-03: 0.90 MMSCM lost [P1]\n\n"
             "## Next steps\n- Calibrate the meters first [P1]\n")

    def net(asked: list):
        def answer(r: httpx.Request) -> httpx.Response:
            body = json.loads(r.content)
            if body.get("plugins"):
                return httpx.Response(200, json={"choices": [{"message": {"content": "- nothing",
                                                                          "annotations": []}}]})
            asked.append((body["max_tokens"], body.get("reasoning")))
            if body.get("reasoning") == {"enabled": False}:
                return httpx.Response(400, json={"error": {"message": "Reasoning is mandatory for this endpoint and "
                                                                      "cannot be disabled.", "code": 400}})
            if len(asked) == 1:
                return httpx.Response(200, json={"choices": [{"finish_reason": "length",
                                                              "message": {"content": whole[:60]}}]})
            if body["messages"][0]["content"].startswith("You correct"):
                return httpx.Response(200, json={"choices": [{"message": {"content": "nothing to add"}}]})
            return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": whole}}]})
        return httpx.MockTransport(answer)
    advice = {**SCOPE, "advice": True}
    project = [("Northgate data (doc)", workbook())]
    # Claude through OpenRouter: a low effort from the first call
    asked: list = []
    text = research.on_hub({**CFG, "url": "https://openrouter.ai/api/v1", "model": "anthropic/claude-sonnet-x"},
                           "Where is the gas lost?", advice, net(asked), project=project)
    assert asked[:2] == [(16000, {"effort": "low"}), (32000, {"effort": "low"})]
    assert "Calibrate the meters first" in text
    # another model that refuses: found out by asking, then asked for a low effort, and remembered
    asked = []
    text = research.on_hub({**CFG, "url": "https://openrouter.ai/api/v1", "model": "vendor/must-think"},
                           "Where is the gas lost?", advice, net(asked), project=project)
    assert asked[:3] == [(16000, None), (32000, {"enabled": False}), (32000, {"effort": "low"})]
    assert "Calibrate the meters first" in text and "vendor/must-think" in research._MUST_THINK
    # the correction (of a station's own figure, which only a model can rewrite) is not refused first
    assert len(asked) > 3 and all(r != {"enabled": False} for _, r in asked[3:])
    # a model behind no OpenRouter is asked nothing of its reasoning
    assert research._reasoning({**CFG, "model": "anthropic/claude-sonnet-x"}, False, 4000) is None


def test_a_second_asking_that_fails_leaves_the_first_answer_standing():
    import json

    import httpx
    whole = "# UFG\n\n## Recommendation\n- Calibrate the meters first [P1]\n"
    asked: list = []

    def net(r: httpx.Request) -> httpx.Response:
        body = json.loads(r.content)
        if body.get("plugins"):
            return httpx.Response(200, json={"choices": [{"message": {"content": "- nothing", "annotations": []}}]})
        asked.append(body.get("reasoning"))
        if len(asked) == 1:
            return httpx.Response(200, json={"choices": [{"finish_reason": "length", "message": {"content": whole}}]})
        return httpx.Response(502, json={"error": {"message": "upstream went away"}})
    notes: list[str] = []
    text = research.on_hub({**CFG, "url": "https://openrouter.ai/api/v1"}, "Where is the gas lost?", SCOPE,
                           httpx.MockTransport(net), alive=notes.append, project=[("Northgate data (doc)", workbook())])
    assert "- Calibrate the meters first [P1]" in text
    assert any(n.startswith("asking once more failed (HTTP 502") and n.endswith("the first answer is kept")
               for n in notes)


def test_on_accurate_the_answer_is_written_by_the_projects_model_and_searched_on_the_hubs(database, tmp_path):
    """The dry run on Accurate: two web searches on Claude Sonnet read every page they found and came to $1.21, the
    writing to $0.12. The project's model writes; the hub's own model searches."""
    import json

    import httpx
    from fastapi.testclient import TestClient

    from agentcollab.hub import create_app
    from tests.conftest import ADMIN
    from tests.test_retest_08218_fixes import wait_done
    h = {"X-Agent-Token": ADMIN}
    seen: list = []

    def net(r: httpx.Request) -> httpx.Response:
        body = json.loads(r.content)
        seen.append((body["model"], bool(body.get("plugins"))))
        if body.get("plugins"):
            page = {"type": "url_citation", "url_citation": {"url": "https://pngrb.gov.in/ufg", "title": "UFG norms"}}
            return httpx.Response(200, json={"choices": [{"message": {"content": "- Norms are 2% [x]",
                                                                      "annotations": [page]}}]})
        return httpx.Response(200, json={"choices": [{"message": {
            "content": "# UFG\n\n## Recommendation\n- Calibrate the meters first [P1]\n"}}]})
    env = {"AGENTCOLLAB_SWARM_URL": "https://openrouter.ai/api/v1", "AGENTCOLLAB_SWARM_MODEL": "hubs-own",
           "AGENTCOLLAB_DEEP_MODEL": "off"}
    app = create_app(database, ADMIN, "mahi", files_dir=str(tmp_path / "f"), reap_interval=3600, env=env)
    with TestClient(app) as c:
        c.app.state.http_transport = httpx.MockTransport(net)
        c.post("/api/workspaces", headers=h, json={"name": "northgate", "repo": "local/northgate"})
        assert c.put("/api/workspaces/northgate", headers=h, json={"model": "accurate"}).status_code == 200
        c.post("/api/artifacts", headers=h, json={"workspace": "northgate", "name": "Northgate UFG data",
                                                  "kind": "doc", "text": workbook()})
        t = c.post("/api/workspaces/northgate/consult", headers=h, json={
            "question": "Our city gas network loses 4.8% of its gas. Find where it is lost."}).json()
        assert wait_done(c, t["id"])["status"] == "done"
    searched = {m for m, web in seen if web}
    wrote = {m for m, web in seen if not web}
    assert searched == {"hubs-own"} and wrote == {"anthropic/claude-sonnet-5.5"}
