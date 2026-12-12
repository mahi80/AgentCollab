"""People are asked what is theirs to decide. The project's own agents answer the rest.

On CardFlow, 97 of the last 201 approvals came to its admin, and one or two of them were a business decision: 48
were routine requests the FDE was too busy for or had asked itself, 35 were "critical" for being outside a
task folder, six were token budgets."""

import pytest

from agentcollab import permissions as P

from .test_ui_home import signed_in

HX = {"HX-Request": "true"}
CODE = "/c/code"
MAIN = f"{CODE}/shop"


def _project(admin, agent, reviewer=True):
    admin.create_workspace("shop", "mahi80/shop")
    arch = agent("shop-architect", "claude-code", ["plan", "orchestrate"], workspaces=["shop"])
    be = agent("shop-backend", "claude-code", ["code"], workspaces=["shop"])
    rev = agent("shop-reviewer", "qoder-cli", ["review"], workspaces=["shop"]) if reviewer else None
    t = admin.create_task("shop", "Add CSV export", requires=["code"])
    t = be.claim(task_id=t["id"])
    folder = f"{CODE}/.shop-worktrees/" + t["branch"].replace("/", "__")
    return arch, be, rev, t, folder


def _tasks(admin):
    return [x for x in admin.tasks(room="shop") if x["kind"] == "permission"]


def _mine(hub):
    """How many things wait for the signed-in person in shop, as the app's front page counts them."""
    return sum(1 for n in signed_in(hub).get("/app/data/home").json()["needs"] if n["room"] == "shop")


@pytest.mark.parametrize("why, persons", [
    ("it changes files of the project outside its own task folder", False),
    ("it changes files in the project's main folder or another task's, not in its own task folder", False),
    ("it edits a file of the project outside its own task folder", False),
    ("git worktree changes other folders of the project", False),
    ("it installs packages the plan may not declare (requests)", False),
    ("it works outside the worktree", True), ("it deletes outside the worktree", True),
    ("it reads secrets or environment variables", True), ("it changes a protected path", True),
    ("curl reaches the network", True), ("git push reaches past the worktree", True),
    ("gh release create changes something on GitHub", True), ("apt changes the machine, not the project", True),
    ("it changes files in a folder outside the project, not in its own task folder", True),
    ("a reason nobody has written yet", True),
])
def test_only_what_stays_inside_the_project_is_an_agents_to_answer(why, persons):
    assert P.for_a_person(P.CRITICAL, why) is persons
    assert not P.for_a_person(P.ROUTINE, why)


def test_a_change_elsewhere_in_the_project_goes_to_the_architect_and_calls_nobody(admin, agent, hub):
    arch, be, _, t, folder = _project(admin, agent)
    a = be.request_permission("Bash", {"command": f"sed -i 's/a/b/' {MAIN}/src/x.py"}, task_id=t["id"],
                              cwd=folder, own=True, resets=True)
    assert a["status"] == "pending" and a["tier"] == "critical" and a["detail"].startswith("guarded: ")
    job = _tasks(admin)
    assert len(job) == 1 and job[0]["requires"] == ["plan"] and "NOT in the agent's own task folder" in job[0]["detail"]
    said = [m["text"] for m in admin.messages("shop") if f"Permission #{a['id']}" in m["text"]]
    assert said and "@here" not in said[0] and "The project's forward deployed engineer answers it" in said[0]
    assert _mine(hub) == 0
    arch.claim(task_id=job[0]["id"])
    got = arch.architect_permission(a["id"], True, "the export needs that constant in the shared module")
    assert got["status"] == "approved" and got["decided_by"] == "shop-architect"


@pytest.mark.parametrize("command", ["curl https://example.com/x", "cat .env", "git push origin main",
                                     "rm -rf /c/code/shop/build", "sed -i s/a/b/ ~/.bashrc"])
def test_what_reaches_past_the_project_is_a_persons_and_no_agent_may_answer_it(admin, agent, command):
    arch, be, _, t, folder = _project(admin, agent)
    a = be.request_permission("Bash", {"command": command}, task_id=t["id"], cwd=folder, own=True, resets=True)
    assert a["status"] == "pending" and a["detail"].startswith("⚠️ critical: ") and not _tasks(admin)
    assert any(f"Permission #{a['id']} @here" in m["text"] for m in admin.messages("shop"))
    with pytest.raises(Exception, match="403"):
        arch.architect_permission(a["id"], True, "looks fine")


