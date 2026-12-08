"""Consult intake: a request read as the kind of work it is, with what to settle and what it needs."""
from fastapi.testclient import TestClient

from agentcollab import intake
from agentcollab.hub import create_app
from tests.conftest import ADMIN

H = {"X-Agent-Token": ADMIN}


def test_kinds_are_read_from_the_words():
    assert intake.kinds_of("Build a Next.js web app with a FastAPI backend") == ["software"]
    assert intake.kinds_of("Deep research on EV batteries, then a 15 slides deck, then post it on LinkedIn") \
        == ["deck", "campaign"]
    assert intake.kinds_of("Which market should we enter first?") == ["advice"]
    assert intake.kinds_of("hello") == ["advice"]


def test_answers_are_picked_from_the_request_and_can_be_changed():
    text = "Plan posts on Instagram and Facebook for our launch"
    got = intake.read(text)
    camp = next(p for p in got["parts"] if p["kind"] == "campaign")
    q = {x["key"]: x["picked"] for x in camp["questions"]}
    assert q["networks"] == ["Facebook Page", "Instagram Business"] and q["goal"] == "A launch"
    assert {n["kind"] for n in camp["needs"]} == {"facebook", "instagram"}
    changed = intake.answered(got, {"campaign": {"networks": ["LinkedIn", "Nope"]}}, text)
    camp = next(p for p in changed["parts"] if p["kind"] == "campaign")
    assert [n["kind"] for n in camp["needs"]] == ["linkedin"]
    assert "Where? LinkedIn" in intake.brief(changed)


def test_the_sandbox_is_sized_from_what_is_built():
    small = intake.read("Build a demo web app")["parts"][0]["sandbox"]["size"]
    big = intake.read("Build an app with redis workers and a queue")["parts"][0]["sandbox"]["size"]
    gpu = intake.read("Build an app that serves an LLM on a GPU")["parts"][0]["sandbox"]["size"]
    assert (small, big, gpu) == ("small", "medium", "large")


def test_the_hub_says_what_is_connected_and_keeps_the_scope(database, tmp_path):
    app = create_app(database, ADMIN, "mahi", files_dir=str(tmp_path / "f"), reap_interval=3600, env={})
    with TestClient(app) as c:
        c.post("/api/workspaces", headers=H, json={"name": "shop", "repo": "acme/shop"})
        ask = "Build a booking web app for clinics, tracked in Jira"
        got = c.post("/api/workspaces/shop/consult/intake", headers=H, json={"question": ask}).json()
        assert got["kinds"] == ["software"] and got["missing"] == ["github", "jira"] and got["can_connect"]
        c.put("/api/connections/github", headers=H, json={"values": {"token": "ghp_x"}})
        got = c.post("/api/workspaces/shop/consult/intake", headers=H, json={"question": ask}).json()
        assert got["missing"] == ["jira"]
        t = c.post("/api/workspaces/shop/consult", headers=H,
                   json={"question": ask, "answers": {"software": {"track": "No, the hub's own board"}}}).json()
        assert "Track the work in Jira? No, the hub's own board" in t["detail"] and "Sandbox: small" in t["detail"]
