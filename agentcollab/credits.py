"""Credits: what a model's tokens count for against a plan, so that a plan's allowance means the same to the platform
whichever model is used.

Nemotron 3 Ultra, the platform's default, is 1 credit a token. A model that costs the platform more counts for more
(Claude Sonnet 3, Opus 6), a cheaper one for less (Qwen3 Coder 0.4, Claude Haiku 0.2), roughly in proportion to what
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
    "sonnet": 3.0,
    "opus": 6.0,
    "fable": 12.0,
    "glm": 1.0,
    "kimi": 1.2,
    "deepseek": 0.6,
    "gpt-5-mini": 0.6,
    "gpt-5-nano": 0.15,
    "gpt-5": 3.0,
    "gemini-flash": 0.5,
    "gemini": 3.0,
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