def test_what_the_architect_asks_a_reviewer_answers(admin, agent):
    arch, be, rev, t, folder = _project(admin, agent)
    plan = admin.create_task("shop", "Review the design", requires=["plan"])
    arch.claim(task_id=plan["id"])
    a = arch.request_permission("Bash", {"command": "python scripts/check_design.py"}, task_id=plan["id"])
    job = _tasks(admin)
    assert a["tier"] == "routine" and len(job) == 1 and job[0]["requires"] == ["review"]
    assert not any("@here" in m["text"] for m in admin.messages("shop") if f"#{a['id']}" in m["text"])
    with pytest.raises(Exception, match="403"):
        arch.architect_permission(a["id"], True, "fine by me")           # not its own
    with pytest.raises(Exception, match="403"):
        be.architect_permission(a["id"], True, "fine by me")             # not a coder's either
    rev.claim(task_id=job[0]["id"])
    assert rev.architect_permission(a["id"], True, "it only reads docs/")["decided_by"] == "shop-reviewer"
    # a reviewer answers the architect's requests only: another agent's are the architect's
    b = be.request_permission("Bash", {"command": "python scripts/x.py"}, task_id=t["id"], cwd=folder, own=True)
    with pytest.raises(Exception, match="403"):
        rev.architect_permission(b["id"], True, "fine")


def test_with_no_reviewer_the_architects_request_is_a_persons(admin, agent):
    arch, *_ = _project(admin, agent, reviewer=False)
    plan = admin.create_task("shop", "Review the design", requires=["plan"])
    arch.claim(task_id=plan["id"])
    a = arch.request_permission("Bash", {"command": "python scripts/check_design.py"}, task_id=plan["id"])
    assert not _tasks(admin) and any(f"Permission #{a['id']} @here" in m["text"] for m in admin.messages("shop"))


def test_a_request_no_agent_answers_comes_to_people_once(admin, agent, hub, hub_app):
    arch, be, _, t, folder = _project(admin, agent)
    a = be.request_permission("Bash", {"command": "python scripts/x.py"}, task_id=t["id"], cwd=folder, own=True)
    admin.run_recovery()
    assert _mine(hub) == 0                                   # the FDE has it: nobody else is called
    hub_app.state.agent_answer_wait = 0                      # ...and the forward deployed engineer is away
    admin.run_recovery()
    admin.run_recovery()
    said = [m["text"] for m in admin.messages("shop") if "so a person answers it" in m["text"]]
    assert len(said) == 1 and f"#{a['id']} @here: no agent answered it" in said[0]
    assert _mine(hub) == 1
    assert admin.decide_permission(a["id"], "allow_once")["status"] == "approved"


def test_where_people_answer_routine_requests_they_answer_the_guarded_ones_too(admin, agent):
    arch, be, _, t, folder = _project(admin, agent)
    admin.workspace_settings("shop", routine_by="people")
    a = be.request_permission("Bash", {"command": f"sed -i 's/a/b/' {MAIN}/src/x.py"}, task_id=t["id"],
                              cwd=folder, own=True, resets=True)
    assert not _tasks(admin) and any(f"Permission #{a['id']} @here" in m["text"] for m in admin.messages("shop"))


