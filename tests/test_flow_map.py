"""The map: a node per task, linked to the task that comes next, and a popup that says where a task is."""

from agentcollab import flowmap

HX = {"HX-Request": "true"}


def _t(i, status="open", deps=(), kind="work", **more):
    return {"id": i, "title": f"task {i}", "kind": kind, "status": status, "depends_on": list(deps),
            "assignee": "any", "claimed_by": None, "pr_number": None, "ci_status": None, **more}


def test_a_task_stands_right_of_everything_it_waits_for():
    got = flowmap.layout([_t(1, "merged"), _t(2, "claimed", [1]), _t(3, "open", [1]), _t(4, "open", [2, 3]),
                          _t(5, "open", kind="review"), _t(6, "dropped")])
    at = {n["id"]: n for n in got["nodes"]}
    assert set(at) == {1, 2, 3, 4}                           # a review belongs to its task; a dropped one is gone
    assert at[1]["x"] < at[2]["x"] == at[3]["x"] < at[4]["x"] and at[2]["y"] != at[3]["y"]
    assert [at[i]["state"] for i in (1, 2, 3, 4)] == ["done", "working", "ready", "waiting"]
    assert at[1]["then"] == [2, 3] and at[4]["after"] == [2, 3]
    assert len(got["links"]) == 4 and sum(x["done"] for x in got["links"]) == 2
    assert got["count"] == {"done": 1, "working": 1, "ready": 1, "waiting": 1}


def test_trouble_shows_on_the_node_and_a_loop_in_the_data_does_not_hang():
    got = flowmap.layout([_t(1, "blocked"), _t(2, "review", ci_status="failure"), _t(3, "approved"),
                          _t(4, "open", [5]), _t(5, "open", [4])], {3: "CI is pending"})
    at = {n["id"]: n for n in got["nodes"]}
    assert [at[i]["state"] for i in (1, 2, 3)] == ["stuck", "stuck", "stuck"] and at[3]["word"] == "CI is pending"
    assert {4, 5} <= set(at)


def test_the_steps_say_where_a_task_is():
    def on(t):
        return next((s["name"] + ("!" if s.get("stuck") else "") for s in flowmap.steps(t) if s["at"] == "on"), None)
    pr = {"pr_number": 7, "branch": "agent/x"}
    assert on(_t(1, "open", branch="agent/x")) == "Planned" and on(_t(1, "claimed", branch="agent/x")) == "Working"
    assert on(_t(1, "review", ci_status="pending", review_verdict=None, **pr)) == "CI"
    assert on(_t(1, "review", ci_status="success", review_verdict=None, **pr)) == "Review"
    assert on(_t(1, "review", ci_status="failure", review_verdict=None, **pr)) == "CI!"
    assert on(_t(1, "approved", ci_status="success", **pr)) == "Merged"
    assert on(_t(1, "merged", **pr)) is None and all(s["at"] == "past" for s in flowmap.steps(_t(1, "merged", **pr)))
    assert [s["name"] for s in flowmap.steps(_t(1, "open"))] == ["Planned", "Working", "Done"]


