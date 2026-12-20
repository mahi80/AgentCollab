"""The platform's model gateway: a workspace's token in, the platform's key out, every call counted."""
import json
import uuid

import httpx
import pytest
from fastapi.testclient import TestClient

from agentcollab import platform as plat
from agentcollab.gateway import scan
from tests.conftest import PG_URL
from tests.test_platform import DOMAIN, KEY, FakeGoogle, at

KEYS = {"anthropic": "sk-ant-PLATFORM", "openai": "sk-PLATFORM", "openrouter": "sk-or-PLATFORM"}


def upstream(seen):
    def answer(request: httpx.Request):
        seen.append(request)
        body = json.loads(request.content or b"{}")
        if request.url.host == "api.anthropic.com" and body.get("stream"):
            events = [{"type": "message_start", "message": {"model": body["model"], "usage": {
                "input_tokens": 120, "cache_read_input_tokens": 30, "output_tokens": 1}}},
                {"type": "content_block_delta", "delta": {"text": "hi"}},
                {"type": "message_delta", "usage": {"output_tokens": 45}}]
            text = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)
            return httpx.Response(200, text=text, headers={"content-type": "text/event-stream"})
        if request.url.host == "openrouter.ai" and "deep-research" in str(body.get("model")):
            # a deep research: few tokens in its answer, and a cost (its searches, its reasoning) far past them
            text = (": OPENROUTER PROCESSING\n\n"
                    'data: {"choices":[{"delta":{"content":"found"}}]}\n\n'
                    'data: {"choices":[],"usage":{"prompt_tokens":300,"completion_tokens":900,"cost":0.42}}\n\n'
                    "data: [DONE]\n\n")
            return httpx.Response(200, text=text, headers={"content-type": "text/event-stream"})
        if request.url.host == "openrouter.ai" and body.get("stream"):
            assert body["stream_options"]["include_usage"] is True
            text = ('data: {"model":"qwen","choices":[{"delta":{"content":"x"}}]}\n\n'
                    'data: {"model":"qwen","choices":[],"usage":{"prompt_tokens":10,"completion_tokens":5}}\n\n'
                    "data: [DONE]\n\n")
            return httpx.Response(200, text=text, headers={"content-type": "text/event-stream"})
        return httpx.Response(200, json={"model": body.get("model"), "choices": [{"message": {"content": "ok"}}],
                                         "usage": {"prompt_tokens": 7, "completion_tokens": 3}})
    return httpx.MockTransport(answer)


@pytest.fixture
def gw(tmp_path):
    seen = []
    slug = f"gw-{uuid.uuid4().hex[:8]}"
    p = plat.Platform(DOMAIN, PG_URL or str(tmp_path / "platform"), KEY, google=FakeGoogle(),
                      files_root=tmp_path / "files", hub_options={"reap_interval": 3600}, gateway_keys=KEYS,
                      swarm_model="qwen/qwen3", gateway_transport=upstream(seen))
    t = p.create(slug, "Acme", "mahi@example.com")
    with TestClient(p) as c:
        admin = {"X-Agent-Token": p.admin_token(t["slug"])}
        token = c.post(f"{at(slug)}/api/agents", headers=admin, json={"name": "claude-1"}).json()["token"]
        yield p, c, token, seen, slug
    if PG_URL:
        import psycopg
        with psycopg.connect(PG_URL, autocommit=True) as conn:
            conn.execute(f'drop schema if exists "t_{slug.replace("-", "_")}" cascade')
            conn.execute("delete from platform.tenants where slug=%s", (slug,))
            conn.execute("delete from platform.usage where slug=%s", (slug,))


def test_the_platforms_key_goes_out_and_the_workspaces_token_does_not(gw):
    p, c, token, seen, slug = gw
    r = c.post(f"{at(slug)}/llm/openai/v1/chat/completions", headers={"Authorization": f"Bearer {token}"},
               json={"model": "gpt-5", "messages": []})
    assert r.status_code == 200 and r.json()["choices"][0]["message"]["content"] == "ok"
    out = seen[-1]
    assert str(out.url) == "https://api.openai.com/v1/chat/completions"
    assert out.headers["authorization"] == "Bearer sk-PLATFORM" and token not in str(out.headers)
    assert "cookie" not in out.headers
    used = p.gateway.used(slug)
    assert (used["requests"], used["input_tokens"], used["output_tokens"]) == (1, 7, 3)
    row = p.gateway.db.query("select * from usage where slug=?", (slug,))[0]
    assert (row["agent"], row["model"], row["provider"]) == ("claude-1", "gpt-5", "openai")


