"""Social posts: drafted by an agent or the hub, approved one by one by a person, posted on time, reported."""
import io
import json
import sys
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from agentcollab import social
from agentcollab.hub import create_app
from agentcollab.worker import Worker
from tests.conftest import ADMIN

H = {"X-Agent-Token": ADMIN}
ASK = "Plan a launch week on LinkedIn and Instagram announcing our clinic booking app"
REPLY = json.dumps({"plan": "Three themes: the problem, the product, the proof.", "posts": [
    {"network": "linkedin", "at": "2099-01-05T09:30:00+05:30", "theme": "the problem",
     "text": "Clinics lose 20% of slots.", "image": ""},
    {"network": "instagram", "at": "2099-01-05T19:00:00+05:30", "theme": "the product", "text": "Book in 3 taps.",
     "image": "a phone showing the booking screen"},
    {"network": "facebook", "text": "not asked for"}]})
LI = {"AGENTCOLLAB_LINKEDIN_TOKEN": "li", "AGENTCOLLAB_LINKEDIN_AUTHOR": "urn:li:organization:1"}


def networks(calls):
    def answer(r: httpx.Request) -> httpx.Response:
        calls.append(r)
        if r.url.host == "api.linkedin.com" and r.method == "POST":
            return httpx.Response(201, headers={"x-restli-id": "urn:li:share:9"})
        if r.url.host == "api.linkedin.com":
            return httpx.Response(200, json={"likesSummary": {"totalLikes": 7},
                                             "commentsSummary": {"aggregatedTotalComments": 2}})
        if r.url.path.endswith("/media"):
            return httpx.Response(200, json={"id": "c1"})
        if r.url.path.endswith("/media_publish"):
            return httpx.Response(200, json={"id": "m1"})
        if "fields=status_code" in str(r.url):
            return httpx.Response(200, json={"status_code": "FINISHED"})
        if "permalink" in str(r.url):
            return httpx.Response(200, json={"permalink": "https://instagram.com/p/m1"})
        return httpx.Response(404)
    return httpx.MockTransport(answer)


def test_what_stops_a_post():
    assert social.problems("instagram", "hi", "")[0].startswith("Instagram needs an image")
    assert social.problems("linkedin", "x" * 3001, "")[0].startswith("LinkedIn takes at most 3000")
    assert social.problems("facebook", "hi", "http://x")[0] == "the image must be a public https link"
    assert social.ready("linkedin", {}) and not social.ready("linkedin", LI)


def test_drafts_keep_only_the_networks_asked_and_future_times():
    scope = {"networks": ["linkedin", "instagram"], "goal": "A launch", "posts": 5}
    plan, posts = social.drafts("Here:\n" + REPLY.replace("2099-01-05T09:30", "2001-01-05T09:30"), scope, 1000.0)
    assert plan.startswith("Three themes") and [p["network"] for p in posts] == ["linkedin", "instagram"]
    assert posts[0]["at"] > 1000 and posts[1]["image_note"] == "a phone showing the booking screen"


def test_an_agent_drafts_a_person_approves_and_the_hub_posts(admin, agent, hub, tmp_path):
    admin.create_workspace("shop", "mahi80/shop")
    fde = agent("shop-architect", "claude-code", ["plan", "orchestrate"], workspaces=["shop"])
    t = admin.ask_consult("shop", ASK)
    assert t["title"].startswith("Campaign: ") and t["also"] == []
    reply = tmp_path / "reply.txt"
    reply.write_text(REPLY, encoding="utf-8")
    cli = [sys.executable, "-c", "import sys; print(open(sys.argv[2], encoding='utf-8').read())", "{prompt}",
           str(reply)]
    Worker(client=fde, command=cli, workspace="shop", poll_wait=0, log=lambda *_: None).handle_task(
        fde.claim(task_id=t["id"]))
    done = admin.task(t["id"])
    assert done["status"] == "done" and "2 posts drafted" in done["result"]
    posts = admin.posts("shop")
    assert [(p["network"], p["status"]) for p in posts] == [("linkedin", "draft"), ("instagram", "draft")]
    assert "Image: a phone" in posts[1]["theme"] and posts[1]["problems"]          # no public address, no card


