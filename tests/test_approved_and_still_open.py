"""An approved pull request is merged, or the hub says what it waits for.

CardFlow's PR #13 was approved 22 seconds before CI finished on the commit the review had read. The hub asks for
a merge when a review approves and when CI turns green: the approval found CI running, and the green run was
never taken as news, because the verdict on record (an older commit's) was already "success". The pull request
stood open for four hours, the task behind it with nobody on it, and the board said "Stuck 0"."""

import pytest

from agentcollab.sdk import HubError

from .test_ui_home import signed_in

HX = {"HX-Request": "true"}


def _pr(admin, agent, merge_by="agents", **settings):
    admin.create_workspace("app", "mahi80/app", merge_by=merge_by, **settings)
    author = agent("claude-code", "claude-code", ["code"], workspaces=["app"])
    reviewer = agent("qoder", "qoder-cli", ["review"], workspaces=["app"])
    t = admin.create_task("app", "Add CSV export", requires=["code"])
    branch = author.claim(task_id=t["id"])["branch"]
    author.open_pr(t["id"], body="adds /export")
    return author, reviewer, t, branch


def _review(admin, reviewer, verdict="approve", comments="reads well"):
    review = [x for x in admin.tasks() if x["kind"] == "review" and x["status"] == "open"][-1]
    reviewer.claim(task_id=review["id"])
    reviewer.diff(review["id"])
    return reviewer.review(review["id"], verdict, comments)


def _said(admin, text):
    return [m["text"] for m in admin.messages("app", limit=200) if text in m["text"]]


def _merges(admin):
    return [e for e in admin.audit(300) if e["action"] == "merge.auto"]


def test_an_approval_seconds_before_ci_is_done_still_gets_its_merge(admin, agent, fake_github):
    author, reviewer, t, branch = _pr(admin, agent)
    fake_github.ci[branch] = "success"
    admin.run_recovery()                                     # CI passed on the first commit
    _review(admin, reviewer, "changes", "x.py:1 prints the secret")
    fix = [x for x in admin.tasks() if x["kind"] == "fix"][-1]
    author.claim(task_id=fix["id"])
    head = fake_github.push(1)
    fake_github.ci[branch] = "pending"                       # CI starts on the fix's commit
    author.complete(fix["id"], "removed the print")
    _review(admin, reviewer)                                 # the review is quicker than CI
    assert fake_github.merged == [] and admin.task(t["id"])["status"] == "approved"
    fake_github.ci[branch] = "success"                       # 22 seconds later
    admin.run_recovery()
    done = admin.task(t["id"])
    assert fake_github.merged == [1] and done["status"] == "merged" and done["ci_sha"] == head
    assert len(_said(admin, "CI and quality checks passed on PR #1")) == 2      # each green commit is said once
    assert len(_said(admin, "PR #1 is reviewed and green: merging it")) == 1


def test_the_board_does_not_show_an_older_commits_verdict_for_a_new_one(admin, agent, fake_github):
    author, reviewer, t, branch = _pr(admin, agent)
    fake_github.ci[branch] = "success"
    admin.run_recovery()
    first = admin.task(t["id"])
    assert first["ci_status"] == "success"
    fake_github.push(1)
    fake_github.ci[branch] = "pending"
    admin.run_recovery()
    now = admin.task(t["id"])
    assert now["ci_status"] == "pending" and now["ci_sha"] == first["ci_sha"]   # no verdict yet on the new one
    admin.run_recovery()
    assert len(_said(admin, "CI and quality checks passed on PR #1")) == 1      # and nothing was said about it


def test_a_green_run_is_said_once_for_a_commit(admin, agent, fake_github):
    _, _, t, branch = _pr(admin, agent)
    fake_github.ci[branch] = "success"
    for _ in range(3):
        admin.run_recovery()
    assert len(_said(admin, "CI and quality checks passed on PR #1")) == 1


def test_a_merge_github_refuses_is_tried_again_and_said_once(admin, agent, fake_github, hub_app):
    author, reviewer, t, branch = _pr(admin, agent)
    fake_github.ci[branch] = "success"
    admin.run_recovery()
    fake_github.down["/merge"] = 503                         # GitHub has a bad minute as the review approves
    with pytest.raises(HubError):
        _review(admin, reviewer)
    assert admin.task(t["id"])["status"] == "approved" and len(_merges(admin)) == 1
    admin.run_recovery()
    assert len(_merges(admin)) == 1                          # not at once: a refused merge is given time
    hub_app.state.merge_retry = 0
    admin.run_recovery()
    admin.run_recovery()
    assert len(_merges(admin)) == 3 and fake_github.merged == []
    assert len(_said(admin, "PR #1 is reviewed and green: merging it")) == 1
    refused = _said(admin, "PR #1 is approved and green, and was not merged")
    assert len(refused) == 1 and "503" in refused[0]
    assert "503" in admin.gates(t["id"])["waits"]
    fake_github.down.clear()
    admin.run_recovery()
    assert fake_github.merged == [1] and admin.task(t["id"])["status"] == "merged"
    assert admin.gates(t["id"])["waits"] is None


