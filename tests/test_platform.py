"""The hosted service: a hub per workspace, at <name>.<domain>, with nothing of one reachable from another."""
import os
import re
import uuid
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from agentcollab import platform as plat
from tests.conftest import PG_URL

DOMAIN = "agentcollab.test"
KEY = "k" * 40


class FakeGoogle:
    """Google, as far as the platform is concerned: who signed in is set by the test."""
    enabled, open, label, key = True, "", "Google", "google"

    def __init__(self):
        self.next = "mahi@example.com"

    def begin(self, redirect):
        return f"https://accounts.google.test/auth?redirect_uri={redirect}", {"state": "s", "redirect": redirect}

    def finish(self, code, state, kept, strict=True):
        return {"subject": self.next, "email": self.next, "name": "", "wanted": "", "listed": False, "domain": ""}


@pytest.fixture
def where(tmp_path):
    if not PG_URL:
        yield str(tmp_path / "platform")
        return
    yield PG_URL


@pytest.fixture
def made(where, tmp_path):
    """A platform, its browser, and a way to sign that browser in as somebody."""
    google = FakeGoogle()
    p = plat.Platform(DOMAIN, where, KEY, owners=["owner@example.com"], google=google,
                      files_root=tmp_path / "files", hub_options={"reap_interval": 3600})
    slugs = []
    with TestClient(p, base_url=f"http://app.{DOMAIN}") as browser:
        def sign_in(email):
            google.next = email
            browser.cookies.clear()
            r = browser.get("/auth/start", follow_redirects=False)
            assert r.status_code == 303 and "accounts.google.test" in r.headers["location"]
            assert browser.get("/auth/google", params={"code": "c", "state": "s"}).status_code == 200
            return browser

        def space(slug, name="A workspace"):
            slug = f"{slug}-{uuid.uuid4().hex[:6]}"
            slugs.append(slug)
            token = re.search(r'name="csrf" value="(\w+)"', browser.get("/spaces").text).group(1)
            r = browser.post("/spaces", data={"name": name, "slug": slug, "csrf": token}, follow_redirects=False)
            assert r.headers["location"].endswith(f"/go/{slug}"), r.headers["location"]
            return slug

        def enter(slug):
            """Through the platform into the workspace: the hand-off, then the workspace's own session."""
            r = browser.get(f"/go/{slug}", follow_redirects=False)
            to = urlparse(r.headers["location"])
            assert to.hostname == f"{slug}.{DOMAIN}" and to.path == "/auth/platform"
            return browser.get(r.headers["location"]), parse_qs(to.query)["code"][0]

        yield p, browser, sign_in, space, enter
    if PG_URL:
        import psycopg
        with psycopg.connect(PG_URL, autocommit=True) as c:
            for s in slugs:
                c.execute(f'drop schema if exists "t_{s.replace("-", "_")}" cascade')
                c.execute("delete from platform.tenants where slug=%s", (s,))


def at(slug):
    return f"http://{slug}.{DOMAIN}"


def test_sign_up_make_a_workspace_and_come_in_as_its_admin(made):
    p, browser, sign_in, space, enter = made
    assert "Continue with Google" in browser.get("/").text
    assert "Privacy" in browser.get("/privacy").text and "Terms of service" in browser.get("/terms").text
    sign_in("mahi@example.com")
    assert "no workspace yet" in browser.get("/spaces").text
    slug = space("acme", "Acme advisory")
    assert "Acme advisory" in browser.get("/spaces").text
    r, _ = enter(slug)
    assert r.status_code == 200 and "mahi" in r.text
    home = browser.get(f"{at(slug)}/app/data/home", headers={"X-AgentCollab": "1"})
    assert home.status_code == 200, home.text
    hub = p.hubs[slug][0].state.store
    me = hub.get_agent("mahi")
    assert me["kind"] == "human" and me["access"] == "admin"


