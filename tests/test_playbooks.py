"""Improvement work done as a top consulting team would: the playbook in the task, a gate on the answer, and next
steps from the coach."""
from fastapi.testclient import TestClient

from agentcollab import intake, playbooks, research
from agentcollab.hub import create_app
from tests.conftest import ADMIN

H = {"X-Agent-Token": ADMIN}
GAS = "Unaccounted-for gas in our city gas network is about 4%: where is it lost, and how do we get under 2%?"
GOOD = """# Bringing UFG under 2%
## The answer
In short: fix measurement and billing first; UFG falls from 4.1% to 2.0% in 12 months, worth ₹38 crore a year.
## Where it stands today
Baseline: UFG 4.1% (city gate vs billed, FY26, client data).
## Where it should be
Target: 2.0% by March 2028.
## Value at stake
2.1% of 600 MMSCM at ₹30/SCM = ₹38 crore a year (estimate).
## What to do
Quick wins in 30 days: city gate meter checks. The 90-day plan: AMR in the three worst areas, owners named.
## How it is measured
UFG by area, monthly; the KPI owner is the network head.
"""


def made(database, tmp_path, env=None):
    return create_app(database, ADMIN, "mahi", files_dir=str(tmp_path / "f"), reap_interval=3600, env=env or {})


def test_each_area_has_the_method_and_what_its_practice_knows():
    for k in intake.DOMAINS:
        g = playbooks.guide(k)
        assert "MECE" in g and "Day-1 answer" in g and "Minto" in g and "10-20-70" in g
        assert "Data to ask the client for:" in g and "ghost deck" in g
    assert "Purchasing Chessboard" in playbooks.guide("procurement")
    assert "gas balance from city gate" in playbooks.guide("Gas distribution (CGD)")
    assert playbooks.guide("") == "" and playbooks.guide("No, something else") == ""
    assert "1. City gate and DRS volumes" in playbooks.data_request("gas", "Avantika")
    assert "Baseline workshop" in playbooks.workshop("finance")


def test_an_answer_without_baseline_target_and_value_is_sent_back():
    assert playbooks.check("gas", GOOD) == []
    thin = playbooks.check("gas", "We recommend better meters and more leak surveys across the network.")
    assert any("baseline" in x for x in thin) and any("rupees" in x for x in thin) and any("numbers" in x for x in thin)
    assert playbooks.check("", "anything") == []


def test_the_playbook_goes_into_the_task_and_the_gate_holds(database, tmp_path):
    with TestClient(made(database, tmp_path)) as c:
        c.post("/api/workspaces", headers=H, json={"name": "avantika", "repo": "local/avantika"})
        t = c.post("/api/workspaces/avantika/consult", headers=H, json={"question": GAS}).json()
        task = c.get(f"/api/tasks/{t['id']}", headers=H).json()
        assert playbooks.MARK + " Gas distribution (CGD) improvement" in task["detail"]
        assert playbooks.area_in(task["detail"]) == "gas"
        c.post(f"/api/tasks/{t['id']}/claim", headers=H)
        thin = "We recommend better meters and more leak surveys. " * 6
        r = c.post(f"/api/tasks/{t['id']}/consult", headers=H, json={"text": thin})
        assert r.status_code == 422 and "the baseline today" in r.text and "the value in rupees" in r.text
        ok = c.post(f"/api/tasks/{t['id']}/consult", headers=H, json={"text": GOOD})
        assert ok.status_code == 200 and ok.json()["status"] == "done"
        # "something else" means no playbook, and no gate
        other = c.post("/api/workspaces/avantika/consult", headers=H, json={
            "question": GAS, "answers": {"advice": {"domain": intake.NO_AREA}}}).json()
        assert playbooks.MARK not in c.get(f"/api/tasks/{other['id']}", headers=H).json()["detail"]


def test_the_coach_offers_the_next_steps_of_improvement_work(database, tmp_path):
    with TestClient(made(database, tmp_path)) as c:
        c.post("/api/workspaces", headers=H, json={"name": "avantika", "repo": "local/avantika"})
        t = c.post("/api/workspaces/avantika/consult", headers=H, json={"question": GAS}).json()
        c.post(f"/api/tasks/{t['id']}/claim", headers=H)
        c.post(f"/api/tasks/{t['id']}/consult", headers=H, json={"text": GOOD})
        steps = c.get("/api/coach", headers=H).json()["steps"]
        dos = [s["do"] for s in steps]
        assert f"data request #{t['id']}" in dos and f"board deck #{t['id']}" in dos
        got = c.post("/api/coach", headers=H, json={"text": f"data request #{t['id']}"}).json()
        assert "City gate and DRS volumes" in got["say"]
        plan = c.post("/api/coach", headers=H, json={"text": f"workshop #{t['id']}"}).json()
        assert "Baseline workshop" in plan["say"]
        assert "UFG" in c.post("/api/coach", headers=H, json={"text": f"track #{t['id']}"}).json()["say"]
        deck = c.post("/api/coach", headers=H, json={"text": f"board deck #{t['id']}"}).json()
        assert deck["action"] == "room:avantika" and "board deck" in deck["say"]


def test_a_researched_deck_follows_the_areas_pages():
    scope = {"audience": "Board or leadership", "sources": 10, "slides": 11, "out": "Both",
             "guide": playbooks.guide("supply_chain")}
    assert "ABC-XYZ" in research.rules(scope, given=True)


def test_every_area_has_a_full_playbook():
    for k, d in intake.DOMAINS.items():
        p = playbooks.PLAYBOOKS[k]
        assert all(len(p[x]) >= 4 for x in ("tree", "hypotheses", "analyses", "levers", "data", "pages")), k
        assert playbooks.follow_ups(d["label"])[-1] == playbooks.FOLLOW[k]
        assert playbooks.data_request(k) and playbooks.workshop(k)
    assert "energy audit by feeder" in playbooks.guide("power").lower()
    assert "SMED" in playbooks.guide("Manufacturing operations")
