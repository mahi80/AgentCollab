"""A size budget and skills per task: the plan sets them, the brief says them, the policy check holds the size."""

import pytest

from agentcollab.policy import DEFAULT_POLICY, check_diff, over_budget
from agentcollab.sdk import HubError


def diff(lines: int, path: str = "src/x.py") -> str:
    return f"diff --git a/{path} b/{path}\n" + "".join(f"+line {i}\n" for i in range(lines))


SKILL = "---\nname: api-review\ndescription: How we review an API change\n---\nCheck the status codes.\n"


def test_over_budget_leaves_room_and_can_be_turned_off():
    assert not over_budget(10, None, DEFAULT_POLICY)                 # no budget, no limit
    assert not over_budget(30, 10, DEFAULT_POLICY)                   # small tasks get 20 lines of room
    assert over_budget(31, 10, DEFAULT_POLICY)
    assert not over_budget(150, 100, DEFAULT_POLICY) and over_budget(151, 100, DEFAULT_POLICY)
    assert not over_budget(10_000, 10, {**DEFAULT_POLICY, "budget_slack": 0})
    found = check_diff(diff(200), DEFAULT_POLICY, budget=100)
    assert [(v["rule"], v["severity"]) for v in found] == [("over_budget", "block")]
    assert "planned at about 100" in found[0]["detail"]
    assert check_diff(diff(200), DEFAULT_POLICY, budget=100, final=False)[0]["severity"] == "warn"


def test_the_plan_gives_each_task_its_size_and_skills_and_the_brief_says_them(admin, agent):
    admin.add_skill(SKILL)
    planner = agent("arch", "claude-code", ["plan"])
    plan_task = admin.new_requirement("general", "Export feature", "CSV export")
    planner.claim(task_id=plan_task["id"])
    with pytest.raises(HubError, match="budget is a whole number"):
        planner.submit_plan(plan_task["id"], "s", [{"key": "a", "title": "A", "budget": "lots"}])
    with pytest.raises(HubError, match="budget is a whole number"):
        planner.submit_plan(plan_task["id"], "s", [{"key": "a", "title": "A", "budget": 0}])
    planner.submit_plan(plan_task["id"], "one step", [
        {"key": "api", "title": "Export API", "paths": ["src/export/*"], "budget": 120,
         "skills": ["api-review", "made-up"]}])
    plan = admin.task(plan_task["id"])["plan"]
    assert plan["tasks"][0]["skills"] == ["api-review"] and plan["skills_left_out"] == ["made-up"]

    ap = next(a for a in admin.approvals("pending") if a["kind"] == "plan")
    with pytest.raises(HubError, match="no approved skill typo"):    # a person's edit is checked, not trimmed
        admin.decide(ap["id"], True, plan=[{"key": "api", "title": "Export API", "skills": ["typo"]}])
    admin.decide(ap["id"], True)
    t = next(x for x in admin.tasks() if x["parent_id"] == plan_task["id"])
    assert t["budget"] == 120 and t["skills"] == ["api-review"] and t["paths"] == ["src/export/*"]
    brief = admin.brief(task_id=t["id"])
    assert "planned at about 120 changed lines" in brief
    assert "load these before you start: api-review" in brief


def test_a_person_names_a_tasks_skills_and_size(admin):
    admin.add_skill(SKILL)
    with pytest.raises(HubError, match="no approved skill nope"):
        admin.create_task("general", "Fix", skills=["nope"])
    t = admin.create_task("general", "Fix", budget=40, skills=["api-review"])
    assert t["budget"] == 40 and t["skills"] == ["api-review"]
    with pytest.raises(HubError):
        admin.create_task("general", "Fix", budget=0)


