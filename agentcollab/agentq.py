"""Agent Q: the helper in the corner of the web UI who says what is going on.

She reads the board as it is (tasks, what waits for a person, CI) and answers in plain words. No model is asked, so
she costs no tokens and is never wrong about what the hub knows. Her mood is what the board says: worried when
something is stuck, waving when something waits for you, happy when work moves, cheering when something merged.
"""

from __future__ import annotations

import re
import time

STUCK = ("blocked", "failed")
MOVING = ("claimed", "mr_review", "review", "changes_requested", "approved")
FINISHED = ("done", "merged")
RECENT = 6 * 3600          # "just merged": within the last six hours
HELP = ("Ask me: what's going on? · what's stuck? · what needs me? · who's working? · how's the plan? · "
        "tell me about #12")


def look(tasks: list[dict], waiting: list[dict], now: float | None = None) -> dict:
    """What the board says right now, in the counts and lists Agent Q talks about."""
    now = now or time.time()
    work = [t for t in tasks if t["kind"] not in ("review",)]
    stuck = [t for t in work if t["status"] in STUCK or t.get("stalled")]   # stalled: approved, and nobody merges
    red = [t for t in work if t.get("ci_status") == "failure" and t["status"] not in FINISHED + ("dropped",)]
    working = [t for t in work if t["status"] == "claimed" and t.get("claimed_by")]
    merged = [t for t in work if t["status"] in FINISHED and now - (t.get("updated_at") or 0) < RECENT]
    todo = [t for t in work if t["status"] == "open"]
    in_review = [t for t in work if t["status"] in ("mr_review", "review", "changes_requested", "approved")
                 and not t.get("stalled")]
    done = [t for t in work if t["status"] in FINISHED]
    if stuck or red:
        mood = "worried"
    elif waiting:
        mood = "waving"
    elif merged and not working:
        mood = "cheering"
    elif working or in_review:
        mood = "happy"
    else:
        mood = "resting"
    return {"mood": mood, "stuck": stuck, "red": red, "working": working, "merged": merged, "todo": todo,
            "review": in_review, "done": done, "total": len(work), "waiting": waiting}


