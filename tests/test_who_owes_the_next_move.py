"""Work that waits says who owes the next move. CardFlow's review #165 waited an hour for a reviewer that its
person runs on a laptop that had gone silent: the board showed a task in To do and an agent that "runs", and
nothing said that a person had to bring the laptop back or start the agent somewhere else."""

import time

from agentcollab import __version__
from agentcollab import hub as hubmod
from agentcollab.sdk import Client
from agentcollab.store import Store

from .conftest import ADMIN
from .test_nothing_waits_on_nobody import _fixes, _pr
from .test_ui_home import HX, signed_in


def _report(admin, name, clis, accept):
    admin.machine_heartbeat(name, name + "-host", __version__, {"cardflow": f"/code/{name}/cardflow"}, [],
                            clis=clis, accept=accept)


def _cardflow(admin):
    admin.create_workspace("cardflow", "mahi80/cardflow")
    _report(admin, "wsl", ["qoder", "claude"], 2)
    _report(admin, "hp", ["claude", "qoder"], 4)
    admin.register("cardflow-reviewer", "qoder-cli", roles=["reviewer"], workspaces=["cardflow"])
    admin.start_agent("cardflow-reviewer", "wsl", "qoder")              # its person runs it on that laptop
    return admin.create_task("cardflow", "Review the KYC change", requires=["role:reviewer"])


def _away(view):
    return [a for a in view["attention"] if a["kind"] == "away"]


def test_a_persons_agent_on_a_laptop_that_is_away_takes_nothing(hub, hub_app, admin):
    t = _cardflow(admin)
    view = admin.team("cardflow")
    assert view["waiting"] == [] and _away(view) == []                  # its laptop is there: it will take it
    hub_app.state.store._x("update machines set last_seen=? where name=?", (time.time() - 3700, "wsl"))
    view = admin.team("cardflow")
    assert [(w["id"], w["why"], w["able"]) for w in view["waiting"]] == [(t["id"], "away", ["cardflow-reviewer"])]
    [item] = _away(view)
    assert item["text"] == (f"#{t['id']} waits for cardflow-reviewer, which runs on wsl, and that laptop has been "
                            "away for 1 h")
    assert (item["agent"], item["machine"], item["laptops"], item["tasks"]) == (
        "cardflow-reviewer", "wsl", ["hp"], [t["id"]])
    assert time.time() - item["since"] < 60         # waiting since both were so: the task there, the laptop away
    member = next(m for m in view["members"] if m["name"] == "cardflow-reviewer")
    assert member["state"] == "waiting for the machine" and not member["managed"]
    # the overview says it under Stuck, with the one tap that moves the agent to a laptop of theirs that is there
    c = signed_in(hub)
    page = c.get("/ui/panel/overview?room=cardflow", headers=HX).text
    assert f"#{t['id']} waits for cardflow-reviewer, which runs on wsl" in page
    assert 'hx-post="/ui/fleet/cardflow-reviewer/start?room=cardflow&amp;on=hp&amp;back=overview"' in page
    assert "Run it on hp" in page and "Run it on wsl" not in page
    assert '<div class="ov-tile bad"><span class="sub">Stuck</span><b>1</b>' in page
    r = c.post("/ui/fleet/cardflow-reviewer/start?room=cardflow&on=hp&back=overview", headers=HX)
    assert r.status_code == 200 and "waits for cardflow-reviewer" not in r.text and 'id="panel"' in r.text
    view = admin.team("cardflow")
    assert view["waiting"] == [] and _away(view) == []
    assert next(f for f in admin.fleet()["agents"] if f["agent"] == "cardflow-reviewer")["machine"] == "hp"


def test_an_agent_with_a_worker_of_its_own_is_not_away(hub, hub_app, admin):
    """Its laptop's daemon is silent, but a worker somebody started by hand is asking for work: it is there."""
    t = _cardflow(admin)
    hub_app.state.store._x("update machines set last_seen=? where name=?", (time.time() - 3700, "wsl"))
    by_hand = Client(hub, admin.machine_agent_token("wsl", "cardflow-reviewer"), workspace="cardflow",
                     client="worker:qoder", instance="wsl:reviewer")
    by_hand.me()
    view = admin.team("cardflow")
    assert view["waiting"] == [] and _away(view) == []
    assert by_hand.claim()["id"] == t["id"]


