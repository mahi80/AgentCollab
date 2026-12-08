"""A new project from a brief: questions that follow the kind of work and the client's industry, a drafted brief,
and projects that need no repository."""
import json

import httpx
from fastapi.testclient import TestClient

from agentcollab import intake
from agentcollab.hub import create_app
from tests.conftest import ADMIN

H = {"X-Agent-Token": ADMIN}
APP = {"X-AgentCollab": "app"}
MODEL = {"AGENTCOLLAB_SWARM_URL": "https://openrouter.ai/api/v1", "AGENTCOLLAB_SWARM_MODEL": "m"}


def made(database, tmp_path, env=None):
    return create_app(database, ADMIN, "mahi", files_dir=str(tmp_path / "f"), reap_interval=3600, env=env or {})


def test_the_questions_follow_the_industry_and_its_rules():
    ask = "Build a patient booking app for our clinic chain with UPI payments and WhatsApp reminders by next month"
    q = {x["key"]: x for x in intake.read(ask)["parts"][0]["questions"]}
    assert q["industry"]["picked"] == "Healthcare" and "ABDM" in q["rules"]["options"]
    assert q["rules"]["picked"] == ["DPDP Act (personal data)"] and q["when"]["picked"] == "Within a month"
    assert set(q["data"]["picked"]) == {"Health records", "Payments or money"}
    assert set(q["connects"]["picked"]) == {"WhatsApp", "Payments (UPI, cards)"}
    loans = intake.read("A loan origination portal that follows RBI rules")
    bank = {x["key"]: x for x in loans["parts"][0]["questions"]}
    assert bank["industry"]["picked"] == "Banking and finance" and "RBI guidelines" in bank["rules"]["picked"]
    # what the person told the coach fills in what the words do not say
    deck = intake.read("Research the market for our client and make a deck", "Pharma and healthcare")
    dq = {x["key"]: x["picked"] for x in deck["parts"][0]["questions"]}
    assert deck["kinds"] == ["deck"] and dq["industry"] == "Pharma and life sciences" and dq["market"] == "India"
    assert intake.read("Write about our launch", kind="campaign")["kinds"] == ["campaign"]       # the person's choice


def test_a_brief_is_drafted_from_a_few_lines(database, tmp_path):
    asked = []

    def model(r: httpx.Request) -> httpx.Response:
        asked.append(json.loads(r.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "## Goal\nBookings online."}}]})

    with TestClient(made(database, tmp_path, MODEL)) as c:
        c.app.state.http_transport = httpx.MockTransport(model)
        got = c.post("/api/intake", headers=H, json={"question": "A clinic booking app with UPI", "kind": ""}).json()
        assert got["kinds"] == ["software"] and got["can_draft"]
        r = c.post("/api/intake/draft", headers=H, json={
            "question": "A clinic booking app with UPI", "client": "Apollo",
            "answers": {"software": {"what": "Mobile app"}}})
        assert r.status_code == 200 and r.json()["brief"].startswith("## Goal")
        said = asked[-1]["messages"][-1]["content"]
        assert "Client: Apollo" in said and "What is it? Mobile app" in said and "Acceptance criteria" in said
        assert c.post("/api/intake/draft", headers=H, json={"question": "app"}).status_code == 400
    with TestClient(made(database, tmp_path)) as c:
        assert not c.post("/api/intake", headers=H, json={"question": "a deck on GLP-1"}).json()["can_draft"]
        r = c.post("/api/intake/draft", headers=H, json={"question": "A deck on the GLP-1 market"})
        assert r.status_code == 409


def test_a_project_needs_a_repository_only_for_code(database, tmp_path):
    with TestClient(made(database, tmp_path)) as c:
        assert c.post("/ui/login", data={"token": ADMIN}, follow_redirects=False).status_code == 303
        r = c.post("/app/data/project", headers=APP, json={"name": "zydus-glp1", "repo": "", "team": "", "laptop": "",
                                                            "max_agents": 2, "ci": True})
        assert r.status_code == 200 and r.json()["done"][0] == "Project zydus-glp1 created", r.text
        t = c.post("/app/data/consult", headers=APP, json={
            "room": "zydus-glp1", "kind": "deck", "question": "What the market for weight loss drugs looks like",
            "answers": {"deck": {"length": "5 slides"}}})
        assert t.status_code == 200, t.text
        task = c.get(f"/api/tasks/{t.json()['id']}", headers=H).json()
        assert "How long? 5 slides" in task["detail"] and "Which industry" in task["detail"]
        it = c.post("/app/data/intake", headers=APP, json={"text": "", "kind": "advice"}).json()
        assert it["kinds"] == ["advice"]
