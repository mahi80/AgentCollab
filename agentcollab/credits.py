"""Credits: what a model's tokens count for against a plan, so that a plan's allowance means the same to the platform
whichever model is used.

Nemotron 3 Ultra, the platform's default, is 1 credit a token. A model that costs the platform more counts for more
(Claude Sonnet 4, Opus 8), a cheaper one for less (Qwen3 Coder 0.4, Claude Haiku 0.2), roughly in proportion to what
each costs per token on its provider. The platform's owner may change them without a release:

    AGENTCOLLAB_GATEWAY_CREDITS='{"sonnet": 2.5, "qwen3-coder": 0.5}'

A model is matched by the longest name below that its id contains, case ignored; one matched by none counts as
its provider's default.
"""
from __future__ import annotations

import json

RATES: dict[str, float] = {
    "nemotron": 1.0,
    "qwen3-coder-30b": 0.15,
    "qwen3-coder-plus": 1.0,
    "qwen3-coder": 0.4,
    "qwen": 0.4,
    "haiku": 0.2,
    "sonnet": 4.0,
    "opus": 8.0,
    "fable": 12.0,
    "glm": 1.0,
    "kimi": 1.2,
    "deepseek": 0.6,
    "gpt-5-mini": 0.6,
    "gpt-5-nano": 0.15,
    "gpt-5": 3.0,
    "gemini-flash": 0.5,
    "gemini": 3.0,
    "deep-research": 4.0,      # only when the provider does not say what the call cost (BY_COST, below)
}
PROVIDER_DEFAULT = {"anthropic": 3.0, "openai": 3.0, "openrouter": 1.0, "open": 0.5}
# a list of the models people choose between, with what they are good for (the billing page shows it)
GUIDE = [("Claude Haiku", "haiku", "quick drafts, sorting, summaries"),
         ("Qwen3 Coder", "qwen3-coder", "everyday code: features, fixes, tests"),
         ("Nemotron 3 Ultra (default)", "nemotron", "research, decks, posts, planning"),
         ("Claude Sonnet", "sonnet", "code that must be right, client deliverables"),
         ("Claude Opus", "opus", "hard architecture, final reviews")]


def table(env=None) -> dict[str, float]:
    rates = dict(RATES)
    raw = (env or {}).get("AGENTCOLLAB_GATEWAY_CREDITS", "")
    if raw:
        try:
            given = json.loads(raw)
        except ValueError:
            given = {}
        rates.update({str(k).lower(): float(v) for k, v in given.items()
                      if isinstance(v, (int, float)) and 0 <= float(v) <= 1000})
    return rates


def rate(model: str, provider: str = "", rates: dict[str, float] | None = None) -> float:
    """Credits a token of this model counts for."""
    rates = rates or RATES
    m = (model or "").lower()
    hits = [k for k in rates if k in m]
    if hits:
        return rates[max(hits, key=len)]
    return PROVIDER_DEFAULT.get(provider, 1.0)


def of(tokens: int, model: str, provider: str = "", rates: dict[str, float] | None = None) -> int:
    """The credits a call used: its tokens at its model's rate (at least 1 for any call that used a token)."""
    if tokens <= 0:
        return 0
    return max(1, round(tokens * rate(model, provider, rates)))


# A project's model, chosen by its lead: which model its agents use on the platform's gateway. "open" is the model
# for agents that speak OpenAI's API (Hermes, Qwen Code, the hub's own research and drafting), through OpenRouter;
# "claude" is the one for Claude Code agents, which speak only Anthropic's.
MODES: dict[str, dict[str, str]] = {
    "fast": {"label": "Fast", "open": "qwen/qwen3-coder", "claude": "claude-haiku-5-5",
             "good": "Everyday code, fixes, tests and quick drafts. The cheapest."},
    "balanced": {"label": "Balanced", "open": "nvidia/nemotron-3-ultra-550b-a55b", "claude": "claude-sonnet-5-5",
                 "good": "Posts, planning and most code. The default for agents' work."},
    "accurate": {"label": "Accurate", "open": "anthropic/claude-sonnet-5.5", "claude": "claude-opus-5-5",
                 "good": "Code that must be right, client deliverables, final reviews. Costs the most. What the hub "
                         "writes consulting answers and decks on, unless the project is on Fast."},
}
DEFAULT_MODE = "balanced"
# The hub's own consulting answers and decks, where the project's lead has chosen no model. They go to a client,
# and the tester's run of two clients' data (R24, 0.82.38) had Balanced fail both and Accurate pass both: wrong
# names on right figures, levers that do not add up, a value ten times out. About four times the credits an answer
CONSULT_MODE = "accurate"


def consult_mode(project: str | None) -> str:
    """The model the hub writes a consulting answer or a deck on, for a project's mode. A project is on Balanced
    until its lead says otherwise, so Balanced is no choice to respect: it gets Accurate. Fast is a choice, of
    cost over care, and stands (its documents are still written once more on Accurate where a headline is out)."""
    return project if project in ("fast", CONSULT_MODE) else CONSULT_MODE


