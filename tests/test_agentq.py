"""Agent Q, the helper in the corner: her mood and her answers come from the board as it is."""

import time

from agentcollab import agentq


def task(i, status="open", **kw):
    return {"id": i, "title": f"Task {i}", "status": status, "kind": "work", "updated_at": time.time(), **kw}


def test_her_mood_is_what_the_board_says():
    assert agentq.look([], [])["mood"] == "resting"
    assert agentq.look([task(1)], [])["mood"] == "resting"                        # nothing moving
    assert agentq.look([task(1, "claimed", claimed_by="qwen")], [])["mood"] == "happy"
    assert agentq.look([task(1, "merged")], [])["mood"] == "cheering"
    assert agentq.look([task(1, "claimed", claimed_by="qwen")], [{"action": "Approve plan"}])["mood"] == "waving"
    assert agentq.look([task(1, "blocked"), task(2, "merged")], [{"action": "x"}])["mood"] == "worried"
    assert agentq.look([task(1, "review", ci_status="failure")], [])["mood"] == "worried"
    old = task(1, "merged", updated_at=time.time() - 86400)
    assert agentq.look([old], [])["mood"] == "resting"                            # merged yesterday: no party


def test_her_answers():
    board = [task(1, "blocked", result="tried 5 times\nCredit balance is too low"),
             task(2, "claimed", claimed_by="qwen", progress="[10:01] wrote the API\n[10:05] tests pass", budget=120),
             task(3), task(4, "merged")]
    s = agentq.look(board, [{"action": "Merge PR #9", "task_id": 4}])
    assert "1 task stuck: #1 Task 1" in agentq.headline(s)
    assert "Credit balance is too low" in agentq.answer("what's stuck?", s)
    assert "Merge PR #9 (#4)" in agentq.answer("what needs me", s)
    assert "qwen is on #2 Task 2" in agentq.answer("who is working?", s)
    one = agentq.answer("tell me about #2", s)
    assert "#2 Task 2: claimed" in one and "Latest: tests pass" in one and "about 120 lines" in one
    assert agentq.answer("#77", s) == "I can't find task #77."
    assert agentq.answer("#77", s, lambda i: task(77, "done")).startswith("#77 Task 77: done")
    assert "25%" in agentq.answer("how's the plan", s)
    assert "1 of 4 tasks done" in agentq.answer("what's going on?", s)
    assert agentq.answer("help", s) == agentq.HELP
    assert agentq.answer("hello", s).startswith("Hi! 👋")


def httpx_status(hub):
    import httpx
    return httpx.get(f"{hub}/ui/q").status_code


