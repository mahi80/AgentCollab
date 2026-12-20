"""AgentCollab as a service: one server, a separate hub for each consultant.

Each consultant's workspace is a whole hub of its own, at <name>.<domain>, with its own tables (a PostgreSQL schema,
or a SQLite file), its own files, its own people, agents and laptops, and only its own settings and keys. The
platform, at <domain> (and app.<domain>), signs people up with Google, makes a workspace, and hands its owner over
to it signed in. Nothing of one workspace is reachable from another: a request is sent to the hub its address names.

    AGENTCOLLAB_PLATFORM_DOMAIN=agentcollab.example.com agentcollab serve

Settings (the platform's own; a workspace never sees them):
    AGENTCOLLAB_PLATFORM_DOMAIN   the domain; workspaces are its subdomains
    AGENTCOLLAB_PLATFORM_KEY      a long random secret: signs sign-ins and derives each workspace's admin token
    AGENTCOLLAB_PLATFORM_OWNERS   Google addresses that see the owner console (comma-separated)
    AGENTCOLLAB_GOOGLE_CLIENT_ID / _SECRET   Google sign-in (redirect URI: https://app.<domain>/auth/google)
    AGENTCOLLAB_DATABASE_URL      PostgreSQL (one schema per workspace), else a SQLite folder
    AGENTCOLLAB_PLATFORM_PLAN     the plan a new workspace starts on (default: free)
    AGENTCOLLAB_GATEWAY_ANTHROPIC_KEY / _OPENAI_KEY / _OPENROUTER_KEY   the platform's model keys (gateway.py)
    AGENTCOLLAB_GATEWAY_SWARM_MODEL   the OpenRouter model a workspace's simulation uses through the gateway
    AGENTCOLLAB_GATEWAY_DEEP_MODEL    the OpenRouter deep-research model a "Deep" research runs on, on plans other
                                      than free (default: perplexity/sonar-deep-research; "off": none)
    AGENTCOLLAB_GITHUB_APP_*      the platform's GitHub App (github_app.py), installed by each workspace
    PHONEPE_*, AGENTCOLLAB_PRICE_*   paid plans through PhonePe's UPI AutoPay (billing.py)
    AGENTCOLLAB_PLATFORM_NAME, AGENTCOLLAB_PLATFORM_LOGO   the brand on its pages (the logo: a file in static/)
"""

from __future__ import annotations

import asyncio
import base64
import calendar
import contextlib
import dataclasses
import hashlib
import hmac
import html
import json
import logging
import os
import re
import secrets
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
from fastapi import FastAPI, Form, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from . import connections as conns
from . import credits
from . import db as dbmod
from .accounts import RETAIN_DAYS, Accounts, short_agent
from .alerts import Alerter
from .billing import MAX_DEBIT, TERMS, Billing, PaymentError, PhonePe, buys, day_of, guide_rows, rupees
from .gateway import HUB_CALLER, Gateway
from .github import GitHubError, verify_signature
from .github_app import GitHubApp
from .limits import Framed
from .showcase import BOLT, SHOWCASE_CSS, SHOWCASE_HEAD
from .signin import Google, SignInError

log = logging.getLogger("agentcollab.platform")

# What each plan allows. None: no limit.
# What each plan allows: projects, agents and people in the workspace, and the model tokens it gets through the
# platform's gateway in any five hours ("window") and any seven days ("week"), as Claude's own plans do. A paid plan
# with AutoPay carries on past them as extra usage, at billing.py's rate, up to its mandate's cap. "tokens": what a
# month of steady use comes to, for the guide on the billing page. None: no limit.
PLANS: dict[str, dict[str, int | None]] = {
    "free": {"projects": 2, "agents": 6, "people": 3, "window": 60_000, "week": 300_000, "tokens": 1_200_000},
    "pro": {"projects": 20, "agents": 40, "people": 15, "window": 500_000, "week": 2_000_000, "tokens": 8_000_000},
    "team": {"projects": None, "agents": None, "people": None, "window": 2_000_000, "week": 8_000_000,
             "tokens": 32_000_000},
}
# Only the owner sets it, from the console, and it is never offered, priced or billed: the owner's own and test
# workspaces, with no model allowance. Every token is still real spend at the model provider.
INTERNAL = {"projects": None, "agents": None, "people": None, "window": None, "week": None, "tokens": None}
OWNER_PLANS: dict[str, dict[str, int | None]] = {**PLANS, "internal": INTERNAL}
RESERVED = {"app", "www", "api", "admin", "console", "platform", "mail", "smtp", "status", "docs", "help", "support",
            "static", "auth", "login", "signup", "billing", "dashboard", "hub", "agentcollab", "blog", "cdn", "ns1",
            "ns2", "test", "dev", "staging", "gateway", "runner", "runners", "pilot"}
# more names the operator's DNS already uses for something else: AGENTCOLLAB_PLATFORM_RESERVED=pilot,demo
RESERVED |= {n.strip().lower() for n in os.environ.get("AGENTCOLLAB_PLATFORM_RESERVED", "").split(",") if n.strip()}
SLUG = re.compile(r"^[a-z][a-z0-9-]{1,28}[a-z0-9]$")
SESSION = "acp_session"       # the platform's own sign-in (on the platform's address only)
SIGNIN = "acp_signin"         # what a Google sign-in remembers while the browser is away
DEVICE = "vj_dev"             # a random mark on a browser, to see one device sign in as several accounts
LOW = (80, 100)               # how far into an allowance (%) its workspace's owner is told
HANDOFF_SECONDS = 120

SCHEMA = """
create table if not exists people (          -- what each person told the coach, for all their workspaces
    email text primary key,
    profile text not null default '{}',
    updated_at real not null
);

create table if not exists people_accounts (  -- each person's own social accounts, sealed, for all their workspaces
    email text not null,
    kind text not null,
    data text not null,
    updated_at real not null,
    primary key (email, kind)
);

create table if not exists tenants (
    slug text primary key,
    name text not null,
    owner_email text not null,
    owner_name text not null,
    status text not null default 'active',
    plan text not null default 'free',
    created_at real not null,
    github_installation integer,
    github_user text            -- the owner's own GitHub sign-in for the app, sealed: makes repositories of theirs
);
"""


def check_slug(slug: str) -> str:
    slug = (slug or "").strip().lower()
    if not SLUG.match(slug) or "--" in slug:
        raise ValueError("an address of 3 to 30 letters, digits and hyphens, starting with a letter")
    if slug in RESERVED:
        raise ValueError(f"{slug} is reserved: choose another")
    return slug


def handle_of(email: str) -> str:
    """A person's name in their workspace, from their address: mahi.b@x.com -> mahi-b."""
    name = re.sub(r"[^a-z0-9-]+", "-", email.split("@")[0].lower()).strip("-")[:30] or "owner"
    return name if name[0].isalpha() else "u-" + name




def price(paise: int) -> str:
    """A price on a page: ₹2,499, with paise only when there are some (invoices keep them always)."""
    return rupees(paise, short=True)

class Profiles:
    """What each person told the coach, kept by their email for every workspace on the platform they work in."""

    def __init__(self, platform: Platform):
        self.p = platform
        # sealed with a key of the platform's own: no workspace can open another's, and these follow the person
        self.box = conns.Sealed(hmac.new(platform.key, b"people-accounts", hashlib.sha256).hexdigest())

    def get(self, email: str) -> dict:
        rows = self.p.db.query("select profile from people where email=?", (email.strip().lower(),))
        return json.loads(rows[0]["profile"] or "{}") if rows else {}

    def put(self, email: str, profile: dict) -> None:
        self.p.db.execute("insert into people(email, profile, updated_at) values(?,?,?) on conflict(email) do "
                          "update set profile=excluded.profile, updated_at=excluded.updated_at",
                          (email.strip().lower(), json.dumps(profile), time.time()))

    def accounts(self, email: str) -> dict[str, tuple[dict, float]]:
        """Their own LinkedIn, Facebook and Instagram: kind -> (values, when saved), opened."""
        rows = self.p.db.query("select kind, data, updated_at from people_accounts where email=?",
                               (email.strip().lower(),))
        return {r["kind"]: (self.box.open(r["data"]), r["updated_at"]) for r in rows}

    def put_account(self, email: str, kind: str, values: dict | None) -> None:
        email = email.strip().lower()
        if values is None:
            self.p.db.execute("delete from people_accounts where email=? and kind=?", (email, kind))
            return
        self.p.db.execute("insert into people_accounts(email, kind, data, updated_at) values(?,?,?,?) on conflict("
                          "email, kind) do update set data=excluded.data, updated_at=excluded.updated_at",
                          (email, kind, self.box.seal(values), time.time()))

    def places(self, email: str) -> list[dict]:
        """The workspaces they own (a member's others live in those hubs, which this does not open)."""
        return [{"name": t["name"], "url": f"https://{t['slug']}.{self.p.domain}"}
                for t in self.p.tenants(email.strip().lower()) if t["status"] == "active"]

