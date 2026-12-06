"""The rehearsal by a swarm: every person its own call to a cheap model, four rounds, counted in code."""
import json
import sys

import httpx

from agentcollab import consult, swarm
from agentcollab.worker import Worker

CAST = [{"name": f"Trader {i}", "segment": "tier-2 trader", "who": "runs a shop", "wants": "less paperwork",
         "uses_today": "a notebook", "says_no_if": "it needs an accountant"} for i in range(5)] + [
        {"name": "Asha, accountant", "segment": "metro accountant", "who": "keeps 40 books", "wants": "one tool",
         "uses_today": "Tally", "says_no_if": "it cannot export"},
        {"name": "Rival PM", "segment": "competitor", "who": "runs the incumbent", "wants": "to keep its share",
         "uses_today": "its own product", "says_no_if": "never"}]
SETUP = ("Sure.\n=== WORLD ===\nAn invoicing app at 999 a month.\nSold through accountants.\n=== PEOPLE ===\n"
         + json.dumps(CAST))


def model(calls):
    def answer(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        system, user = body["messages"][0]["content"], body["messages"][1]["content"]
        calls.append((request.headers.get("authorization"), body["model"], system, user))
        does = "respond" if "Rival" in system else ("buy" if "Round 4" in user or "You are Asha" in system else "wait")
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok " + json.dumps(
            {"does": does, "says": "I will " + does + " | now"})}}]})
    return httpx.MockTransport(answer)


def test_no_model_set_means_no_swarm():
    assert swarm.config({}) is None and swarm.config({"AGENTCOLLAB_SWARM_URL": "http://x/v1"}) is None
    assert swarm.config({"AGENTCOLLAB_SWARM_URL": "ftp://x", "AGENTCOLLAB_SWARM_MODEL": "m"}) is None
    assert swarm.config({"AGENTCOLLAB_SWARM_URL": "http://x/v1/", "AGENTCOLLAB_SWARM_MODEL": "m"}) == {
        "url": "http://x/v1", "model": "m", "key": ""}
    assert swarm.setup("no form at all") == ("", [])
    assert swarm.setup("=== WORLD ===\nw\n=== PEOPLE ===\n[oops") == ("w", [])


def test_every_person_is_its_own_call_and_hears_the_others():
    world, cast = swarm.setup(SETUP)
    assert world.startswith("An invoicing app") and len(cast) == 7
    calls, seen = [], []
    cfg = {"url": "http://model.test/v1", "model": "qwen-small", "key": "k"}
    rounds = swarm.run(cfg, world, cast, transport=model(calls), workers=3, each_round=seen.append)
    assert len(rounds) == 4 and all(len(r) == 7 for r in rounds) and seen == [0, 1, 2, 3]
    assert len(calls) == 28 and {c[0] for c in calls} == {"Bearer k"} and {c[1] for c in calls} == {"qwen-small"}
    first = [c for c in calls if "Round 1" in c[3]]
    later = [c for c in calls if "Round 2" in c[3]]
    assert all("What you heard from others" not in c[3] for c in first)
    assert all("What you heard from others" in c[3] and "What you did and said so far" in c[3] for c in later)
    assert all("You are Trader" in c[2] or "You are Asha" in c[2] or "You are Rival PM" in c[2] for c in calls)
    counts = swarm.count(rounds)
    assert counts[0] == {"tier-2 trader": {"buy": 0, "wait": 5, "refuse": 0},
                         "metro accountant": {"buy": 1, "wait": 0, "refuse": 0}}
    assert counts[3]["tier-2 trader"] == {"buy": 5, "wait": 0, "refuse": 0} and "competitor" not in counts[3]
    doc = swarm.report("tier-2 or metros first?", world, cast, rounds, cfg)
    assert doc.startswith("# Simulation: tier-2 or metros first?") and "7 separate agents on `qwen-small`" in doc
    assert "not market data" in doc and "## Round 4: A year in" in doc and "I will buy / now" in doc
    assert "| 4. A year in | tier-2 trader | 5 | 0 | 0 |" in doc


def test_a_model_that_fails_or_rambles_does_not_stop_the_round():
    world, cast = swarm.setup(SETUP)
    down = httpx.MockTransport(lambda request: httpx.Response(500, text="down"))
    rounds = swarm.run({"url": "http://m/v1", "model": "m", "key": ""}, world, cast[:3] + cast[-1:], transport=down)
    assert [x["does"] for x in rounds[0]] == ["wait", "wait", "wait", "respond"]
    assert rounds[0][0]["says"] == "(said nothing)"


def test_the_worker_runs_the_swarm_when_its_laptop_has_a_model(admin, agent, hub, tmp_path, monkeypatch):
    """With AGENTCOLLAB_SWARM_URL and _MODEL set: the CLI sets up the world and the people, the swarm plays the
    rounds, and the answer is written from the swarm's document. Without them: one agent plays every part."""
    admin.create_workspace("shop", "mahi80/shop")
    fde = agent("shop-architect", "claude-code", ["plan", "orchestrate"], workspaces=["shop"])
    setup_file = tmp_path / "setup.txt"
    setup_file.write_text(SETUP.replace("\\n", "\n"), encoding="utf-8")
    code = ("import sys; p = sys.argv[1];"
            "print(open(sys.argv[2], encoding='utf-8').read() if 'Set up a small simulated market' in p else"
            " ('# Sim by one\\n' + 'a ' * 150) if 'rehearse the launch' in p else"
            " ('# Answer\\n\\n## Recommendation\\nTier-2 first.\\n\\n'"
            " + ('swarm seen. ' if 'separate agents on' in p else 'one seen. ') * 40))")
    w = Worker(client=fde, command=[sys.executable, "-c", code, "{prompt}", str(setup_file)], workspace="shop",
               poll_wait=0, log=lambda *_: None)
    calls = []
    real = swarm.run
    monkeypatch.setattr(swarm, "run",
                        lambda cfg, world, cast, **kw: real(cfg, world, cast, transport=model(calls), **kw))
    monkeypatch.setenv("AGENTCOLLAB_SWARM_URL", "http://model.test/v1")
    monkeypatch.setenv("AGENTCOLLAB_SWARM_MODEL", "qwen-small")
    t = admin.ask_consult("shop", "An invoicing app for small traders: tier-2 cities or metros first?", True)
    w.handle_task(fde.claim(task_id=t["id"]))
    docs = {a["name"].split(" #")[0]: admin.artifact_text(a["id"])["text"] for a in admin.artifacts("shop")}
    assert len(calls) == 28 and "7 separate agents on `qwen-small`" in docs["Simulation"]
    assert "swarm seen." in docs["Consulting"] and consult.SIM_MARK in t["detail"]
    assert "simulation: 7 agents, round 1 of 4" in (admin.task(t["id"])["progress"] or "")

    monkeypatch.delenv("AGENTCOLLAB_SWARM_URL")
    t2 = admin.ask_consult("shop", "The same question again, with no model set on the laptop for a swarm?", True)
    w.handle_task(fde.claim(task_id=t2["id"]))
    later = {a["name"]: admin.artifact_text(a["id"])["text"] for a in admin.artifacts("shop")
             if f"#{t2['id']}" in a["name"]}
    assert len(calls) == 28 and sorted(v[:8] for v in later.values()) == ["# Answer", "# Sim by"]
