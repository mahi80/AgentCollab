"""Why CardFlow's agents "stopped responding": a hub that refused or could not take one step left the task held
by an agent that had moved on, until its lease ran out a quarter of an hour later."""

import time

import httpx
import pytest

from agentcollab import __version__
from agentcollab.sdk import Client, HubError
from agentcollab.worker import PRESETS, Worker


def test_a_reopened_task_with_a_pr_goes_back_to_review(admin, agent, fake_github):
    admin.create_workspace("app", "mahi80/app")
    author = agent("claude-code", "claude-code", ["code"], workspaces=["app"])
    agent("qwen", "qwen-code", ["review"], workspaces=["app"])
    t = admin.create_task("app", "Add CSV export", requires=["code"])
    author.claim(task_id=t["id"])
    author.open_pr(t["id"], body="adds /export")
    admin.complete(t["id"], "another go", "open")          # a person sends it back to work
    author.claim(task_id=t["id"])
    got = author.complete(t["id"], "pushed the fix", "done")   # it used to be refused (409) and stay held
    assert got["status"] == "review" and got["lease_expires"] is None
    assert "pushed the fix" in admin.task(t["id"])["progress"]


def _client(answers: list[httpx.Response], away: float) -> Client:
    def handle(_req):
        return answers.pop(0)
    c = Client("http://hub", "tok", transport=httpx.MockTransport(handle))
    c.away_for = away
    return c


def test_a_call_rides_out_the_hub_restarting(monkeypatch):
    monkeypatch.setattr("agentcollab.sdk.time.sleep", lambda s: None)
    page = httpx.Response(502, text="<!DOCTYPE html><html>Render</html>")
    c = _client([page, page, httpx.Response(200, json={"name": "x"})], away=240)
    assert c.me() == {"name": "x"}


def test_a_hub_away_too_long_is_said_in_one_line(monkeypatch):
    monkeypatch.setattr("agentcollab.sdk.time.sleep", lambda s: None)
    page = httpx.Response(502, text="<!DOCTYPE html><html>" + "x" * 50000 + "</html>")
    c = _client([page], away=0)
    with pytest.raises(HubError) as e:
        c.me()
    assert str(e.value) == "502: the hub is restarting or asleep (its host answered with a web page)"


class _Hub:
    def __init__(self):
        self.completed = []

    def complete(self, tid, result, status):
        self.completed.append((tid, status))
        return {}


def test_a_refused_step_hands_the_task_back(tmp_path):
    w = Worker.__new__(Worker)
    w.name, w.log, w.client = "devops", lambda *_: None, _Hub()

    def refuses(_t):
        raise HubError("409: something the hub would not take")
    w.handle_task = refuses
    w._safe_task({"id": 117})
    assert w.client.completed == [(117, "open")]          # back to open: not held, not failed

    def crashes(_t):
        raise RuntimeError("boom")
    w.handle_task = crashes
    w._safe_task({"id": 118})
    assert w.client.completed[-1] == (118, "failed")


def _held(hub, admin, name="dev", instance="lap:worker:dev"):
    """An agent's worker that claimed a task and then went away with it (it crashed; the task is still its own)."""
    token = admin.register(name, "custom", ["code"])["token"]
    first = Client(hub, token, instance=instance)
    first.join("general")
    t = admin.create_task("general", "Long job", assignee=name)
    assert first.claim()["id"] == t["id"]
    return token, t


def _worker(hub, token, tmp_path, instance="lap:worker:dev", **kw):
    return Worker(client=Client(hub, token, instance=instance), command=list(PRESETS["echo"]), cwd=str(tmp_path),
                  log=lambda *_: None, **kw)


def test_a_step_refused_in_a_task_picked_up_after_a_restart_hands_it_back(hub, admin, tmp_path):
    """It was run bare: the refusal ended the resuming ("resume failed"), and the task stayed held by a worker
    that went on asking for other work, which kept its claim alive."""
    token, t = _held(hub, admin)
    w = _worker(hub, token, tmp_path)
    ran = []

    def refused(task):
        ran.append(task["id"])
        raise HubError("403: the hub's host answered with a web page in place of the hub")
    w.handle_task = refused
    w.resume()                                                  # no error out of it
    now = admin.task(t["id"])
    # handed back each time and tried again like any open task, until the hub says a person should look
    assert ran == [t["id"]] * 3 and now["status"] == "blocked" and "blocked after 3 attempts" in now["result"]
    assert now["progress"].count("handed back: the hub refused a step") == 2 and now["lease_expires"] is None


