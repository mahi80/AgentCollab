"""The left-hand side as a tree: each project with its overview, its board, its roles and the agents in each."""

from agentcollab import tree

from .test_ui_home import signed_in


def agent(name, role, ws="cardflow", kind="agent"):
    return {"name": name, "kind": kind, "roles": [], "capabilities": [f"role:{role}"], "workspaces": [ws],
            "status": "online"}


def task(i, status, role, claimed_by=None, kind="work", **kw):
    return {"id": i, "title": f"Task {i}", "status": status, "kind": kind, "requires": [f"role:{role}"],
            "claimed_by": claimed_by, "assignee": "any", "room": "cardflow", "updated_at": 0, **kw}


def test_a_project_rolls_its_team_up_by_role():
    team = [agent("be-1", "backend"), agent("be-2", "backend"), agent("ml", "ml"), agent("arch", "architect")]
    tasks = [task(1, "merged", "devops"), task(2, "claimed", "backend", "be-1"),
             task(3, "blocked", "backend", "be-2"), task(4, "open", "ml"),
             task(5, "review", "backend", ci_status="failure"),
             task(6, "done", "architect", kind="plan")]
    p = tree.project({"name": "cardflow"}, {"name": "cardflow", "stage": "build"}, tasks, team, 2,
                     {"build": "Build (parallel)"})
    assert [g["role"] for g in p["roles"]] == ["architect", "backend", "ml", "devops"]    # plan, build, then ship
    backend = p["roles"][1]
    assert [a["name"] for a in backend["members"]] == ["be-1", "be-2"] and backend["tasks"] == 3
    assert [t["id"] for t in backend["stuck"]] == [3, 5] and backend["line"] == "⛔ #3 blocked"   # red CI is stuck too
    assert p["roles"][2]["line"] == "next: #4 Task 4" and p["roles"][0]["line"] == "1 done"
    assert p["roles"][3]["members"] == [] and p["roles"][3]["line"] == "1 done"         # a role nobody has yet
    assert team[0]["doing"]["id"] == 2 and team[1]["stuck"]["id"] == 3                  # each agent's row
    assert (p["done"], p["total"], p["pct"], p["stuck"], p["waiting"]) == (2, 6, 33, 2, 2)
    assert p["stage_title"] == "Build (parallel)"


def test_rooms_agents_and_people_each_go_where_they_belong():
    rooms = [{"name": "cardflow", "workspace": "cardflow"}, {"name": "general", "workspace": None}]
    agents = [agent("be-1", "backend"), agent("spare", "qa", ws="elsewhere"),
              {"name": "mahi", "kind": "human", "roles": [], "capabilities": [], "workspaces": []}]
    t = tree.build(rooms, [{"name": "cardflow", "stage": ""}], [], agents, [{"room": "general"}], {})
    assert [p["workspace"] for p in t["projects"]] == ["cardflow"]
    assert t["plain"] == [{"name": "general", "waiting": 1}]
    assert [a["name"] for a in t["unassigned"]] == ["spare"] and [a["name"] for a in t["people"]] == ["mahi"]
    assert tree.role_of({"roles": [], "capabilities": ["plan"]}) == "architect" and tree.title("devops") == "DevOps"


def test_the_sidebar_tree_and_the_overview(hub, admin, agent):
    admin.create_workspace("cardflow", "mahi80/cardflow")
    be = agent("cardflow-backend", "claude-code", ["role:backend"], workspaces=["cardflow"])
    agent("spare", "qwen-code", ["role:qa"])
    t = admin.create_task("cardflow", "KYC extraction", requires=["role:backend"])["id"]
    stuck = admin.create_task("cardflow", "CIBIL mock", requires=["role:backend"])["id"]
    be.claim(task_id=stuck)
    be.complete(stuck, "Credit balance is too low", "blocked")
    c = signed_in(hub)
    page = c.get("/?room=cardflow&tab=overview").text
    side = page.split('<aside', 1)[1].split("</aside>", 1)[0]
    assert 'data-key="p:cardflow" open' in side and "📁 cardflow" in side and "0/2 done" in side
    assert '<a class="node active" href="/?room=cardflow&amp;tab=overview">' in side
    assert 'data-key="r:cardflow:backend"' in side and "⛔ #2 blocked" in side and "Backend’s tasks" in side
    assert 'href="/?room=cardflow&amp;tab=work#role=backend"' in side
    assert "Agents on no project" in side and side.index('data-agent="spare"') > side.index("Agents on no project")
    body = page.split('class="tabbody"', 1)[1]
    assert "Team by role" in body and "cardflow-backend" in body and "Credit balance is too low" in body
    assert 'class="ov-tile bad"' in body                                                  # one stuck
    work = c.get("/ui/panel/work?room=cardflow").text
    assert f'data-id="{t}" data-roles="backend"' in work and 'class="rolebar" hidden' in work
    assert ">Overview</a>" not in c.get("/ui/panel/work?room=general").text             # a room that is no project
    assert c.get("/ui/panel/overview?room=general").status_code == 404


def test_a_person_opens_the_pull_request_of_a_pushed_branch(hub, admin, agent):
    """The hub could not open #2's pull request (its token could not see the repo). Once it can, a person opens
    it from the task, without the agent redoing the work."""
    admin.create_workspace("cardflow", "mahi80/cardflow")
    be = agent("cardflow-backend", "claude-code", ["code"], workspaces=["cardflow"])
    t = admin.create_task("cardflow", "Skeleton", workspace="cardflow")["id"]
    be.claim(task_id=t)
    be.complete(t, "pushed; the hub could not open the pull request", "failed")
    c = signed_in(hub)
    card = c.get(f"/ui/task/{t}?room=cardflow").text
    assert f'hx-post="/ui/task/{t}/pr?room=cardflow' in card and "Open its pull request" in card
    page = c.post(f"/ui/task/{t}/pr?room=cardflow&back=work", headers={"HX-Request": "true"}).text
    after = admin.task(t)
    assert after["pr_number"] and after["status"] == "review" and after["claimed_by"] == "cardflow-backend"
    assert "Open its pull request" not in c.get(f"/ui/task/{t}?room=cardflow").text     # it has one now
    assert page.startswith('<div id="panel"')


def test_live_updates_change_only_what_changed(hub, admin):
    """Every update used to replace the whole panel, and it flickered. It is morphed now, and a card that changes
    column glides there."""
    t = admin.create_task("general", "Glide")["id"]
    page = signed_in(hub).get("/?room=general&tab=work").text
    assert "idiomorph-ext.min.js" in page and 'hx-ext="sse,morph"' in page
    # a live update morphs without a view transition: with one, every card on the board cross-faded at each
    # update (the flicker people still saw); a person's own move of a card keeps its glide
    assert 'hx-swap="morph:outerHTML"' in page and 'hx-swap="morph:innerHTML"' in page
    assert "transition:true" not in page.split("<script")[0]
    assert 'swap: "morph:outerHTML transition:true"' in page
    home = signed_in(hub).get("/").text
    assert 'id="home"' in home and 'hx-swap="morph:outerHTML"' in home
    assert f'id="card-{t}" style="view-transition-name: card-{t}"' in page
    assert "Idiomorph.defaults.callbacks.beforeAttributeUpdated" in page     # the tree's open folders stay open