def test_streams_pass_through_and_are_counted(gw):
    p, c, token, seen, slug = gw
    r = c.post(f"{at(slug)}/llm/anthropic/v1/messages", headers={"x-api-key": token},
               json={"model": "claude-sonnet", "stream": True, "messages": []})
    assert r.status_code == 200 and "message_delta" in r.text
    assert seen[-1].headers["x-api-key"] == "sk-ant-PLATFORM"
    r = c.post(f"{at(slug)}/llm/openrouter/v1/chat/completions", headers={"Authorization": f"Bearer {token}"},
               json={"model": "qwen", "stream": True, "messages": []})
    assert r.status_code == 200 and "[DONE]" in r.text
    assert str(seen[-1].url) == "https://openrouter.ai/api/v1/chat/completions"
    models = {(m["provider"], m["model"]): m for m in p.gateway.used(slug)["models"]}
    assert models[("anthropic", "claude-sonnet")]["input_tokens"] == 150
    assert models[("anthropic", "claude-sonnet")]["output_tokens"] == 45
    assert (models[("openrouter", "qwen")]["input_tokens"], models[("openrouter", "qwen")]["output_tokens"]) == (10, 5)


def test_strangers_unknown_providers_missing_keys_and_the_budget(gw, monkeypatch):
    p, c, token, seen, slug = gw
    url = f"{at(slug)}/llm/openai/v1/chat/completions"
    assert c.post(url, json={"model": "nemotron"}).status_code == 401
    assert c.post(url, headers={"Authorization": "Bearer sk-someone-elses"}, json={}).status_code == 401
    assert c.post(f"{at(slug)}/llm/mistral/v1/x", headers={"x-api-key": token}).status_code == 404
    p.gateway.keys.pop("openai")
    assert c.post(url, headers={"x-api-key": token}, json={}).status_code == 503
    p.gateway.keys["openai"] = KEYS["openai"]
    monkeypatch.setitem(plat.PLANS["free"], "window", 15)
    assert c.post(url, headers={"x-api-key": token}, json={"model": "nemotron"}).status_code == 200     # 10 tokens
    assert c.post(url, headers={"x-api-key": token}, json={"model": "nemotron"}).status_code == 200     # 20: now over
    r = c.post(url, headers={"x-api-key": token}, json={"model": "nemotron"})
    assert r.status_code == 429 and "five-hour model allowance" in r.text and "frees up in about 4 h" in r.text
    assert len(seen) == 2
    used = c.get(f"{at(slug)}/llm/usage", headers={"x-api-key": token}).json()
    assert used["tokens"] == 20 and used["limits"]["five_hours"] == 20 and used["limits"]["over"] == ["five"]
    assert used["providers"] == ["anthropic", "openai", "openrouter"]
    # what was used more than five hours ago no longer counts
    p.gateway.db.execute("update spend set at=at-?", (5 * 3600 + 1,))
    assert c.post(url, headers={"x-api-key": token}, json={"model": "nemotron"}).status_code == 200
    monkeypatch.setitem(plat.PLANS["free"], "week", 25)
    r = c.post(url, headers={"x-api-key": token}, json={"model": "nemotron"})
    assert r.status_code == 429 and "this week's" in r.text
    assert c.get(f"{at(slug)}/llm/usage").status_code == 401


def test_a_workspaces_simulation_uses_the_gateway_with_its_own_token(gw):
    p, c, token, seen, slug = gw
    env = p.hubs[slug][0].state.env
    assert env["AGENTCOLLAB_SWARM_URL"] == f"https://{slug}.{DOMAIN}/llm/openrouter/v1"
    assert env["AGENTCOLLAB_SWARM_KEY"] == p.admin_token(slug) and "sk-or" not in json.dumps(dict(env))