def hub_app(database, tmp_path, env=None):
    return create_app(database, ADMIN, "mahi", files_dir=str(tmp_path / "f"), reap_interval=3600, env=env or {})


def drafted(c):
    c.post("/api/workspaces", headers=H, json={"name": "shop", "repo": "acme/shop"})
    t = c.post("/api/workspaces/shop/consult", headers=H, json={"question": ASK}).json()
    plan, posts = social.drafts(REPLY, social.scope_of(c.get(f"/api/tasks/{t['id']}", headers=H).json()["detail"]),
                                time.time())
    r = c.post(f"/api/tasks/{t['id']}/posts", headers=H, json={"plan": plan, "posts": posts})   # an admin may
    assert r.status_code == 200, r.text
    return {p["network"]: p for p in c.get("/api/workspaces/shop/posts", headers=H).json()}


def test_nothing_goes_out_without_approval_and_then_it_does(database, tmp_path):
    calls: list = []
    with TestClient(hub_app(database, tmp_path, {**LI, "AGENTCOLLAB_INSTAGRAM_ACCOUNT": "ig",
                                                 "AGENTCOLLAB_INSTAGRAM_TOKEN": "t"})) as c:
        c.app.state.http_transport = networks(calls)
        p = drafted(c)
        li, ig = p["linkedin"], p["instagram"]
        c.put(f"/api/posts/{li['id']}", headers=H, json={"at": time.time() - 5})
        assert c.app.state.store.take_due_post(time.time()) is None                 # a draft never goes out
        r = c.post(f"/api/posts/{ig['id']}/approve", headers=H)
        assert r.status_code == 409 and "needs an image" in r.text
        c.put(f"/api/posts/{ig['id']}", headers=H,
              json={"image_url": "https://img.example/1.png", "at": time.time() - 5})
        assert c.post(f"/api/posts/{li['id']}/approve", headers=H).json()["status"] == "approved"
        assert c.post(f"/api/posts/{ig['id']}/approve", headers=H).json()["status"] == "approved"
        c.portal.call(c.app.state.post_due)
        got = {x["network"]: x for x in c.get("/api/workspaces/shop/posts", headers=H).json()}
        assert got["linkedin"]["status"] == "posted" and got["linkedin"]["url"].endswith("urn:li:share:9/")
        assert got["instagram"]["status"] == "posted" and got["instagram"]["url"] == "https://instagram.com/p/m1"
        body = json.loads(next(x for x in calls if x.url.host == "api.linkedin.com").content)
        assert body["author"] == "urn:li:organization:1" and body["commentary"].startswith("Clinics lose")
        assert c.put(f"/api/posts/{li['id']}", headers=H, json={"text": "x"}).status_code == 409
        rep = c.post("/api/workspaces/shop/posts/report", headers=H).json()
        assert rep["total"]["linkedin"] == {"likes": 7, "comments": 2}


def test_a_failed_post_says_why_and_can_be_tried_again(database, tmp_path):
    with TestClient(hub_app(database, tmp_path, LI)) as c:
        c.app.state.http_transport = httpx.MockTransport(lambda r: httpx.Response(401, json={"message": "expired"}))
        li = drafted(c)["linkedin"]
        c.put(f"/api/posts/{li['id']}", headers=H, json={"at": time.time() - 5})
        c.post(f"/api/posts/{li['id']}/approve", headers=H)
        c.portal.call(c.app.state.post_due)
        p = c.get("/api/workspaces/shop/posts", headers=H).json()[0]
        assert p["status"] == "failed" and "401" in p["error"] and "expired" in p["error"]
        assert c.post(f"/api/posts/{li['id']}/retry", headers=H).json()["status"] == "approved"


