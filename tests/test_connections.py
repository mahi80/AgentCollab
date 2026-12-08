"""Connections: the tools a hub uses, set by its admin in the app, kept sealed, used at once."""
import httpx
import pytest
from fastapi.testclient import TestClient

from agentcollab import connections as conns
from agentcollab.github import GitHub
from agentcollab.hub import create_app
from tests.conftest import ADMIN

H = {"X-Agent-Token": ADMIN}


def hub(database, tmp_path, **kw):
    kw.setdefault("env", {})
    return create_app(database, ADMIN, "mahi", files_dir=str(tmp_path / "f"), reap_interval=3600, **kw)


def test_sealed_values_open_only_with_their_key():
    box = conns.Sealed("one").seal({"token": "ghp_x"})
    assert "ghp_x" not in box and conns.Sealed("one").open(box) == {"token": "ghp_x"}
    assert conns.Sealed("two").open(box) == {}           # kept with another key: as if nothing were set


def test_blank_keeps_null_clears_and_unknown_fields_are_refused():
    old = {"token": "a", "api": "https://x"}
    assert conns.merged(old, {"token": ""}, "github") == old
    assert conns.merged(old, {"api": None}, "github") == {"token": "a"}
    with pytest.raises(ValueError):
        conns.merged(old, {"nope": "1"}, "github")


def test_an_admin_connects_github_and_the_hub_uses_it_at_once(database, tmp_path):
    with TestClient(hub(database, tmp_path)) as c:
        listed = c.get("/api/connections", headers=H).json()
        assert listed["ready"] and {k["kind"] for k in listed["kinds"]} >= {"github", "jira", "slack"}
        assert not c.app.state.github.enabled
        r = c.put("/api/connections/github", headers=H, json={"values": {"token": "ghp_secret"}})
        assert r.status_code == 200 and "ghp_secret" not in r.text
        assert c.app.state.github.enabled and c.app.state.github.token == "ghp_secret"
        assert "ghp_secret" not in c.get("/api/connections", headers=H).text
        assert c.delete("/api/connections/github", headers=H).status_code == 200
        assert not c.app.state.github.enabled


def test_connections_last_across_restarts(database, tmp_path):
    with TestClient(hub(database, tmp_path)) as c:
        c.put("/api/connections/jira", headers=H,
              json={"values": {"url": "https://acme.atlassian.net", "email": "a@b.co", "token": "t"}})
    with TestClient(hub(database, tmp_path)) as c:
        assert c.app.state.jira.enabled


def test_a_client_given_in_code_is_kept(database, tmp_path):
    with TestClient(hub(database, tmp_path, github=GitHub(token="from_code"))) as c:
        c.put("/api/connections/github", headers=H, json={"values": {"token": "ghp_ui"}})
        assert c.app.state.github.token == "from_code"


def test_only_admins_see_connections(database, tmp_path):
    with TestClient(hub(database, tmp_path)) as c:
        tok = c.post("/api/agents", headers=H, json={"name": "dev", "role": "developer"}).json()["token"]
        assert c.get("/api/connections", headers={"X-Agent-Token": tok}).status_code == 403


def test_trying_a_connection_reports_what_came_back(database, tmp_path):
    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200 if "hooks.slack" in str(request.url) else 404)
    with TestClient(hub(database, tmp_path)) as c:
        c.app.state.http_transport = httpx.MockTransport(answer)
        assert c.post("/api/connections/slack/test", headers=H).json()["ok"] is False      # nothing set yet
        c.put("/api/connections/slack", headers=H, json={"values": {"alerts": "https://hooks.slack.com/x"}})
        r = c.post("/api/connections/slack/test", headers=H).json()
        assert r == {"ok": True, "said": "a test message was posted"}


def test_the_app_sets_a_connection_through_the_admin_s_session(database, tmp_path):
    with TestClient(hub(database, tmp_path), follow_redirects=False) as c:
        assert c.post("/ui/login", data={"token": ADMIN}).status_code == 303
        app_h = {"X-AgentCollab": "app"}
        kinds = c.get("/app/data/connections").json()["kinds"]
        assert next(k for k in kinds if k["kind"] == "github")["connected"] is False
        r = c.post("/app/data/connections/github/save", headers=app_h, json={"values": {"token": "ghp_app"}})
        assert r.status_code == 200 and r.json()["connected"] and "ghp_app" not in r.text
        assert c.app.state.github.token == "ghp_app"
        assert c.post("/app/data/connections/github/remove", headers=app_h, json={}).status_code == 200