def test_one_workspace_sees_nothing_of_another(made):
    p, browser, sign_in, space, enter = made
    sign_in("mahi@example.com")
    a = space("alpha")
    sign_in("ravi@example.com")
    b = space("beta")
    enter(b)
    sign_in("mahi@example.com")
    enter(a)
    ha, hb = p.hubs[a][0].state.store, p.hubs[b][0].state.store
    ha.create_workspace("secret-project", "mahi/secret")
    assert hb.get_workspace("secret-project") is None and ha.get_workspace("secret-project")
    # a token of one workspace is nobody at another
    token = p.admin_token(a)
    assert browser.get(f"{at(a)}/api/me", headers={"X-Agent-Token": token}).status_code == 200
    assert browser.get(f"{at(b)}/api/me", headers={"X-Agent-Token": token}).status_code == 401
    assert p.admin_token(a) != p.admin_token(b)
    # mahi's session at alpha does not open beta
    assert browser.get(f"{at(b)}/app/data/home", headers={"X-AgentCollab": "1"}).status_code in (401, 403)
    # nor does a hand-off made for alpha, used at beta
    r = browser.get(f"{at(b)}/auth/platform", params={"code": p.handoff(a, "ravi@example.com")})
    assert r.status_code == 403 and "used up or expired" in r.text


def test_a_handoff_is_used_once_expires_and_cannot_be_forged(made):
    p, browser, sign_in, space, enter = made
    sign_in("mahi@example.com")
    slug = space("once")
    r, code = enter(slug)
    assert r.status_code == 200
    again = browser.get(f"{at(slug)}/auth/platform", params={"code": code})
    assert again.status_code == 403 and "used up or expired" in again.text
    forged = code[:-4] + ("0000" if not code.endswith("0000") else "1111")
    assert browser.get(f"{at(slug)}/auth/platform", params={"code": forged}).status_code == 403
    other = plat.Platform.__new__(plat.Platform)
    other.key = b"x" * 40
    assert browser.get(f"{at(slug)}/auth/platform",
                       params={"code": plat.Platform.handoff(other, slug, "mahi@example.com")}).status_code == 403
    assert p.check_handoff(p.sign({"k": "handoff", "t": slug, "e": "a@b.c", "j": "z", "exp": 1}), slug) is None


def test_only_the_owner_and_people_its_admin_invites_come_in(made):
    p, browser, sign_in, space, enter = made
    sign_in("mahi@example.com")
    slug = space("closed")
    enter(slug)
    sign_in("stranger@example.com")
    r, _ = enter(slug)
    assert r.status_code == 403 and "not a member of this workspace" in r.text
    p.hubs[slug][0].state.store.add_invite("stranger@example.com", "developer", "mahi", "")
    r, _ = enter(slug)
    assert r.status_code == 200
    person = p.hubs[slug][0].state.store.get_agent("stranger")
    assert person and person["access"] == "developer"


def test_a_hosted_hub_has_none_of_the_servers_keys_and_runs_nothing_on_it(made, monkeypatch):
    p, browser, sign_in, space, enter = made
    for k in ("GITHUB_TOKEN", "JIRA_URL", "JIRA_TOKEN", "AGENTCOLLAB_ALERT_SLACK", "AGENTCOLLAB_CONNECT_SLACK",
              "AGENTCOLLAB_HUBSPOT_TOKEN", "AGENTCOLLAB_GOOGLE_CLIENT_ID", "AGENTCOLLAB_GOOGLE_CLIENT_SECRET"):
        monkeypatch.setenv(k, "https://server-secret.example" if "URL" in k or "SLACK" in k else "server-secret")
    sign_in("mahi@example.com")
    slug = space("keys")
    enter(slug)
    state = p.hubs[slug][0].state
    assert state.github.token == "" and not state.jira.enabled and not state.confluence.enabled
    assert not state.alerter.on and not state.google.enabled
    assert "server-secret" not in repr(dict(state.env)) and state.env["AGENTCOLLAB_SWARM_URL"] == "off"
    assert state.public_base() == f"https://{slug}.{DOMAIN}"
    token = p.admin_token(slug)
    state.store.create_workspace("app", "mahi/app")
    r = browser.put(f"{at(slug)}/api/workspaces/app", headers={"X-Agent-Token": token},
                      json={"deploy": {"mode": "command", "commands": {"staging": ["rm", "-rf", "/"]}}})
    assert r.status_code == 403 and "run no project's commands" in r.text


