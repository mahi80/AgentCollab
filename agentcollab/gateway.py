"""The platform's model gateway: a workspace's agents use the platform's model keys, and every call is counted.

A workspace calls https://<name>.<domain>/llm/<provider>/... with one of its own tokens (an agent's, a person's,
or its hub's) where the provider's key would go. The gateway checks the token against that workspace, puts the
platform's key in its place, passes the call on (streams included), and records the tokens it used against the
workspace, per month, model and agent. Its plan allows so many credits (tokens at their model's rate: credits.py) in
any five hours and in any seven days, as
Claude's own plans do; past either, calls wait for the window to move on, or, on a paid plan with AutoPay, go on as
extra usage, billed at the end of the month.

    ANTHROPIC_BASE_URL=https://acme.example.com/llm/anthropic  ANTHROPIC_AUTH_TOKEN=<agent token>   (Claude Code)
    OPENAI_BASE_URL=https://acme.example.com/llm/openai/v1     OPENAI_API_KEY=<agent token>         (Codex, SDKs)
    https://acme.example.com/llm/openrouter/v1                 (any OpenAI-compatible client, e.g. Hermes)
    https://acme.example.com/llm/open/v1                       (the platform's own open-model server: vLLM,
                                                                Ollama, LiteLLM, NVIDIA's API; any that speaks
                                                                OpenAI's API, at AGENTCOLLAB_GATEWAY_OPEN_URL)

The keys never leave the platform: a workspace, its laptops and its containers only ever hold their own tokens.
"""

from __future__ import annotations

import calendar
import json
import re
import time
from typing import Any

import httpx

from . import credits

PROVIDERS: dict[str, dict[str, Any]] = {
    "anthropic": {"base": "https://api.anthropic.com", "env": "AGENTCOLLAB_GATEWAY_ANTHROPIC_KEY",
                  "auth": lambda k: {"x-api-key": k}},
    "openai": {"base": "https://api.openai.com", "env": "AGENTCOLLAB_GATEWAY_OPENAI_KEY",
               "auth": lambda k: {"authorization": f"Bearer {k}"}},
    "openrouter": {"base": "https://openrouter.ai/api", "env": "AGENTCOLLAB_GATEWAY_OPENROUTER_KEY",
                   "auth": lambda k: {"authorization": f"Bearer {k}"}},
    # the platform's own model server, wherever it runs: its root (it serves /v1/...), and a key if it wants one
    "open": {"base": "", "env": "AGENTCOLLAB_GATEWAY_OPEN_KEY", "url_env": "AGENTCOLLAB_GATEWAY_OPEN_URL",
             "auth": lambda k: {"authorization": f"Bearer {k}"}},
}
OPENAI_LIKE = ("openai", "openrouter", "open")


def openrouter_claude(model: str) -> str:
    """Claude Code's name for a model as OpenRouter knows it: claude-sonnet-5-5 (or -20250929) →
    anthropic/claude-sonnet-5.5. A name that already has a provider stays."""
    if not model or "/" in model or not model.startswith("claude"):
        return model
    name = re.sub(r"-\d{8}$", "", model)
    name = re.sub(r"-(\d+)-(\d+)$", r"-\1.\2", name)
    return f"anthropic/{name}"
# what a workspace may ask of a provider with the platform's key: the calls that use a model (and are counted), and
# the model list the CLIs read. Nothing else goes out: not the account's projects, files, keys or fine-tuning,
# which a workspace's agent could otherwise list, spend or delete on the platform's account.
_MODELS = re.compile(r"v1/models(/[A-Za-z0-9._:~/-]+)?")
ALLOWED: dict[str, list[tuple[str, re.Pattern]]] = {
    "anthropic": [("POST", re.compile(r"v1/messages")), ("POST", re.compile(r"v1/messages/count_tokens")),
                  ("GET", _MODELS)],
    **{p: [("POST", re.compile(r"v1/(chat/completions|completions|responses|embeddings)")), ("GET", _MODELS)]
       for p in OPENAI_LIKE},
}


def allowed(provider: str, method: str, rest: str) -> int:
    """200 when the call may go out; 404 for a path that is not a model call; 405 for one with another method."""
    path = rest.strip("/")
    if ".." in path.split("/") or "//" in path:
        return 404
    hits = [m for m, pattern in ALLOWED.get(provider, []) if pattern.fullmatch(path)]
    return 200 if method in hits else 405 if hits else 404