def _n(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def _ids(tasks: list[dict], n: int = 3) -> str:
    shown = ", ".join(f"#{t['id']} {t['title']}" for t in tasks[:n])
    return shown + (f" and {len(tasks) - n} more" if len(tasks) > n else "")


def headline(s: dict) -> str:
    """One line for the bubble beside her: the most important thing first."""
    if s["stuck"]:
        return f"Uh-oh, {_n(len(s['stuck']), 'task')} stuck: {_ids(s['stuck'], 2)}."
    if s["red"]:
        return f"CI is red on {_ids(s['red'], 2)}."
    if s["waiting"]:
        return f"{_n(len(s['waiting']), 'thing')} waiting for you: {s['waiting'][0]['action']}"
    if s["working"]:
        names = sorted({t["claimed_by"] for t in s["working"]})
        return f"All good! {', '.join(names)} {'is' if len(names) == 1 else 'are'} working. " \
               f"{len(s['done'])} of {s['total']} done."
    if s["merged"]:
        return f"Yay, {_ids(s['merged'], 2)} merged!"
    if s["total"]:
        return f"{len(s['done'])} of {s['total']} done. Nobody is working right now."
    return "Nothing going on yet. Add a task and I'll keep an eye on it."


def status(s: dict) -> str:
    parts = [f"{len(s['done'])} of {s['total']} tasks done" if s["total"] else "No tasks yet"]
    for key, word in (("working", "in progress"), ("review", "in review"), ("todo", "to do"), ("stuck", "stuck")):
        if s[key]:
            parts.append(f"{len(s[key])} {word}")
    lines = [", ".join(parts) + "."]
    if s["stuck"] or s["red"] or s["waiting"]:
        lines.append(worries(s))
    if s["working"]:
        lines.append(who(s))
    return "\n".join(lines)


def worries(s: dict) -> str:
    lines = []
    for t in s["stuck"][:5]:
        why = (t.get("result") or "").strip().splitlines()
        if t.get("stalled"):
            lines.append(f"⛔ #{t['id']} {t['title']} is approved and its pull request is still open: "
                         f"{t['stalled'][:160]}")
            continue
        lines.append(f"⛔ #{t['id']} {t['title']} is {t['status']}" + (f": {why[-1][:160]}" if why else "."))
    for t in s["red"][:5]:
        pr = f" (PR #{t['pr_number']})" if t.get("pr_number") else ""
        lines.append(f"❌ CI failed on #{t['id']} {t['title']}{pr}")
    if s["waiting"]:
        lines.append(needs(s))
    return "\n".join(lines) or "Nothing is stuck. 😊"


def needs(s: dict) -> str:
    if not s["waiting"]:
        return "Nothing waits for you right now. ☕"
    lines = [f"🔔 {_n(len(s['waiting']), 'thing')} waiting for you:"]
    lines += [f"• {a['action']}" + (f" (#{a['task_id']})" if a.get("task_id") else "") for a in s["waiting"][:5]]
    if len(s["waiting"]) > 5:
        lines.append(f"• and {len(s['waiting']) - 5} more, under 🔔 Needs you")
    return "\n".join(lines)


def who(s: dict) -> str:
    if not s["working"]:
        return "Nobody is working right now."
    return "\n".join(f"🛠️ {t['claimed_by']} is on #{t['id']} {t['title']}" for t in s["working"][:8])


def one(t: dict) -> str:
    lines = [f"#{t['id']} {t['title']}: {t['status'].replace('_', ' ')}"]
    if t.get("claimed_by"):
        lines.append(f"Held by {t['claimed_by']}.")
    if t.get("pr_number"):
        lines.append(f"PR #{t['pr_number']}" + (f", CI {t['ci_status']}" if t.get("ci_status") else "") + ".")
    if t.get("budget"):
        lines.append(f"Planned at about {t['budget']} lines.")
    progress = [x for x in (t.get("progress") or "").splitlines() if x.strip()]
    if progress:
        lines.append("Latest: " + re.sub(r"^\[[^\]]*\]\s*", "", progress[-1])[:200])
    if t["status"] in STUCK and (t.get("result") or "").strip():
        lines.append("Why: " + t["result"].strip().splitlines()[-1][:200])
    return "\n".join(lines)


def plan(s: dict) -> str:
    if not s["total"]:
        return "There's no plan here yet."
    pct = round(100 * len(s["done"]) / s["total"])
    bar = "▰" * (pct // 10) + "▱" * (10 - pct // 10)
    return f"{bar} {pct}%\n{len(s['done'])} done, {len(s['review'])} in review, {len(s['working'])} in progress, " \
           f"{len(s['todo'])} to do" + (f", {len(s['stuck'])} stuck" if s["stuck"] else "") + "."


def answer(text: str, s: dict, task_of=None) -> str:
    """Her reply to what a person typed. task_of(id) finds a task the board does not show."""
    q = text.lower().strip()
    m = re.search(r"#?\b(\d{1,7})\b", q)
    if m and ("#" in q or "task" in q or q.isdigit()):
        tid = int(m.group(1))
        t = next((x for x in s["stuck"] + s["working"] + s["review"] + s["todo"] + s["done"] if x["id"] == tid),
                 None) or (task_of(tid) if task_of else None)
        return one(t) if t else f"I can't find task #{tid}."
    if re.search(r"\b(hi|hello|hey|namaste)\b", q):
        return f"Hi! 👋 {headline(s)}"
    if re.search(r"stuck|block|fail|wrong|problem|issue|error|red|broken", q):
        return worries(s)
    if re.search(r"\bme\b|need|wait|approv|pending|answer|decide", q):
        return needs(s)
    if re.search(r"who|working|agent|busy|doing", q):
        return who(s)
    if re.search(r"plan|progress|how far|percent|%|done|left|remaining", q):
        return plan(s)
    if re.search(r"merge|ship|finish", q):
        return f"Merged lately: {_ids(s['merged'], 5)}." if s["merged"] else "Nothing merged in the last few hours."
    if re.search(r"help|what can|\?$|^$", q) and not re.search(r"going on|status|update|happen", q):
        return HELP if re.search(r"help|what can", q) or not q else status(s)
    return status(s)