def test_a_deep_research_model_is_for_plans_other_than_free(gw):
    """One deep research costs more than the free plan's whole week: there "Deep" stays the wider search."""
    from agentcollab import research, swarm
    p, c, token, seen, slug = gw
    t = p.tenant(slug)

    def deep(plan):
        env = p.settings({**t, "plan": plan})
        return env.get("AGENTCOLLAB_DEEP_MODEL"), research.hub_config(swarm.config(env), env)["deep"]
    assert t["plan"] == "free" and p.hubs[slug][0].state.env["AGENTCOLLAB_DEEP_MODEL"] == "off"
    assert deep("free") == ("off", "")
    assert deep("pro") == (None, research.DEEP_MODEL) == deep("team") == deep("internal")
    p.deep_model = "openai/o4-mini-deep-research"              # AGENTCOLLAB_GATEWAY_DEEP_MODEL
    assert deep("internal") == ("openai/o4-mini-deep-research",) * 2 and deep("free") == ("off", "")
    p.deep_model = "off"
    assert deep("internal") == ("off", "")


def test_usage_is_found_wherever_a_provider_puts_it():
    seen = {"in": 0, "out": 0, "model": ""}
    scan({"type": "response.completed", "response": {"model": "o4", "usage": {"input_tokens": 9,
                                                                               "output_tokens": 4}}}, seen)
    assert seen == {"in": 9, "out": 4, "model": "o4"}


def test_a_worker_can_use_the_platforms_models_with_its_own_token(agent, monkeypatch):
    from agentcollab.worker import Worker
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-the-laptops-own")
    monkeypatch.delenv("ANTHROPIC_BASE_URL", raising=False)
    a = agent("builder", "claude-code")
    w = Worker(client=a, name="builder", command=["true"], platform_models=True)
    env = w._env()
    assert env["ANTHROPIC_BASE_URL"] == a.url.rstrip("/") + "/llm/anthropic"
    assert env["ANTHROPIC_AUTH_TOKEN"] == a.token and env["ANTHROPIC_API_KEY"] == ""
    assert env["OPENAI_BASE_URL"].endswith("/llm/openai/v1") and env["OPENAI_API_KEY"] == a.token
    assert "ANTHROPIC_BASE_URL" not in Worker(client=a, name="builder", command=["true"])._env()


def test_hermes_on_the_platform_gets_a_home_set_to_the_gateway(agent, monkeypatch, tmp_path):
    """Hermes reads its model from its own config: the worker gives it one, the person's ~/.hermes untouched."""
    import json
    import tempfile

    from agentcollab.worker import HERMES_MODEL, Worker
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    a = agent("writer", "hermes")
    env = Worker(client=a, name="writer", command=["hermes"], platform_models=True)._env()
    home = env["HERMES_HOME"]
    assert home.startswith(str(tmp_path))
    def model() -> dict:      # the file is YAML whose values are JSON strings
        lines = open(home + "/config.yaml", encoding="utf-8").read().split("model:\n", 1)[1].splitlines()
        return {k.strip(): (json.loads(v) if v.strip().startswith('"') else v.strip())
                for k, v in (ln.split(":", 1) for ln in lines if ln.strip())}
    cfg = model()
    assert cfg == {"default": HERMES_MODEL, "provider": "custom",
                   "base_url": a.url.rstrip("/") + "/llm/openrouter/v1", "api_key": a.token}
    import os
    import stat
    if os.name != "nt":                      # Windows keeps no Unix permission bits
        assert stat.S_IMODE(os.stat(home + "/config.yaml").st_mode) == 0o600
    monkeypatch.setenv("AGENTCOLLAB_HERMES_MODEL", "z-ai/glm-5.1")
    Worker(client=a, name="writer", command=["hermes"], platform_models=True)._env()
    assert model()["default"] == "z-ai/glm-5.1"
    assert "HERMES_HOME" not in Worker(client=a, name="writer", command=["hermes"])._env()          # its own setup
    assert "HERMES_HOME" not in Worker(client=a, name="w2", command=["claude"], platform_models=True)._env()


