"""Work that waited on nobody. Each of these left a CardFlow task or pull request standing with no agent on it
and no question in front of a person: the board said "stuck", and nothing was going to move it."""

import pytest

from agentcollab.policy import DEFAULT_POLICY


def _pr(admin, agent, policy=None):
    admin.create_workspace("app", "mahi80/app", merge_by="agents", policy=policy)
    author = agent("claude-code", "claude-code", ["code"], workspaces=["app"])
    reviewer = agent("qoder", "qoder-cli", ["review"], workspaces=["app"])
    t = admin.create_task("app", "Add CSV export", requires=["code"])
    branch = author.claim(task_id=t["id"])["branch"]
    author.open_pr(t["id"], body="adds /export")
    return author, reviewer, t, branch


def _fixes(admin, why="CI failure"):
    return [x for x in admin.tasks() if x["kind"] == "fix" and why in x["title"]]


def test_ci_that_fails_again_on_the_fixs_commit_gets_another_fix(admin, agent, fake_github):
    """CardFlow's PR #8: CI failed, the fix was pushed, CI failed on that commit too. The hub compared CI's
    verdict alone ("failure" then, "failure" now: no news), so the pull request stayed red with nobody on it."""
    author, _, t, branch = _pr(admin, agent)
    fake_github.ci[branch] = "failure"
    admin.run_recovery()
    first = _fixes(admin)
    assert len(first) == 1 and "failed on commit 0000001a" in first[0]["detail"]
    admin.run_recovery()
    assert len(_fixes(admin)) == 1                           # the same commit: nothing new
    author.claim(task_id=first[0]["id"])
    head = fake_github.push(1)                               # the fix is pushed; CI fails on it too
    author.complete(first[0]["id"], "fixed the lint error")
    admin.run_recovery()
    again = [x for x in _fixes(admin) if x["status"] == "open"]
    assert len(again) == 1 and f"failed on commit {head[:8]}" in again[0]["detail"]
    assert admin.task(t["id"])["ci_sha"] == head
    said = [m["text"] for m in admin.messages("app") if "CI / quality gate failed on PR #1" in m["text"]]
    assert len(said) == 2                                    # each failing commit is said once


def test_a_ci_failure_waits_for_the_fix_under_way_and_is_not_forgotten(admin, agent, fake_github):
    """CI fails while a fix for the review's findings is being worked on: what that fix pushes is checked again.
    If it ends without a push, the failure is still there, and it gets its own fix then."""
    author, reviewer, t, branch = _pr(admin, agent)
    review = [x for x in admin.tasks() if x["kind"] == "review"][0]
    reviewer.claim(task_id=review["id"])
    reviewer.diff(review["id"])
    reviewer.review(review["id"], "changes", "x.py:1 prints the secret")
    changes = _fixes(admin, "review changes")[0]
    author.claim(task_id=changes["id"])
    fake_github.ci[branch] = "failure"
    admin.run_recovery()
    assert _fixes(admin) == []                               # one fix at a time on a pull request
    author.complete(changes["id"], "could not: (no changes were made)", "blocked")
    admin.run_recovery()
    assert len(_fixes(admin)) == 1 and _fixes(admin)[0]["status"] == "open"
    admin.run_recovery()
    assert len(_fixes(admin)) == 1                           # one fix for a failing commit, not one each look


def test_an_agent_paused_for_its_tokens_may_finish_what_it_is_doing(admin, agent, fake_github):
    """CardFlow's #145, #154 and #159: the budget pause came as the run ended, the agent pushed its fix, and its
    "done" was kept back. The pull request was never sent back to review, and the task stayed held by an agent
    that had moved on until the hub said it "stopped responding" and gave the same work out again."""
    author, reviewer, t, _ = _pr(admin, agent, policy={"max_tokens_per_task": 1000})
    review = [x for x in admin.tasks() if x["kind"] == "review"][0]
    reviewer.claim(task_id=review["id"])
    reviewer.diff(review["id"])
    reviewer.review(review["id"], "changes", "x.py:1 prints the secret")
    fix = _fixes(admin, "review changes")[0]
    author.claim(task_id=fix["id"])
    author.record_run(fix["id"], "fix", 900, 200, 5, 0)      # over its budget: paused as the run ends
    assert admin.task(fix["id"])["status"] == "blocked"
    pause = [a for a in admin.approvals("pending") if a["kind"] == "policy"]
    assert len(pause) == 1
    said = [m["text"] for m in admin.messages("app") if "paused task" in m["text"]][-1]
    assert "approve to give it one more budget, reject to leave it stopped" in said
    done = author.complete(fix["id"], "removed the print; tests pass")
    assert done["status"] == "done"                          # it ends, as it would have
    assert admin.task(t["id"])["status"] == "review"         # and its pull request is reviewed again
    assert [x for x in admin.tasks() if x["kind"] == "review" and x["status"] == "open"]
    assert not [a for a in admin.approvals("pending") if a["kind"] == "policy"]     # nothing left to answer
    assert admin.approval(pause[0]["id"])["status"] != "pending"    # the question was withdrawn with the reason
    assert admin.task(fix["id"])["status"] == "done"


