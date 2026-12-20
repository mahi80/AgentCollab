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
    # the owner's own plan for test workspaces: no model allowance, never offered or priced
    browser.post(f"/console/{slug}", data={"status": "active", "plan": "internal", "csrf": t})
    assert p.tenant(slug)["plan"] == "internal"
    stand = p.gateway.limits_now(slug, p.limits(slug, "internal"))
    assert stand["window"] is None and stand["week_cap"] is None and not stand["over"]
    assert "internal" not in browser.get("/pricing").text.lower()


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


# ---------- who may use the platform: the owner's console ----------

def owner_token(browser):
    return re.search(r"name=.csrf. value=.(\w+)", browser.get("/console?tab=settings").text).group(1)


def mail_box(p):
    sent = []
    p.mailer.smtp["host"] = "smtp.test"
    p.mailer.mail = sent.append
    return sent


def test_held_sign_ups_wait_for_the_owner_who_approves_them(made):
    p, browser, sign_in, space, enter = made
    sent = mail_box(p)
    new = f"new-{uuid.uuid4().hex[:6]}@example.com"
    sign_in("owner@example.com")
    browser.post("/console/settings", data={"mode": "hold", "csrf": owner_token(browser)})
    try:
        assert p.accounts.mode == "hold"
        sign_in(new)
        page = browser.get("/spaces").text
        assert "waits for approval" in page and "Make a workspace" not in page
        token = re.search(r'name="csrf" value="(\w+)"', page)
        assert token is None                                     # no form to make one
        assert any(new in m["Subject"] for m in sent)            # the owner is told
        assert not p.accounts.may_create(new)
        sign_in("owner@example.com")
        assert new in browser.get("/console?tab=waiting").text
        browser.post("/console/people", data={"email": new, "status": "active", "csrf": owner_token(browser)})
        assert p.accounts.account(new)["status"] == "active" and p.accounts.account(new)["decided_by"]
        assert any(m["To"] == new and "approved" in m["Subject"] for m in sent)
        sign_in(new)
        assert "Make a workspace" in browser.get("/spaces").text
    finally:
        p.accounts.set_mode("open")


def test_a_blocked_person_or_domain_cannot_sign_in_and_their_workspaces_can_pause(made):
    p, browser, sign_in, space, enter = made
    who = f"bad-{uuid.uuid4().hex[:6]}@example.com"
    sign_in(who)
    slug = space("bad")
    sign_in("owner@example.com")
    browser.post("/console/people", data={"email": who, "status": "blocked", "pause": "1",
                                          "csrf": owner_token(browser)})
    assert p.tenant(slug)["status"] == "suspended"
    p.google.next = who
    browser.cookies.clear()
    browser.get("/auth/start", follow_redirects=False)
    r = browser.get("/auth/google", params={"code": "c", "state": "s"}, follow_redirects=False)
    assert r.status_code == 303 and "cannot%20sign%20in" in r.headers["location"]
    assert p.accounts.signins(who)[0]["outcome"] == "refused"
    # an owner cannot be blocked, and a blocked domain keeps everyone at it out
    sign_in("owner@example.com")
    r = browser.post("/console/people", data={"email": "owner@example.com", "status": "blocked",
                                              "csrf": owner_token(browser)})
    assert r.status_code == 400
    domain = f"spam-{uuid.uuid4().hex[:6]}.test"
    browser.post("/console/domains", data={"domain": domain, "do": "add", "csrf": owner_token(browser)})
    try:
        assert p.accounts.blocked(f"anyone@{domain}")
        assert domain in browser.get("/console?tab=settings").text
    finally:
        browser.post("/console/domains", data={"domain": domain, "do": "remove", "csrf": owner_token(browser)})
    assert not p.accounts.blocked(f"anyone@{domain}")


def test_one_device_signing_in_as_a_new_google_account_is_flagged_not_blocked(made):
    p, browser, sign_in, space, enter = made
    first, second = (f"{n}-{uuid.uuid4().hex[:6]}@example.com" for n in ("first", "second"))
    sign_in(first)
    mark = browser.cookies.get(plat.DEVICE)
    assert mark and len(mark) >= 16
    p.google.next = second                                    # the same browser: its cookies kept
    browser.get("/auth/start", follow_redirects=False)
    browser.get("/auth/google", params={"code": "c", "state": "s"})
    a = p.accounts.account(second)
    assert a["status"] == "active" and a["flags"][0]["with"] == [first] and not a["reviewed"]
    assert p.accounts.signins(second)[0]["device"] == mark
    sign_in("owner@example.com")
    page = browser.get("/console?tab=flags").text
    assert second in page and "Same device as" in page
    assert first in browser.get("/console/person", params={"email": second}).text
    browser.post("/console/people", data={"email": second, "status": "reviewed", "csrf": owner_token(browser)})
    assert second not in [x["email"] for x in p.accounts.flagged()]