def test_a_token_budget_is_the_architects_once_and_then_a_persons(admin, agent, hub):
    admin.create_workspace("shop", "mahi80/shop", policy={"max_tokens_per_task": 1000})
    arch = agent("shop-architect", "claude-code", ["plan", "orchestrate"], workspaces=["shop"])
    be = agent("shop-backend", "claude-code", ["code"], workspaces=["shop"])
    t = admin.create_task("shop", "Add CSV export", requires=["code"])
    be.claim(task_id=t["id"])
    be.record_run(t["id"], "work", 900, 200, 5, 0)           # 1100 > 1000: paused
    a = [x for x in admin.approvals("pending") if x["kind"] == "policy"][0]
    assert admin.task(t["id"])["status"] == "blocked" and a["detail"].startswith("for the architect: ")
    job = _tasks(admin)
    assert len(job) == 1 and "token_budget: allow gives it one more budget" in job[0]["detail"]
    assert _mine(hub) == 0                                   # it does not wait for a person
    with pytest.raises(Exception, match="403"):
        be.architect_permission(a["id"], True, "I need more")            # not the agent that used them up
    arch.claim(task_id=job[0]["id"])
    arch.architect_permission(a["id"], True, "on track: two of three files are done")
    assert admin.task(t["id"])["status"] == "claimed" and not admin.approvals("pending")
    assert admin.task(job[0]["id"])["status"] == "done"
    be.record_run(t["id"], "work", 900, 200, 5, 0)           # the second budget is used up too
    again = [x for x in admin.approvals("pending") if x["kind"] == "policy"][0]
    assert not again["detail"].startswith("for the architect: ") and len(_tasks(admin)) == 1    # a person's now
    with pytest.raises(Exception, match="403"):
        arch.architect_permission(again["id"], True, "once more")


def test_a_secret_is_never_the_architects(admin, agent):
    arch, be, _, t, _ = _project(admin, agent)
    leak = 'diff --git a/src/app.py b/src/app.py\n+++ b/src/app.py\n+password = "hunter2hunter2"\n'
    be.heartbeat(t["id"], diff=leak)
    a = [x for x in admin.approvals("pending") if x["kind"] == "policy"][0]
    assert not a["detail"].startswith("for the architect: ") and not _tasks(admin)
    with pytest.raises(Exception, match="403"):
        arch.architect_permission(a["id"], True, "it is only a default")


def test_a_request_nobody_answered_does_not_wait_for_you_for_good(admin, agent, hub, hub_app):
    """CardFlow's #257 stood under "Waiting for you" five hours after its task was merged."""
    arch, be, _, t, folder = _project(admin, agent)
    a = be.request_permission("Bash", {"command": "curl https://example.com/x"}, task_id=t["id"], cwd=folder, own=True)
    admin.run_recovery()
    assert _mine(hub) == 1
    hub_app.state.permission_keeps = 0
    admin.run_recovery()
    gone = [x for x in admin.approvals() if x["id"] == a["id"]][0]
    assert gone["status"] == "rejected" and "stopped waiting" in gone["reason"] and _mine(hub) == 0


def test_a_tech_lead_answers_routine_requests_beside_the_architect(admin, agent, hub):
    """A project with a tech lead: a routine request is for the FDE or the tech lead, whichever is free;
    the tech lead may answer it, not its own, and the tech lead's own goes to the forward deployed engineer."""
    arch, be, _, t, folder = _project(admin, agent)
    lead = agent("shop-techlead", "claude-code", ["review", "orchestrate", "role:techlead"], workspaces=["shop"])
    ask = {"command": f"sed -i 's/a/b/' {MAIN}/src/x.py"}
    a = be.request_permission("Bash", ask, task_id=t["id"], cwd=folder, own=True, resets=True)
    job = _tasks(admin)
    assert len(job) == 1 and job[0]["requires"] == ["orchestrate"]
    said = [m["text"] for m in admin.messages("shop") if f"Permission #{a['id']}" in m["text"]]
    assert "The project's forward deployed engineer or tech lead answers it" in said[0] and "@here" not in said[0]
    assert _mine(hub) == 0
    lead.claim(task_id=job[0]["id"])
    got = lead.architect_permission(a["id"], True, "the export needs that constant")
    assert got["status"] == "approved" and got["decided_by"] == "shop-techlead"

    ask = {"command": f"sed -i 's/c/d/' {MAIN}/src/y.py"}                            # what the tech lead asks itself
    own = lead.request_permission("Bash", ask, task_id=t["id"], cwd=folder, own=True, resets=True)
    theirs = [x for x in _tasks(admin) if f"Permission #{own['id']}" in x["title"]]
    assert theirs and theirs[0]["requires"] == ["plan"]
    with pytest.raises(Exception, match="403"):
        lead.architect_permission(own["id"], True, "mine")
    assert arch.architect_permission(own["id"], True, "fine")["decided_by"] == "shop-architect"


