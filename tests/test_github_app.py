"""The platform's GitHub App: a workspace installs it on its repositories; its hub acts through short-lived tokens."""
import hashlib
import hmac
import json
import re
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
            return httpx.Response(200, json={"access_token": "ghu_person"})
        if path == "/user/installations":
            assert request.headers["authorization"] == "Bearer ghu_person"
            return httpx.Response(200, json={"installations": [{"id": 77, "app_id": 123}]})
        if path.startswith("/repos/"):
            return httpx.Response(200, json={"full_name": path[7:], "auth": request.headers["authorization"]})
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
    r = browser.get(f"/github/connect/{slug}", follow_redirects=False)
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
    with pytest.raises(Exception, match="made on GitHub by its owner"):
        gh.create_repo("new")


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
    other = p.tenant("acme")
    assert other
    browser.post("/spaces", data={"name": "Beta", "slug": "beta", "csrf": re.search(
        r'name="csrf" value="(\w+)"', browser.get("/spaces").text).group(1)}, follow_redirects=False)
    p.set_installation("beta", 77)                       # 77 is another workspace's: not offered to acme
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
