"""Drag and drop on the Work tab's board: a card dropped on another column, on an agent of the team, or in a new
place in To do. The hub decides each move; a move it refuses leaves the card where it was and says why."""

import httpx

from agentcollab.ui import move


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


def test_only_a_person_who_may_hand_out_work_puts_it_in_order(hub, admin, agent):
    qwen = agent("qwen", "qwen-code", ["role:backend"])
    t = admin.create_task("general", "Task", requires=["role:backend"])["id"]
    r = httpx.post(f"{hub}/api/tasks/order", json={"task_ids": [t]}, headers={"X-Agent-Token": qwen.token})
    assert r.status_code == 403 and "only a person" in r.text
    r = httpx.post(f"{hub}/api/tasks/order", json={"task_ids": [t, t]}, headers={"X-Agent-Token": admin.token})
    assert r.status_code == 422


