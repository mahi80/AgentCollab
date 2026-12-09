"""The platform's GitHub App: a workspace installs it on its repositories; its hub acts through short-lived tokens."""
import hashlib
import hmac
import json
import re
import time
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi.testclient import TestClient

from agentcollab import platform as plat
from agentcollab.github_app import GitHubApp, InstallationGitHub
from tests.test_platform import DOMAIN, KEY, FakeGoogle

jwt = pytest.importorskip("jwt")
rsa = pytest.importorskip("cryptography.hazmat.primitives.asymmetric.rsa")
from cryptography.hazmat.primitives import serialization  # noqa: E402

SECRET = "app-webhook-secret"


@pytest.fixture
def made(tmp_path):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption()).decode()
    public = key.public_key()
    calls = []

    def github(request: httpx.Request):
        calls.append(request)
        path = request.url.path
        if path.startswith("/app/installations/") and path.endswith("/access_tokens"):
            claims = jwt.decode(request.headers["authorization"][7:], public, algorithms=["RS256"])
            assert claims["iss"] == "123"
            return httpx.Response(201, json={"token": f"ghs_inst{path.split('/')[3]}",
                                             "expires_at": "2099-01-01T00:00:00Z"})
        if path == "/login/oauth/access_token":
            form = parse_qs(request.content.decode())
            if form.get("grant_type") == ["refresh_token"]:
                assert form["refresh_token"] == ["ghr_old"]
                return httpx.Response(200, json={"access_token": "ghu_fresh", "refresh_token": "ghr_new",
                                                 "expires_in": 28800, "refresh_token_expires_in": 15811200})
            return httpx.Response(200, json={"access_token": "ghu_person", "refresh_token": "ghr_old",
                                             "expires_in": 28800, "refresh_token_expires_in": 15811200})
        if path.startswith("/app/installations/") and request.method == "GET":
            jwt.decode(request.headers["authorization"][7:], public, algorithms=["RS256"])
            n = int(path.split("/")[3])
            return httpx.Response(200, json={"id": n, "repository_selection": "selected", "account": (
                {"login": "acme-co", "type": "Organization"} if n == 88 else {"login": "mahi", "type": "User"})})
        if path == "/user/repos" and request.method == "POST":
            if json.loads(request.content)["name"] == "taken":
                return httpx.Response(422, json={"message": "Repository creation failed.",
                                                 "errors": [{"message": "name already exists on this account"}]})
            return httpx.Response(201, json={"id": 501, "full_name": "mahi/" + json.loads(request.content)["name"],
                                             "private": json.loads(request.content)["private"],
                                             "auth": request.headers["authorization"]})
        if path.startswith("/orgs/") and request.method == "POST":
            return httpx.Response(201, json={"id": 601, "full_name": "acme-co/" + json.loads(request.content)["name"],
                                             "private": True, "auth": request.headers["authorization"]})
        if path.startswith("/user/installations/") and request.method == "PUT":
            return httpx.Response(204)
        if path == "/user/installations":
            assert request.headers["authorization"] == "Bearer ghu_person"
            return httpx.Response(200, json={"installations": [{"id": 77, "app_id": 123}]})
        if path.startswith("/repos/"):
            return httpx.Response(200, json={"id": 502, "full_name": path[7:],
                                             "auth": request.headers["authorization"]})
        return httpx.Response(404, json={"message": "no"})

    app = GitHubApp("123", "agentcollab-test", pem.replace("\n", "\\n"), "Iv1.client", "secret", SECRET,
                    transport=httpx.MockTransport(github))
    google = FakeGoogle()
    p = plat.Platform(DOMAIN, str(tmp_path / "platform"), KEY, google=google, files_root=tmp_path / "files",
                      hub_options={"reap_interval": 3600}, github_app=app)
    with TestClient(p, base_url=f"http://app.{DOMAIN}") as browser:
        def sign_in(email):
            google.next = email
            browser.cookies.clear()
            browser.get("/auth/start", follow_redirects=False)
            browser.get("/auth/google", params={"code": "c", "state": "s"})
        sign_in("mahi@example.com")
        token = re.search(r'name="csrf" value="(\w+)"', browser.get("/spaces").text).group(1)
        browser.post("/spaces", data={"name": "Acme", "slug": "acme", "csrf": token}, follow_redirects=False)
        yield p, browser, sign_in, calls


def connect(browser, slug="acme"):
    page = browser.get(f"/github/connect/{slug}").text
    assert "All repositories" in page and f"/github/connect/{slug}?go=1" in page   # what to choose, first
    r = browser.get(f"/github/connect/{slug}?go=1", follow_redirects=False)
    to = urlparse(r.headers["location"])
    assert to.netloc == "github.com" and to.path == "/login/oauth/authorize"      # sign in to GitHub first
    q = parse_qs(to.query)
    assert q["client_id"] == ["Iv1.client"] and q["redirect_uri"][0].endswith("/github/installed")
    return q["state"][0]


