"""An agent that answers and gets nowhere, agents that talk in circles, a pause that is a person's."""

import time
from types import SimpleNamespace

import pytest

from agentcollab import staffing, worker


def _held(admin, agent):
    admin.create_workspace("shop", "mahi80/shop")
    arch = agent("shop-architect", "claude-code", ["plan", "orchestrate"], workspaces=["shop"])
    be = agent("shop-backend", "claude-code", ["code"], workspaces=["shop"])
    t = admin.create_task("shop", "Add CSV export", requires=["code"])
    return arch, be, be.claim(task_id=t["id"])


def _matters(hub_app, now=None):
    return hub_app.state.staffing.not_moving("shop", now)


def test_a_task_held_with_nothing_changing_is_put_to_the_architect(admin, agent, hub_app):
    arch, be, t = _held(admin, agent)
    assert _matters(hub_app) == []                           # the clock starts when it is first seen held
    assert _matters(hub_app, time.time() + staffing.QUIET - 60) == []
    late = time.time() + staffing.QUIET + 60
    got = _matters(hub_app, late)
    assert [m["kind"] for m in got] == ["quiet"] and got[0]["tasks"] == [t["id"]] and got[0]["agent"] == "shop-backend"
    assert "it is not getting anywhere" in got[0]["text"]
    assert any(a["kind"] == "quiet" for a in arch.team("shop")["attention"]) is False    # not yet, by the real clock
    be.heartbeat(t["id"], diff="diff --git a/x.py b/x.py\n+++ b/x.py\n+x = 1\n")         # its files changed
    assert _matters(hub_app, time.time() + staffing.QUIET - 60) == []


def test_three_failed_runs_in_a_row_are_put_to_the_architect(admin, agent, hub_app):
    arch, be, t = _held(admin, agent)
    _matters(hub_app)
    for _ in range(2):
        be.record_run(t["id"], "work", 100, 50, 5, 1)
    assert _matters(hub_app) == []
    be.record_run(t["id"], "checks-fix", 100, 50, 5, 1)
    got = _matters(hub_app)
    assert [m["kind"] for m in got] == ["failing"]
    assert "the last 3 runs of shop-backend on it all failed" in got[0]["text"]
    assert [a["kind"] for a in arch.team("shop")["attention"] if a["kind"] == "failing"] == ["failing"]
    be.record_run(t["id"], "work", 100, 50, 5, 0)            # one that worked
    assert _matters(hub_app) == []


def test_a_new_holder_starts_with_a_clean_sheet(admin, agent, hub_app):
    arch, be, t = _held(admin, agent)
    _matters(hub_app)
    for _ in range(3):
        be.record_run(t["id"], "work", 100, 50, 5, 1)
    other = agent("shop-backend-2", "claude-code", ["code"], workspaces=["shop"])
    admin.reassign(t["id"], "shop-backend-2", "another pair of eyes")
    other.claim(task_id=t["id"])
    assert _matters(hub_app, time.time() + 5) == []


def test_an_agent_does_not_lift_a_persons_pause(admin, agent):
    arch, be, t = _held(admin, agent)
    admin.pause(t["id"], "hold it until legal has looked")
    with pytest.raises(Exception, match="mahi paused this task"):
        arch.resume_task(t["id"], "go on")
    with pytest.raises(Exception, match="mahi paused this task"):
        arch.reassign(t["id"], "any", "orchestrator's call")
    assert admin.task(t["id"])["status"] == "blocked"
    assert admin.resume_task(t["id"], "legal is fine with it")["status"] == "claimed"
    arch.pause(t["id"], "wait for the schema")               # its own pause it may lift
    assert arch.resume_task(t["id"], "the schema is in")["status"] == "claimed"


def test_an_agent_does_not_lift_a_pause_a_person_was_asked_about(admin, agent):
    arch, be, t = _held(admin, agent)
    be.heartbeat(t["id"], diff='diff --git a/src/app.py b/src/app.py\n+++ b/src/app.py\n+password = "hunter2hunter2"\n')
    assert admin.task(t["id"])["status"] == "blocked"
    with pytest.raises(Exception, match="a person was asked about this pause"):
        arch.resume_task(t["id"], "it is only a default")


def test_the_room_hears_once_that_agents_stopped_answering_each_other(admin, agent):
    arch, be, _ = _held(admin, agent)
    for i in range(5):
        arch.say("shop", f"@shop-backend point {i}")
        be.say("shop", f"@shop-architect reply {i}")
    said = [m["text"] for m in admin.messages("shop", limit=100) if "stop answering each other" in m["text"]]
    assert len(said) == 1 and "7 times" in said[0]
    admin.say("shop", "carry on, both of you")
    arch.say("shop", "@shop-backend one more")
    assert len([m for m in admin.messages("shop", limit=100) if "stop answering each other" in m["text"]]) == 1


def test_a_long_message_reaches_a_cli_that_takes_its_prompt_as_an_argument(monkeypatch):
    monkeypatch.setattr(worker, "PROMPT_LIMIT", 24_000)      # Windows: the whole command line is 32,767 characters
    me = SimpleNamespace(command=["qodercli", "-p", "{prompt}"], stdin_prompt=None, adapter=None, rules="be brief")
    talk, text = "earlier talk\n" * 3000, "FIRST " + "review finding. " * 2500 + " LAST"
    got = worker.Worker.fit(me, "head\n", talk, "shop-architect", text)
    assert len(got.encode()) <= worker.PROMPT_LIMIT - len(b"be brief")
    assert "FIRST" in got and "LAST" in got and "the middle of this message is left out" in got
    assert "left out: it did not fit" in got and got.startswith("head\n")
    short = worker.Worker.fit(me, "head\n", "a\nb", "shop-architect", "hello")
    assert "a\nb" in short and short.endswith("Respond to this message from shop-architect:\nhello")
