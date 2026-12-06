"""The plan review: what pauses for a person, what is worth a look, the order work runs in."""


from agentcollab.planreview import architect_risks, review, waves
from agentcollab.policy import DEFAULT_POLICY

PLAN = {
    "summary": "Two steps.\n\nRisks and open questions:\n(1) CI needs a person.\n(2) No OCR.",
    "tasks": [
        {"key": "t1", "title": "Skeleton and CI", "depends_on": [], "budget": 150,
         "paths": ["pyproject.toml", ".github/workflows/ci.yml", "tests/test_health.py"]},
        {"key": "t2", "title": "Models", "depends_on": ["t1"], "budget": 200,
         "paths": ["src/app/db/**", "tests/test_db.py"]},
        {"key": "t3", "title": "Validators", "depends_on": ["t1"], "budget": 120,
         "paths": ["src/app/db/models.py", "tests/test_validate.py"]},
        {"key": "t4", "title": "Everything at the end", "depends_on": ["t2", "t3"], "budget": 900,
         "paths": ["src/app/**"]},
        {"key": "t5", "title": "Unscoped", "depends_on": ["t4"]},
    ],
}


def test_waves_put_tasks_that_can_run_together_side_by_side():
    assert waves(PLAN["tasks"]) == [["t1"], ["t2", "t3"], ["t4"], ["t5"]]
    assert waves([{"key": "a", "depends_on": ["a"]}]) == [["a"]]          # a task naming itself does not loop


def test_each_task_is_checked_against_facts_not_words():
    r = review(PLAN, DEFAULT_POLICY)
    found = {row["key"]: row["checks"] for row in r["rows"]}
    assert ("red", "Changes .github/workflows/ci.yml, a protected path: its pull request waits for a person") \
        in found["t1"]
    assert any(lvl == "amber" and "pyproject.toml" in what for lvl, what in found["t1"])
    assert any(lvl == "amber" and "Shares files with t3" in what for lvl, what in found["t2"])
    assert any(lvl == "amber" and "Large" in what for lvl, what in found["t4"])
    assert any(lvl == "amber" and "No test file" in what for lvl, what in found["t4"])
    assert {what for lvl, what in found["t5"] if lvl == "amber"} >= {
        "No scope: it may change any file", "No size budget: nothing holds its size"}
    assert all(lvl == "green" for lvl, _ in found["t3"] if "Shares" not in _)
    assert r["red"] == 1 and r["total"] == 1370 and r["rows"][0]["worst"] == "red"


def test_the_architects_own_risks_are_listed_one_by_one():
    head, risks = architect_risks(PLAN["summary"])
    assert head == "Two steps." and risks == ["CI needs a person.", "No OCR."]
    assert architect_risks("No risks here.") == ("No risks here.", [])


