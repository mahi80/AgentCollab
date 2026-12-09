"""Work that waited on nobody. Each of these left a CardFlow task or pull request standing with no agent on it
and no question in front of a person: the board said "stuck", and nothing was going to move it."""

import pytest

from agentcollab.policy import DEFAULT_POLICY
from agentcollab.sdk import Client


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


NOTHING_LEFT = "All 23 tests pass. The earlier session's changes are already on the branch.\n\n(no changes were made)"


def _asked_for_changes(admin, reviewer):
    review = [x for x in admin.tasks() if x["kind"] == "review" and x["status"] == "open"][-1]
    reviewer.claim(task_id=review["id"])
    reviewer.diff(review["id"])
    reviewer.review(review["id"], "changes", "x.py:1 prints the secret")
    return _fixes(admin, "review changes")[-1]


def test_a_fix_with_nothing_left_to_change_is_done_once_it_is_on_the_pull_request(admin, agent, fake_github):
    """CardFlow's #159: the fix a review asked for was pushed by an earlier attempt. Each later attempt found it
    on the branch, changed nothing, and its worker reported the task blocked. A person could only resume it, and
    resumed it ran again and was blocked again: five times in a night."""
    author, reviewer, t, _ = _pr(admin, agent)
    fix = _asked_for_changes(admin, reviewer)
    author.claim(task_id=fix["id"])
    got = author.complete(fix["id"], NOTHING_LEFT, "blocked")
    assert got["status"] == "blocked"               # the commit the review read is still the head: nothing was made
    admin.resume_task(fix["id"], "try again")
    fake_github.push(1)                             # an earlier attempt's push
    got = author.complete(fix["id"], NOTHING_LEFT, "blocked")
    assert got["status"] == "done" and got["result"].startswith(NOTHING_LEFT)
    assert got["result"].endswith("the fix is taken as made. CI and the review check that commit.)")
    assert admin.task(t["id"])["status"] == "review"                    # and the push is reviewed again
    said = [m["text"] for m in admin.messages("app")]
    assert any(m.startswith(f"✅ Task #{fix['id']} done") for m in said)
    assert not any(m.startswith(f"⛔ Task #{fix['id']}") for m in said[-3:])


def test_a_reviewer_is_not_told_to_keep_to_five_points(admin, agent, fake_github):
    """A report is short for the person who reads it. A review lists every finding: its author needs them all."""
    author, reviewer, t, _ = _pr(admin, agent)
    review = [x for x in admin.tasks() if x["kind"] == "review"][0]
    assert "## Your report" not in reviewer.brief(task_id=review["id"])
    assert "## Your report" in author.brief(task_id=t["id"])
    fix = _asked_for_changes(admin, reviewer)
    assert "in five points or fewer" in author.brief(task_id=fix["id"])


def test_a_review_that_read_the_fix_does_not_hide_that_it_was_made(admin, agent, fake_github):
    """The same task: a later review of the pull request had read the commit the fix made. The hub asked the last
    review what the fix was asked for, got the fix's own commit, and said the pull request had not moved."""
    author, reviewer, t, _ = _pr(admin, agent)
    fix = _asked_for_changes(admin, reviewer)
    author.claim(task_id=fix["id"])
    fake_github.push(1)
    author.complete(fix["id"], "made the changes")                      # the push goes back to review
    again = [x for x in admin.tasks() if x["kind"] == "review" and x["status"] == "open"]
    assert len(again) == 1 and again[0]["id"] > fix["id"]
    reviewer.claim(task_id=again[0]["id"])
    reviewer.diff(again[0]["id"])                                       # it has read the fix's commit
    admin.complete(fix["id"], "once more, please", "open")              # a person opens the fix again
    author.claim(task_id=fix["id"])
    got = author.complete(fix["id"], NOTHING_LEFT, "blocked")
    assert got["status"] == "done" and "the fix is taken as made" in got["result"]