def test_a_project_with_no_ci_gets_its_merge_tried_again_too(admin, agent, fake_github, hub_app):
    author, reviewer, t, branch = _pr(admin, agent, ci_required=False)
    fake_github.down["/merge"] = 503
    with pytest.raises(HubError):
        _review(admin, reviewer)
    fake_github.down.clear()
    hub_app.state.merge_retry = 0
    admin.run_recovery()                                     # no check ever ran on it: nothing is waited for
    assert fake_github.merged == [1] and admin.task(t["id"])["status"] == "merged"


def test_an_approval_given_during_a_pause_is_merged_when_the_pause_is_lifted(admin, agent, fake_github):
    author, reviewer, t, branch = _pr(admin, agent)
    fake_github.ci[branch] = "success"
    admin.run_recovery()
    admin.pause(t["id"], "hold it until the release is cut")
    _review(admin, reviewer)
    admin.run_recovery()
    held = admin.task(t["id"])
    assert held["status"] == "blocked" and held["review_verdict"] == "approve" and fake_github.merged == []
    assert admin.resume_task(t["id"], "the release is cut")["status"] == "merged"
    assert fake_github.merged == [1]


def test_a_person_is_asked_once_and_a_no_stays_a_no(admin, agent, fake_github):
    author, reviewer, t, branch = _pr(admin, agent, merge_by="people")
    _review(admin, reviewer)                                 # CI is still running: nobody is asked yet
    assert not [a for a in admin.approvals("pending") if a["kind"] == "merge"]
    assert admin.gates(t["id"])["waits"] == "CI is pending"
    fake_github.ci[branch] = "success"
    admin.run_recovery()
    asked = [a for a in admin.approvals("pending") if a["kind"] == "merge"]
    assert len(asked) == 1 and admin.gates(t["id"])["waits"].startswith("a person has to say yes to the merge")
    admin.run_recovery()
    assert len([a for a in admin.approvals("pending") if a["kind"] == "merge"]) == 1
    admin.decide(asked[0]["id"], False, "not before the demo")
    admin.run_recovery()
    assert not [a for a in admin.approvals("pending") if a["kind"] == "merge"]      # nobody is asked again
    assert admin.gates(t["id"])["waits"] == f"mahi said no to the merge (approval #{asked[0]['id']})"
    assert fake_github.merged == []


def test_a_merge_nobody_was_asked_about_is_asked_of_a_person(admin, agent, fake_github):
    """The same race where people merge: the review comes first, CI turns green with no news in it."""
    author, reviewer, t, branch = _pr(admin, agent, merge_by="people")
    fake_github.ci[branch] = "success"
    admin.run_recovery()
    _review(admin, reviewer, "changes", "x.py:1 prints the secret")
    fix = [x for x in admin.tasks() if x["kind"] == "fix"][-1]
    author.claim(task_id=fix["id"])
    fake_github.push(1)
    fake_github.ci[branch] = "pending"
    author.complete(fix["id"], "removed the print")
    _review(admin, reviewer)
    fake_github.ci[branch] = "success"
    admin.run_recovery()
    asked = [a for a in admin.approvals("pending") if a["kind"] == "merge"]
    assert len(asked) == 1
    admin.decide(asked[0]["id"], True)
    assert fake_github.merged == [1]


def test_an_approved_pull_request_that_stays_open_is_stuck_and_says_why(admin, agent, fake_github, hub, hub_app):
    author, reviewer, t, branch = _pr(admin, agent)
    _review(admin, reviewer)                                 # CI never reports on this commit
    admin.run_recovery()
    assert not _said(admin, "is approved and still open")                                   # not for a while
    hub_app.state.stall_after = 0
    admin.run_recovery()
    admin.run_recovery()
    said = _said(admin, "PR #1 is approved and still open")
    assert len(said) == 1 and said[0].endswith("@claude-code: CI is pending")
    c = signed_in(hub)
    assert "is approved and its pull request is still open: CI is pending" in c.get(
        "/ui/q/ask?room=app&text=what%27s+stuck").json()["reply"]
    fake_github.ci[branch] = "success"
    admin.run_recovery()
    assert admin.task(t["id"])["status"] == "merged"


