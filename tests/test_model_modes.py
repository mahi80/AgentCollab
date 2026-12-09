"""A project's model: fast, balanced or accurate, what each costs on the plan, and agents that follow it."""
from fastapi.testclient import TestClient

from agentcollab import credits
from agentcollab.hub import create_app
from agentcollab.worker import Worker
from tests.conftest import ADMIN

H = {"X-Agent-Token": ADMIN}
PRO = {"projects": 20, "agents": 40, "people": 15, "window": 500_000, "week": 2_000_000, "plan": "pro",
       "extra_rate": 62_500}


def test_a_mode_says_what_it_costs():
    q = credits.quote("accurate", 2_000_000, 62_500)
    open_, claude = q["models"]
    assert open_["model"] == "anthropic/claude-sonnet-5.5" and open_["credits"] == 4.0
    assert open_["week_tokens"] == 500_000 and open_["extra_per_m"] == 250_000       # ₹2,500 per 1M tokens
    assert claude["model"] == "claude-opus-5-5" and claude["credits"] == 8.0
    fast = credits.quote("fast", 2_000_000, 62_500)["models"][0]
    assert fast["model"] == "qwen/qwen3-coder" and fast["week_tokens"] == 5_000_000 and fast["extra_per_m"] == 25_000
    assert credits.quote("nope", None, None)["mode"] == "balanced"


def test_a_lead_chooses_and_the_hub_prices_it(database, tmp_path):
    app = create_app(database, ADMIN, "mahi", files_dir=str(tmp_path / "f"), reap_interval=3600, env={},
                     limits=PRO, hosted=True)
    with TestClient(app) as c:
        c.post("/api/workspaces", headers=H, json={"name": "shop", "repo": "acme/shop"})
        got = c.get("/api/workspaces/shop/model", headers=H).json()
        assert got["mode"] == "balanced" and got["plan"] == "pro" and [m["mode"] for m in got["modes"]] == \
            ["fast", "balanced", "accurate"]
        assert c.put("/api/workspaces/shop", headers=H, json={"model": "accurate"}).status_code == 200
        assert c.get("/api/workspaces/shop/model", headers=H).json()["mode"] == "accurate"
        assert c.put("/api/workspaces/shop", headers=H, json={"model": "turbo"}).status_code in (400, 422)
        it = c.post("/api/workspaces/shop/consult/intake", headers=H, json={"question": "Build a web app"}).json()
        assert it["model"]["label"] == "Accurate" and it["model"]["models"][0]["extra_per_m"] == 250_000


def test_agents_use_the_projects_mode(admin, agent):
    admin.create_workspace("shop", "mahi80/shop")
    admin.workspace_settings("shop", model="fast")
    a = agent("coder", "claude-code", workspaces=["shop"])
    claude = Worker(client=a, name="coder", command=["claude"], workspace="shop", platform_models=True)._env()
    assert claude["ANTHROPIC_MODEL"] == "claude-haiku-5-5"
    qwen = Worker(client=a, name="coder", command=["qwen"], workspace="shop", platform_models=True)._env()
    assert qwen["OPENAI_MODEL"] == "qwen/qwen3-coder"
    admin.workspace_settings("shop", model="accurate")
    qwen = Worker(client=a, name="coder", command=["qwen"], workspace="shop", platform_models=True)._env()
    assert qwen["OPENAI_MODEL"] == "anthropic/claude-sonnet-5.5"
    assert "ANTHROPIC_MODEL" not in Worker(client=a, name="coder", command=["claude"], workspace="shop")._env()