def test_an_owner_installs_the_app_and_the_hub_acts_through_it(made):
    p, browser, sign_in, calls = made
    assert "Connect GitHub" in browser.get("/spaces").text
    state = connect(browser)
    r = browser.get("/github/installed", params={"installation_id": 77, "state": state, "code": "c"},
                    follow_redirects=False)
    assert r.headers["location"].endswith("/spaces") and p.tenant("acme")["github_installation"] == 77
    assert "GitHub connected" in browser.get("/spaces").text
    gh = browser.portal.call(p.hub, "acme").state.github.target
    assert isinstance(gh, InstallationGitHub) and gh.enabled
    assert gh.repo("acme-co/site")["auth"] == "Bearer ghs_inst77"
    gh.repo("acme-co/site")
    assert sum(1 for c in calls if c.url.path.endswith("/access_tokens")) == 1      # kept, not asked again
    assert p.github_user("acme") == "ghu_person"          # the owner's sign-in is kept, sealed
    assert "ghu_person" not in str(p.tenant("acme")["github_user"])


def test_an_installation_is_tied_only_when_github_confirms_it_is_the_installers(made):
    p, browser, sign_in, calls = made
    state = connect(browser)
    r = browser.get("/github/installed", params={"installation_id": 99, "state": state, "code": "c"})
    assert "did not confirm" in r.text and not p.tenant("acme")["github_installation"]
    r = browser.get("/github/installed", params={"installation_id": 77, "state": state})       # no sign-in code
    assert "did not confirm" in r.text
    sign_in("other@example.com")
    r = browser.get("/github/installed", params={"installation_id": 77, "state": state, "code": "c"})
    assert "Start again" in r.text and not p.tenant("acme")["github_installation"]
    assert browser.get("/github/connect/acme", follow_redirects=False).headers["location"].endswith("/spaces")


def test_the_apps_events_reach_the_right_workspace_signed_with_its_secret(made):
    p, browser, sign_in, calls = made
    browser.get("/github/installed", params={"installation_id": 77, "state": connect(browser), "code": "c"})
    body = json.dumps({"zen": "hi", "installation": {"id": 77}}).encode()
    sig = "sha256=" + hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
    r = browser.post("/github/webhook", content=body, headers={"x-hub-signature-256": sig, "x-github-event": "ping",
                                                                "content-type": "application/json"})
    assert r.status_code == 200 and r.json()["to"] == "acme"
    assert browser.post("/github/webhook", content=body, headers={"x-hub-signature-256": "sha256=00"}
                        ).status_code == 401
    stranger = json.dumps({"installation": {"id": 5}}).encode()
    r = browser.post("/github/webhook", content=stranger, headers={
        "x-hub-signature-256": "sha256=" + hmac.new(SECRET.encode(), stranger, hashlib.sha256).hexdigest()})
    assert r.json()["to"] is None
    gone = json.dumps({"action": "deleted", "installation": {"id": 77}}).encode()
    r = browser.post("/github/webhook", content=gone, headers={
        "x-github-event": "installation",
        "x-hub-signature-256": "sha256=" + hmac.new(SECRET.encode(), gone, hashlib.sha256).hexdigest()})
    assert r.json()["uninstalled"] and not p.tenant("acme")["github_installation"]
    assert p.settings(p.tenant("acme"))["GITHUB_WEBHOOK_SECRET"] == p.webhook_secret("acme") != SECRET


def test_an_installation_made_before_is_linked_by_signing_in(made):
    p, browser, sign_in, calls = made
    r = browser.get("/github/installed", params={"state": connect(browser), "code": "c"}, follow_redirects=False)
    assert r.headers["location"].endswith("/spaces") and p.tenant("acme")["github_installation"] == 77


def test_with_no_installation_signing_in_goes_on_to_install(made):
    p, browser, sign_in, calls = made
    p.set_installation("acme", None)
    real = p.github_app.transport

    def none_yet(r):
        if r.url.path == "/user/installations":
            return httpx.Response(200, json={"installations": []})
        return real.handle_request(r)
    p.github_app.transport = httpx.MockTransport(none_yet)
    state = connect(browser)
    r = browser.get("/github/installed", params={"state": state, "code": "c"}, follow_redirects=False)
    to = urlparse(r.headers["location"])
    assert to.path == "/apps/agentcollab-test/installations/new" and parse_qs(to.query)["state"] == [state]
    assert not p.tenant("acme")["github_installation"]


def test_github_says_why_a_sign_in_failed(made):
    p, browser, sign_in, calls = made
    p.github_app.transport = httpx.MockTransport(lambda r: httpx.Response(
        200, json={"error": "incorrect_client_credentials",
                   "error_description": "The client_id and/or client_secret passed are incorrect."}))
    r = browser.get("/github/installed", params={"state": connect(browser), "code": "c"})
    assert "client_secret passed are incorrect" in r.text


