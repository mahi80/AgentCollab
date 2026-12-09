"""The usage page: credits by day, model and agent, and where the pace leads."""
import calendar
import time

from agentcollab import credits
from agentcollab.db import connect
from agentcollab.gateway import Gateway
from tests.test_billing import made  # noqa: F401  # pylint: disable=unused-import


def test_forecast_carries_the_last_week_over_a_week_and_the_month():
    now = calendar.timegm((2026, 12, 10, 12, 0, 0))
    days = [{"day": f"d{i}", "credits": 0} for i in range(7)] + [{"day": f"e{i}", "credits": 100_000} for i in range(7)]
    f = credits.forecast(days, 500_000, 1_000_000, now)
    assert f["pace"] == 100_000 and f["week"] == 700_000 and f["share"] == 1.4
    assert f["days_left"] == 21 and f["month"] == 1_000_000 + 21 * 100_000
    assert f["extra_month"] == round(200_000 * 22 / 7)
    calm = credits.forecast(days[:7], 500_000, 0, now)
    assert calm["extra_month"] == 0 and calm["week"] == 0
    assert credits.forecast(days, None, 0, now)["share"] is None


def test_spend_keeps_model_and_agent_and_old_tables_gain_them(tmp_path):
    db = connect(str(tmp_path / 'g.db'))
    db.execute("create table spend(id integer primary key, slug text not null, at real not null, "
               "tokens integer not null, extra integer not null default 0)")
    db.execute("insert into spend(slug, at, tokens) values('acme', ?, 5)", (time.time(),))
    g = Gateway(db, {})
    assert {"model", "agent"} <= set(db.columns("spend"))
    g.record("acme", "openrouter", "anthropic/claude-sonnet-5.5", "alice", {"in": 600, "out": 400})
    g.record("acme", "openrouter", "qwen/qwen3-coder", "bob", {"in": 1000, "out": 0})
    by_model = {m["name"]: m["credits"] for m in g.spend_by("acme", "model", 0)}
    assert by_model["anthropic/claude-sonnet-5.5"] == 4000 and by_model["qwen/qwen3-coder"] == 400
    assert by_model[""] == 5                                      # from before the columns
    assert [a["name"] for a in g.spend_by("acme", "agent", 0)][0] == "alice"
    days = g.daily("acme", 14)
    assert len(days) == 14 and days[-1]["credits"] == 4405 and sum(d["credits"] for d in days) == 4405


def test_the_owner_sees_usage_and_strangers_do_not(made):  # noqa: F811
    p, browser, _, sign_in = made
    p.gateway.record("acme", "openrouter", "nvidia/nemotron-3-ultra-550b-a55b", "builder", {"in": 9000, "out": 1000})
    page = browser.get("/usage/acme").text
    assert "10,000 credits so far this month" in page
    assert "nvidia/nemotron-3-ultra-550b-a55b" in page and "builder" in page
    assert "The last 14 days" in page and "/usage/acme" in browser.get("/spaces").text
    assert "/usage/acme" in browser.get("/billing/acme").text
    sign_in("stranger@example.com")
    r = browser.get("/usage/acme", follow_redirects=False)
    assert r.status_code == 303
