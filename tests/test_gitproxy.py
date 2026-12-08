"""Git over the hub for hosted runners, and hosted runners as machines of their own kind."""
import base64
import re

import httpx
import pytest
from fastapi.testclient import TestClient

from agentcollab import gitproxy
from agentcollab.github import GitHub
from agentcollab.hub import create_app
from tests.conftest import ADMIN

Z = "0" * 40


def pkt(line: bytes) -> bytes:
    return f"{len(line) + 4:04x}".encode() + line


def push(*refs: str) -> bytes:
    body = b""
    for i, ref in enumerate(refs):
        body += pkt(f"{Z} {'1' * 40} {ref}".encode() + (b"\0report-status side-band-64k" if i == 0 else b"") + b"\n")
    return body + b"0000PACK\x00\x00\x00\x02"


@pytest.fixture
def made(database, tmp_path):
    seen = []

    def github(request: httpx.Request):
        seen.append(request)
        if request.url.path.endswith("/info/refs"):
            svc = request.url.params["service"]
            return httpx.Response(200, content=pkt(f"# service={svc}\n".encode()) + b"0000",
                                  headers={"content-type": f"application/x-{svc}-advertisement"})
        return httpx.Response(200, content=b"0008NAK\n" + b"PACK-from-github",
                              headers={"content-type": "application/x-git-upload-pack-result"})

    app = create_app(database, ADMIN, "mahi", github=GitHub(token="ghs_hubs_own"), files_dir=str(tmp_path / "f"),
                     reap_interval=3600)
    app.state.git_transport = httpx.MockTransport(github)
    with TestClient(app) as c:
        h = {"X-Agent-Token": ADMIN}
        for name, repo in (("shop", "acme/shop"), ("blog", "acme/blog")):
            assert c.post("/api/workspaces", headers=h, json={"name": name, "repo": repo}).status_code == 200
        tok = c.post("/api/agents", headers=h, json={"name": "builder", "workspaces": ["shop"]}).json()["token"]
        yield c, tok, seen


def test_a_clone_goes_through_with_the_hubs_access_never_the_agents_token(made):
    c, tok, seen = made
    auth = {"Authorization": f"Bearer {tok}"}
    r = c.get("/git/acme/shop.git/info/refs", params={"service": "git-upload-pack"}, headers=auth)
    assert r.status_code == 200 and b"# service=git-upload-pack" in r.content
    assert r.headers["content-type"] == "application/x-git-upload-pack-advertisement"
    out = seen[-1]
    assert str(out.url).startswith("https://github.com/acme/shop.git/info/refs")
    assert out.headers["authorization"] == "Basic " + base64.b64encode(b"x-access-token:ghs_hubs_own").decode()
    assert tok not in str(out.headers)
    r = c.post("/git/acme/shop.git/git-upload-pack", content=pkt(b"want " + b"1" * 40 + b"\n") + b"0000",
               headers={**auth, "content-type": "application/x-git-upload-pack-request"})
    assert r.status_code == 200 and r.content.endswith(b"PACK-from-github")
    basic = "Basic " + base64.b64encode(f"x:{tok}".encode()).decode()          # git's own way: the token as password
    assert c.get("/git/acme/shop.git/info/refs", params={"service": "git-upload-pack"},
                 headers={"Authorization": basic}).status_code == 200


def test_strangers_other_projects_and_other_urls_are_refused(made):
    c, tok, seen = made
    auth = {"Authorization": f"Bearer {tok}"}
    url = "/git/acme/shop.git/info/refs"
    r = c.get(url, params={"service": "git-upload-pack"})
    assert r.status_code == 401 and "WWW-Authenticate" in r.headers
    bad = {"Authorization": "Bearer nope"}
    assert c.get(url, params={"service": "git-upload-pack"}, headers=bad).status_code == 401
    r = c.get("/git/acme/blog.git/info/refs", params={"service": "git-upload-pack"}, headers=auth)
    assert r.status_code == 403 and "does not work on blog" in r.text
    other = c.get("/git/acme/other.git/info/refs", params={"service": "git-upload-pack"}, headers=auth)
    assert other.status_code == 404
    assert c.get(url, params={"service": "git-archive"}, headers=auth).status_code == 404
    assert c.get("/git/acme/shop.git/HEAD", headers=auth).status_code == 404
    assert not seen


def test_pushes_go_only_to_agents_branches(made):
    c, tok, seen = made
    h = {"Authorization": f"Bearer {tok}", "content-type": "application/x-git-receive-pack-request"}
    url = "/git/acme/shop.git/git-receive-pack"
    r = c.post(url, content=push("refs/heads/main"), headers=h)
    assert r.status_code == 403 and "default branch" in r.text
    r = c.post(url, content=push("refs/heads/agent/builder/t1-x", "refs/tags/v1"), headers=h)
    assert r.status_code == 403 and "refs/tags/v1" in r.text
    r = c.post(url, content=push("refs/heads/release"), headers=h)
    assert r.status_code == 403 and "their own branches" in r.text
    assert c.post(url, content=b"garbage", headers=h).status_code == 400
    assert not seen
    r = c.post(url, content=push("refs/heads/agent/builder/t1-x", "refs/heads/agentcollab/design-1"), headers=h)
    assert r.status_code == 200 and str(seen[-1].url) == "https://github.com/acme/shop.git/git-receive-pack"
    assert seen[-1].content.startswith(push("refs/heads/agent/builder/t1-x")[:20])