def test_a_fix_under_way_is_somebody_on_it(admin, agent, fake_github, hub_app):
    author, reviewer, t, branch = _pr(admin, agent)
    fake_github.ci[branch] = "success"
    admin.run_recovery()
    fake_github.down["/merge"] = 503
    with pytest.raises(HubError):
        _review(admin, reviewer)
    fake_github.down.clear()
    fake_github.ci[branch] = "failure"                       # a flaky check fails on the approved commit
    hub_app.state.stall_after = 0
    admin.run_recovery()
    assert [x for x in admin.tasks() if x["kind"] == "fix" and x["status"] == "open"]
    assert not _said(admin, "is approved and still open")    # its fix is the next move, and it has an owner
    assert hub_app.state.stalled(hub_app.state.store.require_task(t["id"])) is None


def test_one_pull_requests_trouble_is_not_the_others(admin, agent, fake_github, hub_app):
    author, reviewer, t, branch = _pr(admin, agent)
    other = admin.create_task("app", "Add a health check", requires=["code"])
    second = author.claim(task_id=other["id"])["branch"]
    author.open_pr(other["id"], body="adds /healthz")
    fake_github.ci[branch] = "success"
    admin.run_recovery()
    _review(admin, reviewer, "changes", "x.py:1 prints the secret")     # of the first pull request
    fix = [x for x in admin.tasks() if x["kind"] == "fix"][-1]
    author.claim(task_id=fix["id"])
    fake_github.push(1)
    fake_github.ci[branch] = "pending"
    author.complete(fix["id"], "removed the print")
    for review in [x for x in admin.tasks() if x["kind"] == "review" and x["status"] == "open"]:
        if review["parent_id"] == t["id"]:
            reviewer.claim(task_id=review["id"])
            reviewer.diff(review["id"])
            reviewer.review(review["id"], "approve", "reads well")
    fake_github.prs[1]["mergeable_state"] = "dirty"          # the first cannot be merged: it conflicts with main
    fake_github.ci[branch] = "success"
    fake_github.ci[second] = "success"
    admin.run_recovery()                                     # the merge of the first is refused...
    assert admin.task(t["id"])["status"] == "approved"
    assert admin.task(other["id"])["ci_status"] == "success"            # ...and the second is still looked at
    assert [x for x in admin.tasks() if x["kind"] == "fix" and "merge conflict" in x["title"]]


def test_a_pull_request_that_conflicts_gets_its_fix_without_waiting_for_ci(admin, agent, fake_github):
    """CardFlow's PR #14 and #16: approved, then another pull request was merged first. GitHub runs no CI on a
    pull request that conflicts with its base, so "CI is pending" never ended and nothing started the rebase."""
    author, reviewer, t, branch = _pr(admin, agent)
    _review(admin, reviewer)                                 # approved; CI has not reported
    fake_github.prs[1]["mergeable_state"] = "dirty"
    admin.run_recovery()
    admin.run_recovery()
    fixes = [x for x in admin.tasks() if x["kind"] == "fix" and "merge conflict" in x["title"]]
    assert len(fixes) == 1 and "GitHub runs no CI" in fixes[0]["detail"]
    author.claim(task_id=fixes[0]["id"])
    author.complete(fixes[0]["id"], "nothing to change")     # a fix that pushed nothing: no second one for the commit
    admin.run_recovery()
    assert len([x for x in admin.tasks() if x["kind"] == "fix" and "merge conflict" in x["title"]]) == 1


def test_opening_the_same_pull_request_again_asks_for_one_review(admin, agent):
    """An agent told to try open_pr again got a second review task for the same change."""
    admin.create_workspace("app", "mahi80/app", merge_by="agents")
    author = agent("claude-code", "claude-code", ["code"], workspaces=["app"])
    agent("qoder", "qoder-cli", ["review"], workspaces=["app"])
    t = admin.create_task("app", "Add CSV export", requires=["code"])
    author.claim(task_id=t["id"])
    author.open_pr(t["id"], body="adds /export")
    author.open_pr(t["id"], body="adds /export")
    reviews = [x for x in admin.tasks() if x["kind"] == "review" and x["parent_id"] == t["id"]]
    assert len(reviews) == 1