def test_one_more_budget_is_one_more_budget(admin, agent):
    """Approve used to switch the limit off for that task for good: the one button that moved things on also
    removed the guard. It gives the task another budget now, and Reject leaves it stopped."""
    admin.create_workspace("app", "mahi80/app", policy={"max_tokens_per_task": 1000})
    dev = agent("qwen", "qwen-code", ["code"], workspaces=["app"])
    t = admin.create_task("app", "loop-prone")
    dev.claim()
    dev.record_run(t["id"], "work", 900, 200, 5, 1)
    assert admin.task(t["id"])["status"] == "blocked"
    # its attempt did not finish: another attempt is what the pause is about, so it waits for a person
    kept = dev.complete(t["id"], "exit 1: the tests fail", "open")
    assert kept["status"] == "blocked" and kept["claimed_by"] is None
    first = [a for a in admin.approvals("pending") if a["kind"] == "policy"]
    assert len(first) == 1
    admin.decide(first[0]["id"], True)
    again = admin.task(t["id"])
    assert again["status"] == "open" and not again["policy_override"] and again["violations"] == []
    dev.claim(task_id=t["id"])
    dev.record_run(t["id"], "work", 300, 100, 5, 0)          # within the new budget
    assert admin.task(t["id"])["status"] == "claimed"
    dev.record_run(t["id"], "work", 600, 100, 5, 1)          # and over it again: the limit is still there
    assert admin.task(t["id"])["status"] == "blocked"
    second = [a for a in admin.approvals("pending") if a["kind"] == "policy"]
    assert len(second) == 1 and second[0]["id"] != first[0]["id"]
    admin.decide(second[0]["id"], False, "it is looping")
    stopped = admin.task(t["id"])
    assert stopped["status"] == "blocked" and stopped["claimed_by"] is None
    assert "it had used its token budget" in stopped["result"]
    assert not [m for m in admin.messages("app") if "undo the flagged changes" in m["text"]]
    # a person reopens it: a new budget, and the old finding goes with it
    admin.complete(t["id"], "split in two", status="open")
    assert admin.task(t["id"])["violations"] == []
    assert DEFAULT_POLICY["max_tokens_per_task"] == 5_000_000


def test_a_pause_about_what_was_changed_still_waits_for_a_person(admin, agent):
    """Only a pause for tokens lets the attempt end. One about the change itself (a secret in the diff) holds,
    as before: the agent cannot end the task and so withdraw the person's decision."""
    admin.create_workspace("app", "mahi80/app")
    dev = agent("qwen", "qwen-code", ["code"], workspaces=["app"])
    t = admin.create_task("app", "Add the client")
    dev.claim()
    dev.heartbeat(t["id"], diff="diff --git a/c.py b/c.py\n+KEY = 'AKIA" + "A" * 16 + "'\n")
    assert admin.task(t["id"])["status"] == "blocked"
    assert dev.complete(t["id"], "done")["status"] == "blocked"
    pending = [a for a in admin.approvals("pending") if a["kind"] == "policy"]
    assert len(pending) == 1
    admin.decide(pending[0]["id"], True)
    assert admin.task(t["id"])["policy_override"] == 1       # accepted findings stay accepted, as before


def test_a_merged_pull_request_takes_its_leftovers_with_it(admin, agent, fake_github):
    """A fix or a review of a pull request that has been merged has nothing left to do. They stayed under Stuck
    and To do, with their questions under Needs you, and an agent could still be handed one."""
    author, reviewer, t, branch = _pr(admin, agent, policy={"max_tokens_per_task": 1000})
    review = [x for x in admin.tasks() if x["kind"] == "review"][0]
    reviewer.claim(task_id=review["id"])
    reviewer.diff(review["id"])
    reviewer.review(review["id"], "changes", "x.py:1 prints the secret")
    fix = _fixes(admin, "review changes")[0]
    author.claim(task_id=fix["id"])
    author.heartbeat(fix["id"], diff="diff --git a/c.py b/c.py\n+KEY = 'AKIA" + "A" * 16 + "'\n")
    assert admin.task(fix["id"])["status"] == "blocked"      # paused for a person, who never answered
    late = admin.create_task("app", "placeholder")           # some other task is untouched by all this
    fake_github.prs[1]["merged"] = True                      # somebody merged it on GitHub
    admin.run_recovery()
    assert admin.task(t["id"])["status"] == "merged"
    ended = admin.task(fix["id"])
    assert ended["status"] == "done" and "PR #1 was merged: nothing is left to do here" in ended["result"]
    assert not [a for a in admin.approvals("pending") if a["kind"] == "policy"]
    assert admin.task(late["id"])["status"] == "open"
    assert not [x for x in admin.tasks() if x["kind"] in ("fix", "review")
                and x["status"] in ("open", "claimed", "blocked")]


@pytest.mark.parametrize("verdict", ["approve", "changes"])
def test_a_verdict_after_the_merge_changes_nothing(admin, agent, fake_github, verdict):
    """The reviewer was still reading when somebody merged the pull request on GitHub. Its verdict is taken and
    filed: it does not reopen the work, ask for a fix, or fail the reviewer's run."""
    _, reviewer, t, _ = _pr(admin, agent)
    review = [x for x in admin.tasks() if x["kind"] == "review"][0]
    reviewer.claim(task_id=review["id"])
    reviewer.diff(review["id"])
    fake_github.prs[1]["merged"] = True
    admin.run_recovery()
    assert admin.task(t["id"])["status"] == "merged"
    assert admin.task(review["id"])["status"] == "done"      # the review ended with its pull request
    got = reviewer.review(review["id"], verdict, "x.py:1 prints the secret")
    assert got["status"] == "merged"
    assert _fixes(admin, "review changes") == []
    assert not [x for x in admin.tasks() if x["status"] in ("open", "claimed", "blocked")]