def test_a_hub_without_github_access_says_so(database, tmp_path):
    app = create_app(database, ADMIN, "mahi", github=GitHub(token=""), files_dir=str(tmp_path / "f"),
                     reap_interval=3600)
    with TestClient(app) as c:
        c.post("/api/workspaces", headers={"X-Agent-Token": ADMIN}, json={"name": "shop", "repo": "acme/shop"})
        r = c.get("/git/acme/shop.git/info/refs", params={"service": "git-upload-pack"},
                  headers={"Authorization": f"Bearer {ADMIN}"})
        assert r.status_code == 503 and "connect GitHub" in r.text


def test_push_commands_are_read_from_git_s_own_format():
    assert gitproxy.pushed_refs(push("refs/heads/agent/a/b", "refs/heads/c")) == ["refs/heads/agent/a/b",
                                                                                 "refs/heads/c"]
    assert gitproxy.pushed_refs(pkt(b"shallow " + b"1" * 40) + push("refs/heads/agent/x")) == ["refs/heads/agent/x"]
    for bad in (b"", b"zzzz", b"0009ab", pkt(b"one-word")):
        with pytest.raises(ValueError):
            gitproxy.pushed_refs(bad)
    assert gitproxy.refused(["refs/heads/agent/x"], "main") is None
    assert "default branch" in gitproxy.refused(["refs/heads/agent/x", "refs/heads/main"], "main")


def test_a_hosted_runner_is_its_own_kind_of_machine(made):
    c, tok, seen = made
    h = {"X-Agent-Token": ADMIN}
    made_ = c.post("/api/machines", headers=h, json={"name": "hosted-sg1", "hosted": True}).json()
    assert made_["hosted"] is True
    who = c.get("/api/machine", headers={"Authorization": f"Bearer {made_['token']}"}).json()
    assert who == {"name": "hosted-sg1", "owner": "mahi", "hosted": True}
    laptop = c.post("/api/machines", headers=h, json={"name": "mahi-mac"}).json()
    assert laptop["hosted"] is False
    assert c.get("/api/machine", headers={"Authorization": f"Bearer {laptop['token']}"}).json()["hosted"] is False
    dev = c.post("/api/agents", headers=h, json={"name": "ravi", "kind": "human", "access": "developer"}).json()
    r = c.post("/api/machines", headers={"X-Agent-Token": dev["token"]}, json={"name": "hosted-x", "hosted": True})
    assert r.status_code == 403 and "only an admin" in r.text
    listed = {m["name"]: m["hosted"] for m in c.get("/api/machines", headers=h).json()}
    assert listed == {"hosted-sg1": True, "mahi-mac": False}


def test_the_platform_makes_runner_tokens_and_workspaces_cannot(tmp_path):
    from agentcollab import platform as plat
    from tests.test_platform import DOMAIN, KEY, FakeGoogle
    google = FakeGoogle()
    p = plat.Platform(DOMAIN, str(tmp_path / "platform"), KEY, google=google, owners=["owner@example.com"],
                      files_root=tmp_path / "files", hub_options={"reap_interval": 3600})
    with TestClient(p, base_url=f"http://app.{DOMAIN}") as browser:
        def sign_in(email):
            google.next = email
            browser.cookies.clear()
            browser.get("/auth/start", follow_redirects=False)
            browser.get("/auth/google", params={"code": "c", "state": "s"})
        sign_in("mahi@example.com")
        t = re.search(r'name="csrf" value="(\w+)"', browser.get("/spaces").text).group(1)
        browser.post("/spaces", data={"name": "Acme", "slug": "acme", "csrf": t}, follow_redirects=False)
        h = {"X-Agent-Token": p.admin_token("acme")}
        r = browser.post(f"http://acme.{DOMAIN}/api/machines", headers=h, json={"name": "hosted-x", "hosted": True})
        assert r.status_code == 403 and "platform makes its own runners" in r.text
        sign_in("owner@example.com")
        t = re.search(r"name='csrf' value='(\w+)'", browser.get("/console").text).group(1)
        page = browser.post("/console/acme/runner", data={"name": "hosted-sg1", "csrf": t}).text
        secret = re.search(r"<code>(ac_mch_[^<]+)</code>", page).group(1)
        assert f"https://acme.{DOMAIN}/git/{{repo}}.git" in page
        who = browser.get(f"http://acme.{DOMAIN}/api/machine", headers={"Authorization": f"Bearer {secret}"}).json()
        assert who["name"] == "hosted-sg1" and who["hosted"] is True
