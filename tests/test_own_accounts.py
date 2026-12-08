"""Each person's own LinkedIn, Facebook Page and Instagram: connected by them, posts on them approved only by them."""
import time

import httpx
from fastapi.testclient import TestClient

from agentcollab import social
from tests.test_social import LI, H, drafted, hub_app


def graph(calls):
    def answer(r: httpx.Request) -> httpx.Response:
        calls.append(r)
        u = str(r.url)
        if r.url.host == "api.linkedin.com" and r.url.path == "/v2/userinfo":
            ok = r.headers.get("authorization") == "Bearer li-mine"
            return httpx.Response(200 if ok else 401, json={"sub": "abc123", "name": "Maahi"} if ok else
                                  {"message": "invalid token"})
        if r.url.host == "api.linkedin.com" and r.method == "POST":
            return httpx.Response(201, headers={"x-restli-id": "urn:li:share:7"})
        if r.url.path.endswith("/me/accounts"):
            return httpx.Response(200, json={"data": [{"id": "pg1", "name": "Maahi Consulting",
                                                       "access_token": "page-token"}]})
        if r.url.path.endswith("/pg1") and "instagram_business_account" in u:
            return httpx.Response(200, json={"instagram_business_account": {"id": "ig9"}})
        if r.url.path.endswith("/pg1"):
            return httpx.Response(200, json={"name": "Maahi Consulting"})
        if r.url.path.endswith("/ig9"):
            return httpx.Response(200, json={"username": "maahi.consults"})
        return httpx.Response(404, json={"error": {"message": "no"}})
    return httpx.MockTransport(answer)


def test_whoami_finds_what_a_layman_cannot():
    calls: list = []
    said, found = social.whoami("linkedin", {"token": "li-mine"}, graph(calls))
    assert found == {"author": "urn:li:person:abc123"} and "Maahi" in said and "your profile" in said
    said, found = social.whoami("facebook", {"token": "user-token"}, graph(calls))
    assert found == {"page": "pg1", "token": "page-token"} and "Maahi Consulting" in said
    said, found = social.whoami("instagram", {"token": "page-token", "account": "pg1"}, graph(calls))
    assert found == {"account": "ig9"} and "@maahi.consults" in said


def test_a_person_connects_their_own_and_posts_go_out_there(database, tmp_path):
    calls: list = []
    with TestClient(hub_app(database, tmp_path, LI)) as c:          # the workspace has its own LinkedIn page too
        c.app.state.http_transport = graph(calls)
        r = c.put("/api/me/connections/linkedin", headers=H, json={"values": {"token": "li-mine"}})
        assert r.status_code == 200 and r.json()["ok"], r.text
        li = next(k for k in r.json()["kinds"] if k["kind"] == "linkedin")
        assert li["connected"] and next(f for f in li["fields"] if f["name"] == "author")["value"] == \
            "urn:li:person:abc123"
        fb = c.put("/api/me/connections/facebook", headers=H, json={"values": {"token": "user-token"}}).json()
        assert fb["ok"] and "Maahi Consulting" in fb["said"]
        ig = c.put("/api/me/connections/instagram", headers=H, json={"values": {}}).json()
        assert ig["ok"] and "@maahi.consults" in ig["said"]                  # found through the Facebook Page
        assert c.get("/api/me/connections", headers=H).json()["kinds"][2]["connected"]

        posts = drafted(c)                                              # asked by mahi (the admin token)
        post = posts["linkedin"]
        assert post["owner"] == "mahi" and post["goes_as"] == "mahi's own LinkedIn" and not post["ready"]
        c.put(f"/api/posts/{post['id']}", headers=H, json={"at": time.time() - 5})
        assert c.post(f"/api/posts/{post['id']}/approve", headers=H).json()["status"] == "approved"
        c.portal.call(c.app.state.post_due)
        sent = [x for x in calls if x.url.host == "api.linkedin.com" and x.method == "POST"][-1]
        assert sent.headers["authorization"] == "Bearer li-mine" and b"urn:li:person:abc123" in sent.content
        # back to the workspace's page: its own token and author, never mixed
        back = c.put(f"/api/posts/{posts['instagram']['id']}", headers=H, json={"owner": ""}).json()
        assert back["goes_as"] == "the workspace's Instagram Business"
        assert c.delete("/api/me/connections/linkedin", headers=H).status_code == 200


