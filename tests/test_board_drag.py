"""Drag and drop on the Work tab's board: a card dropped on another column, on an agent of the team, or in a new
place in To do. The hub decides each move; a move it refuses leaves the card where it was and says why."""

import httpx

from agentcollab.ui import lanes, move

from .test_ui_home import HX, signed_in


def test_what_each_column_means_for_a_dragged_card():
    open_, claimed = {"status": "open"}, {"status": "claimed", "claimed_by": "qwen"}
    blocked, blocked_pr = {"status": "blocked", "claimed_by": "qwen"}, {"status": "blocked", "pr_number": 7}
    review = {"status": "review", "pr_number": 7}
    assert move(open_, "blocked")[0] == "pause" and move(claimed, "blocked")[0] == "pause"
    assert move(blocked, "todo") == ("reopen", "") and move(claimed, "todo") == ("reopen", "")
    assert move(blocked, "doing")[0] == "resume" and move(blocked_pr, "doing")[0] == "resume"
    assert "pull request is open" in move(blocked_pr, "todo")          # its review state is kept: resume instead
    assert "drag the card onto an agent" in move(open_, "doing")
    assert "puts its work up for review" in move(open_, "review")
    assert "merged" in move(review, "done") and "Request changes" in move(review, "todo")
    assert "already there" in move(open_, "todo")


def test_to_do_is_taken_in_the_order_a_person_dragged_it_into(hub, admin, agent):
    qwen = agent("qwen", "qwen-code", ["role:backend"])
    admin.create_workspace("shop", "mahi80/shop")
    a, b, c = (admin.create_task("shop", f"Task {n}", requires=["role:backend"])["id"] for n in "abc")
    board = signed_in(hub)
    assert board.post("/ui/board/order?room=shop", data={"ids": f"{c},{a},{b}"}).status_code == 403   # htmx only
    page = board.post("/ui/board/order?room=shop", data={"ids": f"{c},{a},{b}"}, headers=HX).text
    todo = page.split('data-lane="todo"', 1)[1].split('data-lane="', 1)[0]
    assert todo.index(f'data-id="{c}"') < todo.index(f'data-id="{a}"') < todo.index(f'data-id="{b}"')
    late = admin.create_task("shop", "Task d", requires=["role:backend"])["id"]       # nobody ordered it: last
    assert [t["id"] for t in lanes(admin.tasks(room="shop"))["todo"]] == [c, a, b, late]
    assert qwen.claim(room="shop")["id"] == c                       # the agent takes the first one
    page = board.post("/ui/board/order?room=shop", data={"ids": f"{a},{c}"}, headers=HX).text
    assert f"task {c} is claimed: only tasks in To do are put in order" in page


def test_only_a_person_who_may_hand_out_work_puts_it_in_order(hub, admin, agent):
    qwen = agent("qwen", "qwen-code", ["role:backend"])
    t = admin.create_task("general", "Task", requires=["role:backend"])["id"]
    r = httpx.post(f"{hub}/api/tasks/order", json={"task_ids": [t]}, headers={"X-Agent-Token": qwen.token})
    assert r.status_code == 403 and "only a person" in r.text
    r = httpx.post(f"{hub}/api/tasks/order", json={"task_ids": [t, t]}, headers={"X-Agent-Token": admin.token})
    assert r.status_code == 422


def test_dropping_a_card_on_another_column(hub, admin, agent):
    qwen = agent("qwen", "qwen-code", ["role:backend"])
    t = admin.create_task("general", "Login page", requires=["role:backend"])["id"]
    board = signed_in(hub)
    drop = lambda to: board.post(f"/ui/task/{t}/move?room=general&to={to}", headers=HX).text   # noqa: E731

    page = drop("done")                                                     # refused: it stays, and says why
    assert f"#{t} stays where it is: a task is done when its review, CI and your approval have merged it" in page
    assert admin.task(t)["status"] == "open"
    drop("blocked")
    assert admin.task(t)["status"] == "blocked"                         # paused
    drop("todo")
    assert admin.task(t)["status"] == "open"                            # reopened, attempts from zero
    qwen.claim(task_id=t)
    drop("blocked")
    assert admin.task(t)["status"] == "blocked"
    drop("doing")
    assert admin.task(t)["status"] == "claimed" and admin.task(t)["claimed_by"] == "qwen"   # resumed
    drop("todo")
    back = admin.task(t)
    assert back["status"] == "open" and not back["claimed_by"]               # taken back from the agent


def test_dropping_a_card_on_an_agent_gives_it_to_them(hub, admin, agent):
    agent("qwen", "qwen-code", ["role:backend"])
    t = admin.create_task("general", "Cart API", requires=["role:backend"])["id"]
    board = signed_in(hub)
    board.post(f"/ui/task/{t}/assign?room=general&agent=qwen", headers=HX)
    assert admin.task(t)["assignee"] == "qwen"
    page = board.post(f"/ui/task/{t}/assign?room=general&agent=nobody", headers=HX).text
    assert "no agent" in page and admin.task(t)["assignee"] == "qwen"


def test_the_board_marks_cards_and_drop_targets(hub, admin):
    admin.create_task("general", "Draggable")
    page = signed_in(hub).get("/?room=general&tab=work").text
    assert 'class="strip" draggable="true" data-id=' in page and 'data-lane="todo"' in page
    assert 'data-room="general"' in page and 'document.addEventListener("drop"' in page
    assert 'document.body.classList.contains("dragging")' in page          # no redraw under a card in flight
