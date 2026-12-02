"""What a person should see before approving a plan: each task's checks, the order work runs in, the risks.

Everything flagged here is a fact the hub can check (a path the policy protects, a task with no scope, a large
budget), or what the architect itself wrote under its risks. Nothing is guessed from the wording of a task.
"""

from __future__ import annotations

import re

from .policy import _match

LARGE = 400          # changed lines: a task planned bigger than this is worth splitting
MANY_WAITS = 4       # a task that waits for this many others is where the work comes together


def waves(tasks: list[dict]) -> list[list[str]]:
    """The tasks in the order they can start: each wave waits only for the waves before it."""
    level: dict[str, int] = {}
    deps = {t["key"]: [d for d in t.get("depends_on") or [] if d != t["key"]] for t in tasks}

    def depth(key: str, seen: frozenset = frozenset()) -> int:
        if key in level:
            return level[key]
        if key in seen:              # a cycle: validate_plan refuses those; never loop here
            return 0
        level[key] = 1 + max((depth(d, seen | {key}) for d in deps.get(key, []) if d in deps), default=-1)
        return level[key]

    for t in tasks:
        depth(t["key"])
    out: list[list[str]] = [[] for _ in range(max(level.values(), default=-1) + 1)]
    for t in tasks:
        out[level[t["key"]]].append(t["key"])
    return out


def checks(t: dict, policy: dict) -> list[tuple[str, str]]:
    """(level, what) for one task: 'red' pauses for a person, 'amber' is worth a look, 'green' is covered."""
    out: list[tuple[str, str]] = []
    paths = [str(p) for p in t.get("paths") or []]
    for p in paths:
        if _match(p, policy["protected_paths"]):
            out.append(("red", f"Changes {p}, a protected path: its pull request waits for a person"))
        elif _match(p, policy["agent_config"]):
            out.append(("red", f"Changes {p}, which instructs agent CLIs: its pull request waits for a person"))
        elif _match(p, policy["dependency_files"]):
            out.append(("amber", f"Changes {p}: new dependencies need a reason"))
    if not paths:
        out.append(("amber", "No scope: it may change any file"))
    else:
        out.append(("green", f"Scoped to {len(paths)} path{'s' if len(paths) != 1 else ''}"))
    budget = t.get("budget")
    if not budget:
        out.append(("amber", "No size budget: nothing holds its size"))
    elif budget > LARGE:
        out.append(("amber", f"Large: about {budget} lines; worth splitting"))
    else:
        out.append(("green", f"Size budget about {budget} lines"))
    if paths and not any(re.search(r"(^|/)tests?(/|_)|_test\.|\.test\.|(^|/)test_", p) for p in paths):
        out.append(("amber", "No test file in its scope"))
    elif paths:
        out.append(("green", "Includes its tests"))
    waits = [d for d in t.get("depends_on") or []]
    if len(waits) >= MANY_WAITS:
        out.append(("amber", f"Waits for {len(waits)} tasks: the work comes together here"))
    order = {"red": 0, "amber": 1, "green": 2}
    return sorted(out, key=lambda x: order[x[0]])


def architect_risks(summary: str) -> tuple[str, list[str]]:
    """The summary without its risk list, and the risks the architect numbered: '(1) …', '1. …' or '- …'."""
    head, _, tail = (summary or "").partition("Risks and open questions:")
    if not tail:
        return summary or "", []
    items = [x.strip(" ;\n") for x in re.split(r"\s*(?:\(\d+\)|\n\s*\d+[.)]|\n\s*[-•])\s+", "\n" + tail) if x.strip()]
    return head.strip(), items


def _example(pattern: str) -> str:
    """A path a glob stands for, to ask whether another task's glob covers it."""
    return pattern.replace("**", "x/y").replace("*", "x")


def _covers(pattern: str, other: str) -> bool:
    return _match(_example(other), [pattern])


def overlaps(tasks: list[dict], wave_of: dict[str, int]) -> dict[str, list[tuple[str, str]]]:
    """Per task: a scope that covers many other tasks' files, and files it shares with a task running beside it."""
    out: dict[str, list[tuple[str, str]]] = {t["key"]: [] for t in tasks}
    for t in tasks:
        mine = [str(p) for p in t.get("paths") or []]
        covered = [o["key"] for o in tasks if o is not t
                   and any(_covers(p, q) for p in mine for q in o.get("paths") or [])]
        if len(covered) >= 3:
            out[t["key"]].append(("amber", f"Broad scope: it may change the files of {len(covered)} other tasks"))
        beside = [o["key"] for o in tasks if o is not t and wave_of.get(o["key"]) == wave_of.get(t["key"])
                  and any(_covers(p, q) or _covers(q, p) for p in mine for q in o.get("paths") or [])]
        if beside:
            out[t["key"]].append(("amber", f"Shares files with {', '.join(beside)}, which runs at the same time: "
                                           "their merges may conflict"))
    return out


def review(plan: dict, policy: dict) -> dict:
    """Everything the review page shows, worked out once."""
    tasks = plan.get("tasks") or []
    order = waves(tasks)
    wave_of = {k: i for i, w in enumerate(order) for k in w}
    extra = overlaps(tasks, wave_of)
    rank = {"red": 0, "amber": 1, "green": 2}
    rows = []
    for t in tasks:
        found = sorted(checks(t, policy) + extra[t["key"]], key=lambda x: rank[x[0]])
        worst = found[0][0] if found else "green"
        rows.append({**t, "checks": found, "worst": worst})
    summary, risks = architect_risks(plan.get("summary", ""))
    by_key = {r["key"]: r for r in rows}
    return {
        "rows": rows, "summary": summary, "risks": risks,
        "waves": [[by_key[k] for k in w] for w in order],
        "total": sum(t.get("budget") or 0 for t in tasks),
        "red": sum(1 for r in rows for c in r["checks"] if c[0] == "red"),
        "amber": sum(1 for r in rows for c in r["checks"] if c[0] == "amber") + len(risks)
                 + len(plan.get("skills_left_out") or []),
        "skills_left_out": plan.get("skills_left_out") or [],
        "team": plan.get("team") or [],
    }
