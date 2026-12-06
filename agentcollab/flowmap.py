"""A project's work as a map: one node per task, linked to the tasks that come next, and where each one is.

The board says which column a task is in. It does not say what a task waits on or what waits on it, and with two
hundred cards nobody sees the line through them. The map lays the tasks out by what they depend on, left to right,
so the line is what you look at; a node's colour is its state and its popup says which step it is at."""

from __future__ import annotations

NODE_W, NODE_H, GAP_X, GAP_Y, PAD = 208, 64, 64, 18, 16
# they belong to another task's node, or to no node at all (a consulting question): not on the map
SIDE = ("review", "fix", "permission", "cherry-pick", "consult")
STEPS = ("Planned", "Working", "Pull request", "CI", "Review", "Merged")
WORDS = {"waiting": "waits for the tasks before it", "ready": "ready: nobody has taken it yet",
         "working": "being worked on", "review": "in review", "stuck": "stuck", "done": "done"}


def state(t: dict, done: set[int], stalled: str | None = None) -> str:
    """One of waiting, ready, working, review, stuck, done: what a node's colour says."""
    s = t["status"]
    if s in ("done", "merged", "dropped"):
        return "done"
    if s in ("blocked", "failed") or stalled or t.get("ci_status") == "failure":
        return "stuck"
    if s in ("review", "mr_review", "changes_requested", "approved"):
        return "review"
    if s == "claimed":
        return "working"
    return "ready" if all(d in done for d in t.get("depends_on") or []) else "waiting"


def steps(t: dict) -> list[dict]:
    """The steps of a task's own way, each `past`, `on` (where it is now) or `next`; `stuck` marks trouble at the
    step it is on. A task with no pull request has the three steps it takes."""
    s, pr = t["status"], bool(t.get("pr_number"))
    at = {"open": 0, "claimed": 1, "mr_review": 4, "review": 4, "changes_requested": 4, "approved": 5}.get(s, 1)
    if s == "claimed" and pr:
        at = 3
    if s in ("review", "changes_requested") and t.get("ci_status") in ("pending", "failure", None) and pr:
        at = 3 if t.get("ci_status") != "success" and t.get("review_verdict") is None else 4
    if s in ("blocked", "failed"):
        at = 3 if pr else 1
    names = STEPS if pr or t.get("branch") else ("Planned", "Working", "Done")
    last = len(names) - 1
    if s in ("done", "merged", "dropped"):
        return [{"name": n, "at": "past"} for n in names]
    at = min(at, last)
    trouble = s in ("blocked", "failed") or t.get("ci_status") == "failure"
    return [{"name": n, "at": "past" if i < at else "on" if i == at else "next",
             "stuck": bool(trouble and i == at)} for i, n in enumerate(names)]


def layout(tasks: list[dict], stalled: dict[int, str] | None = None) -> dict:
    """Where each task's node goes. Columns by what a task depends on (a task stands right of everything it
    waits for); within a column, in the order of the tasks before them, so links cross as little as a simple
    pass can manage. Returns nodes (with x, y, state and its neighbours), links (as SVG paths) and the size."""
    stalled = stalled or {}
    shown = [t for t in tasks if t["kind"] not in SIDE and t["status"] != "dropped"]
    by_id = {t["id"]: t for t in shown}
    deps = {t["id"]: [d for d in t.get("depends_on") or [] if d in by_id] for t in shown}
    col: dict[int, int] = {}

    def column(tid: int, seen: tuple[int, ...] = ()) -> int:
        if tid not in col:
            col[tid] = 0 if tid in seen else 1 + max((column(d, (*seen, tid)) for d in deps[tid]), default=-1)
        return col[tid]

    for t in shown:
        column(t["id"])
    done = {t["id"] for t in tasks if t["status"] in ("done", "merged", "dropped")}
    rows: dict[int, float] = {}
    nodes = []
    for c in range(max(col.values(), default=-1) + 1):
        here = [t for t in shown if col[t["id"]] == c]
        here.sort(key=lambda t: (sum(rows.get(d, 0) for d in deps[t["id"]]) / len(deps[t["id"]])
                                 if deps[t["id"]] else float(len(rows)), t["id"]))
        for r, t in enumerate(here):
            rows[t["id"]] = r
            what = state(t, done, stalled.get(t["id"]))
            nodes.append({"id": t["id"], "title": t["title"], "kind": t["kind"], "state": what,
                          "word": stalled.get(t["id"]) or WORDS[what],
                          "who": t.get("claimed_by") or (
                              t["assignee"] if t.get("assignee") not in (None, "any") else ""),
                          "pr": t.get("pr_number"), "x": PAD + c * (NODE_W + GAP_X), "y": PAD + r * (NODE_H + GAP_Y),
                          "after": deps[t["id"]],
                          "then": [o["id"] for o in shown if t["id"] in deps[o["id"]]]})
    at = {n["id"]: n for n in nodes}
    links = []
    for n in nodes:
        for d in n["after"]:
            a, b = at[d], n
            x1, y1, x2, y2 = a["x"] + NODE_W, a["y"] + NODE_H / 2, b["x"], b["y"] + NODE_H / 2
            mid = (x1 + x2) / 2
            links.append({"d": f"M{x1:.0f},{y1:.0f} C{mid:.0f},{y1:.0f} {mid:.0f},{y2:.0f} {x2:.0f},{y2:.0f}",
                          "done": a["state"] == "done", "from": d, "to": n["id"]})
    count: dict[str, int] = {}
    for n in nodes:
        count[n["state"]] = count.get(n["state"], 0) + 1
    return {"nodes": nodes, "links": links, "count": count, "w": NODE_W, "h": NODE_H,
            "width": max((n["x"] for n in nodes), default=0) + NODE_W + PAD,
            "height": max((n["y"] for n in nodes), default=0) + NODE_H + PAD}
