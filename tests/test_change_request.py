"""A change request: a new version of a project document, what it changes in the planned work, a person decides."""

import json

import httpx
import pytest

from agentcollab.sdk import Client, HubError
from agentcollab.worker import Worker

from .conftest import ADMIN
from .test_staffing import stand_in

BRD1 = "# Shop\n\n- Export orders as CSV\n- Minimum order 100\n"
BRD2 = "# Shop\n\n- Export orders as CSV and PDF\n- Minimum order 250\n- Audit every export\n"


def planned(admin, agent, tasks):
    """A project with an approved plan: its tasks by key, the BRD, and the forward deployed engineer who planned it."""
    admin.create_workspace("shop", "mahi80/shop", ci_required=False)
    arch = agent("arch", "claude-code", ["plan"], workspaces=["shop"])
    arch.join("shop")
    brd = admin.add_artifact("Shop BRD", "brd", workspace="shop", text=BRD1)
    p = admin.new_requirement("shop", "Build the shop", "from the BRD", workspace="shop")
    arch.claim(task_id=p["id"])
    arch.submit_plan(p["id"], "plan", tasks)
    admin.decide(next(a for a in admin.approvals("pending") if a["kind"] == "plan")["id"], True)
    made = {t["title"]: t for t in admin.tasks() if t["parent_id"] == p["id"]}
    return made, brd, arch


TASKS = [
    {"key": "t1", "title": "CSV export", "requires": ["code"], "budget": 120,
     "paths": ["src/export/**", "tests/test_export.py"]},
    {"key": "t2", "title": "Minimum order", "requires": ["code"], "budget": 60,
     "paths": ["src/orders/**", "tests/test_orders.py"]},
    {"key": "t3", "title": "Receipts", "requires": ["code"], "depends_on": ["t2"], "budget": 80,
     "paths": ["src/receipts/**"]},
]


def change_task(admin):
    return next(t for t in admin.tasks() if t["kind"] == "change")


def test_no_change_request_before_a_plan_is_approved(admin):
    admin.create_workspace("shop", "mahi80/shop", ci_required=False)
    brd = admin.add_artifact("Shop BRD", "brd", workspace="shop", text=BRD1)
    admin.propose_version(brd["id"], text=BRD2)            # a person's version: current at once
    assert not [t for t in admin.tasks() if t["kind"] == "change"]
    with pytest.raises(HubError, match="no approved plan yet"):
        admin.request_change(brd["id"])


def test_a_new_version_opens_one_change_request_with_what_changed(admin, agent):
    _, brd, _ = planned(admin, agent, TASKS)
    admin.propose_version(brd["id"], text=BRD2, summary="client email 2 Dec")
    ct = change_task(admin)
    assert ct["title"] == "Change request: Shop BRD v2" and ct["requires"] == ["plan"] and ct["status"] == "open"
    assert "-- Minimum order 100" in ct["detail"]                  # the diff: removed line, added lines
    assert "+- Minimum order 250" in ct["detail"] and "+- Audit every export" in ct["detail"]
    assert ct["plan"]["doc"] == {"artifact": brd["id"], "name": "Shop BRD", "kind": "brd", "from": 1, "to": 2}
    assert admin.request_change(brd["id"])["id"] == ct["id"]        # one per version: asking again finds it
    admin.add_artifact("Call notes", "notes", workspace="shop", text="the client wants it by Friday")
    assert len([t for t in admin.tasks() if t["kind"] == "change"]) == 2          # a new notes document too
    assert any("Shop BRD” v2 is current" in m["text"] for m in admin.messages("shop"))


def test_an_agents_version_opens_one_when_a_person_approves_it(admin, agent):
    _, brd, arch = planned(admin, agent, TASKS)
    arch.propose_version(brd["id"], text=BRD2)
    assert not [t for t in admin.tasks() if t["kind"] == "change"]
    admin.decide(next(a for a in admin.approvals("pending") if a["kind"] == "artifact")["id"], True)
    assert change_task(admin)["plan"]["doc"]["to"] == 2


