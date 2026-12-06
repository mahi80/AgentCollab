"""A company's own sign-in (Okta, Entra ID, Auth0, Keycloak): any OpenID Connect provider, found from its issuer,
beside Google and with the same rules for who comes in."""
import base64
import hashlib
import json
import time
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from agentcollab.hub import create_app
from agentcollab.sdk import Client
from agentcollab.signin import OIDC

from .conftest import ADMIN, _serve

ISSUER = "https://acme.okta.com"


class FakeOkta:
    def __init__(self):
        self.account = {"sub": "00u1", "email": "Ravi@Acme.com"}        # no email_verified: Entra ID never says
        self.nonce = self.challenge = ""
        self.discovered = 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/.well-known/openid-configuration":
            self.discovered += 1
            return httpx.Response(200, json={"issuer": ISSUER,
                                             "authorization_endpoint": ISSUER + "/oauth2/v1/authorize",
                                             "token_endpoint": ISSUER + "/oauth2/v1/token"})
        assert str(request.url) == ISSUER + "/oauth2/v1/token"
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        made = base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"].encode()).digest()).rstrip(b"=").decode()
        if form["client_secret"] != "okta-secret" or made != self.challenge:
            return httpx.Response(400, json={"error": "invalid_grant"})
        body = {"iss": ISSUER, "aud": "okta-client", "exp": time.time() + 600, "nonce": self.nonce, **self.account}
        part = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()  # noqa: E731
        return httpx.Response(200, json={"id_token": f"{part({'alg': 'RS256'})}.{part(body)}.c2ln"})


@pytest.fixture
def okta():
    return FakeOkta()


@pytest.fixture
def hub(database, tmp_path, okta):
    app = create_app(database, ADMIN, "mahi", files_dir=str(tmp_path / "files"), sso=OIDC(
        ISSUER, "Okta", client_id="okta-client", client_secret="okta-secret", allowed="@acme.com",
        transport=httpx.MockTransport(okta.handler)))
    server, t, url = _serve(app)
    yield url
    server.should_exit = True
    t.join(5)


def sign_in(hub, okta, **account):
    okta.account = {**okta.account, **account}
    browser = httpx.Client(base_url=hub, follow_redirects=False)
    r = browser.get("/ui/login/sso")
    assert r.status_code == 303 and r.headers["location"].startswith(ISSUER + "/oauth2/v1/authorize?")
    asked = {k: v[0] for k, v in parse_qs(urlsplit(r.headers["location"]).query).items()}
    assert asked["redirect_uri"].endswith("/ui/login/sso/callback") and "prompt" not in asked
    okta.nonce, okta.challenge = asked["nonce"], asked["code_challenge"]
    return browser, browser.get("/ui/login/sso/callback", params={"code": "c", "state": asked["state"]})


def test_the_company_sign_in_lets_in_its_own_people(hub, okta):
    page = httpx.get(hub + "/").text
    assert "Continue with Okta" in page and "Continue with Google" not in page
    browser, r = sign_in(hub, okta)
    assert r.status_code == 200 and "Welcome, ravi" in r.text
    me = Client(hub, browser.cookies["ac_token"]).me()
    assert me["name"] == "ravi" and me["access"] == "developer"
    assert okta.discovered == 1                                               # found once, then kept
    _, r = sign_in(hub, okta, sub="00u2", email="eve@other.com")
    assert r.status_code == 403 and "is not on this hub" in r.text           # not the company's
    _, r = sign_in(hub, okta, sub="00u3", email="sam@acme.com", email_verified=False)
    assert r.status_code == 403 and "no verified email" in r.text
    audit = Client(hub, ADMIN).audit(limit=50)
    assert any(e["action"] == "signin" and e["detail"].get("via") == "sso" for e in audit)


def test_a_provider_that_cannot_be_found_says_so(database, tmp_path):
    app = create_app(database, ADMIN, "mahi", files_dir=str(tmp_path / "files"), sso=OIDC(
        ISSUER, "Okta", client_id="c", client_secret="s",
        transport=httpx.MockTransport(lambda r: httpx.Response(500))))
    server, t, url = _serve(app)
    try:
        r = httpx.get(url + "/ui/login/sso")
        assert r.status_code == 503 and "Okta could not be reached" in r.text
        assert httpx.get(url + "/ui/login/google").status_code == 404           # Google is not set up here
    finally:
        server.should_exit = True
        t.join(5)