# what is never passed on: the caller's own credentials, and what belongs to one hop only
DROP = {"host", "authorization", "x-api-key", "x-agent-token", "content-length", "connection", "keep-alive",
        "transfer-encoding", "te", "trailer", "upgrade", "proxy-authorization", "cookie", "accept-encoding"}
SCHEMA = """
create table if not exists usage (
    slug text not null,
    month text not null,
    provider text not null,
    model text not null,
    agent text not null,
    requests integer not null default 0,
    input_tokens integer not null default 0,
    output_tokens integer not null default 0,
    primary key (slug, month, provider, model, agent)
);
create table if not exists spend (
    slug text not null,
    at real not null,
    tokens integer not null,
    extra integer not null default 0,
    model text not null default '',
    agent text not null default '',
    tokens_in integer not null default 0,
    tokens_out integer not null default 0,
    cost_usd real not null default 0
);
create index if not exists spend_slug_at on spend(slug, at);
"""
FIVE_HOURS, WEEK = 5 * 3600, 7 * 86400
HUB_CALLER = "Coach and hub"  # who the hub's own model calls are counted under


def month(at: float | None = None) -> str:
    return time.strftime("%Y-%m", time.gmtime(at or time.time()))


def counted(usage: dict, seen: dict) -> None:
    """Fold one `usage` object into what was seen (the largest of each: streams report running totals)."""
    if not isinstance(usage, dict):
        return
    got_in = sum(int(usage.get(k) or 0) for k in ("input_tokens", "prompt_tokens", "cache_read_input_tokens",
                                                     "cache_creation_input_tokens"))
    got_out = int(usage.get("output_tokens") or usage.get("completion_tokens") or 0)
    seen["in"], seen["out"] = max(seen["in"], got_in), max(seen["out"], got_out)
    cost = usage.get("cost")            # OpenRouter: what the call cost, in USD
    if isinstance(cost, (int, float)) and not isinstance(cost, bool) and cost > 0:
        seen["cost"] = max(seen.get("cost", 0.0), float(cost))


def scan(event: Any, seen: dict) -> None:
    """Every `usage` and `model` in a response or a stream event, however deep (Anthropic puts the first one in
    message.usage, OpenAI's Responses API in response.usage)."""
    if isinstance(event, dict):
        for k, v in event.items():
            if k == "usage":
                counted(v, seen)
            elif k == "model" and isinstance(v, str) and not seen.get("model"):
                seen["model"] = v
            elif isinstance(v, (dict, list)):
                scan(v, seen)
    elif isinstance(event, list):
        for v in event:
            scan(v, seen)