def test_only_the_owner_approves_a_post_on_their_own_account(database, tmp_path):
    with TestClient(hub_app(database, tmp_path)) as c:
        c.app.state.http_transport = graph([])
        c.put("/api/me/connections/linkedin", headers=H, json={"values": {"token": "li-mine"}})
        post = drafted(c)["linkedin"]
        lead = c.post("/api/agents", headers=H, json={"name": "lena", "kind": "human", "access": "lead"})
        assert lead.status_code == 200, lead.text
        tok = {"X-Agent-Token": lead.json()["token"]}
        r = c.post(f"/api/posts/{post['id']}/approve", headers=tok)
        assert r.status_code == 403 and "only mahi approves it" in r.text
        assert c.put(f"/api/posts/{post['id']}", headers=tok, json={"owner": "mahi"}).status_code == 403
        moved = c.put(f"/api/posts/{post['id']}", headers=tok, json={"owner": ""})      # to the workspace's page
        assert moved.status_code == 200 and moved.json()["goes_as"] == "the workspace's LinkedIn"


def test_the_coach_connects_your_own_linkedin_even_if_you_are_not_an_admin(database, tmp_path):
    with TestClient(hub_app(database, tmp_path)) as c:
        c.app.state.http_transport = graph([])
        got = c.post("/api/coach", headers=H, json={"text": "connect linkedin"}).json()
        assert got["field"] == "token" and got["secret"]
        done = c.post("/api/coach", headers=H, json={"text": "li-mine"}).json()
        assert "Your own LinkedIn is connected" in done["say"] and "Maahi" in done["say"]   # the author was found


class People:
    """The platform's people tables, as a hub sees them."""
    def __init__(self):
        self.kept, self.acc = {}, {}

    def get(self, email):
        return self.kept.get(email, {})

    def put(self, email, profile):
        self.kept[email] = profile

    def places(self, email):
        return []

    def accounts(self, email):
        return dict(self.acc.get(email, {}))

    def put_account(self, email, kind, values):
        mine = self.acc.setdefault(email, {})
        if values is None:
            mine.pop(kind, None)
        else:
            mine[kind] = (values, time.time())


def test_your_own_accounts_follow_you_to_every_workspace(tmp_path):
    from agentcollab.hub import create_app
    from tests.conftest import ADMIN
    people = People()

    def made(n):
        app = create_app(str(tmp_path / f"{n}.db"), ADMIN, "mahi", files_dir=str(tmp_path / n), reap_interval=3600,
                         env={"AGENTCOLLAB_PUBLIC_URL": f"https://{n}.vajra.ink"}, profiles=people,
                         secret_key=f"secret-{n}")
        app.state.store.link_identity("platform", "mahi@example.com", "mahi@example.com", "mahi")
        return app

    with TestClient(made("zydus")) as a:
        a.app.state.http_transport = graph([])
        assert a.put("/api/me/connections/linkedin", headers=H, json={"values": {"token": "li-mine"}}).json()["ok"]
        assert a.get("/api/me/connections", headers=H).json()["everywhere"]
        assert people.acc["mahi@example.com"]["linkedin"][0]["author"] == "urn:li:person:abc123"
        assert a.app.state.store.person_connections("mahi") == []            # kept once, by the platform
    with TestClient(made("acme")) as b:
        li = b.get("/api/me/connections", headers=H).json()["kinds"][0]
        assert li["kind"] == "linkedin" and li["connected"]
        post = drafted(b)["linkedin"]
        assert post["goes_as"] == "mahi's own LinkedIn" and not post["ready"]
        assert b.delete("/api/me/connections/linkedin", headers=H).status_code == 200
        assert "linkedin" not in people.acc["mahi@example.com"]
