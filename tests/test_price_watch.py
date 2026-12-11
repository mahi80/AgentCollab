"""The platform notices when a model's price moves away from the credit rate it is charged at."""
import asyncio

import httpx

from agentcollab import credits
from agentcollab import platform as plat
from tests.test_platform import DOMAIN, KEY, FakeGoogle

PER_TOKEN = 1e-6


def models(sonnet_in=2.0, sonnet_out=10.0):
    def m(mid, i, o):
        return {"id": mid, "pricing": {"prompt": str(i * PER_TOKEN), "completion": str(o * PER_TOKEN)}}
    return {"data": [m("nvidia/nemotron-3-ultra-550b-a55b", 0.6, 3.0), m("qwen/qwen3-coder", 0.3, 1.0),
                     m("anthropic/claude-sonnet-5.5", sonnet_in, sonnet_out), m("other/x", 1, 1)]}


def test_a_model_dearer_than_its_rate_is_flagged():
    seen = credits.prices_of(models()["data"])
    assert set(seen) == {"nemotron", "qwen3-coder", "sonnet"} and seen["sonnet"]["in"] == 2.0
    d = {x["key"]: x for x in credits.drift(seen, credits.RATES)}
    assert d["nemotron"]["costs"] == 1.0 and not d["nemotron"]["flag"]
    assert d["sonnet"]["costs"] == 3.33 and d["sonnet"]["flag"]                # 3.33 against 4: more than 15% apart
    assert not {x["key"]: x for x in credits.drift(credits.prices_of(models(2.0, 12.0)["data"]),
                                                   credits.RATES)}["sonnet"]["flag"]   # 3.9 against 4: close
    dearer = {x["key"]: x for x in credits.drift(credits.prices_of(models(4.0, 20.0)["data"]), credits.RATES)}
    assert dearer["sonnet"]["costs"] == 6.67 and dearer["sonnet"]["flag"] and dearer["sonnet"]["off"] > 0.5


def test_the_platform_checks_daily_and_may_follow(tmp_path):
    calls = []

    def answer(r: httpx.Request) -> httpx.Response:
        calls.append(str(r.url))
        return httpx.Response(200, json=models(4.0, 20.0))
    p = plat.Platform(DOMAIN, str(tmp_path / "platform"), KEY, google=FakeGoogle(), files_root=tmp_path / "files",
                      gateway_keys={"openrouter": "sk-or-x"}, gateway_transport=httpx.MockTransport(answer),
                      billing_env={"AGENTCOLLAB_GATEWAY_CREDITS_AUTO": "1"})
    assert p.gateway.credit_usd == credits.CREDIT_USD                           # until the prices are read
    found = asyncio.run(p.check_prices())
    assert any(d["key"] == "sonnet" and d["flag"] for d in found)
    # what a credit costs follows the yardstick: Nemotron at $0.60 in and $3.00 out is $1.08 a million credits
    assert abs(p.gateway.credit_usd - 1.08e-6) < 1e-12
    assert p.gateway.rates["sonnet"] == 6.67                                    # followed, as asked
    asyncio.run(p.check_prices())
    assert len([c for c in calls if c.endswith("/models")]) == 1                # once a day