def test_a_task_that_changed_nothing_still_waits_for_a_person(admin, agent, fake_github):
    author, reviewer, t, branch = _pr(admin, agent)
    fix = _asked_for_changes(admin, reviewer)
    author.claim(task_id=fix["id"])
    fake_github.push(1)
    said = "I did not find the secret the review speaks of.\n\n(no changes were made)\nPlease say which line."
    assert author.complete(fix["id"], said, "blocked")["status"] == "blocked"       # not how a worker ends it
    admin.resume_task(fix["id"], "x.py line 1")
    assert author.complete(fix["id"], "the agent's CLI is not signed in", "blocked")["status"] == "blocked"
    dev = agent("dev", "custom", ["code"])
    dev.join("general")
    other = admin.create_task("general", "Tidy the README", assignee="dev")
    dev.claim(task_id=other["id"])
    assert dev.complete(other["id"], NOTHING_LEFT, "blocked")["status"] == "blocked"    # work, not a fix


def test_a_task_a_person_hands_back_is_taken_up_at_the_next_ask(admin, agent):
    """CardFlow's #159 again: resumed, the task was its agent's once more, and no copy of the agent was named
    for it. Nothing told the worker. A quarter of an hour later its lease ran out, the hub said the agent had
    "stopped responding" and gave the task to whoever asked next. Its person resumed it five times that night."""
    dev = agent("dev", "custom", ["code"])
    dev.join("general")
    t = admin.create_task("general", "Fix the lint error", assignee="dev")
    dev.claim(task_id=t["id"])
    dev.complete(t["id"], "the agent's CLI is not signed in", "blocked")
    other = admin.create_task("general", "Tidy the README", assignee="dev")
    admin.resume_task(t["id"], "signed in now")
    again = dev.claim()
    assert again["id"] == t["id"] and again["status"] == "claimed"
    assert again["claimed_instance"] == dev.instance[:64]       # as the hub keeps it: a long host name is cut
    assert again["attempts"] == 0 and again["progress"].endswith("dev: takes it up again")    # a person said go
    assert dev.claim()["id"] == other["id"]                     # and after it, what is next
    assert not [m for m in admin.messages("general") if "stopped responding" in m["text"]]


def test_only_its_own_agent_in_its_own_project_takes_it_up(admin, agent, hub):
    admin.create_workspace("app", "mahi80/app")
    admin.create_workspace("blog", "mahi80/blog")
    token = admin.register("dev", "custom", ["code"], workspaces=["app", "blog"])["token"]
    in_app, in_blog = Client(hub, token, workspace="app"), Client(hub, token, workspace="blog")
    peer = agent("peer", "custom", ["code"], workspace="app", workspaces=["app"])
    t = admin.create_task("app", "Fix the lint error")
    in_app.claim(task_id=t["id"])
    in_app.complete(t["id"], "the agent's CLI is not signed in", "blocked")
    admin.resume_task(t["id"], "signed in now")
    assert peer.claim() is None and in_blog.claim() is None     # another agent; the same agent in another project
    assert in_app.claim()["id"] == t["id"]


def test_an_approved_pause_lets_another_copy_of_the_agent_take_the_task(admin, agent, hub):
    """Approving a policy pause gave the task back as claimed but kept the instance that held it: a copy that
    kept asking renewed it for ever, and no other copy could pick it up."""
    from agentcollab.sdk import Client
    admin.create_workspace("app", "mahi80/app", policy={"max_tokens_per_task": 1000})
    first = agent("qwen", "qwen-code", ["code"], workspaces=["app"])
    t = admin.create_task("app", "long one")
    first.claim()
    first.record_run(t["id"], "work", 900, 200, 5, 1)            # over its budget while that copy holds it
    held = admin.task(t["id"])
    # the hub keeps a shortened instance name (a macOS runner's host name is long)
    assert held["status"] == "blocked" and held["claimed_instance"]
    assert first.instance.startswith(held["claimed_instance"])
    pause = [a for a in admin.approvals("pending") if a["kind"] == "policy"]
    admin.decide(pause[0]["id"], True)
    back = admin.task(t["id"])
    assert back["status"] == "claimed" and back["claimed_instance"] is None
    other = Client(hub, first.token, instance="another-laptop")
    got = other.claim()                                          # as a worker asks: whatever is its own
    assert got and got["id"] == t["id"] and admin.task(t["id"])["claimed_instance"] == "another-laptop"