def test_what_cannot_apply_is_turned_into_what_can_or_set_aside(admin, agent):
    made, brd, arch = planned(admin, agent, TASKS)
    t1, t2 = made["CSV export"], made["Minimum order"]
    admin.complete(t1["id"], "shipped", "done")                       # finished work
    admin.propose_version(brd["id"], text=BRD2)
    ct = change_task(admin)
    arch.claim(task_id=ct["id"])
    with pytest.raises(HubError, match="op is one of"):
        arch.submit_change(ct["id"], "x", [{"op": "rewrite", "task": t2["id"]}])
    with pytest.raises(HubError, match="nothing in the change request can apply"):
        arch.submit_change(ct["id"], "x", [{"op": "drop", "task": 999}])
    arch.submit_change(ct["id"], "PDF, a higher minimum, audit", [
        {"op": "change", "task": t1["id"], "detail": "CSV and PDF", "why": "BRD v2 adds PDF"},
        {"op": "drop", "task": t1["id"], "why": "already done"},
        {"op": "change", "task": t2["id"], "detail": "Minimum order 250", "budget": 70, "why": "new minimum"},
        {"op": "add", "key": "c1", "title": "Audit exports", "paths": ["src/audit/**", "tests/test_audit.py"],
         "budget": 90, "depends_on": [t1["id"]], "skills": ["no-such-skill"], "why": "audit every export"}])
    plan = admin.task(ct["id"])["plan"]
    assert [c["op"] for c in plan["changes"]] == ["follow_up", "change", "add"]
    assert any("already done: its change becomes a follow-up" in x for x in plan["set_aside"])
    assert any("nothing to drop" in x for x in plan["set_aside"])
    assert any("no approved skill no-such-skill" in x for x in plan["set_aside"])
    assert admin.task(ct["id"])["status"] == "review"
    assert next(a for a in admin.approvals("pending") if a["kind"] == "change")["detail"].endswith(
        "1 new, 1 follow-up, 1 changed")


def test_approving_adds_changes_and_drops_and_tells_whoever_is_working(admin, agent):
    made, brd, arch = planned(admin, agent, TASKS)
    t1, t2, t3 = made["CSV export"], made["Minimum order"], made["Receipts"]
    dev = agent("dev", "qwen-code", ["code"], workspaces=["shop"])
    dev.claim(task_id=t1["id"])                                         # t1 in progress
    admin.propose_version(brd["id"], text=BRD2)
    ct = change_task(admin)
    arch.claim(task_id=ct["id"])
    arch.submit_change(ct["id"], "v2", [
        {"op": "change", "task": t1["id"], "detail": "CSV and PDF", "paths": ["src/export/**"], "why": "PDF"},
        {"op": "drop", "task": t2["id"], "why": "the minimum moves to the cart"},
        {"op": "add", "key": "c1", "title": "Cart minimum", "paths": ["src/cart/**"], "budget": 50},
        {"op": "add", "key": "c2", "title": "Cart minimum tests", "depends_on": ["c1", t1["id"]], "budget": 40}])
    admin.decide(next(a for a in admin.approvals("pending") if a["kind"] == "change")["id"], True)

    now = {t["id"]: t for t in admin.tasks()}
    assert now[t1["id"]]["detail"] == "CSV and PDF" and now[t1["id"]]["paths"] == ["src/export/**"]
    # its agent's run is stopped and the task is its own again, to be taken up with what changed
    assert now[t1["id"]]["status"] == "open" and now[t1["id"]]["claimed_by"] is None
    assert now[t1["id"]]["assignee"] not in ("any", None)
    assert now[t2["id"]]["status"] == "dropped" and "the minimum moves to the cart" in now[t2["id"]]["result"]
    c1 = next(t for t in now.values() if t["title"] == "Cart minimum")
    c2 = next(t for t in now.values() if t["title"] == "Cart minimum tests")
    assert c1["parent_id"] == ct["id"] and c1["budget"] == 50 and c2["depends_on"] == [c1["id"], t1["id"]]
    assert now[ct["id"]]["status"] == "done"
    said = [m["text"] for m in admin.messages("shop")]
    assert any(f"@dev #{t1['id']} changed: PDF" in x for x in said)
    assert any("Change request #" in x and "2 new, 1 changed, 1 dropped" in x for x in said)
    nobody = agent("other", "qwen-code", ["code"], workspaces=["shop"])
    assert nobody.claim(task_id=t3["id"])["id"] == t3["id"]           # t3 waited for t2: it goes on without it
    with pytest.raises(HubError):
        nobody.claim(task_id=t2["id"])                                  # a dropped task is nobody's to take


def test_dropping_work_in_progress_stops_it_and_says_so(admin, agent):
    made, brd, arch = planned(admin, agent, TASKS)
    t2 = made["Minimum order"]
    dev = agent("dev", "qwen-code", ["code"], workspaces=["shop"])
    dev.claim(task_id=t2["id"])
    admin.propose_version(brd["id"], text=BRD2)
    ct = change_task(admin)
    arch.claim(task_id=ct["id"])
    arch.submit_change(ct["id"], "v2", [{"op": "drop", "task": t2["id"], "why": "out of scope"}])
    admin.decide(next(a for a in admin.approvals("pending") if a["kind"] == "change")["id"], True)
    t = admin.task(t2["id"])
    assert t["status"] == "dropped" and t["claimed_by"] is None
    assert any(f"@dev stop work on #{t2['id']}: it was dropped: out of scope" in m["text"]
               for m in admin.messages("shop"))


