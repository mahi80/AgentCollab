"""An approved pull request on which no CI ever runs.

R26: PR #3 and #4 on `e2e-test` were approved, the project merges only on green, and #224 then added the CI
workflow to main. GitHub starts a run on a pull request only when it changes, so neither got one: the hub said
"CI is pending" for good. Once for it, the hub merges the base into the branch ("Update branch"), which starts a
run; the review stands when the pull request's own changes are what was reviewed. Where that cannot be done, or
no run starts, the merge gate says what a person does. Nothing merges without CI."""

from .test_approved_and_still_open import _pr, _review, _said

FILES = [{"filename": "export.py", "status": "added", "sha": "e" * 40}]


def _approved_without_ci(admin, agent, fake_github, **pr):
    author, reviewer, t, branch = _pr(admin, agent)
    fake_github.ci[branch] = "none"                # opened before the workflow: no run, ever
    fake_github.compare_files = list(FILES)
    fake_github.prs[1].update(pr)
    _review(admin, reviewer)
    assert admin.task(t["id"])["status"] == "approved" and fake_github.merged == []
    fake_github.workflows = True                   # #224 merged the workflow into main
    return t, branch


def _kick(admin, tid):
    return [e for e in admin.audit(300) if e["action"] == "ci.started" and e["target"] == f"task:{tid}"]


def _stuck(admin, tid):
    return [e for e in admin.audit(300) if e["action"] == "ci.stuck" and e["target"] == f"task:{tid}"]


def test_the_base_is_merged_in_once_and_the_review_stands_for_it(admin, agent, fake_github):
    t, branch = _approved_without_ci(admin, agent, fake_github)
    reviewed = admin.task(t["id"])["reviewed_sha"]
    fake_github.update_moves = True                # GitHub's "Update branch" makes a new head commit
    admin.run_recovery()
    assert fake_github.updated == [1] and len(_kick(admin, t["id"])) == 1
    assert _said(admin, "No CI has run on PR #1")
    admin.run_recovery()                           # the new head: only main came in, the PR's own files are as read
    done = admin.task(t["id"])
    assert done["status"] == "approved" and done["review_verdict"] == "approve"
    assert done["reviewed_sha"] == fake_github.prs[1]["head"]["sha"] != reviewed
    assert not [x for x in admin.tasks() if x["kind"] == "review" and x["status"] == "open"]   # no second review
    assert _kick(admin, t["id"])[0]["detail"]["from"] == reviewed
    moved = [e for e in admin.audit(300) if e["action"] == "ci.updated"]
    assert [(e["detail"]["from"], e["detail"]["to"]) for e in moved] == [(reviewed, done["reviewed_sha"])]
    assert fake_github.merged == []                # still no CI: nothing merges
    admin.run_recovery()
    assert fake_github.updated == [1]              # once, not every pass
    fake_github.ci[branch] = "success"             # the run the update started
    admin.run_recovery()
    assert fake_github.merged == [1] and admin.task(t["id"])["status"] == "merged"


def test_a_change_to_the_pull_requests_own_files_is_reviewed_again(admin, agent, fake_github):
    t, branch = _approved_without_ci(admin, agent, fake_github)
    admin.run_recovery()
    assert fake_github.updated == [1]
    fake_github.compare_files = FILES + [{"filename": "other.py", "status": "added", "sha": "f" * 40}]
    fake_github.push(1)                            # the head moved, and not by the base alone
    admin.run_recovery()
    done = admin.task(t["id"])
    assert done["review_verdict"] != "approve" and done["status"] != "approved"
    assert [x for x in admin.tasks() if x["kind"] == "review" and x["status"] == "open"]
    assert fake_github.merged == []


def test_a_review_is_never_carried_without_the_hubs_own_update(admin, agent, fake_github):
    t, branch = _approved_without_ci(admin, agent, fake_github)
    fake_github.workflows = False                  # no workflow on the base: the hub does not update anything
    admin.run_recovery()
    assert fake_github.updated == [] and not _kick(admin, t["id"])
    fake_github.push(1)                            # same files, but nobody the hub knows of moved it
    admin.run_recovery()
    assert admin.task(t["id"])["review_verdict"] != "approve"