def test_a_tech_lead_is_asked_to_read_a_change_to_the_documents(admin, agent, hub):
    """A new version of a document mid-project: the FDE is asked what it changes, and the tech lead is
    named beside it, at the start and again before a person approves the proposal."""
    arch, be, _, t, folder = _project(admin, agent)
    agent("shop-techlead", "claude-code", ["review", "orchestrate", "role:techlead"], workspaces=["shop"])
    plan = admin.new_requirement("shop", "Checkout", "", workspace="shop")
    arch.claim(task_id=plan["id"])
    arch.submit_plan(plan["id"], "one task", [{"key": "api", "title": "Cart API", "requires": ["code"]}])
    admin.decide(next(a for a in admin.approvals("pending") if a["kind"] == "plan")["id"], True)
    brd = admin.add_artifact("Shop BRD", "brd", workspace="shop", text="# Shop\n\nOrders.\n")
    admin.propose_version(brd["id"], text="# Shop\n\nOrders and refunds.\n", summary="refunds")
    change = next(x for x in admin.tasks("shop") if x["kind"] == "change")
    opened = [m["text"] for m in admin.messages("shop") if f"#{change['id']} asks the forward deployed engineer" in m["text"]]  # noqa: E501
    assert opened and "@shop-techlead: read the new version too" in opened[-1]
    arch.claim(task_id=change["id"])
    arch.submit_change(change["id"], "refunds need a task",
                       [{"op": "add", "title": "Refunds API", "requires": ["code"]}])
    proposed = [m["text"] for m in admin.messages("shop")
                if m["text"].startswith(f"✏️ Change request #{change['id']}")]
    assert proposed and "@shop-techlead: before a person approves" in proposed[-1] and "@here" in proposed[-1]


def test_a_yes_after_the_agent_stopped_waiting_runs_the_task_again_with_it_allowed(admin, agent, hub, hub_app):
    """#224 asked to write its CI workflow, a protected path that is a person's to allow. Nobody was looking; its
    agent stopped waiting after a quarter of an hour and blocked the task, the request was withdrawn as "nobody
    answered in time" an hour later, and the two pull requests that needed CI waited on it for days (R14)."""
    _, be, _, t, folder = _project(admin, agent)
    ask = {"command": f"curl -o {folder}/x.json https://example.com/x.json"}
    a = be.request_permission("Bash", ask, task_id=t["id"], cwd=folder, own=True)
    assert a["status"] == "pending" and a["detail"].startswith("⚠️ critical")
    be.complete(t["id"], "Blocked: the permission request timed out after 900 seconds", status="blocked")
    # an hour on, the request is not withdrawn: the task waits for it, and people are told so once
    hub_app.state.permission_keeps = 0
    admin.run_recovery()
    admin.run_recovery()
    still = [x for x in admin.approvals() if x["id"] == a["id"]][0]
    assert still["status"] == "pending" and _mine(hub) == 1
    told = [m["text"] for m in admin.messages("shop") if "still waits for you" in m["text"]]
    assert len(told) == 1 and f"Task #{t['id']} stopped for it" in told[0]
    # a yes now: the task runs again, and what it asked is let through once, without asking anybody
    admin.decide_permission(a["id"], "allow_once")
    again = admin.task(t["id"])
    assert again["status"] in ("open", "claimed") and again["attempts"] == 0
    got = be.request_permission("Bash", ask, task_id=t["id"], cwd=folder, own=True)
    assert got["status"] == "approved" and f"answered permission #{a['id']} after the agent" in got["reason"]
    assert be.request_permission("Bash", ask, task_id=t["id"], cwd=folder, own=True)["status"] == "pending"
    # another task's agent asking the same is not let through by it
    t2 = be.claim(task_id=admin.create_task("shop", "Other", requires=["code"])["id"])
    assert be.request_permission("Bash", ask, task_id=t2["id"], cwd=folder, own=True)["status"] == "pending"


def test_a_request_whose_task_has_ended_is_withdrawn_as_before(admin, agent, hub, hub_app):
    _, be, _, t, folder = _project(admin, agent)
    a = be.request_permission("Bash", {"command": "curl https://example.com/x"}, task_id=t["id"], cwd=folder,
                              own=True)
    be.complete(t["id"], "done without it")
    hub_app.state.permission_keeps = 0
    admin.run_recovery()
    gone = [x for x in admin.approvals() if x["id"] == a["id"]][0]
    assert gone["status"] == "rejected" and "stopped waiting" in gone["reason"]