def test_the_platforms_own_open_model_server_is_a_provider_and_comes_first(tmp_path):
    seen: list = []
    slug = f"op-{uuid.uuid4().hex[:8]}"
    p = plat.Platform(DOMAIN, PG_URL or str(tmp_path / "platform"), KEY, google=FakeGoogle(),
                      files_root=tmp_path / "files", hub_options={"reap_interval": 3600}, gateway_keys=KEYS,
                      research_model="nemotron-3-super", gateway_transport=upstream(seen),
                      gateway_bases={"open": "https://models.example.com/"},
                      searxng="https://search:pw@models.example.com")
    t = p.create(slug, "Acme", "mahi@example.com")
    try:
        with TestClient(p) as c:
            admin = {"X-Agent-Token": p.admin_token(t["slug"])}
            token = c.post(f"{at(slug)}/api/agents", headers=admin, json={"name": "hermes-1"}).json()["token"]
            r = c.post(f"{at(slug)}/llm/open/v1/chat/completions", headers={"Authorization": f"Bearer {token}"},
                       json={"model": "nemotron-3-super", "messages": [], "stream": False})
            assert r.status_code == 200
            assert str(seen[-1].url) == "https://models.example.com/v1/chat/completions"
            assert seen[-1].headers["authorization"] == "Bearer none"        # this server asked for no key
            assert p.gateway.used(slug)["requests"] == 1
            env = p.hubs[slug][0].state.env
            assert env["AGENTCOLLAB_SWARM_URL"] == f"https://{slug}.{DOMAIN}/llm/open/v1"
            assert env["AGENTCOLLAB_RESEARCH_MODEL"] == "nemotron-3-super"
            assert env["AGENTCOLLAB_DEEP_MODEL"] == "off"                    # deep research is OpenRouter's only
            assert env["AGENTCOLLAB_SEARXNG_URL"] == "https://search:pw@models.example.com"
    finally:
        if PG_URL:
            import psycopg
            with psycopg.connect(PG_URL, autocommit=True) as conn:
                conn.execute(f'drop schema if exists "t_{slug.replace("-", "_")}" cascade')
                conn.execute("delete from platform.tenants where slug=%s", (slug,))
                conn.execute("delete from platform.usage where slug=%s", (slug,))


def test_without_an_open_server_there_is_no_open_provider(tmp_path):
    from agentcollab.db import connect
    from agentcollab.gateway import Gateway
    g = Gateway(connect(str(tmp_path / "g.db")), {"open": "k"})
    assert "open" not in g.keys


def test_what_is_left_at_openrouter_is_read(tmp_path):
    import asyncio

    from agentcollab.db import connect
    from agentcollab.gateway import Gateway

    def answer(r: httpx.Request) -> httpx.Response:
        assert r.headers["authorization"] == "Bearer sk-or-x"
        if r.url.path == "/api/v1/credits":
            return httpx.Response(200, json={"data": {"total_credits": 10, "total_usage": 7.25}})
        return httpx.Response(200, json={"data": {"usage": 7.25, "limit": 20, "limit_remaining": 12.75}})
    g = Gateway(connect(str(tmp_path / "g.db")), {"openrouter": "sk-or-x"}, httpx.MockTransport(answer))
    assert asyncio.run(g.funds()) == {"balance": 2.75, "key_left": 12.75, "used": 7.25}
    assert asyncio.run(Gateway(connect(str(tmp_path / "h.db")), {}).funds()) == {}


def test_a_paid_plan_carries_on_as_extra_usage(gw, monkeypatch):
    p, c, token, seen, slug = gw
    url = f"{at(slug)}/llm/openai/v1/chat/completions"
    monkeypatch.setitem(plat.PLANS["free"], "window", 5)
    monkeypatch.setattr(p, "limits", lambda s, plan: {"window": 5, "week": None, "extra": True})
    for _ in range(3):
        assert c.post(url, headers={"x-api-key": token}, json={"model": "nemotron"}).status_code == 200
    assert p.gateway.extra_used(slug) == 20            # the first call was inside the allowance; the next two extra


def test_a_stronger_model_spends_more_of_the_allowance(gw):
    p, c, token, seen, slug = gw
    url = f"{at(slug)}/llm/openai/v1/chat/completions"
    c.post(url, headers={"x-api-key": token}, json={"model": "claude-sonnet-5-5"})           # 10 tokens, 4 a token
    c.post(url, headers={"x-api-key": token}, json={"model": "qwen/qwen3-coder"})            # 10 tokens, 0.4
    assert p.gateway.window(slug, 3600) == 40 + 4
    assert p.gateway.used(slug)["tokens"] == 20                                             # tokens kept as tokens


