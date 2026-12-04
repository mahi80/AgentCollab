"""What was done on a task is on record in one place, and an agent that is replaced leaves a handover."""

import time

from agentcollab.hub import Kept

from .test_ui_home import signed_in

HX = {"HX-Request": "true"}


def _worked(admin, agent):
    admin.create_workspace("shop", "mahi80/shop")
    be = agent("shop-backend", "claude-code", ["code"], workspaces=["shop"])
    t = admin.create_task("shop", "Add CSV export", requires=["code"])
    t = be.claim(task_id=t["id"])
    be.heartbeat(t["id"], "wrote the exporter, the test for empty rows still fails",
                 diff="diff --git a/src/export.py b/src/export.py\n+++ b/src/export.py\n+x = 1\n"
                      "diff --git a/tests/test_export.py b/tests/test_export.py\n+++ b/tests/test_export.py\n+y = 2\n")
    be.record_run(t["id"], "work", 900, 300, 40, 0)
    be.record_run(t["id"], "checks-fix", 400, 100, 20, 1)
    return be, t


def test_a_replaced_agent_leaves_a_handover_the_next_one_reads(admin, agent):
    be, t = _worked(admin, agent)
    other = agent("shop-backend-2", "claude-code", ["code"], workspaces=["shop"])
    admin.reassign(t["id"], "shop-backend-2", "fresh eyes")
    notes = admin.task(t["id"])["progress"]
    line = next(ln for ln in notes.splitlines() if "handover from shop-backend" in ln)
    assert "mahi gave the task to shop-backend-2" in line and "2 runs, 1 of them failed, 1,700 tokens" in line
    assert "it had changed src/export.py, tests/test_export.py" in line
    assert "the last it said: wrote the exporter, the test for empty rows still fails" in line
    assert "on branch " in line
    assert other.claim(task_id=t["id"])["progress"] == notes


def test_an_agent_that_stopped_answering_leaves_one_too(admin, agent, hub_app):
    be, t = _worked(admin, agent)
    store = hub_app.state.store
    store.update_task(t["id"], lease_expires=time.time() - 5)
    admin.run_recovery()
    assert "handover from shop-backend (it stopped responding)" in admin.task(t["id"])["progress"]


def test_what_happened_to_a_task_is_one_page(admin, agent, hub):
    be, t = _worked(admin, agent)
    admin.pause(t["id"], "hold it")
    admin.resume_task(t["id"], "go on")
    h = admin._call("GET", f"/api/tasks/{t['id']}/history")
    assert h["runs"] == 2 and h["failed"] == 1 and h["tokens"] == 1700
    assert h["agents"] == {"shop-backend": {"runs": 2, "failed": 1, "tokens": 1700}}
    what = [e["what"] for e in h["events"]]
    assert "run (work) finished" in what and "run (checks-fix) failed" in what and "task.pause" in what
    assert [e["at"] for e in h["events"]] == sorted(e["at"] for e in h["events"])
    c = signed_in(hub)
    page = c.get(f"/ui/task/{t['id']}/history?room=shop", headers=HX).text
    assert "what happened" in page and "1,700 tokens" in page and "shop-backend" in page and "task.pause" in page
    assert "🧾 What happened" in c.get(f"/ui/task/{t['id']}?room=shop", headers=HX).text


def test_the_overview_says_whether_github_ever_told_the_hub_anything(admin, agent, hub, hub_app):
    _worked(admin, agent)
    c = signed_in(hub)
    assert "GitHub has never told this hub anything about mahi80/shop" in c.get(
        "/ui/panel/overview?room=shop", headers=HX).text
    hub_app.state.store.remember("agentcollab", "webhook:mahi80/shop", str(time.time() - 120))
    assert "GitHub last told the hub about mahi80/shop 2 min ago" in c.get(
        "/ui/panel/overview?room=shop", headers=HX).text


def test_what_the_hub_keeps_survives_a_restart(hub_app):
    store = hub_app.state.store
    kept = Kept(store, "merge-tries")
    assert kept.get(7) is None and kept.get(7, ("", 0, 0.0)) == ("", 0, 0.0)
    kept[7] = ("abc123", 2, 1700000000.5)
    again = Kept(store, "merge-tries")                       # as a new hub process reads it
    assert again[7] == ["abc123", 2, 1700000000.5] and again.get(7)[1] == 2
    assert again.pop(7) == ["abc123", 2, 1700000000.5] and kept.get(7) is None and kept.pop(7, "x") == "x"
