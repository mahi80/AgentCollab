"""Who may use the platform: each person's account, their sign-ins, and what the owner decided about them.

A person is known by their Google address. Each sign-in is kept with the address it came from, the browser's
own description of itself, and a device mark: a random value in a long-lived cookie on that browser (no
fingerprinting). When a device already seen with one Google account signs in with another, the new account is
flagged for the owner, who decides; nothing is blocked on a guess.

Sign-ups can be open (anyone may make a workspace) or held (a new account waits for the owner's approval before
making one; it may still enter a workspace somebody invited it to). Sign-in history is kept for RETAIN_DAYS.
"""
from __future__ import annotations

import ipaddress
import json
import time

RETAIN_DAYS = 90
STATUSES = ("active", "waiting", "blocked")
MODES = ("open", "hold")

SCHEMA = """
create table if not exists accounts (
    email text primary key,
    name text not null default '',
    status text not null default 'active',     -- active, waiting (for the owner), blocked
    created_at real not null,
    last_seen real not null,
    first_ip text not null default '',
    first_device text not null default '',
    flags text not null default '[]',           -- why the owner should look: same device as another account
    reviewed integer not null default 0,        -- the owner has looked at the flags
    decided_by text not null default '',
    decided_at real,
    note text not null default ''
);

create table if not exists signins (
    id integer primary key,
    email text not null,
    at real not null,
    ip text not null default '',
    device text not null default '',
    agent text not null default '',
    outcome text not null default 'in'          -- in, waiting, refused
);

create table if not exists blocked_domains (
    domain text primary key,
    at real not null,
    by_email text not null default ''
);

create table if not exists platform_kv (
    key text primary key,
    value text not null,
    updated_at real not null
);
"""


def public(ip: str) -> bool:
    """An address that says something about who is there (not a private or local one)."""
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return not (a.is_private or a.is_loopback or a.is_link_local or a.is_reserved or a.is_unspecified)


def short_agent(agent: str) -> str:
    """The browser and system a user agent names, in a few words."""
    a = agent or ""
    browser = next((b for k, b in (("Edg/", "Edge"), ("OPR/", "Opera"), ("Firefox/", "Firefox"),
                                   ("Chrome/", "Chrome"), ("Safari/", "Safari")) if k in a), "")
    system = next((s for k, s in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"),
                                  ("Windows", "Windows"), ("Mac OS X", "Mac"), ("Linux", "Linux")) if k in a), "")
    return " on ".join(x for x in (browser, system) if x) or (a[:40] or "unknown")