def test_a_task_that_cannot_be_handed_back_is_not_run_again_and_again(hub, admin, tmp_path):
    token, t = _held(hub, admin)
    w = _worker(hub, token, tmp_path)
    ran = []

    def refused(task):
        ran.append(task["id"])
        raise HubError("502: the hub is restarting or asleep")
    w.handle_task = refused
    real = w.client.complete
    w.client.complete = lambda *a, **kw: (_ for _ in ()).throw(HubError("502: the hub is restarting or asleep"))
    w.resume()
    assert ran == [t["id"]] and admin.task(t["id"])["status"] == "claimed"      # run once; still its own
    w.client.complete = real                                    # the hub is back
    assert w.hand_back_idle(now=1000) == []                     # idle, but only just seen so
    assert w.hand_back_idle(now=1100) == []                     # work shows on a task every minute; give it two
    w.client.heartbeat(t["id"], "still on it")                  # something moved on it: somebody is on it
    assert w.hand_back_idle(now=1200) == [] and w.hand_back_idle(now=1300) == []
    assert w.hand_back_idle(now=1350) == [t["id"]]              # untouched for 150 seconds: back it goes
    now = admin.task(t["id"])
    assert now["status"] == "open" and "its worker held it without working on it" in now["progress"]
    assert w.hand_back_idle(now=2000) == []


def test_a_worker_hands_back_only_what_is_its_own_and_idle(hub, admin, tmp_path):
    token, mine = _held(hub, admin)
    w = _worker(hub, token, tmp_path)
    other = Client(hub, token, instance="desk:worker:dev")                      # the same agent on another laptop
    theirs = admin.create_task("general", "Another job", assignee="dev")
    assert other.claim()["id"] == theirs["id"]
    busy = admin.create_task("general", "The one it is on", assignee="dev")
    assert w.client.claim()["id"] == busy["id"]
    w._working.add(busy["id"])
    assert w.hand_back_idle(now=0) == [] and w.hand_back_idle(now=150) == [mine["id"]]
    assert [admin.task(x["id"])["status"] for x in (mine, theirs, busy)] == ["open", "claimed", "claimed"]


def test_a_worker_looks_for_idle_tasks_as_it_goes(hub, admin, tmp_path):
    token, t = _held(hub, admin)
    w = _worker(hub, token, tmp_path, own_every=0, idle_for=0.2, poll_wait=0)
    w.step()                    # the first look: idle, but only just seen so
    assert admin.task(t["id"])["status"] == "claimed"
    time.sleep(0.3)
    w.step()                    # still untouched: handed back, and taken up again like any open task
    now = admin.task(t["id"])
    assert now["status"] == "done" and "handed back" in now["progress"] and now["attempts"] == 2


def _fleet_worker(hub, admin, name="fe", parallel=1, client="worker:claude", instance="hp:worker:claude:1a2b"):
    """An agent a laptop's daemon runs, as its worker talks to the hub."""
    if not any(w["name"] == "shop" for w in admin.workspaces()):
        admin.create_workspace("shop", "mahi80/shop")
        admin.machine_heartbeat("hp", "hp-host", __version__, {"shop": "/code/shop"}, [], clis=["claude"], accept=4)
    token = admin.register(name, "claude-code", ["code"], workspaces=["shop"])["token"]
    admin.start_agent(name, "hp", "claude", parallel=parallel)
    return Client(hub, token, workspace="shop", client=client, instance=instance)


def _untouched(hub_app, task, seconds=600):
    hub_app.state.store._x("update tasks set updated_at=? where id=?", (time.time() - seconds, task["id"]))


def test_the_hub_frees_a_task_its_worker_holds_while_asking_for_other_work(hub, hub_app, admin):
    """CardFlow's #166 on a 0.25.5 laptop: the fix was pushed, the hub's host turned the report away ("resume
    failed: 403 ... Blocked"), and the worker asked for work every 20 seconds for an hour with the task its own.
    Every one of those requests renewed its claim."""
    w = _fleet_worker(hub, admin)
    t = admin.create_task("shop", "Fix (CI failure) PR #5: scorecard", assignee="fe")
    assert w.claim()["id"] == t["id"]
    assert w.claim() is None and admin.task(t["id"])["status"] == "claimed"     # touched a moment ago: left alone
    _untouched(hub_app, t)
    again = w.claim()                           # it asks for work: so it is not on the one it holds
    assert again["id"] == t["id"] and again["attempts"] == 2                    # open again, and its own again
    assert "fe: handed back by the hub: its worker asked for other work while it held this task" in again["progress"]
    said = [m["text"] for m in admin.messages("shop") if m["text"].startswith("♻️")]
    assert said == [f"♻️ Task #{t['id']} Fix (CI failure) PR #5: scorecard: fe's worker held it without working on "
                    "it (its last report did not reach the hub), so it's open again (attempt 2 next)."]
    assert [e["target"] for e in admin.audit() if e["action"] == "task.idle_held"] == [f"task:{t['id']}"]
    _untouched(hub_app, t)
    assert w.claim()["attempts"] == 3
    _untouched(hub_app, t)
    assert w.claim() is None                    # three attempts: no fourth by itself
    now = admin.task(t["id"])
    assert now["status"] == "blocked" and "(blocked after 3 attempts)" in now["result"]
    assert any(m["text"].startswith(f"🧯 Task #{t['id']}") and "@here" in m["text"] for m in admin.messages("shop"))