def test_a_plan_caps_projects_agents_and_people(made):
    p, browser, sign_in, space, enter = made
    sign_in("mahi@example.com")
    slug = space("small")
    enter(slug)
    h = {"X-Agent-Token": p.admin_token(slug)}
    free = plat.PLANS["free"]
    for i in range(free["projects"]):
        assert browser.post(f"{at(slug)}/api/workspaces", headers=h,
                            json={"name": f"p{i}", "repo": f"mahi/p{i}"}).status_code == 200
    r = browser.post(f"{at(slug)}/api/workspaces", headers=h, json={"name": "more", "repo": "mahi/more"})
    assert r.status_code == 402 and "this plan allows 2 projects" in r.text
    for i in range(free["agents"]):
        assert browser.post(f"{at(slug)}/api/agents", headers=h, json={"name": f"a{i}"}).status_code == 200
    assert browser.post(f"{at(slug)}/api/agents", headers=h, json={"name": "one-more"}).status_code == 402


def test_addresses_names_and_the_owner_console(made):
    p, browser, sign_in, space, enter = made
    sign_in("mahi@example.com")
    token = re.search(r'name="csrf" value="(\w+)"', browser.get("/spaces").text).group(1)
    for bad, why in (("www", "reserved"), ("a", "3 to 30"), ("Ab_c", "3 to 30"), ("-abc", "3 to 30")):
        r = browser.post("/spaces", data={"name": "x", "slug": bad, "csrf": token})
        assert why in r.text, bad
    assert browser.post("/spaces", data={"name": "x", "slug": "nocsrf"}, follow_redirects=False
                        ).headers["location"].endswith("/")
    slug = space("taken")
    r = browser.post("/spaces", data={"name": "x", "slug": slug, "csrf": token})
    assert "is taken" in r.text
    assert browser.get("/console", follow_redirects=False).status_code == 303     # not an owner
    assert browser.get(f"{at('nobody-here')}/api/health").status_code == 404
    sign_in("owner@example.com")
    assert slug in browser.get("/console").text
    t = re.search(r"name='csrf' value='(\w+)'", browser.get("/console").text).group(1)
    browser.post(f"/console/{slug}", data={"status": "suspended", "csrf": t})
    assert p.tenant(slug)["status"] == "suspended"
    assert browser.get(f"{at(slug)}/api/me").status_code == 403
    browser.post(f"/console/{slug}", data={"status": "active", "plan": "pro", "csrf": t})
    assert p.tenant(slug)["plan"] == "pro" and p.tenant(slug)["status"] == "active"


def test_the_pages_carry_the_platforms_brand(made, monkeypatch):
    p, browser, sign_in, space, enter = made
    assert "<b>AgentCollab</b>" in browser.get("/").text and browser.get("/brand/logo").status_code == 404
    monkeypatch.setenv("AGENTCOLLAB_PLATFORM_NAME", "Vajra")
    monkeypatch.setenv("AGENTCOLLAB_PLATFORM_LOGO", "platform-logo.webp")
    r = browser.get("/")
    assert "<title>Vajra</title>" in r.text and 'src="/brand/logo"' in r.text
    logo = browser.get("/brand/logo")
    assert logo.status_code == 200 and logo.headers["content-type"] == "image/webp"
    monkeypatch.setenv("AGENTCOLLAB_PLATFORM_LOGO", "../platform.py")
    assert browser.get("/brand/logo").status_code == 404


def test_the_server_starts_the_platform_when_a_domain_is_set(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTCOLLAB_PLATFORM_DOMAIN", DOMAIN)
    monkeypatch.setenv("AGENTCOLLAB_PLATFORM_KEY", KEY)
    monkeypatch.delenv("AGENTCOLLAB_DATABASE_URL", raising=False)
    monkeypatch.setenv("AGENTCOLLAB_DB", str(tmp_path / "platform.db"))
    p = plat.from_env()
    assert isinstance(p, plat.Platform) and p.domain == DOMAIN and os.path.isdir(tmp_path / "platform")
    p.db.close()
    monkeypatch.setenv("AGENTCOLLAB_PLATFORM_KEY", "short")
    with pytest.raises(RuntimeError, match="at least 32"):
        plat.from_env()


def test_a_proxy_is_told_which_addresses_may_have_certificates(made):
    p, browser, sign_in, space, enter = made
    sign_in("mahi@example.com")
    acme = space("acme")
    ok = lambda d: browser.get("/tls/allowed", params={"domain": d}).status_code == 200  # noqa: E731
    assert ok(DOMAIN) and ok(f"app.{DOMAIN}") and ok(f"www.{DOMAIN}") and ok(f"{acme}.{DOMAIN}")
    assert not ok(f"nobody.{DOMAIN}") and not ok(f"a.{acme}.{DOMAIN}") and not ok("example.org") and not ok("")