def test_owners_are_told_once_as_a_workspace_runs_low_and_old_sign_ins_are_forgotten(made, monkeypatch):
    p, browser, sign_in, space, enter = made
    sent = mail_box(p)
    who = f"low-{uuid.uuid4().hex[:6]}@example.com"
    sign_in(who)
    slug = space("low")
    level = {"pct": 50}
    real = p.allowance
    monkeypatch.setattr(p, "allowance", lambda s: {**real(s), "pct": level["pct"]} if s == slug else real(s))

    def told():
        return [m for m in sent if m["To"] == who]
    assert slug not in p.notify_low()
    level["pct"] = 85
    assert slug in p.notify_low() and "85%" in told()[-1]["Subject"]
    assert slug not in p.notify_low()                         # once
    level["pct"] = 100
    assert slug in p.notify_low() and len(told()) == 2
    assert "used up" in browser.get("/spaces").text           # and on their page
    level["pct"] = 10
    p.notify_low()
    level["pct"] = 90
    assert slug in p.notify_low() and len(told()) == 3        # again after it dropped back
    # forgetting: a sign-in older than the retention is swept once a day
    p.db.execute("insert into signins(email, at, ip) values(?,?,?)", (who, 1.0, "203.0.113.9"))
    p.accounts.put("daily", "")
    assert p.daily()
    assert not p.daily()                                      # once a day
    assert all(r["at"] > 1.0 for r in p.accounts.signins(who))


def test_the_coach_leads_with_a_low_allowance():
    from agentcollab import coach
    facts = {"drafts": 0, "waiting": 0, "needs": {}, "connected": set(), "stale": [], "decks": [], "projects": ["x"],
             "profile": {"goal": "y"}, "allowance": "85% of the weekly model allowance is used."}
    assert coach.next_steps(facts)[0] == {"say": facts["allowance"], "do": "usage", "label": "See usage"}


def test_the_coach_cuts_titles_at_a_word_and_counts_in_good_english():
    from agentcollab import coach
    assert coach.cut("Make a board deck on bringing UFG under 2%: the answer, where the gas goes, the", 60) == \
        "Make a board deck on bringing UFG under 2%: the answer…"
    assert coach.cut("short", 60) == "short"
    facts = {"drafts": 1, "waiting": 1, "needs": {}, "connected": set(), "stale": [], "decks": [],
             "projects": ["x"], "profile": {"goal": "y"}}
    says = [s["say"] for s in coach.next_steps(facts)]
    assert "1 post waits for your approval." in says and "1 thing waits for your answer." in says


def test_the_refund_and_contact_pages_payment_reviewers_look_for(made, monkeypatch):
    p, browser, sign_in, space, enter = made
    monkeypatch.setenv("AGENTCOLLAB_BILLING_NAME", "Example Advisory LLP")
    monkeypatch.setenv("AGENTCOLLAB_SUPPORT_PHONE", "+91 90000 00000")
    refunds = browser.get("/refunds").text
    assert "Within 7 days of your first payment" in refunds and "nothing is shipped" in refunds
    contact = browser.get("/contact").text
    assert "Example Advisory LLP" in contact and "+91 90000 00000" in contact and "Address" not in contact
    assert 'href="/refunds"' in browser.get("/terms").text and 'href="/contact"' in browser.get("/").text


def test_payments_can_be_switched_off(monkeypatch, tmp_path):
    env = {"AGENTCOLLAB_PLATFORM_DOMAIN": "example.test", "AGENTCOLLAB_DB": str(tmp_path / "p"),
           "AGENTCOLLAB_PLATFORM_KEY": "k" * 40, "PHONEPE_CLIENT_ID": "c", "PHONEPE_CLIENT_SECRET": "s",
           "AGENTCOLLAB_FILES": str(tmp_path / "f")}
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    assert plat.from_env().billing.on
    monkeypatch.setenv("AGENTCOLLAB_PAYMENTS", "off")
    assert not plat.from_env().billing.on


def test_what_waits_for_a_person_is_emailed_to_the_workspaces_owner(made):
    """A hosted workspace was given no way to tell anyone that something waited for them: #224's request to write
    its CI workflow, a person's to allow, waited for days with nobody looking (R14). Where the platform can send
    mail, the workspace's owner hears of it; the mail server's settings stay the platform's."""
    p, browser, sign_in, space, enter = made
    sent = mail_box(p)
    sign_in("mahi@example.com")
    slug = space("alerts")
    enter(slug)
    hub = p.hubs[slug][0].state
    assert hub.alerter.channels == {"slack": False, "teams": False, "email": True}
    assert hub.alerter.emails == ["mahi@example.com"] and hub.alerter.after == p.mailer.after
    assert "AGENTCOLLAB_SMTP_PASSWORD" not in p.settings(p.tenant(slug))
    hub.alerter.email(hub.alerter.emails, "test", "something waits")
    assert sent and sent[-1]["To"] == "mahi@example.com"



def test_the_public_pages_no_longer_offer_agents_on_your_laptop(tmp_path):
    """Vajra runs agents only on its own runners: the laptop option was removed, and the home page still said
    "agents on your laptop or ours"."""
    from fastapi.testclient import TestClient
    p = plat.Platform(DOMAIN, PG_URL or str(tmp_path / "platform"), KEY, google=FakeGoogle(),
                      files_root=tmp_path / "files")
    with TestClient(p) as c:
        for page in ("/", "/pricing"):
            text = c.get(page, headers={"host": f"app.{DOMAIN}"}).text
            assert "your laptop or ours" not in text and "own laptop with your own" not in text, page
            # and no other site may frame the platform's pages (audit, 0.82.55)
            assert c.get(page, headers={"host": f"app.{DOMAIN}"}).headers["x-frame-options"] == "SAMEORIGIN"