@pytest.mark.parametrize("how", ["several at once", "not a worker", "another copy", "taking it up again",
                                 "no laptop runs it"])
def test_the_hub_leaves_alone_what_may_be_worked_on(hub, hub_app, admin, how):
    w = _fleet_worker(hub, admin, parallel=2 if how == "several at once" else 1,
                      client="mcp" if how == "not a worker" else "worker:claude")
    if how == "no laptop runs it":              # somebody started its worker by hand: how many it runs is not known
        admin._call("DELETE", "/api/fleet/fe")
    t = admin.create_task("shop", "Long job", assignee="fe")
    assert w.claim()["id"] == t["id"]
    _untouched(hub_app, t)
    asks = Client(hub, w.token, workspace="shop", client="worker:claude", instance="wsl:worker:claude:9f9f") \
        if how == "another copy" else w
    got = asks.claim(resume=True) if how == "taking it up again" else asks.claim()
    assert (got or {}).get("id") == (t["id"] if how == "taking it up again" else None)
    now = admin.task(t["id"])
    assert now["status"] == "claimed" and now["attempts"] == 1 and "handed back" not in now["progress"]


def test_a_task_a_person_resumed_is_taken_up_again(hub, hub_app, admin):
    """Resumed, a paused task is claimed again by the agent that had it, and nothing told its worker to go on."""
    w = _fleet_worker(hub, admin)
    t = admin.create_task("shop", "Orders API", assignee="fe")
    for _ in range(3):                          # each time a person looks and says go: counted afresh
        assert w.claim()["id"] == t["id"]
        admin.pause(t["id"], "wait for the schema")
        assert w.claim() is None
        admin.resume_task(t["id"], "the schema is in")
        assert admin.task(t["id"])["status"] == "claimed" and admin.task(t["id"])["attempts"] == 0
        _untouched(hub_app, t)
    again = w.claim()
    assert again["id"] == t["id"] and again["status"] == "claimed" and again["attempts"] == 1


def test_a_live_copy_with_a_wedged_cli_does_not_hold_its_task_for_ever(admin, agent, hub_app):
    """Every request from a copy renewed its tasks' leases, and the heartbeat kept coming while its CLI hung: the
    task was held as long as the laptop was on. A lease is renewed now up to MAX_RUN after the run began."""
    import time as _time
    store = hub_app.state.store
    admin.create_workspace("app", "mahi80/app")
    dev = agent("qwen", "qwen-code", ["code"], workspaces=["app"])
    t = admin.create_task("app", "Hangs for hours", requires=["code"])
    got = dev.claim(task_id=t["id"])
    assert got["claimed_at"] and got["lease_expires"] > _time.time()
    store.update_task(t["id"], claimed_at=_time.time() - store.max_run - 60)      # it began long ago
    dev.say("general", "still here")                                                # alive, renewing
    held = admin.task(t["id"])
    assert held["lease_expires"] < _time.time()                                     # but not past MAX_RUN
    store.expire_leases()
    back = admin.task(t["id"])
    assert back["status"] == "open" and back["claimed_by"] is None


def test_the_hub_sweeps_what_finished_work_leaves_behind_and_keeps_what_is_going(admin, agent, hub_app):
    import time as _time
    store = hub_app.state.store
    admin.create_workspace("app", "mahi80/app")
    old, live = admin.create_task("app", "Shipped long ago"), admin.create_task("app", "Still going")
    store.set_patch(old["id"], "diff --git a/x b/x\n")
    store.set_patch(live["id"], "diff --git a/y b/y\n")
    store.remember("agentcollab", f"merge-tries:{old['id']}", "[]")
    store.remember("agentcollab", f"merge-tries:{live['id']}", "[]")
    store.update_task(old["id"], status="merged")
    later = _time.time() + 30 * 86400
    gone = store.sweep(later)
    assert gone["patches"] == 1 and gone["notes"] == 1 and "audit" not in gone        # no retention unless set
    assert store.get_patch(live["id"]) and not store.get_patch(old["id"])
    assert store.recall("agentcollab", f"merge-tries:{live['id']}")
    assert not store.recall("agentcollab", f"merge-tries:{old['id']}")
    admin.say("general", "an old message")
    kept = store.sweep(later, keep_days=7)
    assert kept["messages"] >= 1 and kept["audit"] >= 1
    assert store.require_task(live["id"])["status"] == "open"