class Platform:
    """The platform: its own pages, and a hub per workspace, started when first asked for."""

    def __init__(self, domain: str, database: str, key: str, owners: list[str] | None = None,
                 google: Google | None = None, files_root: str | Path = "agentcollab-files",
                 plan: str = "free", make_hub=None, hub_options: dict | None = None,
                 gateway_keys: dict[str, str] | None = None, swarm_model: str = "", gateway_transport=None,
                 research_model: str = "", gateway_bases: dict[str, str] | None = None, searxng: str = "",
                 github_app: GitHubApp | None = None, phonepe: PhonePe | None = None, billing_env=None,
                 deep_model: str = ""):
        if len(key or "") < 32:
            raise RuntimeError("AGENTCOLLAB_PLATFORM_KEY must be a random secret of at least 32 characters")
        self.domain = domain.lower().strip(".")
        self.key = key.encode()
        self.owners = {o.strip().lower() for o in owners or [] if o.strip()}
        self.contact = os.environ.get("AGENTCOLLAB_PLATFORM_CONTACT") or next(iter(sorted(self.owners)), "the owner")
        self.google = google or Google()
        self.files_root = Path(files_root)
        self.plan = plan if plan in PLANS else "free"
        self.database = database
        self.pg = dbmod.is_postgres(database)
        if self.pg:
            self._schema("platform")
            self.db = dbmod.connect(self._in_schema("platform"))
        else:
            Path(database).mkdir(parents=True, exist_ok=True)
            self.db = dbmod.connect(str(Path(database) / "platform.db"))
        self.db.init_schema(SCHEMA)
        dbmod.add_missing_columns(self.db, SCHEMA)
        self.github_app = github_app
        self.gateway = Gateway(self.db, gateway_keys or {}, gateway_transport, gateway_bases)
        self.gateway.rates = credits.table(billing_env or {})
        self.searxng = searxng.rstrip("/")
        self.funds: dict = {}                   # OpenRouter credit, as last read (check_funds)
        self.prices: dict = {}                  # what the models cost, as last read (check_prices)
        self.auto_rates = (billing_env or {}).get("AGENTCOLLAB_GATEWAY_CREDITS_AUTO") == "1"
        self.low_funds = float((billing_env or {}).get("AGENTCOLLAB_GATEWAY_LOW_FUNDS") or 5)
        # the key a hosted runner enrols with (runner.Enrol); none: no runner enrols by itself
        self.runner_key = (billing_env or {}).get("AGENTCOLLAB_RUNNER_KEY", "")
        self.swarm_model = swarm_model
        self.research_model = research_model
        self.deep_model = (deep_model or "").strip()     # "": the hub's own default; "off": no deep research
        self.billing = Billing(self.db, phonepe, PLANS, billing_env or {},
                               lambda slug, month: self.gateway.extra_used(slug, month))
        self.accounts = Accounts(self.db, self.owners)
        self.accounts.backfill([t["owner_email"] for t in self.tenants()])
        self.mailer = Alerter.from_env(billing_env or {})
        self._ticker: asyncio.Task | None = None
        self.hubs: dict[str, tuple[Any, contextlib.AsyncExitStack]] = {}
        self.locks: dict[str, asyncio.Lock] = {}
        self.used: dict[str, float] = {}           # hand-off codes already used, until they expire
        if make_hub is None:
            from .hub import create_app
            make_hub = create_app
        self.make_hub, self.hub_options = make_hub, hub_options or {}
        self.home = self._home()

    # ---------- where a workspace lives ----------
    def _in_schema(self, schema: str) -> str:
        return f"{self.database}{'&' if '?' in self.database else '?'}options=-csearch_path%3D{schema}"

    def _schema(self, schema: str) -> None:
        c = dbmod.connect(self.database)
        try:
            c.execute(f'create schema if not exists "{schema}"')
        finally:
            c.close()

    def target(self, slug: str) -> str:
        """The database of a workspace: its own schema, or its own SQLite file."""
        if self.pg:
            schema = "t_" + slug.replace("-", "_")
            self._schema(schema)
            return self._in_schema(schema)
        folder = Path(self.database) / "workspaces"
        folder.mkdir(parents=True, exist_ok=True)
        return str(folder / f"{slug}.db")

    def webhook_secret(self, slug: str) -> str:
        return hmac.new(self.key, b"github-webhook:" + slug.encode(), hashlib.sha256).hexdigest()

    def set_installation(self, slug: str, installation: int | None) -> None:
        self.db.execute("update tenants set github_installation=? where slug=?", (installation, slug))
        if installation is None:            # gone from GitHub: their sign-in for it goes too
            self.db.execute("update tenants set github_user=null where slug=?", (slug,))

    def _github_box(self):
        return conns.Sealed(hmac.new(self.key, b"github-user", hashlib.sha256).hexdigest())

    def keep_github_user(self, slug: str, signed: dict | None) -> None:
        self.db.execute("update tenants set github_user=? where slug=?",
                        (self._github_box().seal(signed) if signed else None, slug))

    def github_user(self, slug: str) -> str:
        """The owner's own token for the app, renewed when it is about to run out; "" when there is none (or it
        can no longer be renewed: they sign in again with Connect GitHub)."""
        t = self.tenant(slug)
        signed = self._github_box().open(t["github_user"]) if t and t.get("github_user") else {}
        if not signed.get("access_token") or not self.github_app:
            return ""
        now = time.time()
        if signed.get("expires_at") and signed["expires_at"] - now < 300:
            if not signed.get("refresh_token") or (signed.get("refresh_expires_at") or now + 1) <= now:
                return ""
            try:
                signed = self.github_app.refresh(signed["refresh_token"])
            except GitHubError:
                return ""
            self.keep_github_user(slug, signed)
        return signed["access_token"]

    def by_installation(self, installation: int) -> dict | None:
        rows = self.all_by_installation(installation)
        return rows[0] if rows else None

    def all_by_installation(self, installation: int) -> list[dict]:
        """Every workspace that uses this installation: one person's workspaces may share their GitHub."""
        return self.db.query("select * from tenants where github_installation=? order by slug", (int(installation),))

    def may_share(self, installation: int, slug: str) -> bool:
        """Whether a workspace may use an installation others use too. It is asked only for installations the
        person proved theirs by signing in to GitHub (GitHub lists only those): anyone who reaches that GitHub
        account may connect their workspaces to it, and each workspace reaches only the repositories it is set to."""
        del installation
        return bool(self.tenant(slug))

    def admin_token(self, slug: str) -> str:
        """A workspace's admin token: derived from the platform's key, so it is kept nowhere."""
        return "ac_admin_" + hmac.new(self.key, b"admin:" + slug.encode(), hashlib.sha256).hexdigest()[:40]

    # ---------- workspaces ----------
    def tenant(self, slug: str) -> dict | None:
        rows = self.db.query("select * from tenants where slug=?", (slug,))
        return rows[0] if rows else None

    def tenants(self, owner: str | None = None) -> list[dict]:
        if owner:
            return self.db.query("select * from tenants where owner_email=? order by created_at", (owner.lower(),))
        return self.db.query("select * from tenants order by created_at")

    def create(self, slug: str, name: str, owner_email: str) -> dict:
        slug = check_slug(slug)
        name = (name or "").strip()[:80] or slug
        owner_email = owner_email.strip().lower()
        if self.tenant(slug):
            raise ValueError(f"{slug}.{self.domain} is taken: choose another")
        if len(self.tenants(owner_email)) >= 3 and owner_email not in self.owners:
            raise ValueError("an account may own 3 workspaces")
        try:
            self.db.execute("insert into tenants(slug, name, owner_email, owner_name, status, plan, created_at) "
                            "values(?,?,?,?,?,?,?)",
                            (slug, name, owner_email, handle_of(owner_email), "active", self.plan, time.time()))
        except self.db.integrity_error as e:
            raise ValueError(f"{slug}.{self.domain} is taken: choose another") from e
        return self.tenant(slug)

    def set_status(self, slug: str, status: str) -> None:
        if status not in ("active", "suspended"):
            raise ValueError("status: active or suspended")
        self.db.execute("update tenants set status=? where slug=?", (status, slug))

    def set_plan(self, slug: str, plan: str) -> None:
        if plan not in OWNER_PLANS:
            raise ValueError(f"plan: {', '.join(OWNER_PLANS)}")
        self.db.execute("update tenants set plan=? where slug=?", (plan, slug))

    def settings(self, t: dict) -> dict[str, str]:
        """All a workspace's hub reads as its settings: its address and the platform's sign-in. Nothing of the
        server's own environment (its database, its keys) is in it."""
        out = {
            "GITHUB_WEBHOOK_SECRET": self.webhook_secret(t["slug"]),   # the app's events, passed on by the platform
            "AGENTCOLLAB_PUBLIC_URL": f"https://{t['slug']}.{self.domain}",
            "AGENTCOLLAB_PLATFORM_SIGNIN": f"https://app.{self.domain}/go/{t['slug']}",
            "AGENTCOLLAB_SWARM_URL": "off",          # no model on the server's own machine for a workspace
            "AGENTCOLLAB_SECOND_READER": "on",       # a second reader checks every answer before the client sees it
        }
        # the hub's own model calls (the coach, researched decks, campaigns, the simulation) go through the gateway
        # too, counted like the agents': to the platform's own open-model server when there is one, else OpenRouter
        via = next((p for p in ("open", "openrouter") if p in self.gateway.keys), "")
        if via and (self.swarm_model or self.research_model):
            out.update({"AGENTCOLLAB_SWARM_URL": f"https://{t['slug']}.{self.domain}/llm/{via}/v1",
                        "AGENTCOLLAB_SWARM_MODEL": self.swarm_model or self.research_model,
                        "AGENTCOLLAB_SWARM_KEY": self.admin_token(t["slug"])})
            if self.research_model:
                out["AGENTCOLLAB_RESEARCH_MODEL"] = self.research_model
            # a "Deep" research runs on a deep-research model, through OpenRouter only. Not on the free plan: one
            # such run costs more than that plan's whole week, so there "Deep" stays the wider search it was
            deep = self.deep_model if via == "openrouter" and t.get("plan") != "free" else "off"
            if deep:
                out["AGENTCOLLAB_DEEP_MODEL"] = deep
        if self.searxng:            # web search for research: the platform's own SearXNG
            out["AGENTCOLLAB_SEARXNG_URL"] = self.searxng
        return out

    async def hub(self, slug: str):
        """The workspace's hub, started on first use and kept running."""
        if slug in self.hubs:
            return self.hubs[slug][0]
        lock = self.locks.setdefault(slug, asyncio.Lock())
        async with lock:
            if slug in self.hubs:
                return self.hubs[slug][0]
            t = self.tenant(slug)
            app = await asyncio.to_thread(self._make, t)
            stack = contextlib.AsyncExitStack()
            await stack.enter_async_context(app.router.lifespan_context(app))
            self.hubs[slug] = (app, stack)
            return app

    def _make(self, t: dict):
        slug = t["slug"]
        inst = t.get("github_installation")
        gh = (self.github_app.github(inst, user=lambda: self.github_user(slug))
              if self.github_app and inst else None)    # None: it may connect its own
        app = self.make_hub(self.target(slug), self.admin_token(slug), t["owner_name"], github=gh,
                            files_dir=str(self.files_root / slug), env=self.settings(t), hosted=True,
                            limits={**OWNER_PLANS.get(t["plan"], PLANS["free"]), "plan": t["plan"],
                                    "extra_rate": self.billing.rate if t["plan"] != "free" else None},
                            secret_key=hmac.new(self.key, b"connections:" + slug.encode(), hashlib.sha256).hexdigest(),
                            handoff=lambda code, s=slug: self.check_handoff(code, s), profiles=Profiles(self),
                            allowance=lambda s=slug: self.low_words(self.allowance(s)),
                            **self.hub_options)
        # What waits for a person in the workspace (a permission only they may give, a stuck task) is told to its
        # owner by email, through the platform's own mail server, where the workspace has no channel of its own.
        # Nothing else told anyone: #224's request to write its CI workflow waited for days with nobody looking (R14)
        if not app.state.alerter.on and self.mailer.smtp.get("host") and t.get("owner_email"):
            app.state.alerter = dataclasses.replace(self.mailer, slack="", teams="", emails=[t["owner_email"]])
        # what an agent's run used, as the gateway counted its calls: a CLI that does not say (Hermes, Qwen Code)
        # no longer has its runs guessed from the length of its prompt and answer
        app.state.real_usage = lambda agent, since, until, s=slug: self.gateway.used_by(s, agent, since, until)
        store = app.state.store
        if not store.identity("platform", t["owner_email"]):    # its owner signs in as its admin
            store.link_identity("platform", t["owner_email"], t["owner_email"], t["owner_name"])
        return app

    async def apply_billing(self, slug: str | None) -> None:
        """A workspace's plan follows its billing: a live mandate's plan, or free once it has ended."""
        b = self.billing.get(slug) if slug else None
        t = self.tenant(slug) if slug else None
        if not b or not t:
            return
        want = b["plan"] if b["state"] in ("active", "past_due", "cancelling") else (
            "free" if b["state"] == "ended" else t["plan"])
        if want != t["plan"]:
            self.set_plan(slug, want)
            await self.stop(slug)               # started again with the new plan's limits

    async def tick(self, now: float | None = None) -> None:
        for slug, _ in await asyncio.to_thread(self.billing.tick, now):
            await self.apply_billing(slug)
        await self.check_funds()
        await asyncio.to_thread(self.notify_low)
        await asyncio.to_thread(self.remind_renewal, now)
        await asyncio.to_thread(self.daily, now)

    async def check_prices(self, force: bool = False) -> list[dict]:
        """Once a day: what the watched models cost now (OpenRouter's public model list, which carries Anthropic's
        own prices for Claude), against the credit rates charged. A change shows on the owner console and in the
        log; with AGENTCOLLAB_GATEWAY_CREDITS_AUTO=1 the rates follow it."""
        if not self.gateway.on or (not force and time.time() - self.prices.get("at", 0) < 86400):
            return self.prices.get("drift", [])
        try:
            r = await self.gateway.client.get("https://openrouter.ai/api/v1/models", timeout=30)
            r.raise_for_status()
            seen = credits.prices_of(r.json().get("data") or [])
        except (httpx.HTTPError, ValueError):
            return self.prices.get("drift", [])
        found = credits.drift(seen, self.gateway.rates)
        self.prices = {"at": time.time(), "drift": found}
        base = seen.get(credits.BASE)
        if base and credits.blend(base["in"], base["out"]) > 0:
            # what a credit costs today: a token of the yardstick at its rate. Calls counted at their cost use it
            self.gateway.credit_usd = (credits.blend(base["in"], base["out"]) / 1e6
                                       / (self.gateway.rates.get(credits.BASE) or 1.0))
        for d in found:
            if d["flag"]:
                log.warning("%s now costs %.2f credits a token against %.2f charged (%+d%%)", d["id"], d["costs"],
                            d["charged"], round(d["off"] * 100))
                if self.auto_rates:
                    self.gateway.rates[d["key"]] = d["costs"]
        return found

    def limits(self, slug: str, plan: str) -> dict:
        """A workspace's model allowance now: its plan's windows, and whether extra usage carries it past them."""
        return self.billing.limits(slug, plan, self.gateway.extra_used(slug))

    def allowance(self, slug: str) -> dict:
        """How far a workspace is into its model allowance: the larger of its five-hour and weekly shares, in %."""
        t = self.tenant(slug)
        if not t:
            return {}
        stand = self.gateway.limits_now(slug, self.limits(slug, t["plan"]))
        five = 100 * stand["five_hours"] / stand["window"] if stand["window"] else 0
        week = 100 * stand["week"] / stand["week_cap"] if stand["week_cap"] else 0
        pct, which = round(max(five, week)), "weekly" if week >= five else "five-hour"
        return {"pct": pct, "which": which, "over": stand["over"], "frees_at": stand["frees_at"],
                "extra": stand["extra"], "plan": t["plan"]}

    def low_words(self, a: dict) -> str:
        """What a low allowance means, in a sentence."""
        if not a or a.get("pct", 0) < LOW[0]:
            return ""
        if a["pct"] < 100:
            return f"{a['pct']}% of the {a['which']} model allowance is used."
        if a["extra"]:
            return f"The {a['which']} allowance is used up: extra usage is now billed, up to your AutoPay cap."
        when = time.strftime("%H:%M UTC on %d %b", time.gmtime(a["frees_at"])) if a.get("frees_at") else "soon"
        return f"The {a['which']} model allowance is used up: agents pause until {when}, or upgrade the plan."

    def notify_low(self) -> list[str]:
        """Tell each workspace's owner once as it passes 80% and 100% of an allowance; again only after it has
        dropped back below 80%. What was sent, by workspace."""
        sent = []
        for t in self.tenants():
            if t["status"] != "active":
                continue
            a = self.allowance(t["slug"])
            level = max((x for x in LOW if a.get("pct", 0) >= x), default=0)
            key = f"low:{t['slug']}"
            before = int(self.accounts.get(key, "0") or 0)
            if level <= before:
                if level < before:
                    self.accounts.put(key, str(level))
                continue
            self.accounts.put(key, str(level))
            words = self.low_words(a)
            got = self.mailer.email([t["owner_email"]], f"{t['name']}: {a['pct']}% of the model allowance used",
                                    f"{words}\n\nUsage: https://app.{self.domain}/usage/{t['slug']}\n"
                                    f"Plans: https://app.{self.domain}/billing/{t['slug']}\n")
            log.info("low allowance for %s at %s%%: email %s", t["slug"], a["pct"], got)
            sent.append(t["slug"])
        return sent

    def remind_renewal(self, now: float | None = None) -> list[str]:
        """Tell each prepaid workspace's owner once, a few days before its paid time runs out."""
        told = []
        for b in self.billing.ending(now):
            t = self.tenant(b["slug"])
            key = f"renew:{b['slug']}:{int(b['paid_until'])}"
            if not t or self.accounts.get(key):
                continue
            self.accounts.put(key, "1")
            self.mailer.email([t["owner_email"]], f"{t['name']}: the {b['plan'].title()} plan ends on "
                              f"{day_of(b['paid_until'])}",
                              f"The {b['plan'].title()} plan you paid for ends on {day_of(b['paid_until'])}. After "
                              "that the workspace moves to the free plan; nothing in it is deleted.\n\nTo keep it, pay "
                              f"for more time: https://app.{self.domain}/billing/{b['slug']}\n")
            told.append(b["slug"])
        return told

    def daily(self, now: float | None = None) -> bool:
        """Once a day: forget old sign-ins, and send the owners a summary of who waits and who is flagged."""
        now = now or time.time()
        day = time.strftime("%Y-%m-%d", time.gmtime(now))
        if self.accounts.get("daily") == day:
            return False
        self.accounts.put("daily", day)
        self.accounts.sweep(now)
        c = self.accounts.counts()
        if c["waiting"] or c["flagged"]:
            self.mailer.email(sorted(self.owners), f"{brand()}: {c['waiting']} waiting, {c['flagged']} flagged",
                              f"{c['waiting']} account(s) wait for approval and {c['flagged']} are flagged "
                              f"(one device, several Google accounts).\n\nhttps://app.{self.domain}/console?tab=people\n")
        return True

    async def check_funds(self) -> dict:
        """What is left at OpenRouter, kept for the console; a warning in the log when it runs low."""
        self.gateway.prune()
        await self.check_prices()
        got = await self.gateway.funds()
        self.funds = {**got, "at": time.time()} if got else {}
        known = [v for k, v in got.items() if k in ("balance", "key_left")]
        left = min(known) if known else None
        if left is not None and left < self.low_funds:
            log.warning("OpenRouter credit is low: $%.2f left. Top it up at https://openrouter.ai/credits", left)
        return self.funds

    async def _tick_forever(self) -> None:
        while True:
            await asyncio.sleep(3600)
            with contextlib.suppress(Exception):     # a payment provider that is down is tried again in an hour
                await self.tick()

    async def stop(self, slug: str) -> None:
        got = self.hubs.pop(slug, None)
        if got:
            app, stack = got
            await stack.aclose()
            app.state.store.close()

    async def close(self) -> None:
        for slug in list(self.hubs):
            await self.stop(slug)
        await self.gateway.close()
        self.db.close()

    # ---------- signing ----------
    def sign(self, payload: dict) -> str:
        body = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).decode().rstrip("=")
        mac = hmac.new(self.key, body.encode(), hashlib.sha256).hexdigest()
        return f"{body}.{mac}"

    def unsign(self, value: str) -> dict | None:
        body, _, mac = (value or "").rpartition(".")
        if not body or not hmac.compare_digest(hmac.new(self.key, body.encode(), hashlib.sha256).hexdigest(), mac):
            return None
        try:
            got = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        except ValueError:
            return None
        return got if isinstance(got, dict) and got.get("exp", 0) > time.time() else None

    def handoff(self, slug: str, email: str, name: str = "") -> str:
        return self.sign({"k": "handoff", "t": slug, "e": email, "n": name, "j": secrets.token_urlsafe(9),
                           "exp": time.time() + HANDOFF_SECONDS})

    def check_handoff(self, code: str, slug: str) -> dict | None:
        """A hand-off for this workspace, not expired, not used before."""
        got = self.unsign(code)
        if not got or got.get("k") != "handoff" or got.get("t") != slug or got.get("j") in self.used:
            return None
        now = time.time()
        self.used = {j: exp for j, exp in self.used.items() if exp > now}
        self.used[got["j"]] = got["exp"]
        return {"email": got["e"], "name": got.get("n", "")}

    def who(self, request: Request) -> str | None:
        got = self.unsign(request.cookies.get(SESSION, ""))
        if not got or got.get("k") != "session" or self.accounts.blocked(got["e"]):
            return None
        return got["e"]

    # ---------- routing ----------
    def slug_of(self, host: str) -> str | None:
        """The workspace an address names, or None for the platform's own pages."""
        host = (host or "").split(":")[0].lower().rstrip(".")
        if host in (self.domain, f"app.{self.domain}", f"www.{self.domain}") or not host.endswith("." + self.domain):
            return None
        return host[: -len(self.domain) - 1]

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            while True:
                msg = await receive()
                if msg["type"] == "lifespan.startup":
                    self._ticker = asyncio.get_running_loop().create_task(self._tick_forever())
                    await send({"type": "lifespan.startup.complete"})
                elif msg["type"] == "lifespan.shutdown":
                    if self._ticker:
                        self._ticker.cancel()
                    await self.close()
                    await send({"type": "lifespan.shutdown.complete"})
                    return
        host = dict(scope.get("headers") or []).get(b"host", b"").decode("latin-1")
        slug = self.slug_of(host)
        if slug is None:
            return await self.home(scope, receive, send)
        t = self.tenant(slug) if "." not in slug else None
        if not t or t["status"] != "active":
            if t and slug in self.hubs:
                await self.stop(slug)
            why = "This workspace is paused. Its owner can contact support." if t else "No workspace is here."
            if scope["type"] == "websocket":
                return await send({"type": "websocket.close", "code": 4404})
            return await JSONResponse({"detail": why}, status_code=404 if not t else 403)(scope, receive, send)
        app = await self.hub(slug)
        if scope["type"] == "http" and scope["path"].startswith("/llm/"):
            return await self.gateway(scope, receive, send, slug, app.state.store,
                                      self.limits(slug, t["plan"]))
        return await app(scope, receive, send)

    # ---------- the platform's own pages ----------
    def _home(self) -> FastAPI:  # noqa: C901  one place for the platform's few pages
        app = FastAPI(title="AgentCollab platform", docs_url=None, redoc_url=None, openapi_url=None)
        app.add_middleware(Framed)      # its sign-in, billing and console pages: framed by no other site
        me = self

        def secure(request: Request) -> bool:
            return request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"

        def base(request: Request) -> str:
            return f"{'https' if secure(request) else 'http'}://app.{me.domain}" + (
                f":{request.url.port}" if request.url.port and request.url.port not in (80, 443) else "")

        def options(current: str) -> str:
            return "".join(f"<option{' selected' if p == current else ''}>{p}</option>" for p in OWNER_PLANS)

        def device(request: Request, resp, mark: str = "") -> str:
            """This browser's mark: kept for two years, random, nothing about the machine itself."""
            mark = mark or request.cookies.get(DEVICE, "")
            if not re.fullmatch(r"[A-Za-z0-9_-]{16,40}", mark):
                mark = secrets.token_urlsafe(18)
            resp.set_cookie(DEVICE, mark, max_age=730 * 86400, httponly=True, samesite="lax", secure=secure(request))
            return mark

        def ip_of(request: Request) -> str:
            return request.client.host if request.client else ""

        def csrf(email: str) -> str:
            return hmac.new(me.key, b"csrf:" + email.encode(), hashlib.sha256).hexdigest()[:32]

        @app.get("/brand/logo", include_in_schema=False)
        async def logo():
            """The platform's logo (AGENTCOLLAB_PLATFORM_LOGO: a file in the package's static folder)."""
            from fastapi.responses import FileResponse, Response
            name = os.environ.get("AGENTCOLLAB_PLATFORM_LOGO", "")
            path = Path(__file__).parent / "static" / name
            if not name or "/" in name or "\\" in name or not path.is_file():
                return Response(status_code=404)
            return FileResponse(path, headers={"Cache-Control": "public, max-age=86400"})

        @app.get("/healthz", include_in_schema=False)
        async def healthz():
            return {"ok": True, "platform": me.domain, "workspaces": len(me.tenants()), "running": len(me.hubs)}

        @app.get("/tls/allowed", include_in_schema=False)
        async def tls_allowed(domain: str = ""):
            """For a proxy that gets HTTPS certificates as addresses are first visited (Caddy's on-demand TLS):
            yes for the platform's own addresses and for workspaces that exist, no for anything else, so nobody
            can make the server ask for certificates of names that are not ours."""
            host = domain.lower().rstrip(".")
            if host in (me.domain, f"app.{me.domain}", f"www.{me.domain}"):
                return {"ok": True}
            slug = me.slug_of(host)
            if slug and "." not in slug and me.tenant(slug):
                return {"ok": True}
            return JSONResponse({"ok": False}, status_code=404)

        @app.get("/", response_class=HTMLResponse)
        async def landing(request: Request, error: str = ""):
            email = me.who(request)
            if email:
                return RedirectResponse(base(request) + "/spaces", 303)
            go = base(request) + "/auth/start"
            free = PLANS["free"]
            oops = f'<p class="error" role="alert">{html.escape(error)}</p>' if error else ""
            return showcase(brand(), f"""
<div class="top hero"><div class="wrap hero-grid">{BOLT}
<div>
<h1 class="serif">A team of AI agents for every client engagement.</h1>
<p class="lede">Your own workspace: projects, agents that run on our servers, and the people you invite. Nothing
of it is shared with anybody else's.</p>
{oops}
<a class="go" href="{go}">Continue with Google</a>
<p class="fine">We never see your password. Free to start: {free['projects']} projects, {free['agents']} agents,
{free['people']} people. <a href="/pricing">Plans and pricing</a></p>
</div>
<figure class="room" aria-label="An example engagement room">
<div class="room-head"><b>pricing-review</b><span>Consumer health client</span></div>
<ul class="feed">
<li><span class="who">Co</span><p>Three questions before we size it: which channels, which SKUs, and the margin
floor you can't go under.<small>Coach</small></p></li>
<li><span class="who">FD</span><p>Issue tree drafted: price realisation, mix, discounting, competitor moves. Two
hypotheses to test first.<small>Forward deployed engineer</small></p></li>
<li><span class="who">Re</span><p>Read 14 sources and your sales extract. Discount leakage is concentrated in
modern trade.<small>Research agent</small></p></li>
<li><span class="who you">You</span><p>Board deck outline, 9 pages, ready for your sign-off.
<span class="ask"><span class="yes">Approve</span><span>Ask for changes</span></span>
<small>Waiting on you</small></p></li>
</ul>
<figcaption class="room-foot">An example of a project room as it runs.</figcaption>
</figure>
</div></div>

<section><div class="wrap">
<div class="head"><h2 class="serif">How an engagement runs</h2>
<p>The way a strategy team works, with agents doing the legwork and you holding the pen.</p></div>
<ol class="steps">
<li><h3>Brief</h3><p>Tell the coach the client, the question and the numbers you have. It asks what a partner
would.</p></li>
<li><h3>Frame</h3><p>A forward deployed engineer drafts the issue tree, the hypotheses and the data request.</p></li>
<li><h3>Work</h3><p>Agents research, analyse, write and code, each on its own task, in parallel.</p></li>
<li><h3>Approve</h3><p>Nothing reaches the client until you sign it off: decks, posts, merges.</p></li>
</ol>
</div></section>

<section class="private"><div class="wrap pgrid">
<div class="head"><h2 class="serif">Client work stays with you</h2>
<p>Built for people who sign NDAs.</p></div>
<ul class="facts">
<li><b>A workspace of your own</b><span>Its own address and its own part of the database, open only to the people
you invite.</span></li>
<li><b>Code on your GitHub</b><span>Each project gets a private repository of yours. The app reaches only the
repositories you choose.</span></li>
<li><b>Never used to train models</b><span>No advertising, no selling data. Delete the workspace and everything in
it goes.</span></li>
</ul>
</div></section>

<div class="close"><div class="wrap"><h2 class="serif">Start your first engagement today.</h2>
<a class="go" href="{go}">Continue with Google</a></div></div>""", go)

        @app.get("/pricing", response_class=HTMLResponse)
        async def pricing(request: Request):
            """The plans, what a credit buys on each model, and what past the plan costs: before anybody signs up."""
            bl = me.billing

            def n(x: int | None) -> str:
                return "no limit" if x is None else (f"{x / 1_000_000:g}M" if x >= 1_000_000 else f"{x // 1000}K")
            go = base(request) + "/auth/start"
            who = {"free": "To try it on a real question", "pro": "For a consultant with live clients",
                   "team": "For a practice or a small firm"}

            def count(x, word):
                return f"{'Unlimited' if x is None else x} {word}"

            plans = "".join(
                f'<article class="plan{" lead" if p == "pro" else ""}"><h3>{p.title()}</h3>'
                f'<p class="for">{who.get(p, "")}</p>'
                f'<p class="price">{price(bl.prices[p]) if bl.prices[p] else "Free"}'
                f'{"<small>a month</small>" if bl.prices[p] else ""}</p>'
                f'<ul><li>{count(lim["projects"], "projects")}</li><li>{count(lim["agents"], "agents")}</li>'
                f'<li>{count(lim["people"], "people")}</li><li>{n(lim["window"])} credits in any 5 hours</li>'
                f'<li>{n(lim["week"])} credits a week</li></ul><p class="after">'
                + ("Past the allowance, work waits for it to refill." if p == "free"
                   else "Past the allowance, it carries on as extra usage.")
                + "</p></article>" for p, lim in PLANS.items())
            week = PLANS["pro"]["week"] or 0
            top = max(credits.rate(k, "", me.gateway.rates) for _, k, _ in credits.GUIDE) or 1
            models = "".join(
                f"<tr><td><b>{html.escape(name)}</b></td><td><span class=\"meter\"><b>"
                f"{credits.rate(key, '', me.gateway.rates):g}×</b><i style=\"width:"
                f"{max(4, round(90 * credits.rate(key, '', me.gateway.rates) / top))}px\"></i></span></td>"
                f"<td>{html.escape(good)}</td><td class=\"num\">"
                f"{n(int(week / max(credits.rate(key, '', me.gateway.rates), .01)))} tokens</td><td class=\"num\">"
                f"{price(round(bl.rate * credits.rate(key, '', me.gateway.rates)))}</td></tr>"
                for name, key, good in credits.GUIDE)
            modes = "".join(
                f'<div class="mode"><h3>{m["label"]}</h3><p>{html.escape(m["good"])}</p>'
                f'<code>{html.escape(m["open"])}</code></div>' for m in credits.MODES.values())
            return showcase("Pricing", f"""
<div class="top hero slim"><div class="wrap">{BOLT}
<h1 class="serif">Plans that refill, on the model you choose.</h1>
<p class="lede">Every plan gets the whole team: a coach who knows your work, a forward deployed engineer who plans,
agents who build, research and draft, and you approving what matters. The allowance refills every five hours and
every week, like Claude's own plans, and is counted in credits, so it means the same on any model.</p>
<a class="go" href="{go}">Start free with Google</a>
</div></div>

<div class="wrap"><div class="plans">{plans}</div>
<p class="note" style="margin-top:1.4rem">Prices include 18% GST and are paid monthly by UPI AutoPay; cancel any
time. Extra usage costs {price(bl.rate)} per million credits, added to the next month's payment, never more than the
limit you approve in your UPI app.</p></div>

<section><div class="wrap">
<div class="head"><h2 class="serif">Credits and models</h2>
<p>A token of Nemotron 3 Ultra, the default, is one credit. A stronger model counts for more, a lighter one for
less, in step with what it costs us.</p></div>
<table class="tbl"><tr><th>Model</th><th>Credits a token</th><th>Good for</th><th>A Pro week buys</th>
<th>Per 1M tokens past the plan</th></tr>{models}</table>
</div></section>

<section class="private"><div class="wrap">
<div class="head"><h2 class="serif">Choose per project</h2>
<p>Set how hard each project's agents think. You can change it whenever you like.</p></div>
<div class="modes">{modes}</div>
</div></section>

<section><div class="wrap split">
<div class="head"><h2 class="serif">Nothing to install</h2>
<p>Agents run on our servers, started when there is work and stopped when there is none. Your laptop stays out of
it, and so does your client's code.</p></div>
<div>
<details open><summary>What is a token?</summary><p>A piece of a word: a page of text is roughly 500 to 800.
Agents also read the code and documents they work on, which is where most tokens go.</p></details>
<details><summary>What if I run out?</summary><p>On the free plan, work waits until the allowance refills (the
page says when). On a paid plan it carries on as extra usage.</p></details>
<details><summary>Can I change plans?</summary><p>Yes, from your workspace's billing page, at any time.</p></details>
</div>
</div></section>

<div class="close"><div class="wrap"><h2 class="serif">Free to start. No card needed.</h2>
<a class="go" href="{go}">Start free with Google</a></div></div>""", go)

        @app.get("/privacy", response_class=HTMLResponse)
        async def privacy():
            return page("Privacy", f"""
<h1>Privacy</h1>
<p class="lede">What this service keeps about you, and why. Questions: {html.escape(me.contact)}.</p>
<h2>What we keep</h2>
<p>When you sign in with Google we receive your email address and name, and use them only to sign you in and to
show who did what in your workspace. Your password never reaches us.</p>
<p>A workspace holds what its members put in it: projects, tasks, messages, documents, and the work of their
agents. Each workspace is kept in its own part of the database and is reachable only at its own address, by the
people its admin lets in.</p>
<p>When agents use the platform's model keys, we record how many tokens each workspace used, per model and agent,
to apply plan limits and to bill. The prompts pass through to the model provider (Anthropic, OpenAI or OpenRouter)
under their terms; we do not keep them beyond the workspace's own records.</p>
<p>When you connect GitHub, the platform's GitHub App acts only on the repositories you choose.</p>
<p>Each time you sign in we keep the time, the internet address you came from, your browser's description of itself,
and a random mark this site stores in your browser (a cookie, so we can tell when one browser signs in as several
accounts). This is to keep the service safe and fair, and only the platform's owner sees it. Sign-in records are
deleted after {RETAIN_DAYS} days. We do not fingerprint your device.</p>
<p>When a workspace nears its model allowance, we email its owner.</p>
<h2>What we do not do</h2>
<p>We do not sell your data or show you advertising, and we do not use your workspace's content to train models.</p>
<h2>Leaving</h2>
<p>A workspace's owner can ask us to delete it and everything in it; write to {html.escape(me.contact)}.</p>
<p class="note">Last updated {time.strftime('%Y-%m-%d')}.</p>""")

        @app.get("/terms", response_class=HTMLResponse)
        async def terms():
            return page("Terms", f"""
<h1>Terms of service</h1>
<p class="lede">The short version of how this service works. Questions: {html.escape(me.contact)}.</p>
<h2>Your workspace</h2>
<p>You are responsible for what you and the people you invite put in your workspace, for the repositories and
services you connect to it, and for reviewing what agents produce before you rely on it.</p>
<h2>Plans and limits</h2>
<p>Each plan has limits on projects, agents, people and the model tokens it uses in any five hours and any
week. We may pause a workspace that is
abused, or that goes far beyond its plan, and will tell its owner.</p>
<h2>Availability</h2>
<p>The service is provided as it is, and may change. We keep backups, but keep your own copy of anything you
cannot afford to lose; your code lives in your own repositories.</p>
<h2>Ending</h2>
<p>You may stop using the service at any time and ask us to delete your workspace.</p>
<p class="note">Last updated {time.strftime('%Y-%m-%d')}.</p>""")

        @app.get("/refunds", response_class=HTMLResponse)
        async def refunds():
            return page("Refunds and cancellation", f"""
<h1>Refunds and cancellation</h1>
<p class="lede">How paying for a plan, cancelling and refunds work. Questions: {html.escape(me.contact)}.</p>
<h2>What you pay for</h2>
<p>The free plan costs nothing. Pro and Team are paid ahead, for 1, 3 or 12 months (a month is 30 days), through
PhonePe by UPI, card or net banking. Prices include 18% GST, and every payment has a tax invoice on your
workspace's Billing page. This is a digital service: nothing is shipped.</p>
<h2>Cancelling</h2>
<p>Nothing renews by itself, so there is nothing to cancel: when the time you paid for ends, the workspace moves to
the free plan and keeps everything in it. You get an email 5 days before. If you pay monthly by UPI AutoPay, you
can cancel on the Billing page or in your UPI app at any time; the plan stays until the end of the month already
paid and no further payment is taken.</p>
<h2>Refunds</h2>
<ul>
<li><b>Within 7 days of your first payment</b> for a workspace, if the service is not for you, write to us and we
refund the whole payment.</li>
<li><b>A payment taken twice, or taken when the plan did not start</b>, is refunded in full.</li>
<li>Otherwise we do not refund the unused part of a period already paid for; the plan simply runs to its end.</li>
</ul>
<p>Write to {html.escape(me.contact)} from the address you sign in with, naming the workspace. We answer within
2 working days. An approved refund goes back to the way you paid, through PhonePe, and usually reaches you within
5 to 7 working days.</p>
<p class="note">Last updated {time.strftime('%Y-%m-%d')}.</p>""")

        @app.get("/contact", response_class=HTMLResponse)
        async def contact():
            env = os.environ
            legal = env.get("AGENTCOLLAB_BILLING_NAME", "")
            address = env.get("AGENTCOLLAB_BILLING_ADDRESS", "")
            phone = env.get("AGENTCOLLAB_SUPPORT_PHONE", "")
            rows = "".join(f"<tr><th>{k}</th><td>{v}</td></tr>" for k, v in (
                ("Business", html.escape(legal)), ("Address", html.escape(address).replace(",", ",<br>", 2)),
                ("Email", f"<a href='mailto:{html.escape(me.contact)}'>{html.escape(me.contact)}</a>"),
                ("Phone", html.escape(phone)), ("GSTIN", html.escape(env.get("AGENTCOLLAB_GSTIN", "")))) if v)
            return page("Contact", f"""
<h1>Contact</h1>
<p class="lede">For help with a workspace, billing, a refund, or anything else about {html.escape(brand())}.</p>
<table>{rows}</table>
<p>We answer within 2 working days (Monday to Friday, 10:00 to 18:00 India time). For a payment, give the
workspace's address and the date; for a refund, see <a href="/refunds">Refunds and cancellation</a>.</p>""")

        @app.get("/auth/start", include_in_schema=False)
        async def auth_start(request: Request, then: str = ""):
            if not me.google.enabled:
                return page("Sign-in", "<p class='error'>Google sign-in is not set up on this platform yet.</p>", 503)
            url, kept = me.google.begin(base(request) + "/auth/google")
            kept["then"] = then if re.fullmatch(r"[a-z0-9-]{0,30}", then) else ""
            resp = RedirectResponse(url, 303)
            device(request, resp)
            resp.set_cookie(SIGNIN, base64.urlsafe_b64encode(json.dumps(kept).encode()).decode(), max_age=600,
                            httponly=True, samesite="lax", secure=secure(request), path="/auth")
            return resp

        @app.get("/auth/google", include_in_schema=False)
        async def auth_back(request: Request, code: str = "", state: str = "", error: str = ""):
            try:
                kept = json.loads(base64.urlsafe_b64decode(request.cookies.get(SIGNIN, "") or "e30="))
            except ValueError:
                kept = {}
            try:
                if error or not code:
                    raise SignInError("Google sign-in did not finish. Start again.")
                who = await asyncio.to_thread(me.google.finish, code, state, kept, False)
            except SignInError as e:
                return RedirectResponse(base(request) + "/?error=" + quote(str(e)), 303)
            email = who["email"].lower()
            then = kept.get("then", "")
            mark = request.cookies.get(DEVICE, "")
            mark = mark if re.fullmatch(r"[A-Za-z0-9_-]{16,40}", mark) else secrets.token_urlsafe(18)
            got = await asyncio.to_thread(me.accounts.signed_in, email, who.get("name", ""), ip_of(request), mark,
                                          request.headers.get("user-agent", ""))
            if got["outcome"] == "refused":
                return RedirectResponse(base(request) + "/?error=" + quote(
                    f"{email} cannot sign in here. If you think that is wrong, write to {me.contact}."), 303)
            if got["account"]["created_at"] >= time.time() - 5 and got["outcome"] == "waiting":
                await asyncio.to_thread(me.mailer.email, sorted(me.owners), f"{brand()}: {email} waits for approval",
                                        f"{email} signed up and waits for you.\n\nhttps://app.{me.domain}/console"
                                        "?tab=people\n")
            # a page, not a redirect: the next request starts on this site, so its cookie is sent
            target = base(request) + (f"/go/{then}" if then else "/spaces")
            resp = HTMLResponse(f'<!doctype html><meta http-equiv="refresh" content="0;url={html.escape(target)}">'
                                f'<a href="{html.escape(target)}">Continue</a>')
            resp.set_cookie(SESSION, me.sign({"k": "session", "e": email, "exp": time.time() + 7 * 86400}),
                            max_age=7 * 86400, httponly=True, samesite="lax", secure=secure(request))
            resp.delete_cookie(SIGNIN, path="/auth")
            device(request, resp, mark)
            return resp

        @app.post("/auth/out", include_in_schema=False)
        async def auth_out(request: Request):
            resp = RedirectResponse(base(request) + "/", 303)
            resp.delete_cookie(SESSION)
            return resp

        @app.get("/spaces", response_class=HTMLResponse)
        async def spaces(request: Request, error: str = ""):
            email = me.who(request)
            if not email:
                return RedirectResponse(base(request) + "/", 303)
            mine = me.tenants(email)
            rows = "".join(
                f"<li><a href='{base(request)}/go/{t['slug']}'><b>{html.escape(t['name'])}</b>"
                f"<span>{t['slug']}.{me.domain} · {me.gateway.used(t['slug'])['tokens']:,} tokens this month"
                f"</span></a>"
                f"{' <em>paused</em>' if t['status'] != 'active' else ''}"
                + f"<small><a href='{base(request)}/usage/{t['slug']}'>Usage</a> · "
                f"<a href='{base(request)}/billing/{t['slug']}'>Billing</a></small>"
                + ((f"<small>GitHub connected · <a href='https://github.com/settings/installations/"
                     f"{t['github_installation']}'>which repositories</a></small>" if t.get("github_installation") else
                    f"<small><a href='{base(request)}/github/connect/{t['slug']}'>Connect GitHub</a></small>")
                   if me.github_app else "") + "</li>" for t in mine)
            console = f"<p><a href='{base(request)}/console'>Owner console</a></p>" if email in me.owners else ""
            low = "".join(f"<p class='warn'><b>{html.escape(t['name'])}</b>: {html.escape(w)} "
                          f"<a href='{base(request)}/usage/{t['slug']}'>Usage</a></p>"
                          for t in mine if t["status"] == "active" and (w := me.low_words(me.allowance(t["slug"]))))
            may = me.accounts.may_create(email)
            held = "" if may else (
                "<p class='warn'>Your account waits for approval before you can make a workspace. You will get an "
                f"email when it is approved. Workspaces you are invited to open as usual. Questions: "
                f"{html.escape(me.contact)}.</p>")
            form = "" if not may else f"""<form method="post" action="{base(request)}/spaces">
  <input type="hidden" name="csrf" value="{csrf(email)}">
  <label>Name <input name="name" placeholder="Acme advisory" maxlength="80" required></label>
  <label>Address <span class="addr"><input name="slug" placeholder="acme" pattern="[a-z][a-z0-9-]{{1,28}}[a-z0-9]"
    required>.{me.domain}</span></label>
  <button>Make a workspace</button>
</form>"""
            empty = "<p>You have no workspace yet." + (" Make one: it takes a second." if may else "") + "</p>"
            return page("Your workspaces", f"""
<h1>Your workspaces</h1>
<p class="lede">Signed in as {html.escape(email)}.</p>{held}{low}
{f'<ul class="spaces">{rows}</ul>' if rows else empty}
{f'<p class="error">{html.escape(error)}</p>' if error else ''}
{form}
<p class="note">People you invite into a workspace sign in here too, with the Google address you invited.</p>
{console}
<form method="post" action="{base(request)}/auth/out"><button class="link">Sign out</button></form>""")

        @app.post("/spaces")
        async def make_space(request: Request, name: str = Form(""), slug: str = Form(""), token: str = Form("",
                             alias="csrf")):
            email = me.who(request)
            if not email or not hmac.compare_digest(token, csrf(email)):
                return RedirectResponse(base(request) + "/", 303)
            if not me.accounts.may_create(email):
                return RedirectResponse(base(request) + "/spaces?error=" + quote(
                    "Your account waits for approval before you can make a workspace."), 303)
            try:
                t = me.create(slug, name, email)
                await me.hub(t["slug"])                  # made now, so the first visit is quick
            except ValueError as e:
                return RedirectResponse(base(request) + "/spaces?error=" + quote(str(e)), 303)
            return RedirectResponse(base(request) + f"/go/{t['slug']}", 303)

        @app.get("/go/{slug}", include_in_schema=False)
        async def go(request: Request, slug: str):
            """Into a workspace, signed in: a one-time code its hub checks. Whether this person may come in is
            for the workspace to say (its owner, or somebody its admin invited)."""
            email = me.who(request)
            if not email:
                return RedirectResponse(base(request) + f"/auth/start?then={quote(slug)}", 303)
            t = me.tenant(slug)
            if not t:
                return RedirectResponse(base(request) + "/spaces?error=" + quote("No workspace is there."), 303)
            scheme = "https" if secure(request) else "http"
            port = f":{request.url.port}" if request.url.port and request.url.port not in (80, 443) else ""
            return RedirectResponse(f"{scheme}://{slug}.{me.domain}{port}/auth/platform?code="
                                    f"{quote(me.handoff(slug, email))}", 303)

        @app.get("/github/connect/{slug}", include_in_schema=False)
        async def github_connect(request: Request, slug: str, go: int = 0):
            """A workspace's owner installs the platform's GitHub App on the repositories it may use: first what
            that means and which choice to make, then (go=1) on to GitHub."""
            email = me.who(request)
            t = me.tenant(slug)
            if not email or not t or t["owner_email"] != email or not me.github_app:
                return RedirectResponse(base(request) + "/spaces", 303)
            if not go:
                return page("Connect GitHub", f"""
<h1>Connect GitHub to {html.escape(t['name'])}</h1>
<p class="lede">Your agents work in your own GitHub: the repositories they make and change are yours, and you can
take Vajra's access away at any time in GitHub's settings. Vajra never keeps your code.</p>
<h2>Where the code lives</h2>
<table>
<tr><th>Your own account</th><td>Most consultants. On GitHub, install the app on your account.</td></tr>
<tr><th>Your firm's organisation</th><td>When colleagues share the code. Pick the organisation on GitHub; one of
its owners may have to approve.</td></tr>
<tr><th>Your client's organisation</th><td>When the client must own the code from the first day. Their GitHub
admin installs the app on their organisation.</td></tr>
</table>
<h2>Which repositories</h2>
<p>On GitHub, choose <b>All repositories</b>. Then a repository the hub makes for a new project is reachable at
once. With <i>Only select repositories</i>, every new repository has to be added to the app by hand on GitHub
first.</p>
<p class="note">A consulting answer, a deck or a campaign needs no repository: you can skip this until a
project builds software.</p>
<p><a class="button" href="{base(request)}/github/connect/{slug}?go=1">Continue to GitHub</a>
&nbsp; <a href="{base(request)}/spaces">Not now</a></p>""")
            state = me.sign({"k": "github", "t": slug, "e": email, "exp": time.time() + 1800})
            # sign in first: an installation the person already has is then linked at once; with none, the way
            # back sends them on to install (and a new installation always comes back here)
            return RedirectResponse(me.github_app.authorize_url(quote(state), base(request) + "/github/installed"),
                                    303)

        @app.get("/github/installed", include_in_schema=False)
        async def github_installed(request: Request, installation_id: int = 0, state: str = "", code: str = ""):
            """GitHub sends the installer back here. The installation is tied to the workspace only if the
            person who installed it, signed in to GitHub, can see it."""
            got = me.unsign(state)
            email = me.who(request)
            if not got or got.get("k") != "github" or got.get("e") != email or not me.github_app:
                return RedirectResponse(base(request) + "/spaces?error=" + quote("Start again from your "
                                                                                 "workspace list."), 303)
            slug = got["t"]
            try:
                signed = await asyncio.to_thread(me.github_app.sign_in, code) if code else None
                seen = (await asyncio.to_thread(me.github_app.installations_of, signed["access_token"])
                        if signed else set())
            except GitHubError as e:
                return RedirectResponse(base(request) + "/spaces?error=" + quote(str(e)), 303)
            if code and not installation_id:      # signed in, not installing: an installation they already have
                free = sorted(i for i in seen if me.may_share(i, slug))
                if not free:
                    return RedirectResponse(me.github_app.install_url(quote(state)), 303)
                if len(free) > 1:
                    return RedirectResponse(base(request) + "/spaces?error=" + quote(
                        "you have the app installed on several GitHub accounts: on GitHub, uninstall it where "
                        "this workspace should not reach, then Connect GitHub again"), 303)
                installation_id = free[0]
            if not installation_id or installation_id not in seen:
                return RedirectResponse(base(request) + "/spaces?error=" + quote(
                    "GitHub did not confirm that installation is yours: install the app again"), 303)
            other = next((o for o in me.all_by_installation(installation_id) if not me.may_share(installation_id, slug)
                          and o["slug"] != slug), None)
            if other:
                return RedirectResponse(base(request) + "/spaces?error=" + quote(
                    f"that installation is already used by {other['slug']}"), 303)
            me.set_installation(slug, installation_id)
            me.keep_github_user(slug, signed)  # so the hub can make new repositories of theirs
            await me.stop(slug)                # started again, acting through the installation
            return RedirectResponse(base(request) + "/spaces", 303)

        @app.post("/github/webhook", include_in_schema=False)
        async def github_webhook(request: Request):
            """The app's events, for all workspaces: each goes to the workspace of its installation, signed
            with that workspace's own secret, as if GitHub had sent it there."""
            body = await request.body()
            if not me.github_app or not verify_signature(me.github_app.webhook_secret, body,
                                                         request.headers.get("x-hub-signature-256", "")):
                return JSONResponse({"detail": "bad signature"}, 401)
            try:
                event = json.loads(body)
            except ValueError:
                return JSONResponse({"detail": "not JSON"}, 400)
            installation = int((event.get("installation") or {}).get("id") or 0)
            every = me.all_by_installation(installation) if installation else []
            kind = request.headers.get("x-github-event", "")
            if not every:
                return {"ok": True, "to": None}
            if kind == "installation" and event.get("action") == "deleted":
                for t in every:
                    me.set_installation(t["slug"], None)
                    await me.stop(t["slug"])
                return {"ok": True, "to": every[0]["slug"], "uninstalled": True}
            sent, status = [], 200
            for t in every:                          # each workspace sharing it hears it; each takes its own repos
                if t["status"] != "active":
                    continue
                r = await to_hub(t, body, kind, request.headers.get("x-github-delivery", ""))
                sent.append(t["slug"])
                status = max(status, r.status_code)
            return JSONResponse({"ok": status < 400, "to": sent[0] if sent else None, "all": sent},
                                status if sent else 200)

        async def to_hub(t: dict, body: bytes, kind: str, delivery: str):
            hub = await me.hub(t["slug"])
            mac = "sha256=" + hmac.new(me.webhook_secret(t["slug"]).encode(), body, hashlib.sha256).hexdigest()
            import httpx
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=hub),
                                         base_url=f"https://{t['slug']}.{me.domain}") as c:
                return await c.post("/api/github/webhook", content=body, headers={
                    "content-type": "application/json", "x-github-event": kind, "x-hub-signature-256": mac,
                    "x-github-delivery": delivery})

        def payer(request: Request, slug: str):
            """The signed-in person, when they may pay for this workspace (its owner, or a platform owner)."""
            email, t = me.who(request), me.tenant(slug)
            return (email, t) if t and email and (email == t["owner_email"] or email in me.owners) else (None, None)

        @app.get("/billing/{slug}", response_class=HTMLResponse)
        async def billing_page(request: Request, slug: str, error: str = ""):
            email, t = payer(request, slug)
            if not t:
                return RedirectResponse(base(request) + "/spaces", 303)
            bl = me.billing
            b = bl.get(slug)
            used = me.gateway.used(slug)["tokens"]
            stand = me.gateway.limits_now(slug, me.limits(slug, t["plan"]))
            extra_now = me.gateway.extra_used(slug)

            def allowance(n: int | None) -> str:
                return "no limit" if n is None else f"{n:,}"
            extra_said = f"; extra usage: {extra_now:,} credits" if extra_now else ""
            frees = ("" if not stand["over"] else
                     f" Over the {'weekly' if 'week' in stand['over'] else 'five-hour'} limit"
                     + (": carrying on as extra usage." if stand["extra"] else
                        f": it frees up at {time.strftime('%H:%M UTC', time.gmtime(stand['frees_at']))}."))
            prepaid = b is not None and b["kind"] == "prepaid"
            paid = (f"paid until {day_of(b['paid_until'])}; it does not renew by itself" if prepaid and b["paid_until"]
                    else "paid monthly by UPI AutoPay")
            state = {"active": paid, "past_due": "the last payment failed; PhonePe retries",
                     "cancelling": f"cancelled: stays {t['plan']} to the end of {b['ends_at'] if b else ''}",
                     "pending": "waiting for the payment to finish", "failed": "the payment did not go through",
                     "ended": "ended"}.get(b["state"], "") if b else ""

            def choose(p: str) -> str:
                if p == "free" or not bl.on:
                    return ""
                same = p == t["plan"] and prepaid and b["state"] == "active"
                if bl.autopay:
                    return "" if p == t["plan"] else (
                        f"<form method='post' action='{base(request)}/billing/{slug}/upgrade'>"
                        f"<input type='hidden' name='csrf' value='{csrf(email)}'><button name='plan' value='{p}'>"
                        f"Choose {p.title()}</button></form>")
                if p == t["plan"] and not same:
                    return ""
                terms = "".join(f"<option value='{m}'>{m} month{'s' * (m > 1)} · {price(bl.prices[p] * m)}</option>"
                                for m in TERMS)
                return (f"<form method='post' action='{base(request)}/billing/{slug}/upgrade'>"
                        f"<input type='hidden' name='csrf' value='{csrf(email)}'><input type='hidden' name='plan' "
                        f"value='{p}'><select name='months' aria-label='How long'>{terms}</select> "
                        f"<button>{'Add time' if same else 'Pay for ' + p.title()}</button></form>")
            plans = "".join(
                f"<tr><td><b>{p.title()}</b></td><td>{price(bl.prices[p]) + ' a month' if bl.prices[p] else 'free'}"
                f"</td><td>{lim['projects'] or 'any'} projects, {lim['agents'] or 'any'} agents, "
                f"{lim['people'] or 'any'} people<br>{allowance(lim['window'])} credits in any five hours, "
                f"{allowance(lim['week'])} a week<br><span class='note'>a month of steady use: roughly "
                f"{buys(lim['tokens'])}</span></td><td>"
                + ("current " if p == t["plan"] else "") + choose(p)
                + "</td></tr>" for p, lim in PLANS.items())
            rows = "".join(
                f"<tr><td>{c['month']}</td><td>{c['plan']}</td><td>{rupees(c['amount'])}"
                + (f" (incl. {rupees(c['overage_amount'])} for tokens)" if c["overage_amount"] else "")
                + f"</td><td>{c['state']}</td><td>"
                + (f"<a href='{base(request)}/billing/{slug}/invoice/{c['order_id']}'>Invoice</a>"
                   if c["state"] == "paid" else "") + "</td></tr>" for c in bl.charges(slug))
            guide = "".join(f"<tr><td>{html.escape(w)}</td><td>{t_}</td><td>{n}</td></tr>" for w, t_, n in guide_rows())
            week = PLANS["pro"]["week"] or 0
            models = "".join(
                f"<tr><td>{html.escape(name)}</td><td>{credits.rate(key, '', me.gateway.rates):g}</td>"
                f"<td>{html.escape(good)}</td><td>{int(week / max(credits.rate(key, '', me.gateway.rates), 0.01)):,}"
                f" tokens</td></tr>" for name, key, good in credits.GUIDE)
            terms_note = (
                "On the free plan, past a limit you wait for it to free up. A paid plan carries on as extra usage at "
                f"{rupees(bl.rate)} per million credits, added to the next month's payment; one payment is at most "
                f"{rupees(MAX_DEBIT)}. You approve the monthly payment once in your UPI app; PhonePe tells you a day "
                "before each one." if bl.autopay else
                "Paid plans are paid ahead, for 1, 3 or 12 months (a month is 30 days), by UPI, card or net banking "
                "through PhonePe. Nothing renews by itself: you get an email 5 days before the time runs out, and "
                "paying again adds the new months on. When the paid time ends the workspace moves to the free plan; "
                "nothing in it is deleted. Past a plan's limits you wait for them to free up.")
            cancel = (f"<form method='post' action='{base(request)}/billing/{slug}/cancel'>"
                      f"<input type='hidden' name='csrf' value='{csrf(email)}'><button class='link'>Cancel the paid "
                      f"plan</button></form>" if b and b["state"] in ("active", "pending") and not prepaid else "")
            return page("Billing", f"""
<h1>{html.escape(t['name'])}: billing</h1>
<p class="lede">Plan <b>{t['plan'].title()}</b>{f' · {state}' if state else ''}. Credits used in the last five hours:
{stand['five_hours']:,} of {allowance(stand['window'])}; in the last seven days: {stand['week']:,} of
{allowance(stand['week_cap'])}.{frees} Model tokens this month: {used:,}{extra_said}.
<a href="{base(request)}/usage/{slug}">See usage by day, model and agent</a>.</p>
{f'<p class="error">{html.escape(error)}</p>' if error else ''}
{'' if bl.on else '<p class="note">Payments are not switched on for this platform yet.</p>'}
<table><tr><th>Plan</th><th>Price</th><th>Includes</th><th></th></tr>{plans}</table>
<h2>Credits and models</h2>
<p class="note">A plan's allowance is in credits, so it means the same whichever model your agents use. A token of
Nemotron 3 Ultra, the default, is one credit; a model that costs more counts for more. Choose the stronger model
where accuracy matters and the lighter one for the rest.</p>
<table><tr><th>Model</th><th>Credits a token</th><th>Good for</th><th>A Pro week buys about</th></tr>
{models}
</table>
<h2>What tokens get you</h2>
<p class="note">Rough guides: agents re-read the code and documents they work on, so a large repository, a stronger
model or more review rounds take more.</p>
<table><tr><th>Work</th><th>Tokens, roughly</th><th>In 1 million tokens</th></tr>
{guide}
</table>
<p class="note">Prices include 18% GST. Like Claude's own plans, each plan's allowance refills as it goes: what you used
more than five hours ago (or seven days, for the weekly limit) no longer counts. {terms_note}</p>
{cancel}
<h2>Payments</h2>
{f'<table><tr><th>Month</th><th>Plan</th><th>Amount</th><th>State</th><th></th></tr>{rows}</table>' if rows
 else '<p class="note">None yet.</p>'}
<p><a href="{base(request)}/spaces">Back to your workspaces</a></p>""")

        @app.get("/usage/{slug}", response_class=HTMLResponse)
        async def usage_page(request: Request, slug: str):
            _, t = payer(request, slug)
            if not t:
                return RedirectResponse(base(request) + "/spaces", 303)
            gw, bl = me.gateway, me.billing
            now = time.time()
            start = time.gmtime(now)
            month_start = calendar.timegm((start.tm_year, start.tm_mon, 1, 0, 0, 0))
            days = gw.daily(slug, 14, now)
            models = gw.spend_by(slug, "model", month_start)
            agents = gw.spend_by(slug, "agent", month_start)
            so_far = sum(int(m["credits"] or 0) for m in models)
            lim = me.limits(slug, t["plan"])
            f = credits.forecast(days, lim.get("week"), so_far, now)
            projects: dict[str, str] = {}
            try:
                hub = await me.hub(slug)
                for a in hub.state.store.list_agents():
                    ws = a.get("workspaces") or []
                    projects[a["name"]] = ", ".join(ws) or "any project"
            except Exception:  # noqa: BLE001 # a workspace that will not open still shows its spend
                log.warning("usage: no agent list for %s", slug, exc_info=True)
            projects[HUB_CALLER] = "all: answers, research, drafted posts"
            top = max([d["credits"] for d in days] + [1])
            bars = "".join(
                f"<tr><td>{d['day'][5:]}</td><td class='bar'><span style='width:{100 * d['credits'] / top:.1f}%'>"
                f"</span></td><td>{d['credits']:,}</td></tr>" for d in days)

            def share(n: int) -> str:
                return f"{100 * n / so_far:.0f}%" if so_far else ""
            by_model = "".join(
                f"<tr><td>{html.escape(m['name'] or '?')}</td><td>{int(m['credits']):,}</td>"
                f"<td>{share(int(m['credits']))}</td><td>{m['calls']:,}</td></tr>" for m in models)
            by_agent = "".join(
                f"<tr><td>{html.escape(a['name'] or 'unnamed')}</td><td>{html.escape(projects.get(a['name'], ''))}</td>"
                f"<td>{int(a['credits']):,}</td><td>{share(int(a['credits']))}</td></tr>" for a in agents)
            cap = f["week_cap"]
            if cap is None:
                pace = f"At this pace a week uses about {f['week']:,} credits; this plan has no weekly limit."
            else:
                pace = (f"At this pace a week uses about {f['week']:,} credits, {100 * (f['share'] or 0):.0f}% of the "
                        f"{cap:,} a week on {t['plan'].title()}.")
            if f["extra_month"] and t["plan"] != "free":
                cost = price(bl.overage(t["plan"], f["extra_month"])[1])
                after = (f" That is about {f['extra_month']:,} credits of extra usage before the month ends, roughly "
                         f"{cost} on the next payment. A lighter model, or the "
                         f"{'Team' if t['plan'] == 'pro' else 'next'} plan, would bring it down.")
            elif f["extra_month"]:
                after = " The free plan stops at the limit and waits for it to free up; Pro carries on."
            else:
                after = " That stays within the plan."
            return page("Usage", f"""
<h1>{html.escape(t['name'])}: usage</h1>
<p class="lede">{so_far:,} credits so far this month. The last seven days averaged {f['pace']:,} a day. {pace}{after}
At this pace the month ends near {f['month']:,} credits.</p>
<style>.bar{{width:60%}}.bar span{{display:block;height:.8em;background:var(--accent,#2b6);border-radius:2px}}</style>
<h2>The last 14 days</h2>
<table><tr><th>Day (UTC)</th><th></th><th>Credits</th></tr>{bars}</table>
<h2>By model, this month</h2>
{f'<table><tr><th>Model</th><th>Credits</th><th>Share</th><th>Calls</th></tr>{by_model}</table>' if by_model
 else '<p class="note">No model calls yet this month.</p>'}
<h2>By agent, this month</h2>
{f'<table><tr><th>Agent</th><th>Projects</th><th>Credits</th><th>Share</th></tr>{by_agent}</table>' if by_agent
 else '<p class="note">None yet.</p>'}
<p class="note">Credits are tokens weighted by model (see Billing). Usage recorded before version 0.69 has no model or
agent, so it shows as "?" and "unnamed".</p>
<p><a href="{base(request)}/billing/{slug}">Billing</a> · <a href="{base(request)}/spaces">Your workspaces</a></p>""")

        @app.post("/billing/{slug}/upgrade")
        async def billing_upgrade(request: Request, slug: str, plan: str = Form(""), months: int = Form(1),
                                  token: str = Form("", alias="csrf")):
            email, t = payer(request, slug)
            if not t or not hmac.compare_digest(token, csrf(email)):
                return RedirectResponse(base(request) + "/spaces", 303)
            try:
                url = await asyncio.to_thread(me.billing.start, slug, plan, base(request) + f"/billing/{slug}/back",
                                              months)
            except PaymentError as e:
                return RedirectResponse(base(request) + f"/billing/{slug}?error=" + quote(str(e)), 303)
            return RedirectResponse(url, 303)

        @app.get("/billing/{slug}/back", include_in_schema=False)
        async def billing_back(request: Request, slug: str):
            email, t = payer(request, slug)
            if not t:
                return RedirectResponse(base(request) + "/spaces", 303)
            try:
                state = await asyncio.to_thread(me.billing.settle_setup, slug)
            except PaymentError as e:
                return RedirectResponse(base(request) + f"/billing/{slug}?error=" + quote(str(e)), 303)
            await me.apply_billing(slug)
            note = {"failed": "The payment did not go through, and nothing was charged. Try again.",
                    "pending": "The payment is still being processed: this page updates when PhonePe confirms it."}
            return RedirectResponse(base(request) + f"/billing/{slug}" + (
                "?error=" + quote(note[state]) if state in note else ""), 303)

        @app.post("/billing/{slug}/cancel")
        async def billing_cancel(request: Request, slug: str, token: str = Form("", alias="csrf")):
            email, t = payer(request, slug)
            if not t or not hmac.compare_digest(token, csrf(email)):
                return RedirectResponse(base(request) + "/spaces", 303)
            try:
                await asyncio.to_thread(me.billing.cancel, slug)
            except PaymentError as e:
                return RedirectResponse(base(request) + f"/billing/{slug}?error=" + quote(str(e)), 303)
            return RedirectResponse(base(request) + f"/billing/{slug}", 303)

        @app.get("/billing/{slug}/invoice/{order_id}", response_class=HTMLResponse)
        async def billing_invoice(request: Request, slug: str, order_id: str):
            email, t = payer(request, slug)
            c = me.billing.charge(order_id)
            if not t or not c or c["slug"] != slug or c["state"] != "paid":
                return RedirectResponse(base(request) + "/spaces", 303)
            inv = me.billing.invoice(c, {"name": t["name"], "email": t["owner_email"]})
            s_ = inv["seller"]
            lines = "".join(f"<tr><td>{html.escape(d)}</td><td>{rupees(a)}</td></tr>" for d, a in inv["lines"])
            return page(f"Invoice {inv['number']}", f"""
<h1>Tax invoice</h1>
<p><b>{html.escape(s_['name'] or brand())}</b><br>{html.escape(s_['address'])}
{f"<br>GSTIN {html.escape(s_['gstin'])}" if s_['gstin'] else ''}</p>
<p>Invoice {html.escape(inv['number'])} · {inv['date']}<br>To: {html.escape(inv['customer']['name'])},
{html.escape(inv['customer']['email'])}</p>
<table><tr><th>Item</th><th>Amount</th></tr>{lines}
<tr><td>Taxable value</td><td>{rupees(inv['taxable'])}</td></tr>
<tr><td>GST 18%</td><td>{rupees(inv['gst'])}</td></tr>
<tr><th>Total paid</th><th>{rupees(inv['total'])}</th></tr></table>
<p class="note">SAC 998315. Paid {'ahead' if c['order_id'].startswith('vp-') else 'by UPI AutoPay'} through
PhonePe.</p>""")

        @app.post("/billing/phonepe/webhook", include_in_schema=False)
        async def phonepe_webhook(request: Request):
            if not me.billing.webhook_ok(request.headers.get("authorization", "")):
                return JSONResponse({"detail": "bad authorization"}, 401)
            try:
                event = json.loads(await request.body())
            except ValueError:
                return JSONResponse({"detail": "not JSON"}, 400)
            slug = me.billing.event(event if isinstance(event, dict) else {})
            await me.apply_billing(slug)
            return {"ok": True}

        def tabs(request: Request, current: str) -> str:
            c = me.accounts.counts()
            names = [("workspaces", "Workspaces"), ("people", f"People ({c['active'] + c['waiting'] + c['blocked']})"),
                     ("waiting", f"Waiting ({c['waiting']})"), ("flags", f"Flagged ({c['flagged']})"),
                     ("signins", "Sign-ins"), ("settings", "Settings")]
            cur = ' aria-current="page"'
            return "<nav class='tabs' aria-label='Console'>" + "".join(
                f"<a href='{base(request)}/console?tab={k}'{cur if k == current else ''}>{v}</a>"
                for k, v in names) + "</nav>"

        def when(t: float | None) -> str:
            return time.strftime("%Y-%m-%d %H:%M", time.gmtime(t)) if t else "never"

        def people_table(request: Request, email: str, rows: list[dict]) -> str:
            if not rows:
                return "<p>No one here.</p>"
            out = []
            for p in rows:
                flags = "".join(f"<div class='flag'>Same device as {html.escape(', '.join(f['with']))}</div>"
                                for f in p["flags"] if f.get("kind") == "device")
                buttons = "".join(
                    f"<button name='status' value='{st}'>{label}</button>"
                    for st, label in (("active", "Approve" if p["status"] != "blocked" else "Unblock"),
                                      ("waiting", "Hold"), ("blocked", "Block")) if st != p["status"])
                if p["flags"] and not p["reviewed"]:
                    buttons += "<button name='status' value='reviewed'>Looks fine</button>"
                mine = len(me.tenants(p["email"]))
                out.append(
                    f"<tr><td><a href='{base(request)}/console/person?email={quote(p['email'])}'>"
                    f"<b>{html.escape(p['email'])}</b></a><br>{html.escape(p['name'])}{flags}</td>"
                    f"<td><span class='pill {p['status']}'>{p['status']}</span>"
                    f"{' · owner' if p['email'] in me.owners else ''}</td>"
                    f"<td>{html.escape(p.get('last_ip') or '')}<br><span class='note'>"
                    f"{html.escape(short_agent(p.get('last_agent') or ''))}</span></td>"
                    f"<td>{when(p['last_seen'])}<br><span class='note'>{p['signins']} sign-in"
                    f"{'' if p['signins'] == 1 else 's'} · {mine} workspace{'' if mine == 1 else 's'}"
                    f"</span></td><td>" + ("" if p["email"] in me.owners else
                    f"<form method='post' action='{base(request)}/console/people'>"
                    f"<input type='hidden' name='csrf' value='{csrf(email)}'>"
                    f"<input type='hidden' name='email' value='{html.escape(p['email'])}'>"
                    + ("<label class='note'><input type='checkbox' name='pause' value='1'> pause their workspaces"
                       "</label>" if mine else "") + buttons + "</form>") + "</td></tr>")
            return ("<table><tr><th>Person</th><th>Status</th><th>Last address</th><th>Last seen</th><th></th></tr>"
                    + "".join(out) + "</table>")

        @app.get("/console", response_class=HTMLResponse)
        async def console(request: Request, tab: str = "workspaces"):
            email = me.who(request)
            if email not in me.owners:
                return RedirectResponse(base(request) + "/", 303)
            if tab in ("people", "waiting", "flags"):
                rows = (me.accounts.people() if tab == "people" else me.accounts.people("waiting")
                        if tab == "waiting" else me.accounts.flagged())
                lede = {"people": "Everyone who has signed in.",
                        "waiting": "New accounts waiting for you: approve to let them make a workspace.",
                        "flags": "Accounts that signed in on a device another account used. Often a person's work "
                                 "and personal Google accounts; sometimes one person making accounts for more free "
                                 "allowance."}[tab]
                return page("Owner console", f"<h1>Owner console</h1>{tabs(request, tab)}<p class='lede'>{lede}</p>"
                            + people_table(request, email, rows), wide=True)
            if tab == "signins":
                rows = "".join(
                    f"<tr><td>{when(r['at'])}</td><td><a href='{base(request)}/console/person?email="
                    f"{quote(r['email'])}'>{html.escape(r['email'])}</a></td><td>{html.escape(r['ip'])}</td>"
                    f"<td><code>{html.escape(r['device'][:8])}</code></td><td>{html.escape(short_agent(r['agent']))}"
                    f"</td><td>{r['outcome']}</td></tr>" for r in me.accounts.signins())
                return page("Owner console", f"""<h1>Owner console</h1>{tabs(request, tab)}
<p class="lede">The last 200 sign-ins. Kept {RETAIN_DAYS} days. The device is a random mark this site keeps on the
browser: the same mark means the same browser.</p>
<table><tr><th>When (UTC)</th><th>Person</th><th>Address</th><th>Device</th><th>Browser</th><th>Outcome</th></tr>
{rows}</table>""", wide=True)
            if tab == "settings":
                mode = me.accounts.mode
                domains = "".join(
                    f"<li>{html.escape(d['domain'])} <form method='post' action='{base(request)}/console/domains' "
                    f"style='display:inline;margin:0'><input type='hidden' name='csrf' value='{csrf(email)}'>"
                    f"<input type='hidden' name='domain' value='{html.escape(d['domain'])}'>"
                    f"<button class='link' name='do' value='remove'>remove</button></form></li>"
                    for d in me.accounts.domains())
                mail = "set up" if me.mailer.smtp.get("host") else "not set up (AGENTCOLLAB_SMTP_HOST and friends)"
                return page("Owner console", f"""<h1>Owner console</h1>{tabs(request, tab)}
<h2>Sign-ups</h2>
<form method="post" action="{base(request)}/console/settings">
  <input type="hidden" name="csrf" value="{csrf(email)}">
  <label><span><input type="radio" name="mode" value="open"{' checked' if mode == 'open' else ''}> Open: anyone
    with a Google account may make a workspace</span></label>
  <label><span><input type="radio" name="mode" value="hold"{' checked' if mode == 'hold' else ''}> Held: new accounts
    wait for your approval (they can still enter workspaces they are invited to)</span></label>
  <button>Save</button>
</form>
<h2>Blocked email domains</h2>
<p class="note">Nobody with an address at these domains can sign in.</p>
<ul>{domains or '<li>None.</li>'}</ul>
<form method="post" action="{base(request)}/console/domains">
  <input type="hidden" name="csrf" value="{csrf(email)}">
  <label>Domain <input name="domain" placeholder="example.com" required></label>
  <button name="do" value="add">Block this domain</button>
</form>
<h2>Notices</h2>
<p>Email is {mail}. Workspace owners are told at {LOW[0]}% and {LOW[1]}% of their model allowance, and see it on
their workspaces page; agents' coach says it too. You get a daily summary when people wait or are flagged.</p>""",
                            wide=True)
            rows = "".join(
                f"<tr><td><b>{t['slug']}</b><br>{html.escape(t['name'])}</td><td>{html.escape(t['owner_email'])}</td>"
                f"<td>{t['plan']}<br>{me.gateway.used(t['slug'])['tokens']:,} tokens</td>"
                f"<td>{t['status']}{' · running' if t['slug'] in me.hubs else ''}</td>"
                f"<td>{time.strftime('%Y-%m-%d', time.gmtime(t['created_at']))}</td><td>"
                f"<form method='post' action='{base(request)}/console/{t['slug']}'>"
                f"<input type='hidden' name='csrf' value='{csrf(email)}'>"
                f"<select name='plan'>{options(t['plan'])}</select>"
                f"<button name='status' value='{'suspended' if t['status'] == 'active' else 'active'}'>"
                f"{'Pause' if t['status'] == 'active' else 'Resume'}</button>"
                f"<button name='status' value='{t['status']}'>Save plan</button></form>"
                f"<form method='post' action='{base(request)}/console/{t['slug']}/runner'>"
                f"<input type='hidden' name='csrf' value='{csrf(email)}'>"
                f"<input name='name' value='hosted-runner-1' aria-label='Runner name' size='14'>"
                f"<button>Runner token</button></form></td></tr>"
                for t in me.tenants())
            if "openrouter" in me.gateway.keys and time.time() - me.funds.get("at", 0) > 300:
                await me.check_funds()
            f = me.funds
            left = [v for k, v in f.items() if k in ("balance", "key_left")]
            money = "" if not f else (
                "<p class='lede'>OpenRouter: "
                + (f"${f['balance']:,.2f} credit left" if "balance" in f else "")
                + (f" · this key may spend ${f['key_left']:,.2f} more" if "key_left" in f else "")
                + (f" · ${f['used']:,.2f} spent by this key" if "used" in f else "")
                + (" · <b>low: <a href='https://openrouter.ai/credits'>top it up</a></b>"
                   if left and min(left) < me.low_funds else "") + "</p>")
            drift = await me.check_prices()
            prices = "" if not drift else (
                "<h2>What the models cost</h2><p class='note'>Checked daily from OpenRouter's price list. Costs are "
                "per token an agent uses (mostly input), against Nemotron; a change of more than 15% is marked."
                + (" Rates follow it automatically." if me.auto_rates else " Change a rate with "
                   "AGENTCOLLAB_GATEWAY_CREDITS on the server.") + "</p><table><tr><th>Model</th><th>$ per 1M in / "
                "out</th><th>Costs (credits)</th><th>Charged</th><th></th></tr>"
                + "".join(f"<tr><td>{html.escape(d['id'])}</td><td>{d['in']:g} / {d['out']:g}</td><td>{d['costs']:g}"
                          f"</td><td>{d['charged']:g}</td><td>"
                          + (f"<b>changed {d['off']:+.0%}</b>" if d["flag"] else "ok") + "</td></tr>"
                          for d in drift) + "</table>")
            return page("Owner console", f"""
<h1>Owner console</h1>{tabs(request, "workspaces")}
<p class="lede">{len(me.tenants())} workspaces, {len(me.hubs)} running.</p>{money}{prices}
<table><tr><th>Workspace</th><th>Owner</th><th>Plan</th><th>Status</th><th>Since</th><th></th></tr>{rows}</table>
<p><a href="{base(request)}/spaces">Back</a></p>""", wide=True)

        @app.get("/console/person", response_class=HTMLResponse)
        async def console_person(request: Request, email: str = ""):
            me_ = me.who(request)
            if me_ not in me.owners:
                return RedirectResponse(base(request) + "/", 303)
            p = me.accounts.account(email)
            if not p:
                return page("Person", f"<p>No one by that address.</p><p><a href='{base(request)}/console?tab=people'>"
                                      "Back</a></p>", 404)
            full = next((x for x in me.accounts.people() if x["email"] == p["email"]), p)
            spaces = "".join(f"<li>{html.escape(t['name'])} ({t['slug']}.{me.domain}) · {t['plan']} · {t['status']}"
                             f"</li>" for t in me.tenants(p["email"])) or "<li>None.</li>"
            history = "".join(
                f"<tr><td>{when(r['at'])}</td><td>{html.escape(r['ip'])}</td><td><code>{html.escape(r['device'][:8])}"
                f"</code></td><td>{html.escape(short_agent(r['agent']))}</td><td>{r['outcome']}</td></tr>"
                for r in me.accounts.signins(p["email"]))
            devices = {r["device"] for r in me.accounts.signins(p["email"]) if r["device"]}
            shared = sorted({o for d in devices for o in me.accounts.others_on(p["email"], d)["device"]})
            return page("Person", f"""<h1>{html.escape(p['email'])}</h1>{tabs(request, "people")}
<p class="lede">{html.escape(p['name'] or '')} · <span class='pill {p['status']}'>{p['status']}</span> · first seen
{when(p['created_at'])} from {html.escape(p['first_ip'] or 'unknown')}
{f" · decided by {html.escape(p['decided_by'])} on {when(p['decided_at'])}" if p['decided_by'] else ''}</p>
{f"<p class='warn'>Same device as: {html.escape(', '.join(shared))}</p>" if shared else ''}
{people_table(request, me_, [full])}
<h2>Workspaces they own</h2><ul>{spaces}</ul>
<h2>Sign-ins (last {RETAIN_DAYS} days)</h2>
<table><tr><th>When (UTC)</th><th>Address</th><th>Device</th><th>Browser</th><th>Outcome</th></tr>{history}</table>
<p><a href="{base(request)}/console?tab=people">Back</a></p>""", wide=True)

        @app.post("/console/people")
        async def console_people(request: Request, email: str = Form(""), status: str = Form(""),
                                 pause: str = Form(""), token: str = Form("", alias="csrf")):
            me_ = me.who(request)
            if me_ not in me.owners or not hmac.compare_digest(token, csrf(me_)):
                return RedirectResponse(base(request) + "/", 303)
            back = request.headers.get("referer") or base(request) + "/console?tab=people"
            back = back if back.startswith(base(request) + "/console") else base(request) + "/console?tab=people"
            try:
                if status == "reviewed":
                    me.accounts.reviewed(email)
                else:
                    before = (me.accounts.account(email) or {}).get("status")
                    me.accounts.decide(email, status, me_)
                    if status == "active" and before == "waiting":
                        await asyncio.to_thread(me.mailer.email, [email.strip().lower()],
                                                f"{brand()}: your account is approved",
                                                f"You can make a workspace now: https://app.{me.domain}/spaces\n")
                    if status == "blocked" and pause:
                        for t in me.tenants(email):
                            me.set_status(t["slug"], "suspended")
                            await me.stop(t["slug"])
                    if status == "active" and pause:
                        for t in me.tenants(email):
                            me.set_status(t["slug"], "active")
            except ValueError as e:
                return page("Console", f"<p class='error'>{html.escape(str(e))}</p><p><a href='{html.escape(back)}'>"
                                       "Back</a></p>", 400)
            return RedirectResponse(back, 303)

        @app.post("/console/settings")
        async def console_settings(request: Request, mode: str = Form(""), token: str = Form("", alias="csrf")):
            me_ = me.who(request)
            if me_ not in me.owners or not hmac.compare_digest(token, csrf(me_)):
                return RedirectResponse(base(request) + "/", 303)
            if mode in ("open", "hold"):
                me.accounts.set_mode(mode)
            return RedirectResponse(base(request) + "/console?tab=settings", 303)

        @app.post("/console/domains")
        async def console_domains(request: Request, domain: str = Form(""), do: str = Form(""),
                                  token: str = Form("", alias="csrf")):
            me_ = me.who(request)
            if me_ not in me.owners or not hmac.compare_digest(token, csrf(me_)):
                return RedirectResponse(base(request) + "/", 303)
            try:
                if do == "remove":
                    me.accounts.unblock_domain(domain)
                else:
                    me.accounts.block_domain(domain, me_)
            except ValueError as e:
                return page("Console", f"<p class='error'>{html.escape(str(e))}</p><p><a href='{base(request)}"
                                       "/console?tab=settings'>Back</a></p>", 400)
            return RedirectResponse(base(request) + "/console?tab=settings", 303)

        def runner_only(authorization: str | None) -> None:
            """The platform's runners and their scaler hold the runner key; without that key set, there is nothing."""
            key = me.runner_key
            given = (authorization or "").removeprefix("Bearer ").strip()
            if not key or not given or not hmac.compare_digest(given, key):
                raise HTTPException(404, "Not Found")

        @app.get("/runner/demand")
        async def runner_demand(authorization: str | None = Header(default=None)):
            """For whatever scales the runners (deploy/aws-runners): how many of the hubs' own agents are asked to run,
            how many of them wait for a place on a runner, and each runner with how many it runs now. Counts only:
            no names of workspaces, agents or tasks."""
            runner_only(authorization)
            wanted = waiting = 0
            runners: dict[str, dict] = {}
            for t in me.tenants():
                if t["status"] != "active":
                    continue
                store = (await me.hub(t["slug"])).state.store
                view = store.fleet_view()
                # projects with no GitHub repository (local/…: consulting, decks) are the hub's own work: runners
                # never take them, so their agents are no reason to start a VM
                coded = {w["name"] for w in store.list_workspaces()
                         if w.get("repo") and not str(w["repo"]).startswith("local/")}
                for m in view["machines"]:
                    if m.get("hosted"):
                        r = runners.setdefault(m["name"], {"online": False, "busy": 0, "last_seen": 0})
                        r["online"] = r["online"] or bool(m["online"])
                        r["last_seen"] = max(r["last_seen"], int(m["last_seen"] or 0))
                for f in view["agents"]:
                    if not f["managed"] or f["desired"] != "run":
                        continue
                    if not set((store.get_agent(f["agent"]) or {}).get("workspaces") or []) & coded:
                        continue
                    wanted += 1
                    if f["state"] in ("waiting for a machine", "waiting for the machine"):
                        waiting += 1
                    elif f["machine"] in runners:
                        runners[f["machine"]]["busy"] += 1
            return {"wanted": wanted, "waiting": waiting, "runners": runners}

        @app.post("/runner/retire")
        async def runner_retire(request: Request, authorization: str | None = Header(default=None)):
            """A runner that was shut down (scaled in) is forgotten in every workspace: its tokens stop working and
            the agents it ran are placed again on the runners that are there. Refused while it still reports."""
            runner_only(authorization)
            try:
                name = str((await request.json()).get("name") or "").strip()
            except (ValueError, AttributeError) as e:
                raise HTTPException(400, "expected {name}") from e
            if not name.startswith("hosted-"):
                raise HTTPException(400, "a hosted runner's name starts with hosted-")
            gone = 0
            for t in me.tenants():
                if t["status"] != "active":
                    continue
                store = (await me.hub(t["slug"])).state.store
                m = store.get_machine(name)
                if not m or not m.get("hosted"):
                    continue
                if next(x for x in store.list_machines() if x["name"] == name)["online"]:
                    raise HTTPException(409, f"{name} still reports: stop it first")
                store.remove_machine(name)
                store.audit("platform", "runner.retire", name, {"by": "scaler"})
                gone += 1
            return {"retired": name, "workspaces": gone}

        @app.post("/runner/enrol")
        async def runner_enrol(request: Request, authorization: str | None = Header(default=None)):
            """A hosted runner asks which workspaces it should serve that it does not serve yet: each active one gets
            a runner token for the machine the runner names (hosted: it opens the three calls a daemon makes there
            and nothing else)."""
            runner_only(authorization)
            try:
                body = await request.json()
                name = str(body.get("name") or "").strip()
                known = {str(u).rstrip("/") for u in body.get("known") or []}
            except (ValueError, AttributeError) as e:
                raise HTTPException(400, "expected {name, known}") from e
            if not name.startswith("hosted-"):
                raise HTTPException(400, "a hosted runner's name starts with hosted-")
            out = []
            for t in me.tenants():
                url = f"https://{t['slug']}.{me.domain}"
                if t["status"] != "active" or url in known:
                    continue
                hub = await me.hub(t["slug"])
                m, secret = hub.state.store.claim_machine(name, t["owner_name"], hosted=True)
                hub.state.store.audit("platform", "runner.token", m["name"], {"by": "enrol"})
                out.append({"url": url, "token": secret, "slug": t["slug"]})
            return {"workspaces": out}

        @app.post("/console/{slug}/runner", response_class=HTMLResponse)
        async def console_runner(request: Request, slug: str, name: str = Form("hosted-runner-1"),
                                 token: str = Form("", alias="csrf")):
            """A hosted runner's token for one workspace: it reports as that machine there, and nothing else."""
            email = me.who(request)
            t = me.tenant(slug)
            if email not in me.owners or not hmac.compare_digest(token, csrf(email)) or not t:
                return RedirectResponse(base(request) + "/", 303)
            hub = await me.hub(slug)
            try:
                m, secret = hub.state.store.claim_machine(name.strip(), t["owner_name"], hosted=True)
            except Exception as e:  # noqa: BLE001  a name that is taken or not a name: said as it is
                return page("Runner", f"<p class='error'>{html.escape(str(e))}</p><p><a href='{base(request)}/console'>"
                                      "Back</a></p>", 400)
            hub.state.store.audit(email, "runner.token", m["name"], {"by": "platform"})
            url = f"https://{slug}.{me.domain}"
            return page("Runner token", f"""
<h1>Runner token for {html.escape(t['name'])}</h1>
<p class="lede">Shown this once. Asking again replaces it, and the old one stops working.</p>
<table><tr><th>Workspace URL</th><td><code>{url}</code></td></tr>
<tr><th>Machine</th><td><code>{html.escape(m['name'])}</code> (hosted)</td></tr>
<tr><th>Machine token</th><td><code>{html.escape(secret)}</code></td></tr>
<tr><th>Clone through</th><td><code>{url}/git/{{repo}}.git</code></td></tr></table>
<p class="note">Add these to the runner's configuration (deploy/runner/README.md). The runner's own name must be
<code>{html.escape(m['name'])}</code>.</p>
<p><a href="{base(request)}/console">Back</a></p>""")

        @app.post("/console/{slug}")
        async def console_set(request: Request, slug: str, status: str = Form(""), plan: str = Form(""),
                              token: str = Form("", alias="csrf")):
            email = me.who(request)
            if email not in me.owners or not hmac.compare_digest(token, csrf(email)) or not me.tenant(slug):
                return RedirectResponse(base(request) + "/", 303)
            if plan and plan != me.tenant(slug)["plan"]:
                me.set_plan(slug, plan)
                await me.stop(slug)              # started again with the new plan's limits
            if status:
                me.set_status(slug, status)
                if status != "active":
                    await me.stop(slug)
            return RedirectResponse(base(request) + "/console", 303)

        return app