def test_a_deep_research_counts_at_what_it_cost_not_at_its_tokens(gw):
    from agentcollab import credits
    from agentcollab.gateway import counted
    p, c, token, seen, slug = gw
    r = c.post(f"{at(slug)}/llm/openrouter/v1/chat/completions", headers={"Authorization": f"Bearer {token}"},
               json={"model": "perplexity/sonar-deep-research", "stream": True, "messages": []})
    assert r.status_code == 200 and "OPENROUTER PROCESSING" in r.text          # the stream passes as it comes
    assert credits.CREDIT_USD == pytest.approx(0.84e-6)                        # a Nemotron token: $0.50 in, $2.20 out
    assert p.gateway.window(slug, 3600) == 500_000                             # $0.42 at that, not 1,200 tokens × 4
    assert p.gateway.used(slug)["tokens"] == 1200                              # tokens kept as tokens
    p.gateway.credit_usd = 2 * credits.CREDIT_USD                              # the yardstick's price doubled
    p.gateway.record(slug, "openrouter", "openai/o4-mini-deep-research", "a", {"in": 10, "out": 10, "cost": 0.42})
    assert p.gateway.window(slug, 3600) == 500_000 + 250_000
    # with no cost reported it counts by its tokens, at a rate that does not flatter it
    p.gateway.record(slug, "openrouter", "perplexity/sonar-deep-research", "a", {"in": 500, "out": 500})
    assert p.gateway.window(slug, 3600) == 750_000 + 4000
    # and any other model counts by its tokens whatever its call cost: its rate is its price
    got = {"in": 0, "out": 0}
    counted({"prompt_tokens": 10, "completion_tokens": 5, "cost": 0.5}, got)
    counted({"prompt_tokens": 10, "completion_tokens": 5, "cost": True}, got)
    assert got == {"in": 10, "out": 5, "cost": 0.5}
    p.gateway.record(slug, "openrouter", "qwen/qwen3-coder", "a", got)
    assert p.gateway.window(slug, 3600) == 754_000 + 6
    assert credits.of_cost(0) == 0 and credits.of_cost(1e-9) == 1 and not credits.by_cost("claude-sonnet-5-5")


def test_qwen_code_on_the_platform_uses_qwen3_coder_through_the_gateway(agent, monkeypatch):
    from agentcollab.worker import QWEN_MODEL, Worker
    a = agent("coder", "qwen-code")
    env = Worker(client=a, name="coder", command=["qwen"], platform_models=True)._env()
    assert env["OPENAI_BASE_URL"] == a.url.rstrip("/") + "/llm/openrouter/v1" and env["OPENAI_MODEL"] == QWEN_MODEL
    monkeypatch.setenv("AGENTCOLLAB_QWEN_MODEL", "qwen/qwen3-coder-30b-a3b-instruct")
    again = Worker(client=a, name="coder", command=["qwen"], platform_models=True)._env()
    assert again["OPENAI_MODEL"].endswith("30b-a3b-instruct")


def test_the_hubs_own_calls_are_counted_under_the_coach_and_hub(gw):
    p, c, _, _, slug = gw
    r = c.post(f"{at(slug)}/llm/openai/v1/chat/completions", headers={"X-Agent-Token": p.admin_token(slug)},
               json={"model": "gpt-5", "messages": []})
    assert r.status_code == 200
    assert [a["name"] for a in p.gateway.spend_by(slug, "agent", 0)] == ["Coach and hub"]


