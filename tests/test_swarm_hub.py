"""The hub plays a simulation's rounds on its own model, found with no settings when Ollama runs there."""
import json
import sys

import httpx

from agentcollab import swarm
from agentcollab.worker import Worker, fallback_env

from .test_swarm import CAST, SETUP, model


def tags(*names):
    return httpx.MockTransport(lambda r: httpx.Response(200, json={"models": [{"name": n} for n in names]})
                               if r.url.path == "/api/tags" else httpx.Response(404))


def test_a_local_ollama_is_found_with_no_settings():
    assert swarm.detect({}, transport=tags("qwen2.5:3b", "llama3")) == {
        "url": "http://localhost:11434/v1", "model": "qwen2.5:3b", "key": ""}
    named = swarm.detect({"AGENTCOLLAB_SWARM_MODEL": "llama3"}, transport=tags("qwen2.5:3b", "llama3"))
    assert named["model"] == "llama3"
    assert swarm.detect({"OLLAMA_HOST": "box:11434"}, transport=tags("m"))["url"] == "http://box:11434/v1"
    assert swarm.detect({}, transport=tags()) is None                        # running, with no model pulled
    assert swarm.detect({"AGENTCOLLAB_SWARM_URL": "off"}, transport=tags("m")) is None
    down = httpx.MockTransport(lambda r: (_ for _ in ()).throw(httpx.ConnectError("refused")))
    assert swarm.detect({}, transport=down) is None
    set_ = {"AGENTCOLLAB_SWARM_URL": "https://openrouter.ai/api/v1", "AGENTCOLLAB_SWARM_MODEL": "q"}
    assert swarm.detect(set_, transport=down)["url"] == "https://openrouter.ai/api/v1"


def test_the_fallback_uses_a_local_ollama_too(monkeypatch):
    monkeypatch.setattr(swarm, "detect", lambda env=None, transport=None: {"url": "http://localhost:11434/v1",
                                                                            "model": "qwen2.5:3b", "key": ""})
    assert fallback_env({"AGENTCOLLAB_FALLBACK": "qwen"})["OPENAI_MODEL"] == "qwen2.5:3b"
    assert fallback_env({}) == {}


def test_a_laptop_with_no_model_has_the_hub_play_the_rounds(admin, agent, hub, tmp_path, monkeypatch):
    calls = []
    real_run = swarm.run
    monkeypatch.setattr(swarm, "run", lambda cfg, world, cast, **kw: real_run(cfg, world, cast,
                                                                           transport=model(calls), **kw))
    state = {"hub": True}
    monkeypatch.setattr(swarm, "detect", lambda env=None, transport=None: (
        {"url": "http://hub-ollama/v1", "model": "qwen2.5:3b", "key": ""} if state["hub"] else None))
    admin.create_workspace("shop", "mahi80/shop")
    fde = agent("shop-architect", "claude-code", ["plan", "orchestrate"], workspaces=["shop"])
    assert fde.swarm() == {"ready": True, "model": "qwen2.5:3b"}
    setup_file = tmp_path / "setup.txt"
    setup_file.write_text(SETUP, encoding="utf-8")
    code = ("import sys; p = sys.argv[1];"
            "print(open(sys.argv[2], encoding='utf-8').read() if 'Set up a small simulated market' in p else"
            " ('# Answer\\n\\n## Recommendation\\nTier-2 first.\\n\\n' + ('hub swarm seen. ' if 'on `qwen2.5:3b`'"
            " in p else 'none. ') * 30))")
    w = Worker(client=fde, command=[sys.executable, "-c", code, "{prompt}", str(setup_file)], workspace="shop",
               poll_wait=0, log=lambda *_: None)
    t = admin.ask_consult("shop", "An invoicing app for small traders: tier-2 cities or metros first?", True)
    monkeypatch.setattr(swarm, "detect", lambda env=None, transport=None: None)       # the laptop: nothing here
    # the hub looked when fde asked above, and looks again only once a minute: it still has its model
    w.handle_task(fde.claim(task_id=t["id"]))
    docs = {a["name"].split(" #")[0]: admin.artifact_text(a["id"])["text"] for a in admin.artifacts("shop")}
    assert len(calls) == 28 and "on `qwen2.5:3b`" in docs["Simulation"] and "hub swarm seen." in docs["Consulting"]
    assert "simulation on the hub: 7 agents, round 4 of 4" in admin.task(t["id"])["progress"]
    other = agent("someone", "claude-code", ["code"], workspaces=["shop"])
    r = httpx.post(f"{hub}/api/tasks/{t['id']}/swarm", headers={"X-Agent-Token": other.token},
                   json={"world": "w", "people": json.loads(json.dumps(CAST))})
    assert r.status_code == 403