class Gateway:
    def __init__(self, db, keys: dict[str, str], transport: httpx.AsyncBaseTransport | None = None,
                 bases: dict[str, str] | None = None):
        self.db = db
        self.db.init_schema(SCHEMA)
        have = self.db.columns("spend")
        for col in ("model", "agent"):               # a spend table from before 0.69 has neither
            if col not in have:
                self.db.add_column("spend", col, "text not null default ''")
        for col, kind in (("tokens_in", "integer"), ("tokens_out", "integer"), ("cost_usd", "real")):
            if col not in have:                       # before 0.82.51 a call's own tokens were not kept
                self.db.add_column("spend", col, f"{kind} not null default 0")
        self.bases = {p: c["base"] for p, c in PROVIDERS.items()}
        self.bases.update({p: u.rstrip("/") for p, u in (bases or {}).items() if p in PROVIDERS and u})
        given = {p: k for p, k in keys.items() if p in PROVIDERS and k}
        if self.bases.get("open"):           # an open-model server may want no key at all
            given.setdefault("open", "none")
        self.keys = {p: k for p, k in given.items() if self.bases.get(p)}
        self.rates = credits.table()
        self.credit_usd = credits.CREDIT_USD     # what a credit costs in USD (the platform's price check updates it)
        self.client = httpx.AsyncClient(timeout=httpx.Timeout(600, connect=15), transport=transport)

    @classmethod
    def from_env(cls, db, env, transport=None) -> Gateway:
        g = cls(db, {p: env.get(c["env"], "") for p, c in PROVIDERS.items()}, transport,
                {p: env.get(c["url_env"], "") for p, c in PROVIDERS.items() if c.get("url_env")})
        g.rates = credits.table(env)
        return g

    async def funds(self) -> dict:
        """What is left to spend at OpenRouter: the account's credit, and this key's own limit if it has one. {}
        when there is no OpenRouter key or it does not answer. The platform's owner tops it up from what the
        workspaces pay; this says when."""
        if "openrouter" not in self.keys:
            return {}
        out: dict = {}
        head = {"authorization": f"Bearer {self.keys['openrouter']}"}
        try:
            r = await self.client.get(f"{self.bases['openrouter']}/v1/credits", headers=head, timeout=15)
            if r.status_code == 200:
                d = r.json().get("data") or {}
                out["balance"] = round(float(d.get("total_credits") or 0) - float(d.get("total_usage") or 0), 2)
            r = await self.client.get(f"{self.bases['openrouter']}/v1/key", headers=head, timeout=15)
            if r.status_code == 200:
                d = r.json().get("data") or {}
                if d.get("limit_remaining") is not None:
                    out["key_left"] = round(float(d["limit_remaining"]), 2)
                out["used"] = round(float(d.get("usage") or 0), 2)
        except (httpx.HTTPError, ValueError, TypeError):
            return out
        return out

    @property
    def on(self) -> bool:
        return bool(self.keys)

    def used(self, slug: str, when: str | None = None) -> dict:
        """A workspace's month: tokens in and out, requests, and the same per provider and model."""
        rows = self.db.query("select provider, model, sum(requests) as requests, sum(input_tokens) as input_tokens,"
                             " sum(output_tokens) as output_tokens from usage where slug=? and month=? "
                             "group by provider, model order by provider, model", (slug, when or month()))
        total = {k: sum(int(r[k] or 0) for r in rows) for k in ("requests", "input_tokens", "output_tokens")}
        return {"month": when or month(), **total, "tokens": total["input_tokens"] + total["output_tokens"],
                "models": [dict(r) for r in rows]}

    def window(self, slug: str, seconds: int, now: float | None = None) -> int:
        """Credits a workspace used in the last `seconds`."""
        since = (now or time.time()) - seconds
        rows = self.db.query("select coalesce(sum(tokens), 0) as n from spend where slug=? and at>?", (slug, since))
        return int(rows[0]["n"] or 0)

    def extra_used(self, slug: str, when: str | None = None) -> int:
        """Credits used past the plan's limits in a month (YYYY-MM): what is billed as extra usage."""
        when = when or month()
        y, m = int(when[:4]), int(when[5:7])
        start = calendar.timegm((y, m, 1, 0, 0, 0))
        end = calendar.timegm((y + m // 12, m % 12 + 1, 1, 0, 0, 0))
        rows = self.db.query("select coalesce(sum(tokens), 0) as n from spend where slug=? and extra=1 and at>=? "
                             "and at<?", (slug, start, end))
        return int(rows[0]["n"] or 0)

    def limits_now(self, slug: str, limits: dict | None, now: float | None = None) -> dict:
        """Where a workspace stands against its limits: used in five hours and seven days, whether it is over,
        when the earlier of the two frees up, and whether extra usage carries it on."""
        limits = limits or {}
        now = now or time.time()
        five, week = self.window(slug, FIVE_HOURS, now), self.window(slug, WEEK, now)
        over = [w for w, used, cap in (("five", five, limits.get("window")), ("week", week, limits.get("week")))
                if cap is not None and used >= cap]
        frees = None
        if over:
            span = WEEK if "week" in over else FIVE_HOURS
            first = self.db.query("select min(at) as at from spend where slug=? and at>?", (slug, now - span))
            frees = (first[0]["at"] or now) + span
        return {"five_hours": five, "week": week, "window": limits.get("window"), "week_cap": limits.get("week"),
                "over": over, "frees_at": frees, "extra": bool(limits.get("extra"))}

    def spend_by(self, slug: str, by: str, since: float) -> list[dict]:
        """Credits since a time, by model or by agent, the largest first."""
        col = {"model": "model", "agent": "agent"}[by]
        return self.db.query(f"select {col} as name, sum(tokens) as credits, count(*) as calls from spend "  # noqa: S608 # nosec B608
                             f"where slug=? and at>=? group by {col} order by credits desc", (slug, since))

    def daily(self, slug: str, days: int = 14, now: float | None = None) -> list[dict]:
        """Credits a day for the last `days` days (UTC), oldest first, days without use included."""
        now = now or time.time()
        today = int(now // 86400)
        rows = self.db.query("select at, tokens from spend where slug=? and at>=?", (slug, (today - days + 1) * 86400))
        per = {d: 0 for d in range(today - days + 1, today + 1)}
        for r in rows:
            d = int(r["at"] // 86400)
            if d in per:
                per[d] += int(r["tokens"])
        return [{"day": time.strftime("%Y-%m-%d", time.gmtime(d * 86400)), "credits": n} for d, n in per.items()]

    def used_by(self, slug: str, agent: str, since: float, until: float | None = None) -> dict | None:
        """The model calls one agent made through the gateway between two times: its tokens in and out, what they
        cost and how many calls. None when it made none. A CLI that does not say what a run used (Hermes, Qwen
        Code) had its tokens guessed from the length of its prompt and answer: #278's Hermes run showed 3.6k."""
        rows = self.db.query("select count(*) as n, coalesce(sum(tokens_in), 0) as i, coalesce(sum(tokens_out), 0) "
                             "as o, coalesce(sum(cost_usd), 0) as c from spend where slug=? and agent=? and at>=? "
                             "and at<=?", (slug, agent[:120], since, until or time.time()))
        r = rows[0] if rows else None
        if not r or not int(r["n"]):
            return None
        return {"calls": int(r["n"]), "in": int(r["i"]), "out": int(r["o"]), "cost": round(float(r["c"]), 6)}

    def prune(self, now: float | None = None) -> None:
        """Spend older than five weeks is in `usage` already; the windows need only the last week, bills a month."""
        self.db.execute("delete from spend where at<?", ((now or time.time()) - 35 * 86400,))

    def record(self, slug: str, provider: str, model: str, agent: str, seen: dict, extra: bool = False) -> None:
        # the windows and the bill count credits: tokens at the model's rate (credits.py); `usage` keeps the tokens
        used = credits.of(seen["in"] + seen["out"], model, provider, self.rates)
        if seen.get("cost") and credits.by_cost(model):
            # a deep-research call: the searches and the reasoning it is billed for are not in its tokens
            used = max(used, credits.of_cost(seen["cost"], self.credit_usd))
        self.db.execute("insert into spend(slug, at, tokens, extra, model, agent, tokens_in, tokens_out, cost_usd) "
                        "values(?,?,?,?,?,?,?,?,?)",
                        (slug, time.time(), used, 1 if extra else 0, (model or "?")[:120], agent[:120],
                         int(seen["in"]), int(seen["out"]), float(seen.get("cost") or 0)))
        self.db.execute(
            "insert into usage(slug, month, provider, model, agent, requests, input_tokens, output_tokens) "
            "values(?,?,?,?,?,1,?,?) on conflict(slug, month, provider, model, agent) do update set "
            "requests=usage.requests+1, input_tokens=usage.input_tokens+excluded.input_tokens, "
            "output_tokens=usage.output_tokens+excluded.output_tokens",
            (slug, month(), provider, model or "?", agent, seen["in"], seen["out"]))

    async def close(self) -> None:
        await self.client.aclose()

    async def __call__(self, scope, receive, send, slug: str, store,  # noqa: C901
                       limits: dict | None = None) -> None:
        async def answer(status: int, detail: str) -> None:
            body = json.dumps({"error": {"type": "gateway", "message": detail}}).encode()
            await send({"type": "http.response.start", "status": status,
                        "headers": [(b"content-type", b"application/json")]})
            await send({"type": "http.response.body", "body": body})

        if scope["type"] != "http":
            return
        parts = scope["path"].split("/", 3)          # '', 'llm', provider, rest
        provider = parts[2] if len(parts) > 2 else ""
        rest = parts[3] if len(parts) > 3 else ""
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        if provider == "usage" and scope["method"] == "GET":
            who = self._caller(headers, store)
            if not who:
                return await answer(401, "a token of this workspace is needed")
            body = json.dumps({**self.used(slug), "limits": self.limits_now(slug, limits),
                               "providers": sorted(set(self.keys) | ({"anthropic"} if "openrouter" in self.keys
                                                                     else set()))}).encode()
            await send({"type": "http.response.start", "status": 200,
                        "headers": [(b"content-type", b"application/json")]})
            return await send({"type": "http.response.body", "body": body})
        if provider not in PROVIDERS:
            return await answer(404, f"no such provider: use one of {', '.join(PROVIDERS)}")
        # Claude through OpenRouter when the platform has no Anthropic key: its Anthropic-compatible endpoint takes
        # Claude Code's own messages as they are
        via = "openrouter" if provider == "anthropic" and provider not in self.keys and "openrouter" in self.keys \
            else provider
        if via not in self.keys:
            return await answer(503, f"the platform has no {provider} key")
        if (ok := allowed(provider, scope["method"], rest)) != 200:      # before the body, before anything goes out
            return await answer(ok, "the gateway passes on model calls only (messages, chat/completions, "
                                    "responses, embeddings) and the model list" if ok == 404 else
                                    f"{scope['method']} is not allowed on {rest}")
        who = self._caller(headers, store)
        if not who:
            return await answer(401, "put a token of this workspace where the provider's key goes")
        stand = self.limits_now(slug, limits)
        extra = bool(stand["over"])
        if extra and not stand["extra"]:
            wait = max(1, int(((stand["frees_at"] or time.time()) - time.time()) // 60))
            span = "this week's" if "week" in stand["over"] else "this five-hour"
            return await answer(429, f"this workspace has used {span} model allowance; it frees up in about "
                                     f"{wait // 60} h {wait % 60} min, or a paid plan carries on as extra usage")
        body = b""
        while True:
            msg = await receive()
            body += msg.get("body", b"")
            if len(body) > 32 * 1024 * 1024:
                return await answer(413, "the request is too large")
            if not msg.get("more_body"):
                break
        seen: dict = {"in": 0, "out": 0, "model": ""}
        if body and "json" in headers.get("content-type", ""):
            try:
                asked = json.loads(body)
            except ValueError:
                asked = None
            if isinstance(asked, dict):
                seen["model"] = str(asked.get("model") or "")
                if via != provider and seen["model"]:
                    asked["model"] = openrouter_claude(seen["model"])
                    body = json.dumps(asked).encode()
                # an OpenAI-style stream says what it used only when asked to
                if asked.get("stream") and provider in OPENAI_LIKE and rest.endswith("chat/completions"):
                    asked["stream_options"] = {**(asked.get("stream_options") or {}), "include_usage": True}
                    body = json.dumps(asked).encode()
        out_headers = {k: v for k, v in headers.items() if k not in DROP}
        if via != provider:
            out_headers.pop("x-api-key", None)
        out_headers.update(PROVIDERS[via]["auth"](self.keys[via]))
        url = f"{self.bases[via]}/{rest}" + (f"?{scope['query_string'].decode()}"
                                                         if scope.get("query_string") else "")
        req = self.client.build_request(scope["method"], url, headers=out_headers, content=body)
        try:
            resp = await self.client.send(req, stream=True)
        except httpx.HTTPError as e:
            return await answer(502, f"{provider} did not answer: {type(e).__name__}")
        streaming = "text/event-stream" in resp.headers.get("content-type", "")
        await send({"type": "http.response.start", "status": resp.status_code,
                    "headers": [(k.encode(), v.encode()) for k, v in resp.headers.items()
                                if k.lower() not in DROP and k.lower() != "content-encoding"]})
        whole, line = b"", b""
        try:
            async for chunk in resp.aiter_bytes():
                await send({"type": "http.response.body", "body": chunk, "more_body": True})
                if streaming:
                    line += chunk
                    *done, line = line.split(b"\n")
                    for ln in done:
                        if ln.startswith(b"data:") and (b"usage" in ln or b'"model"' in ln):
                            try:
                                scan(json.loads(ln[5:].strip()), seen)
                            except ValueError:
                                pass
                elif len(whole) < 4 * 1024 * 1024:
                    whole += chunk
            await send({"type": "http.response.body", "body": b""})
        finally:
            await resp.aclose()
            if not streaming and whole:
                try:
                    scan(json.loads(whole), seen)
                except ValueError:
                    pass
            if resp.status_code < 400 or seen["in"] or seen["out"]:
                self.record(slug, provider, seen.get("model", ""), who, seen, extra)

    @staticmethod
    def _caller(headers: dict, store) -> str | None:
        """Who in the workspace is calling: the token in the place of the provider's key."""
        token = headers.get("x-api-key") or headers.get("x-agent-token") or ""
        if not token and headers.get("authorization", "").lower().startswith("bearer "):
            token = headers["authorization"][7:].strip()
        got = store.agent_by_token(token) if token else None
        if not got or got.get("disabled"):
            return None
        # the workspace's admin token is what the hub's own calls carry (the coach, research, drafting posts)
        return HUB_CALLER if token.startswith("ac_admin_") else got["name"]