def test_where_the_branch_cannot_be_updated_the_gate_says_what_a_person_does(admin, agent, fake_github):
    t, branch = _approved_without_ci(admin, agent, fake_github, up_to_date=True)
    admin.run_recovery()
    assert fake_github.updated == [] and len(_stuck(admin, t["id"])) == 1
    gate = admin.gates(t["id"])
    said = " ".join(gate["blockers"]) + " " + (gate["waits"] or "")
    assert "no CI has run on PR #1" in said and "already has everything on `main`" in said
    assert f"push a commit to `{branch}`" in said and '"Update branch"' in said
    assert admin.task(t["id"])["status"] == "approved" and fake_github.merged == []
    admin.run_recovery()
    assert len(_stuck(admin, t["id"])) == 1        # said once
    fake_github.ci[branch] = "pending"             # a person pushed: a run started
    admin.run_recovery()
    gate = admin.gates(t["id"])
    assert not any("no CI has run" in b for b in gate["blockers"]) and "CI is pending" in " ".join(gate["blockers"])


def test_no_run_after_the_update_is_said_once_the_wait_is_over(admin, agent, fake_github, hub_app):
    t, branch = _approved_without_ci(admin, agent, fake_github)
    admin.run_recovery()
    assert fake_github.updated == [1] and not _stuck(admin, t["id"])
    hub_app.state.ci_kick_wait = 0                 # half an hour later, still no run
    admin.run_recovery()
    assert len(_stuck(admin, t["id"])) == 1 and fake_github.updated == [1] and fake_github.merged == []


def test_a_conflict_or_a_refusal_gets_no_update_and_merges_nothing(admin, agent, fake_github):
    t, branch = _approved_without_ci(admin, agent, fake_github, update_denied=True)
    admin.run_recovery()
    assert fake_github.updated == [] and len(_stuck(admin, t["id"])) == 1 and fake_github.merged == []


def test_githubs_webhook_for_the_hubs_update_keeps_the_review_too(admin, agent, fake_github, hub):
    from .test_trust_boundaries import synchronize
    t, branch = _approved_without_ci(admin, agent, fake_github)
    admin.run_recovery()
    new = fake_github.push(1)                      # GitHub tells of the update commit before the hub looks again
    r = synchronize(hub, 1, new)
    assert r.json().get("review", "").startswith("kept"), r.text
    assert admin.task(t["id"])["reviewed_sha"] == new and admin.task(t["id"])["status"] == "approved"
    fake_github.compare_files = FILES + [{"filename": "x.py", "status": "added", "sha": "1" * 40}]
    r = synchronize(hub, 1, fake_github.push(1))   # a later push of the agent's own: reviewed again
    assert r.json()["status"] == "review", r.text


# ---------- a pull request closed without a merge ends the work on it ----------

def _with_a_fix(admin, agent, fake_github):
    author, reviewer, t, branch = _pr(admin, agent)
    _review(admin, reviewer, "changes", "x.py:1 prints the secret")
    fix = [x for x in admin.tasks() if x["kind"] == "fix"][-1]
    return t, fix


def test_a_pull_request_closed_on_github_drops_its_fix(admin, agent, fake_github):
    t, fix = _with_a_fix(admin, agent, fake_github)
    fake_github.prs[1]["state"] = "closed"
    admin.run_recovery()
    assert admin.task(t["id"])["status"] == "blocked"
    gone = admin.task(fix["id"])
    assert gone["status"] == "dropped" and "PR #1 was closed without a merge" in gone["result"]


def test_a_fix_waiting_for_the_allowance_is_not_run_for_a_closed_pull_request(admin, agent, fake_github, hub_app):
    """#237, the fix for PR #31, waited for the model allowance; PR #31 was closed meanwhile (before 0.82.47 the
    close did not end it), and the allowance freeing up would have run it."""
    import asyncio
    import time
    t, fix = _with_a_fix(admin, agent, fake_github)
    st = hub_app.state.store
    st.update_task(fix["id"], status="blocked", result="⏳ allowance [waits for the model allowance until 1]")
    st.update_task(t["id"], status="blocked", result="PR closed without merge")
    asyncio.run(hub_app.state.retry_env_blocked(time.time()))
    gone = admin.task(fix["id"])
    assert gone["status"] == "dropped" and f"task #{t['id']} is blocked" in gone["result"]