def test_sending_back_returns_it_to_the_architect_and_nothing_changes(admin, agent):
    made, brd, arch = planned(admin, agent, TASKS)
    admin.propose_version(brd["id"], text=BRD2)
    ct = change_task(admin)
    arch.claim(task_id=ct["id"])
    arch.submit_change(ct["id"], "v2", [{"op": "drop", "task": made["Receipts"]["id"]}])
    admin.decide(next(a for a in admin.approvals("pending") if a["kind"] == "change")["id"], False,
                 "keep receipts; drop nothing")
    back = admin.task(ct["id"])
    assert back["status"] == "claimed" and "keep receipts" in back["progress"]
    assert admin.task(made["Receipts"]["id"])["status"] == "open"


def test_a_persons_edit_is_checked_strictly(admin, agent):
    made, brd, arch = planned(admin, agent, TASKS)
    admin.propose_version(brd["id"], text=BRD2)
    ct = change_task(admin)
    arch.claim(task_id=ct["id"])
    arch.submit_change(ct["id"], "v2", [{"op": "drop", "task": made["Receipts"]["id"]}])
    aid = next(a for a in admin.approvals("pending") if a["kind"] == "change")["id"]
    with pytest.raises(HubError, match="not planned work of this project"):
        admin.decide(aid, True, plan=[{"op": "drop", "task": 999}, {"op": "drop", "task": made["Receipts"]["id"]}])
    admin.decide(aid, True, plan=[{"op": "add", "title": "Docs for v2", "budget": 30}])
    assert any(t["title"] == "Docs for v2" for t in admin.tasks())
    assert admin.task(made["Receipts"]["id"])["status"] == "open"


def test_nothing_to_change_is_said_and_done(admin, agent):
    _, brd, arch = planned(admin, agent, TASKS)
    admin.propose_version(brd["id"], text=BRD1 + "\n(typo fixed)\n")
    ct = change_task(admin)
    arch.claim(task_id=ct["id"])
    with pytest.raises(HubError, match="finished with submit_change"):
        arch.complete(ct["id"], "looked at it", "done")                  # an old worker cannot skip the person
    arch.submit_change(ct["id"], "a typo, nothing for the work", [])
    assert admin.task(ct["id"])["status"] == "done"
    assert not [a for a in admin.approvals("pending") if a["kind"] == "change"]


def test_the_architect_is_asked_with_the_work_and_the_diff(admin, agent, hub, tmp_path):
    made, brd, _ = planned(admin, agent, TASKS)
    admin.propose_version(brd["id"], text=BRD2)
    arch2 = Client(hub, admin.register("arch2", "claude-code", ["plan"], workspaces=["shop"])["token"],
                   workspace="shop")
    arch2.join("shop")
    reply = json.dumps({"summary": "PDF too", "changes": [
        {"op": "change", "task": made["CSV export"]["id"], "detail": "CSV and PDF", "why": "v2"}]})
    command, asked = stand_in(tmp_path, reply)
    Worker(client=arch2, command=command, workspace="shop", poll_wait=0, log=lambda *_: None).step(wait=0)
    prompt = asked.read_text(encoding="utf-8")
    assert f"#{made['CSV export']['id']} [open] CSV export" in prompt and "+- Audit every export" in prompt
    assert '"op": "follow_up"' in prompt
    assert admin.task(change_task(admin)["id"])["status"] == "review"


def test_the_review_page_shows_what_each_change_touches(admin, agent, hub):
    made, brd, arch = planned(admin, agent, TASKS)
    dev = agent("dev", "qwen-code", ["code"], workspaces=["shop"])
    dev.claim(task_id=made["CSV export"]["id"])
    admin.propose_version(brd["id"], text=BRD2)
    ct = change_task(admin)
    arch.claim(task_id=ct["id"])
    arch.submit_change(ct["id"], "v2", [
        {"op": "change", "task": made["CSV export"]["id"], "detail": "CSV and PDF", "why": "PDF"},
        {"op": "drop", "task": made["Minimum order"]["id"], "why": "moves"},
        {"op": "add", "title": "CI for audit", "paths": [".github/workflows/audit.yml"], "budget": 20}])
    aid = next(a for a in admin.approvals("pending") if a["kind"] == "change")["id"]
    with httpx.Client(base_url=hub) as web:
        web.post("/ui/login", data={"token": ADMIN})
        assert "Review changes" in web.get("/ui/panel/work?room=shop").text
        page = web.get(f"/ui/modal/plan-review/{aid}?room=shop").text
        assert "What does it change?" in web.get("/ui/panel/docs?room=shop").text
    assert "Change request: Shop BRD v2" not in page and "Shop BRD v2" in page
    assert f"#{made['CSV export']['id']} is claimed (dev): approving changes its work mid-way" in page
    assert "Receipts waits for it: it will go on without it" in page
    assert "Changes .github/workflows/audit.yml, a protected path" in page
    assert '<div class="add">+ - Audit every export</div>' in page or "Audit every export" in page
    assert 'class="del"' in page and "Approve changes" in page


def test_a_dropped_task_is_finished_on_the_board_and_in_jira():
    from agentcollab.twin import desired_category
    from agentcollab.ui import LANE
    assert LANE["dropped"] == "done" and desired_category("dropped") == "done"
