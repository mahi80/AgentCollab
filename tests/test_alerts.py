"""What waits for a person reaches them outside the hub: Slack, Teams and email, once each, with a link."""
import asyncio
import time

import httpx

from agentcollab.alerts import Alerter, Item

from .conftest import ADMIN


def _later(hub_app, al):
    hub_app.state.alerter = al
    return asyncio.run(hub_app.state.alert_once(time.time() + al.after + 1))


def test_a_request_that_waits_is_sent_once_with_a_link(hub, hub_app, admin, agent, monkeypatch):
    monkeypatch.setenv("RENDER_EXTERNAL_URL", "https://hub.example.com")
    posts, mails = [], []
    al = Alerter(slack="https://hooks.slack.example/T1", teams="https://teams.example/wf", emails=["boss@example.com"],
                 smtp={"host": "smtp.example.com"}, after=600,
                 post=lambda url, body: posts.append((url, body)) or 200, mail=mails.append)
    qwen = agent("qwen", "qwen-code")
    qwen.request_permission("Bash", {"command": "npm run build"}, "general")
    assert _later(hub_app, Alerter(after=600)) == {}                       # no channel set: nothing is sent
    assert _later(hub_app, al) == {"slack": "sent", "teams": "sent", "email": "sent"}
    slack = next(b for u, b in posts if "slack" in u)["text"]
    assert slack.startswith("🔔 Something waits for a person") and "#general" in slack
    assert "Wants to run a build step" in slack and "https://hub.example.com/app/?room=general" in slack
    card = next(b for u, b in posts if "teams" in u)["attachments"][0]["content"]
    assert card["type"] == "AdaptiveCard" and card["actions"][0]["url"] == "https://hub.example.com/app/?room=general"
    assert mails[0]["To"] == "boss@example.com" and mails[0]["Subject"].startswith("AgentCollab:")
    assert _later(hub_app, al) == {} and len(posts) == 2                 # told once
    hub_app.state.alerter = al
    assert asyncio.run(hub_app.state.alert_once()) == {}                 # not before it has waited a while


def test_a_channel_that_fails_is_tried_again_and_admins_can_test(hub, hub_app, admin, agent):
    tries = []
    al = Alerter(slack="https://hooks.slack.example/T1", after=600, post=lambda url, body: tries.append(1) or 500)
    agent("qwen", "qwen-code").request_permission("Bash", {"command": "docker compose up -d"}, "general")
    assert _later(hub_app, al) == {"slack": "failed: 500"}
    al.post = lambda url, body: tries.append(1) or 200
    assert _later(hub_app, al) == {"slack": "sent"} and len(tries) == 2    # not marked as told until it was
    c = httpx.Client(base_url=hub)
    assert c.post("/ui/login", data={"token": ADMIN}).status_code == 303
    got = c.post("/app/data/account/alert-test", json={}, headers={"X-AgentCollab": "app"}).json()
    assert got["sent"] == {"slack": "sent"}
    assert c.get("/app/data/account").json()["alerts"] == {"slack": True, "teams": False, "email": False}
    seen = admin._call("GET", "/api/alerts")
    assert seen["channels"]["slack"] is True and "hooks" not in str(seen)          # never the address
    dev = admin.register("ravi", kind="human", access="developer")["token"]
    assert httpx.post(f"{hub}/api/alerts/test", headers={"X-Agent-Token": dev}).status_code == 403


def test_email_to_the_people_who_may_answer():
    mails = []
    al = Alerter(emails=["deciders"], smtp={"host": "smtp.example.com", "from": "hub@example.com"}, mail=mails.append)
    out = al.send([Item("approval:1", "shop", "Approve the plan", "a lead or an admin", "", ["ann@x.com", "bo@x.com"]),
                   Item("approval:2", "shop", "Merge PR #3", "a lead or an admin", "", ["ann@x.com"])])
    assert out == {"email": "sent"}
    assert sorted((m["To"], m["Subject"]) for m in mails) == [
        ("ann@x.com", "AgentCollab: 2 things wait for you"), ("bo@x.com", "AgentCollab: Approve the plan")]
    assert Alerter.from_env({"AGENTCOLLAB_ALERT_EMAIL": "a@x.com"}).on is False       # no mail server: not on