def test_only_model_calls_go_out_with_the_platforms_key(gw):
    p, c, token, seen, slug = gw
    auth = {"Authorization": f"Bearer {token}"}
    before = len(seen)
    for method, path in (("GET", "/llm/openai/v1/organization/projects"), ("DELETE", "/llm/openai/v1/files/file-abc"),
                         ("POST", "/llm/openai/v1/fine_tuning/jobs"), ("GET", "/llm/openrouter/v1/keys"),
                         ("POST", "/llm/anthropic/v1/organizations/x/api_keys"),
                         ("POST", "/llm/openai/v1/chat/completions/../../files")):
        r = c.request(method, f"{at(slug)}{path}", headers=auth, json={})
        assert r.status_code == 404, (method, path, r.status_code)
    r = c.delete(f"{at(slug)}/llm/openai/v1/chat/completions", headers=auth)
    assert r.status_code == 405
    r = c.get(f"{at(slug)}/llm/anthropic/v1/messages", headers={"x-api-key": token})
    assert r.status_code == 405
    assert len(seen) == before                                     # none of them reached the provider
    for method, path in (("POST", "/llm/openai/v1/responses"), ("POST", "/llm/openai/v1/embeddings"),
                         ("GET", "/llm/openrouter/v1/models"), ("POST", "/llm/anthropic/v1/messages/count_tokens")):
        assert c.request(method, f"{at(slug)}{path}", headers=auth, json={"model": "m"}).status_code == 200
    assert len(seen) == before + 4
    big = c.post(f"{at(slug)}/llm/openai/v1/chat/completions", headers=auth, content=b"x" * (33 * 1024 * 1024))
    assert big.status_code == 413


def test_claude_goes_through_openrouter_when_the_platform_has_no_anthropic_key(gw):
    p, c, token, seen, slug = gw
    p.gateway.keys.pop("anthropic")
    r = c.post(f"{at(slug)}/llm/anthropic/v1/messages", headers={"x-api-key": token},
               json={"model": "claude-sonnet-5-5", "max_tokens": 10, "messages": []})
    assert r.status_code == 200
    out = seen[-1]
    assert str(out.url) == "https://openrouter.ai/api/v1/messages"
    assert out.headers["authorization"] == f"Bearer {KEYS['openrouter']}" and "x-api-key" not in out.headers
    assert json.loads(out.content)["model"] == "anthropic/claude-sonnet-5.5"
    models = {r["model"] for r in p.gateway.db.query("select model from usage where slug=?", (slug,))}
    assert "claude-sonnet-5-5" in models                  # counted at Claude's own rate
    used = c.get(f"{at(slug)}/llm/usage", headers={"x-api-key": token}).json()
    assert "anthropic" in used["providers"]