def test_a_new_private_repository_is_made_on_the_owners_account_and_let_in(made):
    p, browser, sign_in, calls = made
    browser.get("/github/installed", params={"installation_id": 77, "state": connect(browser), "code": "c"})
    gh = browser.portal.call(p.hub, "acme").state.github.target
    got = gh.create_repo("shop", description="a shop")
    assert got["full_name"] == "mahi/shop" and got["created_now"] and got["auth"] == "Bearer ghu_person"
    put = [c for c in calls if c.method == "PUT"]
    assert [c.url.path for c in put] == ["/user/installations/77/repositories/501"]     # the app reaches it at once
    again = gh.create_repo("taken")                       # already there: used as it is
    assert again["full_name"] == "mahi/taken" and not again["created_now"]


def test_on_an_organisation_the_app_makes_it_itself(made):
    p, browser, sign_in, calls = made
    gh = p.github_app.github(88)
    got = gh.create_repo("site")
    assert got["full_name"] == "acme-co/site" and got["auth"] == "Bearer ghs_inst88"
    assert not [c for c in calls if c.method == "PUT"]


def test_with_no_sign_in_kept_it_asks_to_connect_again(made):
    p, browser, sign_in, calls = made
    p.set_installation("acme", 77)                       # linked, but no sign-in of theirs kept
    gh = p.github_app.github(77, user=lambda: p.github_user("acme"))
    with pytest.raises(Exception, match="Connect GitHub"):
        gh.create_repo("shop")


def test_a_sign_in_about_to_run_out_is_renewed(made):
    p, browser, sign_in, calls = made
    browser.get("/github/installed", params={"installation_id": 77, "state": connect(browser), "code": "c"})
    p.keep_github_user("acme", {"access_token": "ghu_person", "refresh_token": "ghr_old", "expires_at": 1,
                                "refresh_expires_at": 0})
    assert p.github_user("acme") == "ghu_fresh" == p.github_user("acme")       # renewed once, then kept
    p.keep_github_user("acme", {"access_token": "x", "refresh_token": "ghr_old", "expires_at": 1,
                                "refresh_expires_at": 2})                       # the refresh token ran out too
    assert p.github_user("acme") == ""


def test_new_project_makes_its_repository(made):
    p, browser, sign_in, calls = made
    browser.get("/github/installed", params={"installation_id": 77, "state": connect(browser), "code": "c"})
    hub = browser.portal.call(p.hub, "acme")
    with TestClient(hub, base_url=f"http://acme.{DOMAIN}") as c:
        c.headers["X-Agent-Token"] = p.admin_token("acme")
        r = c.post("/api/github/repos", json={"name": "shop"})
        assert r.status_code == 200 and r.json()["repo"] == "mahi/shop" and r.json()["private"]
        assert c.post("/api/github/repos", json={"name": "bad name"}).status_code == 422


def test_the_coach_says_in_plain_words_how_to_connect_github_on_the_platform(made):
    p, browser, sign_in, calls = made
    hub = browser.portal.call(p.hub, "acme")
    with TestClient(hub, base_url=f"http://acme.{DOMAIN}") as c:
        h = {"X-Agent-Token": p.admin_token("acme")}
        said = c.post("/api/coach", headers=h, json={"text": "connect github"}).json()["say"]
        assert "needs no token" in said and f"https://app.{DOMAIN}/spaces" in said and "Fine-grained" not in said
    browser.get("/github/installed", params={"installation_id": 77, "state": connect(browser), "code": "c"})
    hub = browser.portal.call(p.hub, "acme")
    with TestClient(hub, base_url=f"http://acme.{DOMAIN}") as c:
        said = c.post("/api/coach", headers={"X-Agent-Token": p.admin_token("acme")},
                      json={"text": "connect github"}).json()["say"]
        assert "already connected" in said


def test_a_repository_github_will_not_let_the_app_into_is_kept_with_a_way_in(made):
    p, browser, sign_in, calls = made
    browser.get("/github/installed", params={"installation_id": 77, "state": connect(browser), "code": "c"})
    gh = browser.portal.call(p.hub, "acme").state.github.target
    real = gh.http._transport

    def refuse(request):
        if request.method == "PUT":
            return httpx.Response(403, json={"message": "Resource not accessible by integration"})
        return real.handle_request(request)
    gh.http._transport = httpx.MockTransport(refuse)
    got = gh.create_repo("shop")
    assert got["created_now"] and "mahi/shop" in got["needs_access"]
    assert "settings/installations/77" in got["needs_access"]


def test_one_persons_workspaces_share_their_github_installation(made):
    p, browser, sign_in, calls = made
    browser.get("/github/installed", params={"installation_id": 77, "state": connect(browser), "code": "c"})
    token = re.search(r'name="csrf" value="(\w+)"', browser.get("/spaces").text).group(1)
    browser.post("/spaces", data={"name": "Beta", "slug": "beta", "csrf": token}, follow_redirects=False)
    state = p.sign({"k": "github", "t": "beta", "e": p.tenant("beta")["owner_email"], "exp": time.time() + 600})
    r = browser.get("/github/installed", params={"state": state, "code": "c"}, follow_redirects=False)
    assert r.headers["location"].endswith("/spaces")
    assert p.tenant("acme")["github_installation"] == p.tenant("beta")["github_installation"] == 77
    assert [t["slug"] for t in p.all_by_installation(77)] == ["acme", "beta"]