class Accounts:
    def __init__(self, db, owners: set[str]):
        self.db = db
        self.owners = owners
        db.init_schema(SCHEMA)

    # ---------- settings ----------
    def get(self, key: str, default: str = "") -> str:
        rows = self.db.query("select value from platform_kv where key=?", (key,))
        return rows[0]["value"] if rows else default

    def put(self, key: str, value: str) -> None:
        self.db.execute("insert into platform_kv(key, value, updated_at) values(?,?,?) on conflict(key) do update "
                        "set value=excluded.value, updated_at=excluded.updated_at", (key, value, time.time()))

    @property
    def mode(self) -> str:
        return self.get("signup_mode", "open")

    def set_mode(self, mode: str) -> None:
        if mode not in MODES:
            raise ValueError("sign-ups: open or hold")
        self.put("signup_mode", mode)

    # ---------- accounts ----------
    def account(self, email: str) -> dict | None:
        rows = self.db.query("select * from accounts where email=?", (email.strip().lower(),))
        if not rows:
            return None
        a = rows[0]
        a["flags"] = json.loads(a["flags"] or "[]")
        return a

    def backfill(self, emails) -> int:
        """Everyone already here counts as approved: workspace owners from before accounts were kept."""
        n = 0
        now = time.time()
        for e in {x.strip().lower() for x in emails if x}:
            if not self.account(e):
                self.db.execute("insert into accounts(email, status, created_at, last_seen, decided_by) "
                                "values(?,?,?,?,?)", (e, "active", now, now, "existing"))
                n += 1
        return n

    def domain_blocked(self, email: str) -> bool:
        domain = email.rpartition("@")[2].lower()
        return bool(domain and self.db.query("select 1 from blocked_domains where domain=?", (domain,)))

    def blocked(self, email: str) -> bool:
        email = (email or "").strip().lower()
        if not email or email in self.owners:
            return False
        a = self.account(email)
        return (a is not None and a["status"] == "blocked") or self.domain_blocked(email)

    def may_create(self, email: str) -> bool:
        """Whether this person may make a workspace now."""
        email = email.strip().lower()
        if email in self.owners:
            return True
        a = self.account(email)
        return a is not None and a["status"] == "active" and not self.domain_blocked(email)

    def others_on(self, email: str, device: str = "", ip: str = "", days: int = 30) -> dict[str, list[str]]:
        """Other accounts seen on this device (ever kept) and from this public address (in `days`)."""
        out = {"device": [], "address": []}
        if device:
            out["device"] = sorted({r["email"] for r in self.db.query(
                "select distinct email from signins where device=? and email<>?", (device, email))})
        if ip and public(ip):
            out["address"] = sorted({r["email"] for r in self.db.query(
                "select distinct email from signins where ip=? and email<>? and at>?",
                (ip, email, time.time() - days * 86400))})
        return out

    def signed_in(self, email: str, name: str = "", ip: str = "", device: str = "", agent: str = "") -> dict:
        """Keep a sign-in, and say what follows from it: {'outcome': in|waiting|refused, 'account': ...}.
        A new account is made active, or waiting when sign-ups are held; a device already seen with another
        account flags it for the owner."""
        email = email.strip().lower()
        now = time.time()
        a = self.account(email)
        others = self.others_on(email, device, ip)
        if a is None:
            status = "active" if self.mode == "open" or email in self.owners else "waiting"
            flags = [{"kind": "device", "with": others["device"], "at": now}] if others["device"] else []
            self.db.execute("insert into accounts(email, name, status, created_at, last_seen, first_ip, first_device,"
                            " flags) values(?,?,?,?,?,?,?,?)",
                            (email, name[:120], status, now, now, ip[:64], device[:64], json.dumps(flags)))
        else:
            fresh = [o for o in others["device"] if not any(o in f.get("with", []) for f in a["flags"])]
            if fresh and email not in self.owners:
                self.db.execute("update accounts set flags=?, reviewed=0 where email=?",
                                (json.dumps(a["flags"] + [{"kind": "device", "with": fresh, "at": now}]), email))
            self.db.execute("update accounts set last_seen=?, name=case when name='' then ? else name end "
                            "where email=?", (now, name[:120], email))
        a = self.account(email)
        outcome = "refused" if self.blocked(email) else "in" if a["status"] == "active" or email in self.owners \
            else "waiting"
        self.db.execute("insert into signins(email, at, ip, device, agent, outcome) values(?,?,?,?,?,?)",
                        (email, now, ip[:64], device[:64], (agent or "")[:300], outcome))
        return {"outcome": outcome, "account": a, "others": others}

    def decide(self, email: str, status: str, by: str, note: str = "") -> None:
        if status not in STATUSES:
            raise ValueError("status: " + ", ".join(STATUSES))
        email = email.strip().lower()
        if email in self.owners and status != "active":
            raise ValueError("an owner of the platform cannot be held or blocked")
        if not self.account(email):
            now = time.time()
            self.db.execute("insert into accounts(email, status, created_at, last_seen) values(?,?,?,?)",
                            (email, status, now, 0))
        self.db.execute("update accounts set status=?, decided_by=?, decided_at=?, reviewed=1, note=? where email=?",
                        (status, by, time.time(), note[:300], email))

    def reviewed(self, email: str) -> None:
        self.db.execute("update accounts set reviewed=1 where email=?", (email.strip().lower(),))

    def people(self, status: str = "") -> list[dict]:
        sql = ("select a.*, (select count(*) from signins s where s.email=a.email) as signins, "
               "(select s.ip from signins s where s.email=a.email order by s.at desc limit 1) as last_ip, "
               "(select s.agent from signins s where s.email=a.email order by s.at desc limit 1) as last_agent "
               "from accounts a")
        rows = self.db.query(sql + (" where a.status=?" if status else "") + " order by a.last_seen desc",
                             (status,) if status else ())
        for r in rows:
            r["flags"] = json.loads(r["flags"] or "[]")
        return rows

    def flagged(self) -> list[dict]:
        return [p for p in self.people() if p["flags"] and not p["reviewed"]]

    def signins(self, email: str = "", limit: int = 200) -> list[dict]:
        if email:
            return self.db.query("select * from signins where email=? order by at desc limit ?",
                                 (email.strip().lower(), limit))
        return self.db.query("select * from signins order by at desc limit ?", (limit,))

    # ---------- domains ----------
    def domains(self) -> list[dict]:
        return self.db.query("select * from blocked_domains order by domain")

    def block_domain(self, domain: str, by: str) -> None:
        domain = domain.strip().lower().lstrip("@")
        if not domain or "." not in domain or " " in domain:
            raise ValueError("a domain, like example.com")
        if any(o.endswith("@" + domain) for o in self.owners):
            raise ValueError("that domain is an owner's")
        self.db.execute("insert into blocked_domains(domain, at, by_email) values(?,?,?) on conflict(domain) do "
                        "nothing", (domain, time.time(), by))

    def unblock_domain(self, domain: str) -> None:
        self.db.execute("delete from blocked_domains where domain=?", (domain.strip().lower(),))

    # ---------- keeping ----------
    def sweep(self, now: float | None = None) -> int:
        """Forget sign-ins older than RETAIN_DAYS."""
        return self.db.execute("delete from signins where at<?", ((now or time.time()) - RETAIN_DAYS * 86400,))

    def counts(self) -> dict:
        rows = self.db.query("select status, count(*) as n from accounts group by status")
        out = {s: 0 for s in STATUSES}
        out.update({r["status"]: r["n"] for r in rows})
        out["flagged"] = len(self.flagged())
        out["today"] = self.db.query("select count(distinct email) as n from signins where at>?",
                                     (time.time() - 86400,))[0]["n"]
        return out
