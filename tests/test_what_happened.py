"""What was done on a task is on record in one place, and an agent that is replaced leaves a handover."""

import time

from agentcollab.hub import Kept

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


def test_what_the_hub_keeps_survives_a_restart(hub_app):
    store = hub_app.state.store
    kept = Kept(store, "merge-tries")
    assert kept.get(7) is None and kept.get(7, ("", 0, 0.0)) == ("", 0, 0.0)
    kept[7] = ("abc123", 2, 1700000000.5)
    again = Kept(store, "merge-tries")                       # as a new hub process reads it
    assert again[7] == ["abc123", 2, 1700000000.5] and again.get(7)[1] == 2
    assert again.pop(7) == ["abc123", 2, 1700000000.5] and kept.get(7) is None and kept.pop(7, "x") == "x"