def test_a_change_well_over_its_plan_waits_for_a_person(admin, agent):
    admin.create_workspace("app", "mahi80/app", ci_required=False)
    admin.workspace_settings("app", pre_push_review=True)
    dev = agent("qwen", "qwen-code", ["code"], workspaces=["app"])
    agent("claude-code", "claude-code", ["review"], workspaces=["app"])

    small = admin.create_task("app", "Small", budget=50)
    dev.claim(task_id=small["id"])
    dev.heartbeat(small["id"], diff=diff(200))                       # while it is written: a warning only
    cur = admin.task(small["id"])
    assert cur["status"] == "claimed" and cur["violations"][0]["rule"] == "over_budget"
    assert cur["violations"][0]["severity"] == "warn"
    dev.mr(small["id"], diff(200), "too big")                        # put up for review: paused
    assert admin.task(small["id"])["status"] == "blocked"
    ap = next(a for a in admin.approvals("pending") if a["kind"] == "policy")
    assert "planned at about 50" in ap["detail"]
    assert not [x for x in admin.tasks(status="open") if x["kind"] == "review"]

    ok = admin.create_task("app", "Right size", budget=50)
    dev.claim(task_id=ok["id"])
    dev.mr(ok["id"], diff(40), "fits")
    assert admin.task(ok["id"])["status"] == "mr_review"
    review = next(x for x in admin.tasks(status="open") if x["kind"] == "review")
    assert "It changes 40 lines against a plan of about 50" in review["detail"]
    assert "anything the task does not need" in review["detail"]


def test_a_pull_request_well_over_its_plan_is_not_opened(admin, agent, fake_github):
    admin.create_workspace("app", "mahi80/app", ci_required=False)
    dev = agent("qwen", "qwen-code", ["code"], workspaces=["app"])
    t = admin.create_task("app", "Add export", budget=30)
    dev.claim()
    fake_github.compare_text = diff(300)
    with pytest.raises(HubError, match="planned at about 30"):
        dev.open_pr(t["id"])
    assert fake_github.prs == {}


def test_the_board_shows_the_size_against_the_plan(admin, agent, hub):
    import httpx

    from .conftest import ADMIN
    dev = agent("qwen", "qwen-code", ["code"])
    dev.join("general")
    t = admin.create_task("general", "Sized", budget=10)
    dev.claim(task_id=t["id"])
    dev.heartbeat(t["id"], diff=diff(60))
    with httpx.Client(base_url=hub) as web:
        web.post("/ui/login", data={"token": ADMIN})
        page = web.get("/ui/panel/work?room=general").text
    assert "60 lines changed of about 10 planned: well over the plan" in page
    assert 'class="size over"' in page


def _diff(path, *lines):
    return f"diff --git a/{path} b/{path}\n+++ b/{path}\n" + "".join(f"+{x}\n" for x in lines)


def test_a_tests_own_password_is_shown_and_stops_nothing():
    """Four of CardFlow's web tasks stopped in a day on `password = "..."` in tests/test_web_*.py."""
    from agentcollab.policy import merged_policy
    policy = merged_policy(None)
    found = check_diff(_diff("tests/test_web_admin.py", 'PASSWORD = "demo-pass-123"'), policy)
    assert [(v["rule"], v["severity"]) for v in found] == [("secret", "warn")]
    assert '`PASSWORD = "de…3"`' in found[0]["detail"] and "demo-pass-123" not in found[0]["detail"]
    for path in ("src/app.py", "config/settings.py", "latest_contest.py"):      # anywhere else it stops the task
        found = check_diff(_diff(path, 'password = "hunter2hunter2"'), policy)
        assert [(v["rule"], v["severity"]) for v in found] == [("secret", "block")] and "hu…2" in found[0]["detail"]
    for key in ("AKIAABCDEFGHIJKLMNOP", "ghp_" + "a" * 36, "-----BEGIN PRIVATE KEY-----"):   # a key stops it anywhere
        found = check_diff(_diff("tests/conftest.py", f'KEY = "{key}"'), policy)
        assert found[0]["severity"] == "block" and key not in found[0]["detail"]


def test_a_lock_file_does_not_count_towards_a_tasks_size():
    from agentcollab.policy import merged_policy
    policy = merged_policy(None)
    big = _diff("src/app.py", *["x = 1"] * 50) + _diff("uv.lock", *["pkg"] * 1800)
    assert not [v for v in check_diff(big, policy, None, 300) if v["rule"] in ("over_budget", "diff_too_large")]
    assert [v["rule"] for v in check_diff(_diff("src/app.py", *["x = 1"] * 900), policy, None, 300)] == [
        "over_budget", "diff_too_large"]