def quote(mode: str, week: int | None, extra_paise_per_m: int | None, rates: dict[str, float] | None = None) -> dict:
    """What a mode means for a customer: its models, their credit rates, what a week of the plan buys on each, and
    what a million tokens past the plan costs (in paise)."""
    m = MODES.get(mode) or MODES[DEFAULT_MODE]
    out = {"mode": mode if mode in MODES else DEFAULT_MODE, "label": m["label"], "good": m["good"], "models": []}
    for kind, name in (("open", m["open"]), ("claude", m["claude"])):
        r = rate(name, "openrouter" if kind == "open" else "anthropic", rates)
        out["models"].append({
            "for": "Hermes, Qwen Code and the hub" if kind == "open" else "Claude Code agents", "model": name,
            "credits": r, "week_tokens": int(week / r) if week and r else None,
            "extra_per_m": round(extra_paise_per_m * r) if extra_paise_per_m is not None else None})
    return out


# ---------- watching what the models cost ----------
# The models whose price decides a credit rate, by their OpenRouter id. Nemotron is the yardstick (1 credit).
WATCH: dict[str, str] = {"nemotron": "nvidia/nemotron-3-ultra-550b-a55b", "qwen3-coder": "qwen/qwen3-coder",
                         "haiku": "anthropic/claude-haiku-5.5", "sonnet": "anthropic/claude-sonnet-5.5",
                         "opus": "anthropic/claude-opus-5.5"}
BASE = "nemotron"
INPUT_SHARE = 0.8         # agents read far more than they write: a token they use is mostly input
DRIFT = 0.15              # a model's cost this far from its rate is worth saying


def blend(prompt: float, completion: float) -> float:
    """What a token an agent uses costs, from the price of one in and one out (USD a token)."""
    return INPUT_SHARE * prompt + (1 - INPUT_SHARE) * completion


# ---------- calls counted at what they cost ----------
# A deep-research model searches and reasons for minutes on one call, and is billed for the searches and the
# reasoning: far more than its answer's tokens say. Its calls count at what the provider says they cost (OpenRouter
# puts the call's cost, in USD, in `usage.cost` of every response), turned into credits at what a credit costs.
BY_COST = ("deep-research",)
# What one credit costs the platform, in USD: a token of the yardstick, Nemotron 3 Ultra, at OpenRouter's listed
# $0.50 in and $2.20 out a million tokens. The platform's daily look at the prices keeps it current.
CREDIT_USD = blend(0.50, 2.20) / 1e6


def by_cost(model: str) -> bool:
    return any(k in (model or "").lower() for k in BY_COST)


def of_cost(usd: float, credit_usd: float = CREDIT_USD) -> int:
    """The credits a call counts for, from what it cost in USD (0 when the cost is not known)."""
    if not usd or usd <= 0 or credit_usd <= 0:
        return 0
    return max(1, round(usd / credit_usd))


def prices_of(models: list[dict]) -> dict[str, dict]:
    """The watched models' prices out of OpenRouter's /models list: {key: {id, in, out}} in USD per million tokens."""
    by_id = {m.get("id"): m for m in models if isinstance(m, dict)}
    out = {}
    for key, mid in WATCH.items():
        m = by_id.get(mid)
        p = (m or {}).get("pricing") or {}
        try:
            out[key] = {"id": mid, "in": float(p["prompt"]) * 1e6, "out": float(p["completion"]) * 1e6}
        except (KeyError, TypeError, ValueError):
            continue
    return out


def drift(prices: dict[str, dict], rates: dict[str, float]) -> list[dict]:
    """Each watched model: what it costs now against Nemotron, what it is charged at, and whether that is off by
    more than DRIFT (a model now dearer than its rate eats the margin; a cheaper one over-charges)."""
    base = prices.get(BASE)
    if not base:
        return []
    unit = blend(base["in"], base["out"]) or 1.0
    out = []
    for key, p in prices.items():
        costs = round(blend(p["in"], p["out"]) / unit, 2)
        charged = rates.get(key, RATES.get(key, 1.0))
        off = (costs - charged) / charged if charged else 0.0
        out.append({"key": key, "id": p["id"], "in": round(p["in"], 3), "out": round(p["out"], 3), "costs": costs,
                    "charged": charged, "off": round(off, 2), "flag": abs(off) > DRIFT and key != BASE})
    return out


def forecast(days: list[dict], week_cap: int | None, month_so_far: int, now: float | None = None) -> dict:
    """Where this pace leads: the average of the last seven days, carried over a week and to the month's end.
    `days` is Gateway.daily (oldest first). Past the weekly allowance the rest is extra usage, so that is
    what a paid plan would be billed for."""
    import calendar  # pylint: disable=import-outside-toplevel
    import time  # pylint: disable=import-outside-toplevel
    now = now or time.time()
    pace = sum(d["credits"] for d in days[-7:]) / 7
    t = time.gmtime(now)
    left = calendar.monthrange(t.tm_year, t.tm_mon)[1] - t.tm_mday
    week = round(pace * 7)
    over_week = max(0, week - week_cap) if week_cap is not None else 0
    return {"pace": round(pace), "week": week, "week_cap": week_cap,
            "share": (week / week_cap if week_cap else None),
            "month": round(month_so_far + pace * left), "days_left": left,
            "extra_month": round(over_week * (left + 1) / 7)}