def test_the_hubs_own_deep_research_goes_through_the_gateway_and_counts_at_its_cost(tmp_path):
    """The whole way, as on the platform: the workspace's hub asks its own gateway for the deep research (a stream,
    with the comments that keep it open), the gateway sends it on with the platform's key, and the workspace is
    charged what the call cost. The deck is then written on the hub's usual model."""
    import time

    from agentcollab import credits, research
    from tests.test_research import FOUND, WRITTEN, sse
    seen: list = []
    slug = f"dr-{uuid.uuid4().hex[:8]}"

    def openrouter(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content or b"{}")
        seen.append((request, body))
        if body.get("model") == research.DEEP_MODEL:
            return sse(*FOUND)
        return httpx.Response(200, json={"model": body.get("model"), "choices": [{"message": {"content": WRITTEN}}],
                                         "usage": {"prompt_tokens": 1000, "completion_tokens": 200}})
    p = plat.Platform(DOMAIN, PG_URL or str(tmp_path / "platform"), KEY, google=FakeGoogle(),
                      files_root=tmp_path / "files", hub_options={"reap_interval": 3600}, gateway_keys=KEYS,
                      research_model="big", gateway_transport=httpx.MockTransport(openrouter))
    t = p.create(slug, "Zenova", "mahi@example.com")
    p.set_plan(slug, "internal")                 # a deep research is for plans other than free
    ask = "Which Indian cities should our client's GLP-1 clinics open in first, and what would make that wrong?"
    try:
        with TestClient(p) as c:
            admin = {"X-Agent-Token": p.admin_token(t["slug"])}
            c.post(f"{at(slug)}/api/workspaces", headers=admin, json={"name": "zenova", "repo": "local/zenova"})

            class ToThePlatform(httpx.BaseTransport):
                """The hub's own calls to its gateway address, which live go out and come back in by the door."""
                def handle_request(self, request: httpx.Request) -> httpx.Response:
                    r = c.request(request.method, str(request.url), content=request.read(), headers={
                        k: v for k, v in request.headers.items() if k.lower() not in ("host", "content-length")})
                    return httpx.Response(r.status_code, content=r.content,
                                          headers={"content-type": r.headers.get("content-type", "")})
            p.hubs[slug][0].state.http_transport = ToThePlatform()
            made = c.post(f"{at(slug)}/api/workspaces/zenova/consult", headers=admin, json={
                "question": ask, "answers": {"advice": {"depth": "Deep: about 20 sources or more"}}}).json()
            for _ in range(200):
                done = c.get(f"{at(slug)}/api/tasks/{made['id']}", headers=admin).json()
                if done["status"] in ("done", "open", "blocked"):
                    break
                time.sleep(0.05)
            assert done["status"] == "done" and "Researched in depth" in done["result"], done["progress"]
            deep, wrote, read = seen[0], seen[1], seen[2]
            writer = credits.MODES[credits.CONSULT_MODE]["open"]     # what goes to a client is written on Accurate
            assert [b.get("model") for _, b in seen] == [research.DEEP_MODEL, writer, writer]   # then its reader
            assert str(deep[0].url) == "https://openrouter.ai/api/v1/chat/completions" and deep[1]["stream"] is True
            assert deep[0].headers["authorization"] == "Bearer sk-or-PLATFORM"
            assert p.admin_token(slug) not in str(deep[0].headers) + str(wrote[0].headers)
            assert "grew 30% in 2026 [1]" in wrote[1]["messages"][-1]["content"]         # the findings came through
            assert read[1]["messages"][0]["content"] == research.READER       # the platform has its answers read
            by = {m["name"]: m["credits"] for m in p.gateway.spend_by(slug, "model", 0)}
            assert by == {research.DEEP_MODEL: round(0.42 / credits.CREDIT_USD), writer: 2 * credits.of(1200, writer)}
            assert [a["name"] for a in p.gateway.spend_by(slug, "agent", 0)] == ["Coach and hub"]
    finally:
        if PG_URL:
            import psycopg
            with psycopg.connect(PG_URL, autocommit=True) as conn:
                conn.execute(f'drop schema if exists "t_{slug.replace("-", "_")}" cascade')
                conn.execute("delete from platform.tenants where slug=%s", (slug,))
                conn.execute("delete from platform.usage where slug=%s", (slug,))


def test_a_run_a_cli_did_not_count_is_counted_from_its_calls_through_the_gateway(gw):
    """#278: Hermes wrote 195 lines and ran tests, and its run showed 3.6k tokens: Hermes does not say what a run
    used, and the worker guessed it from the length of its prompt and answer. The gateway saw every call."""
    p, c, token, seen, slug = gw
    agent, h = {"Authorization": f"Bearer {token}"}, {"X-Agent-Token": token}
    st = p.hubs[slug][0].state.store
    st.create_workspace("shop", "acme/shop")
    tid = st.create_task("shop", "Trend", "", "mahi", workspace="shop")["id"]
    for _ in range(3):              # three model calls during the run: 3 × (10 in, 5 out) through OpenRouter
        c.post(f"{at(slug)}/llm/openrouter/v1/chat/completions", headers=agent,
               json={"model": "qwen", "stream": True, "messages": []})
    r = c.post(f"{at(slug)}/api/tasks/{tid}/runs", headers=h,
               json={"tokens_in": 900, "tokens_out": 40, "seconds": 30, "estimated": True})
    assert r.status_code == 200, r.text
    run = st.last_runs(tid, 1)[0]
    assert (run["tokens_in"], run["tokens_out"], run["estimated"]) == (30, 15, 0)
    assert p.gateway.used_by(slug, "claude-1", 0) == {"calls": 3, "in": 30, "out": 15, "cost": 0.0}
    assert p.gateway.used_by(slug, "nobody", 0) is None
    # a run the CLI counted itself (Claude Code) is kept as it said
    c.post(f"{at(slug)}/api/tasks/{tid}/runs", headers=h,
           json={"tokens_in": 500, "tokens_out": 70, "seconds": 30, "estimated": False})
    run = st.last_runs(tid, 1)[0]
    assert (run["tokens_in"], run["tokens_out"], run["estimated"]) == (500, 70, 0)