def test_an_agent_cannot_approve_and_a_network_not_connected_is_said(database, tmp_path):
    with TestClient(hub_app(database, tmp_path)) as c:
        li = drafted(c)["linkedin"]
        assert li["ready"].startswith("connect LinkedIn")
        r = c.post(f"/api/posts/{li['id']}/approve", headers=H)
        assert r.status_code == 409 and "connect LinkedIn" in r.text
        tok = c.post("/api/agents", headers=H, json={"name": "bot", "role": "developer"}).json()["token"]
        assert c.post(f"/api/posts/{li['id']}/approve", headers={"X-Agent-Token": tok}).status_code == 403


@pytest.mark.parametrize("kinds", [["deck", "campaign"]])
def test_a_deck_and_a_campaign_are_two_tasks(database, tmp_path, kinds):
    with TestClient(hub_app(database, tmp_path)) as c:
        c.post("/api/workspaces", headers=H, json={"name": "shop", "repo": "acme/shop"})
        t = c.post("/api/workspaces/shop/consult", headers=H, json={
            "question": "Deep research on GLP-1 in India, a 10 slides deck, then posts on LinkedIn"}).json()
        assert t["title"].startswith("Consult: ") and len(t["also"]) == 1
        other = c.get(f"/api/tasks/{t['also'][0]}", headers=H).json()
        assert other["title"].startswith("Campaign: ") and social.wanted(other["detail"])
        assert "Research and a deck" not in other["detail"] and social.MARK not in t["detail"]


def pil():
    return pytest.importorskip("PIL.Image")


SITE = {"AGENTCOLLAB_PUBLIC_URL": "https://acme.vajra.ink"}


def jpeg(c, url):
    r = c.get(url.replace("https://acme.vajra.ink", ""))
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    return pil().open(io.BytesIO(r.content))


def test_instagram_drafts_get_a_card_and_a_person_can_change_it(database, tmp_path):
    Image = pil()  # noqa: N806
    with TestClient(hub_app(database, tmp_path, SITE)) as c:
        p = drafted(c)
        ig, li = p["instagram"], p["linkedin"]
        assert ig["image_url"].startswith("https://acme.vajra.ink/media/") and not ig["problems"]
        assert not li["image_url"]                                  # LinkedIn posts here are text
        assert jpeg(c, ig["image_url"]).size == (1080, 1350)
        assert c.get("/media/nope.jpg").status_code == 404 and c.get("/media/..%2Fx.jpg").status_code == 404
        again = c.post(f"/api/posts/{ig['id']}/card", headers=H, json={"words": "Booking, in three taps", "style": 2})
        assert again.status_code == 200 and again.json()["image_url"] != ig["image_url"]
        assert c.post(f"/api/posts/{ig['id']}/card", headers=H, json={"words": "🚀 #launch"}).status_code == 400

        tall = io.BytesIO()
        Image.new("RGBA", (600, 1800), (200, 0, 0, 128)).save(tall, "PNG")
        up = c.post(f"/api/posts/{ig['id']}/image", headers=H, content=tall.getvalue())
        assert up.status_code == 200, up.text
        assert jpeg(c, up.json()["image_url"]).size == (600, 750)      # cropped to 4:5
        assert c.post(f"/api/posts/{ig['id']}/image", headers=H, content=b"not a picture").status_code == 400
        tok = c.post("/api/agents", headers=H, json={"name": "bot", "role": "developer"}).json()["token"]
        assert c.post(f"/api/posts/{ig['id']}/card", headers={"X-Agent-Token": tok}, json={}).status_code == 403


def test_without_a_public_address_a_card_says_what_it_needs(database, tmp_path):
    with TestClient(hub_app(database, tmp_path)) as c:
        ig = drafted(c)["instagram"]
        assert not ig["image_url"] and ig["problems"]
        r = c.post(f"/api/posts/{ig['id']}/card", headers=H, json={})
        assert r.status_code == 400 and "AGENTCOLLAB_PUBLIC_URL" in r.text
