"""The left-hand side as a tree: each project with its overview, its board, its roles and the agents in each."""

from agentcollab import tree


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