def brand() -> str:
    return os.environ.get("AGENTCOLLAB_PLATFORM_NAME") or "AgentCollab"


def page(title: str, body: str, status: int = 200, wide: bool = False) -> HTMLResponse:
    name = html.escape(brand())
    mark = (f'<img src="/brand/logo" alt="{name}" height="44">' if os.environ.get("AGENTCOLLAB_PLATFORM_LOGO")
            else f"<b>{name}</b>")
    return HTMLResponse(f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{html.escape(title)}</title>
<style>
:root{{--ink:#141a2e;--soft:#59617a;--line:#d8dce6;--bg:#f5f6f9;--navy:#01071f;--gold:#e9a520;--link:#2a4cb3}}
*{{box-sizing:border-box}}body{{margin:0;font:16px/1.55 system-ui,-apple-system,"Segoe UI",sans-serif;color:var(--ink);
background:var(--bg)}}header{{background:var(--navy);padding:.9rem 1.25rem}}
header a{{display:inline-flex;align-items:center;color:#fff;text-decoration:none;font-size:1.3rem;letter-spacing:.02em}}
header img{{display:block;height:44px;width:auto}}
main{{max-width:44rem;margin:0 auto;padding:3.5rem 1.25rem}}
h1{{font-size:2rem;line-height:1.2;margin:0 0 .75rem}}h2{{font-size:1.15rem;margin:2rem 0 .4rem}}
.lede{{color:var(--soft);font-size:1.1rem;margin:0 0 2rem}}a{{color:var(--link)}}
.button,button{{display:inline-block;background:var(--gold);color:var(--navy);font-weight:600;border:0;
border-radius:6px;padding:.7rem 1.2rem;font:inherit;font-weight:600;text-decoration:none;cursor:pointer}}
.button:hover,button:hover{{filter:brightness(1.05)}}
button.link{{background:none;color:var(--soft);padding:0;text-decoration:underline;font-weight:400}}
.note{{color:var(--soft);font-size:.9rem}}.error{{color:#b42318}}
footer.site{{max-width:44rem;margin:3rem auto 2rem;padding:0 1.5rem;color:var(--soft);font-size:.85rem}}
.warn{{background:#fff7e0;border:1px solid #f0d58a;border-radius:8px;padding:.7rem 1rem;margin:0 0 1rem}}
nav.tabs{{display:flex;gap:.3rem;flex-wrap:wrap;margin:0 0 1.5rem;border-bottom:1px solid var(--line)}}
nav.tabs a{{padding:.5rem .9rem;text-decoration:none;color:var(--soft);border-bottom:3px solid transparent}}
nav.tabs a[aria-current]{{color:var(--ink);border-color:var(--gold);font-weight:600}}
.pill{{display:inline-block;padding:.05rem .5rem;border-radius:99px;font-size:.8rem;background:var(--line)}}
.pill.waiting{{background:#fff0c2}}.pill.blocked{{background:#fde2e0;color:#b42318}}.pill.active{{background:#e3f5e8}}
.flag{{color:#b42318;font-size:.85rem}}main.wide{{max-width:72rem}}
td button[value=blocked]{{background:#fde2e0;color:#b42318}}
td button[value=waiting],td button[value=reviewed]{{background:#fff;border:1px solid var(--line)}}
form{{display:grid;gap:.9rem;margin:2rem 0}}label{{display:grid;gap:.3rem;font-weight:600}}
input,select{{font:inherit;padding:.55rem .7rem;border:1px solid var(--line);border-radius:6px;background:#fff}}
.addr{{display:flex;align-items:center;gap:.3rem;font-weight:400}}.addr input{{flex:1}}
ul.spaces{{list-style:none;padding:0;display:grid;gap:.6rem}}ul.spaces li{{display:grid;gap:.2rem}}
ul.spaces a{{display:flex;justify-content:space-between;gap:1rem;flex-wrap:wrap;padding:.9rem 1rem;background:#fff;
border:1px solid var(--line);border-radius:8px;text-decoration:none;color:inherit}}
ul.spaces small a{{display:inline;padding:0;border:0;background:none;color:var(--link)}}
ul.spaces span{{color:var(--soft)}}table{{border-collapse:collapse;width:100%;background:#fff}}
td,th{{border-bottom:1px solid var(--line);padding:.5rem;text-align:left;vertical-align:top;font-size:.9rem}}
td form{{margin:0;display:flex;gap:.4rem;flex-wrap:wrap}}td button{{padding:.35rem .7rem}}
:focus-visible{{outline:3px solid var(--gold);outline-offset:2px}}
</style></head><body><header><a href="/">{mark}</a></header><main{' class="wide"' if wide else ''}>{body}</main>
<footer class="site"><a href="/pricing">Pricing</a> · <a href="/terms">Terms</a> · <a href="/privacy">Privacy</a> ·
<a href="/refunds">Refunds</a> · <a href="/contact">Contact</a></footer>
</body></html>""",
                        status_code=status)


def showcase(title: str, body: str, signin: str) -> HTMLResponse:
    """The pages a visitor sees before signing in (home, pricing): the brand at full width."""
    name = html.escape(brand())
    mark = (f'<img src="/brand/logo" alt="{name}" height="44">' if os.environ.get("AGENTCOLLAB_PLATFORM_LOGO")
            else f"<b>{name}</b>")
    year = time.strftime("%Y")
    return HTMLResponse(f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{html.escape(title)}</title>
{SHOWCASE_HEAD}
<style>{SHOWCASE_CSS}</style></head><body>
<div class="top"><div class="wrap bar"><a class="mark" href="/">{mark}</a>
<nav><a href="/pricing">Pricing</a><a class="hide" href="/privacy">Privacy</a>
<a class="in" href="{signin}">Sign in</a></nav></div></div>
{body}
<footer class="foot"><div class="wrap"><span>&copy; {year} {name}</span>
<nav><a href="/pricing">Pricing</a><a href="/privacy">Privacy</a><a href="/terms">Terms</a>
<a href="/refunds">Refunds</a><a href="/contact">Contact</a></nav></div></footer>
</body></html>""")


def from_env() -> Platform:
    """The platform as the server's environment sets it up."""
    env = os.environ
    database = env.get("AGENTCOLLAB_DATABASE_URL") or env.get("AGENTCOLLAB_DB") or "agentcollab-platform"
    if database.endswith(".db"):
        database = str(Path(database).with_suffix(""))      # a folder: platform.db and a file per workspace
    from .gateway import PROVIDERS
    # AGENTCOLLAB_PAYMENTS=off: paid plans are shown but not sold (the owner sets plans in the console)
    phonepe = None if env.get("AGENTCOLLAB_PAYMENTS", "").lower() == "off" else PhonePe.from_env(env)
    return Platform(env["AGENTCOLLAB_PLATFORM_DOMAIN"], database, env.get("AGENTCOLLAB_PLATFORM_KEY", ""),
                    owners=env.get("AGENTCOLLAB_PLATFORM_OWNERS", "").lower().split(","),
                    files_root=env.get("AGENTCOLLAB_FILES") or "agentcollab-files",
                    plan=env.get("AGENTCOLLAB_PLATFORM_PLAN", "free"),
                    gateway_keys={p: env.get(c["env"], "") for p, c in PROVIDERS.items()},
                    github_app=GitHubApp.from_env(env), phonepe=phonepe, billing_env=env,
                    swarm_model=env.get("AGENTCOLLAB_GATEWAY_SWARM_MODEL", ""),
                    research_model=env.get("AGENTCOLLAB_GATEWAY_RESEARCH_MODEL", ""),
                    deep_model=env.get("AGENTCOLLAB_GATEWAY_DEEP_MODEL", ""),
                    gateway_bases={p: env.get(c["url_env"], "") for p, c in PROVIDERS.items() if c.get("url_env")},
                    searxng=env.get("AGENTCOLLAB_GATEWAY_SEARXNG_URL", ""))
