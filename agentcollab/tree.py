"""The left-hand side as a tree: each project, its overview, its roles and the agents in each role.

A project closed still says what matters: its stage, how far it is, what waits for you and what is stuck. Open, it
shows the team by role, and each role says in one line what it is doing. Rooms that are not projects, agents that are
on no project and people come after.
"""

from __future__ import annotations

STUCK = ("blocked", "failed")
FINISHED = ("done", "merged", "dropped")
REVIEW = ("mr_review", "review", "changes_requested", "approved")
# the order roles are shown in: who plans first, then who builds, then who checks and ships
ORDER = ("architect", "techlead", "backend", "integration", "ml", "data", "dba", "frontend", "mobile", "ux", "qa",
         "perf", "reviewer",
         "secops", "iam", "devops", "cloud", "network", "writer")
TITLES = {"techlead": "Tech lead", "ml": "ML", "qa": "QA", "ux": "UX", "dba": "DBA", "iam": "IAM",
          "secops": "SecOps", "devops": "DevOps", "perf": "Performance"}
ABLE = {"plan": "architect", "orchestrate": "architect", "review": "reviewer", "test": "qa", "code": "backend"}


def role_of(agent: dict) -> str:
    """An agent's main role: the first it names, else what its capabilities say it does."""
    roles = list(agent.get("roles") or [])
    roles += [c.removeprefix("role:") for c in agent.get("capabilities") or [] if c.startswith("role:")]
    if roles:
        return roles[0]
    return next((ABLE[c] for c in agent.get("capabilities") or [] if c in ABLE), "other")


def title(role: str) -> str:
    return TITLES.get(role, role.capitalize())


def _roles_of_task(t: dict) -> set[str]:
    return {r.removeprefix("role:") for r in t.get("requires") or [] if r.startswith("role:")}


def roles_of_task(t: dict, holder_role: str | None = None) -> list[str]:
    """Which roles a task is for: what it requires, and the role of the agent that holds it."""
    out = _roles_of_task(t)
    if holder_role:
        out.add(holder_role)
    return sorted(out)


def _line(group: dict) -> str:
    """What a role is doing, in a few words."""
    if group["stuck"]:
        t = group["stuck"][0]
        return f"⛔ #{t['id']} {t['status']}"
    if group["doing"]:
        return " · ".join(f"#{t['id']} {t['title']}" for t in group["doing"][:2])
    if group["review"]:
        return f"#{group['review'][0]['id']} in review"
    if group["todo"]:
        t = group["todo"][0]
        return f"next: #{t['id']} {t['title']}"
    if group["done"]:
        return f"{len(group['done'])} done"
    return "idle"


def project(room: dict, ws: dict, tasks: list[dict], members: list[dict], waiting: int,
            stage_titles: dict[str, str]) -> dict:
    """One project as the tree shows it."""
    work = [t for t in tasks if t["kind"] != "review"]
    held_by = {a["name"]: role_of(a) for a in members}
    groups: dict[str, dict] = {}

    def group(role: str) -> dict:
        return groups.setdefault(role, {"role": role, "title": title(role), "members": [], "doing": [], "stuck": [],
                                        "review": [], "todo": [], "done": [], "tasks": 0})
    for a in members:
        group(held_by[a["name"]])["members"].append(a)
    for t in work:
        holder = held_by.get(t.get("claimed_by") or "") or held_by.get(t.get("assignee") or "")
        if t["kind"] == "plan":
            roles = ["architect"]
        else:
            roles = roles_of_task(t, holder) or ([holder] if holder else [])
        for r in roles:
            if r not in groups and not members:
                continue                    # nobody on the project yet: no role rows made up from tasks
            g = group(r)
            g["tasks"] += 1
            if t["status"] in STUCK or t.get("ci_status") == "failure" and t["status"] not in FINISHED:
                g["stuck"].append(t)
            elif t["status"] == "claimed":
                g["doing"].append(t)
            elif t["status"] in REVIEW:
                g["review"].append(t)
            elif t["status"] == "open":
                g["todo"].append(t)
            elif t["status"] in FINISHED:
                g["done"].append(t)
    for a in members:       # what each agent is on, for its row
        a["doing"] = next((t for t in work if t.get("claimed_by") == a["name"] and t["status"] == "claimed"), None)
        a["stuck"] = next((t for t in work if t.get("claimed_by") == a["name"] and t["status"] in STUCK), None)
    roles = sorted(groups.values(), key=lambda g: (ORDER.index(g["role"]) if g["role"] in ORDER else len(ORDER),
                                                   g["role"]))
    for g in roles:
        g["line"] = _line(g)
    done = sum(1 for t in work if t["status"] in FINISHED)
    stuck = sum(len(g["stuck"]) for g in roles) if roles else sum(
        1 for t in work if t["status"] in STUCK or (t.get("ci_status") == "failure" and t["status"] not in FINISHED))
    return {"room": room["name"], "workspace": ws["name"], "stage": ws.get("stage") or "",
            "stage_title": stage_titles.get(ws.get("stage") or "", ""), "done": done, "total": len(work),
            "pct": round(100 * done / len(work)) if work else 0, "waiting": waiting, "stuck": stuck,
            "working": sum(1 for t in work if t["status"] == "claimed"), "roles": roles,
            "members": len(members)}


def build(rooms: list[dict], workspaces: list[dict], tasks: list[dict], agents: list[dict], needs: list[dict],
          stage_titles: dict[str, str]) -> dict:
    """Everything the left-hand side shows: projects with their teams, other rooms, agents on no project, people."""
    ws_by = {w["name"]: w for w in workspaces}
    by_room: dict[str, list[dict]] = {}
    for t in tasks:
        by_room.setdefault(t["room"], []).append(t)
    waits: dict[str, int] = {}
    for a in needs:
        waits[a["room"]] = waits.get(a["room"], 0) + 1
    bots = [a for a in agents if a["kind"] == "agent"]
    placed: set[str] = set()
    projects, plain = [], []
    for r in rooms:
        ws = ws_by.get(r["workspace"] or "")
        if not ws:
            plain.append({"name": r["name"], "waiting": waits.get(r["name"], 0)})
            continue
        members = [a for a in bots if ws["name"] in (a.get("workspaces") or [])]
        placed.update(a["name"] for a in members)
        projects.append(project(r, ws, by_room.get(r["name"], []), members, waits.get(r["name"], 0), stage_titles))
    return {"projects": projects, "plain": plain,
            "unassigned": [a for a in bots if a["name"] not in placed],
            "people": [a for a in agents if a["kind"] == "human"]}