def test_people_are_told_once_when_work_waits_for_an_agent_that_is_away(fast_hub, monkeypatch):
    monkeypatch.setattr(Store, "MACHINE_ALIVE", 2.0)     # a laptop that reports every 0.2 s stays; wsl goes
    monkeypatch.setattr(hubmod, "AWAY_TELL_AFTER", 0.5)
    admin = Client(fast_hub, ADMIN)
    t = _cardflow(admin)

    def told():
        return [m["text"] for m in admin.messages("cardflow", limit=200) if m["text"].startswith("⏳")]
    deadline = time.time() + 30
    while time.time() < deadline and not told():
        _report(admin, "hp", ["claude", "qoder"], 4)                    # this one stays; wsl says nothing more
        time.sleep(0.2)
    assert len(told()) == 1
    assert told()[0].startswith(f"⏳ #{t['id']} waits for cardflow-reviewer, which runs on wsl, and that laptop "
                                "has been away for ")
    assert "Bring wsl back, or start cardflow-reviewer on a laptop that is there (hp is)" in told()[0]
    assert told()[0].endswith("@mahi")                                  # whose agent it is owes the next move
    for _ in range(8):                                                  # said once, not on every look
        _report(admin, "hp", ["claude", "qoder"], 4)
        time.sleep(0.2)
    assert len(told()) == 1
    admin.start_agent("cardflow-reviewer", "hp", "qoder")               # the person moves it: the matter is over
    admin.create_task("cardflow", "Review the ledger change", requires=["role:reviewer"])
    for _ in range(8):
        _report(admin, "hp", ["claude", "qoder"], 4)
        time.sleep(0.2)
    assert len(told()) == 1                                             # and nothing is said while it is there


def test_a_newer_fix_takes_the_place_of_one_that_is_stuck_on_the_same_thing(admin, agent, fake_github):
    """CardFlow's #159: a fix for CI on PR #5 ended "blocked: (no changes were made)". CI failed again on a newer
    commit and got a new fix, and the old one stayed under Stuck until the pull request was merged."""
    author, reviewer, t, branch = _pr(admin, agent)
    fake_github.ci[branch] = "failure"
    admin.run_recovery()
    first = _fixes(admin)[0]
    author.claim(task_id=first["id"])
    author.complete(first["id"], "tried\n(no changes were made)", "blocked")
    review = [x for x in admin.tasks() if x["kind"] == "review"][0]
    reviewer.claim(task_id=review["id"])
    reviewer.diff(review["id"])
    reviewer.review(review["id"], "changes", "x.py:1 prints the secret")
    wanted = _fixes(admin, "review changes")[0]                         # another matter on the same pull request
    author.claim(task_id=wanted["id"])
    author.complete(wanted["id"], "not sure what is meant", "blocked")
    fake_github.push(1)                                                 # somebody pushes; CI fails on that too
    admin.run_recovery()
    second = [x for x in _fixes(admin) if x["status"] == "open"]
    assert len(second) == 1 and second[0]["id"] != first["id"]
    old = admin.task(first["id"])
    assert old["status"] == "done" and old["result"].endswith(
        f"(replaced by fix #{second[0]['id']}, a newer fix for the same thing)")
    assert "(no changes were made)" in old["result"]                    # what it said is kept
    assert admin.task(wanted["id"])["status"] == "blocked"              # the review's findings are another matter


def test_ci_turning_green_ends_the_fixes_that_were_stuck_on_it(admin, agent, fake_github):
    author, _, t, branch = _pr(admin, agent, policy={"max_tokens_per_task": 1000})
    fake_github.ci[branch] = "failure"
    admin.run_recovery()
    fix = _fixes(admin)[0]
    author.claim(task_id=fix["id"])
    author.record_run(fix["id"], "fix", 900, 200, 5, 0)                 # over its budget: paused for a person
    pause = [a for a in admin.approvals("pending") if a["task_id"] == fix["id"]]
    assert admin.task(fix["id"])["status"] == "blocked" and len(pause) == 1
    fake_github.push(1)
    fake_github.ci[branch] = "success"                                  # what it pushed did fix it
    admin.run_recovery()
    done = admin.task(fix["id"])
    assert done["status"] == "done" and done["result"].endswith("(CI is green again: nothing is left to fix)")
    assert admin.approval(pause[0]["id"])["status"] != "pending"        # nobody is asked about it any more
