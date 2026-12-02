"""Agent Q, the helper in the corner: her mood and her answers come from the board as it is."""

import time

from agentcollab import agentq

from .test_ui_home import signed_in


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


def test_she_reads_only_the_room_she_is_in(hub, admin):
    admin.create_workspace("shop", "mahi80/shop")
    mine = admin.create_task("shop", "Cart API")["id"]
    other = admin.create_task("general", "Elsewhere")["id"]
    c = signed_in(hub)
    assert c.get("/ui/q?room=shop").json()["mood"] == "resting"
    assert "Cart API" in c.get(f"/ui/q/ask?room=shop&text=%23{mine}").json()["reply"]
    assert c.get(f"/ui/q/ask?room=shop&text=%23{other}").json()["reply"] == f"I can't find task #{other}."
    assert "Elsewhere" in c.get(f"/ui/q/ask?text=%23{other}").json()["reply"]          # Home: every room
    assert httpx_status(hub) == 401                                                    # signed in only
    page = c.get("/?room=shop").text
    assert 'id="q"' in page and 'class="q-face"' in page and "/ui/q?room=" in page
    assert 'id="q-mute"' in page and 'id="q-mic"' in page and "speechSynthesis" in page      # her voice, and mute
    assert 'store.get("agentq.muted")' in page and "Neerja" in page


def httpx_status(hub):
    import httpx
    return httpx.get(f"{hub}/ui/q").status_code


def test_she_knows_what_has_waited_longest_and_why_a_task_is_stuck(hub, admin, agent):
    qwen = agent("qwen", "qwen-code", ["code"])
    admin.create_workspace("shop", "mahi80/shop")
    t = admin.create_task("shop", "Cart API")["id"]
    qwen.claim(task_id=t)
    qwen.complete(t, "tried twice\nCredit balance is too low", "blocked")
    qwen.request_approval("shop", "Merge PR #9")
    s = signed_in(hub).get("/ui/q?room=shop").json()
    assert s["oldest"]["action"] == "Merge PR #9" and s["oldest"]["room"] == "shop" and s["oldest"]["minutes"] == 0
    assert s["blocked"] == {str(t): "Credit balance is too low"} and s["mood"] == "worried"


def test_her_suggestions_stay_in_the_browser_and_can_be_turned_off(hub, admin):
    page = signed_in(hub).get("/?room=general").text
    assert 'id="q-nudge"' in page and 'id="q-hush"' in page and 'store.get("agentq.hush")' in page
    assert "nothing about your clicks" in page and "180000" in page          # one suggestion every three minutes
    assert page.index('<dialog id="modal">') < page.index('id="q-nudge"')     # her script finds the dialog
